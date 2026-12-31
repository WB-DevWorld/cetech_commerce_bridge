# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The days a WooCommerce shop promised (woocommerce/promise.py): on the draft Sales Order, on the order's page
and over the forms, and when the shop moves them. Every date and order here is made up.
"""

import json
from datetime import date

import frappe
from frappe.utils import getdate

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.tests.test_both_ways import BothWaysCase
from cetech_commerce_bridge.tests.test_collection import engine_says
from cetech_commerce_bridge.tests.test_delivery import DeliveryCase, engine_order
from cetech_commerce_bridge.woocommerce import promise
from cetech_commerce_bridge.woocommerce.orders import ORDER, make_sales_order

# The orders of these tests were placed on this day.
PLACED = date(2026, 11, 20)


def snapshot(*groups):
	"""The shop's field as its REST answer carries it. Each group: how it goes, first and last day."""
	return {
		"id": 30,
		"key": promise.SNAPSHOT,
		"value": json.dumps(
			{
				"format": 1,
				"groups": [
					{"fulfilment_choice": choice, "from": first, "to": last, "timezone": "Africa/Accra"}
					for choice, first, last in groups
				],
			}
		),
	}


def promised(number, *groups, **extra):
	record = engine_order(number, **extra)
	record["meta_data"].append(snapshot(*groups))
	return record


class TestTheFieldRead(DeliveryCase):
	def test_one_day_a_first_and_a_last_day_and_several_deliveries(self):
		one = promised(1, ("delivery", "2026-11-24", "2026-11-24"))
		self.assertEqual(promise.words(one), "Promised for Tue 24 Nov 2026")
		some = promised(1, ("delivery", "2026-11-24", "2026-11-26"))
		self.assertEqual(promise.words(some), "Promised between Tue 24 Nov and Thu 26 Nov 2026")
		two = promised(1, ("delivery", "2026-12-30", "2027-01-05"), ("delivery", "2026-11-24", "2026-11-24"))
		self.assertEqual(
			promise.words(two),
			"Promised for Tue 24 Nov 2026, between Wed 30 Dec 2026 and Tue 5 Jan 2027",
		)
		self.assertEqual(promise.last_day(two), date(2027, 1, 5))
		self.assertIsNone(promise.last_day(two, "store_pickup"))

	def test_no_field_an_empty_one_and_one_that_cannot_be_read_promise_nothing(self):
		self.assertEqual(promise.windows(None), [])
		self.assertEqual(promise.windows(engine_order(1)), [])
		self.assertEqual(promise.windows(promised(1)), [])
		for value in ("", "soon", "{", '{"groups": 3}', '{"groups": ["x", {"to": "sunday"}, {"to": 5}]}'):
			record = engine_order(1)
			record["meta_data"].append({"id": 30, "key": promise.SNAPSHOT, "value": value})
			self.assertEqual(promise.windows(record), [], value)

	def test_another_shape_is_left_alone_and_one_named_day_stands_for_both(self):
		group = {"fulfilment_choice": "delivery", "from": "2026-11-24"}
		for number, found in ((1, [("delivery", date(2026, 11, 24), date(2026, 11, 24))]), (2, [])):
			record = engine_order(1)
			value = json.dumps({"format": number, "groups": [group]})
			record["meta_data"].append({"id": 30, "key": promise.SNAPSHOT, "value": value})
			self.assertEqual(promise.windows(record), found)


class TestTheSalesOrder(DeliveryCase):
	def made(self, record):
		self.read(record)
		make_sales_order(f"{self.store}-o-{record['number']}")
		return frappe.get_doc("Sales Order", self.kept(record["number"]).sales_order)

	def days(self, name):
		doc = frappe.get_doc("Sales Order", name)
		return doc.delivery_date, [row.delivery_date for row in doc.items]

	def said(self, name):
		return frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Sales Order", "reference_name": name, "comment_type": "Comment"},
			pluck="content",
			order_by="creation asc",
		)

	def test_the_draft_is_due_on_the_last_promised_day(self):
		self.keep_details()
		draft = self.made(promised(1401, ("delivery", "2026-11-24", "2026-11-26")))
		due = date(2026, 11, 26)
		self.assertEqual(self.days(draft.name), (due, [due] * len(draft.items)))
		self.assertIn("promised between Tue 24 Nov and Thu 26 Nov 2026", self.said(draft.name)[1])
		self.assertNotIn("estimate", self.said(draft.name)[1])
		order = self.kept(1401)
		there = simple._delivery(order, simple._record(order))
		self.assertEqual(there["when"], "Promised between Tue 24 Nov and Thu 26 Nov 2026")

	def test_an_order_without_the_field_is_as_before(self):
		self.keep_details()
		draft = self.made(engine_order(1402))
		self.assertEqual(self.days(draft.name), (PLACED, [PLACED] * len(draft.items)))
		order = self.kept(1402)
		self.assertEqual(simple._delivery(order, simple._record(order))["when"], "1 to 2 working days")

	def test_without_the_tick_the_sales_order_keeps_the_day_of_the_order(self):
		draft = self.made(promised(1403, ("delivery", "2026-11-24", "2026-11-24")))
		self.assertEqual(self.days(draft.name)[0], PLACED)

	def test_a_day_before_the_order_is_not_taken(self):
		self.keep_details()
		draft = self.made(promised(1404, ("delivery", "2026-11-02", "2026-11-02")))
		self.assertEqual(self.days(draft.name)[0], PLACED)

	def test_a_draft_goes_with_a_day_the_shop_moves(self):
		self.keep_details()
		draft = self.made(promised(1405, ("delivery", "2026-11-24", "2026-11-24")))
		before = len(self.said(draft.name))
		self.read(promised(1405, ("delivery", "2026-11-27", "2026-11-27")))
		due = date(2026, 11, 27)
		self.assertEqual(self.days(draft.name), (due, [due] * len(draft.items)))
		self.assertEqual(
			self.said(draft.name)[before:],
			["The shop promises this order for Fri 27 Nov 2026 now. The Delivery Date here is changed."],
		)
		# Read again, nothing more is said, and the draft can still be submitted.
		self.read(promised(1405, ("delivery", "2026-11-27", "2026-11-27")))
		self.assertEqual(len(self.said(draft.name)), before + 1)
		frappe.get_doc("Sales Order", draft.name).submit()

	def test_a_day_that_a_person_wrote_stays(self):
		self.keep_details()
		draft = self.made(promised(1406, ("delivery", "2026-11-24", "2026-11-24")))
		own = date(2026, 12, 1)
		draft.reload()
		for row in draft.items:
			row.delivery_date = own
		draft.save()
		self.read(promised(1406, ("delivery", "2026-11-27", "2026-11-27")))
		self.assertEqual(self.days(draft.name)[0], own)

	def test_a_submitted_one_stays_and_says_so(self):
		self.keep_details()
		draft = self.made(promised(1407, ("delivery", "2026-11-24", "2026-11-24")))
		draft.reload()
		draft.submit()
		order = self.kept(1407)
		self.assertEqual(promise.when(order, simple._record(order)), "Promised for Tue 24 Nov 2026")
		self.read(promised(1407, ("delivery", "2026-11-27", "2026-11-27")))
		self.assertEqual(self.days(draft.name)[0], date(2026, 11, 24))
		self.assertIn("Change it with Update Items", self.said(draft.name)[-1])
		order = self.kept(1407)
		words = "Promised for Fri 27 Nov 2026 (the Sales Order says Tue 24 Nov 2026)"
		self.assertEqual(promise.when(order, simple._record(order)), words)
		# Update Items changes the lines, and leaves the day at the top of the form.
		frappe.db.set_value("Sales Order Item", {"parent": draft.name}, "delivery_date", "2026-11-27")
		self.assertEqual(promise.when(order, simple._record(order)), "Promised for Fri 27 Nov 2026")


class TestAnOrderThatGoesBothWays(BothWaysCase):
	def test_what_is_collected_keeps_its_own_day(self):
		frappe.db.set_value("Bridge Store Connection", self.connection, "keep_delivery_details", 1)
		says = engine_says("delivery", "store_pickup")
		first = [*says, snapshot(("delivery", "2026-11-24", "2026-11-24"))]
		sales_order = self.both(9851, submit=False, meta_data=first)
		days = {row.item_code: getdate(row.delivery_date) for row in sales_order.items}
		self.assertEqual(days, {self.rope: date(2026, 11, 24), self.pump: PLACED})
		self.assertEqual(getdate(sales_order.delivery_date), date(2026, 11, 24))
		# The shop moves the delivery: only the goods that are delivered go with it.
		order = frappe.get_doc(ORDER, self.name(9851))
		was = frappe._dict(store_record=order.store_record)
		record = json.loads(order.store_record)
		record["meta_data"] = [*says, snapshot(("delivery", "2026-11-28", "2026-11-28"))]
		order.store_record = json.dumps(record)
		promise.follow(order, was)
		sales_order.reload()
		days = {row.item_code: getdate(row.delivery_date) for row in sales_order.items}
		self.assertEqual(days, {self.rope: date(2026, 11, 28), self.pump: PLACED})
		self.assertEqual(getdate(sales_order.delivery_date), date(2026, 11, 28))
