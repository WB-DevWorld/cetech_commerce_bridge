# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The name of a line's goods behind "2 x": with the unit where that is not the Item's own.

A shop may sell a box of 400 nails while ERPNext counts nails (``woocommerce.orders.sold_in``). Such a line
says 1, and "1 x Nails" would send one nail: it reads "1 x Nails (Box)". A line in the Item's own unit reads
as it always did.
"""

FIELDS = ("item_name", "item_code", "uom", "stock_uom")


def title(row):
	"""``row``: a line with ``FIELDS``."""
	name = row.get("item_name") or row.get("item_code")
	unit = row.get("uom")
	return f"{name} ({unit})" if unit and row.get("stock_uom") and unit != row.get("stock_uom") else name
