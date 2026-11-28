# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The record of codes that say something (D21) and packs sold as a choice (D22). It changes nothing."""

import frappe
from cetech_pim.tests.factories import make_item

from cetech_commerce_bridge.commerce_bridge.report.codes_that_say_something.codes_that_say_something import (
	execute,
	what_a_code_says,
)
from cetech_commerce_bridge.tests.test_catalogue_import import ImportCase, StandInStore, product


class TestCodesThatSaySomething(ImportCase):
	def test_a_plain_code_says_nothing(self):
		for code in ("4711", "CT-000123", "  98765 "):
			self.assertEqual(what_a_code_says(code), "", code)

	def test_what_a_code_seems_to_say_is_named(self):
		said = what_a_code_says("AZAR-AZARTEX-4L-CREAM")
		self.assertIn("a colour (cream)", said)
		self.assertIn("a size or quantity (4L)", said)
		self.assertIn("a pack (box)", what_a_code_says("SCREW-4X70-BOX"))
		self.assertIn("4X70", what_a_code_says("SCREW-4X70-BOX"))
		self.assertIn("letters", what_a_code_says("TOTAL-TID20"))

	def test_items_and_packs_sold_as_a_choice_are_listed_and_nothing_changes(self):
		make_item("AZAR-AZARTEX-4L-CREAM-T", item_name="Azartex 4 L cream")
		make_item("555123", item_name="Plain item")
		self.run_with(
			StandInStore(
				[
					product(
						70,
						"",
						"variable",
						name="Wood Screws",
						attributes=[
							{
								"id": 3,
								"name": "Quantity",
								"slug": "pa_quantity",
								"variation": True,
								"options": ["Piece", "Half box (100 pieces)", "Box of 200"],
							}
						],
					),
					product(
						71,
						"",
						"variable",
						name="Gas Hose",
						attributes=[
							{
								"id": 4,
								"name": "Length",
								"slug": "pa_length",
								"variation": True,
								"options": ["10m", "20m"],
							}
						],
					),
				]
			)
		)
		modified = frappe.db.get_value("Item", "AZAR-AZARTEX-4L-CREAM-T", "modified")
		columns, rows = execute({})
		self.assertTrue(columns)
		codes = {(row["rule"], row["code"]) for row in rows}
		self.assertIn(("D21", "AZAR-AZARTEX-4L-CREAM-T"), codes)
		self.assertNotIn(("D21", "555123"), codes)
		self.assertIn(("D22", "70"), codes)
		self.assertNotIn(("D22", "71"), codes)
		screws = next(row for row in rows if row["code"] == "70")
		self.assertIn("Quantity", screws["says"])
		self.assertEqual(frappe.db.get_value("Item", "AZAR-AZARTEX-4L-CREAM-T", "modified"), modified)
		_columns, only_store = execute({"what": "Store products"})
		self.assertTrue(only_store)
		self.assertEqual({row["rule"] for row in only_store}, {"D22"})
