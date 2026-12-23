# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The PIM's shared main picture on ERPNext Items, so that ERPNext's screens and the till show it too.

An Item holds one picture: the product's shared main one, as its public copy, whatever a single shop
chose for itself. Off until a System Manager ticks **Show the PIM's Main Picture on Items**. A picture
somebody uploaded on the Item stays; only an Item without one, or with one of this store's, or with the
link the PIM's picture was copied from, gets it. Nothing else of the Item changes.
"""

import frappe
from frappe.utils import cint

from cetech_commerce_bridge.picture_store.copies import READY, SETTINGS, current_copy, is_on

AT_ONCE = 500


def queue_items():
	"""Scheduler, daily, and after new pictures were copied."""
	if _wanted():
		frappe.enqueue(
			"cetech_commerce_bridge.picture_store.items.show_main_pictures",
			queue="long",
			job_id="bridge_main_pictures_on_items",
			deduplicate=True,
		)


def _wanted():
	return is_on() and bool(cint(frappe.db.get_single_value(SETTINGS, "show_on_items")))


def _version_pictures():
	"""``{PIM SKU: (Media Asset, its own web address)}`` where a picture shows the item's own version (PIM
	D43). Empty with a PIM that does not mark them."""
	try:
		from cetech_pim.api import first_version_pictures
	except ImportError:
		return {}
	found = first_version_pictures()
	addresses = dict(
		frappe.get_all(
			"PIM Media Asset",
			filters={"name": ["in", list(set(found.values())) or [""]]},
			fields=["name", "external_url"],
			as_list=True,
		)
	)
	return {sku: (asset, addresses.get(asset)) for sku, asset in found.items()}


def show_main_pictures(commit=True):
	"""Give each Item of an approved product its main picture. Returns how many were changed."""
	if not _wanted():
		return 0
	public = (frappe.db.get_single_value(SETTINGS, "public_address") or "").rstrip("/") + "/"
	changed = 0
	versions = _version_pictures()
	for row in frappe.db.sql(
		"""select item.name, item.image, asset.name as asset, asset.external_url, sku.name as sku
		from `tabPIM SKU` sku
		join `tabItem` item on item.name = sku.erp_item
		join `tabPIM Product Model` model on model.name = sku.product_model and model.approval_current = 1
		join `tabPIM Product Media` media on media.product_model = model.name and media.enabled = 1
			and media.media_role = 'primary_image'
		join `tabPIM Media Asset` asset on asset.name = media.media_asset and asset.enabled = 1
		where sku.enabled = 1
		order by item.name""",
		as_dict=True,
	):
		held = (row.image or "").strip()
		links = {(row.external_url or "").strip()}
		if row.sku in versions:
			row.asset, address = versions[row.sku]
			links.add((address or "").strip())
		if held and not held.startswith(public) and held not in links:
			continue
		copy = current_copy(row.asset)
		if not copy or copy.state != READY or copy.url == held:
			continue
		frappe.db.set_value("Item", row.name, "image", copy.url, update_modified=False)
		frappe.clear_document_cache("Item", row.name)
		changed += 1
		if commit and changed % AT_ONCE == 0:
			frappe.db.commit()  # nosemgrep: a background round over many Items, each standing alone
	return changed
