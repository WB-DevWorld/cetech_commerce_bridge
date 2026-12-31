# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The SKU of the company that sells at a WooCommerce shop (`woocommerce/shop_skus.py`; PIM D73).

Off, a product goes exactly as before. No store is reached: the stand-in shop answers.
"""

import json

import frappe
from cetech_pim.services.company_packs import codes_of as pack_codes
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_mapping, make_offer

from cetech_commerce_bridge import company_skus
from cetech_commerce_bridge.medusa.packs import sold_as
from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp, test_sender
from cetech_commerce_bridge.tests.test_catalogue_import import ImportCase, StandInStore, product
from cetech_commerce_bridge.tests.test_company_skus import give_code
from cetech_commerce_bridge.tests.test_medusa import SECOND, second_company
from cetech_commerce_bridge.tests.test_sender import CONNECTION, MODEL, SenderCase
from cetech_commerce_bridge.woocommerce import shop_skus
from cetech_commerce_bridge.woocommerce.catalogue_import import MATCHED, MORE_THAN_ONE
from cetech_commerce_bridge.woocommerce.publishing import send_to_store

DOCUMENT = {"name": "Sender Hammer", "sku": "PIM-900002", "slug": "sender-hammer", "type": "simple"}


class TestTheBox(PIMTestCase):
	for name in ("_catalogue", "_approved", "_approve", "_act", "_profile", "ready"):
		locals()[name] = getattr(test_sender.TestSendToTheStore, name)
	del name

	def setUp(self):
		super().setUp()
		second_company()

	def shop(self, code, **values):
		"""A product approved and prepared for a shop whose orders are in the books of the first company."""
		self.built, self.profile = self.ready(code)
		self.store = self.built["instance"].name
		frappe.db.set_value("PIM External Instance", self.store, "base_url", "https://shop.example.com/")
		self.connection = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": self.store,
				"key_access": "Read Only",
				"order_company": erp.COMPANY,
				**values,
			}
		).insert(ignore_permissions=True)
		self.version = frappe.db.get_value(
			"PIM SKU", {"product_model": self.built["model"].name}, ["sku_code", "erp_item"], as_dict=True
		)

	def give(self, company):
		return give_code(self.version.erp_item, company, self.built["manager"].name)

	def sent(self):
		answer = send_to_store(self.profile.name)
		document = json.loads(frappe.db.get_value(CHANGE, answer["changes"][0], "payload"))["document"]
		return document, answer

	def test_off_the_pims_code_goes_as_before(self):
		self.shop("skuoff")
		self.give(erp.COMPANY)
		document, answer = self.sent()
		self.assertEqual(document["sku"], self.version.sku_code)
		self.assertNotIn(shop_skus.PLAN_KEY, document)
		self.assertFalse(answer["skus"])
		self.assertIsNone(shop_skus.for_the_connection(self.store))

	def test_on_the_product_carries_the_sku_of_the_company_that_sells_there(self):
		self.shop("skuon", send_company_skus=1)
		other, mine = self.give(SECOND), self.give(erp.COMPANY)
		self.assertEqual(shop_skus.for_the_connection(self.store), {"company": erp.COMPANY, "without": 0})
		document, answer = self.sent()
		self.assertEqual(document["sku"], mine)
		self.assertNotEqual(mine, other)
		self.assertEqual(document[shop_skus.PLAN_KEY], self.version.sku_code)
		self.assertFalse(answer["skus"])
		self.assertEqual(send_to_store(self.profile.name)["listed"], 0, "pressing again lists nothing")

	def test_ticking_the_box_sends_nothing_and_the_next_press_sends_the_new_sku(self):
		self.shop("skulater")
		mine = self.give(erp.COMPANY)
		self.sent()
		before = frappe.db.count(CHANGE, {"external_instance": self.store})
		self.connection.reload()
		self.connection.send_company_skus = 1
		self.connection.save(ignore_permissions=True)
		self.assertEqual(frappe.db.count(CHANGE, {"external_instance": self.store}), before)
		self.assertEqual(self.sent()[0]["sku"], mine)

	def test_a_company_without_a_code_keeps_the_pims_and_whoever_sends_reads_it(self):
		self.shop("skunone", send_company_skus=1)
		self.give(SECOND)
		document, answer = self.sent()
		self.assertEqual(document["sku"], self.version.sku_code)
		self.assertNotIn(shop_skus.PLAN_KEY, document)
		self.assertIn(erp.COMPANY, answer["skus"])
		self.assertEqual(shop_skus.for_the_connection(self.store)["without"], 1)

	def test_the_box_needs_to_know_whose_shop_it_is(self):
		with self.assertRaisesRegex(frappe.ValidationError, "which company sells in this shop"):
			self.shop("skuwhose", send_company_skus=1, order_company=None)


class TestPacksInAPlan(PIMTestCase):
	"""``put_on`` with a unit and a pack of one item, a SKU that is not the PIM's, and an old copy."""

	def test_each_choice_gets_its_own_code_and_what_is_not_the_pims_stays(self):
		payloads = {
			"UNIT": {"identity": {"sku_code": "PIM-1", "store_sku": "PIM-1", "single_unit": True}},
			"PACK": {"identity": {"sku_code": "PIM-1", "store_sku": "PIM-2", "single_unit": False}},
			"NONE": {"identity": {"sku_code": "PIM-3", "store_sku": "PIM-3", "single_unit": True}},
			"OLD": {},
		}
		usual = {"UNIT": "PIM-1", "PACK": "PIM-2", "NONE": "PIM-3", "OLD": "HAMMER-500"}
		plan = {"variations": [{"listing": key, "document": {"sku": usual[key]}} for key in payloads]}
		codes = {("PIM-1", None): "PIM-7", ("PIM-1", "PIM-2"): "PIM-8"}
		with self.patched_codes(codes):
			self.assertEqual(shop_skus.put_on(plan, "A", payloads.get), 1)
		self.assertEqual(
			[row["document"] for row in plan["variations"]],
			[
				{"sku": "PIM-7", shop_skus.PLAN_KEY: "PIM-1"},
				{"sku": "PIM-8", shop_skus.PLAN_KEY: "PIM-2"},
				{"sku": "PIM-3"},
				{"sku": "HAMMER-500"},
			],
		)

	def patched_codes(self, codes):
		from unittest.mock import patch

		return patch.object(
			company_skus,
			"code_for",
			side_effect=lambda company, sku_code, pack=None: codes.get((sku_code, pack)),
		)


class TestAtTheShop(SenderCase):
	def setUp(self):
		super().setUp()
		self.connect()
		self.product = self.model()

	def change(self):
		return self.product_change(self.product.name, document={**DOCUMENT, shop_skus.PLAN_KEY: "PIM-900001"})

	def test_the_company_sku_goes_and_the_other_one_stays_here(self):
		self.assertEqual(process_change(self.change(), commit=False), "sent")
		body = self.shop.writes[0][2]
		self.assertEqual(body["sku"], "PIM-900002")
		self.assertNotIn(shop_skus.PLAN_KEY, body)

	def test_a_product_that_stands_there_under_the_pims_code_is_not_made_twice(self):
		self.shop.add(name="Hammer at the store", sku="PIM-900001")
		name = self.change()
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertEqual(self.shop.writes, [])
		self.assertIn("SKU PIM-900001", frappe.db.get_value(CHANGE, name, "last_error"))

	def test_a_product_the_shop_has_keeps_its_number_and_gets_the_new_sku(self):
		number = self.shop.add(name="Old name", sku="PIM-900001")
		make_mapping(self.store.name, MODEL, self.product.name, str(number), entity_type="product")
		name = self.change()
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.shop.writes[0][:2], ("PUT", f"products/{number}"))
		self.assertEqual(self.shop.products[number]["sku"], "PIM-900002")
		self.assertIn("Read back: as sent", self.attempt(name).error_message)


class TestReadingItBack(ImportCase):
	"""A shop's product, or a line of its order, that carries a company's SKU."""

	def setUp(self):
		super().setUp()
		second_company()
		self.sku, self.unit = self.catalogue("ownsku")
		self.pack = make_offer("ownsku-box", self.sku.name, "Box of 6", quantity=6, pack_unit="Box")
		frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": self.store,
				"key_access": "Read Only",
				"order_company": erp.COMPANY,
			}
		).insert(ignore_permissions=True)
		self.mine = give_code(self.sku.item_code, erp.COMPANY, "Administrator")
		self.other = give_code(self.sku.item_code, SECOND, "Administrator")

	def test_a_shops_product_is_matched_by_its_own_companys_sku_for_a_unit_and_a_pack(self):
		of_the_pack = pack_codes(self.pack.name)[erp.COMPANY]
		self.run_with(StandInStore([product(1, self.mine), product(2, of_the_pack), product(3, self.other)]))
		for number, offer in ((1, self.unit), (2, self.pack)):
			line = self.line(number)
			self.assertEqual((line.match_status, line.matched_record), (MATCHED, offer.name))
			self.assertIn(erp.COMPANY, line.matched_by)
		another = self.line(3)
		self.assertEqual((another.match_status, another.matched_record), (MORE_THAN_ONE, None))
		self.assertIn(self.unit.name, another.possible_matches)

	def test_a_line_with_any_sku_the_goods_ever_had_finds_the_item_and_its_units(self):
		item, pack_code = (
			self.sku.item_code,
			frappe.db.get_value("PIM Sellable Offer", self.pack.name, "store_sku"),
		)
		of_the_pack = pack_codes(self.pack.name)[erp.COMPANY]
		self.assertEqual(sold_as(self.sku.sku_code)[:2], (item, 1))
		self.assertEqual(sold_as(self.mine), (item, 1, erp.COMPANY))
		self.assertEqual(sold_as(pack_code)[:2], (item, 6))
		self.assertEqual(sold_as(of_the_pack), (item, 6, erp.COMPANY))
		self.assertEqual(company_skus.owner_of(of_the_pack), (None, None), "never one piece")
