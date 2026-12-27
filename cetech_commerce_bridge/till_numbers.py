# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods with a serial number or a batch, sold and brought back at the till by a cashier.

Found by selling one on the till's real screen as a cashier (27 Dec 2026). ERPNext asked twice for a right
that a till role does not have, and each time the customer stood there:

- **At the scan**, for the right to read POS Invoice, also where the till writes Sales Invoices: "Not
  permitted", and the cart stayed empty. The numbers of an Item that are on a till sale already are now
  told to whoever may make a till's sale (``numbers_already_sold``, ``numbers_to_sell``, hook
  ``override_whitelisted_methods``), and nothing else of anybody's sale.
- **At Complete Order**, for the right to make a Serial and Batch Bundle: the list of numbers or batches
  that ERPNext itself writes for each such line of a sale. The lines of the stock's books are written
  without asking for a right of their own; this list was not. It now belongs to the sale it is written
  for: while a till sale is being booked by somebody who may book it, its own bundles ask for nothing more
  (``TillSaleBundle``, hook ``extend_doctype_class``).

Two more things were only refused at Complete Order. **A number that was sold already**, or that stands in
another place, is now asked about at the scan (``why_not``; ``public/js/store_till_numbers.js``). **Three
pieces of which the oldest batch holds only one** were booked on that batch, because the till keeps the batch
of the first piece for all of them: such a line now goes without a batch, and ERPNext takes the oldest ones
one after the other when it books the sale (``short_batches_left_open``).

No right is given to anybody: outside the booking of a till sale a cashier can neither open nor make such
a list, on the desk or by an address.
"""

from collections import defaultdict

import frappe
from erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle import (
	get_batch_qty_for_stock,
	get_reserved_serial_nos_for_pos,
)
from erpnext.stock.doctype.serial_no.serial_no import (
	auto_fetch_serial_number,
	get_pos_reserved_serial_nos,
)
from frappe import _
from frappe.utils import cint, flt

BOOKED_NOW = "store_till_sale_booked_now"


def _sells_without_pos_invoices():
	"""Whoever makes a till's sales as Sales Invoices, and may not read a POS Invoice."""
	return not frappe.has_permission("POS Invoice", "read") and frappe.has_permission(
		"Sales Invoice", "create"
	)


def _on_a_till_sale(item):
	return get_reserved_serial_nos_for_pos(frappe._dict(item_code=item, ignore_voucher_nos=[]))


@frappe.whitelist()
def numbers_already_sold(filters: str | dict):
	"""ERPNext's ``get_pos_reserved_serial_nos``: the serial numbers of an Item that stand on a till sale
	whose goods have not left the stock's books yet."""
	if _sells_without_pos_invoices():
		return _on_a_till_sale(frappe.parse_json(filters).get("item_code"))
	return get_pos_reserved_serial_nos(filters)


@frappe.whitelist()
def numbers_to_sell(**asked):
	"""ERPNext's ``auto_fetch_serial_number``: serial numbers that are on the shelf, for the till's button."""
	if asked.get("for_doctype") == "POS Invoice" and _sells_without_pos_invoices():
		left_out = list(frappe.parse_json(asked.get("exclude_sr_nos")) or [])
		asked.update(for_doctype=None, exclude_sr_nos=left_out + _on_a_till_sale(asked.get("item_code")))
	return frappe.call(auto_fetch_serial_number, **asked)


@frappe.whitelist()
def why_not(number: str, warehouse: str):
	"""Why a serial number that was scanned cannot be sold from this till's shelf, or None where it can."""
	if not (
		frappe.has_permission("Sales Invoice", "create") or frappe.has_permission("POS Invoice", "create")
	):
		raise frappe.PermissionError
	piece = frappe.db.get_value("Serial No", number, ["name", "warehouse", "status"], as_dict=True)
	if not piece or piece.warehouse == warehouse:
		return None
	if piece.warehouse:
		return _("{0} stands in {1} in the books, not at this till. Ask a storekeeper to move it.").format(
			piece.name, piece.warehouse
		)
	if piece.status == "Delivered":
		return _(
			"{0} was sold already, the books say. Did a customer bring it back? Make the return first."
		).format(piece.name)
	return _("{0} is not in stock in the books. Ask a storekeeper to look.").format(piece.name)


def short_batches_left_open(doc, method=None):
	"""Sales Invoice and POS Invoice ``before_validate``: a batch that does not hold what the till's lines
	take of it is taken off them. ERPNext then finds the batches when it books the sale."""
	if not (cint(doc.get("is_pos")) and cint(doc.get("update_stock"))) or cint(doc.get("is_return")):
		return
	if not cint(
		frappe.db.get_single_value("Stock Settings", "auto_create_serial_and_batch_bundle_for_outward")
	):
		return
	taken = defaultdict(list)
	for row in doc.get("items") or ():
		if row.get("batch_no") and not row.get("serial_no") and not row.get("serial_and_batch_bundle"):
			taken[(row.item_code, row.batch_no, row.warehouse)].append(row)
	for (item, batch, warehouse), rows in taken.items():
		wanted = sum(flt(row.qty) * (flt(row.get("conversion_factor")) or 1) for row in rows)
		if wanted > flt(get_batch_qty_for_stock(batch_no=batch, warehouse=warehouse, item_code=item)):
			for row in rows:
				row.batch_no = None


def booking_begins(doc, method=None):
	"""Sales Invoice and POS Invoice ``before_submit``: Frappe has asked by now whether this person may book this sale."""
	if cint(doc.get("is_pos")) and cint(doc.get("update_stock")):
		frappe.flags[BOOKED_NOW] = (doc.doctype, doc.name)


def booking_ends(doc, method=None):
	"""Their ``on_submit``, which runs after ERPNext's own: the stock is booked."""
	frappe.flags.pop(BOOKED_NOW, None)


class TillSaleBundle:
	"""ERPNext's Serial and Batch Bundle, whose own right is not asked for while its till sale is booked."""

	def check_permission(self, permtype="read", permlevel=None):
		if (self.voucher_type, self.voucher_no) == frappe.flags.get(BOOKED_NOW):
			return
		super().check_permission(permtype, permlevel)
