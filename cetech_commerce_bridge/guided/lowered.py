# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The draft payment of an order whose Sales Order was made smaller afterwards.

One of two products is not there, so the shop gives its money back and sales staff take it off the Sales
Order. The draft Payment Entry still names the whole amount for that Sales Order, and ERPNext refuses to
book it: "Allocated Amount cannot be greater than outstanding amount". Accounts read nothing of a refund
there, nor what to change. Now the order's page says what happened, and one press changes the draft: as much of the
payment as the Sales Order still asks for is named for it, and the rest stands as the customer's own money.
That rest is what the shop gave back, and guided/withdrawn.py leads to writing it down.

What came in at the shop stays the same on the payment. ERPNext's own count says how much of the Sales Order
is open, and its rights say who may change a draft.
"""

import frappe
from frappe import _
from frappe.utils import flt

from cetech_commerce_bridge.amounts import amount_said
from cetech_commerce_bridge.guided import once

SALES_ORDER, PAYMENT = "Sales Order", "Payment Entry"
A_PESEWA = 0.005
FIT = "cetech_commerce_bridge.guided.lowered.fit"


def task(order, facts, mine):
	"""The draft payment as a task, where it names more for its Sales Order than that asks for, or None."""
	standing = facts.sales_order
	if not standing or standing.docstatus != 1 or flt(standing.grand_total) >= flt(order.total) - A_PESEWA:
		# Every order comes this way, and nearly none was made smaller.
		return None
	names, open_ = _named(facts.payment.name, standing.name)
	if names <= open_ + A_PESEWA:
		return None
	return {
		"mine": mine,
		"card": {
			"tone": "orange",
			"title": _("The payment is larger than its Sales Order now"),
			"why": _(
				"Sales Order {0} was made smaller, and {1} of it is still to be paid. The draft payment names {2} for it, so ERPNext would refuse it."
			).format(standing.name, amount_said(open_, order.currency), amount_said(names, order.currency)),
			"tip": _(
				"The other {0} stay on the payment as the customer's own money: what the shop gave back, or still has to."
			).format(amount_said(names - open_, order.currency)),
			"who": None,
			"buttons": [
				{
					"action": "post",
					"method": FIT,
					"args": {"payment": facts.payment.name},
					"label": _("Fit the payment to the Sales Order"),
					"ask": None,
					"does": _(
						"It changes the draft Payment Entry. Nothing is booked: you check and book it after."
					),
				}
			],
		},
		"sentence": _("Accounts fit its draft payment to the smaller Sales Order, and book it."),
	}


@frappe.whitelist(methods=["POST"])
def fit(payment):
	"""The draft names for each Sales Order no more than that still asks for."""
	doc = frappe.get_doc(PAYMENT, payment)
	doc.check_permission("write")
	kept, changed = [], False
	for row in doc.references:
		if doc.docstatus == 0 and row.reference_doctype == SALES_ORDER:
			names, open_ = flt(row.allocated_amount), _open(row.reference_name)
			if names > open_ + A_PESEWA:
				changed = True
				row.allocated_amount = open_
				if open_ <= A_PESEWA:
					continue
		kept.append(row)
	if not changed:
		once.done_already(payment)
	doc.set("references", kept)
	doc.save()
	return doc.name


def taken_off(order):
	"""Whether what the shop gave back is off the submitted Sales Order already: it asks for no more than the
	shop kept. Then nobody packs too much, and the money can be written down before there is an invoice."""
	if flt(order.refunded_total) <= A_PESEWA or not order.sales_order:
		return False
	found = frappe.db.get_value(SALES_ORDER, order.sales_order, ["docstatus", "grand_total"])
	return bool(
		found and found[0] == 1 and flt(found[1]) <= flt(order.total) - flt(order.refunded_total) + A_PESEWA
	)


def _named(payment, sales_order):
	"""How much this payment names for the Sales Order, and how much of that order is open."""
	rows = frappe.get_all(
		PAYMENT + " Reference",
		filters={
			"parent": payment,
			"parenttype": PAYMENT,
			"reference_doctype": SALES_ORDER,
			"reference_name": sales_order,
		},
		pluck="allocated_amount",
	)
	return flt(sum(flt(amount) for amount in rows), 2), _open(sales_order)


def _open(sales_order):
	"""What ERPNext counts as still to be paid on a Sales Order (its ``get_reference_details``)."""
	found = frappe.db.get_value(
		SALES_ORDER, sales_order, ["rounded_total", "grand_total", "advance_paid"], as_dict=True
	)
	return flt(max((flt(found.rounded_total) or flt(found.grand_total)) - flt(found.advance_paid), 0), 2)
