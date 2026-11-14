# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Fixes from the first profiles and plans made on the live site, 14 November 2026.

A PIM Manager made two profiles and captured two plans on pim.cetechbpa.com through this
app's screens. Both plans were right. What was rough on the way is in the CHANGELOG under
0.1.2.
"""

import json
from pathlib import Path

import frappe
from cetech_pim.services.locales import primary_locale
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import ensure_language

import cetech_commerce_bridge.hooks as hooks
from cetech_commerce_bridge.install import LOCALE_FIELDS, ensure_locale_default
from cetech_commerce_bridge.patches.v0_1 import fill_profile_titles
from cetech_commerce_bridge.tests import test_woocommerce as woo
from cetech_commerce_bridge.woocommerce.plan_snapshots import (
	capture_woocommerce_plan,
	evaluate_woocommerce_plan_currentness,
)
from cetech_commerce_bridge.woocommerce.profile import profile_title

PROFILE = "PIM WooCommerce Publication Profile"


def _definition():
	path = (
		Path(__file__).resolve().parent.parent
		/ "commerce_bridge"
		/ "doctype"
		/ "pim_woocommerce_publication_profile"
		/ "pim_woocommerce_publication_profile.json"
	)
	return json.loads(path.read_text(encoding="utf-8"))


class TestANewProfileStartsInTheMainLanguage(PIMTestCase):
	def test_the_language_box_starts_at_the_primary_locale(self):
		ensure_locale_default()
		self.assertEqual(primary_locale(), "en-GH")
		for doctype, fieldname in LOCALE_FIELDS:
			self.assertEqual(frappe.get_meta(doctype).get_field(fieldname).default, "en-GH", doctype)
		before = frappe.db.count("Property Setter", {"doc_type": PROFILE, "property": "default"})
		ensure_locale_default()
		self.assertEqual(
			frappe.db.count("Property Setter", {"doc_type": PROFILE, "property": "default"}), before
		)

	def test_the_start_follows_the_setting_when_a_manager_changes_it(self):
		ensure_language("fr", "French")
		self.addCleanup(frappe.clear_cache, doctype=PROFILE)
		settings = frappe.get_doc("PIM Settings")
		settings.primary_locale = "fr"
		if not any(row.locale == "fr" for row in settings.required_locales):
			settings.append("required_locales", {"locale": "fr"})
		frappe.flags.pim_skip_health_schedule = True
		try:
			settings.save()
		finally:
			frappe.flags.pim_skip_health_schedule = False
		self.assertEqual(frappe.get_meta(PROFILE).get_field("locale").default, "fr")

	def test_the_rule_runs_when_pim_settings_is_saved(self):
		self.assertEqual(
			hooks.doc_events["PIM Settings"]["on_update"],
			"cetech_commerce_bridge.install.ensure_locale_default",
		)


class TestWhatTheProfileFormShows(PIMTestCase):
	def test_the_series_box_is_off_the_form(self):
		field = next(row for row in _definition()["fields"] if row["fieldname"] == "naming_series")
		self.assertEqual(int(field.get("hidden") or 0), 1)
		# Hidden and compulsory only works with a value already in it.
		self.assertEqual(field.get("default"), field["options"].split("\n")[0])

	def test_a_profile_is_shown_by_its_name_not_only_its_code(self):
		meta = frappe.get_meta(PROFILE)
		self.assertEqual(meta.title_field, "profile_title")
		self.assertEqual(int(meta.show_title_field_in_link or 0), 1)
		self.assertIn("profile_title", meta.search_fields)
		self.assertEqual(int(meta.get_field("profile_title").read_only or 0), 1)


class TestAProfileIsNamedAfterItsProductAndPlace(PIMTestCase):
	# The builders of the store plan's own tests: a product with a listing, approval, a profile.
	_catalogue = woo.TestWooCommerceProvider._catalogue
	_approved = woo.TestWooCommerceProvider._approved
	_approve = woo.TestWooCommerceProvider._approve
	_act = woo.TestWooCommerceProvider._act
	_profile = woo.TestWooCommerceProvider._profile

	def _built(self, code, title):
		return self._catalogue(code, title)

	def test_the_name_is_written_when_the_profile_is_saved(self):
		built = self._built("walkpump", "Walk Pump")
		profile = self._profile(built, "Simple", [built["listing"].name])
		surface_name = frappe.db.get_value("PIM Sales Surface", built["surface"].name, "surface_name")
		self.assertEqual(profile.profile_title, f"{built['model'].product_name} on {surface_name}")
		# A name sent from outside is written over.
		profile.profile_title = "Something else"
		profile.save()
		self.assertEqual(profile.profile_title, f"{built['model'].product_name} on {surface_name}")

	def test_another_language_is_named_and_the_main_one_is_not(self):
		built = self._built("walklang", "Walk Language")
		ensure_language("fr", "French")
		main = profile_title(built["model"].name, built["surface"].name, "en-GH")
		french = profile_title(built["model"].name, built["surface"].name, "fr")
		self.assertNotIn("(", main)
		language = frappe.db.get_value("Language", "fr", "language_name")
		self.assertEqual(french, f"{main} ({language})")

	def test_a_missing_name_falls_back_to_the_code(self):
		self.assertEqual(
			profile_title("no_such_product", "no_such_place", "en-GH"), "no_such_product on no_such_place"
		)

	def test_profiles_made_before_get_their_name_and_keep_their_date(self):
		built = self._built("walkold", "Walk Old")
		profile = self._profile(built, "Simple", [built["listing"].name])
		frappe.db.set_value(PROFILE, profile.name, "profile_title", "", update_modified=False)
		modified = frappe.db.get_value(PROFILE, profile.name, "modified")
		fill_profile_titles.execute()
		self.assertEqual(frappe.db.get_value(PROFILE, profile.name, "profile_title"), profile.profile_title)
		self.assertEqual(frappe.db.get_value(PROFILE, profile.name, "modified"), modified)
		# A second run changes nothing.
		fill_profile_titles.execute()
		self.assertEqual(frappe.db.get_value(PROFILE, profile.name, "modified"), modified)

	def test_naming_a_profile_does_not_make_a_captured_plan_out_of_date(self):
		built = self._approved("walkplan", "Walk Plan")
		profile = self._profile(built, "Simple", [built["listing"].name])
		frappe.set_user(built["manager"].name)
		try:
			plan = capture_woocommerce_plan(profile.name)
			frappe.db.set_value(PROFILE, profile.name, "profile_title", "", update_modified=False)
			fill_profile_titles.execute()
			state = evaluate_woocommerce_plan_currentness(plan)
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(state.get("current"), state)

	def test_the_other_product_listing_is_still_refused_by_the_server(self):
		"""The Listing box now offers only this product's listings; the rule itself has not moved."""
		built = self._built("walkown", "Walk Own")
		other = self._built("walkother", "Walk Other")
		with self.assertRaises(frappe.ValidationError):
			self._profile(built, "Simple", [other["listing"].name])
