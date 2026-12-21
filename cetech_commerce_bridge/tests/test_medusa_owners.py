# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Whose goods each Medusa product and order line is, beside the company that sells it (owners.py).

Frank, 21 Dec 2026: Matlao is one marketplace; one basket is one checkout whoever owns its goods, so
every product and every line names its owner. No store is reached: the stand-in Medusa answers.
"""

import frappe

from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.supply_orders import OWNER
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import ORDER, SECOND, SECOND_ABBR, OrderCase
from cetech_commerce_bridge.tests.test_medusa_products import ProductCase
from cetech_commerce_bridge.tests.test_order_tags import tag_fields


class TestProductOwners(ProductCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# Made once and committed before any test makes its own records (a commit in setUp would keep them).
		tag_fields()

	def test_a_product_names_the_business_that_owns_its_goods_beside_the_seller(self):
		self.product("mp_comb", "Wide Comb")
		frappe.db.set_value("Item", "MP_COMB", OWNER, SECOND)
		queue_products(self.connect_products(), commit=False)
		payload = frappe.parse_json(self.changes()[0].payload)
		metadata = payload["product"]["metadata"]
		# The shop still sells it; the goods are the second business's.
		self.assertEqual((metadata["company"], metadata["company_name"]), ("first", erp.COMPANY))
		self.assertEqual((metadata["owner"], metadata["owner_name"]), (SECOND_ABBR.lower(), SECOND))
		self.send_all()
		[made] = self.medusa.catalogue
		self.assertEqual(made["metadata"]["owner"], SECOND_ABBR.lower())
		[variant] = made["variants"]
		self.assertEqual(variant["metadata"]["owner"], SECOND_ABBR.lower())
		self.assertEqual(variant["metadata"]["owner_name"], SECOND)

	def test_goods_with_no_owner_are_the_seller_s_own(self):
		self.product("mp_brush", "Round Brush")
		queue_products(self.connect_products(), commit=False)
		metadata = frappe.parse_json(self.changes()[0].payload)["product"]["metadata"]
		self.assertEqual((metadata["owner"], metadata["owner_name"]), ("first", erp.COMPANY))


class TestOrderLineOwners(OrderCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# Made once and committed before any test makes its own records (a commit in setUp would keep them).
		tag_fields()

	def made(self, owner):
		record = self.order(paint=False)
		record["items"][0]["metadata"] = {"owner": owner, "owner_name": "Some business"}
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
		sales_order = frappe.db.get_value(ORDER, part.name, "sales_order")
		return frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Sales Order",
				"reference_name": sales_order,
				"comment_type": "Comment",
			},
			pluck="content",
		)

	def test_a_line_whose_owner_agrees_with_its_item_says_nothing(self):
		frappe.db.set_value("Item", self.drill, OWNER, SECOND)
		said = self.made(SECOND_ABBR.lower())
		self.assertFalse([words for words in said if "Owning business" in words])

	def test_the_seller_s_own_goods_agree_by_its_short_word(self):
		said = self.made("first")
		self.assertFalse([words for words in said if "Owning business" in words])

	def test_a_line_naming_another_owner_is_noted_and_the_item_is_followed(self):
		said = self.made(SECOND_ABBR.lower())
		[note] = [words for words in said if "Owning business" in words]
		self.assertIn(self.drill, note)
		self.assertIn("Settlement", note)
