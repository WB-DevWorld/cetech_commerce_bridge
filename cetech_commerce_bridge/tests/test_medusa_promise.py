# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The day a Medusa order was promised for (medusa/promise.py). December 2026: the 23rd is a Wednesday."""

from datetime import datetime
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_system_timezone, getdate

from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa import promise
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import ORDER, OrderCase

SAME = "Same-day delivery in Greater Accra"
NEXT = "Next-day delivery in Greater Accra"


class TestPromisedDay(OrderCase):
	def setUp(self):
		super().setUp()
		# The change itself is rolled back with the test; only the cached company is left to forget.
		self.addCleanup(frappe.clear_document_cache, "Company", erp.COMPANY)
		self.holidays(None)

	def holidays(self, name):
		frappe.db.set_value("Company", erp.COMPANY, "default_holiday_list", name)
		frappe.clear_document_cache("Company", erp.COMPANY)

	def day(self, name, paid, total=50):
		"""``paid`` in this site's own time."""
		local = datetime.fromisoformat(paid).replace(tzinfo=ZoneInfo(get_system_timezone()))
		in_utc = local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
		found = promise.promised_day(erp.COMPANY, [{"name": name, "total": total}], in_utc)
		return str(found) if found else None

	def test_same_day_until_three_and_one_when_free(self):
		self.assertEqual(self.day(SAME, "2026-12-23 14:59:59"), "2026-12-23")
		self.assertEqual(self.day(SAME, "2026-12-23 15:00:00"), "2026-12-24")
		self.assertEqual(self.day(SAME, "2026-12-23 12:59:00", total=0), "2026-12-23")
		self.assertEqual(self.day(SAME, "2026-12-23 13:00:00", total=0), "2026-12-24")

	def test_next_day_by_five(self):
		self.assertEqual(self.day(NEXT, "2026-12-23 17:00:00"), "2026-12-24")
		self.assertEqual(self.day(NEXT, "2026-12-23 17:01:00"), "2026-12-25")
		# "By 5 pm" is the whole minute, as the shops count it: a receipt shows 5:00 pm for both.
		self.assertEqual(self.day(NEXT, "2026-12-23 17:00:59"), "2026-12-24")

	def test_sundays_are_passed_over(self):
		# Saturday the 26th, Sunday the 27th.
		self.assertEqual(self.day(SAME, "2026-12-26 16:00:00"), "2026-12-28")
		self.assertEqual(self.day(SAME, "2026-12-27 09:00:00"), "2026-12-28")
		# Saturday evening is due on Monday, as Sunday by 5 pm is (Delivery Engine issue 285).
		self.assertEqual(self.day(NEXT, "2026-12-26 18:00:00"), "2026-12-28")
		self.assertEqual(self.day(NEXT, "2026-12-25 18:00:00"), "2026-12-28")
		self.assertEqual(self.day(NEXT, "2026-12-27 17:00:00"), "2026-12-28")
		self.assertEqual(self.day(NEXT, "2026-12-27 17:01:00"), "2026-12-29")

	def test_a_company_s_holidays_are_passed_over(self):
		listed = frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": "Medusa Promise Test",
				"from_date": "2026-12-01",
				"to_date": "2026-12-31",
				"holidays": [
					{"holiday_date": "2026-12-25", "description": "Christmas Day"},
					{"holiday_date": "2026-12-26", "description": "Boxing Day"},
				],
			}
		).insert(ignore_permissions=True)
		self.holidays(listed.name)
		self.assertEqual(self.day(NEXT, "2026-12-24 10:00:00"), "2026-12-28")
		self.assertEqual(self.day(SAME, "2026-12-25 10:00:00"), "2026-12-28")

	def test_no_deliveries_on_new_year_s_day(self):
		"""The test all teams share (Delivery Engine issue 285, 25 Dec 2026)."""
		listed = frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": "Medusa Promise New Year",
				"from_date": "2026-12-01",
				"to_date": "2027-01-31",
				"holidays": [{"holiday_date": "2027-01-01", "description": "New Year's Day"}],
			}
		).insert(ignore_permissions=True)
		self.holidays(listed.name)
		self.assertEqual(self.day(NEXT, "2026-12-30 17:01:00"), "2027-01-02")
		self.assertEqual(self.day(NEXT, "2026-12-31 09:00:00"), "2027-01-02")
		self.assertEqual(self.day(NEXT, "2026-12-31 18:00:00"), "2027-01-02")
		self.assertEqual(self.day(SAME, "2026-12-31 15:30:00"), "2027-01-02")
		self.assertEqual(self.day(SAME, "2027-01-01 10:00:00"), "2027-01-02")
		self.assertEqual(self.day(NEXT, "2027-01-01 17:00:00"), "2027-01-02")
		self.assertEqual(self.day(NEXT, "2027-01-01 17:01:00"), "2027-01-04")
		self.holidays(None)
		self.assertEqual(self.day(NEXT, "2026-12-31 17:00:00"), "2027-01-01")

	def medusa_day(self, name, paid, closed):
		local = datetime.fromisoformat(paid).replace(tzinfo=ZoneInfo(get_system_timezone()))
		in_utc = local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
		method = {"name": name, "total": 50, "metadata": {"cetech_delivery": {"closed": closed}}}
		return str(promise.promised_day(erp.COMPANY, [method], in_utc))

	def test_medusa_s_days_without_delivery_count_beside_erpnext_s(self):
		"""Delivery Engine issue 285: Medusa holds its shops' list and the order carries it. For a
		shop connected to ERPNext the ERPNext admins have the final say (the owner, 26 Dec 2026), so
		the order's list adds closed days and never opens one that ERPNext's list closes."""
		listed = frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": "Medusa Promise Overruled",
				"from_date": "2026-12-01",
				"to_date": "2027-01-31",
				"holidays": [{"holiday_date": "2026-12-30", "description": "Only in ERPNext"}],
			}
		).insert(ignore_permissions=True)
		self.holidays(listed.name)
		new_year = [{"date": "2027-01-01", "name": "New Year's Day"}]
		self.assertEqual(self.medusa_day(NEXT, "2026-12-30 17:01:00", new_year), "2027-01-02")
		self.assertEqual(self.medusa_day(NEXT, "2026-12-31 09:00:00", new_year), "2027-01-02")
		self.assertEqual(self.medusa_day(SAME, "2027-01-01 10:00:00", new_year), "2027-01-02")
		# A day only ERPNext lists stays closed when Medusa sent its list, an empty one too:
		# the shop's list cannot open what ERPNext closes.
		self.assertEqual(self.medusa_day(NEXT, "2026-12-29 10:00:00", new_year), "2026-12-31")
		self.assertEqual(self.medusa_day(NEXT, "2026-12-29 10:00:00", []), "2026-12-31")
		# A day neither list closes is a delivery day.
		self.assertEqual(self.medusa_day(NEXT, "2026-12-31 10:00:00", []), "2027-01-01")
		# Missing, or not a list: ERPNext's list counts alone, as before.
		self.assertEqual(self.day(NEXT, "2026-12-29 10:00:00"), "2026-12-31")
		self.assertEqual(self.medusa_day(NEXT, "2026-12-29 10:00:00", None), "2026-12-31")
		# A Sunday stays without delivery; a broken entry beside a good one is passed over.
		self.assertEqual(
			self.medusa_day(NEXT, "2026-12-26 10:00:00", [{"date": "nonsense"}, "x"]), "2026-12-28"
		)

	def test_closed_days_keeps_empty_apart_from_missing(self):
		self.assertIsNone(promise.closed_days({}))
		self.assertIsNone(promise.closed_days({"metadata": None}))
		self.assertIsNone(promise.closed_days({"metadata": {"cetech_delivery": {}}}))
		self.assertEqual(promise.closed_days({"metadata": {"cetech_delivery": {"closed": []}}}), set())
		# Medusa's staging once sent the weekly day off under the same name: not a holiday list.
		self.assertIsNone(promise.closed_days({"metadata": {"cetech_delivery": {"closed": ["sunday"]}}}))

	def test_a_closed_day_is_read_as_a_plain_date_too(self):
		"""The two forms the shops read (CETECH storefront team, Delivery Engine issue 285, 26 Dec 2026)."""

		def closed(entries):
			return promise.closed_days({"metadata": {"cetech_delivery": {"closed": entries}}})

		new_year = {getdate("2027-01-01")}
		self.assertEqual(closed(["2027-01-01"]), new_year)
		self.assertEqual(closed(["2027-01-01", {"date": "2027-01-01", "name": "New Year's Day"}]), new_year)
		self.assertEqual(self.medusa_day(NEXT, "2026-12-31 10:00:00", ["2027-01-01"]), "2027-01-02")
		# Only a date written out in full is one. A word, a number or a day that does not exist is
		# passed over, and a list with nothing but those is no holiday list.
		self.assertEqual(closed(["2027-01-01", "sunday", "2027-02-30", 20270101, None]), new_year)
		for not_a_list_of_days in (["sunday", "monday"], ["tomorrow"], ["2027-02-30"], ["01/01/2027"], [5]):
			self.assertIsNone(closed(not_a_list_of_days), not_a_list_of_days)

	def test_other_choices_and_an_unpaid_order_promise_no_day(self):
		for name in ("Pick up at the store", "Outside Greater Accra, by bus", "Delivery", "", None):
			self.assertIsNone(self.day(name, "2026-12-23 10:00:00"))
		self.assertIsNone(promise.promised_day(erp.COMPANY, [{"name": SAME}], None))
		self.assertIsNone(promise.promised_day(erp.COMPANY, None, "2026-12-23 10:00:00"))

	def test_the_draft_carries_the_promised_day(self):
		record = self.order(paint=False)
		record["shipping_methods"][0]["name"] = NEXT
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
		order = frappe.get_doc(ORDER, part.name)
		draft = frappe.get_doc("Sales Order", order.sales_order)
		expected = promise.promised_day(
			erp.COMPANY, record["shipping_methods"], order.date_paid or order.date_created
		)
		self.assertGreater(expected, getdate(order.date_created))
		self.assertEqual((getdate(draft.delivery_date), draft.items[0].delivery_date), (expected, expected))
		self.assertEqual(getdate(draft.transaction_date), getdate(order.date_created))
