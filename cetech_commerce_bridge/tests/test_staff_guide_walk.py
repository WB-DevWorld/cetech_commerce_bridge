# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Fixes from the staff guide's walk of every screen in each role, 30 November 2026.

A helper wrote `docs/STAFF_GUIDE.md` and walked each screen as a Sales Manager, a Sales User, a
PIM Manager and a System Manager (`Claude outputs/cb_lanes_2026-11-28/evidence_guide/`). What it
found is fixed here, each with the test that failed before the fix. No store is reached.
"""

import json
from pathlib import Path
from unittest.mock import patch

import frappe
import requests
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_user
from frappe.desk.desk_views import DeskViews
from frappe.desk.desktop import Workspace
from frappe.desk.utils import is_item_allowed

from cetech_commerce_bridge import permissions
from cetech_commerce_bridge.permissions import has_app_permission
from cetech_commerce_bridge.tests.test_orders import CONNECTION, OrdersCase, order
from cetech_commerce_bridge.tests.test_store_connection import GET, GOOD, ConnectionCase, shop
from cetech_commerce_bridge.woocommerce.connection import test_connection as try_connection
from cetech_commerce_bridge.woocommerce.orders import make_sales_order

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


# Items 4 and 5: the store by its name, and a Store filter that works for Sales staff
# ----------------------------------------------------------------------------------

SALES_READABLE = ("Bridge Store Order", "Bridge Store Customer", "Bridge Store Price Line", "Bridge Market")


class TestSalesStaffSeeAndFilterTheStoreByName(OrdersCase):
	"""Walk: filtering Store Orders by Store answered "Insufficient Permission for PIM External
	Instance" and showed nothing; Store Price Lines showed the store's code, not its name."""

	def test_no_list_column_or_filter_box_leads_where_sales_staff_may_not_read(self):
		sales = person("walk.columns@example.com", "Sales Manager")
		unreadable = []
		for doctype in SALES_READABLE:
			for field in frappe.get_meta(doctype).fields:
				if field.fieldtype != "Link" or not (field.in_list_view or field.in_standard_filter):
					continue
				if not frappe.has_permission(field.options, "select", user=sales):
					unreadable.append(f"{doctype}.{field.fieldname} ({field.options})")
		self.assertEqual(unreadable, [])

	def test_orders_customers_and_price_lines_keep_the_store_name(self):
		from cetech_commerce_bridge.woocommerce.price_lines import replace_lines

		self.read(order(4101, customer_id=77))
		name = f"{self.store}-o-4101"
		self.assertEqual(frappe.db.get_value("Bridge Store Order", name, "store_name"), "Orders Store")
		make_sales_order(name)
		self.assertEqual(
			frappe.get_all(
				"Bridge Store Customer", filters={"external_instance": self.store}, pluck="store_name"
			),
			["Orders Store"],
		)
		replace_lines(
			self.store,
			[
				{
					"title": "Quantity prices: ORD-DRILL",
					"source": "WoodMart Quantity Discount",
					"agreement": "Agrees",
				}
			],
		)
		self.assertEqual(
			frappe.get_all(
				"Bridge Store Price Line", filters={"external_instance": self.store}, pluck="store_name"
			),
			["Orders Store"],
		)
		for doctype in ("Bridge Store Order", "Bridge Store Customer", "Bridge Store Price Line"):
			field = frappe.get_meta(doctype).get_field("store_name")
			self.assertTrue(field and field.in_standard_filter, doctype)
			self.assertEqual(field.fetch_from, "external_instance.instance_name", doctype)

	def test_a_sales_user_filters_store_orders_by_the_store_name(self):
		self.read(order(4102), order(4103))
		with AsPerson(person("walk.filter@example.com", "Sales User")):
			found = frappe.get_list(
				"Bridge Store Order", filters={"store_name": ["like", "%Orders Store%"]}, pluck="name"
			)
		self.assertEqual(sorted(found), [f"{self.store}-o-4102", f"{self.store}-o-4103"])

	def test_records_made_before_get_their_store_name(self):
		self.read(order(4104))
		name = f"{self.store}-o-4104"
		frappe.db.set_value("Bridge Store Order", name, "store_name", None, update_modified=False)
		from cetech_commerce_bridge.patches.v0_12 import fill_store_names

		fill_store_names.execute()
		self.assertEqual(frappe.db.get_value("Bridge Store Order", name, "store_name"), "Orders Store")


# Item 9: Test the connection with no key
# ---------------------------------------


class TestTheConnectionTestWithNoKey(ConnectionCase):
	def test_no_key_is_its_own_result_and_keeps_what_was_known(self):
		name = self.connect(key=None, secret=None)
		frappe.db.set_value(
			CONNECTION,
			name,
			{"store_currency": "GHS", "store_main_currency": "GHS", "store_version": "11.2.1"},
			update_modified=False,
		)
		get = shop(GOOD)
		with patch(GET, get):
			self.assertEqual(try_connection(name), "No Key")
		self.assertEqual(get.calls, [])
		self.assertEqual(self.row(name, "last_test_result"), "No Key")
		for field, known in (
			("store_currency", "GHS"),
			("store_main_currency", "GHS"),
			("store_version", "11.2.1"),
		):
			self.assertEqual(self.row(name, field), known, field)
		self.assertIn("A System Manager", self.row(name, "last_test_note"))
		options = frappe.get_meta(CONNECTION).get_field("last_test_result").options.split("\n")
		self.assertIn("No Key", options)

	def test_a_store_that_cannot_be_reached_empties_nothing_it_did_not_read(self):
		name = self.connect()
		frappe.db.set_value(
			CONNECTION, name, {"store_currency": "GHS", "store_main_currency": "GHS"}, update_modified=False
		)
		with patch(GET, shop({"system_status": requests.ConnectTimeout("timed out")})):
			self.assertEqual(try_connection(name), "Could Not Reach")
		self.assertEqual(
			(self.row(name, "store_currency"), self.row(name, "store_main_currency")), ("GHS", "GHS")
		)
