# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Clearing customers' details the store app no longer needs, after the days set on a connection.

No store is reached and no real order or message is read: everything here is made up.
"""

import json

import frappe
from frappe.utils import add_days, now_datetime

import cetech_commerce_bridge.hooks as hooks
from cetech_commerce_bridge.keeping import clear_due_stores, clear_store
from cetech_commerce_bridge.receiving import HANDLED, MESSAGE, NEEDS_ATTENTION, RECEIVED, SET_ASIDE
from cetech_commerce_bridge.receiving.inbox import record_message
from cetech_commerce_bridge.tests.test_orders import CONNECTION, OrdersCase, order
from cetech_commerce_bridge.tests.test_overview import INCOMING_CARDS, ORDER_CARDS, count
from cetech_commerce_bridge.woocommerce.orders import (
	MADE,
	NEEDS_A_PERSON,
	NOT_FOR_ERPNEXT,
	ORDER,
	WAITING,
	make_sales_order,
)

DAYS = 30


class KeepingCase(OrdersCase):
	def setUp(self):
		super().setUp()
		self.messages = 0

	def keep_for(self, days):
		frappe.db.set_value(CONNECTION, self.connection, "clear_details_after_days", days)

	def name(self, number):
		return f"{self.store}-o-{number}"

	def age_order(self, number, days):
		old = add_days(now_datetime(), -days)
		frappe.db.set_value(
			ORDER, self.name(number), {"modified": old, "last_read_on": old}, update_modified=False
		)

	def made(self, number, days=DAYS + 5):
		self.read(order(number))
		self.assertEqual(make_sales_order(self.name(number)), MADE)
		self.age_order(number, days)

	def message(self, status, days=DAYS + 5):
		self.messages += 1
		name = record_message(
			external_instance=self.store,
			topic="order.created",
			payload={"billing": {"email": "ama@example.com"}, "n": self.messages},
			event_id=f"keeping-{self.messages}",
		)["name"]
		frappe.db.set_value(MESSAGE, name, "status", status)
		old = add_days(now_datetime(), -days)
		frappe.db.set_value(MESSAGE, name, {"modified": old, "last_received_on": old}, update_modified=False)
		return name

	def clear(self):
		return clear_store(self.store, commit=False)


class TestOffUntilSomeoneSetsTheDays(KeepingCase):
	def test_nothing_is_cleared_at_0(self):
		self.made(3001)
		handled = self.message(HANDLED)
		self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, "clear_details_after_days"), 0)
		self.assertEqual(self.clear(), {"orders": 0, "messages": 0})
		kept = frappe.get_doc(ORDER, self.name(3001))
		self.assertTrue(kept.store_record)
		self.assertEqual(kept.customer_email, "ama@example.com")
		self.assertTrue(frappe.db.get_value(MESSAGE, handled, "payload"))
		self.assertFalse(frappe.db.get_value(CONNECTION, self.connection, "last_cleared_note"))

	def test_a_negative_number_of_days_is_refused(self):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.clear_details_after_days = -1
		with self.assertRaises(frappe.ValidationError) as caught:
			doc.save(ignore_permissions=True)
		self.assertIn("cannot be below 0", str(caught.exception))
		doc.reload()
		doc.clear_details_after_days = DAYS
		doc.save(ignore_permissions=True)

	def test_the_daily_round_runs_it(self):
		self.assertIn("cetech_commerce_bridge.keeping.clear_due_stores", hooks.scheduler_events["daily"])
		self.made(3002)
		clear_due_stores(commit=False)
		self.assertTrue(frappe.db.get_value(ORDER, self.name(3002), "store_record"))
		self.keep_for(DAYS)
		clear_due_stores(commit=False)
		self.assertFalse(frappe.db.get_value(ORDER, self.name(3002), "store_record"))


class TestStoreOrders(KeepingCase):
	def test_a_settled_old_order_loses_the_customers_details_and_keeps_the_rest(self):
		self.made(3101)
		self.read(order(3102, status="cancelled"))
		self.age_order(3102, DAYS + 1)
		before = frappe.get_doc(ORDER, self.name(3101))
		contacts = frappe.db.count("Contact Email", {"email_id": "ama@example.com"})
		self.keep_for(DAYS)
		self.assertEqual(self.clear(), {"orders": 2, "messages": 0})
		for number in (3101, 3102):
			cleared = frappe.get_doc(ORDER, self.name(number))
			self.assertFalse(cleared.store_record)
			self.assertEqual(
				(cleared.customer_name, cleared.customer_email, cleared.customer_phone), (None, None, None)
			)
			self.assertEqual(cleared.title, f"Order {number}")
			self.assertTrue(cleared.details_cleared_on)
			# Only the link to the ERPNext Customer, which is named after the customer, still says who.
			left = {key: value for key, value in cleared.as_dict().items() if key != "customer"}
			self.assertNotIn("Ama", json.dumps(left, default=str))
		made = frappe.get_doc(ORDER, self.name(3101))
		self.assertEqual(made.intake_state, MADE)
		self.assertEqual(frappe.db.get_value(ORDER, self.name(3102), "intake_state"), NOT_FOR_ERPNEXT)
		for field in (
			"order_number",
			"store_status",
			"date_created",
			"date_paid",
			"total",
			"currency",
			"transaction_id",
			"payment_method_title",
			"sales_order",
			"customer",
			"erpnext_total",
			"first_seen_on",
		):
			self.assertEqual(made.get(field), before.get(field), field)
		# ERPNext's own records are not touched.
		self.assertEqual(frappe.db.count("Contact Email", {"email_id": "ama@example.com"}), contacts)
		self.assertTrue(frappe.db.exists("Sales Order", made.sales_order))
		self.assertTrue(frappe.db.exists("Customer", made.customer))
		# Cleared once: the next day finds nothing more to clear.
		self.assertEqual(self.clear(), {"orders": 0, "messages": 0})

	def test_the_customers_note_is_cleared_and_the_delivery_method_stays(self):
		pickup = [{"id": 1, "method_id": "local_pickup", "method_title": "Local pickup"}]
		self.read(order(3110, shipping_lines=pickup, customer_note="Ama will collect at noon"))
		self.assertEqual(make_sales_order(self.name(3110)), MADE)
		self.age_order(3110, DAYS + 5)
		self.keep_for(DAYS)
		self.assertEqual(self.clear()["orders"], 1)
		cleared = frappe.get_doc(ORDER, self.name(3110))
		self.assertIsNone(cleared.customer_note)
		self.assertEqual(cleared.delivery_method, "Local pickup")
		# The comment on the Sales Order is ERPNext's own record: the store app does not touch it.
		self.assertTrue(
			frappe.db.exists(
				"Comment",
				{
					"reference_doctype": "Sales Order",
					"reference_name": cleared.sales_order,
					"content": ("like", "%collect at noon%"),
				},
			)
		)

	def test_a_recent_order_and_one_waiting_or_needing_a_person_are_left_alone(self):
		self.made(3201, days=DAYS - 1)
		self.read(order(3202))
		self.age_order(3202, DAYS + 5)
		self.read(order(3203, lines=[]))
		self.assertEqual(make_sales_order(self.name(3203)), NEEDS_A_PERSON)
		self.age_order(3203, DAYS + 5)
		self.keep_for(DAYS)
		self.assertEqual(self.clear(), {"orders": 0, "messages": 0})
		for number, state in ((3201, MADE), (3202, WAITING), (3203, NEEDS_A_PERSON)):
			kept = frappe.db.get_value(
				ORDER, self.name(number), ["intake_state", "store_record", "customer_email"], as_dict=True
			)
			self.assertEqual(kept.intake_state, state)
			self.assertTrue(kept.store_record)
			self.assertEqual(kept.customer_email, "ama@example.com")

	def test_only_the_stores_own_orders_are_cleared(self):
		from cetech_pim.tests.factories import make_instance

		system = frappe.db.get_value("PIM External Instance", self.store, "external_system")
		other = make_instance("orders_other", "Other Orders Store", system).name
		frappe.get_doc(
			{
				"doctype": ORDER,
				"name": f"{other}-o-1",
				"external_instance": other,
				"store_order_id": "1",
				"intake_state": NOT_FOR_ERPNEXT,
				"customer_email": "kofi@example.com",
				"store_record": "{}",
				"modified": add_days(now_datetime(), -400),
			}
		).db_insert()
		self.keep_for(DAYS)
		self.clear()
		self.assertEqual(frappe.db.get_value(ORDER, f"{other}-o-1", "customer_email"), "kofi@example.com")

	def test_the_orders_change_history_loses_the_details_and_keeps_the_rest(self):
		self.made(3301)
		version = frappe.get_doc(
			{
				"doctype": "Version",
				"ref_doctype": ORDER,
				"docname": self.name(3301),
				"data": json.dumps(
					{
						"changed": [
							["customer_email", "old@example.com", "ama@example.com"],
							["customer_note", "Call me", "Call me first"],
							["intake_state", "Waiting", "Made"],
						],
						"added": [],
						"removed": [],
						"row_changed": [],
					}
				),
			}
		).insert(ignore_permissions=True)
		self.keep_for(DAYS)
		self.clear()
		data = json.loads(frappe.db.get_value("Version", version.name, "data"))
		self.assertEqual(data["changed"], [["intake_state", "Waiting", "Made"]])
		self.assertEqual(frappe.db.count("Version", {"ref_doctype": ORDER, "docname": self.name(3301)}), 1)

	def test_a_later_reading_of_a_cleared_order_still_works(self):
		self.read(order(3401, status="cancelled"))
		self.age_order(3401, DAYS + 5)
		self.made(3402)
		self.keep_for(DAYS)
		self.assertEqual(self.clear()["orders"], 2)
		# The store puts the cancelled order back: it is read in full again and made as usual.
		self.read(order(3401), order(3402, status="cancelled"))
		again = frappe.get_doc(ORDER, self.name(3401))
		self.assertEqual(again.intake_state, WAITING)
		self.assertEqual(again.customer_email, "ama@example.com")
		self.assertIn("line_items", json.loads(again.store_record))
		self.assertIsNone(again.details_cleared_on)
		self.assertEqual(again.title, "Order 3401: Ama Mensah")
		self.assertEqual(make_sales_order(self.name(3401)), MADE)
		# A made order cancelled at the store afterwards waits for a person, as before.
		cancelled = self.state(3402)
		self.assertEqual(cancelled.intake_state, NEEDS_A_PERSON)
		self.assertIn("cancelled", cancelled.problem)
		self.assertTrue(frappe.db.get_value(ORDER, self.name(3402), "store_record"))

	def test_the_counts_on_the_overview_are_unchanged(self):
		self.made(3501)
		self.read(order(3502, status="cancelled"))
		self.age_order(3502, DAYS + 5)
		self.read(order(3503, lines=[]))
		make_sales_order(self.name(3503))
		self.age_order(3503, DAYS + 5)
		self.message(HANDLED)
		self.message(NEEDS_ATTENTION)
		self.message(RECEIVED)
		cards = (*ORDER_CARDS, *INCOMING_CARDS)
		before = {card: count(card) for card in cards}
		self.keep_for(DAYS)
		self.assertEqual(self.clear(), {"orders": 2, "messages": 1})
		self.assertEqual({card: count(card) for card in cards}, before)


class TestMessages(KeepingCase):
	def test_a_finished_old_message_loses_its_content_and_a_waiting_one_does_not(self):
		handled = self.message(HANDLED)
		set_aside = self.message(SET_ASIDE)
		recent = self.message(HANDLED, days=DAYS - 1)
		waiting = self.message(RECEIVED)
		failed = self.message(NEEDS_ATTENTION)
		self.keep_for(DAYS)
		self.assertEqual(self.clear(), {"orders": 0, "messages": 2})
		for name in (handled, set_aside):
			cleared = frappe.db.get_value(
				MESSAGE,
				name,
				["payload", "content_cleared_on", "status", "topic", "payload_hash", "idempotency_key"],
				as_dict=True,
			)
			self.assertFalse(cleared.payload)
			self.assertTrue(cleared.content_cleared_on)
			self.assertEqual(cleared.topic, "order.created")
			self.assertTrue(cleared.payload_hash and cleared.idempotency_key)
		self.assertEqual(frappe.db.get_value(MESSAGE, handled, "status"), HANDLED)
		for name in (recent, waiting, failed):
			self.assertIn("ama@example.com", frappe.db.get_value(MESSAGE, name, "payload"))
			self.assertFalse(frappe.db.get_value(MESSAGE, name, "content_cleared_on"))

	def test_a_repeat_of_a_cleared_message_is_still_dropped(self):
		handled = self.message(HANDLED)
		self.keep_for(DAYS)
		self.clear()
		again = record_message(
			external_instance=self.store,
			topic="order.created",
			payload={"billing": {"email": "ama@example.com"}, "n": 1},
			event_id="keeping-1",
		)
		self.assertEqual((again["name"], again["created"]), (handled, False))
		self.assertFalse(frappe.db.get_value(MESSAGE, handled, "payload"))


class TestTheNote(KeepingCase):
	def test_the_note_says_how_many_were_cleared(self):
		self.made(3601)
		self.read(order(3602, status="refunded"))
		self.age_order(3602, DAYS + 5)
		self.message(HANDLED)
		self.keep_for(DAYS)
		self.clear()
		note = frappe.db.get_value(CONNECTION, self.connection, "last_cleared_note")
		self.assertIn("customers' details were cleared: store orders 2, messages 1.", note)
		self.assertIn("for 30 days or more", note)
		# A day with nothing to clear leaves the note as it was.
		self.clear()
		self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, "last_cleared_note"), note)
