# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order whose goods are not on the shelf says so before it is promised or packed (guided/shelf.py).

The case it was written for: the last piece goes at the till while a web order for it still waits.
"""

import frappe

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.guided import shelf
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import as_user
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase

GONE = "The goods are not on the shelf"


class TestGoodsThatAreNotThere(GuidedCase):
	def setUp(self):
		super().setUp()
		self.draft = self.kept_order(7901)
		self.shelf = self.draft.items[0].warehouse
		self.rope = self.draft.items[0].item_code
		frappe.db.set_value("Item", self.rope, "is_stock_item", 1)

	def count(self, held, reserved=0, ordered=0, warehouse=None):
		name = erp.stock(self.rope, warehouse or self.shelf, held, reserved)
		frappe.db.set_value("Bin", name, "ordered_qty", ordered)

	def card(self, user=None, number=7901):
		return self.path(number, user)["next"]

	def test_enough_on_the_shelf_says_nothing_new(self):
		self.count(4)
		card = self.card()
		self.assertEqual((card["title"], card["tone"]), ("Check the Sales Order", "blue"))
		self.assertIn("holds the goods for this customer", card["buttons"][0]["does"])

	def test_a_draft_counts_what_submitted_orders_asked_for_as_taken(self):
		self.count(5, reserved=3)
		card = self.card()
		self.assertEqual((card["title"], card["tone"]), (GONE, "orange"))
		self.assertIn(f"This order needs 4 of Progress Rope. {self.shelf} has 2 that", card["why"])
		self.assertIn("cancel or refund the order at the shop", card["why"])
		button = card["buttons"][0]
		self.assertEqual(button["label"], "Check and submit the Sales Order")
		self.assertNotIn("holds the goods", button["does"])
		self.assertFalse(button.get("minor"), "the goods can still come: the draft stays the thing to do")
		rows = as_user(self.sales, simple.orders, "submit")["rows"]
		self.assertEqual([row["todo"]["words"] for row in rows if row["number"] == "7901"], [GONE])

	def test_it_says_what_a_supplier_still_brings_and_which_other_store_has_some(self):
		other = erp.warehouse("Second Shelf")
		self.count(0, ordered=12)
		self.count(9, reserved=2, warehouse=other)
		why = self.card()["why"]
		self.assertIn("12 more of Progress Rope are on order from a supplier.", why)
		self.assertIn(f"Another store has some: {other} (7).", why)

	def test_once_submitted_its_own_shelf_is_looked_at_and_asking_for_the_goods_leads(self):
		self.count(4)
		self.draft.submit()
		# The order itself reserves its four pieces: that is no reason to say that they are gone.
		self.assertEqual(self.card()["title"], "Get it ready to collect")
		self.count(1, reserved=4)
		for user in (self.sales, self.keeper):
			card = self.path(7901, self.sales)["next"] if user == self.sales else self.on_the_order(user)
			self.assertEqual(card["title"], GONE, user)
			self.assertIn("By the books", card["why"])
			self.assertIn("ask for them here", card["why"])
			leads = [button["label"] for button in card["buttons"] if not button.get("minor")]
			self.assertEqual(leads, ["They are not there: ask for them"])
			self.assertGreater(len(card["buttons"]), 1, "the count can be wrong: nothing is taken away")

	def on_the_order(self, user):
		return self.on_form(user, "Sales Order", self.draft.name)["next"]

	def test_the_packing_list_puts_it_last_and_names_the_goods(self):
		self.draft.submit()
		second = self.kept_order(7902, 1)
		second.submit()
		self.count(2)
		pack = next(group for group in as_user(self.keeper, simple.home)["groups"] if group["key"] == "pack")
		self.assertEqual([row["name"] for row in pack["rows"]], [second.name, self.draft.name])
		self.assertIn("not on the shelf: Progress Rope", pack["rows"][1]["line"])
		self.assertNotIn("not on the shelf", pack["rows"][0]["line"])

	def test_goods_that_are_not_kept_in_stock_or_come_from_the_supplier_are_not_looked_for(self):
		self.count(0)
		self.assertEqual(list(shelf.short([self.draft.name])), [self.draft.name])
		frappe.db.set_value("Item", self.rope, "is_stock_item", 0)
		self.assertEqual(shelf.short([self.draft.name]), {})
		frappe.db.set_value("Item", self.rope, "is_stock_item", 1)
		frappe.db.set_value("Sales Order Item", self.draft.items[0].name, "delivered_by_supplier", 1)
		self.assertEqual(shelf.short([self.draft.name, None]), {})

	def test_a_question_of_the_shop_comes_first(self):
		self.count(0)
		frappe.db.set_value(
			"Bridge Store Order",
			self.name(7901),
			{"payment_problem": 1, "problem": "The amounts differ."},
		)
		self.assertEqual(self.card()["title"], "Check the payment")
