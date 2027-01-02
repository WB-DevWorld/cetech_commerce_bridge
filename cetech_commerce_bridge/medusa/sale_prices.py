# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Sale prices, from ERPNext to a Medusa store: what a product cost and what it costs now.

The sales are the item prices in the connection's **Price List for Sale Prices** (Frank's choice of
23 Nov 2026, "a second price list"), read as for WooCommerce (``woocommerce/prices.py``, ``store_sale``):
the one that runs today, else the next to start. At Medusa each shop and pair of dates is one price list
of type ``sale`` with those dates and one rule, the shop's sales channel. Medusa then answers ``calculated_price`` with
``original_amount`` (was), ``calculated_amount`` (now) and ``price_list_type`` "sale", and charges the
lower of the sale price and the normal one, quantity prices included.

Off until a System Manager ticks **Send Sale Prices to This Store**, and **Sale Prices** on a shop's line
under Sales Channel for Each Medusa Sales Channel. Nothing leaves until sending to the store is
allowed. Medusa's team must also let the key make such a list, and have product pages look at the sales
channel, or a page shows the normal price and only the basket the sale (CETECH_Medusa issue 64).

- **Shop by shop.** A list without a rule would lower the price in every shop of the server, so each list
  names one sales channel. The storefront asked for one price for each variant and no quantity steps.
- **Trade customers** pay the lower of their group's price and the sale: where two lists have the same
  number of rules, Medusa 2.24.0 takes the lowest price. Keep it one rule on each.
- **Left out**, and said in the note: a sale without a first or a last day, which Medusa's team refuses; one
  not below the normal price; one below the item's price floor
  in the PIM that no approved Price Floor Exception allows on its first day (or today).
- **Packs** of several units cost the sale price times their units.
- **One currency**, the store price list's. A shop where Who Sells in Each Shop has another price list in
  that currency gets no sale: it would lower that price too.
- **The last day** goes on the variant too, with the product (``medusa/products.py``): ``cetech_sale_ends``, for
  the shop to show while the price is a sale; null when there is none. ``calculated_price`` does not say it.
- **Taken off.** A sale no longer in ERPNext, or whose shop lost its tick, leaves the list at the store
  with the next run. A list whose last day has passed is over at Medusa by itself and is left there.
  Unticking Send Sale Prices only stops the work: untick the shops' lines first to take the sales off.
- The hours: a sale starts and ends with the day of the ERPNext site. Work is done every hour, so a sale
  that follows another on the same item may start up to an hour late.
"""

from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.utils import cint, flt, get_system_timezone, getdate, now_datetime, nowdate

from cetech_commerce_bridge import round_notes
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
from cetech_commerce_bridge.medusa.packs import sold_item
from cetech_commerce_bridge.medusa.sellers import seller_lines
from cetech_commerce_bridge.medusa.tax_lines import last_body, next_revision
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.store_kinds import MEDUSA, stores
from cetech_commerce_bridge.woocommerce.prices import store_price, store_sale

SALE_PRICES = "sale.prices.save"
SWITCH = "send_sale_prices"
# A variant's metadata: the last moment of its sale, or null.
SALE_ENDS = "cetech_sale_ends"
SALE = "Bridge Medusa Sale"
CHANNEL_ROW = "Bridge Medusa Channel"
FLOOR = "Price Floor"
FLOOR_EXCEPTION = "Price Floor Exception"
MANAGER_ROLES = frozenset({"System Manager"})
MOST_NAMED = 20


def queue_due_stores():
	"""Scheduler, hourly: put changed sales on the send list for every Medusa store that asks."""
	for store in stores({SWITCH: 1}, kind=MEDUSA):
		try:
			queue_sale_prices(store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: Medusa sale prices for {store}")


@frappe.whitelist(methods=["POST"])
def send_sale_prices_now(store):
	"""The button: work the sale prices out now. Returns the counts."""
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a System Manager."), frappe.PermissionError)
	if not frappe.db.get_value(CONNECTION, store, SWITCH):
		frappe.throw(_("Tick Send Sale Prices to This Store first."))
	return queue_sale_prices(store)


def queue_sale_prices(store, client=None, commit=True):
	"""Work out one store's sales and list the price lists that changed. Returns counts."""
	counts = frappe._dict(listed=0, unchanged=0, prices=0)
	if not frappe.db.get_value(CONNECTION, store, SWITCH):
		return counts
	setting = _setting(store)
	found = frappe._dict(sales={}, not_lower=[], below_floor=[], no_day=[])
	if not setting.problem:
		try:
			found = work_out(setting, _products(client or MedusaClient(store)))
		except NoKey:
			_note(store, no_key_words(), commit)
			return counts
		except StoreUnreachable as exc:
			_note(store, _("The store could not be reached: {0}.").format(why_unreachable(exc)), commit)
			return counts
		except StoreRefused as exc:
			_note(store, _("The store refused the reading ({0}).").format(exc), commit)
			return counts
	kept = {
		(row.medusa_sales_channel, str(row.starts_on or ""), str(row.ends_on or "")): row.name
		for row in frappe.get_all(
			SALE,
			filters={"external_instance": store},
			fields=["name", "medusa_sales_channel", "starts_on", "ends_on"],
		)
	}
	today = str(getdate(nowdate()))
	# A list whose sale is gone from ERPNext is emptied; one that has ended is over at Medusa by itself.
	gone = [key for key in kept if key not in found.sales and (not key[2] or key[2] >= today)]
	for key in [*sorted(found.sales), *sorted(gone)]:
		channel, *dates = key
		prices = found.sales.get(key) or []
		counts.prices += len(prices)
		row = kept.get(key) or _keep(store, channel, dates)
		body = {
			"sale": row,
			"sales_channel": channel,
			"starts_at": _moment(dates[0], time.min),
			"ends_at": _moment(dates[1], time(23, 59, 59)),
			"prices": prices,
		}
		if last_body(store, f"sale:{row}", SALE_PRICES) == body:
			counts.unchanged += 1
			continue
		enqueue_change(
			external_instance=store,
			operation=SALE_PRICES,
			business_key=f"sale:{row}",
			payload=body,
			title=_("Sale {0}: {1} prices").format(_dates(dates), len(prices)),
			revision=next_revision(store, f"sale:{row}", SALE_PRICES),
		)
		counts.listed += 1
	_note(store, _words(setting, found, counts), commit)
	return counts


def work_out(setting, products):
	"""The sales of these Medusa products: ``{sales: {(sales channel, first day, last day): [price line]}, ...}``
	with the items left out and why."""
	found = frappe._dict(sales={}, not_lower=[], below_floor=[], no_day=[])
	for product in products:
		shops = {channel.get("id") for channel in product.get("sales_channels") or []} & setting.shops
		if not shops:
			continue
		for variant in product.get("variants") or []:
			item, units = sold_item(variant.get("sku"))
			sale = store_sale(item, setting.sale_list, units) if item and variant.get("id") else None
			if not sale:
				continue
			amount = flt(sale["sale_price"])
			normal = store_price(item, setting.price_list, units)
			if normal is None or amount >= flt(normal):
				found.not_lower.append(item)
				continue
			dates = tuple((sale[side] or "")[:10] for side in ("date_on_sale_from", "date_on_sale_to"))
			if not all(dates):
				found.no_day.append(item)
				continue
			day = max(getdate(dates[0]), getdate(nowdate()))
			if below_floor(item, setting, amount / units, day):
				found.below_floor.append(item)
				continue
			line = {
				"variant_id": variant["id"],
				"currency_code": setting.currency.lower(),
				"amount": amount,
				"min_quantity": None,
				"max_quantity": None,
			}
			for channel in shops:
				found.sales.setdefault((channel, *dates), []).append(line)
	for lines in found.sales.values():
		lines.sort(key=lambda line: line["variant_id"])
	return found


def setting_of(store):
	"""What this store's sales are worked out from, or None while Send Sale Prices is unticked."""
	return _setting(store) if frappe.db.get_value(CONNECTION, store, SWITCH) else None


def sale_ends(setting, channels, skus):
	"""``{SKU: the last moment of its sale}``, as the storefront shows it, for a product in these channels."""
	if setting.problem:
		return {}
	product = {
		"sales_channels": [{"id": channel} for channel in channels],
		"variants": [{"id": sku, "sku": sku} for sku in skus],
	}
	return {
		line["variant_id"]: _local(last, time(23, 59, 59)).isoformat()
		for (_channel, _first, last), lines in work_out(setting, [product]).sales.items()
		for line in lines
	}


def below_floor(item, setting, price, day):
	"""True when one unit's price, with tax, is below the item's floor in the PIM and no approved exception
	allows it on this day. The floor of either price list counts, else the floor of any sale.

	A list in another currency than its company's has its floor and its exceptions in its own currency (PIM
	D84), with the rate they were worked out at. An amount in one currency is never held against one in
	another: where there is no rate between them, the sale is left out, or the exception does not count."""
	lists = (setting.sale_list, setting.price_list)
	abroad = frappe.get_meta(FLOOR).has_field("exchange_rate")
	floors = frappe.get_all(
		FLOOR,
		filters={"item_code": item},
		fields=[
			"price_list",
			"floor_before_vat",
			*(("floor_price", "currency", "exchange_rate") if abroad else ()),
		],
	)
	mine = [row for row in floors if row.price_list in lists]
	rate = max((flt(row.get("exchange_rate")) for row in mine), default=0)
	if rate:
		limits = [flt(row.floor_price) for row in mine if flt(row.exchange_rate)]
	else:
		rows = mine or [row for row in floors if not row.price_list]
		if any(row.get("currency") and row.currency != setting.currency for row in rows):
			return True
		limits = [flt(row.floor_before_vat) for row in rows]
	before_vat = flt(price / (1 + setting.tax / 100), 2)
	if not limits or before_vat >= flt(max(limits), 2):
		return False
	for row in frappe.get_all(
		FLOOR_EXCEPTION,
		filters={
			"item_code": item,
			"docstatus": 1,
			"valid_from": ("<=", day),
			"valid_until": (">=", day),
		},
		fields=["price_list", "lowest_price"],
	):
		if row.price_list and row.price_list not in lists:
			continue
		# One for every list is written in the currency of the business.
		allowed = flt(row.lowest_price) / rate if rate and not row.price_list else flt(row.lowest_price)
		if before_vat >= flt(allowed, 2):
			return False
	return True


def _setting(store):
	"""What the sales of a store are worked out from, with ``problem``: why none can go, or None."""
	price_list, sale_list, company = store_values(
		store, ["store_price_list", "sale_price_list", "order_company"]
	)
	currency = frappe.db.get_value("Price List", price_list, "currency") if price_list else None
	ticked = {}
	for row in frappe.get_all(
		CHANNEL_ROW,
		filters={"parent": store, "parenttype": CONNECTION},
		fields=["medusa_sales_channel", "sale_prices"],
		order_by="idx asc",
	):
		ticked.setdefault((row.medusa_sales_channel or "").strip(), cint(row.sale_prices))
	setting = frappe._dict(
		price_list=price_list,
		sale_list=sale_list,
		currency=currency,
		shops={channel for channel, tick in ticked.items() if channel and tick},
		tax=_tax_inside(company),
		problem=None,
	)
	if not price_list or not sale_list:
		setting.problem = _(
			"Choose the Price List for the Store's Prices and the Price List for Sale Prices first."
		)
	elif frappe.db.get_value("Price List", sale_list, "currency") != currency:
		setting.problem = _("{0} and {1} are not in the same currency.").format(price_list, sale_list)
	elif not setting.shops:
		setting.problem = _(
			"Sale Prices is ticked on no shop's line under Sales Channel for Each Medusa Sales Channel."
		)
	elif frappe.db.get_value(CONNECTION, store, "several_sellers"):
		others = {
			line.channel
			for line in seller_lines(store)
			if line.currency == currency and line.price_list != price_list
		} & setting.shops
		if others:
			setting.shops -= others
			setting.left_shops = _(
				"No sale goes to {0}: another price list in {1} is used there under Who Sells in Each Shop, and a sale would lower its prices too."
			).format(", ".join(sorted(others)), currency)
	return setting


def _tax_inside(company):
	"""The percentage of tax inside a shop's price: the "On Net Total" rows of the company's default sales
	template, whether or not the template prints them inside the rate."""
	template = company and frappe.db.get_value(
		"Sales Taxes and Charges Template", {"company": company, "is_default": 1, "disabled": 0}, "name"
	)
	if not template:
		return 0
	return sum(
		flt(rate)
		for rate in frappe.get_all(
			"Sales Taxes and Charges",
			filters={
				"parent": template,
				"parenttype": "Sales Taxes and Charges Template",
				"charge_type": "On Net Total",
			},
			pluck="rate",
		)
	)


def _products(client):
	return client.all_pages("products", "products", {"fields": "id,*sales_channels,variants.id,variants.sku"})


def _keep(store, channel, dates):
	return (
		frappe.get_doc(
			{
				"doctype": SALE,
				"external_instance": store,
				"medusa_sales_channel": channel,
				"starts_on": dates[0] or None,
				"ends_on": dates[1] or None,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _local(day, hour):
	return datetime.combine(getdate(day), hour, tzinfo=ZoneInfo(get_system_timezone()))


def _moment(day, hour):
	"""A day of the site as the moment Medusa keeps, in UTC."""
	return _local(day, hour).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _dates(dates):
	return _("from {0} to {1}").format(*dates)


def _words(setting, found, counts):
	words = [
		setting.problem or setting.left_shops,
		_("Sale prices: {0}. Price lists put on the send list: {1}; unchanged: {2}.").format(
			counts.prices, counts.listed, counts.unchanged
		),
	]
	for items, why in (
		(found.not_lower, _("Left out, as not below the normal price: {0}.")),
		(found.no_day, _("Left out, as the sale has no Valid From or no Valid Upto: {0}.")),
		(
			found.below_floor,
			_(
				"Left out, as below the price floor: {0}. A Pricing Approver can allow one with a Price Floor Exception."
			),
		),
	):
		if items := sorted(set(items)):
			more = _(" and {0} more").format(len(items) - MOST_NAMED) if len(items) > MOST_NAMED else ""
			words.append(why.format(", ".join(items[:MOST_NAMED]) + more))
	return " ".join(word for word in words if word)


def _note(store, text, commit):
	round_notes.write(
		store, {"last_sale_prices_on": now_datetime(), "last_sale_prices_note": text[:2000]}, commit
	)


# Sending (from medusa/sender.py)
# -------------------------------


def send_sale_prices(writer, payload):
	"""Make the sale's price list at the store the first time, then match its prices in one request."""
	from cetech_commerce_bridge.medusa.sender import BUSY, UNSURE
	from cetech_commerce_bridge.medusa.trade_prices import price_changes
	from cetech_commerce_bridge.sending import (
		OUTCOME_FAILED,
		OUTCOME_NOT_CONFIRMED,
		OUTCOME_REFUSED,
		OUTCOME_SENT,
	)
	from cetech_commerce_bridge.sending.senders import SendResult

	name, wanted = payload.get("sale"), payload.get("prices") or []
	row = frappe.db.get_value(SALE, name, ["starts_on", "ends_on", "medusa_price_list_id"], as_dict=True)
	if not row:
		return SendResult(
			OUTCOME_REFUSED,
			error_code="no_sale",
			message="The Bridge Medusa Sale of this change is gone, so nothing was sent.",
		)
	number = row.medusa_price_list_id
	if not wanted and not number:
		return SendResult(
			OUTCOME_SENT,
			message="The store never had this sale: there was nothing to take off.",
			nothing_told=True,
		)
	made_it_there = f"Look in Medusa's price lists: if the sale is there, type its number on the Bridge Medusa Sale {name}; then Try again now."
	making = not number
	try:
		if making:
			number = writer.create_sale_list(
				f"Sale {_dates((str(row.starts_on or ''), str(row.ends_on or '')))}",
				"Sale prices from ERPNext. Kept by the Commerce Bridge: change them in ERPNext.",
				payload.get("starts_at"),
				payload.get("ends_at"),
				payload.get("sales_channel"),
				{"cetech_sale": name, "source": "ERPNext"},
			)
			if not number:
				return SendResult(
					OUTCOME_NOT_CONFIRMED,
					error_code="not_shown",
					message=f"The store made the sale's price list and its answer does not give the number. {made_it_there}",
				)
			frappe.db.set_value(SALE, name, "medusa_price_list_id", number)
			making = False
		create, update, delete = price_changes(writer.price_list_prices(number), wanted)
		if create or update or delete:
			writer.change_price_list_prices(number, create, update, delete)
			if any(price_changes(writer.price_list_prices(number), wanted)):
				return SendResult(
					OUTCOME_NOT_CONFIRMED,
					error_code="not_shown",
					message="The sale prices went out, and the price list at the store does not hold them all. Look at it in Medusa before going on.",
				)
	except ValueError as exc:
		return SendResult(
			OUTCOME_REFUSED, error_code="bad_sale_prices", message=f"The sale prices were not sent: {exc}."
		)
	except (StoreUnreachable, AnswerLost, StoreRefused) as exc:
		status = getattr(exc, "status", None) or 0
		if making and (isinstance(exc, AnswerLost) or status in UNSURE):
			# The store may have made it: another try could make a second one.
			return SendResult(
				OUTCOME_NOT_CONFIRMED,
				error_code="answer_lost",
				message=f"The answer was lost while the store made the sale's price list ({exc}). {made_it_there}",
			)
		if not isinstance(exc, StoreRefused) or status in BUSY or status in UNSURE:
			# Matching the prices again changes nothing that already matches: trying again is safe.
			return SendResult(
				OUTCOME_FAILED,
				error_code=f"http_{status}" if status else "unreachable",
				message=f"The store could not be reached or was busy ({exc}). Tried again later.",
				retry_after_seconds=120,
			)
		words = f"The store said no: {exc}."
		if status in (401, 403):
			words = f"The store did not accept the key for sale prices ({exc}). Medusa's team has to let it make a price list of type sale (CETECH_Medusa issue 64)."
		return SendResult(OUTCOME_REFUSED, error_code=f"http_{status}", message=words)
	return SendResult(
		OUTCOME_SENT,
		external_reference=f"price-list:{number}",
		message=f"The store's sale list holds {len(wanted)} prices.",
	)
