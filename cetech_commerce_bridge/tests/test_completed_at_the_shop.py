# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order whose goods have all gone while the shop still calls it Processing (guided/completed.py).

Found in the role-played business day before the staff test: delivered, paid and invoiced, the order's page
said "Nothing more needs doing", and somebody still had to set the order to Completed at the shop.
"""

import frappe

from cetech_commerce_bridge.guided import completed
from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.tests.test_collection import FLAT_RATE, as_user
from cetech_commerce_bridge.tests.test_guided_invoices import INVOICE, InvoicesCase, submit
from cetech_commerce_bridge.tests.test_orders import CONNECTION
from cetech_commerce_bridge.woocommerce.orders import ORDER

SET_IT = "Set it to Completed at the shop"


class TestCompletedAtTheShop(InvoicesCase):
	def says(self, number, **values):
		"""What sales staff read about the shop on the order's page: the card that says it, or None."""
		if values:
			frappe.db.set_value(ORDER, self.name(number), values)
		found = self.path(number)
		return next(
			(
				card
				for card in (found["next"], *found["also"])
				if "its status to Completed" in (card["why"] or "")
			),
			None,
		)

	def test_it_stands_beside_what_is_open_and_leads_once_nothing_else_is(self):
		note = self.sent(8301, paid=True)
		# The invoice is still to come: accounts do that, and nobody asks them about the shop.
		beside = self.says(8301)
		self.assertEqual(beside["title"], SET_IT)
		self.assertIn('the shop still says "Processing"', beside["why"])
		self.assertIn("Somebody with a login at the shop does this.", beside["why"])
		self.assertEqual([button["action"] for button in beside["buttons"]], ["shop"])
		self.assertIn("&action=edit", beside["buttons"][0]["url"])
		self.assertNotIn(SET_IT, [card["title"] for card in self.path(8301, self.accounts)["also"]])

		as_user(self.accounts, submit, INVOICE, self.written(note.name, book=False).name)
		found = self.path(8301)
		self.assertEqual(
			(found["also"], found["next"]["title"], found["next"]["tone"]), ([], "Sent out", "blue")
		)
		self.assertEqual(found["next"]["buttons"][0]["label"], "Open this order in the shop")
		# It is no work of a list in ERPNext: whoever works through one is led on to its next row.
		self.assertEqual(found["next"]["work"], completed.AT_THE_SHOP)
		# The storekeeper reads it over the Delivery Note, where the last press was.
		keeper = self.on_form(self.keeper, "Delivery Note", note.name)
		self.assertIn("its status to Completed", keeper["next"]["why"])
		# The shop's own word ends it.
		frappe.db.set_value(ORDER, self.name(8301), "store_status", "completed")
		self.assertEqual(self.path(8301)["next"]["why"], "Nothing more needs doing.")

	def test_it_is_not_said_where_nobody_has_to_do_it(self):
		sales_order = self.pick_up(8302, shipping_lines=FLAT_RATE)
		self.assertIsNone(self.says(8302))
		self.deliver(sales_order)
		self.assertTrue(self.says(8302))
		paid = frappe.db.get_value(ORDER, self.name(8302), "date_paid")
		# Cash on delivery that nobody has marked as paid, an order the shop took back, and any other word
		# of the shop's or of a plugin's.
		self.assertIsNone(self.says(8302, date_paid=None))
		self.assertIsNone(self.says(8302, date_paid=paid, store_status="cancelled"))
		self.assertIsNone(self.says(8302, store_status="out-for-delivery"))
		self.assertIn('"On hold"', self.says(8302, store_status="on-hold")["why"])
		# A shop that is told by itself.
		frappe.db.set_value(CONNECTION, self.connection, "tell_store_completed", 1)
		self.assertIsNone(self.says(8302))

	def test_goods_that_are_on_their_way_are_not_called_finished(self):
		self.deliver(self.pick_up(8303, shipping_lines=FLAT_RATE))
		order = self.kept(8303)
		facts = guided._facts(order)
		self.assertTrue(completed.waits(order, facts, None))
		self.assertFalse(completed.waits(order, facts, frappe._dict(words="with the rider", here=False)))
