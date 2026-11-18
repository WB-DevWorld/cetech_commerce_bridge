# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The app itself: what it depends on, what it owns, and what it must not do yet."""

from pathlib import Path

import cetech_pim
import frappe
from cetech_pim.tests.base import PIMTestCase

import cetech_commerce_bridge.hooks as hooks
from cetech_commerce_bridge.install import BRIDGE_INDEXES

OWNED = (
	"PIM WooCommerce Publication Profile",
	"PIM WooCommerce Profile Listing",
	"PIM WooCommerce Plan Snapshot",
	"PIM WooCommerce Plan Snapshot Source",
	"Bridge Outgoing Change",
	"Bridge Send Attempt",
)


class TestBridgeApp(PIMTestCase):
	def test_it_depends_on_the_pim_and_nothing_else(self):
		self.assertEqual(list(hooks.required_apps), ["cetech_pim"])

	def test_the_pim_does_not_know_this_app(self):
		"""The dependency runs one way. The PIM names no store and never imports the bridge."""
		root = Path(cetech_pim.__file__).resolve().parent
		for path in root.rglob("*.py"):
			text = path.read_text(encoding="utf-8")
			# A comment may say where the store half lives. Code may not reach for it.
			self.assertNotRegex(text, r"(?m)^\s*(import|from)\s+cetech_commerce_bridge\b", path.name)
			# Nor by a dotted path in a string, which is how a hook or get_attr would name it.
			self.assertNotIn('"cetech_commerce_bridge.', text, path.name)
		self.assertFalse((root / "publication" / "woocommerce").exists())

	def test_the_store_record_types_belong_to_this_app(self):
		for doctype in OWNED:
			self.assertEqual(frappe.db.get_value("DocType", doctype, "module"), "Commerce Bridge", doctype)
		self.assertEqual(
			frappe.db.get_value("Module Def", "Commerce Bridge", "app_name"), "cetech_commerce_bridge"
		)

	def test_the_indexes_exist(self):
		for spec in BRIDGE_INDEXES:
			doctype, _columns, index_name = spec[0], spec[1], spec[2]
			found = frappe.db.sql(
				"""
				SELECT 1
				FROM information_schema.statistics
				WHERE table_schema = DATABASE()
					AND table_name = %s
					AND index_name = %s
				LIMIT 1
				""",
				(f"tab{doctype}", index_name),
			)
			self.assertTrue(found, index_name)

	def test_the_pim_finds_the_adapter_through_the_hook(self):
		from cetech_pim.publication.adapter import get_adapter, registered_adapters

		from cetech_commerce_bridge.woocommerce.transform import WooCommerceAdapter

		self.assertEqual(
			registered_adapters().get("woocommerce"),
			"cetech_commerce_bridge.woocommerce.transform.WooCommerceAdapter",
		)
		self.assertIsInstance(get_adapter("woocommerce"), WooCommerceAdapter)

	def test_the_manager_can_choose_woocommerce_as_the_kind_of_store(self):
		"""The PIM's decision D28: a new store system is a choice, and this app offers its kind."""
		from cetech_pim.services.external import read_store_system_choices, store_system_choices

		self.assertEqual(store_system_choices().get("woocommerce"), "WooCommerce")
		self.assertIn({"value": "woocommerce", "label": "WooCommerce"}, read_store_system_choices())

	def test_nothing_here_can_reach_a_store_yet(self):
		"""No web client and no credential field until the owner names a staging store (D13)."""
		root = Path(__file__).resolve().parents[1]
		for path in root.rglob("*.py"):
			if "tests" in path.parts:
				continue
			text = path.read_text(encoding="utf-8").lower()
			self.assertNotRegex(text, r"(?m)^\s*(import requests|from requests)\b", path.name)
			self.assertNotRegex(text, r"(?m)^\s*(import httpx|from httpx)\b", path.name)
			self.assertNotRegex(text, r"(?m)^\s*(import urllib\.request|from urllib\.request)\b", path.name)
			self.assertNotRegex(text, r"(?m)^\s*(import aiohttp|from aiohttp)\b", path.name)
			self.assertNotIn("wp-json", text, path.name)
			self.assertNotIn("consumer_key", text, path.name)
			self.assertNotIn("consumer_secret", text, path.name)
		for doctype in OWNED:
			for field in frappe.get_meta(doctype).fields:
				self.assertNotEqual(field.fieldtype, "Password", f"{doctype}.{field.fieldname}")
		# The send list exists, and has nobody to hand a change to.
		self.assertFalse(getattr(hooks, "commerce_bridge_senders", None))
		self.assertEqual(frappe.get_hooks("commerce_bridge_senders") or {}, {})

	def test_the_tile_is_shown_to_people_who_may_read_store_plans(self):
		from cetech_pim.tests.factories import make_user

		from cetech_commerce_bridge.permissions import has_app_permission

		manager = make_user("bridge.manager@example.com", "PIM Manager")
		frappe.set_user(manager.name)
		try:
			self.assertTrue(has_app_permission())
		finally:
			frappe.set_user("Administrator")
		frappe.set_user("Guest")
		try:
			self.assertFalse(has_app_permission())
		finally:
			frappe.set_user("Administrator")
