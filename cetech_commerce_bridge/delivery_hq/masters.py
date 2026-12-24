# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The four master sets HQ reads but does not own (contract 0.1, ``PUT /masters/{kind}``).

- ``origins`` and ``pickup_points``: the warehouses listed on Delivery HQ Settings, with their
  company, address, opening hours and GPS point.
- ``holidays``: the days in each listed warehouse's company Default Holiday List, from today on.
- ``products``: each enabled stock Item's code and weight in kilograms. Packed size, delivery class
  and handling flags come from the PIM in a later part, through ``cetech_pim.api``.

Every builder only reads. None of them writes, sends or logs a value.
"""

from decimal import ROUND_HALF_UP, Decimal

import frappe
from frappe.utils import cint, flt, getdate, now_datetime, nowdate

from cetech_commerce_bridge.delivery_hq import ORIGIN_ROW, SETTINGS

KINDS = ("origins", "pickup_points", "holidays", "products")
# Kilograms in one of each weight unit ERPNext ships with (its UOM list), matched without case.
KILOGRAMS_PER_UNIT = {
	"kg": Decimal("1"),
	"kilogram": Decimal("1"),
	"gram": Decimal("0.001"),
	"g": Decimal("0.001"),
	"gm": Decimal("0.001"),
	"tonne": Decimal("1000"),
	"ton": Decimal("1000"),
	"pound": Decimal("0.45359237"),
	"lb": Decimal("0.45359237"),
	"ounce": Decimal("0.028349523125"),
	"oz": Decimal("0.028349523125"),
}
PRODUCT_PAGE = 500


def weight_in_kg(weight, unit):
	"""``weight`` in ``unit`` as kilograms with 3 decimals, or None when either is unknown."""
	if not weight or flt(weight) <= 0 or not unit:
		return None
	factor = KILOGRAMS_PER_UNIT.get(str(unit).strip().lower())
	if factor is None:
		return None
	kilograms = Decimal(str(weight)) * factor
	return float(kilograms.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def build(kind, limit=None):
	"""The set for ``kind``, in the contract's ``MasterSet`` shape; ``limit`` cuts products only."""
	if kind not in KINDS:
		frappe.throw(frappe._("Unknown kind of master data: {0}").format(kind))
	items = {
		"origins": lambda: _origins(pickup_only=False),
		"pickup_points": lambda: _origins(pickup_only=True),
		"holidays": _holidays,
		"products": lambda: _products(limit),
	}[kind]()
	return {
		"source": "erpnext",
		"generated_at": now_datetime().strftime("%Y-%m-%dT%H:%M:%S"),
		"items": items,
	}


def _rows():
	return frappe.get_all(
		ORIGIN_ROW,
		filters={"parent": SETTINGS, "parenttype": SETTINGS},
		fields=["warehouse", "is_pickup_point", "opening_hours", "latitude", "longitude"],
		order_by="idx asc",
	)


def _origins(pickup_only):
	items = []
	for row in _rows():
		if pickup_only and not cint(row.is_pickup_point):
			continue
		warehouse = frappe.db.get_value(
			"Warehouse",
			row.warehouse,
			["name", "warehouse_name", "company", "disabled", "city", "state"],
			as_dict=True,
		)
		if not warehouse:
			continue
		company = (
			frappe.db.get_value(
				"Company", warehouse.company, ["country", "default_holiday_list"], as_dict=True
			)
			or frappe._dict()
		)
		item = {
			"id": warehouse.name,
			"name": warehouse.warehouse_name or warehouse.name,
			"company": warehouse.company,
			"country": _country_code(company.country),
			"region": warehouse.state or None,
			"town": warehouse.city or None,
			"is_pickup_point": bool(cint(row.is_pickup_point)),
			"disabled": bool(cint(warehouse.disabled)),
		}
		if row.opening_hours:
			item["opening_hours"] = row.opening_hours
		if company.default_holiday_list:
			item["holiday_list"] = company.default_holiday_list
		if row.latitude or row.longitude:
			item["latitude"] = flt(row.latitude)
			item["longitude"] = flt(row.longitude)
		items.append(item)
	return items


def _holidays():
	lists = set()
	for row in _rows():
		company = frappe.db.get_value("Warehouse", row.warehouse, "company")
		holiday_list = company and frappe.db.get_value("Company", company, "default_holiday_list")
		if holiday_list:
			lists.add(holiday_list)
	items = []
	today = getdate(nowdate())
	for holiday_list in sorted(lists):
		for day in frappe.get_all(
			"Holiday",
			filters={"parent": holiday_list, "parenttype": "Holiday List", "holiday_date": [">=", today]},
			fields=["holiday_date", "description"],
			order_by="holiday_date asc",
		):
			items.append(
				{
					"holiday_list": holiday_list,
					"date": str(day.holiday_date),
					"description": frappe.utils.strip_html(day.description or "") or None,
				}
			)
	return items


def _products(limit=None):
	items = []
	start = 0
	while True:
		page = frappe.get_all(
			"Item",
			filters={"disabled": 0, "is_stock_item": 1, "has_variants": 0},
			fields=["name", "weight_per_unit", "weight_uom"],
			order_by="name asc",
			start=start,
			page_length=PRODUCT_PAGE,
		)
		for item in page:
			facts = {"product_code": item.name}
			kilograms = weight_in_kg(item.weight_per_unit, item.weight_uom)
			if kilograms is not None:
				facts["packed_weight_kg"] = kilograms
			items.append(facts)
			if limit and len(items) >= limit:
				return items
		if len(page) < PRODUCT_PAGE:
			return items
		start += PRODUCT_PAGE


def _country_code(country):
	if not country:
		return None
	code = frappe.db.get_value("Country", country, "code")
	return code.upper() if code else None
