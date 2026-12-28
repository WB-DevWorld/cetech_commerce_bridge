# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A product's details for a WooCommerce shop's own fields (`woocommerce/product_details.py`), and the
shop's plugin that has those fields (`shop_helpers/cetech-product-details`)."""

import importlib.util
import json
from pathlib import Path
from unittest import TestCase

import frappe

from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import test_search_fields
from cetech_commerce_bridge.woocommerce import product_details
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.publishing import send_to_store

HELPERS = Path(__file__).resolve().parents[2] / "shop_helpers"


def entry(code, name, value=None, unit=None, option=None, label=None):
	return {
		"attribute_code": code,
		"attribute_name": name,
		"value": value,
		"unit": unit,
		"unit_name": unit,
		"option_code": option,
		"option_label": label,
	}


class TestDetailsOfAPayload(TestCase):
	def details(self, *entries, chosen=(), **more):
		return product_details.details_of({"attributes": list(entries), **more}, chosen)

	def test_a_measure_a_choice_and_a_yes_or_no(self):
		rows = self.details(
			entry("zz_length", "Length", 24.0, "Centimeter"),
			entry("zz_works_on", "Works on", option="wood", label="Wood"),
			entry("zz_works_on", "Works on", option="metal", label="Metal"),
			entry("zz_food_safe", "Safe for food", False),
		)["details"]
		self.assertEqual(
			[(row["code"], row["value"], row["unit"], row["text"]) for row in rows],
			[
				("zz_length", "24", "Centimeter", "24 Centimeter"),
				("zz_works_on", ["wood", "metal"], "", "Wood, Metal"),
				("zz_food_safe", False, "", "No"),
			],
		)

	def test_what_a_customer_chooses_and_what_nobody_filled_in_stay_out(self):
		rows = self.details(
			entry("zz_colour", "Colour", "Red"), entry("zz_empty", "Empty"), chosen={"Colour"}
		)["details"]
		self.assertEqual(rows, [])

	def test_the_items_own_value_stands_in_only_where_the_product_says_nothing(self):
		payload = {"variant": {"values": [entry("zz_a", "A", "item"), entry("zz_b", "B", "item")]}}
		rows = self.details(entry("zz_a", "A", "product"), **payload)["details"]
		self.assertEqual({row["code"]: row["text"] for row in rows}, {"zz_a": "product", "zz_b": "item"})

	def test_features_and_model_in_the_listings_language(self):
		found = self.details(
			listing={"locale": "en"},
			content={"benefits": ["Light", " "]},
			product={"manufacturer_model": " PX-20 "},
		)
		self.assertEqual((found["features"], found["model"], found["language"]), (["Light"], "PX-20", "en"))


class TestSending(test_search_fields.TestFromTheSealedListing):
	# Its own tests run in their own file.
	test_the_text_comes_from_the_sealed_copy_not_the_live_record = None
	test_without_a_choice_the_listed_change_is_as_before = None
	test_choosing_a_plugin_lists_a_product_again_once = None

	def listed(self, prefix, on):
		_built, profile = self.ready(prefix)
		connection, shop = self.live_store(_built, "None")
		if on:
			frappe.db.set_value(CONNECTION, connection, product_details.SWITCH, 1)
		name = send_to_store(profile.name)["changes"][0]
		return name, json.loads(frappe.db.get_value(CHANGE, name, "payload")), connection, shop

	def said(self, name):
		return frappe.get_all("Bridge Send Attempt", {"outgoing_change": name}, pluck="error_message")[0]

	def test_switched_off_nothing_is_listed_or_sent(self):
		name, payload, connection, shop = self.listed("pdoff", on=False)
		self.assertEqual(frappe.db.get_value(CONNECTION, connection, product_details.SWITCH), 0)
		self.assertNotIn(product_details.PLAN_KEY, payload["document"])
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertNotIn(product_details.FIELD, shop.writes[0][2])

	def test_the_details_go_and_a_shop_without_the_plugin_is_named(self):
		name, payload, _connection, shop = self.listed("pdon", on=True)
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = shop.writes
		self.assertNotIn(product_details.PLAN_KEY, body)
		self.assertEqual(body[product_details.FIELD], payload["document"][product_details.PLAN_KEY])
		self.assertEqual(body[product_details.FIELD]["source"], "pim")
		# The attributes go as they always did: the shop's filters need them.
		self.assertEqual(body.get("attributes"), payload["document"].get("attributes"))

	def test_the_tick_at_the_moment_of_sending_decides(self):
		name, _payload, connection, shop = self.listed("pdlate", on=True)
		frappe.db.set_value(CONNECTION, connection, product_details.SWITCH, 0)
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertNotIn(product_details.FIELD, shop.writes[0][2])
		self.assertNotIn(product_details.PLAN_KEY, shop.writes[0][2])

	def test_what_the_attempt_says(self):
		document = {product_details.FIELD: {"details": [{}, {}]}}
		self.assertIn("does not have the plugin", product_details.read_back(document, {}))
		there = {product_details.FIELD: {"version": "1.0.0"}}
		self.assertEqual(product_details.read_back(document, there), " With it went 2 product details.")
		self.assertEqual(product_details.read_back({}, {}), "")


class TestThePlugin(TestCase):
	def test_its_lists_are_the_pims(self):
		spec = importlib.util.spec_from_file_location("build_details", HELPERS / "build_product_details.py")
		builder = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(builder)
		data = HELPERS / builder.NAME / "data"
		for name, text in builder.lists(Path(frappe.get_app_path("cetech_pim")).parent).items():
			self.assertEqual(
				(data / name).read_text(),
				text,
				f"{name} is older than the PIM's lists: run build_product_details.py --lists",
			)

	def test_it_reads_what_is_sent(self):
		php = (HELPERS / "cetech-product-details" / "inc" / "api.php").read_text()
		self.assertIn(f"'{product_details.FIELD}'", php)
		for key in ("source", "language", "details", "features", "model"):
			self.assertIn(f"'{key}'", php)
		for key in ("code", "name", "group", "value", "unit", "text"):
			self.assertIn(f"$row['{key}']", php)
