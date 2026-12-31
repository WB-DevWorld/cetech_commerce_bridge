# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An approved product goes to a WooCommerce shop by itself, where the shop's connection is ticked."""

import json

import frappe
from cetech_pim.publication.snapshots import prepare_publication_snapshot
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_instance, make_mapping, make_surface, make_system
from frappe.utils import add_to_date, now_datetime

from cetech_commerce_bridge.sending import CANCELLED, CHANGE, REPLACED
from cetech_commerce_bridge.sending.outbox import cancel_change
from cetech_commerce_bridge.simple import _at_shop
from cetech_commerce_bridge.tests import test_sender, test_woocommerce
from cetech_commerce_bridge.woocommerce import auto_send
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.publishing import MODEL, PROFILE
from cetech_commerce_bridge.woocommerce.sender import PRODUCT, VARIATION


def _other_store():
	system = make_system("autoother_system", "Autoother system").name
	return make_instance("autoother_store", "Autoother store", system).name


class TestAutoSend(PIMTestCase):
	_catalogue = test_woocommerce.TestWooCommerceProvider._catalogue
	_approved = test_woocommerce.TestWooCommerceProvider._approved
	_approve = test_woocommerce.TestWooCommerceProvider._approve
	_act = test_woocommerce.TestWooCommerceProvider._act
	_profile = test_woocommerce.TestWooCommerceProvider._profile
	_sibling_listing = test_woocommerce.TestWooCommerceProvider._sibling_listing

	def connect(self, store, ticked=1):
		frappe.db.set_value("PIM External Instance", store, "base_url", "https://shop.example.com/")
		return frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": store,
				"consumer_key": test_sender.KEY,
				"consumer_secret": test_sender.SECRET,
				"send_approved": ticked,
				"send_approved_from": add_to_date(now_datetime(), days=-1) if ticked else None,
			}
		).insert(ignore_permissions=True)

	def numbers(self, built):
		"""The shop knows the product's category and pictures."""
		store, code = built["instance"].name, built["code"]
		category = frappe.db.get_value("PIM Category", {"category_code": f"{code}_pumps"}, "name")
		make_mapping(store, "PIM Category", category, "15", entity_type="category", locale="en-GH")
		for number, asset in enumerate(
			frappe.get_all("PIM Product Media", {"product_model": built["model"].name}, pluck="media_asset"),
			88,
		):
			make_mapping(store, "PIM Media Asset", asset, str(number), entity_type="media", locale="en-GH")

	def ready(self, code, ticked=1):
		built = self._approved(code, title=f"{code.upper()} Pump")
		self.numbers(built)
		self.connect(built["instance"].name, ticked)
		return built, built["instance"].name

	def record(self, store, product):
		return frappe.db.get_value(
			auto_send.RECORD,
			{"external_instance": store, "product_model": product},
			["name", "state", "why"],
			as_dict=True,
		)

	def changes(self, store, operation=PRODUCT):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": store, "operation": operation},
			fields=["name", "status", "payload"],
			order_by="creation asc",
		)

	def test_off_nothing_is_followed(self):
		built, store = self.ready("autooff", ticked=0)
		self.assertEqual(list(auto_send.due(store)), [])
		auto_send.follow_approvals(store, commit=False)
		self.assertFalse(self.changes(store))
		self.assertFalse(frappe.db.exists(PROFILE, {"product_model": built["model"].name}))
		self.assertIsNone(auto_send.words_for(store, built["model"].name))

	def test_the_tick_keeps_its_moment_and_takes_nothing_from_before(self):
		_built, store = self.ready("autosince", ticked=0)
		connection = frappe.get_doc(CONNECTION, store)
		connection.send_approved = 1
		connection.save(ignore_permissions=True)
		self.assertTrue(connection.send_approved_from)
		self.assertEqual(list(auto_send.due(store)), [])
		connection.send_approved = 0
		connection.save(ignore_permissions=True)
		self.assertIsNone(connection.send_approved_from)

	def test_an_approved_product_gets_its_plan_and_goes_on_the_list_once(self):
		built, store = self.ready("autoone")
		product = built["model"].name
		self.assertEqual([row[0] for row in auto_send.due(store)], [product])
		self.assertEqual(auto_send.follow_approvals(store, commit=False)[auto_send.LISTED], 1)
		plan = frappe.get_doc(PROFILE, {"product_model": product})
		self.assertEqual((plan.topology, len(plan.participating_listings)), ("Simple", 1))
		(change,) = self.changes(store)
		document = json.loads(change.payload)["document"]
		self.assertEqual((document["status"], document["catalog_visibility"]), ("draft", "hidden"))
		self.assertEqual(self.record(store, product).state, auto_send.LISTED)
		self.assertIn("Every approval", frappe.db.get_value(CONNECTION, store, "last_approved_note"))
		self.assertEqual(list(auto_send.due(store)), [], "followed once")

	def test_words_approved_for_the_shop_afterwards_go_too(self):
		"""A shop's words have a check of their own, mostly after the product's: the product went without
		them, and nobody presses Send to the store any more."""
		built, store = self.ready("autowords")
		product = built["model"].name
		auto_send.follow_approvals(store, commit=False)
		surface = frappe.db.get_value("PIM Sales Surface", {"external_instance": store}, "name")
		elsewhere = make_surface("autoother_shop", "Autoother Shop", _other_store()).name

		def approve(shop, *phrases):
			doc = frappe.get_doc(
				{
					"doctype": auto_send.WORDS,
					"product_model": product,
					"sales_surface": shop,
					"locale": "en-GH",
					"search_words": ", ".join(phrases),
				}
			).insert(ignore_permissions=True)
			copy = json.dumps({"title": "", "search_words": ", ".join(phrases)})
			when = add_to_date(now_datetime(), minutes=1)
			doc.db_set({"check_state": "Approved", "approved_copy": copy, "approved_on": when})

		approve(surface, "water pump", "borehole pump")
		self.assertEqual(list(auto_send.due(store)), [], "the shop is not sent words")
		frappe.db.set_value(CONNECTION, store, "send_local_words", 1)
		frappe.db.set_value(MODEL, product, "editorial_state", "Enrichment")
		self.assertEqual(list(auto_send.due(store)), [], "open for changes: with its next approval")
		frappe.db.set_value(MODEL, product, "editorial_state", "Approved")
		self.assertEqual([row[0] for row in auto_send.due(store)], [product])
		self.assertEqual(auto_send.follow_approvals(store, commit=False)[auto_send.LISTED], 1)
		newest = json.loads(self.changes(store)[-1].payload)
		self.assertIn("borehole pump", json.dumps(newest))
		self.assertEqual(list(auto_send.due(store)), [], "followed once")
		approve(elsewhere, "for another shop")
		self.assertEqual(list(auto_send.due(store)), [], "another store's words")

	def test_what_is_missing_is_said_and_tried_again_within_the_hour(self):
		built = self._approved("autocat", title="Autocat Pump")
		store, product = built["instance"].name, built["model"].name
		self.connect(store)
		self.assertEqual(auto_send.follow_approvals(store, commit=False)[auto_send.WAITS], 1)
		row = self.record(store, product)
		self.assertIn("Send missing categories", row.why)
		self.assertNotIn("<br>", row.why)
		self.assertFalse(self.changes(store))
		self.assertTrue(frappe.db.exists(PROFILE, {"product_model": product}), "to press it on")
		self.assertEqual(_at_shop(product, store, {}, [])["note"], row.why)
		self.numbers(built)
		self.assertEqual(list(auto_send.due(store)), [])
		frappe.db.set_value(auto_send.RECORD, row.name, "looked_on", add_to_date(now_datetime(), hours=-2))
		self.assertEqual(auto_send.follow_approvals(store, commit=False)[auto_send.LISTED], 1)
		self.assertEqual(self.record(store, product).why, "")

	def test_choices_go_together_once_all_are_approved(self):
		built = self._catalogue("autochoice", title="Autochoice Paint")
		second = self._sibling_listing(built, "20L", "20 L")
		third = self._sibling_listing(built, "50L", "50 L")
		frappe.db.set_value("PIM Listing", third.name, "enabled", 0)
		people = (built["editor"], built["reviewer"], built["manager"])
		built["model"] = self._approve(built["model"], *people)
		built["listing"] = self._approve(built["listing"], *people)
		prepare_publication_snapshot(built["listing"].name)
		store, product = built["instance"].name, built["model"].name
		self.numbers(built)
		self.connect(store)
		auto_send.follow_approvals(store, commit=False)
		self.assertIn("1 of its listings", self.record(store, product).why)
		prepare_publication_snapshot(self._approve(second, *people).name)
		auto_send.follow_approvals(store, commit=False)
		self.assertEqual(self.record(store, product).state, auto_send.LISTED, self.record(store, product).why)
		self.assertEqual(frappe.db.get_value(PROFILE, {"product_model": product}, "topology"), "Variable")
		self.assertEqual((len(self.changes(store)), len(self.changes(store, VARIATION))), (1, 2))
		# A choice approved later joins the plan.
		frappe.db.set_value("PIM Listing", third.name, "enabled", 1)
		self._approve(third, *people)
		prepare_publication_snapshot(third.name)
		auto_send.follow_approvals(store, commit=False)
		standing = [row for row in self.changes(store, VARIATION) if row.status != REPLACED]
		self.assertEqual(len(standing), 3, self.record(store, product).why)
		self.assertTrue(frappe.db.exists("PIM WooCommerce Profile Listing", {"listing": third.name}))

	def test_a_cancelled_change_is_left_to_a_person_until_the_next_approval(self):
		built, store = self.ready("autocancel")
		product = built["model"].name
		auto_send.follow_approvals(store, commit=False)
		cancel_change(self.changes(store)[0].name, "Not now")
		frappe.db.delete(auto_send.RECORD, {"product_model": product})
		self.assertEqual(auto_send.follow_approvals(store, commit=False)[auto_send.LEFT], 1)
		self.assertEqual([row.status for row in self.changes(store)], [CANCELLED])
		self.assertIn("Somebody cancelled", self.record(store, product).why)
		frappe.db.set_value(
			"PIM Publication Snapshot",
			{"product_model": product},
			"generated_on",
			add_to_date(now_datetime(), seconds=1),
		)
		self.assertEqual(auto_send.follow_approvals(store, commit=False)[auto_send.LISTED], 1)

	def test_a_product_the_pim_keeps_back_does_not_go(self):
		built, store = self.ready("autobar")
		frappe.db.set_value(MODEL, built["model"].name, "not_sold_online", 1)
		auto_send.follow_approvals(store, commit=False)
		self.assertIn("Not Sold Online", self.record(store, built["model"].name).why)
		self.assertFalse(self.changes(store))

	def test_a_plan_a_person_made_is_used_and_several_wait_for_a_person(self):
		built, store = self.ready("autoplan")
		product = built["model"].name
		self._profile(built, "Unconfigured", [built["listing"].name])
		auto_send.follow_approvals(store, commit=False)
		row = self.record(store, product)
		self.assertEqual(row.state, auto_send.WAITS)
		self.assertTrue(row.why)
		other = make_surface("autoplan_two", "Second place", store, audiences=["retail"])
		frappe.get_doc(
			{
				"doctype": PROFILE,
				"external_instance": store,
				"sales_surface": other.name,
				"product_model": product,
				"locale": "en-GH",
				"topology": "Unconfigured",
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(auto_send.RECORD, row.name, "looked_on", add_to_date(now_datetime(), hours=-2))
		auto_send.follow_approvals(store, commit=False)
		self.assertIn("2 store plans", self.record(store, product).why)

	def test_nobody_writes_the_record_by_hand(self):
		built, store = self.ready("autohand")
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": auto_send.RECORD,
					"title": "By hand",
					"external_instance": store,
					"product_model": built["model"].name,
				}
			).insert(ignore_permissions=True)
