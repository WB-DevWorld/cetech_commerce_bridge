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
from cetech_commerce_bridge.tests.test_catalogue_import import product
from cetech_commerce_bridge.tests.test_orders import CONNECTION, OrdersCase, Shop, order
from cetech_commerce_bridge.tests.test_store_connection import GET, GOOD, ConnectionCase, shop
from cetech_commerce_bridge.tests.test_watching import ComparisonCase, RecordingStore
from cetech_commerce_bridge.woocommerce.connection import test_connection as try_connection
from cetech_commerce_bridge.woocommerce.orders import make_sales_order, read_and_make, read_orders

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
			menu,
			[
				"Orders and Shops",
				"Customer Requests",
				"What Customers Asked For",
				"Markets",
				"Sales Regions",
				"Company Settings",
				"Store Orders",
				"Store Customers",
				"All Counts",
				"Store Price Lines",
			],
		)

	def test_a_sales_user_has_the_tile_the_overview_and_the_orders(self):
		tile, overview, cards, menu = self.what_they_see(person("walk.sales.user@example.com", "Sales User"))
		self.assertTrue(tile)
		self.assertTrue(overview)
		self.assertEqual(cards, {"Orders": ["Store Orders", "Store Customers"]})
		self.assertEqual(
			menu,
			[
				"Orders and Shops",
				"Customer Requests",
				"What Customers Asked For",
				"Store Orders",
				"Store Customers",
				"All Counts",
			],
		)

	def test_stock_and_buying_staff_have_the_tile_and_a_menu_of_customer_requests_only(self):
		# 26 Dec 2026: they write requests down and buy for them, and had no way in but the search bar.
		for role in ("Stock User", "Stock Manager", "Purchase User", "Purchase Manager"):
			email = f"walk.{role.lower().replace(' ', '.')}@example.com"
			tile, overview, _cards, menu = self.what_they_see(person(email, role))
			self.assertTrue(tile, role)
			self.assertFalse(overview, role)
			self.assertEqual(
				menu, ["Orders and Shops", "Customer Requests", "What Customers Asked For"], role
			)

	def test_accounts_have_the_tile_and_a_menu_of_their_first_page_only(self):
		# 27 Dec 2026: suppliers' bills to write down and to pay are on it (guided/bills.py).
		for role in ("Accounts User", "Accounts Manager"):
			email = f"walk.{role.lower().replace(' ', '.')}@example.com"
			tile, overview, _cards, menu = self.what_they_see(person(email, role))
			self.assertTrue(tile, role)
			self.assertFalse(overview, role)
			self.assertEqual(menu, ["Orders and Shops"], role)

	def test_someone_who_may_open_nothing_of_the_store_app_still_has_no_tile(self):
		with AsPerson(person("walk.projects.user@example.com", "Projects User")):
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


# Items 7 and 10: the notes of a reading of orders
# ------------------------------------------------


class NoKeyStore:
	def get(self, path, params=None):
		from cetech_commerce_bridge.woocommerce.client import NoKey

		raise NoKey()


class UnreachableStore:
	def get(self, path, params=None):
		from cetech_commerce_bridge.woocommerce.client import StoreUnreachable

		raise StoreUnreachable("ConnectTimeout")


class TestTheNotesOfAReadingOfOrders(OrdersCase):
	def note(self):
		return frappe.db.get_value(CONNECTION, self.connection, "last_orders_note")

	def test_one_order_read_is_one_order(self):
		self.read(order(4201))
		self.assertEqual(self.note(), "1 order read: 1 new, 0 changed.")

	def test_no_key_says_who_enters_it_in_one_sentence_each(self):
		read_orders(self.store, client=NoKeyStore(), commit=False)
		note = self.note()
		self.assertNotIn("..", note)
		self.assertIn("No key has been entered", note)
		self.assertIn("A System Manager", note)
		self.assertTrue(note.endswith("What was read is kept."), note)

	def test_a_store_that_cannot_be_reached_is_said_in_words(self):
		read_orders(self.store, client=UnreachableStore(), commit=False)
		note = self.note()
		self.assertNotIn("ConnectTimeout", note)
		self.assertNotIn("..", note)
		self.assertIn("could not be reached", note)

	def test_one_draft_made_in_the_hourly_round_is_one_draft(self):
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"read_orders_hourly": 1, "hourly_orders_from": "2026-01-01 00:00:00"},
			update_modified=False,
		)
		read_and_make(self.store, client=Shop([order(4202)]), commit=False)
		self.assertIn("1 draft Sales Order made; 0 orders wait for a person", self.note())


# Item 7: other counts in words
# -----------------------------


class TestCountsAgreeWithTheirWords(OrdersCase):
	def test_one_product_at_the_store_for_stock(self):
		from cetech_commerce_bridge.woocommerce import stock

		said = []
		with (
			patch.object(stock, "store_values", return_value=["Stores - X"]),
			patch.object(stock, "market_problem", return_value=None),
			patch.object(
				stock, "store_records", return_value=[{"item": None, "key": "k", "path": "p", "pack": 1}]
			),
			patch.object(stock, "_note", side_effect=lambda store, text, commit: said.append(text)),
		):
			stock.queue_stock(self.store, commit=False)
		self.assertEqual(
			said,
			["1 product the store has; 0 figures put on the send list; 0 unchanged; 1 with no ERPNext Item."],
		)


class TestOneProductAtTheStoreIsOneProduct(ComparisonCase):
	def test_the_count_difference_says_1_product(self):
		from cetech_commerce_bridge.woocommerce.comparison import COUNT, run_comparison

		self.first_reading([product(1, "A-1"), product(2, "A-2")])
		run_comparison(self.changes_run(), client=RecordingStore([], total=1), commit=False)
		detail = self.differences(kind=COUNT)[0].detail
		self.assertTrue(detail.startswith("The store says it has 1 product; the holding list has 2."), detail)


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


# Item 11: the Alerts page in words
# ---------------------------------


class TestTheAlertsPageSaysItsCountsInWords(PIMTestCase):
	def test_the_last_counts_are_shown_in_words_and_the_raw_record_is_hidden(self):
		from cetech_commerce_bridge import monitoring

		with patch.object(monitoring, "tell"):
			monitoring.check()
		alerts = frappe.get_doc(monitoring.SETTINGS)
		alerts.run_method("onload")
		words = alerts.get("counts_in_words") or ""
		for label, *_rest in monitoring.WATCHES:
			self.assertIn(f"{label}: ", words)
		self.assertNotIn("{", words)
		meta = frappe.get_meta(monitoring.SETTINGS)
		self.assertTrue(meta.get_field("last_counts").hidden)
		self.assertEqual(meta.get_field("counts_in_words").label, "Counts Last Time")


# Item 12: why nothing could be read, where the person is
# --------------------------------------------------------


class TestReadingThePriceRulesSaysWhyNothingWasRead(OrdersCase):
	def test_the_answer_carries_the_reason(self):
		from cetech_commerce_bridge.woocommerce import b2bking, price_lines, woodmart

		reason = "B2BKing's rules were not read, because the store could not be reached."
		with (
			patch.object(b2bking, "rule_lines", return_value=([], reason)),
			patch.object(b2bking, "holding_list_lines", return_value=([], "")),
			patch.object(
				woodmart, "quantity_lines", return_value=([], "WoodMart's quantity discounts were not read.")
			),
			patch.object(frappe.db, "commit"),
		):
			answer = price_lines.read_price_rules(self.store)
		self.assertEqual(answer["lines"], 0)
		self.assertIn(reason, answer.get("note") or "")
		self.assertIn("WoodMart's quantity discounts were not read.", answer.get("note") or "")


# Item 2: who presses Bring in orders
# -----------------------------------


class TestWhoBringsInOrders(OrdersCase):
	def test_a_pim_manager_is_refused_and_the_docs_say_a_system_manager_presses_it(self):
		from cetech_commerce_bridge.woocommerce.orders import bring_in_orders

		with AsPerson(person("walk.orders.pim@example.com", "PIM Manager")):
			with self.assertRaises(frappe.PermissionError):
				bring_in_orders(self.store)
		docs = (Path(__file__).resolve().parents[2] / "docs" / "ORDERS.md").read_text(encoding="utf-8")
		part_one = docs.split("## 1. Bring in orders (read only)")[1].split("\n## ")[0]
		self.assertIn("a System Manager presses **Bring in orders (read only)**", part_one)
		self.assertNotIn("System Manager or PIM Manager presses", part_one)
