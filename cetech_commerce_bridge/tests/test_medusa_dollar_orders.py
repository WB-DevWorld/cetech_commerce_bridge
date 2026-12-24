# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order in dollars of the company that keeps its books in dollars (Frank, 24 Dec 2026: Intl Buyers
Company sells in US dollars, on the CETECH shop and on Matlao). It becomes a draft in dollars; one paid
in another currency than its own waits for a person. No store is reached."""

import frappe

from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa.quantity_prices import quantity_steps
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_markets import (
	SECOND_ABBR,
	second_company,
	second_currency,
	warehouse_of,
)
from cetech_commerce_bridge.tests.test_medusa import ORDER, OTHER, OrderCase
from cetech_commerce_bridge.tests.test_quantity_prices import pricing_rule

DOLLAR_LIST = "_Bridge Dollar Prices"


class TestDollarOrders(OrderCase):
	def setUp(self):
		super().setUp()
		self.company = second_company()
		self.currency = second_currency()
		self.warehouse = warehouse_of(self.company, SECOND_ABBR, "Medusa Dollars")
		location = next(row for row in self.medusa.locations if row["id"] == OTHER)
		location["metadata"].update(
			erpnext_company=self.company,
			erpnext_warehouse=self.warehouse,
			erpnext_cost_center=f"Main - {SECOND_ABBR}",
		)
		frappe.db.set_value("Price List", {"currency": self.currency, "selling": 1}, "enabled", 0)
		if not frappe.db.exists("Price List", DOLLAR_LIST):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": DOLLAR_LIST,
					"selling": 1,
					"currency": self.currency,
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Price List", DOLLAR_LIST, "enabled", 1)

	def dollar_order(self, paid_in=None, charge=None):
		record = self.order(paint=False)
		record["currency_code"] = self.currency.lower()
		record["items"][0].update(total=24, tax_total=0)
		record["shipping_methods"] = []
		self.medusa.reservations[-1]["location_id"] = OTHER
		if paid_in:
			record["payment_status"] = "captured"
			record["payment_collections"] = [
				{
					"id": "paycol_1",
					"payments": [
						{
							"id": "pay_1",
							"amount": 240 if paid_in != self.currency else 24,
							"currency_code": paid_in.lower(),
							"provider_id": "pp_matlao-paystack_paystack",
							"captured_at": "2026-12-14T09:05:00.000Z",
							"data": {
								"reference": "T-DOLLARS",
								**({"cetech_charge": charge} if charge else {}),
							},
						}
					],
				}
			]
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		return part, medusa_orders.make_sales_order(part.name)

	def test_it_becomes_a_draft_in_dollars_of_the_dollar_company(self):
		part, state = self.dollar_order(paid_in=self.currency)
		order = frappe.get_doc(ORDER, part.name)
		self.assertEqual(state, medusa_orders.MADE, order.problem)
		made = frappe.get_doc("Sales Order", order.sales_order)
		self.assertEqual(
			(made.docstatus, made.company, made.currency, made.conversion_rate, made.grand_total),
			(0, self.company, self.currency, 1, 24),
		)
		self.assertEqual((made.selling_price_list, made.items[0].rate), (DOLLAR_LIST, 12))
		self.assertEqual(made.items[0].warehouse, self.warehouse)

	def test_a_payment_in_another_currency_never_covers_it(self):
		part, state = self.dollar_order(paid_in=erp.currency())
		order = frappe.get_doc(ORDER, part.name)
		self.assertEqual(state, medusa_orders.NEEDS_A_PERSON)
		self.assertIn(f"captured its payment in {erp.currency()}", order.problem)
		self.assertFalse(order.date_paid)
		self.assertFalse(order.sales_order)

	def charge(self, amount="270.00"):
		return {
			"currency": erp.currency().lower(),
			"amount": amount,
			"rate": "11.25",
			"rate_date": "2026-12-14",
		}

	def account(self, title, currency):
		name = f"{title} - {SECOND_ABBR}"
		if not frappe.db.exists("Account", name):
			parent = frappe.db.get_value(
				"Account",
				{"company": self.company, "is_group": 1, "root_type": "Asset"},
				"name",
				order_by="lft desc",
			)
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": title,
					"company": self.company,
					"parent_account": parent,
					"account_type": "Bank",
					"account_currency": currency,
				}
			).insert(ignore_permissions=True)
		return name

	def booked(self, account, charge=None):
		"""The submitted order's draft Payment Entry, or the note that says why there is none."""
		connection = frappe.get_doc("Bridge Store Connection", self.connection)
		connection.make_payment_entries = 1
		connection.set("payment_accounts", [{"payment_method": "Paystack", "account": account}])
		connection.save(ignore_permissions=True)
		part, state = self.dollar_order(paid_in=self.currency, charge=charge)
		order = frappe.get_doc(ORDER, part.name)
		self.assertEqual(state, medusa_orders.MADE, order.problem)
		frappe.get_doc("Sales Order", order.sales_order).submit()
		entry = frappe.db.get_value(ORDER, part.name, "payment_entry")
		if entry:
			return frappe.get_doc("Payment Entry", entry)
		return " ".join(
			frappe.get_all("Comment", filters={"reference_name": order.sales_order}, pluck="content")
		)

	def test_charged_in_dollars_the_dollars_are_booked(self):
		entry = self.booked(self.account("Medusa Dollars Bank", self.currency))
		self.assertEqual((entry.docstatus, entry.paid_amount, entry.received_amount), (0, 24, 24))

	def test_charged_in_cedis_the_account_takes_the_cedis_and_the_order_its_dollars(self):
		account = self.account("Medusa Cedis Held", erp.currency())
		entry = self.booked(account, self.charge())
		self.assertEqual((entry.paid_to, entry.paid_to_account_currency), (account, erp.currency()))
		self.assertEqual((entry.paid_amount, entry.received_amount), (24, 270))
		self.assertEqual((entry.references[0].allocated_amount, entry.difference_amount), (24, 0))
		entry.submit()

	def test_charged_in_cedis_into_a_dollar_account_is_for_a_person(self):
		note = self.booked(self.account("Medusa Dollars Bank", self.currency), self.charge())
		self.assertIn(f"the card was charged in {erp.currency()}", note)

	def test_a_charge_that_is_not_the_order_at_its_rate_waits_for_a_person(self):
		part, state = self.dollar_order(paid_in=self.currency, charge=self.charge("24.00"))
		order = frappe.get_doc(ORDER, part.name)
		self.assertEqual(state, medusa_orders.NEEDS_A_PERSON)
		self.assertIn("comes to", order.problem)
		self.assertFalse(order.date_paid)

	def test_two_dollar_price_lists_are_for_a_person(self):
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": "_Bridge Dollar Prices 2",
				"selling": 1,
				"currency": self.currency,
			}
		).insert(ignore_permissions=True)
		part, state = self.dollar_order(paid_in=self.currency)
		self.assertEqual(state, medusa_orders.NEEDS_A_PERSON)
		self.assertIn("not exactly one", frappe.db.get_value(ORDER, part.name, "problem"))

	def test_quantity_prices_are_asked_for_each_seller_s_own_currency(self):
		pricing_rule(
			self.drill,
			10,
			0,
			"Rate",
			11,
			company=self.company,
			currency=self.currency,
			for_price_list=DOLLAR_LIST,
		)
		steps, left_out = quantity_steps(self.drill, 12, DOLLAR_LIST, self.currency, self.company)
		self.assertEqual(
			(left_out, [(step["currency_code"], step["amount"]) for step in steps]),
			(0, [(self.currency.lower(), 11.0)]),
		)
		self.assertEqual(
			quantity_steps(self.drill, 450, erp.PRICE_LIST, erp.currency(), erp.COMPANY), ([], 0)
		)
