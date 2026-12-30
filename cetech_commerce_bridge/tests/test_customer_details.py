# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What customers type at a checkout, and what ERPNext takes (28 Dec 2026): an order is never held up by it."""

import frappe

from cetech_commerce_bridge import customer_details
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.tests.test_medusa import OrderCase
from cetech_commerce_bridge.tests.test_orders import OrdersCase, order
from cetech_commerce_bridge.woocommerce import orders as woo_orders

TWO = "0244123456/0200123456"
MISTYPED = "Ama.@Example.com"


class TestCustomerDetails(OrdersCase):
	def test_phone_numbers(self):
		for typed, found in (
			("0244 123 456", ["0244 123 456"]),
			("+233 (0)24 412 3456", ["+233 (0)24 412 3456"]),
			("+233 (0) 24 412 34 56", ["+2330244123456"]),
			(TWO, ["0244123456", "0200123456"]),
			("0244 123 456 / 0200 123 456", ["0244 123 456", "0200 123 456"]),
			("+233 (0)24 412 3456, +233 (0)20 012 3456", ["+233 (0)24 412 3456", "+233 (0)20 012 3456"]),
			("0244123456 (WhatsApp)", ["0244123456"]),
			("0244123456/0244123456", ["0244123456"]),
			("024,412,3456", ["024 412 3456"]),
			("N/A", []),
			("", []),
			(None, []),
			("02441234560200123456", []),
		):
			with self.subTest(typed=typed):
				self.assertEqual(customer_details.phones(typed), found)
				for number in found:
					self.assertTrue(frappe.utils.validate_phone_number(number))

	def test_email_addresses(self):
		self.assertEqual(customer_details.email(" Ama@Example.com "), "ama@example.com")
		for typed in (MISTYPED, "ama..b@example.com", ".ama@example.com"):
			self.assertIsNone(customer_details.email(typed))
			self.assertEqual(customer_details.email_as_typed(typed), typed)
		self.assertIsNone(customer_details.email_as_typed("ama@example.com"))
		self.assertIsNone(customer_details.email_as_typed(None))

	def test_names(self):
		self.assertEqual(customer_details.name("Kofi <3  Mensah"), "Kofi 3 Mensah")
		self.assertIsNone(customer_details.name(" <> "))
		long = customer_details.contact("C" * 90, ("Nana " * 40, "Mensah"), None, None)
		self.assertLessEqual(len(long["first_name"]), customer_details.PERSON_NAME)
		self.assertNotIn("phone_nos", long)


class TestAtWooCommerce(OrdersCase):
	def made(self, number, **billing):
		record = order(number)
		record["billing"].update(
			email=f"c{number}@example.com", address_1="Osu 4", city="Accra", country="GH"
		)
		record["billing"].update(billing)
		self.assertEqual(self.read(record)["new"], 1)
		state = woo_orders.make_sales_order(f"{self.store}-o-{number}")
		self.assertEqual(state, woo_orders.MADE, self.state(number).problem)
		return frappe.get_doc("Sales Order", self.state(number).sales_order)

	def numbers(self, customer):
		contact = frappe.db.get_value(
			"Dynamic Link", {"link_name": customer, "parenttype": "Contact"}, "parent"
		)
		return [row.phone for row in frappe.get_doc("Contact", contact).phone_nos]

	def test_two_phone_numbers_in_one_box(self):
		sales_order = self.made(8101, phone=TWO)
		self.assertEqual(self.numbers(sales_order.customer), ["0244123456", "0200123456"])
		self.assertEqual(frappe.db.get_value("Address", sales_order.customer_address, "phone"), "0244123456")
		# The store order keeps what the customer typed, for whoever rings.
		self.assertEqual(
			frappe.db.get_value(woo_orders.ORDER, {"sales_order": sales_order.name}, "customer_phone"), TWO
		)

	def test_a_mistyped_email_address_is_said_and_stops_nothing(self):
		sales_order = self.made(8102, email=MISTYPED)
		self.assertFalse(sales_order.contact_email)
		[said] = frappe.get_all(
			"Comment",
			filters={"reference_name": sales_order.name, "content": ("like", "%ask the customer%")},
			pluck="content",
		)
		self.assertIn(MISTYPED, said)

	def test_a_name_that_no_record_can_be_called_by(self):
		sales_order = self.made(8103, first_name="Kofi <3", last_name="Mensah")
		self.assertTrue(sales_order.customer.startswith("Kofi 3 Mensah"))
		self.made(8104, first_name="Nana " * 40, last_name="Mensah")
		self.made(8105, company="The very long name of a school " * 5, first_name="Esi" * 20)


class TestAtMedusa(OrderCase):
	def test_two_phone_numbers_and_a_mistyped_email_address(self):
		record = self.order(paint=False)
		record["email"] = MISTYPED
		record["shipping_address"] = {**(record.get("shipping_address") or {}), "phone": TWO}
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts("order_ONE")
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
		[part] = self.parts("order_ONE")
		customer = frappe.db.get_value("Sales Order", part.sales_order, "customer")
		self.assertTrue(frappe.db.exists("Contact Phone", {"phone": "0200123456"}))
		self.assertTrue(customer)
		self.assertTrue(
			frappe.db.exists(
				"Comment", {"reference_name": part.sales_order, "content": ("like", "%ask the customer%")}
			)
		)
