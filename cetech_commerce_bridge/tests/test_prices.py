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


SALE_LIST = "_Bridge Test Sale"


class SaleCase(PriceCase):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Price List", SALE_LIST):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": SALE_LIST,
					"selling": 1,
					"currency": erp.currency(),
				}
			).insert(ignore_permissions=True)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.sale_price_list = SALE_LIST
		doc.save(ignore_permissions=True)

	def sale_changes(self):
		from cetech_commerce_bridge.woocommerce.prices import SALE

		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": SALE},
			fields=["name", "status", "payload"],
			order_by="creation asc",
		)


class TestTheSale(SaleCase):
	def test_the_sale_running_today_with_its_dates(self):
		from cetech_commerce_bridge.woocommerce.prices import store_sale

		_model, item = self.simple("sal-a", 921)
		self.assertIsNone(store_sale(item, SALE_LIST))
		start, end = add_days(nowdate(), -2), add_days(nowdate(), 5)
		self.price(item, 8, price_list=SALE_LIST, valid_from=start, valid_upto=end)
		self.assertEqual(
			store_sale(item, SALE_LIST, pack=2),
			{
				"sale_price": "16.00",
				"date_on_sale_from": f"{start}T00:00:00",
				"date_on_sale_to": f"{end}T23:59:59",
			},
		)

	def test_the_next_sale_when_none_runs_and_never_one_that_ended(self):
		from cetech_commerce_bridge.woocommerce.prices import store_sale

		_model, item = self.simple("sal-b", 922)
		self.price(
			item,
			7,
			price_list=SALE_LIST,
			valid_from=add_days(nowdate(), -9),
			valid_upto=add_days(nowdate(), -1),
		)
		self.assertIsNone(store_sale(item, SALE_LIST))
		later = add_days(nowdate(), 20)
		self.price(item, 6, price_list=SALE_LIST, valid_from=add_days(nowdate(), 30))
		self.price(item, 5, price_list=SALE_LIST, valid_from=later)
		sale = store_sale(item, SALE_LIST)
		self.assertEqual(
			(sale["sale_price"], sale["date_on_sale_from"], sale["date_on_sale_to"]),
			("5.00", f"{later}T00:00:00", None),
		)


class TestSalesOnTheList(SaleCase):
	def test_a_sale_goes_on_the_list_once_and_only_when_lower(self):
		_model, item = self.simple("sal-c", 923)
		self.price(item, 20)
		sale = self.price(item, 25, price_list=SALE_LIST)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual((counts["sales_listed"], counts["sales_not_lower"]), (0, 1))
		self.assertEqual(self.sale_changes(), [])
		sale.price_list_rate = 15
		sale.save(ignore_permissions=True)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual(counts["sales_listed"], 1)
		payload = json.loads(self.sale_changes()[0].payload)
		self.assertEqual((payload["path"], payload["sale_price"]), ("products/923", "15.00"))
		self.assertEqual(queue_prices(self.store.name, commit=False)["sales_listed"], 0)
		self.assertIn(
			"Sale prices from", frappe.db.get_value(CONNECTION, self.connection, "last_prices_note")
		)

	def test_a_sale_taken_out_of_the_list_is_ended_once(self):
		_model, item = self.simple("sal-d", 924)
		self.price(item, 20)
		sale = self.price(item, 12, price_list=SALE_LIST)
		queue_prices(self.store.name, commit=False)
		sale.delete(ignore_permissions=True)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual(counts["sales_ended"], 1)
		last = json.loads(self.sale_changes()[-1].payload)
		self.assertEqual(
			(last["sale_price"], last["date_on_sale_from"], last["date_on_sale_to"]), ("", None, None)
		)
		self.assertEqual(queue_prices(self.store.name, commit=False)["sales_ended"], 0)

	def test_a_sale_the_store_app_never_sent_is_left_alone(self):
		_model, item = self.simple("sal-e", 925)
		self.price(item, 20)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual((counts["sales_listed"], counts["sales_ended"]), (0, 0))
		self.assertEqual(self.sale_changes(), [])

	def test_the_sale_list_has_to_be_a_second_selling_list_in_the_same_currency(self):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.sale_price_list = erp.PRICE_LIST
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)


class TestSendingSales(SaleCase):
	def test_the_store_is_told_the_sale_price_and_dates_and_nothing_else(self):
		_model, item = self.simple("sal-f", 926)
		self.shop.add(id=926, name="Sale F", sku="SAL-F", regular_price="20.00", sale_price="")
		self.price(item, 20)
		end = add_days(nowdate(), 3)
		self.price(item, 14.5, price_list=SALE_LIST, valid_upto=end)
		queue_prices(self.store.name, commit=False)
		name = self.sale_changes()[0].name
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(
			self.shop.writes,
			[
				(
					"PUT",
					"products/926",
					{
						"sale_price": "14.50",
						# ERPNext gives an Item Price today as Valid From when none is given.
						"date_on_sale_from": f"{nowdate()}T00:00:00",
						"date_on_sale_to": f"{end}T23:59:59",
					},
				)
			],
		)
		self.assertEqual(self.shop.products[926]["regular_price"], "20.00")

	def test_a_bad_sale_is_refused_before_anything_goes(self):
		from cetech_commerce_bridge.woocommerce.prices import SALE

		self.shop.add(id=927, name="Sale G", sku="SAL-G", regular_price="18.00")
		for number, payload in enumerate(
			(
				{"sale_price": "0"},
				{"sale_price": "12.345"},
				{"sale_price": "10", "date_on_sale_to": "tomorrow"},
				{"sale_price": "", "date_on_sale_to": "2026-12-01T23:59:59"},
			)
		):
			name = enqueue_change(
				external_instance=self.store.name,
				operation=SALE,
				business_key=f"sale:product:927:{number}",
				payload={"path": "products/927", **payload},
				title="Bad sale",
			)["name"]
			self.assertEqual(process_change(name, commit=False), "refused")
			self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "bad_sale")
		self.assertEqual(self.shop.writes, [])


class TestChoicesCountedOnTheirMainProduct(PriceCase):
	"""WooCommerce marks every choice out of stock when one is saved while their stock is counted on
	the main product at 0 or none (found on staging, 30 Nov 2026: 66 products, 234 choices). A price,
	sale price or group price for such a choice that still shows in stock is not sent."""

	MAIN, CHOICE = 19980, 19981

	def shop_with(
		self, manage_stock=True, stock_quantity=0, choice_status="instock", choice_manages="parent"
	):
		self.shop.add(
			id=self.MAIN,
			name="Security Door",
			type="variable",
			manage_stock=manage_stock,
			stock_quantity=stock_quantity,
		)
		self.shop.add(
			id=self.CHOICE,
			name="Security Door, left",
			regular_price="900.00",
			manage_stock=choice_manages,
			stock_status=choice_status,
		)

	def send(self, operation=PRICE, case="", **payload):
		from cetech_commerce_bridge.woocommerce.prices import SALE

		payload = payload or ({"sale_price": "850.00"} if operation == SALE else {"regular_price": "950.00"})
		name = enqueue_change(
			external_instance=self.store.name,
			operation=operation,
			business_key=f"{operation}:variation:{self.CHOICE}:{case}",
			payload={"path": f"products/{self.MAIN}/variations/{self.CHOICE}", **payload},
			title="Security Door, left",
		)["name"]
		return name, process_change(name, commit=False)

	def test_a_price_for_a_choice_that_would_go_out_of_stock_is_held_for_a_person(self):
		from cetech_commerce_bridge.sending import NEEDS_ATTENTION
		from cetech_commerce_bridge.woocommerce.prices import SALE
		from cetech_commerce_bridge.woocommerce.sender import GROUP_PRICE

		for count in (0, None, -2):
			self.shop = base.StandInStore()
			with self.subTest(count=count):
				self.shop_with(stock_quantity=count)
				for operation, payload in (
					(PRICE, {}),
					(SALE, {}),
					(GROUP_PRICE, {"field": "b2bking_regular_product_price_group_49242", "price": "800.00"}),
				):
					name, outcome = self.send_to(operation, payload, case=count)
					self.assertEqual(outcome, "refused", (count, operation))
					change = frappe.db.get_value(
						CHANGE, name, ["status", "last_error_code", "last_error"], as_dict=True
					)
					self.assertEqual(
						(change.status, change.last_error_code),
						(NEEDS_ATTENTION, "choices_would_go_out_of_stock"),
					)
					self.assertIn(
						"the store counts this product's stock on its main product", change.last_error
					)
					self.assertIn(
						"Sending would make the store show its choices out of stock", change.last_error
					)
					self.assertIn("press Try again now", change.last_error)
				self.assertEqual(self.writes(), [])
				self.assertIn(
					(f"products/{self.MAIN}", {"_fields": "id,manage_stock,stock_quantity"}), self.reads()
				)

	def test_it_is_sent_when_the_main_product_has_stock_does_not_count_it_or_the_choice_is_already_out(self):
		for case in (
			{"stock_quantity": 3},
			{"manage_stock": False, "stock_quantity": None},
			{"choice_status": "outofstock"},
			{"choice_manages": True},
		):
			self.shop = base.StandInStore()
			with self.subTest(**case):
				self.shop_with(**case)
				_name, outcome = self.send_to(PRICE, {}, case=json.dumps(case))
				self.assertEqual(outcome, "sent", case)
				self.assertEqual(
					self.writes(),
					[("PUT", f"products/{self.MAIN}/variations/{self.CHOICE}", {"regular_price": "950.00"})],
				)

	def test_a_product_without_choices_is_sent_without_an_extra_reading(self):
		self.shop.add(id=908, name="Price G", regular_price="18.00", manage_stock=True, stock_quantity=0)
		name = enqueue_change(
			external_instance=self.store.name,
			operation=PRICE,
			business_key="price:product:908",
			payload={"path": "products/908", "regular_price": "19.99"},
			title="Price G",
		)["name"]
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.shop.reads, [])

	# The stand-in store answers through the patch made in setUp; a fresh one per case is swapped in.
	def send_to(self, operation, payload, case=""):
		from unittest.mock import patch

		with patch(base.GET, side_effect=self.shop.get), patch(base.WRITE, side_effect=self.shop.request):
			return self.send(operation, case=str(case), **payload)

	def writes(self):
		return self.shop.writes

	def reads(self):
		return self.shop.reads
