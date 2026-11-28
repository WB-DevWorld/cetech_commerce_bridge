# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Prices to the store: each product's normal price, from one ERPNext price list. Reads ERPNext only.

Frank's choice (20 Nov 2026), "one price list": the price list chosen on the store's connection
gives each product the store has its normal price (WooCommerce's `regular_price`). A pack offer
costs its quantity times the item's price. Wholesale prices stay at the store.

Every hour, for each store with Send Prices ticked, a price that differs from the last one put on
the send list goes on it (``price.regular.save``), and is sent like a product, behind the same
three locks. A product with no price in the list, or a price of nought, gets nothing: a store's
price is never emptied or set to nought by the store app. Nothing is changed in ERPNext.

Sale prices (Frank's choice of 23 Nov 2026, "a second price list"): when a Price List for Sale
Prices is chosen too, the item's price there that runs today, or else the next one to start,
becomes the store's sale price with its dates (Valid From and Valid Upto), as ``price.sale.save``.
Only a sale price lower than the normal one goes. When the list no longer holds a sale for a
product and the last sale the store app sent has not ended, the store is told to end it. A sale
price someone set at the store, and the store app never sent, is left as it is.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate, now_datetime, nowdate

from cetech_commerce_bridge.markets import market_problem, store_values
from cetech_commerce_bridge.sending import CHANGE, MANAGER_ROLES, WITHDRAWN_STATUSES
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.stock import store_records

PRICE = "price.regular.save"
SALE = "price.sale.save"
NO_SALE = {"sale_price": "", "date_on_sale_from": None, "date_on_sale_to": None}


def queue_due_stores():
	"""Scheduler, hourly: put changed prices on the send list for every store that asks."""
	for store in frappe.get_all(CONNECTION, filters={"send_prices": 1}, pluck="external_instance"):
		try:
			queue_prices(store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: prices for {store}")


@frappe.whitelist(methods=["POST"])
def send_prices_now(store):
	"""Work out the prices of one store now. Returns what was found."""
	_check_manager()
	if not frappe.db.get_value(CONNECTION, store, "send_prices"):
		frappe.throw(_("Tick Send Prices to This Store on the connection first."), frappe.ValidationError)
	return queue_prices(store)


def queue_prices(store, commit=True):
	"""Put each price that changed on the send list. Returns counts of what was found."""
	price_list, sale_list, store_currency = store_values(
		store, ["store_price_list", "sale_price_list", "store_currency"]
	)
	counts = {
		"products": 0,
		"listed": 0,
		"unchanged": 0,
		"no_item": 0,
		"no_price": 0,
		"sales_listed": 0,
		"sales_ended": 0,
		"sales_not_lower": 0,
	}
	if problem := market_problem(store):
		_note(store, problem, commit)
		return counts
	if not price_list:
		_note(store, _("No price list is chosen, so no price was worked out."), commit)
		return counts
	currency = frappe.db.get_value("Price List", price_list, "currency")
	if store_currency and currency and store_currency != currency:
		_note(
			store,
			_(
				"The price list {0} is in {1}, but the store sells in {2}. No price was worked out. Choose a price list in {2}."
			).format(price_list, currency, store_currency),
			commit,
		)
		return counts
	if sale_list and frappe.db.get_value("Price List", sale_list, "currency") != currency:
		# The connection refuses this when it is saved; a price list's currency can change later.
		sale_list = None
	for record in store_records(store):
		counts["products"] += 1
		if not record["item"]:
			counts["no_item"] += 1
			continue
		price = store_price(record["item"], price_list, record["pack"])
		if price is None:
			counts["no_price"] += 1
			continue
		if sale_list:
			_queue_sale(store, record, price, sale_list, counts)
		key = record["key"].replace("stock:", "price:", 1)
		if last_price(store, key) == price:
			counts["unchanged"] += 1
			continue
		enqueue_change(
			external_instance=store,
			operation=PRICE,
			business_key=key,
			payload={
				"path": record["path"],
				"regular_price": price,
				"item": record["item"],
				"price_list": price_list,
			},
			title=_("Price {0}: {1}").format(record["item"], price),
			revision=_next_revision(store, key),
		)
		counts["listed"] += 1
	_note(
		store,
		_(
			"{0} products the store has; {1} prices put on the send list; {2} unchanged; {3} with no ERPNext Item; {4} with no price in {5}."
		).format(
			counts["products"],
			counts["listed"],
			counts["unchanged"],
			counts["no_item"],
			counts["no_price"],
			price_list,
		)
		+ (
			" "
			+ _(
				"Sale prices from {0}: {1} put on the send list, {2} ended, {3} left out because they are not lower than the normal price."
			).format(sale_list, counts["sales_listed"], counts["sales_ended"], counts["sales_not_lower"])
			if sale_list
			else ""
		),
		commit,
	)
	return counts


def _queue_sale(store, record, price, sale_list, counts):
	"""Put the product's sale on the send list when it changed, or a sale to end."""
	key = record["key"].replace("stock:", "sale:", 1)
	wanted = store_sale(record["item"], sale_list, record["pack"])
	if wanted and float(wanted["sale_price"]) >= float(price):
		counts["sales_not_lower"] += 1
		wanted = None
	last = last_sale(store, key)
	if wanted is None:
		if not last or not still_running(last):
			return
		wanted = dict(NO_SALE)
	if last == wanted:
		return
	enqueue_change(
		external_instance=store,
		operation=SALE,
		business_key=key,
		payload={"path": record["path"], **wanted, "item": record["item"], "price_list": sale_list},
		title=(
			_("Sale price {0}: {1}").format(record["item"], wanted["sale_price"])
			if wanted["sale_price"]
			else _("Sale ended: {0}").format(record["item"])
		),
		revision=_next_revision(store, key, SALE),
	)
	counts["sales_listed" if wanted["sale_price"] else "sales_ended"] += 1


def store_sale(item, sale_list, pack=1):
	"""The item's sale in the list (times the pack's quantity), as WooCommerce writes it, or None.

	The price for no customer, no supplier and no batch, in the item's own unit or with no unit
	given, that runs today; else the next one to start. One that has ended is no sale.
	"""
	today = getdate(nowdate())
	stock_uom = frappe.db.get_value("Item", item, "stock_uom")
	where = """item_code = %(item)s and price_list = %(price_list)s
		and ifnull(customer, '') = '' and ifnull(supplier, '') = '' and ifnull(batch_no, '') = ''
		and (ifnull(uom, '') = '' or uom = %(uom)s)
		and (valid_upto is null or valid_upto >= %(today)s)"""
	values = {"item": item, "price_list": sale_list, "uom": stock_uom or "", "today": today}
	rows = frappe.db.sql(
		f"""select price_list_rate, valid_from, valid_upto from `tabItem Price`
		where {where} and (valid_from is null or valid_from <= %(today)s)
		order by valid_from desc, modified desc limit 1""",
		values,
	) or frappe.db.sql(
		f"""select price_list_rate, valid_from, valid_upto from `tabItem Price`
		where {where} and valid_from > %(today)s
		order by valid_from asc, modified desc limit 1""",
		values,
	)
	if not rows:
		return None
	rate, start, end = rows[0]
	amount = flt(rate) * (flt(pack) or 1)
	if amount <= 0:
		return None
	return {
		"sale_price": f"{amount:.2f}",
		"date_on_sale_from": f"{getdate(start).isoformat()}T00:00:00" if start else None,
		"date_on_sale_to": f"{getdate(end).isoformat()}T23:59:59" if end else None,
	}


def last_sale(store, key):
	"""The last sale put on the send list for this product (its price and dates), or None."""
	payload = frappe.db.get_value(
		CHANGE,
		{
			"external_instance": store,
			"operation": SALE,
			"business_key": key,
			"status": ("not in", WITHDRAWN_STATUSES),
		},
		"payload",
		order_by="revision desc, creation desc",
	)
	if not payload:
		return None
	payload = frappe.parse_json(payload)
	return {field: payload.get(field) for field in NO_SALE}


def still_running(sale):
	"""Whether a sale that was sent has a price and has not ended yet."""
	if not sale.get("sale_price"):
		return False
	end = sale.get("date_on_sale_to")
	return not end or getdate(str(end)[:10]) >= getdate(nowdate())


def store_price(item, price_list, pack=1):
	"""The store's price for an item (times the pack's quantity), as WooCommerce writes it, or None.

	The item's price in the list for no customer, no supplier and no batch, valid today, in the
	item's own unit or with no unit given. None when there is none, or it is nought or less.
	"""
	today = getdate(nowdate())
	stock_uom = frappe.db.get_value("Item", item, "stock_uom")
	rows = frappe.db.sql(
		"""select price_list_rate from `tabItem Price`
		where item_code = %(item)s and price_list = %(price_list)s
			and ifnull(customer, '') = '' and ifnull(supplier, '') = '' and ifnull(batch_no, '') = ''
			and (ifnull(uom, '') = '' or uom = %(uom)s)
			and (valid_from is null or valid_from <= %(today)s)
			and (valid_upto is null or valid_upto >= %(today)s)
		order by valid_from desc, modified desc
		limit 1""",
		{"item": item, "price_list": price_list, "uom": stock_uom or "", "today": today},
	)
	if not rows:
		return None
	amount = flt(rows[0][0]) * (flt(pack) or 1)
	if amount <= 0:
		return None
	return f"{amount:.2f}"


def last_price(store, key):
	"""The last price put on the send list for this product, or None."""
	payload = frappe.db.get_value(
		CHANGE,
		{
			"external_instance": store,
			"operation": PRICE,
			"business_key": key,
			"status": ("not in", WITHDRAWN_STATUSES),
		},
		"payload",
		order_by="revision desc, creation desc",
	)
	if not payload:
		return None
	return frappe.parse_json(payload).get("regular_price")


def _next_revision(store, key, operation=PRICE):
	newest = frappe.db.sql(
		f"""select max(revision) from `tab{CHANGE}`
		where external_instance = %s and operation = %s and business_key = %s""",
		(store, operation, key),
	)[0][0]
	return int(newest or 0) + 1


def _note(store, text, commit):
	frappe.db.set_value(
		CONNECTION, store, {"last_prices_on": now_datetime(), "last_prices_note": text}, update_modified=False
	)
	if commit:
		frappe.db.commit()


def _check_manager():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
