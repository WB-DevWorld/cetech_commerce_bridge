# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""ERPNext records the store app's tests need: a company of their own, warehouses, stock levels.

GitHub's test site has ERPNext installed but not set up (no company), so the tests always make
their own and never lean on what a laptop site happens to have.
"""

import frappe
from frappe.utils import add_days, getdate, nowdate

COMPANY = "_Bridge Test Company"
ABBR = "BTC"


def test_company():
	"""The tests' own company, with its chart of accounts and warehouses."""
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
	today = getdate(nowdate())
	if frappe.db.sql(
		"select name from `tabFiscal Year` where year_start_date <= %s and year_end_date >= %s",
		(today, today),
	):
		return
	start = getdate(f"{today.year}-01-01")
	frappe.get_doc(
		{
			"doctype": "Fiscal Year",
			"year": f"Bridge {today.year}",
			"year_start_date": start,
			"year_end_date": add_days(getdate(f"{today.year + 1}-01-01"), -1),
		}
	).insert(ignore_permissions=True)
