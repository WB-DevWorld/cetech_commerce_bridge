# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods that are on the shelf and not in ERPNext's stock, counted from the order that needs them.

A shop starts with thousands of products and stock in the books for a few of them, so an order whose goods
lie in the store says "The goods are not on the shelf", and ERPNext refuses its Delivery Note. The
storekeeper was to find ERPNext's Stock Reconciliation, choose a purpose, a warehouse out of seven and a
cost, and got as far as an empty second row (walked on a copy of the real books, 27 Dec 2026).

Now whoever may make one presses **They are there: count them** on the order. A window names each product
that is short, asks how many are in the store and what one cost, and books ERPNext's own Stock
Reconciliation: with the purpose Opening Stock for goods that never moved in that warehouse, and with Stock
Reconciliation for any other, as ERPNext itself demands; the account is the one ERPNext takes for each.

The cost is ERPNext's own where it has one. Where it has none, it is what the person types, or an estimate
from the selling price, only where somebody has said on the shop's Store Connection how it is worked out
(`estimate_cost_divisor`). An estimate is called one in the window and on the document.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from cetech_commerce_bridge.amounts import amount_said
from cetech_commerce_bridge.guided import shelf

RECONCILIATION = "Stock Reconciliation"
OPENING = "Opening Stock"
SALES_ORDER = "Sales Order"
ORDER = "Bridge Store Order"
CONNECTION = "Bridge Store Connection"
LEDGER = "Stock Ledger Entry"
TINY = 1e-9


def may_count():
	"""Whether ERPNext lets this person make and submit a Stock Reconciliation: Stock Managers, as it comes."""
	return bool(
		frappe.has_permission(RECONCILIATION, "create") and frappe.has_permission(RECONCILIATION, "submit")
	)


def button(sales_order, others_first=False):
	"""``others_first``: the shelf has them, by the books, and they are for orders that come first."""
	return {
		"action": "count",
		"label": _("There are more: count them") if others_first else _("They are there: count them"),
		"sales_order": sales_order,
		"does": _(
			"It asks how many are in the store, and books them into ERPNext's stock. The order goes on from there."
		),
	}


@frappe.whitelist()
def to_count(sales_order):
	"""What the window asks for: the goods this order needs and the books do not have."""
	doc, lines = _short(sales_order)
	currency = frappe.get_cached_value("Company", doc.company, "default_currency")
	return {
		"sales_order": doc.name,
		"currency": currency,
		"lines": [_asked_for(row, doc, currency) for row in lines],
	}


@frappe.whitelist(methods=["POST"])
def count(sales_order, lines):
	"""Book what was counted, as the person who counted: each of ``lines`` has ``item``, ``warehouse``,
	``qty``, ``cost`` where the window asked for one, and ``books``, the number the window showed."""
	doc, short = _short(sales_order)
	currency = frappe.get_cached_value("Company", doc.company, "default_currency")
	known = {(row.item, row.warehouse): _asked_for(row, doc, currency) for row in short}
	counted = [_checked(row, known) for row in frappe.parse_json(lines) or []]
	if not counted:
		frappe.throw(_("Type how many are in the store. Nothing was booked."))
	made = [
		_book(doc, rows)
		for rows in (
			[row for row in counted if row.opening],
			[row for row in counted if not row.opening],
		)
		if rows
	]
	return {
		"made": made,
		"said": " ".join(
			_("{0}: {1} in {2} now.").format(row.title, shelf._count(row.qty), row.warehouse)
			for row in counted
		),
	}


def _short(sales_order):
	if not may_count():
		frappe.throw(
			_("Counting goods needs ERPNext's right to make a Stock Reconciliation. Ask a Stock Manager."),
			frappe.PermissionError,
		)
	doc = frappe.get_doc(SALES_ORDER, sales_order)
	doc.check_permission("read")
	lines = shelf.short([doc.name]).get(doc.name)
	if not lines or doc.docstatus == 2:
		frappe.throw(
			_("The books have enough for this order now. Open it again."), title=_("Nothing left to count")
		)
	return doc, lines


def _asked_for(row, doc, currency):
	item = frappe.db.get_value(
		"Item",
		row.item,
		["stock_uom", "has_serial_no", "has_batch_no", "valuation_rate", "last_purchase_rate"],
		as_dict=True,
	)
	books = flt(frappe.db.get_value("Bin", {"item_code": row.item, "warehouse": row.warehouse}, "actual_qty"))
	opening = not frappe.db.exists(
		LEDGER, {"item_code": row.item, "warehouse": row.warehouse, "is_cancelled": 0}
	)
	cost, words, estimate = _cost(row, doc, item, opening, currency)
	return frappe._dict(
		item=row.item,
		title=row.title,
		warehouse=row.warehouse,
		uom=item.stock_uom,
		needs=row.needs,
		books=books,
		after=" ".join(filter(None, (shelf.after_the_others(row), _of_another_company(row, doc.company)))),
		opening=opening,
		# ERPNext keeps the cost it has: nobody is asked for another one.
		keeps_cost=bool(not opening and cost and not estimate),
		cost=cost,
		cost_words=words,
		estimate=estimate,
		numbered=bool(cint(item.has_serial_no) or cint(item.has_batch_no)),
	)


def _of_another_company(row, company):
	"""Whoever counts sees all that lies there, also what stands in the books of another company of ours."""
	from cetech_commerce_bridge.guided import between

	return between.known(row.item, row.title, company)


def _cost(row, doc, item, opening, currency):
	"""(what one piece cost, where that is from, whether it is an estimate)."""
	here = {"item_code": row.item, "is_cancelled": 0, "valuation_rate": (">", 0), "company": doc.company}
	newest = "posting_datetime desc, creation desc"
	if not opening:
		rate = frappe.db.get_value(
			LEDGER, {**here, "warehouse": row.warehouse}, "valuation_rate", order_by=newest
		)
		if rate:
			return flt(rate), _("The cost ERPNext has for it."), False
	other = frappe.db.get_value(LEDGER, here, ["valuation_rate", "warehouse"], order_by=newest, as_dict=True)
	if other:
		return flt(other.valuation_rate), _("The cost it has in {0}.").format(other.warehouse), False
	if flt(item.valuation_rate) > 0:
		return flt(item.valuation_rate), _("The cost that stands on the product."), False
	if flt(item.last_purchase_rate) > 0:
		return flt(item.last_purchase_rate), _("What it cost when it was last bought."), False
	estimate = _estimate(row, doc, item, currency)
	if estimate:
		return estimate
	return None, _("ERPNext does not know it yet. Look at the supplier's paper."), False


def _estimate(row, doc, item, currency):
	"""From the price in the shop, divided by what the shop's Store Connection says. None without that."""
	store = frappe.db.get_value(ORDER, {"sales_order": doc.name}, "external_instance")
	shop = store and frappe.db.get_value(
		CONNECTION,
		{"external_instance": store},
		["estimate_cost_divisor", "store_price_list", "order_price_list"],
		as_dict=True,
	)
	divisor = flt(shop and shop.estimate_cost_divisor)
	if divisor <= 0:
		return None
	for price_list in filter(None, (shop.store_price_list, shop.order_price_list, doc.selling_price_list)):
		price = _price(row.item, item.stock_uom, price_list, currency)
		if price:
			return (
				flt(price / divisor, 2),
				_("An estimate: the price {0} divided by {1}. Type the real cost if you know it.").format(
					amount_said(price, currency), f"{divisor:g}"
				),
				True,
			)
	return None


def _price(item, unit, price_list, currency):
	"""What everybody pays today for one piece of it in this price list, or None."""
	today = getdate(nowdate())
	for price in frappe.get_all(
		"Item Price",
		filters={"item_code": item, "price_list": price_list, "selling": 1, "currency": currency},
		fields=["price_list_rate", "uom", "customer", "valid_from", "valid_upto"],
		order_by="valid_from desc, creation desc",
	):
		if price.customer or (price.uom or unit) != unit or flt(price.price_list_rate) <= 0:
			continue
		if (price.valid_from and price.valid_from > today) or (price.valid_upto and price.valid_upto < today):
			continue
		return flt(price.price_list_rate)
	return None


def _checked(row, known):
	"""One line of the window against the books as they stand now."""
	row = frappe._dict(row)
	line = known.get((row.item, row.warehouse))
	if not line or line.numbered:
		frappe.throw(_("{0} is not counted here any more. Open the order again.").format(row.item))
	if abs(line.books - flt(row.books)) > TINY:
		frappe.throw(
			_(
				"While you counted, the books of {0} went from {1} to {2}. Look on the shelf once more."
			).format(line.title, shelf._count(row.books), shelf._count(line.books)),
			title=_("Count it once more"),
		)
	qty = flt(row.qty)
	if qty < 0 or abs(qty - line.books) <= TINY:
		frappe.throw(
			_(
				"The books say {0} of {1} already, so there is nothing to book. If more are needed, ask whoever keeps the store whether they can come."
			).format(shelf._count(line.books), line.title)
		)
	line.qty = qty
	line.estimated = bool(line.estimate and abs(flt(row.cost) - flt(line.cost)) < 0.005)
	line.rate = None if line.keeps_cost else flt(row.cost)
	if qty and not line.keeps_cost and line.rate <= 0:
		frappe.throw(
			_("What did one piece of {0} cost us? Without it the stock is worth nothing.").format(line.title)
		)
	return line


def _book(doc, rows):
	from erpnext.stock.doctype.stock_reconciliation.stock_reconciliation import get_difference_account

	purpose = OPENING if rows[0].opening else RECONCILIATION
	found = frappe.new_doc(RECONCILIATION)
	found.update(
		{
			"company": doc.company,
			"purpose": purpose,
			"expense_account": get_difference_account(purpose, doc.company),
			"cost_center": frappe.get_cached_value("Company", doc.company, "cost_center"),
		}
	)
	for row in rows:
		found.append(
			"items",
			{"item_code": row.item, "warehouse": row.warehouse, "qty": row.qty, "valuation_rate": row.rate},
		)
	found.insert()
	found.submit()
	words = [_("Counted from Sales Order {0}.").format(doc.name)]
	words += [_("{0}: {1}").format(row.title, row.cost_words) for row in rows if row.estimated]
	found.add_comment("Comment", " ".join(words))
	return found.name
