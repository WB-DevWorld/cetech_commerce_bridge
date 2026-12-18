# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Signed order webhooks from a Medusa store: the receiver, the door and the order handler.

No store is reached: each message is signed here, as the Standard Webhooks package signs it, with
the secret the test types on the store's connection; the order is read from the stand-in Medusa
of tests/test_medusa.py.
"""

import base64
import json
import time
from unittest.mock import patch

import frappe
import requests
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa.order_messages import order_changed
from cetech_commerce_bridge.medusa.receiver import Receiver, secret_bytes, signature_of
from cetech_commerce_bridge.receiving import HANDLED, MESSAGE, door
from cetech_commerce_bridge.receiving.handlers import get_handler
from cetech_commerce_bridge.receiving.receivers import NotGenuine, get_receiver
from cetech_commerce_bridge.receiving.worker import process_message
from cetech_commerce_bridge.tests.test_medusa import CONNECTION, KEY, ORDER, REQUEST, Answer, OrderCase

SECRET = "whsec_" + base64.b64encode(b"medusa-test-webhook-secret-01").decode()


class WebhookCase(OrderCase):
	def setUp(self):
		super().setUp()
		frappe.db.sql(
			f"update `tab{MESSAGE}` set status = 'Set Aside' where status in ('Received', 'Will Retry')"
		)
		self.type_secret(SECRET)
		# The stand-in Medusa also answers for one order, as GET /admin/orders/{id} does.
		patcher = patch(REQUEST, side_effect=self.request)
		patcher.start()
		self.addCleanup(patcher.stop)

	def request(self, method, url, params=None, json=None, auth=None, **kwargs):
		path = url.split("/admin/", 1)[1]
		if method == "GET" and path.startswith("orders/") and auth == (KEY, ""):
			self.medusa.calls.append((method, path, dict(params or {}), json, auth))
			wanted = path.split("/", 1)[1]
			for record in self.medusa.orders:
				if record["id"] == wanted:
					return Answer(200, {"order": record})
			return Answer(404, {"type": "not_found", "message": "Order was not found"})
		return self.medusa.request(method, url, params=params, json=json, auth=auth, **kwargs)

	def type_secret(self, secret):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.webhook_secret = secret
		doc.save(ignore_permissions=True)

	def signed(
		self, order_id="order_ONE", kind="order.placed", secret=SECRET, message_id="msg_1", stamp=None
	):
		body = json.dumps({"type": kind, "data": {"id": order_id}}).encode()
		stamp = str(int(stamp if stamp is not None else time.time()))
		key = secret_bytes(secret)
		headers = {
			"webhook-id": message_id,
			"webhook-timestamp": stamp,
			"webhook-signature": "v1," + signature_of(message_id, stamp, body, key),
		}
		return headers, body

	def message(self, order_id="order_ONE", kind="order.placed"):
		return {"store": self.store.name, "topic": "medusa." + kind, "payload": {"order_id": order_id}}


class TestTheReceiver(WebhookCase):
	def test_it_is_the_receiver_of_a_medusa_store_and_its_events_have_their_own_handler(self):
		self.assertIsInstance(get_receiver("medusa"), Receiver)
		self.assertIs(get_handler("medusa.order.placed"), order_changed)
		self.assertIsNot(get_handler("order.updated"), order_changed)

	def test_a_signed_order_event_names_the_order_and_nothing_else(self):
		headers, body = self.signed(stamp=1797670800)
		[arrival] = Receiver().read(self.store.name, headers, body, now=1797670800 + 60)
		self.assertEqual(arrival.topic, "medusa.order.placed")
		self.assertEqual(arrival.payload, {"order_id": "order_ONE", "event": "order.placed"})
		self.assertEqual(arrival.event_id, "medusa:msg_1")
		self.assertEqual(arrival.business_key, "order:order_ONE")
		self.assertEqual(arrival.occurred_on, "2026-12-18 09:00:00")

	def test_a_wrong_or_missing_signature_is_not_genuine(self):
		headers, body = self.signed(secret="whsec_" + base64.b64encode(b"another").decode())
		with self.assertRaises(NotGenuine):
			Receiver().read(self.store.name, headers, body)
		headers, body = self.signed()
		for missing in ("webhook-id", "webhook-timestamp", "webhook-signature"):
			with self.assertRaises(NotGenuine):
				Receiver().read(self.store.name, {k: v for k, v in headers.items() if k != missing}, body)
		# The body, or the message's number, changed after it was signed.
		with self.assertRaises(NotGenuine):
			Receiver().read(self.store.name, headers, body.replace(b"order_ONE", b"order_TWO"))
		with self.assertRaises(NotGenuine):
			Receiver().read(self.store.name, {**headers, "webhook-id": "msg_2"}, body)

	def test_one_good_signature_among_several_is_enough(self):
		headers, body = self.signed()
		headers["webhook-signature"] = "v1,AAAA " + headers["webhook-signature"]
		self.assertEqual(len(Receiver().read(self.store.name, headers, body)), 1)

	def test_a_message_signed_long_ago_or_ahead_is_not_genuine(self):
		now = time.time()
		for stamp in (now - 6 * 60, now + 6 * 60):
			headers, body = self.signed(stamp=stamp)
			with self.assertRaises(NotGenuine):
				Receiver().read(self.store.name, headers, body, now=now)

	def test_with_no_secret_typed_nothing_is_genuine(self):
		headers, body = self.signed()
		self.type_secret("")
		with self.assertRaises(NotGenuine):
			Receiver().read(self.store.name, headers, body)

	def test_a_secret_typed_without_whsec_is_used_as_typed(self):
		self.type_secret("plain-secret")
		headers, body = self.signed(secret="plain-secret")
		self.assertEqual(len(Receiver().read(self.store.name, headers, body)), 1)

	def test_other_events_and_other_records_are_answered_and_not_kept(self):
		headers, body = self.signed(kind="product.updated")
		self.assertEqual(Receiver().read(self.store.name, headers, body), [])
		headers, body = self.signed(order_id="prod_ONE")
		self.assertEqual(Receiver().read(self.store.name, headers, body), [])


class TestTheDoor(WebhookCase):
	def knock(self, headers, body):
		builder = EnvironBuilder(
			method="POST", data=body, headers={**headers, "Content-Type": "application/json"}
		)
		frappe.local.request = Request(builder.get_environ())
		self.addCleanup(setattr, frappe.local, "request", None)
		frappe.local.response = frappe._dict()
		frappe.local.request_ip = "192.0.2.12"
		frappe.local.form_dict = frappe._dict(cmd="cetech_commerce_bridge.receiving.door.receive")
		return door.receive(store=self.store.name)["status"]

	def kept(self):
		return frappe.get_all(MESSAGE, filters={"external_instance": self.store.name}, pluck="name")

	def test_a_signed_event_sent_twice_is_kept_once_and_handled_into_store_orders(self):
		self.order()
		headers, body = self.signed()
		self.assertEqual(self.knock(headers, body), 200)
		self.assertEqual(self.knock(headers, body), 200)
		[name] = self.kept()
		self.assertEqual(process_message(name, commit=False), "handled")
		self.assertEqual(frappe.db.get_value(MESSAGE, name, "status"), HANDLED)
		self.assertEqual(len(self.parts()), 2)
		self.assertEqual({call[0] for call in self.medusa.calls}, {"GET"})

	def test_an_unsigned_event_is_turned_away_and_nothing_kept(self):
		headers, body = self.signed()
		headers["webhook-signature"] = "v1,AAAA"
		self.assertEqual(self.knock(headers, body), 401)
		self.assertEqual(self.kept(), [])


class TestTheOrderHandler(WebhookCase):
	def test_with_no_day_chosen_nothing_is_read_or_kept(self):
		self.order()
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", None)
		result = order_changed(self.message())
		self.assertEqual(result.outcome, "Handled")
		self.assertIn("Only Orders Placed From", result.message)
		self.assertEqual(self.parts(), [])
		self.assertEqual(self.medusa.calls, [])

	def test_an_order_placed_before_the_day_is_not_kept(self):
		self.order()
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", "2026-12-15")
		result = order_changed(self.message())
		self.assertIn("before the day", result.message)
		self.assertEqual(self.parts(), [])

	def test_kept_as_bring_in_orders_keeps_it_and_the_same_event_again_changes_nothing(self):
		record = self.order()
		result = order_changed(self.message())
		self.assertEqual(result.outcome, "Handled")
		self.assertEqual(len(self.parts()), 2)
		self.assertTrue(all(part.intake_state == medusa_orders.WAITING for part in self.parts()))
		self.assertTrue(all(not part.sales_order for part in self.parts()))
		order_changed(self.message())
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual(len(self.parts()), 2)
		# A later event reads the order as it is now.
		record["status"] = "canceled"
		order_changed(self.message(kind="order.canceled"))
		self.assertTrue(all(part.intake_state == medusa_orders.NOT_FOR_ERPNEXT for part in self.parts()))

	def test_with_the_hourly_tick_drafts_are_made_at_once_and_only_once(self):
		self.order()
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"read_orders_hourly": 1, "hourly_orders_from": "2026-12-01 00:00:00"},
		)
		result = order_changed(self.message())
		self.assertIn("2 made of 2", result.message)
		made = {part.name: part.sales_order for part in self.parts()}
		self.assertTrue(all(made.values()))
		order_changed(self.message(kind="order.updated"))
		medusa_orders.read_and_make(self.store.name, commit=False)
		self.assertEqual({part.name: part.sales_order for part in self.parts()}, made)
		self.assertEqual(frappe.db.count("Sales Order", {"name": ("in", list(made.values()))}), 2)
		self.assertEqual(self.medusa.writes(), [])

	def test_an_order_placed_before_the_tick_waits_for_a_person(self):
		self.order()
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"read_orders_hourly": 1, "hourly_orders_from": "2026-12-16 00:00:00"},
		)
		order_changed(self.message())
		self.assertTrue(all(not part.sales_order for part in self.parts()))

	def test_a_store_out_of_reach_is_tried_again_and_an_order_it_lacks_is_not_kept(self):
		self.medusa.trouble = requests.ConnectionError("Connection refused")
		self.assertEqual(order_changed(self.message()).outcome, "Failed")
		self.medusa.trouble = None
		result = order_changed(self.message("order_GONE"))
		self.assertEqual(result.outcome, "Handled")
		self.assertIn("no such order", result.message)
		self.assertEqual(order_changed({**self.message(), "payload": {"order_id": "x"}}).outcome, "Refused")
