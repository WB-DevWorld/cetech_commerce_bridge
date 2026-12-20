# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The record of codes that say something (D21) and packs sold as a choice (D22). It changes nothing."""

import frappe
from cetech_pim.tests.factories import make_item

from cetech_commerce_bridge.commerce_bridge.report.codes_that_say_something.codes_that_say_something import (
	CODE_SAYS_MORE,
	PACK_AS_A_CHOICE,
	execute,
	what_a_code_says,
)
from cetech_commerce_bridge.tests.test_catalogue_import import ImportCase, StandInStore, product


class TestCodesThatSaySomething(ImportCase):
	def test_a_plain_code_says_nothing(self):
		for code in ("4711", "PIM-000123", "CT-000123", "  98765 "):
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
		columns, rows, _message = execute({})
		self.assertTrue(columns)
		codes = {(row["rule"], row["code"]) for row in rows}
		self.assertIn((CODE_SAYS_MORE, "AZAR-AZARTEX-4L-CREAM-T"), codes)
		self.assertNotIn((CODE_SAYS_MORE, "555123"), codes)
		self.assertIn((PACK_AS_A_CHOICE, "70"), codes)
		self.assertNotIn((PACK_AS_A_CHOICE, "71"), codes)
		screws = next(row for row in rows if row["code"] == "70")
		self.assertIn("Quantity", screws["says"])
		self.assertEqual(frappe.db.get_value("Item", "AZAR-AZARTEX-4L-CREAM-T", "modified"), modified)
		_columns, only_store, _message = execute({"what": "Store products"})
		self.assertTrue(only_store)
		self.assertEqual({row["rule"] for row in only_store}, {PACK_AS_A_CHOICE})

	def test_it_says_why_a_line_is_listed_in_words_and_what_it_is_for(self):
		columns, _rows, message = execute({"what": "Store products"})
		self.assertEqual(columns[0]["label"], "Why Listed")
		# No decision numbers on screen: they are words.
		for said in (CODE_SAYS_MORE, PACK_AS_A_CHOICE, message):
			self.assertNotRegex(said, r"\bD2[12]\b")
		self.assertIn("nothing here changes a code", message)
		# A role, not a person (the check of 0.13.1 on screen read "Frank decides ...").
		self.assertIn("The business owner decides what happens to these codes", message)
		self.assertNotIn("Frank", message)

	def test_a_manager_finds_it_in_the_store_apps_menu_and_overview(self):
		menu = frappe.get_all(
			"Sidebar Item",
			filters={"parent": "Commerce Bridge", "type": "Link"},
			fields=["label", "link_type", "link_to"],
			order_by="idx",
		)
		labels = [row.label for row in menu]
		self.assertEqual(labels.index("Codes That Say Something"), labels.index("Intake Exceptions") + 1)
		row = menu[labels.index("Codes That Say Something")]
		self.assertEqual((row.link_type, row.link_to), ("Report", "Codes That Say Something"))
		overview = frappe.get_all(
			"Workspace Link",
			filters={"parent": "Store App Overview", "link_to": "Codes That Say Something"},
			fields=["link_type", "description"],
		)
		self.assertEqual(len(overview), 1)
		self.assertEqual(overview[0].link_type, "Report")
		self.assertIn("A list only", overview[0].description)
		# Read only by those who read the products it lists.
		self.assertEqual(
			set(frappe.get_all("Has Role", filters={"parent": "Codes That Say Something"}, pluck="role")),
			{"PIM Manager", "System Manager"},
		)
