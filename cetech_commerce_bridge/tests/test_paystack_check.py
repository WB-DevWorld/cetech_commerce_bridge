# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Store orders looked up at Paystack. Paystack is never reached: its answers here are made up."""

import json
from unittest.mock import patch

import frappe
import requests

from cetech_commerce_bridge import hooks
from cetech_commerce_bridge.paystack import check, client
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_orders import CONNECTION, order
from cetech_commerce_bridge.tests.test_payments import PaymentsCase
from cetech_commerce_bridge.woocommerce.orders import (
	DEALT_WITH,
	MADE,
	NEEDS_A_PERSON,
	ORDER,
	WAITING,
	accept_payment,
	deal_with,
	make_sales_order,
)

KEY = "sk_test_made_up_for_this_test"


class Answer:
	def __init__(self, status, body):
		self.status_code = status
		self.body = body if isinstance(body, bytes) else json.dumps(body).encode()

	def __enter__(self):
		return self

	def __exit__(self, *_):
		return False

	def iter_content(self, size):
		for start in range(0, len(self.body), size):
			yield self.body[start : start + size]


def payment(reference, amount=25000, **extra):
	return Answer(
		200,
		{
			"status": True,
			"message": "Verification successful",
			"data": {
				"reference": reference,
				"status": "success",
				"amount": amount,
				"requested_amount": amount,
				"currency": erp.currency(),
				"domain": "live",
				"ip_address": "203.0.113.9",
				"customer": {"email": "ama@example.com"},
				"authorization": {"last4": "4081"},
				**extra,
			},
		},
	)


def unknown():
	return Answer(400, {"status": False, "message": "Transaction reference not found."})


class PaystackCase(PaymentsCase):
	def setUp(self):
		super().setUp()
		self.asked = []
		self.answers = {}
		patcher = patch.object(client.requests, "request", self.request)
		patcher.start()
		self.addCleanup(patcher.stop)

	def request(self, method, url, **kwargs):
		self.asked.append((method, url, kwargs))
		answer = self.answers.get(url.rsplit("/", 1)[1], unknown())
		if isinstance(answer, Exception):
			raise answer
		return answer

	def tick(self, **values):
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.update({"check_paystack": 1, "paystack_secret_key": KEY, **values})
		connection.save(ignore_permissions=True)
		return connection

	def paid(self, number, **extra):
		self.read(order(number, **{"payment_method": "paystack", **extra}))
		return f"{self.store}-o-{number}"

	def run_check(self):
		return check.check_store(self.connection, commit=False)

	def kept(self, name):
		return frappe.get_doc(ORDER, name)

	def found_before(self):
		"""One payment of this store that Paystack held, so that the key is known to be the right one."""
		name = self.paid(6000)
		self.answers["T6000"] = payment("T6000")
		self.run_check()
		self.assertEqual(self.kept(name).paystack_result, check.AGREES)
		self.asked.clear()


class TestOffAndOn(PaystackCase):
	def test_nothing_is_asked_while_the_box_is_off(self):
		name = self.paid(6101)
		self.run_check()
		check.queue_due_stores()
		self.assertEqual(self.asked, [])
		self.assertFalse(self.kept(name).paystack_result)
		self.assertRaises(frappe.ValidationError, check.check_order, name)

	def test_the_box_needs_a_secret_key(self):
		self.assertRaises(frappe.ValidationError, self.tick, paystack_secret_key=None)
		self.assertRaises(frappe.ValidationError, self.tick, paystack_secret_key="pk_live_x")

	def test_only_orders_that_arrive_after_the_tick_are_looked_up(self):
		old = self.paid(6102)
		frappe.db.set_value(ORDER, old, "creation", "2026-01-01 00:00:00", update_modified=False)
		connection = self.tick()
		self.assertTrue(connection.paystack_since)
		self.run_check()
		self.assertEqual(self.asked, [])
		self.answers["T6102"] = payment("T6102")
		self.assertEqual(check.check_order(old)["result"], check.AGREES)
		connection.check_paystack = 0
		connection.save(ignore_permissions=True)
		self.assertFalse(connection.paystack_since)

	def test_the_job_is_registered_and_queued_for_a_store_with_something_to_ask(self):
		self.assertIn(
			"cetech_commerce_bridge.paystack.check.queue_due_stores",
			hooks.scheduler_events["cron"]["*/5 * * * *"],
		)
		self.tick()
		with patch.object(check.frappe, "enqueue") as queued:
			check.queue_due_stores()
			self.assertNotIn(self.connection, [call.kwargs["connection"] for call in queued.call_args_list])
			self.paid(6103)
			check.queue_due_stores()
			self.assertIn(self.connection, [call.kwargs["connection"] for call in queued.call_args_list])
			# In the line of both workers, so that it waits behind no long job.
			self.assertEqual({call.kwargs["queue"] for call in queued.call_args_list}, {"default"})


class TestAnAnswer(PaystackCase):
	def setUp(self):
		super().setUp()
		self.tick()

	def test_an_agreeing_payment_is_written_down_and_changes_nothing_else(self):
		name = self.paid(6201)
		self.answers["T6201"] = payment("T6201")
		self.run_check()
		kept = self.kept(name)
		self.assertEqual((kept.paystack_result, kept.payment_problem), (check.AGREES, 0))
		self.assertEqual(kept.intake_state, WAITING)
		self.assertIn("250.00", kept.paystack_note)
		((method, url, kwargs),) = self.asked
		self.assertEqual((method, url), ("GET", "https://api.paystack.co/transaction/verify/T6201"))
		self.assertEqual(kwargs["headers"]["Authorization"], f"Bearer {KEY}")
		self.assertIs(kwargs["allow_redirects"], False)
		whole = json.dumps(kept.as_dict(), default=str)
		for private in ("4081", "203.0.113.9", KEY):
			self.assertNotIn(private, whole)
		self.assertEqual(make_sales_order(name), MADE)
		self.run_check()
		self.assertEqual(len(self.asked), 1)

	def test_what_does_not_fit_waits_for_a_person(self):
		self.found_before()
		cases = {
			6202: (unknown(), "holds no payment"),
			6203: (Answer(404, {"status": False}), "holds no payment"),
			6204: (payment("T6204", status="abandoned"), "abandoned"),
			6205: (payment("T6205", 2500), "25.00"),
			6206: (payment("T6206", currency="XTS"), "XTS"),
			6207: (payment("T6207", 20000, requested_amount=25000), "200.00"),
		}
		for number, (answer, words) in cases.items():
			with self.subTest(number):
				self.answers[f"T{number}"] = answer
				name = self.paid(number)
				self.run_check()
				kept = self.kept(name)
				self.assertEqual(
					(kept.paystack_result, kept.payment_problem, kept.intake_state),
					(check.DOES_NOT_AGREE, 1, NEEDS_A_PERSON),
				)
				self.assertIn(words, kept.problem)
				self.assertIn("The payment is right", kept.problem)
				self.assertEqual(make_sales_order(name), NEEDS_A_PERSON)
				self.assertIn(words, self.kept(name).problem)

	def test_a_fee_the_customer_paid_as_well_agrees(self):
		name = self.paid(6208)
		self.answers["T6208"] = payment("T6208", 25488, requested_amount=25000)
		self.run_check()
		self.assertEqual(self.kept(name).paystack_result, check.AGREES)

	def test_a_practice_payment_is_named(self):
		name = self.paid(6209)
		self.answers["T6209"] = payment("T6209", domain="test")
		self.run_check()
		self.assertIn("test mode", self.kept(name).paystack_note)

	def test_reading_the_order_again_keeps_it_waiting_and_a_person_ends_it(self):
		self.found_before()
		name = self.paid(6210)
		self.run_check()
		self.read(order(6210, payment_method="paystack", status="on-hold"))
		self.read(order(6210, payment_method="paystack", status="processing"))
		self.assertEqual(self.kept(name).payment_problem, 1)
		accept_payment(name, "Seen in Paystack")
		self.assertEqual(self.kept(name).payment_problem, 0)
		self.assertEqual(make_sales_order(name), MADE)
		self.run_check()
		self.assertEqual(self.kept(name).payment_problem, 0)

	def test_dealt_with_by_hand_ends_it_too(self):
		self.found_before()
		name = self.paid(6211)
		self.run_check()
		deal_with(name, "Refused")
		kept = self.kept(name)
		self.assertEqual((kept.intake_state, kept.payment_problem), (DEALT_WITH, 0))

	def test_another_reference_from_the_store_is_a_new_question(self):
		self.found_before()
		name = self.paid(6212)
		self.run_check()
		self.answers["T-new"] = payment("T-new")
		self.read(order(6212, payment_method="paystack", transaction_id="T-new"))
		self.assertFalse(self.kept(name).paystack_result)
		self.run_check()
		self.assertEqual(self.kept(name).paystack_result, check.AGREES)

	def test_after_the_sales_order_it_waits_and_no_payment_entry_is_made(self):
		self.found_before()
		self.switch_on()
		name = self.paid(6213)
		self.assertEqual(make_sales_order(name), MADE)
		self.run_check()
		kept = self.kept(name)
		self.assertEqual((kept.intake_state, kept.payment_problem), (NEEDS_A_PERSON, 1))
		frappe.get_doc("Sales Order", kept.sales_order).submit()
		self.assertIsNone(self.kept(name).payment_entry)

	def test_a_draft_payment_entry_already_made_is_named(self):
		self.found_before()
		self.switch_on()
		_sales_order, kept = self.submitted(6214)
		self.assertTrue(kept.payment_entry)
		self.run_check()
		self.assertIn(kept.payment_entry, self.kept(kept.name).problem)

	def test_cash_on_delivery_is_not_looked_up(self):
		self.paid(6215, payment_method="cod", payment_method_title="Cash on delivery")
		self.run_check()
		self.assertEqual(self.asked, [])


class TestNoAnswer(PaystackCase):
	def setUp(self):
		super().setUp()
		self.tick()

	def note(self):
		return frappe.db.get_value(CONNECTION, self.connection, "paystack_note")

	def test_no_usable_answer_changes_no_order_and_ends_the_run(self):
		names = [self.paid(6301), self.paid(6302)]
		for answer in (
			requests.ConnectionError(f"down {KEY}"),
			Answer(502, b"<html>"),
			Answer(302, b""),
			Answer(429, {"status": False, "message": "Too many"}),
			Answer(200, {"status": True, "data": {"reference": "another"}}),
			Answer(200, b"x" * (client.LONGEST_ANSWER + 1)),
			Answer(401, {"status": False, "message": "Invalid key"}),
		):
			self.asked.clear()
			self.answers = {"T6301": answer, "T6302": answer}
			self.run_check()
			self.assertEqual(len(self.asked), 1)
			self.assertIn("No payment was checked", self.note())
			self.assertNotIn(KEY, self.note())
			for name in names:
				kept = self.kept(name)
				self.assertFalse(kept.paystack_result)
				self.assertEqual(kept.payment_problem, 0)
		self.assertRaises(frappe.ValidationError, check.check_order, names[0])

	def test_a_key_that_never_found_a_payment_stops_no_order(self):
		name = self.paid(6303)
		self.assertEqual(self.run_check()["not found yet"], 1)
		self.assertEqual(self.kept(name).payment_problem, 0)
		self.assertIn("Paystack account", self.note())

	def test_a_reference_cannot_name_another_address(self):
		self.assertIsNone(client.verify(self.connection, ".."))
		client.verify(self.connection, "../refund?x=1")
		((_method, url, _kwargs),) = self.asked
		self.assertEqual(url, "https://api.paystack.co/transaction/verify/..%2Frefund%3Fx%3D1")


class TestWhatTheStoreSays(PaystackCase):
	def expected(self, **values):
		payments = values.pop("payments", [])
		return check.expected(
			frappe._dict(
				{
					"total": 100,
					"currency": "GHS",
					"transaction_id": "R1",
					"charged_currency": None,
					"store_record": json.dumps({"payment_collections": [{"payments": payments}]}),
					**values,
				}
			)
		)

	def test_a_medusa_order_is_compared_with_the_whole_payment(self):
		taken = {"reference": "R1", "amount": 930, "currency_code": "ghs", "captured_at": "2026-12-24"}
		other = {**taken, "reference": "R2", "amount": 5}
		self.assertEqual(self.expected(payments=[taken, other]), (930, "GHS"))
		self.assertEqual(self.expected(payments=[other]), (100, "GHS"))

	def test_a_dollar_order_with_the_cedis_the_card_was_charged(self):
		self.assertEqual(
			self.expected(currency="USD", charged_currency="GHS", charged_amount=1234.5), (1234.5, "GHS")
		)
