# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""ERPNext records the store app's tests need: a company of their own, warehouses, stock levels.

GitHub's test site has ERPNext installed but not set up (no company), so the tests always make
their own and never lean on what a laptop site happens to have.
"""

import frappe
from frappe.utils import getdate, nowdate

from cetech_commerce_bridge.markets import inside_price_templates

COMPANY = "_Bridge Test Company"
ABBR = "BTC"
# The year in which the tests' made-up orders are placed.
MADE_UP_YEAR = 2026


def test_company():
	"""The tests' own company, with its chart of accounts and warehouses."""
	if not frappe.db.exists("Warehouse Type", "Transit"):
		# A site with ERPNext installed but never set up (GitHub's test site): the basic records
		# ERPNext's setup wizard makes (warehouse types, customer groups, territories, price lists).
		from erpnext.setup.setup_wizard.operations.install_fixtures import install

		install("Ghana" if frappe.db.exists("Country", "Ghana") else None)
	if not frappe.db.exists("Company", COMPANY):
		currency = "GHS" if frappe.db.exists("Currency", "GHS") else "USD"
		frappe.db.set_value("Currency", currency, "enabled", 1)
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": COMPANY,
				"abbr": ABBR,
				"default_currency": currency,
				"country": "Ghana" if frappe.db.exists("Country", "Ghana") else None,
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)
	_fiscal_year()
	return COMPANY


def no_tax_inside_the_price():
	"""Switches off the tests' company's templates with the tax inside the price."""
	for template in inside_price_templates(COMPANY)[0]:
		frappe.db.set_value("Sales Taxes and Charges Template", template, "disabled", 1)


def leave_no_tax_behind(test_class):
	"""For a class that keeps such a template: one left on goes on the orders of every shop without a
	market (`markets.tax_template_of`), in every test after it."""

	def switch_off():
		no_tax_inside_the_price()
		frappe.db.commit()

	test_class.addClassCleanup(switch_off)


def warehouse(name):
	"""A warehouse of the tests' company."""
	company = test_company()
	full = f"{name} - {ABBR}"
	if not frappe.db.exists("Warehouse", full):
		frappe.get_doc({"doctype": "Warehouse", "warehouse_name": name, "company": company}).insert(
			ignore_permissions=True
		)
	return full


def stock(item, warehouse_name, actual, reserved=0):
	"""Set what ERPNext's Bin says for one item in one warehouse, as stock moves would."""
	from erpnext.stock.utils import get_or_make_bin

	bin_name = get_or_make_bin(item, warehouse_name)
	frappe.db.set_value("Bin", bin_name, {"actual_qty": actual, "reserved_qty": reserved})
	return bin_name


def _fiscal_year():
	"""Every year from that of the made-up orders to the running one. With the running year alone, each order
	of 2026 was refused from the first of January on, and GitHub's site is in a time zone where that day
	begins at 18:30 UTC of the day before."""
	for year in range(MADE_UP_YEAR, getdate(nowdate()).year + 1):
		first, last = getdate(f"{year}-01-01"), getdate(f"{year}-12-31")
		if frappe.db.exists("Fiscal Year", {"year_start_date": ["<=", first], "year_end_date": [">=", last]}):
			continue
		frappe.get_doc(
			{
				"doctype": "Fiscal Year",
				"year": f"Bridge {year}",
				"year_start_date": first,
				"year_end_date": last,
			}
		).insert(ignore_permissions=True)


PRICE_LIST = "_Bridge Test Selling"


def currency():
	"""The tests' company's currency."""
	return frappe.db.get_value("Company", test_company(), "default_currency")


def selling_setup():
	"""A selling price list, a customer group and a territory, as a site set up for selling has."""
	if not frappe.db.exists("Price List", PRICE_LIST):
		frappe.get_doc(
			{"doctype": "Price List", "price_list_name": PRICE_LIST, "selling": 1, "currency": currency()}
		).insert(ignore_permissions=True)
	for doctype, root, leaf, parent_field in (
		("Customer Group", "All Customer Groups", "_Bridge Customers", "parent_customer_group"),
		("Territory", "All Territories", "_Bridge Territory", "parent_territory"),
	):
		name_field = frappe.scrub(doctype) + "_name"
		if not frappe.db.exists(doctype, root):
			frappe.get_doc({"doctype": doctype, name_field: root, "is_group": 1}).insert(
				ignore_permissions=True
			)
		if not frappe.db.exists(doctype, leaf):
			frappe.get_doc({"doctype": doctype, name_field: leaf, "is_group": 0, parent_field: root}).insert(
				ignore_permissions=True
			)


def account(name, account_type):
	"""A ledger account of the tests' company for a charge: Chargeable (income) or Tax (liability)."""
	company = test_company()
	full = f"{name} - {ABBR}"
	if not frappe.db.exists("Account", full):
		root_type = "Liability" if account_type == "Tax" else "Income"
		parent = frappe.db.get_value(
			"Account",
			{"company": company, "is_group": 1, "root_type": root_type},
			"name",
			order_by="lft desc",
		)
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": name,
				"company": company,
				"parent_account": parent,
				"account_type": account_type,
				"is_group": 0,
			}
		).insert(ignore_permissions=True)
	return full
