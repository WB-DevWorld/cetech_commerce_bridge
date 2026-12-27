# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The last bulk price goes on for whoever buys more (bulk_prices.py), and what the shops are told of it."""

import frappe

from cetech_commerce_bridge import bulk_prices, hooks
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.medusa.quantity_prices import (
	WHOLESALE_FROM,
	WHOLESALE_SWITCH,
	goes_on_from,
	quantity_steps,
)
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa_products import MATLAO, NEXTJS, ProductCase
from cetech_commerce_bridge.tests.test_medusa_wholesale_from import Shops, rate, step
from cetech_commerce_bridge.woocommerce.price_lines import tiers_in_use


class TestTheLastBulkPriceGoesOn(Shops, ProductCase):
	def setUp(self):
		super().setUp()
		self.product("bulk_on", "Cable")
		self.item = "BULK_ON"
		frappe.db.set_value("UOM", self._unit(), "must_be_whole_number", 1)

	def _unit(self):
		return frappe.db.get_value("Item", self.item, "stock_uom")

	def _priced(self, pieces):
		"""What ERPNext itself charges for one, for a sale of so many pieces."""
		from erpnext.stock.get_item_details import get_item_details

		found = get_item_details(
			{
				"item_code": self.item,
				"company": erp.COMPANY,
				"price_list": erp.PRICE_LIST,
				"selling_price_list": erp.PRICE_LIST,
				"currency": erp.currency(),
				"price_list_currency": erp.currency(),
				"plc_conversion_rate": 1,
				"conversion_rate": 1,
				"doctype": "Sales Invoice",
				"qty": pieces,
				"stock_qty": pieces,
				"transaction_date": frappe.utils.nowdate(),
			}
		)
		return found.get("rate") or found.get("price_list_rate")

	def test_after_the_last_one_ends_the_full_price_comes_back_and_the_form_says_so(self):
		last = self.bulk_prices(self.item)
		self.assertEqual([self._priced(number) for number in (20, 30, 31)], [22, 20, 25])
		self.assertEqual(bulk_prices.above(last.name), {"ends": 30, "start": 31, "may": True})

	def test_one_press_lets_it_go_on_and_nothing_more_is_said(self):
		last = self.bulk_prices(self.item)
		more = frappe.get_doc("Pricing Rule", bulk_prices.go_on(last.name))
		self.assertEqual((more.min_qty, more.max_qty, more.rate), (31, 0, 20))
		self.assertEqual(more.title, f"{last.title}, above 30")
		self.assertEqual([self._priced(number) for number in (30, 31, 400)], [20, 20, 20])
		self.assertIsNone(bulk_prices.above(last.name))
		self.assertIsNone(bulk_prices.above(more.name))
		with self.assertRaises(frappe.ValidationError):
			bulk_prices.go_on(last.name)

	def test_a_price_that_another_follows_and_one_that_is_off_say_nothing(self):
		first = rate(self.item, 10, 20, 22)
		rate(self.item, 21, 0, 20)
		self.assertIsNone(bulk_prices.above(first.name))
		off = rate(self.item, 5, 9, 24)
		off.db_set("disable", 1)
		self.assertIsNone(bulk_prices.above(off.name))

	def test_goods_sold_by_length_get_the_words_without_the_press(self):
		"""Thirty and a half metres lie between 30 and 31: only a rule without an end holds them."""
		last = self.bulk_prices(self.item)
		frappe.db.set_value("UOM", self._unit(), "must_be_whole_number", 0)
		self.assertIs(bulk_prices.above(last.name)["may"], False)
		with self.assertRaises(frappe.ValidationError):
			bulk_prices.go_on(last.name)

	def test_a_login_that_may_not_read_price_rules_is_refused(self):
		last = self.bulk_prices(self.item)
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "bulk.reader@cetech-test.test",
				"first_name": "Bulk",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")
		for ask in (bulk_prices.above, bulk_prices.go_on):
			with self.assertRaises(frappe.PermissionError):
				ask(last.name)

	def test_a_medusa_store_gets_one_step_and_is_told_where_wholesale_begins(self):
		last = self.bulk_prices(self.item)
		asked = (self.item, 25, erp.PRICE_LIST, erp.currency(), erp.COMPANY)
		self.assertIsNone(goes_on_from(*asked), "a price that ends does not go on")
		bulk_prices.go_on(last.name)
		steps = [step(22.0, 10, 20), step(20.0, 21, None)]
		self.assertEqual(quantity_steps(*asked), (steps, 0))
		self.assertEqual(goes_on_from(*asked), 31)

		connection = self.connect_shops(MATLAO, NEXTJS)
		queue_products(connection, commit=False)
		[variant] = self.variants()
		self.assertEqual(variant["prices"][1:], steps)
		self.assertNotIn(WHOLESALE_FROM, variant, "the box is not ticked")
		frappe.db.set_value("Bridge Store Connection", connection, WHOLESALE_SWITCH, 1)
		queue_products(connection, commit=False)
		[variant] = self.variants()
		self.assertEqual((variant["prices"][1:], variant[WHOLESALE_FROM]), (steps, 31))

	def test_beside_a_shops_prices_the_two_rules_are_one(self):
		last = self.bulk_prices(self.item)
		bulk_prices.go_on(last.name)
		used, unused = tiers_in_use(self.item, price_list=erp.PRICE_LIST, company=erp.COMPANY)
		self.assertEqual(
			[(tier["from"], tier["to"], tier["rule"]) for tier in used][1:], [(21, 0, last.name)]
		)
		self.assertEqual(unused, [])

	def test_the_line_stands_over_the_rule(self):
		self.assertEqual(hooks.doctype_js["Pricing Rule"], "public/js/store_bulk_price.js")
