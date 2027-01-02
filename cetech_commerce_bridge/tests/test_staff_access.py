# Copyright (c) 2027, CETECH Ghana
# License: MIT. See license.txt

"""The page Staff Access (staff_access/, the owner, 2 Jan 2027: who gets which access "should be
configurable"): shown before it is saved, never without an administrator, and only for administrators."""

import json
from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge.staff_access import page, rules
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_markets import second_company

SELLS, BUYS, RUNS = "Access Test Sells", "Access Test Buys", "Access Test Runs"


def profile(name, *roles):
	if not frappe.db.exists("Role Profile", name):
		frappe.get_doc(
			{"doctype": "Role Profile", "role_profile": name, "roles": [{"role": role} for role in roles]}
		).insert(ignore_permissions=True)
	return name


class TestStaffAccess(PIMTestCase):
	def setUp(self):
		super().setUp()
		profile(SELLS, "Sales User")
		profile(BUYS, "Purchase Manager", "Accounts Manager")
		profile(RUNS, "System Manager")
		self.company, self.other = erp.test_company(), second_company()
		self.boss = make_user("access.boss@example.com", "System Manager").name
		staff = make_user("access.staff@example.com", "Sales User")
		staff.add_roles("Stock User")
		self.staff = staff.name
		frappe.set_user(self.boss)
		# A test site may or may not have the box Owning business; its own two tests are about it.
		box = patch.object(page, "_hides_goods", return_value=False)
		box.start()
		self.addCleanup(box.stop)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def give(self, login, profiles, companies, seen=None):
		return page.save(
			login, json.dumps(profiles), json.dumps(companies), seen or page.person(login)["seen"]
		)

	def limits(self, login):
		return frappe.get_all(
			"User Permission",
			filters={"user": login},
			fields=["allow", "for_value", "is_default", "apply_to_all_doctypes"],
			order_by="is_default desc, for_value asc",
			as_list=True,
		)

	def only_these_administrators(self, *logins):
		"""Other logins of the test site lose the role for this test (it is rolled back)."""
		frappe.db.delete(
			"Has Role",
			{
				"parenttype": "User",
				"role": "System Manager",
				"parent": ("not in", [*logins, "Administrator"]),
			},
		)

	def test_a_person_gets_profiles_and_companies_and_the_page_said_so_before(self):
		change = page.preview(self.staff, json.dumps([BUYS]), json.dumps([self.other, self.company]))
		self.assertIsNone(change["refused"])
		self.assertTrue(change["by_hand"])
		self.assertIn("Book payments", change["gains"])
		self.assertIn("Sales User", change["roles_lost"])
		self.assertIn(
			("Order goods", "Book payments"), [(one["one"], one["other"]) for one in change["risky"]]
		)
		self.assertEqual(self.limits(self.staff), ())

		self.give(self.staff, [BUYS], [self.other, self.company])
		self.assertEqual(
			set(frappe.get_all("Has Role", {"parent": self.staff, "parenttype": "User"}, pluck="role")),
			{"Purchase Manager", "Accounts Manager"},
		)
		self.assertEqual(
			sorted(self.limits(self.staff)),
			sorted([("Company", self.other, 1, 1), ("Company", self.company, 0, 1)]),
		)
		shown = page.person(self.staff)["person"]
		self.assertEqual((shown["profiles"], shown["companies"]), ([BUYS], [self.other, self.company]))
		self.assertTrue(
			page.preview(self.staff, json.dumps([BUYS]), json.dumps([self.other, self.company]))["same"]
		)

		# One company and another profile: what is not ticked any more goes.
		self.give(self.staff, [SELLS], [self.company])
		self.assertEqual(self.limits(self.staff), (("Company", self.company, 1, 1),))
		self.assertEqual(
			frappe.get_all("Has Role", {"parent": self.staff, "parenttype": "User"}, pluck="role"),
			["Sales User"],
		)

	def test_the_last_administrator_stays(self):
		self.only_these_administrators(self.boss)
		self.assertIn("last administrator", page.preview(self.boss, json.dumps([SELLS]), "[]")["refused"])
		with self.assertRaises(frappe.ValidationError):
			self.give(self.boss, [SELLS], [])
		self.assertIn("System Manager", frappe.get_roles(self.boss))

	def test_an_administrator_beside_another_one_can_step_down(self):
		self.give(self.staff, [RUNS], [])
		self.only_these_administrators(self.boss, self.staff)
		change = page.preview(self.boss, json.dumps([SELLS]), json.dumps([self.company]))
		self.assertTrue(change["stops_administrator"] and change["self"])
		self.give(self.boss, [SELLS], [self.company])
		self.assertNotIn("System Manager", frappe.get_roles(self.boss))
		self.assertEqual(self.limits(self.boss), (("Company", self.company, 1, 1),))
		with self.assertRaises(frappe.PermissionError):
			page.overview()

	def test_only_an_administrator_reads_or_writes(self):
		frappe.set_user(self.staff)
		for ask in (
			page.overview,
			lambda: page.person(self.staff),
			lambda: page.preview(self.staff, "[]", "[]"),
			lambda: page.save(self.staff, json.dumps([RUNS]), "[]", ""),
		):
			with self.assertRaises(frappe.PermissionError):
				ask()

	def test_what_it_refuses(self):
		self.assertTrue(page.preview(self.staff, "[]", "[]")["refused"])
		self.assertTrue(page.preview(self.staff, json.dumps(["Nobody made this"]), "[]")["refused"])
		for login in ("Administrator", "Guest", "nobody@example.com", ""):
			with self.assertRaises(frappe.DoesNotExistError):
				page.preview(login, json.dumps([SELLS]), "[]")
		seen = page.person(self.staff)["seen"]
		self.give(self.staff, [SELLS], [])
		with self.assertRaises(frappe.ValidationError):
			self.give(self.staff, [BUYS], [], seen)
		frappe.db.set_value("User", self.staff, "api_key", "access-test-key")
		with self.assertRaises(frappe.ValidationError):
			page.person(self.staff)

	def test_nobody_is_newly_kept_to_a_company_while_that_hides_goods(self):
		ask = (self.staff, json.dumps([SELLS]))
		with patch.object(page, "_hides_goods", return_value=True):
			self.assertIn("Owning business", page.preview(*ask, json.dumps([self.company]))["refused"])
			with self.assertRaises(frappe.ValidationError):
				self.give(self.staff, [SELLS], [self.company])
			self.assertIsNone(page.preview(*ask, "[]")["refused"])
		self.give(self.staff, [SELLS], [self.company])
		# Whoever is kept to one already can still be changed.
		with patch.object(page, "_hides_goods", return_value=True):
			self.assertIsNone(
				page.preview(self.staff, json.dumps([BUYS]), json.dumps([self.company]))["refused"]
			)

	def test_the_owner_named_on_an_item_is_looked_at(self):
		patch.stopall()
		owner = frappe._dict(fieldtype="Link", ignore_user_permissions=0)
		with patch.object(page.frappe, "get_meta") as meta:
			meta.return_value.get_field.return_value = owner
			self.assertTrue(page._hides_goods())
			owner.ignore_user_permissions = 1
			self.assertFalse(page._hides_goods())
			meta.return_value.get_field.return_value = None
			self.assertFalse(page._hides_goods())

	def test_an_employee_keeps_their_own_record_and_nobody_elses(self):
		profile(page.EVERYBODY, "Employee")
		frappe.set_user("Administrator")
		employee = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "Access",
				"company": self.company,
				"user_id": self.staff,
				"gender": frappe.db.get_value("Gender", {}, "name"),
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2026-01-01",
				"status": "Active",
			}
		).insert(ignore_permissions=True, ignore_mandatory=True)
		frappe.set_user(self.boss)
		self.give(self.staff, [SELLS], [self.company])
		self.assertIn(
			"Employee", frappe.get_all("Has Role", {"parent": self.staff, "parenttype": "User"}, pluck="role")
		)
		self.assertIn(("Employee", employee.name, 0, 1), self.limits(self.staff))
		# Whoever keeps everybody's record is not kept to their own.
		self.give(self.staff, [profile("Access Test HR", "HR User", "Employee")], [self.company])
		self.assertEqual([row[0] for row in self.limits(self.staff)], ["Company"])

	def test_where_the_sites_own_rules_leave_a_profile_empty(self):
		mine = [{"role": "Accounts User", "read": 1}, {"role": "All", "read": 1, "if_owner": 1}]
		self.assertEqual(
			rules.empty_kinds({"Sales User"}, {"Item": [{"role": "Sales User", "read": 1}]}, {"Item": mine}),
			["Item"],
		)
		self.assertEqual(rules.empty_kinds({"Accounts User"}, {"Item": mine}, {"Item": mine}), [])
		self.assertEqual(
			rules.empty_kinds({"Sales User"}, {"Item": [{"role": "All", "read": 1}]}, {"Item": mine}), []
		)
