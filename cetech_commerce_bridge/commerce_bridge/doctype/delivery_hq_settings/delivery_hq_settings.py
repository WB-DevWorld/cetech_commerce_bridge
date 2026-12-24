# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class DeliveryHQSettings(Document):
	def validate(self):
		seen = set()
		for row in self.origins or []:
			if row.warehouse in seen:
				frappe.throw(_("Row {0}: {1} is listed twice.").format(row.idx, row.warehouse))
			seen.add(row.warehouse)
			if row.latitude and not -90 <= row.latitude <= 90:
				frappe.throw(_("Row {0}: a latitude is between -90 and 90.").format(row.idx))
			if row.longitude and not -180 <= row.longitude <= 180:
				frappe.throw(_("Row {0}: a longitude is between -180 and 180.").format(row.idx))
