# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The customer's invoice of an online order, as accounts are guided through it (guided/invoices.py).

From the goods that left to the invoice that is paid, and for goods or money that went back the credit
note and the money itself. The orders are read from a stand-in for the shop; Delivery Notes, Sales
Invoices and Payment Entries are ERPNext's own, made by the functions that the presses call.
"""

import frappe
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice, make_sales_return
from frappe.utils import add_months, flt, nowdate

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.guided import invoices
from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import FLAT_RATE, as_user
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase, submit
from cetech_commerce_bridge.tests.test_payments import cash_account
from cetech_commerce_bridge.woocommerce.orders import ORDER

INVOICE, NOTE, PAYMENT = "Sales Invoice", "Delivery Note", "Payment Entry"


def make_of(path):
	return frappe.get_attr(path)


class InvoicesCase(GuidedCase):
	def setUp(self):
		super().setUp()
		# Orders that other work left on this site are put aside for the length of one test.
		frappe.db.sql("update `tabBridge Store Order` set sales_order = null")

	def sent(self, number, paid=False, **extra):
		"""An order whose goods left. ``paid``: with its payment booked."""
		if paid:
			self.payments_on()
			extra["payment_method"] = "paystack"
		draft = self.kept_order(number, shipping_lines=FLAT_RATE, **extra)
		submit("Sales Order", draft.name)
		if paid:
			as_user(self.accounts, submit, PAYMENT, self.kept(number).payment_entry)
		note = self.draft_note(draft)
		as_user(self.keeper, submit, NOTE, note.name)
		return note

	def written(self, source, make=invoices.invoice_for, book=True):
		"""What accounts get from a press, saved, and booked where ``book``."""
		doc = as_user(self.accounts, make, source)
		as_user(self.accounts, doc.insert)
		return as_user(self.accounts, submit, doc.doctype, doc.name) if book else doc

	def paid(self, invoice, book=True):
		doc = as_user(self.accounts, invoices.payment_for, invoice)
		ours = "paid_to" if doc.payment_type == "Receive" else "paid_from"
		doc.update({ours: doc.get(ours) or cash_account(), ours + "_account_currency": erp.currency()})
		doc.update({"source_exchange_rate": 1, "target_exchange_rate": 1})
		as_user(self.accounts, doc.insert)
		return as_user(self.accounts, submit, PAYMENT, doc.name) if book else doc

	def refused(self, make, name):
		"""A press from a page that is out of date: somebody has done it already."""
		with self.assertRaisesRegex(frappe.ValidationError, "Somebody has done it since"):
			as_user(self.accounts, make, name)

	def back(self, note, pieces):
		def book():
			doc = make_sales_return(note.name)
			doc.items[0].qty = -pieces
			doc.insert()
			return submit(NOTE, doc.name)

		return as_user(self.keeper, book)

	def shop_gave_back(self, number, amount):
		"""As both readings of a shop leave an order of which money went back."""
		frappe.db.set_value(
			ORDER,
			self.name(number),
			{"refunded_total": amount, "intake_state": "Needs a Person", "payment_problem": 1},
		)

	def rows(self, user=None):
		group = next(
			(
				group
				for group in as_user(user or self.accounts, simple.home)["groups"]
				if group["key"] == "invoices"
			),
			{"rows": []},
		)
		return [(row["title"], row["name"], row.get("make")) for row in group["rows"]]

	def task(self, number, user=None):
		return self.path(number, user or self.accounts)["next"]

	def open(self, name):
		return flt(frappe.db.get_value(INVOICE, name, "outstanding_amount"), 2)


class TestFromTheGoodsToTheMoney(InvoicesCase):
	def test_a_paid_order_is_invoiced_once_the_goods_left_and_nothing_stays_open(self):
		note = self.sent(8201, paid=True)
		self.assertEqual(
			self.rows(), [("Order 8201: write the customer's invoice", note.name, invoices.MAKE_INVOICE)]
		)
		task = self.task(8201)
		self.assertEqual(task["title"], "Write the customer's invoice")
		self.assertEqual((task["buttons"][0]["action"], task["buttons"][0]["name"]), ("make", note.name))
		# The others read who does it, and get no press and no list.
		for user in (self.sales, self.keeper):
			found = self.path(8201, user)
			self.assertIn("Accounts write the customer's invoice for the goods that left.", found["others"])
			self.assertEqual(self.steps(found)["invoiced"]["note"], "Waiting: for accounts")
			self.assertEqual(self.rows(user), [])

		draft = self.written(note.name, book=False)
		self.assertEqual(flt(draft.total_advance), 40)
		self.assertEqual(self.rows(), [("Order 8201: check and book the invoice", draft.name, None)])
		card = self.on_form(self.accounts, INVOICE, draft.name)["next"]
		self.assertEqual(
			(card["title"], card["buttons"][0]["action"]),
			("Check the amount, then book the invoice", "submit_here"),
		)
		self.assertIn("It is paid: nothing stays open.", card["why"])

		as_user(self.accounts, submit, INVOICE, draft.name)
		self.assertEqual((self.open(draft.name), self.rows()), (0, []))
		found = self.path(8201, self.accounts)
		self.assertEqual({state for _key, state in self.states(found)}, {"done"})
		self.assertEqual(
			(found["next"]["tone"], found["next"]["why"]), ("green", "Nothing more needs doing.")
		)
		self.assertIn("booked the customer's invoice on", found["did"][-1])

	def test_the_new_invoice_says_what_to_do_before_it_is_saved(self):
		note = self.sent(8202)
		card = self.on_form(self.accounts, INVOICE, None, delivery_note=note.name)["next"]
		self.assertEqual(
			(card["title"], card["buttons"][0]["action"]),
			("Check the goods, then save the invoice", "save_here"),
		)
		self.assertIsNone(card["tip"])
		self.assertIn(
			"in an earlier month", invoices.new_invoice(note.name, add_months(nowdate(), -1))["tip"]
		)

	def test_a_payment_that_is_a_draft_is_booked_before_the_invoice(self):
		self.payments_on()
		draft = self.kept_order(8203, payment_method="paystack", shipping_lines=FLAT_RATE)
		submit("Sales Order", draft.name)
		note = self.draft_note(draft)
		as_user(self.keeper, submit, NOTE, note.name)
		self.assertEqual(self.rows(), [])
		self.assertEqual(self.task(8203)["title"], "Book the payment")
		self.assertEqual(self.steps(self.path(8203))["invoiced"]["note"], "To do: once its payment is booked")
		# Written all the same, its form leads to the payment.
		invoice = self.written(note.name, book=False)
		card = self.on_form(self.accounts, INVOICE, invoice.name)["next"]
		self.assertEqual(card["title"], "Book the payment before this invoice")
		self.assertEqual(card["buttons"][0]["name"], self.kept(8203).payment_entry)

	def test_money_that_comes_later_waits_on_the_list_until_it_is_written_down(self):
		invoice = self.written(self.sent(8204).name)
		self.assertEqual(self.open(invoice.name), 40)
		self.assertEqual(
			self.rows(),
			[("Order 8204: write down the payment once the money is there", invoice.name, None)],
		)
		found = self.path(8204, self.accounts)
		self.assertIn("40.00 is still to come in", found["next"]["title"])
		self.assertEqual((found["next"]["waits"], found["next"]["work"]), (1, "accounts"))
		self.assertEqual(found["next"]["buttons"][0]["method"], invoices.MAKE_PAYMENT)
		sales = self.path(8204)
		self.assertEqual(self.steps(sales)["invoiced"]["note"], "Waiting: for its money")
		self.assertIn("40.00 is still to come in.", sales["next"]["why"])
		self.assertIn("Accounts write down the payment once the money is there.", sales["others"])

		payment = self.paid(invoice.name, book=False)
		self.assertEqual(self.task(8204)["buttons"][0]["name"], payment.name)
		as_user(self.accounts, submit, PAYMENT, payment.name)
		self.assertEqual((self.open(invoice.name), self.rows()), (0, []))
		self.assertEqual(self.task(8204)["why"], "Nothing more needs doing.")

	def test_a_payment_that_is_used_up_is_not_offered_for_matching(self):
		invoice = self.written(self.sent(8206).name)
		part = self.paid(invoice.name, book=False)
		part.paid_amount = part.received_amount = part.references[0].allocated_amount = 30
		as_user(self.accounts, part.save)
		as_user(self.accounts, submit, PAYMENT, part.name)
		self.assertEqual(self.open(invoice.name), 10)
		card = self.on_form(self.accounts, INVOICE, invoice.name)["next"]
		self.assertIn("10.00 is still to come in", card["title"])
		self.assertEqual(card["buttons"][0]["method"], invoices.MAKE_PAYMENT)

	def test_the_rest_of_an_order_is_invoiced_once_it_has_left_too(self):
		sales_order = self.pick_up(8205, shipping_lines=FLAT_RATE)
		first = self.draft_note(sales_order)
		first.items[0].qty = 1
		first.save(ignore_permissions=True)
		as_user(self.keeper, submit, NOTE, first.name)
		self.written(first.name)
		step = self.steps(self.path(8205))["invoiced"]
		self.assertEqual(step["state"], "waiting")
		rest = self.draft_note(sales_order)
		as_user(self.keeper, submit, NOTE, rest.name)
		self.assertIn(
			("Order 8205: write the customer's invoice", rest.name, invoices.MAKE_INVOICE), self.rows()
		)

	def test_a_cashier_and_an_order_that_waits_for_a_person_are_asked_for_nothing(self):
		note = self.sent(8206)
		frappe.db.set_value(ORDER, self.name(8206), "intake_state", "Needs a Person")
		self.assertEqual(self.rows(), [])
		self.assertNotEqual(self.task(8206)["title"], "Write the customer's invoice")
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, invoices.invoice_for, note.name)


class TestWhatWentBack(InvoicesCase):
	def test_goods_that_came_back_are_credited_and_their_money_is_written_down(self):
		note = self.sent(8211, paid=True)
		invoice = self.written(note.name)
		back = self.back(note, 1)
		self.assertEqual(
			self.rows(),
			[("Order 8211: write the credit note for what came back", back.name, invoices.MAKE_INVOICE)],
		)
		line = self.on_form(
			self.accounts, INVOICE, None, delivery_note=back.name, return_against=invoice.name
		)
		self.assertEqual(line["next"]["title"], "Check what came back, then save the credit note")
		credit = self.written(back.name)
		self.assertEqual(
			(credit.return_against, flt(credit.grand_total), credit.update_outstanding_for_self),
			(invoice.name, -10, 1),
		)
		self.assertEqual((self.open(invoice.name), self.open(credit.name)), (0, -10))
		# ERPNext's window that says to untick a box which it ticks again does not stand in the way.
		said = [str(row.get("message")) for row in frappe.local.message_log]
		self.assertFalse([one for one in said if "Update Outstanding for Self" in one], said)
		# Not on the list before the shop says that the money went back.
		self.assertEqual(self.rows(), [])
		self.shop_gave_back(8211, 10)
		self.assertEqual(
			self.rows(), [("Order 8211: write down the money that went back", credit.name, None)]
		)
		payment = self.paid(credit.name)
		booked = frappe.get_doc(PAYMENT, self.kept(8211).payment_entry)
		# It leaves the account that the order's payment came into.
		self.assertEqual(
			(payment.payment_type, payment.paid_from, flt(payment.paid_amount)), ("Pay", booked.paid_to, 10)
		)
		self.assertEqual((self.open(credit.name), self.rows()), (0, []))
		found = self.path(8211)
		self.assertTrue(any("the money that went back" in line for line in found["did"]), found["did"])

	def test_an_invoice_nobody_paid_gets_lower_by_what_came_back(self):
		note = self.sent(8212)
		invoice = self.written(note.name)
		back = self.back(note, 1)
		# First the credit note: the customer is not asked for the 40.00 that stand open until then.
		self.assertEqual([row[1] for row in self.rows()], [back.name])
		credit = self.written(back.name)
		self.assertFalse(credit.update_outstanding_for_self)
		self.assertEqual((self.open(invoice.name), self.open(credit.name)), (30, 0))
		self.assertEqual([row[1] for row in self.rows()], [invoice.name])
		# Somebody who ticks the box although the invoice is open is still told what that does.
		doc = frappe.copy_doc(credit)
		doc.update_outstanding_for_self = 1
		frappe.clear_messages()
		frappe.msgprint("untick " + frappe.bold("Update Outstanding for Self"))
		invoices.drop_void_advice(doc)
		self.assertEqual(len(frappe.local.message_log), 1)

	def test_goods_back_before_the_invoice_are_never_invoiced(self):
		note = self.sent(8213)
		self.back(note, 1)
		invoice = self.written(note.name)
		self.assertEqual(flt(invoice.grand_total), 30)
		self.assertNotIn("credit note", str(self.rows()))
		every = self.sent(8214)
		self.back(every, 4)
		self.assertNotIn(every.name, [name for _title, name, _make in self.rows()])

	def test_the_fee_stays_when_a_part_comes_back_before_the_invoice(self):
		"""ERPNext refused to save this invoice: it was smaller than the payment that was taken off it."""
		account = erp.account("Bridge Delivery", "Chargeable")
		frappe.db.set_value("Bridge Store Connection", self.connection, "delivery_account", account)
		note = self.sent(8231, paid=True, fee=15)
		self.back(note, 1)
		invoice = self.written(note.name)
		self.assertEqual(flt(invoice.grand_total), 45, "three pieces and the whole delivery fee")
		self.assertEqual((flt(invoice.total_advance), self.open(invoice.name)), (45, 0))
		# The shop gives back what the piece cost: that is all that is left of the customer's money.
		self.shop_gave_back(8231, 10)
		card = self.task(8231)
		self.assertIn("10.00", card["title"] + card["why"])
		self.assertIn("refund_for", str(card["buttons"]))

	def test_money_without_goods_is_credited_with_exactly_that_amount(self):
		note = self.sent(8215, paid=True)
		invoice = self.written(note.name)
		self.shop_gave_back(8215, 5)
		self.assertEqual(
			self.rows(),
			[
				(
					"Order 8215: write the credit note for the money that went back",
					invoice.name,
					invoices.MAKE_CREDIT,
				)
			],
		)
		line = self.on_form(self.accounts, INVOICE, None, return_against=invoice.name)
		self.assertEqual(line["next"]["title"], "Check the credit note, then save it")
		credit = self.written(invoice.name, invoices.credit_for)
		self.assertEqual((flt(credit.grand_total), self.open(credit.name)), (-5, -5))
		# The goods stay with the customer: the delivery stays invoiced and is not asked for again.
		self.assertEqual(frappe.db.get_value(NOTE, note.name, "status"), "Completed")
		self.assertEqual(
			self.rows(), [("Order 8215: write down the money that went back", credit.name, None)]
		)
		self.paid(credit.name)
		self.assertEqual(self.rows(), [])
		# Whoever sells answers the shop's refund with what is in the books.
		card = self.task(8215, self.lead)
		self.assertEqual(card["title"], "Look at the money the shop gave back")
		self.assertIn(credit.name, card["why"])

	def test_money_that_went_back_before_the_invoice_is_credited_too(self):
		note = self.sent(8217, paid=True)
		self.shop_gave_back(8217, 5)
		# Whoever checks payments said that the refund is right: then accounts write the invoice of all of it.
		frappe.db.set_value(ORDER, self.name(8217), {"intake_state": "Made", "payment_problem": 0})
		invoice = self.written(note.name)
		self.assertEqual(flt(invoice.grand_total), 40)
		[(title, name, make)] = self.rows()
		self.assertEqual((name, make), (invoice.name, invoices.MAKE_CREDIT))
		self.assertIn("the money that went back", title)
		# The invoice's own form says it as well, and not only what is open on it.
		card = self.on_form(self.accounts, INVOICE, invoice.name)["next"]
		self.assertEqual(card["title"], "Write the credit note for the money that went back")
		self.assertEqual(flt(self.written(name, invoices.credit_for).grand_total), -5)

	def test_money_for_goods_that_no_invoice_counts_is_not_credited(self):
		note = self.sent(8218, paid=True)
		self.back(note, 1)
		# One piece of 10.00 came back, and the shop kept 2.00 of it: the invoice is for the other three.
		self.shop_gave_back(8218, 8)
		frappe.db.set_value(ORDER, self.name(8218), {"intake_state": "Made", "payment_problem": 0})
		invoice = self.written(note.name)
		self.assertEqual(flt(invoice.grand_total), 30)
		self.assertFalse([row for row in self.rows() if row[2] == invoices.MAKE_CREDIT], self.rows())
		frappe.db.set_value(ORDER, self.name(8218), "intake_state", "Needs a Person")
		self.assertFalse([row for row in self.rows() if row[2] == invoices.MAKE_CREDIT], self.rows())

	def test_goods_that_come_after_their_money_are_not_given_back_twice(self):
		note = self.sent(8216, paid=True)
		invoice = self.written(note.name)
		self.shop_gave_back(8216, 10)
		self.paid(self.written(invoice.name, invoices.credit_for).name)
		# The piece that the money was for comes back a week later: it is stock again, and no more money goes.
		back = self.back(note, 1)
		self.assertEqual(self.rows(), [])
		# Our press is refused. Somebody who takes ERPNext's own Create is told.
		self.refused(invoices.invoice_for, back.name)
		draft = self.written(back.name, make_sales_invoice, book=False)
		card = self.on_form(self.accounts, INVOICE, draft.name)["next"]
		self.assertEqual(card["tone"], "orange")
		self.assertIn("10.00 more than the shop gave back", card["tip"])
		draft.delete(ignore_permissions=True)
		# The rest comes back too, and the shop gives back the rest of the money: that much is credited.
		self.back(note, 3)
		self.shop_gave_back(8216, 40)
		[(title, name, make)] = self.rows()
		self.assertEqual((name, make), (invoice.name, invoices.MAKE_CREDIT))
		self.assertIn("the money that went back", title)
		self.assertEqual(flt(self.written(name, make_of(make)).grand_total), -30)

	def test_two_people_with_the_same_list_open_write_it_once(self):
		"""The second press opens what the first person began, and is refused once that is booked. The whole
		invoice was credited by it before: 40.00 for the 5.00 that somebody had written down already."""
		note = self.sent(8218)
		draft = self.written(note.name, book=False)
		self.assertEqual(as_user(self.accounts, invoices.invoice_for, note.name).name, draft.name)
		invoice = as_user(self.accounts, submit, INVOICE, draft.name)
		self.refused(invoices.invoice_for, note.name)
		payment = self.paid(invoice.name, book=False)
		self.assertEqual(as_user(self.accounts, invoices.payment_for, invoice.name).name, payment.name)
		as_user(self.accounts, submit, PAYMENT, payment.name)
		self.refused(invoices.payment_for, invoice.name)
		self.shop_gave_back(8218, 5)
		draft = self.written(invoice.name, invoices.credit_for, book=False)
		self.assertEqual(as_user(self.accounts, invoices.credit_for, invoice.name).name, draft.name)
		as_user(self.accounts, submit, INVOICE, draft.name)
		self.refused(invoices.credit_for, invoice.name)

	def test_a_payment_refused_because_the_invoice_came_first_is_put_on_the_invoice(self):
		self.payments_on()
		draft = self.kept_order(8217, payment_method="paystack", shipping_lines=FLAT_RATE)
		submit("Sales Order", draft.name)
		note = self.draft_note(draft)
		as_user(self.keeper, submit, NOTE, note.name)
		invoice = self.written(note.name)
		payment = self.kept(8217).payment_entry
		facts = guided._facts(self.kept(8217))
		self.assertEqual(invoices.pays_the_order(payment, facts), invoice.name)
		card = self.on_form(self.accounts, PAYMENT, payment)["next"]
		self.assertEqual(
			(card["title"], card["buttons"][0]["action"]),
			("Put this payment on its invoice", "payment_to_invoice"),
		)
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, invoices.take_it_off_the_invoice, payment)
		as_user(self.accounts, invoices.take_it_off_the_invoice, payment)
		self.assertEqual(self.on_form(self.accounts, PAYMENT, payment)["next"]["title"], "Book the payment")
		as_user(self.accounts, submit, PAYMENT, payment)
		self.assertEqual(self.open(invoice.name), 0)
