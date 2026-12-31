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

A parcel may go to somebody else than whoever ordered it. ERPNext's form is headed with the customer's name, so
the line names the person who gets the goods, and says whose phone number it gives when the shop asked for one
number only.

Reading only. Whoever has the form open may read the document, and ERPNext shows the customer's address and
phone number on it.
"""

from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.utils import cint, flt

COMPLETED = "completed"
DELIVERY_NOTE = "Delivery Note"
PAPER = "Parcel paper"
# A row of a list has room for a choice's name, not for a paragraph.
SHORT = 60


def on_form(order, part=None):
	"""``{"way", "when", "who", "place", "phone", "phone_of", "note"}`` for the line over a form: what the
	customer chose, the day or the hours the shop named, who gets it and where, the number to ring and whose it is
	when it is not theirs, and what the customer wrote. ``collected``: of an order that goes both ways, what the
	customer collects and where. ``part``: ``collect`` or ``deliver`` where the form is about one part of such an
	order (``both_ways.py``). None where nothing is known."""
	from cetech_commerce_bridge import both_ways, simple

	there = simple._delivery(order, simple._record(order))
	found = {
		"way": _plain(there["how"]),
		"when": _plain(there["when"]),
		"who": _plain(there["who"] or order.customer_name),
		"place": _plain(there["where"]),
		"phone": _plain(there["phone"]),
		"phone_of": _plain(there["phone_of"]),
		"note": _plain(order.customer_note),
		"collected": _plain(there["collected"]) if part is None else None,
	}
	both = both_ways.of_order(order)
	if part == both_ways.COLLECT:
		# Nobody brings these goods anywhere: the place is where the customer comes for them.
		found.update(way=_("The customer collects these goods"), when=None, place=both.place)
	elif both:
		found["way"] = both.option or found["way"]
	# Whoever shows the form adds what it says of an address that changed (address_changes.py).
	found["changed"] = None
	return found if any(found[key] for key in ("way", "when", "place", "phone", "note")) else None


def paper(here, notes):
	"""The address that prints the paper for the parcel, or None.

	The paper is a print design that the suite puts on a site ("Parcel paper": who gets the goods, where, the
	delivery, the customer's note, and no prices), because ERPNext's own print the address of whoever paid. For
	the Delivery Note on screen; on another form for the only draft, else the only note. ``notes``: the order's
	Delivery Notes, without returns."""
	if here[0] == DELIVERY_NOTE:
		chosen = [note for note in notes if note.name == here[1]]
	else:
		chosen = [note for note in notes if note.docstatus == 0] or notes
	if len(chosen) != 1 or not frappe.db.exists("Print Format", {"name": PAPER, "disabled": 0}):
		return None
	name = chosen[0].name
	if not frappe.has_permission(DELIVERY_NOTE, "print", doc=name):
		return None
	asked = {"doctype": DELIVERY_NOTE, "name": name, "format": PAPER, "no_letterhead": 1, "trigger_print": 1}
	return "/printview?" + urlencode(asked)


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
