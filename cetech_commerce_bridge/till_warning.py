# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The till says so when an order still waits for the goods being sold.

The till counts what is on the shelf and does not look at orders: a store order whose Sales Order is
still a draft reserves nothing in ERPNext, and the last piece could be sold twice. When a till sale is
saved, which the till does before payment, the cashier is told which goods orders wait for. It is only
said: the sale goes on, because the customer at the till has the goods in hand.

Off until Say at the Till When an Order Waits for the Goods is ticked in Bridge Dispatch Settings.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.dispatch import settings
from cetech_commerce_bridge.woocommerce.stock import open_till_sales, open_web_orders


def on_till_sale(doc, method=None):
	"""Sales Invoice and POS Invoice ``validate``. Never stops a sale, whatever goes wrong here."""
	if doc.doctype == "Sales Invoice" and not cint(doc.get("is_pos")):
		return
	if cint(doc.get("is_return")) or doc.get("_action") == "submit" or cint(doc.docstatus):
		return
	try:
		if not cint(settings().get("warn_at_till")):
			return
		short = promised_goods(doc)
	except Exception:
		frappe.log_error(title="Bridge: the warning at the till")
		return
	if short:
		frappe.msgprint(
			"<br>".join(
				[*(_in_words(line) for line in short), _("The sale can go on. Tell whoever packs orders.")]
			),
			title=_("An order waits for these goods"),
			indicator="orange",
		)


def promised_goods(doc):
	"""The goods of this sale that orders wait for and the shelf does not hold enough of."""
	wanted, names = defaultdict(lambda: defaultdict(float)), {}
	for row, units in [
		*((row, row.get("stock_qty") or row.get("qty")) for row in doc.get("items") or ()),
		*((row, row.get("qty")) for row in doc.get("packed_items") or ()),
	]:
		warehouse = row.get("warehouse") or doc.get("set_warehouse")
		if row.get("item_code") and warehouse:
			wanted[warehouse][row.item_code] += flt(units)
			names[row.item_code] = row.get("item_name") or row.item_code
	short = []
	for warehouse, items in wanted.items():
		waiting = open_web_orders([warehouse], set(items))
		sold = open_till_sales([warehouse], set(items))
		for row in frappe.get_all(
			"Bin",
			filters={"warehouse": warehouse, "item_code": ("in", list(items))},
			fields=["item_code", "actual_qty", "reserved_qty"],
		):
			promised = flt(row.reserved_qty) + waiting.get(row.item_code, 0)
			on_shelf = flt(row.actual_qty) - sold.get(row.item_code, 0)
			if promised > 0 and on_shelf - promised < items[row.item_code]:
				short.append(
					frappe._dict(
						name=names[row.item_code], warehouse=warehouse, on_shelf=on_shelf, promised=promised
					)
				)
	return short


def _in_words(line):
	return _("{0}: {1} on the shelf in {2}, and orders wait for {3}.").format(
		frappe.bold(frappe.utils.escape_html(line.name)),
		_figure(line.on_shelf),
		frappe.utils.escape_html(line.warehouse),
		_figure(line.promised),
	)


def _figure(units):
	return f"{flt(units, 3):g}"
