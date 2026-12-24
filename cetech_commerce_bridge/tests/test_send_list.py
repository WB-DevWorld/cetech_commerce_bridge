# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The send list: what is kept, what may go, what happens after each kind of answer.

No store is reached. The senders here are stand-ins that answer what the test tells them to.
"""

import json
from datetime import timedelta
from typing import ClassVar
from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase, validation_errors
from cetech_pim.tests.factories import make_instance, make_system, make_user
from frappe.utils import add_to_date, get_datetime, now_datetime

from cetech_commerce_bridge.sending import (
	ATTEMPT,
	CANCELLED,
	CHANGE,
	HELD_EARLIER_CHANGE,
	HELD_NO_SENDER,
	HELD_STORE_NOT_LIVE,
	HELD_STORE_OFF,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	OUTCOME_FAILED,
	OUTCOME_NOT_CONFIRMED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
	REPLACED,
	SENDING,
	SENT,
	WAITING,
	WILL_RETRY,
)
from cetech_commerce_bridge.sending.outbox import (
	cancel_change,
	confirm_arrival,
	enqueue_change,
	held_reason,
	try_again,
	try_again_many,
)
from cetech_commerce_bridge.sending.senders import SendResult, get_sender, registered_senders
from cetech_commerce_bridge.sending.worker import (
	BATCH,
	process_change,
	process_due,
	recover_stuck,
	retry_wait_minutes,
)

SYSTEM_CODE = "sendlist_shop"
SENDERS = "cetech_commerce_bridge.sending.senders.registered_senders"


class StandInSender:
	"""Answers from a list, and remembers what it was handed."""

	answers: ClassVar[list] = []
	received: ClassVar[list] = []

	def send(self, change):
		type(self).received.append(change)
		answer = type(self).answers.pop(0) if type(self).answers else SendResult(OUTCOME_SENT)
		if isinstance(answer, Exception):
			raise answer
		return answer


STAND_IN = f"{StandInSender.__module__}.StandInSender"


class SendListCase(PIMTestCase):
	def setUp(self):
		super().setUp()
		StandInSender.answers = []
		StandInSender.received = []
		self.system = make_system(SYSTEM_CODE, "Send List Shop")
		self.store = make_instance(
			"sendlist_store", "Send List Store", self.system.name, outbound_mode="Live"
		)

	def with_sender(self):
		"""Pretend a sender for this kind of store is installed, for the length of the test."""
		patcher = patch(SENDERS, return_value={SYSTEM_CODE: STAND_IN})
		patcher.start()
		self.addCleanup(patcher.stop)

	def list_change(self, key="product:one", payload=None, **kwargs):
		result = enqueue_change(
			external_instance=self.store.name,
			operation=kwargs.pop("operation", "catalogue.product.save"),
			business_key=key,
			payload=payload if payload is not None else {"title": "Hammer"},
			**kwargs,
		)
		return result["name"]

	def value(self, name, field):
		return frappe.db.get_value(CHANGE, name, field)

	def attempts_of(self, name):
		return frappe.get_all(
			ATTEMPT,
			filters={"outgoing_change": name},
			fields=["attempt_number", "outcome", "error_code", "error_message", "external_reference"],
			order_by="attempt_number asc",
		)


class TestListingAChange(SendListCase):
	def test_a_change_is_listed_as_waiting_and_nothing_is_sent(self):
		name = self.list_change()
		self.assertEqual(self.value(name, "status"), WAITING)
		self.assertEqual(self.value(name, "attempts"), 0)
		self.assertEqual(self.attempts_of(name), [])

	def test_the_same_change_asked_for_twice_is_listed_once(self):
		first = enqueue_change(
			external_instance=self.store.name,
			operation="catalogue.product.save",
			business_key="product:one",
			payload={"title": "Hammer", "weight": 2},
		)
		second = enqueue_change(
			external_instance=self.store.name,
			operation="catalogue.product.save",
			business_key="product:one",
			payload={"weight": 2, "title": "Hammer"},
		)
		self.assertTrue(first["created"])
		self.assertFalse(second["created"])
		self.assertEqual(first["name"], second["name"])
		self.assertEqual(frappe.db.count(CHANGE, {"external_instance": self.store.name}), 1)

	def test_the_same_change_for_another_store_is_a_change_of_its_own(self):
		other = make_instance("sendlist_other", "Other Store", self.system.name)
		first = self.list_change()
		second = enqueue_change(
			external_instance=other.name,
			operation="catalogue.product.save",
			business_key="product:one",
			payload={"title": "Hammer"},
		)["name"]
		self.assertNotEqual(first, second)

	def test_a_newer_change_takes_the_place_of_one_that_has_not_gone_out(self):
		older = self.list_change(payload={"title": "Hammer"}, revision=1)
		newer = self.list_change(payload={"title": "Claw hammer"}, revision=2)
		self.assertEqual(self.value(older, "status"), REPLACED)
		self.assertIn(newer, self.value(older, "decision_note"))
		self.assertEqual(self.value(newer, "status"), WAITING)

	def test_an_older_change_that_turns_up_late_never_goes_out(self):
		self.with_sender()
		newer = self.list_change(payload={"title": "Claw hammer"}, revision=5)
		self.assertEqual(process_change(newer, commit=False), "sent")
		late = self.list_change(payload={"title": "Hammer"}, revision=3)
		self.assertEqual(self.value(late, "status"), REPLACED)
		self.assertEqual(process_change(late, commit=False), "skipped")
		self.assertEqual(len(StandInSender.received), 1)

	def test_without_revisions_the_later_request_is_the_newer(self):
		first = self.list_change(payload={"stock": 5}, operation="stock.level.set")
		second = self.list_change(payload={"stock": 4}, operation="stock.level.set")
		self.assertEqual(self.value(first, "status"), REPLACED)
		self.assertEqual(self.value(second, "status"), WAITING)

	def test_changes_that_must_each_arrive_are_all_kept(self):
		first = self.list_change(
			payload={"step": "packed"}, operation="order.status.tell", replaces_older=False
		)
		second = self.list_change(
			payload={"step": "dispatched"}, operation="order.status.tell", replaces_older=False
		)
		self.assertEqual(self.value(first, "status"), WAITING)
		self.assertEqual(self.value(second, "status"), WAITING)

	def test_a_change_may_not_carry_a_credential(self):
		with self.assertRaises(validation_errors()):
			self.list_change(payload={"title": "Hammer", "password": "x"})
		self.assertEqual(frappe.db.count(CHANGE, {"external_instance": self.store.name}), 0)

	def test_what_is_refused_at_the_door(self):
		for bad in (
			{"operation": "Save Product"},
			{"operation": "save"},
			{"key": " "},
			{"payload": ["not", "named"]},
			{"revision": -1},
		):
			with self.subTest(bad=bad), self.assertRaises(validation_errors()):
				self.list_change(**bad)
		with self.assertRaises(frappe.DoesNotExistError):
			enqueue_change(
				external_instance="no_such_store",
				operation="catalogue.product.save",
				business_key="product:one",
				payload={},
			)

	def test_a_change_cannot_be_written_or_deleted_by_hand(self):
		name = self.list_change()
		doc = frappe.get_doc(CHANGE, name)
		doc.status = SENT
		with self.assertRaises(validation_errors()):
			doc.save(ignore_permissions=True)
		with self.assertRaises(validation_errors()):
			frappe.delete_doc(CHANGE, name, ignore_permissions=True)
		with self.assertRaises(validation_errors()):
			frappe.get_doc(
				{
					"doctype": CHANGE,
					"title": "By hand",
					"external_instance": self.store.name,
					"operation": "catalogue.product.save",
					"business_key": "product:two",
					"idempotency_key": "by-hand",
				}
			).insert(ignore_permissions=True)


class TestWhatHoldsAChange(SendListCase):
	def test_only_the_woocommerce_and_medusa_senders_are_installed(self):
		"""The real registry, not a stand-in: one sender for WooCommerce stores (0.6.0), and one for
		Medusa stores' stock levels (branch `feat/medusa-adapter`, a draft for the owner's word)."""
		self.assertEqual(
			registered_senders(),
			{
				"woocommerce": "cetech_commerce_bridge.woocommerce.sender.Sender",
				"medusa": "cetech_commerce_bridge.medusa.sender.Sender",
			},
		)
		self.assertIsNotNone(get_sender("woocommerce"))
		self.assertIsNotNone(get_sender("medusa"))
		self.assertIsNone(get_sender(SYSTEM_CODE))

	def test_with_no_sender_the_change_waits_and_says_why(self):
		name = self.list_change()
		self.assertEqual(self.value(name, "held_for"), HELD_NO_SENDER)
		self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual(self.value(name, "status"), WAITING)
		self.assertEqual(self.value(name, "attempts"), 0)
		self.assertEqual(self.attempts_of(name), [])

	def test_a_store_that_is_not_live_holds_its_changes(self):
		self.with_sender()
		for mode in ("Disabled", "Dry Run", None):
			with self.subTest(mode=mode):
				frappe.db.set_value("PIM External Instance", self.store.name, "outbound_mode", mode)
				name = self.list_change(key=f"product:{mode}")
				self.assertEqual(self.value(name, "held_for"), HELD_STORE_NOT_LIVE)
				self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual(StandInSender.received, [])

	def test_a_store_or_system_switched_off_holds_its_changes(self):
		self.with_sender()
		name = self.list_change()
		frappe.db.set_value("PIM External Instance", self.store.name, "enabled", 0)
		self.assertEqual(held_reason(name), HELD_STORE_OFF)
		frappe.db.set_value("PIM External Instance", self.store.name, "enabled", 1)
		frappe.db.set_value("PIM External System", self.system.name, "enabled", 0)
		self.assertEqual(held_reason(name), HELD_STORE_OFF)
		self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual(self.value(name, "held_for"), HELD_STORE_OFF)
		self.assertEqual(StandInSender.received, [])

	def test_a_held_change_goes_out_once_nothing_holds_it(self):
		self.with_sender()
		frappe.db.set_value("PIM External Instance", self.store.name, "outbound_mode", "Disabled")
		name = self.list_change()
		self.assertEqual(process_change(name, commit=False), "held")
		frappe.db.set_value("PIM External Instance", self.store.name, "outbound_mode", "Live")
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.value(name, "held_for") or "", "")

	def test_a_later_change_waits_for_an_earlier_one_to_the_same_thing(self):
		self.with_sender()
		StandInSender.answers = [SendResult(OUTCOME_NOT_CONFIRMED)]
		first = self.list_change(
			payload={"step": "packed"}, operation="order.status.tell", replaces_older=False
		)
		second = self.list_change(
			payload={"step": "dispatched"}, operation="order.status.tell", replaces_older=False
		)
		self.assertEqual(self.value(second, "held_for"), HELD_EARLIER_CHANGE)
		self.assertEqual(process_change(second, commit=False), "held")
		self.assertEqual(process_change(first, commit=False), "not_confirmed")
		# Nobody knows whether the first arrived, so the second still waits.
		self.assertEqual(process_change(second, commit=False), "held")
		confirm_arrival(first, 1, note="Seen at the store.")
		self.assertEqual(process_change(second, commit=False), "sent")
		self.assertEqual([c["payload"]["step"] for c in StandInSender.received], ["packed", "dispatched"])

	def test_a_change_to_another_thing_does_not_wait(self):
		self.with_sender()
		StandInSender.answers = [SendResult(OUTCOME_NOT_CONFIRMED)]
		first = self.list_change(key="product:one")
		other = self.list_change(key="product:two")
		process_change(first, commit=False)
		self.assertEqual(process_change(other, commit=False), "sent")


class TestSending(SendListCase):
	def setUp(self):
		super().setUp()
		self.with_sender()

	def test_a_change_the_store_confirms_is_sent(self):
		StandInSender.answers = [SendResult(OUTCOME_SENT, external_reference="1234")]
		name = self.list_change(payload={"title": "Hammer"}, revision=7)
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.value(name, "status"), SENT)
		self.assertEqual(self.value(name, "external_reference"), "1234")
		self.assertIsNotNone(self.value(name, "sent_on"))
		self.assertEqual(self.value(name, "attempts"), 1)
		self.assertEqual([(a.attempt_number, a.outcome) for a in self.attempts_of(name)], [(1, OUTCOME_SENT)])
		handed = StandInSender.received[0]
		self.assertEqual(handed["payload"], {"title": "Hammer"})
		self.assertEqual(handed["revision"], 7)
		self.assertEqual(handed["attempt"], 1)
		self.assertEqual(handed["store"]["instance"], self.store.name)
		self.assertEqual(handed["store"]["system_code"], SYSTEM_CODE)
		self.assertEqual(handed["idempotency_key"], self.value(name, "idempotency_key"))

	def test_a_sent_change_is_not_sent_again(self):
		name = self.list_change()
		process_change(name, commit=False)
		self.assertEqual(process_change(name, commit=False), "skipped")
		self.assertEqual(len(StandInSender.received), 1)

	def test_a_failed_attempt_is_tried_again_later_and_later_each_time(self):
		StandInSender.answers = [
			SendResult(OUTCOME_FAILED, error_code="busy", message="The store was busy."),
			SendResult(OUTCOME_FAILED, error_code="busy", message="The store was busy."),
			SendResult(OUTCOME_SENT, external_reference="88"),
		]
		name = self.list_change()
		before = now_datetime()
		self.assertEqual(process_change(name, commit=False), "failed")
		self.assertEqual(self.value(name, "status"), WILL_RETRY)
		self.assertEqual(self.value(name, "last_error_code"), "busy")
		first_wait = get_datetime(self.value(name, "next_attempt_after")) - before
		self.assertGreaterEqual(first_wait, timedelta(minutes=1) - timedelta(seconds=1))
		# Not before its time.
		self.assertEqual(process_change(name, commit=False), "skipped")

		self._make_due(name)
		before = now_datetime()
		self.assertEqual(process_change(name, commit=False), "failed")
		second_wait = get_datetime(self.value(name, "next_attempt_after")) - before
		self.assertGreater(second_wait, first_wait)

		self._make_due(name)
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.value(name, "status"), SENT)
		self.assertIsNone(self.value(name, "last_error"))
		self.assertEqual(
			[a.outcome for a in self.attempts_of(name)], [OUTCOME_FAILED, OUTCOME_FAILED, OUTCOME_SENT]
		)

	def test_the_store_may_ask_for_a_longer_wait(self):
		StandInSender.answers = [SendResult(OUTCOME_FAILED, retry_after_seconds=3600)]
		name = self.list_change()
		before = now_datetime()
		process_change(name, commit=False)
		wait = get_datetime(self.value(name, "next_attempt_after")) - before
		self.assertGreaterEqual(wait, timedelta(minutes=59))

	def test_after_the_allowed_attempts_it_stops_for_a_person(self):
		StandInSender.answers = [SendResult(OUTCOME_FAILED, error_code="busy")] * 3
		name = self.list_change(max_attempts=3)
		for expected in (WILL_RETRY, WILL_RETRY, NEEDS_ATTENTION):
			self._make_due(name)
			process_change(name, commit=False)
			self.assertEqual(self.value(name, "status"), expected)
		self.assertIsNone(self.value(name, "next_attempt_after"))
		self.assertEqual(process_change(name, commit=False), "skipped")
		self.assertEqual(len(StandInSender.received), 3)

	def test_a_refusal_stops_at_once(self):
		StandInSender.answers = [
			SendResult(OUTCOME_REFUSED, error_code="invalid", message="No such category.")
		]
		name = self.list_change()
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertEqual(self.value(name, "status"), NEEDS_ATTENTION)
		self.assertEqual(self.value(name, "last_error"), "No such category.")
		self.assertEqual(self.value(name, "attempts"), 1)

	def test_an_answer_that_never_came_is_not_guessed_at(self):
		StandInSender.answers = [SendResult(OUTCOME_NOT_CONFIRMED, error_code="timeout")]
		name = self.list_change()
		self.assertEqual(process_change(name, commit=False), "not_confirmed")
		self.assertEqual(self.value(name, "status"), NOT_CONFIRMED)
		self.assertEqual(process_change(name, commit=False), "skipped")
		self.assertEqual(len(StandInSender.received), 1)

	def test_a_sender_that_breaks_off_leaves_the_change_not_confirmed(self):
		StandInSender.answers = [RuntimeError("line dropped")]
		name = self.list_change()
		self.assertEqual(process_change(name, commit=False), "not_confirmed")
		self.assertEqual(self.value(name, "status"), NOT_CONFIRMED)
		attempt = self.attempts_of(name)[0]
		self.assertEqual(attempt.error_code, "sender_stopped")
		self.assertIn("line dropped", attempt.error_message)

	def test_a_sender_that_answers_nonsense_leaves_the_change_not_confirmed(self):
		StandInSender.answers = ["ok"]
		name = self.list_change()
		self.assertEqual(process_change(name, commit=False), "not_confirmed")

	def test_an_error_text_that_looks_like_a_credential_is_not_kept(self):
		StandInSender.answers = [
			SendResult(OUTCOME_REFUSED, error_code="auth", message="Bad Authorization: Bearer abc123")
		]
		name = self.list_change()
		process_change(name, commit=False)
		self.assertNotIn("abc123", self.value(name, "last_error"))
		self.assertNotIn("abc123", self.attempts_of(name)[0].error_message)

	def test_a_change_left_in_sending_becomes_not_confirmed(self):
		name = self.list_change()
		frappe.db.set_value(
			CHANGE,
			name,
			{
				"status": SENDING,
				"claim_token": "lost",
				"claimed_on": add_to_date(now_datetime(), minutes=-40),
			},
		)
		recent = self.list_change(key="product:recent")
		frappe.db.set_value(
			CHANGE, recent, {"status": SENDING, "claim_token": "busy", "claimed_on": now_datetime()}
		)
		self.assertEqual(recover_stuck(commit=False), 1)
		self.assertEqual(self.value(name, "status"), NOT_CONFIRMED)
		self.assertEqual(self.attempts_of(name)[0].error_code, "worker_stopped")
		self.assertEqual(self.value(recent, "status"), SENDING)
		self.assertEqual(StandInSender.received, [])

	def test_the_round_takes_what_is_due_oldest_first(self):
		StandInSender.answers = [SendResult(OUTCOME_FAILED)]
		failed = self.list_change(key="product:a")
		process_change(failed, commit=False)
		StandInSender.received.clear()
		second = self.list_change(key="product:b")
		third = self.list_change(key="product:c")
		frappe.db.set_value(CHANGE, second, "creation", add_to_date(now_datetime(), minutes=-10))
		counts = process_due(commit=False)
		self.assertEqual(counts.get("sent"), 2)
		self.assertEqual([c["name"] for c in StandInSender.received], [second, third])
		# The failed one waits for its time and was not looked at.
		self.assertEqual(self.value(failed, "status"), WILL_RETRY)

	def test_a_store_that_takes_nothing_does_not_keep_another_from_its_turn(self):
		quiet = make_instance("sendlist_quiet", "Quiet Store", self.system.name, outbound_mode="Disabled")
		held = []
		for number in range(12):
			name = enqueue_change(
				external_instance=quiet.name,
				operation="catalogue.product.save",
				business_key=f"product:{number}",
				payload={"title": str(number)},
			)["name"]
			frappe.db.set_value(
				CHANGE, name, {"creation": add_to_date(now_datetime(), hours=-2), "held_for": ""}
			)
			held.append(name)
		live = self.list_change(key="product:live")
		# A round that looks at five changes, with twelve older ones of the quiet store before it.
		counts = process_due(limit=5, commit=False)
		self.assertEqual(counts.get("sent"), 1)
		self.assertEqual(self.value(live, "status"), SENT)
		self.assertEqual(StandInSender.received[0]["name"], live)
		for name in held:
			self.assertEqual(self.value(name, "status"), WAITING)
			self.assertEqual(self.value(name, "held_for"), HELD_STORE_NOT_LIVE)

	def test_waiting_changes_do_not_keep_another_store_from_its_turn(self):
		# One product with many versions, refused by its shop: every version waits for it.
		waits = {"doctype": "PIM Product Model", "name": "not-at-the-store", "entity_type": "Product"}
		held = [
			self.list_change(key=f"version:{number}", payload={"title": str(number), "waits_for": waits})
			for number in range(BATCH + 5)
		]
		other = make_instance("sendlist_other", "Other Store", self.system.name, outbound_mode="Live")
		live = enqueue_change(
			external_instance=other.name,
			operation="stock.level.set",
			business_key="stock:one",
			payload={"quantity": 3},
		)["name"]
		counts = process_due(commit=False)
		self.assertEqual(counts.get("sent"), 1)
		self.assertEqual(counts.get("held"), len(held))
		self.assertEqual(self.value(live, "status"), SENT)
		self.assertEqual({self.value(name, "status") for name in held}, {WAITING})
		# Once what they wait for is at the store, they go by themselves: a round's worth, oldest first.
		with patch("cetech_commerce_bridge.sending.outbox.store_ids.reference_of", return_value="77"):
			self.assertEqual(process_due(commit=False).get("sent"), BATCH)
			self.assertEqual([c["name"] for c in StandInSender.received[1:]], held[:BATCH])
			self.assertEqual(process_due(commit=False).get("sent"), 5)

	def test_a_round_never_sends_a_later_change_before_an_earlier_one(self):
		StandInSender.answers = [SendResult(OUTCOME_NOT_CONFIRMED)]
		steps = [
			self.list_change(payload={"step": step}, operation="order.status.tell", replaces_older=False)
			for step in ("packed", "dispatched", "delivered")
		]
		counts = process_due(limit=1, commit=False)
		self.assertEqual((counts.get("not_confirmed"), counts.get("held")), (1, None))
		self.assertEqual(process_due(commit=False).get("held"), 2)
		confirm_arrival(steps[0], 1, note="Seen at the store.")
		self.assertEqual(process_due(commit=False).get("sent"), 2)
		self.assertEqual(
			[c["payload"]["step"] for c in StandInSender.received], ["packed", "dispatched", "delivered"]
		)

	def test_the_waits_between_attempts(self):
		self.assertEqual([retry_wait_minutes(n) for n in (1, 2, 3, 4, 5, 9)], [1, 5, 15, 60, 240, 240])

	def _make_due(self, name):
		if self.value(name, "next_attempt_after"):
			frappe.db.set_value(CHANGE, name, "next_attempt_after", add_to_date(now_datetime(), minutes=-1))


class TestWhatAManagerMayDo(SendListCase):
	def setUp(self):
		super().setUp()
		self.with_sender()
		self.manager = make_user("sendlist.manager@example.com", "PIM Manager")
		self.editor = make_user("sendlist.editor@example.com", "PIM Editor")

	def as_user(self, user):
		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_try_again_gives_a_stopped_change_another_round(self):
		StandInSender.answers = [SendResult(OUTCOME_REFUSED, error_code="invalid")]
		name = self.list_change()
		process_change(name, commit=False)
		self.as_user(self.manager)
		self.assertEqual(try_again(name, note="Category added at the store."), WAITING)
		frappe.set_user("Administrator")
		self.assertEqual(self.value(name, "decided_by"), self.manager.name)
		self.assertEqual(self.value(name, "max_attempts"), 6)
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual([a.attempt_number for a in self.attempts_of(name)], [1, 2])

	def test_many_stopped_changes_are_sent_again_at_once_and_no_other(self):
		stopped = [self.list_change(f"product:again-{n}") for n in range(2)]
		unsure = self.list_change("product:unsure")
		waiting = self.list_change("product:waiting")
		for name in stopped:
			frappe.db.set_value(CHANGE, name, "status", NEEDS_ATTENTION)
		frappe.db.set_value(CHANGE, unsure, "status", NOT_CONFIRMED)
		counts = try_again_many(json.dumps([*stopped, unsure, waiting]), note="The store is back")
		self.assertEqual(counts, {"again": 2, "skipped": 2})
		for name in stopped:
			self.assertEqual(
				frappe.db.get_value(CHANGE, name, ["status", "decision_note"]), (WAITING, "The store is back")
			)
		self.assertEqual(frappe.db.get_value(CHANGE, unsure, "status"), NOT_CONFIRMED)
		with self.assertRaises(frappe.ValidationError):
			try_again_many([])

	def test_cancel_stops_a_change_that_has_not_gone_out(self):
		name = self.list_change()
		self.as_user(self.manager)
		self.assertEqual(cancel_change(name, note="No longer wanted."), CANCELLED)
		frappe.set_user("Administrator")
		self.assertEqual(process_change(name, commit=False), "skipped")
		self.assertEqual(StandInSender.received, [])
		self.assertEqual(self.value(name, "decision_note"), "No longer wanted.")

	def test_it_arrived_settles_a_change_as_sent(self):
		StandInSender.answers = [SendResult(OUTCOME_NOT_CONFIRMED)]
		name = self.list_change()
		process_change(name, commit=False)
		self.as_user(self.manager)
		self.assertEqual(confirm_arrival(name, 1, note="It is there.", external_reference="551"), SENT)
		frappe.set_user("Administrator")
		self.assertEqual(self.value(name, "external_reference"), "551")
		self.assertEqual(len(StandInSender.received), 1)

	def test_it_did_not_arrive_sends_it_again(self):
		StandInSender.answers = [SendResult(OUTCOME_NOT_CONFIRMED), SendResult(OUTCOME_SENT)]
		name = self.list_change()
		process_change(name, commit=False)
		self.as_user(self.manager)
		self.assertEqual(confirm_arrival(name, 0, note="Not at the store."), WAITING)
		frappe.set_user("Administrator")
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(len(StandInSender.received), 2)

	def test_each_step_only_at_its_stage(self):
		name = self.list_change()
		self.as_user(self.manager)
		with self.assertRaises(validation_errors()):
			try_again(name)
		with self.assertRaises(validation_errors()):
			confirm_arrival(name, 1)
		frappe.set_user("Administrator")
		process_change(name, commit=False)
		frappe.set_user(self.manager.name)
		with self.assertRaises(validation_errors()):
			cancel_change(name)

	def test_an_editor_may_not_decide_and_may_not_read_the_list(self):
		name = self.list_change()
		self.as_user(self.editor)
		for step in (
			lambda: try_again(name),
			lambda: cancel_change(name),
			lambda: confirm_arrival(name, 1),
		):
			with self.assertRaises(frappe.PermissionError):
				step()
		self.assertFalse(frappe.has_permission(CHANGE, "read"))
		self.assertFalse(frappe.has_permission(ATTEMPT, "read"))

	def test_a_manager_may_read_and_may_not_write(self):
		self.as_user(self.manager)
		self.assertTrue(frappe.has_permission(CHANGE, "read"))
		self.assertTrue(frappe.has_permission(ATTEMPT, "read"))
		for doctype in (CHANGE, ATTEMPT):
			for right in ("create", "write", "delete"):
				self.assertFalse(frappe.has_permission(doctype, right), f"{doctype} {right}")
