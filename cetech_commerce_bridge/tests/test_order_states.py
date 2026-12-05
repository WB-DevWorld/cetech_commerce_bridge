# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order in a state the store app does not know, and an order a person has dealt with by hand.

No store is reached and no real order is read: the orders here are made up for the test.
"""

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge.tests.test_orders import CONNECTION, OrdersCase, Shop, order
from cetech_commerce_bridge.woocommerce.orders import (
	DEALT_WITH,
	MADE,
	MOST_DEALT_WITH_AT_ONCE,
	NEEDS_A_PERSON,
	NOT_FOR_ERPNEXT,
	ORDER,
	WAITING,
	deal_with,
	deal_with_many,
	make_sales_orders,
	read_and_make,
)


class TestStatesTheStoreAppDoesNotKnow(OrdersCase):
	def test_an_order_in_another_plugins_state_waits_for_a_person_and_is_not_dropped(self):
		self.read(order(3001, status="vt_in_kitchen"))
		counts = make_sales_orders(store=self.store)
		self.assertEqual(counts[NEEDS_A_PERSON], 1)
		state = self.state(3001)
		self.assertEqual(state.intake_state, NEEDS_A_PERSON)
		self.assertIn("vt_in_kitchen", state.problem)
		self.assertFalse(state.sales_order)

	def test_cancelled_refunded_and_binned_orders_are_still_not_for_erpnext(self):
		for number, status in ((3002, "cancelled"), (3003, "refunded"), (3004, "trash")):
			self.read(order(number, status=status))
		make_sales_orders(store=self.store)
		for number in (3002, 3003, 3004):
			self.assertEqual(self.state(number).intake_state, NOT_FOR_ERPNEXT, number)

	def test_once_the_store_marks_it_processing_the_next_round_makes_the_draft(self):
		self.read(order(3005, status="vt_preparing"))
		make_sales_orders(store=self.store)
		self.read(order(3005, status="processing"))
		make_sales_orders(store=self.store)
		self.assertEqual(self.state(3005).intake_state, MADE)


class TestDealtWithByHand(OrdersCase):
	def waiting_for_a_person(self, number):
		self.read(order(number, status="vt_kitchen_deny"))
		make_sales_orders(store=self.store)
		return f"{self.store}-o-{number}"

	def test_a_sales_manager_marks_it_dealt_with_and_it_leaves_the_count(self):
		name = self.waiting_for_a_person(3101)
		self.assertEqual(deal_with(name, "  Refused in the kitchen;  nothing to sell. "), DEALT_WITH)
		doc = frappe.get_doc(ORDER, name)
		self.assertEqual(doc.intake_state, DEALT_WITH)
		self.assertEqual(doc.dealt_with_note, "Refused in the kitchen; nothing to sell.")
		self.assertEqual(doc.dealt_with_by, frappe.session.user)
		self.assertTrue(doc.dealt_with_on)
		self.assertIn("vt_kitchen_deny", doc.problem)
		self.assertEqual(frappe.db.count(ORDER, {"name": name, "intake_state": NEEDS_A_PERSON}), 0)

	def test_nothing_is_made_from_it_afterwards_even_when_read_again(self):
		name = self.waiting_for_a_person(3102)
		deal_with(name, "Made the Sales Order by hand.")
		self.read(order(3102, status="processing"))
		make_sales_orders(store=self.store)
		doc = frappe.get_doc(ORDER, name)
		self.assertEqual(doc.intake_state, DEALT_WITH)
		self.assertFalse(doc.sales_order)

	def test_it_needs_a_few_words_and_an_order_that_waits_for_a_person(self):
		name = self.waiting_for_a_person(3103)
		with self.assertRaises(frappe.ValidationError):
			deal_with(name, "   ")
		self.read(order(3104))
		make_sales_orders(store=self.store)
		with self.assertRaises(frappe.ValidationError):
			deal_with(f"{self.store}-o-3104", "Nothing.")

	def test_a_payment_to_check_that_is_dealt_with_leaves_payments_to_check(self):
		self.read(order(3105, transaction_id="SAME"), order(3106, transaction_id="SAME"))
		make_sales_orders(store=self.store)
		name = f"{self.store}-o-3105"
		self.assertEqual(frappe.db.get_value(ORDER, name, "payment_problem"), 1)
		deal_with(name, "A copy of order 3106; nothing to sell.")
		self.assertEqual(frappe.db.get_value(ORDER, name, "payment_problem"), 0)

	def test_only_a_sales_manager_may_mark_it(self):
		name = self.waiting_for_a_person(3107)
		clerk = make_user("dealt.clerk@example.com", "Sales User")
		frappe.set_user(clerk.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			deal_with(name, "Nothing.")


class TestDraftsOnlyFromAChosenDay(OrdersCase):
	def test_the_button_makes_no_draft_until_the_day_is_chosen(self):
		# Read while a day was chosen: without one, no orders are read at all.
		self.read(order(3201))
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", None)
		with self.assertRaises(frappe.ValidationError):
			make_sales_orders(store=self.store)
		self.assertEqual(self.state(3201).intake_state, WAITING)

	def test_orders_placed_before_the_day_stay_as_store_orders_and_are_counted(self):
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", "2026-11-20")
		self.read(
			order(3202, date_created_gmt="2026-11-18T08:00:00"),
			order(3203, date_created_gmt="2026-11-21T08:00:00"),
		)
		counts = make_sales_orders(store=self.store)
		self.assertEqual(counts[MADE], 1)
		self.assertEqual(counts["older"], 1)
		self.assertEqual(self.state(3202).intake_state, WAITING)
		self.assertEqual(self.state(3203).intake_state, MADE)

	def test_an_order_picked_by_name_is_made_whatever_its_day(self):
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", "2026-11-25")
		self.read(order(3204))
		counts = make_sales_orders(names=[f"{self.store}-o-3204"])
		self.assertEqual(counts[MADE], 1)

	def test_every_hour_starts_no_earlier_than_the_day(self):
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{
				"read_orders_hourly": 1,
				"hourly_orders_from": "2026-11-01 00:00:00",
				"drafts_from": "2026-11-21",
			},
		)
		result = read_and_make(
			self.store,
			client=Shop([order(3205), order(3206, date_created_gmt="2026-11-22T08:00:00")]),
			commit=False,
		)
		self.assertEqual(result["made"], 1)
		self.assertEqual(self.state(3205).intake_state, WAITING)
		self.assertEqual(self.state(3206).intake_state, MADE)


class TestDealtWithByHandForMany(OrdersCase):
	def waiting_for_a_person(self, *numbers):
		self.read(*(order(number, status="vt_in_kitchen") for number in numbers))
		make_sales_orders(store=self.store)
		return [f"{self.store}-o-{number}" for number in numbers]

	def test_several_orders_are_marked_with_one_note(self):
		names = self.waiting_for_a_person(3201, 3202, 3203)
		counts = deal_with_many(names, "  Old till orders;  served in the shop. ")
		self.assertEqual(counts, {"marked": 3, "skipped": 0})
		for name in names:
			doc = frappe.get_doc(ORDER, name)
			self.assertEqual(doc.intake_state, DEALT_WITH)
			self.assertEqual(doc.dealt_with_note, "Old till orders; served in the shop.")
			self.assertEqual(doc.dealt_with_by, frappe.session.user)
			self.assertTrue(doc.dealt_with_on)
			self.assertIn("vt_in_kitchen", doc.problem)

	def test_names_may_come_as_the_list_sends_them(self):
		names = self.waiting_for_a_person(3204, 3205)
		self.assertEqual(deal_with_many(frappe.as_json(names), "Served.")["marked"], 2)

	def test_orders_that_do_not_wait_for_a_person_are_left_and_counted(self):
		waiting = self.waiting_for_a_person(3211)
		self.read(order(3212), order(3213, status="cancelled"))
		make_sales_orders(store=self.store)
		made, cancelled = f"{self.store}-o-3212", f"{self.store}-o-3213"
		self.assertEqual(frappe.db.get_value(ORDER, made, "intake_state"), MADE)
		deal_with(self.waiting_for_a_person(3214)[0], "Done before.")
		done_before = f"{self.store}-o-3214"
		counts = deal_with_many(
			[*waiting, made, cancelled, done_before, waiting[0], "no-such-order"], "Served."
		)
		self.assertEqual(counts, {"marked": 1, "skipped": 4})
		self.assertEqual(frappe.db.get_value(ORDER, made, "intake_state"), MADE)
		self.assertEqual(frappe.db.get_value(ORDER, cancelled, "intake_state"), NOT_FOR_ERPNEXT)
		self.assertEqual(frappe.db.get_value(ORDER, done_before, "dealt_with_note"), "Done before.")
		self.assertFalse(frappe.db.get_value(ORDER, made, "dealt_with_note"))

	def test_it_needs_a_few_words_said_as_for_one_order(self):
		names = self.waiting_for_a_person(3221)
		with self.assertRaises(frappe.ValidationError) as refused:
			deal_with_many(names, "   ")
		self.assertIn("Say what was done, in a few words.", str(refused.exception))
		self.assertEqual(frappe.db.get_value(ORDER, names[0], "intake_state"), NEEDS_A_PERSON)

	def test_nothing_ticked_is_refused(self):
		with self.assertRaises(frappe.ValidationError) as refused:
			deal_with_many([], "Served.")
		self.assertIn("Tick the store orders first.", str(refused.exception))

	def test_more_than_the_most_at_once_is_refused_and_nothing_is_marked(self):
		names = self.waiting_for_a_person(3231)
		too_many = names + [f"{self.store}-o-{number}" for number in range(MOST_DEALT_WITH_AT_ONCE)]
		with self.assertRaises(frappe.ValidationError) as refused:
			deal_with_many(too_many, "Served.")
		self.assertIn(f"At most {MOST_DEALT_WITH_AT_ONCE} can be marked at once", str(refused.exception))
		self.assertIn("tick fewer", str(refused.exception))
		self.assertEqual(frappe.db.get_value(ORDER, names[0], "intake_state"), NEEDS_A_PERSON)

	def test_only_a_sales_manager_may_mark_them(self):
		names = self.waiting_for_a_person(3241)
		clerk = make_user("dealt.many.clerk@example.com", "Sales User")
		frappe.set_user(clerk.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			deal_with_many(names, "Served.")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(ORDER, names[0], "intake_state"), NEEDS_A_PERSON)

	def test_a_sales_manager_may_mark_them(self):
		names = self.waiting_for_a_person(3251)
		manager = make_user("dealt.many.manager@example.com", "Sales Manager")
		frappe.set_user(manager.name)
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertEqual(deal_with_many(names, "Served.")["marked"], 1)
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(ORDER, names[0], "dealt_with_by"), manager.name)
