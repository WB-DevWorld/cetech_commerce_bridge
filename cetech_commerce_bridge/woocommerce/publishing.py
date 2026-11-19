# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Put an approved product on the send list, from its store plan (its WooCommerce profile).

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

Putting a change on the list sends nothing. The send list's worker sends it, when the store
allows it (see `woocommerce/sender.py`).
"""

import frappe
from frappe import _

from cetech_commerce_bridge.sending import store_ids
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.woocommerce.plan import preflight_woocommerce_plan
from cetech_commerce_bridge.woocommerce.sender import PRODUCT, VARIATION

PROFILE = "PIM WooCommerce Publication Profile"
MODEL = "PIM Product Model"
LISTING = "PIM Listing"
SKU = "PIM SKU"
OFFER = "PIM Sellable Offer"
SENDERS = frozenset({"PIM Manager", "System Manager"})


@frappe.whitelist(methods=["POST"])
def send_to_store(profile_name):
	"""Put this profile's product on the send list. Returns what was listed."""
	if frappe.session.user != "Administrator" and not SENDERS.intersection(frappe.get_roles()):
		frappe.throw(_("Only a PIM Manager may send a product to a store."), frappe.PermissionError)
	plan = preflight_woocommerce_plan(profile_name)
	if not plan.get("transportable"):
		frappe.throw(_why_not(plan), frappe.ValidationError, title=_("Not ready to send"))
	profile = frappe.get_doc(PROFILE, profile_name)
	instance = profile.external_instance
	common = {"profile": profile.name, "plan_hash": plan.get("provider_document_hash")}
	listed = []

	simple = plan.get("simple_product")
	if simple:
		subject = _product_subject(instance, simple["listing"], profile.product_model)
		listed.append(_list(instance, PRODUCT, subject, "product", simple["document"], common))

	parent = plan.get("variable_parent")
	if parent:
		model = parent.get("product_model_code") or profile.product_model
		main = (MODEL, model)
		listed.append(_list(instance, PRODUCT, main, "product", parent["document"], common))
		for variation in plan.get("variations") or []:
			subject = _variation_subject(instance, variation["listing"])
			waits = {"doctype": MODEL, "name": model, "entity_type": "product"}
			listed.append(
				_list(instance, VARIATION, subject, "variation", variation["document"], common, waits, parent)
			)

	return {
		"listed": len([row for row in listed if row["created"]]),
		"already": len([row for row in listed if not row["created"]]),
		"changes": [row["name"] for row in listed],
	}


def _list(instance, operation, subject, entity_type, document, common, waits=None, parent=None):
	doctype, name = subject
	title = document.get("name") or (parent or {}).get("document", {}).get("name") or name
	if operation == VARIATION:
		title = f"{title}: {document.get('description') or document.get('sku') or name}"
	payload = {**common, "document": document}
	if waits:
		payload["waits_for"] = waits
	return enqueue_change(
		external_instance=instance,
		operation=operation,
		business_key=f"{entity_type}:{doctype}:{name}",
		payload=payload,
		title=title,
		subject_doctype=doctype,
		subject_name=name,
		store_entity_type=entity_type,
	)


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


def _why_not(plan):
	reasons = [
		row.get("message") or row.get("code")
		for row in (plan.get("blocking_dependencies") or []) + (plan.get("unresolved_dependencies") or [])
		if row.get("message") or row.get("code")
	]
	if not reasons:
		reasons = [_("The plan cannot go as it is.")]
	return (
		_("This product cannot be sent yet:")
		+ "<br>"
		+ "<br>".join(frappe.utils.escape_html(r) for r in reasons)
	)
