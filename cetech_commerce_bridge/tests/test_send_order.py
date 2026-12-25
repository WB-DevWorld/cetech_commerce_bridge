# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Who goes first on the send list, and how the stores share a round.

No store is reached. The senders here are stand-ins that answer what the test tells them to.
"""

from typing import ClassVar
from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_instance, make_system

import cetech_commerce_bridge.hooks as hooks
from cetech_commerce_bridge.patches.v0_29 import turn_on_the_send_list
from cetech_commerce_bridge.sending import (
	CHANGE,
	HELD_EARLIER_CHANGE,
	HELD_STORE_NOT_LIVE,
	OUTCOME_FAILED,
	OUTCOME_NOT_CONFIRMED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
	SENT,
	STOCK_OPERATION,
	STOP_OPERATION,
	TURN_REST,
	TURN_SOLD_OUT,
	TURN_STOCK,
	TURN_STOP,
	WAITING,
	worker,
)
from cetech_commerce_bridge.sending.outbox import cancel_change, enqueue_change
from cetech_commerce_bridge.sending.senders import SendResult
from cetech_commerce_bridge.sending.worker import CARRIED_KEY, MOST_WITHOUT_LUCK, PAGE, process_due

SYSTEM_CODE = "sendorder_shop"
SENDERS = "cetech_commerce_bridge.sending.senders.registered_senders"


class Sender:
	"""Remembers what it was handed, and answers as the test says for that store or change."""

	received: ClassVar[list] = []
	answer = None

	def send(self, change):
		type(self).received.append(change)
		if type(self).answer:
			return type(self).answer(change) or SendResult(OUTCOME_SENT)
		return SendResult(OUTCOME_SENT)


class SendOrderCase(PIMTestCase):
	def setUp(self):
		super().setUp()
		Sender.received, Sender.answer = [], None
		frappe.cache.delete_value(CARRIED_KEY)
		self.addCleanup(frappe.cache.delete_value, CARRIED_KEY)
		self.system = make_system(SYSTEM_CODE, "Send Order Shop")
		self.store = make_instance("order_a", "Order A", self.system.name, outbound_mode="Live").name
		patcher = patch(SENDERS, return_value={SYSTEM_CODE: f"{Sender.__module__}.Sender"})
		patcher.start()
		self.addCleanup(patcher.stop)

	def put(self, key, operation="catalogue.product.save", payload=None, store=None, **kwargs):
		return enqueue_change(
			external_instance=store or self.store,
			operation=operation,
			business_key=key,
			payload=payload or {"title": key},
			**kwargs,
		)["name"]

	def stock(self, key, figure, **kwargs):
		return self.put(key, STOCK_OPERATION, {"stock_quantity": figure}, **kwargs)

	def keys(self):
		return [change["business_key"] for change in Sender.received]


class TestWhoGoesFirst(SendOrderCase):
	def test_stops_then_sold_out_then_stock_then_the_rest_as_listed(self):
		self.put("product:1")
		self.put("price:1", "price.regular.save")
		self.stock("stock:five", 5)
		self.stock("stock:none", 0)
		self.put("medusa:none", STOCK_OPERATION, {"stocked_quantity": 0})
		self.put("order:1", "order.status.save", replaces_older=False)
		self.put("stop:1", STOP_OPERATION)
		self.put("product:out", takes_off_sale=True)
		process_due(commit=False)
		self.assertEqual(
			self.keys(),
			[
				"stop:1",
				"product:out",
				"stock:none",
				"medusa:none",
				"stock:five",
				"product:1",
				"price:1",
				"order:1",
			],
		)

	def test_a_newer_figure_keeps_the_place_and_the_turn_of_the_one_it_replaces(self):
		self.stock("stock:first", 0)
		self.stock("stock:second", 0)
		newer = self.stock("stock:first", 4)
		self.assertEqual(frappe.db.get_value(CHANGE, newer, "turn"), TURN_SOLD_OUT)
		self.stock("stock:second", 0, revision=2)
		self.stock("stock:first", 3, revision=1)
		process_due(commit=False)
		self.assertEqual(self.keys(), ["stock:first", "stock:second"])
		self.assertEqual(Sender.received[0]["payload"], {"stock_quantity": 3})

	def test_a_figure_that_falls_to_nought_moves_up(self):
		self.stock("stock:a", 5)
		self.stock("stock:b", 5)
		self.stock("stock:b", 0)
		process_due(commit=False)
		self.assertEqual(self.keys(), ["stock:b", "stock:a"])

	def test_a_newer_product_does_not_take_over_the_place_of_a_stop(self):
		self.put("product:1", takes_off_sale=True)
		self.put("price:1", "price.regular.save")
		again = self.put("product:1", payload={"title": "back on sale"}, revision=1)
		self.assertEqual(frappe.db.get_value(CHANGE, again, "turn"), TURN_REST)
		process_due(commit=False)
		self.assertEqual(self.keys(), ["price:1", "product:1"])

	def test_what_comes_in_during_a_round_goes_next_when_it_is_urgent(self):
		for number in range(PAGE + 10):
			self.put(f"product:{number}")

		def sells_out(change):
			if change["business_key"] == "product:3":
				self.stock("stock:late", 0)

		Sender.answer = sells_out
		process_due(commit=False)
		self.assertLessEqual(self.keys().index("stock:late"), PAGE)
		self.assertEqual(len(Sender.received), PAGE + 11)

	def test_a_change_goes_in_its_place_once_the_one_before_it_is_finished(self):
		Sender.answer = lambda change: (
			SendResult(OUTCOME_NOT_CONFIRMED) if change["payload"] == {"step": 1} else None
		)
		first = self.put("order:1", "order.status.tell", {"step": 1}, replaces_older=False)
		second = self.put("order:1", "order.status.tell", {"step": 2}, replaces_older=False)
		self.assertEqual(frappe.db.get_value(CHANGE, second, "held_for"), HELD_EARLIER_CHANGE)
		self.put("product:1")
		cancel_change(first)
		self.assertFalse(frappe.db.get_value(CHANGE, second, "held_for"))
		process_due(commit=False)
		self.assertEqual(self.keys(), ["order:1", "product:1"])


class TestHeldChanges(SendOrderCase):
	def test_held_changes_come_after_those_that_can_go(self):
		waits = {"doctype": "PIM Product Model", "name": "not-there", "entity_type": "product"}
		held = [self.put(f"version:{n}", payload={"n": n, "waits_for": waits}) for n in range(PAGE + 5)]
		self.put("product:1")
		with patch.object(worker, "process_change", wraps=worker.process_change) as looked_at:
			counts = process_due(limit=1, commit=False)
		self.assertEqual((counts.get("sent"), counts.get("held")), (1, None))
		self.assertEqual(looked_at.call_count, 1)
		# And every one of them is still looked at in a round that has the time.
		self.assertEqual(process_due(commit=False).get("held"), len(held))

	def test_a_store_that_opens_sends_in_the_right_order(self):
		frappe.db.set_value("PIM External Instance", self.store, "outbound_mode", "Dry Run")
		old = self.put("product:old")
		sold_out = self.stock("stock:1", 0)
		process_due(commit=False)
		self.assertEqual(frappe.db.get_value(CHANGE, old, "held_for"), HELD_STORE_NOT_LIVE)
		frappe.db.set_value("PIM External Instance", self.store, "outbound_mode", "Live")
		self.put("product:new")
		self.assertEqual(process_due(commit=False).get("sent"), 3)
		self.assertEqual(self.keys(), ["stock:1", "product:old", "product:new"])
		self.assertEqual(frappe.db.get_value(CHANGE, sold_out, "status"), SENT)

	def test_a_store_closed_during_a_round_gets_nothing_more(self):
		for number in range(PAGE + 5):
			self.put(f"product:{number}")

		def closes(_change):
			frappe.db.set_value("PIM External Instance", self.store, "outbound_mode", "Dry Run")

		Sender.answer = closes
		process_due(commit=False)
		self.assertEqual(len(Sender.received), 1)

	def test_a_change_another_login_holds_is_not_tried_for_ever(self):
		name = self.put("product:1")
		with patch.object(worker, "process_change", return_value="skipped") as looked_at:
			process_due(commit=False)
		self.assertEqual(looked_at.call_count, 1)
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), WAITING)


class TestTheStoresShareARound(SendOrderCase):
	def setUp(self):
		super().setUp()
		self.other = make_instance("order_b", "Order B", self.system.name, outbound_mode="Live").name
		self.now = 0.0
		patcher = patch.object(worker.time, "monotonic", side_effect=lambda: self.now)
		patcher.start()
		self.addCleanup(patcher.stop)

	def seconds(self, **by_store):
		"""How long each store takes to answer."""

		def answer(change):
			self.now += by_store[change["store"]["instance"]]

		Sender.answer = answer

	def sent_at(self, store):
		return sum(change["store"]["instance"] == store for change in Sender.received)

	def test_a_slow_store_does_not_hold_up_the_other(self):
		for number in range(60):
			self.put(f"product:{number}")
		for number in range(300):
			self.put(f"product:{number}", store=self.other)
		self.seconds(order_a=30, order_b=0.1)
		process_due(commit=False)
		self.assertGreaterEqual(self.sent_at(self.other), 100)
		self.assertGreaterEqual(self.sent_at(self.store), 1)
		# In the next round the slow one comes last.
		Sender.received.clear()
		process_due(commit=False)
		self.assertEqual(Sender.received[0]["store"]["instance"], self.other)

	def test_two_busy_stores_get_the_same_time(self):
		for number in range(300):
			self.put(f"product:{number}")
			self.put(f"product:{number}", store=self.other)
		self.seconds(order_a=0.2, order_b=0.2)
		process_due(commit=False)
		self.assertGreater(len(Sender.received), 225)
		self.assertLess(abs(self.sent_at(self.store) - self.sent_at(self.other)), 30)

	def test_a_store_that_refuses_everything_is_left_alone_until_the_next_round(self):
		for outcome in (OUTCOME_FAILED, OUTCOME_REFUSED, OUTCOME_NOT_CONFIRMED):
			with self.subTest(outcome=outcome):
				Sender.received.clear()
				for number in range(MOST_WITHOUT_LUCK + 5):
					self.put(f"{outcome}:{number}")
				self.put(outcome, store=self.other)
				Sender.answer = lambda change, outcome=outcome: (
					SendResult(outcome) if change["store"]["instance"] == self.store else None
				)
				counts = process_due(commit=False)
				self.assertEqual(self.sent_at(self.store), MOST_WITHOUT_LUCK)
				self.assertEqual(counts.get("sent"), 1)
				frappe.db.set_value(CHANGE, {"external_instance": self.store}, "status", "Cancelled")

	def test_a_round_ends_when_its_time_is_used(self):
		for number in range(60):
			self.put(f"product:{number}")
		self.seconds(order_a=7)
		process_due(commit=False)
		self.assertEqual(len(Sender.received), 8)


class TestTheUpgrade(SendOrderCase):
	def test_waiting_changes_from_before_get_their_turn(self):
		product, sold_out = self.put("product:1"), self.stock("stock:1", 0)
		stock, stop = self.stock("stock:2", 7), self.put("stop:1", STOP_OPERATION)
		done = self.stock("stock:3", 0)
		frappe.db.set_value(CHANGE, done, "status", SENT)
		everything = (product, sold_out, stock, stop, done)
		for name in everything:
			frappe.db.set_value(CHANGE, name, "turn", TURN_REST, update_modified=False)
		turn_on_the_send_list.execute()
		self.assertEqual(
			[frappe.db.get_value(CHANGE, name, "turn") for name in everything],
			[TURN_REST, TURN_SOLD_OUT, TURN_STOCK, TURN_STOP, TURN_REST],
		)


class TestTheClock(SendOrderCase):
	def test_both_lists_are_worked_every_minute(self):
		for job in ("sending", "receiving"):
			method = f"cetech_commerce_bridge.{job}.worker.process_due"
			self.assertIn(method, hooks.scheduler_events["cron"]["* * * * *"])
			self.assertNotIn(method, hooks.scheduler_events.get("all", ()))
