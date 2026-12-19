# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

from frappe.model.document import Document


class SalesChannel(Document):
	"""Where a customer placed the order, for sales and profit per channel (docs/SALES_CHANNELS.md)."""

	def before_insert(self):
		self.channel_name = " ".join((self.channel_name or "").split())
