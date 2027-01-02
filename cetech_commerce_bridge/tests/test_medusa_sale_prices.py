# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Sale prices from ERPNext to a Medusa store: off until ticked, only below the normal price and the
floor, and only for a ticked shop. No store is reached."""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from cetech_commerce_bridge.medusa import sale_prices
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.sending import CHANGE, NOT_CONFIRMED, REPLACED, SENT
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import CONNECTION
from cetech_commerce_bridge.tests.test_medusa_products import MATLAO, NEXTJS, ProductCase
from cetech_commerce_bridge.tests.test_medusa_trade_prices import TradeCase
from cetech_commerce_bridge.tests.test_sales_channel import sales_channel

SALE_LIST = "_Bridge Sale"
SHOP, OTHER_SHOP = "sc_SALEONE", "sc_SALETWO"


def sale_list():
	if not frappe.db.exists("Price List", SALE_LIST):
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": SALE_LIST,
				"selling": 1,
				"currency": erp.currency(),
			}
		).insert(ignore_permissions=True)
	return SALE_LIST


def sale(item, rate, first=None, last=None):
	return frappe.get_doc(
		{
			"doctype": "Item Price",
			"item_code": item,
			"price_list": SALE_LIST,
			"price_list_rate": rate,
			"valid_from": first or nowdate(),
			"valid_upto": last or add_days(nowdate(), 9),
		}
	).insert(ignore_permissions=True)


class TestSalePrices(TradeCase):
	def setUp(self):
		super().setUp()
		sale_list()
		self.medusa.catalogue[0]["sales_channels"] = [{"id": SHOP}]
		self.today = nowdate()

	def connect_sales(self, send=1, ticked=(SHOP,)):
		return self.connect_trade(
			send=0,
			sale_price_list=SALE_LIST,
			send_sale_prices=send,
			medusa_channels=[
				{
					"medusa_sales_channel": channel,
					"sales_channel": sales_channel(name),
					"sale_prices": int(channel in ticked),
				}
				for channel, name in ((SHOP, "_Bridge Sale Shop"), (OTHER_SHOP, "_Bridge Sale Other Shop"))
			],
		)

	def work(self, connection):
		return sale_prices.queue_sale_prices(connection, commit=False)

	def sales_listed(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": sale_prices.SALE_PRICES},
			fields=["name", "status", "payload", "last_error"],
			order_by="creation asc",
		)

	def go(self):
		for change in self.sales_listed():
			if change.status not in (SENT, REPLACED):
				process_change(change.name, commit=False)

	def at_store(self):
		return [
			(row["type"], {price["variant_id"]: price["amount"] for price in row["prices"]})
			for row in self.medusa.price_lists.values()
		]

	def note(self, connection):
		return frappe.db.get_value(CONNECTION, connection, "last_sale_prices_note")

	def writer(self, connection):
		from cetech_commerce_bridge.medusa.client import MedusaWriter

		return MedusaWriter(connection)

	def body(self):
		return frappe.parse_json(self.sales_listed()[-1].payload)

	def test_unticked_nothing_is_read_listed_or_noted(self):
		sale("TP_ROPE", 100)
		connection = self.connect_sales(send=0)
		self.assertEqual(self.work(connection).listed, 0)
		with patch.object(sale_prices, "queue_sale_prices") as called:
			sale_prices.queue_due_stores()
		called.assert_not_called()
		self.assertEqual((self.sales_listed(), self.medusa.calls), ([], []))
		self.assertIsNone(self.note(connection))

	def test_a_sale_goes_with_its_days_and_a_pack_costs_its_units(self):
		last = add_days(self.today, 5)
		sale("TP_ROPE", 100, last=last)
		connection = self.connect_sales()
		with (
			patch.object(
				sale_prices,
				"sold_item",
				side_effect=lambda sku: ("TP_ROPE", 6) if sku == "TP_ROPE-6" else (sku, 1),
			),
			patch.object(sale_prices, "get_system_timezone", return_value="Africa/Lagos"),
		):
			self.assertEqual(self.work(connection).listed, 1)
			self.assertEqual(self.work(connection).unchanged, 1)
		self.go()
		[change] = self.sales_listed()
		self.assertEqual(change.status, SENT, change.last_error)
		self.assertEqual(self.at_store(), [("sale", {"variant_ROPE": 100.0, "variant_ROPE6": 600.0})])
		[there] = self.medusa.price_lists.values()
		self.assertEqual(
			(there["status"], there["starts_at"], there["ends_at"]),
			("active", f"{add_days(self.today, -1)}T23:00:00.000Z", f"{last}T22:59:59.000Z"),
		)
		self.assertEqual(there["rules"], {"sales_channel_id": [SHOP]})
		self.assertEqual(
			frappe.db.get_value(
				sale_prices.SALE, {"external_instance": self.store.name}, "medusa_price_list_id"
			),
			there["id"],
		)

	def test_sales_with_other_days_have_lists_of_their_own_and_one_taken_out_leaves_the_store(self):
		sale("TP_ROPE", 100)
		later = sale("TP_NAIL", 9, first=add_days(self.today, 3), last=add_days(self.today, 4))
		connection = self.connect_sales()
		self.assertEqual(self.work(connection).listed, 2)
		self.go()
		self.assertCountEqual(
			self.at_store(), [("sale", {"variant_ROPE": 100.0}), ("sale", {"variant_NAIL": 9.0})]
		)
		later.delete(ignore_permissions=True)
		counts = self.work(connection)
		self.assertEqual((counts.listed, counts.unchanged), (1, 1))
		self.go()
		self.assertCountEqual(self.at_store(), [("sale", {"variant_ROPE": 100.0}), ("sale", {})])

	def test_a_sale_that_has_ended_is_left_as_it_is(self):
		sale("TP_ROPE", 100, last=self.today)
		connection = self.connect_sales()
		self.work(connection)
		self.go()
		with (
			patch.object(sale_prices, "nowdate", return_value=add_days(self.today, 1)),
			patch("cetech_commerce_bridge.woocommerce.prices.nowdate", return_value=add_days(self.today, 1)),
		):
			self.assertEqual(self.work(connection).listed, 0)
		self.assertEqual(self.at_store(), [("sale", {"variant_ROPE": 100.0})])

	def test_a_sale_not_below_the_normal_price_is_left_out_and_named(self):
		sale("TP_NAIL", 12)
		connection = self.connect_sales()
		self.assertEqual(self.work(connection).listed, 0)
		self.assertIn("not below the normal price: TP_NAIL", self.note(connection))

	def test_a_sale_without_a_first_or_a_last_day_is_left_out_and_named(self):
		connection = self.connect_sales()
		for item, box in (("TP_ROPE", "valid_from"), ("TP_NAIL", "valid_upto")):
			sale(item, 5).db_set(box, None)
		self.assertEqual(self.work(connection).listed, 0)
		self.assertIn("no Valid From or no Valid Upto: TP_NAIL, TP_ROPE", self.note(connection))

	def test_only_a_ticked_shop_gets_the_sale_and_it_leaves_with_the_tick(self):
		sale("TP_ROPE", 100)
		self.medusa.catalogue[0]["sales_channels"].append({"id": OTHER_SHOP})
		connection = self.connect_sales()
		self.assertEqual(self.work(connection).listed, 1)
		self.go()
		[there] = self.medusa.price_lists.values()
		self.assertEqual(there["rules"], {"sales_channel_id": [SHOP]})
		frappe.db.set_value("Bridge Medusa Channel", {"parent": connection}, "sale_prices", 1)
		counts = self.work(connection)
		self.assertEqual((counts.listed, counts.unchanged), (1, 1))
		self.go()
		self.assertEqual(len(self.medusa.price_lists), 2)
		frappe.db.set_value("Bridge Medusa Channel", {"parent": connection}, "sale_prices", 0)
		self.assertEqual(self.work(connection).listed, 2)
		self.go()
		self.assertEqual(self.at_store(), [("sale", {}), ("sale", {})])

	def test_a_sale_below_the_floor_needs_an_exception(self):
		sale("TP_ROPE", 108)
		floor = frappe.new_doc("Price Floor")
		floor.update(
			{"item_code": "TP_ROPE", "floor_price": 95, "floor_before_vat": 95, "currency": erp.currency()}
		)
		floor.db_insert()
		connection = self.connect_sales()
		with patch.object(sale_prices, "_tax_inside", return_value=20):
			# 108 with tax is 90 before it.
			self.assertEqual(self.work(connection).listed, 0)
			self.assertIn("below the price floor: TP_ROPE", self.note(connection))
			allowed = frappe.new_doc("Price Floor Exception")
			allowed.update(
				{
					"item_code": "TP_ROPE",
					"lowest_price": 90,
					"valid_from": self.today,
					"valid_until": self.today,
					"docstatus": 1,
				}
			)
			allowed.name = "_Bridge sale exception"
			allowed.db_insert()
			self.assertEqual(self.work(connection).listed, 1)

	def test_a_floor_abroad_is_held_against_its_own_currency(self):
		if not frappe.get_meta("Price Floor").has_field("exchange_rate"):
			self.skipTest("This PIM has no floors in another currency")
		item, dollars = "TP_ROPE", "_Bridge dollars"
		setting = frappe._dict(sale_list=None, price_list=dollars, currency="USD", tax=0)
		below = lambda price: sale_prices.below_floor(item, setting, price, self.today)  # noqa: E731

		def floor(**values):
			row = frappe.new_doc("Price Floor")
			row.update({"item_code": item, **values})
			row.db_insert()

		def allow(name, lowest, price_list=None):
			row = frappe.new_doc("Price Floor Exception")
			row.update(
				{
					"item_code": item,
					"price_list": price_list,
					"lowest_price": lowest,
					"valid_from": self.today,
					"valid_until": self.today,
					"docstatus": 1,
				}
			)
			row.name = name
			row.db_insert()

		# Only the floor of any sale, in cedis: 20 dollars say nothing about 150 cedis, so no sale goes.
		floor(floor_price=150, floor_before_vat=150, currency="GHS")
		self.assertTrue(below(20))
		floor(price_list=dollars, floor_price=15, floor_before_vat=150, currency="USD", exchange_rate=10)
		self.assertFalse(below(15))
		self.assertTrue(below(14.99))
		allow("_Bridge abroad, every list", 140)
		self.assertFalse(below(14))
		self.assertTrue(below(13.99))
		allow("_Bridge abroad, this list", 13, dollars)
		self.assertFalse(below(13))
		self.assertTrue(below(12.99))

	def test_a_shop_with_another_seller_s_price_list_in_the_currency_gets_no_sale(self):
		sale("TP_ROPE", 100)
		connection = self.connect_sales()
		frappe.db.set_value(CONNECTION, connection, "several_sellers", 1)
		line = frappe._dict(channel=SHOP, currency=erp.currency(), price_list="Another list")
		with patch.object(sale_prices, "seller_lines", return_value=[line]):
			self.assertEqual(self.work(connection).listed, 0)
		self.assertIn(f"No sale goes to {SHOP}", self.note(connection))

	def test_a_lost_answer_waits_for_a_person_and_a_refused_key_says_why(self):
		sale("TP_ROPE", 100)
		connection = self.connect_sales()
		self.work(connection)
		self.medusa.trouble = 502
		self.go()
		[change] = self.sales_listed()
		self.assertEqual(change.status, NOT_CONFIRMED)
		self.medusa.trouble = 403
		self.assertIn("issue 64", sale_prices.send_sale_prices(self.writer(connection), self.body()).message)
		self.assertEqual(self.medusa.price_lists, {})


class TestTheEndOfASaleOnTheProduct(ProductCase):
	"""``cetech_sale_ends`` on the variant, for a shop to show while the price is a sale."""

	def setUp(self):
		super().setUp()
		sale_list()

	def connect_shops(self, *ticked, send=1):
		return self.connect_products(
			sale_price_list=SALE_LIST,
			send_sale_prices=send,
			medusa_channels=[
				{
					"medusa_sales_channel": channel,
					"sales_channel": sales_channel(name),
					"sale_prices": int(channel in ticked),
				}
				for channel, name in ((MATLAO, "_Bridge Sale Shop"), (NEXTJS, "_Bridge Sale Other Shop"))
			],
		)

	def at_store(self, connection):
		queue_products(connection, commit=False)
		self.send_all()
		[product] = self.medusa.catalogue
		return product["variants"][0]["metadata"]

	def test_unticked_the_product_goes_as_before(self):
		self.product("ms_off", "Rope")
		sale("MS_OFF", 20)
		self.assertNotIn(sale_prices.SALE_ENDS, self.at_store(self.connect_shops(MATLAO, NEXTJS, send=0)))

	def test_ticked_it_is_the_last_moment_and_null_once_the_sale_is_gone(self):
		self.product("ms_on", "Cable")
		last = add_days(nowdate(), 5)
		price = sale("MS_ON", 20, last=last)
		connection = self.connect_shops(NEXTJS)
		with patch.object(sale_prices, "get_system_timezone", return_value="Africa/Lagos"):
			self.assertEqual(self.at_store(connection)[sale_prices.SALE_ENDS], f"{last}T23:59:59+01:00")
		price.delete(ignore_permissions=True)
		self.assertIsNone(self.at_store(connection)[sale_prices.SALE_ENDS])

	def test_a_sale_that_is_left_out_and_a_shop_without_the_tick_give_no_end(self):
		self.product("ms_out", "Hose")
		sale("MS_OUT", 25)
		connection = self.connect_shops(NEXTJS)
		self.assertIsNone(self.at_store(connection)[sale_prices.SALE_ENDS])
		price = {"item_code": "MS_OUT", "price_list": SALE_LIST}
		frappe.db.set_value("Item Price", price, "price_list_rate", 20)
		self.assertIsNotNone(self.at_store(connection)[sale_prices.SALE_ENDS])
		frappe.db.set_value("Bridge Medusa Channel", {"parent": connection}, "sale_prices", 0)
		self.assertIsNone(self.at_store(connection)[sale_prices.SALE_ENDS])
