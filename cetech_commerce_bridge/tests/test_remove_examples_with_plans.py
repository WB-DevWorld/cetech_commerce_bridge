# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The PIM's Remove example products, with store plans made on the examples.

Found on the practice site on 14 Nov: with a store profile and a captured plan on the example
products, the removal stopped ("PIM-SNAP-00005 is linked with PIM WooCommerce Plan Snapshot
PIM-WPLAN-00002") and changed nothing. Here an approved product with a real snapshot, profile and
captured plan is written down as an example, as the PIM's loader writes down what it creates.
"""

import frappe
from cetech_pim.services.examples import RECORD, remove_examples
from cetech_pim.tests.base import PIMTestCase, validation_errors

import cetech_commerce_bridge.tests.test_woocommerce as woo_tests
from cetech_commerce_bridge.woocommerce.plan_snapshots import capture_woocommerce_plan

PLAN = "PIM WooCommerce Plan Snapshot"
PROFILE = "PIM WooCommerce Publication Profile"


class TestRemovingExamplesTakesTheirPlans(PIMTestCase):
	def _helper(self):
		return woo_tests.TestWooCommerceProvider(
			"test_simple_plan_is_deterministic_and_has_no_price_or_stock"
		)

	def _planned(self, code, title):
		helper = self._helper()
		built = helper._approved(code, title)
		profile = helper._profile(built, "Simple", [built["listing"].name])
		built["profile"] = profile.name
		built["plan"] = capture_woocommerce_plan(profile.name)
		built["snapshot"] = frappe.db.get_value(
			"PIM Publication Snapshot", {"listing": built["listing"].name}, "name"
		)
		return built

	def _as_example(self, built):
		for sequence, (doctype, name) in enumerate(
			(
				("PIM Product Model", built["model"].name),
				("PIM SKU", built["sku"].name),
				("PIM Sellable Offer", built["offer"].name),
			),
			start=1,
		):
			frappe.get_doc(
				{
					"doctype": RECORD,
					"reference_doctype": doctype,
					"reference_name": name,
					"sequence": sequence,
				}
			).insert(ignore_permissions=True)

	def test_the_plan_profile_and_snapshot_go_with_the_example_and_a_real_plan_stays(self):
		example = self._planned("exrm", "Example Removal Pump")
		self._as_example(example)
		real = self._planned("realrm", "Real Pump")

		result = remove_examples()

		self.assertFalse(result["status"]["loaded"])
		for doctype, key in (
			(PLAN, "plan"),
			(PROFILE, "profile"),
			("PIM Publication Snapshot", "snapshot"),
		):
			self.assertFalse(frappe.db.exists(doctype, example[key]), doctype)
			self.assertTrue(frappe.db.exists(doctype, real[key]), doctype)
		self.assertFalse(frappe.db.exists("PIM Listing", example["listing"].name))
		self.assertFalse(frappe.db.exists("PIM Product Model", example["model"].name))
		self.assertEqual(
			frappe.db.count("PIM WooCommerce Plan Snapshot Source", {"parent": example["plan"]}), 0
		)
		self.assertTrue(frappe.db.exists("PIM Product Model", real["model"].name))
		# The Item stays: the PIM does not delete what it did not create.
		self.assertTrue(frappe.db.exists("Item", example["item"].name))

	def test_a_captured_plan_still_cannot_be_deleted_by_hand(self):
		built = self._planned("byhand", "By Hand Pump")
		with self.assertRaises(validation_errors()):
			frappe.delete_doc(PLAN, built["plan"], ignore_permissions=True)
		frappe.set_user(built["manager"].name)
		try:
			with self.assertRaises((frappe.PermissionError, *validation_errors())):
				frappe.delete_doc(PLAN, built["plan"])
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists(PLAN, built["plan"]))
