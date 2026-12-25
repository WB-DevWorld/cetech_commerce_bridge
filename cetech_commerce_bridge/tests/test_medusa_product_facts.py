# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Specifications, search words and handling on a Medusa product (24 Dec 2026): off until ticked. No
store is reached."""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_item

from cetech_commerce_bridge.google_feed.feed import gtin_of
from cetech_commerce_bridge.medusa import product_facts
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.tests.test_medusa_products import ProductCase

KEYS = (product_facts.SPECIFICATIONS, product_facts.SEARCH, product_facts.HANDLING)


class TestProductFacts(ProductCase):
	def metadata(self):
		return frappe.parse_json(self.changes()[-1].payload)["product"]["metadata"]

	def test_off_nothing_is_sent_and_ticked_all_three_follow(self):
		self.product("mf_on", "Spanner")
		connection = self.connect_products()
		queue_products(connection, commit=False)
		before = self.metadata()
		self.assertFalse(set(KEYS) & set(before))
		self.send_all()
		frappe.db.set_value("Bridge Store Connection", connection, "send_product_facts", 1)
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		told = self.metadata()
		self.assertEqual({key: value for key, value in told.items() if key not in KEYS}, before)
		self.assertEqual(
			told["cetech_specifications"],
			[
				{
					"code": self.material.attribute_code,
					"name": self.material.attribute_name,
					"value": "Steel",
					"unit": None,
					"group": self.group.group_name,
					"group_order": self.group.sort_order,
				}
			],
		)
		self.assertEqual(told["cetech_search"], {"en-GH": {"title": "Spanner", "description": "Meta"}})
		self.assertEqual(
			told["cetech_handling"],
			{"fragile": None, "contains_battery": None, "flammable": None, "sent_abroad": None},
		)

	def test_key_features_have_a_box_of_their_own(self):
		self.product("mf_key", "Drill")
		connection = self.connect_products(send_product_facts=1)
		queue_products(connection, commit=False)
		before = self.metadata()
		self.assertNotIn("cetech_key_features", before)
		self.send_all()
		frappe.db.set_value("Bridge Store Connection", connection, "send_key_features", 1)
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		# This product has none: an empty entry, so that one taken away in the PIM goes at the store.
		self.assertEqual(self.metadata(), {**before, "cetech_key_features": {}})

	def test_page_details_have_a_box_of_their_own(self):
		_model, [_red, _blue] = self.product("mf_page", "Kettle", colours=[self.red, self.blue])
		connection = self.connect_products()
		queue_products(connection, commit=False)
		before = frappe.parse_json(self.changes()[-1].payload)
		self.assertFalse({"cetech_applications", "cetech_model"} & set(before["product"]["metadata"]))
		self.assertNotIn("barcode", before["variants"][0])
		self.send_all()
		item = before["variants"][0]["item"]
		doc = frappe.get_doc("Item", item)
		doc.append("barcodes", {"barcode": "4006381333931", "barcode_type": "EAN"})
		doc.save(ignore_permissions=True)
		self.send_all()
		frappe.db.set_value("Bridge Store Connection", connection, "send_page_details", 1)
		address = before["product"]["images"][0]["url"]
		code = frappe.db.get_value("PIM Media Asset", {"asset_code": ("like", "mf_page%")}, "asset_code")
		with patch(
			"cetech_commerce_bridge.medusa.products.picture_words", return_value={code: "A red kettle"}
		):
			self.assertEqual(queue_products(connection, commit=False).listed, 1)
		told = frappe.parse_json(self.changes()[-1].payload)
		self.assertEqual(
			told["product"]["metadata"],
			{
				**before["product"]["metadata"],
				"cetech_model": "MF_PAGE",
				"cetech_applications": [],
				"cetech_related": {"needs": []},
				"cetech_picture_words": {address: "A red kettle"},
			},
		)
		self.assertEqual([row["barcode"] for row in told["variants"]], ["4006381333931", None])
		self.send_all()
		[there] = self.medusa.catalogue
		self.assertEqual([row.get("barcode") for row in there["variants"]], ["4006381333931", None])

	def test_a_pack_does_not_borrow_its_single_item_s_barcode(self):
		item = make_item("MF-BARCODE").name
		doc = frappe.get_doc("Item", item)
		doc.append("barcodes", {"barcode": "4006381333931", "barcode_type": "EAN"})
		doc.save(ignore_permissions=True)
		pack = ({"single_unit": False}, {"erp_uom": "Box"})
		self.assertEqual(gtin_of(item, *pack), "4006381333931")
		self.assertIsNone(gtin_of(item, *pack, borrow=False))
		self.assertEqual(gtin_of(item, {"single_unit": True}, {}, borrow=False), "4006381333931")

	def test_a_barcode_the_store_has_elsewhere_is_left_out_and_the_rest_goes(self):
		self.product("mf_taken", "Pot")
		connection = self.connect_products(send_page_details=1)
		queue_products(connection, commit=False)
		self.send_all()
		[pot] = self.medusa.catalogue
		self.medusa.catalogue.append(
			{"id": "prod_OTHER", "variants": [{"sku": "OTHER", "barcode": "4006381333931"}]}
		)
		doc = frappe.get_doc("Item", pot["variants"][0]["metadata"]["erpnext_item"])
		doc.append("barcodes", {"barcode": "4006381333931", "barcode_type": "EAN"})
		doc.save(ignore_permissions=True)
		queue_products(connection, commit=False)
		self.send_all()
		[change] = [row for row in self.changes() if row.status == "Sent"][-1:]
		self.assertIsNone(pot["variants"][0]["barcode"])
		attempt = frappe.get_last_doc("Bridge Send Attempt", {"outgoing_change": change.name})
		self.assertIn("4006381333931 of", attempt.error_message)

	def test_the_leading_copy_gives_the_model_and_the_uses(self):
		uses = [{"application_code": "a", "application_name": " Roofing "}, {"application_code": "b"}]
		told = product_facts.page_details({"taxonomy": {"applications": uses}})
		self.assertEqual(told, {"cetech_model": None, "cetech_applications": ["Roofing"]})

	def test_key_features_keep_their_order_and_language(self):
		def copy(locale, *lines):
			return {"listing": {"locale": locale}, "content": {"benefits": list(lines)}}

		self.assertEqual(
			product_facts.key_features(
				[
					copy("en-GH", "Light to hold ", "", "Two speeds"),
					copy("en-GH", "Another shop's copy"),
					copy("fr-TG", "Deux vitesses"),
					copy("en-NG"),
				]
			),
			{"en-GH": ["Light to hold", "Two speeds"], "fr-TG": ["Deux vitesses"]},
		)

	def test_values_units_languages_and_flags(self):
		def entry(**values):
			return {"attribute_code": "a", "attribute_name": "Name", **values}

		first = {
			"listing": {"locale": "en-GH"},
			"content": {"seo_title": "Paint"},
			"attributes": [
				entry(value=4.0, unit="Litre", unit_symbol="L"),
				entry(value=False),
				entry(value="red", option_code="red", option_label="Red"),
				entry(value=None),
			],
		}
		second = {
			"listing": {"locale": "fr-TG"},
			"content": {"seo_title": "Peinture", "meta_description": "Mots"},
			"logistics": {"handling": {"flammable": True}},
		}
		facts = product_facts.product_facts([first, second])
		self.assertEqual(
			[(row["value"], row["unit"]) for row in facts["cetech_specifications"]],
			[("4", "L"), (False, None), ("Red", None)],
		)
		self.assertEqual(
			facts["cetech_search"],
			{
				"en-GH": {"title": "Paint", "description": None},
				"fr-TG": {"title": "Peinture", "description": "Mots"},
			},
		)
		self.assertEqual(
			facts["cetech_handling"],
			{"fragile": None, "contains_battery": None, "flammable": True, "sent_abroad": None},
		)

	def test_what_goes_with_a_product_is_told_by_the_codes_the_store_knows(self):
		self.product("mf_hose", "Hose")
		model, _listings = self.product("mf_gas", "Regulator")
		model = frappe.get_doc("PIM Product Model", model.name)
		model.append("goes_with", {"goes_with": "mf_hose"})
		model.save(ignore_permissions=True)
		queue_products(self.connect_products(send_page_details=1), commit=False)
		told = {
			product["external_id"]: product["metadata"]["cetech_related"]
			for change in self.changes()
			for product in [frappe.parse_json(change.payload)["product"]]
		}
		self.assertEqual(told, {"mf_hose": {"needs": []}, "mf_gas": {"needs": ["mf_hose"]}})
		with patch.object(product_facts, "goes_with", None):
			self.assertEqual(product_facts.related("mf_gas"), {"cetech_related": {"needs": []}})

	def test_a_group_is_asked_for_in_the_listing_s_language_and_an_older_pim_has_none(self):
		payload = {
			"listing": {"locale": "fr-TG"},
			"attributes": [{"attribute_code": "a", "attribute_name": "Nom", "value": "x"}],
		}
		with patch.object(product_facts, "specification_groups", return_value={"a": None}) as asked:
			self.assertEqual(product_facts.specifications(payload)[0]["group"], None)
		asked.assert_called_once_with(["a"], "fr-TG")
		with patch.object(product_facts, "specification_groups", None):
			self.assertNotIn("group", product_facts.specifications(payload)[0])

	def test_several_choices_of_a_detail_make_one_line(self):
		choice = {"attribute_code": "material", "attribute_name": "Material"}
		payload = {
			"attributes": [
				{**choice, "option_code": "steel", "option_label": "Steel", "value": "steel"},
				{**choice, "option_code": "wood", "option_label": "Wood", "value": "wood"},
			]
		}
		with patch.object(product_facts, "specification_groups", None):
			rows = product_facts.specifications(payload)
		self.assertEqual([(row["code"], row["value"]) for row in rows], [("material", "Steel, Wood")])

	def test_a_product_takes_the_strictest_answer_of_its_packs(self):
		answers = {"a": "yes", "b": "ask_first", "c": "no", "d": None}
		with patch.object(
			product_facts, "sent_abroad", lambda names: {name: answers[name] for name in names}
		):
			for names, answer in (("a", "yes"), ("ab", "ask_first"), ("abc", "no"), ("abcd", None)):
				self.assertEqual(product_facts.abroad(list(names)), answer)
		with patch.object(product_facts, "sent_abroad", None):
			self.assertIsNone(product_facts.abroad(["a"]))
