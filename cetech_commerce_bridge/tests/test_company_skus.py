# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A company's own SKU for an item (PIM D73, D80; `company_skus.py`): told to a Medusa shop beside
each seller, and read on an order line that carries it.

The codes are the PIM's, given to a PIM Manager. No store is reached: the stand-in Medusa answers.
"""

import json
from unittest.mock import patch

import frappe
from cetech_pim.services.company_skus import company_sku
from cetech_pim.services.sku_codes import ensure_code_counter
from cetech_pim.tests.factories import (
	make_attribute,
	make_family,
	make_group,
	make_model,
	make_offer,
	make_sku,
	make_user,
)

from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa.packs import sold_as, sold_item
from cetech_commerce_bridge.medusa.products import _company_codes, queue_products
from cetech_commerce_bridge.medusa.sellers import SELLERS, SKU_SWITCH
from cetech_commerce_bridge.medusa.stock import queue_stock
from cetech_commerce_bridge.sending import SENT
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import CONNECTION, ORDER, SECOND, OrderCase
from cetech_commerce_bridge.tests.test_medusa_prices_alone import Waiting
from cetech_commerce_bridge.tests.test_medusa_products import MATLAO, NEXTJS
from cetech_commerce_bridge.tests.test_medusa_sellers import SellersCase, line
from cetech_commerce_bridge.tests.test_sales_channel import APP, WEB, sales_channel
from cetech_commerce_bridge.woocommerce.orders import _line_item

ASKED_FOR_CODES = "cetech_pim.api.company_skus"
ASKED_WHOSE = "cetech_pim.api.company_sku_owner"


def give_code(item, company, manager):
	"""The company SKU the PIM gives ``company`` for an Item, asked for by a PIM Manager."""
	ensure_code_counter()
	version = frappe.db.get_value("PIM SKU", {"erp_item": item}, "name")
	frappe.set_user(manager)
	try:
		return company_sku(version, company, make=True)
	finally:
		frappe.set_user("Administrator")


class TestTheSellersSKU(Waiting, SellersCase):
	def soap(self, code="cs_soap"):
		"""On Matlao the first company sells it in the store's currency and the second in dollars."""
		model, _listings = self.product(code, "Soap", rate=60)
		self.dollars(code.upper(), 5)
		return model

	def test_unticked_the_sellers_are_named_exactly_as_before_and_the_pim_is_not_asked(self):
		self.soap()
		give_code("CS_SOAP", erp.COMPANY, self.manager.name)
		give_code("CS_SOAP", SECOND, self.manager.name)
		connection = self.sell()
		self.assertEqual(frappe.db.get_value(CONNECTION, connection, SKU_SWITCH), 0)
		with patch(ASKED_FOR_CODES) as asked:
			self.assertEqual(queue_products(connection, commit=False).listed, 1)
		asked.assert_not_called()
		as_before = {
			MATLAO: {
				self.here: {"company": "first", "company_name": erp.COMPANY},
				"usd": {"company": "second", "company_name": SECOND},
			}
		}
		body = self.body()
		self.assertEqual(body["variants"][0][SELLERS], as_before)
		self.assertEqual(body["product"]["metadata"][SELLERS], as_before)
		self.assertNotIn('"sku":', json.dumps(body["product"]["metadata"]))

	def test_ticked_a_seller_carries_its_company_s_sku_and_one_without_is_named_as_before(self):
		self.soap("cs_bar")
		connection = self.sell()
		queue_products(connection, commit=False)
		own_sku = self.body()["variants"][0]["sku"]
		frappe.db.set_value(CONNECTION, connection, SKU_SWITCH, 1)
		# No company has a code yet: nothing changes, and nothing is sent again.
		self.assertEqual(queue_products(connection, commit=False).unchanged, 1)
		first = give_code("CS_BAR", erp.COMPANY, self.manager.name)
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		body = self.body()
		told = {
			MATLAO: {
				self.here: {"company": "first", "company_name": erp.COMPANY, "sku": first},
				"usd": {"company": "second", "company_name": SECOND},
			}
		}
		self.assertEqual(body["variants"][0][SELLERS], told)
		self.assertEqual(body["product"]["metadata"][SELLERS], told)
		# The item's own SKU at the store is what it was, and is none of the companies' codes.
		self.assertEqual(body["variants"][0]["sku"], own_sku)
		self.assertNotEqual(own_sku, first)
		second = give_code("CS_BAR", SECOND, self.manager.name)
		self.assertNotEqual(first, second)
		queue_products(connection, commit=False)
		told[MATLAO]["usd"]["sku"] = second
		self.assertEqual(self.body()["variants"][0][SELLERS], told)
		self.send_all()
		self.assertEqual(self.changes()[-1].status, SENT, self.said())
		self.assertEqual(self.medusa.catalogue[0]["variants"][0]["metadata"][SELLERS], told)
		self.assertEqual(self.medusa.catalogue[0]["variants"][0]["sku"], own_sku)
		# A company that stops selling the item has its code switched off in the PIM: it is left out.
		frappe.db.set_value("PIM Company SKU", {"code": second}, "enabled", 0)
		queue_products(connection, commit=False)
		self.assertNotIn("sku", self.body()["variants"][0][SELLERS][MATLAO]["usd"])
		# Unticked: as it was before the box came.
		frappe.db.set_value(CONNECTION, connection, SKU_SWITCH, 0)
		queue_products(connection, commit=False)
		self.assertNotIn('"sku":', json.dumps(self.body()["product"]["metadata"]))

	def test_without_several_sellers_the_box_changes_nothing(self):
		self.product("cs_plain", "Plain Soap", rate=60)
		give_code("CS_PLAIN", erp.COMPANY, self.manager.name)
		connection = self.connect_products()
		queue_products(connection, commit=False)
		before = self.changes()[-1].payload
		frappe.db.set_value(CONNECTION, connection, SKU_SWITCH, 1)
		with patch(ASKED_FOR_CODES) as asked:
			self.assertEqual(queue_products(connection, commit=False).unchanged, 1)
		asked.assert_not_called()
		self.assertEqual([change.payload for change in self.changes()], [before])

	def test_one_seller_everywhere_adds_who_sells_and_its_sku_and_moves_nothing_else(self):
		"""The first step at a store where one company sells everything: a line for each shop and each
		surface, all of that company and at the store's own prices. Shops, prices, SKU and stock stay."""
		surfaces = [
			{"sales_surface": surface.name, "company": erp.COMPANY}
			for surface in (self.first_surface, self.second_surface)
		]
		gates = [
			{
				"medusa_sales_channel": MATLAO,
				"sales_channel": sales_channel(APP),
				"sales_surface": self.first_surface.name,
			},
			{
				"medusa_sales_channel": NEXTJS,
				"sales_channel": sales_channel(WEB),
				"sales_surface": self.second_surface.name,
			},
		]
		_model, [_one] = self.product("cs_app", "App Soap", rate=60)
		_model, [_two] = self.product("cs_web", "Web Soap", surface=self.second_surface, rate=70)
		connection = self.connect_products(surfaces, medusa_channels=gates)
		queue_products(connection, commit=False)
		self.send_all()
		queue_stock(connection, commit=False)
		self.send_all()
		before = {body["product"]["external_id"]: body for body in self._products()}
		levels = self._levels()
		self.assertEqual(len(before), 2)
		code = give_code("CS_APP", erp.COMPANY, self.manager.name)
		doc = frappe.get_doc(CONNECTION, connection)
		for channel in (MATLAO, NEXTJS):
			for surface in (self.first_surface, self.second_surface):
				doc.append("medusa_sellers", line(channel, erp.COMPANY, surface.name, erp.PRICE_LIST))
		doc.several_sellers = 1
		doc.set(SKU_SWITCH, 1)
		doc.save()
		self.assertEqual(queue_products(connection, commit=False).listed, 2)
		seller = {"company": "first", "company_name": erp.COMPANY}
		for body in self._products():
			was = before[body["product"]["external_id"]]
			[variant] = body["variants"]
			mine = (
				{**seller, "sku": code}
				if variant["sku"] == was["variants"][0]["sku"] and was["product"]["title"] == "App Soap"
				else seller
			)
			told = {row["id"]: {self.here: mine} for row in was["product"]["sales_channels"]}
			# Every shop the product is in has its entry: one without would sell it no more.
			self.assertTrue(told)
			self.assertEqual(variant.pop(SELLERS), told)
			self.assertEqual(body["product"]["metadata"].pop(SELLERS), told)
			for old in was["variants"]:
				old.pop(SELLERS, None)
			was["product"]["metadata"].pop(SELLERS, None)
			self.assertEqual(body, was)
		self.send_all()
		queue_stock(connection, commit=False)
		self.send_all()
		self.assertEqual(self._levels(), levels)

	def _products(self):
		"""The newest change of each product."""
		found = {}
		for change in self.changes():
			body = frappe.parse_json(change.payload)
			if isinstance(body, dict) and body.get("product"):
				found[body["product"]["external_id"]] = body
		return list(found.values())

	def _levels(self):
		return {
			item["sku"]: {
				level["location_id"]: level["stocked_quantity"] for level in item["location_levels"]
			}
			for item in self.medusa.items
		}

	def test_a_pack_has_no_company_sku_because_the_code_stands_for_one_unit(self):
		self.soap("cs_pack")
		give_code("CS_PACK", erp.COMPANY, self.manager.name)
		self.assertEqual(list(_company_codes({"item": "CS_PACK"})), [erp.COMPANY])
		self.assertEqual(_company_codes({"item": "CS_PACK", "pack": {"units": 10}}), {})
		self.assertEqual(_company_codes({"item": None}), {})

	def test_a_price_that_goes_alone_names_the_sellers_as_the_usual_round_does(self):
		model = self.soap("cs_wait")
		code = give_code("CS_WAIT", erp.COMPANY, self.manager.name)
		connection = self.sell(**{SKU_SWITCH: 1})
		self.round(connection)
		usual = self.as_the_usual_round(connection, model, lambda: self.rate("CS_WAIT", 66))
		self.assertEqual(usual["variants"][0][SELLERS][MATLAO][self.here]["sku"], code)


class TestAnOrderLineWithACompanysSKU(OrderCase):
	def setUp(self):
		super().setUp()
		self.manager = make_user("companysku.manager@example.test", "PIM Manager")
		group = make_group("companysku_group", "Company SKU lines")
		note = make_attribute("companysku_note", "Company SKU note", group.name, "Text")
		family = make_family("companysku_family", "Company SKU lines", [{"attribute": note.name}])
		model = make_model("companysku_model", "Company SKU drill", family.name)
		self.version = make_sku(model.name, self.drill)
		self.box = make_offer("companysku-box", self.version.name, "Box of 6", quantity=6)

	def test_every_code_that_found_its_item_before_finds_it_the_same_way_without_asking(self):
		found_before = {
			self.drill: (self.drill, 1),
			self.version.sku_code: (self.drill, 1),
			self.box.store_sku: (self.drill, 6),
		}
		with patch(ASKED_WHOSE, return_value={"item_code": self.paint, "company": SECOND}) as asked:
			for code, found in found_before.items():
				self.assertEqual(sold_item(code), found, code)
				self.assertEqual(sold_as(code), (*found, None), code)
			# WooCommerce: the Item's own code. (A line the PIM holds a store number for never gets this far.)
			self.assertEqual(_line_item(self.store.name, {"sku": self.drill}), (self.drill, 1))
			asked.assert_not_called()
		# And a code that stands for nothing still finds nothing.
		for code in ("NO-SUCH-CODE", "", None):
			self.assertEqual(sold_item(code), (None, 1))
			self.assertEqual(sold_as(code), (None, 1, None))
			self.assertEqual(_line_item(self.store.name, {"sku": code}), (None, 1))

	def test_a_company_s_sku_stands_for_one_unit_of_its_item_also_once_it_is_switched_off(self):
		code = give_code(self.drill, erp.COMPANY, self.manager.name)
		self.assertNotIn(code, (self.drill, self.version.sku_code, self.box.store_sku))
		self.assertEqual(sold_item(code), (self.drill, 1))
		self.assertEqual(sold_as(code), (self.drill, 1, erp.COMPANY))
		self.assertEqual(_line_item(self.store.name, {"sku": f" {code} "}), (self.drill, 1))
		# An old order may still carry the code of a company that stopped selling the item.
		frappe.db.set_value("PIM Company SKU", {"code": code}, "enabled", 0)
		self.assertEqual(sold_as(code), (self.drill, 1, erp.COMPANY))
		self.assertEqual(_line_item(self.store.name, {"sku": code}), (self.drill, 1))

	def line_with(self, code):
		record = self.order(paint=False)
		record["items"][0]["variant_sku"] = code
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		return part

	def test_a_line_with_the_selling_company_s_sku_becomes_a_draft_for_its_item(self):
		part = self.line_with(give_code(self.drill, erp.COMPANY, self.manager.name))
		self.assertEqual(part.order_company, erp.COMPANY)
		medusa_orders.make_sales_order(part.name)
		order = frappe.db.get_value(ORDER, part.name, ["sales_order", "problem"], as_dict=True)
		self.assertTrue(order.sales_order, order.problem)
		[line] = frappe.get_doc("Sales Order", order.sales_order).items
		self.assertEqual((line.item_code, line.qty), (self.drill, 2))

	def test_a_line_with_another_company_s_sku_waits_for_a_person(self):
		part = self.line_with(give_code(self.drill, SECOND, self.manager.name))
		# The goods are held at the first company's location, so the order is in its books.
		self.assertEqual(part.order_company, erp.COMPANY)
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.NEEDS_A_PERSON)
		order = frappe.db.get_value(ORDER, part.name, ["sales_order", "problem"], as_dict=True)
		self.assertFalse(order.sales_order)
		self.assertIn(f"which is the SKU of {SECOND} for this item", order.problem)
		self.assertIn(f"this order is in the books of {erp.COMPANY}", order.problem)
		self.assertIn("press Dealt With by Hand", order.problem)
