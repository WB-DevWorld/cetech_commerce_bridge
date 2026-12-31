# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A supplier's bill on the first page of accounts and on ERPNext's own forms (guided/bills.py).

From the delivery that has no bill yet to the bill that is paid, and for goods that went back the debit
note, whether the bill was paid before or not. The records are ERPNext's own, made by the functions that
the presses call, as the people who have those roles.
"""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, flt, nowdate

from cetech_commerce_bridge import permissions
from cetech_commerce_bridge.guided import bills, buying
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_customer_requests import as_user
from cetech_commerce_bridge.tests.test_guided_buying import PR, X
from cetech_commerce_bridge.tests.test_guided_damaged import DamagedCase

WHO = "_Bridge Path Supplier"
ALL = "bill_for_rejected_quantity_in_purchase_invoice"


class BillsCase(DamagedCase):
	def setUp(self):
		super().setUp()
		# Bills that other work left on this site are put aside for the length of one test.
		frappe.db.sql("update `tabPurchase Invoice` set docstatus = 2")
		frappe.db.sql("update `tabPurchase Receipt` set status = 'Completed', per_billed = 100")
		frappe.db.sql("update `tabPayment Entry` set docstatus = 2 where docstatus = 0")
		frappe.db.set_single_value("Buying Settings", ALL, 1)
		frappe.db.set_single_value("Buying Settings", "maintain_same_rate", 0)

	def bill(self, receipt, submit=True, **values):
		"""Accounts write down the bill of a delivery, or the debit note of goods that went back."""
		doc = as_user(self.accounts, bills.bill_for, receipt)
		doc.update({"bill_no": "B-1", "bill_date": nowdate(), **values})
		as_user(self.accounts, doc.insert)
		if submit:
			as_user(self.accounts, doc.submit)
		return doc

	def pay(self, bill, submit=True):
		doc = as_user(self.accounts, bills.payment_for, bill)
		cash = frappe.db.get_value("Account", {"company": erp.COMPANY, "account_type": "Cash", "is_group": 0})
		ours = "paid_to" if doc.payment_type == "Receive" else "paid_from"
		doc.update({ours: cash, ours + "_account_currency": erp.currency()})
		doc.update({"source_exchange_rate": 1, "target_exchange_rate": 1})
		as_user(self.accounts, doc.insert)
		if submit:
			as_user(self.accounts, doc.submit)
		return doc

	def refused(self, make, name):
		with self.assertRaisesRegex(frappe.ValidationError, "Somebody has done it since"):
			as_user(self.accounts, make, name)

	def owed(self, bill):
		return flt(frappe.db.get_value(bills.BILL, bill, "outstanding_amount"))

	def on(self, name, user=None):
		return self.banner(user or self.accounts, bills.BILL, name)["task"]

	def in_group(self, key, user=None):
		return self.groups(user or self.accounts).get(key, {"rows": []})["rows"]

	def new_note(self, receipt, against):
		"""The line over a debit note that nobody saved yet."""
		line = {"item_code": self.item, "purchase_receipt": receipt}
		return as_user(
			self.accounts, guided.banner, bills.BILL, None, erp.COMPANY, [line], "Return", WHO, against
		)["task"]


class TestFromTheDeliveryToThePayment(BillsCase):
	def test_a_delivery_without_a_bill_is_for_accounts_and_nobody_else(self):
		receipt = self.count(self.plain_order(4), good=4, bad=0)
		[row] = self.in_group("bills")
		self.assertEqual(row["title"], f"Write down the bill of {WHO}")
		self.assertEqual(row["line"], f"Purchase Receipt {receipt} · 4 {X} Claw Hammer")
		self.assertEqual(
			(row["action"]["kind"], row["action"]["method"], row["action"]["name"]),
			("make", bills.MAKE_BILL, receipt),
		)
		for user in (self.keeper, self.buyer, self.seller):
			groups = self.groups(user)
			self.assertNotIn("bills", groups)
			self.assertNotIn("pay", groups)
		# On the delivery itself: accounts have the press, whoever received it is finished.
		task = self.banner(self.accounts, PR, receipt)["task"]
		self.assertEqual(task["action"]["method"], bills.MAKE_BILL)
		task = self.banner(self.keeper, PR, receipt)["task"]
		self.assertIsNone(task["action"])
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, bills.bill_for, receipt)

	def test_the_bill_is_written_booked_and_paid(self):
		receipt = self.count(self.plain_order(4), good=4, bad=0)
		line = {"item_code": self.item, "purchase_receipt": receipt}
		banner = as_user(self.accounts, guided.banner, bills.BILL, None, erp.COMPANY, [line], None, WHO)
		task = banner["task"]
		self.assertEqual(
			task["title"], "Compare it with the supplier's bill, write its number and day, then save"
		)
		self.assertEqual((task["action"]["kind"], task["action"]["label"]), ("save", "Save the bill"))
		self.assertEqual((banner["back"]["doctype"], banner["back"]["name"]), (PR, receipt))

		bill = self.bill(receipt, submit=False, bill_no=None)
		# The draft is the one thing to do now, not the delivery beside it.
		[row] = self.in_group("bills")
		self.assertEqual((row["action"]["kind"], row["action"]["name"]), ("open", bill.name))
		task = self.on(bill.name)
		self.assertEqual((task["action"]["kind"], task["action"]["label"]), ("submit", "Book the bill"))
		self.assertIn("Supplier Invoice No is empty", task["why"])
		self.assertIn("Nothing is paid by it.", task["action"]["does"])
		frappe.db.set_value(bills.BILL, bill.name, "bill_no", "B-7")
		self.assertNotIn("Supplier Invoice No is empty", self.on(bill.name)["why"])

		# Somebody else has the list from before open: the same draft opens, and later nothing.
		self.assertEqual(as_user(self.accounts, bills.bill_for, receipt).name, bill.name)
		as_user(self.accounts, frappe.get_doc(bills.BILL, bill.name).submit)
		self.refused(bills.bill_for, receipt)
		self.assertEqual(self.in_group("bills"), [])
		[row] = self.in_group("pay")
		self.assertTrue(row["title"].startswith("Pay "), row["title"])
		self.assertTrue(row["title"].endswith(f" to {WHO}"), row["title"])
		self.assertIn("supplier's number B-7", row["line"])
		task = self.on(bill.name)
		self.assertEqual(task["title"], f"Pay {WHO} when it is due")
		self.assertEqual((task["action"]["method"], task["action"]["name"]), (bills.MAKE_PAYMENT, bill.name))
		frappe.db.set_value(bills.BILL, bill.name, "due_date", add_days(nowdate(), -2))
		task = self.on(bill.name)
		self.assertEqual(task["title"], f"Pay {WHO}")
		self.assertIn("that day has passed", task["why"])

		payment = self.pay(bill.name, submit=False)
		[row] = self.in_group("pay")
		self.assertEqual((row["action"]["kind"], row["action"]["name"]), ("open", payment.name))
		self.assertEqual(self.on(bill.name)["action"]["name"], payment.name)
		banner = self.banner(self.accounts, bills.PAYMENT, payment.name)
		self.assertEqual(banner["task"]["action"]["label"], "The money has gone out")
		self.assertIn(payment.paid_from, banner["task"]["why"])
		self.assertEqual((banner["back"]["doctype"], banner["back"]["name"]), (bills.BILL, bill.name))
		self.assertEqual(as_user(self.accounts, bills.payment_for, bill.name).name, payment.name)
		as_user(self.accounts, payment.submit)
		self.refused(bills.payment_for, bill.name)
		self.assertEqual(self.in_group("pay"), [])
		self.assertEqual(self.on(bill.name)["title"], "This bill is paid")
		self.assertEqual(
			self.banner(self.accounts, bills.PAYMENT, payment.name)["task"]["title"], "The payment is booked"
		)

	def test_the_next_bill_is_named_once_one_is_booked_and_once_one_is_paid(self):
		first, second = (self.count(self.plain_order(4), good=4, bad=0) for _each in range(2))
		rows = self.in_group("bills")
		self.assertEqual([row["record"] for row in rows], [first, second])

		def next_in(group, record):
			return as_user(self.accounts, buying.next_in, group, record, "[]", 1)

		bill = self.bill(first)
		found = next_in("bills", first)
		self.assertEqual((found["left"], found["next"]["record"]), (1, second))
		self.assertEqual(found["next"]["action"], rows[1]["action"])
		other = self.bill(second)
		self.assertEqual(next_in("bills", second), {"title": buying.GROUPS["bills"], "left": 0, "next": None})
		self.pay(bill.name)
		self.assertEqual(next_in("pay", bill.name)["next"]["record"], other.name)

	def test_a_bill_on_hold_and_one_for_no_goods(self):
		bill = self.bill(self.count(self.plain_order(4), good=4, bad=0))
		frappe.db.set_value(bills.BILL, bill.name, {"on_hold": 1, "release_date": add_days(nowdate(), 5)})
		self.assertEqual(self.in_group("pay"), [])
		task = self.on(bill.name)
		self.assertEqual((task["title"], task["action"]), ("This bill is on hold", None))
		# Rent or a repair has no delivery behind it, and stays as ERPNext has it.
		self.assertIsNone(
			as_user(self.accounts, guided.banner, bills.BILL, None, erp.COMPANY, [{"item_code": self.item}])
		)
		# So does a bill between two companies of our own.
		frappe.db.set_value(PR, bill.items[0].purchase_receipt, {"is_internal_supplier": 1})
		self.assertEqual(self.in_group("bills"), [])

	def test_the_price_that_was_agreed(self):
		receipt = self.count(self.plain_order(4), good=4, bad=0)
		line = {"item_code": self.item, "purchase_receipt": receipt}

		def told():
			return as_user(self.accounts, guided.banner, bills.BILL, None, erp.COMPANY, [line], None, WHO)[
				"task"
			]["help"]

		self.assertTrue(any("Ask the buyer before you change it" in words for words in told()))
		frappe.db.set_single_value("Buying Settings", "maintain_same_rate", 1)
		self.assertTrue(
			any("ERPNext keeps the price of the Purchase Order here" in words for words in told())
		)


class TestGoodsThatWentBack(BillsCase):
	def test_before_the_bill_they_are_billed_only_where_the_paper_charges_them(self):
		receipt = self.count(self.plain_order(5), good=3, bad=2)
		self.assertEqual(bills._left([receipt]), {receipt: (5, 0)})
		frappe.db.set_single_value("Buying Settings", ALL, 0)
		self.assertEqual(bills._left([receipt]), {receipt: (3, 0)})
		frappe.db.set_single_value("Buying Settings", ALL, 1)
		back = self.back(receipt).name
		self.assertEqual(bills._left([receipt]), {receipt: (3, 0)})
		self.assertEqual((bills.to_write([receipt]), bills.to_credit([back])), ([receipt], []))
		line = {"item_code": self.item, "purchase_receipt": receipt}
		task = as_user(self.accounts, guided.banner, bills.BILL, None, erp.COMPANY, [line], None, WHO)["task"]
		self.assertIn(f"2 {X} Claw Hammer went back to the supplier.", task["help"][0])

	def test_after_a_bill_that_is_open_the_debit_note_lowers_it(self):
		receipt = self.count(self.plain_order(5), good=3, bad=2)
		bill = self.bill(receipt)
		self.assertEqual((flt(bill.grand_total), self.owed(bill.name)), (50, 50))
		back = self.back(receipt).name
		self.assertEqual(bills._left([receipt]), {receipt: (0, 2)})
		[row] = self.in_group("bills")
		self.assertEqual(row["title"], f"Write the debit note for what went back to {WHO}")
		self.assertIn(f"2 {X} Claw Hammer", row["line"])
		self.assertIn("that much less is paid", self.new_note(back, bill.name)["why"])
		# The bill itself does not ask for the whole amount meanwhile.
		task = self.on(bill.name)
		self.assertEqual(
			(task["title"], task["action"]["label"]),
			("Take off what went back before you pay", "Write the debit note"),
		)

		note = self.bill(back, submit=False)
		self.assertEqual((note.is_return, note.return_against), (1, bill.name))
		self.assertEqual(note.items[0].purchase_invoice_item, bill.items[0].name)
		[row] = self.in_group("bills")
		self.assertEqual(row["title"], f"Check what {WHO} takes off, then book the debit note")
		task = self.on(note.name)
		self.assertEqual(task["action"]["label"], "Book the debit note")
		self.assertIn("less.", task["action"]["does"])
		self.assertEqual(self.on(bill.name)["action"]["label"], "Finish the debit note")
		as_user(self.accounts, note.submit)
		self.assertTrue(self.on(bill.name)["title"].startswith("Pay "))
		self.assertEqual((self.owed(bill.name), self.owed(note.name)), (30, 0))
		self.assertEqual(self.on(note.name)["title"], "The debit note is booked")
		self.assertEqual(self.in_group("bills"), [])
		self.assertEqual([row["action"]["name"] for row in self.in_group("pay")], [bill.name])
		self.assertEqual(bills._left([receipt]), {receipt: (0, 0)})

	def test_what_the_supplier_replaced_needs_no_second_paper(self):
		order = self.plain_order(5)
		receipt = self.count(order, good=3, bad=2)
		self.bill(receipt)
		back = self.back(receipt).name
		self.assertEqual([row["record"] for row in self.in_group("bills")], [back])
		# Two new ones come for the two that were broken: the paper counted five, and five are here.
		new = self.count(order, good=2, bad=0)
		self.assertEqual(self.in_group("bills"), [])
		self.assertEqual((bills.to_write([new]), bills.to_credit([back])), ([], []))
		self.refused(bills.bill_for, new)
		told = self.banner(self.accounts, PR, new)["task"]["help"]
		self.assertTrue(any("a bill counts them already" in words for words in told), told)
		told = self.banner(self.accounts, PR, back)["task"]["help"]
		self.assertTrue(any("replaced these goods" in words for words in told), told)
		# Only whoever writes bills reads it.
		self.assertFalse(self.banner(self.keeper, PR, new)["task"].get("help"))

	def test_only_the_pieces_that_replace_others_stay_off_the_next_bill(self):
		order = self.plain_order(10)
		receipt = self.count(order, good=3, bad=2)
		self.bill(receipt)
		self.back(receipt)
		new = self.count(order, good=5, bad=0)
		[row] = self.in_group("bills")
		self.assertEqual(row["record"], new)
		line = {"item_code": self.item, "purchase_receipt": new}
		task = as_user(self.accounts, guided.banner, bills.BILL, None, erp.COMPANY, [line], None, WHO)["task"]
		self.assertIn(f"2 {X} Claw Hammer came in the place of goods that went back.", " ".join(task["help"]))
		second = self.bill(new, bill_no="B-2")
		self.assertEqual((flt(second.items[0].qty), flt(second.grand_total)), (3, 30))
		self.assertEqual(self.in_group("bills"), [])
		# The last two of the order come: they are billed, and nothing is asked for twice.
		last = self.count(order, good=2, bad=0)
		self.assertEqual([row["record"] for row in self.in_group("bills")], [last])
		self.assertEqual(flt(self.bill(last, bill_no="B-3").items[0].qty), 2)
		self.assertEqual(self.in_group("bills"), [])

	def test_after_the_debit_note_the_goods_that_come_instead_are_billed(self):
		order = self.plain_order(5)
		receipt = self.count(order, good=3, bad=2)
		self.bill(receipt)
		note = self.bill(self.back(receipt).name)
		new = self.count(order, good=2, bad=0)
		self.assertEqual([row["record"] for row in self.in_group("bills")], [new])
		line = {"item_code": self.item, "purchase_receipt": new}
		task = as_user(self.accounts, guided.banner, bills.BILL, None, erp.COMPANY, [line], None, WHO)["task"]
		self.assertIn(f"Debit note {note.name} took off goods", " ".join(task["help"]))
		# ERPNext refused it for as long as the debit note left the order fully billed.
		self.assertEqual(self.bill(new, bill_no=None).docstatus, 1)
		self.assertEqual(self.in_group("bills"), [])

	def test_after_a_bill_that_is_paid_the_supplier_owes_the_money(self):
		receipt = self.count(self.plain_order(5), good=3, bad=2)
		bill = self.bill(receipt)
		self.pay(bill.name)
		back = self.back(receipt).name
		self.assertIn("was paid already, so the supplier owes us", self.new_note(back, bill.name)["why"])
		note = self.bill(back, submit=False)
		self.assertIn("then owes us", self.on(note.name)["action"]["does"])
		as_user(self.accounts, note.submit)
		self.assertEqual((self.owed(bill.name), self.owed(note.name)), (0, -20))
		self.assertEqual(self.on(bill.name)["title"], "Nothing more is owed on this bill")
		[row] = self.in_group("pay")
		self.assertTrue(row["title"].startswith("Get back "), row["title"])
		task = self.on(note.name)
		self.assertTrue(task["title"].startswith(f"{WHO} owes us "), task["title"])
		self.assertEqual(task["action"]["label"], "Write down the money that came back")
		self.assertEqual([way["label"] for way in task["also"]], ["Open Payment Reconciliation"])
		self.assertIn("party=_Bridge+Path+Supplier", task["also"][0]["href"])

		# Before the supplier's next bill is paid, whoever pays reads what the supplier owes.
		second = self.bill(self.count(self.plain_order(4), good=4, bad=0), bill_no="B-2")
		task = self.on(second.name)
		self.assertIn(f"{WHO} owes us ", task["help"][0])
		self.assertIn(note.name, task["help"][0])
		self.assertEqual(task["also"][0]["kind"], "link")

		payment = self.pay(note.name, submit=False)
		self.assertEqual(payment.payment_type, "Receive")
		task = self.banner(self.accounts, bills.PAYMENT, payment.name)["task"]
		self.assertEqual(task["action"]["label"], "The money is here")
		as_user(self.accounts, payment.submit)
		self.assertEqual(self.owed(note.name), 0)
		self.assertFalse(self.on(second.name).get("help"))

	def test_a_lower_price_without_goods_going_back_does_not_ask_for_the_bill_again(self):
		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_debit_note

		receipt = self.count(self.plain_order(5), good=5, bad=0)
		bill = self.bill(receipt)

		def lower():
			note = make_debit_note(bill.name)
			note.items[0].update({"qty": -1, "received_qty": -1, "rate": 2, "price_list_rate": 0})
			note.insert()
			return note.submit()

		as_user(self.accounts, lower)
		self.assertEqual(frappe.db.get_value(guided.RECEIPT, receipt, "docstatus"), 1)
		self.assertEqual(bills.to_write([receipt]), [])
		self.assertEqual(self.in_group("bills"), [])

	def test_all_that_a_supplier_owes_is_added_up_and_three_are_named(self):
		notes = [frappe._dict(name=f"N-{number}", outstanding_amount=-10) for number in range(5)]
		with patch.object(bills.frappe, "get_all", return_value=notes):
			self.assertEqual(bills._open_notes("Any", "One"), (-50, "N-0, N-1, N-2 and 2 more"))

	def test_goods_of_two_bills_name_none_of_them(self):
		note = frappe._dict()
		with patch.object(bills, "_bills_of", return_value=["A", "B"]):
			bills._against(note, "R")
		self.assertEqual(note, {})
		self.assertIn("names none of them", self.new_note("R", None)["why"])


class TestWhoHasThePage(BillsCase):
	def test_accounts_have_the_tile_and_lead_with_their_own_work(self):
		self.count(self.plain_order(4), good=4, bad=0)

		def seen():
			from cetech_commerce_bridge import simple

			return permissions.has_app_permission(), simple.home()["lead"], buying.home()

		tile, lead, groups = as_user(self.accounts, seen)
		self.assertTrue(tile)
		self.assertEqual(lead, "accounts")
		self.assertEqual([group["key"] for group in groups], ["bills"])
		# ERPNext lets only a Stock Manager add freight and duty, so accounts often are one too.
		self.accounts.add_roles("Stock Manager")
		self.assertEqual(as_user(self.accounts, seen)[1], "accounts")
		self.accounts.add_roles("Stock User")
		self.assertEqual(as_user(self.accounts, seen)[1], "stock")
