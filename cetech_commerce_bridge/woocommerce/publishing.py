# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Put an approved product on the send list, from its store plan (its WooCommerce profile).

A PIM Manager presses Send missing categories on a profile when the store lacks one of the
product's categories, and Send to the store when the plan can go.

A PIM Manager presses Send to the store on a profile. The plan is built from the approved
snapshots, as Capture plan for review builds it. Only a plan that can go as it is goes: every
listing prepared, every category and picture known at the store. Then:

- a simple product: one change, the product;
- a variable product: one change for the main product, and one for each variation. A
  variation waits on the list until its main product is at the store.

Each change records the store's number against the PIM record that already holds one, so that
a product matched in Store Products is changed, not made twice. A new simple product, and a
main product, are recorded against the PIM product; a new variation against its SKU. Those are
the records Store Products matches to, so both sides agree.

When the store's connection names an SEO plugin for the search title and description, a
product's change says which (``search_fields``; never sent to the store). The sender reads the
connection's choice again at the moment of sending; this only makes a new choice list the
product again, so that a product already at the store gets them too (`woocommerce/search_fields.py`).

When the connection sends words for places, a product's change carries its approved ones
(`woocommerce/local_words.py`). When it sends product details, the change carries them too
(`woocommerce/product_details.py`).

Where the store's connection holds new products until its delivery is set up, a product the store
does not have yet waits on the list, and the answer to the press says so (`delivery_setup.py`).

With Send Approved Products by Themselves ticked on the store's connection, nobody presses: the store app
makes the plan and puts the product on the list after its approval (`woocommerce/auto_send.py`).

Putting a change on the list sends nothing. The send list's worker sends it, when the store
allows it (see `woocommerce/sender.py`).
"""

import frappe
from cetech_pim.api import canonical_json, latest_snapshot, payload_hash
from frappe import _

from cetech_commerce_bridge import delivery_setup
from cetech_commerce_bridge.package_sizes import package_of, sends_sizes
from cetech_commerce_bridge.picture_store import copies
from cetech_commerce_bridge.picture_store.shop_choice import keeps_documents
from cetech_commerce_bridge.picture_store.words import picture_words
from cetech_commerce_bridge.sending import CHANGE, WITHDRAWN_STATUSES, store_ids
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.woocommerce import local_words, product_details, shop_skus
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.picture_links import linkable_picture
from cetech_commerce_bridge.woocommerce.plan import preflight_woocommerce_plan
from cetech_commerce_bridge.woocommerce.search_fields import PLUGINS
from cetech_commerce_bridge.woocommerce.sender import CATEGORY, PRODUCT, VARIATION

PROFILE = "PIM WooCommerce Publication Profile"
MODEL = "PIM Product Model"
LISTING = "PIM Listing"
SKU = "PIM SKU"
PIM_CATEGORY = "PIM Category"
OFFER = "PIM Sellable Offer"
SENDERS = frozenset({"PIM Manager", "System Manager"})


@frappe.whitelist(methods=["POST"])
def send_to_store(profile_name):
	"""Put this profile's product on the send list. Returns what was listed."""
	_require_sender()
	return put_on_list(profile_name)


def put_on_list(profile_name):
	"""`send_to_store` without the question who asks: for the press, and for a shop that is sent approved
	products by themselves (`woocommerce/auto_send.py`)."""
	plan = preflight_woocommerce_plan(profile_name)
	if not may_go(plan):
		frappe.throw(_why_not(plan), frappe.ValidationError, title=_("Not ready to send"))
	profile = frappe.get_doc(PROFILE, profile_name)
	plan = _with_private_pictures(plan, picture_words(profile.product_model))
	if copies.is_on():
		_with_shared_files(plan)
	instance = profile.external_instance
	if sends_sizes(instance):
		_with_package_sizes(plan)
	if local_words.is_on(instance):
		_with_local_words(plan, profile.product_model)
	if product_details.is_on(instance):
		_with_product_details(plan)
	company = shop_skus.company_of(instance)
	without = shop_skus.put_on(plan, company, _payload_of) if company else 0
	common = {"profile": profile.name, "plan_hash": plan.get("provider_document_hash")}
	# Only on a product's change, and only when a plugin is chosen: a store that sends none lists
	# exactly what it listed before.
	search = _search_fields_of(instance)
	product_common = {**common, "search_fields": search} if search else common
	listed = []

	simple = plan.get("simple_product")
	if simple:
		subject = _product_subject(instance, simple["listing"], profile.product_model)
		listed.append(
			_list(
				instance,
				PRODUCT,
				subject,
				"product",
				simple["document"],
				product_common,
				listing=simple["listing"],
			)
		)

	parent = plan.get("variable_parent")
	if parent:
		model = parent.get("product_model_code") or profile.product_model
		main = (MODEL, model)
		listed.append(_list(instance, PRODUCT, main, "product", parent["document"], product_common))
		for variation in plan.get("variations") or []:
			subject = _variation_subject(instance, variation["listing"])
			waits = {"doctype": MODEL, "name": model, "entity_type": "product"}
			listed.append(
				_list(
					instance,
					VARIATION,
					subject,
					"variation",
					variation["document"],
					common,
					waits,
					parent,
					listing=variation["listing"],
				)
			)

	return {
		"listed": len([row for row in listed if row["created"]]),
		"already": len([row for row in listed if not row["created"]]),
		"changes": [row["name"] for row in listed],
		# Said at once when the product waits for the shop's delivery set-up (delivery_setup.py).
		"waits": delivery_setup.why_it_waits([row["name"] for row in listed]),
		# How many go without a SKU of the company that sells there (shop_skus.py).
		"skus": shop_skus.said_of(without, company),
	}


@frappe.whitelist(methods=["POST"])
def send_missing_categories(profile_name):
	"""Put the categories this product needs and the store lacks on the send list, parents first.

	A category the PIM holds no store number for is created at the store, under its parent; its
	number is then kept in the PIM, and Send to the store can go. Returns what was listed.
	"""
	_require_sender()
	plan = preflight_woocommerce_plan(profile_name)
	if not plan.get("transformable"):
		frappe.throw(_why_not(plan), frappe.ValidationError, title=_("Not ready to send"))
	instance = frappe.db.get_value(PROFILE, profile_name, "external_instance")
	codes = [
		row["category_code"] for row in plan.get("taxonomy_dependencies") or [] if not row.get("resolved")
	]
	missing = {}
	for code in codes:
		name = frappe.db.get_value(PIM_CATEGORY, {"category_code": code}, "name")
		while name and name not in missing and not _category_number(instance, name):
			row = frappe.db.get_value(
				PIM_CATEGORY,
				name,
				["name", "category_name", "description", "parent_pim_category", "lft"],
				as_dict=True,
			)
			missing[name] = row
			name = row.parent_pim_category
	listed = []
	for row in sorted(missing.values(), key=lambda item: item.lft or 0):
		document = {"name": row.category_name}
		if row.description:
			document["description"] = row.description
		payload = {"profile": profile_name, "document": document}
		if row.parent_pim_category:
			payload["waits_for"] = {
				"doctype": PIM_CATEGORY,
				"name": row.parent_pim_category,
				"entity_type": "category",
			}
		listed.append(
			enqueue_change(
				external_instance=instance,
				operation=CATEGORY,
				business_key=f"category:{PIM_CATEGORY}:{row.name}",
				payload=payload,
				title=row.category_name,
				subject_doctype=PIM_CATEGORY,
				subject_name=row.name,
				store_entity_type="category",
			)
		)
	return {
		"listed": len([row for row in listed if row["created"]]),
		"already": len([row for row in listed if not row["created"]]),
		"changes": [row["name"] for row in listed],
	}


def _payload_of(listing):
	return frappe.parse_json(latest_snapshot(listing).canonical_payload)


def _only_private_pictures_missing(plan):
	"""True when all the plan lacks is the store's number for pictures this site can link to."""
	if not plan.get("transformable") or plan.get("blocking_dependencies"):
		return False
	missing = plan.get("unresolved_dependencies") or []
	return bool(missing) and all(
		row.get("dependency_type") == "media" and linkable_picture(row.get("code")) for row in missing
	)


def _with_shared_files(plan):
	"""Ask for the public copies of the product's pictures and documents now, so that they are there when
	the change goes, and name its documents for the sender (``pim_documents``, never sent as such).

	Named also when there are none, so that a manual taken off the product leaves the shop's page.
	"""
	simple, parent = plan.get("simple_product"), plan.get("variable_parent")
	listing = simple["listing"] if simple else plan["variations"][0]["listing"]
	payload = frappe.parse_json(latest_snapshot(listing).canonical_payload)
	media = payload.get("media") or []
	for row in media:
		copies.copy_of(row)
	if keeps_documents(payload):
		# The shop keeps its own: nothing is said about them, so nothing there changes.
		return
	part = simple or parent
	part["document"] = {
		**part["document"],
		"pim_documents": [row for row in media if row.get("asset_kind") in ("Document", "Video")],
	}


def _with_package_sizes(plan):
	"""Name the packed size and weight of what is sold, for the sender (``pim_package``, never sent as such)."""
	for part in (plan.get("simple_product"), *(plan.get("variations") or [])):
		if not part:
			continue
		package = package_of(frappe.parse_json(latest_snapshot(part["listing"]).canonical_payload))
		if package:
			part["document"] = {**part["document"], "pim_package": package}


def _with_local_words(plan, product_model):
	"""Name the product's words for places and for this shop alone (``pim_local_words``, never sent as such)."""
	simple, parent = plan.get("simple_product"), plan.get("variable_parent")
	listing = simple["listing"] if simple else plan["variations"][0]["listing"]
	part = simple or parent
	part["document"] = {
		**part["document"],
		local_words.PLAN_KEY: local_words.words_of(product_model, listing),
	}


def _with_product_details(plan):
	"""Name the product's details for the shop's own fields (``pim_product_details``, never sent as such)."""
	simple, parent = plan.get("simple_product"), plan.get("variable_parent")
	listing = simple["listing"] if simple else plan["variations"][0]["listing"]
	payload = frappe.parse_json(latest_snapshot(listing).canonical_payload)
	part = simple or parent
	chosen = {row["name"] for row in part["document"].get("attributes") or [] if row.get("variation")}
	if parent:
		payload = {**payload, "variant": None}  # one choice's own values are not the product's
	part["document"] = {
		**part["document"],
		product_details.PLAN_KEY: product_details.details_of(payload, chosen),
	}


def _with_private_pictures(plan, words=None):
	"""The plan, with each picture the store lacks given as a placeholder the sender links to.

	A picture the store has goes by its number, as the plan has it. One it lacks goes as
	``{"pim_media_asset": ...}``; the sender turns that into a 30-minute link at the moment of
	sending, and keeps the number the store gives it. A picture the PIM holds as a web address
	of its own goes by that address, marked ``keep_number_of``, so that the sender keeps the
	number the store gives it too, and the next sending gives the number instead of making the
	store fetch the picture again. While the public picture store is on, a picture the store has is
	named as well (``pim_media_asset``), so that the shop's own copy can give way to the shared one.
	``words`` says what a picture shows, by its code.
	"""
	shared = copies.is_on()
	images, codes = [], []
	for row in plan.get("media_dependencies") or []:
		if row.get("image"):
			image = dict(row["image"])
			if image.get("src") and not image.get("id") and row.get("asset_code"):
				image["keep_number_of"] = row["asset_code"]
			elif shared and row.get("asset_code"):
				image["pim_media_asset"] = row["asset_code"]
		elif row.get("asset_code") and linkable_picture(row["asset_code"]):
			picture = linkable_picture(row["asset_code"])
			image = {"pim_media_asset": row["asset_code"], "name": picture.file_name or row["asset_code"]}
		else:
			continue
		if alt := (words or {}).get(row.get("asset_code")):
			image["alt"] = alt
		image["position"] = len(images)
		images.append(image)
		codes.append(row.get("asset_code"))
	for key in ("simple_product", "variable_parent"):
		part = plan.get(key)
		# A plan without pictures is one whose shop keeps its own (picture_store/shop_choice.py).
		if part and "images" in (part.get("document") or {}):
			part["document"] = {**part["document"], "images": images}
	for variation in plan.get("variations") or []:
		if "pictures" in variation:
			# Named by their code: the shop's numbers are known once the main product is there.
			variation["document"] = {
				**variation["document"],
				"pim_version_pictures": [code for code in variation["pictures"] if code in codes],
			}
	return plan


def _category_number(instance, category):
	return store_ids.reference_of(instance, PIM_CATEGORY, category, "category")


def _search_fields_of(instance):
	"""The SEO plugin the store's connection sends the search title and description to, or None."""
	chosen = frappe.db.get_value(CONNECTION, {"external_instance": instance}, "seo_fields")
	return chosen if chosen in PLUGINS else None


def _require_sender():
	if frappe.session.user != "Administrator" and not SENDERS.intersection(frappe.get_roles()):
		frappe.throw(_("Only a PIM Manager may send to a store."), frappe.PermissionError)


def _list(instance, operation, subject, entity_type, document, common, waits=None, parent=None, listing=None):
	doctype, name = subject
	title = document.get("name") or (parent or {}).get("document", {}).get("name") or name
	if operation == VARIATION:
		title = f"{title}: {document.get('description') or document.get('sku') or name}"
	payload = {**common, "document": document}
	if waits:
		payload["waits_for"] = waits
	if listing:
		# The one PIM listing the change is about, for the PIM's Sync Log line once the store has
		# confirmed it (`sending/sync_log_line.py`). Never sent to the store.
		payload["listing"] = listing
	key = f"{entity_type}:{doctype}:{name}"
	return enqueue_change(
		external_instance=instance,
		operation=operation,
		business_key=key,
		payload=payload,
		revision=_revision(instance, operation, key, payload),
		title=title,
		subject_doctype=doctype,
		subject_name=name,
		store_entity_type=entity_type,
	)


def _revision(instance, operation, key, payload):
	"""The number of this change among those about the same thing at the store.

	The same content as the newest one keeps its number, so pressing twice lists nothing twice. Content
	that differs from it gets the next number, also when it was sent before that: a product changed and
	then changed back has to go again.
	"""
	scope = {"external_instance": instance, "operation": operation, "business_key": key}
	order = "revision desc, creation desc"
	newest = frappe.db.get_value(
		CHANGE,
		{**scope, "status": ("not in", WITHDRAWN_STATUSES)},
		["revision", "payload_hash"],
		as_dict=True,
		order_by=order,
	)
	if newest and newest.payload_hash == payload_hash(canonical_json(payload)):
		return newest.revision
	last = frappe.db.get_value(CHANGE, scope, "revision", order_by=order)
	return 0 if last is None else last + 1


def _product_subject(instance, listing, model):
	"""The PIM record that holds, or will hold, the store's number for a simple product."""
	if store_ids.reference_of(instance, LISTING, listing, "product"):
		return (LISTING, listing)
	return (MODEL, model)


def _variation_subject(instance, listing):
	"""The PIM record that holds, or will hold, the store's number for a variation."""
	if store_ids.reference_of(instance, LISTING, listing, "variation"):
		return (LISTING, listing)
	offer = frappe.db.get_value(LISTING, listing, "sellable_offer")
	sku = frappe.db.get_value(OFFER, offer, "sku") if offer else None
	return (SKU, sku) if sku else (LISTING, listing)


def reasons_against(plan):
	"""Why a plan cannot go, a sentence each."""
	reasons = [
		row.get("message") or row.get("code")
		for row in (plan.get("blocking_dependencies") or []) + (plan.get("unresolved_dependencies") or [])
		if row.get("message") or row.get("code")
	]
	if not reasons:
		reasons = [_("The plan cannot go as it is.")]
	if any(row.get("dependency_type") == "category" for row in plan.get("unresolved_dependencies") or []):
		reasons.append(_("For a category the store does not have, use Send missing categories first."))
	return list(dict.fromkeys(str(reason) for reason in reasons))


def may_go(plan):
	"""True when the plan can go as it is, or lacks only pictures that this site gives the store itself."""
	return bool(plan.get("transportable")) or _only_private_pictures_missing(plan)


def _why_not(plan):
	return (
		_("This product cannot be sent yet:")
		+ "<br>"
		+ "<br>".join(frappe.utils.escape_html(r) for r in reasons_against(plan))
	)
