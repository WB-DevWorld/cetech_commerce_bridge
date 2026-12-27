# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A stop in the PIM reaches a Medusa shop at once, not with the round of every hour.

``medusa/products.py`` holds the rule: what the PIM keeps back is taken out of the shop's sales
channels, and goes back in when the PIM allows it again. Here only the moment is new. When a product
is saved with another answer to "where may it be sold", that product alone is worked out as soon as
the save is done, for each Medusa shop that has Send Products to This Store ticked.

A stop is put on the send list from what the shop was sent last, without reading the shop: a shop that
does not answer at that moment, a missing price list or an approval that is out of date holds nothing up.
"""

import frappe
from cetech_pim.api import sale_bar
from frappe.utils import cint

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.medusa import products
from cetech_commerce_bridge.store_kinds import MEDUSA, stores

# The fields of a PIM Product Model that say where it may be sold (its D33 and D64).
SOLD_FIELDS = ("not_sold_online", "lifecycle_status", "owning_business")


def on_product_saved(doc, method=None):
	"""PIM Product Model ``on_update``: follow a stop, or its end, at once. Never stops the saving."""
	try:
		if not sold_elsewhere_now(doc):
			return
		for store in stores({"send_products": 1}, kind=MEDUSA):
			frappe.enqueue(
				"cetech_commerce_bridge.medusa.stops.follow",
				queue="short",
				enqueue_after_commit=True,
				store=store,
				product=doc.name,
			)
	except Exception:
		# The round of every hour finds it anyway.
		pass


def sold_elsewhere_now(doc):
	"""True when this save changed something that says where the product may be sold."""
	before = doc.get_doc_before_save()
	if not before:
		return False
	if any((doc.get(field) or 0) != (before.get(field) or 0) for field in SOLD_FIELDS):
		return True
	return _kept_off(doc) != _kept_off(before)


def _kept_off(doc):
	return sorted(row.sales_surface or "" for row in doc.get("not_sold_on") or [])


def follow(store, product, commit=True):
	"""Put this product's stop on the send list, or work it out afresh when nothing has to stop. Many
	products are stopped at once, and their jobs run side by side."""
	return round_notes.afresh_after_a_clash(_follow, store, product, commit=commit)


def _follow(store, product, commit):
	if not cint(frappe.db.get_value(products.CONNECTION, store, "send_products")):
		return 0
	gates = products.channel_gates(store)
	code = frappe.db.get_value(products.MODEL, product, "product_model_code")
	stopped = {code} if stopped_at(store, product, gates) else set()
	taken = products._stop_without_working_out(store, set(), stopped, gates, product)
	if commit:
		frappe.db.commit()
	if not taken:
		products.queue_products(store, product=product, commit=commit)
	return taken


def stopped_at(store, product, gates=None):
	"""True when the PIM keeps the product out of every sales channel of this shop, as
	``products.queue_products`` decides it."""
	if gates is None:
		gates = products.channel_gates(store)
	surfaces = frappe.get_all(
		products.SURFACE_ROW,
		filters={"parent": store, "parenttype": products.CONNECTION},
		pluck="sales_surface",
	)
	lines = []
	for listing in frappe.get_all(
		products.LISTING,
		filters={"product_model": product, "enabled": 1, "sales_surface": ("in", surfaces or [""])},
		fields=["sales_surface", "item_code"],
	):
		owner = products.item_owner(listing.item_code)
		bar = sale_bar(product, listing.sales_surface, owners=(owner,) if owner else ())
		lines.append(frappe._dict(place=frappe._dict(surface=listing.sales_surface), barred=bool(bar)))
	if not lines or not any(line.barred for line in lines):
		return False
	if all(line.barred for line in lines):
		return True
	return not products.is_on(store) and products._where_let_in(lines, gates)[1]
