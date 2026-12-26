# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Company settings with local exceptions (company_settings/, the owner, 26 Dec 2026).

A company's own settings hold everywhere; a storefront, a location, a market or a country keeps
only what differs; every answer says where it comes from. And the owner's rule of the same day: a
closed day or a cut-off time changes the day that is promised, never whether a customer can order
or pay.
"""

import json
import re
from datetime import time
from pathlib import Path

import frappe
from cetech_pim.tests.base import PIMTestCase, validation_errors
from cetech_pim.tests.factories import make_user
from frappe.utils import add_days, formatdate, getdate, nowdate

import cetech_commerce_bridge
from cetech_commerce_bridge import company_settings
from cetech_commerce_bridge.company_settings import (
	COUNTRY,
	LOCATION,
	MARKET,
	RECORD,
	STOREFRONT,
	WHOLE,
	catalogue,
	page,
)
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa import promise
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_markets import second_company
from cetech_commerce_bridge.tests.test_medusa import CONNECTION, ORDER, OrderCase
from cetech_commerce_bridge.tests.test_medusa_promise import NEXT, SAME
from cetech_commerce_bridge.tests.test_sales_channel import APP, WEB, sales_channel

SAME_DAY = "same_day_until"
NEXT_DAY = "next_day_until"
DAYS = "delivery_days"


def settings(level=WHOLE, target=None, values=None, days=None, company=None, **more):
	"""A company's record for the whole company or one place, as a person would save it."""
	doc = frappe.new_doc(RECORD)
	doc.company = company or erp.test_company()
	doc.level = level
	if level in company_settings.FIELD:
		doc.set(company_settings.FIELD[level], target)
	for key, value in (values or {}).items():
		doc.append("values", {"setting": catalogue.BY_KEY[key].label, "value": value})
	for day, what in (days or {}).items():
		doc.append("closed_days", {"day": day, "what": what, "description": f"{what} on {day}"})
	doc.update(more)
	return doc.insert(ignore_permissions=True)


def market(name):
	if not frappe.db.exists("Bridge Market", name):
		frappe.get_doc(
			{
				"doctype": "Bridge Market",
				"market_name": name,
				"country": "Ghana",
				"currency": erp.currency(),
				"order_company": erp.test_company(),
				"order_warehouse": erp.warehouse("Settings Market Orders"),
			}
		).insert(ignore_permissions=True)
	return name


def holiday_list(name, days):
	first, last = min(days), max(days)
	listed = frappe.get_doc(
		{
			"doctype": "Holiday List",
			"holiday_list_name": name,
			"from_date": add_days(first, -1),
			"to_date": add_days(last, 1),
			"holidays": [{"holiday_date": day, "description": text} for day, text in days.items()],
		}
	).insert(ignore_permissions=True)
	frappe.db.set_value("Company", erp.COMPANY, "default_holiday_list", listed.name)
	frappe.clear_document_cache("Company", erp.COMPANY)
	return listed.name


class SettingsCase(PIMTestCase):
	def setUp(self):
		super().setUp()
		self.company = erp.test_company()
		self.addCleanup(frappe.clear_document_cache, "Company", erp.COMPANY)
		frappe.db.set_value("Company", erp.COMPANY, "default_holiday_list", None)
		frappe.clear_document_cache("Company", erp.COMPANY)
		self.web, self.app = sales_channel(WEB), sales_channel(APP)
		self.branch = erp.warehouse("Settings Branch")
		self.ghana = market("_Bridge Settings Ghana")
		self.other = second_company()

	def found(self, key, **where):
		return company_settings.rules(self.company, **where).found(key)


class TestWhichValueHolds(SettingsCase):
	def test_a_company_that_wrote_nothing_gets_what_the_store_app_always_did(self):
		rules = company_settings.rules(self.company, storefront=self.app, location=self.branch)
		self.assertEqual(rules.value(SAME_DAY), time(15, 0))
		self.assertEqual(rules.value("free_same_day_until"), time(13, 0))
		self.assertEqual(rules.value(NEXT_DAY), time(17, 0))
		self.assertEqual(rules.value(DAYS), (0, 1, 2, 3, 4, 5))
		found = rules.found(SAME_DAY)
		self.assertEqual((found.level, found.target, found.record, found.passed_over), (None, None, None, []))

	def test_the_company_s_value_holds_everywhere_and_a_place_keeps_only_what_differs(self):
		whole = settings(values={SAME_DAY: "14:00", NEXT_DAY: "18:00"})
		here = settings(STOREFRONT, self.app, values={SAME_DAY: "16:00"})
		# The storefront that differs: its own same-day time, and the company's next-day time.
		at_app = company_settings.rules(self.company, storefront=self.app)
		same = at_app.found(SAME_DAY)
		self.assertEqual(
			(same.value, same.level, same.target, same.record), (time(16, 0), STOREFRONT, self.app, here.name)
		)
		self.assertEqual([entry["words"] for entry in same.passed_over], ["2:00 pm"])
		next_day = at_app.found(NEXT_DAY)
		self.assertEqual((next_day.value, next_day.level, next_day.record), (time(18, 0), WHOLE, whole.name))
		# Every other storefront follows the company in everything, with nothing written for it.
		at_web = company_settings.rules(self.company, storefront=self.web)
		self.assertEqual((at_web.value(SAME_DAY), at_web.found(SAME_DAY).level), (time(14, 0), WHOLE))
		# What the company did not choose stays the store app's own.
		self.assertIsNone(at_app.found(DAYS).level)

	def test_another_company_s_settings_are_its_own(self):
		settings(values={SAME_DAY: "14:00"})
		settings(STOREFRONT, self.app, values={SAME_DAY: "16:00"}, company=self.other)
		self.assertEqual(company_settings.value(SAME_DAY, self.company, storefront=self.app), time(14, 0))
		self.assertEqual(company_settings.value(SAME_DAY, self.other, storefront=self.app), time(16, 0))
		self.assertEqual(company_settings.value(SAME_DAY, self.other, storefront=self.web), time(15, 0))

	def test_when_two_exceptions_disagree_the_most_particular_wins_and_the_rest_is_named(self):
		settings(values={SAME_DAY: "10:00"})
		settings(COUNTRY, "Ghana", values={SAME_DAY: "11:00"})
		settings(MARKET, self.ghana, values={SAME_DAY: "12:00"})
		settings(LOCATION, self.branch, values={SAME_DAY: "13:00"})
		settings(STOREFRONT, self.app, values={SAME_DAY: "14:00"})
		everywhere = {
			"storefront": self.app,
			"location": self.branch,
			"market": self.ghana,
			"country": "Ghana",
		}
		found = self.found(SAME_DAY, **everywhere)
		self.assertEqual((found.level, found.kept), (STOREFRONT, "14:00"))
		self.assertEqual(
			[(entry["level"], entry["kept"]) for entry in found.passed_over],
			[(LOCATION, "13:00"), (MARKET, "12:00"), (COUNTRY, "11:00"), (WHOLE, "10:00")],
		)
		# Each level wins once the ones above it say nothing.
		for missing, winner in (
			("storefront", LOCATION),
			("location", MARKET),
			("market", COUNTRY),
			("country", WHOLE),
		):
			everywhere.pop(missing)
			self.assertEqual(self.found(SAME_DAY, **everywhere).level, winner)

	def test_a_company_changes_which_level_wins(self):
		whole = settings(values={SAME_DAY: "10:00"})
		settings(COUNTRY, "Ghana", values={SAME_DAY: "11:00"})
		settings(STOREFRONT, self.app, values={SAME_DAY: "14:00"})
		self.assertEqual(company_settings.order_of(self.company), company_settings.LEVELS)
		self.assertEqual(self.found(SAME_DAY, storefront=self.app, country="Ghana").level, STOREFRONT)
		whole.append("level_order", {"level": COUNTRY})
		whole.save(ignore_permissions=True)
		# The level named comes first; the ones left out follow in the usual order.
		self.assertEqual(company_settings.order_of(self.company), (COUNTRY, STOREFRONT, LOCATION, MARKET))
		found = self.found(SAME_DAY, storefront=self.app, country="Ghana")
		self.assertEqual((found.level, found.passed_over[0]["level"]), (COUNTRY, STOREFRONT))

	def test_an_exception_for_a_group_of_warehouses_holds_for_those_under_it(self):
		group = frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": "Settings Region",
				"company": self.company,
				"is_group": 1,
			}
		).insert(ignore_permissions=True)
		shelf = frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": "Settings Shelf",
				"company": self.company,
				"parent_warehouse": group.name,
			}
		).insert(ignore_permissions=True)
		settings(LOCATION, group.name, values={SAME_DAY: "12:00", NEXT_DAY: "16:00"})
		found = self.found(SAME_DAY, location=shelf.name)
		self.assertEqual((found.value, found.level, found.target), (time(12, 0), LOCATION, group.name))
		# The warehouse's own exception is nearer than its group's; what it leaves alone comes from the group.
		settings(LOCATION, shelf.name, values={SAME_DAY: "11:00"})
		self.assertEqual(self.found(SAME_DAY, location=shelf.name).target, shelf.name)
		self.assertEqual(self.found(NEXT_DAY, location=shelf.name).target, group.name)
		# A warehouse beside the group follows the company.
		self.assertIsNone(self.found(SAME_DAY, location=self.branch).level)

	def test_settings_set_aside_count_for_nothing(self):
		doc = settings(STOREFRONT, self.app, values={SAME_DAY: "16:00"}, days={"2026-12-30": "Closed"})
		self.assertEqual(self.found(SAME_DAY, storefront=self.app).level, STOREFRONT)
		doc.enabled = 0
		doc.save(ignore_permissions=True)
		rules = company_settings.rules(self.company, storefront=self.app)
		self.assertIsNone(rules.found(SAME_DAY).level)
		self.assertTrue(rules.works("2026-12-30"))


class TestClosedDays(SettingsCase):
	def test_the_company_s_holiday_list_closes_a_day_and_one_storefront_opens_it(self):
		listed = holiday_list("_Bridge Settings Holidays", {"2027-01-01": "New Year's Day"})
		settings(STOREFRONT, self.app, days={"2027-01-01": "Open"})
		everywhere = company_settings.rules(self.company, storefront=self.web).day("2027-01-01")
		self.assertEqual(
			(everywhere.open, everywhere.why, everywhere.target, everywhere.description),
			(False, company_settings.BY_HOLIDAY_LIST, listed, "New Year's Day"),
		)
		at_app = company_settings.rules(self.company, storefront=self.app).day("2027-01-01")
		self.assertEqual(
			(at_app.open, at_app.why, at_app.level, at_app.target), (True, "place", STOREFRONT, self.app)
		)
		# The place page and Check a case say what the storefront's day stands against.
		self.assertEqual(
			[(entry["why"], entry["open"], entry["target"]) for entry in at_app.passed_over],
			[(company_settings.BY_HOLIDAY_LIST, False, listed)],
		)
		# The shop's own list, where the order brought one, is the one that was passed over.
		by_shop = company_settings.rules(self.company, storefront=self.app).day(
			"2027-01-01", shop_closed={getdate("2027-01-01")}
		)
		self.assertEqual([entry["why"] for entry in by_shop.passed_over], [company_settings.BY_SHOP_LIST])
		self.assertTrue(by_shop.open)

	def test_a_location_closes_a_day_of_its_own_and_nothing_is_copied(self):
		holiday_list("_Bridge Settings Holidays", {"2027-01-01": "New Year's Day"})
		here = settings(LOCATION, self.branch, days={"2027-01-04": "Closed"})
		rules = company_settings.rules(self.company, location=self.branch)
		# Its own day, and the company's day without a line of its own.
		self.assertFalse(rules.works("2027-01-04"))
		self.assertFalse(rules.works("2027-01-01"))
		self.assertEqual(len(here.closed_days), 1)
		self.assertTrue(company_settings.rules(self.company).works("2027-01-04"))
		self.assertEqual(
			[(str(day.day), day.open) for day in rules.named_days("2027-01-01", "2027-01-31")],
			[("2027-01-01", False), ("2027-01-04", False)],
		)

	def test_the_days_of_the_week_are_a_setting_and_a_named_day_beats_them(self):
		# Sunday the 27th of December 2026 has no delivery, as ever.
		rules = company_settings.rules(self.company, storefront=self.app)
		sunday = rules.day("2026-12-27")
		self.assertEqual((sunday.open, sunday.why, sunday.level), (False, company_settings.BY_WEEKDAY, None))
		# One storefront delivers every day; the others keep Monday to Saturday.
		settings(STOREFRONT, self.app, values={DAYS: "Mon, Tue, Wed, Thu, Fri, Sat, Sun"})
		self.assertTrue(company_settings.rules(self.company, storefront=self.app).works("2026-12-27"))
		self.assertFalse(company_settings.rules(self.company, storefront=self.web).works("2026-12-27"))
		# The company opens one Sunday by name.
		settings(days={"2027-01-03": "Open"})
		opened = company_settings.rules(self.company, storefront=self.web).day("2027-01-03")
		self.assertEqual((opened.open, opened.level), (True, WHOLE))

	def test_the_most_particular_place_decides_a_day_too(self):
		settings(days={"2027-03-06": "Closed"})
		settings(COUNTRY, "Ghana", days={"2027-03-06": "Open"})
		settings(STOREFRONT, self.app, days={"2027-03-06": "Closed"})
		day = company_settings.rules(self.company, storefront=self.app, country="Ghana").day("2027-03-06")
		self.assertEqual((day.open, day.level), (False, STOREFRONT))
		self.assertEqual(
			[(entry["level"], entry["open"]) for entry in day.passed_over], [(COUNTRY, True), (WHOLE, False)]
		)
		self.assertTrue(
			company_settings.rules(self.company, storefront=self.web, country="Ghana").works("2027-03-06")
		)

	def test_a_day_closed_where_the_goods_leave_from_stays_closed_whoever_opens_it(self):
		"""The POII team's review, 26 Dec 2026: a warehouse closed for a stock count, and a web store
		marked Open on that day, promised a day on which nobody packs."""
		whole = settings(days={"2027-01-05": "Closed"})
		settings(LOCATION, self.branch, days={"2027-01-05": "Closed"})
		settings(STOREFRONT, self.web, days={"2027-01-05": "Open"})
		settings(COUNTRY, "Ghana", days={"2027-01-05": "Open"})
		case = {"storefront": self.web, "location": self.branch, "country": "Ghana"}
		# Whichever level the company puts first: changing the order does not open the warehouse.
		for first in (None, COUNTRY, LOCATION, MARKET):
			if first:
				whole.set("level_order", [{"level": first}])
				whole.save(ignore_permissions=True)
			day = company_settings.rules(self.company, **case).day("2027-01-05")
			self.assertEqual((day.open, day.level, day.target), (False, LOCATION, self.branch), first)
			self.assertEqual(
				sorted((entry["level"], entry["open"]) for entry in day.passed_over),
				[(COUNTRY, True), (STOREFRONT, True), (WHOLE, False)],
			)
			# Said only where somebody's Open was set aside for it.
			self.assertEqual(day.location_decides, first != LOCATION, first)
		# From another warehouse, the storefront's word holds as before.
		elsewhere = company_settings.rules(
			self.company, storefront=self.web, location=erp.warehouse("Settings Other Branch")
		).day("2027-01-05")
		self.assertEqual(
			(elsewhere.open, elsewhere.level, elsewhere.location_decides), (True, STOREFRONT, False)
		)

	def test_only_the_location_itself_opens_a_day_of_its_own(self):
		group = frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": "Settings Closed Region",
				"company": self.company,
				"is_group": 1,
			}
		).insert(ignore_permissions=True)
		inside = frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": "Settings Open Shop",
				"company": self.company,
				"parent_warehouse": group.name,
			}
		).insert(ignore_permissions=True)
		beside = frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": "Settings Shut Shop",
				"company": self.company,
				"parent_warehouse": group.name,
			}
		).insert(ignore_permissions=True)
		settings(LOCATION, group.name, days={"2027-01-05": "Closed"})
		settings(LOCATION, inside.name, days={"2027-01-05": "Open"})
		settings(STOREFRONT, self.web, days={"2027-01-05": "Open"})
		# The group is closed for every warehouse under it, whatever the storefront says ...
		shut = company_settings.rules(self.company, storefront=self.web, location=beside.name).day(
			"2027-01-05"
		)
		self.assertEqual((shut.open, shut.level, shut.target), (False, LOCATION, group.name))
		# ... except the one warehouse that says of itself that it works that day.
		works = company_settings.rules(self.company, storefront=self.web, location=inside.name).day(
			"2027-01-05"
		)
		self.assertTrue(works.open)
		# And where the storefront closes the day, an open warehouse does not open the storefront.
		settings(STOREFRONT, self.app, days={"2027-01-05": "Closed"})
		self.assertFalse(
			company_settings.rules(self.company, storefront=self.app, location=inside.name).works(
				"2027-01-05"
			)
		)

	def test_the_days_of_the_week_written_for_a_location_count_beside_the_winner_s(self):
		"""A storefront that adds Sunday does not make a warehouse work on Sunday."""
		settings(
			STOREFRONT,
			self.app,
			values={DAYS: "Mon, Tue, Wed, Thu, Fri, Sat, Sun"},
			days={"2027-01-02": "Open"},
		)
		settings(LOCATION, self.branch, values={DAYS: "Mon, Tue, Wed, Thu, Fri"})
		rules = company_settings.rules(self.company, storefront=self.app, location=self.branch)
		found = rules.found(DAYS)
		self.assertEqual((found.level, found.words, found.passed_over), (STOREFRONT, "Every day", []))
		self.assertEqual(
			[(entry["level"], entry["target"], entry["words"]) for entry in found.also_counts],
			[(LOCATION, self.branch, "Monday to Friday")],
		)
		# Friday the 25th of December 2026 has both; Saturday and Sunday lack the warehouse.
		self.assertTrue(rules.works("2026-12-25"))
		for weekend in ("2026-12-26", "2026-12-27"):
			day = rules.day(weekend)
			self.assertEqual(
				(day.open, day.why, day.level, day.target, day.location_decides),
				(False, company_settings.BY_WEEKDAY, LOCATION, self.branch, True),
			)
		# The storefront opens Saturday the 2nd of January by name: still not the warehouse's day.
		named = rules.day("2027-01-02")
		self.assertEqual((named.open, named.why, named.level), (False, company_settings.BY_WEEKDAY, LOCATION))
		self.assertEqual(
			[(entry["level"], entry["open"]) for entry in named.passed_over], [(STOREFRONT, True)]
		)
		# From a warehouse that writes no days of its own, the storefront's days hold.
		free = company_settings.rules(self.company, storefront=self.app)
		self.assertTrue(free.works("2026-12-27") and free.works("2027-01-02"))
		self.assertEqual(free.found(DAYS).also_counts, [])
		# The storefront with fewer days than the warehouse keeps its fewer days.
		settings(STOREFRONT, self.web, values={DAYS: "Mon, Tue"})
		few = company_settings.rules(self.company, storefront=self.web, location=self.branch)
		self.assertTrue(few.works("2026-12-22"))
		self.assertEqual(few.day("2026-12-23").level, STOREFRONT)
		# A cut-off time is a choice, not something a place cannot do: the order of the levels decides.
		settings(MARKET, self.ghana, values={SAME_DAY: "11:00", DAYS: "Mon, Tue, Wed"})
		chosen = company_settings.rules(self.company, storefront=self.app, market=self.ghana)
		self.assertEqual([entry["level"] for entry in chosen.found(DAYS).passed_over], [MARKET])
		self.assertEqual(chosen.found(DAYS).also_counts, [])

	def test_a_weekly_day_off_in_the_holiday_list_is_not_a_holiday(self):
		listed = frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": "_Bridge Settings Weekly",
				"from_date": "2026-12-01",
				"to_date": "2026-12-31",
				"holidays": [{"holiday_date": "2026-12-23", "description": "Wednesday off", "weekly_off": 1}],
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value("Company", erp.COMPANY, "default_holiday_list", listed.name)
		frappe.clear_document_cache("Company", erp.COMPANY)
		self.assertTrue(company_settings.rules(self.company).works("2026-12-23"))


class TestTheRecord(SettingsCase):
	def test_what_it_keeps_is_put_in_one_form(self):
		doc = settings(STOREFRONT, self.app, values={SAME_DAY: "9:5", DAYS: "sat, monday ,Tue"})
		self.assertEqual([row.value for row in doc.values], ["09:05", "Mon, Tue, Sat"])
		self.assertEqual(doc.title, f"{self.company}: {self.app} (storefront)")
		self.assertEqual(settings().title, f"{self.company}: whole company")

	def test_a_value_that_cannot_be_read_is_refused_with_what_to_type(self):
		for key, value, words in (
			(SAME_DAY, "3 pm", "needs a time of day by the 24-hour clock, such as 15:00"),
			(SAME_DAY, "25:00", "needs a time of day"),
			(DAYS, "weekdays", "needs days of the week, such as Mon, Tue, Wed"),
		):
			with self.assertRaises(validation_errors()) as refused:
				settings(STOREFRONT, self.app, values={key: value})
			self.assertIn(words, str(refused.exception))

	def test_one_record_for_each_place_and_each_line_once(self):
		settings(STOREFRONT, self.app, values={SAME_DAY: "16:00"})
		with self.assertRaises(validation_errors()) as refused:
			settings(STOREFRONT, self.app, values={NEXT_DAY: "16:00"})
		self.assertIn("There are already settings for", str(refused.exception))
		doc = frappe.new_doc(RECORD)
		doc.update({"company": self.company, "level": STOREFRONT, "storefront": self.web})
		for value in ("14:00", "15:00"):
			doc.append("values", {"setting": catalogue.BY_KEY[SAME_DAY].label, "value": value})
		with self.assertRaises(validation_errors()) as refused:
			doc.insert(ignore_permissions=True)
		self.assertIn("is in the list twice", str(refused.exception))
		doc.values = doc.values[:1]
		for _twice in range(2):
			doc.append("closed_days", {"day": "2027-01-04", "what": "Closed"})
		with self.assertRaises(validation_errors()) as refused:
			doc.insert(ignore_permissions=True)
		self.assertIn("is in the list of days twice", str(refused.exception))

	def test_a_place_has_to_be_named_and_to_belong_to_the_company(self):
		with self.assertRaises(validation_errors()):
			settings(STOREFRONT, None, values={SAME_DAY: "16:00"})
		with self.assertRaises(validation_errors()) as refused:
			settings(LOCATION, self.branch, company=self.other)
		self.assertIn(f"is a warehouse of {self.company}", str(refused.exception))
		with self.assertRaises(validation_errors()) as refused:
			settings(MARKET, self.ghana, company=self.other)
		self.assertIn(f"are booked by {self.company}", str(refused.exception))

	def test_which_level_wins_is_kept_for_the_whole_company_only(self):
		here = settings(STOREFRONT, self.app, level_order=[{"level": COUNTRY}])
		self.assertEqual(here.level_order, [])
		whole = frappe.new_doc(RECORD)
		whole.update({"company": self.company, "level": WHOLE})
		for _twice in range(2):
			whole.append("level_order", {"level": COUNTRY})
		with self.assertRaises(validation_errors()) as refused:
			whole.insert(ignore_permissions=True)
		self.assertIn("Each level goes there once", str(refused.exception))

	def test_the_list_of_settings_and_the_record_s_choices_are_the_same(self):
		options = frappe.get_meta("Bridge Setting Value").get_field("setting").options.split("\n")
		self.assertEqual(options, [setting.label for setting in catalogue.SETTINGS])
		for setting in catalogue.SETTINGS:
			# Every built-in value is one the record itself would accept.
			self.assertEqual(catalogue.kept(setting, setting.built_in), setting.built_in)


class TestTheWordsOfAValue(PIMTestCase):
	def test_times_and_days_read_as_a_person_says_them(self):
		same_day, days = catalogue.BY_KEY[SAME_DAY], catalogue.BY_KEY[DAYS]
		for kept, words in (
			("15:00", "3:00 pm"),
			("09:05", "9:05 am"),
			("12:00", "12:00 noon"),
			("00:00", "12:00 midnight"),
		):
			self.assertEqual(catalogue.in_words(same_day, kept), words)
		for kept, words in (
			("Mon, Tue, Wed, Thu, Fri, Sat", "Monday to Saturday"),
			("Mon, Tue, Wed, Thu, Fri, Sat, Sun", "Every day"),
			("Mon, Wed, Fri", "Monday, Wednesday and Friday"),
			("Sat, Sun", "Saturday and Sunday"),
			("Sun", "Sunday"),
		):
			self.assertEqual(catalogue.in_words(days, kept), words)

	def test_a_number_and_a_yes_or_no_are_kinds_too(self):
		number = catalogue.Setting("days_kept", "Days Kept", catalogue.NUMBER, "7", "Test", "")
		self.assertEqual((catalogue.kept(number, " 07 "), catalogue.value_of(number, "7")), ("7", 7))
		with self.assertRaises(ValueError):
			catalogue.kept(number, "a week")
		yes_no = catalogue.Setting("told", "Told", catalogue.YES_NO, "No", "Test", "")
		self.assertEqual((catalogue.kept(yes_no, "yes"), catalogue.value_of(yes_no, "Yes")), ("Yes", True))
		self.assertEqual((catalogue.kept(yes_no, "0"), catalogue.value_of(yes_no, "No")), ("No", False))
		with self.assertRaises(ValueError):
			catalogue.kept(yes_no, "maybe")


class TestThePage(SettingsCase):
	def test_a_place_gets_a_record_with_its_first_exception_and_loses_it_with_its_last(self):
		self.assertFalse(frappe.db.exists(RECORD, {"company": self.company}))
		page.keep(self.company, STOREFRONT, SAME_DAY, "16:00:00", target=self.app, note="Its own riders")
		[name] = frappe.get_all(RECORD, filters={"company": self.company}, pluck="name")
		doc = frappe.get_doc(RECORD, name)
		self.assertEqual((doc.level, doc.storefront), (STOREFRONT, self.app))
		self.assertEqual(
			[(row.setting, row.value, row.note) for row in doc.values],
			[(catalogue.BY_KEY[SAME_DAY].label, "16:00", "Its own riders")],
		)
		# Changing it again changes the same line.
		page.keep(self.company, STOREFRONT, SAME_DAY, "16:30", target=self.app)
		page.keep_day(
			self.company, STOREFRONT, "2027-01-04", "Closed", target=self.app, description="Stock count"
		)
		doc.reload()
		self.assertEqual(
			([row.value for row in doc.values], [str(row.day) for row in doc.closed_days]),
			(["16:30"], ["2027-01-04"]),
		)
		# Following the company again takes the lines away, and with the last one the record.
		page.follow(self.company, STOREFRONT, SAME_DAY, target=self.app)
		self.assertTrue(frappe.db.exists(RECORD, name))
		answer = page.follow_day(self.company, STOREFRONT, "2027-01-04", target=self.app)
		self.assertIsNone(answer["record"])
		self.assertFalse(frappe.db.exists(RECORD, name))
		# Asking to follow where nothing differs changes nothing.
		self.assertIsNone(page.follow(self.company, STOREFRONT, SAME_DAY, target=self.app)["record"])

	def test_the_company_s_page_says_what_holds_and_who_differs(self):
		day = str(add_days(nowdate(), 10))
		other = str(add_days(nowdate(), 12))
		holiday_list("_Bridge Settings Page Holidays", {day: "A holiday"})
		page.keep(self.company, WHOLE, SAME_DAY, "14:00")
		page.keep(self.company, STOREFRONT, SAME_DAY, "16:00", target=self.app, note="Its own riders")
		page.keep_day(self.company, STOREFRONT, day, "Open", target=self.app)
		page.keep_day(self.company, LOCATION, other, "Closed", target=self.branch, description="Stock count")
		data = page.overview(self.company)
		self.assertTrue(data["can_write"])
		self.assertIn(self.company, data["companies"])
		same, next_day = (
			next(row for row in data["settings"] if row["key"] == key) for key in (SAME_DAY, NEXT_DAY)
		)
		self.assertEqual(
			(same["words"], same["level"], same["built_in_words"]), ("2:00 pm", WHOLE, "3:00 pm")
		)
		self.assertEqual(
			[(entry["level"], entry["target"], entry["words"], entry["note"]) for entry in same["differs"]],
			[(STOREFRONT, self.app, "4:00 pm", "Its own riders")],
		)
		self.assertEqual((next_day["words"], next_day["level"], next_day["differs"]), ("5:00 pm", None, []))
		[closed] = data["days"]
		self.assertEqual(
			(closed["day"], closed["open"], closed["why"], closed["description"]),
			(day, False, "holiday_list", "A holiday"),
		)
		self.assertEqual(
			[(entry["target"], entry["open"]) for entry in closed["differs"]], [(self.app, True)]
		)
		self.assertEqual(
			[(entry["day"], entry["target"], entry["open"]) for entry in data["elsewhere"]],
			[(other, self.branch, False)],
		)
		self.assertEqual(data["order"], list(company_settings.LEVELS))
		# Every storefront is listed, those that differ first; a location only once it differs.
		storefronts = data["levels"][STOREFRONT]
		self.assertEqual(
			(storefronts[0]["target"], storefronts[0]["settings"], storefronts[0]["days"]), (self.app, 1, 1)
		)
		self.assertIn(self.web, [entry["target"] for entry in storefronts if not entry["record"]])
		self.assertEqual([entry["target"] for entry in data["levels"][LOCATION]], [self.branch])
		self.assertIn(self.branch, data["choices"][LOCATION])
		self.assertIn(self.ghana, data["choices"][MARKET])

	def test_a_day_of_erpnext_s_holiday_list_is_kept_open_for_deliveries_and_closed_again(self):
		"""ERPNext uses the Default Holiday List for staff holidays too. One press on the company's
		page keeps delivering on such a day, and Remove gives the day back to the list."""
		day = str(add_days(nowdate(), 10))
		holiday_list("_Bridge Settings Page Holidays", {day: "Staff day"})
		page.keep_day(self.company, WHOLE, day, "Open", description="Staff day")
		[kept] = page.overview(self.company)["days"]
		self.assertEqual((kept["day"], kept["open"], kept["why"], kept["level"]), (day, True, "place", WHOLE))
		self.assertEqual(
			[(entry["why"], entry["open"]) for entry in kept["passed_over"]], [("holiday_list", False)]
		)
		# It holds for an order too, whatever list the shop sent with it.
		rules = company_settings.rules(self.company, storefront=self.app)
		self.assertTrue(rules.day(day, set()).open)
		self.assertTrue(rules.day(day, {getdate(day)}).open)
		page.follow_day(self.company, WHOLE, day)
		[closed] = page.overview(self.company)["days"]
		self.assertEqual((closed["open"], closed["why"]), (False, "holiday_list"))
		self.assertFalse(company_settings.rules(self.company, storefront=self.app).day(day, set()).open)

	def test_one_place_s_page_says_what_differs_there_and_what_it_takes_from_the_company(self):
		day = str(add_days(nowdate(), 10))
		holiday_list("_Bridge Settings Page Holidays", {day: "A holiday"})
		page.keep(self.company, WHOLE, NEXT_DAY, "18:00")
		page.keep(self.company, STOREFRONT, SAME_DAY, "16:00", target=self.app)
		page.keep_day(self.company, STOREFRONT, day, "Open", target=self.app)
		data = page.place(self.company, STOREFRONT, self.app)
		by_key = {row["key"]: row for row in data["settings"]}
		self.assertEqual((by_key[SAME_DAY]["here"], by_key[SAME_DAY]["words"]), (True, "4:00 pm"))
		self.assertEqual(
			(by_key[NEXT_DAY]["here"], by_key[NEXT_DAY]["level"], by_key[NEXT_DAY]["words"]),
			(False, WHOLE, "6:00 pm"),
		)
		self.assertEqual((by_key[DAYS]["here"], by_key[DAYS]["level"]), (False, None))
		self.assertEqual(
			[(row["day"], row["open"], row["here"]) for row in data["days"]], [(day, True, True)]
		)
		self.assertTrue(data["record"])
		# A storefront with nothing of its own: the company's day, and no record.
		other = page.place(self.company, STOREFRONT, self.web)
		self.assertEqual(
			[(row["day"], row["open"], row["here"]) for row in other["days"]], [(day, False, False)]
		)
		self.assertIsNone(other["record"])

	def test_a_case_says_where_each_value_comes_from_and_what_was_passed_over(self):
		page.keep(self.company, WHOLE, SAME_DAY, "10:00")
		page.keep(self.company, COUNTRY, SAME_DAY, "11:00", target="Ghana")
		page.keep(self.company, STOREFRONT, SAME_DAY, "14:00", target=self.app)
		answer = page.check(self.company, storefront=self.app, country="Ghana", location="", market="")
		same = next(row for row in answer["settings"] if row["key"] == SAME_DAY)
		self.assertEqual((same["words"], same["level"], same["target"]), ("2:00 pm", STOREFRONT, self.app))
		self.assertEqual(
			[(entry["level"], entry["words"]) for entry in same["passed_over"]],
			[(COUNTRY, "11:00 am"), (WHOLE, "10:00 am")],
		)
		self.assertEqual(answer["order"], list(company_settings.LEVELS))

	def test_a_case_says_when_the_place_the_goods_leave_from_decided(self):
		soon = str(add_days(nowdate(), 5))
		page.keep_day(self.company, LOCATION, soon, "Closed", target=self.branch, description="Stock count")
		page.keep_day(self.company, STOREFRONT, soon, "Open", target=self.web)
		page.keep(self.company, STOREFRONT, DAYS, "Mon, Tue, Wed, Thu, Fri, Sat, Sun", target=self.web)
		page.keep(self.company, LOCATION, DAYS, "Mon, Tue, Wed, Thu, Fri", target=self.branch)
		answer = page.check(self.company, storefront=self.web, location=self.branch, market="", country="")
		[day] = answer["days"]
		self.assertEqual(
			(day["day"], day["open"], day["level"], day["target"], day["location_decides"]),
			(soon, False, LOCATION, self.branch, True),
		)
		self.assertEqual(
			[(entry["level"], entry["open"]) for entry in day["passed_over"]], [(STOREFRONT, True)]
		)
		days = next(row for row in answer["settings"] if row["key"] == DAYS)
		self.assertEqual((days["level"], days["words"], days["passed_over"]), (STOREFRONT, "Every day", []))
		self.assertEqual(
			[(entry["level"], entry["target"], entry["words"]) for entry in days["also_counts"]],
			[(LOCATION, self.branch, "Monday to Friday")],
		)
		# The storefront's own page still shows the day as it wrote it: its word is not lost, and
		# counts again for goods that leave from elsewhere.
		[at_web] = page.place(self.company, STOREFRONT, self.web)["days"]
		self.assertEqual((at_web["open"], at_web["here"], at_web["location_decides"]), (True, True, False))

	def test_the_order_of_who_wins_is_changed_from_the_page(self):
		page.keep(self.company, COUNTRY, SAME_DAY, "11:00", target="Ghana")
		page.keep(self.company, STOREFRONT, SAME_DAY, "14:00", target=self.app)
		answer = page.keep_order(self.company, json.dumps([COUNTRY, STOREFRONT, LOCATION, MARKET]))
		self.assertEqual(answer["order"], [COUNTRY, STOREFRONT, LOCATION, MARKET])
		self.assertEqual(self.found(SAME_DAY, storefront=self.app, country="Ghana").level, COUNTRY)
		with self.assertRaises(validation_errors()):
			page.keep_order(self.company, json.dumps([COUNTRY, COUNTRY, LOCATION, MARKET]))
		# Back to the usual order: the company's record, which now says nothing, goes.
		page.keep_order(self.company, json.dumps(list(company_settings.LEVELS)))
		self.assertFalse(frappe.db.exists(RECORD, {"company": self.company, "level": WHOLE}))
		self.assertEqual(company_settings.order_of(self.company), company_settings.LEVELS)

	def test_who_may_read_and_who_may_change(self):
		page.keep(self.company, STOREFRONT, SAME_DAY, "16:00", target=self.app)
		reader = make_user("settings-sales-manager@example.com", "Sales Manager").name
		stranger = make_user("settings-sales-user@example.com", "Sales User").name
		manager = make_user("settings-pim-manager@example.com", "PIM Manager").name
		frappe.set_user(reader)
		self.assertFalse(page.overview(self.company)["can_write"])
		self.assertEqual(page.place(self.company, STOREFRONT, self.app)["settings"][1]["words"], "4:00 pm")
		with self.assertRaises(frappe.PermissionError):
			page.keep(self.company, STOREFRONT, SAME_DAY, "17:00", target=self.app)
		with self.assertRaises(frappe.PermissionError):
			page.follow(self.company, STOREFRONT, SAME_DAY, target=self.app)
		frappe.set_user(stranger)
		for read in (
			lambda: page.overview(self.company),
			lambda: page.place(self.company, STOREFRONT, self.app),
			lambda: page.check(self.company),
		):
			with self.assertRaises(frappe.PermissionError):
				read()
		frappe.set_user(manager)
		page.keep(self.company, STOREFRONT, SAME_DAY, "17:00", target=self.app)
		self.assertEqual(self.found(SAME_DAY, storefront=self.app).kept, "17:00")


class TestThePromisedDay(OrderCase):
	"""The first place that asks: the day promised for a Medusa order (medusa/promise.py)."""

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.clear_document_cache, "Company", erp.COMPANY)
		frappe.db.set_value("Company", erp.COMPANY, "default_holiday_list", None)
		frappe.clear_document_cache("Company", erp.COMPANY)
		self.web, self.app = sales_channel(WEB), sales_channel(APP)

	def day(self, name, paid, **where):
		from datetime import datetime
		from zoneinfo import ZoneInfo

		from frappe.utils import get_system_timezone

		local = datetime.fromisoformat(paid).replace(tzinfo=ZoneInfo(get_system_timezone()))
		in_utc = local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
		return str(promise.promised_day(erp.COMPANY, [{"name": name, "total": 50}], in_utc, **where))

	def test_a_storefront_s_own_cut_off_and_days_move_its_promise_only(self):
		# Wednesday the 23rd of December 2026, paid at half past three.
		settings(STOREFRONT, self.app, values={SAME_DAY: "16:00", DAYS: "Mon, Tue, Wed, Thu, Fri, Sat, Sun"})
		self.assertEqual(self.day(SAME, "2026-12-23 15:30:00", storefront=self.app), "2026-12-23")
		self.assertEqual(self.day(SAME, "2026-12-23 15:30:00", storefront=self.web), "2026-12-24")
		self.assertEqual(self.day(SAME, "2026-12-23 15:30:00"), "2026-12-24")
		# Saturday evening: Sunday at the storefront that delivers every day, Monday elsewhere.
		self.assertEqual(self.day(NEXT, "2026-12-26 10:00:00", storefront=self.app), "2026-12-27")
		self.assertEqual(self.day(NEXT, "2026-12-26 10:00:00", storefront=self.web), "2026-12-28")

	def test_a_closed_day_only_moves_the_promise_and_an_order_on_it_is_still_promised(self):
		settings(days={"2026-12-23": "Closed", "2026-12-24": "Closed"})
		# Paid on a closed day, at any hour: the order stands, and is promised for the next open day.
		self.assertEqual(self.day(SAME, "2026-12-23 09:00:00"), "2026-12-25")
		self.assertEqual(self.day(SAME, "2026-12-23 23:30:00"), "2026-12-25")
		self.assertEqual(self.day(NEXT, "2026-12-22 10:00:00"), "2026-12-25")

	def test_a_closed_warehouse_moves_the_promise_and_the_order_is_still_promised(self):
		"""The POII team's two tests: storefront Open with location Closed gives the next working
		day whatever order the company chose, and the order is taken all the same."""
		branch = erp.warehouse("Settings Branch")
		whole = settings(values={SAME_DAY: "15:00"})
		settings(LOCATION, branch, days={"2026-12-23": "Closed"})
		settings(STOREFRONT, self.web, days={"2026-12-23": "Open"})
		for first in (None, COUNTRY, LOCATION):
			if first:
				whole.set("level_order", [{"level": first}])
				whole.save(ignore_permissions=True)
			# Paid on the closed Wednesday, in the morning and at night: promised, for Thursday.
			for paid in ("2026-12-23 09:00:00", "2026-12-23 23:30:00"):
				self.assertEqual(
					self.day(SAME, paid, storefront=self.web, location=branch), "2026-12-24", first
				)
			self.assertEqual(
				self.day(NEXT, "2026-12-22 10:00:00", storefront=self.web, location=branch), "2026-12-24"
			)
		# The same storefront, goods leaving from elsewhere: the day it opened holds.
		self.assertEqual(self.day(SAME, "2026-12-23 09:00:00", storefront=self.web), "2026-12-23")

	def test_a_shop_s_own_list_counts_beside_erpnext_s_and_what_is_written_here_comes_first(self):
		"""All teams, 25 Dec 2026: a Medusa shop keeps its holidays and puts them on each order. The
		owner, 26 Dec 2026: for a shop connected to ERPNext the ERPNext admins have the final say."""
		holiday_list("_Bridge Settings Overruled", {"2026-12-30": "Only in ERPNext"})
		branch = erp.warehouse("Settings Branch")
		new_year = [{"date": "2027-01-01", "name": "New Year's Day"}]

		def day(paid, closed, **where):
			from datetime import datetime
			from zoneinfo import ZoneInfo

			from frappe.utils import get_system_timezone

			local = datetime.fromisoformat(paid).replace(tzinfo=ZoneInfo(get_system_timezone()))
			in_utc = local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
			method = {"name": NEXT, "total": 50, "metadata": {"cetech_delivery": {"closed": closed}}}
			return str(promise.promised_day(erp.COMPANY, [method], in_utc, **where))

		# Both lists: the 30th, which only ERPNext closes, and the 1st, which only the shop closes.
		self.assertEqual(day("2026-12-29 10:00:00", new_year), "2026-12-31")
		self.assertEqual(day("2026-12-31 10:00:00", new_year), "2027-01-02")
		# The shared case of the teams: the shop says deliveries run on the 1st (its list is empty),
		# paid on Thursday by 5 pm. That gives Friday the 1st only while ERPNext does not close it.
		self.assertEqual(day("2026-12-31 10:00:00", []), "2027-01-01")
		by_erpnext = company_settings.rules(erp.COMPANY).day("2026-12-30", set())
		self.assertEqual((by_erpnext.open, by_erpnext.why), (False, company_settings.BY_HOLIDAY_LIST))
		# Marked Open on the page, a day of ERPNext's list has delivery again, whatever the shop sent.
		kept_open = settings(days={"2026-12-30": "Open"})
		self.assertEqual(day("2026-12-29 10:00:00", new_year), "2026-12-30")
		self.assertEqual(day("2026-12-29 10:00:00", []), "2026-12-30")
		frappe.delete_doc(RECORD, kept_open.name, ignore_permissions=True)
		# One storefront is open on the shop's holiday, and one location closes a day of its own.
		settings(STOREFRONT, self.app, days={"2027-01-01": "Open"})
		settings(LOCATION, branch, days={"2026-12-30": "Closed"})
		self.assertEqual(day("2026-12-31 10:00:00", new_year, storefront=self.app), "2027-01-01")
		self.assertEqual(day("2026-12-31 10:00:00", new_year, storefront=self.web), "2027-01-02")
		self.assertEqual(day("2026-12-29 10:00:00", new_year, location=branch), "2026-12-31")
		found = company_settings.rules(erp.COMPANY).day("2027-01-01", {getdate("2027-01-01")})
		self.assertEqual((found.open, found.why), (False, company_settings.BY_SHOP_LIST))

	def test_the_draft_of_an_order_takes_its_own_storefront_s_settings(self):
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.sales_channel = self.web
		connection.append("medusa_channels", {"medusa_sales_channel": "sc_MATLAO", "sales_channel": self.app})
		connection.save(ignore_permissions=True)
		# The order is paid on Monday the 14th; next day is Tuesday the 15th, which the app keeps closed.
		settings(STOREFRONT, self.app, days={"2026-12-15": "Closed"})
		promised, said = {}, {}
		for number, channel in (("order_APP", "sc_MATLAO"), ("order_WEB", "sc_WEB")):
			record = self.order(number=number, paint=False)
			record["shipping_methods"][0]["name"] = NEXT
			record["sales_channel_id"] = channel
			medusa_orders.read_orders(self.store.name, commit=False)
			[part] = self.parts(number)
			# The order was taken in on a day its storefront keeps closed, and it becomes a draft like any other.
			self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
			draft = frappe.db.get_value(ORDER, part.name, "sales_order")
			promised[number] = str(getdate(frappe.db.get_value("Sales Order", draft, "delivery_date")))
			said[number] = [
				text
				for text in frappe.get_all(
					"Comment",
					filters={
						"reference_doctype": "Sales Order",
						"reference_name": draft,
						"comment_type": "Comment",
					},
					pluck="content",
				)
				if "gave the customer" in text
			]
		self.assertEqual(promised, {"order_APP": "2026-12-16", "order_WEB": "2026-12-15"})
		# The shop's fixed words gave both customers the 15th. Where ERPNext counts a later day, the
		# draft tells staff, so that somebody tells the customer (asked for by the Medusa team).
		self.assertEqual(said["order_WEB"], [])
		[words] = said["order_APP"]
		self.assertIn(f"gave the customer {formatdate('2026-12-15')}.", words)
		self.assertIn("tell the customer the new day", words)

	def test_the_day_the_shop_s_own_words_gave_knows_nothing_of_erpnext(self):
		holiday_list("_Bridge Settings Not Told", {"2026-12-24": "Only in ERPNext"})
		settings(values={NEXT_DAY: "12:00"})

		def days(paid, closed=None):
			from datetime import datetime
			from zoneinfo import ZoneInfo

			from frappe.utils import get_system_timezone

			local = datetime.fromisoformat(paid).replace(tzinfo=ZoneInfo(get_system_timezone()))
			in_utc = local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
			method = {"name": NEXT, "total": 50}
			if closed is not None:
				method["metadata"] = {"cetech_delivery": {"closed": closed}}
			return str(promise.told_day([method], in_utc)), str(
				promise.promised_day(erp.COMPANY, [method], in_utc)
			)

		# Tuesday the 22nd at 2 pm. The shop says "paid by 5 pm: tomorrow"; the company chose noon.
		self.assertEqual(days("2026-12-22 14:00:00"), ("2026-12-23", "2026-12-25"))
		# Wednesday morning: the shop says Thursday, which only ERPNext's list closes.
		self.assertEqual(days("2026-12-23 09:00:00"), ("2026-12-24", "2026-12-25"))
		# A day the shop's own list closes was read by the customer: both give the same day.
		closed = [{"date": "2026-12-24", "name": "Closed at the shop"}]
		self.assertEqual(days("2026-12-23 09:00:00", closed), ("2026-12-25", "2026-12-25"))
		# The shop's list says deliveries run on the 24th and ERPNext closes it: ERPNext has the
		# final say, and the two days differ, which is what the draft tells staff.
		self.assertEqual(days("2026-12-23 09:00:00", []), ("2026-12-24", "2026-12-25"))
		# No Same-day or Next-day choice, no day.
		self.assertIsNone(promise.told_day([{"name": "Pick up", "total": 0}], "2026-12-23 09:00:00"))


class TestBuyingIsNeverTiedToHours(PIMTestCase):
	"""The owner, 26 Dec 2026: an online shop takes orders and payments at every hour of every day.
	Closed days, the days of the week and cut-off times change the day that is promised and nothing
	else. So the only code that may ask for them is the code that works out the promised day. A shop
	that follows ERPNext is given them for the same purpose (`company_settings/for_shops.py`), and
	its contract says the same of the shop's side."""

	def test_only_the_promised_day_asks_for_a_company_s_days_and_times(self):
		root = Path(cetech_commerce_bridge.__file__).resolve().parent
		own = ("company_settings/", "commerce_bridge/doctype/bridge_company_settings/", "tests/")
		asking = {}
		for path in root.rglob("*.py"):
			where = path.relative_to(root).as_posix()
			if where.startswith(own):
				continue
			found = re.findall(
				r"(?m)^\s*(?:from|import)\s+cetech_commerce_bridge(?:\.| import )company_settings\b.*$",
				path.read_text(encoding="utf-8"),
			)
			if found:
				asking[where] = [line.strip() for line in found]
		self.assertEqual(
			asking,
			{
				"medusa/promise.py": ["from cetech_commerce_bridge import company_settings"],
				# Only the name of the customer's country, to choose which settings hold.
				"medusa/orders.py": ["from cetech_commerce_bridge.company_settings import country_called"],
				# Neither of these two asks for a day or a time. The first checks, on save, the login
				# a shop reads its own days and times with; the second makes that login's role.
				"commerce_bridge/doctype/bridge_store_connection/bridge_store_connection.py": [
					"from cetech_commerce_bridge.company_settings import for_shops"
				],
				"install.py": ["from cetech_commerce_bridge.company_settings import for_shops"],
				# This one asks for a shop's whole set, to send it to a Medusa store that follows
				# ERPNext. It decides nothing with it: the store promises a day from it.
				"medusa/delivery_settings.py": [
					"from cetech_commerce_bridge.company_settings import for_shops"
				],
			},
		)

	def test_the_promised_day_is_asked_for_by_the_draft_alone(self):
		root = Path(cetech_commerce_bridge.__file__).resolve().parent
		asking = [
			path.relative_to(root).as_posix()
			for path in root.rglob("*.py")
			if "tests/" not in path.relative_to(root).as_posix()
			and re.search(
				r"(?m)^\s*(?:from|import)\s+cetech_commerce_bridge\.medusa(?:\.| import )promise\b",
				path.read_text(encoding="utf-8"),
			)
		]
		self.assertEqual(asking, ["medusa/orders.py"])
