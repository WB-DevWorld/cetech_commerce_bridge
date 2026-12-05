# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

from frappe.model.document import Document

# A line names the Customer Group of the group it is for, as the reading found it; a line for everyone
# names none. Frappe would fill the empty box from the site's defaults when the line is saved, as for a
# B2BKing group's row (`bridge_b2bking_group.py` says how).
LEFT_AS_IT_CAME = ("customer_group",)


class BridgeStorePriceLine(Document):
	"""One price, tier or rule the store holds, as the last reading found it. Read only."""

	def __setup__(self):
		# Frappe calls this as it makes the line in memory, just after emptying the list.
		self.dont_update_if_missing = [*self.dont_update_if_missing, *LEFT_AS_IT_CAME]
