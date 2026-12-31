# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The days that a WooCommerce shop promised a customer, as the CETECH Delivery Engine wrote them down.

The shop shows the customer a day, or a first and a last day, for each delivery of the order, and keeps it on
the order. ERPNext had only the general words of the delivery choice, and the Sales Order said the day of the
order itself, so that every web order looked late the next morning.

Now, for a connection with **Keep the Delivery Engine's Details** ticked:

- the draft Sales Order takes the last promised day as its Delivery Date. What the customer collects has a day
  only where the shop named one, and otherwise keeps the day of the order;
- the order's page and the line over ERPNext's forms say the promised day or days;
- where the shop moves the day afterwards (``follow``), a Sales Order that is still a draft goes with it. One
  that is submitted stays as it is, and says so: a person decides.

The field is optional. An order from before the shop wrote it, and one whose delivery promises no day, are as
they always were. The days are the shop's own, already in its time zone, so nothing is worked out again here.
"""

import json
from datetime import date

import frappe
from frappe import _
from frappe.utils import cint, flt, formatdate, getdate

from cetech_commerce_bridge.woocommerce import delivery

SNAPSHOT = "_cetech_de_promise_snapshot"
FORMAT = 1
SALES_ORDER = "Sales Order"


# What the shop wrote down
# ------------------------


def windows(record):
	"""``[(how it goes, first day, last day)]`` of a WooCommerce order as its REST answer gives it."""
	record = record if isinstance(record, dict) else {}
	kept = delivery._json(delivery._meta(record.get("meta_data")).get(SNAPSHOT))
	# Another number would mean another shape, whose days may stand for something else.
	groups = kept.get("groups") if kept.get("format", FORMAT) == FORMAT else None
	found = []
	for group in groups if isinstance(groups, list) else []:
		if not isinstance(group, dict):
			continue
		last = _day(group.get("to")) or _day(group.get("from"))
		if last:
			first = _day(group.get("from")) or last
			found.append((group.get("fulfilment_choice"), min(first, last), last))
	return found


def _day(value):
	"""Read strictly: a word is no day, though a looser reader makes one of it."""
	try:
		return date.fromisoformat(value) if isinstance(value, str) and len(value) == 10 else None
	except ValueError:
		return None


def _of(record, choice):
	"""The windows of the goods that go this way. One that does not say how it goes is a delivery."""
	return [(first, last) for how, first, last in windows(record) if (how or delivery.DELIVERY) == choice]


def last_day(record, choice=delivery.DELIVERY):
	"""The last day promised for the goods that go this way, or None."""
	return max((last for _first, last in _of(record, choice)), default=None)


def words(record, choice=delivery.DELIVERY):
	"""The promised day or days as a person reads them, or None."""
	said = [
		_("for {0}").format(_said(last))
		if first == last
		else _("between {0} and {1}").format(_said(first, last), _said(last))
		for first, last in sorted(set(_of(record, choice)))
	]
	return _("Promised {0}").format(", ".join(said)) if said else None


def _said(day, beside=None):
	"""``Tue 5 Jan 2027``; without its year where the day named beside it has the same one."""
	return formatdate(day, "EEE d MMM" if beside and beside.year == day.year else "EEE d MMM yyyy")


# The Sales Order
# ---------------


def day_for(record, choice, own_day):
	"""The Delivery Date for goods that go this way: the last promised day, else the order's own day."""
	promised = last_day(record, choice or delivery.DELIVERY)
	return max(own_day, promised) if promised else own_day


def days_for(store, record, ways, own_day):
	"""The Delivery Date of each line of a new Sales Order. ``ways``: how the shop's record says that each goes,
	or None where it says so for the whole order only."""
	if not windows(record) or not delivery.keeps_details(store):
		return [own_day] * len(ways)
	choices = delivery.fulfilment_choices(record)
	whole = choices[0] if len(choices) == 1 else None
	return [day_for(record, way or whole, own_day) for way in ways]


def follow(order, was):
	"""The shop named another day than before. ``order``: the store order as it was just read. ``was``: its
	record before that reading (``address_changes.as_it_was``). Nothing here raises for what a shop wrote."""
	if not order.sales_order or order.store_record == was.store_record:
		return
	if SNAPSHOT not in f"{order.store_record}{was.store_record}":
		return
	before, now = _record(was.store_record), _record(order.store_record)
	if windows(before) == windows(now) or not delivery.keeps_details(order.external_instance):
		return
	doc = frappe.db.get_value(
		SALES_ORDER,
		order.sales_order,
		["name", "docstatus", "status", "transaction_date", "per_delivered"],
		as_dict=True,
	)
	if not doc or doc.docstatus == 2 or doc.status == "Closed" or flt(doc.per_delivered) >= 100:
		return
	own_day = getdate(doc.transaction_date)
	moved = {}
	for name, choice, stands in _rows(order, doc.name):
		old = day_for(before, choice, own_day)
		new = day_for(now, choice, own_day)
		# Another day than the shop's old one was put there by a person, and stays.
		if old != new and stands == old:
			moved[name] = new
	if not moved:
		return
	new = max(moved.values())
	if doc.docstatus == 0:
		for name, day in moved.items():
			frappe.db.set_value(SALES_ORDER + " Item", name, "delivery_date", day, update_modified=False)
		frappe.db.set_value(SALES_ORDER, doc.name, "delivery_date", _latest(doc.name))
		said = _("The shop promises this order for {0} now. The Delivery Date here is changed.")
	else:
		said = _(
			"The shop promises this order for {0} now. The Delivery Date here still says another day: this Sales Order is submitted. Change it with Update Items if the goods go by the new day."
		)
	frappe.get_doc(SALES_ORDER, doc.name).add_comment("Comment", said.format(_said(new)))


def _rows(order, sales_order):
	"""``(row, how its goods go, its Delivery Date)`` for the lines of the Sales Order."""
	from cetech_commerce_bridge import both_ways

	choices = delivery.fulfilment_choices(_record(order.store_record))
	one = choices[0] if len(choices) == 1 else None
	both = None if one else both_ways.of_order(order)
	collected = both_ways.names(both, both_ways.COLLECT) if both else ()
	return [
		(
			row.name,
			one or (delivery.PICKUP if row.name in collected else delivery.DELIVERY),
			getdate(row.delivery_date) if row.delivery_date else None,
		)
		for row in frappe.get_all(
			SALES_ORDER + " Item", filters={"parent": sales_order}, fields=["name", "delivery_date"]
		)
	]


def _latest(sales_order):
	"""The last Delivery Date among its lines, or None."""
	days = frappe.get_all(SALES_ORDER + " Item", filters={"parent": sales_order}, pluck="delivery_date")
	return max((getdate(day) for day in days if day), default=None)


def _record(text):
	try:
		record = json.loads(text or "{}")
	except ValueError:
		return {}
	return record if isinstance(record, dict) else {}


# The order's page and the line over the forms
# --------------------------------------------


def when(order, record):
	"""When the goods of an order go to the customer: the promised days, and where the submitted Sales Order
	still says another one, that too. None where the shop promised no day."""
	collected = set(delivery.fulfilment_choices(record)) == {delivery.PICKUP}
	choice = delivery.PICKUP if collected else delivery.DELIVERY
	said = words(record, choice)
	if not said or not order.get("sales_order") or not delivery.keeps_details(order.external_instance):
		return said
	doc = frappe.db.get_value(
		SALES_ORDER, order.sales_order, ["docstatus", "transaction_date", "per_delivered"], as_dict=True
	)
	# Update Items changes the day of a line and leaves the one at the top of the form.
	stands = doc and _latest(order.sales_order)
	if not stands or cint(doc.docstatus) != 1 or flt(doc.per_delivered) >= 100:
		return said
	last = max((last for _choice, _first, last in windows(record)), default=None)
	if last and last != stands and last >= getdate(doc.transaction_date):
		return _("{0} (the Sales Order says {1})").format(said, _said(stands))
	return said
