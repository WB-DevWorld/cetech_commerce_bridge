# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""One product sold by several companies at one Medusa store (medusa/sellers.py; Frank, 24 Dec 2026).

The tests' first company stands for the shop company, the second for a business that sells its own
goods too. No store is reached: the stand-in Medusa answers.
"""

from unittest.mock import patch as unittest_patch

import frappe
from cetech_pim.publication.snapshots import prepare_publication_snapshot
from cetech_pim.tests.factories import make_item, make_listing, make_offer

from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa.order_messages import order_changed
from cetech_commerce_bridge.medusa.orders import split_by_company
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.medusa.sellers import SELLERS, agree, companies_of, offers
from cetech_commerce_bridge.medusa.stock import STOCK, queue_stock
from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import (
	CONNECTION,
	FRONT,
	ORDER,
	OTHER,
	SECOND,
	SECOND_ABBR,
	Answer,
	OrderCase,
)
from cetech_commerce_bridge.tests.test_medusa_products import MATLAO, NEXTJS, ProductCase
from cetech_commerce_bridge.tests.test_quantity_prices import pricing_rule
from cetech_commerce_bridge.tests.test_sales_channel import APP, WEB, sales_channel
from cetech_commerce_bridge.woocommerce.stock import may_be_sold, not_yet_booked

DOLLARS = "_Bridge Test Dollars"
OWN = "_Bridge Test Own Prices"
OTHER_CURRENCY = "USD"


def price_list(name, currency):
	if not frappe.db.exists("Price List", name):
		frappe.db.set_value("Currency", currency, "enabled", 1)
		frappe.get_doc(
			{"doctype": "Price List", "price_list_name": name, "selling": 1, "currency": currency}
		).insert(ignore_permissions=True)
	return name


def line(channel, company, surface, prices):
	return {
		"medusa_sales_channel": channel,
		"company": company,
		"sales_surface": surface,
		"price_list": prices,
	}


class SellersCase(ProductCase):
	def setUp(self):
		super().setUp()
		price_list(DOLLARS, OTHER_CURRENCY)
		price_list(OWN, erp.currency())
		self.medusa.channel_companies = {MATLAO: ["first", "second"], NEXTJS: ["first", "second"]}
		self.surfaces = [
			{"sales_surface": self.first_surface.name, "company": erp.COMPANY},
			{"sales_surface": self.second_surface.name, "company": SECOND},
		]
		# On Matlao the second company sells what is on its own surface; the first sells the rest.
		self.lines = [
			line(MATLAO, SECOND, self.second_surface.name, erp.PRICE_LIST),
			line(MATLAO, erp.COMPANY, self.first_surface.name, erp.PRICE_LIST),
			line(MATLAO, SECOND, self.first_surface.name, DOLLARS),
			line(NEXTJS, SECOND, self.second_surface.name, erp.PRICE_LIST),
			line(NEXTJS, SECOND, self.first_surface.name, DOLLARS),
		]
		self.here = erp.currency().lower()
		for location in self.medusa.locations:
			location["sales_channels"] = [{"id": MATLAO}, {"id": NEXTJS}]

	def sell(self, lines=None, **values):
		return self.connect_products(
			self.surfaces, several_sellers=1, medusa_sellers=lines or self.lines, **values
		)

	def also_list(self, listing, surface):
		twice = make_listing(listing.sellable_offer, surface.name, locale="en-GH", audiences=["retail"])
		self.approve(twice)
		prepare_publication_snapshot(twice.name)

	def dollars(self, item, rate, prices=DOLLARS):
		frappe.get_doc(
			{"doctype": "Item Price", "item_code": item, "price_list": prices, "price_list_rate": rate}
		).insert(ignore_permissions=True)

	def body(self):
		return frappe.parse_json(self.changes()[-1].payload)

	def who(self, body=None):
		"""{channel: {currency: company word}} of the first variant."""
		told = (body or self.body())["variants"][0][SELLERS]
		return {
			channel: {currency: row["company"] for currency, row in by.items()}
			for channel, by in told.items()
		}


class TestWhoSells(SellersCase):
	def test_the_currency_decides_and_a_company_s_own_surface_goes_first(self):
		_model, [listing] = self.product("ms_comb", "Comb", rate=60)
		self.also_list(listing, self.second_surface)
		self.dollars("MS_COMB", 5)
		connection = self.sell()
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.two_companies, counts.listed), (0, 1))
		body = self.body()
		both = {self.here: "second", "usd": "second"}
		self.assertEqual(self.who(), {MATLAO: both, NEXTJS: both})
		self.assertEqual(
			sorted((row["currency_code"], row["amount"]) for row in body["variants"][0]["prices"]),
			sorted([(self.here, 60.0), ("usd", 5.0)]),
		)
		self.assertEqual(sorted(row["id"] for row in body["product"]["sales_channels"]), [MATLAO, NEXTJS])
		self.send_all()
		[made] = self.medusa.catalogue
		[variant] = made["variants"]
		self.assertEqual(variant["metadata"][SELLERS], body["variants"][0][SELLERS])
		# One stock level, however many sell it.
		[item] = self.medusa.items
		self.assertEqual([level["location_id"] for level in item["location_levels"]], [FRONT])

	def test_what_is_not_on_its_own_surface_the_shop_company_sells(self):
		self.product("ms_soap", "Soap", rate=60)
		self.dollars("MS_SOAP", 5)
		queue_products(self.sell(), commit=False)
		# In the second shop nobody sells it in the first currency, so it stays out of that shop.
		self.assertEqual(self.who(), {MATLAO: {self.here: "first", "usd": "second"}})
		self.assertEqual([row["id"] for row in self.body()["product"]["sales_channels"]], [MATLAO])

	def test_with_no_dollar_price_it_is_sold_in_one_currency_only(self):
		self.product("ms_wax", "Wax", rate=60)
		queue_products(self.sell(), commit=False)
		self.assertEqual(self.who(), {MATLAO: {self.here: "first"}})
		self.assertEqual(self.body()["product"]["metadata"]["company"], "first")

	def test_two_prices_in_one_currency_keep_the_product_out_of_the_lower_shop(self):
		_model, [listing] = self.product("ms_oil", "Oil", rate=60)
		self.also_list(listing, self.second_surface)
		self.dollars("MS_OIL", 55, OWN)
		lines = [
			line(MATLAO, erp.COMPANY, self.first_surface.name, erp.PRICE_LIST),
			line(NEXTJS, SECOND, self.second_surface.name, OWN),
		]
		connection = self.sell(lines)
		counts = queue_products(connection, commit=False)
		self.assertEqual(counts.shops_differ, 1)
		self.assertEqual(self.who(), {MATLAO: {self.here: "first"}})
		self.assertEqual(self.body()["variants"][0]["prices"], [{"currency_code": self.here, "amount": 60.0}])
		self.assertIn("different prices", frappe.db.get_value(CONNECTION, connection, "last_products_note"))

	def test_a_shop_not_linked_to_where_the_stock_shows_is_named(self):
		for location in self.medusa.locations:
			location["sales_channels"] = [{"id": MATLAO}] if location["id"] == FRONT else []
		_model, [listing] = self.product("ms_net", "Net", rate=60)
		lines = [line(MATLAO, erp.COMPANY, self.first_surface.name, erp.PRICE_LIST), self.lines[0]]
		connection = self.sell(lines)
		self.assertEqual(queue_products(connection, commit=False).stock_not_linked, 0)
		# Listed only for the second company, whose location no shop is linked to: said, by name.
		frappe.db.set_value("PIM Listing", listing.name, "enabled", 0)
		self.also_list(listing, self.second_surface)
		self.assertEqual(queue_products(connection, commit=False).stock_not_linked, 1)
		note = frappe.db.get_value(CONNECTION, connection, "last_products_note")
		self.assertIn("cannot be bought in a shop that lists it", note)
		self.assertIn(f"not linked to the sales channel {MATLAO}", note)

	def test_a_seller_the_channel_does_not_list_sells_nothing_there(self):
		self.medusa.channel_companies = {MATLAO: ["first"], NEXTJS: ["second"]}
		self.product("ms_pin", "Pin", rate=60)
		connection = self.sell()
		queue_products(connection, commit=False)
		self.assertEqual(self.who(), {MATLAO: {self.here: "first"}})
		self.assertIn("does not list", frappe.db.get_value(CONNECTION, connection, "last_products_note"))

	def test_kept_off_the_shop_company_s_surface_the_owner_still_sells_it(self):
		model, [listing] = self.product("ms_tea", "Tea", rate=60)
		self.also_list(listing, self.second_surface)
		model.reload()
		model.append("not_sold_on", {"sales_surface": self.first_surface.name, "reason": "Only by its owner"})
		model.save()
		queue_products(self.sell(), commit=False)
		self.assertEqual(self.who(), {MATLAO: {self.here: "second"}, NEXTJS: {self.here: "second"}})

	def test_not_sold_online_takes_it_out_of_every_shop(self):
		model, _listings = self.product("ms_salt", "Salt", rate=60)
		connection = self.sell()
		queue_products(connection, commit=False)
		self.send_all()
		model.reload()
		model.not_sold_online = 1
		model.save()
		queue_products(connection, commit=False)
		self.assertEqual(self.body()["product"]["sales_channels"], [])

	def test_switching_it_off_takes_the_sellers_back(self):
		self.product("ms_cup", "Cup", rate=60)
		connection = frappe.get_doc(CONNECTION, self.sell())
		queue_products(connection.name, commit=False)
		self.send_all()
		connection.reload()
		connection.several_sellers = 0
		connection.save()
		queue_products(connection.name, commit=False)
		body = self.body()
		self.assertEqual(body["product"]["metadata"][SELLERS], {})
		self.assertEqual(body["variants"][0][SELLERS], {})

	def test_quantity_prices_go_only_when_all_sellers_in_the_currency_have_the_same(self):
		_model, [listing] = self.product("ms_box", "Box", rate=60)
		self.also_list(listing, self.second_surface)
		lines = [
			line(MATLAO, erp.COMPANY, self.first_surface.name, erp.PRICE_LIST),
			line(NEXTJS, SECOND, self.second_surface.name, erp.PRICE_LIST),
		]
		ticked = [
			{"medusa_sales_channel": channel, "sales_channel": sales_channel(name), "quantity_prices": 1}
			for channel, name in ((MATLAO, APP), (NEXTJS, WEB))
		]
		connection = self.sell(lines, medusa_channels=ticked)
		step = {"currency_code": self.here, "amount": 50.0, "min_quantity": 10, "max_quantity": None}
		steps = {erp.COMPANY: [step], SECOND: [step]}
		with unittest_patch(
			"cetech_commerce_bridge.medusa.sellers.quantity_steps",
			side_effect=lambda item, price, prices, currency, company: (steps[company], 0),
		):
			queue_products(connection, commit=False)
			self.assertEqual(self.body()["variants"][0]["prices"][1:], [step])
			steps[SECOND] = []
			counts = queue_products(connection, commit=False)
		self.assertEqual(len(self.body()["variants"][0]["prices"]), 1)
		self.assertEqual(counts.quantity_rules_left_out, 1)

	def test_a_pack_takes_its_units_quantity_price_in_each_currency(self):
		model, [listing] = self.product("ms_pack", "Screw", rate=5)
		self.also_list(listing, self.second_surface)
		self.dollars("MS_PACK", 2)
		sku = frappe.db.get_value("PIM SKU", {"product_model": model.name}, "name")
		pack = make_offer("ms_pack-box", sku, "Box of 10", quantity=10)
		boxed = make_listing(pack.name, self.first_surface.name, locale="en-GH", audiences=["retail"])
		self.approve(boxed)
		prepare_publication_snapshot(boxed.name)
		self.also_list(boxed, self.second_surface)
		pricing_rule("MS_PACK", 10, 0, "Rate", 4, for_price_list=erp.PRICE_LIST)
		pricing_rule(
			"MS_PACK", 50, 0, "Rate", 1, for_price_list=DOLLARS, currency=OTHER_CURRENCY, company=SECOND
		)
		lines = [
			line(channel, company, surface.name, prices)
			for channel in (MATLAO, NEXTJS)
			for company, surface, prices in (
				(erp.COMPANY, self.first_surface, erp.PRICE_LIST),
				(SECOND, self.second_surface, DOLLARS),
			)
		]
		ticked = [
			{"medusa_sales_channel": channel, "sales_channel": sales_channel(name), "quantity_prices": 1}
			for channel, name in ((MATLAO, APP), (NEXTJS, WEB))
		]
		queue_products(self.sell(lines, medusa_channels=ticked, send_packs=1), commit=False)
		_unit, box = self.body()["variants"]
		dollars = OTHER_CURRENCY.lower()
		self.assertCountEqual(
			box["prices"],
			[
				{"currency_code": self.here, "amount": 40.0},
				{"currency_code": dollars, "amount": 20.0},
				{"currency_code": dollars, "amount": 10.0, "min_quantity": 5, "max_quantity": None},
			],
		)

	def test_off_nothing_sent_names_sellers(self):
		self.product("ms_cap", "Cap", rate=60)
		queue_products(self.connect_products(self.surfaces, medusa_sellers=self.lines), commit=False)
		self.assertNotIn(SELLERS, self.changes()[0].payload)

	def test_the_form_refuses_a_surface_nobody_sells(self):
		with self.assertRaisesRegex(frappe.ValidationError, "has no line for"):
			self.sell(self.lines[1:3])
		with self.assertRaisesRegex(frappe.ValidationError, "same line twice"):
			self.sell([*self.lines, self.lines[0]])


class TestAgree(ProductCase):
	def test_the_line_nearest_the_top_keeps_its_price(self):
		def at(channel, currency, price, rank):
			return frappe._dict(channel=channel, currency=currency, price=price, rank=rank)

		found = {
			"A": {
				"one": {"GHS": at("one", "GHS", "10.00", 0), "USD": at("one", "USD", "1.00", 2)},
				"two": {"GHS": at("two", "GHS", "11.00", 1)},
				"three": {"GHS": at("three", "GHS", "10.00", 3), "USD": at("three", "USD", "1.00", 4)},
			}
		}
		kept, prices = agree(found, ["three", "two", "one"])
		self.assertEqual(kept, ["one", "three"])
		self.assertEqual(
			{key: row.price for key, row in prices["A"].items()}, {"GHS": "10.00", "USD": "1.00"}
		)
		self.assertEqual(agree({"A": {}}, ["one"]), ([], {"A": {}}))
		self.assertEqual(offers([], {"A": ("X", {"s"}, 1)}), {"A": {}})


class TestOrdersOfSeveralSellers(OrderCase):
	"""An order's lines go to the seller the shop was told of, not to the location that holds the goods."""

	def setUp(self):
		super().setUp()
		self.sellers = {
			MATLAO: {erp.currency().lower(): {"company": "second", "company_name": SECOND}},
		}
		answer = self.medusa.request

		def with_variants(method, url, **kwargs):
			if method == "GET" and url.endswith("/products/prod_DRILL"):
				if self.sellers == "gone":
					return answer(method, url.replace("products/prod_DRILL", "nothing"), **kwargs)
				reply = answer(method, url, **kwargs)
				data = reply.json()
				data["product"]["variants"] = [
					{"id": "variant_D", "sku": self.drill, "metadata": {SELLERS: self.sellers}}
				]
				data["product"]["sales_channels"] = [{"id": channel} for channel in self.channels]
				return reply
			return answer(method, url, **kwargs)

		self.channels = [MATLAO]
		self.enterContext(
			unittest_patch("cetech_commerce_bridge.medusa.client.requests.request", side_effect=with_variants)
		)
		self.switch(1)

	def switch(self, on):
		frappe.db.set_value(CONNECTION, self.connection, "several_sellers", on)

	def read(self, **values):
		record = self.order(paint=False)
		record.update(sales_channel_id=MATLAO, **values)
		medusa_orders.read_orders(self.store.name, commit=False)
		return record

	def message(self, kind="order.placed"):
		"""The same order, named in Medusa's signed message (``medusa/order_messages.py``)."""
		record = self.order(paint=False)
		record.update(sales_channel_id=MATLAO)
		answer = self.medusa.request

		def one_order(method, url, **kwargs):
			if method == "GET" and url.endswith("/orders/" + record["id"]):
				return Answer(200, {"order": record})
			return answer(method, url, **kwargs)

		self.medusa.request = one_order
		self.addCleanup(setattr, self.medusa, "request", answer)
		result = order_changed(
			{"store": self.store.name, "topic": "medusa." + kind, "payload": {"order_id": record["id"]}}
		)
		self.assertEqual(result.outcome, "Handled", result.message)
		return record

	def in_the_seller_s_books(self):
		[part] = self.parts()
		self.assertEqual(part.order_company, SECOND)
		self.assertEqual(part.order_warehouse, f"Medusa Other - {SECOND_ABBR}")
		kept = frappe.parse_json(frappe.db.get_value(ORDER, part.name, "store_record"))["cetech_part"]
		self.assertEqual((kept.get("by_seller"), kept["location"]["id"], kept["held_at"]), (1, OTHER, FRONT))

	def test_an_order_that_comes_by_message_goes_to_the_seller_too(self):
		"""Bridge issue 143: the message asked the stock location, not the seller."""
		self.message()
		self.in_the_seller_s_books()

	def test_a_message_and_then_the_reading_keep_it_with_the_seller(self):
		self.message()
		medusa_orders.read_orders(self.store.name, commit=False)
		self.in_the_seller_s_books()

	def test_the_reading_and_then_a_message_keep_it_with_the_seller(self):
		self.read()
		self.in_the_seller_s_books()
		self.message(kind="order.updated")
		self.in_the_seller_s_books()

	def test_with_the_switch_off_a_message_reads_the_location_as_before(self):
		self.switch(0)
		self.message()
		[part] = self.parts()
		self.assertEqual(part.order_company, erp.COMPANY)

	def test_the_seller_s_books_are_used_and_the_goods_stay_where_they_are_held(self):
		self.read()
		[part] = self.parts()
		self.assertEqual(part.order_company, SECOND)
		self.assertEqual(part.order_warehouse, f"Medusa Other - {SECOND_ABBR}")
		# The delivery's location is the first company's; the one seller of the order takes it.
		self.assertEqual(part.total, 930)
		kept = frappe.parse_json(frappe.db.get_value(ORDER, part.name, "store_record"))["cetech_part"]
		self.assertEqual((kept["location"]["id"], kept["held_at"]), (OTHER, FRONT))

	def test_the_draft_is_in_the_seller_s_books_at_its_own_price_list(self):
		self.enterContext(
			unittest_patch("cetech_commerce_bridge.medusa.orders.price_list_of", return_value=erp.PRICE_LIST)
		)
		frappe.db.set_value(CONNECTION, self.connection, "order_price_list", None)
		frappe.db.set_value("Company", SECOND, "default_currency", erp.currency())
		record = self.read()
		record["items"][0]["tax_total"] = 0
		record["shipping_methods"] = []
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE, self.parts())
		draft = frappe.get_doc("Sales Order", self.parts()[0].sales_order)
		self.assertEqual((draft.company, draft.docstatus), (SECOND, 0))
		self.assertEqual((draft.selling_price_list, draft.grand_total), (erp.PRICE_LIST, 900))
		self.assertEqual(draft.items[0].warehouse, f"Medusa Other - {SECOND_ABBR}")

	def test_read_again_after_the_seller_changed_the_order_stays_with_its_company(self):
		self.read()
		self.sellers = {MATLAO: {erp.currency().lower(): {"company": "first"}}}
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual([part.order_company for part in self.parts()], [SECOND])
		# Also once the switch is off again.
		self.switch(0)
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual([part.order_company for part in self.parts()], [SECOND])

	def test_an_order_kept_before_the_switch_stays_where_it_was(self):
		self.switch(0)
		self.read()
		self.switch(1)
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual([part.order_company for part in self.parts()], [erp.COMPANY])

	def test_a_currency_nobody_sells_in_waits_for_a_person(self):
		self.read(currency_code="xof")
		[part] = self.parts()
		self.assertFalse(part.order_company)
		medusa_orders.make_sales_order(part.name)
		self.assertIn("Nobody is named to sell", self.parts()[0].problem)

	def test_sellers_taken_back_leave_the_location_to_say_who_sells(self):
		self.sellers = {}
		self.read()
		[part] = self.parts()
		kept = frappe.parse_json(frappe.db.get_value(ORDER, part.name, "store_record"))
		self.assertEqual((part.order_company, kept["cetech_part"]["problem"]), (erp.COMPANY, None))

	def test_a_product_never_sent_with_sellers_is_read_by_its_location(self):
		self.sellers, self.channels = None, []
		self.read()
		self.assertEqual([part.order_company for part in self.parts()], [erp.COMPANY])

	def test_no_seller_on_a_product_taken_out_of_the_shop_waits_for_a_person(self):
		self.sellers, self.channels = {}, []
		self.read()
		[part] = self.parts()
		self.assertFalse(part.order_company)
		medusa_orders.make_sales_order(part.name)
		self.assertIn("Nobody is named to sell", self.parts()[0].problem)

	def test_a_product_gone_from_the_store_waits_for_a_person(self):
		self.sellers = "gone"
		self.read()
		[part] = self.parts()
		self.assertFalse(part.order_company)

	def test_a_shop_that_showed_another_seller_waits_for_a_person(self):
		record = self.order(paint=False)
		record.update(sales_channel_id=MATLAO)
		record["items"][0]["metadata"] = {"cetech_seller": {"company": "first", "company_name": "First"}}
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		medusa_orders.make_sales_order(part.name)
		self.assertIn("showed the customer", self.parts()[0].problem)

	def test_the_seller_on_the_line_may_be_a_word_or_an_object(self):
		for number, shown in (("order_WORD", "second"), ("order_OBJECT", {"company": "Second"})):
			record = self.order(number, paint=False)
			record.update(sales_channel_id=MATLAO)
			record["items"][0]["metadata"] = {"cetech_seller": shown}
			medusa_orders.read_orders(self.store.name, commit=False)
			[part] = self.parts(number)
			kept = frappe.parse_json(frappe.db.get_value(ORDER, part.name, "store_record"))
			self.assertEqual((part.order_company, kept["cetech_part"]["problem"]), (SECOND, None))

	def test_off_the_location_says_who_sells(self):
		self.switch(0)
		self.read()
		self.assertEqual([part.order_company for part in self.parts()], [erp.COMPANY])
		self.assertFalse([call for call in self.medusa.calls if call[1] == "products/prod_DRILL"])

	def test_split_without_sellers_is_as_before(self):
		from cetech_commerce_bridge.medusa.client import MedusaClient
		from cetech_commerce_bridge.medusa.locations import location_map

		client = MedusaClient(self.store.name)
		[part] = split_by_company(client, self.order(paint=False), location_map(client))
		self.assertNotIn("by_seller", part)


class TestOneStockCount(SellersCase):
	def setUp(self):
		super().setUp()
		_model, [listing] = self.product("ms_jar", "Jar", rate=60)
		self.also_list(listing, self.second_surface)
		self.other = f"Medusa Other - {SECOND_ABBR}"
		self.connection = self.sell(send_stock=1)
		self.level = {"location_id": FRONT, "stocked_quantity": 0, "reserved_quantity": 0}
		self.medusa.items = [{"id": "iitem_JAR", "sku": "MS_JAR", "location_levels": [self.level]}]

	def figures(self):
		queue_stock(self.store.name, commit=False)
		found = {}
		for row in frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": STOCK},
			fields=["payload"],
			order_by="revision asc",
		):
			payload = frappe.parse_json(row.payload)
			found[payload["location_id"]] = payload["stocked_quantity"]
		return found

	def test_one_figure_counts_every_seller_s_shelf_once(self):
		erp.stock("MS_JAR", self.front, 3)
		erp.stock("MS_JAR", self.other, 10)
		self.assertEqual(companies_of(self.store.name, ["MS_JAR"]), {"MS_JAR": [erp.COMPANY, SECOND]})
		# 13 on the two shelves, less the 2 kept back.
		self.assertEqual(self.figures(), {FRONT: 11})

	def test_a_second_level_gets_only_what_the_store_holds_there(self):
		erp.stock("MS_JAR", self.front, 3)
		erp.stock("MS_JAR", self.other, 10)
		self.medusa.items[0]["location_levels"].append(
			{"location_id": OTHER, "stocked_quantity": 8, "reserved_quantity": 1}
		)
		self.assertEqual(self.figures(), {FRONT: 11, OTHER: 1})

	def test_a_sale_from_the_other_company_s_shelf_lowers_every_shop(self):
		# The first company sold 4 it does not have; the goods stand with the second.
		erp.stock("MS_JAR", self.front, 0, reserved=4)
		erp.stock("MS_JAR", self.other, 10)
		self.assertEqual(self.figures(), {FRONT: 4})
		# A WooCommerce shop that sells from the second company's shelf leaves them out too.
		self.assertEqual(not_yet_booked([self.other], {"MS_JAR"}).get("MS_JAR"), 4)
		self.assertEqual(may_be_sold("MS_JAR", [self.other]), 6)
		# And the first company's shelf is not short twice.
		self.assertFalse(not_yet_booked([self.front], {"MS_JAR"}).get("MS_JAR"))

	def test_one_company_supplying_the_other_is_one_sale(self):
		self.figures()
		erp.stock("MS_JAR", self.front, 0, reserved=4)
		# The second company's own order to supply them reserves the same 4 again.
		erp.stock("MS_JAR", self.other, 10, reserved=4)
		self.supply_order("MS_JAR", 4)
		self.assertEqual(self.figures(), {FRONT: 4})
		self.assertEqual(may_be_sold("MS_JAR", [self.other]), 6)

	def supply_order(self, item, quantity):
		"""A submitted Sales Order of the second company to the first, as the inter-company step leaves it."""
		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_Sellers Shop",
				"customer_type": "Company",
				"customer_group": "_Bridge Customers",
				"territory": "_Bridge Territory",
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			"Customer", customer.name, {"is_internal_customer": 1, "represents_company": erp.COMPANY}
		)
		order = frappe.new_doc("Sales Order")
		order.update({"name": "_SELLERS-SO", "customer": customer.name, "company": SECOND, "docstatus": 1})
		order.status = "To Deliver and Bill"
		order.append(
			"items",
			{
				"item_code": item,
				"qty": quantity,
				"stock_qty": quantity,
				"conversion_factor": 1,
				"warehouse": self.other,
				"docstatus": 1,
			},
		)
		order.db_insert()
		row = order.items[0]
		row.update({"name": "_SELLERS-SO-1", "parent": order.name})
		row.db_insert()

	def test_an_item_only_one_company_sells_is_still_counted_at_its_own(self):
		self.product("ms_lid", "Lid", rate=60)
		make_item("MS-LOOSE")
		erp.stock("MS_LID", self.front, 9)
		erp.stock("MS-LOOSE", self.front, 7)
		self.medusa.items = [
			{"id": "iitem_LID", "sku": "MS_LID", "location_levels": [dict(self.level)]},
			{"id": "iitem_LOOSE", "sku": "MS-LOOSE", "location_levels": [dict(self.level)]},
		]
		queue_stock(self.store.name, commit=False)
		sent = {
			payload["sku"]: payload["stocked_quantity"]
			for payload in map(
				frappe.parse_json, frappe.get_all(CHANGE, filters={"operation": STOCK}, pluck="payload")
			)
		}
		self.assertEqual(sent, {"MS_LID": 7, "MS-LOOSE": 5})

	def test_off_each_location_shows_its_own_warehouse(self):
		frappe.db.set_value(CONNECTION, self.connection, "several_sellers", 0)
		erp.stock("MS_JAR", self.front, 3)
		erp.stock("MS_JAR", self.other, 10)
		self.assertEqual(self.figures(), {FRONT: 1})
		erp.stock("MS_JAR", self.front, 0, reserved=4)
		self.assertFalse(not_yet_booked([self.other], {"MS_JAR"}))
