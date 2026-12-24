# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The four master sets HQ reads but does not own (contract 0.2, ``PUT /masters/{kind}``).

Contract 0.2 is the Delivery Engine team's file (``hq/contract/delivery-hq-v1.openapi.json`` in their
repository); CETECH-ERPNext ``docs/contracts/delivery-hq/`` points at it.

- ``origins`` and ``pickup_points``: the warehouses listed on Delivery HQ Settings, with their
  company, address, opening hours and GPS point.
- ``holidays``: the days in each listed warehouse's company Default Holiday List, from today on.
- ``products``: each thing that is bought, a piece or a pack, of an Item with an enabled, approved PIM
  listing, under the code the shops sell it by. A box of 100 so has a weight and a class of its own.
  With what its sealed copy says about the pack (PIM D40): packed weight and size, the family's
  logistics profile as its delivery class (``collection_only`` for a pack marked Pickup Only), and the
  battery, flammable and fragile flags. A flag nobody ticked is left out and never said to be "no". Where it leaves from (``origin_id``)
  is the Item's default warehouse for a company, when that warehouse is listed on Delivery HQ
  Settings. A fact nobody entered is left out, never sent as nought.

Every builder only reads. None of them writes, sends or logs a value.
"""

from datetime import UTC, datetime

import frappe
from cetech_pim.api import latest_snapshot
from frappe.utils import cint, flt, getdate, nowdate

from cetech_commerce_bridge.delivery_hq import ORIGIN_ROW, SETTINGS
from cetech_commerce_bridge.package_sizes import package_of

KINDS = ("origins", "pickup_points", "holidays", "products")
PRODUCT_PAGE = 500
LISTING = "PIM Listing"
# The family's logistics profile in the PIM, as HQ's delivery class (a code HQ's rule set prices).
DELIVERY_CLASSES = {
	"Motorbike Parcel": "motorbike_parcel",
	"Car": "car",
	"Bulky Truck Load": "bulky_truck_load",
}
# The pack's Fulfilment Class in the PIM for goods that no rider brings.
PICKUP_ONLY = "Pickup Only"
COLLECTION_ONLY = "collection_only"
# The PIM's handling flags in the sealed copy, as HQ's flags.
FLAGS = (("contains_battery", "battery"), ("flammable", "flammable"), ("fragile", "fragile"))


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
		"generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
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
	origins = {row.warehouse for row in _rows()}
	items = []
	told = set()
	start = 0
	while True:
		page = frappe.get_all(
			LISTING,
			filters={"enabled": 1, "approval_current": 1, "item_code": ["is", "set"]},
			fields=["name", "item_code"],
			order_by="item_code asc, modified desc",
			start=start,
			page_length=PRODUCT_PAGE,
		)
		for listing in page:
			sealed = _sealed(listing.name)
			code = _sold_as(sealed) or listing.item_code
			if code in told:
				continue
			told.add(code)
			items.append(product_facts(listing.item_code, sealed, origins, code))
			if limit and len(items) >= limit:
				return items
		if len(page) < PRODUCT_PAGE:
			return items
		start += PRODUCT_PAGE


def _sold_as(sealed):
	"""The code the shops sell this piece or pack by, the same as on a Medusa variant."""
	identity = (sealed or {}).get("identity") or {}
	return identity.get("store_sku") or identity.get("sku_code")


def product_facts(item_code, sealed, origins=(), code=None):
	"""One product's facts in the contract's ``ProductFacts`` shape: only what is known."""
	facts = {"product_code": code or item_code}
	pack = package_of(sealed)
	if pack.get("weight_g"):
		facts["packed_weight_kg"] = round(pack["weight_g"] / 1000, 3)
	for size in ("length", "width", "height"):
		if pack.get(f"{size}_mm"):
			facts[f"packed_{size}_cm"] = round(pack[f"{size}_mm"] / 10, 2)
	logistics = (sealed or {}).get("logistics") or {}
	handling = logistics.get("handling") or {}
	if (logistics.get("offer") or {}).get("fulfillment_class") == PICKUP_ONLY:
		facts["delivery_class"] = COLLECTION_ONLY
	elif delivery_class := DELIVERY_CLASSES.get(handling.get("logistics_profile") or ""):
		facts["delivery_class"] = delivery_class
	flags = [flag for field, flag in FLAGS if handling.get(field)]
	if flags:
		facts["flags"] = flags
	if origin := _origin_of(item_code, origins):
		facts["origin_id"] = origin
	return facts


def _sealed(listing):
	snapshot = latest_snapshot(listing)
	return frappe.parse_json(snapshot.canonical_payload) if snapshot else {}


def _origin_of(item_code, origins):
	if not origins:
		return None
	for warehouse in frappe.get_all(
		"Item Default",
		filters={"parent": item_code, "parenttype": "Item", "default_warehouse": ["is", "set"]},
		pluck="default_warehouse",
		order_by="idx asc",
	):
		if warehouse in origins:
			return warehouse
	return None


def _country_code(country):
	if not country:
		return None
	code = frappe.db.get_value("Country", country, "code")
	return code.upper() if code else None
