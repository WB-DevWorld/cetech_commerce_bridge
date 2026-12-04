# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Telling the store an order's progress: Completed at the store once ERPNext has delivered it.

No store is reached: a stand-in answers as WooCommerce does for orders, and remembers what it was
sent. Nothing goes to a real shop.
"""

import re
from unittest.mock import patch

import frappe
import requests
from cetech_pim.tests.factories import (
	make_attribute,
	make_family,
	make_group,
	make_item,
	make_model,
	make_sku,
)

from cetech_commerce_bridge.sending import CANCELLED, CHANGE, NEEDS_ATTENTION, NOT_CONFIRMED, SENT, WAITING
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests.test_orders import CONNECTION, OrdersCase, order
from cetech_commerce_bridge.woocommerce import delivery, order_progress
from cetech_commerce_bridge.woocommerce.orders import MADE, ORDER, make_sales_order
from cetech_commerce_bridge.woocommerce.sender import ORDER_STATUS

KEY = "ck_" + "5" * 40
SECRET = "cs_" + "6" * 40
GET = "cetech_commerce_bridge.woocommerce.client.requests.get"
WRITE = "cetech_commerce_bridge.woocommerce.client.requests.request"


class Answer:
	def __init__(self, status=200, body=None):
		self.status_code = status
		self._body = body if body is not None else {}
		self.headers = {}

	def json(self):
		return self._body


class StandInShop:
	"""Answers for orders as a WooCommerce store would. Changes only what it is sent; deletes nothing."""

	def __init__(self):
		self.orders = {}
		self.reads = []
		self.writes = []
		self.trouble = None

	def get(self, url, params=None, **kwargs):
		path = url.split("/wp-json/wc/v3/", 1)[1]
		self.reads.append(path)
		one = re.fullmatch(r"orders/(\d+)", path)
		if one and int(one.group(1)) in self.orders:
			return Answer(200, dict(self.orders[int(one.group(1))]))
		return Answer(404, {"code": "woocommerce_rest_shop_order_invalid_id"})

	def request(self, method, url, json=None, **kwargs):
		path = url.split("/wp-json/wc/v3/", 1)[1]
		self.writes.append((method, path, json))
		if self.trouble:
			raise self.trouble
		one = re.fullmatch(r"orders/(\d+)", path)
		if method == "PUT" and one and int(one.group(1)) in self.orders:
			self.orders[int(one.group(1))].update(json)
			return Answer(200, dict(self.orders[int(one.group(1))]))
		return Answer(404, {"code": "woocommerce_rest_shop_order_invalid_id"})


class ProgressCase(OrdersCase):
	def setUp(self):
		super().setUp()
		# The send list hands a change to the WooCommerce sender only for a store of that kind, Live,
		# whose connection has a key made for Read and Write and allows sending.
		system = frappe.db.get_value("PIM External System", {"system_code": "woocommerce"}, "name")
		if not system:
			from cetech_pim.tests.factories import make_system

			system = make_system("woocommerce", "WooCommerce").name
		frappe.db.set_value(
			"PIM External Instance",
			self.store,
			{"external_system": system, "outbound_mode": "Live"},
		)
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.update(
			{
				"consumer_key": KEY,
				"consumer_secret": SECRET,
				"key_access": "Read and Write",
				"sending_allowed": 1,
				"tell_store_completed": 1,
			}
		)
		connection.save(ignore_permissions=True)
		self.shop = StandInShop()
		for target, stand_in in ((GET, self.shop.get), (WRITE, self.shop.request)):
			patcher = patch(target, side_effect=stand_in)
			patcher.start()
			self.addCleanup(patcher.stop)
		# An item that keeps no stock, so that a Delivery Note needs no stock movement of its own.
		self.rope = make_item("PROG-ROPE", item_name="Progress Rope", is_stock_item=0).name
		group = make_group("progress_group", "Progress")
		length = make_attribute("progress_length", "Length", group.name, "Text")
		family = make_family("progress_ropes", "Progress Ropes", [{"attribute": length.name}]).name
		model = make_model("progress_rope", "Progress Rope", family, no_manufacturer_model=1).name
		make_sku(model, self.rope)
		from cetech_pim.tests.factories import make_mapping

		make_mapping(self.store, "PIM Product Model", model, "950", entity_type="product")

	def rope_order(self, number, quantity=4, status="processing"):
		return order(
			number,
			status=status,
			total=f"{quantity * 10}.00",
			lines=[
				{
					"name": "Progress Rope",
					"product_id": 950,
					"variation_id": 0,
					"quantity": quantity,
					"total": f"{quantity * 10}.00",
					"sku": "PROG-ROPE",
				}
			],
		)

	def submitted_sales_order(self, number, quantity=4):
		self.read(self.rope_order(number, quantity))
		self.assertEqual(make_sales_order(f"{self.store}-o-{number}"), MADE)
		sales_order = frappe.get_doc("Sales Order", self.kept(number).sales_order)
		sales_order.submit()
		self.shop.orders[number] = {"id": number, "status": "processing", "total": f"{quantity * 10}.00"}
		return sales_order

	def deliver(self, sales_order, quantity=None):
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

		note = make_delivery_note(sales_order.name)
		if quantity is not None:
			note.items[0].qty = quantity
		note.insert()
		note.submit()
		return note

	def kept(self, number):
		return frappe.get_doc(ORDER, f"{self.store}-o-{number}")

	def changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store, "operation": ORDER_STATUS},
			fields=["name", "status", "payload", "business_key", "title"],
			order_by="creation asc",
		)


class TestTheChangeIsListed(ProgressCase):
	def test_a_delivery_note_that_delivers_all_of_it_lists_completed_once(self):
		sales_order = self.submitted_sales_order(3001)
		self.deliver(sales_order)
		changes = self.changes()
		self.assertEqual(len(changes), 1)
		change = changes[0]
		self.assertEqual(change.status, WAITING)
		self.assertEqual(change.business_key, "order-status:3001")
		payload = frappe.parse_json(change.payload)
		self.assertEqual((payload["path"], payload["status"]), ("orders/3001", "completed"))
		self.assertEqual(change.title, "Order 3001 at the store: completed")
		self.assertEqual(self.kept(3001).store_told_change, change.name)
		# Nothing has gone to the store: it goes with the send list's round.
		self.assertEqual(self.shop.writes, [])

	def test_a_part_delivery_lists_nothing_until_the_rest_is_delivered(self):
		sales_order = self.submitted_sales_order(3002, quantity=4)
		self.deliver(sales_order, quantity=1)
		self.assertEqual(self.changes(), [])
		self.deliver(frappe.get_doc("Sales Order", sales_order.name))
		self.assertEqual(len(self.changes()), 1)

	def test_nothing_is_listed_until_the_connection_asks_for_it(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_store_completed", 0)
		self.deliver(self.submitted_sales_order(3003))
		self.assertEqual(self.changes(), [])

	def test_a_delivery_note_for_a_sales_order_of_no_store_order_lists_nothing(self):
		sales_order = self.submitted_sales_order(3004)
		frappe.db.set_value(ORDER, f"{self.store}-o-3004", "sales_order", None)
		self.deliver(sales_order)
		self.assertEqual(self.changes(), [])

	def test_a_fault_never_stops_the_delivery_note(self):
		sales_order = self.submitted_sales_order(3005)
		with (
			patch.object(order_progress, "enqueue_change", side_effect=RuntimeError("broken")),
			patch.object(frappe, "log_error") as logged,
		):
			note = self.deliver(sales_order)
		self.assertEqual(note.docstatus, 1)
		self.assertEqual(self.changes(), [])
		logged.assert_called_once()


class TestTheChangeIsTakenBack(ProgressCase):
	def test_a_cancelled_delivery_note_takes_back_a_change_that_has_not_gone(self):
		note = self.deliver(self.submitted_sales_order(3101))
		note.cancel()
		change = self.changes()[0]
		self.assertEqual(change.status, CANCELLED)
		self.assertIn(note.name, frappe.db.get_value(CHANGE, change.name, "decision_note"))
		# Taken back by the store app: no person is named as having decided it (re-run of 4 Dec 2026, D.29).
		self.assertIsNone(frappe.db.get_value(CHANGE, change.name, "decided_by"))
		self.assertTrue(frappe.db.get_value(CHANGE, change.name, "decided_on"))
		self.assertEqual(self.shop.writes, [])

	def test_a_take_back_made_before_names_no_person_after_the_patch(self):
		from cetech_commerce_bridge.patches.v0_13 import take_backs_name_no_person

		note = self.deliver(self.submitted_sales_order(3103))
		note.cancel()
		taken = self.changes()[0].name
		frappe.db.set_value(CHANGE, taken, "decided_by", "Administrator", update_modified=False)
		# A change a person cancelled keeps its person.
		self.deliver(self.submitted_sales_order(3104))
		person = next(change.name for change in self.changes() if change.name != taken)
		frappe.db.set_value(
			CHANGE,
			person,
			{"status": CANCELLED, "decided_by": "Administrator", "decision_note": "Not wanted"},
			update_modified=False,
		)
		# A manager's own notes that only look like a take-back keep their person: the review of
		# 0.13.1 (the database's LIKE ignores capitals), and the upgrade rehearsal of 4 Dec 2026,
		# where a PIM Manager cancelled order 8102's change with a note of their own.
		persons_notes = [
			"taken back, not wanted now",
			"Taken back by Jeremy: the customer rang",
			"Taken back by hand: the customer collected order 8102 on the phone's word.",
			"Taken back: not wanted any more",
			"Taken back: the Delivery Note was lost, so this is not sent.",
			"Taken back: " + "the customer rang and asked us to hold it. " * 12,
		]
		persons = [self.cancelled_by_hand(3105 + n, note) for n, note in enumerate(persons_notes)]
		# The store app's own sentences lose theirs, also another kind than a Delivery Note's, and
		# one the store app cut at 500 characters.
		market = self.cancelled_by_hand(
			3115, "Taken back, as nothing is worked out for this store now. The market is not set."
		)
		long_name = "Cordless Impact Drill Kit With Two Batteries " * 3
		cut = self.cancelled_by_hand(
			3116,
			f"Taken back: {long_name} has no price above nought in Wholesale {long_name} for B2BKing "
			f"group {long_name} any more, so this price is not sent."[:500],
		)
		take_backs_name_no_person.execute()
		take_backs_name_no_person.execute()
		self.assertIsNone(frappe.db.get_value(CHANGE, taken, "decided_by"))
		self.assertEqual(frappe.db.get_value(CHANGE, person, "decided_by"), "Administrator")
		for name, note in zip(persons, persons_notes, strict=True):
			self.assertEqual(frappe.db.get_value(CHANGE, name, "decided_by"), "Administrator", note)
		self.assertIsNone(frappe.db.get_value(CHANGE, market, "decided_by"))
		self.assertEqual(len(frappe.db.get_value(CHANGE, cut, "decision_note")), 500)
		self.assertIsNone(frappe.db.get_value(CHANGE, cut, "decided_by"))
		# Its page shows the person by full name, and names no one on the take-back.
		names = {}
		for change_name in (taken, person):
			doc = frappe.get_doc(CHANGE, change_name)
			doc.run_method("onload")
			names[change_name] = doc.get_onload().full_names
		self.assertEqual(names[taken], {})
		self.assertEqual(
			names[person], {"decided_by": frappe.db.get_value("User", "Administrator", "full_name")}
		)

	def cancelled_by_hand(self, number, note):
		"""A change cancelled with this Note, Administrator in Decided By. Returns its name."""
		before = {change.name for change in self.changes()}
		self.deliver(self.submitted_sales_order(number))
		name = next(change.name for change in self.changes() if change.name not in before)
		frappe.db.set_value(
			CHANGE,
			name,
			{"status": CANCELLED, "decided_by": "Administrator", "decision_note": note},
			update_modified=False,
		)
		return name

	def test_after_it_went_a_person_is_told_and_nothing_is_sent_again(self):
		note = self.deliver(self.submitted_sales_order(3102))
		process_change(self.changes()[0].name, commit=False)
		self.assertEqual(self.changes()[0].status, SENT)
		note.cancel()
		self.assertEqual(self.changes()[0].status, SENT)
		self.assertEqual(len(self.shop.writes), 1)
		comments = frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": ORDER,
				"reference_name": f"{self.store}-o-3102",
				"comment_type": "Comment",
			},
			pluck="content",
		)
		self.assertTrue(any("change its status at the store by hand" in text for text in comments))


class TestTheSender(ProgressCase):
	def listed(self, number):
		self.deliver(self.submitted_sales_order(number))
		return self.changes()[-1].name

	def test_a_processing_order_becomes_completed_and_only_its_status_is_sent(self):
		name = self.listed(3201)
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.shop.writes, [("PUT", "orders/3201", {"status": "completed"})])
		self.assertEqual(self.shop.reads[-1], "orders/3201")
		self.assertEqual(self.shop.orders[3201]["status"], "completed")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), SENT)

	def test_an_order_the_store_already_shows_completed_is_left_as_it_is(self):
		name = self.listed(3202)
		self.shop.orders[3202]["status"] = "completed"
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.shop.writes, [])

	def test_an_order_in_any_other_state_stops_for_a_person(self):
		for number, state in (
			(3203, "cancelled"),
			(3204, "refunded"),
			(3205, "out-for-delivery"),
			(3206, "pending"),
		):
			name = self.listed(number)
			self.shop.orders[number]["status"] = state
			self.assertEqual(process_change(name, commit=False), "refused", state)
			self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), NEEDS_ATTENTION)
			self.assertIn(
				f"as {state}, so its status was not changed", frappe.db.get_value(CHANGE, name, "last_error")
			)
		self.assertEqual(self.shop.writes, [])

	def test_an_order_the_store_no_longer_has_stops_for_a_person(self):
		name = self.listed(3207)
		del self.shop.orders[3207]
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertIn("no order number 3207", frappe.db.get_value(CHANGE, name, "last_error"))
		self.assertEqual(self.shop.writes, [])

	def test_a_lost_answer_is_never_sent_again_on_a_guess(self):
		name = self.listed(3208)
		self.shop.trouble = requests.ReadTimeout("read timed out")
		self.assertEqual(process_change(name, commit=False), "not_confirmed")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), NOT_CONFIRMED)
		self.assertIn("say It arrived", frappe.db.get_value(CHANGE, name, "last_error"))
		self.assertEqual(process_change(name, commit=False), "skipped")
		self.assertEqual(len(self.shop.writes), 1)

	def test_nothing_goes_while_sending_is_not_allowed(self):
		name = self.listed(3209)
		frappe.db.set_value(CONNECTION, self.connection, "sending_allowed", 0)
		self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual((self.shop.reads, self.shop.writes), ([], []))

	def test_the_sender_takes_no_other_status_and_no_other_address(self):
		from cetech_commerce_bridge.woocommerce.sender import Sender

		store = {"external_instance": self.store}
		for payload in (
			{"path": "orders/1", "status": "cancelled"},
			{"path": "orders/1", "status": "refunded"},
			{"path": "products/1", "status": "completed"},
			{"path": "orders/1/notes", "status": "completed"},
			{"path": "orders/../products/1", "status": "completed"},
		):
			result = Sender().send({"operation": ORDER_STATUS, "payload": payload, "store": store})
			self.assertEqual((result.outcome, result.error_code), ("Refused", "bad_order_status"), payload)
		self.assertEqual((self.shop.reads, self.shop.writes), ([], []))


class TestTheDeliveryEngineAndTheDeliveryNote(ProgressCase):
	def test_a_delivery_note_made_from_the_store_order_tells_the_store_once_submitted(self):
		frappe.db.set_value(CONNECTION, self.connection, "keep_delivery_details", 1)
		self.read(self.rope_order(3301))
		make_sales_order(f"{self.store}-o-3301")
		frappe.get_doc("Sales Order", self.kept(3301).sales_order).submit()
		self.shop.orders[3301] = {"id": 3301, "status": "processing"}
		name = delivery.make_delivery_note(f"{self.store}-o-3301")["name"]
		self.assertEqual(self.changes(), [])
		frappe.get_doc("Delivery Note", name).submit()
		self.assertEqual(len(self.changes()), 1)
