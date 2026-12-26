# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

from frappe.model.document import Document

from cetech_commerce_bridge import customer_requests


class BridgeCustomerRequest(Document):
	"""A customer asked for goods we could not give them. The rules are in ``customer_requests.py``."""

	def validate(self):
		customer_requests.check(self)

	def on_update(self):
		customer_requests.place(self)

	def on_trash(self):
		customer_requests.forget(self)
