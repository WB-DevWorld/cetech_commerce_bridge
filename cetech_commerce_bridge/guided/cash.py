# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Money that is still to be collected from the customer when the goods are handed over.

An order paid in cash on delivery stood on the storekeeper's list under "Paid and checked", nothing
named the amount to whoever took the parcel out, and once it was sent the page said "Nothing more
needs doing": the goods could go without the money. Now each place where such an order stands says how
much is to be collected: the lists, the order's own page, the line on ERPNext's forms and the
Instructions of its Delivery Note. ERPNext's standard papers do not print the Instructions, so the
storekeeper is asked to tell whoever brings the goods, or to write it on the paper.

It says so and stops nothing. Accounts write the money down with ERPNext's own Payment Entry, on the
order's invoice (invoices.py) or on the Sales Order; what is booked is taken off the amount said here. Once the shop has a day on which
the order was paid (WooCommerce writes one when its staff set the order to Completed), nothing is said.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.paid_orders import CASH_ON_DELIVERY

SALES_ORDER = "Sales Order"
# What `to_collect` reads of a store order.
FIELDS = (
	"store_status",
	"payment_method",
	"de_cash_on_delivery",
	"date_paid",
	"total",
	"refunded_total",
	"currency",
)
LEAST = 0.005


def is_cash_on_delivery(order):
	return bool(
		str(order.get("payment_method") or "").strip().lower() == CASH_ON_DELIVERY
		or cint(order.get("de_cash_on_delivery"))
	)


def to_collect(order):
	"""What the customer still pays when the goods are handed over, as "GHS 39.00". None for an order
	that is paid, that is not cash on delivery, or that goes no further."""
	from cetech_commerce_bridge.simple import _money, withdrawn_at_the_shop

	if order.get("date_paid") or not is_cash_on_delivery(order) or withdrawn_at_the_shop(order):
		return None
	left = flt(order.get("total")) - flt(order.get("refunded_total"))
	if order.get("sales_order"):
		sales_order = frappe.db.get_value(
			SALES_ORDER, order.sales_order, ["docstatus", "advance_paid", "per_billed"], as_dict=True
		)
		if sales_order and sales_order.docstatus == 2:
			return None
		if sales_order:
			left -= flt(sales_order.advance_paid)
			if flt(sales_order.per_billed) >= 100 and _invoices_are_paid(order.sales_order):
				return None
	return _money(left, order.get("currency")) if left > LEAST else None


def _invoices_are_paid(sales_order):
	names = frappe.get_all(
		"Sales Invoice Item", filters={"sales_order": sales_order, "docstatus": 1}, pluck="parent"
	)
	open_ = frappe.get_all(
		"Sales Invoice",
		filters={"name": ("in", list(set(names))), "outstanding_amount": (">", LEAST)},
		limit=1,
	)
	return bool(names) and not open_


def for_a_row(order):
	"""The same for the row of a list, or None."""
	amount = to_collect(order)
	return _("not paid yet: collect {0}").format(amount) if amount else None


def say_so(card, order, facts, invoicing=None):
	"""Put the amount before what the card of the goods says, for as long as the money is not booked.
	``invoicing`` is what accounts do next about the order's invoice, on which they write the money down."""
	if facts.get("withdrawn") or not facts.sales_order:
		return
	amount = to_collect(order)
	if not amount:
		return
	if facts.sales_order.docstatus == 1 and flt(facts.sales_order.per_delivered) >= 100:
		card["tone"] = "orange"
		card["why"] = " ".join(
			(
				_("The goods are gone. {0} was to be collected from the customer.").format(amount),
				(invoicing.get("left") or _("Its invoice is still to book."))
				if invoicing
				else _("When the money is in, accounts book it on the Sales Order: Create, then Payment."),
			)
		)
		return
	words = _("Not paid yet: collect {0} from the customer when the goods are handed over.").format(amount)
	# The form of the draft Sales Order writes its own words later, after these (`_act_here`).
	facts.cash_words = words
	card["why"] = " ".join(part for part in (words, card.get("why")) if part)


def write_on_delivery_note(doc, method=None):
	"""Before a new Delivery Note is kept: its Instructions say what to collect.
	Words a person or the store app wrote there already stay as they are."""
	if cint(doc.get("is_return")) or (doc.get("instructions") or "").strip():
		return
	names = {row.get("against_sales_order") for row in doc.get("items") or []} - {None, ""}
	if len(names) != 1:
		return
	order = frappe.db.get_value(
		"Bridge Store Order",
		{"sales_order": names.pop()},
		["order_number", "sales_order", *FIELDS],
		as_dict=True,
	)
	amount = to_collect(order) if order else None
	if amount:
		doc.instructions = _("Order {0} is not paid yet. Collect {1} from the customer.").format(
			order.order_number, amount
		)
