# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order paid in cash on delivery says how much is to be collected (guided/cash.py)."""

import frappe
from frappe.utils import flt

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.guided import cash
from cetech_commerce_bridge.tests.test_collection import LOCAL_PICKUP, as_user
from cetech_commerce_bridge.tests.test_guided_orders import FLAT_RATE, GuidedCase, submit


class TestCashOnDelivery(GuidedCase):
	def cash_order(self, number, shipping_lines=FLAT_RATE, **more):
		return self.kept_order(
			number,
			shipping_lines=shipping_lines,
			payment_method="cod",
			payment_method_title="Cash on delivery",
			transaction_id="",
			date_paid=None,
			date_paid_gmt=None,
			**more,
		)

	def rows(self, user, key):
		groups = as_user(user, simple.home)["groups"]
		return next((group for group in groups if group["key"] == key), {"rows": []})

	def test_every_place_names_the_amount_until_the_goods_are_gone(self):
		draft = self.cash_order(8901)
		amount = simple._money(40, self.kept(8901).currency)
		words = f"Not paid yet: collect {amount} from the customer"

		# Sales staff: the draft Sales Order, on the order's page, its form and the list.
		found = self.path(8901)
		self.assertTrue(found["next"]["why"].startswith(words), found["next"]["why"])
		self.assertIn("Cash on delivery: the customer pays", " ".join(found["did"]))
		form = self.on_form(self.sales, "Sales Order", draft.name)
		self.assertTrue(form["next"]["why"].startswith(words))
		self.assertEqual(form["next"]["buttons"][0]["label"], "Submit the Sales Order")
		rows = as_user(self.sales, simple.orders, "submit")["rows"]
		mine = next(row for row in rows if row["number"] == "8901")
		self.assertEqual(mine["collect"], f"not paid yet: collect {amount}")
		self.assertEqual(as_user(self.sales, simple.order, self.name(8901))["delivery"]["collect"], amount)

		# The storekeeper's list no longer calls it paid, and says what to collect.
		draft.submit()
		pack = self.rows(self.keeper, "pack")
		self.assertNotIn("Paid", pack["note"])
		line = next(row["line"] for row in pack["rows"] if row["name"] == draft.name)
		self.assertIn(f"not paid yet: collect {amount}", line)
		self.assertTrue(self.on_form(self.keeper, "Sales Order", draft.name)["next"]["why"].startswith(words))

		# A Delivery Note that is not saved yet, then its draft: the printed Instructions say it too.
		new = self.on_form(self.keeper, "Delivery Note", None, sales_order=draft.name)
		self.assertIn(f"collect {amount}", new["next"]["tip"])
		note = self.draft_note(draft)
		self.assertEqual(
			note.instructions, f"Order 8901 is not paid yet. Collect {amount} from the customer."
		)
		hand = self.rows(self.keeper, "hand")
		self.assertIn(
			f"not paid yet: collect {amount}",
			next(row["line"] for row in hand["rows"] if row["name"] == note.name),
		)
		self.assertTrue(
			self.on_form(self.keeper, "Delivery Note", note.name)["next"]["why"].startswith(words)
		)

		# Sent out: the goods are done, the money is not.
		as_user(self.keeper, submit, "Delivery Note", note.name)
		card = self.path(8901)["next"]
		self.assertEqual((card["title"], card["tone"]), ("Sent out", "orange"))
		self.assertIn(f"{amount} was to be collected from the customer", card["why"])
		self.assertNotIn("Nothing more needs doing", card["why"])

	def test_the_rest_of_an_order_is_paid_when_it_comes(self):
		sales_order = self.cash_order(8905)
		sales_order.submit()
		currency = self.kept(8905).currency
		note = self.draft_note(sales_order)
		note.items[0].qty = flt(note.items[0].qty) / 4
		note.save()
		first = simple._money(note.grand_total, currency)
		self.assertLess(note.grand_total, 40)
		words = self.on_form(self.keeper, "Delivery Note", note.name)["next"]["why"]
		self.assertIn(f"collect {first} from the customer with these goods", words)
		note.submit()
		self.assertIn(
			f"Not paid yet: {simple._money(40, currency)} for the whole order.",
			self.on_form(self.keeper, "Sales Order", sales_order.name)["next"]["why"],
		)
		new = self.on_form(self.keeper, "Delivery Note", None, sales_order=sales_order.name)
		self.assertIn("the page says how much of it to collect with these goods", new["next"]["tip"])
		rest = self.draft_note(sales_order)
		self.assertEqual(rest.grand_total, 40 - note.grand_total)
		amount = simple._money(rest.grand_total, currency)
		self.assertIn(f"Collect {amount} from the customer with these goods.", rest.instructions)

	def test_a_customer_who_collects_and_pays_then_is_told_of_in_words(self):
		# Where a pick-up stands is a record, the amount to collect is a sentence: one stood in for the other.
		draft = self.cash_order(8903, shipping_lines=LOCAL_PICKUP)
		amount = simple._money(40, self.kept(8903).currency)
		form = self.on_form(self.sales, "Sales Order", draft.name)
		self.assertTrue(form["next"]["why"].startswith(f"Not paid yet: collect {amount}"), form["next"])
		draft.submit()
		steps = {step["key"]: step["note"] for step in self.path(8903)["steps"]}
		self.assertIn("to pack and set aside", steps["ready"])

	def test_the_draft_of_a_paid_pick_up_says_what_to_do_and_nothing_else(self):
		draft = self.kept_order(8904, shipping_lines=LOCAL_PICKUP)
		form = self.on_form(self.sales, "Sales Order", draft.name)
		self.assertEqual(
			form["next"]["why"], "It is a draft made from the shop's order. Check it, then submit it."
		)

	def test_nothing_is_said_once_the_money_is_there(self):
		draft = self.cash_order(8902)
		draft.submit()
		order = self.kept(8902)
		self.assertEqual(cash.to_collect(order), simple._money(40, order.currency))
		# A part that is booked on the Sales Order is taken off.
		frappe.db.set_value("Sales Order", draft.name, "advance_paid", 15)
		self.assertEqual(cash.to_collect(order), simple._money(25, order.currency))
		frappe.db.set_value("Sales Order", draft.name, "advance_paid", 40)
		self.assertIsNone(cash.to_collect(order))
		frappe.db.set_value("Sales Order", draft.name, "advance_paid", 0)
		# What the shop gave back is taken off, and a day on which it was paid ends it.
		order.refunded_total = 10
		self.assertEqual(cash.to_collect(order), simple._money(30, order.currency))
		order.date_paid = frappe.utils.now_datetime()
		self.assertIsNone(cash.to_collect(order))

	def test_an_invoice_that_is_paid_ends_it(self):
		draft = self.cash_order(8903)
		draft.submit()
		self.deliver(draft)
		order = self.kept(8903)
		from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

		note = frappe.get_all(
			"Delivery Note Item", filters={"against_sales_order": draft.name, "docstatus": 1}, pluck="parent"
		)[0]
		invoice = make_sales_invoice(note)
		invoice.insert(ignore_permissions=True).submit()
		self.assertTrue(cash.to_collect(order), "an invoice alone is not money")
		frappe.db.set_value("Sales Invoice", invoice.name, "outstanding_amount", 0)
		self.assertGreaterEqual(flt(frappe.db.get_value("Sales Order", draft.name, "per_billed")), 100)
		self.assertIsNone(cash.to_collect(order))

	def test_other_orders_say_nothing(self):
		paid = self.kept_order(8904, shipping_lines=FLAT_RATE)
		self.assertIsNone(cash.to_collect(self.kept(8904)))
		paid.submit()
		self.assertIsNone(self.draft_note(paid).instructions)
		self.cash_order(8905)
		order = self.kept(8905)
		order.store_status = "cancelled"
		self.assertIsNone(cash.to_collect(order), "the shop took it back: nothing is collected")

	def test_words_that_stand_in_the_instructions_stay(self):
		draft = self.cash_order(8906)
		draft.submit()

		def make():
			from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

			note = make_delivery_note(draft.name)
			note.instructions = "Ring the bell twice."
			return note.insert()

		self.assertEqual(as_user(self.keeper, make).instructions, "Ring the bell twice.")
