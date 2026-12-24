# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Specifications, search words and handling on a Medusa product (24 Dec 2026): off until ticked. No
store is reached."""

from unittest.mock import patch

import frappe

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
				}
			],
		)
		self.assertEqual(told["cetech_search"], {"en-GH": {"title": "Spanner", "description": "Meta"}})
		self.assertEqual(
			told["cetech_handling"],
			{"fragile": False, "contains_battery": False, "flammable": False, "sent_abroad": None},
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
			{"fragile": False, "contains_battery": False, "flammable": True, "sent_abroad": None},
		)

	def test_a_product_takes_the_strictest_answer_of_its_packs(self):
		answers = {"a": "yes", "b": "ask_first", "c": "no", "d": None}
		with patch.object(
			product_facts, "sent_abroad", lambda names: {name: answers[name] for name in names}
		):
			for names, answer in (("a", "yes"), ("ab", "ask_first"), ("abc", "no"), ("abcd", None)):
				self.assertEqual(product_facts.abroad(list(names)), answer)
		with patch.object(product_facts, "sent_abroad", None):
			self.assertIsNone(product_facts.abroad(["a"]))
