# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods brought back to the till: the sale is found, and what may come back is known (till_returns.py)."""

from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase

from cetech_commerce_bridge import hooks
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.till_returns import past_sales, what_was_sold


class TestReturnsAtTheTill(PIMTestCase):
	def setUp(self):
		super().setUp()
		erp.test_company()
		self.sale = self._sale("_BTR-1", [("LAMP", 3)], [("Cash", 75)])

	def _sale(self, name, lines, paid, change=0, **values):
		"""A submitted sale or return as it stands in the database, without ERPNext's bookings."""
		sale = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"name": name,
				"company": erp.COMPANY,
				"customer": "_Bridge Walk In",
				"customer_name": "Walk In",
				"is_pos": 1,
				"is_created_using_pos": 1,
				"docstatus": 1,
				"status": "Paid",
				"posting_date": "2026-12-27",
				"posting_time": "10:00:00",
				"grand_total": sum(amount for _way, amount in paid) - change,
				"change_amount": change,
				**values,
			}
		)
		of = values.get("return_against")
		for item, qty in lines:
			sale.append(
				"items",
				{
					"item_code": item,
					"item_name": item.title(),
					"qty": qty,
					"uom": "Nos",
					"sales_invoice_item": f"{of}-{item}" if of else None,
				},
			)
		for way, amount in paid:
			sale.append(
				"payments",
				{"mode_of_payment": way, "type": "Cash" if way == "Cash" else "Phone", "amount": amount},
			)
		sale.db_insert()
		for row in sale.items + sale.payments:
			row.name = f"{name}-{row.get('item_code') or row.mode_of_payment}"
			row.docstatus = 1
			row.db_insert()
		return name

	def _back(self, name, of, lines, paid):
		return self._sale(name, lines, paid, is_return=1, return_against=of, status="Return")

	def _found(self, term=None, status="Paid"):
		return [row.name for row in past_sales(term, status, limit=50) if row.name.startswith("_BTR")]

	def test_the_till_asks_here(self):
		self.assertEqual(
			hooks.override_whitelisted_methods[
				"erpnext.selling.page.point_of_sale.point_of_sale.get_past_order_list"
			],
			"cetech_commerce_bridge.till_returns.past_sales",
		)

	def test_a_sale_is_found_after_its_shift_was_closed_and_after_a_first_piece_came_back(self):
		self._sale("_BTR-2", [("LAMP", 1)], [("Cash", 25)], pos_closing_entry="_Bridge Closed Shift")
		self._sale("_BTR-3", [("LAMP", 2)], [("Cash", 50)], status="Credit Note Issued")
		self._sale("_BTR-4", [("LAMP", 2)], [], status="Draft", docstatus=0)
		self._back("_BTR-5", "_BTR-3", [("LAMP", -1)], [("Cash", -25)])
		self.assertCountEqual(self._found(), ["_BTR-1", "_BTR-2", "_BTR-3"])
		self.assertEqual(self._found("BTR-2"), ["_BTR-2"], "by the number on the receipt")
		self.assertCountEqual(self._found("walk"), ["_BTR-1", "_BTR-2", "_BTR-3"], "by the customer")
		self.assertEqual(self._found(status="Draft"), ["_BTR-4"], "the other lists are ERPNext's")

	def test_a_login_that_may_not_read_one_kind_of_sale_still_gets_the_other(self):
		allowed = frappe.has_permission
		with patch.object(
			frappe,
			"has_permission",
			lambda doctype, *args, **more: doctype != "POS Invoice" and allowed(doctype, *args, **more),
		):
			self.assertEqual(self._found(), ["_BTR-1"])

	def test_what_came_back_before_counts_and_a_draft_does_not(self):
		self._back("_BTR-2", self.sale, [("LAMP", -1)], [("Cash", -25)])
		draft = self._back("_BTR-3", self.sale, [("LAMP", -2)], [("Cash", -50)])
		frappe.db.set_value("Sales Invoice", draft, "docstatus", 0)
		frappe.db.set_value("Sales Invoice Item", {"parent": draft}, "docstatus", 0)
		told = what_was_sold("Sales Invoice", self.sale)
		self.assertEqual(
			[(line["item"], line["sold"], line["back"]) for line in told["lines"]], [("Lamp", 3, 1)]
		)
		self.assertEqual([(way["way"], way["amount"]) for way in told["ways"]], [("Cash", 50)])

	def test_the_money_goes_back_the_way_it_came_without_the_change(self):
		paid = [("Mobile Money", 17), ("Cash", 30)]
		sale = self._sale("_BTR-2", [("LAMP", 1), ("GLOVE", 1)], paid, change=10)
		ways = lambda: {way["way"]: way["amount"] for way in what_was_sold("Sales Invoice", sale)["ways"]}  # noqa: E731
		self.assertEqual(ways(), {"Mobile Money": 17, "Cash": 20})
		self._back("_BTR-3", sale, [("GLOVE", -1)], [("Cash", -12)])
		self.assertEqual(ways(), {"Mobile Money": 17, "Cash": 8})

	def test_only_who_may_read_the_sale_is_told_and_only_a_till_sale(self):
		with self.assertRaises(frappe.ValidationError):
			what_was_sold("Item", "LAMP")
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			what_was_sold("Sales Invoice", self.sale)
