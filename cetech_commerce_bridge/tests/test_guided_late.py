# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods that a supplier has not brought by the day they were expected (guided/late.py): whoever buys
is asked to ring the supplier, writes the new day in one press, and everyone who waits reads it."""

import frappe
from frappe.utils import add_days, getdate, nowdate

from cetech_commerce_bridge import customer_requests
from cetech_commerce_bridge.guided import late
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.tests.test_customer_requests import as_user
from cetech_commerce_bridge.tests.test_guided_buying import PO, BuyingCase, X


class TestLateGoods(BuyingCase):
	def late_order(self, order, days=4):
		"""The day passes: time itself is what a test cannot make, so the two days are set back."""
		day = add_days(nowdate(), -days)
		frappe.db.set_value(PO, order, "schedule_date", day)
		frappe.db.set_value("Purchase Order Item", {"parent": order}, "schedule_date", day)
		return day

	def test_the_buyer_is_asked_to_ring_the_supplier_and_nobody_else_is(self):
		order = self.plain_order(4)
		self.assertNotIn("late", self.groups(self.buyer))
		day = self.late_order(order)
		group = self.groups(self.buyer)["late"]
		self.assertEqual((group["title"], group["count"]), ("Goods that are late", 1))
		[row] = group["rows"]
		self.assertTrue(row["title"].startswith("Ask "), row["title"])
		self.assertTrue(row["title"].endswith(" when the goods come"), row["title"])
		self.assertIn(f"4 {X} Claw Hammer", row["line"])
		self.assertEqual(row["late"], f"Expected by {guided._date(day)}: that day has passed.")
		self.assertIsNone(row["mark"])
		self.assertEqual((row["action"]["kind"], row["action"]["name"]), ("open", order))
		self.assertNotIn("late", self.groups(self.keeper))
		self.assertNotIn("late", self.groups(self.seller))

	def test_goods_that_came_are_not_late(self):
		order = self.plain_order(4)
		self.late_order(order)
		frappe.db.set_value("Purchase Order Item", {"parent": order}, "received_qty", 4)
		self.assertNotIn("late", self.groups(self.buyer))

	def test_the_order_says_who_does_what(self):
		order = self.plain_order(4)
		# Not late yet: the buyer waits, and may still write what the supplier says on the phone.
		task = self.banner(self.buyer, PO, order)["task"]
		self.assertIsNone(task["action"])
		self.assertEqual([also["kind"] for also in task["also"]], ["day"])
		self.assertEqual(self.banner(self.keeper, PO, order)["task"]["also"], [])
		day = self.late_order(order)
		passed = f"They were expected by {guided._date(day)}, and that day has passed."
		task = self.banner(self.buyer, PO, order)["task"]
		self.assertEqual(task["title"], "These goods are late: ask the supplier when they come")
		self.assertEqual(
			(task["action"]["kind"], task["action"]["label"]), ("day", "Write the supplier's new day")
		)
		self.assertTrue(task["why"].startswith(passed))
		self.assertEqual(self.banner(self.buyer, PO, order)["return"]["label"], "Return to Orders and Shops")
		# The storekeeper still receives them the moment they are there, and reads who asks.
		task = self.banner(self.keeper, PO, order)["task"]
		self.assertEqual((task["action"]["label"], task["also"]), ("Receive the goods", []))
		self.assertIn("A buyer asks the supplier for the new day.", task["why"])

	def test_the_new_day_reaches_everyone_who_waits(self):
		doc = self.ask(quantity=2)
		order = self.order(self.submit_request(doc))
		day = self.late_order(order)
		page = as_user(self.seller, guided.request, doc.name)
		self.assertIn(
			f"They were expected by {guided._date(day)}, and that day has passed.", page["next"]["why"]
		)
		self.assertTrue(page["next"]["who"].startswith("A buyer asks the supplier for the new day."))
		[row] = self.groups(self.buyer)["late"]["rows"]
		self.assertEqual(row["mark"], "A customer waits for this")
		[row] = self.groups(self.keeper)["receive"]["rows"]
		self.assertEqual(row["late"], f"Expected by {guided._date(day)}: that day has passed.")

		frappe.db.delete("Notification Log", {"document_name": doc.name})
		new = add_days(nowdate(), 6)
		said = as_user(self.buyer, late.new_day, order, new)["said"]
		words = f"The goods are expected by {guided._date(new)} now, not by {guided._date(day)}."
		self.assertTrue(said.startswith(words), said)
		self.assertIn("1 customer's request says so too.", said)
		order_doc = frappe.get_doc(PO, order)
		self.assertEqual(
			{getdate(order_doc.schedule_date), *(getdate(row.schedule_date) for row in order_doc.items)},
			{getdate(new)},
		)
		self.assertEqual((order_doc.docstatus, order_doc.items[0].qty), (1, 2))
		self.assertNotIn("late", self.groups(self.buyer))
		page = as_user(self.seller, guided.request, doc.name)
		self.assertIn(f"They are expected by {guided._date(new)}.", page["next"]["why"])
		self.assertTrue(any(note["text"].startswith(words) for note in page["happened"]), page["happened"])
		self.assertEqual(
			str(customer_requests._asked_for_by(self.again(doc).material_request, self.item, doc.warehouse)),
			str(getdate(new)),
		)

	def test_a_day_is_refused_with_words_when_it_cannot_be(self):
		order = self.plain_order(4)
		self.late_order(order)
		with self.assertRaisesRegex(frappe.ValidationError, "has passed. Choose today or a later day"):
			as_user(self.buyer, late.new_day, order, add_days(nowdate(), -1))
		with self.assertRaisesRegex(frappe.ValidationError, "Choose the day the supplier names"):
			as_user(self.buyer, late.new_day, order, "")
		for user in (self.keeper, self.seller):
			with self.assertRaises(frappe.PermissionError):
				as_user(user, late.new_day, order, add_days(nowdate(), 3))
		draft = self.plain_order(3, submit=False)
		with self.assertRaisesRegex(frappe.ValidationError, "No goods are still to come"):
			as_user(self.buyer, late.new_day, draft, add_days(nowdate(), 3))

	def test_a_part_that_came_keeps_its_day(self):
		order = frappe.get_doc(PO, self.plain_order(4))
		self.late_order(order.name)
		frappe.db.set_value("Purchase Order Item", order.items[0].name, "received_qty", 3)
		[row] = self.groups(self.buyer)["late"]["rows"]
		self.assertIn(f"1 {X} Claw Hammer", row["line"])
