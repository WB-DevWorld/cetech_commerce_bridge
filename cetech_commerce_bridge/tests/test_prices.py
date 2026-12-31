# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Prices to the store: the normal price from one price list, sent like a product.

No store is reached: the stand-in store of the sender tests answers.
"""

import json
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_item, make_mapping, make_sku, make_user
from frappe.utils import add_days, nowdate

from cetech_commerce_bridge.sending import (
	CANCELLED,
	CHANGE,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	REPLACED,
	SENDING,
	SENT,
	WAITING,
	WILL_RETRY,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests import test_sender as base
from cetech_commerce_bridge.woocommerce.prices import (
	NO_SALE,
	PRICE,
	SALE,
	queue_prices,
	send_prices_now,
	store_price,
)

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

	def page_sent(self, number):
		base.page_sent(self.store.name, number)

	def price_changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": PRICE},
			fields=["name", "status", "business_key", "payload"],
			order_by="creation asc",
		)

	def by_item(self, changes):
		"""The newest change for each item."""
		return {json.loads(row.payload)["item"]: row for row in changes}

	def note(self, name):
		return frappe.db.get_value(CHANGE, name, "decision_note") or ""

	def prices_note(self):
		return frappe.db.get_value(CONNECTION, self.connection, "last_prices_note") or ""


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
			"Prices put on the send list: 1.",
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
		self.shop.add(id=908, name="Price G", sku="PRC-G", regular_price="", sale_price="15.00")
		self.page_sent(908)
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
		self.shop.add(id=924, name="Sale D", sku="SAL-D", regular_price="20.00", sale_price="")
		self.price(item, 20)
		sale = self.price(item, 12, price_list=SALE_LIST)
		queue_prices(self.store.name, commit=False)
		# Only a sale that went to the store is ended (one still waiting is taken back instead).
		self.assertEqual(process_change(self.sale_changes()[0].name, commit=False), "sent")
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

	def setUp(self):
		super().setUp()
		self.page_sent(self.CHOICE)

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
			regular_price="",  # its page came from here, so its first price goes at once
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

	def test_for_a_product_without_choices_only_its_own_price_is_read_first(self):
		self.shop.add(id=908, name="Price G", regular_price="", manage_stock=True, stock_quantity=0)
		self.page_sent(908)
		name = enqueue_change(
			external_instance=self.store.name,
			operation=PRICE,
			business_key="price:product:908",
			payload={"path": "products/908", "regular_price": "19.99"},
			title="Price G",
		)["name"]
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.shop.reads, [("products/908", {"_fields": "id,regular_price"})])

	# The stand-in store answers through the patch made in setUp; a fresh one per case is swapped in.
	def send_to(self, operation, payload, case=""):
		from unittest.mock import patch

		with patch(base.GET, side_effect=self.shop.get), patch(base.WRITE, side_effect=self.shop.request):
			return self.send(operation, case=str(case), **payload)

	def writes(self):
		return self.shop.writes

	def reads(self):
		return self.shop.reads


class TestWaitingPricesTakenBack(PriceCase):
	"""A price still waiting to go that the next working-out no longer gives is taken back (cancelled,
	with a note), as group prices are. Before, it stayed waiting and would have gone once sending was
	switched on (30 Nov 2026)."""

	def test_a_waiting_price_removed_from_the_list_or_set_to_nought_is_taken_back(self):
		_model, removed = self.simple("tkb-r", 1931)
		removed_price = self.price(removed, 12)
		_model, nought = self.simple("tkb-n", 1932)
		nought_price = self.price(nought, 350)
		_model, kept = self.simple("tkb-k", 1933)
		self.price(kept, 7)
		queue_prices(self.store.name, commit=False)
		self.assertEqual([row.status for row in self.price_changes()], [WAITING, WAITING, WAITING])
		removed_price.delete()
		nought_price.price_list_rate = 0
		nought_price.save(ignore_permissions=True)
		counts = queue_prices(self.store.name, commit=False)
		changes = self.by_item(self.price_changes())
		self.assertEqual(changes[kept].status, WAITING)
		for item in (removed, nought):
			self.assertEqual(changes[item].status, CANCELLED, item)
			self.assertIn(
				f"Taken back: {item} has no price above nought in {erp.PRICE_LIST} any more, so this price is not sent.",
				self.note(changes[item].name),
			)
		self.assertEqual(
			(counts["listed"], counts["unchanged"], counts["no_price"], counts["taken_back"]), (0, 1, 2, 2)
		)
		self.assertIn("Waiting prices taken back: 2", self.prices_note())
		# Given a price again, it goes on the list again; nothing more is taken back.
		self.price(removed, 12)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual((counts["listed"], counts["taken_back"]), (1, 0))
		self.assertEqual(self.by_item(self.price_changes())[removed].status, WAITING)

	def test_a_waiting_price_for_a_product_the_store_no_longer_has_is_taken_back(self):
		model, item = self.simple("tkb-g", 1934)
		self.price(item, 9)
		queue_prices(self.store.name, commit=False)
		frappe.db.delete(
			"PIM External Entity Mapping", {"external_instance": self.store.name, "internal_name": model}
		)
		self.assertEqual(queue_prices(self.store.name, commit=False)["products"], 0)
		change = self.price_changes()[0]
		self.assertEqual(change.status, CANCELLED)
		self.assertIn("the store no longer has it", self.note(change.name))
		self.assertIn("check the store number the PIM keeps", self.note(change.name))

	def test_a_price_that_has_gone_or_is_going_is_never_touched(self):
		cases = {1935: SENT, 1936: SENDING, 1937: NOT_CONFIRMED, 1938: WILL_RETRY, 1939: NEEDS_ATTENTION}
		items, prices = {}, {}
		for number in cases:
			_model, items[number] = self.simple(f"tkb-{number}", number)
			prices[number] = self.price(items[number], 5)
		queue_prices(self.store.name, commit=False)
		changes = self.by_item(self.price_changes())
		for number, status in cases.items():
			frappe.db.set_value(CHANGE, changes[items[number]].name, "status", status)
			prices[number].delete()
		counts = queue_prices(self.store.name, commit=False)
		changes = self.by_item(self.price_changes())
		self.assertEqual(
			{number: changes[items[number]].status for number in cases},
			{1935: SENT, 1936: SENDING, 1937: NOT_CONFIRMED, 1938: CANCELLED, 1939: CANCELLED},
		)
		self.assertEqual(counts["taken_back"], 2)


class TestWaitingSalesTakenBack(SaleCase):
	"""A sale price still waiting to go that the next working-out no longer gives is taken back, and
	not ended: only a sale the store app sent is ended (30 Nov 2026)."""

	def test_a_waiting_sale_removed_set_to_nought_or_no_longer_lower_is_taken_back(self):
		items, sales = {}, {}
		for code, number in (("r", 1951), ("n", 1952), ("h", 1953), ("k", 1954)):
			_model, items[code] = self.simple(f"tks-{code}", number)
			self.price(items[code], 20)
			sales[code] = self.price(items[code], 15, price_list=SALE_LIST)
		queue_prices(self.store.name, commit=False)
		self.assertEqual([row.status for row in self.sale_changes()], [WAITING] * 4)
		sales["r"].delete()
		sales["n"].price_list_rate = 0
		sales["n"].save(ignore_permissions=True)
		sales["h"].price_list_rate = 25
		sales["h"].save(ignore_permissions=True)
		counts = queue_prices(self.store.name, commit=False)
		changes = self.sale_changes()
		# No sale went to the store, so none is ended: nothing new is listed.
		self.assertEqual(len(changes), 4)
		changes = self.by_item(changes)
		self.assertEqual(changes[items["k"]].status, WAITING)
		for code in ("r", "n", "h"):
			self.assertEqual(changes[items[code]].status, CANCELLED, code)
		for code in ("r", "n"):
			self.assertIn(
				f"Taken back: {items[code]} has no sale price above nought in {SALE_LIST} that runs today or starts later, so this sale price is not sent.",
				self.note(changes[items[code]].name),
			)
		self.assertIn(
			f"Taken back: the sale price of {items['h']} in {SALE_LIST} is not lower than its normal price in {erp.PRICE_LIST} any more",
			self.note(changes[items["h"]].name),
		)
		self.assertEqual((counts["sales_ended"], counts["sales_taken_back"]), (0, 3))
		self.assertIn("Waiting sale price changes taken back: 3", self.prices_note())

	def test_a_waiting_sale_whose_product_lost_its_normal_price_is_taken_back(self):
		_model, item = self.simple("tks-p", 1955)
		normal = self.price(item, 20)
		self.price(item, 15, price_list=SALE_LIST)
		queue_prices(self.store.name, commit=False)
		normal.delete()
		queue_prices(self.store.name, commit=False)
		self.assertEqual(self.price_changes()[0].status, CANCELLED)
		sale = self.sale_changes()[0]
		self.assertEqual(sale.status, CANCELLED)
		self.assertIn(
			f"Taken back: {item} has no price above nought in {erp.PRICE_LIST} any more, and a sale price goes only with one",
			self.note(sale.name),
		)

	def test_emptying_the_sale_list_takes_the_waiting_sales_back(self):
		_model, item = self.simple("tks-e", 1956)
		self.price(item, 20)
		self.price(item, 15, price_list=SALE_LIST)
		queue_prices(self.store.name, commit=False)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.sale_price_list = None
		doc.save(ignore_permissions=True)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual(self.price_changes()[0].status, WAITING)
		sale = self.sale_changes()[0]
		self.assertEqual(sale.status, CANCELLED)
		self.assertIn("no Price List for Sale Prices is chosen any more", self.note(sale.name))
		self.assertEqual(counts["sales_taken_back"], 1)

	def test_a_sale_list_that_changed_currency_takes_the_waiting_sales_back(self):
		from cetech_commerce_bridge.tests.test_markets import second_currency

		_model, item = self.simple("tks-y", 1964)
		self.price(item, 20)
		self.price(item, 15, price_list=SALE_LIST)
		queue_prices(self.store.name, commit=False)
		# The connection refuses this when it is saved; a price list's currency can change later.
		frappe.db.set_value("Currency", second_currency(), "enabled", 1)
		frappe.db.set_value("Price List", SALE_LIST, "currency", second_currency())
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual(self.price_changes()[0].status, WAITING)
		sale = self.sale_changes()[0]
		self.assertEqual(sale.status, CANCELLED)
		self.assertEqual(
			self.note(sale.name),
			f"Taken back: the Price List for Sale Prices, {SALE_LIST}, is no longer in {erp.currency()}, the "
			"currency of the store's prices, so this sale price is not sent. A System Manager chooses a sale "
			f"list in {erp.currency()} on the Store Connection, or empties it.",
		)
		self.assertEqual(counts["sales_taken_back"], 1)

	def test_a_sale_that_went_is_still_ended_when_the_list_no_longer_holds_it(self):
		_model, item = self.simple("tks-s", 1957)
		self.shop.add(id=1957, name="Sale S", sku="TKS-S", regular_price="20.00", sale_price="")
		self.price(item, 20)
		sale = self.price(item, 15, price_list=SALE_LIST)
		queue_prices(self.store.name, commit=False)
		self.assertEqual(process_change(self.sale_changes()[0].name, commit=False), "sent")
		# A newer sale price waits; then the sale is taken out of the list.
		sale.price_list_rate = 14
		sale.save(ignore_permissions=True)
		queue_prices(self.store.name, commit=False)
		sale.delete()
		counts = queue_prices(self.store.name, commit=False)
		changes = self.sale_changes()
		self.assertEqual([row.status for row in changes], [SENT, CANCELLED, WAITING])
		self.assertIn("Taken back:", self.note(changes[1].name))
		last = json.loads(changes[2].payload)
		self.assertEqual(
			(last["sale_price"], last["date_on_sale_from"], last["date_on_sale_to"]), ("", None, None)
		)
		self.assertEqual((counts["sales_ended"], counts["sales_taken_back"]), (1, 1))
		# The end is kept by the next working-out, and goes.
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual((counts["sales_ended"], counts["sales_taken_back"]), (0, 0))
		self.assertEqual(self.sale_changes()[2].status, WAITING)
		self.assertEqual(process_change(changes[2].name, commit=False), "sent")
		self.assertEqual(self.shop.products[1957]["sale_price"], "")

	def test_a_sale_that_is_going_is_not_touched_and_is_ended_after_it(self):
		_model, item = self.simple("tks-g", 1959)
		self.price(item, 20)
		sale = self.price(item, 15, price_list=SALE_LIST)
		queue_prices(self.store.name, commit=False)
		going = self.sale_changes()[0].name
		frappe.db.set_value(CHANGE, going, "status", SENDING)
		sale.delete()
		counts = queue_prices(self.store.name, commit=False)
		changes = self.sale_changes()
		self.assertEqual([row.status for row in changes], [SENDING, WAITING])
		self.assertEqual(json.loads(changes[1].payload)["sale_price"], "")
		self.assertEqual((counts["sales_ended"], counts["sales_taken_back"]), (1, 0))

	def test_a_waiting_end_of_a_sale_the_store_app_never_sent_is_taken_back(self):
		"""Up to 0.12.0 a waiting sale taken out of the list was replaced by an end of the sale, which
		would have emptied a sale price someone set at the store."""
		_model, item = self.simple("tks-x", 1958)
		self.price(item, 20)
		end = enqueue_change(
			external_instance=self.store.name,
			operation=SALE,
			business_key="sale:product:1958",
			payload={"path": "products/1958", **NO_SALE, "item": item, "price_list": SALE_LIST},
			title=f"Sale ended: {item}",
			revision=2,
		)["name"]
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual(frappe.db.get_value(CHANGE, end, "status"), CANCELLED)
		self.assertIn("no sale price the store app sent for this product is left to end", self.note(end))
		self.assertIn("A sale price someone set at the store is left as it is", self.note(end))
		self.assertEqual(counts["sales_taken_back"], 1)

	def test_when_no_price_can_be_worked_out_the_waiting_prices_and_sales_are_taken_back(self):
		_model, item = self.simple("tks-c", 1960)
		self.price(item, 20)
		self.price(item, 15, price_list=SALE_LIST)
		market = (
			"The market Ghana (test) chosen on the Store Connection no longer exists. A System Manager "
			"chooses a market there, or empties Market: ask one."
		)
		cases = (
			(
				{"store_currency": "XOF"},
				None,
				f"Taken back: the price list {erp.PRICE_LIST} is in {erp.currency()}, but the store sells in XOF, so this change is not sent. Once a System Manager chooses a price list in XOF on the Store Connection, the prices are worked out again.",
			),
			(
				{"store_price_list": None},
				None,
				"Taken back: no price list is chosen for the store's prices any more, so this change is not sent. Once a System Manager chooses one on the Store Connection, the prices are worked out again.",
			),
			({}, market, f"Taken back, as nothing is worked out for this store now. {market}"),
		)
		for values, problem, words in cases:
			with self.subTest(words=words):
				frappe.db.set_value(
					CONNECTION,
					self.connection,
					{"store_currency": None, "store_price_list": erp.PRICE_LIST},
				)
				counts = queue_prices(self.store.name, commit=False)
				self.assertEqual((counts["listed"], counts["sales_listed"]), (1, 1))
				if values:
					frappe.db.set_value(CONNECTION, self.connection, values)
				with patch("cetech_commerce_bridge.woocommerce.prices.market_problem", return_value=problem):
					counts = queue_prices(self.store.name, commit=False)
				newest = (self.price_changes()[-1], self.sale_changes()[-1])
				self.assertEqual([row.status for row in newest], [CANCELLED, CANCELLED])
				for row in newest:
					self.assertEqual(self.note(row.name), words[:500])
				self.assertEqual((counts["taken_back"], counts["sales_taken_back"]), (1, 1))
				self.assertIn("Waiting prices taken back: 1", self.prices_note())

	def test_unticking_send_prices_takes_back_every_waiting_price_and_sale_change(self):
		_model, item = self.simple("tks-u", 1961)
		self.price(item, 20)
		self.price(item, 15, price_list=SALE_LIST)
		_model, gone = self.simple("tks-w", 1962)
		self.price(gone, 30)
		queue_prices(self.store.name, commit=False)
		# One price has gone already: it is never touched.
		sent = self.by_item(self.price_changes())[gone].name
		frappe.db.set_value(CHANGE, sent, "status", SENT)
		end = enqueue_change(
			external_instance=self.store.name,
			operation=SALE,
			business_key="sale:product:1963",
			payload={"path": "products/1963", **NO_SALE},
			title="Sale ended",
		)["name"]
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.send_prices = 0
		doc.save(ignore_permissions=True)
		waiting = [self.by_item(self.price_changes())[item].name, self.sale_changes()[0].name, end]
		for name in waiting:
			self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), CANCELLED, name)
			self.assertIn(
				"Taken back: Send Prices to This Store was unticked on the Store Connection before this change went to the store.",
				self.note(name),
			)
			# The store app took it back: no person is named (the re-run of 4 Dec 2026, W.19).
			self.assertIsNone(frappe.db.get_value(CHANGE, name, "decided_by"), name)
		self.assertEqual(frappe.db.get_value(CHANGE, sent, "status"), SENT)
		# Saving it again, still unticked, takes nothing more back; ticking it again takes nothing back.
		doc.reload()
		doc.save(ignore_permissions=True)
		doc.send_prices = 1
		doc.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value(CHANGE, sent, "status"), SENT)
