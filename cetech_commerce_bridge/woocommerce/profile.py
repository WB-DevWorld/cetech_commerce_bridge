# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""WooCommerce publication profile rules.

Topology is provider configuration. It is not copied onto the product, SKU,
offer, or listing. Unconfigured stays unconfigured until someone chooses it.
"""

import frappe
from frappe import _

TOPOLOGIES = ("Unconfigured", "Simple", "Variable")


def validate_woocommerce_profile(doc):
	if doc.topology not in TOPOLOGIES:
		frappe.throw(_("Topology must be Unconfigured, Simple, or Variable."), frappe.ValidationError)
	if not doc.external_instance or not frappe.db.exists("PIM External Instance", doc.external_instance):
		frappe.throw(_("External Instance is required."), frappe.ValidationError)
	if not doc.sales_surface or not frappe.db.exists("PIM Sales Surface", doc.sales_surface):
		frappe.throw(_("Sales Surface is required."), frappe.ValidationError)
	surface_instance = frappe.db.get_value("PIM Sales Surface", doc.sales_surface, "external_instance")
	if surface_instance != doc.external_instance:
		frappe.throw(_("Sales Surface does not belong to that External Instance."), frappe.ValidationError)
	if not doc.product_model or not frappe.db.exists("PIM Product Model", doc.product_model):
		frappe.throw(_("Product Model is required."), frappe.ValidationError)
	if not doc.locale:
		frappe.throw(_("Locale is required."), frappe.ValidationError)
	listings = []
	for row in doc.participating_listings or []:
		if not row.listing:
			frappe.throw(_("Participating listing is required."), frappe.ValidationError)
		if row.listing in listings:
			frappe.throw(
				_("Listing {0} is already on this profile.").format(row.listing), frappe.ValidationError
			)
		_assert_listing_matches(doc, row.listing)
		listings.append(row.listing)
	if doc.topology == "Simple" and len(listings) != 1:
		frappe.throw(
			_("A Simple product has exactly one listing. Remove the others, or choose Variable."),
			frappe.ValidationError,
		)
	if doc.topology == "Variable" and len(listings) < 2:
		frappe.throw(
			_("A Variable product needs at least two listings. Add another, or choose Simple."),
			frappe.ValidationError,
		)
	_reject_duplicate_profile(doc)


def _assert_listing_matches(doc, listing_name):
	row = frappe.db.get_value(
		"PIM Listing",
		listing_name,
		["sales_surface", "locale", "product_model"],
		as_dict=True,
	)
	if not row:
		frappe.throw(_("Listing {0} does not exist.").format(listing_name), frappe.ValidationError)
	if (
		row.sales_surface != doc.sales_surface
		or row.locale != doc.locale
		or row.product_model != doc.product_model
	):
		frappe.throw(
			_("Listing {0} is not this product on this surface and locale.").format(listing_name),
			frappe.ValidationError,
		)


def _reject_duplicate_profile(doc):
	existing = frappe.db.get_value(
		"PIM WooCommerce Publication Profile",
		{
			"sales_surface": doc.sales_surface,
			"product_model": doc.product_model,
			"locale": doc.locale,
		},
		"name",
	)
	if existing and existing != doc.name:
		frappe.throw(
			_("This product already has a WooCommerce profile for that surface and locale."),
			frappe.ValidationError,
		)
