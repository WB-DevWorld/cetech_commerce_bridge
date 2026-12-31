# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The day a web order is due: the last day the Delivery Engine promised the customer (woocommerce/delivery.py).

A made-up order in the shape the Delivery Engine's team described on 31 Dec 2026. No shop is reached.
"""

import json
from datetime import date

import frappe
from frappe.utils import getdate

from cetech_commerce_bridge.tests.test_both_ways import PUMP, ROPE, BothWaysCase, line
from cetech_commerce_bridge.tests.test_collection import engine_says
from cetech_commerce_bridge.tests.test_delivery import line_record
from cetech_commerce_bridge.tests.test_orders import order
from cetech_commerce_bridge.woocommerce import delivery
from cetech_commerce_bridge.woocommerce.orders import MADE, make_sales_order

ORDERED = date(2026, 11, 20)


def promise(*groups, version=1):
	"""The order's meta data with what was promised: (way, first day, last day) for each delivery."""
	said = {
		"format": version,
		"groups": [
			{
				key: value
				for key, value in (
					("fulfilment_choice", way),
					("from", first),
					("to", last),
					("timezone", "Africa/Accra"),
				)
				if value or key == "fulfilment_choice"
			}
			for way, first, last in groups
		],
	}
	return [{"id": 30, "key": "_cetech_de_promise_snapshot", "value": json.dumps(said)}]


class TestTheDayAnOrderIsDue(BothWaysCase):
	def due(self, number, meta, lines=(ROPE,)):
		"""The due days of the draft Sales Order: its own, and that of each of its lines."""
		total = sum(float(one["total"]) for one in lines)
		self.read(order(number, total=f"{total:.2f}", lines=list(lines), meta_data=meta))
		self.assertEqual(make_sales_order(self.name(number)), MADE)
		draft = frappe.get_doc("Sales Order", self.kept(number).sales_order)
		self.assertEqual(getdate(draft.transaction_date), ORDERED)
		return getdate(draft.delivery_date), [getdate(row.delivery_date) for row in draft.items]

	def test_it_is_the_last_day_that_was_promised(self):
		days = promise(("delivery", "2026-11-23", "2026-11-24"))
		self.assertEqual(self.due(9601, days), (date(2026, 11, 24), [date(2026, 11, 24)]))

	def test_without_a_promise_it_stays_the_day_of_the_order(self):
		self.assertEqual(self.due(9602, []), (ORDERED, [ORDERED]))

	def test_two_deliveries_of_one_order_are_due_on_the_later_day(self):
		days = promise(("delivery", None, "2026-11-20"), ("delivery", None, "2026-11-23"))
		self.assertEqual(self.due(9603, days), (date(2026, 11, 23), [date(2026, 11, 23)]))

	def test_what_is_delivered_and_what_is_collected_have_each_their_own(self):
		days = promise(("delivery", None, "2026-11-23"), ("store_pickup", None, "2026-11-21"))
		meta = engine_says("delivery", "store_pickup") + days
		self.assertEqual(
			self.due(9604, meta, (ROPE, PUMP)),
			(date(2026, 11, 23), [date(2026, 11, 23), date(2026, 11, 21)]),
		)

	def test_a_part_that_was_promised_no_day_keeps_the_day_of_the_order(self):
		days = promise(("delivery", "2026-11-23", None), ("store_pickup", None, None))
		self.assertEqual(
			self.due(9605, engine_says("delivery", "store_pickup") + days, (ROPE, PUMP)),
			(date(2026, 11, 23), [date(2026, 11, 23), ORDERED]),
		)

	def test_a_line_without_the_engines_record_goes_by_the_last_day_of_all(self):
		days = promise((None, None, "2026-11-23"))
		plain = line("Progress Rope", 950, None, 4)
		self.assertEqual(self.due(9606, days, (plain,)), (date(2026, 11, 23), [date(2026, 11, 23)]))
		# And a line that says how it goes, where the promise does not say for which way it is.
		self.assertEqual(self.due(9607, days), (date(2026, 11, 23), [date(2026, 11, 23)]))

	def test_a_day_before_the_order_does_not_stop_it(self):
		days = promise(("delivery", None, "2026-11-02"))
		self.assertEqual(self.due(9608, days), (ORDERED, [ORDERED]))

	def test_what_cannot_be_read_is_left_out_not_guessed(self):
		for said in (
			None,
			"",
			"not a record",
			"[]",
			{"format": 1},
			{"format": 1, "groups": ["x", {"fulfilment_choice": "delivery", "to": "Monday"}]},
			{"format": 2, "groups": [{"fulfilment_choice": "delivery", "to": "2026-11-24"}]},
			{"groups": [{"fulfilment_choice": "delivery", "to": "2026-11-24"}]},
		):
			with self.subTest(said=said):
				record = {"meta_data": [{"key": "_cetech_de_promise_snapshot", "value": said}]}
				self.assertEqual(delivery.promised_days(record), {})
		self.assertEqual(delivery.promised_days(None), {})


class TestTheAreaOfADelivery(BothWaysCase):
	def area(self, **place):
		said = line_record(matching_location={"country": "GH", "state": "AA", "city": "Accra", **place})
		record = {"line_items": [{"meta_data": [{"key": delivery.LINE_SNAPSHOT, "value": json.dumps(said)}]}]}
		return delivery.details(record)["de_area"]

	def test_it_stands_before_the_town(self):
		self.assertEqual(self.area(area=" East  Legon "), "East Legon, Accra, AA")

	def test_without_one_or_with_the_towns_own_name_nothing_is_said_twice(self):
		self.assertEqual(self.area(), "Accra, AA")
		self.assertEqual(self.area(area="Accra"), "Accra, AA")
