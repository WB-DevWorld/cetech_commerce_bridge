# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Telling a WooCommerce shop's Delivery Engine how an order's delivery goes (engine_progress.py).

No shop is reached: a stand-in answers as the Delivery Engine's ``cetech-de/v1`` routes do (its
docs/api/cetech-de-v1.openapi.json, 24 Dec 2026), keeps one shipment per delivery and remembers
every write and its Idempotency-Key.
"""

import re
from unittest import TestCase
from unittest.mock import patch

import frappe
import requests

from cetech_commerce_bridge.sending import CHANGE, NEEDS_ATTENTION, SENT, WAITING
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests.test_order_progress import Answer, ProgressCase
from cetech_commerce_bridge.tests.test_orders import CONNECTION
from cetech_commerce_bridge.woocommerce import client, engine_progress
from cetech_commerce_bridge.woocommerce.engine_progress import OPERATION, steps

GET = "cetech_commerce_bridge.woocommerce.client.requests.get"
WRITE = "cetech_commerce_bridge.woocommerce.client.requests.request"
ENGINE = "/wp-json/cetech-de/v1/"
READY = "ready_for_collection"
NEXT = {
	"awaiting_fulfilment": ("processing",),
	"processing": ("dispatched",),
	"dispatched": ("out_for_delivery", "in_transit"),
	"out_for_delivery": ("delivered",),
	"in_transit": ("delivered",),
}


class StandInEngine:
	"""The Delivery Engine's routes as they answer: no skipped steps, expected_status checked."""

	def __init__(self):
		self.orders = {}  # order id -> list of (shipment id, fulfilment choice)
		self.shipments = {}
		self.reads = []
		self.writes = []
		self.trouble = None
		self.replies = {}
		# An engine before 1.0.0-m3.0-dev.42 refuses a time with dispatched.
		self.old = False
		# The last day a pick-up is kept, as the engine says it once a shipment is ready to collect
		# (``collect_by``, CETECH-ERPNext issue 205): one text for every shipment, or one for each id.
		self.collect_by = "2027-01-31"

	def add(self, order_id, shipment_id, status="awaiting_fulfilment", choice="delivery"):
		self.orders.setdefault(order_id, []).append((shipment_id, choice))
		self.shipments[shipment_id] = {
			"id": shipment_id,
			"shipment_number": f"S-{shipment_id}",
			"order_id": order_id,
			"fulfilment_choice": choice,
			"status": status,
			"status_label": status.replace("_", " ").title(),
			"carrier": None,
			"tracking_number": None,
			"tracking_url": None,
			"delivered_at": None,
			"dispatched_at": None,
			"collect_by": None,
		}

	def _last_day(self, shipment_id):
		if isinstance(self.collect_by, dict):
			return self.collect_by.get(shipment_id)
		return self.collect_by

	def get(self, url, params=None, **kwargs):
		if ENGINE not in url:
			return Answer(404, {"code": "rest_no_route"})
		path = url.split(ENGINE, 1)[1]
		self.reads.append(path)
		if found := re.fullmatch(r"orders/(\d+)/delivery", path):
			order_id = int(found.group(1))
			if order_id not in self.orders:
				return Answer(404, {"code": "cetech_de_rest_not_found"})
			groups = [
				{
					"fulfilment_choice": choice,
					"shipments": [{"id": sid, "status": self.shipments[sid]["status"]}] if sid else [],
				}
				for sid, choice in self.orders[order_id]
			]
			return Answer(200, {"version": 1, "order_id": order_id, "currency": "GHS", "groups": groups})
		if (found := re.fullmatch(r"shipments/(\d+)", path)) and int(found.group(1)) in self.shipments:
			return Answer(200, dict(self.shipments[int(found.group(1))]))
		return Answer(404, {"code": "cetech_de_rest_not_found"})

	def request(self, method, url, json=None, headers=None, **kwargs):
		path = url.split(ENGINE, 1)[1]
		key = (headers or {}).get("Idempotency-Key")
		self.writes.append((path, dict(json), key))
		if self.trouble:
			raise self.trouble
		if key in self.replies:
			return self.replies[key]
		found = re.fullmatch(r"shipments/(\d+)/(status|tracking)", path)
		shipment = self.shipments.get(int(found.group(1))) if found else None
		if not shipment:
			return Answer(404, {"code": "cetech_de_rest_not_found"})
		if found.group(2) == "tracking":
			for field in ("carrier", "tracking_number", "tracking_url"):
				if f"expected_{field}" in json and json[f"expected_{field}"] != shipment[field]:
					return Answer(409, {"code": "cetech_de_rest_tracking_conflict"})
			for field in ("carrier", "tracking_number", "tracking_url"):
				if field in json:
					shipment[field] = json[field]
		else:
			if json.get("expected_status") and json["expected_status"] != shipment["status"]:
				return Answer(409, {"code": "cetech_de_rest_status_conflict"})
			if json["status"] not in NEXT.get(shipment["status"], ()):
				return Answer(409, {"code": "cetech_de_rest_invalid_transition"})
			if self.old and json["status"] == "dispatched" and "occurred_at" in json:
				return Answer(400, {"code": "cetech_de_rest_invalid_occurred_at"})
			if json["status"] == "dispatched":
				shipment["dispatched_at"] = json.get("occurred_at")
			shipment["status"] = json["status"]
			# Null in every status but ready_for_collection, as the engine's team wrote.
			shipment["collect_by"] = self._last_day(shipment["id"]) if json["status"] == READY else None
			if json["status"] == "delivered":
				shipment["delivered_at"] = json.get("occurred_at") or "now"
		reply = Answer(200, dict(shipment))
		self.replies[key] = reply
		return reply


class TestTheSteps(TestCase):
	def test_steps_are_never_skipped_and_never_go_back(self):
		self.assertEqual(steps("awaiting_fulfilment", "dispatched"), ["processing", "dispatched"])
		self.assertEqual(steps("processing", "delivered"), ["dispatched", "out_for_delivery", "delivered"])
		self.assertEqual(steps("in_transit", "delivered"), ["delivered"])
		self.assertEqual(steps("in_transit", "out_for_delivery"), [])
		self.assertEqual(steps("delivered", "processing"), [])

	def test_a_shipment_off_the_steps_is_for_a_person(self):
		for status in (
			"delayed",
			"failed_attempt",
			"returned_to_store",
			"cancelled",
			"collected",
			"new_kind",
		):
			self.assertIsNone(steps(status, "delivered"), status)

	def test_keys_are_the_same_on_every_try_and_as_the_engine_takes_them(self):
		key = engine_progress.engine_key("abc/def 123", 7, "dispatched")
		self.assertEqual(key, engine_progress.engine_key("abc/def 123", 7, "dispatched"))
		self.assertNotEqual(key, engine_progress.engine_key("abc/def 123", 7, "processing"))
		self.assertRegex(key, client.ENGINE_KEY.pattern)

	def test_tracking_of_a_shipment(self):
		shipment = frappe._dict(carrier="Yango", awb_number="YG-1", tracking_url="https://track.example/YG-1")
		self.assertEqual(
			engine_progress.tracking_of(shipment),
			{"carrier": "Yango", "tracking_number": "YG-1", "tracking_url": "https://track.example/YG-1"},
		)
		bad = frappe._dict(awb_number="", tracking_url="https://user:pw@track.example/x")
		self.assertEqual(engine_progress.tracking_of(bad), {})
		self.assertEqual(engine_progress.tracking_of(frappe._dict(tracking_url="ftp://x/y")), {})

	def test_occurred_at_carries_an_offset(self):
		self.assertRegex(engine_progress.with_offset("2026-12-24 10:05:00"), r"T10:05:00[+-]\d\d:\d\d$")
		self.assertIsNone(engine_progress.with_offset(None))

	def test_the_client_reaches_only_the_engine_routes_it_knows(self):
		reader = client.ReadOnlyClient.__new__(client.ReadOnlyClient)
		reader.base = "https://shop.example"
		for path in ("orders/12/delivery", "shipments/3"):
			self.assertTrue(reader._engine_url(path, client.ENGINE_READ_PATHS).endswith(path))
		for path in (
			"shipments",
			"orders/12/shipments",
			"shipments/3/status",
			"../wc/v3/orders",
			"shipments/3?x",
		):
			with self.assertRaises(ValueError):
				reader._engine_url(path, client.ENGINE_READ_PATHS)
		for path in ("shipments/3/status", "shipments/3/tracking"):
			reader._engine_url(path, client.ENGINE_WRITE_PATHS)
		for path in ("orders/12/shipments", "shipments/3", "shipments/3/delete"):
			with self.assertRaises(ValueError):
				reader._engine_url(path, client.ENGINE_WRITE_PATHS)


class EngineCase(ProgressCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value(
			CONNECTION, self.connection, {"tell_store_completed": 0, "tell_engine_progress": 1}
		)
		self.engine = StandInEngine()
		for target, stand_in in ((GET, self._get), (WRITE, self._request)):
			patcher = patch(target, side_effect=stand_in)
			patcher.start()
			self.addCleanup(patcher.stop)

	def _get(self, url, **kwargs):
		return self.engine.get(url, **kwargs) if ENGINE in url else self.shop.get(url, **kwargs)

	def _request(self, method, url, **kwargs):
		return (
			self.engine.request(method, url, **kwargs)
			if ENGINE in url
			else self.shop.request(method, url, **kwargs)
		)

	def engine_changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store, "operation": OPERATION},
			fields=["name", "status", "payload", "business_key", "last_error", "nothing_told"],
			order_by="creation asc",
		)

	def send_all(self):
		for change in self.engine_changes():
			if change.status == WAITING:
				process_change(change.name, commit=False)


class TestWhatIsListed(EngineCase):
	def test_with_the_switch_off_nothing_is_listed_and_nothing_is_sent(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 0)
		self.engine.add(4001, 41)
		self.deliver(self.submitted_sales_order(4001))
		self.assertEqual(self.engine_changes(), [])
		self.assertEqual(self.engine.writes, [])

	def test_a_delivery_note_lists_processing_and_nothing_goes_until_the_round(self):
		self.engine.add(4002, 42)
		note = self.deliver(self.submitted_sales_order(4002))
		changes = self.engine_changes()
		self.assertEqual(len(changes), 1)
		payload = frappe.parse_json(changes[0].payload)
		self.assertEqual(
			(payload["target"], payload["order_id"], payload["delivery_note"]),
			("processing", 4002, note.name),
		)
		self.assertTrue(payload["whole_order"])
		self.assertEqual(self.engine.writes, [])

	def test_a_courier_s_shipment_marked_delivered_carries_the_time_it_was_marked(self):
		"""Delivery Engine, Bridge issue 96 (26 Dec 2026): delivered_at is then that time, not the call's."""
		self.engine.add(4010, 50)
		note = self.deliver(self.submitted_sales_order(4010))
		shipment = frappe._dict(
			name="SHIPMENT-T",
			docstatus=1,
			tracking_status="Delivered",
			modified="2026-12-26 18:16:41",
			shipment_delivery_note=[frappe._dict(delivery_note=note.name)],
		)
		engine_progress.on_shipment_update(shipment)
		delivered = [
			frappe.parse_json(change.payload)
			for change in self.engine_changes()
			if frappe.parse_json(change.payload)["target"] == "delivered"
		]
		self.assertEqual(len(delivered), 1)
		self.assertRegex(delivered[0]["occurred_at"], r"^2026-12-26T18:16:41[+-]\d\d:\d\d$")

	def test_a_fault_never_stops_the_delivery_note(self):
		with (
			patch.object(engine_progress, "enqueue_change", side_effect=RuntimeError("broken")),
			patch.object(frappe, "log_error") as logged,
		):
			note = self.deliver(self.submitted_sales_order(4003))
		self.assertEqual(note.docstatus, 1)
		logged.assert_called()


class TestTheSender(EngineCase):
	def test_processing_then_tracking_before_dispatched_then_delivered_with_the_riders_time(self):
		self.engine.add(4101, 51)
		note = self.deliver(self.submitted_sales_order(4101))
		self.send_all()
		self.assertEqual(self.engine.shipments[51]["status"], "processing")
		tracking = {
			"carrier": "Yango",
			"tracking_number": "YG-9",
			"tracking_url": "https://track.example/YG-9",
		}
		engine_progress.tell(note.name, "dispatched", {"tracking": tracking})
		engine_progress.tell(note.name, "delivered", {"occurred_at": "2026-12-24T10:05:00+00:00"})
		self.send_all()
		paths = [(path, body.get("status")) for path, body, _key in self.engine.writes]
		self.assertEqual(
			paths,
			[
				("shipments/51/status", "processing"),
				("shipments/51/tracking", None),
				("shipments/51/status", "dispatched"),
				("shipments/51/status", "out_for_delivery"),
				("shipments/51/status", "delivered"),
			],
		)
		bodies = [body for _path, body, _key in self.engine.writes]
		self.assertEqual(bodies[1]["expected_tracking_number"], None)
		self.assertEqual(bodies[2]["expected_status"], "processing")
		self.assertEqual(bodies[4]["occurred_at"], "2026-12-24T10:05:00+00:00")
		self.assertEqual(self.engine.shipments[51]["delivered_at"], "2026-12-24T10:05:00+00:00")
		self.assertEqual(len({key for _p, _b, key in self.engine.writes}), 5)
		self.assertTrue(all(c.status == SENT for c in self.engine_changes()))

	def test_dispatched_carries_the_time_the_shipment_was_submitted(self):
		"""Bridge issue 96, 26 Dec 2026: the engine keeps it as dispatched_at."""
		self.engine.add(4110, 60)
		note = self.deliver(self.submitted_sales_order(4110))
		shipment = frappe._dict(
			name="SHIPMENT-D",
			docstatus=1,
			modified="2026-12-26 18:12:52",
			shipment_delivery_note=[frappe._dict(delivery_note=note.name)],
		)
		engine_progress.on_shipment_submit(shipment)
		self.send_all()
		self.assertEqual(self.engine.shipments[60]["status"], "dispatched")
		self.assertRegex(self.engine.shipments[60]["dispatched_at"], r"^2026-12-26T18:12:52[+-]")
		sent = [body for _path, body, _key in self.engine.writes if body.get("status")]
		self.assertNotIn("occurred_at", sent[0])  # processing takes no time

	def test_a_delivery_s_time_never_goes_with_dispatched(self):
		self.engine.add(4111, 61)
		note = self.deliver(self.submitted_sales_order(4111))
		engine_progress.tell(note.name, "delivered", {"occurred_at": "2026-12-24T10:05:00+00:00"})
		self.send_all()
		self.assertEqual(self.engine.shipments[61]["status"], "delivered")
		self.assertIsNone(self.engine.shipments[61]["dispatched_at"])

	def test_an_older_engine_that_refuses_the_time_is_told_dispatched_without_it(self):
		self.engine.old = True
		self.engine.add(4112, 62)
		note = self.deliver(self.submitted_sales_order(4112))
		engine_progress.tell(note.name, "dispatched", {"occurred_at": "2026-12-26T18:12:52+00:00"})
		self.send_all()
		self.assertEqual(self.engine.shipments[62]["status"], "dispatched")
		self.assertTrue(all(c.status == SENT for c in self.engine_changes()))

	def test_a_shipment_already_there_is_left_alone(self):
		self.engine.add(4102, 52, status="delivered")
		self.deliver(self.submitted_sales_order(4102))
		self.send_all()
		self.assertEqual(self.engine.writes, [])
		self.assertEqual(self.engine_changes()[0].status, SENT)
		# The shop shows it already: that is not the same as having had nothing to say to it.
		self.assertFalse(self.engine_changes()[0].nothing_told)

	def test_a_delayed_shipment_stops_for_a_person(self):
		self.engine.add(4103, 53, status="delayed")
		self.deliver(self.submitted_sales_order(4103))
		self.send_all()
		self.assertEqual(self.engine.writes, [])
		self.assertEqual(self.engine_changes()[0].status, NEEDS_ATTENTION)

	def test_a_pickup_is_left_to_the_shop(self):
		self.engine.add(4104, 54, choice="store_pickup")
		self.deliver(self.submitted_sales_order(4104))
		self.send_all()
		self.assertEqual(self.engine.writes, [])
		[change] = self.engine_changes()
		self.assertEqual(change.status, SENT)
		# Closed, and the send list says that nothing was sent and why.
		self.assertIn("a pickup, or not its order", change.nothing_told)

	def test_several_deliveries_and_a_part_delivery_stop_for_a_person(self):
		self.engine.add(4105, 55)
		self.engine.add(4105, 56)
		self.deliver(self.submitted_sales_order(4105, quantity=4), quantity=1)
		self.send_all()
		self.assertEqual(self.engine.writes, [])
		self.assertEqual(self.engine_changes()[0].status, NEEDS_ATTENTION)

	def test_several_deliveries_of_a_whole_order_all_move(self):
		self.engine.add(4106, 57)
		self.engine.add(4106, 58)
		self.deliver(self.submitted_sales_order(4106))
		self.send_all()
		self.assertEqual(
			(self.engine.shipments[57]["status"], self.engine.shipments[58]["status"]),
			("processing", "processing"),
		)

	def test_a_lost_answer_is_tried_again_with_the_same_key_and_nothing_runs_twice(self):
		self.engine.add(4107, 59)
		self.deliver(self.submitted_sales_order(4107))
		self.engine.trouble = requests.ReadTimeout("slow")
		self.send_all()
		self.assertNotEqual(self.engine_changes()[0].status, SENT)
		first_key = self.engine.writes[0][2]
		self.engine.trouble = None
		frappe.db.set_value(
			CHANGE, self.engine_changes()[0].name, {"status": WAITING, "next_attempt_after": None}
		)
		self.send_all()
		self.assertEqual(self.engine.writes[-1][2], first_key)
		self.assertEqual(self.engine.shipments[59]["status"], "processing")

	def test_the_rest_api_switched_off_stops_for_a_person(self):
		self.deliver(self.submitted_sales_order(4108))
		self.send_all()
		change = self.engine_changes()[0]
		self.assertEqual(change.status, NEEDS_ATTENTION)
		self.assertIn("REST", change.last_error or "")

	def test_no_shipment_yet_is_tried_again_later(self):
		self.engine.orders[4109] = [(None, "delivery")]
		self.deliver(self.submitted_sales_order(4109))
		self.send_all()
		self.assertNotIn(self.engine_changes()[0].status, (SENT, NEEDS_ATTENTION))
		self.assertEqual(self.engine.writes, [])

	def test_the_order_itself_is_never_written(self):
		self.engine.add(4110, 60)
		self.deliver(self.submitted_sales_order(4110))
		self.send_all()
		self.assertTrue(all(path.startswith("shipments/") for path, _b, _k in self.engine.writes))
		self.assertEqual(self.shop.writes, [])
