# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""How big and how heavy one pack is, as it leaves the shop, for the shops (PIM D40).

Staff enter the packed size and the gross weight of each way an item is sold in the PIM (PIM Offer
Logistics); a listing's prepared copy carries them. Here they are put in one pair of units, grams and
millimetres, and a store's sender puts them in the store's own. Off for a store until **Send Packed
Sizes and Weights** is ticked on its connection. A measure nobody entered, or one in a unit this list
does not know, is left out: what the store holds for it then stays.
"""

import frappe

from cetech_commerce_bridge.woocommerce.client import CONNECTION

GRAMS = {
	"gram": 1,
	"g": 1,
	"kg": 1000,
	"kilogram": 1000,
	"milligram": 0.001,
	"pound": 453.59237,
	"lb": 453.59237,
	"lbs": 453.59237,
	"ounce": 28.349523125,
	"oz": 28.349523125,
	"tonne": 1_000_000,
}
MILLIMETRES = {
	"millimeter": 1,
	"millimetre": 1,
	"mm": 1,
	"centimeter": 10,
	"centimetre": 10,
	"cm": 10,
	"meter": 1000,
	"metre": 1000,
	"m": 1000,
	"inch": 25.4,
	"in": 25.4,
	"foot": 304.8,
	"ft": 304.8,
	"yard": 914.4,
	"yd": 914.4,
}
SIZES = ("length", "width", "height")


def sends_sizes(store):
	return bool(frappe.db.get_value(CONNECTION, {"external_instance": store}, "send_package_sizes"))


def package_of(sealed):
	"""``{"weight_g", "length_mm", "width_mm", "height_mm"}`` from a listing's prepared copy: only what
	is known, so an empty dict when nobody entered anything."""
	pack = ((sealed or {}).get("logistics") or {}).get("offer") or {}
	found = {}
	if weight := in_unit(pack.get("gross_weight"), GRAMS, pack.get("weight_uom")):
		found["weight_g"] = weight
	for size in SIZES:
		if value := in_unit(pack.get(f"package_{size}"), MILLIMETRES, pack.get("dimension_uom")):
			found[f"{size}_mm"] = value
	return found


def in_unit(value, units, unit, to=None):
	"""``value`` of ``unit`` in the table's own unit, or, with ``to``, a figure in the table's own unit
	turned into that unit. None for nothing, nought, or a unit the table does not know."""
	factor = units.get(str(unit or to or "").strip().lower())
	try:
		value = float(value or 0)
	except TypeError, ValueError:
		return None
	if not factor or value <= 0:
		return None
	return round(value / factor if to else value * factor, 4)
