# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeStoreOrder(Document):
	"""One order as the store has it, and what became of it in ERPNext. Filled by the store app."""

	def onload(self):
		# Whether its Sales Order is still a draft, submitted (1) or cancelled (2): the page says
		# so in words. Read here, because not everyone who may open a store order may read Sales Orders.
		if self.sales_order:
			self.set_onload(
				"sales_order_docstatus", frappe.db.get_value("Sales Order", self.sales_order, "docstatus")
			)

	def validate(self):
		if not self.flags.from_orders:
			frappe.throw(
				_("A store order is filled by the store app and cannot be changed by hand."),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(_("A store order is kept."), frappe.ValidationError)
