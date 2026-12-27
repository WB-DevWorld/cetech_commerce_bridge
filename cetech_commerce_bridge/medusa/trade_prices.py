# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Trade prices for business customers, from ERPNext to a Medusa store (docs/TRADE_PRICES.md).

CETECH's sales team approves a business in ERPNext by putting its Customer in a Customer Group of
the trade groups (CETECH-ERPNext issue 129; Bridge issue 92, parts T2 and T3). For each group named
under Trade Groups on the connection, the store gets one price list of type override, for that one
Medusa customer group only, which the store app makes the first time. Customers of the group then pay
these prices; everyone else pays the price everyone pays.

Off until a System Manager ticks Send Trade Prices to This Store; and, as for everything sent,
nothing leaves until the store is Live, its key is Read and Write and Sending to This Store Is Allowed
is ticked. Medusa's team must also let the key reach the addresses for customer groups and price
lists (CETECH_Medusa issue 64): until then the store answers 401 or 403 and the change stops for a
person.

- **What a group's price is.** The item's price in the group's price list (as for WooCommerce, in the
  item's own unit, valid today), with the company's VAT, NHIL and GETFund added when the list is
  written before VAT, because the shop shows every price with tax. The group's quantity prices are its
  own selling Pricing Rules on the item, read as for everyone's (``quantity_prices.quantity_steps``),
  with the tax added the same way.
- **Never above the price everyone pays.** At every quantity where either price changes, the group's
  price with tax is held against everyone's (the store's price list and its quantity prices for
  everyone). An item whose group price is above it anywhere gets no group price at all, so the group
  pays what everyone pays, and it is listed on the row's Last Working-Out for a person to put right.
  Medusa charges an override list's price even where it is higher, so this check is what keeps a trade
  customer from paying more.
- **Packs** of several units get no group price: ERPNext's rules count single units.
- **What goes.** One change for each group, with every price the list should hold. The store app
  reads what the list holds and adds, changes and takes off prices to match, in one request, so a
  price removed in ERPNext is taken off at the store. Take These Prices Off the Store empties the list.
- **One currency**: the store price list's. A group's list in another currency is left out and said.
"""

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.amounts import in_currency
from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.medusa.client import (
	CONNECTION,
	AnswerLost,
	MedusaClient,
	NoKey,
	StoreRefused,
	StoreUnreachable,
	no_key_words,
	why_unreachable,
)
from cetech_commerce_bridge.medusa.quantity_prices import quantity_steps
from cetech_commerce_bridge.medusa.stock import erpnext_item
from cetech_commerce_bridge.medusa.tax_lines import last_body, next_revision
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.store_kinds import MEDUSA, stores
from cetech_commerce_bridge.woocommerce.prices import store_price

TRADE_PRICES = "trade.prices.save"
TRADE_GROUP = "Bridge Medusa Trade Group"
MANAGER_ROLES = frozenset({"System Manager"})
# How many items held back are named on a row; the rest are counted.
MOST_NAMED = 20


def queue_due_stores():
	"""Scheduler, hourly: put each trade group's prices on the send list for every Medusa store that asks."""
	for store in stores({"send_trade_prices": 1}, kind=MEDUSA):
		try:
			queue_trade_prices(store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: Medusa trade prices for {store}")


@frappe.whitelist()
def send_trade_prices_now(store):
	"""The button: work the trade prices out now. Returns the counts."""
	_check_manager()
	if not frappe.db.get_value(CONNECTION, store, "send_trade_prices"):
		frappe.throw(_("Tick Send Trade Prices to This Store first."))
	return queue_trade_prices(store)


@frappe.whitelist()
def preview_trade_prices(store, client=None):
	"""What each trade group would get, worked out now and sent nowhere: for the staging trial.

	Reads the store's products (a reading only) and ERPNext; writes nothing, lists nothing and works
	with Send Trade Prices ticked or not. Returns ``{currency, vat_percent, groups: [{customer_group,
	price_list, prices, held_back, lines}]}``, each line with its SKU, quantities and amount.
	"""
	_check_manager()
	public_list = store_values(store, "store_price_list")
	company = store_values(store, "order_company")
	currency = frappe.db.get_value("Price List", public_list, "currency") if public_list else None
	if not public_list or not currency:
		frappe.throw(
			_("No price list is chosen for this store, so there is no price to hold a group's against.")
		)
	groups = frappe.get_all(
		TRADE_GROUP,
		filters={"parent": store, "parenttype": CONNECTION, "parentfield": "trade_groups"},
		fields=["name", "customer_group", "price_list", "prices_include_vat", "take_off_store"],
		order_by="idx",
	)
	if any(_tax_unknown(group, company) for group in groups):
		frappe.throw(_tax_unknown_words())
	variants = _store_variants(client or MedusaClient(store))
	sku_of = {variant["id"]: variant["sku"] for variant in variants}
	vat = vat_percent(company)
	everyone, found = {}, []
	for group in groups:
		prices, held = group_prices(
			variants, group, public_list, currency, company, 0 if group.prices_include_vat else vat, everyone
		)
		found.append(
			{
				"customer_group": group.customer_group,
				"price_list": group.price_list,
				"taken_off": bool(group.take_off_store),
				"prices": len(prices),
				"held_back": held,
				"lines": [
					{
						"sku": sku_of.get(line["variant_id"]),
						"min_quantity": line["min_quantity"],
						"max_quantity": line["max_quantity"],
						"amount": line["amount"],
					}
					for line in prices
				],
			}
		)
	return {"currency": currency, "vat_percent": vat, "variants": len(variants), "groups": found}


def queue_trade_prices(store, client=None, commit=True):
	"""Work out every trade group's prices for one store and list those that changed. Returns counts."""
	counts = frappe._dict(groups=0, listed=0, unchanged=0, prices=0, held_back=0, left_out_groups=0)
	if not frappe.db.get_value(CONNECTION, store, "send_trade_prices"):
		return counts
	groups = frappe.get_all(
		TRADE_GROUP,
		filters={"parent": store, "parenttype": CONNECTION, "parentfield": "trade_groups"},
		fields=["name", "customer_group", "price_list", "prices_include_vat", "take_off_store"],
		order_by="idx",
	)
	if not groups:
		_note(store, _("No trade group is named under Trade Groups."), commit)
		return counts
	public_list = store_values(store, "store_price_list")
	company = store_values(store, "order_company")
	currency = frappe.db.get_value("Price List", public_list, "currency") if public_list else None
	if not public_list or not currency:
		_note(
			store,
			_("No price list is chosen for this store, so there is no price to hold a group's against."),
			commit,
		)
		return counts
	try:
		variants = _store_variants(client or MedusaClient(store))
	except NoKey:
		_note(store, no_key_words(), commit)
		return counts
	except StoreUnreachable as exc:
		_note(store, _("The store could not be reached: {0}.").format(why_unreachable(exc)), commit)
		return counts
	except StoreRefused as exc:
		_note(store, _("The store refused the reading ({0}).").format(exc), commit)
		return counts
	vat = vat_percent(company)
	everyone = {}
	words = []
	for group in groups:
		counts.groups += 1
		if group.take_off_store:
			prices, held, note = [], [], _("Taken off the store: its customers pay what everyone pays.")
		elif frappe.db.get_value("Price List", group.price_list, "currency") != currency:
			counts.left_out_groups += 1
			_row_note(
				group.name,
				_("{0} is not in {1}, the store's currency: nothing was sent.").format(
					group.price_list, currency
				),
			)
			words.append(_("{0}: price list in another currency.").format(group.customer_group))
			continue
		elif _tax_unknown(group, company):
			counts.left_out_groups += 1
			_row_note(group.name, _tax_unknown_words())
			words.append(_("{0}: nothing was sent, the VAT is not known.").format(group.customer_group))
			continue
		else:
			prices, held = group_prices(
				variants,
				group,
				public_list,
				currency,
				company,
				0 if group.prices_include_vat else vat,
				everyone,
			)
			note = _held_words(held, len(prices))
		counts.prices += len(prices)
		counts.held_back += len(held)
		_row_note(group.name, note)
		key = f"trade:{group.customer_group}"
		body = {
			"row": group.name,
			"customer_group": group.customer_group,
			"currency_code": currency.lower(),
			"prices": prices,
		}
		if last_body(store, key, TRADE_PRICES) == body:
			counts.unchanged += 1
			continue
		enqueue_change(
			external_instance=store,
			operation=TRADE_PRICES,
			business_key=key,
			payload=body,
			title=_("Trade prices for {0}: {1}").format(group.customer_group, len(prices)),
			revision=next_revision(store, key, TRADE_PRICES),
		)
		counts.listed += 1
		words.append(
			_("{0}: {1} prices, {2} items held back.").format(group.customer_group, len(prices), len(held))
		)
	_note(store, " ".join(words) or _("Nothing changed."), commit)
	return counts


def group_prices(variants, group, public_list, currency, company, vat, everyone=None):
	"""``(prices, held back)`` for one group: each price as a Medusa price list line with its variant,
	and each item held back as ``{item, sku, quantity, group, everyone}``."""
	everyone = {} if everyone is None else everyone
	prices, held = [], []
	for variant in variants:
		item = variant["item"]
		before = store_price(item, group.price_list)
		if before is None:
			continue
		steps, _left_out = quantity_steps(
			item, flt(before), group.price_list, currency, company, customer_group=group.customer_group
		)
		lines = [
			{
				"currency_code": currency.lower(),
				"amount": flt(before),
				"min_quantity": None,
				"max_quantity": None,
			}
		]
		lines += steps
		lines = [{**line, "amount": with_tax(line["amount"], vat, currency)} for line in lines]
		if item not in everyone:
			everyone[item] = _everyone_lines(item, public_list, currency, company)
		above = first_above(lines, everyone[item])
		if above:
			held.append({"item": item, "sku": variant["sku"], **above})
			continue
		prices += [{"variant_id": variant["id"], **line} for line in lines]
	return prices, held


def first_above(group_lines, everyone_lines):
	"""The first quantity at which the group would pay more than everyone, as ``{quantity, group, everyone}``,
	or None. A variant with no price for everyone is left alone: there is nothing to hold it against."""
	if not everyone_lines:
		return None
	quantities = sorted(
		{1}
		| {line["min_quantity"] or 1 for line in group_lines + everyone_lines}
		| {line["max_quantity"] + 1 for line in group_lines + everyone_lines if line["max_quantity"]}
	)
	for quantity in quantities:
		theirs, ours = price_at(everyone_lines, quantity), price_at(group_lines, quantity)
		if theirs is not None and ours is not None and ours > theirs:
			return {"quantity": quantity, "group": ours, "everyone": theirs}
	return None


def price_at(lines, quantity):
	"""What Medusa charges for one at this quantity: the lowest line whose quantities hold it."""
	holding = [
		flt(line["amount"])
		for line in lines
		if (line["min_quantity"] or 1) <= quantity
		and (not line["max_quantity"] or quantity <= line["max_quantity"])
	]
	return min(holding) if holding else None


def _tax_unknown(group, company):
	"""A list before VAT, and no company whose VAT could be added. Sent as it is, the shop would charge the
	price without its tax (found with a real Medusa, 27 Dec 2026)."""
	return not group.take_off_store and not group.prices_include_vat and not company


def _tax_unknown_words():
	return _(
		"The prices in this list are before VAT, and the store has no Company for Orders, so the VAT to add is not known. Nothing was sent. Choose the company on the Store Connection."
	)


def vat_percent(company):
	"""The tax added to a before-VAT price: the "On Net Total" rows of the company's default sales template
	(VAT 15 + NHIL 2.5 + GETFund 2.5 = 20 in Ghana). 0 for a company whose VAT is switched off."""
	if not company:
		return 0
	template = frappe.db.get_value(
		"Sales Taxes and Charges Template", {"company": company, "is_default": 1, "disabled": 0}, "name"
	)
	if not template:
		return 0
	rows = frappe.get_all(
		"Sales Taxes and Charges",
		filters={"parent": template, "parenttype": "Sales Taxes and Charges Template"},
		fields=["charge_type", "rate", "included_in_print_rate"],
	)
	return sum(flt(r.rate) for r in rows if r.charge_type == "On Net Total" and not r.included_in_print_rate)


def with_tax(amount, percent, currency):
	return in_currency(flt(amount) * (1 + flt(percent) / 100), currency)


def _everyone_lines(item, public_list, currency, company):
	price = store_price(item, public_list)
	if price is None:
		return []
	steps, _left_out = quantity_steps(item, flt(price), public_list, currency, company)
	return [
		{"currency_code": currency.lower(), "amount": flt(price), "min_quantity": None, "max_quantity": None},
		*steps,
	]


def _store_variants(client):
	"""The store's single-unit variants that stand for an ERPNext Item: ``[{id, sku, item}]``."""
	found = []
	for product in client.all_pages(
		"products", "products", {"fields": "id,*variants,*variants.inventory_items"}
	):
		for variant in product.get("variants") or []:
			links = variant.get("inventory_items") or []
			if any(flt(link.get("required_quantity") or 1) != 1 for link in links):
				continue
			item = erpnext_item(variant.get("sku"))
			if item and variant.get("id"):
				found.append({"id": variant["id"], "sku": variant["sku"], "item": item})
	return found


def _held_words(held, count):
	if not held:
		return _("{0} prices worked out; none is above the price everyone pays.").format(count)
	named = "; ".join(
		_("{0} at {1}: {2} against {3} for everyone").format(
			row["item"], row["quantity"], row["group"], row["everyone"]
		)
		for row in held[:MOST_NAMED]
	)
	more = _(" and {0} more").format(len(held) - MOST_NAMED) if len(held) > MOST_NAMED else ""
	return _(
		"{0} prices worked out. Held back, because the group would pay more than everyone (the group pays what everyone pays until the price list is put right): {1}{2}."
	).format(count, named, more)


def _row_note(row, text):
	frappe.db.set_value(TRADE_GROUP, row, "last_note", text[:2000], update_modified=False)


def _note(store, text, commit):
	round_notes.write(
		store, {"last_trade_prices_on": now_datetime(), "last_trade_prices_note": text[:2000]}, commit
	)


def _check_manager():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a System Manager."), frappe.PermissionError)


# Sending (from medusa/sender.py)
# -------------------------------


def send_trade_prices(writer, payload):
	"""Make the group and its price list at the store the first time, then match the list's prices to
	``payload["prices"]`` in one request. Keeps the store's numbers for them on the trade group's row."""
	from cetech_commerce_bridge.medusa.sender import BUSY, UNSURE
	from cetech_commerce_bridge.sending import (
		OUTCOME_FAILED,
		OUTCOME_NOT_CONFIRMED,
		OUTCOME_REFUSED,
		OUTCOME_SENT,
	)
	from cetech_commerce_bridge.sending.senders import SendResult

	row = payload.get("row")
	ids = frappe.db.get_value(
		TRADE_GROUP, row, ["medusa_customer_group_id", "medusa_price_list_id"], as_dict=True
	)
	if not ids:
		return SendResult(
			OUTCOME_REFUSED,
			error_code="no_trade_group",
			message="The trade group's row is not on the connection any more, so nothing was sent.",
		)
	group = payload.get("customer_group")
	if not payload.get("prices") and not ids.medusa_price_list_id:
		return SendResult(
			OUTCOME_SENT,
			message=f"The store holds no trade prices for {group}: there was nothing to take off.",
			nothing_told=True,
		)
	making = None
	try:
		if not ids.medusa_customer_group_id:
			making = "group"
			ids.medusa_customer_group_id = writer.create_customer_group(
				group, {"cetech_customer_group": group, "source": "ERPNext"}
			)
			if not ids.medusa_customer_group_id:
				raise AnswerShort
			frappe.db.set_value(
				TRADE_GROUP,
				row,
				"medusa_customer_group_id",
				ids.medusa_customer_group_id,
				update_modified=False,
			)
		if not ids.medusa_price_list_id:
			making = "price list"
			ids.medusa_price_list_id = writer.create_price_list(
				f"Trade: {group}",
				f"Prices for business customers in ERPNext's Customer Group {group}. Kept by the Commerce Bridge: change them in ERPNext.",
				ids.medusa_customer_group_id,
				{"cetech_customer_group": group, "source": "ERPNext"},
			)
			if not ids.medusa_price_list_id:
				raise AnswerShort
			frappe.db.set_value(
				TRADE_GROUP, row, "medusa_price_list_id", ids.medusa_price_list_id, update_modified=False
			)
		making = None
		create, update, delete = price_changes(
			writer.price_list_prices(ids.medusa_price_list_id), payload.get("prices") or []
		)
		if create or update or delete:
			writer.change_price_list_prices(ids.medusa_price_list_id, create, update, delete)
		held = price_changes(writer.price_list_prices(ids.medusa_price_list_id), payload.get("prices") or [])
	except AnswerShort:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="not_shown",
			message=f"The store made the {making} for {group}, and its answer does not give its number. Look for it in Medusa and type its number on the trade group's row before going on.",
		)
	except ValueError as exc:
		return SendResult(
			OUTCOME_REFUSED, error_code="bad_trade_prices", message=f"The trade prices were not sent: {exc}."
		)
	except (StoreUnreachable, AnswerLost) as exc:
		if making:
			# The store may have made it: another try could make a second one.
			return SendResult(
				OUTCOME_NOT_CONFIRMED,
				error_code="unreachable",
				message=f"The answer was lost while the store made the {making} for {group} ({exc}). Look in Medusa: if it is there, type its number on the trade group's row; then Try again now.",
			)
		# Matching the prices again changes nothing that already matches: trying again is safe.
		return SendResult(
			OUTCOME_FAILED,
			error_code="unreachable",
			message=f"The store could not be reached, or its answer was lost ({exc}). Tried again later.",
			retry_after_seconds=120,
		)
	except StoreRefused as exc:
		status = exc.status or 0
		if status in BUSY or (status in UNSURE and not making):
			return SendResult(
				OUTCOME_FAILED,
				error_code=f"http_{status}",
				message=f"The store was busy or broke: {exc}. Tried again later.",
				retry_after_seconds=120,
			)
		words = f"The store said no: {exc}."
		if status in (401, 403):
			words = f"The store did not accept the key for trade prices ({exc}). Either the key may not yet make customer groups and price lists (CETECH_Medusa issue 64), or the group or price list numbered on the trade group's row was not made by the Bridge: Medusa lets the key reach only those it made, marked commerce_bridge in their metadata. A number typed by hand needs that mark added in Medusa by the shop's administrator first."
		return SendResult(OUTCOME_REFUSED, error_code=f"http_{status}", message=words)
	if any(held):
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="not_shown",
			message="The trade prices went out, and the price list at the store does not hold them all. Look at it in Medusa before going on.",
		)
	return SendResult(
		OUTCOME_SENT,
		external_reference=f"price-list:{ids.medusa_price_list_id}",
		message=f"The store's price list for {group} holds {len(payload.get('prices') or [])} prices.",
	)


class AnswerShort(Exception):
	"""The store made something and did not say its number."""


def price_changes(there, wanted):
	"""``(create, update, delete)`` that make a price list hold ``wanted``: a line is the same price when its
	variant, currency and quantities are; only its amount is then changed."""

	def key(line):
		return (
			line.get("variant_id"),
			str(line.get("currency_code") or "").lower(),
			int(line.get("min_quantity") or 0) or None,
			int(line.get("max_quantity") or 0) or None,
		)

	have = {}
	delete = []
	for line in there:
		if key(line) in have:
			delete.append(line["id"])
		else:
			have[key(line)] = line
	create, update = [], []
	for line in wanted:
		found = have.pop(key(line), None)
		if found is None:
			create.append(dict(line))
		elif flt(found.get("amount"), 2) != flt(line["amount"], 2):
			update.append({"id": found["id"], **line})
	delete += [line["id"] for line in have.values()]
	return create, update, delete
