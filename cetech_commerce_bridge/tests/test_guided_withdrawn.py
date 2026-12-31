# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order the shop cancelled or refunded in full after its Sales Order was made (guided/withdrawn.py).

Three people finish it, each with one press: sales staff undo the Sales Order, the storekeeper puts a
packed parcel back, and accounts write down the money that went back. The orders are read from a stand-in
for the shop; Sales Orders, Delivery Notes and Payment Entries are ERPNext's own.
"""

import json

import frappe
from erpnext.controllers.accounts_controller import update_child_qty_rate
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_return
from frappe.utils import add_days, flt, nowdate

from cetech_commerce_bridge import simple, wording
from cetech_commerce_bridge.dispatch import board
from cetech_commerce_bridge.guided import after_sale, invoices, lowered, withdrawn
from cetech_commerce_bridge.tests.test_collection import FLAT_RATE, as_user
from cetech_commerce_bridge.tests.test_guided_invoices import NOTE, PAYMENT, InvoicesCase
from cetech_commerce_bridge.tests.test_guided_orders import submit
from cetech_commerce_bridge.woocommerce.orders import ORDER

SALES_ORDER = "Sales Order"


class TestAnOrderTheShopTookBack(InvoicesCase):
	def ordered(self, number, paid=True, booked=True, submitted=True):
		"""An order with its Sales Order, and its payment as a draft or booked."""
		if paid:
			self.payments_on()
		draft = self.kept_order(
			number, shipping_lines=FLAT_RATE, **({"payment_method": "paystack"} if paid else {})
		)
		if submitted:
			submit(SALES_ORDER, draft.name)
		if submitted and paid and booked:
			as_user(self.accounts, submit, PAYMENT, self.kept(number).payment_entry)
		return draft.name

	def took_back(self, number, status="refunded", refunded=None):
		"""As the reading of a shop leaves such an order."""
		order = self.kept(number)
		frappe.db.set_value(
			ORDER,
			order.name,
			{
				"store_status": status,
				"refunded_total": order.total if refunded is None else refunded,
				"intake_state": "Needs a Person",
				"problem": "The store says this order is now " + status,
			},
		)

	def labels(self, found):
		return [(button["label"], bool(button.get("minor"))) for button in found["next"]["buttons"]]

	def press(self, user, button):
		return as_user(user, frappe.get_attr(button["method"]), **button["args"])

	def groups(self, user):
		return {group["key"]: group["rows"] for group in as_user(user, simple.home)["groups"]}

	def docstatus(self, doctype, name):
		return frappe.db.get_value(doctype, name, "docstatus")

	def test_from_the_cancelled_order_to_money_that_is_written_down_and_a_parcel_that_is_unpacked(self):
		sales_order = self.ordered(9401)
		parcel = self.draft_note(frappe.get_doc(SALES_ORDER, sales_order)).name
		came = self.kept(9401).payment_entry
		# The customer rings first: the goods stop, and the storekeeper is told to keep the parcel.
		as_user(self.sales, after_sale.about, sales_order, "cancel", "The wrong size", "{}")
		form = self.on_form(self.keeper, NOTE, parcel)
		self.assertEqual((form["next"]["title"], form["next"]["buttons"]), ("Do not send this order", []))
		self.assertTrue(any("keep the parcel here" in line for line in form["others"]), form["others"])
		rows = [row["title"] for row in self.groups(self.keeper)["stay"] if row["name"] == parcel]
		self.assertEqual(rows, ["Order 9401: keep the parcel here for now"])
		with self.assertRaises(frappe.ValidationError):
			as_user(self.sales, withdrawn.finish, sales_order)
		with self.assertRaises(frappe.ValidationError):
			as_user(self.keeper, withdrawn.on_the_shelf, parcel)

		self.took_back(9401)
		found = self.path(9401)
		self.assertEqual(found["phase"], "support")
		self.assertEqual(self.labels(found), [("Cancel the Sales Order", False)])
		self.press(self.sales, self.first(found))
		self.assertEqual(self.docstatus(SALES_ORDER, sales_order), 2)
		self.assertEqual(self.kept(9401).intake_state, "Dealt With by Hand")
		self.assertIn(sales_order, self.kept(9401).dealt_with_note)
		self.assertNotIn("9401", [row.get("number") for row in self.groups(self.sales).get("payments", [])])

		# The storekeeper: the parcel is on a list until its goods are back in their place.
		rows = [row["title"] for row in self.groups(self.keeper)["stay"] if row["name"] == parcel]
		self.assertEqual(rows, ["Order 9401: put the goods back on the shelf"])
		form = self.on_form(self.keeper, NOTE, parcel)
		self.assertEqual(self.labels(form), [("The goods are back on the shelf", False)])
		self.press(self.keeper, self.first(form))
		self.assertFalse(frappe.db.exists(NOTE, parcel))
		self.assertNotIn(parcel, [row["name"] for row in self.groups(self.keeper).get("stay", [])])

		# Accounts: the money, once, out of the account it had come into.
		rows = [row for row in self.rows() if "9401" in row[0]]
		self.assertEqual(
			rows, [("Order 9401: write down the money that went back", came, withdrawn.HERE + "refund_for")]
		)
		card = self.task(9401)
		self.assertEqual(card["title"], "Write down the money that went back")
		step = next(row for row in self.path(9401, self.accounts)["steps"] if row["key"] == "payment")
		self.assertIn("the money that went back is still to write down", step["note"])
		entry = as_user(self.accounts, withdrawn.refund_for, came)
		again = as_user(self.accounts, withdrawn.refund_for, came)
		self.assertEqual((again.name, entry.docstatus), (entry.name, 0))
		paid = frappe.get_doc(PAYMENT, came)
		self.assertEqual(
			(entry.payment_type, entry.paid_from, entry.party, flt(entry.paid_amount)),
			("Pay", paid.paid_to, paid.party, flt(paid.received_amount)),
		)
		self.assertEqual(
			[row[0] for row in self.rows() if "9401" in row[0]],
			["Order 9401: check and book the money that went back"],
		)
		form = self.on_form(self.accounts, PAYMENT, entry.name)
		self.assertEqual(self.labels(form)[0], ("Book the money that went back", False))
		as_user(self.accounts, submit, PAYMENT, entry.name)
		# ERPNext holds neither for the customer's next invoice, and nothing is asked for any more.
		self.assertEqual(flt(frappe.db.get_value(PAYMENT, came, "unallocated_amount")), 0)
		self.assertEqual(flt(withdrawn.held(came)), 0)
		self.assertEqual([row for row in self.rows() if "9401" in row[0]], [])
		found = self.path(9401, self.accounts)
		self.assertEqual(found["next"]["buttons"], [])
		self.assertTrue(any("money that went back" in line for line in found["did"]), found["did"])
		with self.assertRaisesRegex(frappe.ValidationError, "Somebody has done it since"):
			as_user(self.accounts, withdrawn.refund_for, came)

	def test_a_draft_payment_no_longer_names_the_cancelled_order_and_can_be_booked(self):
		sales_order = self.ordered(9402, booked=False)
		came = self.kept(9402).payment_entry
		self.took_back(9402)
		self.assertIn(
			"Order 9402: cancelled at the shop, look at its payment",
			[row["title"] for row in self.groups(self.accounts)["book"]],
		)
		card = self.task(9402)
		self.assertEqual(card["title"], "Book this payment, then the money that went back")
		self.assertEqual(
			[button["label"] for button in card["buttons"]],
			["Check and book the payment", "No money came in: delete the draft"],
		)
		as_user(self.sales, withdrawn.finish, sales_order)
		self.assertEqual(frappe.get_doc(PAYMENT, came).references, [])
		form = self.on_form(self.accounts, PAYMENT, came)
		self.assertEqual(self.first(form)["action"], "submit_here")
		as_user(self.accounts, submit, PAYMENT, came)
		self.assertEqual(self.task(9402)["title"], "Write down the money that went back")

	def test_a_cancelled_order_stays_with_accounts_until_the_customer_has_the_money_back(self):
		"""A shop that cancels a paid order gives nothing back by itself. Until 31 Dec 2026 the order read
		Dealt with by hand as soon as its payment was booked, and the money was on nobody's list."""
		sales_order = self.ordered(9414)
		came = self.kept(9414).payment_entry
		self.took_back(9414, "cancelled", 0)
		as_user(self.sales, withdrawn.finish, sales_order)
		card = self.task(9414)
		self.assertEqual(card["title"], "Give the customer their money back")
		self.assertEqual([button["action"] for button in card["buttons"]], ["shop"])
		title = "Order 9414: give the customer their money back"
		self.assertEqual([(row[0], row[1]) for row in self.rows() if "9414" in row[0]], [(title, came)])
		self.assertIn(
			"the order was cancelled, the money is still here", json.dumps(self.path(9414, user=self.sales))
		)
		# The shop is told, and its next reading brings what went back: now it is written down here.
		self.took_back(9414, "refunded")
		self.assertEqual(self.task(9414)["title"], "Write down the money that went back")
		entry = as_user(self.accounts, withdrawn.refund_for, came)
		as_user(self.accounts, submit, PAYMENT, entry.name)
		self.assertEqual([row for row in self.rows() if "9414" in row[0]], [])
		self.took_back(9414, "cancelled")
		self.assertEqual([row for row in self.rows() if "9414" in row[0]], [])

	def test_the_money_of_a_cancelled_order_waits_while_its_goods_are_with_the_customer(self):
		sales_order = self.ordered(9415)
		note = self.draft_note(frappe.get_doc(SALES_ORDER, sales_order))
		as_user(self.keeper, submit, NOTE, note.name)
		self.took_back(9415, "cancelled", 0)
		self.assertNotIn("money back", json.dumps([row for row in self.rows() if "9415" in row[0]]))
		# An order that Medusa calls archived is finished with, and not cancelled.
		self.ordered(9416)
		self.took_back(9416, "archived / captured", 0)
		self.assertEqual([row for row in self.rows() if "9416" in row[0]], [])

	def test_a_sales_order_cancelled_in_erpnexts_menu_leaves_a_press_that_frees_the_payment(self):
		# Where Accounts Settings leaves payments on a cancelled order, ERPNext books no draft that names it.
		frappe.db.set_single_value("Accounts Settings", "unlink_advance_payment_on_cancelation_of_order", 0)
		sales_order = self.ordered(9403, booked=False)
		came = self.kept(9403).payment_entry
		frappe.get_doc(SALES_ORDER, sales_order).cancel()
		self.took_back(9403)
		card = self.task(9403)
		self.assertEqual(card["buttons"][0]["label"], "Take it off the cancelled Sales Order")
		self.press(self.accounts, card["buttons"][0])
		self.assertEqual(self.task(9403)["buttons"][0]["label"], "Check and book the payment")
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, withdrawn.no_money_came, came)
		self.press(self.accounts, self.task(9403)["buttons"][1])
		self.assertFalse(frappe.db.exists(PAYMENT, came))
		self.assertFalse(self.kept(9403).payment_entry)

	def test_a_draft_sales_order_is_deleted_in_one_press(self):
		sales_order = self.ordered(9404, submitted=False, paid=False)
		self.took_back(9404)
		found = self.path(9404)
		self.assertEqual(self.labels(found), [("Delete the draft Sales Order", False)])
		self.assertEqual(self.first(found)["gone"], {"doctype": SALES_ORDER, "name": sales_order})
		self.press(self.sales, self.first(found))
		self.assertFalse(frappe.db.exists(SALES_ORDER, sales_order))
		self.assertEqual(self.kept(9404).intake_state, "Dealt With by Hand")

	def test_goods_the_customer_has_come_back_first_and_the_order_is_closed(self):
		note = self.sent(9405, paid=True)
		sales_order = self.kept(9405).sales_order
		self.took_back(9405)
		found = self.path(9405)
		self.assertEqual(found["next"]["title"], "Ask the customer for the goods")
		# Whoever decides what a store order waits for may also say that the goods stay with the customer.
		managed = self.path(9405, self.lead)
		self.assertIn(("The customer keeps the goods", True), self.labels(managed))
		with self.assertRaisesRegex(frappe.ValidationError, "Book them back first"):
			as_user(self.sales, withdrawn.finish, sales_order)
		form = self.on_form(self.keeper, NOTE, note.name)
		self.assertEqual((self.first(form)["action"], self.first(form)["name"]), ("goods_back", note.name))

		def book():
			back = make_sales_return(note.name)
			back.insert()
			return submit(NOTE, back.name)

		as_user(self.keeper, book)
		found = self.path(9405)
		self.assertEqual(self.labels(found)[0], ("Close the Sales Order", False))
		self.press(self.sales, self.first(found))
		self.assertEqual(frappe.db.get_value(SALES_ORDER, sales_order, "status"), "Closed")
		self.assertEqual(self.task(9405)["title"], "Write down the money that went back")

	def use_the_board(self, company, since=None):
		settings = frappe.get_single("Bridge Dispatch Settings")
		return settings.update({"enabled": 1, "company": company, "packed_from": since or nowdate()}).save()

	def test_a_parcel_that_no_rider_took_yet_stays_here_and_leaves_the_board(self):
		note = self.sent(9417, paid=True)
		settings = self.use_the_board(note.company)

		def on_the_board():
			return [row["delivery_note"] for row in board.packed(settings)]

		self.assertIn(note.name, on_the_board())
		self.took_back(9417)
		self.assertNotIn(note.name, on_the_board())
		for found in (self.path(9417, self.lead), self.on_form(self.keeper, NOTE, note.name)):
			self.assertEqual(found["next"]["title"], "Keep the parcel here")
			# Nobody is offered to send it, not even as the second thing to do.
			self.assertNotIn("rider or a courier", json.dumps(found, default=str))
		self.assertEqual(self.labels(found)[0], ("Take the goods back", False))
		decides = self.path(9417, self.lead)
		self.assertEqual(self.labels(decides), [("The customer gets the goods all the same", True)])
		self.assertIn("takes the goods back", decides["next"]["who"])
		[row] = self.groups(self.keeper)["stay"]
		self.assertEqual(
			(row["title"], row["name"]), ("Order 9417: put the goods back on the shelf", note.name)
		)
		# The customer gets them all the same: then the parcel waits for a rider again.
		frappe.db.set_value(ORDER, self.kept(9417).name, "intake_state", "Dealt With by Hand")
		self.assertIn(note.name, on_the_board())
		self.assertNotIn("stay", {key for key, rows in self.groups(self.keeper).items() if rows})

	def test_part_of_the_money_back_while_the_goods_wait_for_a_rider_can_be_answered(self):
		note = self.sent(9418, paid=True)
		self.use_the_board(note.company)
		self.assertEqual(self.path(9418)["next"]["title"], "Sent out, not with the customer yet")
		order = self.kept(9418)
		said = wording.refunded_after_its_sales_order(f"5.00 {order.currency}", order.sales_order)
		frappe.db.set_value(
			ORDER,
			order.name,
			{"refunded_total": 5, "payment_problem": 1, "problem": said, "intake_state": "Needs a Person"},
		)
		found = self.path(9418, self.lead)
		self.assertEqual(found["next"]["title"], "Look at the money the shop gave back")
		self.assertEqual(self.labels(found)[0], ("The payment is right", False))
		# Where the goods are is said beside it: the parcel goes on.
		self.assertIn("Sent out, not with the customer yet", json.dumps(found, default=str))

	def test_what_left_before_the_board_was_used_is_not_said_to_stand_there(self):
		note = self.sent(9419, paid=True)
		self.use_the_board(note.company, since=add_days(nowdate(), 1))
		self.assertNotIn("Dispatch Board", json.dumps(self.path(9419), default=str))

	def test_who_may_not_cancel_it_reads_who_does(self):
		sales_order = self.ordered(9406, paid=False)
		self.took_back(9406, status="cancelled", refunded=0)
		form = self.on_form(self.keeper, SALES_ORDER, sales_order)
		self.assertEqual(form["next"]["buttons"], [])
		self.assertIn("Sales User", form["next"]["who"])
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, withdrawn.finish, sales_order)
		self.assertEqual(self.docstatus(SALES_ORDER, sales_order), 1)

	def test_the_same_amount_of_two_orders_of_one_customer_is_asked_for_twice(self):
		for number in (9407, 9408):
			sales_order = self.ordered(number)
			self.took_back(number)
			as_user(self.sales, withdrawn.finish, sales_order)
		first, second = (self.kept(number).payment_entry for number in (9407, 9408))
		self.assertEqual(
			frappe.db.get_value(PAYMENT, first, "party"), frappe.db.get_value(PAYMENT, second, "party")
		)
		entry = as_user(self.accounts, withdrawn.refund_for, first)
		as_user(self.accounts, submit, PAYMENT, entry.name)
		self.assertEqual([row[1] for row in self.rows() if "went back" in row[0]], [second])
		# Somebody writes the second one down by hand, in ERPNext's own way: it is not asked for again.
		by_hand = frappe.copy_doc(entry)
		by_hand.docstatus = 0
		as_user(self.accounts, by_hand.insert)
		as_user(self.accounts, submit, PAYMENT, by_hand.name)
		self.assertEqual([row[1] for row in self.rows() if "went back" in row[0]], [])

	def test_a_part_given_back_before_the_goods_go_is_written_down_once_and_a_second_part_after_it(self):
		self.ordered(9411)
		came = self.kept(9411).payment_entry
		for refunded, expected in ((5, 5), (8, 3)):
			self.took_back(9411, "processing", refunded)
			frappe.db.set_value(ORDER, self.kept(9411).name, "intake_state", "Dealt With by Hand")
			self.assertEqual(self.task(9411)["title"], "Write down the money that went back")
			self.assertEqual(len([row for row in self.rows() if "9411" in row[0]]), 1)
			entry = as_user(self.accounts, withdrawn.refund_for, came)
			self.assertEqual(flt(entry.paid_amount), expected)
			as_user(self.accounts, submit, PAYMENT, entry.name)
			self.assertEqual([row for row in self.rows() if "9411" in row[0]], [])
			titles = [button["label"] for button in self.path(9411, self.accounts)["next"]["buttons"]]
			self.assertNotIn("Write down the money that went back", titles)
			with self.assertRaisesRegex(frappe.ValidationError, "Somebody has done it since"):
				as_user(self.accounts, withdrawn.refund_for, came)

	def lower(self, sales_order, pieces):
		"""ERPNext's own Update Items: fewer pieces on a submitted Sales Order."""
		row = frappe.get_doc(SALES_ORDER, sales_order).items[0]
		line = {"docname": row.name, "name": row.name, "item_code": row.item_code, "uom": row.uom, "idx": 1}
		line |= {"qty": pieces, "rate": row.rate, "conversion_factor": row.conversion_factor}
		update_child_qty_rate(SALES_ORDER, json.dumps([line]), sales_order)

	def test_a_payment_larger_than_its_changed_sales_order_is_fitted_to_it_in_one_press(self):
		# One of four pieces is not there: the shop gave its money back, and sales staff took it off the order.
		sales_order = self.ordered(9413, booked=False)
		came = self.kept(9413).payment_entry
		self.assertEqual(self.task(9413)["title"], "Book the payment")
		self.lower(sales_order, 3)
		self.took_back(9413, "processing", 10)
		problem = {"payment_problem": 1, "problem": "The store refunded 10.00 of this order"}
		frappe.db.set_value(ORDER, self.kept(9413).name, problem)
		# Whoever checks the refund reads that the Sales Order is changed already, and is not asked to do it.
		asked = self.path(9413, self.lead)
		self.assertEqual(
			asked["next"]["title"], "The shop gave money back, and the Sales Order is smaller already"
		)
		self.assertRegex(asked["next"]["why"], rf"Sales Order {sales_order} is now .*30\.00, so nobody packs")
		self.assertEqual(
			self.labels(asked)[:2], [("The payment is right", False), ("Open the Sales Order", True)]
		)
		with self.assertRaisesRegex(frappe.ValidationError, "greater than outstanding"):
			as_user(self.accounts, submit, PAYMENT, came)
		card = self.task(9413)
		self.assertEqual(card["title"], "The payment is larger than its Sales Order now")
		self.assertRegex(card["why"], r"30\.00 of it is still to be paid.* names .*40\.00 for it")
		self.assertIn("10.00 stay on the payment as the customer's own money", card["tip"])
		# ERPNext's form of the draft says the same, before anybody presses Submit there.
		form = self.on_form(self.accounts, PAYMENT, came)
		self.assertEqual(self.first(form)["label"], "Fit the payment to the Sales Order")
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, lowered.fit, came)
		self.press(self.accounts, card["buttons"][0])
		doc = frappe.get_doc(PAYMENT, came)
		self.assertEqual(
			(doc.docstatus, flt(doc.paid_amount), [flt(row.allocated_amount) for row in doc.references]),
			(0, 40, [30]),
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Somebody has done it since"):
			as_user(self.accounts, lowered.fit, came)
		self.assertEqual(self.first(self.on_form(self.accounts, PAYMENT, came))["action"], "submit_here")
		as_user(self.accounts, submit, PAYMENT, came)
		# The money is written down now, and not only once there is an invoice: nothing of it is left to credit.
		self.assertEqual(self.task(9413)["title"], "Write down the money that went back")
		entry = as_user(self.accounts, withdrawn.refund_for, came)
		self.assertEqual(flt(entry.paid_amount), 10)

	def test_a_payment_whose_sales_order_asks_for_nothing_any_more_names_none(self):
		sales_order = self.ordered(9414, booked=False)
		came = self.kept(9414).payment_entry
		frappe.db.set_value(SALES_ORDER, sales_order, {"grand_total": 0, "rounded_total": 0})
		self.press(self.accounts, self.task(9414)["buttons"][0])
		self.assertEqual(frappe.get_doc(PAYMENT, came).references, [])

	def test_an_order_dealt_with_by_hand_never_asks_the_customer_for_money_that_went_back(self):
		sales_order = self.ordered(9412)
		came = self.kept(9412).payment_entry
		self.took_back(9412, "processing", 5)
		frappe.db.set_value(ORDER, self.kept(9412).name, "intake_state", "Dealt With by Hand")
		entry = as_user(self.accounts, withdrawn.refund_for, came)
		as_user(self.accounts, submit, PAYMENT, entry.name)
		# Nobody lowered the Sales Order, so the invoice is of all of it, and 5.00 of it looks unpaid.
		note = self.draft_note(frappe.get_doc(SALES_ORDER, sales_order))
		as_user(self.keeper, submit, NOTE, note.name)
		invoice = self.written(note.name, book=False)
		self.assertIn(
			"the customer does not owe it",
			self.on_form(self.accounts, invoices.INVOICE, invoice.name)["next"]["why"],
		)
		as_user(self.accounts, submit, invoices.INVOICE, invoice.name)
		self.assertEqual(self.open(invoice.name), 5)
		self.assertEqual(
			[(row[0], row[1]) for row in self.rows() if "9412" in row[0]],
			[("Order 9412: write the credit note for the money that went back", invoice.name)],
		)
		credit = self.written(invoice.name, invoices.credit_for)
		self.assertEqual(
			(flt(credit.grand_total), self.open(invoice.name), self.open(credit.name)), (-5, 0, 0)
		)
		self.assertEqual([row for row in self.rows() if "9412" in row[0]], [])

	def test_messages_of_erpnexts_that_stand_in_the_way_are_left_out(self):
		frappe.clear_messages()
		for text in ("Payment Entries PE-1 are un-linked", "The stock is low"):
			frappe.msgprint(text)
		withdrawn._without_message("Payment Entries {0} are un-linked")
		self.assertEqual([row["message"] for row in frappe.local.message_log], ["The stock is low"])
		frappe.clear_messages()
