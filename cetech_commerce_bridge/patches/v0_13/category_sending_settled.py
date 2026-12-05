# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Say on The Map where each PIM category's products are sent, and keep the largest of a name.

Up to 0.13.1 the first store category mapped to a PIM category kept its number, and a second
was told so once, in a message that went by. The rehearsal against the staging shop's catalogue
(5 Dec 2026) found the smaller of two of the same name kept: "Building Materials" with 4
products, not the one with 72, and "Sandpaper" with 1, not the one with 119. For every PIM
category mapped from The Map, this does what mapping now does: of store categories of the same
name, the one with the most products is kept (unless a person chose), and every line mapped to
the PIM category says where its products are sent. Nothing is asked of the store, and the
lines' dates are kept.
"""

import frappe

from cetech_commerce_bridge.commerce_bridge.doctype.bridge_map_line.bridge_map_line import (
	LINE,
	settle_sending,
	to_the_largest_of_its_name,
)


def execute():
	if not frappe.db.table_exists(LINE) or not frappe.db.has_column(LINE, "sent_here"):
		return
	for store, category in frappe.db.sql(
		f"""select distinct external_instance, pim_category from `tab{LINE}`
		where kind = 'Category' and state = 'Mapped' and ifnull(pim_category, '') != ''"""
	):
		to_the_largest_of_its_name(store, category)
		settle_sending(store, category)
