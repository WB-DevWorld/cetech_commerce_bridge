# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Customers' details are never cleared by a clock (Frank, 5 Dec 2026, answer 35).

Up to 0.13.3 a Store Connection had Clear Customers' Details After (Days), and a daily job cleared
old orders and messages once a number was set. Both are taken out, so that no one can switch it on.
A customer's details are erased on a person's request (erasing.py, tests/test_erasing.py).

No store is reached: the orders are made up.
"""

import importlib.util

import frappe
from frappe.utils import add_days, now_datetime

import cetech_commerce_bridge.hooks as hooks
from cetech_commerce_bridge.receiving import MESSAGE
from cetech_commerce_bridge.tests.test_orders import CONNECTION, OrdersCase, order
from cetech_commerce_bridge.woocommerce.orders import MADE, ORDER, make_sales_order

CLEARING_JOB = "cetech_commerce_bridge.keeping.clear_due_stores"
# The app's other timed jobs, which stay as they were.
KEPT_JOBS = {
	"hourly": [
		"cetech_commerce_bridge.monitoring.check",
		"cetech_commerce_bridge.woocommerce.stock.refresh_due_stores",
		"cetech_commerce_bridge.woocommerce.prices.queue_due_stores",
		"cetech_commerce_bridge.woocommerce.b2bking.queue_due_stores",
		"cetech_commerce_bridge.woocommerce.orders.read_due_stores",
	],
	"daily": ["cetech_commerce_bridge.woocommerce.comparison.compare_due_stores"],
}

# The send list and the incoming list, every minute since 25 Dec 2026.
EVERY_MINUTE = (
	"cetech_commerce_bridge.sending.worker.process_due",
	"cetech_commerce_bridge.receiving.worker.process_due",
)


def every_job():
	jobs = []
	for frequency, names in hooks.scheduler_events.items():
		if frequency == "cron":
			jobs.extend(job for cron_jobs in names.values() for job in cron_jobs)
		else:
			jobs.extend(names)
	return jobs


class TestNoJobClearsByDays(OrdersCase):
	def test_the_daily_clearing_is_no_longer_scheduled(self):
		self.assertNotIn(CLEARING_JOB, every_job())
		for job in every_job():
			self.assertNotIn("keeping", job)
			self.assertNotIn("clear", job)
		# A migrate removes a job its app no longer names; a new site never had it.
		self.assertFalse(frappe.db.exists("Scheduled Job Type", {"method": CLEARING_JOB}))

	def test_the_clearing_code_is_gone(self):
		self.assertIsNone(importlib.util.find_spec("cetech_commerce_bridge.keeping"))

	def test_the_other_timed_jobs_are_unchanged(self):
		for frequency, jobs in KEPT_JOBS.items():
			for job in jobs:
				self.assertIn(job, hooks.scheduler_events[frequency])
		for job in EVERY_MINUTE:
			self.assertIn(job, hooks.scheduler_events["cron"]["* * * * *"])


class TestTheBoxIsGone(OrdersCase):
	def test_the_connection_has_no_days_box_and_no_note_of_what_was_cleared(self):
		fields = {field.fieldname for field in frappe.get_meta(CONNECTION).fields}
		self.assertNotIn("clear_details_after_days", fields)
		self.assertNotIn("last_cleared_note", fields)
		labels = {field.label for field in frappe.get_meta(CONNECTION).fields}
		self.assertNotIn("Clear Customers' Details After (Days)", labels)
		self.assertNotIn("What Was Last Cleared", labels)
		# The rest of the Orders section is still there.
		for kept in (
			"order_company",
			"order_warehouse",
			"drafts_from",
			"read_orders_hourly",
			"last_orders_note",
		):
			self.assertIn(kept, fields)

	def test_orders_and_messages_have_no_cleared_on_box(self):
		self.assertNotIn("details_cleared_on", {f.fieldname for f in frappe.get_meta(ORDER).fields})
		self.assertNotIn("content_cleared_on", {f.fieldname for f in frappe.get_meta(MESSAGE).fields})

	def test_store_customers_stay(self):
		self.assertTrue(frappe.db.exists("DocType", "Bridge Store Customer"))


class TestASettledOrderKeepsItsDetails(OrdersCase):
	def test_an_old_made_order_keeps_its_customer_and_the_stores_record(self):
		number = 3901
		name = f"{self.store}-o-{number}"
		self.read(order(number, customer_note="Please call before you come."))
		self.assertEqual(make_sales_order(name), MADE)
		year_ago = add_days(now_datetime(), -365)
		frappe.db.set_value(
			ORDER, name, {"modified": year_ago, "last_read_on": year_ago}, update_modified=False
		)
		kept = frappe.get_doc(ORDER, name)
		self.assertEqual(
			(kept.customer_name, kept.customer_email, kept.customer_phone, kept.customer_note),
			("Ama Mensah", "ama@example.com", "0200000000", "Please call before you come."),
		)
		self.assertIn('"billing"', kept.store_record)
		self.assertTrue(kept.sales_order)
