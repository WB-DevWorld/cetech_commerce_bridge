# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""ERPNext's quantity prices to a WooCommerce shop that has B2BKing. Off until a person ticks it.

ERPNext stays the one place where a quantity price is made: a selling Pricing Rule on the Item, for
everyone or for one Customer Group (`medusa/quantity_prices.py` says which rules a price step can say,
and both kinds of shop follow it). Every hour the steps of each product the shop has go to B2BKing's
own field for its tiered prices, as it writes them itself, "5:320.00;21:310.00;":

- the rules for everyone in ``b2bking_product_pricetiers_group_b2c``, from the price of one in the price
  list for the store's prices;
- the rules of each Customer Group that is paired with a B2BKing group in that group's field, from the
  price of one in the group's own price list, with VAT added where Add VAT to Group Prices is ticked.

**Prices, never percentages.** B2BKing reads the same figures as percentages when its setting "Enter %
instead of prices" is on, and the store's key cannot read that setting: 320.00 would be taken as 320%
off. So nothing is sent until a person has looked at the setting in the shop and said so on the Store
Connection (**B2BKing Takes Them as Prices**), and the connection refuses the one tick without the other.

**What B2BKing cannot say.** A B2BKing tier only has a beginning: it runs to where the next one starts.
So a gap between two rules goes as a tier at the price of one, and above the last rule its price goes on,
which is the owner's rule for bulk prices (PIM D80): more may be bought at the last bulk price.

A product that has no quantity price in ERPNext any more is sent an empty field, but only while the shop
still shows what the store app sent: tiers that a person typed in the shop for a product without a rule in
ERPNext are never touched. A product sold as a pack of several gets none.

No ERPNext record is written.
"""

import re

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.medusa.quantity_prices import dearer_for_more, quantity_steps
from cetech_commerce_bridge.sending import (
	CHANGE,
	OUTCOME_FAILED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
	SENT,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.senders import SendResult
from cetech_commerce_bridge.store_kinds import stores
from cetech_commerce_bridge.woocommerce import price_lines
from cetech_commerce_bridge.woocommerce.b2bking import (
	TIERS_FIELD,
	field_value,
	group_price_vat,
	groups_of,
	parse_tiers,
	with_vat,
)
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	AnswerLost,
	StoreRefused,
	StoreUnreachable,
)
from cetech_commerce_bridge.woocommerce.price_records import price_records
from cetech_commerce_bridge.woocommerce.prices import (
	_check_manager,
	called,
	names_of,
	no_prices_now,
	rates_of,
	take_back,
)
from cetech_commerce_bridge.woocommerce.sender import (
	QUANTITY_PRICE,
	_lost,
	_not_at_store,
	_refused,
	_unreachable,
	choices_would_go_out_of_stock,
)
from cetech_commerce_bridge.woocommerce.stock import NEVER, last_changes

SWITCH = "send_quantity_prices"
CONFIRMED = "quantity_prices_are_prices"
# B2BKing's name for everyone who buys without a wholesale group.
EVERYONE = "b2c"
FIELD_SHAPE = re.compile(r"^b2bking_product_pricetiers_group_(b2c|[1-9]\d{0,9})$")
# "5:320.00;21:310.00;": whole quantities, prices above nought with two figures after the point.
TIERS_SHAPE = re.compile(r"^(?:[1-9]\d{0,8}:\d{1,10}\.\d{2};){1,50}$")


# From ERPNext to the send list
# -----------------------------


def queue_due_stores():
	"""Scheduler, hourly: put changed quantity prices on the send list for every store that asks."""
	for store in stores({SWITCH: 1}):
		try:
			round_notes.afresh_after_a_clash(queue_quantity_prices, store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: quantity prices for {store}")


@frappe.whitelist(methods=["POST"])
def send_quantity_prices_now(store):
	"""Work out the quantity prices of one store now. Returns what was found."""
	_check_manager()
	if not frappe.db.get_value(CONNECTION, store, SWITCH):
		frappe.throw(
			_("Tick Send Quantity Prices to This Store on the connection first."), frappe.ValidationError
		)
	return queue_quantity_prices(store)


def queue_quantity_prices(store, commit=True):
	"""Put each product's quantity prices that changed on the send list. Returns counts of what was found."""
	counts = {
		"products": 0,
		"listed": 0,
		"unchanged": 0,
		"ended": 0,
		"packs": 0,
		"no_price": 0,
		"rules_left_out": 0,
		"dearer_for_more": 0,
		"taken_back": 0,
	}
	if problem := _problem(store):
		note = _("Taken back, as nothing is worked out for this store now. {0}").format(problem)
		counts["taken_back"] = take_back(store, QUANTITY_PRICE, note=note, ends_too=True)
		_note(store, problem + _taken_back_words(counts), commit)
		return counts

	company = price_lines.store_company(store)
	currency = price_lines.store_currency(store)
	records = [record for record in price_records(store) if record["item"]]
	items = {record["item"] for record in records}
	with_rules, names = _items_with_rules(items), names_of(items)
	valid = set()
	for who, customer_group, price_list, vat in _buyers(store, currency):
		field = TIERS_FIELD.format(who)
		keys = {record["key"]: _key(record, who) for record in records}
		last = last_changes(store, set(keys.values()), QUANTITY_PRICE)
		rates = rates_of(with_rules, price_list)
		for record in records:
			item, key = record["item"], keys[record["key"]]
			before = last.get(key, NEVER)
			tiers = ""
			if item in with_rules:
				if flt(record["pack"]) not in (0, 1) or record.get("unit"):
					counts["packs"] += 1
				else:
					tiers = _tiers(
						item, rates.get(item), price_list, currency, company, customer_group, vat, counts
					)
			ends = None
			if not tiers:
				if not before.payload:
					continue
				if before.payload.get("tiers"):
					ends = _last_sent(store, key)
					if not ends:
						# It never went: what still waits is taken back below.
						continue
			valid.add(key)
			if tiers:
				counts["products"] += 1
			if before.payload and (before.payload.get("tiers") or "") == tiers:
				counts["unchanged"] += 1 if tiers else 0
				continue
			enqueue_change(
				external_instance=store,
				operation=QUANTITY_PRICE,
				business_key=key,
				payload={
					"path": record["path"],
					"field": field,
					"tiers": tiers,
					"ends": ends,
					"item": item,
					"price_list": price_list,
				},
				title=_title(called(record, names), tiers),
				revision=before.revision + 1,
			)
			counts["listed" if tiers else "ended"] += 1
	counts["taken_back"] = take_back(
		store,
		QUANTITY_PRICE,
		keep=valid,
		ends_too=True,
		note=_(
			"Taken back: when quantity prices were worked out again, ERPNext had none to send for this product and these customers, so this change is not sent."
		),
	)
	_note(store, _found_words(counts) + _taken_back_words(counts), commit)
	return counts


def _problem(store):
	"""Why no quantity price can be worked out for this store now, or None."""
	if problem := no_prices_now(store):
		return problem
	price_list = store_values(store, "store_price_list")
	if not price_list:
		return _("No price list is chosen for the store's prices, so no quantity price was worked out.")
	currency = price_lines.store_currency(store)
	if not currency:
		return _(
			"The store's currency is not known yet, so no quantity price was worked out. Press Test the connection first."
		)
	if (listed := price_lines.list_currency(price_list)) != currency:
		return _(
			"The price list {0} is in {1}, but the store sells in {2}. No quantity price was worked out."
		).format(price_list, listed, currency)
	return None


def _buyers(store, currency):
	"""``(B2BKing's group, ERPNext's Customer Group, price list, VAT to add)``: everyone first."""
	yield EVERYONE, None, store_values(store, "store_price_list"), 0
	vat = group_price_vat(store)
	for number, row in sorted(groups_of(store).items()):
		if row.at_store and row.customer_group and row.price_list:
			if price_lines.list_currency(row.price_list) == currency:
				yield str(number), row.customer_group, row.price_list, vat


def _items_with_rules(items):
	"""Those of ``items`` that a selling Pricing Rule names, whatever it says: the few to work out."""
	if not items:
		return set()
	return items & set(
		frappe.db.sql_list(
			"""select distinct code.item_code
			from `tabPricing Rule Item Code` code
			join `tabPricing Rule` rule on rule.name = code.parent and code.parenttype = 'Pricing Rule'
			where rule.selling = 1 and rule.disable = 0"""
		)
	)


def _tiers(item, price, price_list, currency, company, customer_group, vat, counts):
	"""An Item's quantity prices as B2BKing writes them, or "" when ERPNext has none to send."""
	if not flt(price) > 0:
		counts["no_price"] += 1
		return ""
	steps, left_out = quantity_steps(item, price, price_list, currency, company, customer_group)
	counts["rules_left_out"] += left_out
	if not steps:
		return ""
	if dearer_for_more(steps):
		counts["dearer_for_more"] += 1
	return as_b2bking_writes(steps, price, vat)


def as_b2bking_writes(steps, price, vat=0):
	"""``quantity_steps`` as "quantity:price;quantity:price;". A gap between two steps goes at the price of
	one, because a B2BKing tier runs to where the next one starts; the last step has no end there."""
	parts = []
	for number, step in enumerate(steps):
		parts.append((step["min_quantity"], step["amount"]))
		following = steps[number + 1]["min_quantity"] if number + 1 < len(steps) else None
		if following and step["max_quantity"] and step["max_quantity"] + 1 < following:
			parts.append((step["max_quantity"] + 1, price))
	return "".join(f"{quantity}:{with_vat(f'{flt(amount):.2f}', vat)};" for quantity, amount in parts)


def _key(record, who):
	return record["key"].replace("stock:", f"quantity-price:{who}:", 1)


def _last_sent(store, key):
	"""The quantity prices of this product that the shop took last, or None."""
	payload = frappe.db.get_value(
		CHANGE,
		{"external_instance": store, "operation": QUANTITY_PRICE, "business_key": key, "status": SENT},
		"payload",
		order_by="revision desc, creation desc",
	)
	return (frappe.parse_json(payload).get("tiers") or None) if payload else None


def _title(product, tiers):
	if not tiers:
		return _("{0}: no quantity prices any more").format(product)[:140]
	return _("Quantity prices {0}: {1}").format(product, tiers)[:140]


def _found_words(counts):
	text = _("Products with quantity prices: {0}. Put on the send list: {1}. Unchanged: {2}.").format(
		counts["products"], counts["listed"], counts["unchanged"]
	)
	for key, words in (
		("ended", _("Without quantity prices from now on: {0}.")),
		("no_price", _("Left out, as the product has no price of one in the price list: {0}.")),
		("packs", _("Left out, as they are sold as a pack of several: {0}.")),
		(
			"rules_left_out",
			_(
				"Pricing Rules that a price step cannot say, so they were left out: {0} (one without the store's price list, in another unit or currency, not below the price of one, or with a condition)."
			),
		),
		(
			"dearer_for_more",
			_(
				"Products where a larger quantity costs more each than a smaller one: {0}. Give the earlier Pricing Rule its last quantity."
			),
		),
	):
		if counts[key]:
			text += " " + words.format(counts[key])
	return text


def _taken_back_words(counts):
	if not counts["taken_back"]:
		return ""
	return " " + _("Waiting quantity prices taken back: {0}.").format(counts["taken_back"])


def _note(store, text, commit):
	values = {"last_quantity_prices_on": now_datetime(), "last_quantity_prices_note": text}
	round_notes.write(store, values, commit)


# The Store Connection
# --------------------


def check_connection(connection):
	"""Store Connection, before saving: nothing goes before a person said that the figures are prices."""
	if not connection.get(SWITCH):
		return
	if not connection.get(CONFIRMED):
		frappe.throw(
			_(
				"Before quantity prices are sent, somebody has to look in the shop: under B2BKing, Settings, Tiered Pricing, the box Enter % Instead of Prices has to be off. Then tick B2BKing Takes Them as Prices. With that setting on, the shop would read 320.00 as 320% off."
			),
			frappe.ValidationError,
		)
	if not (connection.get("store_price_list") or connection.get("market")):
		frappe.throw(
			_("Quantity prices need the Price List for the store's prices: choose it first."),
			frappe.ValidationError,
		)


def take_back_when_unticked(connection):
	"""Store Connection, on save: unticking the box takes back the quantity prices still waiting."""
	if connection.get(SWITCH) or not connection.has_value_changed(SWITCH):
		return 0
	if connection.get_doc_before_save() is None:
		return 0
	return take_back(
		connection.external_instance,
		QUANTITY_PRICE,
		ends_too=True,
		note=_(
			"Taken back: Send Quantity Prices to This Store was unticked on the Store Connection before this change went to the store."
		),
	)


# To the store
# ------------


def send(writer, payload):
	"""The sender's part for ``price.tiers.save``: one product's quantity prices for one kind of customer,
	in B2BKing's field for them. Nothing else. Only for a product the store has."""
	path = str(payload.get("path") or "")
	field = str(payload.get("field") or "")
	tiers = str(payload.get("tiers") or "")
	ends = str(payload.get("ends") or "")
	if (
		not path.startswith("products/")
		or ".." in path
		or not FIELD_SHAPE.match(field)
		or not (TIERS_SHAPE.match(tiers) if tiers else TIERS_SHAPE.match(ends))
		or not _rising(tiers)
	):
		return SendResult(
			OUTCOME_REFUSED,
			error_code="bad_quantity_prices",
			message="The quantity prices are not written as the store takes them (whole quantities, lowest first, each with a price above nought), so they were not sent. Check the Pricing Rules on the item.",
		)
	if held := choices_would_go_out_of_stock(writer, path):
		return held
	number = path.rsplit("/", 1)[-1]
	try:
		if not tiers:
			shown = field_value(writer.get(path, {"_fields": "id,meta_data"}).data, field)
			if not parse_tiers(shown):
				return _done(
					number, "The store shows no quantity prices for this product, so nothing was changed."
				)
			if parse_tiers(shown) != parse_tiers(ends):
				return _done(
					number,
					f"Nothing was changed: the store shows {shown}, and the store app had sent {ends}. Quantity prices set at the store are left as they are.",
				)
		answer = writer.change(path, {"meta_data": [{"key": field, "value": tiers}]})
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return _lost(exc)
	except StoreRefused as exc:
		if _not_at_store(exc):
			return SendResult(
				OUTCOME_REFUSED,
				error_code="not_at_store",
				message=f"The store has no product at {path} any more. Check the store number the PIM keeps.",
			)
		return _refused(exc, sent=True)
	shown = field_value(answer.data, field) if isinstance(answer.data, dict) else None
	if parse_tiers(shown) != parse_tiers(tiers):
		return _done(number, f"Quantity prices {tiers or 'taken away'} sent; the store shows {shown}.")
	return _done(
		number,
		f"The store shows the quantity prices {tiers}"
		if tiers
		else "The store shows no quantity prices any more.",
	)


def _rising(tiers):
	quantities = [int(part.split(":", 1)[0]) for part in tiers.split(";") if part]
	prices = [float(part.split(":", 1)[1]) for part in tiers.split(";") if part]
	return quantities == sorted(set(quantities)) and all(price > 0 for price in prices)


def _done(number, message):
	return SendResult(OUTCOME_SENT, external_reference=number, message=message)
