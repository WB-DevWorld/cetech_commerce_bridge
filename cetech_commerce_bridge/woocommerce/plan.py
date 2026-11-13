# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Load approved snapshots and local mappings, then build a WooCommerce plan.

The plan returned here is computed. It is not stored by this module, and it
is not a remote publication. A separate plan snapshot can seal one capture.
"""

import frappe
from cetech_pim.publication import CONTRACT_VERSION
from cetech_pim.publication.access import snapshot_metadata_readable, snapshot_permission_row
from cetech_pim.publication.snapshots import snapshot_is_current
from cetech_pim.publication.sync_log import append_sync_log
from frappe import _

from cetech_commerce_bridge.woocommerce import CAPTURE_CONTRACT
from cetech_commerce_bridge.woocommerce.transform import WooCommerceAdapter

CREATE_ROLES = frozenset({"PIM Manager", "System Manager"})


def preflight_woocommerce_plan(profile_name):
	"""Return the deterministic plan. This writes nothing."""
	return WooCommerceAdapter().to_provider_plan(_spec(profile_name))


def prepare_woocommerce_plan(profile_name):
	"""Build the plan and record a local ledger row."""
	_require_manager()
	plan = preflight_woocommerce_plan(profile_name)
	profile = frappe.get_doc("PIM WooCommerce Publication Profile", profile_name)
	event = "Provider Plan Prepared" if plan["transformable"] else "Provider Plan Blocked"
	status = "Prepared" if plan["transformable"] else "Failed"
	append_sync_log(
		event_type=event,
		status=status,
		external_instance=profile.external_instance,
		sales_surface=profile.sales_surface,
		listing=_first_listing(profile),
		payload_hash=plan["provider_document_hash"],
		retryable=0 if plan["transformable"] else 1,
		error_code=None if plan["transformable"] else "provider_plan_blocked",
		error_message=None if plan["transformable"] else _blocked_message(plan),
	)
	return plan


def collect_woocommerce_specification(profile_name):
	"""Read the profile and its material dependencies once.

	The returned spec is the existing transformer input. The manifest is the
	allowlisted record of that same read. Callers must not read either side
	again from a different query.
	"""
	require_profile_read(profile_name)
	profile = frappe.get_doc("PIM WooCommerce Publication Profile", profile_name)
	spec_snapshots = []
	manifest_snapshots = []
	for row in sorted(profile.participating_listings or [], key=lambda item: item.listing or ""):
		if not row.listing:
			continue
		latest = _authorized_latest_snapshot(row.listing)
		current = bool(latest and snapshot_is_current(latest))
		payload = None
		if latest and latest.canonical_payload:
			payload = frappe.parse_json(latest.canonical_payload)
		spec_snapshots.append(
			{
				"name": latest.name if latest else None,
				"snapshot_key": latest.snapshot_key if latest else None,
				"payload_hash": latest.payload_hash if latest else None,
				"current": current,
				"payload": payload,
			}
		)
		manifest_snapshots.append(
			{
				"listing": row.listing,
				"name": latest.name if latest else None,
				"snapshot_key": latest.snapshot_key if latest else None,
				"contract_version": latest.contract_version if latest else None,
				"payload_hash": latest.payload_hash if latest else None,
				"product_approved_revision": int(latest.product_approved_revision or 0) if latest else None,
				"listing_approved_revision": int(latest.listing_approved_revision or 0) if latest else None,
				"eligible": current,
			}
		)
	family_code = None
	for row in spec_snapshots:
		family_code = ((row.get("payload") or {}).get("product") or {}).get("family_code")
		if family_code:
			break
	dimensions, family = _family_dimensions(family_code)
	mapping_rows, mapping_spec = _mapping_bundle(profile, spec_snapshots)
	return {
		"profile": profile,
		"spec": {
			"adapter_contract": WooCommerceAdapter.adapter_contract,
			"topology": profile.topology,
			"profile": profile.name,
			"variant_dimensions": dimensions,
			"mappings": mapping_spec,
			"snapshots": spec_snapshots,
		},
		"manifest": {
			"capture_contract": CAPTURE_CONTRACT,
			"adapter_contract": WooCommerceAdapter.adapter_contract,
			"publication_contract": CONTRACT_VERSION,
			"profile": {
				"name": profile.name,
				"product_model": profile.product_model,
				"locale": profile.locale,
				"topology": profile.topology,
				"external_instance": profile.external_instance,
				"sales_surface": profile.sales_surface,
				"participating_listings": sorted(
					row.listing for row in profile.participating_listings or [] if row.listing
				),
			},
			"snapshots": manifest_snapshots,
			"family": family,
			"mappings": mapping_rows,
			"target": _target_manifest(profile),
		},
	}


def _spec(profile_name):
	return collect_woocommerce_specification(profile_name)["spec"]


def _family_dimensions(family_code):
	if not family_code or not frappe.db.exists("PIM Product Family", family_code):
		return [], {
			"family_code": family_code,
			"present": False,
			"enabled": None,
			"variant_dimensions": [],
		}
	family = frappe.get_doc("PIM Product Family", family_code)
	spec_rows = []
	manifest_rows = []
	for row in family.family_attributes or []:
		if not int(row.variant_dimension or 0) or not row.attribute:
			continue
		meta = frappe.db.get_value(
			"PIM Attribute",
			row.attribute,
			["attribute_name", "data_type", "enabled"],
			as_dict=True,
		)
		attribute_name = (meta.attribute_name if meta else None) or row.attribute
		spec_rows.append({"attribute_code": row.attribute, "attribute_name": attribute_name})
		manifest_rows.append(
			{
				"attribute_code": row.attribute,
				"attribute_name": attribute_name,
				"data_type": meta.data_type if meta else None,
				"enabled": int(meta.enabled) if meta else None,
				"present": bool(meta),
			}
		)
	spec_rows.sort(key=lambda item: item["attribute_code"])
	manifest_rows.sort(key=lambda item: item["attribute_code"])
	return spec_rows, {
		"family_code": family.family_code,
		"present": True,
		"enabled": int(family.enabled or 0),
		"variant_dimensions": manifest_rows,
	}


def _mapping_bundle(profile, snapshots):
	instance = profile.external_instance
	locale = profile.locale
	selections = []
	categories = {}
	media = {}
	listings = {}
	products = {}

	def project(selection):
		if selection.get("external_id"):
			return {"external_id": selection["external_id"]}
		return {}

	for row in snapshots:
		payload = row.get("payload") or {}
		for code in _category_codes(payload):
			if code in categories:
				continue
			selection = _category_selection(instance, code, locale)
			categories[code] = project(selection)
			selections.append(selection)
		for asset_code in _asset_codes(payload):
			if asset_code in media:
				continue
			selection = _selection(
				"media", instance, "PIM Media Asset", asset_code, "media", locale, asset_code
			)
			media[asset_code] = project(selection)
			selections.append(selection)
		listing = (payload.get("listing") or {}).get("listing")
		if listing and listing not in listings:
			entity = "variation" if profile.topology == "Variable" else "product"
			selection = _selection("listing", instance, "PIM Listing", listing, entity, locale, listing)
			listings[listing] = project(selection)
			selections.append(selection)
		product_code = (payload.get("product") or {}).get("product_model_code")
		if product_code and product_code not in products:
			selection = _selection(
				"product",
				instance,
				"PIM Product Model",
				profile.product_model,
				"product",
				locale,
				product_code,
			)
			products[product_code] = project(selection)
			selections.append(selection)
	selections.sort(key=lambda item: (item["purpose"], item["source_code"], item["external_entity_type"]))
	return selections, {"categories": categories, "media": media, "listings": listings, "products": products}


def require_profile_read(profile_name):
	"""Refuse collection until native profile read, including linked-field permissions, allows it."""
	if frappe.session.user == "Administrator":
		return
	if frappe.permissions.has_permission(
		"PIM WooCommerce Publication Profile",
		"read",
		doc=profile_name,
		print_logs=False,
	):
		return
	frappe.throw(
		_("Your login may not open this WooCommerce profile. Ask a PIM Manager if it should."),
		frappe.PermissionError,
	)


def _authorized_latest_snapshot(listing):
	"""Select the latest snapshot and authorize that same document before reading its payload."""
	row = snapshot_permission_row({"listing": listing}, order_by="generated_on desc, name desc")
	if not row:
		return None
	if not snapshot_metadata_readable(row):
		frappe.throw(
			_(
				"Your login may not open one of the prepared listings this plan is made from. Ask a PIM Manager if it should."
			),
			frappe.PermissionError,
		)
	return frappe.get_doc("PIM Publication Snapshot", row.name)


def _target_manifest(profile):
	instance = frappe.get_doc("PIM External Instance", profile.external_instance)
	surface = frappe.get_doc("PIM Sales Surface", profile.sales_surface)
	system = frappe.get_doc("PIM External System", instance.external_system)
	audiences = sorted(row.audience for row in surface.allowed_audiences or [] if row.audience)
	return {
		"system": {
			"name": system.name,
			"system_code": system.system_code,
			"system_kind": system.system_kind,
			"enabled": int(system.enabled or 0),
		},
		"instance": {
			"name": instance.name,
			"instance_code": instance.instance_code,
			"external_system": instance.external_system,
			"environment": instance.environment,
			"base_url": instance.base_url or "",
			"outbound_mode": instance.outbound_mode,
			"enabled": int(instance.enabled or 0),
		},
		"surface": {
			"name": surface.name,
			"surface_code": surface.surface_code,
			"external_instance": surface.external_instance,
			"surface_kind": surface.surface_kind,
			"enabled": int(surface.enabled or 0),
			"transactional": int(surface.transactional or 0),
			"requires_erp_uom_mapping": int(surface.requires_erp_uom_mapping or 0),
			"audiences": audiences,
		},
	}


def _category_codes(payload):
	taxonomy = payload.get("taxonomy") or {}
	codes = [node.get("category_code") for node in taxonomy.get("primary_category_path") or []]
	codes.extend(node.get("category_code") for node in taxonomy.get("additional_categories") or [])
	return [code for code in codes if code]


def _asset_codes(payload):
	return [row.get("asset_code") for row in payload.get("media") or [] if row.get("asset_code")]


def _category_selection(instance, category_code, locale):
	name = frappe.db.get_value("PIM Category", {"category_code": category_code}, "name")
	if not name:
		return _absent("category", instance, "PIM Category", None, "category", locale, category_code)
	return _selection("category", instance, "PIM Category", name, "category", locale, category_code)


def _selection(purpose, instance, doctype, internal_name, entity_type, locale, source_code):
	"""Prefer the listing locale, then a locale-blank mapping on the same instance."""
	for candidate, kind in ((locale, "locale"), (None, "fallback")):
		found = frappe.db.get_value(
			"PIM External Entity Mapping",
			{
				"external_instance": instance,
				"internal_doctype": doctype,
				"internal_name": internal_name,
				"external_entity_type": entity_type,
				"locale": candidate,
			},
			["name", "external_id", "locale"],
			as_dict=True,
		)
		if found and found.external_id:
			return {
				"purpose": purpose,
				"source_code": source_code,
				"mapping_name": found.name,
				"external_instance": instance,
				"internal_doctype": doctype,
				"internal_name": internal_name,
				"external_entity_type": entity_type,
				"external_id": found.external_id,
				"requested_locale": locale,
				"selected_locale": found.locale,
				"selection": kind,
			}
	return _absent(purpose, instance, doctype, internal_name, entity_type, locale, source_code)


def _absent(purpose, instance, doctype, internal_name, entity_type, locale, source_code):
	return {
		"purpose": purpose,
		"source_code": source_code,
		"mapping_name": None,
		"external_instance": instance,
		"internal_doctype": doctype,
		"internal_name": internal_name,
		"external_entity_type": entity_type,
		"external_id": None,
		"requested_locale": locale,
		"selected_locale": None,
		"selection": "absent",
	}


def _first_listing(profile):
	rows = [row.listing for row in profile.participating_listings or [] if row.listing]
	return sorted(rows)[0] if rows else None


def _blocked_message(plan):
	messages = [row.get("message") for row in plan.get("blocking_dependencies") or [] if row.get("message")]
	return " ".join(messages) or "A store plan cannot be made from this profile as it stands."


def _require_manager():
	if frappe.session.user == "Administrator":
		return
	if CREATE_ROLES.intersection(frappe.get_roles()):
		return
	frappe.throw(_("Only a PIM Manager can prepare a WooCommerce plan."), frappe.PermissionError)
