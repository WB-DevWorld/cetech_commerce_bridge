# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Signed webhooks from a WooCommerce store: the receiver, the door and the order handler.

No store is reached: each message is signed here with the secret the test types on the store's
connection, as WooCommerce would sign it.
"""

import json
from unittest.mock import patch

import frappe
from frappe.app import make_form_dict
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from cetech_commerce_bridge.receiving import HANDLED, MESSAGE, door
from cetech_commerce_bridge.receiving.receivers import NO_SECRET, NotGenuine
from cetech_commerce_bridge.receiving.worker import process_message
from cetech_commerce_bridge.tests.test_orders import CONNECTION, OrdersCase, order
from cetech_commerce_bridge.woocommerce.order_messages import order_changed
from cetech_commerce_bridge.woocommerce.orders import MADE, ORDER, WAITING
from cetech_commerce_bridge.woocommerce.receiver import Receiver, signature_of

SECRET = "test-webhook-secret"
RECEIVERS = "cetech_commerce_bridge.receiving.receivers.registered_receivers"
RECEIVER = "cetech_commerce_bridge.woocommerce.receiver.Receiver"


class WebhookCase(OrdersCase):
	def setUp(self):
		super().setUp()
		frappe.db.sql(
			f"update `tab{MESSAGE}` set status = 'Set Aside' where status in ('Received', 'Will Retry')"
		)
		self.type_secret(SECRET)

	def type_secret(self, secret):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.webhook_secret = secret
		doc.save(ignore_permissions=True)

	def signed(self, record, topic="order.created", secret=SECRET, signature=None):
		body = json.dumps(record).encode()
		headers = {
			"x-wc-webhook-topic": topic,
			"x-wc-webhook-signature": signature or signature_of(body, secret),
		}
		return headers, body

	def message(self, record, topic="order.created"):
		return {"store": self.store, "topic": topic, "payload": record}


class TestTheReceiver(WebhookCase):
	def test_a_signed_order_is_read_without_what_is_never_kept(self):
		headers, body = self.signed(order(9201, date_modified_gmt="2026-11-20T09:00:00"))
		[arrival] = Receiver().read(self.store, headers, body)
		self.assertEqual(arrival.topic, "order.created")
		self.assertEqual(arrival.business_key, "order:9201")
		self.assertEqual(arrival.event_id, "order:9201:2026-11-20T09:00:00:processing")
		self.assertEqual(arrival.occurred_on, "2026-11-20 09:00:00")
		self.assertNotIn("customer_ip_address", arrival.payload)
		self.assertNotIn("_links", arrival.payload)

	def test_a_wrong_or_missing_signature_is_not_genuine(self):
		headers, body = self.signed(order(9202), secret="not-the-secret")
		with self.assertRaises(NotGenuine):
			Receiver().read(self.store, headers, body)
		with self.assertRaises(NotGenuine):
			Receiver().read(self.store, {"x-wc-webhook-topic": "order.created"}, body)
		# The body changed after it was signed.
		headers, body = self.signed(order(9203))
		with self.assertRaises(NotGenuine):
			Receiver().read(self.store, headers, body.replace(b"250.00", b"1.00"))

	def test_with_no_secret_typed_nothing_is_genuine(self):
		self.type_secret("")
		headers, body = self.signed(order(9204))
		with self.assertRaises(NotGenuine):
			Receiver().read(self.store, headers, body)

	def test_the_ping_and_other_kinds_are_answered_and_not_kept(self):
		self.assertEqual(Receiver().read(self.store, {}, b"webhook_id=17"), [])
		headers, body = self.signed({"id": 5, "name": "Hammer"}, topic="product.updated")
		self.assertEqual(Receiver().read(self.store, headers, body), [])
		headers, body = self.signed({"id": 9205}, topic="order.deleted")
		self.assertEqual(Receiver().read(self.store, headers, body), [])

	def test_the_secret_is_a_password_field_of_the_connection(self):
		field = frappe.get_meta(CONNECTION).get_field("webhook_secret")
		self.assertEqual(field.fieldtype, "Password")
		self.assertNotIn(
			SECRET,
			json.dumps(frappe.db.get_value(CONNECTION, self.connection, "*", as_dict=True), default=str),
		)
		address = frappe.get_doc(CONNECTION, self.connection).webhook_address
		self.assertIn("/api/method/cetech_commerce_bridge.receiving.door.receive?store=", address)


class TestTheDoor(WebhookCase):
	def knock(self, headers, body):
		builder = EnvironBuilder(
			method="POST", data=body, headers={**headers, "Content-Type": "application/json"}
		)
		frappe.local.request = Request(builder.get_environ())
		self.addCleanup(setattr, frappe.local, "request", None)
		frappe.local.response = frappe._dict()
		frappe.local.request_ip = "192.0.2.11"
		frappe.local.form_dict = frappe._dict(cmd="cetech_commerce_bridge.receiving.door.receive")
		with patch(RECEIVERS, return_value={"orders_shop": RECEIVER}):
			answer = door.receive(store=self.store)
		return answer["status"]

	def as_the_web_server(self, store, headers, body):
		"""The whole way a shop's message takes: Frappe reads the request and calls the method itself."""
		builder = EnvironBuilder(
			method="POST",
			path="/api/method/cetech_commerce_bridge.receiving.door.receive",
			query_string={"store": store},
			data=body,
			headers={**headers, "Content-Type": "application/json"},
		)
		frappe.local.request = Request(builder.get_environ())
		self.addCleanup(setattr, frappe.local, "request", None)
		frappe.local.response = frappe._dict()
		frappe.local.request_ip = "192.0.2.13"
		make_form_dict(frappe.local.request)
		frappe.local.form_dict.cmd = "cetech_commerce_bridge.receiving.door.receive"
		with patch(RECEIVERS, return_value={"orders_shop": RECEIVER}):
			return frappe.call(door.receive, **frappe.local.form_dict)["status"]

	def test_the_address_names_the_store_of_a_json_message(self):
		headers, body = self.signed({"id": 9300, "store": "another_shop"}, topic="order.created")
		self.assertEqual(self.as_the_web_server("no_such_shop", headers, body), 401)
		self.assertEqual(self.as_the_web_server(self.store, headers, body), 200)

	def test_the_same_message_at_the_same_moment_is_answered_200(self):
		headers, body = self.signed({"id": 9301}, topic="order.created")
		kept = door.inbox.record_message
		answers = [frappe.UniqueValidationError("kept by the other one"), None]

		def busy(**values):
			trouble = answers.pop(0)
			if trouble:
				raise trouble
			return kept(**values)

		with (
			patch.object(door.inbox, "record_message", side_effect=busy),
			patch.object(frappe.db, "rollback") as undone,
		):
			self.assertEqual(self.as_the_web_server(self.store, headers, body), 200)
		undone.assert_called_once_with()

	def answer(self, store, headers, body, stated=None):
		"""The whole answer: what it says and its number."""
		builder = EnvironBuilder(method="POST", data=body, headers=headers)
		environ = builder.get_environ()
		if stated is not None:
			environ["CONTENT_LENGTH"] = str(stated)
		frappe.local.request = Request(environ)
		self.addCleanup(setattr, frappe.local, "request", None)
		frappe.local.response = frappe._dict()
		frappe.local.request_ip = "192.0.2.12"
		frappe.local.form_dict = frappe._dict(cmd="cetech_commerce_bridge.receiving.door.receive")
		with patch(RECEIVERS, return_value={"orders_shop": RECEIVER}):
			answer = door.receive(store=store)
		return answer, frappe.local.response["http_status_code"]

	def kept(self):
		return frappe.get_all(MESSAGE, filters={"external_instance": self.store}, pluck="name")

	def test_every_refused_message_gets_the_same_answer(self):
		headers, body = self.signed(order(9221), signature="AAAA")
		wrong = self.answer(self.store, headers, body)
		self.assertEqual(wrong[1], 401)
		answers = {
			"unknown": self.answer("no-such-store", headers, body),
			"no name": self.answer("", headers, body),
			"long name": self.answer("x" * 200, headers, body),
			"unsigned": self.answer(self.store, {}, body),
			"any character": self.answer(
				self.store, {**headers, "x-wc-webhook-signature": "\u00e9\u00e9"}, body
			),
		}
		self.type_secret("")
		answers["no secret"] = self.answer(self.store, headers, body)
		answers["signed with the stand-in"] = self.answer(
			self.store, *self.signed(order(9221), secret=NO_SECRET)
		)
		self.type_secret(SECRET)
		frappe.db.set_value("PIM External Instance", self.store, "enabled", 0)
		answers["switched off"] = self.answer(self.store, *self.signed(order(9221)))
		for reason, answer in answers.items():
			self.assertEqual(answer, wrong, reason)
		self.assertEqual(self.kept(), [])

	def test_the_same_look_ups_are_made_for_every_store(self):
		headers, body = self.signed(order(9222), signature="AAAA")
		self.answer(self.store, headers, body)

		def looked_up(store):
			with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
				self.answer(store, headers, body)
			return sql.call_count

		self.assertEqual(looked_up("no-such-store"), looked_up(self.store))

	def test_the_test_call_is_answered_the_same_for_every_store(self):
		known = self.answer(self.store, {}, b"webhook_id=17")
		self.assertEqual(known[1], 200)
		self.assertEqual(self.answer("no-such-store", {}, b"webhook_id=17"), known)
		self.assertEqual(self.kept(), [])

	def test_a_message_that_says_it_is_too_large_is_refused_before_it_is_read(self):
		headers, body = self.signed(order(9223))
		with patch.object(Request, "get_data", side_effect=AssertionError("read")):
			known = self.answer(self.store, headers, body, stated=door.MAX_BODY_BYTES + 1)
			unknown = self.answer("no-such-store", headers, body, stated=door.MAX_BODY_BYTES + 1)
		self.assertEqual(known[1], 413)
		self.assertEqual(known, unknown)

	def test_a_signed_order_is_kept_once_and_handled_into_a_store_order(self):
		headers, body = self.signed(order(9206))
		self.assertEqual(self.knock(headers, body), 200)
		self.assertEqual(self.knock(headers, body), 200)
		[name] = self.kept()
		self.assertEqual(process_message(name, commit=False), "handled")
		self.assertEqual(frappe.db.get_value(MESSAGE, name, "status"), HANDLED)
		self.assertEqual(frappe.db.get_value(ORDER, f"{self.store}-o-9206", "intake_state"), WAITING)

	def test_an_unsigned_order_is_turned_away_and_nothing_kept(self):
		headers, body = self.signed(order(9207), signature="AAAA")
		self.assertEqual(self.knock(headers, body), 401)
		self.assertEqual(self.kept(), [])


class TestTheOrderHandler(WebhookCase):
	def test_with_no_day_chosen_nothing_is_kept(self):
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", None)
		result = order_changed(self.message(order(9208)))
		self.assertEqual(result.outcome, "Handled")
		self.assertIn("Only Orders Placed From", result.message)
		self.assertFalse(frappe.db.exists(ORDER, f"{self.store}-o-9208"))

	def test_an_order_placed_before_the_day_is_not_kept(self):
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", "2026-12-01")
		order_changed(self.message(order(9209)))
		self.assertFalse(frappe.db.exists(ORDER, f"{self.store}-o-9209"))

	def test_kept_as_bring_in_orders_keeps_it_and_waits_for_a_person(self):
		result = order_changed(self.message(order(9210)))
		self.assertIn("new", result.message)
		self.assertEqual(self.state(9210).intake_state, WAITING)
		self.assertFalse(self.state(9210).sales_order)
		# The same order again, changed at the store: one Store Order.
		order_changed(self.message(order(9210, status="completed"), topic="order.updated"))
		self.assertEqual(
			frappe.db.count(ORDER, {"external_instance": self.store, "store_order_id": "9210"}), 1
		)
		self.assertEqual(frappe.db.get_value(ORDER, f"{self.store}-o-9210", "store_status"), "completed")

	def test_with_the_hourly_tick_a_draft_is_made_at_once_and_only_once(self):
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"read_orders_hourly": 1, "hourly_orders_from": "2026-11-19 00:00:00"},
		)
		result = order_changed(self.message(order(9211)))
		self.assertIn(MADE, result.message)
		sales_order = self.state(9211).sales_order
		self.assertTrue(sales_order)
		order_changed(self.message(order(9211), topic="order.updated"))
		self.assertEqual(self.state(9211).sales_order, sales_order)
		self.assertEqual(frappe.db.count("Sales Order", {"po_no": ("like", "%9211%")}), 1)
