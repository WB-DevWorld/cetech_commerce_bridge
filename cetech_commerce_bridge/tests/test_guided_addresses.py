# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Whether ERPNext would refuse a login for an address (guided/addresses.py).

ERPNext reads a customer's or supplier's addresses with the rights of whoever is signed in each time
it makes, saves or submits their document. These tests make real Addresses and ask as two logins
whose rights do not depend on how a site set up its stock staff: a Sales User, who reads addresses
in ERPNext's own rules, and a PIM Manager, a role of the PIM that has no right on Address.
"""

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge.guided import addresses
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_customer_requests import as_user
from cetech_commerce_bridge.tests.test_guided_requests import supplier

CUSTOMER = "_Bridge Address Customer"


def address(title, party_type, party, **more):
	doc = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": title,
			"address_type": "Billing",
			"address_line1": "1 Made-up Road",
			"city": "Accra",
			"country": "Ghana",
			"links": [{"link_doctype": party_type, "link_name": party}],
			**more,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


class TestWhoseAddressErpnextWouldRefuse(PIMTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.reads = make_user("address.sales@example.test", "Sales User")
		self.closed_to = make_user("address.pim@example.test", "PIM Manager")
		if not frappe.db.exists("Customer", CUSTOMER):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUSTOMER, "customer_type": "Individual"}
			).insert(ignore_permissions=True)

	def test_a_party_without_an_address_closes_nothing(self):
		for user in (self.reads, self.closed_to):
			self.assertEqual(as_user(user, addresses.closed, "Customer", CUSTOMER), [], user.name)
		self.assertEqual(as_user(self.closed_to, addresses.closed, "Customer", None), [])
		self.assertEqual(as_user(self.closed_to, addresses.of_selling, None), [])
		self.assertEqual(as_user(self.closed_to, addresses.of_buying, "Purchase Order", None), [])
		self.assertEqual(as_user(self.closed_to, addresses.of_buying, "Purchase Order", "PUR-NOT-THERE"), [])

	def test_the_partys_own_addresses_count_where_the_document_names_none(self):
		billing = address("Bills", "Customer", CUSTOMER, is_primary_address=1)
		shipping = address("Ships", "Customer", CUSTOMER, address_type="Shipping", is_shipping_address=1)
		self.assertEqual(as_user(self.reads, addresses.closed, "Customer", CUSTOMER), [])
		self.assertEqual(as_user(self.closed_to, addresses.closed, "Customer", CUSTOMER), [billing, shipping])
		# The same through a Sales Order's own fields, empty here.
		order = frappe._dict(customer=CUSTOMER, customer_address=None, shipping_address_name=None)
		self.assertEqual(as_user(self.closed_to, addresses.of_selling, order), [billing, shipping])
		self.assertEqual(as_user(self.reads, addresses.of_selling, order), [])

	def test_an_address_the_document_names_counts_in_place_of_the_partys_own(self):
		address("Bills", "Customer", CUSTOMER, is_primary_address=1)
		named = address("Named", "Customer", CUSTOMER)
		order = frappe._dict(customer=CUSTOMER, customer_address=named, shipping_address_name=named)
		self.assertEqual(as_user(self.closed_to, addresses.of_selling, order), [named])
		# A name that is no Address any more is nobody's refusal.
		gone = frappe._dict(
			customer=CUSTOMER, customer_address="NOT-THERE", shipping_address_name="NOT-THERE"
		)
		self.assertEqual(as_user(self.closed_to, addresses.of_selling, gone), [])

	def test_a_purchase_order_is_asked_by_its_suppliers_addresses(self):
		name = supplier()
		billing = address("Supplier bills", "Supplier", name, is_primary_address=1)
		order = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"supplier": name,
				"company": erp.COMPANY,
				"schedule_date": frappe.utils.nowdate(),
				"supplier_address": billing,
			}
		)
		order.flags.ignore_mandatory = True
		order.flags.ignore_validate = True
		order.insert(ignore_permissions=True)
		self.assertEqual(
			as_user(self.closed_to, addresses.of_buying, "Purchase Order", order.name), [billing]
		)
		buyer = make_user("address.buyer@example.test", "Purchase User")
		self.assertEqual(as_user(buyer, addresses.of_buying, "Purchase Order", order.name), [])

	def test_the_words_name_who_does_it_and_never_tell_the_person_to_press(self):
		for words, role in (
			(addresses.delivery_note_words(), "Sales User"),
			(addresses.purchase_receipt_words(), "Purchase User"),
		):
			self.assertTrue(words.startswith(f"Someone with the {role} role"), words)
			self.assertIn("A System Manager can let your role read addresses.", words)
			self.assertNotIn("press", words.lower())
