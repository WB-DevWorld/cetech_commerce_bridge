# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Daily sales and profit: a day's sales, cost of goods and gross profit by company, shop and
storefront, or the goods running low (storefront team's request E7, CETECH-ERPNext issue 116;
Frank, 24 Dec 2026: build what does not need him). Read only: nothing is written.

**Sales and profit** reads ERPNext's ledger (GL Entry, not cancelled), so every way a sale is booked
counts once: till sales (once the till is closed, when ERPNext books them), desk invoices and the
invoices made from store orders, returns included (negative).

- Sales = credit minus debit on the company's Income accounts (goods, delivery income), before VAT.
- Cost of goods = debit minus credit on its accounts of type Cost of Goods Sold, which ERPNext books
  from the stock's valuation when goods leave. It is only as right as the costs on the stock.
- Gross profit = sales minus cost of goods; margin = gross profit over sales.

Shop is the ledger line's cost centre (each line takes its Item's shop or business, channels.py).
Storefront is its Sales Channel (Shop till, Desk, CETECH web store, Matlao app, ...), the
accounting dimension the site's set-up makes; without it the column is left empty. Costs that are
not cost of goods (fees, wages, rent) are left out: the Profit and Loss Statement grouped by the
Sales Channel dimension shows the full profit.

**Low stock** lists, per warehouse, each Item whose projected quantity (on hand, less what orders
have reserved, plus what is on order) is at or below its reorder level for that warehouse, and each
Item with nothing on hand that sold in the dates chosen.

A person sees only the companies they may open (their User Permissions on Company).
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate

SALES = "Sales and profit"
LOW_STOCK = "Low stock"
GROUPINGS = {
	"Shop and storefront": ("company", "shop", "storefront"),
	"Shop": ("company", "shop"),
	"Storefront": ("company", "storefront"),
	"Company": ("company",),
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	today = getdate()
	filters.from_date = getdate(filters.get("from_date") or today)
	filters.to_date = getdate(filters.get("to_date") or filters.from_date)
	if filters.to_date < filters.from_date:
		frappe.throw(_("The day To is before the day From."))
	companies = allowed_companies(filters.get("company"))
	if filters.get("view") == LOW_STOCK:
		return low_stock_columns(), low_stock(companies, filters)
	keys = GROUPINGS.get(filters.get("group_by") or "Shop and storefront") or GROUPINGS["Shop and storefront"]
	return sales_columns(keys), sales_and_profit(companies, filters, keys)


def allowed_companies(company=None):
	"""The companies this person may open; just `company` when one is chosen (refused if not theirs)."""
	mine = frappe.get_list("Company", pluck="name")
	if company:
		if company not in mine:
			frappe.throw(_("You may not read the sales of {0}.").format(company), frappe.PermissionError)
		return [company]
	return mine


def channel_field():
	"""The Sales Channel box on ledger lines, or None while the site's set-up has not made it."""
	from cetech_commerce_bridge.channels import tag_field

	field = tag_field()
	return field if field and frappe.get_meta("GL Entry").has_field(field) else None


def sales_and_profit(companies, filters, keys):
	if not companies:
		return []
	field = channel_field()
	storefront = f"gl.`{field}`" if field else "null"
	found = frappe.db.sql(
		f"""select gl.company, gl.cost_center as shop, {storefront} as storefront,
			sum(case when acc.root_type = 'Income' then gl.credit - gl.debit else 0 end) as sales,
			sum(case when acc.account_type = 'Cost of Goods Sold' then gl.debit - gl.credit else 0 end) as cost
		from `tabGL Entry` gl
		join `tabAccount` acc on acc.name = gl.account
		where gl.is_cancelled = 0 and gl.company in %(companies)s
			and gl.posting_date between %(from_date)s and %(to_date)s
			and (acc.root_type = 'Income' or acc.account_type = 'Cost of Goods Sold')
		group by gl.company, gl.cost_center, {storefront}""",
		{"companies": tuple(companies), "from_date": filters.from_date, "to_date": filters.to_date},
		as_dict=True,
	)
	return summed(found, keys)


def summed(found, keys):
	"""Rows added up by the chosen grouping, with gross profit and margin, largest sales first."""
	totals = {}
	for row in found:
		key = tuple(row.get(name) or None for name in keys)
		into = totals.setdefault(
			key,
			frappe._dict({name: value for name, value in zip(keys, key, strict=True)}, sales=0.0, cost=0.0),
		)
		into.sales += flt(row.sales)
		into.cost += flt(row.cost)
	rows = []
	for row in totals.values():
		row.sales = flt(row.sales, 2)
		row.cost = flt(row.cost, 2)
		row.gross_profit = flt(row.sales - row.cost, 2)
		row.margin = flt(row.gross_profit * 100 / row.sales, 1) if row.sales else None
		if row.sales or row.cost:
			rows.append(row)
	rows.sort(key=lambda row: (-row.sales, [str(row.get(name) or "") for name in keys]))
	return rows


def sales_columns(keys):
	columns = []
	if "company" in keys:
		columns.append(
			{
				"fieldname": "company",
				"label": _("Company"),
				"fieldtype": "Link",
				"options": "Company",
				"width": 180,
			}
		)
	if "shop" in keys:
		columns.append(
			{
				"fieldname": "shop",
				"label": _("Shop or business"),
				"fieldtype": "Link",
				"options": "Cost Center",
				"width": 200,
			}
		)
	if "storefront" in keys:
		columns.append(
			{"fieldname": "storefront", "label": _("Storefront"), "fieldtype": "Data", "width": 150}
		)
	return [
		*columns,
		{"fieldname": "sales", "label": _("Sales before VAT"), "fieldtype": "Currency", "width": 140},
		{"fieldname": "cost", "label": _("Cost of goods"), "fieldtype": "Currency", "width": 130},
		{"fieldname": "gross_profit", "label": _("Gross profit"), "fieldtype": "Currency", "width": 130},
		{"fieldname": "margin", "label": _("Margin %"), "fieldtype": "Percent", "width": 90},
	]


def low_stock(companies, filters):
	if not companies:
		return []
	found = frappe.db.sql(
		"""select wh.company, bin.warehouse, bin.item_code, item.item_name,
			bin.actual_qty, bin.reserved_qty, bin.projected_qty, item.stock_uom,
			reorder.warehouse_reorder_level as reorder_level
		from `tabBin` bin
		join `tabWarehouse` wh on wh.name = bin.warehouse
		join `tabItem` item on item.name = bin.item_code
		left join `tabItem Reorder` reorder
			on reorder.parent = bin.item_code and reorder.parenttype = 'Item' and reorder.warehouse = bin.warehouse
		where wh.company in %(companies)s and item.disabled = 0
			and (
				(reorder.warehouse_reorder_level > 0 and bin.projected_qty <= reorder.warehouse_reorder_level)
				or (bin.actual_qty <= 0 and exists (
					select 1 from `tabStock Ledger Entry` sle
					where sle.item_code = bin.item_code and sle.warehouse = bin.warehouse
						and sle.is_cancelled = 0 and sle.actual_qty < 0
						and sle.posting_date between %(from_date)s and %(to_date)s))
			)
		order by wh.company, bin.warehouse, bin.projected_qty, bin.item_code""",
		{"companies": tuple(companies), "from_date": filters.from_date, "to_date": filters.to_date},
		as_dict=True,
	)
	shops = item_shops({row.item_code for row in found})
	for row in found:
		row.shop = shops.get((row.item_code, row.company))
		row.short_by = flt(row.reorder_level) - flt(row.projected_qty) if flt(row.reorder_level) else None
	return found


def item_shops(codes):
	"""``{(item code, company): Selling Cost Center}`` from the Items' defaults."""
	if not codes:
		return {}
	return {
		(row.parent, row.company): row.selling_cost_center
		for row in frappe.get_all(
			"Item Default",
			filters={"parenttype": "Item", "parent": ["in", sorted(codes)]},
			fields=["parent", "company", "selling_cost_center"],
		)
		if row.selling_cost_center
	}


def low_stock_columns():
	return [
		{
			"fieldname": "company",
			"label": _("Company"),
			"fieldtype": "Link",
			"options": "Company",
			"width": 160,
		},
		{
			"fieldname": "warehouse",
			"label": _("Warehouse"),
			"fieldtype": "Link",
			"options": "Warehouse",
			"width": 150,
		},
		{
			"fieldname": "shop",
			"label": _("Shop or business"),
			"fieldtype": "Link",
			"options": "Cost Center",
			"width": 170,
		},
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 130},
		{"fieldname": "item_name", "label": _("Item name"), "fieldtype": "Data", "width": 200},
		{"fieldname": "actual_qty", "label": _("On hand"), "fieldtype": "Float", "width": 90},
		{"fieldname": "reserved_qty", "label": _("Reserved by orders"), "fieldtype": "Float", "width": 120},
		{"fieldname": "projected_qty", "label": _("Projected"), "fieldtype": "Float", "width": 90},
		{"fieldname": "reorder_level", "label": _("Reorder level"), "fieldtype": "Float", "width": 100},
		{"fieldname": "short_by", "label": _("Short by"), "fieldtype": "Float", "width": 90},
		{"fieldname": "stock_uom", "label": _("Unit"), "fieldtype": "Data", "width": 70},
	]
