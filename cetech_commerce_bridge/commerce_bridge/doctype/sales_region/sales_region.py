# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

from frappe.model.document import Document


class SalesRegion(Document):
	"""A place where sales are made, for revenue, cost and profit per place (docs/MARKETS.md)."""

	def before_insert(self):
		self.region_name = " ".join((self.region_name or "").split())
