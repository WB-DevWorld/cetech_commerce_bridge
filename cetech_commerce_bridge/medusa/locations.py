# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Which ERPNext company, warehouse and cost centre each Medusa stock location stands for.

Read from the location's own metadata at Medusa, where the shop's administrator keeps it (the
owner's decision of 14 Dec 2026):

- ``erpnext_company``: the ERPNext Company that sells from this location;
- ``erpnext_warehouse``: the ERPNext Warehouse whose stock the location shows, and that an
  order's lines are taken from;
- ``erpnext_cost_center``: the Cost Center put on an order's lines;
- optional ``erpnext_tax_account`` and ``erpnext_delivery_account``: the accounts for the tax and
  delivery charges of that company's draft Sales Orders. Without them, the Store Connection's
  own accounts are used, when they belong to that company.

A location is used only when its warehouse and its cost centre exist in ERPNext and belong to
its company. Any other location is left aside, and the reason is said.
"""

import frappe
from frappe import _

KEYS = {
	"company": "erpnext_company",
	"warehouse": "erpnext_warehouse",
	"cost_center": "erpnext_cost_center",
	"tax_account": "erpnext_tax_account",
	"delivery_account": "erpnext_delivery_account",
}


def location_map(client):
	"""``{location id: frappe._dict(name, company, warehouse, cost_center, ..., problem)}``.

	``problem`` is None for a location that may be used, else why not, in words.
	"""
	found = {}
	for location in client.stock_locations():
		found[location.get("id")] = describe(location)
	return found


def describe(location):
	"""What one Medusa stock location stands for in ERPNext, and whether it may be used."""
	metadata = location.get("metadata") or {}
	values = frappe._dict(
		{field: str(metadata.get(key) or "").strip() or None for field, key in KEYS.items()}
	)
	values.company_key = str(metadata.get("company") or "").strip().lower() or None
	values.id = location.get("id")
	values.name = location.get("name") or location.get("id")
	values.problem = _problem(values)
	return values


def _problem(values):
	if not values.company or not values.warehouse:
		return _(
			"The Medusa stock location {0} does not name an ERPNext company and warehouse in its metadata (erpnext_company, erpnext_warehouse). The shop's administrator adds them at Medusa."
		).format(values.name)
	if not frappe.db.exists("Company", values.company):
		return _("The Medusa stock location {0} names the company {1}, which ERPNext does not have.").format(
			values.name, values.company
		)
	if frappe.db.get_value("Warehouse", values.warehouse, "company") != values.company:
		return _(
			"The Medusa stock location {0} names the warehouse {1}, which is not a warehouse of {2} in ERPNext."
		).format(values.name, values.warehouse, values.company)
	if (
		values.cost_center
		and frappe.db.get_value("Cost Center", values.cost_center, "company") != values.company
	):
		return _(
			"The Medusa stock location {0} names the cost centre {1}, which is not a cost centre of {2} in ERPNext."
		).format(values.name, values.cost_center, values.company)
	for field in ("tax_account", "delivery_account"):
		account = values.get(field)
		if account and frappe.db.get_value("Account", account, "company") != values.company:
			return _(
				"The Medusa stock location {0} names the account {1}, which is not an account of {2} in ERPNext."
			).format(values.name, account, values.company)
	return None
