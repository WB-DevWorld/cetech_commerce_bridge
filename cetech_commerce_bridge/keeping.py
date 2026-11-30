# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Clearing customers' details the store app no longer needs, after the days a person sets.

Off until someone sets the days: on a Store Connection, under Orders, Clear Customers' Details
After (Days) is 0, which means never. With a number of days above 0, once a day:

- **Store orders** of that store that are settled (a draft Sales Order was made, a person dealt
  with it by hand, or Not for ERPNext) and were not read or changed for that many days lose the store's whole record and the
  customer's name, email, phone and note, and the area the Delivery Engine priced the delivery for,
  also on the order's title and in its change history.
  Their number, state, dates, money, payment reference, delivery method and links to the ERPNext
  Customer and Sales Order stay, so the overview's counts and the payment checks work as before. A Made order's customer is
  in ERPNext, which keeps its own Customer, Contact and Address, and the customer's note in a
  comment on the Sales Order: the store app keeps no second copy.
  A new reading of the same order from the store fills everything again (`keep_order`).
- **Messages** from that store that are finished (Handled or Set Aside) and had nothing happen to
  them for that many days lose their content. What they were about, when, their fingerprint (so a
  repeat is still dropped) and their history stay.

Orders waiting or needing a person, and messages waiting or failed, are left alone. Nothing in
ERPNext is touched: no Customer, Contact, Address or Sales Order. Each cleared record says when, in
Details Cleared On (orders) or Content Cleared On (messages). The connection's What Was Last
Cleared says how many, when there were any.

Store-neutral: what is cleared is the store app's own lists, for every kind of store.
"""

import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, formatdate, get_datetime, now_datetime

from cetech_commerce_bridge.receiving import HANDLED, MESSAGE, SET_ASIDE
from cetech_commerce_bridge.wording import in_words

CONNECTION = "Bridge Store Connection"
ORDER = "Bridge Store Order"
SETTLED = ("Made", "Dealt With by Hand", "Not for ERPNext")
FINISHED = (HANDLED, SET_ASIDE)
# What a settled order no longer needs. The title holds the customer's name too.
ORDER_DETAILS = (
	"store_record",
	"customer_name",
	"customer_email",
	"customer_phone",
	"customer_note",
	# The town and region the Delivery Engine priced the delivery for (woocommerce/delivery.py).
	"de_area",
)
# Fields whose earlier values an order's change history may hold (the store's record never is:
# Frappe does not keep the history of a Code field).
HISTORY_FIELDS = ("title", "customer_name", "customer_email", "customer_phone", "customer_note", "de_area")


def clear_due_stores(commit=True):
	"""Scheduler, daily: clear what every store whose connection has a number of days no longer needs."""
	for store in frappe.get_all(
		CONNECTION, filters={"clear_details_after_days": (">", 0)}, pluck="external_instance"
	):
		clear_store(store, commit=commit)


def clear_store(store, now=None, commit=True):
	"""Clear one store's settled orders and finished messages older than its days. Returns counts."""
	days = cint(frappe.db.get_value(CONNECTION, store, "clear_details_after_days"))
	if days <= 0:
		return {"orders": 0, "messages": 0}
	now = get_datetime(now) if now else now_datetime()
	before = add_days(now, -days)
	orders = sum(1 for name in _settled_orders(store, before) if _clear_order(name, now))
	messages = 0
	for name in _finished_messages(store, before):
		frappe.db.set_value(
			MESSAGE, name, {"payload": None, "content_cleared_on": now}, update_modified=False
		)
		messages += 1
	if orders or messages:
		frappe.db.set_value(
			CONNECTION,
			store,
			"last_cleared_note",
			_(
				"On {0}, customers' details were cleared: store orders {1}, messages {2}. Nothing had happened to them for {3} or more."
			).format(formatdate(now), orders, messages, in_words(days, _("1 day"), _("{0} days"))),
			update_modified=False,
		)
	if commit:
		frappe.db.commit()
	return {"orders": orders, "messages": messages}


def _settled_orders(store, before):
	return frappe.db.sql_list(
		f"""select name from `tab{ORDER}`
		where external_instance = %(store)s and intake_state in %(settled)s
			and details_cleared_on is null and modified < %(before)s
			and (last_read_on is null or last_read_on < %(before)s)
		order by name""",
		{"store": store, "settled": SETTLED, "before": before},
	)


def _finished_messages(store, before):
	return frappe.db.sql_list(
		f"""select name from `tab{MESSAGE}`
		where external_instance = %(store)s and status in %(finished)s
			and content_cleared_on is null and modified < %(before)s
			and (last_received_on is null or last_received_on < %(before)s)
		order by name""",
		{"store": store, "finished": FINISHED, "before": before},
	)


def _clear_order(name, now):
	"""Clear one order the way the store app writes orders. True when it was cleared."""
	order = frappe.get_doc(ORDER, name)
	if order.intake_state not in SETTLED:
		return False
	order.update({field: None for field in ORDER_DETAILS})
	order.title = _("Order {0}").format(order.order_number or order.store_order_id)[:140]
	order.details_cleared_on = now
	order.flags.from_orders = True
	# Only its own fields change: an ERPNext record it links to is not looked at again.
	order.flags.ignore_links = True
	# No new entry in its history, which would hold the details that were just cleared.
	order.save(ignore_permissions=True, ignore_version=True)
	_clear_history(name)
	return True


def _clear_history(name):
	"""Take the cleared fields' earlier values out of the order's change history; keep the rest."""
	for version in frappe.get_all(
		"Version", filters={"ref_doctype": ORDER, "docname": name}, fields=["name", "data"]
	):
		try:
			data = json.loads(version.data or "{}")
		except ValueError:
			continue
		changed = data.get("changed") or []
		kept = [row for row in changed if not (row and row[0] in HISTORY_FIELDS)]
		if len(kept) == len(changed):
			continue
		data["changed"] = kept
		frappe.db.set_value(
			"Version",
			version.name,
			"data",
			frappe.as_json(data, indent=None, separators=(",", ":")),
			update_modified=False,
		)
