# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A page asks the same small question once, and only while it is put together (one_page.py)."""

import frappe
from cetech_pim.tests.base import PIMTestCase

from cetech_commerce_bridge.one_page import once_a_page, one_page


class TestOnePage(PIMTestCase):
	def setUp(self):
		super().setUp()
		self.asked = []

		@once_a_page
		def goods_of(shelf, also=None):
			"""What stands on a shelf."""
			self.asked.append((shelf, also))
			return [shelf, len(self.asked)]

		self.goods_of = goods_of

	def test_the_same_question_is_asked_once_and_another_one_afresh(self):
		with one_page():
			self.assertEqual(self.goods_of("A"), ["A", 1])
			self.assertEqual(self.goods_of("A"), ["A", 1])
			self.assertEqual(self.goods_of("B"), ["B", 2])
			self.assertEqual(self.goods_of("A", also="C"), ["A", 3])
		self.assertEqual(len(self.asked), 3)

	def test_outside_of_a_page_and_on_the_next_one_it_is_asked_again(self):
		self.goods_of("A")
		self.goods_of("A")
		for _page in range(2):
			with one_page():
				self.goods_of("A")
		self.assertEqual(len(self.asked), 4)

	def test_a_page_inside_a_page_is_the_same_page(self):
		with one_page():
			self.goods_of("A")
			with one_page():
				self.goods_of("A")
			self.goods_of("A")
		self.assertEqual(len(self.asked), 1)

	def test_an_error_ends_the_page(self):
		with self.assertRaises(ValueError), one_page():
			self.goods_of("A")
			raise ValueError
		self.goods_of("A")
		self.assertEqual(len(self.asked), 2)

	def test_each_person_gets_their_own_answer_and_a_list_they_may_change(self):
		with one_page():
			self.goods_of("A").append("changed")
			self.assertEqual(self.goods_of("A"), ["A", 1])
			frappe.set_user("Guest")
			try:
				self.assertEqual(self.goods_of("A"), ["A", 2])
			finally:
				frappe.set_user("Administrator")

	def test_the_function_keeps_its_name_and_words(self):
		self.assertEqual(self.goods_of.__name__, "goods_of")
		self.assertEqual(self.goods_of.__doc__, "What stands on a shelf.")
