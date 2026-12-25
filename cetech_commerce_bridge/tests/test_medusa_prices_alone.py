# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A price from ERPNext reaches the Medusa store while its product is open for changes in the PIM.

Where the price is worked out for a product that waits, it must be what the usual round works out for
an approved one: ``as_the_usual_round`` asks that round first, takes it back, and compares.
No store is reached: the stand-in Medusa answers.
"""

import frappe
from frappe.model.workflow import apply_workflow

from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.medusa.sellers import SELLERS
from cetech_commerce_bridge.sending import SENT
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import CONNECTION, SECOND
from cetech_commerce_bridge.tests.test_medusa_packs import PackCase
from cetech_commerce_bridge.tests.test_medusa_products import MATLAO, NEXTJS, ProductCase
from cetech_commerce_bridge.tests.test_medusa_quantity_prices import APP, WEB, pricing_rule, sales_channel
from cetech_commerce_bridge.tests.test_medusa_sale_prices import SALE_LIST, sale, sale_list
from cetech_commerce_bridge.tests.test_medusa_sellers import DOLLARS, SellersCase


class Waiting:
	"""What the tests below share. The product's title is changed while it is open, and must not go."""

	def reopen(self, model):
		model = getattr(model, "name", model)
		frappe.set_user(self.manager.name)
		apply_workflow(frappe.get_doc("PIM Product Model", model), "Reopen")
		frappe.set_user("Administrator")
		words = frappe.get_doc("PIM Localized Content", {"product_model": model})
		words.title = "Not approved yet"
		words.save()

	def rate(self, item, rate, price_list=None):
		frappe.db.set_value(
			"Item Price",
			{"item_code": item, "price_list": price_list or erp.PRICE_LIST},
			"price_list_rate",
			rate,
		)

	def round(self, connection, **which):
		counts = queue_products(connection, commit=False, **which)
		self.send_all()
		return counts

	def last(self):
		return frappe.parse_json(self.changes()[-1].payload)

	def as_the_usual_round(self, connection, model, change):
		"""Make ``change`` while the product waits; what goes is what goes for an approved product."""
		frappe.db.savepoint("usual_round")
		change()
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		usual = self.last()
		frappe.db.rollback(save_point="usual_round")
		self.reopen(model)
		self.assertEqual(queue_products(connection, commit=False).prices_alone, 0)
		change()
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.listed, counts.prices_alone, counts.not_current > 0), (0, 1, True))
		self.assertEqual(self.last(), usual)
		self.send_all()
		self.assertEqual(self.changes()[-1].status, SENT, self.said())
		self.assertEqual(queue_products(connection, commit=False).prices_alone, 0)
		return usual


class TestAPriceDoesNotWaitForTheApproval(Waiting, ProductCase):
	def lines(self, **ticks):
		return [
			{
				"medusa_sales_channel": channel,
				"sales_channel": sales_channel(name),
				**{field: int(channel in ticked) for field, ticked in ticks.items()},
			}
			for channel, name in ((MATLAO, APP), (NEXTJS, WEB))
		]

	def test_the_new_price_goes_and_the_words_and_pictures_stay_as_approved(self):
		model, _listings = self.product("pa_drill", "Drill", rate=25)
		connection = self.connect_products()
		self.round(connection)
		before = self.last()
		self.as_the_usual_round(connection, model, lambda: self.rate("PA_DRILL", 31))
		[there] = self.medusa.catalogue
		self.assertEqual(there["title"], "Drill")
		self.assertEqual(there["variants"][0]["prices"][0]["amount"], 31.0)
		after = self.last()
		after["variants"][0]["prices"] = before["variants"][0]["prices"]
		self.assertEqual(after, before)
		self.rate("PA_DRILL", 32)
		queue_products(connection, commit=False)
		self.assertIn(
			"1 product that waits for approval in the PIM goes with today's prices",
			frappe.db.get_value(CONNECTION, connection, "last_products_note"),
		)

	def test_quantity_prices_and_the_end_of_a_sale(self):
		sale_list()
		model, _listings = self.product("pa_rope", "Rope", rate=25)
		connection = self.connect_products(
			sale_price_list=SALE_LIST,
			send_sale_prices=1,
			medusa_channels=self.lines(quantity_prices=(MATLAO, NEXTJS), sale_prices=(MATLAO,)),
		)
		self.round(connection)

		def change():
			self.rate("PA_ROPE", 30)
			pricing_rule("PA_ROPE", 10, 0, "Discount Percentage", 10)
			sale("PA_ROPE", 20)

		usual = self.as_the_usual_round(connection, model, change)
		self.assertEqual([row["amount"] for row in usual["variants"][0]["prices"]], [30.0, 27.0])
		self.assertTrue(usual["variants"][0]["cetech_sale_ends"])

	def test_only_the_choices_the_store_has_and_never_a_price_of_nought(self):
		model, _listings = self.product("pa_paint", "Paint", colours=[self.red, self.blue], prepare=[0])
		connection = self.connect_products()
		self.round(connection)
		self.assertEqual([row["item"] for row in self.last()["variants"]], ["PA_PAINT-RED"])
		self.reopen(model)
		self.rate("PA_PAINT-BLUE", 40)
		self.assertEqual(self.round(connection).prices_alone, 0)
		self.rate("PA_PAINT-RED", 0)
		self.assertEqual(self.round(connection).prices_alone, 0)
		frappe.db.delete("Item Price", {"item_code": "PA_PAINT-RED"})
		self.assertEqual(self.round(connection).prices_alone, 0)
		self.price("PA_PAINT-RED", 41)
		self.assertEqual(self.round(connection).prices_alone, 1)
		self.assertEqual(
			[(row["item"], row["prices"][0]["amount"]) for row in self.last()["variants"]],
			[("PA_PAINT-RED", 41.0)],
		)

	def test_a_product_the_store_never_got_is_not_made(self):
		model, _listings = self.product("pa_new", "New")
		self.reopen(model)
		connection = self.connect_products()
		self.assertEqual(self.round(connection).prices_alone, 0)
		self.assertEqual(self.changes(), [])

	def test_a_stopped_product_gets_no_price_and_a_stop_in_one_channel_holds(self):
		stopped, _listings = self.product("pa_stopped", "Stopped", rate=25)
		off_app, _listings = self.product("pa_offapp", "Off the app", rate=25)
		lines = self.lines()
		for row, surface in zip(lines, (self.first_surface, self.second_surface), strict=True):
			row["sales_surface"] = surface.name
		connection = self.connect_products(medusa_channels=lines)
		self.round(connection)
		for model, item in ((stopped, "PA_STOPPED"), (off_app, "PA_OFFAPP")):
			self.reopen(model)
			self.rate(item, 33)
		doc = frappe.get_doc("PIM Product Model", stopped.name)
		doc.not_sold_online = 1
		doc.save()
		doc = frappe.get_doc("PIM Product Model", off_app.name)
		doc.append("not_sold_on", {"sales_surface": self.second_surface.name, "reason": "Brand rule"})
		doc.save()
		self.assertEqual(self.round(connection).prices_alone, 1)
		there = {row["title"]: row for row in self.medusa.catalogue}
		self.assertEqual(there["Stopped"]["sales_channels"], [])
		self.assertEqual(there["Off the app"]["sales_channels"], [{"id": MATLAO}])
		self.assertEqual(there["Off the app"]["variants"][0]["prices"][0]["amount"], 33.0)
		self.rate("PA_STOPPED", 34)
		self.assertEqual(self.round(connection).prices_alone, 0)
		self.assertEqual(there["Stopped"]["sales_channels"], [])

	def test_a_product_that_changed_hands_or_is_listed_nowhere_is_left(self):
		model, [listing] = self.product("pa_hands", "Changed hands", rate=25)
		connection = self.connect_products()
		self.round(connection)
		self.reopen(model)
		self.rate("PA_HANDS", 33)
		row = {"parent": connection, "sales_surface": self.first_surface.name}
		frappe.db.set_value("Bridge Medusa Surface", row, "company", SECOND)
		self.assertEqual(self.round(connection).prices_alone, 0)
		frappe.db.set_value("Bridge Medusa Surface", row, "company", erp.COMPANY)
		frappe.db.set_value("PIM Listing", listing.name, "enabled", 0)
		counts = self.round(connection)
		self.assertEqual((counts.prices_alone, counts.taken_off), (0, 1))

	def test_an_address_taken_down_since_is_not_given_again(self):
		model, _listings = self.product("pa_down", "Picture taken down", rate=25)
		connection = self.connect_products()
		self.round(connection)
		self.reopen(model)
		self.rate("PA_DOWN", 33)
		copy = frappe.get_doc(
			{
				"doctype": "Bridge Picture Copy",
				"state": "Taken Down",
				"public_url": self.last()["product"]["images"][0]["url"],
			}
		)
		copy.db_insert()
		self.assertEqual(self.round(connection).prices_alone, 0)
		frappe.db.set_value("Bridge Picture Copy", copy.name, "state", "Ready")
		self.assertEqual(self.round(connection).prices_alone, 1)

	def test_one_product_worked_out_alone_leaves_the_others(self):
		first, _listings = self.product("pa_one", "One", rate=25)
		second, _listings = self.product("pa_two", "Two", rate=25)
		connection = self.connect_products()
		self.round(connection)
		for model, item in ((first, "PA_ONE"), (second, "PA_TWO")):
			self.reopen(model)
			self.rate(item, 33)
		self.assertEqual(self.round(connection, product=second.name).prices_alone, 1)
		self.assertEqual(self.last()["product"]["title"], "Two")


class TestAPackWhileItWaits(Waiting, PackCase):
	def test_a_pack_costs_what_it_does_for_an_approved_product(self):
		model, _single, _pack = self.with_pack("pa_bolt", units=10, rate=5)
		lines = [
			{"medusa_sales_channel": channel, "sales_channel": sales_channel(name), "quantity_prices": 1}
			for channel, name in ((MATLAO, APP), (NEXTJS, WEB))
		]
		connection = self.connect_products(send_packs=1, medusa_channels=lines)
		self.round(connection)

		def change():
			self.rate("PA_BOLT", 6)
			pricing_rule("PA_BOLT", 20, 0, "Rate", 4, for_price_list=erp.PRICE_LIST)

		usual = self.as_the_usual_round(connection, model, change)
		self.assertEqual(
			[[row["amount"] for row in variant["prices"]] for variant in usual["variants"]],
			[[6.0, 4.0], [60.0, 40.0]],
		)


class TestSeveralSellersWhileItWaits(Waiting, SellersCase):
	def both_list(self, code):
		model, [listing] = self.product(code, "Comb", rate=60)
		self.also_list(listing, self.second_surface)
		self.dollars(code.upper(), 5)
		return model

	def test_each_currency_gets_its_seller_s_price(self):
		model = self.both_list("pa_comb")
		connection = self.sell()
		self.round(connection)

		def change():
			self.rate("PA_COMB", 66)
			self.rate("PA_COMB", 6, DOLLARS)

		usual = self.as_the_usual_round(connection, model, change)
		self.assertEqual(sorted(row["amount"] for row in usual["variants"][0]["prices"]), [6.0, 66.0])

	def test_a_currency_with_no_price_any_more_leaves_with_its_seller(self):
		model = self.both_list("pa_brush")
		connection = self.sell()
		self.round(connection)
		usual = self.as_the_usual_round(
			connection,
			model,
			lambda: frappe.db.delete("Item Price", {"item_code": "PA_BRUSH", "price_list": DOLLARS}),
		)
		self.assertEqual(len(usual["variants"][0]["prices"]), 1)
		self.assertEqual(
			{key for by in usual["product"]["metadata"][SELLERS].values() for key in by}, {self.here}
		)

	def test_switched_on_since_the_product_waits_for_its_approval(self):
		model = self.both_list("pa_later")
		connection = self.sell()
		frappe.db.set_value(CONNECTION, connection, "several_sellers", 0)
		frappe.db.set_value("PIM Listing", {"sales_surface": self.second_surface.name}, "enabled", 0)
		self.round(connection)
		self.reopen(model)
		self.rate("PA_LATER", 66)
		frappe.db.set_value(CONNECTION, connection, "several_sellers", 1)
		self.assertEqual(self.round(connection).prices_alone, 0)
