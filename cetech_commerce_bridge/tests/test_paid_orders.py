# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A paid web order whose draft Sales Order submits itself (paid_orders.py, D79).

No store is reached and no real order is read: the orders here are made up for the test, and the
stand-ins of the order tests answer. Sales Orders are ERPNext's own, submitted by ERPNext's own code.
The store app submits no Payment Entry and no invoice: each Payment Entry it makes stays a draft.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge import hooks, paid_orders
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.paid_orders import LEFT, SUBMITTED, look_at, submit_due_stores, submit_for_store
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa_payments import MedusaPaymentCase, paystack
from cetech_commerce_bridge.tests.test_orders import CONNECTION, order
from cetech_commerce_bridge.tests.test_payments import PaymentsCase
from cetech_commerce_bridge.woocommerce.orders import (
	MADE,
	NEEDS_A_PERSON,
	ORDER,
	accept_payment,
	make_sales_order,
)

LONG_AGO = "2026-01-01 00:00:00"
JOB = "cetech_commerce_bridge.paid_orders.submit_due_stores"


def goods_for(connection, pieces=1000):
	"""The shelves hold enough for every draft of this shop, as on a day when nothing is short."""
	drafts = frappe.get_all(
		ORDER, filters={"external_instance": connection, "sales_order": ("is", "set")}, pluck="sales_order"
	)
	for row in frappe.get_all(
		"Sales Order Item",
		filters={"parent": ("in", drafts or [""]), "docstatus": 0},
		fields=["item_code", "warehouse"],
	):
		if row.warehouse:
			erp.stock(row.item_code, row.warehouse, pieces)


class PaidCase(PaymentsCase):
	def tick(self, since=LONG_AGO):
		"""A System Manager ticks the box; the tests then take its moment back, so that the made-up
		orders of November count as placed after it."""
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.submit_paid_orders = 1
		connection.save(ignore_permissions=True)
		self.assertTrue(connection.submit_paid_orders_from)
		if since:
			frappe.db.set_value(CONNECTION, self.connection, "submit_paid_orders_from", since)

	def name(self, number):
		return f"{self.store}-o-{number}"

	def draft(self, number, **extra):
		"""A paid order read from the shop, with the draft Sales Order the store app made."""
		self.read(order(number, **{"payment_method": "paystack", **extra}))
		self.assertEqual(make_sales_order(self.name(number)), MADE)
		goods_for(self.connection)
		return frappe.get_doc("Sales Order", self.kept(number).sales_order)

	def kept(self, number):
		return frappe.get_doc(ORDER, self.name(number))

	def round(self):
		return submit_for_store(self.connection, commit=False)

	def comments(self, sales_order):
		return frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Sales Order",
				"reference_name": sales_order.name,
				"comment_type": "Comment",
			},
			pluck="content",
		)

	def left(self, number, sales_order, words):
		"""The order was left for a person, once, with these words on the store order and on the draft."""
		kept = self.kept(number)
		self.assertEqual(kept.self_submit_result, LEFT)
		self.assertTrue(kept.self_submit_on)
		self.assertIn(words, kept.self_submit_note)
		sales_order.reload()
		self.assertEqual(sales_order.docstatus, 0)
		said = [text for text in self.comments(sales_order) if "did not submit this Sales Order" in text]
		self.assertEqual(len(said), 1)
		self.assertIn("A person checks it and submits it.", said[0])


class TestTheTickIsOff(PaidCase):
	def test_with_the_tick_off_nothing_about_an_order_changes(self):
		sales_order = self.draft(6001)
		before = frappe.db.get_value("Sales Order", sales_order.name, ["docstatus", "modified"])
		comments = self.comments(sales_order)
		with patch.object(frappe, "enqueue") as queued:
			submit_due_stores()
		queued.assert_not_called()
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 0})
		self.assertEqual(look_at(self.name(6001)), "skipped")
		self.assertEqual(
			frappe.db.get_value("Sales Order", sales_order.name, ["docstatus", "modified"]), before
		)
		self.assertEqual(self.comments(sales_order), comments)
		kept = self.kept(6001)
		self.assertEqual((kept.intake_state, kept.self_submit_on), (MADE, None))
		self.assertFalse(kept.self_submit_result)

	def test_the_tick_starts_off_and_keeps_the_moment_it_was_set(self):
		connection = frappe.get_doc(CONNECTION, self.connection)
		self.assertEqual((connection.submit_paid_orders, connection.submit_paid_orders_from), (0, None))
		connection.submit_paid_orders = 1
		connection.save(ignore_permissions=True)
		first = connection.submit_paid_orders_from
		self.assertTrue(first)
		connection.save(ignore_permissions=True)
		self.assertEqual(connection.submit_paid_orders_from, first)
		connection.submit_paid_orders = 0
		connection.save(ignore_permissions=True)
		self.assertIsNone(connection.submit_paid_orders_from)

	def test_an_order_placed_before_the_tick_was_set_is_never_touched(self):
		sales_order = self.draft(6002)
		self.tick(since=None)
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 0})
		self.assertEqual(look_at(self.name(6002)), "skipped")
		sales_order.reload()
		self.assertEqual(sales_order.docstatus, 0)
		self.assertIsNone(self.kept(6002).self_submit_on)

	def test_only_a_system_manager_may_tick_it(self):
		seller = make_user("paid.salesmgr@example.test", "Sales Manager")
		system = make_user("paid.system@example.test", "System Manager")
		self.assertFalse(frappe.has_permission(CONNECTION, "write", doc=self.connection, user=seller.name))
		self.assertTrue(frappe.has_permission(CONNECTION, "write", doc=self.connection, user=system.name))

	def test_the_job_runs_every_five_minutes_and_only_for_a_ticked_shop_with_a_draft(self):
		self.assertIn(JOB, hooks.scheduler_events["cron"]["*/5 * * * *"])
		self.tick()
		with patch.object(frappe, "enqueue") as queued:
			submit_due_stores()
		queued.assert_not_called()
		self.draft(6003)
		with patch.object(frappe, "enqueue") as queued:
			submit_due_stores()
		queued.assert_called_once()
		self.assertEqual(queued.call_args.kwargs["connection"], self.connection)
		# In the line of both workers, so that it waits behind no long job.
		self.assertEqual(queued.call_args.kwargs["queue"], "default")


class TestAPaidOrderSubmitsItself(PaidCase):
	def setUp(self):
		super().setUp()
		self.tick()

	def test_a_paid_order_whose_draft_is_the_shops_order_is_submitted_once(self):
		sales_order = self.draft(6101)
		self.assertEqual(self.round(), {SUBMITTED: 1, LEFT: 0, "waits": 0})
		sales_order.reload()
		self.assertEqual((sales_order.docstatus, sales_order.grand_total), (1, 250))
		kept = self.kept(6101)
		self.assertEqual((kept.self_submit_result, kept.intake_state), (SUBMITTED, MADE))
		self.assertTrue(any("Submitted by the store app" in text for text in self.comments(sales_order)))
		# Looked at once: the next round finds nothing.
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 0})

	def test_money_stays_as_it_is_only_a_draft_payment_entry_is_made(self):
		self.switch_on()
		frappe.db.set_value(CONNECTION, self.connection, "submit_paid_orders_from", LONG_AGO)
		sales_order = self.draft(6102)
		self.round()
		entry = self.kept(6102).payment_entry
		self.assertTrue(entry)
		self.assertEqual(frappe.db.get_value("Payment Entry", entry, "docstatus"), 0)
		for doctype in ("Payment Entry", "Sales Invoice", "Journal Entry"):
			self.assertEqual(frappe.db.count(doctype, {"docstatus": 1, "company": sales_order.company}), 0)

	def test_without_the_payment_switch_no_payment_entry_is_made_at_all(self):
		self.draft(6103)
		self.round()
		self.assertEqual(self.kept(6103).self_submit_result, SUBMITTED)
		self.assertIsNone(self.kept(6103).payment_entry)
		self.assertEqual(frappe.db.count("Payment Entry"), 0)

	def test_an_unpaid_order_is_never_submitted_and_never_marked(self):
		cash = self.draft(6104, payment_method="cod", payment_method_title="Cash on delivery")
		frappe.db.set_value(ORDER, self.name(6104), {"date_paid": None, "transaction_id": None})
		transfer = self.draft(
			6105,
			status="on-hold",
			payment_method="bacs",
			payment_method_title="Bank transfer",
			transaction_id="",
		)
		frappe.db.set_value(ORDER, self.name(6105), "date_paid", None)
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 0})
		for number, sales_order in ((6104, cash), (6105, transfer)):
			sales_order.reload()
			self.assertEqual(sales_order.docstatus, 0)
			self.assertIsNone(self.kept(number).self_submit_on)
			self.assertFalse(any("store app" in text for text in self.comments(sales_order)))

	def test_money_that_the_shops_staff_confirmed_is_left_for_a_person_with_a_reference_too(self):
		# Mobile Money confirmed by hand may carry the reference a person typed: it is no payment
		# service's word, whatever the method is called.
		sales_order = self.draft(
			6107,
			payment_method="cetech_momo",
			payment_method_title="Mobile Money (manual)",
			transaction_id="MOMO-6107",
		)
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 1, "waits": 0})
		self.left(6107, sales_order, "not paid through a payment service the store app knows")
		self.assertIn("Mobile Money (manual)", self.kept(6107).self_submit_note)

	def test_cash_on_delivery_marked_completed_at_the_shop_is_still_left_for_a_person(self):
		sales_order = self.draft(6106, payment_method="cod", payment_method_title="Cash on delivery")
		self.round()
		self.left(6106, sales_order, "cash on delivery")

	def test_a_payment_somebody_confirmed_by_hand_is_left_for_a_person_and_not_tried_again(self):
		sales_order = self.draft(
			6107, payment_method="momo", payment_method_title="Mobile Money", transaction_id=""
		)
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 1, "waits": 0})
		self.left(6107, sales_order, "no payment reference")
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 0})
		self.assertEqual(look_at(self.name(6107)), "skipped")
		self.left(6107, sales_order, "no payment reference")

	def test_a_draft_that_is_a_cent_off_what_the_customer_paid_is_left(self):
		sales_order = self.draft(6108)
		sales_order.items[0].rate = 125.01
		sales_order.save(ignore_permissions=True)
		self.round()
		self.left(6108, sales_order, "to the cent")

	def test_a_draft_a_person_changed_is_theirs_to_submit(self):
		sales_order = self.draft(6109)
		sales_order.items[0].qty = 1
		sales_order.items[0].rate = 250
		sales_order.save(ignore_permissions=True)
		self.assertEqual(sales_order.grand_total, 250)
		self.round()
		self.left(6109, sales_order, "no longer holds exactly the Items and quantities")

	def test_an_order_the_store_app_wrote_a_warning_on_is_never_looked_at(self):
		unknown = [
			{
				"name": "Mystery",
				"product_id": 999,
				"variation_id": 0,
				"quantity": 1,
				"total": "250.00",
				"sku": "X",
			}
		]
		self.read(order(6110, lines=unknown))
		self.assertEqual(make_sales_order(self.name(6110)), NEEDS_A_PERSON)
		differs = self.read(order(6111, total="260.00"))
		self.assertTrue(differs)
		self.assertEqual(make_sales_order(self.name(6111)), NEEDS_A_PERSON)
		kept = frappe.get_doc("Sales Order", self.kept(6111).sales_order)
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 0})
		kept.reload()
		self.assertEqual(kept.docstatus, 0)
		self.assertIsNone(self.kept(6111).self_submit_on)
		self.assertIsNone(self.kept(6110).self_submit_on)

	def test_a_payment_a_person_had_to_check_is_left_for_a_person(self):
		self.draft(6112)
		# The same payment reference on a second order: a person checks it, then says it is right.
		self.read(order(6113, transaction_id="T6112", payment_method="paystack"))
		self.assertEqual(make_sales_order(self.name(6113)), NEEDS_A_PERSON)
		self.assertEqual(self.round()[SUBMITTED], 1)
		self.assertIsNone(self.kept(6113).self_submit_on)
		frappe.set_user("Administrator")
		self.assertEqual(accept_payment(self.name(6113), "Seen in Paystack: two payments"), "Waiting")
		self.assertEqual(make_sales_order(self.name(6113)), MADE)
		sales_order = frappe.get_doc("Sales Order", self.kept(6113).sales_order)
		self.round()
		self.left(6113, sales_order, "A person had to check this order's payment")

	def test_a_refund_is_left_for_a_person(self):
		sales_order = self.draft(6114)
		frappe.db.set_value(ORDER, self.name(6114), "refunded_total", 10)
		self.round()
		self.left(6114, sales_order, "refunded")

	def test_when_erpnext_refuses_the_draft_stays_with_one_comment_and_is_not_tried_again(self):
		sales_order = self.draft(6115)
		frappe.db.set_value("Customer", sales_order.customer, "disabled", 1)
		with patch.object(frappe, "log_error"):
			self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 1, "waits": 0})
		self.left(6115, sales_order, "ERPNext did not take the submit")
		frappe.db.set_value("Customer", sales_order.customer, "disabled", 0)
		# Put right or not, the store app does not try for ever: a person submits it.
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 0})
		self.left(6115, sales_order, "ERPNext did not take the submit")
		sales_order.reload()
		sales_order.submit()
		self.assertEqual(sales_order.docstatus, 1)

	def test_erpnexts_reason_ends_with_a_full_stop_before_the_next_sentence(self):
		sales_order = self.draft(6119)
		frappe.db.set_value("Customer", sales_order.customer, "disabled", 1)
		with patch.object(frappe, "log_error"):
			self.round()
		[said] = [text for text in self.comments(sales_order) if "did not submit this Sales Order" in text]
		self.assertNotIn("disabled A person", said)
		self.assertIn(". A person checks it and submits it.", said)

	def test_goods_the_till_sold_meanwhile_leave_the_order_for_a_person(self):
		"""ERPNext submits a Sales Order whatever the shelf holds: the store app looks first."""
		sales_order = self.draft(6120)
		row = sales_order.items[0]
		erp.stock(row.item_code, row.warehouse, 0)
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 1, "waits": 0})
		self.left(6120, sales_order, "The goods are not all there")
		self.assertIn(row.item_code, self.kept(6120).self_submit_note)
		# Goods come in later: it was said once, and a person submits it.
		erp.stock(row.item_code, row.warehouse, 50)
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 0})
		sales_order.reload()
		self.assertEqual(sales_order.docstatus, 0)

	def test_goods_a_submitted_order_has_asked_for_do_not_count(self):
		sales_order = self.draft(6121)
		row = sales_order.items[0]
		needed = row.stock_qty or row.qty
		erp.stock(row.item_code, row.warehouse, needed + 1, reserved=2)
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 1, "waits": 0})
		self.left(6121, sales_order, "that no other order has asked for")

	def test_exactly_enough_goods_are_enough(self):
		sales_order = self.draft(6122)
		for row in sales_order.items:
			erp.stock(row.item_code, row.warehouse, row.stock_qty or row.qty)
		self.assertEqual(self.round(), {SUBMITTED: 1, LEFT: 0, "waits": 0})

	def test_a_database_that_was_busy_is_no_refusal(self):
		from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

		sales_order = self.draft(6116)
		with patch.object(SalesOrder, "submit", side_effect=frappe.QueryDeadlockError):
			self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 1})
		self.assertIsNone(self.kept(6116).self_submit_on)
		self.assertFalse(any("store app" in text for text in self.comments(sales_order)))
		self.assertEqual(self.round()[SUBMITTED], 1)

	def test_one_order_that_cannot_be_submitted_does_not_stop_the_next(self):
		first = self.draft(
			6117, payment_method="momo", payment_method_title="Mobile Money", transaction_id=""
		)
		second = self.draft(6118)
		self.assertEqual(self.round(), {SUBMITTED: 1, LEFT: 1, "waits": 0})
		first.reload()
		second.reload()
		self.assertEqual((first.docstatus, second.docstatus), (0, 1))


class TestWhereThePaystackCheckIsOn(PaidCase):
	def setUp(self):
		super().setUp()
		self.tick()
		# The check is on for the shop. Its key is typed by its owner and plays no part here.
		frappe.db.set_value(CONNECTION, self.connection, "check_paystack", 1)

	def test_the_order_waits_until_paystack_has_answered_and_goes_when_it_agrees(self):
		sales_order = self.draft(6201)
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 1})
		self.assertIsNone(self.kept(6201).self_submit_on)
		self.assertFalse(any("store app" in text for text in self.comments(sales_order)))
		frappe.db.set_value(ORDER, self.name(6201), "paystack_result", "Agrees")
		self.assertEqual(self.round(), {SUBMITTED: 1, LEFT: 0, "waits": 0})
		sales_order.reload()
		self.assertEqual(sales_order.docstatus, 1)

	def test_a_payment_through_a_service_the_store_app_does_not_know_is_left_for_a_person(self):
		# Before 26 Dec 2026 it was left because Paystack could not be asked about it; now such a
		# payment is left on any shop, with the check on or off.
		sales_order = self.draft(6202, payment_method="hubtel", payment_method_title="Hubtel")
		self.round()
		self.left(6202, sales_order, "not paid through a payment service the store app knows (Hubtel)")

	def test_a_payment_paystack_does_not_agree_with_is_never_submitted(self):
		sales_order = self.draft(6203)
		kept = self.kept(6203)
		kept.paystack_result = "Does Not Agree"
		kept.paystack_note = "Paystack says 100.00 was paid."
		kept.flags.from_orders = True
		kept.save(ignore_permissions=True)
		self.round()
		sales_order.reload()
		self.assertEqual(sales_order.docstatus, 0)
		self.assertNotEqual(self.kept(6203).self_submit_result, SUBMITTED)


class TestAPaidMedusaOrder(MedusaPaymentCase):
	def setUp(self):
		super().setUp()
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.submit_paid_orders = 1
		connection.save(ignore_permissions=True)
		frappe.db.set_value(CONNECTION, self.connection, "submit_paid_orders_from", LONG_AGO)

	def round(self):
		goods_for(self.connection)
		return submit_for_store(self.connection, commit=False)

	def test_a_captured_order_whose_draft_is_the_shops_order_is_submitted(self):
		self.paid()
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.MADE])
		self.assertEqual(self.round(), {SUBMITTED: 1, LEFT: 0, "waits": 0})
		sales_order = self.sales_order(part)
		self.assertEqual((sales_order.docstatus, sales_order.grand_total), (1, 930))
		self.assertEqual(frappe.db.get_value(ORDER, part.name, "self_submit_result"), SUBMITTED)
		self.assertEqual(frappe.db.count("Payment Entry", {"docstatus": 1}), 0)

	def test_a_payment_taken_by_hand_at_the_shop_is_left_for_a_person(self):
		payment = {**paystack(930), "provider_id": medusa_orders.MANUAL_PAYMENT, "data": {}}
		self.paid(payments=[payment])
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.MADE])
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 1, "waits": 0})
		self.assertEqual(self.sales_order(part).docstatus, 0)
		self.assertIn("by hand", frappe.db.get_value(ORDER, part.name, "self_submit_note"))

	def test_a_payment_only_authorized_is_never_looked_at(self):
		payment = {**paystack(930), "provider_id": medusa_orders.MANUAL_PAYMENT, "captured_at": None}
		payment["data"] = {}
		self.paid(payments=[payment])
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.MADE])
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 0})
		self.assertEqual(self.sales_order(part).docstatus, 0)
		self.assertIsNone(frappe.db.get_value(ORDER, part.name, "self_submit_on"))

	def test_an_order_in_parts_is_never_submitted(self):
		self.paid(paint=True)
		parts, _states = self.made()
		self.assertEqual(len(parts), 2)
		self.assertEqual(self.round()[SUBMITTED], 0)
		for part in parts:
			name = frappe.db.get_value(ORDER, part.name, "sales_order")
			if name:
				self.assertEqual(frappe.db.get_value("Sales Order", name, "docstatus"), 0)
		# Even were both parts at Made with nothing to check, one payment for two companies is for a person.
		order_doc = frappe.get_doc(ORDER, parts[0].name)
		sales_order = frappe._dict(currency=order_doc.currency, grand_total=order_doc.total, items=[])
		order_doc.intake_state, order_doc.problem, order_doc.payment_problem = MADE, None, 0
		order_doc.date_paid = order_doc.date_paid or frappe.utils.now_datetime()
		answer, why = paid_orders.judge(order_doc, sales_order)
		self.assertEqual(answer, "no")
		self.assertIn("order in parts", why)

	def test_a_line_whose_owner_the_shop_names_differently_is_left_for_a_person(self):
		record = self.paid()
		record["items"][0]["metadata"] = {"owner": "someone", "owner_name": "Some business"}
		[part], states = self.made()
		self.assertEqual(states, [medusa_orders.MADE])
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 1, "waits": 0})
		self.assertEqual(self.sales_order(part).docstatus, 0)
		self.assertIn("another owner", frappe.db.get_value(ORDER, part.name, "self_submit_note"))

	def test_with_the_tick_off_a_captured_order_stays_a_draft(self):
		frappe.db.set_value(CONNECTION, self.connection, "submit_paid_orders", 0)
		self.paid()
		[part], _states = self.made()
		self.assertEqual(self.round(), {SUBMITTED: 0, LEFT: 0, "waits": 0})
		self.assertEqual(self.sales_order(part).docstatus, 0)
		self.assertIsNone(frappe.db.get_value(ORDER, part.name, "self_submit_on"))
