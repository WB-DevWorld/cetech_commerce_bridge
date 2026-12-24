# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Sale prices from ERPNext to a Medusa store: off until ticked, only below the normal price and the
floor, only where every shop has the tick, and what a trade customer pays meanwhile. No store is reached."""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from cetech_commerce_bridge.medusa import sale_prices
from cetech_commerce_bridge.sending import CHANGE, NOT_CONFIRMED, REPLACED, SENT
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import CONNECTION
from cetech_commerce_bridge.tests.test_medusa_trade_prices import TradeCase
from cetech_commerce_bridge.tests.test_sales_channel import sales_channel

SALE_LIST = "_Bridge Sale"
SHOP, OTHER_SHOP = "sc_SALEONE", "sc_SALETWO"


class TestSalePrices(TradeCase):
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
		self.medusa.catalogue[0]["sales_channels"] = [{"id": SHOP}]
		self.today = nowdate()

	def connect_sales(self, send=1, ticked=(SHOP,), trade=0):
		return self.connect_trade(
			send=trade,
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

	def sale(self, item, rate, first=None, last=None):
		return frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item,
				"price_list": SALE_LIST,
				"price_list_rate": rate,
				"valid_from": first or self.today,
				"valid_upto": last,
			}
		).insert(ignore_permissions=True)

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
		self.sale("TP_ROPE", 100)
		connection = self.connect_sales(send=0)
		self.assertEqual(self.work(connection).listed, 0)
		with patch.object(sale_prices, "queue_sale_prices") as called:
			sale_prices.queue_due_stores()
		called.assert_not_called()
		self.assertEqual((self.sales_listed(), self.medusa.calls), ([], []))
		self.assertIsNone(self.note(connection))

	def test_a_sale_goes_with_its_days_and_a_pack_costs_its_units(self):
		last = add_days(self.today, 5)
		self.sale("TP_ROPE", 100, last=last)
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
		self.assertNotIn("rules", there)
		self.assertEqual(
			frappe.db.get_value(
				sale_prices.SALE, {"external_instance": self.store.name}, "medusa_price_list_id"
			),
			there["id"],
		)

	def test_sales_with_other_days_have_lists_of_their_own_and_one_taken_out_leaves_the_store(self):
		self.sale("TP_ROPE", 100)
		later = self.sale("TP_NAIL", 9, first=add_days(self.today, 3), last=add_days(self.today, 4))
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
		self.sale("TP_ROPE", 100, last=self.today)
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
		self.sale("TP_NAIL", 12)
		connection = self.connect_sales()
		self.assertEqual(self.work(connection).listed, 0)
		self.assertIn("not below the normal price: TP_NAIL", self.note(connection))

	def test_a_product_also_in_a_shop_without_the_tick_gets_no_sale(self):
		self.sale("TP_ROPE", 100)
		self.medusa.catalogue[0]["sales_channels"].append({"id": OTHER_SHOP})
		connection = self.connect_sales()
		self.assertEqual(self.work(connection).listed, 0)
		self.assertIn("without Sale Prices ticked: TP_ROPE", self.note(connection))
		frappe.db.set_value("Bridge Medusa Channel", {"parent": connection}, "sale_prices", 1)
		self.assertEqual(self.work(connection).listed, 1)
		self.go()
		# The tick taken away: the sale leaves the store with the next run.
		frappe.db.set_value("Bridge Medusa Channel", {"parent": connection}, "sale_prices", 0)
		self.assertEqual(self.work(connection).listed, 1)
		self.go()
		self.assertEqual(self.at_store(), [("sale", {})])

	def test_a_sale_below_the_floor_needs_an_exception(self):
		self.sale("TP_ROPE", 108)
		floor = frappe.new_doc("Price Floor")
		floor.update({"item_code": "TP_ROPE", "floor_price": 95, "floor_before_vat": 95})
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

	def test_another_seller_s_price_list_in_the_currency_stops_every_sale(self):
		self.sale("TP_ROPE", 100)
		connection = self.connect_sales()
		frappe.db.set_value(CONNECTION, connection, "several_sellers", 1)
		line = frappe._dict(currency=erp.currency(), price_list="Another list")
		with patch.object(sale_prices, "seller_lines", return_value=[line]):
			self.assertEqual(self.work(connection).listed, 0)
		self.assertIn("Another list", self.note(connection))

	def test_a_lost_answer_waits_for_a_person_and_a_refused_key_says_why(self):
		self.sale("TP_ROPE", 100)
		connection = self.connect_sales()
		self.work(connection)
		self.medusa.trouble = 502
		self.go()
		[change] = self.sales_listed()
		self.assertEqual(change.status, NOT_CONFIRMED)
		self.medusa.trouble = 403
		self.assertIn("issue 64", sale_prices.send_sale_prices(self.writer(connection), self.body()).message)
		self.assertEqual(self.medusa.price_lists, {})

	def test_a_trade_price_above_today_s_sale_is_held_back(self):
		# Everyone's 120 is on sale at 100; the group's 90 is 108 with tax.
		self.sale("TP_ROPE", 100)
		self.sale("TP_NAIL", 1, first=add_days(self.today, 2))
		connection = self.connect_sales(trade=1)
		counts = self.queue(connection)
		self.assertEqual((counts.prices, counts.held_back), (1, 1))
		self.assertIn("TP_ROPE at 1: 108.0 against 100.0", self.row(connection).last_note)
		frappe.db.set_value(CONNECTION, connection, "send_sale_prices", 0)
		self.assertEqual(self.queue(connection).held_back, 0)
