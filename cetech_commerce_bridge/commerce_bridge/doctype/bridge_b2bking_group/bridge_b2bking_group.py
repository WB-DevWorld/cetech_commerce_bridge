# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

from frappe.model.document import Document

# The pairing of a B2BKing group is a person's choice: these boxes keep what the row came with.
# When its Store Connection is saved, Frappe fills each empty Link box of a new row from the site's
# and the person's defaults (`Document._set_defaults` makes a new row with `frappe.new_doc`, whose
# `create_new.get_user_default_value` takes a User Permission marked as default, else the default
# named like the box: Selling Settings' save writes its Default Customer Group as `customer_group`;
# then `update_if_missing` copies those values into the row). So every group read from a store came
# in paired with Individual on a site set up for selling (seen on the laptop, 5 Dec 2026).
LEFT_AS_THEY_CAME = ("customer_group", "price_list")


class BridgeB2BKingGroup(Document):
	def __setup__(self):
		# Frappe calls this as it makes each row in memory, just after emptying the list.
		self.dont_update_if_missing = [*self.dont_update_if_missing, *LEFT_AS_THEY_CAME]
