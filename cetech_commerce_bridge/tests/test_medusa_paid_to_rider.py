# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order whose customer pays the rider for the delivery (CETECH_Medusa issue 80): a delivery line of 0
that is not a pickup. No store is reached."""

import frappe

from cetech_commerce_bridge.dispatch import board
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import ORDER, OrderCase

NAME = "Delivery in Greater Accra from Consolidated Businesses, paid to the rider"


class TestPaidToTheRider(OrderCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("Item", self.drill, "is_stock_item", 0)
		record = self.order(paint=False)
		record["shipping_methods"][0].update(name=NAME, amount=0, total=0, tax_total=0)
		record["shipping_address"].update(address_1="1 Test Road", city="Accra", country_code="gh")
		medusa_orders.read_orders(self.store.name, commit=False)
		[self.part] = self.parts()
		self.made = medusa_orders.make_sales_order(self.part.name)

	def draft(self):
		return frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, self.part.name, "sales_order"))

	def test_the_draft_has_no_delivery_charge_and_says_who_is_paid(self):
		self.assertEqual((self.made, self.part.problem), (medusa_orders.MADE, None))
		draft = self.draft()
		self.assertEqual([(row.account_head, row.tax_amount) for row in draft.taxes], [(self.tax, 150)])
		self.assertEqual((draft.grand_total, self.part.total), (900, 900))
		self.assertEqual(frappe.db.get_value(ORDER, self.part.name, "delivery_method"), NAME)
		comments = frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Sales Order",
				"reference_name": draft.name,
				"comment_type": "Comment",
			},
			pluck="content",
		)
		self.assertTrue(any(NAME in text for text in comments), comments)

	def test_it_is_delivered_like_any_other_and_waits_on_the_dispatch_board(self):
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

		draft = self.draft()
		self.assertFalse(draft.skip_delivery_note)
		draft.submit()
		note = make_delivery_note(draft.name)
		note.insert()
		note.submit()
		settings = frappe.get_single("Bridge Dispatch Settings")
		settings.update({"enabled": 1, "company": erp.COMPANY})
		settings.flags.ignore_mandatory = settings.flags.ignore_validate = True
		settings.save(ignore_permissions=True)
		frappe.clear_document_cache("Bridge Dispatch Settings", "Bridge Dispatch Settings")
		[row] = [row for row in board.ready()["orders"] if row["delivery_note"] == note.name]
		self.assertTrue(row["address"])
