# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Exact to the pesewa between own companies (internal_rounding.py, Frank 21 Dec 2026)."""

import frappe
from cetech_pim.tests.base import PIMTestCase

from cetech_commerce_bridge import hooks
from cetech_commerce_bridge.internal_rounding import FIELD, exact_between_own_companies
from cetech_commerce_bridge.tests import erp

HOOK = "cetech_commerce_bridge.internal_rounding.exact_between_own_companies"


class TestExactBetweenOwnCompanies(PIMTestCase):
	def setUp(self):
		super().setUp()
		erp.selling_setup()
		self.customer = self._party("Customer", "_Rounding Shop", "is_internal_customer")
		self.outside_customer = self._party("Customer", "_Rounding Walk-in", None)
		self.supplier = self._party("Supplier", "_Rounding Business", "is_internal_supplier")
		self.outside_supplier = self._party("Supplier", "_Rounding Wholesaler", None)

	def _party(self, doctype, name, flag):
		if not frappe.db.exists(doctype, name):
			values = {"doctype": doctype, frappe.scrub(doctype) + "_name": name}
			if doctype == "Customer":
				values.update(customer_group="_Bridge Customers", territory="_Bridge Territory")
			else:
				group = frappe.get_all("Supplier Group", {"is_group": 0}, pluck="name", limit=1)
				if not group:
					group = [
						frappe.get_doc(
							{
								"doctype": "Supplier Group",
								"supplier_group_name": "_Bridge Suppliers",
								"is_group": 0,
							}
						)
						.insert(ignore_permissions=True)
						.name
					]
				values["supplier_group"] = group[0]
			frappe.get_doc(values).insert(ignore_permissions=True)
		if flag:
			# Only the flag matters here; ERPNext's own checks of an internal party are not under test.
			frappe.db.set_value(doctype, name, {flag: 1, "represents_company": erp.test_company()})
		frappe.clear_document_cache(doctype, name)
		return name

	def _doc(self, doctype, party_field, party):
		return frappe.get_doc({"doctype": doctype, party_field: party})

	def test_the_hooks_are_registered_before_validate(self):
		for doctype in ("Sales Invoice", "Sales Order", "Purchase Invoice", "Purchase Order"):
			self.assertEqual(hooks.doc_events[doctype]["before_validate"], HOOK, doctype)

	def test_documents_between_own_companies_are_not_rounded(self):
		for doctype, field, party in (
			("Sales Invoice", "customer", self.customer),
			("Sales Order", "customer", self.customer),
			("Purchase Invoice", "supplier", self.supplier),
			("Purchase Order", "supplier", self.supplier),
		):
			doc = self._doc(doctype, field, party)
			exact_between_own_companies(doc)
			self.assertEqual(doc.get(FIELD), 1, doctype)

	def test_customers_and_outside_suppliers_keep_rounding(self):
		for doctype, field, party in (
			("Sales Invoice", "customer", self.outside_customer),
			("Sales Order", "customer", self.outside_customer),
			("Purchase Invoice", "supplier", self.outside_supplier),
			("Purchase Order", "supplier", self.outside_supplier),
		):
			doc = self._doc(doctype, field, party)
			exact_between_own_companies(doc)
			self.assertFalse(doc.get(FIELD), doctype)

	def test_a_submitted_document_and_one_without_a_party_are_left(self):
		doc = self._doc("Sales Invoice", "customer", self.customer)
		doc.docstatus = 1
		exact_between_own_companies(doc)
		self.assertFalse(doc.get(FIELD))
		empty = self._doc("Sales Invoice", "customer", None)
		exact_between_own_companies(empty)
		self.assertFalse(empty.get(FIELD))
