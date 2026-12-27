# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a rider asks a customer for at the door.

Until 27 Dec 2026 this was the Delivery Note's total less the Sales Order's ``advance_paid``. ERPNext fills
that in only once accounts have booked the payment, and moves it to the invoice when there is one. So an
order the customer had paid at the shop's checkout stood on the board, and on the rider's phone, with its
whole price to collect. Now:

- an order that was paid at its shop has nothing left to pay (``date_paid`` on its store order), whatever
  accounts have booked so far;
- for any other order it is what the Sales Orders come to, less every payment written down for them or for
  their invoices, drafts too, and less what was credited: a customer who paid is never asked twice, and a
  draft that turns out wrong is found by accounts, not at the customer's door;
- never more than the goods of this Delivery Note come to.
"""

import frappe
from frappe.utils import cint, flt

NOTE, SALES_ORDER, INVOICE = "Delivery Note", "Sales Order", "Sales Invoice"
STORE_ORDER = "Bridge Store Order"


def left_to_pay(delivery_note):
	"""What the customer still has to pay for this Delivery Note, in its own currency."""
	return left_of([delivery_note]).get(delivery_note, 0)


def left_of(delivery_notes):
	"""``{Delivery Note: what is left to pay for it}``, for a whole board at once."""
	names = [name for name in dict.fromkeys(delivery_notes) if name]
	if not names:
		return {}
	notes = {
		row.name: _comes_to(row)
		for row in frappe.get_all(
			NOTE, filters={"name": ("in", names)}, fields=["name", "grand_total", "rounded_total"]
		)
	}
	orders_of = {}
	for note, order in frappe.db.sql(
		"""select distinct parent, against_sales_order from `tabDelivery Note Item`
		where parenttype = %s and parent in %s and ifnull(against_sales_order, '') != ''""",
		(NOTE, tuple(names)),
	):
		orders_of.setdefault(note, set()).add(order)
	orders = sorted({order for found in orders_of.values() for order in found})
	open_, paid = _of_orders(orders), _paid_at_the_shop(orders)
	left = {}
	for note, total in notes.items():
		mine = orders_of.get(note)
		if not mine:
			left[note] = _sold_without_order(note, total)
			continue
		owed = sum(open_.get(order, 0) for order in mine if order not in paid)
		left[note] = round(max(min(owed, total), 0), 2)
	return left


def _comes_to(row):
	return flt(row.rounded_total) or flt(row.grand_total)


def _paid_at_the_shop(orders):
	if not orders:
		return set()
	return set(
		frappe.get_all(
			STORE_ORDER,
			filters={"sales_order": ("in", orders), "date_paid": ("is", "set")},
			pluck="sales_order",
		)
	)


def _of_orders(orders):
	"""``{Sales Order: what it comes to, less what was paid and credited for it}``."""
	if not orders:
		return {}
	left, advance = {}, {}
	for row in frappe.get_all(
		SALES_ORDER,
		filters={"name": ("in", orders)},
		fields=["name", "grand_total", "rounded_total", "advance_paid"],
	):
		left[row.name], advance[row.name] = _comes_to(row), flt(row.advance_paid)
	order_of = dict(
		frappe.db.sql(
			"""select line.parent, min(line.sales_order) from `tabSales Invoice Item` line
			join `tabSales Invoice` invoice on invoice.name = line.parent
			where line.sales_order in %s and invoice.docstatus = 1 group by line.parent""",
			(tuple(orders),),
		)
	)
	written = _received(SALES_ORDER, orders)
	for invoice, amount in _received(INVOICE, list(order_of)).items():
		written[order_of[invoice]] = written.get(order_of[invoice], 0) + amount
	for order in orders:
		# What was written down as an advance in another way, such as a Journal Entry, counts too. ERPNext may
		# leave the advance on the order after an invoice took the payment over: the larger of the two, not both.
		left[order] -= max(written.get(order, 0), advance.get(order, 0))
	for invoice, amount in _settled(list(order_of)).items():
		left[order_of[invoice]] -= amount
	return left


def _received(doctype, names):
	"""What payments of customers name these documents for, drafts too."""
	if not names:
		return {}
	return dict(
		frappe.db.sql(
			"""select part.reference_name, sum(part.allocated_amount)
			from `tabPayment Entry Reference` part join `tabPayment Entry` payment on payment.name = part.parent
			where part.reference_doctype = %s and part.reference_name in %s
			and payment.docstatus < 2 and payment.payment_type = 'Receive'
			group by part.reference_name""",
			(doctype, tuple(names)),
		)
	)


def _settled(invoices):
	"""What an invoice itself says was paid (a sale at the till), and what a credit note took off: neither
	is on a payment's own record."""
	if not invoices:
		return {}
	settled = {}
	for row in frappe.get_all(
		INVOICE,
		filters={"name": ("in", invoices)},
		fields=["name", "is_return", "is_pos", "paid_amount", "grand_total", "rounded_total"],
	):
		if cint(row.is_return):
			settled[row.name] = abs(_comes_to(row))
		elif cint(row.is_pos):
			settled[row.name] = flt(row.paid_amount)
	return settled


def _sold_without_order(note, total):
	"""A Delivery Note that no Sales Order stands behind: what its invoices leave open, or all of it."""
	invoices = frappe.db.sql_list(
		"""select distinct line.parent from `tabSales Invoice Item` line
		join `tabSales Invoice` invoice on invoice.name = line.parent
		where line.delivery_note = %s and invoice.docstatus = 1""",
		note,
	)
	if not invoices:
		return round(max(total, 0), 2)
	open_ = frappe.db.sql(
		"""select sum(outstanding_amount) from `tabSales Invoice` where name in %s and is_return = 0""",
		(tuple(invoices),),
	)[0][0]
	return round(max(min(flt(open_) - sum(_received_drafts(invoices).values()), total), 0), 2)


def _received_drafts(invoices):
	return dict(
		frappe.db.sql(
			"""select part.reference_name, sum(part.allocated_amount)
			from `tabPayment Entry Reference` part join `tabPayment Entry` payment on payment.name = part.parent
			where part.reference_doctype = %s and part.reference_name in %s
			and payment.docstatus = 0 and payment.payment_type = 'Receive'
			group by part.reference_name""",
			(INVOICE, tuple(invoices)),
		)
	)
