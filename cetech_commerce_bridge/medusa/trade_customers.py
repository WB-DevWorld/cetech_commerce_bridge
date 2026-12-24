# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Business customers in their trade group at a Medusa store (docs/TRADE_PRICES.md; Bridge issue 92, T4).

When CETECH's sales team puts an ERPNext Customer in one of the store's trade groups, the customer is
put in that group's customer group at the store, so the group's prices apply when they sign in; when
the group changes, they are taken out again. Only a group the store app made for trade prices
(``medusa/trade_prices.py``) is ever touched, and only a customer's membership of it: a customer's
own record at the store stays closed to the Bridge.

**Which customer is which.** Only through a **Bridge Trade Customer** row: made when a Customer is made
from a trade account request the shop sent for a signed-in customer (``trade_requests.py``), or typed
by sales staff who checked it. Never from an email alone: anyone can type someone else's email into
a shop's checkout.

Off until a System Manager ticks Put Trade Customers in Their Group at This Store; and, as for
everything sent, nothing leaves until sending to the store is allowed.
"""

import frappe
from frappe import _

from cetech_commerce_bridge.medusa.client import CONNECTION, AnswerLost, StoreRefused, StoreUnreachable
from cetech_commerce_bridge.medusa.tax_lines import last_body, next_revision
from cetech_commerce_bridge.medusa.trade_prices import TRADE_GROUP
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of, stores

MEMBERSHIP = "trade.customer.groups"
LINK = "Bridge Trade Customer"
REQUEST = "Bridge Trade Request"


def queue_due_stores():
	"""Scheduler, hourly: every trade customer of every store that asks, in case a group was made since."""
	for store in stores({"set_trade_customer_groups": 1}, kind=MEDUSA):
		try:
			for link in frappe.get_all(LINK, filters={"external_instance": store}, pluck="name"):
				queue_link(link)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: Medusa trade customers for {store}")


def on_customer_change(doc, method=None):
	"""A Customer was saved. Made from a trade request: link it. Its group changed: tell the store."""
	if doc.get("lead_name"):
		link_from_request(doc)
	if not doc.has_value_changed("customer_group"):
		return
	for link in frappe.get_all(LINK, filters={"customer": doc.name}, pluck="name"):
		queue_link(link)


def link_from_request(customer):
	"""A Customer made from the Lead of a trade request: the store's customer number is now known to be theirs."""
	requests = frappe.get_all(
		REQUEST,
		filters={"lead": customer.lead_name, "medusa_customer_id": ("is", "set")},
		fields=["name", "external_instance", "medusa_customer_id", "customer", "needs_checking"],
		order_by="received_on desc",
	)
	if not requests or requests[0].customer:
		return
	request = requests[0]
	if any(row.needs_checking for row in requests) or len({row.medusa_customer_id for row in requests}) > 1:
		# Someone may have typed another business's email: staff check, then type the link themselves.
		frappe.db.set_value(REQUEST, request.name, "customer", customer.name, update_modified=False)
		return
	frappe.db.set_value(REQUEST, request.name, "customer", customer.name, update_modified=False)
	if frappe.db.exists(
		LINK,
		{"external_instance": request.external_instance, "medusa_customer_id": request.medusa_customer_id},
	):
		return
	frappe.get_doc(
		{
			"doctype": LINK,
			"external_instance": request.external_instance,
			"medusa_customer_id": request.medusa_customer_id,
			"customer": customer.name,
			"came_from": "A trade account request",
			"trade_request": request.name,
		}
	).insert(ignore_permissions=True)


def queue_link(link_name):
	"""List what groups one trade customer should be in at the store, if that changed. Returns True when listed."""
	link = frappe.db.get_value(
		LINK, link_name, ["name", "external_instance", "medusa_customer_id", "customer"], as_dict=True
	)
	if not link or kind_of(link.external_instance) != MEDUSA:
		return False
	store = link.external_instance
	if not frappe.db.get_value(CONNECTION, store, "set_trade_customer_groups"):
		return False
	group = frappe.db.get_value("Customer", link.customer, "customer_group")
	rows = frappe.get_all(
		TRADE_GROUP,
		filters={"parent": store, "parenttype": CONNECTION, "parentfield": "trade_groups"},
		fields=["customer_group", "medusa_customer_group_id", "take_off_store"],
	)
	wanted = sorted(
		row.medusa_customer_group_id
		for row in rows
		if row.medusa_customer_group_id and row.customer_group == group and not row.take_off_store
	)
	body = {"link": link.name, "customer_id": link.medusa_customer_id, "groups": wanted}
	key = f"customer:{link.medusa_customer_id}"
	if last_body(store, key, MEMBERSHIP) == body:
		return False
	if not wanted and not _had(link.name) and last_body(store, key, MEMBERSHIP) is None:
		return False
	enqueue_change(
		external_instance=store,
		operation=MEMBERSHIP,
		business_key=key,
		payload=body,
		title=_("Trade groups of {0}: {1}").format(link.customer, ", ".join(wanted) or _("none")),
		revision=next_revision(store, key, MEMBERSHIP),
	)
	return True


def _had(link_name):
	return frappe.parse_json(frappe.db.get_value(LINK, link_name, "medusa_groups") or "[]") or []


# Sending (from medusa/sender.py)
# -------------------------------


def send_membership(writer, payload):
	"""Put the customer in the groups wanted and out of those the Bridge put them in before. Keeps on the
	row, after each group, which groups they are in, so a second try does only what is left."""
	from cetech_commerce_bridge.medusa.sender import BUSY, UNSURE
	from cetech_commerce_bridge.sending import OUTCOME_FAILED, OUTCOME_REFUSED, OUTCOME_SENT
	from cetech_commerce_bridge.sending.senders import SendResult

	link = payload.get("link")
	if not frappe.db.exists(LINK, link):
		return SendResult(
			OUTCOME_REFUSED,
			error_code="no_trade_customer",
			message="The trade customer's row is gone, so nothing was sent.",
		)
	customer = payload.get("customer_id")
	wanted = list(payload.get("groups") or [])
	had = _had(link)
	try:
		for group in [group for group in had if group not in wanted]:
			writer.change_group_customers(group, remove=[customer])
			had = [one for one in had if one != group]
			_keep(link, had)
		for group in [group for group in wanted if group not in had]:
			writer.change_group_customers(group, add=[customer])
			had = [*had, group]
			_keep(link, had)
	except ValueError as exc:
		return SendResult(OUTCOME_REFUSED, error_code="bad_membership", message=f"Nothing was sent: {exc}.")
	except (StoreUnreachable, AnswerLost) as exc:
		return SendResult(
			OUTCOME_FAILED,
			error_code="unreachable",
			message=f"The store could not be reached, or its answer was lost ({exc}). Tried again later.",
			retry_after_seconds=120,
		)
	except StoreRefused as exc:
		status = exc.status or 0
		if status in BUSY or status in UNSURE:
			return SendResult(
				OUTCOME_FAILED,
				error_code=f"http_{status}",
				message=f"The store was busy or broke: {exc}. Tried again later.",
				retry_after_seconds=120,
			)
		words = f"The store said no: {exc}."
		if status in (401, 403):
			words = f"The store did not accept the key for customer groups ({exc}). Either the key may not yet put customers in groups (CETECH_Medusa issue 64), or the group was not made by the Bridge: Medusa lets the key reach only groups it made, marked commerce_bridge in their metadata."
		if status == 404:
			words = f"The store has no such customer or group ({exc}). Check the customer number on the Trade Customer row."
		return SendResult(OUTCOME_REFUSED, error_code=f"http_{status}", message=words)
	return SendResult(
		OUTCOME_SENT,
		external_reference=f"customer:{customer}",
		message=f"Customer {customer} is in {len(wanted)} trade group(s) at the store.",
	)


def _keep(link, groups):
	frappe.db.set_value(LINK, link, "medusa_groups", frappe.as_json(sorted(groups)), update_modified=False)
