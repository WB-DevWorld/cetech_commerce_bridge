# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The incoming list: what is kept, what is dropped, what happens after each kind of outcome.

No store is reached and no real message comes in. The handlers and the receiver here are
stand-ins that answer what the test tells them to.
"""

import json
from datetime import timedelta
from typing import ClassVar
from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase, validation_errors
from cetech_pim.tests.factories import make_instance, make_system, make_user
from frappe.utils import add_to_date, get_datetime, now_datetime
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from cetech_commerce_bridge.medusa.receiver import TOPICS as MEDUSA_TOPICS
from cetech_commerce_bridge.receiving import (
	HANDLED,
	HANDLING,
	HELD_EARLIER_MESSAGE,
	HELD_NO_HANDLER,
	HELD_STORE_OFF,
	HOW_PUSHED,
	IN_HAND,
	MESSAGE,
	NEEDS_ATTENTION,
	OUTCOME_FAILED,
	OUTCOME_HANDLED,
	OUTCOME_REFUSED,
	RECEIVED,
	SET_ASIDE,
	WILL_RETRY,
	door,
)
from cetech_commerce_bridge.receiving.handlers import HandleResult, get_handler, registered_handlers
from cetech_commerce_bridge.receiving.inbox import NOT_KEPT, record_message, set_aside, try_again
from cetech_commerce_bridge.receiving.receivers import Arrival, NotGenuine, get_receiver
from cetech_commerce_bridge.receiving.worker import PAGE, process_due, process_message, recover_stuck

SYSTEM_CODE = "inbox_shop"
HANDLERS = "cetech_commerce_bridge.receiving.handlers.registered_handlers"
RECEIVERS = "cetech_commerce_bridge.receiving.receivers.registered_receivers"
# A kind no app handles, so that the list behaves as with no handler (orders have one since 0.14.1).
TOPIC = "inbox_test.created"


class StandInHandler:
	"""Answers from a list, remembers what it was handed, and may write a record on the way."""

	answers: ClassVar[list] = []
	received: ClassVar[list] = []
	write: ClassVar[bool] = False

	@classmethod
	def handle(cls, message):
		cls.received.append(message)
		if cls.write:
			frappe.get_doc(
				{"doctype": "ToDo", "description": f"incoming-list test {message['name']}"}
			).insert(ignore_permissions=True)
		answer = cls.answers.pop(0) if cls.answers else HandleResult(OUTCOME_HANDLED, message="Done.")
		if isinstance(answer, Exception):
			raise answer
		return answer


class StandInReceiver:
	"""Genuine when the body carries the word the test expects in its signature header."""

	def read(self, store, headers, body):
		if headers.get("x-test-signature") != "good":
			raise NotGenuine
		data = json.loads(body or b"{}")
		return [
			Arrival(
				topic=data["topic"],
				payload=data.get("payload", {}),
				event_id=data.get("id"),
				business_key=data.get("about"),
			)
		]


def stand_in_handle(message):
	return StandInHandler.handle(message)


STAND_IN_HANDLER = f"{StandInHandler.__module__}.stand_in_handle"
STAND_IN_RECEIVER = f"{StandInReceiver.__module__}.StandInReceiver"


class IncomingListCase(PIMTestCase):
	def setUp(self):
		super().setUp()
		StandInHandler.answers = []
		StandInHandler.received = []
		StandInHandler.write = False
		# A site may hold messages of its own (examples for a look, say). Inside this test's
		# transaction, which is undone afterwards, they are out of the round's way.
		frappe.db.sql(
			f"update `tab{MESSAGE}` set status = 'Set Aside' where status in ('Received', 'Will Retry')"
		)
		self.system = make_system(SYSTEM_CODE, "Incoming List Shop")
		self.store = make_instance("inbox_store", "Incoming List Store", self.system.name)

	def with_handler(self, topic=TOPIC):
		patcher = patch(HANDLERS, return_value={topic: STAND_IN_HANDLER})
		patcher.start()
		self.addCleanup(patcher.stop)

	def keep(self, event_id="1001", about="order:1001", payload=None, **kwargs):
		return record_message(
			external_instance=kwargs.pop("store", self.store.name),
			topic=kwargs.pop("topic", TOPIC),
			payload=payload if payload is not None else {"id": 1001, "total": "250.00"},
			event_id=event_id,
			business_key=about,
			**kwargs,
		)["name"]

	def value(self, name, field):
		return frappe.db.get_value(MESSAGE, name, field)

	def attempts_of(self, name):
		return frappe.get_all(
			HANDLING,
			filters={"incoming_message": name},
			fields=["attempt_number", "outcome", "error_code", "error_message"],
			order_by="attempt_number asc",
		)

	def todos(self):
		return frappe.db.count("ToDo", {"description": ("like", "incoming-list test %")})


class TestKeepingAMessage(IncomingListCase):
	def test_a_message_is_kept_and_nothing_acts_on_it(self):
		name = self.keep()
		self.assertEqual(self.value(name, "status"), RECEIVED)
		self.assertEqual(self.value(name, "held_for"), HELD_NO_HANDLER)
		self.assertEqual(self.value(name, "times_received"), 1)
		self.assertEqual(self.value(name, "title"), "inbox_test.created order:1001")
		self.assertEqual(json.loads(self.value(name, "payload"))["total"], "250.00")

	def test_the_same_message_twice_is_kept_once_and_counted(self):
		first = self.keep()
		again = record_message(
			external_instance=self.store.name, topic=TOPIC, payload={"id": 1001, "other": 1}, event_id="1001"
		)
		self.assertEqual(again["name"], first)
		self.assertFalse(again["created"])
		self.assertEqual(self.value(first, "times_received"), 2)
		self.assertEqual(frappe.db.count(MESSAGE, {"external_instance": self.store.name}), 1)

	def test_the_same_number_from_another_store_is_a_message_of_its_own(self):
		other = make_instance("inbox_store_2", "Second Incoming Store", self.system.name)
		self.assertNotEqual(self.keep(), self.keep(store=other.name))

	def test_without_a_number_the_same_content_is_the_same_message(self):
		first = self.keep(event_id=None)
		self.assertEqual(self.keep(event_id=None), first)
		self.assertNotEqual(self.keep(event_id=None, payload={"id": 1001, "total": "300.00"}), first)

	def test_a_key_or_password_in_a_message_is_not_kept(self):
		name = self.keep(
			payload={"id": 7, "meta": [{"consumer_secret": "cs_abc"}], "password": "x", "note": "fine"}
		)
		kept = json.loads(self.value(name, "payload"))
		self.assertEqual(kept["password"], NOT_KEPT)
		self.assertEqual(kept["meta"][0]["consumer_secret"], NOT_KEPT)
		self.assertEqual(kept["note"], "fine")
		self.assertNotIn("cs_abc", self.value(name, "payload"))

	def test_what_is_refused(self):
		for kwargs in (
			{"topic": "Order Created"},
			{"topic": "order"},
			{"payload": ["not", "a", "dict"]},
			{"payload": {"big": "x" * (1024 * 1024 + 1)}},
			{"how": "By carrier pigeon"},
		):
			with self.subTest(kwargs=list(kwargs)), self.assertRaises(frappe.ValidationError):
				self.keep(event_id=str(len(str(kwargs))), **kwargs)
		with self.assertRaises(frappe.DoesNotExistError):
			self.keep(store="no_such_store")

	def test_a_message_cannot_be_written_or_deleted_by_hand(self):
		name = self.keep()
		doc = frappe.get_doc(MESSAGE, name)
		doc.status = HANDLED
		with self.assertRaises(validation_errors()):
			doc.save(ignore_permissions=True)
		with self.assertRaises(validation_errors()):
			frappe.delete_doc(MESSAGE, name, ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": MESSAGE, "title": "by hand"}).insert(ignore_permissions=True)


class TestDealingWithAMessage(IncomingListCase):
	def test_only_orders_have_a_handler_and_only_woocommerce_a_receiver(self):
		# WooCommerce's order topics, and Medusa's, kept apart under medusa.* (18 Dec 2026).
		self.assertEqual(
			set(registered_handlers()),
			{"order.created", "order.updated", "order.restored"} | set(MEDUSA_TOPICS),
		)
		self.assertIsNone(get_handler(TOPIC))
		self.assertIsNone(get_receiver(SYSTEM_CODE))

	def test_with_no_handler_the_round_holds_and_says_why(self):
		name = self.keep()
		frappe.db.set_value(MESSAGE, name, "held_for", "")
		process_due(commit=False)
		self.assertEqual(self.value(name, "status"), RECEIVED)
		self.assertEqual(self.value(name, "held_for"), HELD_NO_HANDLER)
		self.assertEqual(self.attempts_of(name), [])

	def test_a_handled_message_keeps_the_handlers_work(self):
		self.with_handler()
		StandInHandler.write = True
		name = self.keep()
		self.assertEqual(process_message(name, commit=False), "handled")
		self.assertEqual(self.value(name, "status"), HANDLED)
		self.assertEqual(self.value(name, "result_note"), "Done.")
		self.assertTrue(self.value(name, "handled_on"))
		self.assertEqual(self.todos(), 1)
		self.assertEqual(StandInHandler.received[0]["payload"]["total"], "250.00")
		self.assertEqual(StandInHandler.received[0]["business_key"], "order:1001")
		self.assertEqual([a.outcome for a in self.attempts_of(name)], [OUTCOME_HANDLED])

	def test_a_handled_message_is_not_handled_again(self):
		self.with_handler()
		name = self.keep()
		process_message(name, commit=False)
		self.keep()
		self.assertEqual(process_message(name, commit=False), "skipped")
		self.assertEqual(len(StandInHandler.received), 1)

	def test_a_failure_keeps_nothing_and_is_tried_again_later(self):
		self.with_handler()
		StandInHandler.write = True
		StandInHandler.answers = [HandleResult(OUTCOME_FAILED, message="Locked.", error_code="locked")]
		name = self.keep()
		before = now_datetime()
		self.assertEqual(process_message(name, commit=False), "failed")
		self.assertEqual(self.value(name, "status"), WILL_RETRY)
		self.assertEqual(self.todos(), 0)
		self.assertGreaterEqual(
			get_datetime(self.value(name, "next_attempt_after")), before + timedelta(minutes=1)
		)
		self.assertEqual(self.value(name, "last_error_code"), "locked")

	def test_a_handler_that_breaks_off_keeps_nothing(self):
		self.with_handler()
		StandInHandler.write = True
		StandInHandler.answers = [RuntimeError("the lookup broke")]
		name = self.keep()
		self.assertEqual(process_message(name, commit=False), "failed")
		self.assertEqual(self.value(name, "status"), WILL_RETRY)
		self.assertEqual(self.todos(), 0)
		self.assertEqual(self.value(name, "last_error_code"), "handler_stopped")
		self.assertIn("the lookup broke", self.value(name, "last_error"))

	def test_after_the_allowed_attempts_it_stops_for_a_person(self):
		self.with_handler()
		StandInHandler.answers = [HandleResult(OUTCOME_FAILED)] * 2
		name = self.keep(max_attempts=2)
		process_message(name, commit=False)
		frappe.db.set_value(MESSAGE, name, "next_attempt_after", None)
		process_message(name, commit=False)
		self.assertEqual(self.value(name, "status"), NEEDS_ATTENTION)
		self.assertEqual(len(self.attempts_of(name)), 2)

	def test_a_message_that_cannot_be_acted_on_stops_at_once(self):
		self.with_handler()
		StandInHandler.write = True
		StandInHandler.answers = [HandleResult(OUTCOME_REFUSED, message="No product 77 in the PIM.")]
		name = self.keep()
		self.assertEqual(process_message(name, commit=False), "refused")
		self.assertEqual(self.value(name, "status"), NEEDS_ATTENTION)
		self.assertEqual(self.todos(), 0)
		self.assertEqual(self.value(name, "last_error"), "No product 77 in the PIM.")

	def test_messages_about_one_thing_are_dealt_with_in_order(self):
		self.with_handler()
		StandInHandler.answers = [HandleResult(OUTCOME_FAILED)]
		first = self.keep(event_id="1", topic=TOPIC)
		second = self.keep(event_id="2", topic=TOPIC)
		process_due(commit=False)
		self.assertEqual(self.value(first, "status"), WILL_RETRY)
		self.assertEqual(self.value(second, "status"), RECEIVED)
		self.assertEqual(self.value(second, "held_for"), HELD_EARLIER_MESSAGE)
		other = self.keep(event_id="3", about="order:2002")
		process_due(commit=False)
		self.assertEqual(self.value(other, "status"), HANDLED)

	def test_the_store_clock_decides_which_came_first(self):
		self.with_handler()
		later = self.keep(event_id="10", occurred_on=add_to_date(now_datetime(), minutes=-1))
		earlier = self.keep(event_id="11", occurred_on=add_to_date(now_datetime(), minutes=-5))
		process_due(commit=False)
		self.assertEqual([m["event_id"] for m in StandInHandler.received], ["11"])
		process_due(commit=False)
		self.assertEqual([m["event_id"] for m in StandInHandler.received], ["11", "10"])
		self.assertEqual({self.value(later, "status"), self.value(earlier, "status")}, {HANDLED})

	def test_a_store_switched_off_holds_its_messages(self):
		self.with_handler()
		name = self.keep()
		frappe.db.set_value("PIM External Instance", self.store.name, "enabled", 0)
		self.assertEqual(process_message(name, commit=False), "held")
		self.assertEqual(self.value(name, "held_for"), HELD_STORE_OFF)
		frappe.db.set_value("PIM External Instance", self.store.name, "enabled", 1)
		self.assertEqual(process_message(name, commit=False), "handled")

	def test_waiting_messages_do_not_keep_a_newer_order_from_its_turn(self):
		self.with_handler()
		StandInHandler.answers = [HandleResult(OUTCOME_FAILED)]
		first = self.keep(event_id="0")
		process_message(first, commit=False)
		waiting = [self.keep(event_id=str(number)) for number in range(1, PAGE + 6)]
		newer = self.keep(event_id="900", about="order:2002")
		counts = process_due(commit=False)
		self.assertEqual((counts.get("handled"), counts.get("held")), (1, len(waiting)))
		self.assertEqual(self.value(newer, "status"), HANDLED)
		# Once the first one is dealt with, the rest go by themselves, oldest first.
		frappe.db.set_value(MESSAGE, first, "next_attempt_after", None)
		self.assertEqual(process_due(commit=False).get("handled"), PAGE + 6)
		self.assertEqual(
			[m["event_id"] for m in StandInHandler.received[2:]], [str(number) for number in range(PAGE + 6)]
		)

	def test_a_store_switched_off_does_not_fill_the_round(self):
		self.with_handler()
		names = [self.keep(event_id=str(number)) for number in range(3)]
		frappe.db.set_value("PIM External Instance", self.store.name, "enabled", 0)
		other = make_instance("inbox_store_3", "Third Incoming Store", self.system.name)
		live = self.keep(store=other.name)
		counts = process_due(limit=1, commit=False)
		self.assertEqual((counts.get("handled"), counts.get("held")), (1, None))
		self.assertEqual(self.value(live, "status"), HANDLED)
		self.assertEqual({self.value(name, "held_for") for name in names}, {HELD_STORE_OFF})

	def test_a_message_left_being_handled_is_tried_again(self):
		name = self.keep()
		frappe.db.set_value(
			MESSAGE, name, {"status": IN_HAND, "claimed_on": add_to_date(now_datetime(), minutes=-20)}
		)
		self.assertEqual(recover_stuck(commit=False), 1)
		self.assertEqual(self.value(name, "status"), WILL_RETRY)
		self.assertEqual([a.error_code for a in self.attempts_of(name)], ["worker_stopped"])


class TestWhatAManagerMayDo(IncomingListCase):
	def setUp(self):
		super().setUp()
		self.manager = make_user("inbox.manager@example.com", "PIM Manager")
		self.editor = make_user("inbox.editor@example.com", "PIM Editor")

	def as_user(self, user):
		frappe.set_user(user)
		self.addCleanup(frappe.set_user, "Administrator")

	def stopped(self):
		name = self.keep()
		frappe.db.set_value(MESSAGE, name, {"status": NEEDS_ATTENTION, "attempts": 5})
		return name

	def test_try_again_gives_a_stopped_message_another_round(self):
		name = self.stopped()
		self.as_user(self.manager.name)
		self.assertEqual(try_again(name, note="Product added to the PIM."), RECEIVED)
		self.assertEqual(self.value(name, "max_attempts"), 10)
		self.assertEqual(self.value(name, "decided_by"), self.manager.name)

	def test_set_aside_needs_a_reason(self):
		name = self.stopped()
		self.as_user(self.manager.name)
		with self.assertRaises(frappe.ValidationError):
			set_aside(name, note="  ")
		self.assertEqual(set_aside(name, note="A test order from the shop."), SET_ASIDE)
		self.assertEqual(self.value(name, "decision_note"), "A test order from the shop.")

	def test_a_handled_message_cannot_be_set_aside(self):
		name = self.keep()
		frappe.db.set_value(MESSAGE, name, "status", HANDLED)
		with self.assertRaises(frappe.ValidationError):
			set_aside(name, note="Too late.")

	def test_an_editor_may_not_decide_or_read(self):
		name = self.stopped()
		self.assertFalse(frappe.has_permission(MESSAGE, "read", user=self.editor.name))
		self.as_user(self.editor.name)
		with self.assertRaises(frappe.PermissionError):
			try_again(name)


class TestTheDoor(IncomingListCase):
	def knock(self, store, body, signature="good"):
		builder = EnvironBuilder(
			method="POST",
			data=json.dumps(body).encode(),
			headers={"X-Test-Signature": signature, "Content-Type": "application/json"},
		)
		frappe.local.request = Request(builder.get_environ())
		self.addCleanup(setattr, frappe.local, "request", None)
		frappe.local.response = frappe._dict()
		# What the web server would set: who knocked, and which address. The door counts per address.
		frappe.local.request_ip = "192.0.2.10"
		frappe.local.form_dict = frappe._dict(cmd="cetech_commerce_bridge.receiving.door.receive")
		answer = door.receive(store=store)
		return answer["status"], frappe.local.response.get("http_status_code")

	def with_receiver(self):
		patcher = patch(RECEIVERS, return_value={SYSTEM_CODE: STAND_IN_RECEIVER})
		patcher.start()
		self.addCleanup(patcher.stop)

	def kept(self):
		return frappe.db.count(MESSAGE, {"external_instance": self.store.name})

	def test_with_no_receiver_everything_is_turned_away_and_nothing_kept(self):
		body = {"topic": TOPIC, "id": "5"}
		self.assertEqual(self.knock(self.store.name, body), (404, 404))
		self.assertEqual(self.knock("no_such_store", body), (404, 404))
		self.assertEqual(self.knock("", body), (404, 404))
		self.assertEqual(self.kept(), 0)

	def test_a_message_that_is_not_genuine_is_turned_away(self):
		self.with_receiver()
		self.assertEqual(
			self.knock(self.store.name, {"topic": TOPIC, "id": "5"}, signature="bad"), (401, 401)
		)
		self.assertEqual(self.kept(), 0)

	def test_a_genuine_message_is_kept_and_answered_at_once(self):
		self.with_receiver()
		body = {"topic": TOPIC, "id": "5", "about": "order:5", "payload": {"id": 5}}
		self.assertEqual(self.knock(self.store.name, body), (200, 200))
		name = frappe.db.get_value(MESSAGE, {"external_instance": self.store.name}, "name")
		self.assertEqual(self.value(name, "how"), HOW_PUSHED)
		self.assertEqual(self.value(name, "genuine"), 1)
		self.assertEqual(self.value(name, "status"), RECEIVED)
		self.knock(self.store.name, body)
		self.assertEqual(self.kept(), 1)
		self.assertEqual(self.value(name, "times_received"), 2)

	def test_a_store_switched_off_is_turned_away(self):
		self.with_receiver()
		frappe.db.set_value("PIM External Instance", self.store.name, "enabled", 0)
		self.assertEqual(self.knock(self.store.name, {"topic": TOPIC, "id": "5"}), (404, 404))
		self.assertEqual(self.kept(), 0)
