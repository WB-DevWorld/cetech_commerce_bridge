# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order that stops because its shop's settings lack an account leads to the box, and says when it is
filled in (guided/shop_settings.py)."""

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import as_user
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase
from cetech_commerce_bridge.tests.test_orders import CONNECTION, NEEDS_A_PERSON, make_sales_order, order

FEE = [{"name": "Handling charge", "total": "5.00"}]
LINES = [
	{
		"name": "Progress Rope",
		"product_id": 950,
		"variation_id": 0,
		"quantity": 4,
		"total": "40.00",
		"sku": "PROG-ROPE",
	}
]
THERE = "Choose it in the shop's settings"
MAKE = "Make its draft Sales Order"


class TestTheShopsSettings(GuidedCase):
	def setUp(self):
		super().setUp()
		self.admin = make_user("guided.admin@example.test", "System Manager")
		self.admin.add_roles("Sales User")
		self.read(order(7990, total="45.00", lines=LINES, fee_lines=FEE))
		self.assertEqual(make_sales_order(self.name(7990)), NEEDS_A_PERSON)

	def card(self, user):
		return self.path(7990, user)["next"]

	def dark(self, card):
		return [button["label"] for button in card["buttons"] if not button.get("minor")]

	def test_the_empty_box_is_one_press_away_and_the_order_goes_on_from_there(self):
		card = self.card(self.admin)
		self.assertEqual(card["title"], "The shop's settings lack something")
		self.assertIn("Handling charge of 5.00", card["why"])
		self.assertIn(
			"Choose one under Account for Other Charges on the Store Connection, and save.", card["why"]
		)
		self.assertEqual(card["buttons"][0]["label"], THERE)
		self.assertEqual(
			(card["buttons"][0]["doctype"], card["buttons"][0]["name"]), (CONNECTION, self.connection)
		)
		self.assertTrue(next(button for button in card["buttons"] if button["label"] == MAKE)["minor"])
		frappe.db.set_value(
			CONNECTION, self.connection, "fee_account", erp.account("Bridge Other Charges", "Chargeable")
		)
		card = self.card(self.admin)
		self.assertEqual(card["title"], "The shop's settings are complete now")
		self.assertEqual(self.dark(card)[0], MAKE)

	def test_whoever_may_not_choose_it_reads_who_does(self):
		card = self.card(self.sales)
		self.assertNotIn(THERE, [button["label"] for button in card["buttons"]])
		self.assertNotIn(MAKE, self.dark(card))
		self.assertEqual(card["who"], "A System Manager chooses it in the shop's settings.")
		words = as_user(self.sales, guided.todo, self.kept(7990))
		self.assertFalse(words["mine"])
		self.assertTrue(words["words"].startswith("The shop's settings lack something"), words)

	def test_an_order_that_stops_for_something_else_keeps_its_own_words(self):
		frappe.db.set_value(
			CONNECTION, self.connection, "fee_account", erp.account("Bridge Other Charges", "Chargeable")
		)
		frappe.db.set_value("Bridge Store Order", self.name(7990), "problem", "Something else.")
		self.assertEqual(self.card(self.admin)["why"], "Something else.")
