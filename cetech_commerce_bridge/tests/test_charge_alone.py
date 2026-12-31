# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order that holds a charge and no goods: a delivery fee agreed after the goods were ordered
(``woocommerce/orders.only_a_charge``). It is booked like a service, from the draft to the invoice."""

import frappe
from cetech_pim.tests.factories import make_item, make_user

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.guided import changed, invoices
from cetech_commerce_bridge.markets import fee_item_problem
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import as_user
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase, submit
from cetech_commerce_bridge.tests.test_orders import (
	CONNECTION,
	MADE,
	NEEDS_A_PERSON,
	make_sales_order,
	order,
)

FEE = [{"name": "Delivery for order 7980", "total": "65.00"}]


class TestAChargeOnItsOwn(GuidedCase):
	def setUp(self):
		super().setUp()
		self.payments_on()
		self.fee = make_item("DELIVERY-FEE", item_name="Delivery fee", is_stock_item=0).name

	def read_fee(self, number, fees=None, **more):
		fees = fees or FEE
		total = sum(float(fee["total"]) for fee in fees)
		more = {"payment_method": "paystack", "status": "completed", **more}
		self.read(order(number, lines=[], total=f"{total:.2f}", fee_lines=fees, **more))
		return make_sales_order(self.name(number))

	def choose(self):
		frappe.db.set_value(CONNECTION, self.connection, "fee_item", self.fee)

	def test_it_says_what_it_is_and_which_box_is_empty(self):
		self.assertEqual(self.read_fee(7981), NEEDS_A_PERSON)
		problem = self.state(7981).problem
		self.assertIn(
			f"This order holds no goods, only a charge: Delivery for order 7980 (65.00 {erp.currency()}).",
			problem,
		)
		self.assertIn("in Item for a Charge on Its Own on the Store Connection: ask one.", problem)
		# Never the account for charges beside goods: choosing that one would not help.
		self.assertNotIn("Account for Other Charges", problem)
		# Nobody waits for goods that are not there, before a Sales Order is made either.
		self.assertNotIn("packed", self.steps(self.path(7981)))

		admin = make_user("charge.admin@example.test", "System Manager")
		admin.add_roles("Sales User")
		card = self.path(7981, admin)["next"]
		self.assertEqual(card["title"], "The shop's settings lack something")
		self.assertIn("Choose the Item it is booked under", card["why"])
		self.assertEqual(card["buttons"][0]["label"], "Choose it in the shop's settings")
		self.choose()
		card = self.path(7981, admin)["next"]
		self.assertEqual(card["title"], "The shop's settings are complete now")
		self.assertEqual(card["buttons"][0]["label"], "Make its draft Sales Order")

	def test_it_goes_from_the_draft_to_the_invoice_and_nobody_is_asked_to_pack(self):
		self.choose()
		self.assertEqual(self.read_fee(7982), MADE)
		draft = frappe.get_doc("Sales Order", self.state(7982).sales_order)
		row = draft.items[0]
		self.assertEqual((len(draft.items), row.item_code, row.item_name), (1, self.fee, FEE[0]["name"]))
		self.assertEqual((draft.grand_total, draft.skip_delivery_note, draft.taxes), (65, 1, []))

		found = self.path(7982)
		self.assertNotIn("packed", self.steps(found))
		self.assertEqual(self.first(found)["does"], "It opens the draft. Submitting it books no money.")
		bought = as_user(self.sales, simple.order, self.name(7982))["lines"]
		self.assertEqual([(line["name"], line["known"]) for line in bought], [(FEE[0]["name"], True)])
		self.assertIn("65.00", bought[0]["total"])

		as_user(self.sales, submit, "Sales Order", draft.name)
		payment = frappe.get_doc("Payment Entry", self.kept(7982).payment_entry)
		self.assertEqual((payment.docstatus, payment.paid_amount, payment.reference_no), (0, 65, "T7982"))
		as_user(self.accounts, submit, "Payment Entry", payment.name)

		self.assertIsNone(self.on_form(self.sales, "Sales Order", draft.name)["where_to"])
		found = self.path(7982, self.keeper)
		self.assertEqual(found["kind_words"], "There is nothing to deliver")
		self.assertNotIn("packed", self.steps(found))
		self.assertEqual(found["next"]["buttons"], [])

		def write():
			invoice = invoices.invoice_for_services(draft.name)
			invoice.insert()
			return submit("Sales Invoice", invoice.name)

		invoice = as_user(self.accounts, write)
		self.assertEqual(
			(invoice.grand_total, invoice.total_advance, invoice.outstanding_amount), (65, 65, 0)
		)

	def test_a_delivery_line_without_goods_is_booked_like_a_fee(self):
		"""A plugin may write the fee it agreed later as a delivery line and not as a fee."""
		self.choose()
		way = [{"method_title": "Delivery fee for order 7980", "method_id": "agreed", "total": "65.00"}]
		self.read(
			order(
				7986,
				lines=[],
				total="65.00",
				shipping_total="65.00",
				shipping_lines=way,
				payment_method="paystack",
				status="completed",
			)
		)
		self.assertEqual(make_sales_order(self.name(7986)), MADE)
		draft = frappe.get_doc("Sales Order", self.state(7986).sales_order)
		self.assertEqual(
			[(row.item_code, row.item_name) for row in draft.items], [(self.fee, way[0]["method_title"])]
		)
		# Once, and not a second time as the delivery beside goods.
		self.assertEqual((draft.grand_total, draft.skip_delivery_note, draft.taxes), (65, 1, []))
		page = as_user(self.sales, simple.order, self.name(7986))
		self.assertEqual([line["name"] for line in page["lines"]], [way[0]["method_title"]])
		self.assertEqual(page["money"], [])
		self.assertNotIn("packed", self.steps(self.path(7986)))

	def test_a_discount_on_its_own_waits_for_a_person(self):
		self.choose()
		fees = [*FEE, {"name": "Trade discount", "total": "-5.00"}]
		self.assertEqual(self.read_fee(7983, fees), NEEDS_A_PERSON)
		self.assertIn("Trade discount (-5.00", self.state(7983).problem)
		self.assertIn("One of them is a discount.", self.state(7983).problem)

	def test_an_order_with_goods_keeps_its_fee_beside_them(self):
		self.choose()
		self.read(order(7984, total="315.00", fee_lines=FEE))
		self.assertEqual(make_sales_order(self.name(7984)), NEEDS_A_PERSON)
		self.assertIn("under Account for Other Charges", self.state(7984).problem)

	def test_an_order_with_nothing_on_it_at_all_still_says_so(self):
		self.choose()
		self.read(order(7985, lines=[], total="0.00"))
		self.assertEqual(make_sales_order(self.name(7985)), NEEDS_A_PERSON)
		self.assertEqual(self.state(7985).problem, "The order has no lines.")

	def test_the_item_is_one_that_is_sold_and_not_kept_in_stock(self):
		self.assertIsNone(fee_item_problem(self.fee))
		self.assertIsNone(fee_item_problem(None))
		frappe.db.set_value("Item", self.fee, "is_stock_item", 1)
		frappe.clear_document_cache("Item", self.fee)
		self.assertIn("is not kept in stock", fee_item_problem(self.fee))
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.fee_item = self.fee
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be the Item for a Charge on Its Own"):
			connection.save(ignore_permissions=True)

	def test_the_shop_changes_the_charge_and_the_draft_is_made_again(self):
		self.choose()
		self.assertEqual(self.read_fee(7989), MADE)
		self.read(
			order(
				7989,
				lines=[],
				total="80.00",
				fee_lines=[{**FEE[0], "total": "80.00"}],
				payment_method="paystack",
				status="completed",
			)
		)
		lead = make_user("charge.lead@example.test", "Sales User")
		lead.add_roles("Sales Manager")
		card = self.path(7989, lead)["next"]
		self.assertEqual(card["title"], "The shop changed this order")
		# No product differs, because there is none: the amount says it all.
		self.assertIn("80.00 now", card["why"])
		for words in ("What differs", "The goods are the same"):
			self.assertNotIn(words, card["why"])
		self.assertEqual(card["buttons"][0]["label"], "Make the Sales Order again")
		made = as_user(lead, changed.make_again, self.name(7989), "Paid the other 15.00 in cash")
		self.assertEqual(frappe.db.get_value("Sales Order", made["sales_order"], "grand_total"), 80)
