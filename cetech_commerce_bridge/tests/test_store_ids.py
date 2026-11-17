# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The store's reference for a PIM record: handed to the sender, kept when a change arrives.

The PIM's own table holds it (PIM External Entity Mapping). This app keeps no second one.
No store is reached; a stand-in answers.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.base import validation_errors
from cetech_pim.tests.factories import ensure_language, make_category, make_instance, make_mapping, make_user

from cetech_commerce_bridge.sending import (
	CHANGE,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	OUTCOME_FAILED,
	OUTCOME_NOT_CONFIRMED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
	SENT,
	WILL_RETRY,
)
from cetech_commerce_bridge.sending.outbox import confirm_arrival, enqueue_change
from cetech_commerce_bridge.sending.senders import SendResult
from cetech_commerce_bridge.sending.store_ids import (
	MAPPING,
	known_reference,
	mappable_doctypes,
	settle_reference,
)
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests.test_send_list import SendListCase, StandInSender


class StoreIdCase(SendListCase):
	def setUp(self):
		super().setUp()
		self.with_sender()
		self.category = make_category("sendlist_hand_tools", "Hand Tools")
		self.other_category = make_category("sendlist_power_tools", "Power Tools")

	def list_for(self, record=None, payload=None, **kwargs):
		record = record or self.category
		return enqueue_change(
			external_instance=kwargs.pop("store", self.store.name),
			operation="catalogue.category.save",
			business_key=f"category:{record.name}",
			payload=payload if payload is not None else {"name": record.name},
			subject_doctype="PIM Category",
			subject_name=record.name,
			store_entity_type=kwargs.pop("store_entity_type", "category"),
			**kwargs,
		)["name"]

	def mappings(self, record=None, store=None):
		return frappe.get_all(
			MAPPING,
			filters={
				"external_instance": store or self.store.name,
				"internal_doctype": "PIM Category",
				"internal_name": (record or self.category).name,
			},
			fields=["external_entity_type", "external_id", "locale"],
		)


class TestKeepingTheStoresReference(StoreIdCase):
	def test_the_pim_keeps_references_for_its_own_record_types(self):
		self.assertIn("PIM Category", mappable_doctypes())
		self.assertIn("PIM Product Model", mappable_doctypes())
		self.assertIn("PIM Listing", mappable_doctypes())

	def test_the_reference_is_kept_when_the_store_confirms(self):
		StandInSender.answers = [SendResult(OUTCOME_SENT, external_reference="417")]
		name = self.list_for()
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(
			self.mappings(), [{"external_entity_type": "category", "external_id": "417", "locale": None}]
		)
		self.assertEqual(self.value(name, "reference_recorded"), 1)
		self.assertFalse(self.value(name, "id_problem"))
		# The PIM's own log says an identity was recorded, as for any other way of recording one.
		self.assertTrue(
			frappe.db.exists(
				"PIM Sync Log",
				{
					"event_type": "Identity Recorded",
					"external_instance": self.store.name,
					"external_id": "417",
				},
			)
		)

	def test_the_first_change_goes_without_a_reference_and_the_next_carries_it(self):
		StandInSender.answers = [SendResult(OUTCOME_SENT, external_reference="417"), SendResult(OUTCOME_SENT)]
		process_change(self.list_for(payload={"name": "Hand Tools"}), commit=False)
		process_change(self.list_for(payload={"name": "Hand tools"}), commit=False)
		self.assertIsNone(StandInSender.received[0]["store"]["known_reference"])
		self.assertEqual(StandInSender.received[1]["store"]["known_reference"], "417")
		self.assertEqual(len(self.mappings()), 1)

	def test_a_reference_entered_in_the_pim_by_hand_is_handed_to_the_sender(self):
		make_mapping(self.store.name, "PIM Category", self.category.name, "55", entity_type="category")
		process_change(self.list_for(), commit=False)
		self.assertEqual(StandInSender.received[0]["store"]["known_reference"], "55")

	def test_the_same_reference_again_changes_nothing(self):
		StandInSender.answers = [SendResult(OUTCOME_SENT, external_reference="417")] * 2
		process_change(self.list_for(payload={"name": "a"}), commit=False)
		second = self.list_for(payload={"name": "b"})
		process_change(second, commit=False)
		self.assertEqual(len(self.mappings()), 1)
		self.assertEqual(self.value(second, "reference_recorded"), 1)
		self.assertFalse(self.value(second, "id_problem"))

	def test_a_reference_that_does_not_agree_is_not_written_over(self):
		make_mapping(self.store.name, "PIM Category", self.category.name, "55", entity_type="category")
		StandInSender.answers = [SendResult(OUTCOME_SENT, external_reference="417")]
		name = self.list_for()
		self.assertEqual(process_change(name, commit=False), "sent")
		# It reached the store, so it stays Sent. The PIM's line is as it was.
		self.assertEqual(self.value(name, "status"), SENT)
		self.assertEqual([row.external_id for row in self.mappings()], ["55"])
		self.assertEqual(self.value(name, "reference_recorded"), 0)
		problem = self.value(name, "id_problem")
		self.assertIn("417", problem)
		self.assertIn("55", problem)

	def test_a_reference_another_record_has_is_not_kept_twice(self):
		make_mapping(self.store.name, "PIM Category", self.other_category.name, "417", entity_type="category")
		StandInSender.answers = [SendResult(OUTCOME_SENT, external_reference="417")]
		name = self.list_for()
		process_change(name, commit=False)
		self.assertEqual(self.mappings(), [])
		problem = self.value(name, "id_problem")
		self.assertIn("417", problem)
		# The other record is named as people know it, with its code after it.
		self.assertIn("Power Tools", problem)
		self.assertIn(self.other_category.name, problem)

	def test_the_same_reference_at_another_store_is_another_record_there(self):
		other_store = make_instance("sendlist_second", "Second Store", self.system.name, outbound_mode="Live")
		StandInSender.answers = [SendResult(OUTCOME_SENT, external_reference="417")] * 2
		process_change(self.list_for(), commit=False)
		second = self.list_for(record=self.other_category, store=other_store.name)
		process_change(second, commit=False)
		self.assertFalse(self.value(second, "id_problem"))
		self.assertEqual(
			[row.external_id for row in self.mappings(self.other_category, other_store.name)], ["417"]
		)

	def test_a_store_that_keeps_a_record_for_each_language(self):
		ensure_language("fr", "French")
		make_mapping(self.store.name, "PIM Category", self.category.name, "55", entity_type="category")
		StandInSender.answers = [SendResult(OUTCOME_SENT, external_reference="901"), SendResult(OUTCOME_SENT)]
		first = self.list_for(payload={"name": "Outils"}, locale="fr")
		process_change(first, commit=False)
		# No French one yet: the sender is told the one kept without a language.
		self.assertEqual(StandInSender.received[0]["store"]["known_reference"], "55")
		self.assertFalse(self.value(first, "id_problem"))
		self.assertEqual(
			sorted((row.locale or "", row.external_id) for row in self.mappings()),
			[("", "55"), ("fr", "901")],
		)
		process_change(self.list_for(payload={"name": "Outils à main"}, locale="fr"), commit=False)
		self.assertEqual(StandInSender.received[1]["store"]["known_reference"], "901")

	def test_nothing_is_kept_when_the_change_did_not_arrive(self):
		for answer, status in (
			(SendResult(OUTCOME_FAILED, external_reference="417"), WILL_RETRY),
			(SendResult(OUTCOME_REFUSED, external_reference="417"), NEEDS_ATTENTION),
			(SendResult(OUTCOME_NOT_CONFIRMED, external_reference="417"), NOT_CONFIRMED),
		):
			with self.subTest(status=status):
				StandInSender.answers = [answer]
				name = self.list_for(payload={"try": status})
				process_change(name, commit=False)
				self.assertEqual(self.value(name, "status"), status)
				self.assertEqual(self.mappings(), [])
				self.assertEqual(self.value(name, "reference_recorded"), 0)
				frappe.db.set_value(CHANGE, name, "status", "Cancelled")

	def test_a_store_that_names_no_reference_leaves_nothing_to_keep(self):
		name = self.list_for()
		process_change(name, commit=False)
		self.assertEqual(self.value(name, "status"), SENT)
		self.assertEqual(self.mappings(), [])
		self.assertFalse(self.value(name, "id_problem"))

	def test_a_change_that_is_not_about_a_pim_record_keeps_nothing(self):
		StandInSender.answers = [SendResult(OUTCOME_SENT, external_reference="417")]
		name = self.list_change()
		process_change(name, commit=False)
		self.assertEqual(self.value(name, "external_reference"), "417")
		self.assertEqual(self.value(name, "reference_recorded"), 0)
		self.assertIsNone(known_reference(frappe.get_doc(CHANGE, name)))
		self.assertEqual(frappe.db.count(MAPPING, {"external_instance": self.store.name}), 0)

	def test_a_reference_that_cannot_be_written_leaves_the_change_sent_and_says_so(self):
		StandInSender.answers = [SendResult(OUTCOME_SENT, external_reference="417")]
		name = self.list_for()
		# frappe.log_error writes on a connection of its own, so a row it writes outlives the
		# test's rollback. Stand in for it and check it was asked to write one.
		with (
			patch(
				"cetech_commerce_bridge.sending.store_ids.record_external_identity",
				side_effect=frappe.PermissionError("not for this login"),
			),
			patch("cetech_commerce_bridge.sending.store_ids.frappe.log_error") as logged,
		):
			self.assertEqual(process_change(name, commit=False), "sent")
		logged.assert_called_once()
		self.assertEqual(self.value(name, "status"), SENT)
		self.assertEqual(self.mappings(), [])
		self.assertEqual(self.value(name, "reference_recorded"), 0)
		problem = self.value(name, "id_problem")
		self.assertIn("417", problem)
		self.assertIn("by hand", problem)
		# What went wrong is for the Error Log, not for the screen.
		self.assertNotIn("not for this login", problem)

	def test_what_is_refused_at_the_door(self):
		common = {
			"external_instance": self.store.name,
			"operation": "catalogue.category.save",
			"business_key": "category:x",
			"payload": {},
		}
		for bad, error in (
			({"store_entity_type": "category"}, validation_errors()),
			(
				{"store_entity_type": "category", "subject_doctype": "User", "subject_name": "Administrator"},
				validation_errors(),
			),
			(
				{
					"store_entity_type": "Product Category",
					"subject_doctype": "PIM Category",
					"subject_name": "x",
				},
				validation_errors(),
			),
			(
				{"store_entity_type": "category", "subject_doctype": "PIM Category", "subject_name": "nope"},
				frappe.DoesNotExistError,
			),
		):
			with self.subTest(bad=bad), self.assertRaises(error):
				enqueue_change(**common, **bad)


class TestAPersonAndTheReference(StoreIdCase):
	def setUp(self):
		super().setUp()
		self.manager = make_user("storeids.manager@example.com", "PIM Manager")
		self.editor = make_user("storeids.editor@example.com", "PIM Editor")

	def as_user(self, user):
		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_it_arrived_with_the_stores_reference_keeps_it(self):
		StandInSender.answers = [SendResult(OUTCOME_NOT_CONFIRMED)]
		name = self.list_for()
		process_change(name, commit=False)
		self.as_user(self.manager)
		confirm_arrival(name, 1, note="Seen at the store.", external_reference="417")
		frappe.set_user("Administrator")
		self.assertEqual([row.external_id for row in self.mappings()], ["417"])
		self.assertEqual(self.value(name, "reference_recorded"), 1)

	def test_it_arrived_without_a_reference_keeps_nothing(self):
		StandInSender.answers = [SendResult(OUTCOME_NOT_CONFIRMED)]
		name = self.list_for()
		process_change(name, commit=False)
		self.as_user(self.manager)
		confirm_arrival(name, 1, note="Seen at the store.")
		frappe.set_user("Administrator")
		self.assertEqual(self.mappings(), [])
		self.assertFalse(self.value(name, "id_problem"))

	def _a_change_with_a_problem(self):
		mapping = make_mapping(
			self.store.name, "PIM Category", self.category.name, "55", entity_type="category"
		)
		StandInSender.answers = [SendResult(OUTCOME_SENT, external_reference="417")]
		name = self.list_for()
		process_change(name, commit=False)
		self.assertTrue(self.value(name, "id_problem"))
		return name, mapping

	def test_a_manager_corrects_the_pim_and_settles_the_problem(self):
		name, mapping = self._a_change_with_a_problem()
		self.as_user(self.manager)
		mapping.reload()
		mapping.external_id = "417"
		mapping.save()
		self.assertEqual(settle_reference(name, note="The store's number is right."), "agrees")
		frappe.set_user("Administrator")
		self.assertFalse(self.value(name, "id_problem"))
		self.assertEqual(self.value(name, "reference_recorded"), 1)
		self.assertEqual(self.value(name, "decided_by"), self.manager.name)
		self.assertEqual(self.value(name, "decision_note"), "The store's number is right.")

	def test_a_manager_may_leave_the_pim_as_it_is(self):
		name, _mapping = self._a_change_with_a_problem()
		self.as_user(self.manager)
		self.assertEqual(settle_reference(name, note="55 is right; the store was corrected."), "left")
		frappe.set_user("Administrator")
		self.assertFalse(self.value(name, "id_problem"))
		self.assertEqual(self.value(name, "reference_recorded"), 0)
		self.assertEqual([row.external_id for row in self.mappings()], ["55"])

	def test_settling_is_for_a_manager_and_only_where_there_is_a_problem(self):
		name, _mapping = self._a_change_with_a_problem()
		self.as_user(self.editor)
		with self.assertRaises(frappe.PermissionError):
			settle_reference(name)
		frappe.set_user(self.manager.name)
		settle_reference(name, note="Looked into.")
		with self.assertRaises(validation_errors()):
			settle_reference(name, note="Again.")
