# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A Medusa order's payment and addresses: Paid On from Medusa's capture, the draft Payment Entry of
``payments.py`` when its Sales Order is submitted (ADR-0010), payments that wait for a person, and the
billing and delivery addresses on the draft Sales Order.

No store is reached: the stand-in Medusa of ``test_medusa`` answers. Nothing is submitted by the store
app: each Payment Entry it makes stays a draft.
"""

import json
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_item, make_surface, make_user
from frappe.utils import add_to_date, now_datetime

from cetech_commerce_bridge import waiting_money
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa.shared_payments import KEPT_FIELDS, kept_of
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import as_user
from cetech_commerce_bridge.tests.test_medusa import CONNECTION, ORDER, SECOND, OrderCase
from cetech_commerce_bridge.woocommerce.orders import accept_payment

PAYSTACK = "pp_matlao-paystack_paystack"
MOMO = "pp_momo_momo"


def cash(company):
	return frappe.db.get_value(
		"Account", {"company": company, "account_type": "Cash", "is_group": 0}, "name", order_by="creation"
	)


def third_company():
	"""A company the connection names nowhere, as one that sells from its Medusa stock location only."""
	name = "_Bridge Third Company"
	if not frappe.db.exists("Company", name):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": name,
				"abbr": "BT3",
				"default_currency": erp.currency(),
				"country": frappe.db.get_value("Company", erp.COMPANY, "country"),
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)
	return name


def paystack(amount, reference="T-REF-1", captured="2026-12-14T09:05:00.000Z", refunds=None):
	return {
		"id": "pay_" + reference.replace("-", ""),
		"amount": amount,
		"currency_code": erp.currency().lower(),
		"provider_id": PAYSTACK,
		"captured_at": captured,
		"canceled_at": None,
		"data": {
			"paystackTxRef": reference,
			"paystackTxData": {
				"reference": reference,
				"ip_address": "10.9.9.9",
				"authorization": {"last4": "4081", "bin": "408408"},
			},
		},
		"refunds": refunds or [],
	}


ACCRA = {
	"first_name": "Ama",
	"last_name": "Mensah",
	"address_1": "12 Oxford Street",
	"address_2": "GA-123-4567",
	"city": "Accra",
	"province": "Greater Accra",
	"country_code": "gh",
	"phone": "0200000000",
}


class MedusaPaymentCase(OrderCase):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Country", {"code": "gh"}):
			frappe.get_doc({"doctype": "Country", "country_name": "Ghana", "code": "gh"}).insert(
				ignore_permissions=True
			)

	def paid(self, number="order_ONE", payments=None, paint=False, **extra):
		record = self.order(number, payment="captured", paint=paint)
		total = 1050 if paint else 930
		record["payment_collections"] = [
			{"id": "pay_col_" + number, "status": "completed", "payments": payments or [paystack(total)]}
		]
		record.update(extra)
		return record

	def switch_on(self, *rows):
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.make_payment_entries = 1
		connection.set("payment_accounts", [])
		for method, company in rows or (("Paystack", erp.COMPANY),):
			connection.append("payment_accounts", {"payment_method": method, "account": cash(company)})
		connection.save(ignore_permissions=True)
		return connection

	def made(self, number="order_ONE"):
		medusa_orders.read_orders(self.store.name, commit=False)
		parts = self.parts(number)
		states = [medusa_orders.make_sales_order(part.name) for part in parts]
		return parts, states

	def sales_order(self, part):
		return frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, part.name, "sales_order"))

	def notes(self, sales_order):
		return " ".join(
			frappe.get_all(
				"Comment",
				filters={"reference_doctype": "Sales Order", "reference_name": sales_order.name},
				pluck="content",
			)
		)


class TestPaidOn(MedusaPaymentCase):
	def test_a_captured_paystack_order_is_paid_when_medusa_captured_it(self):
		self.paid()
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.MADE])
		order = frappe.get_doc(ORDER, part.name)
		self.assertEqual(str(order.date_paid), "2026-12-14 09:05:00")
		self.assertEqual((order.payment_method, order.payment_method_title), (PAYSTACK, "Paystack"))
		self.assertEqual(order.transaction_id, "T-REF-1")
		self.assertFalse(order.payment_problem)
		# Paystack's own data (card, IP address) is not kept: the amount, the times and the reference are.
		kept = json.loads(order.store_record)
		self.assertNotIn("4081", order.store_record)
		self.assertNotIn("10.9.9.9", order.store_record)
		self.assertEqual(kept["payment_collections"][0]["payments"][0]["reference"], "T-REF-1")

	def test_an_order_only_authorized_has_no_date_paid(self):
		payment = {**paystack(930), "provider_id": medusa_orders.MANUAL_PAYMENT, "captured_at": None}
		payment["data"] = {}
		self.paid(payments=[payment])
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.MADE])
		order = frappe.get_doc(ORDER, part.name)
		self.assertIsNone(order.date_paid)
		self.assertEqual(order.payment_method_title, "Manual payment")

	def test_manual_mobile_money_waits_until_the_shop_s_staff_confirm_it(self):
		"""Medusa authorizes ``pp_momo_momo`` when the order is placed, before any money is sent."""
		payment = {**paystack(930), "provider_id": MOMO, "captured_at": None, "data": {}}
		record = self.paid(payments=[payment])
		record["payment_status"] = "authorized"
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.WAITING])
		waiting = frappe.get_doc(ORDER, part.name)
		self.assertIsNone(waiting.sales_order)
		self.assertIn("Momo", waiting.problem)
		self.assertIn("confirms or refuses the payment in the shop's own admin", waiting.problem)
		self.assertTrue(waiting_money.waits(waiting))
		self.assertIn(part.name, waiting_money.names(500))
		# Its units are still held for every store's stock figure.
		self.assertEqual(medusa_orders.open_orders([self.front], {self.drill}), {self.drill: 2})
		# Staff confirm: Medusa captures it, with the transaction ID as its reference.
		payment.update(captured_at="2026-12-14T09:20:00.000Z", data={"reference": "MOMO-778"})
		record["payment_status"] = "captured"
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.MADE])
		order = frappe.get_doc(ORDER, part.name)
		self.assertEqual(
			(str(order.date_paid), order.transaction_id, order.payment_method_title, order.problem),
			("2026-12-14 09:20:00", "MOMO-778", "Momo", None),
		)

	def test_manual_mobile_money_that_ran_out_is_not_for_erpnext(self):
		payment = {**paystack(930), "provider_id": MOMO, "captured_at": None, "data": {}}
		record = self.paid(payments=[payment])
		record["payment_status"] = "authorized"
		self.made()
		record.update(status="canceled", payment_status="canceled")
		[part], _states = self.made()
		# Refused or run out: it no longer says that it waits for its money.
		self.assertEqual(
			frappe.db.get_value(ORDER, part.name, ["intake_state", "sales_order", "problem"]),
			(medusa_orders.NOT_FOR_ERPNEXT, None, None),
		)
		self.assertFalse(waiting_money.waits(frappe.get_doc(ORDER, part.name)))

	def test_an_order_without_payments_read_as_before(self):
		self.order(paint=False)
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.MADE])
		self.assertIsNone(frappe.db.get_value(ORDER, part.name, "date_paid"))


class TestPaymentsThatWaitForAPerson(MedusaPaymentCase):
	def test_less_captured_than_the_total_waits_until_a_person_says_it_is_right(self):
		self.paid(payments=[paystack(500)])
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.NEEDS_A_PERSON])
		order = frappe.get_doc(ORDER, part.name)
		self.assertTrue(order.payment_problem)
		self.assertIsNone(order.date_paid)
		self.assertIn("captured 500.00", order.problem)
		self.assertEqual(accept_payment(part.name, "Checked in Paystack"), medusa_orders.WAITING)
		# Read again, the order stays checked, and its draft is made.
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertFalse(frappe.db.get_value(ORDER, part.name, "payment_problem"))
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)

	def test_part_captured_or_part_refunded_goes_on_once_a_person_says_it_is_right(self):
		"""Medusa's own states for them were not taken, so pressing The payment is right led nowhere."""
		refund = [{"id": "ref_1", "amount": 100}]
		for number, status, payment in (
			("order_ONE", "partially_captured", paystack(500, reference="T-1")),
			("order_TWO", "partially_refunded", paystack(930, reference="T-2", refunds=refund)),
		):
			self.paid(number, payments=[payment], payment_status=status)
			[part], states = self.made(number)
			self.assertEqual(states, [medusa_orders.NEEDS_A_PERSON], status)
			self.assertTrue(frappe.db.get_value(ORDER, part.name, "payment_problem"))
			accept_payment(part.name, "Checked in Paystack")
			medusa_orders.read_orders(self.store.name, commit=False)
			self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE, status)

	def test_paystack_without_a_reference_waits(self):
		payment = paystack(930)
		payment["data"] = {}
		self.paid(payments=[payment])
		_parts, states = self.made()
		self.assertEqual(states, [medusa_orders.NEEDS_A_PERSON])

	def test_a_reference_on_another_order_waits(self):
		self.paid("order_ONE")
		self.paid("order_TWO")
		self.assertEqual(self.made("order_ONE")[1], [medusa_orders.MADE])
		[part] = self.parts("order_TWO")
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.NEEDS_A_PERSON)
		self.assertIn("also on store order", frappe.db.get_value(ORDER, part.name, "problem"))

	def test_one_payment_for_two_companies_waits_for_a_person(self):
		self.paid(paint=True)
		parts, states = self.made()
		self.assertEqual(len(parts), 2)
		self.assertEqual(states, [medusa_orders.NEEDS_A_PERSON] * 2)
		self.assertIn("two companies", frappe.db.get_value(ORDER, parts[0].name, "problem"))


class TestOnePaymentForSeveralCompanies(MedusaPaymentCase):
	"""The first company is paid for the whole basket and owes the second its part (Frank, 24 Dec 2026)."""

	def setUp(self):
		super().setUp()
		self.held = self.account(SECOND, "Online payments held for us", "Asset", "Bank")
		self.owed = self.account(erp.COMPANY, "Owed for online sales", "Liability", "")

	def account(self, company, label, root, kind):
		if found := frappe.db.get_value("Account", {"account_name": label, "company": company}):
			return found
		parent = frappe.db.get_value(
			"Account",
			{"company": company, "root_type": root, "is_group": 1, "parent_account": ("is", "set")},
			order_by="lft",
		)
		values = {"account_name": label, "company": company, "parent_account": parent, "account_type": kind}
		return frappe.get_doc({"doctype": "Account", **values}).insert(ignore_permissions=True).name

	def share(self, **line):
		connection = self.switch_on()
		connection.append(
			"shared_payments",
			{
				"medusa_sales_channel": self.channel,
				"collecting_company": erp.COMPANY,
				"company": SECOND,
				"held_account": self.held,
				"owed_account": self.owed,
				**line,
			},
		)
		connection.save(ignore_permissions=True)
		return connection

	@property
	def channel(self):
		return "sc_SHARED"

	def basket(self, **extra):
		return self.paid(paint=True, **{"sales_channel_id": self.channel, **extra})

	def second_part(self, parts):
		[part] = [row for row in parts if frappe.db.get_value(ORDER, row.name, "order_company") == SECOND]
		return part

	def submitted(self, part, seller=None):
		sales_order = self.sales_order(part)
		if seller:
			as_user(seller, lambda: frappe.get_doc("Sales Order", sales_order.name).submit())
		else:
			sales_order.submit()
		return sales_order, frappe.get_doc(ORDER, part.name)

	def test_each_company_s_part_is_booked_and_what_is_owed_too(self):
		self.share()
		self.basket()
		parts, states = self.made()
		self.assertEqual(states, [medusa_orders.MADE] * 2)
		second = self.second_part(parts)
		[first] = [part for part in parts if part.name != second.name]
		_sales_order, order = self.submitted(first)
		entry = frappe.get_doc("Payment Entry", order.payment_entry)
		self.assertEqual((entry.paid_to, entry.paid_amount), (cash(erp.COMPANY), 930))
		self.assertIsNone(order.owed_entry)

		# By sales staff, who have no right to payments or to the books of either company.
		seller = make_user("shared.seller@example.test", "Sales User")
		sales_order, order = self.submitted(second, seller)
		entry = frappe.get_doc("Payment Entry", order.payment_entry)
		self.assertEqual(
			(entry.docstatus, entry.company, entry.paid_to, entry.paid_amount), (0, SECOND, self.held, 120)
		)
		owed = frappe.get_doc("Journal Entry", order.owed_entry)
		self.assertEqual((owed.docstatus, owed.company), (0, erp.COMPANY))
		self.assertEqual((str(owed.posting_date), owed.cheque_no), ("2026-12-14", "T-REF-1"))
		self.assertEqual(
			[(row.account, row.debit, row.credit) for row in owed.accounts],
			[(cash(erp.COMPANY), 120, 0), (self.owed, 0, 120)],
		)
		self.assertIn(owed.name, self.notes(sales_order))
		# A person can submit both.
		entry.submit()
		owed.submit()

	def kept(self):
		"""3% of the goods is kept, and the seller bears a payment fee of 2%."""
		income = self.account(erp.COMPANY, "Share of online sales", "Income", "")
		fees = self.account(erp.COMPANY, "Payment fees", "Expense", "")
		share, fee = (self.account(SECOND, name, "Expense", "") for name in ("Share kept", "Fees borne"))
		return income, fees, share, fee

	def test_a_share_kept_and_a_fee_come_off_what_is_owed(self):
		income, fees, share, fee = self.kept()
		self.share(
			share_percent=3,
			share_income_account=income,
			share_cost_account=share,
			fee_percent=2,
			fee_recovered_account=fees,
			fee_cost_account=fee,
		)
		self.basket()
		parts, _states = self.made()
		sales_order, order = self.submitted(self.second_part(parts))
		entry = frappe.get_doc("Payment Entry", order.payment_entry)
		# The customer paid 120: 3.60 is kept of the goods, 2.40 is the fee.
		self.assertEqual((entry.paid_amount, entry.references[0].allocated_amount), (114, 120))
		self.assertEqual([(row.account, row.amount) for row in entry.deductions], [(share, 3.6), (fee, 2.4)])
		owed = frappe.get_doc("Journal Entry", order.owed_entry)
		self.assertEqual(
			[(row.account, row.debit, row.credit) for row in owed.accounts],
			[(cash(erp.COMPANY), 120, 0), (self.owed, 0, 114), (income, 0, 3.6), (fees, 0, 2.4)],
		)
		entry.submit()
		owed.submit()
		sales_order.reload()
		self.assertEqual(sales_order.advance_paid, 120)

	def test_the_share_leaves_out_tax_and_delivery_and_the_fee_does_not(self):
		order = frappe._dict(total=1000, total_tax=150, shipping_total=50)
		line = frappe._dict(dict.fromkeys(KEPT_FIELDS), share_percent=3, fee_percent=2)
		self.assertEqual([row[0] for row in kept_of(order, line, 1000)], [24, 20])
		self.assertEqual([row[0] for row in kept_of(order, line, 500)], [12, 10])

	def test_a_share_needs_its_accounts(self):
		income, _fees, share, _fee = self.kept()
		for line in (
			{"share_percent": 3},
			{"share_percent": 3, "share_income_account": share, "share_cost_account": share},
			{"share_percent": -1, "share_income_account": income, "share_cost_account": share},
			{"share_percent": 100, "share_income_account": income, "share_cost_account": share},
		):
			with self.subTest(line), self.assertRaises(frappe.ValidationError):
				self.share(**line)

	def test_goods_of_the_second_company_alone_are_owed_to_it_too(self):
		self.share()
		record = self.basket(payments=[paystack(120)])
		record["items"] = [row for row in record["items"] if row["total"] == 120]
		record.update(shipping_methods=[], total=120)
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.MADE])
		_sales_order, order = self.submitted(part)
		self.assertEqual(frappe.db.get_value("Payment Entry", order.payment_entry, "paid_to"), self.held)
		self.assertEqual(frappe.db.get_value("Journal Entry", order.owed_entry, "total_debit"), 120)

	def test_another_shop_waits_for_a_person_as_before(self):
		self.share()
		self.basket(sales_channel_id="sc_ANOTHER")
		_parts, states = self.made()
		self.assertEqual(states, [medusa_orders.NEEDS_A_PERSON] * 2)

	def test_parts_that_do_not_come_to_what_was_paid_wait(self):
		self.share()
		self.basket(payments=[paystack(1060)])
		parts, states = self.made()
		self.assertEqual(states, [medusa_orders.NEEDS_A_PERSON] * 2)
		self.assertIn("1060.00", frappe.db.get_value(ORDER, parts[0].name, "problem"))

	def test_a_card_charged_in_another_currency_waits_and_is_never_booked_twice(self):
		self.share()
		payment = paystack(1050)
		payment["data"]["cetech_charge"] = {"currency": "XOF", "amount": 10500, "rate": 10}
		self.basket(payments=[payment])
		parts, states = self.made()
		self.assertEqual(states, [medusa_orders.NEEDS_A_PERSON] * 2)
		for part in parts:
			accept_payment(part.name, "Looked at in Paystack")
			self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
			sales_order, order = self.submitted(part)
			self.assertEqual((order.payment_entry, order.owed_entry), (None, None))
			self.assertIn("charged", self.notes(sales_order))

	def test_without_an_account_of_the_company_that_is_paid_nothing_is_made(self):
		connection = self.share()
		connection.set("payment_accounts", [])
		connection.append("payment_accounts", {"payment_method": "Paystack", "account": cash(SECOND)})
		connection.save(ignore_permissions=True)
		self.basket()
		parts, _states = self.made()
		sales_order, order = self.submitted(self.second_part(parts))
		self.assertEqual((order.payment_entry, order.owed_entry), (None, None))
		self.assertIn("none of its accounts", self.notes(sales_order))

	def test_a_deleted_draft_is_forgotten(self):
		self.share()
		self.basket()
		parts, _states = self.made()
		_sales_order, order = self.submitted(self.second_part(parts))
		frappe.delete_doc("Journal Entry", order.owed_entry, ignore_permissions=True)
		self.assertIsNone(frappe.db.get_value(ORDER, order.name, "owed_entry"))

	def test_if_the_second_draft_is_refused_neither_is_left(self):
		self.share()
		self.basket()
		parts, _states = self.made()
		with patch(
			"cetech_commerce_bridge.payments.make_owed_entry", side_effect=frappe.ValidationError("no")
		):
			sales_order, order = self.submitted(self.second_part(parts))
		self.assertIsNone(order.payment_entry)
		self.assertFalse(
			frappe.db.exists("Payment Entry Reference", {"reference_name": sales_order.name, "docstatus": 0})
		)

	def test_wrong_lines_are_refused(self):
		for line in (
			{"company": erp.COMPANY},
			{"held_account": cash(erp.COMPANY)},
			{"owed_account": self.held},
			{"owed_account": cash(erp.COMPANY)},
		):
			with self.subTest(line), self.assertRaises(frappe.ValidationError):
				self.share(**line)
		connection = self.share()
		connection.make_payment_entries = 0
		with self.assertRaises(frappe.ValidationError):
			connection.save(ignore_permissions=True)


class TestTheStoreChangesAnOrderAfterItsDraft(MedusaPaymentCase):
	def state(self, part):
		return frappe.db.get_value(
			ORDER, part.name, ["intake_state", "payment_problem", "problem", "refunded_total"], as_dict=True
		)

	def test_a_refund_of_a_part_waits_for_a_person_until_the_payment_is_right(self):
		record = self.paid()
		[part], _states = self.made()
		payment = record["payment_collections"][0]["payments"][0]
		payment["refunds"] = [{"id": "ref_1", "amount": 100}]
		record["payment_status"] = "partially_refunded"
		medusa_orders.read_orders(self.store.name, commit=False)
		found = self.state(part)
		self.assertEqual((found.intake_state, found.payment_problem), (medusa_orders.NEEDS_A_PERSON, 1))
		self.assertIn("refunded 100.00", found.problem)
		# Read again with something else changed at the store: it still waits.
		record["fulfillment_status"] = "fulfilled"
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual(self.state(part).payment_problem, 1)
		self.assertEqual(accept_payment(part.name, "Line taken off"), medusa_orders.MADE)
		record["fulfillment_status"] = "delivered"
		medusa_orders.read_orders(self.store.name, commit=False)
		found = self.state(part)
		self.assertEqual((found.intake_state, found.payment_problem), (medusa_orders.MADE, 0))
		# A second refund is a new question.
		payment["refunds"].append({"id": "ref_2", "amount": 50})
		medusa_orders.read_orders(self.store.name, commit=False)
		found = self.state(part)
		self.assertEqual((found.intake_state, found.refunded_total), (medusa_orders.NEEDS_A_PERSON, 150))

	def test_a_total_changed_at_the_store_waits_for_a_person(self):
		record = self.paid()
		[part], _states = self.made()
		record["items"][0]["total"] += 60
		medusa_orders.read_orders(self.store.name, commit=False)
		found = self.state(part)
		self.assertEqual((found.intake_state, found.payment_problem), (medusa_orders.NEEDS_A_PERSON, 1))
		self.assertIn("930.00", found.problem)
		self.assertIn("990.00", found.problem)

	def test_an_order_read_again_unchanged_stays_made(self):
		self.paid()
		[part], _states = self.made()
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual(self.state(part).intake_state, medusa_orders.MADE)

	def test_an_order_dealt_with_by_hand_is_not_asked_about_again_when_it_is_read_again(self):
		# Found on the practice system, 26 Dec 2026: staff dealt with a refunded order by hand, the
		# shop changed something else on it, and its page asked for the payment check once more, with
		# a button that would have put the order back to work.
		from cetech_commerce_bridge import simple
		from cetech_commerce_bridge.woocommerce.orders import deal_with

		record = self.paid()
		[part], _states = self.made()
		payment = record["payment_collections"][0]["payments"][0]
		payment["refunds"] = [{"id": "ref_1", "amount": 100}]
		record["payment_status"] = "partially_refunded"
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual(self.state(part).intake_state, medusa_orders.NEEDS_A_PERSON)
		deal_with(part.name, "Credit note made by hand")
		found = self.state(part)
		self.assertEqual((found.intake_state, found.payment_problem), (medusa_orders.DEALT_WITH, 0))
		# Something else changes at the store: the refund that was dealt with is not a new question.
		record["fulfillment_status"] = "fulfilled"
		medusa_orders.read_orders(self.store.name, commit=False)
		found = self.state(part)
		self.assertEqual((found.intake_state, found.payment_problem), (medusa_orders.DEALT_WITH, 0))
		step = simple.next_step(frappe.get_doc(ORDER, part.name))
		self.assertNotEqual(step["title"], "Check the payment")
		self.assertNotIn("accept_payment", [button.get("action") for button in step["buttons"]])
		# A second refund is a new question, also for an order that was dealt with.
		payment["refunds"].append({"id": "ref_2", "amount": 50})
		medusa_orders.read_orders(self.store.name, commit=False)
		found = self.state(part)
		self.assertEqual(
			(found.intake_state, found.payment_problem, found.refunded_total),
			(medusa_orders.NEEDS_A_PERSON, 1, 150),
		)

	def test_a_dealt_with_order_that_an_older_reading_left_with_a_payment_check_asks_for_nothing(self):
		from cetech_commerce_bridge import simple
		from cetech_commerce_bridge.guided import orders as guided_orders
		from cetech_commerce_bridge.woocommerce.orders import deal_with

		# An order nobody collected: its Sales Order cancelled, then cancelled and refunded at the shop.
		record = self.paid()
		[part], _states = self.made()
		sales_order = self.sales_order(part)
		sales_order.submit()
		sales_order.cancel()
		payment = record["payment_collections"][0]["payments"][0]
		payment["refunds"] = [{"id": "ref_1", "amount": 930}]
		record.update(status="canceled", payment_status="refunded")
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual(self.state(part).intake_state, medusa_orders.NEEDS_A_PERSON)
		deal_with(part.name, "Never collected: cancelled here and at the shop")
		# As a reading before this repair left it: dealt with, and its payment to check again.
		frappe.db.set_value(ORDER, part.name, "payment_problem", 1, update_modified=False)
		order = frappe.get_doc(ORDER, part.name)
		step = simple.next_step(order)
		self.assertEqual(step["title"], "Dealt with by hand")
		self.assertEqual(step["why"], "Never collected: cancelled here and at the shop")
		self.assertEqual(step["buttons"], [])
		first = guided_orders.path(order)["steps"][0]
		self.assertNotIn("its payment needs checking", first["note"])
		# The press itself is refused too, and the order stays where the person left it.
		with self.assertRaises(frappe.ValidationError) as refused:
			accept_payment(part.name, "Pressed from an old page")
		self.assertIn("dealt with by hand", str(refused.exception))
		self.assertEqual(self.state(part).intake_state, medusa_orders.DEALT_WITH)


class TestEveryFiveMinutes(MedusaPaymentCase):
	def tick(self, **values):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.update({"read_orders_hourly": 1, **values})
		doc.save(ignore_permissions=True)

	def rounds(self):
		"""The stores each round starts a reading of: (hourly, every five minutes)."""
		found = []
		for start in (medusa_orders.read_due_stores, medusa_orders.read_frequent_stores):
			with patch("cetech_commerce_bridge.medusa.orders.frappe.enqueue") as enqueue:
				start()
			found.append([call.kwargs["store"] for call in enqueue.call_args_list])
		return tuple(found)

	def test_a_ticked_store_is_read_every_five_minutes_and_then_not_hourly_as_well(self):
		import cetech_commerce_bridge.hooks as hooks

		self.assertIn(
			"cetech_commerce_bridge.medusa.orders.read_frequent_stores",
			hooks.scheduler_events["cron"]["*/5 * * * *"],
		)
		self.tick()
		self.assertEqual(self.rounds(), ([self.store.name], []))
		self.tick(read_orders_every_five_minutes=1)
		self.assertEqual(self.rounds(), ([], [self.store.name]))

	def test_it_asks_for_the_last_days_only_and_for_every_order_once_an_hour(self):
		self.tick(read_orders_every_five_minutes=1)

		def asked():
			self.medusa.calls.clear()
			medusa_orders.read_and_make(self.store.name, commit=False)
			[call] = [call for call in self.medusa.calls if call[1] == "orders"]
			return call[2]["created_at[$gte]"]

		day = medusa_orders.day_start_utc(frappe.db.get_value(CONNECTION, self.connection, "drafts_from"))
		everything = day.strftime("%Y-%m-%dT%H:%M:%S.000Z")
		frappe.db.set_value(CONNECTION, self.connection, "orders_read_until", None)
		self.assertEqual(asked(), everything)
		full = frappe.db.get_value(CONNECTION, self.connection, "orders_read_until")
		self.assertGreater(asked(), everything)
		# A short reading does not count as a reading of every order.
		self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, "orders_read_until"), full)
		# It was a reading all the same: the connection says when the store was last looked at (2 Jan 2027).
		earlier = add_to_date(now_datetime(), minutes=-10)
		frappe.db.set_value(CONNECTION, self.connection, "last_orders_on", earlier)
		asked()
		self.assertGreater(frappe.db.get_value(CONNECTION, self.connection, "last_orders_on"), earlier)
		old = add_to_date(now_datetime(), hours=-1)
		frappe.db.set_value(CONNECTION, self.connection, "orders_read_until", old)
		self.assertEqual(asked(), everything)


class TestDraftPaymentEntries(MedusaPaymentCase):
	def test_submitting_the_sales_order_makes_a_draft_payment_entry(self):
		self.switch_on()
		self.paid()
		[part], _states = self.made()
		sales_order = self.sales_order(part)
		sales_order.submit()
		entry_name = frappe.db.get_value(ORDER, part.name, "payment_entry")
		self.assertTrue(entry_name)
		entry = frappe.get_doc("Payment Entry", entry_name)
		self.assertEqual(entry.docstatus, 0)
		self.assertEqual(
			(entry.company, entry.paid_to, entry.paid_amount), (erp.COMPANY, cash(erp.COMPANY), 930)
		)
		self.assertEqual(entry.reference_no, "T-REF-1")
		self.assertEqual(str(entry.posting_date), "2026-12-14")
		self.assertEqual(
			[(row.reference_name, row.allocated_amount) for row in entry.references],
			[(sales_order.name, 930)],
		)

	def test_an_order_only_authorized_gets_none_and_a_note_says_why(self):
		self.switch_on(("Manual payment", erp.COMPANY))
		payment = {**paystack(930), "provider_id": medusa_orders.MANUAL_PAYMENT, "captured_at": None}
		self.paid(payments=[payment])
		[part], _states = self.made()
		sales_order = self.sales_order(part)
		sales_order.submit()
		self.assertIsNone(frappe.db.get_value(ORDER, part.name, "payment_entry"))
		self.assertIn("no date it was paid", self.notes(sales_order))

	def test_a_refund_at_the_store_gets_none(self):
		self.switch_on()
		self.paid(payments=[paystack(930, refunds=[{"id": "ref_1", "amount": 100}])])
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.NEEDS_A_PERSON])
		accept_payment(part.name, "The refund was for the delivery")
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
		sales_order = self.sales_order(part)
		sales_order.submit()
		self.assertIsNone(frappe.db.get_value(ORDER, part.name, "payment_entry"))
		self.assertIn("refunded", self.notes(sales_order))

	def test_a_method_listed_for_each_company_takes_the_sales_order_s_company(self):
		connection = self.switch_on(("Paystack", SECOND), ("Paystack", erp.COMPANY))
		self.assertEqual(len(connection.payment_accounts), 2)
		self.paid()
		[part], _states = self.made()
		self.sales_order(part).submit()
		entry = frappe.db.get_value(ORDER, part.name, "payment_entry")
		self.assertEqual(frappe.db.get_value("Payment Entry", entry, "paid_to"), cash(erp.COMPANY))

	def test_a_method_listed_twice_for_one_company_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.switch_on(("Paystack", erp.COMPANY), ("paystack", erp.COMPANY))


class TestTheCompanyForOrdersBesideAccountsOfSeveralCompanies(MedusaPaymentCase):
	"""The fault of the first walk (26 Dec 2026): a Medusa store paid for several companies could not be
	given its Company for Orders, which its door for customer requests needs (``customer_requests.py``)."""

	def setUp(self):
		super().setUp()
		self.system_manager = make_user("accounts.system@example.test", "System Manager")
		frappe.get_doc("User", self.system_manager.name).add_roles("Sales User", "Accounts User")

	def give_it_a_company(self, company=erp.COMPANY, **more):
		"""As the System Manager does it on the form: the two boxes, then Save."""
		frappe.set_user(self.system_manager.name)
		try:
			connection = frappe.get_doc(CONNECTION, self.connection)
			connection.update({"order_company": company, "order_warehouse": self.front, **more})
			connection.save()
		finally:
			frappe.set_user("Administrator")
		return connection

	def surfaces(self, *companies):
		return [
			{
				"sales_surface": make_surface(f"pay_surface_{number}", f"Pay {number}", self.store.name).name,
				"company": company,
			}
			for number, company in enumerate(companies)
		]

	def test_a_store_whose_orders_are_only_read_keeps_a_method_for_each_company(self):
		self.switch_on(("Paystack", erp.COMPANY), ("Paystack", SECOND))
		connection = self.give_it_a_company()
		self.assertEqual((connection.order_company, connection.order_warehouse), (erp.COMPANY, self.front))
		# And every later save, whoever makes it.
		connection.reload()
		connection.save(ignore_permissions=True)

	def test_a_store_that_names_two_sellers_keeps_a_method_for_a_company_it_does_not_name_too(self):
		# As the Matlao store: two companies sell by their sales surfaces, a third by its stock location only.
		third = third_company()
		connection = self.switch_on(("Paystack", erp.COMPANY), ("Paystack", SECOND), ("Paystack", third))
		connection.set("medusa_surfaces", self.surfaces(erp.COMPANY, SECOND))
		connection.save(ignore_permissions=True)
		self.assertEqual(self.give_it_a_company().order_company, erp.COMPANY)

	def test_where_the_connection_names_one_company_alone_the_others_accounts_are_kept_too(self):
		# As the staging store on 26 Dec 2026: every sales surface sells for one company, and two more
		# companies are paid there, because they sell from their stock locations alone (one its own
		# goods, one the plans). Until then the save was refused, with advice nobody could follow.
		third = third_company()
		connection = self.switch_on(("Paystack", erp.COMPANY), ("Paystack", SECOND), ("Paystack", third))
		connection.set("medusa_surfaces", self.surfaces(erp.COMPANY))
		connection.save(ignore_permissions=True)
		given = self.give_it_a_company()
		self.assertEqual((given.order_company, len(given.payment_accounts)), (erp.COMPANY, 3))
		# And another company's account added later is kept as well, on every save after it.
		given.reload()
		given.append("payment_accounts", {"payment_method": "Momo", "account": cash(SECOND)})
		given.save(ignore_permissions=True)
		given.reload()
		given.save(ignore_permissions=True)
		self.assertEqual(len(given.payment_accounts), 4)

	def test_the_same_holds_with_a_market_from_the_first_save_on(self):
		market = frappe.get_doc(
			{
				"doctype": "Bridge Market",
				"market_name": "Pay market (test)",
				"country": "Ghana",
				"currency": erp.currency(),
				"order_company": erp.COMPANY,
				"order_warehouse": self.front,
			}
		).insert(ignore_permissions=True)
		connection = self.switch_on(("Paystack", erp.COMPANY), ("Paystack", SECOND))
		connection.market = market.name
		connection.save(ignore_permissions=True)
		connection.reload()
		connection.save(ignore_permissions=True)
		# One company alone on the store's lines, and the market's: a Medusa store keeps both accounts.
		connection.set("medusa_surfaces", self.surfaces(erp.COMPANY))
		connection.save(ignore_permissions=True)
		self.assertEqual(len(connection.payment_accounts), 2)

	def test_a_payment_entry_still_never_goes_into_another_company_s_account(self):
		self.switch_on(("Paystack", SECOND))
		self.give_it_a_company()
		self.paid(paint=False)
		[part], _states = self.made()
		sales_order = self.sales_order(part)
		sales_order.submit()
		self.assertIsNone(frappe.db.get_value(ORDER, part.name, "payment_entry"))
		self.assertIn("belongs to another company", self.notes(sales_order))


class TestPlansSoldByASecondCompany(MedusaPaymentCase):
	"""Matlao's paid plans (CETECH_Medusa CM-032): sold by another company than the shop, held at no stock
	location, with no delivery and no address, and paid into the shop's Paystack account."""

	def plan(self, number="order_PLAN", **extra):
		self.plan_item = make_item("MEDUSA-PLAN-PLUS", item_name="Plan Plus", is_stock_item=0).name
		self.medusa.products["prod_PLAN"] = {"company": "second", "matlao_plan": True}
		record = self.paid(number, payments=[paystack(80, reference="T-" + number)])
		self.medusa.reservations.clear()
		record.update(
			items=[
				{
					"id": "ordli_PLAN",
					"title": "Matlao Plus plan",
					"variant_sku": self.plan_item,
					"product_id": "prod_PLAN",
					"quantity": 1,
					"total": 80,
					"tax_total": 0,
					"discount_total": 0,
					"metadata": {"matlao_plan": True, "matlao_interval": "monthly"},
				}
			],
			shipping_methods=[],
			shipping_address=None,
		)
		record.update(extra)
		return record

	def test_a_plan_is_the_second_company_s_order_and_never_waits_for_a_delivery_note(self):
		self.switch_on(("Paystack", erp.COMPANY), ("Paystack", SECOND))
		self.plan()
		[part], states = self.made("order_PLAN")
		self.assertEqual(states, [medusa_orders.MADE])
		sales_order = self.sales_order(part)
		self.assertEqual((sales_order.company, sales_order.grand_total), (SECOND, 80))
		self.assertEqual(sales_order.skip_delivery_note, 1)
		self.assertIsNone(sales_order.shipping_address_name)
		sales_order.submit()
		sales_order.reload()
		self.assertEqual(sales_order.status, "To Bill")
		entry = frappe.get_doc("Payment Entry", frappe.db.get_value(ORDER, part.name, "payment_entry"))
		self.assertEqual((entry.company, entry.paid_to, entry.paid_amount), (SECOND, cash(SECOND), 80))

	def test_goods_still_wait_for_their_delivery_note(self):
		self.paid()
		[part], _states = self.made()
		self.assertEqual(self.sales_order(part).skip_delivery_note, 0)

	def test_a_service_with_a_delivery_still_waits_for_its_delivery_note(self):
		delivery = {"id": "osm_9", "name": "Delivery", "total": 0, "tax_total": 0}
		self.plan(shipping_methods=[delivery])
		[part], _states = self.made("order_PLAN")
		self.assertEqual(self.sales_order(part).skip_delivery_note, 0)

	def test_a_bundle_still_waits_for_its_delivery_note(self):
		self.plan()
		frappe.get_doc(
			{
				"doctype": "Product Bundle",
				"new_item_code": self.plan_item,
				"items": [{"item_code": self.drill, "qty": 1}],
			}
		).insert(ignore_permissions=True)
		[part], _states = self.made("order_PLAN")
		self.assertEqual(self.sales_order(part).skip_delivery_note, 0)


class TestAddresses(MedusaPaymentCase):
	def test_billing_and_delivery_addresses_go_on_the_sales_order(self):
		self.paid(
			shipping_address=ACCRA,
			billing_address={**ACCRA, "address_1": "4 Ring Road", "address_2": None},
		)
		[part], _states = self.made()
		sales_order = self.sales_order(part)
		billing = frappe.get_doc("Address", sales_order.customer_address)
		shipping = frappe.get_doc("Address", sales_order.shipping_address_name)
		self.assertEqual((billing.address_type, billing.address_line1), ("Billing", "4 Ring Road"))
		self.assertEqual(
			(shipping.address_type, shipping.address_line1, shipping.address_line2, shipping.city),
			("Shipping", "12 Oxford Street", "GA-123-4567", "Accra"),
		)
		self.assertEqual(shipping.state, "Greater Accra")
		self.assertEqual(billing.links[0].link_name, sales_order.customer)

	def test_a_delivery_address_alone_serves_for_both_and_is_used_again(self):
		self.paid("order_ONE", shipping_address=ACCRA)
		[first], _states = self.made("order_ONE")
		self.paid("order_TWO", payments=[paystack(930, reference="T-REF-2")], shipping_address=ACCRA)
		[second], _states = self.made("order_TWO")
		one, two = self.sales_order(first), self.sales_order(second)
		self.assertEqual(one.customer_address, one.shipping_address_name)
		self.assertEqual(one.shipping_address_name, two.shipping_address_name)

	def test_an_address_without_a_town_is_kept_and_says_so(self):
		"""Without it the Sales Order had no street and no phone number either."""
		self.paid(
			shipping_address={
				"first_name": "Ama",
				"address_1": "12 Oxford Street",
				"country_code": "gh",
				"phone": "0200000001",
			}
		)
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.MADE])
		address = frappe.get_doc("Address", self.sales_order(part).shipping_address_name)
		self.assertEqual(
			(address.address_line1, address.city, address.phone),
			("12 Oxford Street", "No town given", "0200000001"),
		)

	def test_an_address_that_names_no_place_is_left_off(self):
		self.paid(shipping_address={"first_name": "Ama", "country_code": "gh"})
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.MADE])
		self.assertFalse(self.sales_order(part).customer_address)

	def test_a_second_person_in_the_same_street_gets_their_own_address(self):
		self.paid("order_ONE", shipping_address=ACCRA)
		[first], _states = self.made("order_ONE")
		self.paid(
			"order_TWO",
			payments=[paystack(930, reference="T-REF-2")],
			shipping_address={**ACCRA, "first_name": "Esi", "phone": "0200000009"},
		)
		[second], _states = self.made("order_TWO")
		one, two = self.sales_order(first), self.sales_order(second)
		self.assertEqual(one.customer, two.customer)
		self.assertNotEqual(one.shipping_address_name, two.shipping_address_name)
		self.assertIn("0200000009", two.shipping_address)
