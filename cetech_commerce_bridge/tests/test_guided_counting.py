# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods that are on the shelf and not in the books are counted from the order that needs them
(guided/counting.py), with ERPNext's own Stock Reconciliation."""

import json

import frappe
from cetech_pim.tests.factories import make_user
from frappe.utils import flt

from cetech_commerce_bridge.guided import counting
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import as_user
from cetech_commerce_bridge.tests.test_guided_orders import CONNECTION, GuidedCase

GONE = "The goods are not on the shelf"
COUNT = "They are there: count them"


class TestCountingFromAnOrder(GuidedCase):
	def setUp(self):
		super().setUp()
		self.counter = make_user("guided.counter@example.test", "Stock User")
		self.counter.add_roles("Stock Manager")
		frappe.db.set_value(
			"Item", "PROG-ROPE", {"is_stock_item": 1, "valuation_rate": 0, "last_purchase_rate": 0}
		)
		self.sales_order = self.pick_up(7951)
		self.place = self.sales_order.items[0].warehouse

	def asked(self, user=None):
		return as_user(user or self.counter, counting.to_count, sales_order=self.sales_order.name)["lines"][0]

	def counted(self, user=None, **more):
		line = {"item": "PROG-ROPE", "warehouse": self.place, "books": 0, "qty": 12, "cost": 6.5, **more}
		return as_user(
			user or self.counter, counting.count, sales_order=self.sales_order.name, lines=json.dumps([line])
		)

	def on_the_shelf(self):
		return flt(
			frappe.db.get_value("Bin", {"item_code": "PROG-ROPE", "warehouse": self.place}, "actual_qty")
		)

	def price(self, rate, **more):
		return frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": "PROG-ROPE",
				"price_list": erp.PRICE_LIST,
				"price_list_rate": rate,
				**more,
			}
		).insert(ignore_permissions=True)

	def test_goods_that_never_moved_are_booked_as_opening_stock_and_the_order_goes_on(self):
		card = self.path(7951, self.counter)["next"]
		self.assertEqual((card["title"], card["buttons"][0]["label"]), (GONE, COUNT))
		self.assertIn("Are they there? Count them.", card["why"])
		self.assertEqual(card["buttons"][0]["sales_order"], self.sales_order.name)
		line = self.asked()
		self.assertEqual(
			(line.title, line.needs, line.books, line.cost, line.keeps_cost),
			("Progress Rope", 4, 0, None, False),
		)
		answer = self.counted()
		self.assertIn("Progress Rope: 12 in", answer["said"])
		self.assertEqual(self.on_the_shelf(), 12)
		booked = frappe.get_doc("Stock Reconciliation", answer["made"][0])
		self.assertEqual(
			(booked.docstatus, booked.purpose, booked.owner), (1, "Opening Stock", self.counter.name)
		)
		self.assertEqual(booked.items[0].valuation_rate, 6.5)
		self.assertNotEqual(self.path(7951, self.counter)["next"]["title"], GONE)
		with self.assertRaises(frappe.ValidationError):
			self.asked()

	def test_goods_that_moved_before_keep_their_cost_and_are_booked_as_a_reconciliation(self):
		self.counted(qty=3)
		line = self.asked()
		self.assertEqual((line.books, line.cost, line.keeps_cost), (3, 6.5, True))
		booked = frappe.get_doc("Stock Reconciliation", self.counted(books=3, qty=9, cost=None)["made"][0])
		self.assertEqual((booked.purpose, booked.items[0].valuation_rate), ("Stock Reconciliation", 6.5))
		self.assertEqual(
			booked.expense_account, frappe.db.get_value("Company", booked.company, "stock_adjustment_account")
		)
		self.assertEqual(self.on_the_shelf(), 9)

	def test_whoever_may_not_count_is_offered_nothing_and_refused(self):
		for user in (self.keeper, self.sales):
			card = self.path(7951, user)["next"]
			self.assertEqual(card["title"], GONE)
			self.assertNotIn(COUNT, [button["label"] for button in card["buttons"]])
			self.assertIn("the stock is to be counted", card["why"])
			with self.assertRaises(frappe.PermissionError):
				self.counted(user)
		self.assertEqual(self.on_the_shelf(), 0)

	def test_what_cannot_be_right_books_nothing_and_says_why(self):
		for wrong, words in (
			({"qty": 0}, "The books say 0 of Progress Rope already"),
			({"qty": -2}, "The books say 0 of Progress Rope already"),
			({"cost": 0}, "What did one piece of Progress Rope cost us?"),
			({"books": 5}, "went from 5 to 0"),
			({"item": "ANOTHER-ROPE"}, "ANOTHER-ROPE is not counted here"),
			({"warehouse": "Another Store"}, "PROG-ROPE is not counted here"),
		):
			with self.assertRaisesRegex(frappe.ValidationError, words):
				self.counted(**wrong)
		with self.assertRaisesRegex(frappe.ValidationError, "Type how many are in the store"):
			as_user(self.counter, counting.count, sales_order=self.sales_order.name, lines="[]")
		self.assertEqual(self.on_the_shelf(), 0)

	def test_an_estimate_comes_only_from_what_the_shop_says_and_is_called_one(self):
		self.price(30)
		self.assertIsNone(self.asked().cost, "nobody has said how a cost is estimated")
		frappe.db.set_value(CONNECTION, self.connection, "estimate_cost_divisor", 1.5)
		line = self.asked()
		self.assertEqual((line.cost, line.estimate), (20, True))
		self.assertIn("An estimate", line.cost_words)
		booked = self.counted(cost=20)["made"][0]
		comments = frappe.get_all(
			"Comment", {"reference_name": booked, "comment_type": "Comment"}, pluck="content"
		)
		self.assertIn("An estimate", " ".join(comments))
		self.assertIn(self.sales_order.name, " ".join(comments))

	def test_a_cost_the_books_know_goes_before_an_estimate(self):
		self.price(30)
		frappe.db.set_value(CONNECTION, self.connection, "estimate_cost_divisor", 1.5)
		frappe.db.set_value("Item", "PROG-ROPE", "last_purchase_rate", 17)
		line = self.asked()
		self.assertEqual((line.cost, line.estimate), (17, False))
		booked = self.counted(cost=17)["made"][0]
		comments = frappe.get_all(
			"Comment", {"reference_name": booked, "comment_type": "Comment"}, pluck="content"
		)
		self.assertNotIn("estimate", " ".join(comments))

	def test_a_draft_order_offers_it_beside_the_press_that_submits(self):
		self.kept_order(7952)
		lead = make_user("guided.counting.lead@example.test", "Sales Manager")
		lead.add_roles("Sales User", "Stock Manager")
		card = self.path(7952, lead)["next"]
		self.assertEqual(
			[button["label"] for button in card["buttons"]], ["Check and submit the Sales Order", COUNT]
		)
