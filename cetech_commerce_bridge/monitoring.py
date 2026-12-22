# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Alerts: tell people when something needs a person, in the bell (top right).

Every hour the store app counts what needs a person. When a count has gone up since the last
time, the people that count is for get one notification that says which of their counts went up
and by how much. PIM Managers are told about every count. Sales Managers are told about store
orders (Frank's choice of 23 Nov 2026): orders waiting for a person and payments to check. A count
that stays or goes down tells nobody anything. Switched off and on in Bridge Alerts.

By email as well only when Also by Email is ticked in Bridge Alerts (plan of 11 Dec 2026, section
4.7), and only while the site has an outgoing email account: Frappe's bell sends no email for an
alert, so the store app sends one itself. Without an account, the bell alone tells them.
"""

import json

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.utils import cint, now_datetime

SETTINGS = "Bridge Alerts"
MANAGERS = ("PIM Manager",)
ORDER_PEOPLE = ("PIM Manager", "Sales Manager")
OVERVIEW = "/desk/store-app-overview"
ORDERS_LIST = "/desk/bridge-store-order?intake_state=Needs%20a%20Person"

# What is counted: a label, a record type, the filters of the count, and who is told.
WATCHES = (
	("Changes needing attention", "Bridge Outgoing Change", {"status": "Needs Attention"}, MANAGERS),
	("Changes not confirmed", "Bridge Outgoing Change", {"status": "Not Confirmed"}, MANAGERS),
	(
		"Store reference problems",
		"Bridge Outgoing Change",
		{"status": "Sent", "id_problem": ("is", "set")},
		MANAGERS,
	),
	("Messages needing attention", "Bridge Incoming Message", {"status": "Needs Attention"}, MANAGERS),
	("Open differences", "Bridge Difference", {"state": "Open"}, MANAGERS),
	("Failed readings of a store", "Bridge Import Run", {"status": "Failed"}, MANAGERS),
	("Pictures that could not be copied", "Bridge Picture Copy", {"state": "Failed"}, MANAGERS),
	(
		"Store orders needing a person",
		"Bridge Store Order",
		{"intake_state": "Needs a Person"},
		ORDER_PEOPLE,
	),
	(
		"Payments to check",
		"Bridge Store Order",
		{"intake_state": "Needs a Person", "payment_problem": 1},
		ORDER_PEOPLE,
	),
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
		tell(risen, by_email=cint(settings.get("email_alerts")))
	frappe.db.set_single_value(
		SETTINGS, {"last_counts": json.dumps(counts, sort_keys=True), "last_checked_on": now_datetime()}
	)
	return risen


def counts_in_words(recorded):
	"""The counts of the last hourly check, one to a line, in the order they are watched."""
	try:
		counts = json.loads(recorded or "{}")
	except ValueError:
		counts = {}
	if not counts:
		return _("Nothing has been counted yet. The hourly count fills this in.")
	return "\n".join(
		f"{_(label)}: {counts[label]}" for label, _doctype, _filters, _roles in WATCHES if label in counts
	)


def current_counts():
	counts = {}
	for label, doctype, filters, _roles in WATCHES:
		if frappe.db.exists("DocType", doctype):
			counts[label] = frappe.db.count(doctype, filters)
	return counts


def tell(risen, by_email=False):
	"""One notification for each person, naming only the counts that are for them; with `by_email`,
	the same by email."""
	roles_of = {label: roles for label, _doctype, _filters, roles in WATCHES}
	labels_of = {}
	for label in risen:
		for email in people_to_tell(roles_of.get(label, MANAGERS)):
			labels_of.setdefault(email, []).append(label)
	together = {}
	for email, labels in labels_of.items():
		together.setdefault(tuple(labels), []).append(email)
	for labels, people in together.items():
		_notify(people, {label: risen[label] for label in labels}, by_email=by_email)


def _notify(people, risen, by_email=False):
	lines = "".join(
		f"<li>{frappe.utils.escape_html(_(label))}: {now} {_('(was {0})').format(before)}</li>"
		for label, (before, now) in risen.items()
	)
	only_orders = all(_is_order_count(label) for label in risen)
	subject = _("The store app has something for you: {0}").format(
		", ".join(_(label).lower() for label in risen)
	)
	link = ORDERS_LIST if only_orders else OVERVIEW
	enqueue_create_notification(
		people,
		{
			"type": "Alert",
			"subject": subject,
			"email_content": f"<ul>{lines}</ul>",
			"link": link,
			"document_type": SETTINGS,
			"document_name": SETTINGS,
		},
	)
	if by_email:
		send_email(people, subject, lines, link)


def send_email(people, subject, lines, link):
	"""The alert by email, one message to each person. Returns True when it was queued.

	Nothing is sent while the site has no outgoing email account; the bell still tells them. A
	failure is written to the Error Log and never stops the hourly count."""
	from frappe.email.doctype.email_account.email_account import EmailAccount

	if not people or not EmailAccount.find_outgoing():
		return False
	address = frappe.utils.get_url(link)
	message = (
		f"<p>{frappe.utils.escape_html(subject)}</p><ul>{lines}</ul>"
		f'<p><a href="{frappe.utils.escape_html(address)}">{frappe.utils.escape_html(_("Open the store app"))}</a></p>'
	)
	try:
		for person in people:
			frappe.sendmail(recipients=[person], subject=subject, message=message, now=False)
	except Exception:
		frappe.log_error(title="Bridge: alert by email")
		return False
	return True


def _is_order_count(label):
	return any(row[0] == label and row[1] == "Bridge Store Order" for row in WATCHES)


def people_to_tell(roles):
	"""Every enabled desk login holding one of these roles, by email."""
	users = frappe.get_all(
		"Has Role",
		filters={"role": ("in", list(roles)), "parenttype": "User"},
		pluck="parent",
		distinct=True,
	)
	return frappe.get_all(
		"User",
		filters={"name": ("in", users or [""]), "enabled": 1, "user_type": "System User"},
		pluck="email",
	)


def managers_to_tell():
	"""Every enabled login holding PIM Manager, by email."""
	return people_to_tell(MANAGERS)
