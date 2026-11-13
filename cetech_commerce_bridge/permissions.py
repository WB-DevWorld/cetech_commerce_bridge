# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Who sees the Commerce Bridge on the apps screen."""

import frappe

PROFILE = "PIM WooCommerce Publication Profile"


def has_app_permission() -> bool:
	"""A desk user who may read store plan profiles. Nobody else is shown the tile."""
	user = frappe.session.user
	if not user or user == "Guest":
		return False
	if frappe.get_cached_value("User", user, "user_type") != "System User":
		return False
	return bool(frappe.has_permission(PROFILE, "read"))
