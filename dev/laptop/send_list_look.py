"""Put one example change in every status on a laptop site, for a look at the send list.

Local stack only; it refuses any site that is not named below. Nothing is sent anywhere: a
stand-in answers in place of a store. Run inside a container that has this app, from the bench
`sites` directory:

    SEND_LIST_SITE=sendlist.localhost ../env/bin/python ../apps/cetech_commerce_bridge/dev/laptop/send_list_look.py seed
    SEND_LIST_SITE=sendlist.localhost ../env/bin/python ../apps/cetech_commerce_bridge/dev/laptop/send_list_look.py login
    SEND_LIST_SITE=sendlist.localhost ../env/bin/python ../apps/cetech_commerce_bridge/dev/laptop/send_list_look.py remove

`seed` makes two example stores, two example categories, a PIM Manager and a PIM Editor login
without a password, and the changes.
`login` prints the path of a link that signs the Manager login in once, good for ten minutes;
`login editor` does the same for a PIM Editor login, for a look at what an Editor is shown.
`remove` deletes the changes, the stores and the categories, and disables the login.
"""

import os
import sys
from unittest.mock import patch

import frappe

SITE = os.environ.get("SEND_LIST_SITE", "")
LOCAL_SITES = ("sendlist.localhost", "pilot.localhost", "rehearsal.localhost")
SYSTEM = "look_shop_system"
LIVE_STORE = "look_shop"
QUIET_STORE = "look_shop_not_live"
LOGIN = "look.manager@sendlist.test"
EDITOR = "look.editor@sendlist.test"
CATEGORIES = (("look_hand_tools", "Example: Hand Tools"), ("look_power_tools", "Example: Power Tools"))


class StandIn:
	"""Answers in place of a store, from a list."""

	def __init__(self, answers):
		self.answers = list(answers)

	def send(self, change):
		return self.answers.pop(0)


def seed():
	from cetech_commerce_bridge.sending import (
		CHANGE,
		OUTCOME_FAILED,
		OUTCOME_NOT_CONFIRMED,
		OUTCOME_REFUSED,
		OUTCOME_SENT,
	)
	from cetech_commerce_bridge.sending.outbox import cancel_change, enqueue_change
	from cetech_commerce_bridge.sending.senders import SendResult
	from cetech_commerce_bridge.sending.worker import process_change

	if frappe.db.exists(CHANGE, {"external_instance": ("in", (LIVE_STORE, QUIET_STORE))}):
		sys.exit("The example changes are already there. Run `remove` first.")
	_stores()
	_login()

	def listed(store, title, key, **kwargs):
		return enqueue_change(
			external_instance=store,
			operation=kwargs.pop("operation", "catalogue.product.save"),
			business_key=key,
			title=title,
			payload=kwargs.pop("payload", {"title": title}),
			**kwargs,
		)["name"]

	# With no sender installed, as on every real site today.
	listed(LIVE_STORE, "Example: Work Gloves", "product:work-gloves")
	listed(QUIET_STORE, "Example: Heavy Duty Gloves", "product:heavy-duty-gloves")

	answers = [
		SendResult(OUTCOME_SENT, external_reference="4512"),
		SendResult(OUTCOME_FAILED, error_code="busy", message="The store did not answer in time."),
		SendResult(
			OUTCOME_REFUSED,
			error_code="unknown_category",
			message="The store has no category Hand Protection.",
		),
		SendResult(
			OUTCOME_NOT_CONFIRMED, error_code="no_answer", message="No answer came back from the store."
		),
		SendResult(
			OUTCOME_NOT_CONFIRMED, error_code="no_answer", message="No answer came back from the store."
		),
	]
	stand_in = StandIn(answers)
	with (
		patch("cetech_commerce_bridge.sending.senders.registered_senders", return_value={SYSTEM: "stand-in"}),
		patch("cetech_commerce_bridge.sending.senders.get_sender", return_value=stand_in),
		patch("cetech_commerce_bridge.sending.senders.sender_held_reason", return_value=None),
	):
		for title, key in (
			("Example: Safety Boots, sent", "product:safety-boots"),
			("Example: Claw Hammer, will be tried again", "product:claw-hammer"),
			("Example: Rain Coat, refused by the store", "product:rain-coat"),
			("Example: Tape Measure, no answer came back", "product:tape-measure"),
		):
			process_change(listed(LIVE_STORE, title, key), commit=False)

		listed(LIVE_STORE, "Example: Paint Brush, first text", "product:paint-brush", revision=1)
		listed(LIVE_STORE, "Example: Paint Brush, corrected text", "product:paint-brush", revision=2)

		cancel_change(listed(LIVE_STORE, "Example: Wheelbarrow", "product:wheelbarrow"), note="Example.")

		first = listed(
			LIVE_STORE,
			"Example: order 1001 packed",
			"order:1001",
			operation="order.status.tell",
			payload={"step": "packed"},
			replaces_older=False,
		)
		listed(
			LIVE_STORE,
			"Example: order 1001 dispatched",
			"order:1001",
			operation="order.status.tell",
			payload={"step": "dispatched"},
			replaces_older=False,
		)
		process_change(first, commit=False)

		# The store's reference: one kept, and one that does not agree with what the PIM holds.
		_categories()
		for (code, title), reference in zip(CATEGORIES, ("417", "902"), strict=True):
			stand_in.answers.append(SendResult(OUTCOME_SENT, external_reference=reference))
			process_change(
				listed(
					LIVE_STORE,
					f"{title}, category",
					f"category:{code}",
					operation="catalogue.category.save",
					subject_doctype="PIM Category",
					subject_name=code,
					store_entity_type="category",
				),
				commit=False,
			)
	frappe.db.commit()
	for row in frappe.get_all(
		CHANGE,
		filters={"external_instance": ("in", (LIVE_STORE, QUIET_STORE))},
		fields=["title", "status", "held_for"],
		order_by="creation asc",
	):
		print(f"{row.status:16} {row.held_for or '':34} {row.title}")
	if frappe.db.exists("DocType", "Bridge Incoming Message"):
		_incoming()


def _incoming():
	"""From 0.4.0: one example message in every status, and an example connection.

	The connection's key is made up here and reaches nothing: the address is example.com.
	"""
	from cetech_commerce_bridge.receiving import MESSAGE
	from cetech_commerce_bridge.receiving.inbox import record_message, set_aside

	examples = (
		("order.created", "order:1001", "Received", None),
		("order.updated", "order:1002", "Will Retry", "The order's customer is not known yet."),
		("payment.completed", "order:1003", "Needs Attention", "No order 1003 in ERPNext."),
		("order.created", "order:1004", "Handled", None),
		("order.created", "order:1005", "Set Aside", None),
	)
	for number, (topic, about, status, error) in enumerate(examples, start=1):
		name = record_message(
			external_instance=LIVE_STORE,
			topic=topic,
			business_key=about,
			event_id=f"look-{number}",
			payload={"id": 1000 + number, "status": "processing", "total": "250.00", "currency": "GHS"},
		)["name"]
		if status == "Set Aside":
			set_aside(name, note="Example: a test order placed on the shop.")
		elif status != "Received":
			frappe.db.set_value(
				MESSAGE,
				name,
				{
					"status": status,
					"held_for": "",
					"attempts": 5 if status == "Needs Attention" else 1,
					"last_error": error,
					"result_note": "Example: the order was recorded." if status == "Handled" else None,
				},
			)
	frappe.db.set_value("PIM External Instance", LIVE_STORE, "base_url", "https://look-shop.example.com")
	if not frappe.db.exists("Bridge Store Connection", LIVE_STORE):
		frappe.get_doc(
			{
				"doctype": "Bridge Store Connection",
				"external_instance": LIVE_STORE,
				"consumer_key": "ck_" + frappe.generate_hash(length=40),
				"consumer_secret": "cs_" + frappe.generate_hash(length=40),
			}
		).insert(ignore_permissions=True)
	frappe.db.commit()
	for row in frappe.get_all(
		MESSAGE, filters={"external_instance": LIVE_STORE}, fields=["title", "status", "held_for"]
	):
		print(f"message {row.status:16} {row.held_for or '':32} {row.title}")


def login(who="manager"):
	from frappe.www.login import _generate_temporary_login_link

	email = EDITOR if who == "editor" else LOGIN
	if frappe.db.exists("User", email):
		_enable(email)
		frappe.db.commit()
	link = _generate_temporary_login_link(email, 10)
	print(link[link.index("/api/method") :])


def remove():
	from cetech_commerce_bridge.sending import ATTEMPT, CHANGE

	names = frappe.get_all(
		CHANGE, filters={"external_instance": ("in", (LIVE_STORE, QUIET_STORE))}, pluck="name"
	)
	if names:
		frappe.db.delete(ATTEMPT, {"outgoing_change": ("in", names)})
		frappe.db.delete(CHANGE, {"name": ("in", names)})
	if frappe.db.exists("DocType", "Bridge Incoming Message"):
		messages = frappe.get_all(
			"Bridge Incoming Message",
			filters={"external_instance": ("in", (LIVE_STORE, QUIET_STORE))},
			pluck="name",
		)
		if messages:
			frappe.db.delete("Bridge Handling Attempt", {"incoming_message": ("in", messages)})
			frappe.db.delete("Bridge Incoming Message", {"name": ("in", messages)})
		for store in (LIVE_STORE, QUIET_STORE):
			if frappe.db.exists("Bridge Store Connection", store):
				frappe.delete_doc("Bridge Store Connection", store, ignore_permissions=True, force=True)
	for store in (LIVE_STORE, QUIET_STORE):
		frappe.db.delete("PIM External Entity Mapping", {"external_instance": store})
		frappe.db.delete("PIM Sync Log", {"external_instance": store})
		frappe.db.delete("PIM External Instance", {"name": store})
	for code, _title in CATEGORIES:
		frappe.db.delete("PIM Category", {"name": code})
	frappe.db.delete("PIM External System", {"name": SYSTEM})
	for email in (LOGIN, EDITOR):
		if frappe.db.exists("User", email):
			frappe.db.set_value("User", email, "enabled", 0)
	frappe.db.commit()
	print(f"removed {len(names)} changes, the two example stores, and disabled the look logins")


def _stores():
	if not frappe.db.exists("PIM External System", SYSTEM):
		frappe.get_doc(
			{
				"doctype": "PIM External System",
				"system_code": SYSTEM,
				"system_name": "Example shop system (send list look)",
				"system_kind": "Commerce",
				"enabled": 1,
			}
		).insert()
	for code, name, mode in (
		(LIVE_STORE, "Example shop (send list look)", "Live"),
		(QUIET_STORE, "Example shop, not live (send list look)", "Disabled"),
	):
		if not frappe.db.exists("PIM External Instance", code):
			frappe.get_doc(
				{
					"doctype": "PIM External Instance",
					"instance_code": code,
					"instance_name": name,
					"external_system": SYSTEM,
					"environment": "Development",
					"outbound_mode": mode,
					"enabled": 1,
				}
			).insert()


def _categories():
	"""Two example categories. The second already has a store reference, entered by hand."""
	for code, title in CATEGORIES:
		if not frappe.db.exists("PIM Category", code):
			frappe.get_doc(
				{"doctype": "PIM Category", "category_code": code, "category_name": title, "enabled": 1}
			).insert()
	held = {
		"external_instance": LIVE_STORE,
		"internal_doctype": "PIM Category",
		"internal_name": CATEGORIES[1][0],
		"external_entity_type": "category",
	}
	if not frappe.db.exists("PIM External Entity Mapping", held):
		frappe.get_doc({"doctype": "PIM External Entity Mapping", **held, "external_id": "55"}).insert()


def _enable(email):
	"""Switch a look login on again. The site remembers a login as switched off until its
	remembered copy is cleared; without this the sign-in link answers with an error page."""
	frappe.db.set_value("User", email, "enabled", 1)
	frappe.clear_cache(user=email)


def _login():
	for email, last_name, role in ((LOGIN, "Manager", "PIM Manager"), (EDITOR, "Editor", "PIM Editor")):
		if frappe.db.exists("User", email):
			_enable(email)
			continue
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Look",
				"last_name": last_name,
				"send_welcome_email": 0,
				"user_type": "System User",
				"roles": [{"doctype": "Has Role", "role": role}],
			}
		).insert(ignore_permissions=True)


if __name__ == "__main__":
	if SITE not in LOCAL_SITES:
		sys.exit(f"Set SEND_LIST_SITE to one of: {', '.join(LOCAL_SITES)}")
	command = sys.argv[1] if len(sys.argv) > 1 else ""
	if command not in ("seed", "login", "remove"):
		sys.exit("Say what to do: seed, login or remove")
	frappe.init(SITE)
	frappe.connect()
	frappe.set_user("Administrator")
	try:
		if command == "login":
			login(sys.argv[2] if len(sys.argv) > 2 else "manager")
		else:
			{"seed": seed, "remove": remove}[command]()
	finally:
		frappe.destroy()
