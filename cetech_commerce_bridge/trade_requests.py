# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A business's request for a trade account, sent by a shop (docs/TRADE_PRICES.md; Bridge issue 92, T9).

The shop sends ``POST /api/method/cetech_commerce_bridge.trade_requests.receive`` with the login named
under The Shop's Login for Trade Requests on its Store Connection, whose only role is **Trade Request
Sender**, and a JSON body:

``business_name, contact_name, phone, email, town, region, tin, what_the_business_does,
what_and_how_much, medusa_customer_id, request_id`` (each required) and ``registration_number``
(may be left out).

It comes in as a **Lead** for the sales team, marked as a trade account request, with a **Bridge
Trade Request** beside it that keeps everything the shop sent. The answer is
``{"received": true, "reference": "<the Lead>"}``, which ERPNext wraps in ``message``. The same
``request_id`` sent again answers the same, and makes nothing new. An email that already has a Lead
gets the request on that Lead, but then nothing is linked by itself: the request is marked Sales
Staff Must Check Who This Is, as it is when a Lead has requests from two customers at the store,
because anyone signed in can type someone else's email. Otherwise, when the sales team makes a
Customer from the Lead, the store's customer number is linked to it (``medusa/trade_customers.py``);
putting it in a trade group is the sales team's approval.

Off until a System Manager ticks Receive Trade Account Requests from This Store.
"""

import re

import frappe
from frappe import _
from frappe.utils import now_datetime, validate_email_address

from cetech_commerce_bridge.medusa.client import CONNECTION

ROLE = "Trade Request Sender"
REQUEST = "Bridge Trade Request"
REQUIRED = (
	"business_name",
	"contact_name",
	"phone",
	"email",
	"town",
	"region",
	"tin",
	"what_the_business_does",
	"what_and_how_much",
	"medusa_customer_id",
	"request_id",
)
OPTIONAL = ("registration_number",)
LONGEST = {"what_the_business_does": 2000, "what_and_how_much": 2000}
SHORT = 140
CUSTOMER_NUMBER = re.compile(r"^cus_[A-Za-z0-9]{1,60}$")
REQUEST_NUMBER = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")


@frappe.whitelist(methods=["POST"])
def receive(**body):
	"""The shop's request. Returns ``{"received": True, "reference": <Lead>}``."""
	user = frappe.session.user
	if user == "Guest" or ROLE not in frappe.get_roles(user):
		frappe.throw(_("This login may not send trade account requests."), frappe.PermissionError)
	store = frappe.db.get_value(
		CONNECTION, {"trade_requests_from": user, "receive_trade_requests": 1}, "name"
	)
	if not store:
		frappe.throw(_("The shop's trade account requests are not switched on."), frappe.PermissionError)
	values = _checked(body)
	found = frappe.db.get_value(
		REQUEST, {"request_id": values["request_id"]}, ["lead", "external_instance"], as_dict=True
	)
	if found:
		if found.external_instance != store:
			frappe.throw(_("That request number belongs to another shop."), frappe.ValidationError)
		return {"received": True, "reference": found.lead}
	lead, was_there = _lead(values, store)
	why = _why_check(lead, values["medusa_customer_id"], was_there)
	frappe.get_doc(
		{
			"doctype": REQUEST,
			**values,
			"external_instance": store,
			"received_on": now_datetime(),
			"lead": lead,
			"needs_checking": int(bool(why)),
			"why_check": why,
		}
	).insert(ignore_permissions=True)
	return {"received": True, "reference": lead}


def _checked(body):
	values, missing = {}, []
	for field in (*REQUIRED, *OPTIONAL):
		value = body.get(field)
		value = "" if value is None else str(value).strip()
		if not value and field in REQUIRED:
			missing.append(field)
		if len(value) > LONGEST.get(field, SHORT):
			frappe.throw(_("{0} is too long.").format(field), frappe.ValidationError)
		values[field] = value
	if missing:
		frappe.throw(_("Missing: {0}.").format(", ".join(missing)), frappe.ValidationError)
	if not validate_email_address(values["email"]):
		frappe.throw(_("The email address is not one."), frappe.ValidationError)
	if not CUSTOMER_NUMBER.match(values["medusa_customer_id"]):
		frappe.throw(_("medusa_customer_id begins with cus_."), frappe.ValidationError)
	if not REQUEST_NUMBER.match(values["request_id"]):
		frappe.throw(_("request_id has letters, digits and _ . : - only."), frappe.ValidationError)
	return values


def _lead(values, store):
	"""The Lead the request goes on: one of the same email if there is one, else a new one."""
	words = _(
		"Trade account request from the shop {0} (request {1}). Business: {2}. TIN: {3}. Registration number: {4}. "
		"What the business does: {5}. What they buy, and how much: {6}. Approve by making a Customer from this Lead "
		"and putting it in a trade group."
	).format(
		store,
		values["request_id"],
		values["business_name"],
		values["tin"],
		values["registration_number"] or _("not given"),
		values["what_the_business_does"],
		values["what_and_how_much"],
	)
	lead = frappe.db.get_value("Lead", {"email_id": values["email"]}, "name")
	was_there = bool(lead)
	if not lead:
		doc = frappe.get_doc(
			{
				"doctype": "Lead",
				"first_name": values["contact_name"],
				"company_name": values["business_name"],
				"email_id": values["email"],
				"mobile_no": values["phone"],
				"city": values["town"],
				"state": values["region"],
				"type": "Client",
				"request_type": "Other",
				"qualification_status": "Unqualified",
			}
		)
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		lead = doc.name
	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Comment",
			"reference_doctype": "Lead",
			"reference_name": lead,
			"content": frappe.utils.escape_html(words),
		}
	).insert(ignore_permissions=True)
	return lead, was_there


def _why_check(lead, customer_id, was_there):
	"""Why a person must check who sent this before the store's customer is linked, or "".

	Anyone signed in at the shop can type a known business's email. A Lead that was there before the
	request, or one that has requests from another customer at the store, links nothing by itself."""
	if was_there and not frappe.db.exists(REQUEST, {"lead": lead, "medusa_customer_id": customer_id}):
		return _("The email already had a Lead in ERPNext before this customer at the store asked.")
	if frappe.db.exists(REQUEST, {"lead": lead, "medusa_customer_id": ("!=", customer_id)}):
		return _("This Lead has requests from more than one customer at the store.")
	return ""


def ensure_role():
	"""The role the shop's login has, and nothing else: it may send requests here and read nothing."""
	if not frappe.db.exists("Role", ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 0}).insert(
			ignore_permissions=True
		)
