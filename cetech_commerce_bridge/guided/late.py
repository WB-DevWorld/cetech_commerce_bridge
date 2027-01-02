# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods that a supplier has not brought by the day they were expected.

A Purchase Order names the day its goods are needed (ERPNext's Required By, on the order and on each
row). When that day passes and goods are still to come, somebody has to ask the supplier: that is
whoever buys. Until then the order only stood under Goods to receive, for a storekeeper who can do no
more than wait, and the customer's request went on saying the day that had passed.

- ``standing``: the Purchase Orders that are late, for **Goods that are late** on the buyer's first
  page (guided/buying.py).
- ``day_of``: the day the goods of one order that are still to come are expected.
- ``new_day``: the buyer writes the day the supplier names now. It is written to ERPNext's own Required
  By, which ERPNext lets a person change on a submitted order, for the rows with goods still to come and
  for the order. Each customer's request that waits for this order says it under What happened, and
  whoever wrote the request down gets a note under the bell.

Nothing else changes: how many are to come, the price and the supplier stay, and no message is sent to
the supplier or to a customer from here.
"""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.utils import cint, escape_html, flt, getdate, nowdate

from cetech_commerce_bridge import customer_requests, own_limits
from cetech_commerce_bridge.guided import market
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.guided.requests import ORDER, REQUEST

# ERPNext's own statuses of a submitted Purchase Order that still has goods to come.
TO_RECEIVE = ("To Receive and Bill", "To Receive")
MOST_LOOKED_AT = 500


def standing():
	"""The Purchase Orders with goods that should have come before today, the longest late first,
	among those this person may read. What was bought at the market is with a storekeeper:
	there is no supplier to ask (guided/market.py)."""
	return frappe.db.sql(
		f"""select po.name from `tabPurchase Order Item` line
		join `tabPurchase Order` po on po.name = line.parent
		where po.docstatus = 1 and po.status in %s and line.qty > line.received_qty
		and line.schedule_date < %s and po.supplier != %s{own_limits.only(ORDER, "po")}
		group by po.name order by min(line.schedule_date) asc, po.creation asc limit %s""",
		(TO_RECEIVE, nowdate(), market.supplier() or "", MOST_LOOKED_AT),
		pluck=True,
	)


def day_of(order):
	"""The first day on which goods of this order that are still to come are expected, or None."""
	found = frappe.db.sql(
		"""select min(schedule_date) from `tabPurchase Order Item`
		where parent = %s and parenttype = %s and qty > received_qty""",
		(order, ORDER),
	)
	return found[0][0] if found else None


def is_late(day):
	return bool(day) and getdate(day) < getdate(nowdate())


def may_write():
	"""Whether asking the supplier and writing the new day is this person's work."""
	return guided._my_turn("place")


@frappe.whitelist(methods=["POST"])
def new_day(name, day):
	"""The supplier names another day for the goods of this Purchase Order that are still to come.
	Returns ``{"said"}``: what was done, in words, with how many requests say it and who was told."""
	doc = frappe.get_doc(ORDER, name)
	doc.check_permission("submit")
	if not may_write():
		frappe.throw(_("Whoever buys writes the supplier's new day."), frappe.PermissionError)
	if doc.docstatus != 1 or doc.status not in TO_RECEIVE:
		frappe.throw(_("No goods are still to come on Purchase Order {0}.").format(name))
	day = getdate(day) if day else None
	if not day:
		frappe.throw(_("Choose the day the supplier names."))
	if day < getdate(nowdate()):
		frappe.throw(_("{0} has passed. Choose today or a later day.").format(guided._date(day)))
	before = day_of(name)
	if before and getdate(before) == day:
		return {
			"said": _("The goods are expected by {0} already. Nothing was changed.").format(guided._date(day))
		}
	for row in doc.items:
		if flt(row.qty) > flt(row.received_qty):
			row.schedule_date = day
	doc.schedule_date = day
	doc.save()
	words = _("The goods are expected by {0} now, not by {1}.").format(
		guided._date(day), guided._date(before)
	)
	doc.add_comment("Comment", escape_html(words))
	waiting = _waiting_for(name)
	told = 0
	for request in waiting:
		customer_requests._note(
			frappe.get_doc(REQUEST, request.name),
			_("{0} Purchase Order {1} says so.").format(words, name),
		)
		told += _tell_who_wrote_it(request, words)
	said = [words]
	if waiting:
		said.append(
			guided.in_words(
				len(waiting),
				_("1 customer's request says so too."),
				_("{0} customers' requests say so too."),
			)
		)
	if told:
		said.append(_("Whoever wrote it down gets a note under the bell."))
	return {"said": " ".join(said)}


def _waiting_for(order):
	"""The customers' requests whose goods come with this Purchase Order, whoever may read them."""
	company = frappe.db.get_value(ORDER, order, "company")
	items = frappe.get_all(
		"Purchase Order Item", filters={"parent": order, "parenttype": ORDER}, pluck="item_code"
	)
	memo = {}
	found = frappe.get_all(
		REQUEST,
		filters={"company": company, "item": ("in", items or [""]), "status": customer_requests.ON_REQUEST},
		fields=[
			"name",
			"item",
			"company",
			"material_request",
			"covered_by",
			"customers",
			"customer_name",
			"owner",
		],
		order_by="creation asc",
		limit=MOST_LOOKED_AT,
	)
	return [row for row in found if guided._buying(row, memo).get("order") == order]


def customers_behind(order):
	"""How many customers wait for the goods of this order."""
	return sum(max(cint(doc.customers), 1) for doc in _waiting_for(order))


def _tell_who_wrote_it(request, words):
	"""A note under the bell for a colleague at a desk who wrote the request down. The person who has just
	written the day knows it, and an online shop's login is nobody's."""
	if request.owner == frappe.session.user or not frappe.db.exists(
		"User", {"name": request.owner, "enabled": 1, "user_type": "System User"}
	):
		return False
	enqueue_create_notification(
		[request.owner],
		{
			"type": "Alert",
			"subject": _("What {0} asked for: {1}").format(escape_html(request.customer_name or ""), words),
			"document_type": REQUEST,
			"document_name": request.name,
		},
	)
	return True
