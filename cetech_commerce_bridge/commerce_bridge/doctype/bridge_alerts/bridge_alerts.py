# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

from frappe.model.document import Document


class BridgeAlerts(Document):
	"""Whether PIM Managers are told when a count goes up, and the counts of the last check."""

	def onload(self):
		# The page shows the last counts in words; the record the hourly check compares with stays
		# hidden (the staff guide's walk of 30 Nov 2026 saw it as raw JSON).
		from cetech_commerce_bridge.monitoring import counts_in_words

		self.counts_in_words = counts_in_words(self.last_counts)
