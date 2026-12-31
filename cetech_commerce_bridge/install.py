# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Install-time set-up for the record types this app owns: indexes, and the starting language.

Roles and their rights come from CETECH PIM. This app adds only the roles a shop's own login has: two
to send requests (Trade Request Sender, Customer Request Sender) and one to read the company's
delivery days and times as worked out for that shop (Company Settings Reader). None of them may read
a record. Nothing here opens a connection or writes a PIM, ERPNext or store record.
"""

import frappe

BRIDGE_INDEXES = (
	(
		"PIM WooCommerce Publication Profile",
		("sales_surface", "product_model", "locale"),
		"pim_woo_profile_surface_model_locale",
		True,
	),
	(
		"PIM WooCommerce Publication Profile",
		("external_instance", "topology"),
		"pim_woo_profile_instance_topology",
	),
	("PIM WooCommerce Profile Listing", ("parent", "listing"), "pim_woo_profile_listing", True),
	# One record for each product at a shop, and for each thing the store app made there.
	(
		"Bridge Approved Product",
		("external_instance", "product_model"),
		"bridge_approved_product_at_store",
		True,
	),
	(
		"Bridge New Arrival",
		("external_instance", "store_entity_type", "external_id"),
		"bridge_new_arrival_at_store",
		True,
	),
	# The send list: what is due, and the changes to one thing at one store in order.
	("Bridge Outgoing Change", ("status", "next_attempt_after"), "bridge_change_due"),
	(
		"Bridge Outgoing Change",
		("external_instance", "operation", "business_key", "creation"),
		"bridge_change_scope",
	),
	# Where a product stands at a shop is read by its records: stock and prices fill the list all day.
	(
		"Bridge Outgoing Change",
		("external_instance", "subject_doctype", "subject_name"),
		"bridge_change_subject",
	),
	("Bridge Send Attempt", ("outgoing_change", "attempt_number"), "bridge_attempt_of_change"),
	# The incoming list: what is due, and the messages about one thing at one store in order.
	("Bridge Incoming Message", ("status", "next_attempt_after"), "bridge_message_due"),
	(
		"Bridge Incoming Message",
		("external_instance", "business_key", "occurred_on"),
		"bridge_message_scope",
	),
	("Bridge Handling Attempt", ("incoming_message", "attempt_number"), "bridge_handling_of_message"),
	# One ERPNext Customer for one customer number of one store, for trade prices too.
	(
		"Bridge Trade Customer",
		("external_instance", "medusa_customer_id"),
		"bridge_trade_customer_number",
		True,
	),
	# One ERPNext Customer for one customer number of one store.
	(
		"Bridge Store Customer",
		("external_instance", "store_customer_id"),
		"bridge_store_customer_number",
		True,
	),
)


def after_install():
	ensure_bridge_setup()


def after_migrate():
	ensure_bridge_setup()


def ensure_bridge_setup():
	from cetech_commerce_bridge import customer_requests
	from cetech_commerce_bridge.company_settings import for_shops
	from cetech_commerce_bridge.trade_requests import ensure_role

	ensure_indexes()
	ensure_role()
	customer_requests.ensure_role()
	for_shops.ensure_role()
	ensure_locale_default()
	ensure_alerts_default()


def ensure_alerts_default():
	"""Alerts start switched on, as the Alerts page says.

	A page of settings takes its starting values only when someone first saves it. The hourly
	round saves its counts there before anyone has, and the switch then read as off. So the
	switch is written here when it has never been written. A switch a person turned off stays off.
	"""
	if not frappe.db.exists("DocType", "Bridge Alerts"):
		return
	if frappe.db.sql("select 1 from `tabSingles` where doctype = 'Bridge Alerts' and field = 'alerts_on'"):
		return
	frappe.db.set_single_value("Bridge Alerts", "alerts_on", 1)


LOCALE_FIELDS = (
	("PIM WooCommerce Publication Profile", "locale"),
	("Bridge Product Feed", "language"),
)


def ensure_locale_default(doc=None, method=None):
	"""A new profile starts in the catalogue's main language.

	Frappe fills an empty Link to Language on a new form with the language of the person's
	own screen (`en`), which is not the catalogue's (`en-GH`). A profile left that way matches
	none of the product's listings. CETECH PIM keeps a default on its own language boxes for
	the same reason (`cetech_pim.services.locales.ensure_locale_defaults`); this does the same
	for the box this app owns, with the same Primary Locale from PIM Settings. A language the
	person chooses is kept.

	Safe to run again. Called at install, at migrate, and when PIM Settings is saved.
	"""
	from cetech_pim.api import primary_locale

	if not frappe.db.exists("DocType", "PIM Settings"):
		return
	primary = primary_locale()
	for doctype, fieldname in LOCALE_FIELDS:
		if not frappe.db.exists("DocType", doctype):
			continue
		current = frappe.db.get_value(
			"Property Setter",
			{"doc_type": doctype, "field_name": fieldname, "property": "default"},
			"value",
		)
		if current == primary:
			continue
		frappe.make_property_setter(
			{
				"doctype": doctype,
				"doctype_or_field": "DocField",
				"fieldname": fieldname,
				"property": "default",
				"value": primary,
				"property_type": "Text",
			},
			validate_fields_for_doctype=False,
		)
		frappe.clear_cache(doctype=doctype)


def ensure_indexes():
	"""Create each index that is missing. Safe to run again.

	A site that had these record types inside CETECH PIM (up to 0.13) already has the indexes
	under the same names, and nothing is done.
	"""
	from cetech_pim.api import index_exists as _index_exists
	from cetech_pim.api import table_exists as _table_exists

	for spec in BRIDGE_INDEXES:
		doctype, columns, index_name = spec[0], spec[1], spec[2]
		unique = bool(spec[3]) if len(spec) > 3 else False
		table = f"tab{doctype}"
		if not _table_exists(table) or _index_exists(table, index_name):
			continue
		column_sql = ", ".join(f"`{column}`" for column in columns)
		uniqueness = "UNIQUE " if unique else ""
		# DDL implicitly commits. This runs from install and migrate, not from document saves.
		frappe.db.commit()
		frappe.db.sql(f"ALTER TABLE `{table}` ADD {uniqueness}INDEX `{index_name}` ({column_sql})")
