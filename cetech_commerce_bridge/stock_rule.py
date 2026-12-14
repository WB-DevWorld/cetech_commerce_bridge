# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What may be sold of an item: one rule for every kind of store. Reads ERPNext only.

Frank's choice (20 Nov 2026): the stock on hand in the chosen warehouses, less what is promised
to Sales Orders (ERPNext's Bin: actual less reserved), never below nought. A pack counts whole
packs: a box of 50 with 120 on hand is 2. Moved here from ``woocommerce/stock.py`` when the
Medusa store came (14 Dec 2026), so that both stores use the same rule.
"""

import math

import frappe
from frappe.utils import flt


def may_be_sold(item, warehouses, pack=1):
	"""Stock on hand in these warehouses, less what Sales Orders reserve, in whole packs; at least 0."""
	rows = frappe.get_all(
		"Bin",
		filters={"item_code": item, "warehouse": ("in", warehouses)},
		fields=["actual_qty", "reserved_qty"],
	)
	free = sum(flt(row.actual_qty) - flt(row.reserved_qty) for row in rows)
	pack = flt(pack) or 1
	return max(0, math.floor(free / pack + 1e-9))
