# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Taking store products into the PIM as new products, in batches that can be undone.

Needs cetech_pim with the PIM making ERPNext Items (its D14, 0.16). No store is reached.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import (
	default_uom,
	ensure_uom,
	leaf_item_group,
	make_attribute,
	make_family,
	make_group,
	make_option,
	make_user,
)

from cetech_commerce_bridge.tests.test_catalogue_import import ImportCase, StandInStore, product
from cetech_commerce_bridge.woocommerce.catalogue_import import MATCHED, PRODUCT
from cetech_commerce_bridge.woocommerce.intake import BATCH, LINE, MAPPING, MODEL, build_map, undo_batch
from cetech_commerce_bridge.woocommerce.take_in import TAKEN_IN, CannotTakeIn, read_value, take_in_as_new


class TakeInCase(ImportCase):
	def setUp(self):
		super().setUp()
		if not frappe.get_meta("PIM Settings").has_field("make_erp_items"):
			self.skipTest("this cetech_pim does not make ERPNext Items yet (its 0.16)")
		group = make_group("takein_group", "Take In")
		ensure_uom("Millimeter")
		self.size = make_attribute(
			"takein_size", "Bit Size", group.name, "Measurement", allowed_units=[{"uom": "Millimeter"}]
		).name
		self.colour = make_attribute("takein_colour", "Coat Colour", group.name, "Select").name
		make_option(self.colour, "cream", "Cream")
		self.plain = make_family("takein_plain", "Plain Things", []).name
		self.bits = make_family(
			"takein_bits", "Drill Bits", [{"attribute": self.size, "variant_dimension": 1}]
		).name
		self.paint = make_family(
			"takein_paint", "Coat Paint", [{"attribute": self.colour, "variant_dimension": 1}]
		).name
		self.switch(1)

	def switch(self, on):
		settings = frappe.get_single("PIM Settings")
		settings.make_erp_items = on
		settings.new_item_group = leaf_item_group()
		settings.new_item_stock_uom = default_uom()
		settings.save(ignore_permissions=True)

	def mapped(self, kind, key, **target):
		line = frappe.get_doc(LINE, f"{self.store}-{kind[0].lower()}-{key}")
		line.update(target)
		line.save()

	def value(self, number, field):
		return frappe.db.get_value(PRODUCT, f"{self.store}-{number}", field)

	def bits_product(self, sizes=("50mm", "60mm"), others=()):
		self.run_with(
			StandInStore(
				[
					product(
						2,
						"",
						"variable",
						name="Masonry Drill Bit – for concrete",  # noqa: RUF001 (the en dash the store uses)
						categories=[{"id": 41, "name": "Drill Bits"}],
						attributes=[{"id": 9, "name": "Size", "slug": "pa_size-8", "options": list(sizes)}],
					),
					*others,
				],
				{
					2: [
						{
							"id": 20 + n,
							"sku": "",
							"regular_price": "5",
							"status": "publish",
							"attributes": [{"id": 9, "name": "Size", "slug": "pa_size-8", "option": size}],
						}
						for n, size in enumerate(sizes, start=1)
					]
				},
			)
		)
		build_map(self.store)
		self.mapped("Category", "41", pim_family=self.bits)
		self.mapped("Attribute", "pa_size-8", pim_attribute=self.size)


class TestTakingIn(TakeInCase):
	def test_a_simple_product_becomes_a_draft_pim_product_with_its_item(self):
		self.run_with(
			StandInStore(
				[product(1, "", name="Garden Rake - strong", categories=[{"id": 40, "name": "Garden"}])]
			)
		)
		build_map(self.store)
		self.mapped("Category", "40", pim_family=self.plain)
		batch = take_in_as_new([f"{self.store}-1"])
		model = self.value(1, "matched_record")
		self.assertEqual(self.value(1, "intake_state"), TAKEN_IN)
		self.assertEqual(self.value(1, "match_status"), MATCHED)
		self.assertEqual(
			frappe.db.get_value(MODEL, model, ["product_name", "product_family", "lifecycle_status"]),
			("Garden Rake - strong", self.plain, "Draft"),
		)
		skus = frappe.get_all("PIM SKU", filters={"product_model": model}, fields=["sku_code", "erp_item"])
		self.assertEqual(len(skus), 1)
		self.assertEqual(skus[0].erp_item, skus[0].sku_code)
		self.assertTrue(frappe.db.exists("Item", skus[0].erp_item))
		self.assertEqual(
			frappe.db.get_value(
				MAPPING, {"external_instance": self.store, "external_id": "1"}, "internal_name"
			),
			model,
		)
		self.assertIn("Item: ", frappe.get_doc(BATCH, batch).items[0].created)
		# What a person reads on the batch's line: names and codes staff use, not record types.
		words = frappe.get_doc(BATCH, batch).items[0].made_in_words
		self.assertIn("Product: Garden Rake", words)
		self.assertIn(f"Item {skus[0].sku_code}, with the ERPNext Item the PIM made for it", words)
		self.assertIn("The store's number for the product, kept in the PIM", words)
		self.assertNotIn("PIM Product Model", words)

	def test_a_variable_product_gets_one_item_per_variation_with_its_size(self):
		self.bits_product()
		take_in_as_new([f"{self.store}-2"])
		model = self.value(2, "matched_record")
		values = frappe.get_all(
			"PIM Product Attribute Value",
			filters={"parenttype": "PIM SKU", "attribute": self.size},
			fields=["parent", "measurement_value", "measurement_uom"],
		)
		mine = {
			row.measurement_value
			for row in values
			if frappe.db.get_value("PIM SKU", row.parent, "product_model") == model
		}
		self.assertEqual(mine, {50.0, 60.0})
		self.assertEqual({row.measurement_uom for row in values}, {"Millimeter"})
		self.assertEqual(self.value(21, "matched_doctype"), "PIM SKU")
		self.assertEqual(self.value(21, "intake_state"), TAKEN_IN)
		self.assertTrue(
			frappe.db.exists(
				MAPPING,
				{"external_instance": self.store, "external_id": "21", "external_entity_type": "variation"},
			)
		)

	def test_nothing_is_taken_in_when_one_product_cannot_be(self):
		self.bits_product(sizes=("50mm", "half an inch"))
		before = frappe.db.count(MODEL)
		with self.assertRaises(frappe.ValidationError) as caught:
			take_in_as_new([f"{self.store}-2"])
		self.assertIn("not a number with a unit", str(caught.exception))
		self.assertEqual(frappe.db.count(MODEL), before)
		self.assertEqual(self.value(2, "intake_state"), "Waiting")

	def test_a_choice_the_pim_does_not_have_is_named(self):
		self.run_with(
			StandInStore(
				[
					product(
						3,
						"",
						name="Coat Paint",
						categories=[{"id": 42, "name": "Paint"}],
						attributes=[
							{"id": 8, "name": "Colour", "slug": "pa_colour", "options": ["Lemon Green"]}
						],
					)
				]
			)
		)
		build_map(self.store)
		self.mapped("Category", "42", pim_family=self.paint)
		self.mapped("Attribute", "pa_colour", pim_attribute=self.colour)
		with self.assertRaises(frappe.ValidationError) as caught:
			take_in_as_new([f"{self.store}-3"])
		self.assertIn("Lemon Green", str(caught.exception))
		self.assertIn("is not one of the PIM", str(caught.exception))

	def test_only_confirmed_map_lines_are_used(self):
		self.run_with(
			StandInStore(
				[product(1, "", name="Drill Bits Set", categories=[{"id": 43, "name": "Drill Bits"}])]
			)
		)
		build_map(self.store)
		self.assertEqual(frappe.db.get_value(LINE, f"{self.store}-c-43", "state"), "Suggested")
		with self.assertRaises(frappe.ValidationError) as caught:
			take_in_as_new([f"{self.store}-1"])
		self.assertIn("is mapped to a PIM family yet", str(caught.exception))

	def test_with_the_pims_switch_off_nothing_is_taken_in(self):
		self.switch(0)
		self.bits_product()
		with self.assertRaises(frappe.ValidationError) as caught:
			take_in_as_new([f"{self.store}-2"])
		self.assertIn("does not make ERPNext Items", str(caught.exception))

	def test_undo_removes_what_the_batch_made(self):
		self.bits_product()
		before = {doctype: frappe.db.count(doctype) for doctype in (MODEL, "PIM SKU", "Item", MAPPING)}
		fields = ["match_status", "matched_doctype", "matched_record", "matched_by", "possible_matches"]
		matched_before = frappe.get_all(
			PRODUCT, filters={"parent_product": f"{self.store}-2"}, fields=["name", *fields], order_by="name"
		)
		self.assertTrue(matched_before)
		batch = take_in_as_new([f"{self.store}-2"])
		self.assertEqual(frappe.db.count("PIM SKU"), before["PIM SKU"] + 2)
		self.assertEqual(undo_batch(batch), "Undone")
		self.assertEqual(before, {doctype: frappe.db.count(doctype) for doctype in before})
		self.assertEqual(
			(self.value(2, "intake_state"), self.value(21, "intake_state")), ("Waiting", "Waiting")
		)
		# Each variation has the match it had before, not "Not Matched Yet".
		self.assertEqual(
			frappe.get_all(
				PRODUCT,
				filters={"parent_product": f"{self.store}-2"},
				fields=["name", *fields],
				order_by="name",
			),
			matched_before,
		)
		self.assertNotIn("Not Matched Yet", {row.match_status for row in matched_before})
		self.assertEqual(frappe.db.get_value(BATCH, batch, "status"), "Undone")
		self.assertEqual(
			frappe.db.get_value(BATCH, batch, "undo_note"),
			"1 product removed, with its items; 2 ERPNext Items the PIM had made removed.",
		)

	def test_an_undo_stopped_by_a_refusal_without_words_is_logged_and_says_when(self):
		# As Take in as imported's undo (review of 0.13.3): not "in use or approved ()", not "just now".
		from cetech_commerce_bridge.woocommerce import take_in

		self.bits_product()
		batch = take_in_as_new([f"{self.store}-2"])
		model = self.value(2, "matched_record")
		with (
			patch.object(take_in, "jobs_queue_full", return_value=False),
			patch.object(
				frappe, "log_error", return_value=frappe._dict(creation="2026-12-05 11:30:00")
			) as log,
			patch.object(frappe, "delete_doc", side_effect=frappe.PermissionError),
		):
			with self.assertRaises(frappe.ValidationError) as caught:
				undo_batch(batch)
		self.assertIn("The undo of this batch was refused, and nothing was removed.", str(caught.exception))
		self.assertEqual(log.call_args.kwargs["reference_name"], batch)
		self.assertTrue(frappe.db.exists(MODEL, model))
		self.assertEqual(frappe.db.get_value(BATCH, batch, "status"), "Done")
		# The server's list of waiting work full: try again, nothing logged.
		with (
			patch.object(take_in, "jobs_queue_full", return_value=True),
			patch.object(frappe, "log_error") as log,
			patch.object(frappe, "delete_doc", side_effect=frappe.PermissionError),
		):
			with self.assertRaises(frappe.ValidationError) as caught:
				undo_batch(batch)
		self.assertIn("could not be undone just now", str(caught.exception))
		self.assertFalse(log.called)

	def test_undo_keeps_an_item_with_a_price_and_says_why(self):
		# Deleting the Item would have had ERPNext drop its price without a word.
		from cetech_commerce_bridge.tests import erp

		erp.selling_setup()
		self.bits_product()
		batch = take_in_as_new([f"{self.store}-2"])
		model = self.value(2, "matched_record")
		priced, other = sorted(frappe.get_all("PIM SKU", filters={"product_model": model}, pluck="erp_item"))
		frappe.get_doc(
			{"doctype": "Item Price", "item_code": priced, "price_list": erp.PRICE_LIST, "price_list_rate": 5}
		).insert()
		frappe.local.message_log = []
		self.assertEqual(undo_batch(batch), "Undone")
		self.assertFalse(frappe.db.exists(MODEL, model))
		self.assertFalse(frappe.db.exists("PIM SKU", {"product_model": model}))
		self.assertFalse(frappe.db.exists("Item", other))
		self.assertTrue(frappe.db.exists("Item", priced))
		self.assertTrue(frappe.db.exists("Item Price", {"item_code": priced}))
		note = frappe.db.get_value(BATCH, batch, "undo_note")
		self.assertTrue(
			note.startswith("1 product removed, with its items; 1 ERPNext Item the PIM had made removed."),
			note,
		)
		self.assertIn(f"Kept: ERPNext Item {priced} is in use in ERPNext (it has a price)", note)
		# The refusal is said on the batch, not as an error over a finished undo.
		self.assertFalse([message for message in frappe.local.message_log if priced in str(message)])

	def test_an_undone_batch_is_not_described_by_numbers_given_out_again(self):
		# The upgrade rehearsal of 4 Dec 2026: after an undo, Frappe gave a freed number to the next
		# record of its kind (it takes a series back when its newest record is deleted), and the 0.12
		# patch that writes the words of older batch rows described that record (PIM-MAP-00013).
		from cetech_commerce_bridge.patches.v0_12.intake_records_in_plain_words import batch_rows_in_words

		self.bits_product(
			others=[product(1, "", name="Garden Rake - strong", categories=[{"id": 40, "name": "Garden"}])]
		)
		self.mapped("Category", "40", pim_family=self.plain)
		undone = take_in_as_new([f"{self.store}-2"])
		self.assertEqual(undo_batch(undone), "Undone")
		done = take_in_as_new([f"{self.store}-1"])
		rows = {batch: frappe.get_doc(BATCH, batch).items[0] for batch in (undone, done)}
		lines = [line.split(": ", 1) for line in rows[undone].created.split("\n") if ": " in line]
		given_again = [(kind, name) for kind, name in lines if frappe.db.exists(kind, name)]
		# The numbers were given again (to the rake's records), so the old words would describe them.
		self.assertIn("PIM SKU", [kind for kind, _name in given_again])
		self.assertIn(MAPPING, [kind for kind, _name in given_again])
		# Rows made before 0.13.0 have no words; the patch writes them.
		for row in rows.values():
			frappe.db.set_value(row.doctype, row.name, "made_in_words", "", update_modified=False)
		batch_rows_in_words()
		words = {
			batch: frappe.db.get_value(rows[batch].doctype, rows[batch].name, "made_in_words")
			for batch in rows
		}
		self.assertNotIn("Garden Rake", words[undone])
		self.assertNotIn("kept in the PIM", words[undone])
		self.assertEqual(
			words[undone].split("\n"),
			[
				"A product (removed since)",
				"An item (removed since)",
				"An item (removed since)",
				"The store's numbers for the product and 2 of its items (removed since)",
			],
		)
		# A batch that was not undone is still described by what it made.
		self.assertIn("Product: Garden Rake", words[done])
		self.assertIn("The store's number for the product, kept in the PIM", words[done])

	def test_plural_unit_words_are_read_as_their_units(self):
		# Written so on the staging shop's real products (rehearsal of 5 Dec 2026): before, every
		# one of them was refused, and no item got its value.
		group = make_group("takein_units", "Units")
		for name in ("Watt", "Kilowatt", "Litre", "Millilitre", "Inch", "Kg", "Foot", "Meter"):
			ensure_uom(name)
		frappe.db.set_value("UOM", "Litre", "symbol", "l")
		measured = {
			"power": ("Watt", "Kilowatt"),
			"volume": ("Litre", "Millilitre"),
			"length": ("Millimeter", "Inch", "Foot", "Meter"),
			"weight": ("Kg",),
		}
		dimensions = {}
		for code, units in measured.items():
			attribute = make_attribute(
				f"takein_{code}",
				code.title(),
				group.name,
				"Measurement",
				allowed_units=[{"uom": unit} for unit in units],
			)
			dimensions[code] = frappe._dict(
				attribute=attribute.name, attribute_name=code.title(), data_type="Measurement"
			)
		read = [
			("power", "2600 Watts", 2600, "Watt"),
			("power", "1500Watts", 1500, "Watt"),
			("power", "2 Kilowatts", 2, "Kilowatt"),
			("volume", "4 Liters", 4, "Litre"),
			("volume", "20 Litres", 20, "Litre"),
			("volume", "1 Liter", 1, "Litre"),
			("volume", "500 Milliliters", 500, "Millilitre"),
			("volume", "250 mililitres", 250, "Millilitre"),
			("volume", "5 l", 5, "Litre"),
			("length", "50 Millimeters", 50, "Millimeter"),
			("length", "12 Millimetres", 12, "Millimeter"),
			("length", "6 Inches", 6, "Inch"),
			("length", "10 Feet", 10, "Foot"),
			("weight", "25 Kilograms", 25, "Kg"),
			("weight", "3 kgs", 3, "Kg"),
		]
		for code, written, value, unit in read:
			self.assertEqual(read_value(dimensions[code], written), {"value": value, "uom": unit}, written)
		# Words that are not a unit the attribute allows are still refused.
		for code, written in (
			("power", "4 pcs"),
			("length", "4 steps"),
			("length", "3 ms"),
			("power", "5 Liters"),
			("volume", "2 Watts"),
		):
			with self.assertRaises(CannotTakeIn, msg=written):
				read_value(dimensions[code], written)
		# On an attribute that lists no units, a plural is a count, not a unit, and is still
		# refused; where the attribute lists the unit, it is read (review of 0.13.3, finding 6).
		for name in ("Box", "Pair", "Set"):
			ensure_uom(name)
		for code, units in (("pack", ()), ("packed", ("Box", "Pair", "Set"))):
			attribute = make_attribute(
				f"takein_{code}",
				code.title(),
				group.name,
				"Measurement",
				allowed_units=[{"uom": unit} for unit in units],
			)
			dimensions[code] = frappe._dict(
				attribute=attribute.name, attribute_name=code.title(), data_type="Measurement"
			)
		for written in ("4 Boxes", "2 Pairs", "5 Sets", "2600 Watts"):
			with self.assertRaises(CannotTakeIn, msg=written):
				read_value(dimensions["pack"], written)
		self.assertEqual(read_value(dimensions["pack"], "4 Box"), {"value": 4, "uom": "Box"})
		for written, value, unit in (("4 Boxes", 4, "Box"), ("2 Pairs", 2, "Pair"), ("5 Sets", 5, "Set")):
			self.assertEqual(
				read_value(dimensions["packed"], written), {"value": value, "uom": unit}, written
			)

	def test_an_editor_may_not_take_in(self):
		self.bits_product()
		editor = make_user("takein.editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			take_in_as_new([f"{self.store}-2"])
