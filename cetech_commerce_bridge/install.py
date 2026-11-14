# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Install-time indexes for the record types this app owns.

Roles and their rights come from CETECH PIM: this app adds no role. Nothing here opens a
connection or writes a PIM, ERPNext or store record.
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
	# The send list: what is due, and the changes to one thing at one store in order.
	("Bridge Outgoing Change", ("status", "next_attempt_after"), "bridge_change_due"),
	(
		"Bridge Outgoing Change",
		("external_instance", "operation", "business_key", "creation"),
		"bridge_change_scope",
	),
	("Bridge Send Attempt", ("outgoing_change", "attempt_number"), "bridge_attempt_of_change"),
)


def after_install():
	ensure_bridge_setup()


def after_migrate():
	ensure_bridge_setup()


def ensure_bridge_setup():
	ensure_indexes()


def ensure_indexes():
	"""Create each index that is missing. Safe to run again.

	A site that had these record types inside CETECH PIM (up to 0.13) already has the indexes
	under the same names, and nothing is done.
	"""
	from cetech_pim.install import _index_exists, _table_exists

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
