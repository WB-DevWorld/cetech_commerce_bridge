# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeStoreCustomer(Document):
	"""A store's customer number and the ERPNext Customer it belongs to. Kept by the store app."""

	def onload(self):
		# The wholesale group by its name at the store, with its number beside it, as the store
		# connection's table holds it (the re-run of 4 Dec 2026 read 49242 alone).
		if self.b2bking_group:
			from cetech_commerce_bridge.woocommerce.b2bking import group_label, groups_of

			number = frappe.utils.cint(self.b2bking_group)
			self.set_onload(
				"b2bking_group_label", group_label(groups_of(self.external_instance).get(number), number)
			)

	def validate(self):
		if not self.flags.from_orders:
			frappe.throw(
				_("A store customer is kept by the store app and cannot be changed by hand."),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(_("A store customer is kept."), frappe.ValidationError)
