# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Prices to the store: the normal price from one price list, sent like a product.

No store is reached: the stand-in store of the sender tests answers.
"""

import json

import frappe
from cetech_pim.tests.factories import make_item, make_mapping, make_sku, make_user
from frappe.utils import add_days, nowdate

from cetech_commerce_bridge.sending import CHANGE, REPLACED, WAITING
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests import test_sender as base
from cetech_commerce_bridge.woocommerce.prices import PRICE, queue_prices, send_prices_now, store_price

CONNECTION = "Bridge Store Connection"
MODEL = "PIM Product Model"


class PriceCase(base.SenderCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		erp.test_company()
		erp.selling_setup()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		self.connection = self.connect()
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.send_prices = 1
		doc.store_price_list = erp.PRICE_LIST
		doc.save(ignore_permissions=True)

	def simple(self, code, number):
		model = self.model(f"Price {code}")
		item = make_item(code.upper(), item_name=code).name
		make_sku(model.name, item)
		make_mapping(self.store.name, MODEL, model.name, str(number), entity_type="product")
		return model.name, item

	def price(self, item, rate, **values):
		doc = frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item,
				"price_list": values.pop("price_list", erp.PRICE_LIST),
				"price_list_rate": rate,
				**values,
			}
		)
		doc.insert(ignore_permissions=True)
		return doc

	def price_changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": PRICE},
			fields=["name", "status", "business_key", "payload"],
			order_by="creation asc",
		)


class TestThePrice(PriceCase):
	def test_the_price_in_the_list_for_everyone_valid_today(self):
		_model, item = self.simple("prc-a", 901)
		self.assertIsNone(store_price(item, erp.PRICE_LIST))
		self.price(item, 12.5)
		self.assertEqual(store_price(item, erp.PRICE_LIST), "12.50")
		self.assertEqual(store_price(item, erp.PRICE_LIST, pack=50), "625.00")

	def test_a_customers_own_price_or_one_not_valid_today_is_not_the_stores(self):
		_model, item = self.simple("prc-b", 902)
		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "Price Test Customer",
				"customer_group": "_Bridge Customers",
				"territory": "_Bridge Territory",
			}
		).insert(ignore_permissions=True)
		self.price(item, 5, customer=customer.name)
		self.price(item, 7, valid_from=add_days(nowdate(), 10))
		self.assertIsNone(store_price(item, erp.PRICE_LIST))

	def test_nought_is_never_a_price(self):
		_model, item = self.simple("prc-c", 903)
		self.price(item, 0)
		self.assertIsNone(store_price(item, erp.PRICE_LIST))


class TestPricesOnTheList(PriceCase):
	def test_a_price_goes_on_the_list_once_and_again_only_when_it_changes(self):
		_model, item = self.simple("prc-d", 904)
		price = self.price(item, 20)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual((counts["products"], counts["listed"]), (1, 1))
		payload = json.loads(self.price_changes()[0].payload)
		self.assertEqual((payload["path"], payload["regular_price"]), ("products/904", "20.00"))
		self.assertEqual(queue_prices(self.store.name, commit=False)["unchanged"], 1)
		price.price_list_rate = 22
		price.save(ignore_permissions=True)
		queue_prices(self.store.name, commit=False)
		self.assertEqual([row.status for row in self.price_changes()], [REPLACED, WAITING])
		self.assertIn(
			"1 prices put on the send list",
			frappe.db.get_value(CONNECTION, self.connection, "last_prices_note"),
		)

	def test_a_product_with_no_price_gets_nothing(self):
		self.simple("prc-e", 905)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual((counts["no_price"], counts["listed"]), (1, 0))
		self.assertEqual(self.price_changes(), [])

	def test_a_price_list_in_another_currency_gives_no_price(self):
		_model, item = self.simple("prc-f", 907)
		self.price(item, 20)
		frappe.db.set_value(CONNECTION, self.connection, "store_currency", "XOF")
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual(counts["listed"], 0)
		self.assertIn("XOF", frappe.db.get_value(CONNECTION, self.connection, "last_prices_note"))

	def test_send_prices_needs_a_selling_price_list(self):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.store_price_list = None
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)


class TestSendingPrices(PriceCase):
	def test_the_store_is_told_the_normal_price_and_nothing_else(self):
		_model, item = self.simple("prc-g", 908)
		self.shop.add(id=908, name="Price G", sku="PRC-G", regular_price="18.00", sale_price="15.00")
		self.price(item, 19.99)
		queue_prices(self.store.name, commit=False)
		name = self.price_changes()[0].name
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.shop.writes, [("PUT", "products/908", {"regular_price": "19.99"})])
		self.assertEqual(self.shop.products[908]["sale_price"], "15.00")
		self.assertEqual(self.shop.products[908]["status"], "publish")
		self.assertIn("19.99", self.attempt(name).error_message)

	def test_an_empty_or_nought_price_is_refused_before_anything_goes(self):
		self.shop.add(id=909, name="Price H", sku="PRC-H", regular_price="18.00")
		for bad in ("", "0", "0.00", "-5", "12.345", "twelve"):
			name = enqueue_change(
				external_instance=self.store.name,
				operation=PRICE,
				business_key=f"price:product:909:{bad}",
				payload={"path": "products/909", "regular_price": bad},
				title="Bad price",
			)["name"]
			self.assertEqual(process_change(name, commit=False), "refused")
			self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "bad_price")
		self.assertEqual(self.shop.writes, [])

	def test_prices_are_held_like_a_product_when_sending_is_not_allowed(self):
		_model, item = self.simple("prc-i", 910)
		frappe.db.set_value(CONNECTION, self.connection, "sending_allowed", 0)
		self.price(item, 3)
		queue_prices(self.store.name, commit=False)
		self.assertEqual(process_change(self.price_changes()[0].name, commit=False), "held")
		self.assertEqual(self.shop.writes, [])

	def test_only_a_manager_may_ask_for_the_prices_now(self):
		editor = make_user("price.editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			send_prices_now(self.store.name)
