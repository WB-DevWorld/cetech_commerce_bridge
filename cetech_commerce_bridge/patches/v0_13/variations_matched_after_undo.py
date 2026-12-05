# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Match again the variations an undo of 0.13.2 or before left as "Not Matched Yet".

Bringing products in matches every line it keeps, so a variation reads "Not Matched Yet" only
where an undo set it so (Take in as imported and Take in as new, up to 0.13.2; rehearsal of 5 Dec
2026). Each variation of those products is matched again as Check the products again would. Nothing
is asked of the store, and the lines' dates are kept.
"""

import frappe

from cetech_commerce_bridge.woocommerce.catalogue_import import PRODUCT, match_variations_again


def execute():
	if not frappe.db.table_exists(PRODUCT):
		return
	parents = frappe.db.sql_list(
		f"""select distinct parent_product from `tab{PRODUCT}`
		where kind = 'Variation' and match_status = 'Not Matched Yet' and ifnull(parent_product, '') != ''"""
	)
	match_variations_again(parents)
