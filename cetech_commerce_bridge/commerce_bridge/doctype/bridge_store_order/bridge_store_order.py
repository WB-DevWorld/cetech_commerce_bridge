# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class BridgeStoreOrder(Document):
	"""One order as the store has it, and what became of it in ERPNext. Filled by the store app."""

	def onload(self):
		# Where its Sales Order and Delivery Note stand, so that the page says in words what comes
		# next and who does it. Read here, because not everyone who may open a store order may read
		# Sales Orders or Delivery Notes.
		if self.sales_order:
			sales_order = frappe.db.get_value(
				"Sales Order", self.sales_order, ["docstatus", "status", "per_delivered"], as_dict=True
			)
			if sales_order:
				from cetech_commerce_bridge.woocommerce.delivery import may_change_status

				# 0 draft, 1 submitted, 2 cancelled.
				self.set_onload("sales_order_docstatus", sales_order.docstatus)
				self.set_onload("sales_order_status", sales_order.status)
				self.set_onload("sales_order_delivered", flt(sales_order.per_delivered))
				self.set_onload("may_change_sales_order_status", may_change_status(self.sales_order))
		if self.delivery_note:
			self.set_onload(
				"delivery_note_docstatus",
				frappe.db.get_value("Delivery Note", self.delivery_note, "docstatus"),
			)
		self.set_onload("may_submit_delivery_note", bool(frappe.has_permission("Delivery Note", "submit")))
		from cetech_commerce_bridge.woocommerce.delivery import may_make_delivery_note

		# Make its draft Delivery Note is offered, and pressing it named, only to a login that may make
		# one (the review of 0.13.1: a Sales Manager alone was told to press it, then refused).
		self.set_onload("may_make_delivery_note", may_make_delivery_note())
		from cetech_commerce_bridge.paystack.check import may_be_checked

		self.set_onload("may_ask_paystack", may_be_checked(self))
		from cetech_commerce_bridge import waiting_money

		# Its money is confirmed at the shop, by a person: pressing Make its draft Sales Order would
		# only be answered with that.
		self.set_onload("waits_for_its_money", waiting_money.waits(self))
		from cetech_commerce_bridge.wording import full_names

		self.set_onload(
			"full_names", full_names(self, ("dealt_with_by", "payment_checked_by", "ready_to_collect_by"))
		)
		# An order the customer collects: where it stands, and whether this login may press Ready to
		# Collect (collection.py, D79). Nothing for any other order.
		from cetech_commerce_bridge.collection import standing

		self.set_onload("collection", standing(self))

	def validate(self):
		if not self.flags.from_orders:
			frappe.throw(
				_("A store order is filled by the store app and cannot be changed by hand."),
				frappe.ValidationError,
			)
		from cetech_commerce_bridge.paystack.check import stands_against

		if not self.is_new() and self.has_value_changed("transaction_id"):
			# What Paystack said was about another payment.
			self.paystack_result = self.paystack_checked_on = self.paystack_note = None
		if stands_against(self):
			# Reading the order again never takes this away: a person does.
			self.payment_problem = 1

	def on_trash(self):
		frappe.throw(_("A store order is kept."), frappe.ValidationError)
