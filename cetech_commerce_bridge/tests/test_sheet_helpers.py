# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The test sheets' `prepare` step (dev/test_sheets/sheets_base.py), laptop sites only.

Found by the upgrade rehearsal from 0.12.1 to 0.13.1 (4 Dec 2026): the time zone was set after the
stock and the Item Prices were dated, and the desk's home page was left at the setup wizard.
"""

import ast
import datetime
import importlib.util
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe
from cetech_pim.tests.base import PIMTestCase
from frappe.core.doctype.system_settings.system_settings import clear_system_settings_cache
from frappe.utils import get_system_timezone, nowdate

import cetech_commerce_bridge

SHEETS_BASE = (
	Path(cetech_commerce_bridge.__file__).resolve().parent.parent / "dev" / "test_sheets" / "sheets_base.py"
)


def _function(tree, name):
	return next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)


def _calls(function):
	"""Each call in the function, by its name (`receive_stock`, `frappe.db.set_default`), with its line."""
	found = []
	for node in ast.walk(function):
		if isinstance(node, ast.Call):
			found.append((ast.unparse(node.func), node.lineno, node))
	return found


class TestSheetsPrepare(PIMTestCase):
	def setUp(self):
		super().setUp()
		if not SHEETS_BASE.exists():
			self.skipTest("the dev folder is not beside the app here")
		self.tree = ast.parse(SHEETS_BASE.read_text(encoding="utf-8"))

	def sheets_base(self):
		spec = importlib.util.spec_from_file_location("sheets_base_under_test", SHEETS_BASE)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
		return module

	def test_the_time_zone_is_set_before_anything_is_dated(self):
		calls = _calls(_function(self.tree, "prepare"))
		first = min(line for name, line, _node in calls if name == "ghana_time")
		dated = [
			(name, line)
			for name, line, _node in calls
			if name
			in ("erpnext_setup", "fiscal_year", "make_item", "set_price", "receive_stock", "pricing_rule")
		]
		self.assertTrue(dated)
		self.assertEqual([(name, line) for name, line in dated if line < first], [])
		# And nowhere later is it set again to something else.
		self.assertFalse(
			[
				line
				for name, line, node in calls
				if name == "frappe.db.set_single_value" and "time_zone" in ast.unparse(node)
			]
		)

	def test_ghana_time_makes_this_steps_own_dates_accras(self):
		# The dates prepare writes are taken in its own process, after Frappe has read and kept
		# the time zone: setting it without clearing what Frappe kept would date them in Kolkata.
		module = self.sheets_base()
		self.assertEqual(module.TIME_ZONE, "Africa/Accra")
		self.addCleanup(self.forget_system_settings)
		frappe.db.set_single_value("System Settings", "time_zone", "Asia/Kolkata")
		self.forget_system_settings()
		self.assertEqual(get_system_timezone(), "Asia/Kolkata")
		with patch.object(frappe.db, "commit"):  # the test's own transaction is rolled back after it
			module.ghana_time()
		self.assertEqual(frappe.db.get_single_value("System Settings", "time_zone"), "Africa/Accra")
		self.assertEqual(get_system_timezone(), "Africa/Accra")
		self.assertEqual(nowdate(), datetime.datetime.now(ZoneInfo("Africa/Accra")).strftime("%Y-%m-%d"))

	def forget_system_settings(self):
		clear_system_settings_cache()
		frappe.local.system_settings = None

	def test_the_desk_opens_on_the_workspace_as_after_the_setup_wizard(self):
		# As Frappe's setup wizard leaves it (`disable_future_access`); left at the setup wizard, the
		# desk and the wizard sent each other back after a migrate.
		set_defaults = [
			ast.unparse(node)
			for name, _line, node in _calls(_function(self.tree, "erpnext_setup"))
			if name == "frappe.db.set_default"
		]
		self.assertIn("frappe.db.set_default('desktop:home_page', 'workspace')", set_defaults)
