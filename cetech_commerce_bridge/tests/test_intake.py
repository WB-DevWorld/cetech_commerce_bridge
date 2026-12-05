# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""From the holding list towards the PIM: the map, suggestions, and approved batches.

No store is reached: the store products are brought in from a stand-in, as in the import tests.
"""

import frappe
from cetech_pim.publication.identity import record_external_identity
from cetech_pim.tests.factories import (
	make_attribute,
	make_category,
	make_family,
	make_group,
	make_model,
	make_user,
)

from cetech_commerce_bridge.tests.test_catalogue_import import ImportCase, StandInStore, product
from cetech_commerce_bridge.woocommerce.catalogue_import import MATCHED, PRODUCT
from cetech_commerce_bridge.woocommerce.intake import (
	BATCH,
	LINE,
	MAPPING,
	MODEL,
	NEW,
	POSSIBLY,
	SAME,
	build_map,
	confirm_map_lines,
	confirm_matches,
	leave_for_later,
	suggest,
	undo_batch,
)


def brand(name):
	if not frappe.db.exists("Brand", name):
		frappe.get_doc({"doctype": "Brand", "brand": name}).insert(ignore_permissions=True)
	return name


class IntakeCase(ImportCase):
	def setUp(self):
		super().setUp()
		group = make_group("intake_group", "Intake")
		size = make_attribute("intake_size", "Drill Size", group.name, "Text")
		self.family = make_family("intake_drills", "Rotary Hammers", [{"attribute": size.name}]).name
		self.hammer = make_model(
			"intake_hammer",
			"ZORVEX Cordless Rotary Hammer",
			self.family,
			brand=brand("ZORVEX"),
			no_manufacturer_model=1,
		).name
		self.tape = make_model(
			"intake_tape", "QUILLEX Insulation Tape 18 mm", self.family, no_manufacturer_model=1
		).name

	def shop(self, *products, variations=None):
		self.run_with(StandInStore(list(products), variations or {}))

	def value(self, number, field):
		return frappe.db.get_value(PRODUCT, f"{self.store}-{number}", field)


class TestTheMap(IntakeCase):
	def test_the_map_is_filled_from_the_products_and_suggests_same_names(self):
		self.shop(
			product(
				1,
				"A",
				categories=[{"id": 31, "name": "Rotary Hammers"}],
				brands=[{"id": 7, "name": "ZORVEX"}],
				attributes=[
					{"id": 4, "name": "Drill Size ", "slug": "pa_drill-size-3", "options": ["10 mm"]}
				],
			),
			product(2, "B", categories=[{"id": 32, "name": "Garden &amp; Outdoor"}], brands=[]),
		)
		counts = build_map(self.store)
		self.assertEqual(counts["new"], 4)
		family = frappe.get_doc(LINE, f"{self.store}-c-31")
		self.assertEqual(
			(family.state, family.pim_family, family.product_count), ("Suggested", self.family, 1)
		)
		self.assertIn("Same name", family.suggestion_note)
		self.assertEqual(
			frappe.db.get_value(LINE, f"{self.store}-b-7", ["state", "brand"]), ("Suggested", "ZORVEX")
		)
		attribute = frappe.get_doc(LINE, f"{self.store}-a-pa_drill-size-3")
		self.assertEqual(attribute.pim_attribute, "intake_size")
		self.assertIn("10 mm", attribute.sample_values)
		garden = frappe.get_doc(LINE, f"{self.store}-c-32")
		self.assertEqual((garden.state, garden.shop_name), ("To Map", "Garden & Outdoor"))

	def test_a_line_a_person_decided_is_never_changed_by_the_store_app(self):
		self.shop(product(1, "A", categories=[{"id": 31, "name": "Rotary Hammers"}]))
		build_map(self.store)
		line = frappe.get_doc(LINE, f"{self.store}-c-31")
		line.state = "Leave Out"
		line.save()
		self.assertEqual((line.state, line.pim_family, line.decided_by), ("Leave Out", None, "Administrator"))
		build_map(self.store)
		self.assertEqual(frappe.db.get_value(LINE, line.name, "state"), "Leave Out")

	def test_choosing_a_pim_record_maps_the_line(self):
		self.shop(product(1, "A", categories=[{"id": 33, "name": "Power Tools"}]))
		build_map(self.store)
		line = frappe.get_doc(LINE, f"{self.store}-c-33")
		line.pim_family = self.family
		line.save()
		self.assertEqual(line.state, "Mapped")
		line.shop_name = "Something else"
		with self.assertRaises(frappe.ValidationError):
			line.save()

	def test_suggestions_are_confirmed_together(self):
		self.shop(
			product(
				1,
				"A",
				categories=[{"id": 31, "name": "Rotary Hammers"}],
				brands=[{"id": 7, "name": "ZORVEX"}],
			)
		)
		build_map(self.store)
		done = confirm_map_lines([f"{self.store}-c-31", f"{self.store}-b-7"])
		self.assertEqual(done, 2)
		self.assertEqual(frappe.db.get_value(LINE, f"{self.store}-b-7", "state"), "Mapped")


class TestCategoryNumbers(IntakeCase):
	"""A confirmed category line keeps the store's category number in the PIM, for sending."""

	def number_of(self, category):
		return frappe.db.get_value(
			"PIM External Entity Mapping",
			{"external_instance": self.store, "internal_doctype": "PIM Category", "internal_name": category},
			"external_id",
		)

	def line_for(self, number, name):
		self.shop(product(number, str(number), categories=[{"id": number, "name": name}]))
		build_map(self.store)
		return frappe.get_doc(LINE, f"{self.store}-c-{number}")

	def test_mapping_a_store_category_to_a_pim_category_keeps_its_number(self):
		category = make_category("intake_hammers_cat", "Hammers").name
		line = self.line_for(41, "Hammers at the store")
		self.assertIsNone(self.number_of(category))
		line.pim_category = category
		line.save()
		self.assertEqual(self.number_of(category), "41")

	def test_a_second_store_category_for_the_same_pim_category_is_not_kept(self):
		category = make_category("intake_drills_cat", "Drills").name
		first = self.line_for(42, "Drills")
		first.pim_category = category
		first.save()
		self.shop(product(43, "43", categories=[{"id": 43, "name": "More drills"}]))
		build_map(self.store)
		second = frappe.get_doc(LINE, f"{self.store}-c-43")
		second.pim_category = category
		frappe.local.message_log = []
		second.save()
		self.assertEqual(second.state, "Mapped")
		self.assertEqual(self.number_of(category), "42")
		# The message on the save names no store category by its number alone; the line's Where
		# Products Are Sent names it (the wording check of 0.13.3, F9).
		self.assertIn(
			"PIM category Drills already has another store category's number, so this store category's "
			"number, 43, was not kept for it. Products in PIM category Drills are sent to that other "
			"store category, named under Where Products Are Sent on this line. To send them to this one "
			"instead, press Send products here.",
			str(frappe.local.message_log),
		)
		# Other names: the first stays, and the second says so, for a person to choose.
		self.assertEqual(frappe.db.get_value(LINE, first.name, "sent_here"), 1)
		said = frappe.db.get_value(LINE, second.name, ["sent_here", "sending_note"], as_dict=True)
		self.assertEqual(said.sent_here, 0)
		self.assertIn(
			"are sent to store category 42 (Drills, 1 product), not to this one.", said.sending_note
		)
		# "It was the first mapped to it": two "it"s for two things (the wording check, F6).
		self.assertIn("That one was the first mapped to Drills.", said.sending_note)

	def test_a_number_another_pim_category_holds_is_not_kept_twice(self):
		one = make_category("intake_one_cat", "One").name
		two = make_category("intake_two_cat", "Two").name
		line = self.line_for(44, "One or two")
		line.pim_category = one
		line.save()
		line.pim_category = two
		line.save()
		self.assertEqual((self.number_of(one), self.number_of(two)), ("44", None))
		self.assertEqual(frappe.db.get_value(LINE, line.name, "pim_category"), two)
		self.assertEqual(frappe.db.get_value(LINE, line.name, "sent_here"), 0)
		# Send products here would be refused on this line, so the note does not send them to it.
		self.assertEqual(
			self.sending(line.name).sending_note,
			"No store category is kept for PIM category Two yet, so its products cannot be sent to the "
			"store. This store category's number, 44, is kept for PIM category One: map another store "
			"category to Two.",
		)

	def sending(self, name):
		return frappe.db.get_value(
			LINE, name, ["sent_here", "sending_note", "sending_chosen_by"], as_dict=True
		)

	def two_of_a_name(self):
		"""The staging shop's two "Building Materials": 552 with few products, 715 with most."""
		self.shop(
			product(1, "1", categories=[{"id": 552, "name": "Building Materials"}]),
			*(product(n, str(n), categories=[{"id": 715, "name": "Building Materials"}]) for n in (2, 3, 4)),
		)
		build_map(self.store)
		category = make_category("intake_building_cat", "Building Materials").name
		return (
			category,
			frappe.get_doc(LINE, f"{self.store}-c-552"),
			frappe.get_doc(LINE, f"{self.store}-c-715"),
		)

	def map_to(self, line, category):
		line.reload()
		line.pim_category = category
		line.save()

	def test_of_two_store_categories_of_one_name_the_one_with_most_products_is_kept(self):
		# Rehearsal of 5 Dec 2026: the "Building Materials" with 4 products had been kept, not the one with 72.
		category, small, large = self.two_of_a_name()
		self.assertEqual((small.product_count, large.product_count), (1, 3))
		self.map_to(small, category)
		self.assertEqual(self.number_of(category), "552")
		self.assertEqual(self.sending(small.name).sent_here, 1)
		# The saved document is what the form shows next (review of 0.13.3, finding 3).
		self.assertEqual(small.sent_here, 1)
		self.map_to(large, category)
		self.assertEqual(self.number_of(category), "715")
		kept, other = self.sending(large.name), self.sending(small.name)
		self.assertEqual(
			(large.sent_here, large.sending_note, large.sending_chosen_by),
			(1, kept.sending_note, None),
		)
		self.assertEqual((kept.sent_here, other.sent_here), (1, 0))
		# Said on both, never chosen silently: the other is listed for a person to choose.
		self.assertEqual(
			other.sending_note,
			"Products in PIM category Building Materials are sent to store category 715 (Building Materials,"
			" 3 products), not to this one. Of the store's categories of this name, that one has the most"
			" products. To send them here instead, press Send products here.",
		)
		self.assertIn("this one has the most products", kept.sending_note)
		self.assertIn("store category 552 (Building Materials, 1 product)", kept.sending_note)
		self.assertEqual(
			frappe.get_all(LINE, filters={"pim_category": category, "sent_here": 0}, pluck="name"),
			[small.name],
		)

	def test_when_the_move_to_the_larger_is_refused_no_note_says_the_smaller_has_the_most(self):
		# As when the server's list of waiting work is full: Frappe refuses the removal of the kept
		# number, and the smaller store category stays kept. Its notes say why truly.
		from unittest.mock import patch

		category, small, large = self.two_of_a_name()
		self.map_to(small, category)
		with patch.object(frappe, "delete_doc", side_effect=frappe.QueueOverloaded):
			self.map_to(large, category)
		self.assertEqual(self.number_of(category), "552")
		self.assertEqual((small.sent_here, large.sent_here), (1, 0))
		self.assertIn(
			"This one was the first mapped to Building Materials.", self.sending(small.name).sending_note
		)
		self.assertIn("That one was the first mapped to Building Materials.", large.sending_note)
		self.assertNotIn("most products", self.sending(small.name).sending_note + large.sending_note)

	def test_a_store_category_of_another_name_is_told_why_the_larger_gets_the_products(self):
		self.shop(
			product(1, "1", categories=[{"id": 552, "name": "Building Materials"}]),
			*(product(n, str(n), categories=[{"id": 715, "name": "Building Materials"}]) for n in (2, 3, 4)),
			product(5, "5", categories=[{"id": 990, "name": "Construction"}]),
		)
		build_map(self.store)
		category = make_category("intake_building_cat", "Building Materials").name
		for number in (552, 990, 715):
			self.map_to(frappe.get_doc(LINE, f"{self.store}-c-{number}"), category)
		self.assertEqual(self.number_of(category), "715")
		self.assertIn(
			"are sent to store category 715 (Building Materials, 3 products), not to this one. Of the "
			"store's categories named Building Materials, that one has the most products.",
			self.sending(f"{self.store}-c-990").sending_note,
		)

	def test_the_one_with_most_products_mapped_first_stays(self):
		category, small, large = self.two_of_a_name()
		self.map_to(large, category)
		self.map_to(small, category)
		self.assertEqual(self.number_of(category), "715")
		self.assertEqual((self.sending(large.name).sent_here, self.sending(small.name).sent_here), (1, 0))

	def test_a_person_may_choose_the_other_and_the_choice_stays(self):
		from cetech_commerce_bridge.commerce_bridge.doctype.bridge_map_line.bridge_map_line import (
			send_products_here,
		)

		category, small, large = self.two_of_a_name()
		self.map_to(small, category)
		self.map_to(large, category)
		self.assertIn("from now on", send_products_here(small.name))
		self.assertEqual(self.number_of(category), "552")
		chosen = self.sending(small.name)
		self.assertEqual((chosen.sent_here, chosen.sending_chosen_by), (1, "Administrator"))
		self.assertIn("chose that one", self.sending(large.name).sending_note)
		# Neither the rule nor the upgrade takes the person's choice back (review of 0.13.3,
		# finding 2): saving the larger one again, saving the chosen one, the upgrade's patch.
		from cetech_commerce_bridge.patches.v0_13 import category_sending_settled

		self.map_to(large, category)
		self.assertEqual(self.number_of(category), "552")
		self.assertEqual((large.sent_here, large.sending_chosen_by), (0, None))
		self.map_to(small, category)
		self.assertEqual((small.sent_here, small.sending_chosen_by), (1, "Administrator"))
		category_sending_settled.execute()
		self.assertEqual(self.number_of(category), "552")
		self.assertEqual(self.sending(small.name), chosen)
		self.assertIn("chose that one", self.sending(large.name).sending_note)
		# The sending fields are the store app's: a hand-made change to them is not kept.
		large.reload()
		large.sent_here = 1
		large.save()
		self.assertEqual(self.sending(large.name).sent_here, 0)

	def test_send_products_here_is_for_a_manager_and_a_mapped_line(self):
		from cetech_commerce_bridge.commerce_bridge.doctype.bridge_map_line.bridge_map_line import (
			send_products_here,
		)

		_category, small, _large = self.two_of_a_name()
		with self.assertRaises(frappe.ValidationError):
			send_products_here(small.name)
		editor = make_user("intake_map_editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				send_products_here(small.name)
		finally:
			frappe.set_user("Administrator")

	def test_the_upgrade_moves_a_number_kept_for_the_smaller_one_and_says_so(self):
		from cetech_commerce_bridge.patches.v0_13 import category_sending_settled

		category, small, large = self.two_of_a_name()
		self.map_to(small, category)
		self.map_to(large, category)
		# As 0.13.2 left it: the first mapped kept, and nothing written on the lines.
		frappe.db.delete(
			"PIM External Entity Mapping",
			{"external_instance": self.store, "internal_doctype": "PIM Category", "internal_name": category},
		)
		record_external_identity(self.store, "PIM Category", category, "552", "category")
		frappe.db.sql(f"update `tab{LINE}` set sent_here = 0, sending_note = null, sending_chosen_by = null")
		category_sending_settled.execute()
		self.assertEqual(self.number_of(category), "715")
		self.assertEqual((self.sending(large.name).sent_here, self.sending(small.name).sent_here), (1, 0))
		self.assertIn("Send products here", self.sending(small.name).sending_note)
		# Run a second time, it changes nothing (review of 0.13.3, finding 8).
		from cetech_commerce_bridge.tests.test_patches_v0_13 import what_the_patches_touch

		once = what_the_patches_touch()
		category_sending_settled.execute()
		self.assertEqual(what_the_patches_touch(), once)


class TestSuggestions(IntakeCase):
	def test_the_same_product_with_a_selling_line_after_a_dash(self):
		self.shop(
			product(
				1,
				"1",
				name="Zorvex Cordless Rotary Hammer – Drills through concrete",  # noqa: RUF001 (the en dash the store uses)
				brands=[{"id": 7, "name": "ZORVEX"}],
			)
		)
		build_map(self.store)
		suggest(self.store, commit=False)
		self.assertEqual((self.value(1, "suggestion"), self.value(1, "suggested_model")), (SAME, self.hammer))
		self.assertIn("Same brand", self.value(1, "suggestion_reason"))

	def test_a_word_of_the_pim_name_missing_makes_it_only_possibly_the_same(self):
		self.shop(product(1, "1", name="1500W ZORVEX Rotary Hammer"))
		suggest(self.store, commit=False)
		self.assertEqual(
			(self.value(1, "suggestion"), self.value(1, "suggested_model")), (POSSIBLY, self.hammer)
		)
		self.assertIn("cordless", self.value(1, "suggestion_reason"))

	def test_numbers_written_together_are_read_apart(self):
		self.shop(product(1, "1", name="QUILLEX Insulation Tape 18mm (10 rolls)"))
		suggest(self.store, commit=False)
		self.assertEqual((self.value(1, "suggestion"), self.value(1, "suggested_model")), (SAME, self.tape))

	def test_two_pim_products_with_the_same_name_make_it_only_possibly_the_same(self):
		# In a family of its own: from cetech_pim 0.18.1 one family holds one product of a name.
		other = make_family("intake_hammers_other", "Rotary Hammers, Other", []).name
		make_model("intake_hammer_2", "ZORVEX Cordless Rotary Hammer", other, no_manufacturer_model=1)
		self.shop(product(1, "1", name="ZORVEX Cordless Rotary Hammer"))
		suggest(self.store, commit=False)
		self.assertEqual(self.value(1, "suggestion"), POSSIBLY)

	def test_the_pims_example_products_are_never_suggested(self):
		frappe.get_doc(
			{
				"doctype": "PIM Example Record",
				"reference_doctype": MODEL,
				"reference_name": self.hammer,
				"sequence": 1,
			}
		).insert(ignore_permissions=True)
		self.shop(product(1, "1", name="ZORVEX Cordless Rotary Hammer"))
		suggest(self.store, commit=False)
		self.assertNotEqual(self.value(1, "suggested_model"), self.hammer)
		self.assertNotEqual(self.value(1, "suggestion"), SAME)

	def test_something_unlike_anything_in_the_pim_is_new(self):
		self.shop(product(1, "1", name="Garden Wheelbarrow"))
		suggest(self.store, commit=False)
		self.assertEqual((self.value(1, "suggestion"), self.value(1, "suggested_model")), (NEW, None))

	def test_variations_follow_their_main_product(self):
		self.shop(
			product(2, "P", "variable", name="ZORVEX Cordless Rotary Hammer"),
			variations={
				2: [{"id": 21, "sku": "P-1", "regular_price": "5", "status": "publish", "attributes": []}]
			},
		)
		suggest(self.store, commit=False)
		self.assertEqual(
			(self.value(21, "suggestion"), self.value(21, "suggested_model")), (SAME, self.hammer)
		)


class TestDeletingAPimProduct(IntakeCase):
	def test_a_suggestion_never_stops_a_pim_product_being_deleted(self):
		self.shop(product(1, "1", name="ZORVEX Cordless Rotary Hammer"))
		suggest(self.store, commit=False)
		self.assertEqual(self.value(1, "suggested_model"), self.hammer)
		frappe.delete_doc(MODEL, self.hammer, ignore_permissions=True)
		self.assertFalse(frappe.db.exists(MODEL, self.hammer))
		self.assertIsNone(self.value(1, "suggested_model"))
		self.assertIn("was deleted", self.value(1, "suggestion_reason"))

	def test_a_match_a_person_confirmed_still_protects_its_pim_product(self):
		self.shop(product(1, "1", name="ZORVEX Cordless Rotary Hammer"))
		suggest(self.store, commit=False)
		confirm_matches([f"{self.store}-1"])
		with self.assertRaises(frappe.LinkExistsError):
			frappe.delete_doc(MODEL, self.hammer, ignore_permissions=True)


class TestIntakeBatches(IntakeCase):
	def suggested(self):
		self.shop(
			product(1, "1", name="ZORVEX Cordless Rotary Hammer", brands=[{"id": 7, "name": "ZORVEX"}]),
			product(2, "2", name="Garden Wheelbarrow"),
			product(3, "3", "variable", name="QUILLEX Insulation Tape 18 mm"),
			variations={
				3: [{"id": 31, "sku": "T-1", "regular_price": "5", "status": "publish", "attributes": []}]
			},
		)
		suggest(self.store, commit=False)

	def test_confirming_matches_keeps_the_stores_number_in_the_pim(self):
		self.suggested()
		batch = confirm_matches([f"{self.store}-1", f"{self.store}-3"])
		self.assertEqual(self.value(1, "match_status"), MATCHED)
		self.assertEqual(self.value(1, "matched_record"), self.hammer)
		self.assertEqual(self.value(1, "intake_state"), "Matched by a Person")
		self.assertEqual(self.value(31, "intake_state"), "Matched by a Person")
		mapping = frappe.db.get_value(
			MAPPING,
			{"external_instance": self.store, "external_id": "1", "external_entity_type": "product"},
			["internal_doctype", "internal_name"],
		)
		self.assertEqual(mapping, (MODEL, self.hammer))
		doc = frappe.get_doc(BATCH, batch)
		self.assertEqual((doc.action, doc.item_count, len(doc.items)), ("Confirm Matches", 2, 2))

	def test_a_person_may_choose_another_pim_product(self):
		self.suggested()
		confirm_matches([f"{self.store}-2"], pim_product=self.tape)
		self.assertEqual(self.value(2, "matched_record"), self.tape)

	def test_nothing_without_a_suggestion_is_confirmed(self):
		self.suggested()
		with self.assertRaises(frappe.ValidationError):
			confirm_matches([f"{self.store}-1", f"{self.store}-2"])
		self.assertNotEqual(self.value(1, "match_status"), MATCHED)

	def test_what_a_batch_refuses(self):
		self.suggested()
		with self.assertRaises(frappe.ValidationError):
			confirm_matches([f"{self.store}-31"])  # a variation
		with self.assertRaises(frappe.ValidationError):
			confirm_matches([f"{self.store}-{n}" for n in range(201)])
		leave_for_later([f"{self.store}-2"])
		with self.assertRaises(frappe.ValidationError):
			leave_for_later([f"{self.store}-2"])  # already decided

	def test_two_store_products_for_one_pim_product_are_not_both_same(self):
		self.shop(
			product(1, "1", name="ZORVEX Cordless Rotary Hammer"),
			product(2, "2", name="ZORVEX Cordless Rotary Hammer - Red"),
		)
		suggest(self.store, commit=False)
		self.assertEqual((self.value(1, "suggestion"), self.value(2, "suggestion")), (POSSIBLY, POSSIBLY))
		self.assertIn("can be only one", self.value(1, "suggestion_reason"))

	def test_a_batch_says_plainly_when_one_pim_product_is_chosen_twice(self):
		self.shop(
			product(1, "1", name="ZORVEX Cordless Rotary Hammer"),
			product(2, "2", name="ZORVEX Cordless Rotary Hammer - Red"),
		)
		suggest(self.store, commit=False)
		with self.assertRaises(frappe.ValidationError) as caught:
			confirm_matches([f"{self.store}-1", f"{self.store}-2"])
		self.assertIn("keep one ticked", str(caught.exception))
		self.assertFalse(frappe.db.exists(MAPPING, {"external_instance": self.store}))
		confirm_matches([f"{self.store}-1"])
		with self.assertRaises(frappe.ValidationError) as caught:
			confirm_matches([f"{self.store}-2"])
		self.assertIn("already belongs to store product 1", str(caught.exception))

	def test_undo_puts_everything_back_and_removes_the_stores_number(self):
		self.suggested()
		batch = confirm_matches([f"{self.store}-1"])
		self.assertEqual(undo_batch(batch), "Undone")
		self.assertEqual(self.value(1, "intake_state"), "Waiting")
		self.assertNotEqual(self.value(1, "match_status"), MATCHED)
		self.assertFalse(frappe.db.exists(MAPPING, {"external_instance": self.store, "external_id": "1"}))
		self.assertEqual(frappe.db.get_value(BATCH, batch, "status"), "Undone")
		with self.assertRaises(frappe.ValidationError):
			undo_batch(batch)

	def test_a_batch_cannot_be_undone_under_a_later_one(self):
		self.suggested()
		first = leave_for_later([f"{self.store}-1"])
		undo_batch(first)
		second = confirm_matches([f"{self.store}-1"])
		with self.assertRaises(frappe.ValidationError):
			undo_batch(first)
		self.assertEqual(frappe.db.get_value(BATCH, second, "status"), "Done")

	def test_an_editor_may_not_approve(self):
		self.suggested()
		editor = make_user("intake.editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			confirm_matches([f"{self.store}-1"])

	def test_nothing_is_created_in_the_pim_or_erpnext(self):
		self.suggested()
		before = {doctype: frappe.db.count(doctype) for doctype in (MODEL, "PIM SKU", "Item")}
		confirm_matches([f"{self.store}-1"])
		leave_for_later([f"{self.store}-2"])
		self.assertEqual(before, {doctype: frappe.db.count(doctype) for doctype in before})
