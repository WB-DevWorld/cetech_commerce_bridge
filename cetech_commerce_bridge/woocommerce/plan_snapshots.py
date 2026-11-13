# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Seal a WooCommerce provider plan for review and report whether it is current.

A capture is not approval, publication, or permission to send. Currentness
only reads. It does not insert a capture, a sync log, or a catalogue update.
"""

from urllib.parse import urlsplit

import frappe
from cetech_pim.publication.access import snapshot_metadata_readable, snapshot_permission_row
from cetech_pim.publication.canonical import canonical_json, payload_hash
from cetech_pim.publication.contract import assert_no_secrets
from frappe import _
from frappe.utils import now

from cetech_commerce_bridge.woocommerce import CAPTURE_CONTRACT
from cetech_commerce_bridge.woocommerce.plan import (
	collect_woocommerce_specification,
	require_profile_read,
)
from cetech_commerce_bridge.woocommerce.transform import WooCommerceAdapter

CREATE_ROLES = frozenset({"PIM Manager", "System Manager"})
CAPTURE_STATUS = "Captured for review"
DOCTYPE = "PIM WooCommerce Plan Snapshot"


@frappe.whitelist()
def capture_woocommerce_plan(profile_name):
	"""Create or reuse the sealed capture for this profile's current inputs."""
	_require_preparer()
	require_profile_read(profile_name)
	preview = build_capture_values(profile_name)
	existing = _existing(preview["capture_key"])
	if existing:
		return existing.name
	doc = frappe.get_doc({"doctype": DOCTYPE, "woocommerce_profile": profile_name})
	try:
		doc.insert()
	except Exception as exc:
		if not _is_duplicate(exc):
			raise
		existing = _existing(doc.capture_key or preview["capture_key"])
		if existing:
			return existing.name
		raise
	return doc.name


@frappe.whitelist()
def evaluate_woocommerce_plan_currentness(capture_name):
	"""Return current or not-current with reason codes. This writes nothing."""
	if not frappe.db.exists(DOCTYPE, capture_name):
		return {"current": False, "reasons": ["missing_capture"]}
	user = frappe.session.user
	if user != "Administrator" and not frappe.has_permission(DOCTYPE, "read", user=user):
		frappe.throw(
			_("Your login may not open this WooCommerce plan capture. Ask a PIM Manager if it should."),
			frappe.PermissionError,
		)
	block = _source_block(user, _source_names_for_parent(capture_name))
	if block:
		return {"current": False, "reasons": [block]}
	if not frappe.has_permission(DOCTYPE, "read", doc=capture_name):
		frappe.throw(
			_("Your login may not open this WooCommerce plan capture. Ask a PIM Manager if it should."),
			frappe.PermissionError,
		)
	doc = frappe.get_doc(DOCTYPE, capture_name)
	try:
		collected = collect_woocommerce_specification(doc.woocommerce_profile)
		plan = WooCommerceAdapter().to_provider_plan(collected["spec"])
	except frappe.DoesNotExistError:
		return {"current": False, "reasons": ["dependency_missing"]}
	except frappe.PermissionError:
		return {"current": False, "reasons": ["source_unreadable"]}
	manifest = _with_plan(collected["manifest"], plan)
	if _unsafe_target_url((manifest.get("target") or {}).get("instance", {}).get("base_url")):
		return {"current": False, "reasons": ["secret_rejected"]}
	stored = frappe.parse_json(doc.material_manifest) if doc.material_manifest else {}
	reasons = _reasons(stored, manifest, doc, plan)
	return {"current": not reasons, "reasons": reasons}


def seal_plan_snapshot(doc):
	"""Overwrite client-supplied fields from one fresh collection of the profile."""
	if not doc.is_new():
		frappe.throw(_("A WooCommerce plan capture cannot be changed."), frappe.ValidationError)
	if not doc.woocommerce_profile:
		frappe.throw(_("WooCommerce profile is required."), frappe.ValidationError)
	values = build_capture_values(doc.woocommerce_profile)
	for field, value in values.items():
		doc.set(field, value)


def build_capture_values(profile_name):
	"""Collect twice and refuse a capture when the two reads disagree."""
	first = collect_woocommerce_specification(profile_name)
	second = collect_woocommerce_specification(profile_name)
	plan = WooCommerceAdapter().to_provider_plan(first["spec"])
	again = WooCommerceAdapter().to_provider_plan(second["spec"])
	if canonical_json(first["manifest"]) != canonical_json(second["manifest"]) or (
		plan["provider_document_hash"] != again["provider_document_hash"]
	):
		frappe.throw(
			_("WooCommerce inputs changed during capture. No capture was saved."),
			frappe.ValidationError,
		)
	_reject_secret_target(first["manifest"])
	if _absolute_dependency_reasons(first["manifest"]):
		frappe.throw(
			" ".join(
				[
					_("This WooCommerce plan depends on a disabled or missing input and was not captured."),
					*_dependency_words(first["manifest"]),
				]
			),
			frappe.ValidationError,
		)
	if not plan["transformable"]:
		reasons = [
			row.get("message") for row in plan.get("blocking_dependencies") or [] if row.get("message")
		]
		frappe.throw(
			" ".join([_("This WooCommerce profile cannot be captured for review."), *reasons]),
			frappe.ValidationError,
		)
	_assert_snapshot_reads(first["manifest"])
	manifest = _with_plan(first["manifest"], plan)
	assert_no_secrets(manifest)
	material_hash = payload_hash(manifest)
	provider_hash = plan["provider_document_hash"]
	profile = manifest["profile"]
	return {
		"woocommerce_profile": profile_name,
		"product_model": profile.get("product_model"),
		"locale": profile.get("locale"),
		"topology": profile.get("topology"),
		"external_instance": profile.get("external_instance"),
		"sales_surface": profile.get("sales_surface"),
		"capture_status": CAPTURE_STATUS,
		"capture_contract": CAPTURE_CONTRACT,
		"adapter_contract": manifest.get("adapter_contract"),
		"publication_contract": manifest.get("publication_contract"),
		"provider_document_hash": provider_hash,
		"material_input_hash": material_hash,
		"capture_key": payload_hash(
			{
				"capture_contract": CAPTURE_CONTRACT,
				"profile": profile_name,
				"material_input_hash": material_hash,
				"provider_document_hash": provider_hash,
			}
		),
		"provider_plan": canonical_json(plan),
		"material_manifest": canonical_json(manifest),
		"source_snapshots": _source_rows(manifest),
		"captured_by": frappe.session.user,
		"captured_on": now(),
	}


def has_permission(doc, ptype="read", user=None, debug=False):
	"""Readers need the linked profile. Nobody can write or delete through the app.

	A controller can only refuse access. Returning true leaves the native role
	permission in place. Profile and source-snapshot user permissions both
	limit the capture, including when the native link check does not apply them.
	"""
	if ptype in {"write", "delete", "submit", "cancel", "amend"}:
		return False
	if ptype == "create" or not doc:
		return True
	user = user or frappe.session.user
	if isinstance(doc, str):
		names = _source_names_for_parent(doc)
		profile = frappe.db.get_value(DOCTYPE, doc, "woocommerce_profile")
	else:
		names = _source_names(doc)
		profile = doc.get("woocommerce_profile")
	if _source_block(user, names):
		return False
	if not profile:
		return False
	restricted = _restricted_documents(user, "PIM WooCommerce Publication Profile")
	if restricted is not None and profile not in restricted:
		return False
	return bool(frappe.has_permission("PIM WooCommerce Publication Profile", "read", doc=profile, user=user))


def get_permission_query_conditions(user):
	"""Hide captures the user cannot read through the profile and every source snapshot."""
	user = user or frappe.session.user
	if user == "Administrator":
		return ""
	if not frappe.has_permission("PIM Publication Snapshot", "read", user=user):
		return "1=0"
	profile_clause = _native_profile_clause(user)
	if profile_clause == "1=0":
		return "1=0"
	clauses = [_source_exists_clause()]
	if profile_clause:
		clauses.append(profile_clause)
	sources = _native_snapshot_clause(user)
	if sources:
		clauses.append(sources)
	return " and ".join(clauses)


def _native_profile_clause(user):
	"""Require the linked profile to satisfy native profile permissions."""
	if not frappe.has_permission("PIM WooCommerce Publication Profile", "read", user=user):
		return "1=0"
	from frappe.model.db_query import DatabaseQuery

	try:
		condition = DatabaseQuery("PIM WooCommerce Publication Profile", user=user).build_match_conditions()
	except frappe.PermissionError:
		return "1=0"
	if not condition:
		return ""
	return (
		f"`tab{DOCTYPE}`.`woocommerce_profile` in ("
		"select `name` from `tabPIM WooCommerce Publication Profile` where "
		f"{condition})"
	)


def _source_exists_clause():
	return (
		"exists (select 1 from `tabPIM WooCommerce Plan Snapshot Source` source_row "
		f"where source_row.parent = `tab{DOCTYPE}`.name "
		"and ifnull(source_row.publication_snapshot, '') != '')"
	)


def _restricted_documents(user, doctype):
	"""Document names this user is limited to, or none when no user permission exists."""
	if not user or user == "Administrator":
		return None
	from frappe.core.doctype.user_permission.user_permission import get_user_permissions

	allowed = (get_user_permissions(user) or {}).get(doctype) or []
	names = []
	for row in allowed:
		name = row.get("doc") if isinstance(row, dict) else None
		if name:
			names.append(name)
	if not names:
		return None
	return set(names)


def _with_plan(manifest, plan):
	sealed = dict(manifest)
	sealed["final_plan"] = plan
	sealed["provider_document_hash"] = plan["provider_document_hash"]
	return sealed


def _native_snapshot_clause(user):
	"""Require every stored source to satisfy native snapshot permissions."""
	from frappe.model.db_query import DatabaseQuery

	condition = DatabaseQuery("PIM Publication Snapshot", user=user).build_match_conditions()
	if not condition:
		return ""
	return (
		"not exists (select 1 from `tabPIM WooCommerce Plan Snapshot Source` source_row "
		f"where source_row.parent = `tab{DOCTYPE}`.name "
		"and ifnull(source_row.publication_snapshot, '') != '' "
		f"and source_row.publication_snapshot not in (select `name` from `tabPIM Publication Snapshot` "
		f"where {condition}))"
	)


def _source_block(user, names):
	"""Return a safe reason when source identities are missing or unreadable."""
	if not names or any(not name for name in names):
		return "source_unreadable"
	if user != "Administrator" and not frappe.has_permission("PIM Publication Snapshot", "read", user=user):
		return "source_unreadable"
	for name in names:
		row = snapshot_permission_row(name)
		if not row:
			return "dependency_missing"
		if not snapshot_metadata_readable(row, user=user):
			return "source_unreadable"
	return None


def _source_names(doc):
	rows = doc.get("source_snapshots") or []
	names = []
	for row in rows:
		name = row.get("publication_snapshot") if hasattr(row, "get") else None
		if name:
			names.append(name)
	if names:
		return names
	if doc.get("name") and not doc.get("__islocal"):
		return _source_names_for_parent(doc.name)
	return []


def _source_names_for_parent(name):
	if not name:
		return []
	return frappe.db.get_all(
		"PIM WooCommerce Plan Snapshot Source",
		filters={"parent": name, "parenttype": DOCTYPE},
		pluck="publication_snapshot",
		order_by="idx asc",
	)


def _source_rows(manifest):
	rows = []
	for row in manifest.get("snapshots") or []:
		name = row.get("name")
		if not name:
			frappe.throw(
				_("A source publication snapshot is missing and was not captured."),
				frappe.ValidationError,
			)
		rows.append({"publication_snapshot": name, "listing": row.get("listing")})
	if not rows:
		frappe.throw(
			_("A source publication snapshot is missing and was not captured."),
			frappe.ValidationError,
		)
	return rows


def _absolute_dependency_reasons(manifest):
	"""Reasons that make the current inputs invalid even when the hashes still match."""
	reasons = []
	family = manifest.get("family") or {}
	if not family.get("present"):
		reasons.append("family_missing")
	elif not int(family.get("enabled") or 0):
		reasons.append("family_disabled")
	for row in family.get("variant_dimensions") or []:
		if not row.get("present") or row.get("enabled") is None:
			reasons.append("dependency_missing")
		elif not int(row.get("enabled") or 0):
			reasons.append("attribute_disabled")
	target = manifest.get("target") or {}
	for section in ("system", "instance", "surface"):
		part = target.get(section) or {}
		if not part or not part.get("name"):
			reasons.append("target_missing")
		elif not int(part.get("enabled") or 0):
			reasons.append("target_disabled")
	for row in manifest.get("snapshots") or []:
		if not row.get("name"):
			reasons.append("snapshot_missing")
		elif not row.get("eligible"):
			reasons.append("snapshot_ineligible")
	return reasons


def _dependency_words(manifest):
	"""Say which input stopped the capture, and what to do, in the Manager's words.

	Listings come first. Until every listing is prepared the family cannot be read
	at all, so a "missing family" then only repeats that a listing is not prepared.
	"""
	snapshots = manifest.get("snapshots") or []
	not_prepared = [row.get("listing") for row in snapshots if not row.get("name")]
	out_of_date = [row.get("listing") for row in snapshots if row.get("name") and not row.get("eligible")]
	words = []
	if not_prepared:
		words.append(
			_("Not prepared yet: {0}. Open each listing and use Local preparation, Prepare.").format(
				", ".join(filter(None, not_prepared))
			)
		)
	if out_of_date:
		words.append(
			_(
				"Prepared, but changed or no longer approved since: {0}. Approve what is waiting, "
				"then prepare each listing again."
			).format(", ".join(filter(None, out_of_date)))
		)
	if words:
		return words
	sentences = {
		"family_missing": _("The product's family no longer exists."),
		"family_disabled": _("The product's family is disabled."),
		"dependency_missing": _("A variant dimension of the family no longer exists."),
		"attribute_disabled": _("A variant dimension of the family is disabled."),
		"target_missing": _("The sales surface, external instance or external system is missing."),
		"target_disabled": _("The sales surface, external instance or external system is disabled."),
	}
	for reason in _absolute_dependency_reasons(manifest):
		sentence = sentences.get(reason)
		if sentence and sentence not in words:
			words.append(sentence)
	return words


def _reject_secret_target(manifest):
	base_url = ((manifest.get("target") or {}).get("instance") or {}).get("base_url")
	if _unsafe_target_url(base_url):
		frappe.throw(
			_(
				"The store's address is not usable: it has to be a plain http or https address with no user name or password in it. Nothing was captured."
			),
			frappe.ValidationError,
		)


def _unsafe_target_url(value):
	"""True unless the value is blank or a canonical credential-free http(s) URL."""
	if value is None or value == "":
		return False
	text = str(value)
	if any(character.isspace() for character in text) or any(mark in text for mark in ("?", "#", "\\", "@")):
		return True
	try:
		parts = urlsplit(text)
		hostname = parts.hostname
		port = parts.port
	except ValueError:
		return True
	if parts.scheme not in {"http", "https"} or not hostname:
		return True
	if parts.username or parts.password or parts.query or parts.fragment:
		return True
	if port is not None and not 1 <= port <= 65535:
		return True
	return False


def _assert_snapshot_reads(manifest):
	for row in manifest.get("snapshots") or []:
		name = row.get("name")
		meta = snapshot_permission_row(name) if name else None
		if not meta or not snapshot_metadata_readable(meta):
			frappe.throw(_("You cannot read a source publication snapshot."), frappe.PermissionError)


def _reasons(stored, current, doc, plan):
	reasons = []
	if not isinstance(stored, dict):
		stored = {}
	reasons.extend(_absolute_dependency_reasons(current))
	if doc.provider_document_hash != plan.get("provider_document_hash"):
		reasons.append("plan_changed")
	if doc.material_input_hash != payload_hash(current):
		reasons.append("material_input_changed")
	reasons.extend(_profile_reasons(stored.get("profile") or {}, current.get("profile") or {}))
	reasons.extend(_snapshot_reasons(stored.get("snapshots") or [], current.get("snapshots") or []))
	reasons.extend(_family_reasons(stored.get("family") or {}, current.get("family") or {}))
	reasons.extend(_mapping_reasons(stored.get("mappings") or [], current.get("mappings") or []))
	reasons.extend(_target_reasons(stored.get("target") or {}, current.get("target") or {}))
	if not plan.get("transformable"):
		reasons.append("profile_not_transformable")
	return sorted(set(reasons))


def _profile_reasons(stored, current):
	reasons = []
	if stored.get("locale") != current.get("locale"):
		reasons.append("locale_changed")
	if stored.get("topology") != current.get("topology"):
		reasons.append("topology_changed")
	if stored.get("participating_listings") != current.get("participating_listings"):
		reasons.append("listing_participation_changed")
	if stored.get("product_model") != current.get("product_model"):
		reasons.append("profile_changed")
	return reasons


def _snapshot_reasons(stored_rows, current_rows):
	reasons = []
	current_by_listing = {row.get("listing"): row for row in current_rows}
	for row in stored_rows:
		current = current_by_listing.get(row.get("listing"))
		if not current or not current.get("name"):
			reasons.append("snapshot_missing")
			continue
		if not current.get("eligible"):
			reasons.append("snapshot_ineligible")
		if row.get("payload_hash") != current.get("payload_hash") or row.get("snapshot_key") != current.get(
			"snapshot_key"
		):
			reasons.append("snapshot_changed")
	return reasons


def _family_reasons(stored, current):
	reasons = []
	if not current.get("present"):
		reasons.append("family_missing")
		return reasons
	if int(stored.get("enabled") or 0) and not int(current.get("enabled") or 0):
		reasons.append("family_disabled")
	if stored.get("variant_dimensions") != current.get("variant_dimensions"):
		stored_dims = {row.get("attribute_code"): row for row in stored.get("variant_dimensions") or []}
		for row in current.get("variant_dimensions") or []:
			previous = stored_dims.get(row.get("attribute_code")) or {}
			if previous.get("enabled") and row.get("enabled") == 0:
				reasons.append("attribute_disabled")
			elif previous != row:
				reasons.append("attribute_changed")
		if [row.get("attribute_code") for row in stored.get("variant_dimensions") or []] != [
			row.get("attribute_code") for row in current.get("variant_dimensions") or []
		]:
			reasons.append("dimension_changed")
	return reasons


def _mapping_reasons(stored_rows, current_rows):
	reasons = []

	def key(row):
		return (row.get("purpose"), row.get("source_code"), row.get("external_entity_type"))

	current_map = {key(row): row for row in current_rows}
	for row in stored_rows:
		current = current_map.get(key(row))
		if not current:
			reasons.append("mapping_deleted")
			continue
		if row.get("selection") != current.get("selection") and (
			row.get("selection") == "fallback" or current.get("selection") == "fallback"
		):
			reasons.append("mapping_fallback_changed")
		elif row != current:
			if current.get("selection") == "absent" or not current.get("mapping_name"):
				reasons.append("mapping_deleted")
			else:
				reasons.append("mapping_changed")
	return reasons


def _target_reasons(stored, current):
	reasons = []
	for section in ("system", "instance", "surface"):
		before = stored.get(section) or {}
		after = current.get(section) or {}
		if not after:
			reasons.append("target_missing")
			continue
		if int(before.get("enabled") or 0) and not int(after.get("enabled") or 0):
			reasons.append("target_disabled")
	before_instance = stored.get("instance") or {}
	after_instance = current.get("instance") or {}
	if _unsafe_target_url(after_instance.get("base_url")):
		reasons.append("secret_rejected")
	elif (before_instance.get("base_url") or "") != (after_instance.get("base_url") or ""):
		reasons.append("target_url_changed")
	if before_instance.get("environment") != after_instance.get("environment"):
		reasons.append("target_environment_changed")
	if before_instance.get("outbound_mode") != after_instance.get("outbound_mode"):
		reasons.append("target_mode_changed")
	before_surface = stored.get("surface") or {}
	after_surface = current.get("surface") or {}
	if before_surface.get("audiences") != after_surface.get("audiences"):
		reasons.append("target_audience_changed")
	if int(before_surface.get("requires_erp_uom_mapping") or 0) != int(
		after_surface.get("requires_erp_uom_mapping") or 0
	):
		reasons.append("target_uom_gate_changed")
	if int(before_surface.get("transactional") or 0) != int(after_surface.get("transactional") or 0):
		reasons.append("target_transactional_changed")
	return reasons


def _require_preparer():
	if frappe.session.user == "Administrator":
		return
	if CREATE_ROLES.intersection(frappe.get_roles()):
		return
	frappe.throw(_("Only a PIM Manager can capture a WooCommerce plan."), frappe.PermissionError)


def _existing(capture_key):
	if not capture_key:
		return None
	name = frappe.db.get_value(DOCTYPE, {"capture_key": capture_key}, "name")
	if not name:
		return None
	return frappe.get_doc(DOCTYPE, name)


def _is_duplicate(exc):
	name = exc.__class__.__name__
	return name in {
		"DuplicateEntryError",
		"UniqueValidationError",
		"IntegrityError",
	} or "Duplicate entry" in str(exc)
