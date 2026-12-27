# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods that somebody buys at the market with cash.

A buyer goes to the market, pays, and comes back with the goods and a bill. ERPNext can book that as one
Purchase Invoice that takes the goods into stock, but only accounts may write one, it puts the goods on
the shelf uncounted, and the Material Request behind it goes on asking for them (ERPNext counts only
what is ordered). So the purchase goes the way of every other: the buyer writes a Purchase Order with
the prices that were paid, the storekeeper counts and checks the goods, and accounts write the bill from
the delivery, paid from the cash box (guided/bills.py). Each of them does their own part once, the
Material Request and the customers' requests follow by themselves.

The market is one Supplier: the only one, of those that are no business of our own, whose two ticks let
ERPNext take its bill without a Purchase Order and without a Purchase Receipt. The suite's
``erpnext/buying/buying_setup.py`` makes it. Where a site has none, or several, nothing is offered.
"""

import frappe
from frappe import _
from frappe.utils import cint, nowdate

from cetech_commerce_bridge.guided import once
from cetech_commerce_bridge.one_page import once_a_page

SUPPLIER = "Supplier"
MAKE_ORDER = "cetech_commerce_bridge.guided.market.order_from"
MAKE_RECEIPT = "cetech_commerce_bridge.guided.market.receipt_from"
NEW_PURCHASE = "cetech_commerce_bridge.guided.market.new_purchase"
TICKS = (
	"allow_purchase_invoice_creation_without_purchase_order",
	"allow_purchase_invoice_creation_without_purchase_receipt",
)


@once_a_page
def supplier():
	"""The Supplier that stands for the market, or None."""
	found = frappe.get_all(
		SUPPLIER,
		filters={"disabled": 0, "is_internal_supplier": 0, **dict.fromkeys(TICKS, 1)},
		pluck="name",
		limit_page_length=2,
	)
	return found[0] if len(found) == 1 else None


def is_market(name):
	return bool(name) and name == supplier()


@frappe.whitelist()
def order_from(source_name, target_doc=None):
	"""ERPNext's own Purchase Order from a Material Request, for the market: today, and without the tax
	lines a registered supplier's bill has. Not saved: a person writes what was paid."""
	from erpnext.stock.doctype.material_request.material_request import make_purchase_order

	name = supplier()
	if not name:
		frappe.throw(_("No supplier stands for the market on this site. Make the Purchase Order as usual."))
	if begun := once.order_begun(source_name):
		return begun
	order = make_purchase_order(source_name, target_doc, args={"supplier": name})
	order.schedule_date = nowdate()
	without_tax(order)
	for row in order.items:
		# Last time's price would pass for the one that was paid today.
		row.update({"schedule_date": nowdate(), "rate": 0, "price_list_rate": 0})
	order.run_method("calculate_taxes_and_totals")
	return order


def start():
	"""The way into it for goods that nobody had asked for on a Material Request: the function the first
	page's button calls, or None where this person may not order or no supplier stands for the market."""
	return NEW_PURCHASE if frappe.has_permission("Purchase Order", "create") and supplier() else None


@frappe.whitelist()
def new_purchase():
	"""A new Purchase Order for what somebody brought from the market, with no goods on it yet: today, in
	the person's own company, without tax lines. Not saved."""
	frappe.has_permission("Purchase Order", "create", throw=True)
	name = supplier()
	if not name:
		frappe.throw(_("No supplier stands for the market on this site. Make the Purchase Order as usual."))
	order = frappe.new_doc("Purchase Order")
	order.update(
		{
			"company": frappe.defaults.get_user_default("Company"),
			"supplier": name,
			"transaction_date": nowdate(),
			"schedule_date": nowdate(),
		}
	)
	order.run_method("set_missing_values")
	return without_tax(order)


@frappe.whitelist()
def receipt_from(source_name, target_doc=None):
	"""ERPNext's own Purchase Receipt of what was bought at the market, without tax lines as its order."""
	from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt

	return once.receipt_begun(source_name) or without_tax(make_purchase_receipt(source_name, target_doc))


def without_tax(doc):
	"""Nobody charged VAT on a cash bill that is no tax invoice, so none may be claimed. ERPNext's form
	puts the company's usual purchase tax on a new record that has no tax lines: the mark tells our part
	of the form to leave it off (store_guided_requests_form.js). A person may still add a line by hand."""
	doc.update({"taxes_and_charges": None, "taxes": []})
	doc.set_onload("cetech_without_tax", 1)
	return doc


def takes_no_more():
	"""Whether ERPNext refuses to order more on a row than its Material Request asks for."""
	return not cint(frappe.db.get_single_value("Buying Settings", "over_order_allowance"))


def taxed_words(form):
	"""On a draft for the market that carries tax lines, added by hand or by ERPNext's own form."""
	if not form.taxed or not is_market(form.supplier):
		return None
	return _(
		"Tax lines stand on it. A cash bill that is no VAT invoice has none: remove them under Purchase Taxes and Charges."
	)
