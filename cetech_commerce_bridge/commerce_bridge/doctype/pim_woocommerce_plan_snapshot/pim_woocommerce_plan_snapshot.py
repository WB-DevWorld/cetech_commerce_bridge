# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class PIMWooCommercePlanSnapshot(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw(_("A WooCommerce plan capture cannot be changed."), frappe.ValidationError)
		from cetech_commerce_bridge.woocommerce.plan_snapshots import seal_plan_snapshot

		seal_plan_snapshot(self)

	def on_trash(self):
		from cetech_pim.services.examples import REMOVAL_FLAG

		# The PIM's Remove example products takes away a plan built on example products with them.
		# Nothing else may delete a plan.
		if self.flags.get(REMOVAL_FLAG):
			return
		frappe.throw(_("A WooCommerce plan capture cannot be deleted."), frappe.ValidationError)

	def before_rename(self, old, new, merge=False):
		frappe.throw(_("A WooCommerce plan capture cannot be renamed."), frappe.ValidationError)
