# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Older wording, said the way cetech_pim 0.20.4 says it on its own screens (6 Dec 2026).

- The PIM's product text box Slug is called Web Path. The store app called the same thing Slug,
  "web address" and "Address Name"; it says web path everywhere now (one word for one thing). The
  messages that say it are tested where they are made: `test_google_feed`, `test_google_feed_rules`,
  `test_take_in_imported`, `test_sender`.
- Take-In Runs and Import Runs showed the login of the person who started them, where staff read
  names, as the PIM's write-up runs did. A read-only name field, Started By, now holds the name,
  kept when a run is made; the login stays behind it, hidden; a patch gives the runs made before
  the name.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_instance, make_system, make_user

from cetech_commerce_bridge.patches.v0_14 import run_started_by_name
from cetech_commerce_bridge.tests.test_catalogue_import import STORE, ImportCase, StandInStore
from cetech_commerce_bridge.tests.test_take_in_imported import ImportedCase
from cetech_commerce_bridge.woocommerce import catalogue_import, take_in_imported
from cetech_commerce_bridge.woocommerce.catalogue_import import start_import
from cetech_commerce_bridge.woocommerce.take_in_imported import start_take_in

TAKE_IN_RUN = "Bridge Take-In Run"
IMPORT_RUN = "Bridge Import Run"
RUNS = (TAKE_IN_RUN, IMPORT_RUN)


def named_user(email, first, last, role="PIM Manager"):
	user = make_user(email, role)
	user.first_name = first
	user.last_name = last
	user.save(ignore_permissions=True)
	# Frappe keeps each full name it has read for the rest of the request (frappe.utils.get_fullname);
	# in a test run that is the whole run, so the name it read before the rename is dropped.
	getattr(frappe.local, "fullnames", {}).pop(user.name, None)
	return user


class TestTheStoreProductSaysWebPath(PIMTestCase):
	def test_the_stores_web_path_is_called_web_path_with_a_line_under_it(self):
		field = frappe.get_meta("Bridge Store Product").get_field("slug")
		self.assertEqual(field.label, "Web Path")
		self.assertEqual(
			field.description,
			"The end of the product's page address at the store, such as silverine-surface-pump.",
		)
		self.assertTrue(field.read_only)


class TestTheRunsShowTheName(PIMTestCase):
	def test_the_list_its_filter_and_the_page_show_the_name_not_the_login(self):
		for doctype in RUNS:
			meta = frappe.get_meta(doctype)
			name = meta.get_field("started_by_name")
			self.assertEqual((name.label, name.fieldtype), ("Started By", "Data"), doctype)
			self.assertTrue(name.in_list_view and name.in_standard_filter and name.read_only, doctype)
			login = meta.get_field("started_by")
			self.assertEqual(
				(login.label, login.fieldtype, login.options), ("Started By (Login)", "Link", "User")
			)
			self.assertTrue(login.hidden and login.read_only, doctype)
			self.assertFalse(login.in_list_view or login.in_standard_filter, doctype)
			order = [field.fieldname for field in meta.fields]
			self.assertEqual(order.index("started_by_name"), order.index("started_by") + 1, doctype)


class TestANewImportRunNamesWhoStartedIt(ImportCase):
	def test_the_run_keeps_the_name_of_the_manager_who_started_it(self):
		connection = frappe.get_doc({"doctype": "Bridge Store Connection", "external_instance": self.store})
		connection.insert(ignore_permissions=True)
		manager = named_user("words.import@example.com", "Ama", "Mensah")
		frappe.set_user(manager.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(catalogue_import.frappe, "enqueue"):
			run = start_import(self.store)
		self.assertEqual(
			frappe.db.get_value(IMPORT_RUN, run, ["started_by", "started_by_name"]),
			(manager.name, "Ama Mensah"),
		)


class TestANewTakeInRunNamesWhoStartedIt(ImportedCase):
	def test_the_run_keeps_the_name_of_the_manager_who_started_it(self):
		self.run_with(StandInStore([self.rake(1)]))
		manager = named_user("words.takein@example.com", "Kofi", "Boateng")
		frappe.set_user(manager.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(take_in_imported.frappe, "enqueue"):
			run = start_take_in(self.store, with_pictures=0)
		self.assertEqual(
			frappe.db.get_value(TAKE_IN_RUN, run, ["started_by", "started_by_name"]),
			(manager.name, "Kofi Boateng"),
		)


class TestThePatchForTheRunsMadeBefore(PIMTestCase):
	def setUp(self):
		super().setUp()
		self.store = make_instance(
			f"{STORE}_words", "Words Store", make_system("words_shop", "Words Shop").name
		).name
		self.ama = named_user("words.ama@example.com", "Ama", "Mensah")
		self.kofi = named_user("words.kofi@example.com", "Kofi", "Boateng")

	def made_before(self, doctype, login):
		"""A run as 0.14.0 made it: the login, and no name."""
		run = frappe.get_doc(
			{"doctype": doctype, "external_instance": self.store, "status": "Finished", "started_by": login}
		)
		run.flags.from_take_in = run.flags.from_import = True
		run.insert(ignore_permissions=True)
		frappe.db.set_value(doctype, run.name, "started_by_name", None, update_modified=False)
		return doctype, run.name

	def name_and_date(self, runs):
		return {run: frappe.db.get_value(*run, ["started_by_name", "modified"]) for run in runs}

	def test_the_runs_made_before_get_the_name_and_keep_their_date(self):
		runs = {
			self.made_before(TAKE_IN_RUN, self.ama.name): "Ama Mensah",
			self.made_before(IMPORT_RUN, self.kofi.name): "Kofi Boateng",
			self.made_before(IMPORT_RUN, "Administrator"): "Administrator",
		}
		before = self.name_and_date(runs)
		run_started_by_name.execute()
		after = self.name_and_date(runs)
		for run, name in runs.items():
			self.assertEqual(after[run], (name, before[run][1]), run)
		# Again: nothing changes.
		run_started_by_name.execute()
		self.assertEqual(self.name_and_date(runs), after)

	def test_a_name_already_there_is_left(self):
		run = self.made_before(IMPORT_RUN, self.ama.name)
		frappe.db.set_value(*run, "started_by_name", "Ama M.", update_modified=False)
		run_started_by_name.execute()
		self.assertEqual(frappe.db.get_value(*run, "started_by_name"), "Ama M.")

	def test_many_runs_take_one_update_for_each_person(self):
		for doctype in RUNS:
			frappe.db.delete(doctype)
		runs = [
			self.made_before(RUNS[number % 2], (self.ama, self.kofi)[number % 3 == 0].name)
			for number in range(60)
		]
		updates = []
		sql = frappe.db.sql

		def counted(query, *args, **kwargs):
			if str(query).lstrip().lower().startswith("update"):
				updates.append(query)
			return sql(query, *args, **kwargs)

		with patch.object(frappe.db, "sql", side_effect=counted):
			run_started_by_name.execute()
		# Two people, two kinds of run.
		self.assertEqual(len(updates), 4)
		names = {frappe.db.get_value(*run, "started_by_name") for run in runs}
		self.assertEqual(names, {"Ama Mensah", "Kofi Boateng"})

	def test_on_a_site_with_no_runs_it_changes_nothing(self):
		for doctype in RUNS:
			frappe.db.delete(doctype)
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
			run_started_by_name.execute()
		self.assertFalse([call for call in sql.call_args_list if "update" in str(call.args[0]).lower()])
		self.assertEqual([frappe.db.count(doctype) for doctype in RUNS], [0, 0])

	def test_on_a_site_without_the_store_apps_tables_it_reads_nothing(self):
		with (
			patch.object(frappe.db, "table_exists", return_value=False),
			patch.object(frappe.db, "sql", side_effect=AssertionError("the patch read a table")) as sql,
		):
			run_started_by_name.execute()
		self.assertFalse(sql.called)
