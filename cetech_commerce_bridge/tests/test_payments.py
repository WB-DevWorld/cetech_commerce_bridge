# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Draft Payment Entries for paid store orders, and the cost centre on the draft Sales Orders.

No store is reached and no real order is read: the orders here are made up for the test. Nothing is
submitted by the store app: each Payment Entry it makes stays a draft.
"""

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge import hooks
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import as_user
from cetech_commerce_bridge.tests.test_orders import CONNECTION, OrdersCase, order
from cetech_commerce_bridge.woocommerce.orders import MADE, ORDER, make_sales_order


def cash_account():
	return frappe.db.get_value(
		"Account", {"company": erp.test_company(), "account_type": "Cash", "is_group": 0}, "name"
	)


def cost_center(group=False):
	return frappe.db.get_value(
		"Cost Center", {"company": erp.test_company(), "is_group": 1 if group else 0}, "name"
	)


class PaymentsCase(OrdersCase):
	def switch_on(self, *methods):
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.make_payment_entries = 1
		connection.set("payment_accounts", [])
		for method in methods or ("paystack",):
			connection.append("payment_accounts", {"payment_method": method, "account": cash_account()})
		connection.save(ignore_permissions=True)
		return connection

	def submitted(self, number, **extra):
		self.read(order(number, **{"payment_method": "paystack", **extra}))
		name = f"{self.store}-o-{number}"
		self.assertEqual(make_sales_order(name), MADE)
		sales_order = frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, name, "sales_order"))
		sales_order.submit()
		return sales_order, frappe.get_doc(ORDER, name)

	def notes(self, sales_order):
		return " ".join(
			frappe.get_all(
				"Comment",
				filters={"reference_doctype": "Sales Order", "reference_name": sales_order.name},
				pluck="content",
			)
		)


class TestDraftPaymentEntries(PaymentsCase):
	def test_none_is_made_while_the_switch_is_off(self):
		sales_order, kept = self.submitted(5101)
		self.assertEqual(sales_order.docstatus, 1)
		self.assertIsNone(kept.payment_entry)
		self.assertFalse(frappe.db.exists("Payment Entry Reference", {"reference_name": sales_order.name}))

	def test_a_paid_order_gets_a_draft_for_what_the_store_was_paid(self):
		self.switch_on()
		sales_order, kept = self.submitted(5102)
		self.assertTrue(kept.payment_entry)
		entry = frappe.get_doc("Payment Entry", kept.payment_entry)
		self.assertEqual(entry.docstatus, 0)
		self.assertEqual(
			(entry.payment_type, entry.party_type, entry.party), ("Receive", "Customer", sales_order.customer)
		)
		self.assertEqual((entry.paid_to, entry.paid_amount), (cash_account(), 250))
		self.assertEqual(entry.reference_no, "T5102")
		self.assertEqual(str(entry.reference_date), "2026-11-20")
		self.assertEqual(
			[(row.reference_doctype, row.reference_name, row.allocated_amount) for row in entry.references],
			[("Sales Order", sales_order.name, 250)],
		)
		self.assertIn(kept.payment_entry, self.notes(sales_order))

	def test_whoever_submits_the_order_needs_no_right_to_payments(self):
		"""ERPNext gives sales roles no right to Payment Entries, and refused the draft (31 Dec 2026)."""
		self.switch_on()
		self.read(order(5120, payment_method="paystack"))
		name = f"{self.store}-o-5120"
		self.assertEqual(make_sales_order(name), MADE)
		seller = make_user("payments.seller@example.test", "Sales User")
		sales_order = frappe.db.get_value(ORDER, name, "sales_order")
		as_user(seller, lambda: frappe.get_doc("Sales Order", sales_order).submit())
		self.assertEqual(frappe.session.user, "Administrator")
		entry = frappe.get_doc("Payment Entry", frappe.db.get_value(ORDER, name, "payment_entry"))
		self.assertEqual((entry.docstatus, entry.paid_amount), (0, 250))
		self.assertFalse(as_user(seller, frappe.has_permission, "Payment Entry", "read"))

	def test_the_method_is_matched_by_its_title_too_capitals_not_counted(self):
		self.switch_on("PAYSTACK")
		_sales_order, kept = self.submitted(5103)
		self.assertTrue(kept.payment_entry)

	def test_a_method_with_no_account_gets_none_and_a_note_says_why(self):
		self.switch_on("bank transfer")
		sales_order, kept = self.submitted(5104)
		self.assertEqual(sales_order.docstatus, 1)
		self.assertIsNone(kept.payment_entry)
		self.assertIn("no account is chosen", self.notes(sales_order))

	def test_an_order_not_paid_online_gets_none(self):
		self.switch_on("cod")
		sales_order, kept = self.submitted(
			5105,
			date_paid_gmt=None,
			transaction_id="",
			payment_method="cod",
			payment_method_title="Cash on delivery",
		)
		self.assertEqual(sales_order.docstatus, 1)
		self.assertIsNone(kept.payment_entry)
		self.assertIn("no date it was paid", self.notes(sales_order))

	def test_a_draft_it_made_can_be_deleted_and_its_store_order_forgets_it(self):
		self.switch_on()
		_sales_order, kept = self.submitted(5106)
		frappe.delete_doc("Payment Entry", kept.payment_entry)
		self.assertIsNone(frappe.db.get_value(ORDER, kept.name, "payment_entry"))

	def test_the_hooks_are_registered(self):
		self.assertIn(
			"cetech_commerce_bridge.payments.on_sales_order_submit",
			hooks.doc_events["Sales Order"]["on_submit"],
		)
		self.assertIn(
			"cetech_commerce_bridge.woocommerce.stock.on_selling_document",
			hooks.doc_events["Sales Order"]["on_submit"],
		)


class TestPaymentAccountsOnTheConnection(PaymentsCase):
	def test_the_switch_needs_a_method(self):
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.make_payment_entries = 1
		with self.assertRaises(frappe.ValidationError):
			connection.save(ignore_permissions=True)

	def test_a_method_listed_twice_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.switch_on("paystack", "Paystack")

	def test_an_account_that_is_not_bank_or_cash_is_refused(self):
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.make_payment_entries = 1
		connection.append(
			"payment_accounts",
			{"payment_method": "paystack", "account": erp.account("Bridge Delivery Income", "Chargeable")},
		)
		with self.assertRaises(frappe.ValidationError):
			connection.save(ignore_permissions=True)


class TestCostCenterOnOrders(PaymentsCase):
	def test_the_cost_centre_goes_on_the_order_its_lines_and_its_rows(self):
		centre = cost_center()
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.order_cost_center = centre
		connection.delivery_account = erp.account("Bridge Delivery Income", "Chargeable")
		connection.save(ignore_permissions=True)
		self.read(order(5201, total="270.00", shipping_total="20.00"))
		self.assertEqual(make_sales_order(f"{self.store}-o-5201"), MADE)
		sales_order = frappe.get_doc(
			"Sales Order", frappe.db.get_value(ORDER, f"{self.store}-o-5201", "sales_order")
		)
		self.assertEqual(sales_order.cost_center, centre)
		self.assertEqual({row.cost_center for row in sales_order.items}, {centre})
		self.assertTrue(sales_order.taxes)
		self.assertEqual({row.cost_center for row in sales_order.taxes}, {centre})

	def test_a_group_cost_centre_is_refused(self):
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.order_cost_center = cost_center(group=True)
		with self.assertRaises(frappe.ValidationError):
			connection.save(ignore_permissions=True)
