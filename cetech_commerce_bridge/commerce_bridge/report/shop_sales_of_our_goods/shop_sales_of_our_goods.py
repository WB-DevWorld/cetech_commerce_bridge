# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Shop sales of our goods: what the shop sold of one business's goods (Frank, 20 Dec 2026, ADR-0011).

The shop (Consolidated Businesses) sells every business's goods at the till and online, in its own
name. A business sees those sales here, from its own company: every submitted Sales Invoice line of
another company whose Item's "Owning business" is this business, returns included (negative), with
the storefront (Sales Channel), the commerce platform and the store order number, the price the
customer paid before VAT, and what the business is due for it at today's "Shop transfer (before
VAT)" price. The invoices between the business and the shop remain the record of what is owed.

Only the business's own lines are shown: no other business's goods and no customer. Someone may read
it only for a company they may open (their User Permissions on Company).
"""

import frappe
from frappe import _
from frappe.utils import flt

from cetech_commerce_bridge.order_tags import ORDER_NUMBER, PLATFORM, has_field

OWNER = "owning_company"
TRANSFER_LIST = "Shop transfer (before VAT)"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	business = filters.get("business")
	if not business:
		frappe.throw(_("Choose your company."))
	if not frappe.get_list("Company", filters={"name": business}, pluck="name"):
		frappe.throw(_("You may not read the sales of {0}.").format(business), frappe.PermissionError)
	columns = _columns()
	if not has_field("Item", OWNER):
		return columns, [], _('Items have no "Owning business" yet: the shop set-up has not been run.')
	return columns, rows(business, filters), how_supplied(business)


def how_supplied(business):
	"""One line above the report: how this business's goods reach online customers (its Company box)."""
	from cetech_commerce_bridge.supply_orders import SUPPLIES

	if not has_field("Company", SUPPLIES):
		return None
	if frappe.db.get_value("Company", business, SUPPLIES):
		return _(
			'{0} has "Supplies the shop per online order" ticked: for each online order with its goods, the shop sends {0} a Purchase Order and {0} gets a draft Sales Order to deliver and invoice. Till sales come from goods the shop has already bought. "Due to us" is for reading only: the invoices to the shop are what is owed.'
		).format(business)
	return _(
		'{0} has "Supplies the shop per online order" not ticked: the shop sells {0}\'s goods from its own shelf, at the till and online, from goods it has already bought from {0}. No order is sent to {0}. "Due to us" is for reading only: the invoices to the shop are what is owed.'
	).format(business)


def rows(business, filters):
	from cetech_commerce_bridge.channels import tag_field

	channel = tag_field()
	extra = []
	conditions = ""
	values = {
		"business": business,
		"from_date": filters.get("from_date"),
		"to_date": filters.get("to_date"),
	}
	channel_sql = f"line.`{channel}`" if channel and has_field("Sales Invoice Item", channel) else "null"
	platform_sql = f"inv.`{PLATFORM}`" if has_field("Sales Invoice", PLATFORM) else "null"
	number_sql = f"inv.`{ORDER_NUMBER}`" if has_field("Sales Invoice", ORDER_NUMBER) else "null"
	if filters.get("commerce_platform") and platform_sql != "null":
		conditions += f" and {platform_sql} = %(platform)s"
		values["platform"] = filters.get("commerce_platform")
	found = frappe.db.sql(
		f"""select inv.posting_date, inv.name as invoice, inv.company as shop,
			{channel_sql} as storefront, {platform_sql} as platform, {number_sql} as store_order_number,
			line.item_code, line.item_name, line.qty, line.net_rate, line.net_amount
		from `tabSales Invoice Item` line
		join `tabSales Invoice` inv on inv.name = line.parent
		join `tabItem` item on item.name = line.item_code
		where inv.docstatus = 1 and item.`{OWNER}` = %(business)s and inv.company != %(business)s
			and inv.posting_date between %(from_date)s and %(to_date)s{conditions}
		order by inv.posting_date, inv.name, line.idx""",
		values,
		as_dict=True,
	)
	prices = transfer_prices({row.item_code for row in found})
	for row in found:
		price = prices.get(row.item_code)
		row.transfer_price = price
		row.due = flt(price) * flt(row.qty) if price is not None else None
		extra.append(row)
	return extra


def transfer_prices(codes):
	if not codes:
		return {}
	return {
		row.item_code: flt(row.price_list_rate)
		for row in frappe.get_all(
			"Item Price",
			filters={"price_list": TRANSFER_LIST, "item_code": ["in", sorted(codes)]},
			fields=["item_code", "price_list_rate"],
		)
	}


def _columns():
	return [
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 100},
		{
			"fieldname": "invoice",
			"label": _("Shop's invoice"),
			"fieldtype": "Link",
			"options": "Sales Invoice",
			"width": 160,
		},
		{"fieldname": "shop", "label": _("Sold by"), "fieldtype": "Link", "options": "Company", "width": 160},
		{"fieldname": "storefront", "label": _("Storefront"), "fieldtype": "Data", "width": 130},
		{"fieldname": "platform", "label": _("Commerce platform"), "fieldtype": "Data", "width": 120},
		{
			"fieldname": "store_order_number",
			"label": _("Store order number"),
			"fieldtype": "Data",
			"width": 120,
		},
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 130},
		{"fieldname": "item_name", "label": _("Item name"), "fieldtype": "Data", "width": 180},
		{"fieldname": "qty", "label": _("Quantity"), "fieldtype": "Float", "width": 80},
		{
			"fieldname": "net_rate",
			"label": _("Shop's price before VAT"),
			"fieldtype": "Currency",
			"width": 120,
		},
		{
			"fieldname": "net_amount",
			"label": _("Sold for, before VAT"),
			"fieldtype": "Currency",
			"width": 120,
		},
		{
			"fieldname": "transfer_price",
			"label": _("Our price to the shop"),
			"fieldtype": "Currency",
			"width": 120,
		},
		{"fieldname": "due", "label": _("Due to us, before VAT"), "fieldtype": "Currency", "width": 120},
	]
