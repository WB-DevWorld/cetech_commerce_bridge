# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A customer brings goods back to the till: the sale is found, and what may still come back is known.

ERPNext's till has a return: Recent Orders, the sale, Return. Four things were in a cashier's way.

**The sale was not in the list.** ERPNext lists a paid sale only until its shift is closed; where the till
writes POS Invoices, also only until a first piece of it came back (its status is then Credit Note Issued,
which no filter shows). A customer who comes the next day had bought nothing. Under **Paid** the list now
holds every paid sale of a till, and its search finds one by the number on the receipt or by the customer,
however old it is (``past_sales``, hook ``override_whitelisted_methods``).

**The list did not open.** ERPNext asks for the right to read POS Invoice also where the till writes Sales
Invoices, and a till role without it met "Insufficient Permission". What a login may not read is now left
out. No right is given: both lists are read with the login's own.

**How many come back** was a negative number, which the till's own keys cannot type. The page asks for it
in words (``public/js/store_till_return.js``) and gets what it needs from ``what_was_sold``.

**The money went back another way than it came.** Of a sale paid some by Mobile Money and some in cash
ERPNext's return gave back nothing either way, and the second return of a Mobile Money sale stood on the
till's cash. It is now put on the ways it came, each up to what was paid with it and not given back yet.

**Which piece comes back** was not asked. Of three drills with serial numbers ERPNext put all three numbers
on the return of one, and refused it at the end. The page now shows the numbers that customer still has,
to be ticked, and names the batch of a line that has one.

ERPNext's own return document does the rest: the money back the way it came, the stock, the tax and the
shift's count. Nothing here decides whether goods may be brought back; that is between the shop and the
customer.
"""

import frappe
from erpnext.controllers.sales_and_purchase_return import (
	get_change_by_payment_row,
	get_returned_serial_nos,
)
from erpnext.selling.page.point_of_sale import point_of_sale as erpnext_till
from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos
from frappe.utils import cint, flt

from cetech_commerce_bridge.guided.checking import damaged_place

PAID = "Paid"
# Credit Note Issued: something of it came back, and the rest still may.
STILL_SOLD = (PAID, "Credit Note Issued")
KINDS = {"Sales Invoice": "sales_invoice_item", "POS Invoice": "pos_invoice_item"}
FIELDS = ("name", "grand_total", "currency", "customer", "customer_name", "posting_time", "posting_date")


@frappe.whitelist()
def past_sales(search_term: str | None = None, status: str | None = None, limit: int = 20):
	"""ERPNext's ``get_past_order_list`` for whoever is at the till, the newest first."""
	found = []
	for doctype in KINDS:
		if status and frappe.has_permission(doctype, "read"):
			rows = _sales(doctype, status, (search_term or "").strip(), cint(limit) or 20)
			found += erpnext_till.add_doctype_to_results(doctype, rows)
	return erpnext_till.order_results_by_posting_date(found)


def _sales(doctype, status, term, limit):
	filters = erpnext_till.get_invoice_filters(doctype, status)
	if status == PAID:
		filters["status"] = ("in", STILL_SOLD)
		filters["is_return"] = 0
		# The shift it was sold in may be closed.
		filters.pop("pos_closing_entry", None)
	about = [["name", "like", f"%{term}%"], ["customer_name", "like", f"%{term}%"]] if term else None
	return frappe.get_list(
		doctype,
		filters=filters,
		or_filters=about,
		fields=list(FIELDS),
		order_by="posting_date desc, posting_time desc",
		page_length=limit,
	)


@frappe.whitelist()
def what_was_sold(doctype: str, name: str):
	"""The lines of one till sale, with what came back of each, and where goods go that come back:
	``{"day", "customer", "lines": [{"name", "item", "unit", "sold", "back", "numbers", "batches"}], "ways":
	[{"way", "type", "account", "amount"}], "broken"}``. ``numbers`` are the serial numbers the customer still
	has, ``batches`` the batches the line was sold from. ``ways`` is what was paid each way and not given back yet. ``broken`` is the company's
	warehouse for goods that are not for sale, or none where it is not clear which one."""
	if doctype not in KINDS:
		frappe.throw(frappe._("Only a sale of a till can be looked up here."), frappe.ValidationError)
	sale = frappe.get_doc(doctype, name)
	sale.check_permission("read")
	link = KINDS[doctype]
	back = dict.fromkeys((line.name for line in sale.items), 0.0)
	for row in frappe.get_all(
		f"{doctype} Item",
		filters={link: ("in", list(back)), "docstatus": 1, "qty": ("<", 0)},
		fields=[link, "qty"],
	):
		back[row[link]] -= flt(row.qty)
	return {
		"day": sale.posting_date,
		"customer": sale.customer_name or sale.customer,
		"lines": [
			{
				"name": line.name,
				"item": line.item_name or line.item_code,
				"unit": line.uom,
				"sold": flt(line.qty),
				"back": back[line.name],
				**_pieces(line, sale),
			}
			for line in sale.items
		],
		"ways": _ways(sale),
		"broken": damaged_place(sale.company),
	}


def _pieces(line, sale):
	"""Which pieces a line was sold with: the serial numbers that did not come back yet, and the batches."""
	entries = (
		frappe.get_all(
			"Serial and Batch Entry",
			filters={"parent": line.serial_and_batch_bundle},
			fields=["serial_no", "batch_no"],
			order_by="idx",
		)
		if line.serial_and_batch_bundle
		else [{"serial_no": number, "batch_no": line.batch_no} for number in get_serial_nos(line.serial_no)]
		or [{"batch_no": line.batch_no}]
	)
	numbers = [row["serial_no"] for row in entries if row.get("serial_no")]
	came_back = set(get_returned_serial_nos(line, sale)) if numbers else set()
	return {
		"numbers": [number for number in numbers if number not in came_back],
		"batches": list(dict.fromkeys(row["batch_no"] for row in entries if row.get("batch_no"))),
	}


def _ways(sale):
	"""What was paid each way, without the change that went back at the till and without earlier returns."""
	change = get_change_by_payment_row(sale)
	ways = {}
	for row in sale.payments:
		way = ways.setdefault(
			row.mode_of_payment,
			{"way": row.mode_of_payment, "type": row.type, "account": row.account, "amount": 0},
		)
		way["amount"] += flt(row.amount) - change[row.idx]
	returns = frappe.get_all(sale.doctype, {"return_against": sale.name, "docstatus": 1}, pluck="name")
	for row in frappe.get_all(
		"Sales Invoice Payment",
		filters={"parenttype": sale.doctype, "parent": ("in", returns)},
		fields=["mode_of_payment", "amount"],
	):
		if row.mode_of_payment in ways:
			ways[row.mode_of_payment]["amount"] += flt(row.amount)
	return [{**way, "amount": max(flt(way["amount"], 2), 0)} for way in ways.values()]
