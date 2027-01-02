# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The first page for a login that ERPNext keeps to one company (own_limits.py): each number is that of the
rows the person can open, and another company's older work never takes the places of their own.

The orders and documents are ERPNext's own. Some of them are then given to a second company in the
table, as if that company had sold them.
"""

import json
from pathlib import Path
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge import own_limits, simple
from cetech_commerce_bridge.guided import invoices, late, prices, withdrawn
from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.patches.v0_41 import web_orders_name_their_company
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import FLAT_RATE, as_user
from cetech_commerce_bridge.tests.test_guided_invoices import INVOICE, NOTE, PAYMENT, InvoicesCase, submit
from cetech_commerce_bridge.tests.test_medusa import SECOND, second_company
from cetech_commerce_bridge.tests.test_orders import order
from cetech_commerce_bridge.tests.test_simple import UNKNOWN
from cetech_commerce_bridge.woocommerce.orders import ORDER, make_sales_orders

SALES_ORDER = "Sales Order"


class LimitedCase(InvoicesCase):
	def setUp(self):
		super().setUp()
		second_company()
		self.one_company = self.kept_to(
			"limits.sales@example.test", "Sales Manager", "Sales User", "Stock User"
		)
		self.one_keeper = self.kept_to("limits.keeper@example.test", "Stock User", "Stock Manager")
		self.one_accounts = self.kept_to("limits.accounts@example.test", "Accounts User", "Accounts Manager")

	def kept_to(self, email, *roles):
		"""A login that ERPNext keeps to the tests' first company."""
		user = make_user(email, roles[0])
		user.add_roles(*roles[1:])
		limit = {"user": user.name, "allow": "Company", "for_value": erp.COMPANY}
		if not frappe.db.exists("User Permission", limit):
			doc = {"doctype": "User Permission", **limit, "apply_to_all_doctypes": 1}
			frappe.get_doc(doc).insert(ignore_permissions=True)
		self.addCleanup(frappe.cache.hdel, "user_permissions", user.name)
		return user

	def theirs(self, doctype, name):
		"""This record is the second company's."""
		field = "order_company" if doctype == ORDER else "company"
		frappe.db.set_value(doctype, name, field, SECOND, update_modified=False)

	def home(self, user):
		return {group["key"]: group for group in as_user(user, simple.home)["groups"]}

	def listed(self, user, key):
		return [row["name"] for row in as_user(user, simple.orders, key)["rows"]]


class TestTheFirstPageOfOneCompany(LimitedCase):
	def test_each_number_is_that_of_the_orders_this_person_can_open(self):
		momo = {"payment_method": "cetech_momo", "status": "on-hold", "date_paid_gmt": None}
		self.read(
			*(order(number) for number in (9801, 9802)),
			*(order(number, lines=UNKNOWN) for number in (9803, 9804, 9805, 9806)),
			*(order(number, transaction_id="", **momo) for number in (9807, 9808)),
		)
		make_sales_orders(names=json.dumps([self.name(number) for number in (9803, 9804, 9805, 9806)]))
		for number in (9805, 9806):
			frappe.db.set_value(ORDER, self.name(number), "payment_problem", 1)
		for number in (9811, 9812, 9813, 9814):
			draft = self.kept_order(number, shipping_lines=FLAT_RATE)
			if number > 9812:
				draft.submit()
		for number in (9815, 9816):
			self.pick_up(number)
			self.press(number)
		kinds = {
			"paid": (9801, 9802),
			"stopped": (9803, 9804),
			"payments": (9805, 9806),
			"money": (9807, 9808),
			"submit": (9811, 9812),
			"deliver": (9813, 9814),
			"collect": (9815, 9816),
		}
		before = self.home(self.one_company)
		for _mine, others in kinds.values():
			self.theirs(ORDER, self.name(others))
		after = self.home(self.one_company)
		for key, (mine, others) in kinds.items():
			with self.subTest(key):
				listed = self.listed(self.one_company, key)
				self.assertIn(self.name(mine), listed)
				self.assertNotIn(self.name(others), listed)
				self.assertEqual(after[key]["count"], len(listed))
				self.assertLess(after[key]["count"], before[key]["count"])
		# Whoever is kept to no company still sees both.
		self.assertEqual(self.home(self.lead)["paid"]["count"], before["paid"]["count"])

	def test_the_page_knows_each_list_by_its_name(self):
		"""A list it does not know shows every order: "See all 7" of customers who came back led to those."""
		page = Path(simple.__file__).parent / "commerce_bridge" / "page" / "store_home" / "store_home.js"
		lists = page.read_text().split("const GROUPS = {", 1)[1].split("};", 1)[0]
		for group in as_user(self.one_company, simple._order_groups):
			with self.subTest(group["key"]):
				self.assertIn(f'{group["key"]}: "{group["title"]}"', lists)

	def test_another_company_s_older_orders_take_nobody_s_place(self):
		for number, day in ((9821, "2026-11-01T08:00:00"), (9822, "2026-11-02T08:00:00")):
			self.kept_order(number, shipping_lines=FLAT_RATE, date_created_gmt=day).submit()
		old, mine = self.name(9821), self.name(9822)
		self.theirs(ORDER, old)
		self.theirs(SALES_ORDER, self.kept(9821).sales_order)
		with patch.object(simple, "MOST_LOOKED_AT", 1):
			self.assertEqual(self.listed(self.one_company, "deliver"), [mine])
			# A storekeeper reads no store orders: the Sales Order's company decides.
			pack = self.home(self.one_keeper)["pack"]
			self.assertEqual([row["name"] for row in pack["rows"]], [self.kept(9822).sales_order])

	def test_accounts_of_one_company_find_their_own_behind_another_s(self):
		self.payments_on()
		drafts = []
		for number, day in ((9831, "2026-11-01T08:00:00"), (9832, "2026-11-02T08:00:00")):
			extra = {"payment_method": "paystack", "date_created_gmt": day}
			submit(SALES_ORDER, self.kept_order(number, shipping_lines=FLAT_RATE, **extra).name)
			drafts.append(self.kept(number).payment_entry)
		self.theirs(PAYMENT, drafts[0])
		with patch.object(guided, "MOST_LOOKED_AT", 1):
			book = self.home(self.one_accounts)["book"]
		self.assertEqual([row["name"] for row in book["rows"]], [drafts[1]])

	def test_the_invoices_of_one_company_are_found_behind_another_s_too(self):
		sent, own = self.sent(9833), self.sent(9834)
		self.theirs(NOTE, sent.name)
		with patch.object(invoices, "MOST_LOOKED_AT", 1):
			found = as_user(self.one_accounts, invoices._sent)
			self.assertEqual([row.name for row in found], [own.name])
			frappe.db.set_value(NOTE, sent.name, "company", erp.COMPANY, update_modified=False)
			theirs, bill = self.written(sent.name), self.written(own.name)
			self.theirs(INVOICE, theirs.name)
			found = as_user(self.one_accounts, invoices._unpaid)
			self.assertEqual([row.name for row in found], [bill.name])

	def test_every_list_that_asks_the_database_answers_a_login_with_a_limit(self):
		# The words of a limit stand in the SQL of each: every one of them has to be read by the database.
		everything = self.kept_to(
			"limits.all@example.test",
			*("Accounts User", "Accounts Manager", "Stock User", "Stock Manager"),
			*("Purchase User", "Purchase Manager", "Sales User"),
		)
		for work in (
			invoices.rows,
			withdrawn.parcels,
			withdrawn.refunds,
			late.standing,
			prices.standing,
			prices.loose_answers,
			guided._courier_group,
		):
			with self.subTest(work.__name__):
				as_user(everything, work)


class TestTheCompanyOfAWebOrder(LimitedCase):
	def company(self, number):
		return self.kept(number).order_company

	def test_a_login_kept_to_another_company_sees_no_order_of_this_shop(self):
		self.read(order(9841))
		self.assertEqual(self.company(9841), erp.COMPANY)
		self.assertIn(self.name(9841), self.listed(self.one_company, "paid"))
		elsewhere = make_user("limits.elsewhere@example.test", "Sales User")
		limit = {"user": elsewhere.name, "allow": "Company", "for_value": SECOND, "apply_to_all_doctypes": 1}
		frappe.get_doc({"doctype": "User Permission", **limit}).insert(ignore_permissions=True)
		self.addCleanup(frappe.cache.hdel, "user_permissions", elsewhere.name)
		self.assertNotIn(self.name(9841), self.listed(elsewhere, None))
		# The page says so, and not that it is for whoever sells orders: they do.
		found = as_user(elsewhere, simple.opened, "order", {"name": self.name(9841)})
		self.assertEqual(found, {"refused": True, "instead": None, "another_company": True})

	def test_orders_from_before_get_it_and_keep_the_time_of_their_last_change(self):
		draft = self.kept_order(9842, shipping_lines=FLAT_RATE)
		self.read(order(9843))
		orders = [self.name(9842), self.name(9843)]
		for name in orders:
			frappe.db.set_value(ORDER, name, "order_company", None, update_modified=False)
		# The Sales Order says more than the shop's connection does today.
		self.theirs(SALES_ORDER, draft.name)
		before = [frappe.db.get_value(ORDER, name, "modified") for name in orders]
		web_orders_name_their_company.execute()
		self.assertEqual([self.company(9842), self.company(9843)], [SECOND, erp.COMPANY])
		self.assertEqual([frappe.db.get_value(ORDER, name, "modified") for name in orders], before)
		self.read(order(9843))
		self.assertEqual(frappe.db.get_value(ORDER, orders[1], "modified"), before[1])


class TestTheLimitItself(LimitedCase):
	def test_it_is_empty_for_whoever_has_none_and_closed_for_whoever_may_not_read(self):
		self.assertEqual(as_user(self.lead, own_limits.only, ORDER, "bo"), "")
		self.assertEqual(as_user(self.one_keeper, own_limits.only, ORDER, "bo"), " and 1 = 0")
		words = as_user(self.one_company, own_limits.only, ORDER, "bo")
		self.assertIn("`bo`.`order_company`", words)
		self.assertNotIn(f"`tab{ORDER}`", words)
