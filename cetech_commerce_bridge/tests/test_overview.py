# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The store app's overview: where its tile leads, what each count counts, who sees which."""

import json
from pathlib import Path

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_user
from frappe.desk.doctype.number_card.number_card import get_result
from frappe.utils import add_days, now_datetime

import cetech_commerce_bridge.hooks as hooks
from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.tests.test_send_list import SendListCase

WORKSPACE = "Store App Overview"
SIDEBAR = "Commerce Bridge"
MODULE = Path(__file__).resolve().parents[1] / "commerce_bridge"
SEND_LIST_CARDS = (
	"Changes Needing Attention",
	"Changes Not Confirmed",
	"Store Reference Problems",
	"Changes Waiting to Go",
	"Changes Sent Today",
)
INCOMING_CARDS = ("Messages Needing Attention", "Messages Waiting")
ORDER_CARDS = ("Store Orders Needing a Person", "Payments to Check")
IMPORT_CARDS = ("Store Products to Match", "Open Differences")
ALL_CARDS = (*SEND_LIST_CARDS, *INCOMING_CARDS, *ORDER_CARDS, *IMPORT_CARDS, "Store Profiles")


def load(relative):
	return json.loads((MODULE / relative).read_text(encoding="utf-8"))


def count(card):
	doc = frappe.get_doc("Number Card", card)
	return int(get_result(doc, doc.filters_json) or 0)


class TestTheOverviewAsShipped(SendListCase):
	def test_the_tile_leads_to_what_needs_the_person(self):
		self.assertEqual(hooks.app_home, "/desk/store-home")
		self.assertTrue(frappe.db.exists("Page", "store-home"))
		self.assertEqual(hooks.add_to_apps_screen[0]["route"], hooks.app_home)
		self.assertEqual(frappe.db.get_value("Workspace", WORKSPACE, "module"), "Commerce Bridge")

	def test_the_overview_shows_its_twelve_counts_in_order(self):
		workspace = load("workspace/store_app_overview/store_app_overview.json")
		cards = [row["number_card_name"] for row in workspace["number_cards"]]
		self.assertEqual(cards, list(ALL_CARDS))
		blocks = [
			block["data"]["number_card_name"]
			for block in json.loads(workspace["content"])
			if block["type"] == "number_card"
		]
		self.assertEqual(blocks, cards)
		for card in cards:
			self.assertEqual(frappe.db.get_value("Number Card", card, "module"), "Commerce Bridge", card)
		# Frappe reloads a page from its file only when the file's date is newer than the stored
		# one. A card added later without moving that date never reaches a site that has the page.
		newest = max(
			load(f"number_card/{card.lower().replace(' ', '_')}/{card.lower().replace(' ', '_')}.json")[
				"creation"
			]
			for card in cards
		)
		self.assertGreaterEqual(workspace["modified"], newest)

	def test_every_link_on_the_overview_and_in_the_menu_leads_somewhere(self):
		workspace = load("workspace/store_app_overview/store_app_overview.json")
		sidebar = load("sidebar/commerce_bridge/commerce_bridge.json")
		for row in [*workspace["links"], *sidebar["items"]]:
			if row["type"] != "Link":
				continue
			target = row["link_type"] if row["link_type"] in ("Workspace", "Report", "Page") else "DocType"
			self.assertTrue(frappe.db.exists(target, row["link_to"]), row["link_to"])
		labels = [row["label"] for row in sidebar["items"] if row["type"] == "Link"]
		self.assertEqual(
			labels,
			[
				"Orders and Shops",
				"Customer Requests",
				"What Customers Asked For",
				"Store Connections",
				"Markets",
				"Sales Regions",
				"Company Settings",
				"Staff Access",
				"Approved Products",
				"New Arrivals",
				"Outgoing Changes",
				"Send Attempts",
				"How Fast Changes Reach the Shops",
				"Incoming Messages",
				"Handling Attempts",
				"Store Orders",
				"Store Customers",
				"Store Products",
				"Import Runs",
				"The Map",
				"Intake Batches",
				"Take-In Runs",
				"Intake Exceptions",
				"Codes That Say Something",
				"All Counts",
				"Differences",
				"Alerts",
				"Shop Prices Beside ERPNext Prices",
				"Store Price Lines",
				"Store Profiles",
				"Captured Plans",
				"Product Feeds",
				"Picture Copies",
				"Picture Store",
			],
		)
		# Only what people use every day stands open; the rest is one press away.
		open_sections = [
			row["label"]
			for row in sidebar["items"]
			if row["type"] == "Section Break" and not row["keep_closed"]
		]
		self.assertEqual(open_sections, ["Daily"])
		# The menu says what a thing is in words, not by the long record type names.
		self.assertFalse([label for label in labels if label.startswith(("PIM ", "Bridge "))])
		self.assertEqual(frappe.db.get_value("Sidebar", SIDEBAR, "module"), "Commerce Bridge")

	def test_every_catalogue_role_and_sales_staff_may_open_the_overview(self):
		# Sales staff from the staff guide's walk of 30 Nov 2026: they had no way in but the bell and
		# the search bar. The overview shows each person only the counts and links they may open.
		roles = set(
			frappe.get_all("Has Role", filters={"parent": WORKSPACE, "parenttype": "Workspace"}, pluck="role")
		)
		self.assertEqual(
			roles,
			{
				"PIM Viewer",
				"PIM Editor",
				"PIM Reviewer",
				"PIM Manager",
				"System Manager",
				"Sales Manager",
				"Sales User",
			},
		)


class TestWhatEachCountCounts(SendListCase):
	def setUp(self):
		super().setUp()
		self.before = {card: count(card) for card in SEND_LIST_CARDS}

	def change_in(self, status, key, **values):
		name = self.list_change(key=key, replaces_older=False)
		frappe.db.set_value(CHANGE, name, {"status": status, **values})
		return name

	def grown(self):
		return {card: count(card) - self.before[card] for card in SEND_LIST_CARDS}

	def test_each_count_counts_its_own_changes_only(self):
		self.change_in("Needs Attention", "a")
		self.change_in("Not Confirmed", "b")
		self.change_in("Not Confirmed", "c")
		self.change_in("Waiting", "d")
		self.change_in("Will Retry", "e")
		self.change_in("Sent", "f", sent_on=now_datetime())
		self.change_in("Sent", "g", sent_on=now_datetime(), id_problem="The store answered with 9.")
		self.change_in("Replaced", "h")
		self.change_in("Cancelled", "i")
		self.assertEqual(
			self.grown(),
			{
				"Changes Needing Attention": 1,
				"Changes Not Confirmed": 2,
				"Store Reference Problems": 1,
				"Changes Waiting to Go": 2,
				"Changes Sent Today": 2,
			},
		)

	def test_a_change_sent_yesterday_is_not_sent_today(self):
		self.change_in("Sent", "old", sent_on=add_days(now_datetime(), -1))
		self.assertEqual(self.grown()["Changes Sent Today"], 0)

	def test_a_settled_reference_problem_is_no_longer_counted(self):
		name = self.change_in(
			"Sent", "settled", sent_on=now_datetime(), id_problem="The store answered with 9."
		)
		self.assertEqual(self.grown()["Store Reference Problems"], 1)
		frappe.db.set_value(CHANGE, name, "id_problem", None)
		self.assertEqual(self.grown()["Store Reference Problems"], 0)


class TestWhoSeesWhichCount(SendListCase):
	def setUp(self):
		super().setUp()
		self.manager = make_user("overview.manager@example.com", "PIM Manager")
		self.editor = make_user("overview.editor@example.com", "PIM Editor")

	def test_a_manager_sees_every_count(self):
		for card in ALL_CARDS:
			self.assertTrue(frappe.has_permission("Number Card", doc=card, user=self.manager.name), card)

	def test_an_editor_sees_the_store_profiles_and_neither_list(self):
		self.assertTrue(frappe.has_permission("Number Card", doc="Store Profiles", user=self.editor.name))
		for card in (*SEND_LIST_CARDS, *INCOMING_CARDS, *ORDER_CARDS, *IMPORT_CARDS):
			self.assertFalse(frappe.has_permission("Number Card", doc=card, user=self.editor.name), card)


class TestWhatTheIncomingCountsCount(PIMTestCase):
	def test_each_count_counts_its_own_messages_only(self):
		from cetech_pim.tests.factories import make_instance, make_system

		from cetech_commerce_bridge.receiving import MESSAGE
		from cetech_commerce_bridge.receiving.inbox import record_message

		system = make_system("overview_inbox_shop", "Overview Inbox Shop")
		store = make_instance("overview_inbox_store", "Overview Inbox Store", system.name)
		before = {card: count(card) for card in INCOMING_CARDS}
		for number, status in enumerate(
			("Received", "Will Retry", "Needs Attention", "Handled", "Set Aside", "Being Handled")
		):
			name = record_message(
				external_instance=store.name,
				topic="order.created",
				payload={"n": number},
				event_id=str(number),
			)["name"]
			frappe.db.set_value(MESSAGE, name, "status", status)
		grown = {card: count(card) - before[card] for card in INCOMING_CARDS}
		self.assertEqual(grown, {"Messages Needing Attention": 1, "Messages Waiting": 2})


class TestWhatTheOrderCountsCount(PIMTestCase):
	def test_orders_waiting_for_a_person_and_payments_to_check(self):
		from cetech_pim.tests.factories import make_instance, make_system

		system = make_system("overview_orders_shop", "Overview Orders Shop")
		store = make_instance("overview_orders_store", "Overview Orders Store", system.name)
		before = {card: count(card) for card in ORDER_CARDS}
		for number, (state, payment) in enumerate(
			(("Waiting", 0), ("Made", 0), ("Needs a Person", 0), ("Needs a Person", 1), ("Waiting", 1))
		):
			frappe.get_doc(
				{
					"doctype": "Bridge Store Order",
					"name": f"{store.name}-o-{900 + number}",
					"external_instance": store.name,
					"store_order_id": str(900 + number),
					"intake_state": state,
					"payment_problem": payment,
				}
			).db_insert()
		grown = {card: count(card) - before[card] for card in ORDER_CARDS}
		self.assertEqual(grown, {"Store Orders Needing a Person": 2, "Payments to Check": 1})

	def test_a_sales_manager_sees_the_order_counts(self):
		sales = make_user("overview.sales@example.com", "Sales Manager")
		for card in ORDER_CARDS:
			self.assertTrue(frappe.has_permission("Number Card", doc=card, user=sales.name), card)
