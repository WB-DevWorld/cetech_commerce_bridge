# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Stock to the store: what may be sold, worked out from ERPNext, and sent like a product.

No store is reached: the stand-in store of the sender tests answers.
"""

import json

import frappe
from cetech_pim.tests.factories import make_item, make_mapping, make_offer, make_sku, make_user

from cetech_commerce_bridge.sending import CHANGE, REPLACED, WAITING
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests import test_sender as base
from cetech_commerce_bridge.woocommerce.stock import STOCK, may_be_sold, queue_stock, send_stock_now

CONNECTION = "Bridge Store Connection"
MODEL = "PIM Product Model"


class StockCase(base.SenderCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# The company and its chart of accounts take seconds to make: made once, and kept.
		erp.test_company()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		self.main = erp.warehouse("Bridge Main")
		self.shop_floor = erp.warehouse("Bridge Shop Floor")
		self.elsewhere = erp.warehouse("Bridge Elsewhere")
		self.connection = self.connect()
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.send_stock = 1
		doc.set("stock_warehouses", [{"warehouse": self.main}, {"warehouse": self.shop_floor}])
		doc.save(ignore_permissions=True)

	def simple(self, code, number):
		"""A PIM product with one SKU, which the store has as product `number`."""
		model = self.model(f"Stock {code}")
		item = make_item(code.upper(), item_name=code).name
		make_sku(model.name, item)
		make_mapping(self.store.name, MODEL, model.name, str(number), entity_type="product")
		return model.name, item

	def stock_changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": STOCK},
			fields=["name", "status", "business_key", "payload"],
			order_by="creation asc",
		)


class TestWhatMayBeSold(StockCase):
	def test_on_hand_less_reserved_in_the_chosen_warehouses_in_whole_packs(self):
		_model, item = self.simple("stk-a", 701)
		erp.stock(item, self.main, 100, reserved=20)
		erp.stock(item, self.shop_floor, 45)
		erp.stock(item, self.elsewhere, 1000)
		self.assertEqual(may_be_sold(item, [self.main, self.shop_floor]), 125)
		self.assertEqual(may_be_sold(item, [self.main, self.shop_floor], pack=50), 2)
		erp.stock(item, self.main, 10, reserved=80)
		self.assertEqual(may_be_sold(item, [self.main]), 0)


class TestStockFigures(StockCase):
	def test_a_figure_goes_on_the_list_once_and_again_only_when_it_changes(self):
		_model, item = self.simple("stk-b", 702)
		erp.stock(item, self.main, 7)
		counts = queue_stock(self.store.name, commit=False)
		self.assertEqual((counts["products"], counts["listed"]), (1, 1))
		first = self.stock_changes()
		self.assertEqual(json.loads(first[0].payload)["stock_quantity"], 7)
		self.assertEqual(json.loads(first[0].payload)["path"], "products/702")
		self.assertEqual(queue_stock(self.store.name, commit=False)["unchanged"], 1)
		erp.stock(item, self.main, 4)
		queue_stock(self.store.name, commit=False)
		rows = self.stock_changes()
		self.assertEqual([row.status for row in rows], [REPLACED, WAITING])
		erp.stock(item, self.main, 7)
		queue_stock(self.store.name, commit=False)
		self.assertEqual(json.loads(self.stock_changes()[-1].payload)["stock_quantity"], 7)
		self.assertIn(
			"1 products the store has", frappe.db.get_value(CONNECTION, self.connection, "last_stock_note")
		)

	def test_a_choice_goes_under_its_main_product_and_a_product_with_choices_gets_none(self):
		model = self.model("Stock Paint")
		red = make_item("STK-RED", item_name="Red").name
		blue = make_item("STK-BLUE", item_name="Blue").name
		red_sku = make_sku(model.name, red, variant_label="Red").name
		make_sku(model.name, blue, variant_label="Blue")
		make_mapping(self.store.name, MODEL, model.name, "800", entity_type="product")
		make_mapping(self.store.name, "PIM SKU", red_sku, "801", entity_type="variation")
		erp.stock(red, self.main, 3)
		queue_stock(self.store.name, commit=False)
		rows = self.stock_changes()
		self.assertEqual(len(rows), 1)
		self.assertEqual(json.loads(rows[0].payload)["path"], "products/800/variations/801")

	def test_a_product_with_only_one_choice_at_the_store_gets_no_figure_of_its_own(self):
		model = self.model("Stock Lone Paint")
		red = make_item("STK-LONE-RED", item_name="Lone Red").name
		red_sku = make_sku(model.name, red, variant_label="Red").name
		make_mapping(self.store.name, MODEL, model.name, "810", entity_type="product")
		make_mapping(self.store.name, "PIM SKU", red_sku, "811", entity_type="variation")
		erp.stock(red, self.main, 6)
		counts = queue_stock(self.store.name, commit=False)
		rows = self.stock_changes()
		self.assertEqual([json.loads(row.payload)["path"] for row in rows], ["products/810/variations/811"])
		self.assertEqual(counts["products"], 1)

	def test_a_box_offer_counts_whole_boxes(self):
		model = self.model("Stock Screws")
		item = make_item("STK-SCREW", item_name="Screw").name
		sku = make_sku(model.name, item).name
		make_offer("stk-screw-box", sku, "Box of 50", quantity=50)
		self.assertEqual(may_be_sold(item, [self.main], pack=50), 0)
		erp.stock(item, self.main, 120)
		self.assertEqual(may_be_sold(item, [self.main], pack=50), 2)

	def test_without_warehouses_nothing_is_worked_out(self):
		self.simple("stk-c", 703)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.set("stock_warehouses", [])
		doc.save(ignore_permissions=True)
		self.assertEqual(queue_stock(self.store.name, commit=False)["products"], 0)
		self.assertEqual(self.stock_changes(), [])
		self.assertIn("No warehouse", frappe.db.get_value(CONNECTION, self.connection, "last_stock_note"))


class TestSendingStock(StockCase):
	def test_the_store_is_told_the_figure_and_nothing_else(self):
		_model, item = self.simple("stk-d", 704)
		self.shop.add(id=704, name="Stock D", sku="STK-D")
		erp.stock(item, self.main, 9)
		queue_stock(self.store.name, commit=False)
		name = self.stock_changes()[0].name
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(
			self.shop.writes, [("PUT", "products/704", {"manage_stock": True, "stock_quantity": 9})]
		)
		self.assertEqual(self.shop.products[704]["status"], "publish")
		self.assertIn("shows 9", self.attempt(name).error_message)

	def test_a_product_gone_from_the_store_stops_for_a_person(self):
		_model, item = self.simple("stk-e", 705)
		erp.stock(item, self.main, 2)
		queue_stock(self.store.name, commit=False)
		name = self.stock_changes()[0].name
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "not_at_store")

	def test_stock_is_held_like_a_product_when_sending_is_not_allowed(self):
		_model, item = self.simple("stk-f", 706)
		frappe.db.set_value(CONNECTION, self.connection, "sending_allowed", 0)
		erp.stock(item, self.main, 2)
		queue_stock(self.store.name, commit=False)
		name = self.stock_changes()[0].name
		self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual(self.shop.writes, [])

	def test_only_a_manager_may_ask_for_the_figures_now(self):
		editor = make_user("stock.editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			send_stock_now(self.store.name)
