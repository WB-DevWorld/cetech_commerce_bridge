# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Two people press the same row of a list, the second from a page that is out of date (guided/once.py)."""

import frappe
from cetech_pim.tests.factories import make_item, make_user
from frappe.utils import flt

from cetech_commerce_bridge.guided import once
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase, submit
from cetech_commerce_bridge.tests.test_guided_requests import PathCase
from cetech_commerce_bridge.tests.test_simple import as_user

DONE = "Somebody has done it since"


class TestBuyingAndReceiving(PathCase):
	def test_the_same_goods_are_ordered_once(self):
		request = self.submit_request(self.ask(quantity=4))
		order = self.order(request, submit=False)
		other = as_user(self.manager, once.order, request)
		self.assertEqual((other.name, other.docstatus), (order, 0))
		as_user(self.buyer, frappe.get_doc("Purchase Order", order).submit)
		with self.assertRaisesRegex(frappe.ValidationError, DONE):
			as_user(self.manager, once.order, request)

	def test_a_draft_for_one_supplier_leaves_the_rest_to_be_ordered(self):
		request = self.submit_request(self.ask(quantity=4))
		row = frappe.get_doc("Material Request", request).items[0]
		order = frappe.get_doc("Purchase Order", self.order(request, submit=False))
		self.assertEqual(once.order_begun(request).name, order.name)
		# The Material Request asks for something else too, which nobody has ordered.
		rest = frappe.copy_doc(row)
		rest.update({"parent": request, "item_code": make_item("ask_path_rest"), "idx": 2, "ordered_qty": 0})
		rest.db_insert()
		self.assertIsNone(as_user(self.buyer, once.order_begun, request))

	def test_the_same_goods_are_received_once(self):
		order = self.order(self.submit_request(self.ask(quantity=4)))
		first = as_user(self.keeper, once.receive, order)
		self.assertTrue(first.is_new())
		self.assertEqual(flt(first.items[0].qty), 4)
		receipt = self.receipt(order)
		self.assertEqual(as_user(self.keeper, once.receive, order).name, receipt)
		as_user(self.keeper, frappe.get_doc("Purchase Receipt", receipt).submit)
		# ERPNext opened a receipt with no goods on it.
		with self.assertRaisesRegex(frappe.ValidationError, DONE):
			as_user(self.keeper, once.receive, order)
		with self.assertRaises(frappe.PermissionError):
			as_user(make_user("ask.path.editor@example.test", "PIM Editor"), once.receive, order)


class TestPacking(GuidedCase):
	def test_the_same_goods_are_packed_and_booked_back_once(self):
		draft = self.kept_order(8301)
		submit("Sales Order", draft.name)
		self.assertTrue(as_user(self.keeper, once.pack, draft.name).is_new())
		note = self.draft_note(draft)
		self.assertEqual(as_user(self.keeper, once.pack, draft.name).name, note.name)
		as_user(self.keeper, submit, "Delivery Note", note.name)
		with self.assertRaisesRegex(frappe.ValidationError, DONE):
			as_user(self.keeper, once.pack, draft.name)

		back = as_user(self.keeper, once.goods_back, note.name)
		self.assertTrue(back.is_new() and back.is_return)
		as_user(self.keeper, back.insert)
		self.assertEqual(as_user(self.keeper, once.goods_back, note.name).name, back.name)
