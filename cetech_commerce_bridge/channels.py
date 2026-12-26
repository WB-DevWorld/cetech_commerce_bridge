# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Sales Channel and the shop's cost centre on the draft Sales Orders the store app makes.

Frank, 19 Dec 2026 ("I agree to all"; doc "Sales channel vs shop: how to track both in ERPNext"):

- **The cost centre is the shop or business that earns the sale**, the same on every channel. A
  paint tin is Paint Shop whether it is sold at the till, on the CETECH web store or in the Matlao
  app. Each order line takes the Selling Cost Center of its Item's defaults for the order's company,
  as ERPNext does at the till (`erpnext.stock.get_item_details.get_default_cost_center`: the Item's
  first, the document's only as a fallback). The store's or location's cost centre is that fallback,
  and the cost centre of the delivery and tax rows, which belong to no one shop.
- **Where the customer placed the order is a Sales Channel**, a second tag ERPNext writes on every
  ledger line beside the cost centre (an accounting dimension on Sales Channel). The channel is
  never a cost centre. "Matlao app" the channel and Matlao the business (a cost centre of
  Consolidated Businesses) are two different things: a paint tin bought in the Matlao app is Paint
  Shop income tagged "Matlao app".

As with Sales Region (regions.py), the dimension is made by the site's set-up (CETECH-ERPNext
`erpnext/bridge/sales_channels.py`), never when the app is installed or migrated, and nothing is
written until it is made and switched on. ERPNext carries the tag from the draft to its Delivery
Note, Sales Invoice and ledger lines.
"""

import frappe

from cetech_commerce_bridge import regions
from cetech_commerce_bridge.regions import DIMENSION, TABLES, has_tag

CHANNEL = "Sales Channel"


def tag_field():
	"""The box ERPNext's accounting dimension on Sales Channel adds to its record types, or None."""
	return frappe.db.get_value(DIMENSION, {"document_type": CHANNEL, "disabled": 0}, "fieldname") or None


def tag_draft(sales_order, channel):
	"""Put a Sales Channel on a draft Sales Order, each line and each delivery and tax row.

	Returns the box's name, or None when nothing was put there (no channel, or no tag set up)."""
	field = tag_field() if channel else None
	if not field:
		return None
	tagged = False
	if has_tag(sales_order.doctype, field):
		sales_order.set(field, channel)
		tagged = True
	for table, doctype in TABLES:
		if not has_tag(doctype, field):
			continue
		for row in sales_order.get(table) or []:
			row.set(field, channel)
			tagged = True
	return field if tagged else None


def tag_till_sale(doc, method=None):
	"""Sales Invoice and POS Invoice ``validate``: a till sale gets its till's Sales Channel.

	ERPNext has the box on the POS Profile and does not copy it to the sale, not at the till's own
	screen either (16.60.0). A channel that stands there stays. Nothing here can stop a sale."""
	if not (doc.get("is_pos") or doc.doctype == "POS Invoice") or not doc.get("pos_profile"):
		return
	field = tag_field()
	if not field or doc.get(field) or not has_tag("POS Profile", field):
		return
	tag_draft(doc, frappe.db.get_value("POS Profile", doc.pos_profile, field))


def carry_tags(sales_order, entry):
	"""Put the Sales Order's Sales Channel and Sales Region on a Payment Entry made for it, and on its rows,
	wherever ERPNext has given them the box: ERPNext does so for a Sales Invoice, not for a payment."""
	for field in (tag_field(), regions.tag_field()):
		value = sales_order.get(field) if field else None
		if not value:
			continue
		for row in (entry, *(entry.get("references") or []), *(entry.get("deductions") or [])):
			if has_tag(row.doctype, field):
				row.set(field, value)


def medusa_channel(store, sales_channel_id, fallback=None):
	"""The Sales Channel of a Medusa order: the connection's line for its Medusa sales channel (by
	Medusa's id, ``sc_...``), else the connection's own Sales Channel (`fallback`)."""
	wanted = str(sales_channel_id or "").strip()
	if wanted:
		for row in frappe.get_all(
			"Bridge Medusa Channel",
			filters={"parent": store, "parenttype": "Bridge Store Connection"},
			fields=["medusa_sales_channel", "sales_channel"],
			order_by="idx asc",
		):
			if (row.medusa_sales_channel or "").strip() == wanted:
				return row.sales_channel
	return fallback or None


def item_cost_centres(company, item_codes):
	"""``{item code: cost centre}``: each Item's Selling Cost Center for this company, when it is one
	that can carry a sale (of that company, not a group). Items with none are left out."""
	codes = sorted({code for code in item_codes if code})
	if not company or not codes:
		return {}
	rows = frappe.get_all(
		"Item Default",
		filters={"parenttype": "Item", "parent": ["in", codes], "company": company},
		fields=["parent", "selling_cost_center"],
	)
	found = {}
	for row in rows:
		centre = row.selling_cost_center
		if not centre or row.parent in found:
			continue
		values = frappe.get_cached_value("Cost Center", centre, ["company", "is_group"])
		if values and values[0] == company and not values[1]:
			found[row.parent] = centre
	return found


def line_cost_centres(sales_order, fallback):
	"""Each item line takes its Item's shop cost centre, else `fallback`; the order and its delivery
	and tax rows take `fallback`. With no fallback, ERPNext's own choice is left where nothing is found."""
	centres = item_cost_centres(
		sales_order.company, [row.item_code for row in sales_order.get("items") or []]
	)
	if fallback:
		sales_order.cost_center = fallback
	for row in sales_order.get("items") or []:
		centre = centres.get(row.item_code) or fallback
		if centre:
			row.cost_center = centre
	if fallback:
		for row in sales_order.get("taxes") or []:
			row.cost_center = fallback
