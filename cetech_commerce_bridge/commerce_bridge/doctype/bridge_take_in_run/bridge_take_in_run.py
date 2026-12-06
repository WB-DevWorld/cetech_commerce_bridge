# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from cetech_commerce_bridge.wording import person_name


class BridgeTakeInRun(Document):
	"""One run of Take in as imported. Only `cetech_commerce_bridge.woocommerce.take_in_imported` writes it."""

	def onload(self):
		# The run's numbers stay as it left them; its page says what undos have taken back since.
		# Products are counted only while they wait in the holding list now: one a later run took
		# in again, or a person has matched or left for later since, is not (review of 0.13.3).
		batches, products = frappe.db.sql(
			"""select count(distinct batch.name),
				count(distinct case when ifnull(product.intake_state, '') in ('', 'Waiting')
					then item.store_product end)
			from `tabBridge Intake Batch` batch
			left join `tabBridge Intake Batch Item` item
				on item.parent = batch.name and item.parenttype = 'Bridge Intake Batch'
			left join `tabBridge Store Product` product on product.name = item.store_product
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
		# The list and the page show the person's name; the login stays behind it, hidden.
		if self.started_by and not self.started_by_name:
			self.started_by_name = person_name(self.started_by)

	def on_trash(self):
		frappe.throw(
			_("A take-in run is a record of what happened and cannot be deleted."), frappe.ValidationError
		)
