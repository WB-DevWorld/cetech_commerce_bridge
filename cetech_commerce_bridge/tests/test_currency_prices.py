# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A price for each currency to a WooCommerce shop with WPML (`woocommerce/currency_prices.py`).

No store is reached. The stand-in does with ``custom_prices`` what was read in WPML Multilingual & Multicurrency
for WooCommerce 5.9.3: kept for each currency, a sale price left out is emptied, the sale's dates always, and where WPML does not take
them they are left out in silence.
"""

import json
from unittest.mock import patch

import frappe

from cetech_commerce_bridge.sending import CANCELLED, CHANGE, SENT
from cetech_commerce_bridge.sending.outbox import try_again
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp, test_wholesale
from cetech_commerce_bridge.tests.test_wholesale import CONNECTION, MetaStore, WholesaleCase
from cetech_commerce_bridge.woocommerce.client import ReadOnlyClient, StoreUnreachable
from cetech_commerce_bridge.woocommerce.currency_prices import (
	queue_currency_prices,
	send_currency_prices_now,
)
from cetech_commerce_bridge.woocommerce.prices import queue_prices
from cetech_commerce_bridge.woocommerce.sender import CURRENCY_PRICES, PRICE

DOLLARS, CANADA, CANADA_TOO = "_Bridge USD", "_Bridge CAD", "_Bridge CAD 2"


class WpmlStore(MetaStore):
	currencies = ("CAD",)

	def request(self, method, url, json=None, **kwargs):
		prices = (json or {}).get("custom_prices")
		if prices is None:
			return super().request(method, url, json=json, **kwargs)
		rows = []
		for currency, price in prices.items():
			if currency in self.currencies:
				rows += [
					{"key": f"_regular_price_{currency}", "value": price["regular_price"]},
					{"key": f"_sale_price_{currency}", "value": price.get("sale_price", "")},
					{"key": f"_sale_price_dates_from_{currency}", "value": ""},
					{"key": f"_sale_price_dates_to_{currency}", "value": ""},
				]
		path = url.split("/wp-json/wc/v3/", 1)[1]
		product = self.products[int(path.rsplit("/", 1)[-1])]
		if "regular_price" in json:
			product["regular_price"] = json["regular_price"]
		kept = {row["key"]: row["value"] for row in product.get("meta_data", [])}
		kept.update({row["key"]: row["value"] for row in rows})
		product["meta_data"] = [{"key": key, "value": value} for key, value in kept.items()]
		self.writes.append((method, path, json))
		return test_wholesale.base.Answer(200, product)


def price_list(name, currency):
	if not frappe.db.exists("Currency", currency):
		frappe.get_doc({"doctype": "Currency", "currency_name": currency}).insert(ignore_permissions=True)
	if not frappe.db.exists("Price List", name):
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": name,
				"currency": currency,
				"selling": 1,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)


class TestCurrencyPrices(WholesaleCase):
	def setUp(self):
		with patch.object(test_wholesale, "MetaStore", WpmlStore):
			super().setUp()
		for name, currency in ((DOLLARS, "USD"), (CANADA, "CAD"), (CANADA_TOO, "CAD")):
			price_list(name, currency)
		frappe.db.set_value(CONNECTION, self.connection, "store_main_currency", "USD")
		self.tick()

	def tick(self, lists=(DOLLARS, CANADA), **values):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.set("currency_price_lists", [{"price_list": name} for name in lists])
		doc.update({"send_currency_prices": 1, **values})
		doc.save(ignore_permissions=True)

	def product(self, number, dollars=None, canada=None, **shown):
		item = self.simple(f"cur-{number}", number)
		for name, rate in ((DOLLARS, dollars), (CANADA, canada)):
			if rate:
				self.price(item, rate, name)
		self.shop.add(id=number, name=item, sku=item, **{"regular_price": "15.00", **shown})
		return item

	def round(self):
		return queue_currency_prices(self.store.name, commit=False)

	def changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": CURRENCY_PRICES},
			fields=["name", "status", "payload"],
			order_by="revision asc, creation asc",
		)

	def go(self):
		name = self.changes()[-1].name
		return process_change(name, commit=False), self.attempt(name).error_message

	def yes(self):
		"""A person looked at the first prices and pressed Try again now."""
		self.assertIn("the first prices for this product", self.go()[1])
		try_again(self.changes()[-1].name)
		return self.go()

	def rate(self, item, rate, name=CANADA):
		row = frappe.get_doc("Item Price", {"item_code": item, "price_list": name})
		row.price_list_rate = rate
		row.save(ignore_permissions=True)

	def note(self):
		return frappe.db.get_value(CONNECTION, self.connection, "last_currency_prices_note")

	def at_the_shop(self, number, key):
		return {row["key"]: row["value"] for row in self.shop.products[number]["meta_data"]}.get(key)

	def test_both_prices_go_together_and_only_when_one_changes(self):
		item = self.product(3101, 15, 20)
		frappe.db.set_value("Item", item, "item_name", "Claw Hammer")
		self.assertEqual(self.round()["listed"], 1)
		self.assertEqual(json.loads(self.changes()[0].payload)["prices"], {"USD": "15.00", "CAD": "20.00"})
		title = frappe.db.get_value(CHANGE, self.changes()[0].name, "title")
		self.assertEqual(title, f"Prices {item} Claw Hammer: USD 15.00, CAD 20.00")
		self.assertEqual(self.yes(), ("sent", "The store shows CAD 20.00, USD 15.00."))
		self.assertEqual(
			self.shop.writes,
			[
				(
					"PUT",
					"products/3101",
					{"regular_price": "15.00", "custom_prices": {"CAD": {"regular_price": "20.00"}}},
				)
			],
		)
		self.assertEqual(self.round()["unchanged"], 1)
		self.rate(item, 21)
		self.round()
		# The second one of the same price list goes by itself.
		self.assertEqual(self.go()[0], "sent")
		self.assertEqual(self.at_the_shop(3101, "_regular_price_CAD"), "21.00")

	def test_it_works_where_orders_are_booked_in_another_currency(self):
		"""FLAIROC shows dollars and books cedis: prices.py sends nothing there, and this does."""
		self.product(3102, 15, 20)
		with patch("cetech_commerce_bridge.woocommerce.prices.market_problem", return_value="USD is not GHS"):
			self.assertEqual(queue_prices(self.store.name, commit=False)["listed"], 0)
			self.assertEqual(self.round()["listed"], 1)

	def test_the_first_price_waits_where_the_shop_shows_another(self):
		self.product(3103, 15, 20, meta_data=[{"key": "_regular_price_CAD", "value": "25.00"}])
		self.round()
		end, said = self.go()
		self.assertNotEqual(end, "sent")
		self.assertIn("The shop shows CAD 25.00, and ERPNext would send CAD 20.00", said)
		self.assertEqual(self.shop.writes, [])
		try_again(self.changes()[0].name)
		self.assertEqual(self.go()[0], "sent")
		self.assertEqual(self.at_the_shop(3103, "_regular_price_CAD"), "20.00")

	def test_the_first_price_in_the_shops_own_currency_waits_where_it_has_none(self):
		self.product(3104, 15, regular_price="")
		self.round()
		self.assertIn("The shop shows USD no price", self.go()[1])

	def test_a_sale_price_of_the_shop_in_that_currency_stays(self):
		shown = [
			{"key": "_regular_price_CAD", "value": "20.00"},
			{"key": "_sale_price_CAD", "value": "18.00"},
		]
		item = self.product(3105, 15, 20, meta_data=shown)
		self.round()
		end, said = self.go()
		self.assertEqual(end, "sent")
		self.assertIn("already", said)
		self.assertEqual(self.shop.writes, [])
		frappe.db.set_value(
			"Item Price",
			{"item_code": item, "price_list": CANADA},
			"price_list_rate",
			22,
			update_modified=True,
		)
		self.round()
		self.go()
		self.assertEqual(self.at_the_shop(3105, "_regular_price_CAD"), "22.00")
		self.assertEqual(self.at_the_shop(3105, "_sale_price_CAD"), "18.00")

	def test_a_shop_that_leaves_them_out_in_silence_is_found(self):
		self.shop.currencies = ()
		self.product(3106, 15, 20)
		self.round()
		end, said = self.yes()
		self.assertNotEqual(end, "sent")
		self.assertIn("does not show CAD 20.00; it shows CAD no price of its own", said)

	def test_a_currency_without_a_price_is_left_as_the_shop_has_it(self):
		self.product(3107, 15)
		self.round()
		self.assertEqual(json.loads(self.changes()[0].payload)["prices"], {"USD": "15.00"})
		note = frappe.db.get_value(CONNECTION, self.connection, "last_currency_prices_note")
		self.assertIn("left as the shop has them: CAD 1", note)

	def test_two_lists_in_one_currency_and_two_ways_for_one_price_are_refused(self):
		with self.assertRaisesRegex(frappe.ValidationError, "are both in CAD"):
			self.tick((CANADA, CANADA_TOO))
		with self.assertRaisesRegex(frappe.ValidationError, "No price list is named"):
			self.tick(())
		frappe.db.set_value(CONNECTION, self.connection, "store_main_currency", erp.currency())
		with self.assertRaisesRegex(frappe.ValidationError, "main currency"):
			self.tick((erp.PRICE_LIST, CANADA), send_prices=1)
		# Beside Send Prices, for the other currencies only.
		self.tick((CANADA,), send_prices=1)
		self.product(3108, None, 20)
		self.round()
		self.assertEqual(json.loads(self.changes()[0].payload)["prices"], {"CAD": "20.00"})
		self.assertFalse(frappe.db.exists(CHANGE, {"external_instance": self.store.name, "operation": PRICE}))

	def test_unticked_or_with_tax_on_top_what_waits_is_taken_back(self):
		self.product(3109, 15, 20)
		self.round()
		frappe.db.set_value(CONNECTION, self.connection, "adds_tax_on_top", 1)
		self.assertEqual(self.round()["taken_back"], 1)
		self.assertEqual(self.changes()[-1].status, CANCELLED)
		frappe.db.set_value(CONNECTION, self.connection, "adds_tax_on_top", 0)
		self.round()
		self.tick(send_currency_prices=0)
		self.assertEqual(self.changes()[-1].status, CANCELLED)
		with self.assertRaises(frappe.ValidationError):
			send_currency_prices_now(self.store.name)
		self.assertFalse(frappe.db.exists(CHANGE, {"operation": CURRENCY_PRICES, "status": SENT}))

	def test_a_first_price_waits_where_the_shop_works_one_out(self):
		self.product(3110, 15, 1)
		self.round()
		self.assertIn("The shop shows CAD no price of its own, and ERPNext would send CAD 1.00", self.go()[1])
		self.assertEqual(self.shop.writes, [])
		# A page that went from here and is not on sale yet gets its prices at once.
		with patch("cetech_commerce_bridge.woocommerce.currency_prices._page_was_sent", return_value=True):
			self.product(3111, 15, 20, status="draft")
			self.round()
			self.assertEqual(self.go()[0], "sent")
			self.product(3112, 15, 20, status="publish")
			self.round()
			self.assertIn("no price of its own", self.go()[1])

	def test_a_sale_with_dates_holds_the_price_back(self):
		shown = {
			"_regular_price_CAD": "20.00",
			"_sale_price_CAD": "18.00",
			"_sale_price_dates_to_CAD": "1900000000",
		}
		rows = [{"key": key, "value": value} for key, value in shown.items()]
		item = self.product(3113, 15, 20, meta_data=rows)
		self.round()
		self.assertEqual(self.go()[0], "sent")  # the shop shows them already
		self.rate(item, 22)
		self.round()
		for _again in range(2):  # a person's Try again does not pass it either
			end, said = self.go()
			self.assertNotEqual(end, "sent")
			self.assertIn("a sale with dates, CAD 18.00", said)
			try_again(self.changes()[-1].name)
		# The price in dollars alone leaves the sale in Canada as it is.
		self.rate(item, 20)
		self.rate(item, 16, DOLLARS)
		self.round()
		self.assertEqual(self.go()[0], "sent")
		self.assertEqual(self.shop.writes, [("PUT", "products/3113", {"regular_price": "16.00"})])
		self.assertEqual(self.at_the_shop(3113, "_sale_price_dates_to_CAD"), "1900000000")

	def test_a_sale_that_the_new_price_ends_is_named(self):
		rows = [{"key": "_regular_price_CAD", "value": "20.00"}, {"key": "_sale_price_CAD", "value": "18.00"}]
		item = self.product(3114, 15, 20, meta_data=rows)
		self.round()
		self.go()
		self.rate(item, 17)
		self.round()
		self.assertIn("Its sale price CAD 18.00 was not below the new price", self.go()[1])

	def test_one_way_only_for_the_main_price_also_when_the_currency_is_learned_later(self):
		self.product(3115, 15, 20)
		self.round()
		frappe.db.set_value(CONNECTION, self.connection, "send_prices", 1)
		self.assertEqual(self.round()["taken_back"], 1)
		self.assertIn("sends that price already", self.note())
		self.assertEqual(self.changes()[-1].status, CANCELLED)

	def test_a_price_taken_out_in_erpnext_does_not_go(self):
		item = self.product(3116, 15, 20)
		self.round()
		frappe.delete_doc(
			"Item Price", frappe.db.get_value("Item Price", {"item_code": item, "price_list": CANADA})
		)
		self.assertEqual(self.round()["listed"], 1)
		self.assertEqual(json.loads(self.changes()[-1].payload)["prices"], {"USD": "15.00"})
		self.assertEqual(self.round()["unchanged"], 1)
		self.assertEqual(self.go()[0], "sent")
		self.assertNotIn("has none now", self.note())

	def test_a_price_taken_out_after_it_went_is_named(self):
		item = self.product(3117, 15, 20)
		self.round()
		self.assertEqual(self.yes()[0], "sent")
		frappe.delete_doc(
			"Item Price", frappe.db.get_value("Item Price", {"item_code": item, "price_list": CANADA})
		)
		self.assertEqual(self.round()["listed"], 0)
		self.assertIn(f"take it out at the shop. CAD: {item}.", self.note())

	def test_a_shop_that_cannot_be_read_after_the_change_is_looked_at_again(self):
		item = self.product(3118, 15, 20)
		self.round()
		self.yes()
		self.rate(item, 21)
		self.round()
		real = ReadOnlyClient.get

		def after_the_change(client, *args, **kwargs):
			if len(self.shop.writes) > 1:
				raise StoreUnreachable("ReadTimeout")
			return real(client, *args, **kwargs)

		with patch.object(ReadOnlyClient, "get", after_the_change):
			end, said = self.go()
		self.assertNotEqual(end, "sent")
		self.assertIn("could not be read afterwards", said)
		frappe.db.set_value(CHANGE, self.changes()[-1].name, "next_attempt_after", None)
		self.assertIn("already", self.go()[1])
