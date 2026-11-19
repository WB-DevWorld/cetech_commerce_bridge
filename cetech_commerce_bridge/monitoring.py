# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Alerts: tell every PIM Manager when something needs a person, in the bell (top right).

Every hour the store app counts what needs a person. When a count has gone up since the last
time, each PIM Manager gets one notification that says which counts went up and by how much.
A count that stays or goes down tells nobody anything. Switched off and on in Bridge Alerts.
No email is sent.
"""

import json

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.utils import cint, now_datetime

SETTINGS = "Bridge Alerts"

# What is counted: a label, a record type, and the filters of the count.
WATCHES = (
	("Changes needing attention", "Bridge Outgoing Change", {"status": "Needs Attention"}),
	("Changes not confirmed", "Bridge Outgoing Change", {"status": "Not Confirmed"}),
	("Store reference problems", "Bridge Outgoing Change", {"status": "Sent", "id_problem": ("is", "set")}),
	("Messages needing attention", "Bridge Incoming Message", {"status": "Needs Attention"}),
	("Open differences", "Bridge Difference", {"state": "Open"}),
	("Failed readings of a store", "Bridge Import Run", {"status": "Failed"}),
)


def check():
	"""Scheduler, hourly. Returns the counts that went up, by label."""
	settings = frappe.get_single(SETTINGS)
	counts = current_counts()
	before = json.loads(settings.last_counts or "{}")
	risen = {
		label: (before.get(label, 0), now) for label, now in counts.items() if now > before.get(label, 0)
	}
	if risen and cint(settings.alerts_on):
		tell_managers(risen)
	frappe.db.set_single_value(
		SETTINGS, {"last_counts": json.dumps(counts, sort_keys=True), "last_checked_on": now_datetime()}
	)
	return risen


def current_counts():
	counts = {}
	for label, doctype, filters in WATCHES:
		if frappe.db.exists("DocType", doctype):
			counts[label] = frappe.db.count(doctype, filters)
	return counts


def tell_managers(risen):
	managers = managers_to_tell()
	if not managers:
		return
	lines = "".join(
		f"<li>{frappe.utils.escape_html(_(label))}: {now} {_('(was {0})').format(before)}</li>"
		for label, (before, now) in risen.items()
	)
	enqueue_create_notification(
		managers,
		{
			"type": "Alert",
			"subject": _("The store app has something for you: {0}").format(
				", ".join(_(label).lower() for label in risen)
			),
			"email_content": f"<ul>{lines}</ul>",
			"link": "/desk/store-app-overview",
			"document_type": SETTINGS,
			"document_name": SETTINGS,
		},
	)


def managers_to_tell():
	"""Every enabled login holding PIM Manager, by email."""
	users = frappe.get_all(
		"Has Role", filters={"role": "PIM Manager", "parenttype": "User"}, pluck="parent", distinct=True
	)
	return frappe.get_all(
		"User",
		filters={"name": ("in", users or [""]), "enabled": 1, "user_type": "System User"},
		pluck="email",
	)
