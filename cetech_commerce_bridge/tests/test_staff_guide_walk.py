# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Fixes from the staff guide's walk of every screen in each role, 30 November 2026.

A helper wrote `docs/STAFF_GUIDE.md` and walked each screen as a Sales Manager, a Sales User, a
PIM Manager and a System Manager (`Claude outputs/cb_lanes_2026-11-28/evidence_guide/`). What it
found is fixed here, each with the test that failed before the fix. No store is reached.
"""

import json
from pathlib import Path

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_user
from frappe.desk.desk_views import DeskViews
from frappe.desk.desktop import Workspace
from frappe.desk.utils import is_item_allowed

from cetech_commerce_bridge import permissions
from cetech_commerce_bridge.permissions import has_app_permission

MODULE = Path(__file__).resolve().parents[1] / "commerce_bridge"
OVERVIEW = "Store App Overview"


def load(relative):
	return json.loads((MODULE / relative).read_text(encoding="utf-8"))


def person(email, *roles):
	"""A desk login with these roles, and none of the store app's views remembered for it."""
	user = make_user(email, roles[0])
	for role in roles[1:]:
		user.append("roles", {"role": role})
	user.save(ignore_permissions=True)
	frappe.cache.delete_value("user_perm_can_read", user=user.name)
	return user.name


class AsPerson:
	def __init__(self, user):
		self.user = user

	def __enter__(self):
		frappe.set_user(self.user)

	def __exit__(self, *exc):
		frappe.set_user("Administrator")


# Item 3: Sales staff have a tile, the overview and a menu
# ---------------------------------------------------------


class TestSalesStaffHaveAWayIn(PIMTestCase):
	"""Walk, Sales Manager and Sales User: no tile and no overview; only the bell or the search bar."""

	def what_they_see(self, user):
		with AsPerson(user):
			overview = Workspace({"name": OVERVIEW, "title": OVERVIEW, "public": 1})
			cards = {
				card["label"]: [link["label"] for link in card["links"]] for card in overview.get_links()
			}
			context = DeskViews()
			menu = [
				row["label"]
				for row in load("sidebar/commerce_bridge/commerce_bridge.json")["items"]
				if row["type"] == "Link" and is_item_allowed(row["link_to"], row["link_type"], context)
			]
			return has_app_permission(), bool(overview.is_permitted()), cards, menu

	def test_a_sales_manager_has_the_tile_the_overview_and_a_menu_of_what_they_may_open(self):
		tile, overview, cards, menu = self.what_they_see(
			person("walk.sales.manager@example.com", "Sales Manager")
		)
		self.assertTrue(tile)
		self.assertTrue(overview)
		self.assertEqual(
			cards,
			{
				"Orders": ["Store Orders", "Store Customers"],
				"Stores and prices": ["Markets", "Store Price Lines"],
			},
		)
		self.assertEqual(
			menu, ["Overview", "Markets", "Store Orders", "Store Customers", "Store Price Lines"]
		)

	def test_a_sales_user_has_the_tile_the_overview_and_the_orders(self):
		tile, overview, cards, menu = self.what_they_see(person("walk.sales.user@example.com", "Sales User"))
		self.assertTrue(tile)
		self.assertTrue(overview)
		self.assertEqual(cards, {"Orders": ["Store Orders", "Store Customers"]})
		self.assertEqual(menu, ["Overview", "Store Orders", "Store Customers"])

	def test_someone_who_may_open_nothing_of_the_store_app_still_has_no_tile(self):
		with AsPerson(person("walk.stock.user@example.com", "Stock User")):
			self.assertFalse(has_app_permission())

	def test_a_pim_manager_keeps_every_card(self):
		tile, overview, cards, _menu = self.what_they_see(
			person("walk.pim.manager@example.com", "PIM Manager")
		)
		self.assertTrue(tile and overview)
		self.assertEqual(
			list(cards),
			["Sending", "Receiving", "Bringing in", "Watching", "Store plans", "Orders", "Stores and prices"],
		)

	def test_the_tile_asks_about_every_record_type_of_the_menu_and_no_other(self):
		sidebar = load("sidebar/commerce_bridge/commerce_bridge.json")
		in_menu = [
			row["link_to"]
			for row in sidebar["items"]
			if row.get("link_type") == "DocType" and row["type"] == "Link"
		]
		self.assertEqual(sorted(getattr(permissions, "MENU_RECORD_TYPES", ())), sorted(in_menu))
