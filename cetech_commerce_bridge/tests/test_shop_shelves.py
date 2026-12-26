# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A warehouse for goods that were turned down or are on the road is no shop shelf (shop_shelves.py).

The shop and the warehouses are made up. No store is reached.
"""

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_instance, make_system, make_user

from cetech_commerce_bridge import shop_shelves
from cetech_commerce_bridge.tests import erp

CONNECTION = "Bridge Store Connection"


class TestShopShelves(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		erp.test_company()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		system = make_system("shelf_shop", "Shelf Shop")
		self.store = make_instance(
			"shelf_store", "Shelf Store", system.name, base_url="https://shop.example.test"
		).name
		self.shelf = erp.warehouse("Shelf Front Shop")
		self.back = erp.warehouse("Shelf Stores")
		# As the suite's set-ups make them: one ticked as rejected, one of the type Transit, one plain.
		self.damaged = erp.warehouse("Shelf Damaged on Arrival")
		frappe.db.set_value("Warehouse", self.damaged, "is_rejected_warehouse", 1)
		self.road = erp.warehouse("Shelf In Transit")
		frappe.db.set_value("Warehouse", self.road, "warehouse_type", "Transit")
		self.to_check = erp.warehouse("Shelf Goods Received, To Check")
		self.manager = make_user("shelf.system@example.test", "System Manager")

	def save(self, doc):
		frappe.set_user(self.manager.name)
		try:
			return doc.save() if doc.get("creation") else doc.insert()
		finally:
			frappe.set_user("Administrator")

	def connection(self, **values):
		return self.save(
			frappe.get_doc(
				{
					"doctype": CONNECTION,
					"external_instance": self.store,
					"order_company": erp.COMPANY,
					**values,
				}
			)
		)

	def test_a_new_connection_cannot_take_orders_from_turned_down_goods(self):
		with self.assertRaises(frappe.ValidationError) as refused:
			self.connection(order_warehouse=self.damaged)
		said = str(refused.exception)
		self.assertIn("goods that were turned down", said)
		self.assertIn("Is Rejected Warehouse is ticked", said)
		self.assertIn("Warehouse for Order Lines", said)
		self.assertIn("Choose the shop or store the goods are sold from", said)
		self.assertFalse(frappe.db.exists(CONNECTION, {"external_instance": self.store}))

	def test_goods_on_the_road_are_not_shown_as_a_shop_s_stock(self):
		with self.assertRaises(frappe.ValidationError) as refused:
			self.connection(
				order_warehouse=self.shelf,
				stock_warehouses=[{"warehouse": self.shelf}, {"warehouse": self.road}],
			)
		said = str(refused.exception)
		self.assertIn("goods on the road", said)
		self.assertIn("Warehouse Type in ERPNext is Transit", said)
		self.assertIn("Warehouses Whose Stock the Store Shows", said)

	def test_a_shop_s_own_shelves_are_taken_as_before(self):
		doc = self.connection(
			order_warehouse=self.shelf, stock_warehouses=[{"warehouse": self.shelf}, {"warehouse": self.back}]
		)
		doc.order_warehouse = self.back
		self.save(doc)
		self.assertEqual(frappe.db.get_value(CONNECTION, doc.name, "order_warehouse"), self.back)
		self.assertIsNone(shop_shelves.why_no_shelf(self.shelf))
		self.assertIsNone(shop_shelves.why_no_shelf("No Such Warehouse"))

	def test_a_connection_that_names_one_already_is_never_held_up(self):
		doc = self.connection(order_warehouse=self.shelf, stock_warehouses=[{"warehouse": self.shelf}])
		# As a connection saved before this rule may stand.
		frappe.db.set_value(CONNECTION, doc.name, "order_warehouse", self.damaged)
		frappe.db.set_value("Bridge Stock Warehouse", doc.stock_warehouses[0].name, "warehouse", self.road)
		doc = frappe.get_doc(CONNECTION, doc.name)
		doc.keep_delivery_details = 1
		doc.append("stock_warehouses", {"warehouse": self.back})
		self.save(doc)
		doc = frappe.get_doc(CONNECTION, doc.name)
		self.assertEqual(doc.order_warehouse, self.damaged)
		self.assertEqual([row.warehouse for row in doc.stock_warehouses], [self.road, self.back])
		# Changing it to another such warehouse, or adding one, is refused; the shelf is taken.
		doc.order_warehouse = self.road
		with self.assertRaises(frappe.ValidationError):
			self.save(doc)
		doc = frappe.get_doc(CONNECTION, doc.name)
		doc.append("stock_warehouses", {"warehouse": self.damaged})
		with self.assertRaises(frappe.ValidationError):
			self.save(doc)
		doc = frappe.get_doc(CONNECTION, doc.name)
		doc.order_warehouse = self.shelf
		self.save(doc)
		self.assertEqual(frappe.db.get_value(CONNECTION, doc.name, "order_warehouse"), self.shelf)

	def test_a_warehouse_known_only_by_its_name_is_not_refused(self):
		"""Goods Received, To Check carries no sign in ERPNext, and a name is no rule."""
		doc = self.connection(order_warehouse=self.to_check, stock_warehouses=[{"warehouse": self.to_check}])
		self.assertEqual(doc.order_warehouse, self.to_check)
		self.assertIsNone(shop_shelves.why_no_shelf(self.to_check))
