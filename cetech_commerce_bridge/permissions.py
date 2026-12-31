# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Who sees the Commerce Bridge on the apps screen."""

import frappe

PROFILE = "PIM WooCommerce Publication Profile"

# Every record type the app's menu leads to (the shipped Sidebar, `commerce_bridge/sidebar/`).
# Whoever may read one of them is shown the tile: the menu and the overview then show each person
# only what they may open (Frappe drops the rest). A Sales User sees Store Orders and Store
# Customers; a Sales Manager also Markets and Store Price Lines. Stock and buying staff have the tile
# for Customer Requests, which they write down and buy for (customer_requests.py), and see those only;
# a Stock User also the orders to pack and to hand over, from ERPNext's own documents (guided/orders.py).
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
	"Bridge Approved Product",
	"Bridge New Arrival",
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
	return (
		any(frappe.has_permission(doctype, "read") for doctype in MENU_RECORD_TYPES)
		or books_shop_payments()
		or books_suppliers_bills()
		or books_customers_invoices()
	)


def books_shop_payments() -> bool:
	"""Accounts, where a shop's connection makes draft Payment Entries (the box Make Payment Entries,
	ADR-0010): they check and book those drafts from Orders and Shops (guided/orders.py)."""
	return bool(
		frappe.has_permission("Payment Entry", "submit")
		and frappe.db.exists("Bridge Store Connection", {"make_payment_entries": 1})
	)


def books_suppliers_bills() -> bool:
	"""Accounts, for the last part of buying: a delivery without a bill, and a bill that is not paid, stand
	on Orders and Shops for whoever ERPNext lets book them (guided/bills.py, 27 Dec 2026)."""
	return bool(frappe.has_permission("Purchase Invoice", "submit"))


def books_customers_invoices() -> bool:
	"""Accounts, for the last part of a shop's order: its customer's invoice stands on Orders and Shops for
	whoever ERPNext lets write it (guided/invoices.py, 27 Dec 2026). A cashier writes invoices at the till only."""
	from cetech_commerce_bridge.guided import invoices

	return bool(invoices.writes() and frappe.db.exists("Bridge Store Order", {"sales_order": ["is", "set"]}))
