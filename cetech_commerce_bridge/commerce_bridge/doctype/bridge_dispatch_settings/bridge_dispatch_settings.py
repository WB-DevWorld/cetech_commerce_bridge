# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import nowdate


class BridgeDispatchSettings(Document):
	def validate(self):
		if self.enabled and not self.packed_from:
			self.packed_from = nowdate()
		if self.link_hours is not None and not 1 <= int(self.link_hours or 0) <= 72:
			frappe.throw(_("A run's link works for 1 to 72 hours."))
		if (self.rider_cash_limit or 0) < 0:
			frappe.throw(_("The most cash a rider may hold is 0 or more."))
		for field in ("shelf_warehouse", "rider_cash_account", "cash_handed_in_to"):
			value = self.get(field)
			doctype = "Warehouse" if field == "shelf_warehouse" else "Account"
			if value and self.company and frappe.db.get_value(doctype, value, "company") != self.company:
				frappe.throw(_("{0} belongs to another company than {1}.").format(value, self.company))
		if self.riders_collect_cash and not self.rider_cash_account:
			frappe.throw(_("Choose the Account for Riders' Cash before ticking Riders Collect Cash."))
		if self.riders_collect_cash and not (self.rider_cash_limit or 0) > 0:
			frappe.throw(_("Set the Most Cash One Rider May Hold before ticking Riders Collect Cash."))
