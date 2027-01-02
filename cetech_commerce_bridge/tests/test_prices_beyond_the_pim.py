# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Prices to the products of a WooCommerce shop that the PIM does not know, the list of what sending would
change, and a shop that works out a price of its own. No store is reached."""

import json

import frappe
from cetech_pim.tests.factories import make_item
from frappe.utils import add_to_date, now_datetime

from cetech_commerce_bridge.commerce_bridge.report.shop_prices_beside_erpnext_prices import (
	shop_prices_beside_erpnext_prices as report,
)
from cetech_commerce_bridge.sending import CANCELLED, CHANGE, NEEDS_ATTENTION, WAITING
from cetech_commerce_bridge.sending.outbox import try_again
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_prices import PriceCase
from cetech_commerce_bridge.woocommerce import connection as store_connection
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.comparison import DIFFERENCE
from cetech_commerce_bridge.woocommerce.numbers_compared import OWN_SALE, compare_numbers
from cetech_commerce_bridge.woocommerce.orders import _line_item
from cetech_commerce_bridge.woocommerce.price_first_look import FIRST
from cetech_commerce_bridge.woocommerce.price_records import PRODUCT, TICK, others, price_records
from cetech_commerce_bridge.woocommerce.prices import queue_prices, rates_in_units, sales_of

ROLL = "Beyond Roll"


class BeyondCase(PriceCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value(CONNECTION, self.connection, "shop_numbers_up_to", 780000)

	def at_the_shop(self, number, title, price, sku=None, main=None, kind=None, **values):
		"""One product of the list that was brought in, and at the stand-in shop."""
		kind = kind or ("Variation" if main else "Simple")
		doc = frappe.get_doc(
			{
				"doctype": PRODUCT,
				"external_instance": self.store.name,
				"store_id": str(number),
				"title": title,
				"kind": kind,
				"parent_product": f"{self.store.name}-{main}" if main else None,
				"sku": sku,
				"store_status": "publish",
				"regular_price": price,
				**{"last_seen_on": now_datetime(), **values},
			}
		)
		doc.flags.from_import = True
		doc.insert(ignore_permissions=True)
		self.shop.add(
			id=number, name=title, sku=sku or "", regular_price=price, sale_price=values.get("sale_price")
		)
		return doc.name

	def item_of(self, code, rate=None):
		make_item(code)
		if rate:
			self.price(code, rate)
		return code

	def tick(self, value=1):
		frappe.db.set_value(CONNECTION, self.connection, TICK, value)

	def found(self):
		return {record["path"]: (record["item"], record["why"]) for record in others(self.store.name)}


class TestWhichProducts(BeyondCase):
	def test_only_with_the_tick_does_a_price_go_to_a_product_the_pim_does_not_know(self):
		self.at_the_shop(770101, "Pump", "10.00", sku="a-word")
		self.item_of("770101", 12)
		self.assertEqual(queue_prices(self.store.name, commit=False)["listed"], 0)
		self.tick()
		self.assertEqual(queue_prices(self.store.name, commit=False)["listed"], 1)
		[change] = self.price_changes()
		self.assertEqual(process_change(change.name, commit=False), "refused")
		self.assertEqual(self.shop.writes, [])
		try_again(change.name)
		self.assertEqual(process_change(change.name, commit=False), "sent")
		self.assertEqual(self.shop.writes, [("PUT", "products/770101", {"regular_price": "12.00"})])

	def test_without_the_tick_again_what_waits_is_taken_back(self):
		self.at_the_shop(770101, "Pump", "10.00")
		self.item_of("770101", 12)
		self.tick()
		queue_prices(self.store.name, commit=False)
		self.tick(0)
		queue_prices(self.store.name, commit=False)
		self.assertEqual([row.status for row in self.price_changes()], [CANCELLED])

	def test_a_choice_goes_under_its_main_product_by_its_own_number(self):
		self.at_the_shop(770110, "Paint", None, sku="PAINT", kind="Variable")
		# WooCommerce gives a choice without a SKU its main product's.
		self.at_the_shop(770111, "Paint (Red)", "50.00", sku="PAINT", main=770110)
		self.at_the_shop(770112, "Paint (Blue)", "55.00", sku="PAINT", main=770110)
		self.item_of("PAINT")
		self.item_of("770111")
		found = self.found()
		self.assertEqual(found["products/770110/variations/770111"], ("770111", None))
		item, why = found["products/770110/variations/770112"]
		self.assertIsNone(item)
		self.assertIn("no SKU of its own", why)
		self.assertNotIn("products/770110", found)

	def test_two_products_for_one_item_get_a_price_only_when_they_show_the_same(self):
		for number, price in ((770121, "9.00"), (770122, "9.00")):
			self.at_the_shop(number, "Rope", price)
		self.item_of("ROPE-BEYOND")
		connection = frappe.get_doc(CONNECTION, self.connection)
		for number in (770121, 770122):
			connection.append("shop_numbers", {"shop_number": number, "item": "ROPE-BEYOND"})
		connection.save(ignore_permissions=True)
		self.assertEqual({item for item, _why in self.found().values()}, {"ROPE-BEYOND"})
		frappe.db.set_value(PRODUCT, f"{self.store.name}-770122", "regular_price", "11.00")
		for item, why in self.found().values():
			self.assertIsNone(item)
			self.assertIn("770121, 770122", why)

	def sold_by_the_roll(self, *numbers):
		"""Cloth that ERPNext counts in yards and the shop sells by the roll of eleven."""
		if not frappe.db.exists("UOM", ROLL):
			frappe.get_doc({"doctype": "UOM", "uom_name": ROLL}).insert()
		connection = frappe.get_doc(CONNECTION, self.connection)
		for number in numbers:
			item = frappe.get_doc("Item", self.item_of(str(number)))
			if not any(row.uom == ROLL for row in item.uoms):
				item.append("uoms", {"uom": ROLL, "conversion_factor": 11})
				item.save()
			connection.append("shop_numbers", {"shop_number": number, "item": item.name, "unit": ROLL})
		connection.save(ignore_permissions=True)

	def test_what_is_sold_by_the_roll_goes_at_the_price_of_the_roll_or_not_at_all(self):
		for number in (770181, 770182):
			self.at_the_shop(number, "Cloth", "300.00")
		self.sold_by_the_roll(770181, 770182)
		for number in (770181, 770182):
			self.price(str(number), 35)
		self.price("770181", 310, uom=ROLL)
		self.tick()
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual((counts["listed"], counts["no_price"]), (1, 1))
		[change] = self.price_changes()
		self.assertEqual(frappe.db.get_value(CHANGE, change.name, "title"), f"Price 770181 ({ROLL}): 310.00")
		shown = {row["item"]: row for row in report.rows(self.store.name, erp.PRICE_LIST)}
		self.assertEqual(
			(shown["770181"]["price"], shown["770181"]["unit"], shown["770181"]["code"]),
			(310, ROLL, report.CHANGES),
		)
		# Eleven times the price of a yard would be 385 on a live shop: it says what is missing instead.
		self.assertEqual((shown["770182"]["price"], shown["770182"]["code"]), (None, report.NO_PRICE))
		self.assertIn(f"has no price above nought for one {ROLL}", shown["770182"]["words"])
		# The price of the roll taken out of the list: what waits is taken back, with that reason.
		frappe.db.delete("Item Price", {"item_code": "770181", "uom": ROLL})
		self.assertEqual(queue_prices(self.store.name, commit=False)["taken_back"], 1)
		self.assertIn(
			f"has no price above nought for one {ROLL}",
			frappe.db.get_value(CHANGE, change.name, "decision_note"),
		)

	def test_a_sale_by_the_roll_is_the_one_that_names_the_roll(self):
		self.at_the_shop(770183, "Cloth", "310.00")
		self.sold_by_the_roll(770183)
		records = others(self.store.name)
		self.price("770183", 30)
		self.assertEqual(rates_in_units(records, erp.PRICE_LIST, sales_of), {})
		self.price("770183", 290, uom=ROLL)
		found = rates_in_units(records, erp.PRICE_LIST, sales_of)
		self.assertEqual(found["770183", ROLL].price_list_rate, 290)

	def test_what_is_asked_in_bulk_finds_what_an_order_finds(self):
		"""The short way and the orders' own function, for every kind of number and SKU."""
		for code in ("770161", "770162", "770163", "770163-WEB", "770164", "BEYOND-SKU", "BEYOND-OFF"):
			self.item_of(code)
		frappe.db.set_value("Item", "770164", "has_variants", 1)
		cases = {
			770161: "a-word",
			770162: "BEYOND-SKU",  # two Items that can be sold: a person decides
			770163: "770163",
			770164: "BEYOND-SKU",
			770165: "BEYOND-SKU",
			770166: "beyond-sku",
			770167: "nobody-knows",
			770168: None,
			790001: "BEYOND-SKU",  # above the last number that was brought in
			790002: "a-word",
		}
		for number, sku in cases.items():
			self.at_the_shop(number, "Goods", "5.00", sku=sku)
		found = self.found()
		for number, sku in cases.items():
			line = {"name": "Goods", "sku": sku, "product_id": number, "variation_id": 0}
			self.assertEqual(found[f"products/{number}"][0], _line_item(self.store.name, line)[0], number)
		self.assertEqual(found["products/770163"][0], "770163-WEB")
		self.assertEqual(found["products/770166"][0], "BEYOND-SKU")

	def test_what_gets_none(self):
		self.at_the_shop(770131, "Off", "1.00")
		self.at_the_shop(770132, "Template", "1.00")
		self.at_the_shop(770133, "Unknown", "1.00", sku="nobody-knows")
		self.at_the_shop(770134, "Draft", "1.00", store_status="draft")
		self.at_the_shop(770135, "Gone", "1.00", gone_from_store=1)
		self.item_of("770131")
		self.item_of("770132")
		frappe.db.set_value("Item", "770131", "disabled", 1)
		frappe.db.set_value("Item", "770132", "has_variants", 1)
		found = self.found()
		self.assertEqual(
			set(found), {"products/770131", "products/770132", "products/770133"}, "draft and gone stay out"
		)
		self.assertIn("switched off", found["products/770131"][1])
		self.assertIn("template", found["products/770132"][1])
		self.assertIn("waits for a person", found["products/770133"][1])
		self.tick()
		self.assertEqual(price_records(self.store.name), [])

	def test_a_product_the_pim_knows_is_the_pims_alone(self):
		_model, item = self.simple("bey-a", 770141)
		self.at_the_shop(770141, "Known", "5.00")
		self.at_the_shop(770142, "New choice of it", "5.00", main=770141)
		self.item_of("770142")
		self.tick()
		self.assertEqual(
			[(row["path"], row["item"]) for row in price_records(self.store.name)],
			[("products/770141", item)],
		)

	def test_the_tick_wants_the_shops_products_brought_in_first(self):
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.prices_beyond_the_pim = 1
		with self.assertRaisesRegex(frappe.ValidationError, "Bring in products"):
			connection.save(ignore_permissions=True)
		self.at_the_shop(770151, "Pump", "10.00")
		connection.reload()
		connection.prices_beyond_the_pim = 1
		connection.save(ignore_permissions=True)
		self.assertEqual(connection.prices_beyond_the_pim, 1)
		connection.send_prices = 0
		connection.save(ignore_permissions=True)
		self.assertEqual(connection.prices_beyond_the_pim, 0)


class TestThePriceAtTheShopIsReadFirst(BeyondCase):
	def test_a_price_the_shop_shows_already_is_not_written_again(self):
		_model, item = self.simple("bey-b", 770161)
		self.shop.add(id=770161, name="Same", sku="BEY-B", regular_price="20")
		self.price(item, 20)
		queue_prices(self.store.name, commit=False)
		[change] = self.price_changes()
		self.assertEqual(process_change(change.name, commit=False), "sent")
		self.assertEqual(self.shop.writes, [])
		self.assertIn("20.00 already", frappe.db.get_value(CHANGE, change.name, "nothing_told"))

	def test_a_reading_of_today_answers_for_a_price_that_was_never_listed_before(self):
		self.tick()
		for number, price, hours in ((770166, "20.00", 1), (770167, "20.00", 30), (770168, "19.00", 1)):
			read_on = add_to_date(now_datetime(), hours=-hours)
			self.at_the_shop(number, "Read", price, last_seen_on=read_on)
			self.item_of(str(number), 20)
		queue_prices(self.store.name, commit=False)
		for change in self.price_changes():
			process_change(change.name, commit=False)
		# Fresh and the same: the shop is not asked. Old, or another price: it is.
		self.assertEqual([path for path, _query in self.shop.reads], ["products/770167", "products/770168"])
		self.assertEqual(self.shop.writes, [])
		# Once something went, the reading is no answer any more.
		frappe.db.set_value("Item Price", {"item_code": "770166"}, "price_list_rate", 21)
		queue_prices(self.store.name, commit=False)
		self.assertEqual(process_change(self.price_changes()[-1].name, commit=False), "sent")
		self.assertEqual(self.shop.products[770166]["regular_price"], "21.00")

	def test_the_first_price_that_differs_waits_for_a_person_and_the_next_one_goes(self):
		_model, item = self.simple("bey-f", 770162)
		self.shop.add(id=770162, name="Other", sku="BEY-F", regular_price="25")
		price = self.price(item, 20)
		queue_prices(self.store.name, commit=False)
		[change] = self.price_changes()
		self.assertEqual(process_change(change.name, commit=False), "refused")
		row = frappe.db.get_value(CHANGE, change.name, ["status", "last_error_code"], as_dict=True)
		self.assertEqual((row.status, row.last_error_code), (NEEDS_ATTENTION, FIRST))
		self.assertIn(
			"The shop shows 25, and ERPNext would send 20.00", self.attempt(change.name).error_message
		)
		# While it waits, an hour later asks nothing new; another price in ERPNext waits in its place.
		self.assertEqual(queue_prices(self.store.name, commit=False)["listed"], 0)
		price.db_set("price_list_rate", 21)
		queue_prices(self.store.name, commit=False)
		newest = self.price_changes()[-1].name
		self.assertEqual(process_change(newest, commit=False), "refused")
		self.assertEqual(self.shop.writes, [])
		try_again(newest)
		self.assertEqual(process_change(newest, commit=False), "sent")
		price.db_set("price_list_rate", 22)
		queue_prices(self.store.name, commit=False)
		self.assertEqual(process_change(self.price_changes()[-1].name, commit=False), "sent")
		self.assertEqual(self.shop.products[770162]["regular_price"], "22.00")

	def test_after_another_price_list_every_price_that_differs_waits_again(self):
		"""The way back to the old prices, and forward again: a stand-in nobody released stays here."""
		before = self.another_list("Prices Of The Day Before")
		self.tick()
		for number, shown, ours in ((770171, "45.00", 1), (770172, "50.00", 60)):
			self.at_the_shop(number, "Goods", shown)
			self.item_of(str(number), ours)
			self.price(str(number), float(shown), price_list=before)
		self.assertEqual(self.all_go(), {"770171": "refused", "770172": "refused"})
		try_again(self.price_changes()[-1].name)
		self.assertEqual(process_change(self.price_changes()[-1].name, commit=False), "sent")
		# Back: the released one waits as well, and the shop shows the other one's price already.
		self.choose(before)
		self.assertEqual(self.all_go(), {"770171": "sent", "770172": "refused"})
		self.assertEqual(self.shop.products[770172]["regular_price"], "60.00")
		try_again(self.price_changes()[-1].name)
		process_change(self.price_changes()[-1].name, commit=False)
		self.assertEqual(self.shop.products[770172]["regular_price"], "50.00")
		# Forward: the stand-in waits. The price that went from this list before goes by itself.
		self.choose(erp.PRICE_LIST)
		self.assertEqual(self.all_go(), {"770171": "refused", "770172": "sent"})
		self.assertEqual(self.shop.products[770171]["regular_price"], "45.00")
		self.assertEqual(self.shop.products[770172]["regular_price"], "60.00")

	def another_list(self, name):
		currency = frappe.db.get_value("Price List", erp.PRICE_LIST, "currency")
		values = {"doctype": "Price List", "price_list_name": name, "currency": currency, "selling": 1}
		return frappe.get_doc(values).insert(ignore_permissions=True).name

	def choose(self, price_list):
		frappe.db.set_value(CONNECTION, self.connection, "store_price_list", price_list)

	def all_go(self):
		"""What becomes of the newest price of each product."""
		queue_prices(self.store.name, commit=False)
		newest = {}
		for change in self.price_changes():
			if change.status == WAITING:
				newest[frappe.parse_json(change.payload)["item"]] = change.name
		return {item: process_change(name, commit=False) for item, name in newest.items()}

	def test_a_product_without_a_price_gets_its_first_alone_only_when_its_page_was_sent_from_here(self):
		for number, shown, ours, outcome in (
			(770163, "", False, "refused"),
			(770164, "0.00", False, "refused"),
			(770165, "", True, "sent"),
		):
			_model, item = self.simple(f"bey-n{number}", number)
			self.shop.add(id=number, name="No price", sku=f"N{number}", regular_price=shown)
			self.price(item, 20)
			if ours:
				self.page_sent(number)
			queue_prices(self.store.name, commit=False)
			change = self.price_changes()[-1]
			self.assertEqual(process_change(change.name, commit=False), outcome, number)
			if outcome == "refused":
				said = self.attempt(change.name).error_message
				self.assertIn("The shop shows {} for it".format(shown or "no price"), said)
				self.assertIn("Otherwise leave it here", said)
		self.assertEqual(len(self.shop.writes), 1)


class TestWhatSendingWouldChange(BeyondCase):
	def rows(self, **filters):
		_columns, rows, words = report.execute({"store": self.store.name, **filters})
		return {row["number"]: row for row in rows}, words

	def test_every_product_on_sale_is_listed_with_what_would_happen(self):
		_model, item = self.simple("bey-c", 770171)
		self.price(item, 8)
		self.at_the_shop(770171, "Known", "8")
		for number, title, price, rate in (
			(770172, "Dearer", "10.00", 12),
			(770173, "No price here", "10.00", None),
			(770174, "On sale there", "10.00", 10),
			(770176, "A stand-in", "10.00", 1),
			(770177, "Nobody can buy it", None, 9),
		):
			self.at_the_shop(number, title, price, sale_price="7.00" if number == 770174 else None)
			self.item_of(str(number), rate)
		self.at_the_shop(770175, "Unknown", "3.00")
		rows, words = self.rows()
		self.assertEqual(
			{number: row["code"] for number, row in rows.items()},
			{
				"770172": report.CHANGES,
				"770173": report.NO_PRICE,
				"770174": report.SHOPS_OWN_SALE,
				"770175": report.NO_ITEM,
				"770176": report.EXACTLY_ONE,
				"770177": report.NOT_PRICED,
			},
		)
		self.assertNotIn("Outgoing Changes", rows["770174"]["words"])
		self.assertEqual(
			(rows["770172"]["difference"], rows["770172"]["words"]),
			(2, "From 10.00 to 12.00. The first time, it waits in Outgoing Changes for a person."),
		)
		self.assertIn("7 products and choices are on sale at the shop", words)
		self.assertIn("5 of them are not in the PIM", words)
		every, _words = self.rows(show="Everything")
		self.assertEqual((every["770171"]["code"], every["770171"]["in_the_pim"]), (report.SAME, 1))
		self.assertEqual(self.shop.writes, [])

	def test_a_waiting_price_says_which_product_it_is_for(self):
		"""Where the code is a number, whoever releases a price knows the product by its name only."""
		for number, name in ((770186, "Claw Hammer 16oz"), (770187, None), (770188, "Long name " * 13)):
			self.at_the_shop(number, "At the shop", "10.00")
			self.item_of(str(number), 12)
			if name:
				frappe.db.set_value("Item", str(number), "item_name", name)
		self.tick()
		queue_prices(self.store.name, commit=False)
		titles = {
			title.split(" ")[1].rstrip(":"): title
			for title in frappe.get_all(CHANGE, {"external_instance": self.store.name}, pluck="title")
		}
		self.assertEqual(titles["770186"], "Price 770186 Claw Hammer 16oz: 12.00")
		self.assertEqual(titles["770187"], "Price 770187: 12.00")
		self.assertTrue(titles["770188"].startswith("Price 770188 Long name"))
		self.assertTrue(titles["770188"].endswith(": 12.00"), "the price is never what is cut off")

	def test_a_sale_price_of_the_shop_is_still_named_while_a_price_waits(self):
		"""Seen on staging: the line said only that the price would change, and whoever released it did not
		read that customers go on paying the shop's sale price."""
		self.at_the_shop(770178, "On sale there", "10.00", sale_price="7.00")
		self.item_of("770178", 12)
		self.tick()
		queue_prices(self.store.name, commit=False)
		self.assertEqual(len(self.price_changes()), 1)
		line = self.rows()[0]["770178"]
		self.assertEqual(line["code"], report.SHOPS_OWN_SALE)
		self.assertIn("Customers pay the sale price 7.00", line["words"])
		self.assertIn("ERPNext's 12.00 is in Outgoing Changes", line["words"])

	def test_a_price_sent_after_the_reading_is_what_the_shop_shows_and_one_changed_there_later_is_named(self):
		name = self.at_the_shop(770177, "Pump", "", last_seen_on=add_to_date(now_datetime(), hours=-1))
		self.item_of("770177", 12)
		self.page_sent(770177)
		self.tick()
		queue_prices(self.store.name, commit=False)
		self.assertIn("in Outgoing Changes", self.rows()[0]["770177"]["words"])
		self.assertEqual(process_change(self.price_changes()[0].name, commit=False), "sent")
		self.assertEqual(self.rows()[0], {})
		self.assertEqual(self.rows(show="Everything")[0]["770177"]["shop_price"], 12)
		frappe.db.set_value(
			PRODUCT, name, {"regular_price": "9.00", "last_seen_on": add_to_date(now_datetime(), hours=1)}
		)
		self.assertIn("ERPNext sent 12.00 before", self.rows()[0]["770177"]["words"])

	def test_a_shop_whose_products_were_never_read_says_what_to_do(self):
		rows, words = self.rows()
		self.assertEqual(rows, {})
		self.assertIn("Press Bring in products", words)


class TestAShopThatMakesItsOwnPrice(BeyondCase):
	def settings(self, taxes, inside):
		answers = {
			"settings/general/woocommerce_calc_taxes": taxes,
			"settings/tax/woocommerce_prices_include_tax": inside,
		}

		class Client:
			def get(self, path, params=None):
				return frappe._dict(data={"value": answers[path]})

		return Client()

	def test_only_a_shop_that_adds_tax_to_prices_without_it_adds_tax_on_top(self):
		for taxes, inside, on_top in (
			("no", "no", False),
			("yes", "yes", False),
			("yes", "no", True),
			(None, None, None),
		):
			self.assertIs(store_connection.adds_tax_on_top(self.settings(taxes, inside)), on_top)

	def test_no_price_goes_while_the_shop_adds_tax_on_top_and_what_waits_is_taken_back(self):
		_model, item = self.simple("bey-d", 770181)
		self.price(item, 20)
		queue_prices(self.store.name, commit=False)
		self.assertEqual([row.status for row in self.price_changes()], [WAITING])
		frappe.db.set_value(CONNECTION, self.connection, "adds_tax_on_top", 1)
		self.assertEqual(queue_prices(self.store.name, commit=False)["listed"], 0)
		self.assertEqual([row.status for row in self.price_changes()], [CANCELLED])
		self.assertIn("customers would pay it twice", self.prices_note())
		frappe.db.set_value(CONNECTION, self.connection, "adds_tax_on_top", 0)
		self.assertEqual(queue_prices(self.store.name, commit=False)["listed"], 1)

	def test_a_sale_price_typed_at_the_shop_is_named_once_a_day_until_it_is_gone(self):
		_model, item = self.simple("bey-e", 770191)
		self.shop.add(id=770191, name="Sale", sku="BEY-E", regular_price="20.00", sale_price="15.00")
		self.price(item, 20)
		queue_prices(self.store.name, commit=False)
		process_change(self.price_changes()[0].name, commit=False)
		self.assertEqual(compare_numbers(self.store.name, commit=False).own_sales, 1)
		[line] = self.own_sales()
		self.assertEqual(line.state, "Open")
		self.assertIn("a sale price of 15.00 at the shop, beside the normal price 20.00", line.detail)
		self.assertEqual(self.shop.products[770191]["sale_price"], "15.00")
		self.shop.products[770191]["sale_price"] = ""
		self.assertEqual(compare_numbers(self.store.name, commit=False).own_sales, 0)
		self.assertEqual(self.own_sales()[0].state, "No Longer True")

	def own_sales(self):
		return frappe.get_all(
			DIFFERENCE,
			filters={"external_instance": self.store.name, "kind": OWN_SALE},
			fields=["state", "detail"],
		)


class TestTheListIsWellFormed(BeyondCase):
	def test_a_price_beyond_the_pim_carries_the_same_key_as_one_of_the_pims(self):
		self.at_the_shop(770201, "Pump", "10.00")
		self.item_of("770201", 12)
		self.tick()
		queue_prices(self.store.name, commit=False)
		[change] = self.price_changes()
		self.assertEqual(change.business_key, "price:product:770201")
		self.assertEqual(json.loads(change.payload)["price_list"], erp.PRICE_LIST)
