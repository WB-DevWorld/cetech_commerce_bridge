# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods a customer brought back are not packed a second time by mistake (guided/came_back.py).

ERPNext calls the Sales Order "To Deliver" again once a return is booked. These tests hold that the
order leaves the lists of what is to be packed and collected, that whoever may close the Sales Order
is asked what happens, and what each answer does. Orders, Delivery Notes and invoices are ERPNext's own.
"""

from unittest.mock import patch

import frappe
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice, make_sales_return

from cetech_commerce_bridge import collection, simple
from cetech_commerce_bridge.dispatch import board
from cetech_commerce_bridge.guided import came_back
from cetech_commerce_bridge.tests.test_collection import FLAT_RATE, as_user
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase, submit


class TestGoodsThatCameBack(GuidedCase):
	def bring_back(self, note, pieces=None):
		"""The customer's goods are booked back into stock with ERPNext's own return."""

		def book():
			back = make_sales_return(note.name)
			if pieces:
				back.items[0].qty = -pieces
			back.insert()
			return submit("Delivery Note", back.name)

		return as_user(self.keeper, book)

	def invoice(self, note):
		invoice = make_sales_invoice(note.name)
		invoice.insert(ignore_permissions=True)
		invoice.submit()
		return invoice

	def groups(self, user):
		return {
			group["key"]: [row.get("number") or row["name"] for row in group["rows"]]
			for group in as_user(user, simple.home)["groups"]
		}

	def test_it_waits_for_whoever_sells_and_not_on_the_packing_list(self):
		sales_order = self.pick_up(8101, shipping_lines=FLAT_RATE)
		self.assertIn(sales_order.name, self.groups(self.keeper)["pack"])
		note = self.deliver(sales_order)
		self.bring_back(note, 1)
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order.name, "per_delivered"), 75)
		self.assertNotIn(sales_order.name, self.groups(self.keeper).get("pack", []))
		lists = self.groups(self.sales)
		self.assertIn("8101", lists["back"])
		self.assertNotIn("8101", lists.get("deliver", []))
		rows = as_user(self.sales, simple.orders, "back")["rows"]
		self.assertEqual(
			[row["todo"]["words"] for row in rows if row["number"] == "8101"],
			["Say whether it is sent again"],
		)

		# What the customer kept is not invoiced yet, and ERPNext takes no invoice once the order is closed.
		found = self.path(8101)
		self.assertEqual(found["next"]["title"], "Say whether it is sent again")
		self.assertIn("1 x ", found["next"]["why"])
		self.assertIn("Accounts first book the invoice", found["next"]["who"])
		self.assertEqual([button["label"] for button in found["next"]["buttons"]], ["Send it again"])
		self.assertTrue(self.first(found)["minor"])
		self.assertEqual(found["queue"]["key"], "back")
		steps = self.steps(found)
		self.assertEqual(steps["packed"]["state"], "done")
		self.assertEqual(steps["sent"]["note"], "Waiting: for its invoice, by accounts")
		self.invoice(note)

		found = self.path(8101)
		self.assertEqual(
			[(button["action"], button["label"]) for button in found["next"]["buttons"]],
			[("nothing_more", "Nothing more is sent"), ("make_note", "Send it again")],
		)
		self.assertEqual(self.steps(found)["sent"]["state"], "here")
		self.assertIn("it came back on", self.steps(found)["sent"]["note"])
		# A storekeeper is told who says it, and may not close the Sales Order.
		waits = self.on_form(self.keeper, "Sales Order", sales_order.name)
		self.assertEqual([button["label"] for button in waits["next"]["buttons"]], ["Send it again"])
		self.assertIn("Sales User", waits["next"]["who"])
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, came_back.nothing_more, sales_order.name, "No")
		with self.assertRaises(frappe.ValidationError):
			as_user(self.sales, came_back.nothing_more, sales_order.name, "  ")

		as_user(self.sales, came_back.nothing_more, sales_order.name, "She gets the money for <b>one</b>")
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order.name, "status"), "Closed")
		found = self.path(8101)
		self.assertEqual((found["next"]["title"], found["next"]["tone"]), ("Nothing more is sent", "green"))
		self.assertTrue(all(button.get("minor") for button in found["next"]["buttons"]))
		# Only the money for what she kept is still to come: nobody has paid that invoice.
		self.assertEqual({state for _key, state in self.states(found)[:-1]}, {"done"})
		self.assertEqual(self.steps(found)["invoiced"]["note"], "Waiting: for its money")
		self.assertIn("is not sent again", self.steps(found)["sent"]["note"])
		self.assertTrue(any("She gets the money for" in line for line in found["did"]), found["did"])
		for user in (self.keeper, self.sales):
			for key, rows in self.groups(user).items():
				self.assertFalse({"8101", sales_order.name} & set(rows), key)

	def test_all_of_it_back_and_nothing_invoiced_can_be_closed_at_once(self):
		sales_order = self.pick_up(8102, shipping_lines=FLAT_RATE)
		note = self.deliver(sales_order)
		# Where the Dispatch Board is on, the parcel waits there until its goods are back, and not after.
		with patch.object(board, "follows", return_value=True):
			self.assertEqual(self.steps(self.path(8102))["arrived"]["state"], "waiting")
			self.bring_back(note)
			self.assertNotIn("arrived", self.steps(self.path(8102)))
		found = self.path(8102)
		self.assertEqual(self.first(found)["action"], "nothing_more")
		self.assertIn("4 x ", found["next"]["why"])
		as_user(self.sales, came_back.nothing_more, sales_order.name, "All of it is refunded")
		self.assertEqual(self.path(8102)["next"]["title"], "Nothing more is sent")
		# Said twice, or for an order that nothing came back of: refused, and nothing changes.
		with self.assertRaises(frappe.ValidationError):
			as_user(self.sales, came_back.nothing_more, sales_order.name, "Again")
		# Opened again on the Sales Order, it is asked again.
		frappe.get_doc("Sales Order", sales_order.name).update_status("Draft")
		self.assertEqual(self.path(8102)["next"]["title"], "Say whether it is sent again")

	def test_sent_again_it_goes_its_usual_way(self):
		sales_order = self.pick_up(8103, shipping_lines=FLAT_RATE)
		self.bring_back(self.deliver(sales_order), 1)
		draft = self.draft_note(sales_order)
		self.assertEqual(draft.items[0].qty, 1)
		self.assertIn(draft.name, self.groups(self.keeper)["hand"])
		self.assertNotIn("back", self.groups(self.sales))
		self.assertEqual(self.first(self.path(8103))["label"], "Send it out")
		as_user(self.keeper, submit, "Delivery Note", draft.name)
		self.assertEqual(self.path(8103)["next"]["title"], "Sent out")

	def test_an_order_of_which_something_never_left_goes_on_being_packed(self):
		sales_order = self.pick_up(8104, shipping_lines=FLAT_RATE)
		part = self.draft_note(sales_order)
		part.items[0].qty = 2
		part.save(ignore_permissions=True)
		as_user(self.keeper, submit, "Delivery Note", part.name)
		self.bring_back(part, 1)
		self.assertEqual(came_back.pieces([sales_order.name]), {})
		self.assertIn(sales_order.name, self.groups(self.keeper)["pack"])
		self.assertEqual(self.path(8104)["next"]["title"], "Deliver the rest")

	def test_one_that_was_collected_and_brought_back_does_not_wait_for_the_customer(self):
		sales_order = self.pick_up(8105)
		self.press(8105)
		self.assertIn(self.name(8105), [row.name for row in collection.waiting()])
		self.bring_back(self.deliver(sales_order))
		self.assertNotIn(self.name(8105), [row.name for row in collection.waiting()])
		found = self.path(8105)
		self.assertEqual(found["next"]["title"], "Say whether it is sent again")
		self.assertEqual(found["queue"]["key"], "back")
		self.assertIn("it came back on", self.steps(found)["handed_over"]["note"])
