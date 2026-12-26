# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Who sees the Commerce Bridge on the apps screen."""

import frappe

PROFILE = "PIM WooCommerce Publication Profile"

# Every record type the app's menu leads to (the shipped Sidebar, `commerce_bridge/sidebar/`).
# Whoever may read one of them is shown the tile: the menu and the overview then show each person
# only what they may open (Frappe drops the rest). A Sales User sees Store Orders and Store
# Customers; a Sales Manager also Markets and Store Price Lines. Stock and buying staff have the tile
# for Customer Requests, which they write down and buy for (customer_requests.py), and see those only.
MENU_RECORD_TYPES = (
	"Bridge Store Connection",
	"Bridge Market",
	"Sales Region",
	"Bridge Outgoing Change",
	"Bridge Send Attempt",
	"Bridge Incoming Message",
	"Bridge Handling Attempt",
	"Bridge Store Order",
	"Bridge Store Customer",
	"Bridge Customer Request",
	"Bridge Store Product",
	"Bridge Import Run",
	"Bridge Map Line",
	"Bridge Intake Batch",
	"Bridge Take-In Run",
	"Bridge Intake Exception",
	"Bridge Difference",
	"Bridge Alerts",
	"Bridge Store Price Line",
	PROFILE,
	"PIM WooCommerce Plan Snapshot",
	"Bridge Product Feed",
	"Bridge Picture Copy",
	"Bridge Picture Store",
)


def has_app_permission() -> bool:
	"""A desk user who may read anything the app's menu leads to. Nobody else is shown the tile."""
	user = frappe.session.user
	if not user or user == "Guest":
		return False
	if frappe.get_cached_value("User", user, "user_type") != "System User":
		return False
	return any(frappe.has_permission(doctype, "read") for doctype in MENU_RECORD_TYPES)
