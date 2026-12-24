# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document

CUSTOMER_NUMBER = re.compile(r"^cus_[A-Za-z0-9]{1,60}$")


class BridgeTradeCustomer(Document):
	def validate(self):
		self.medusa_customer_id = (self.medusa_customer_id or "").strip()
		if not CUSTOMER_NUMBER.match(self.medusa_customer_id):
			frappe.throw(_("A customer number at Medusa begins with cus_, as the store's own page shows it."))
		other = frappe.db.get_value(
			self.doctype,
			{
				"external_instance": self.external_instance,
				"medusa_customer_id": self.medusa_customer_id,
				"name": ("!=", self.name),
			},
			"customer",
		)
		if other:
			frappe.throw(
				_("Customer {0} of this store is already linked to {1}.").format(
					self.medusa_customer_id, other
				)
			)

	def on_update(self):
		from cetech_commerce_bridge.medusa.trade_customers import queue_link

		queue_link(self.name)
