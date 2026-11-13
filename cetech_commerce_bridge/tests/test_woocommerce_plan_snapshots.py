# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import socket
import urllib.request
from unittest.mock import patch

import frappe
from cetech_pim.publication.canonical import canonical_json, payload_hash
from cetech_pim.publication.snapshots import prepare_publication_snapshot
from cetech_pim.tests.base import PIMTestCase, validation_errors
from cetech_pim.tests.factories import ensure_language, make_mapping, make_user

import cetech_commerce_bridge.tests.test_woocommerce as woo_tests
from cetech_commerce_bridge.woocommerce import CAPTURE_CONTRACT
from cetech_commerce_bridge.woocommerce.plan import (
	collect_woocommerce_specification,
	preflight_woocommerce_plan,
)
from cetech_commerce_bridge.woocommerce.plan_snapshots import (
	_with_plan,
	capture_woocommerce_plan,
	evaluate_woocommerce_plan_currentness,
)
from cetech_commerce_bridge.woocommerce.transform import WooCommerceAdapter

DOCTYPE = "PIM WooCommerce Plan Snapshot"


class TestWooCommercePlanSnapshots(PIMTestCase):
	def test_capture_binds_plan_and_reuses_until_inputs_change(self):
		helper = self._helper()
		built = helper._approved("freeze", "Freeze Pump")
		profile = helper._profile(built, "Simple", [built["listing"].name])
		before_plan = preflight_woocommerce_plan(profile.name)
		snapshot_payload = frappe.db.get_value(
			"PIM Publication Snapshot",
			before_plan["simple_product"]["snapshot"],
			"canonical_payload",
		)
		logs = frappe.db.count("PIM Sync Log")
		captures = frappe.db.count(DOCTYPE)
		first = self._offline(lambda: capture_woocommerce_plan(profile.name))
		second = capture_woocommerce_plan(profile.name)
		doc = frappe.get_doc(DOCTYPE, first)
		self.assertEqual(first, second)
		self.assertEqual(frappe.db.count(DOCTYPE), captures + 1)
		self.assertEqual(doc.capture_status, "Captured for review")
		self.assertEqual(doc.provider_document_hash, before_plan["provider_document_hash"])
		self.assertNotEqual(doc.material_input_hash, doc.provider_document_hash)
		manifest = frappe.parse_json(doc.material_manifest)
		self.assertEqual(manifest["final_plan"]["provider_document_hash"], doc.provider_document_hash)
		self.assertEqual(manifest["profile"]["participating_listings"], [built["listing"].name])
		self.assertNotIn("description", manifest["profile"])
		self.assertEqual(
			frappe.db.get_value(
				"PIM Publication Snapshot", before_plan["simple_product"]["snapshot"], "canonical_payload"
			),
			snapshot_payload,
		)
		self.assertEqual(frappe.db.count("PIM Sync Log"), logs)
		profile.description = "Internal note only"
		profile.save()
		self.assertTrue(evaluate_woocommerce_plan_currentness(doc.name)["current"])
		self.assertEqual(capture_woocommerce_plan(profile.name), doc.name)
		instance = frappe.get_doc("PIM External Instance", built["instance"].name)
		frappe.db.set_value(
			"PIM External Instance",
			instance.name,
			"base_url",
			"https://staging.example.test",
			update_modified=False,
		)
		self.assertFalse(evaluate_woocommerce_plan_currentness(doc.name)["current"])
		self.assertIn("target_url_changed", evaluate_woocommerce_plan_currentness(doc.name)["reasons"])
		changed = capture_woocommerce_plan(profile.name)
		self.assertNotEqual(changed, doc.name)
		original = frappe.get_doc(DOCTYPE, doc.name)
		self.assertEqual(original.provider_document_hash, before_plan["provider_document_hash"])
		self.assertEqual(original.material_input_hash, doc.material_input_hash)

	def test_nonmaterial_edits_stay_current_and_material_edits_do_not(self):
		helper = self._helper()
		built = helper._catalogue("order", "Order Pump")
		second = helper._sibling_listing(built, "20L", "20 L")
		built["model"] = helper._approve(built["model"], built["editor"], built["reviewer"], built["manager"])
		built["listing"] = helper._approve(
			built["listing"], built["editor"], built["reviewer"], built["manager"]
		)
		second = helper._approve(second, built["editor"], built["reviewer"], built["manager"])
		prepare_publication_snapshot(built["listing"].name)
		prepare_publication_snapshot(second.name)
		profile = helper._profile(built, "Variable", [second.name, built["listing"].name])
		name = capture_woocommerce_plan(profile.name)
		rows = list(profile.participating_listings)
		rows.reverse()
		profile.participating_listings = rows
		profile.description = "Reordered note"
		profile.save()
		family = frappe.db.get_value("PIM Product Model", built["model"].name, "product_family")
		attribute = frappe.db.get_value(
			"PIM Family Attribute", {"parent": family, "variant_dimension": 1}, "attribute"
		)
		frappe.db.set_value(
			"PIM Attribute", attribute, "description", "Internal attribute note", update_modified=False
		)
		other_locale = ensure_language("fr-FR", "French (France)")
		make_mapping(
			built["instance"].name,
			"PIM Product Model",
			built["model"].name,
			"unrelated-remote",
			entity_type="product",
			locale=other_locale,
		)
		current = evaluate_woocommerce_plan_currentness(name)
		self.assertTrue(current["current"], current["reasons"])
		frappe.db.set_value("PIM Attribute", attribute, "enabled", 0, update_modified=False)
		disabled = evaluate_woocommerce_plan_currentness(name)
		self.assertFalse(disabled["current"])
		self.assertIn("attribute_disabled", disabled["reasons"])
		frappe.db.set_value("PIM Attribute", attribute, "enabled", 1, update_modified=False)
		category = frappe.db.get_value("PIM Category", {"category_code": f"{built['code']}_pumps"}, "name")
		make_mapping(
			built["instance"].name, "PIM Category", category, "15", entity_type="category", locale=None
		)
		captured_with_fallback = capture_woocommerce_plan(profile.name)
		make_mapping(
			built["instance"].name, "PIM Category", category, "15", entity_type="category", locale="en-GH"
		)
		fallback = evaluate_woocommerce_plan_currentness(captured_with_fallback)
		self.assertFalse(fallback["current"])
		self.assertIn("mapping_fallback_changed", fallback["reasons"])
		frappe.db.set_value(
			"PIM External Instance",
			built["instance"].name,
			"environment",
			"Production",
			update_modified=False,
		)
		self.assertIn(
			"target_environment_changed",
			evaluate_woocommerce_plan_currentness(captured_with_fallback)["reasons"],
		)
		frappe.db.set_value(
			"PIM External Instance", built["instance"].name, "outbound_mode", "Dry Run", update_modified=False
		)
		self.assertIn(
			"target_mode_changed",
			evaluate_woocommerce_plan_currentness(captured_with_fallback)["reasons"],
		)
		frappe.db.set_value("PIM Sales Surface", built["surface"].name, "enabled", 0, update_modified=False)
		self.assertIn(
			"target_disabled",
			evaluate_woocommerce_plan_currentness(captured_with_fallback)["reasons"],
		)
		frappe.db.set_value(
			"PIM Sales Surface", built["surface"].name, "requires_erp_uom_mapping", 1, update_modified=False
		)
		self.assertIn(
			"target_uom_gate_changed",
			evaluate_woocommerce_plan_currentness(captured_with_fallback)["reasons"],
		)

	def test_rejected_and_stale_inputs_do_not_create_a_partial_capture(self):
		helper = self._helper()
		built = helper._approved("block", "Blocked Pump")
		profile = helper._profile(built, "Simple", [built["listing"].name])
		name = capture_woocommerce_plan(profile.name)
		profile.topology = "Unconfigured"
		profile.participating_listings = []
		profile.save()
		with self.assertRaises(validation_errors()):
			capture_woocommerce_plan(profile.name)
		self.assertEqual(frappe.db.count(DOCTYPE), 1)
		self._act_reopen(helper, built)
		stale = evaluate_woocommerce_plan_currentness(name)
		self.assertFalse(stale["current"])
		self.assertTrue(
			{"snapshot_ineligible", "profile_not_transformable", "snapshot_missing"} & set(stale["reasons"])
		)
		with self.assertRaises(validation_errors()):
			capture_woocommerce_plan(profile.name)
		self.assertTrue(frappe.db.exists(DOCTYPE, name))
		self.assertEqual(frappe.db.count(DOCTYPE), 1)
		missing = evaluate_woocommerce_plan_currentness("PIM-WPLAN-DOES-NOT-EXIST")
		self.assertEqual(missing, {"current": False, "reasons": ["missing_capture"]})

	def test_server_seals_forged_values_and_blocks_later_changes(self):
		helper = self._helper()
		built = helper._approved("seal", "Sealed Pump")
		profile = helper._profile(built, "Simple", [built["listing"].name])
		forged = frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"woocommerce_profile": profile.name,
				"provider_document_hash": "f" * 64,
				"material_input_hash": "a" * 64,
				"capture_status": "Approved",
				"captured_by": "Guest",
				"provider_plan": '{"forged": true}',
			}
		)
		forged.insert()
		self.assertEqual(forged.capture_status, "Captured for review")
		self.assertNotEqual(forged.provider_document_hash, "f" * 64)
		self.assertEqual(forged.captured_by, "Administrator")
		self.assertNotIn("forged", forged.provider_plan or "")
		self.assertEqual(capture_woocommerce_plan(profile.name), forged.name)
		forged.topology = "Variable"
		with self.assertRaises(validation_errors()):
			forged.save()
		with self.assertRaises(validation_errors()):
			forged.delete()
		frappe.set_user(built["manager"].name)
		try:
			with self.assertRaises((frappe.PermissionError, *validation_errors())):
				frappe.delete_doc(DOCTYPE, forged.name)
		finally:
			frappe.set_user("Administrator")
		with self.assertRaises(validation_errors()):
			frappe.rename_doc(DOCTYPE, forged.name, f"{forged.name}-RENAMED", force=True)

	def test_permissions_follow_roles_and_profile_access(self):
		helper = self._helper()
		first = helper._approved("allow", "Allowed Pump")
		second = helper._approved("other", "Other Pump")
		profile_a = helper._profile(first, "Simple", [first["listing"].name])
		profile_b = helper._profile(second, "Simple", [second["listing"].name])
		capture_a = capture_woocommerce_plan(profile_a.name)
		capture_b = capture_woocommerce_plan(profile_b.name)
		viewer = make_user("woo.viewer.allow@example.com", "PIM Viewer")
		reviewer = first["reviewer"]
		editor = first["editor"]
		manager = first["manager"]
		system_manager = make_user("woo.system.allow@example.com", "System Manager")
		for user, can_create in (
			(manager, True),
			(system_manager, True),
			(editor, False),
			(reviewer, False),
			(viewer, False),
		):
			self.assertEqual(
				bool(frappe.has_permission(DOCTYPE, "create", user=user.name)),
				can_create,
			)
			self.assertTrue(frappe.has_permission(DOCTYPE, "read", user=user.name))
			self.assertFalse(frappe.has_permission(DOCTYPE, "write", user=user.name))
			self.assertFalse(frappe.has_permission(DOCTYPE, "delete", user=user.name))
		frappe.set_user(editor.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				capture_woocommerce_plan(profile_a.name)
		finally:
			frappe.set_user("Administrator")
		hr = make_user("woo.hr.allow@example.com", "HR Manager")
		website = frappe.get_doc(
			{
				"doctype": "User",
				"email": "woo.website.allow@example.com",
				"first_name": "Website",
				"send_welcome_email": 0,
				"user_type": "Website User",
			}
		).insert(ignore_permissions=True)
		for user in (hr.name, website.name, "Guest"):
			self.assertFalse(frappe.has_permission(DOCTYPE, "read", user=user))
			self.assertFalse(frappe.has_permission(DOCTYPE, "create", user=user))
		self.assertFalse(frappe.has_permission("Item", "write", user=viewer.name))
		self.assertFalse(frappe.has_permission("Employee", "read", user=viewer.name))
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": viewer.name,
				"allow": "PIM WooCommerce Publication Profile",
				"for_value": profile_a.name,
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)
		frappe.set_user(viewer.name)
		try:
			visible = frappe.get_list(DOCTYPE, pluck="name")
			self.assertIn(capture_a, visible)
			self.assertNotIn(capture_b, visible)
			from frappe.desk.form.load import getdoc

			getdoc(DOCTYPE, capture_a)
			with self.assertRaises(frappe.PermissionError):
				getdoc(DOCTYPE, capture_b)
		finally:
			frappe.set_user("Administrator")

	def test_duplicate_race_and_mid_capture_change_fail_closed(self):
		helper = self._helper()
		built = helper._approved("race", "Race Pump")
		profile = helper._profile(built, "Simple", [built["listing"].name])
		first = capture_woocommerce_plan(profile.name)
		real = __import__(
			"cetech_commerce_bridge.woocommerce.plan_snapshots", fromlist=["_existing"]
		)._existing
		calls = {"n": 0}

		def miss_once(capture_key):
			calls["n"] += 1
			if calls["n"] == 1:
				return None
			return real(capture_key)

		with patch("cetech_commerce_bridge.woocommerce.plan_snapshots._existing", side_effect=miss_once):
			second = capture_woocommerce_plan(profile.name)
		self.assertEqual(second, first)
		self.assertEqual(frappe.db.count(DOCTYPE), 1)
		calls["n"] = 0

		def drift(profile_name):
			collected = real_collect(profile_name)
			calls["n"] += 1
			if calls["n"] == 2:
				collected["manifest"] = dict(collected["manifest"])
				collected["manifest"]["profile"] = dict(collected["manifest"]["profile"])
				collected["manifest"]["profile"]["locale"] = "fr-FR"
			return collected

		real_collect = __import__(
			"cetech_commerce_bridge.woocommerce.plan", fromlist=["collect_woocommerce_specification"]
		).collect_woocommerce_specification
		with patch(
			"cetech_commerce_bridge.woocommerce.plan_snapshots.collect_woocommerce_specification",
			side_effect=drift,
		):
			with self.assertRaises(validation_errors()):
				capture_woocommerce_plan(profile.name)
		self.assertEqual(frappe.db.count(DOCTYPE), 1)

	def test_preparers_seal_direct_inserts_when_sources_are_readable(self):
		helper = self._helper()
		built = helper._approved("prep", "Prepared Pump")
		profile = helper._profile(built, "Simple", [built["listing"].name])
		other = helper._approved("prep2", "Second Prepared Pump")
		second = helper._profile(other, "Simple", [other["listing"].name])
		manager = built["manager"]
		system_manager = make_user("woo.system.prepare@example.com", "System Manager")
		frappe.set_user(manager.name)
		try:
			captured = capture_woocommerce_plan(profile.name)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(DOCTYPE, captured, "capture_status"), "Captured for review")
		frappe.set_user(system_manager.name)
		try:
			forged = frappe.get_doc(
				{
					"doctype": DOCTYPE,
					"woocommerce_profile": second.name,
					"capture_status": "Approved",
					"provider_document_hash": "ab" * 32,
				}
			)
			forged.insert()
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(forged.capture_status, "Captured for review")
		self.assertNotEqual(forged.provider_document_hash, "ab" * 32)
		self.assertTrue(forged.source_snapshots)

	def test_source_snapshot_restriction_hides_payload_and_blocks_currentness(self):
		helper = self._helper()
		first = helper._approved("srca", "Source A Pump")
		second = helper._approved("srcb", "Source B Pump")
		profile_a = helper._profile(first, "Simple", [first["listing"].name])
		profile_b = helper._profile(second, "Simple", [second["listing"].name])
		capture_a = capture_woocommerce_plan(profile_a.name)
		capture_b = capture_woocommerce_plan(profile_b.name)
		snapshot_a = frappe.db.get_value(
			"PIM WooCommerce Plan Snapshot Source", {"parent": capture_a}, "publication_snapshot"
		)
		viewer = make_user("woo.source.viewer@example.com", "PIM Viewer")
		self._limit_snapshots(viewer.name, snapshot_a)
		frappe.set_user(viewer.name)
		try:
			self.assertTrue(
				frappe.has_permission("PIM WooCommerce Publication Profile", "read", doc=profile_b.name)
			)
			visible = frappe.get_list(DOCTYPE, fields=["name", "provider_plan", "material_manifest"])
			names = [row.name for row in visible]
			self.assertIn(capture_a, names)
			self.assertNotIn(capture_b, names)
			from frappe.desk.form.load import getdoc
			from frappe.model.db_query import DatabaseQuery

			getdoc(DOCTYPE, capture_a)
			with self.assertRaises(frappe.PermissionError):
				getdoc(DOCTYPE, capture_b)
			exported = DatabaseQuery(DOCTYPE).execute(fields=["name", "provider_plan"])
			exported_names = [row.name for row in exported]
			self.assertIn(capture_a, exported_names)
			self.assertNotIn(capture_b, exported_names)
			loaded = {"snapshots": 0}
			original = frappe.get_doc

			def guard(*args, **kwargs):
				doctype = args[0] if args else kwargs.get("doctype")
				if doctype == "PIM Publication Snapshot":
					loaded["snapshots"] += 1
				return original(*args, **kwargs)

			with patch("frappe.get_doc", side_effect=guard):
				refused = evaluate_woocommerce_plan_currentness(capture_b)
			self.assertEqual(refused, {"current": False, "reasons": ["source_unreadable"]})
			self.assertEqual(loaded["snapshots"], 0)
			self.assertTrue(evaluate_woocommerce_plan_currentness(capture_a)["current"])
		finally:
			frappe.set_user("Administrator")
		manager = first["manager"]
		self._limit_snapshots(manager.name, snapshot_a)
		before = frappe.db.count(DOCTYPE)
		frappe.set_user(manager.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				capture_woocommerce_plan(profile_b.name)
			with self.assertRaises((frappe.PermissionError, *validation_errors())):
				frappe.get_doc({"doctype": DOCTYPE, "woocommerce_profile": profile_b.name}).insert()
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count(DOCTYPE), before)

	def test_disabled_inputs_cannot_be_captured_or_reported_current(self):
		helper = self._helper()
		built = helper._approved("disable", "Disabled Pump")
		profile = helper._profile(built, "Simple", [built["listing"].name])
		family = frappe.db.get_value("PIM Product Model", built["model"].name, "product_family")
		attribute = frappe.db.get_value(
			"PIM Family Attribute", {"parent": family, "variant_dimension": 1}, "attribute"
		)
		frappe.db.set_value("PIM Product Family", family, "enabled", 0, update_modified=False)
		before = frappe.db.count(DOCTYPE)
		with self.assertRaises(validation_errors()):
			capture_woocommerce_plan(profile.name)
		self.assertEqual(frappe.db.count(DOCTYPE), before)
		frappe.db.set_value("PIM Product Family", family, "enabled", 1, update_modified=False)
		name = capture_woocommerce_plan(profile.name)
		frappe.db.set_value("PIM Product Family", family, "enabled", 0, update_modified=False)
		family_state = evaluate_woocommerce_plan_currentness(name)
		self.assertFalse(family_state["current"])
		self.assertIn("family_disabled", family_state["reasons"])
		frappe.db.set_value("PIM Product Family", family, "enabled", 1, update_modified=False)
		frappe.db.set_value("PIM Attribute", attribute, "enabled", 0, update_modified=False)
		disabled = evaluate_woocommerce_plan_currentness(name)
		self.assertFalse(disabled["current"])
		self.assertIn("attribute_disabled", disabled["reasons"])
		with self.assertRaises(validation_errors()):
			capture_woocommerce_plan(profile.name)
		self.assertEqual(frappe.db.count(DOCTYPE), 1)
		collected = collect_woocommerce_specification(profile.name)
		plan = WooCommerceAdapter().to_provider_plan(collected["spec"])
		manifest = _with_plan(collected["manifest"], plan)
		material_hash = payload_hash(manifest)
		provider_hash = plan["provider_document_hash"]
		frappe.db.set_value(
			DOCTYPE,
			name,
			{
				"material_manifest": canonical_json(manifest),
				"material_input_hash": material_hash,
				"provider_document_hash": provider_hash,
				"provider_plan": canonical_json(plan),
				"capture_key": payload_hash(
					{
						"capture_contract": CAPTURE_CONTRACT,
						"profile": profile.name,
						"material_input_hash": material_hash,
						"provider_document_hash": provider_hash,
					}
				),
			},
			update_modified=False,
		)
		laundered = evaluate_woocommerce_plan_currentness(name)
		self.assertFalse(laundered["current"])
		self.assertIn("attribute_disabled", laundered["reasons"])
		frappe.db.set_value("PIM Attribute", attribute, "enabled", 1, update_modified=False)
		restored = capture_woocommerce_plan(profile.name)
		self.assertNotEqual(restored, name)
		self.assertTrue(evaluate_woocommerce_plan_currentness(restored)["current"])

	def test_stale_snapshot_rejects_capture_while_profile_stays_configured(self):
		helper = self._helper()
		built = helper._approved("stale", "Stale Pump")
		profile = helper._profile(built, "Simple", [built["listing"].name])
		name = capture_woocommerce_plan(profile.name)
		self._act_reopen(helper, built)
		self.assertEqual(frappe.db.get_value(DOCTYPE, name, "topology"), "Simple")
		before = frappe.db.count(DOCTYPE)
		with self.assertRaises(validation_errors()):
			capture_woocommerce_plan(profile.name)
		self.assertEqual(frappe.db.count(DOCTYPE), before)
		reasons = evaluate_woocommerce_plan_currentness(name)["reasons"]
		self.assertIn("snapshot_ineligible", reasons)
		self.assertFalse(any("Unconfigured" in reason for reason in reasons))

	def test_unsafe_target_urls_are_rejected_without_being_stored(self):
		helper = self._helper()
		built = helper._approved("url", "URL Pump")
		profile = helper._profile(built, "Simple", [built["listing"].name])
		name = capture_woocommerce_plan(profile.name)
		marker = "secretmarker"
		unsafe = (
			f"https://user:{marker}@staging.example.test/shop",
			f"https://staging.example.test/shop?token={marker}",
			f"https://staging.example.test/shop#{marker}",
		)
		for value in unsafe:
			frappe.db.set_value(
				"PIM External Instance", built["instance"].name, "base_url", value, update_modified=False
			)
			before = frappe.db.count(DOCTYPE)
			with self.assertRaises(validation_errors()) as caught:
				capture_woocommerce_plan(profile.name)
			self.assertNotIn(marker, str(caught.exception))
			self.assertEqual(frappe.db.count(DOCTYPE), before)
			current = evaluate_woocommerce_plan_currentness(name)
			self.assertFalse(current["current"])
			self.assertIn("secret_rejected", current["reasons"])
			self.assertNotIn(marker, frappe.as_json(current))
		stored = " ".join(
			frappe.get_all(DOCTYPE, filters={"woocommerce_profile": profile.name}, pluck="material_manifest")
		)
		self.assertNotIn(marker, stored)
		frappe.db.set_value(
			"PIM External Instance",
			built["instance"].name,
			"base_url",
			"https://staging.example.test/shop",
			update_modified=False,
		)
		fresh = capture_woocommerce_plan(profile.name)
		self.assertNotEqual(fresh, name)
		self.assertTrue(evaluate_woocommerce_plan_currentness(fresh)["current"])
		self.assertIn("/shop", frappe.db.get_value(DOCTYPE, fresh, "material_manifest"))

	def test_later_denied_snapshot_is_refused_before_its_payload_is_read(self):
		helper = self._helper()
		built = helper._approved("later", "Later Pump")
		control = helper._approved("laterok", "Later Control Pump")
		profile = helper._profile(built, "Simple", [built["listing"].name])
		control_profile = helper._profile(control, "Simple", [control["listing"].name])
		captured = capture_woocommerce_plan(profile.name)
		control_capture = capture_woocommerce_plan(control_profile.name)
		snapshot_a = frappe.db.get_value(
			"PIM WooCommerce Plan Snapshot Source", {"parent": captured}, "publication_snapshot"
		)
		control_snapshot = frappe.db.get_value(
			"PIM WooCommerce Plan Snapshot Source", {"parent": control_capture}, "publication_snapshot"
		)
		self._act_reopen(helper, built)
		model = frappe.get_doc("PIM Product Model", built["model"].name)
		model.lifecycle_status = "Discontinued"
		model.save()
		helper._approve(model, built["editor"], built["reviewer"], built["manager"])
		later = prepare_publication_snapshot(built["listing"].name)
		self.assertNotEqual(later.name, snapshot_a)
		marker = "PAYLOADMARKER"
		frappe.db.set_value(
			"PIM Publication Snapshot",
			later.name,
			"canonical_payload",
			marker,
			update_modified=False,
		)
		viewer = make_user("woo.later.viewer@example.com", "PIM Viewer")
		self._limit_snapshots(viewer.name, snapshot_a)
		self._limit_snapshots(viewer.name, control_snapshot)
		frappe.set_user(viewer.name)
		try:
			self.assertTrue(
				frappe.has_permission("PIM WooCommerce Publication Profile", "read", doc=profile.name)
			)
			refused, loaded = self._guard_snapshot_payload(
				lambda: evaluate_woocommerce_plan_currentness(captured)
			)
			self.assertEqual(refused, {"current": False, "reasons": ["source_unreadable"]})
			self.assertEqual(loaded, {"snapshots": 0, "payload_sql": 0})
			self.assertNotIn(marker, frappe.as_json(refused))
			self.assertTrue(evaluate_woocommerce_plan_currentness(control_capture)["current"])
		finally:
			frappe.set_user("Administrator")
		manager = built["manager"]
		self._limit_snapshots(manager.name, snapshot_a)
		self._limit_snapshots(manager.name, control_snapshot)
		before = frappe.db.count(DOCTYPE)
		frappe.set_user(manager.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				self._guard_snapshot_payload(lambda: capture_woocommerce_plan(profile.name))
			self.assertEqual(self._payload_guard, {"snapshots": 0, "payload_sql": 0})
			with self.assertRaises(frappe.PermissionError):
				self._guard_snapshot_payload(
					lambda: frappe.get_doc({"doctype": DOCTYPE, "woocommerce_profile": profile.name}).insert()
				)
			self.assertEqual(self._payload_guard, {"snapshots": 0, "payload_sql": 0})
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count(DOCTYPE), before)

	def test_offer_permission_on_snapshots_hides_the_capture(self):
		helper = self._helper()
		first = helper._approved("offera", "Offer A Pump")
		second = helper._approved("offerb", "Offer B Pump")
		profile_a = helper._profile(first, "Simple", [first["listing"].name])
		profile_b = helper._profile(second, "Simple", [second["listing"].name])
		capture_a = capture_woocommerce_plan(profile_a.name)
		capture_b = capture_woocommerce_plan(profile_b.name)
		viewer = make_user("woo.offer.viewer@example.com", "PIM Viewer")
		self._limit_offer_on_snapshots(viewer.name, first["offer"].name)
		frappe.set_user(viewer.name)
		try:
			self.assertTrue(
				frappe.has_permission("PIM WooCommerce Publication Profile", "read", doc=profile_b.name)
			)
			visible = [row.name for row in frappe.get_list(DOCTYPE, fields=["name", "provider_plan"])]
			self.assertIn(capture_a, visible)
			self.assertNotIn(capture_b, visible)
			from frappe.desk.form.load import getdoc
			from frappe.model.db_query import DatabaseQuery

			getdoc(DOCTYPE, capture_a)
			with self.assertRaises(frappe.PermissionError):
				getdoc(DOCTYPE, capture_b)
			exported = [row.name for row in DatabaseQuery(DOCTYPE).execute(fields=["name", "provider_plan"])]
			self.assertIn(capture_a, exported)
			self.assertNotIn(capture_b, exported)
			refused, loaded = self._guard_snapshot_payload(
				lambda: evaluate_woocommerce_plan_currentness(capture_b)
			)
			self.assertEqual(refused, {"current": False, "reasons": ["source_unreadable"]})
			self.assertEqual(loaded, {"snapshots": 0, "payload_sql": 0})
			self.assertTrue(evaluate_woocommerce_plan_currentness(capture_a)["current"])
		finally:
			frappe.set_user("Administrator")
		manager = first["manager"]
		self._limit_offer_on_snapshots(manager.name, first["offer"].name)
		before = frappe.db.count(DOCTYPE)
		frappe.set_user(manager.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				capture_woocommerce_plan(profile_b.name)
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc({"doctype": DOCTYPE, "woocommerce_profile": profile_b.name}).insert()
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count(DOCTYPE), before)

	def test_malformed_target_urls_fail_closed(self):
		helper = self._helper()
		built = helper._approved("malurl", "Malformed URL Pump")
		profile = helper._profile(built, "Simple", [built["listing"].name])
		name = capture_woocommerce_plan(profile.name)
		unsafe = (
			"not-a-url",
			"ftp://staging.example.test/path",
			"https:///shop",
			"https://[gggg]/shop",
			"https://[::1",
			"https://staging.example.test:99999/shop",
		)
		for value in unsafe:
			frappe.db.set_value(
				"PIM External Instance", built["instance"].name, "base_url", value, update_modified=False
			)
			before = frappe.db.count(DOCTYPE)
			with self.assertRaises(validation_errors()) as caught:
				capture_woocommerce_plan(profile.name)
			self.assertNotIn(value, str(caught.exception))
			self.assertEqual(frappe.db.count(DOCTYPE), before)
			current = evaluate_woocommerce_plan_currentness(name)
			self.assertFalse(current["current"])
			self.assertEqual(current["reasons"], ["secret_rejected"])
			self.assertNotIn(value, frappe.as_json(current))
		http_name = None
		for value in ("http://staging.example.test/shop", ""):
			frappe.db.set_value(
				"PIM External Instance", built["instance"].name, "base_url", value, update_modified=False
			)
			fresh = capture_woocommerce_plan(profile.name)
			self.assertNotEqual(fresh, name)
			self.assertTrue(evaluate_woocommerce_plan_currentness(fresh)["current"])
			if value:
				http_name = fresh
				self.assertIn(value, frappe.db.get_value(DOCTYPE, fresh, "material_manifest"))
			name = fresh
		self.assertTrue(http_name)

	def test_profile_link_permission_gates_capture_list_and_currentness(self):
		helper = self._helper()
		first = helper._approved("profa", "Profile A Pump")
		second = helper._approved("profb", "Profile B Pump")
		profile_a = helper._profile(first, "Simple", [first["listing"].name])
		profile_b = helper._profile(second, "Simple", [second["listing"].name])
		capture_a = capture_woocommerce_plan(profile_a.name)
		capture_b = capture_woocommerce_plan(profile_b.name)
		snapshot_b = frappe.db.get_value(
			"PIM WooCommerce Plan Snapshot Source", {"parent": capture_b}, "publication_snapshot"
		)
		manager = first["manager"]
		reader = make_user("woo.profile.reader@example.com", "PIM Viewer")
		for user in (manager.name, reader.name):
			self._limit_model_on_profiles(user, first["model"].name)
			self.assertEqual(
				frappe.db.get_value(
					"User Permission",
					{"user": user, "allow": "PIM Product Model"},
					"applicable_for",
				),
				"PIM WooCommerce Publication Profile",
			)
		for user in (manager.name, reader.name):
			frappe.set_user(user)
			try:
				self.assertFalse(
					frappe.has_permission("PIM WooCommerce Publication Profile", "read", doc=profile_b.name)
				)
				self.assertTrue(
					frappe.has_permission("PIM WooCommerce Publication Profile", "read", doc=profile_a.name)
				)
				self.assertTrue(
					frappe.has_permission("PIM Publication Snapshot", "read", doc=snapshot_b, user=user)
				)
				self.assertTrue(frappe.has_permission(DOCTYPE, "read", user=user))
			finally:
				frappe.set_user("Administrator")
		frappe.set_user(reader.name)
		try:
			from frappe.desk.form.load import getdoc
			from frappe.model.db_query import DatabaseQuery

			visible = [row.name for row in frappe.get_list(DOCTYPE, fields=["name"])]
			self.assertIn(capture_a, visible)
			self.assertNotIn(capture_b, visible)
			getdoc(DOCTYPE, capture_a)
			with self.assertRaises(frappe.PermissionError):
				getdoc(DOCTYPE, capture_b)
			exported = [row.name for row in DatabaseQuery(DOCTYPE).execute(fields=["name"])]
			self.assertIn(capture_a, exported)
			self.assertNotIn(capture_b, exported)
			with self.assertRaises(frappe.PermissionError):
				self._guard_snapshot_payload(lambda: evaluate_woocommerce_plan_currentness(capture_b))
			self.assertEqual(self._payload_guard, {"snapshots": 0, "payload_sql": 0})
			self.assertTrue(evaluate_woocommerce_plan_currentness(capture_a)["current"])
		finally:
			frappe.set_user("Administrator")
		before = frappe.db.count(DOCTYPE)
		frappe.set_user(manager.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				self._guard_snapshot_payload(lambda: capture_woocommerce_plan(profile_b.name))
			self.assertEqual(self._payload_guard, {"snapshots": 0, "payload_sql": 0})
			with self.assertRaises(frappe.PermissionError):
				self._guard_snapshot_payload(
					lambda: frappe.get_doc(
						{"doctype": DOCTYPE, "woocommerce_profile": profile_b.name}
					).insert()
				)
			self.assertEqual(self._payload_guard, {"snapshots": 0, "payload_sql": 0})
			self.assertEqual(capture_woocommerce_plan(profile_a.name), capture_a)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count(DOCTYPE), before)
		self.assertTrue(evaluate_woocommerce_plan_currentness(capture_a)["current"])

	def _limit_snapshots(self, user, snapshot):
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "PIM Publication Snapshot",
				"for_value": snapshot,
				"apply_to_all_doctypes": 0,
			}
		).insert(ignore_permissions=True)

	def _limit_offer_on_snapshots(self, user, offer):
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "PIM Sellable Offer",
				"for_value": offer,
				"applicable_for": "PIM Publication Snapshot",
				"apply_to_all_doctypes": 0,
			}
		).insert(ignore_permissions=True)

	def _limit_model_on_profiles(self, user, model):
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "PIM Product Model",
				"for_value": model,
				"applicable_for": "PIM WooCommerce Publication Profile",
				"apply_to_all_doctypes": 0,
			}
		).insert(ignore_permissions=True)

	def _guard_snapshot_payload(self, fn):
		loaded = {"snapshots": 0, "payload_sql": 0}
		original_doc = frappe.get_doc
		original_lazy = frappe.get_lazy_doc
		original_sql = frappe.db.sql

		def guard_doc(*args, **kwargs):
			doctype = args[0] if args else kwargs.get("doctype")
			if doctype == "PIM Publication Snapshot":
				loaded["snapshots"] += 1
			return original_doc(*args, **kwargs)

		def guard_lazy(doctype, *args, **kwargs):
			if doctype == "PIM Publication Snapshot":
				loaded["snapshots"] += 1
			return original_lazy(doctype, *args, **kwargs)

		def guard_sql(query, *args, **kwargs):
			text = str(query).lower().replace("`", "")
			if "tabpim publication snapshot" in text and ("canonical_payload" in text or "select *" in text):
				loaded["payload_sql"] += 1
			return original_sql(query, *args, **kwargs)

		self._payload_guard = loaded
		with patch("frappe.get_doc", side_effect=guard_doc):
			with patch("frappe.get_lazy_doc", side_effect=guard_lazy):
				with patch.object(frappe.db, "sql", side_effect=guard_sql):
					return fn(), loaded

	def test_capture_and_currentness_leave_operational_records_unchanged(self):
		helper = self._helper()
		built = helper._approved("bound", "Boundary Pump")
		profile = helper._profile(built, "Simple", [built["listing"].name])
		before = self._operations(built["item"])

		def exercise():
			captured = capture_woocommerce_plan(profile.name)
			current_result = evaluate_woocommerce_plan_currentness(captured)
			preflight_woocommerce_plan(profile.name)
			return captured, current_result

		_name, current = self._offline(exercise)
		after = self._operations(built["item"])
		self.assertTrue(current["current"])
		self.assertEqual(after["captures"], before["captures"] + 1)
		for key in (
			"item",
			"item_price",
			"stock_ledger",
			"gl_entry",
			"salary_slip",
			"employee",
			"sync_logs",
			"snapshots",
		):
			self.assertEqual(after[key], before[key], key)

	def _helper(self):
		return woo_tests.TestWooCommerceProvider(
			"test_simple_plan_is_deterministic_and_has_no_price_or_stock"
		)

	def _act_reopen(self, helper, built):
		helper._act(frappe.get_doc("PIM Product Model", built["model"].name), "Reopen", built["manager"].name)

	def _operations(self, item):
		return {
			"item": frappe.db.get_value(
				"Item", item.name, ["item_code", "item_group", "stock_uom"], as_dict=True
			),
			"item_price": frappe.db.count("Item Price"),
			"stock_ledger": frappe.db.count("Stock Ledger Entry"),
			"gl_entry": frappe.db.count("GL Entry"),
			"salary_slip": (
				frappe.db.count("Salary Slip") if frappe.db.exists("DocType", "Salary Slip") else None
			),
			"employee": frappe.db.count("Employee"),
			"captures": frappe.db.count(DOCTYPE),
			"sync_logs": frappe.db.count("PIM Sync Log"),
			"snapshots": frappe.db.count("PIM Publication Snapshot"),
		}

	def _offline(self, fn):
		calls = {"n": 0}

		def blocked(*args, **kwargs):
			calls["n"] += 1
			raise AssertionError("network")

		original_open = urllib.request.urlopen
		original_socket = socket.create_connection
		urllib.request.urlopen = blocked
		socket.create_connection = blocked
		try:
			result = fn()
		finally:
			urllib.request.urlopen = original_open
			socket.create_connection = original_socket
		self.assertEqual(calls["n"], 0)
		return result
