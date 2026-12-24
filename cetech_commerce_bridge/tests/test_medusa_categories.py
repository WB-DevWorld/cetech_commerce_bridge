# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The PIM's categories at a Medusa store (medusa/categories.py). A stand-in answers as Medusa 2.24 does."""

from unittest.mock import patch

import frappe
from cetech_pim.publication.snapshots import prepare_publication_snapshot

from cetech_commerce_bridge.medusa.categories import MAIN_CATEGORY
from cetech_commerce_bridge.medusa.client import CATEGORY_FIELDS, MedusaWriter
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.sending import SENT
from cetech_commerce_bridge.tests.test_medusa import Answer
from cetech_commerce_bridge.tests.test_medusa_products import ProductCase, StandInWithProducts


class CategoryCase(ProductCase):
	def setUp(self):
		super().setUp()
		self.shelves = []
		self.closed = False
		standard = StandInWithProducts._products

		def answer(medusa, method, path, params, body):
			if not path.startswith("product-categories"):
				return standard(medusa, method, path, params, body)
			return self.shelf(medusa, method, path, params, body)

		self.medusa._products = answer.__get__(self.medusa)

	def shelf(self, medusa, method, path, params, body):
		if self.closed:
			return Answer(403, {"type": "not_allowed"})
		if method == "GET":
			field = "external_id" if "external_id" in params else "handle"
			rows = [row for row in self.shelves if row.get(field) == params[field]]
			return medusa._page("product_categories", rows, params)
		if path == "product-categories":
			if any(row["handle"] == body["handle"] for row in self.shelves):
				return Answer(400, {"type": "invalid_data"})
			row = {"id": medusa.number("pcat_A"), "parent_category_id": None, **body}
			self.shelves.append(row)
		else:
			row = next(row for row in self.shelves if row["id"] == path.split("/")[1])
			row.update(body)
		return Answer(200, {"product_category": row})

	def in_a_tree(self, code):
		"""An approved product in Tools, under the heading Building."""
		top = frappe.get_doc(
			{
				"doctype": "PIM Category",
				"category_code": f"{code}_top",
				"category_name": "Building",
				"is_group": 1,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		category = frappe.get_doc(
			{
				"doctype": "PIM Category",
				"category_code": f"{code}_cat",
				"category_name": "Tools",
				"parent_pim_category": top.name,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		with patch("cetech_commerce_bridge.tests.test_medusa_products.make_category", return_value=category):
			_model, [self.listing] = self.product(code, "Hammer")
		return top, category

	def sent(self, connection, **which):
		counts = queue_products(connection, commit=False, **which)
		self.send_all()
		return counts

	def statuses(self):
		return {change.status for change in self.changes()}


class TestCategoriesToMedusa(CategoryCase):
	def test_off_nothing_about_categories_is_sent_or_asked(self):
		self.in_a_tree("ct_off")
		self.sent(self.connect_products())
		payload = self.changes()[0].payload
		self.assertNotIn('"categories"', payload)
		self.assertNotIn(MAIN_CATEGORY, payload)
		self.assertFalse([call for call in self.medusa.calls if "product-categories" in call[1]])

	def test_on_the_tree_is_made_from_the_top_and_the_product_put_in_its_own(self):
		top, category = self.in_a_tree("ct_on")
		self.sent(self.connect_products(send_categories=1))
		self.assertEqual(self.statuses(), {SENT}, self.said())
		building, tools = self.shelves
		self.assertEqual((building["name"], building["external_id"]), ("Building", top.category_code))
		self.assertEqual((tools["name"], tools["parent_category_id"]), ("Tools", building["id"]))
		self.assertEqual((tools["handle"], tools["is_active"]), ("tools", True))
		[made] = self.medusa.catalogue
		self.assertEqual(made["categories"], [{"id": tools["id"]}])
		self.assertEqual(made["metadata"][MAIN_CATEGORY], category.category_code)

	def test_sent_again_nothing_is_made_twice_and_nothing_is_written_to_them(self):
		self.in_a_tree("ct_again")
		connection = self.connect_products(send_categories=1)
		self.sent(connection)
		self.medusa.calls.clear()
		self.sent(connection, again=True)
		self.assertEqual(len(self.shelves), 2)
		self.assertFalse(
			[call for call in self.medusa.calls if call[0] == "POST" and "product-categories" in call[1]]
		)

	def test_a_new_name_reaches_the_store_and_the_web_path_and_hiding_stay(self):
		_top, category = self.in_a_tree("ct_name")
		connection = self.connect_products(send_categories=1)
		self.sent(connection)
		self.shelves[1]["is_active"] = False
		frappe.db.set_value("PIM Category", category.name, "category_name", "Hand Tools")
		prepare_publication_snapshot(self.listing.name)
		self.sent(connection)
		self.assertEqual(self.statuses(), {SENT}, self.said())
		tools = self.shelves[1]
		self.assertEqual((tools["name"], tools["handle"], tools["is_active"]), ("Hand Tools", "tools", False))

	def test_a_web_path_another_category_has_gets_the_code_added(self):
		self.shelves.append(
			{
				"id": "pcat_OTHER",
				"name": "Tools",
				"handle": "tools",
				"external_id": "other_tools",
				"parent_category_id": None,
			}
		)
		self.in_a_tree("ct_path")
		self.sent(self.connect_products(send_categories=1))
		self.assertEqual(self.statuses(), {SENT}, self.said())
		self.assertEqual(self.shelves[-1]["handle"], "tools-ct-path-cat")
		self.assertEqual(self.shelves[0]["external_id"], "other_tools")

	def test_one_made_by_hand_at_the_same_place_is_taken_over(self):
		self.shelves.append(
			{"id": "pcat_HAND", "name": "Building", "handle": "building", "parent_category_id": None}
		)
		top, _category = self.in_a_tree("ct_hand")
		self.sent(self.connect_products(send_categories=1))
		self.assertEqual(len(self.shelves), 2)
		self.assertEqual(self.shelves[0]["external_id"], top.category_code)

	def test_a_store_that_keeps_categories_closed_still_gets_the_product(self):
		self.in_a_tree("ct_closed")
		self.closed = True
		self.sent(self.connect_products(send_categories=1))
		self.assertEqual(self.statuses(), {SENT}, self.said())
		self.assertNotIn("categories", self.medusa.catalogue[0])
		self.assertIn("categories were not sent", str(self.said()))

	def test_a_product_in_no_category_any_more_leaves_its_own(self):
		self.in_a_tree("ct_none")
		connection = self.connect_products(send_categories=1)
		self.sent(connection)
		with patch("cetech_commerce_bridge.medusa.products.categories_of", return_value=None):
			self.sent(connection)
		self.assertEqual(self.medusa.catalogue[0]["categories"], [])

	def test_a_change_of_a_category_never_says_whether_customers_see_it(self):
		self.assertNotIn("is_active", CATEGORY_FIELDS)
		connection = self.connect_products(send_categories=1)
		writer = MedusaWriter(connection)
		with self.assertRaises(ValueError):
			writer.save_category("pcat_A1", {"is_active": False})
		with self.assertRaises(ValueError):
			writer.save_category("pcat_A1/products", {"name": "Tools"})
