# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Where the goods of an order go, said to whoever packs them and sends them out.

A shop promises each customer something: delivery today, delivery tomorrow, a parcel on the bus with the
driver's number to follow. What the customer chose, and what they wrote beside it (the name of the bus
station), stood on the order's own page, which sales staff read. A storekeeper works on ERPNext's Sales Order
and Delivery Note, and there both stood only in a comment at the foot of the first and nowhere on the second.

So the line over those forms says it, also after the goods left, because that is when the customer is phoned.
The row of a list names the delivery the customer chose, so that what leaves today is seen first. And an order
that the shop calls completed while ERPNext has sent nothing says so: its goods may have left before ERPNext
knew the order, and nobody packs them a second time.

Reading only. Whoever has the form open may read the document, and ERPNext shows the customer's address and
phone number on it; they are repeated here because an address without a street or a town is not kept in ERPNext
at all, and its phone number is lost with it.
"""

from frappe import _
from frappe.utils import cint, flt

COMPLETED = "completed"
# A row of a list has room for a choice's name, not for a paragraph.
SHORT = 60


def on_form(order):
	"""``{"way", "when", "place", "phone", "note"}`` for the line over a form: what the customer chose, the day
	or the hours the shop named, where it goes, whom to phone and what they wrote. None where nothing is known."""
	from cetech_commerce_bridge import simple

	there = simple._delivery(order, simple._record(order))
	found = {
		"way": _plain(there["how"]),
		"when": _plain(there["when"]),
		"place": _plain(there["where"]),
		"phone": _plain(order.customer_phone),
		"note": _plain(order.customer_note),
	}
	return found if any(found.values()) else None


def for_a_row(order):
	"""The delivery that the customer chose, for the row of a list, or None."""
	way = _plain(order.get("de_delivery_option") or order.get("delivery_method"))
	if not way:
		return None
	return way if len(way) <= SHORT else way[: SHORT - 1].rstrip() + "…"


def left_before(order, sales_order, sent):
	"""Whether the goods may have left before ERPNext had the order: the shop calls it completed, and nothing of
	it was delivered here. ``sent``: its submitted Delivery Notes."""
	return bool(
		str(order.get("store_status") or "").lower() == COMPLETED
		and sales_order
		and sales_order.docstatus == 1
		and not cint(sales_order.skip_delivery_note)
		and not flt(sales_order.per_delivered)
		and not sent
	)


def say_so(card, order, facts):
	"""Beside the card for the goods: an order that the shop calls completed may have been sent already."""
	if facts.get("withdrawn"):
		return
	sent = [note for note in facts.notes if note.docstatus == 1]
	if left_before(order, facts.sales_order, sent):
		words = _(
			"The shop calls this order completed already. Did its goods leave before? Then do not pack them again, and make and send its Delivery Note all the same: that takes them out of the books."
		)
		card["tip"] = f"{card['tip']} {words}" if card.get("tip") else words


def _plain(value):
	return " ".join(str(value or "").split()) or None
