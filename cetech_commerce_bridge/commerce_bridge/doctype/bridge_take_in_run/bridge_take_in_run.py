# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeTakeInRun(Document):
	"""One run of Take in as imported. Only `cetech_commerce_bridge.woocommerce.take_in_imported` writes it."""

	def onload(self):
		# The run's numbers stay as it left them; its page says what undos have taken back since.
		batches, products = frappe.db.sql(
			"""select count(distinct batch.name), count(item.name)
			from `tabBridge Intake Batch` batch
			left join `tabBridge Intake Batch Item` item
				on item.parent = batch.name and item.parenttype = 'Bridge Intake Batch'
			where batch.take_in_run = %s and batch.status = 'Undone'""",
			self.name,
		)[0]
		self.set_onload("undone", {"batches": batches or 0, "products": products or 0})

	def validate(self):
		if not self.flags.from_take_in:
			frappe.throw(
				_("A take-in run is written by the take-in and cannot be changed by hand."),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(
			_("A take-in run is a record of what happened and cannot be deleted."), frappe.ValidationError
		)
