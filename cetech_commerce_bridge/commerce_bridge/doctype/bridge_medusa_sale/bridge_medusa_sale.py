# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document

PRICE_LIST_NUMBER = re.compile(r"^plist_[A-Za-z0-9]{1,60}$")


class BridgeMedusaSale(Document):
	def validate(self):
		self.medusa_price_list_id = (self.medusa_price_list_id or "").strip() or None
		if self.medusa_price_list_id and not PRICE_LIST_NUMBER.match(self.medusa_price_list_id):
			frappe.throw(
				_("A price list's number at Medusa begins with plist_, as the store's own page shows it.")
			)
