# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Pure WooCommerce catalogue plan.

The input is already-approved snapshot payloads plus provider configuration
and locally known external ids. This module does not read Frappe documents
and does not open a connection.
"""

from cetech_pim.api import CONTRACT_VERSION, canonical_json, payload_hash

from cetech_commerce_bridge.picture_store.shop_choice import keeps_pictures
from cetech_commerce_bridge.picture_store.version_pictures import of_version, said
from cetech_commerce_bridge.woocommerce import (
	ADAPTER_CONTRACT,
	ADAPTER_PROVIDER,
	DEFERRED_EXTENSIONS,
	PRICE_STOCK_KEYS,
	SAFE_STATUS,
	SAFE_VISIBILITY,
	WOO_API,
)


class WooCommerceAdapter:
	"""Application-owned adapter. Desk cannot point this at another module."""

	provider = ADAPTER_PROVIDER
	adapter_contract = ADAPTER_CONTRACT

	def to_provider_document(self, envelope):
		"""One snapshot envelope becomes one simple desired document."""
		spec = {
			"adapter_contract": self.adapter_contract,
			"topology": "Simple",
			"profile": None,
			"variant_dimensions": [],
			"mappings": {},
			"snapshots": [
				{
					"name": None,
					"snapshot_key": None,
					"payload_hash": None,
					"current": True,
					"payload": envelope,
				}
			],
		}
		plan = build_woocommerce_plan(spec)
		return plan["simple_product"]["document"] if plan.get("simple_product") else {}

	def to_provider_plan(self, spec):
		return build_woocommerce_plan(spec)


def build_woocommerce_plan(spec):
	adapter_contract = spec.get("adapter_contract") or ADAPTER_CONTRACT
	snapshots = list(spec.get("snapshots") or [])
	topology = spec.get("topology") or "Unconfigured"
	reasons = []
	warnings = []
	payloads = [row.get("payload") or {} for row in snapshots]
	if topology == "Unconfigured":
		reasons.append("This profile is not set up yet. Choose Simple or Variable.")
	elif topology == "Simple" and len(snapshots) != 1:
		reasons.append("Simple topology needs exactly one participating listing.")
	elif topology == "Variable" and len(snapshots) < 2:
		reasons.append("Variable topology needs at least two participating listings.")
	elif topology == "Variable" and not spec.get("variant_dimensions") and not _packs_differ(payloads):
		reasons.append(NOTHING_TO_CHOOSE)
	elif topology not in {"Simple", "Variable"}:
		reasons.append("WooCommerce topology is not Simple or Variable.")
	missing = [row for row in snapshots if not row.get("current") or not row.get("payload")]
	if missing and topology in {"Simple", "Variable"}:
		reasons.append("Every listing on this profile has to be prepared, and prepared again after a change.")
	if payloads and _targets_differ(payloads):
		reasons.append("The prepared listings do not all belong to the same store.")
	transformable = not reasons
	documents = _documents(spec, payloads, topology, warnings) if transformable else _empty_documents()
	blocking = list(documents["blocking"])
	if not transformable:
		blocking = [
			{"dependency_type": "topology", "code": "topology", "message": reason} for reason in reasons
		]
	transportable = transformable and not blocking and not documents["unresolved"]
	plan = {
		"adapter": {
			"adapter_contract": adapter_contract,
			"api": WOO_API,
			"provider": ADAPTER_PROVIDER,
		},
		"blocking_dependencies": blocking,
		"deferred_pending_staging_source_audit": list(DEFERRED_EXTENSIONS),
		"inputs": _inputs(spec, snapshots, adapter_contract),
		"media_dependencies": documents["media"],
		"remote_verified": False,
		"simple_product": documents["simple"],
		"target": _target(payloads),
		"taxonomy_dependencies": documents["taxonomy"],
		"topology": topology.lower() if topology in {"Simple", "Variable"} else "unconfigured",
		"transformable": transformable,
		"translation_linkage": "unresolved",
		"transportable": transportable,
		"unresolved_dependencies": documents["unresolved"] if transformable else [],
		"variable_parent": documents["parent"],
		"variations": documents["variations"],
		"warnings": warnings,
	}
	body = {key: value for key, value in plan.items() if key != "provider_document_hash"}
	plan["provider_document_hash"] = payload_hash(canonical_json(body))
	return plan


def _empty_documents():
	return {
		"simple": None,
		"parent": None,
		"variations": [],
		"taxonomy": [],
		"media": [],
		"unresolved": [],
		"blocking": [],
	}


def _documents(spec, payloads, topology, warnings):
	if topology == "Simple":
		simple, taxonomy, media, unresolved, blocking = _simple(spec, payloads[0], snapshots_meta(spec)[0])
		return {
			"simple": simple,
			"parent": None,
			"variations": [],
			"taxonomy": taxonomy,
			"media": media,
			"unresolved": unresolved,
			"blocking": blocking,
		}
	return _variable(spec, payloads, warnings)


def snapshots_meta(spec):
	return list(spec.get("snapshots") or [])


def _simple(spec, payload, meta):
	taxonomy, tax_unresolved = _taxonomy(payload, spec)
	media, media_unresolved = _images(payload, spec)
	unresolved = tax_unresolved + media_unresolved
	listing = payload.get("listing", {}).get("listing")
	remote = _listing_remote(spec, listing, "product")
	document = _copy_fields(payload)
	document.update(
		{
			"attributes": _specification_attributes(payload, set()),
			"catalog_visibility": SAFE_VISIBILITY,
			"categories": [row["category"] for row in taxonomy if row["resolved"]],
			**_pictures_field(payload, media),
			"sku": _store_sku(payload),
			"status": SAFE_STATUS,
			"type": "simple",
		}
	)
	return (
		{
			"document": document,
			"listing": listing,
			"remote_identity": remote,
			"snapshot": meta.get("name"),
		},
		taxonomy,
		media,
		unresolved,
		[],
	)


def _variable(spec, payloads, warnings):
	dimensions = list(spec.get("variant_dimensions") or [])
	packs = _packs_differ(payloads)
	if not dimensions and not packs:
		blocking = [
			{
				"dependency_type": "variation",
				"code": "variant_dimension",
				"message": NOTHING_TO_CHOOSE,
			}
		]
		empty = _empty_documents()
		empty["blocking"] = blocking
		return empty
	varying, shared = _split_dimensions(payloads, dimensions)
	# Every dimension that differs between the items is a selector, and so is the pack when
	# one item is offered in more than one. When nothing differs, the items are told apart by
	# their offer labels under the first dimension's name, as before.
	axes = list(varying)
	if packs:
		axes.append(PACK_AXIS)
	use_labels = not axes
	if use_labels:
		axes = [dimensions[0]]
		warnings.append(
			f"{axes[0]['attribute_code']} does not vary on the product model. "
			"Variation options use each offer display label."
		)
	variations = []
	blocking = []
	seen = {}
	skus = {}
	# For each selector, where each of its choices stands among the others.
	order = [{} for _axis in axes]
	for meta, payload in zip(snapshots_meta(spec), payloads, strict=True):
		chosen = [_axis_option(payload, axis, use_labels) for axis in axes]
		label = (payload.get("offer") or {}).get("display_label")
		sku = _store_sku(payload)
		listing = payload.get("listing", {}).get("listing")
		for index, (axis, option) in enumerate(zip(axes, chosen, strict=True)):
			if option and option not in order[index]:
				order[index][option] = _choice_rank(payload, axis, use_labels)
		missing = [axis for axis, option in zip(axes, chosen, strict=True) if not option]
		combination = tuple(chosen)
		if missing and use_labels:
			blocking.append(
				{
					"dependency_type": "variation",
					"code": axes[0]["attribute_code"],
					"message": f"Listing {payload.get('listing', {}).get('listing')} has no variation option.",
				}
			)
		elif missing:
			for axis in missing:
				blocking.append(
					{
						"dependency_type": "variation",
						"code": axis["attribute_code"],
						"message": (
							f"Listing {payload.get('listing', {}).get('listing')} has no value for "
							f"{axis['attribute_name']}. Enter it on the SKU."
						),
					}
				)
		elif combination in seen:
			blocking.append(
				{
					"dependency_type": "variation",
					"code": " / ".join(combination),
					"message": (
						f"Listings {seen[combination]} and {listing} would be the same choice for the "
						f"customer: {' / '.join(combination)}. Their items need different variant "
						"values, or their offers must be different packs."
					),
				}
			)
		else:
			seen[combination] = listing
		if sku in skus:
			blocking.append(
				{
					"dependency_type": "sku",
					"code": sku or "",
					"message": (
						f"Listings {skus[sku]} and {listing} would both use store SKU {sku}. They are "
						"the same pack of the same item. Keep one of them on this profile, or give "
						"one offer a different quantity or pack unit."
						if (payload.get("identity") or {}).get("store_sku")
						else "Two variations would reuse one ERP item code."
					),
				}
			)
		elif sku:
			skus[sku] = listing
		variations.append(
			{
				**({"pictures": of_version(payload)} if said(payload) else {}),
				"document": {
					"attributes": [
						{"name": axis["attribute_name"], "option": option}
						for axis, option in zip(axes, chosen, strict=True)
					],
					"description": label,
					"sku": sku,
					"status": SAFE_STATUS,
				},
				"listing": listing,
				"remote_identity": _listing_remote(spec, listing, "variation"),
				"snapshot": meta.get("name"),
			}
		)
	combinations = sorted(
		seen, key=lambda combination: [_ranked(order[i], option) for i, option in enumerate(combination)]
	)
	parent_payload = payloads[0]
	taxonomy, tax_unresolved = _taxonomy(parent_payload, spec)
	media, media_unresolved = _images(parent_payload, spec)
	selector_codes = {axis["attribute_code"] for axis in axes}
	attributes = _specification_attributes(parent_payload, selector_codes)
	for index, axis in enumerate(axes):
		attributes.append(
			{
				"name": axis["attribute_name"],
				"options": sorted(
					{combination[index] for combination in combinations},
					key=lambda option, ranks=order[index]: _ranked(ranks, option),
				),
				"position": len(attributes),
				"variation": True,
				"visible": True,
			}
		)
	for dim in shared:
		if dim["attribute_code"] in selector_codes:
			continue
		warnings.append(f"{dim['attribute_code']} is marked as a variant dimension but does not vary.")
	parent_document = _copy_fields(parent_payload)
	parent_document.update(
		{
			"attributes": attributes,
			"catalog_visibility": SAFE_VISIBILITY,
			"categories": [row["category"] for row in taxonomy if row["resolved"]],
			# The first combination that really exists, so a gap is never the pre-selected choice.
			"default_attributes": [
				{"name": axis["attribute_name"], "option": combinations[0][index]}
				for index, axis in enumerate(axes)
			]
			if combinations
			else [],
			**_pictures_field(parent_payload, media),
			"status": SAFE_STATUS,
			"type": "variable",
		}
	)
	product_code = (parent_payload.get("product") or {}).get("product_model_code")
	return {
		"simple": None,
		"parent": {
			"document": parent_document,
			"product_model_code": product_code,
			"remote_identity": _product_remote(spec, product_code),
		},
		"variations": variations,
		"taxonomy": taxonomy,
		"media": media,
		"unresolved": tax_unresolved + media_unresolved,
		"blocking": blocking,
	}


# The customer's choice between packs of one item: a piece, a box of 50, a carton of 500.
# It is not a family attribute. Its options are the offers' display labels.
PACK_AXIS = {"attribute_code": "_pack", "attribute_name": "Pack size", "pack": True}
NOTHING_TO_CHOOSE = (
	"A variable product needs something for the customer to choose between: a variant dimension "
	"on the family, such as Colour, or listings that are different packs of one item."
)


def _store_sku(payload):
	"""The SKU the shop is given. The snapshot decides it; this only reads it.

	A snapshot made before the PIM issued its own codes has no `identity`, and
	falls back to the ERPNext Item code it was planned with at the time.
	"""
	store_sku = (payload.get("identity") or {}).get("store_sku")
	if isinstance(store_sku, str) and store_sku.strip():
		return store_sku.strip()
	return (payload.get("erp_reference") or {}).get("item_code")


def _copy_fields(payload):
	content = payload.get("content") or {}
	seo = {
		"meta_description": content.get("meta_description"),
		"seo_title": content.get("seo_title"),
	}
	# The search keyword (cetech_pim contract 1.5) only when the text has one, so that a plan made
	# before it, or for a text without one, stays exactly as it was.
	if content.get("search_keyword"):
		seo["search_keyword"] = content.get("search_keyword")
	return {
		"catalogue_seo": seo,
		"description": content.get("long_description"),
		"name": content.get("title"),
		# With its bold and italic where the text has some (cetech_pim D59); otherwise as it always was.
		"short_description": content.get("short_description_html") or content.get("short_description"),
		"slug": content.get("slug"),
	}


def _specification_attributes(payload, selector_codes):
	"""Visible specifications: the product's own values, then the item's variant values.

	A variant value that is a selector is left out. One that every item shares,
	or the only item's own value on a simple product, is shown as a specification.
	The product says a detail with several choices in one entry for each: all of them are shown.
	"""
	rows = {}
	own = list(payload.get("attributes") or [])
	of_item = list((payload.get("variant") or {}).get("values") or [])
	for attribute, from_product in [(row, True) for row in own] + [(row, False) for row in of_item]:
		code = attribute.get("attribute_code")
		if code in selector_codes or (code in rows and not from_product):
			continue
		text = _entry_text(attribute)
		if text is None:
			continue
		if code in rows:
			if attribute.get("option_code") and text not in rows[code]["options"]:
				rows[code]["options"].append(text)
			continue
		rows[code] = {
			"name": attribute.get("attribute_name"),
			"options": [text],
			"position": len(rows),
			"variation": False,
			"visible": True,
		}
	return list(rows.values())


def _split_dimensions(payloads, dimensions):
	varying = []
	shared = []
	for dim in sorted(dimensions, key=lambda row: row.get("attribute_code") or ""):
		texts = [_attribute_text(payload, dim["attribute_code"]) for payload in payloads]
		# A dimension varies as soon as two items differ. An item with no value for it is then
		# reported as a blocker, not allowed to hide the dimension.
		if len({text for text in texts if text is not None}) > 1:
			varying.append(dim)
		else:
			shared.append(dim)
	return varying, shared


def _packs_differ(payloads):
	"""True when the participating offers are not all the same pack.

	Two offers are the same pack when they hold the same quantity under the same pack unit;
	one stock unit is the same whatever it is called. A snapshot made before offers carried
	any of this says nothing about packs, and then nothing changes for that plan.
	"""
	packs = set()
	for payload in payloads:
		identity = payload.get("identity") or {}
		if "single_unit" in identity:
			if identity.get("single_unit"):
				packs.add(("1", ""))
			else:
				offer = payload.get("offer") or {}
				erp_uom = offer.get("erp_uom") if offer.get("erp_uom") != offer.get("base_uom") else None
				unit = str(identity.get("pack_unit") or erp_uom or "")
				packs.add((str(_pack_quantity(payload)), unit.strip().lower()))
		elif "pack_code" in identity:
			# A 1.1 or 1.2 snapshot, where the pack was spelt in letters.
			packs.add(("code", identity.get("pack_code")))
		else:
			return False
	return len(packs) > 1


def _pack_quantity(payload):
	try:
		return float((payload.get("offer") or {}).get("quantity") or 0)
	except (TypeError, ValueError):
		return 0.0


UNRANKED = (3, 0, "", 0.0)


def _choice_rank(payload, axis, use_labels):
	"""Where one item's choice stands among the others on a selector.

	A pack by its quantity, smallest first. A Select option by the order staff gave
	its options. A number by its size, so 4 L comes before 10 L. Anything else, and a
	snapshot that carries no order, falls back to the text itself.
	"""
	if axis.get("pack"):
		return (0, 0, "", _pack_quantity(payload))
	if use_labels:
		return UNRANKED
	entry = _attribute_entry(payload, axis["attribute_code"]) or {}
	if entry.get("option_code") and entry.get("option_sort_order") is not None:
		try:
			return (1, int(entry["option_sort_order"]), "", 0.0)
		except (TypeError, ValueError):
			return UNRANKED
	value = entry.get("value")
	if isinstance(value, bool) or value is None:
		return UNRANKED
	try:
		return (2, 0, str(entry.get("unit") or ""), float(value))
	except (TypeError, ValueError):
		return UNRANKED


def _ranked(ranks, option):
	return (*ranks.get(option, UNRANKED), str(option))


def _attribute_entry(payload, code):
	"""The item's own entry for a dimension, else the product's."""
	for source in ((payload.get("variant") or {}).get("values") or [], payload.get("attributes") or []):
		for attribute in source:
			if attribute.get("attribute_code") == code:
				return attribute
	return None


def _axis_option(payload, axis, use_labels):
	if use_labels or axis.get("pack"):
		return (payload.get("offer") or {}).get("display_label") or None
	return _attribute_text(payload, axis["attribute_code"])


def _attribute_text(payload, code):
	"""The item's own value for a dimension. A 1.0 snapshot, or a product that still keeps
	the value on the model, falls back to the product's attributes."""
	for source in ((payload.get("variant") or {}).get("values") or [], payload.get("attributes") or []):
		for attribute in source:
			if attribute.get("attribute_code") == code:
				return _entry_text(attribute)
	return None


def _entry_text(entry):
	"""Store text for one attribute entry: the option's label, or the value with its unit.

	The unit is written out in full, "4 Litre" and not "4 L". This text is what a customer
	chooses from and what the specifications say, and not everyone knows the short forms.
	The short form stays in titles and labels inside the PIM. A snapshot that carries only
	a short form is read with that.

	The unit is the snapshot's ``unit_name`` where it has one: the customer's word for the unit
	that the PIM keeps (D23, "Piece" for ERPNext's "Nos"), or the unit's name in the listing's
	language. Without it, the ERPNext unit, as before.
	"""
	if not entry:
		return None
	label = entry.get("option_label")
	if isinstance(label, str) and label.strip():
		return label.strip()
	return _option_text(entry.get("value"), _unit_text(entry))


def _unit_text(entry):
	for key in ("unit_name", "unit", "unit_symbol"):
		text = entry.get(key)
		if isinstance(text, str) and text.strip():
			return text
	return None


def _option_text(value, unit=None):
	"""Store text for one value. A measurement keeps its unit: 18 with unit V reads "18 V"."""
	if value is None or isinstance(value, dict):
		return None
	if isinstance(value, bool):
		return "true" if value else "false"
	if isinstance(value, float):
		text = str(int(value)) if value.is_integer() else format(value, "f").rstrip("0").rstrip(".")
	else:
		text = str(value)
	unit = unit.strip() if isinstance(unit, str) else ""
	return f"{text} {unit}" if unit else text


def _taxonomy(payload, spec):
	rows = []
	unresolved = []
	seen = set()
	taxonomy = payload.get("taxonomy") or {}
	nodes = list(taxonomy.get("primary_category_path") or [])
	nodes.extend(taxonomy.get("additional_categories") or [])
	mappings = (spec.get("mappings") or {}).get("categories") or {}
	for node in nodes:
		code = node.get("category_code")
		if not code or code in seen:
			continue
		seen.add(code)
		remote = mappings.get(code) or {}
		external_id = remote.get("external_id")
		resolved = _woo_id(external_id) is not None
		row = {
			"category_code": code,
			"category_name": node.get("category_name"),
			"external_id": str(external_id) if external_id else None,
			"resolved": resolved,
		}
		if resolved:
			row["category"] = {"id": _woo_id(external_id)}
		else:
			row["category"] = None
			unresolved.append(
				{
					"dependency_type": "category",
					"code": code,
					"message": f"Category {code} has no WooCommerce category id on this instance.",
				}
			)
		rows.append(row)
	rows.sort(key=lambda item: item["category_code"])
	return rows, unresolved


def _pictures_field(payload, media):
	"""``images``, or nothing where the shop keeps its own pictures: an empty list would wipe them."""
	if keeps_pictures(payload):
		return {}
	return {"images": [row["image"] for row in media if row["image"]]}


def _images(payload, spec):
	rows = []
	unresolved = []
	mappings = (spec.get("mappings") or {}).get("media") or {}
	images = [row for row in payload.get("media") or [] if row.get("asset_kind") == "Image"]
	images.sort(
		key=lambda row: (
			0 if row.get("media_role") == "primary_image" else 1,
			row.get("sort_order") or 0,
			row.get("media_role") or "",
			row.get("asset_code") or "",
		)
	)
	position = 0
	for row in images:
		remote = mappings.get(row.get("asset_code")) or {}
		external_id = remote.get("external_id")
		woo_id = _woo_id(external_id)
		image = None
		resolved = False
		if woo_id is not None:
			image = {"id": woo_id, "name": row.get("file_name"), "position": position}
			resolved = True
			position += 1
		elif row.get("external_url") and not row.get("is_private") and not row.get("export_required"):
			image = {"name": row.get("file_name"), "position": position, "src": row.get("external_url")}
			resolved = True
			position += 1
		entry = {
			"asset_code": row.get("asset_code"),
			"export_required": bool(row.get("export_required")),
			"external_id": str(external_id) if external_id else None,
			"image": image,
			"media_role": row.get("media_role"),
			"resolved": resolved,
		}
		if not resolved:
			unresolved.append(
				{
					"dependency_type": "media",
					"code": row.get("asset_code"),
					"message": f"Media {row.get('asset_code')} needs an export before WooCommerce can show it.",
				}
			)
		rows.append(entry)
	return rows, unresolved


def _listing_remote(spec, listing, entity_type):
	remote = ((spec.get("mappings") or {}).get("listings") or {}).get(listing) or {}
	return {
		"entity_type": entity_type,
		"external_id": remote.get("external_id"),
		"internal_doctype": "PIM Listing",
		"internal_name": listing,
		"mapped": bool(remote.get("external_id")),
		"verified": False,
	}


def _product_remote(spec, product_code):
	remote = ((spec.get("mappings") or {}).get("products") or {}).get(product_code) or {}
	return {
		"entity_type": "product",
		"external_id": remote.get("external_id"),
		"internal_doctype": "PIM Product Model",
		"internal_name": product_code,
		"mapped": bool(remote.get("external_id")),
		"verified": False,
	}


def _woo_id(value):
	text = str(value or "").strip()
	if text.isdigit():
		return int(text)
	return None


def _targets_differ(payloads):
	targets = [canonical_json(payload.get("target") or {}) for payload in payloads if payload]
	return len(set(targets)) > 1


def _target(payloads):
	if not payloads:
		return None
	target = dict(payloads[0].get("target") or {})
	target["audiences"] = sorted(target.get("audiences") or [])
	return target


def _inputs(spec, snapshots, adapter_contract):
	rows = [
		{
			"name": row.get("name"),
			"payload_hash": row.get("payload_hash"),
			"snapshot_key": row.get("snapshot_key"),
		}
		for row in snapshots
	]
	rows.sort(key=lambda row: row.get("name") or "")
	return {
		"adapter_contract": adapter_contract,
		"profile": spec.get("profile"),
		"publication_contract": CONTRACT_VERSION,
		"snapshots": rows,
	}


def contains_price_or_stock(value):
	found = set()
	if isinstance(value, dict):
		for key, child in value.items():
			if key in PRICE_STOCK_KEYS:
				found.add(key)
			found.update(contains_price_or_stock(child))
	elif isinstance(value, list):
		for child in value:
			found.update(contains_price_or_stock(child))
	return found
