# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A product's words for places and for one shop, sent to a WooCommerce shop (`woocommerce/local_words.py`)."""

import json
from pathlib import Path
from unittest.mock import patch

import frappe

from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import test_search_fields
from cetech_commerce_bridge.woocommerce import local_words
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.publishing import send_to_store

LOME = {
	"place": "togo-lome",
	"place_name": "Lomé",
	"kind": "city",
	"inside": "togo",
	"country": "TG",
	"only_here": False,
	"locale": "fr",
	"text": {"title": "Perceuse à percussion", "search_words": "for staff"},
	"approved_on": "2026-12-23 10:00:00",
}
ASKED = "cetech_pim.api.approved_local_texts"


class TestLocalWords(test_search_fields.TestFromTheSealedListing):
	# Its own tests run in their own file.
	test_the_text_comes_from_the_sealed_copy_not_the_live_record = None
	test_without_a_choice_the_listed_change_is_as_before = None
	test_choosing_a_plugin_lists_a_product_again_once = None

	def shop_with(self, prefix, on):
		built, profile = self.ready(prefix)
		connection, shop = self.live_store(built, "None")
		if on:
			frappe.db.set_value(CONNECTION, connection, local_words.SWITCH, 1)
		return built, profile, connection, shop

	def listed(self, profile, rows):
		with patch(ASKED, return_value=rows) as asked:
			name = send_to_store(profile.name)["changes"][0]
		return name, json.loads(frappe.db.get_value(CHANGE, name, "payload")), asked

	def test_switched_off_nothing_is_read_listed_or_sent(self):
		_built, profile, connection, shop = self.shop_with("lwoff", on=False)
		self.assertEqual(frappe.db.get_value(CONNECTION, connection, local_words.SWITCH), 0)
		name, payload, asked = self.listed(profile, [LOME])
		asked.assert_not_called()
		self.assertNotIn(local_words.PLAN_KEY, payload["document"])
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = shop.writes
		self.assertNotIn("meta_data", body)

	def test_the_words_go_in_the_products_own_data(self):
		built, profile, _connection, shop = self.shop_with("lwon", on=True)
		name, _payload, asked = self.listed(profile, [LOME])
		surface = frappe.db.get_value("PIM Listing", built["listing"].name, "sales_surface")
		asked.assert_called_once_with(built["model"].name, surface)
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = shop.writes
		self.assertNotIn(local_words.PLAN_KEY, body)
		((row),) = body["meta_data"]
		self.assertEqual(row["key"], "_cetech_local_words")
		(sent,) = json.loads(row["value"])
		self.assertEqual(sent["text"], {"title": "Perceuse à percussion"})
		self.assertEqual((sent["place"], sent["country"], sent["locale"]), ("togo-lome", "TG", "fr"))
		self.assertNotIn("approved_on", sent)
		(said,) = frappe.get_all("Bridge Send Attempt", {"outgoing_change": name}, pluck="error_message")
		self.assertIn("With it went its words for Lomé.", said)

	def test_words_withdrawn_in_the_pim_leave_the_shop(self):
		_built, profile, _connection, shop = self.shop_with("lwgone", on=True)
		first, _payload, _asked = self.listed(profile, [LOME])
		again, _payload, _asked = self.listed(profile, [])
		self.assertNotEqual(first, again)
		process_change(again, commit=False)
		self.assertEqual(shop.writes[-1][2]["meta_data"], [{"key": "_cetech_local_words", "value": "[]"}])

	def test_the_tick_at_the_moment_of_sending_decides(self):
		_built, profile, connection, shop = self.shop_with("lwlate", on=True)
		name, _payload, _asked = self.listed(profile, [LOME])
		frappe.db.set_value(CONNECTION, connection, local_words.SWITCH, 0)
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = shop.writes
		self.assertNotIn("meta_data", body)
		self.assertNotIn(local_words.PLAN_KEY, body)

	def test_what_a_plugin_field_got_stays_beside_the_words(self):
		seo = {"key": "rank_math_title", "value": "Drill"}
		document, note = local_words.for_store({"meta_data": [seo], local_words.PLAN_KEY: [LOME]}, True)
		self.assertEqual([row["key"] for row in document["meta_data"]], ["rank_math_title", local_words.META])
		self.assertIn("Lomé", note)

	def test_search_phrases_go_beside_the_text_and_a_row_without_any_is_as_before(self):
		_built, profile, _connection, shop = self.shop_with("lwphrases", on=True)
		togo = {
			**LOME,
			"place": "togo",
			"place_name": "Togo",
			"kind": "country",
			"inside": None,
			"text": {"title": "Perceuse"},
			"search_words": ["perceuse lomé", "perceuse à percussion prix"],
		}
		this_shop = {
			**LOME,
			"place": None,
			"place_name": None,
			"kind": "everywhere",
			"inside": None,
			"country": None,
			"only_here": True,
			"text": {},
			"search_words": ["perceuse pas chère"],
		}
		name, payload, _asked = self.listed(profile, [LOME, togo, this_shop])
		rows = payload["document"][local_words.PLAN_KEY]
		# Lomé's words were approved without phrases: the row is what it was before phrases were sent.
		before = {
			**{field: LOME[field] for field in local_words.FIELDS},
			"text": {"title": LOME["text"]["title"]},
		}
		self.assertEqual(rows[0], before)
		self.assertEqual(rows[1]["search_words"], ["perceuse lomé", "perceuse à percussion prix"])
		self.assertEqual(rows[1]["text"], {"title": "Perceuse"})
		# Phrases alone are worth a row too; the helper file passes over a row without text.
		self.assertEqual((rows[2]["text"], rows[2]["search_words"]), ({}, ["perceuse pas chère"]))
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = shop.writes
		self.assertEqual(json.loads(body["meta_data"][0]["value"]), rows)

	def test_with_its_box_ticked_only_the_words_for_the_shops_country_are_asked_for(self):
		built, profile, connection, _shop = self.shop_with("lwcountry", on=True)
		surface = frappe.db.get_value("PIM Listing", built["listing"].name, "sales_surface")
		# A market row as bare as this needs: only its country is read here.
		market = frappe.new_doc("Bridge Market")
		market.update({"name": "Local words Togo", "market_name": "Local words Togo", "country": "Togo"})
		market.db_insert()
		_name, _payload, asked = self.listed(profile, [LOME])
		asked.assert_called_once_with(built["model"].name, surface)
		frappe.db.set_value(CONNECTION, connection, {"only_country_words": 1, "market": market.name})
		_name, payload, asked = self.listed(profile, [LOME])
		asked.assert_called_once_with(built["model"].name, surface, country="Togo")
		self.assertEqual(len(payload["document"][local_words.PLAN_KEY]), 1)

	def test_the_helper_file_reads_what_is_sent(self):
		php = (Path(__file__).resolve().parents[2] / "shop_helpers" / "cetech-local-words.php").read_text()
		self.assertIn(f"'{local_words.META}'", php)
		for field in local_words.FIELDS:
			self.assertIn(f"$row['{field}']", php)
		for box in local_words.SHOWN:
			self.assertIn(f"'{box}'", php)
