# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A product's search title and description, sent in the store's SEO plugin's fields.

No store is reached: a stand-in keeps a product's ``meta_data`` as WooCommerce 11.3.1 does (a row
with a key the product has changes it, a new key is added), as read in its code on the staging
shop on 6 December 2026.
"""

import json
from unittest.mock import patch

import frappe
from cetech_pim.publication.snapshots import latest_snapshot
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_mapping

from cetech_commerce_bridge.sending import CHANGE, OUTCOME_SENT, SENT
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import test_sender, test_woocommerce
from cetech_commerce_bridge.tests.test_sender import (
	CONNECTION,
	GET,
	KEY,
	MODEL,
	REAL_SENDER,
	SECRET,
	SENDERS,
	WRITE,
	SenderCase,
	StandInStore,
)
from cetech_commerce_bridge.woocommerce import search_fields
from cetech_commerce_bridge.woocommerce.publishing import send_to_store
from cetech_commerce_bridge.woocommerce.search_fields import RANK_MATH, YOAST
from cetech_commerce_bridge.woocommerce.sender import PRODUCT, VARIATION, Sender

TITLE = "Cordless Hammer Drill 18 V | CETECH"
DESCRIPTION = "An 18 V hammer drill for brick and concrete, with two batteries."


class StoreWithPlugins(StandInStore):
	"""A stand-in that keeps ``meta_data`` row by row, as WooCommerce does.

	``clean`` stands in for Yoast SEO's own cleaning of its fields (tags taken out).
	"""

	def __init__(self):
		super().__init__()
		self.clean = False
		self.meta_id = 9000

	def request(self, method, url, json=None, **kwargs):
		path = url.split("/wp-json/wc/v3/", 1)[1]
		number = path.rsplit("/", 1)[-1]
		before = []
		if method == "PUT" and number.isdigit() and int(number) in self.products:
			before = [dict(row) for row in self.products[int(number)].get("meta_data") or []]
		answer = super().request(method, url, json=json, **kwargs)
		rows = (json or {}).get("meta_data")
		if rows is None or answer.status_code not in (200, 201):
			return answer
		kept = before
		for row in rows:
			value = row["value"]
			if self.clean and row["key"].startswith("_yoast_wpseo_"):
				value = frappe.utils.strip_html(value)
			same = [held for held in kept if held["key"] == row["key"]]
			if same:
				same[0]["value"] = value
			else:
				self.meta_id += 1
				kept.append({"id": self.meta_id, "key": row["key"], "value": value})
		product = self.products[answer._body["id"]]
		product["meta_data"] = kept
		return answer


def _document(**seo):
	return {
		"name": "Hammer Drill",
		"sku": "CT-910001",
		"slug": "hammer-drill",
		"type": "simple",
		"status": "draft",
		"catalog_visibility": "hidden",
		"description": "Long",
		"categories": [{"id": 15}],
		"catalogue_seo": seo if seo else {"seo_title": TITLE, "meta_description": DESCRIPTION},
	}


class TestTheFields(PIMTestCase):
	"""What goes for each choice, without a store."""

	def test_none_sends_nothing_and_never_the_plans_own_key(self):
		for choice in (None, "", "None", "Something Else"):
			document, note = search_fields.for_store(_document(), choice)
			self.assertNotIn("catalogue_seo", document)
			self.assertNotIn("meta_data", document)
			self.assertEqual(note, "")

	def test_each_plugin_gets_its_own_fields(self):
		expected = {
			YOAST: [
				{"key": "_yoast_wpseo_title", "value": TITLE},
				{"key": "_yoast_wpseo_metadesc", "value": DESCRIPTION},
			],
			RANK_MATH: [
				{"key": "rank_math_title", "value": TITLE},
				{"key": "rank_math_description", "value": DESCRIPTION},
			],
		}
		for plugin, rows in expected.items():
			document, note = search_fields.for_store(_document(), plugin)
			self.assertEqual(document["meta_data"], rows)
			self.assertNotIn("catalogue_seo", document)
			self.assertEqual(note, "")

	def test_the_search_keyword_goes_into_each_plugins_focus_keyword(self):
		seo = {"seo_title": TITLE, "meta_description": DESCRIPTION, "search_keyword": " cordless  drill "}
		expected = {YOAST: "_yoast_wpseo_focuskw", RANK_MATH: "rank_math_focus_keyword"}
		for plugin, key in expected.items():
			document, _note = search_fields.for_store(_document(**seo), plugin)
			self.assertIn({"key": key, "value": "cordless drill"}, document["meta_data"])
			self.assertEqual(len(document["meta_data"]), 3)
			self.assertEqual(
				search_fields.read_back(document, {"meta_data": document["meta_data"]}),
				([], f" Its search title, description and keyword went into {plugin}'s fields."),
			)
		only, _note = search_fields.for_store(_document(search_keyword="drill"), YOAST)
		self.assertEqual(
			search_fields.read_back(only, {"meta_data": only["meta_data"]})[1],
			" Its search keyword went into Yoast SEO's fields.",
		)

	def test_a_plan_without_a_keyword_is_as_before(self):
		from cetech_commerce_bridge.woocommerce.transform import _copy_fields

		seo = _copy_fields({"content": {"seo_title": "T", "meta_description": "D"}})["catalogue_seo"]
		self.assertEqual(seo, {"meta_description": "D", "seo_title": "T"})
		seo = _copy_fields({"content": {"seo_title": "T", "search_keyword": "drill"}})["catalogue_seo"]
		self.assertEqual(seo["search_keyword"], "drill")

	def test_an_empty_value_is_left_out_never_sent_blank(self):
		for empty in (None, "", "   ", "\n\t"):
			document, _note = search_fields.for_store(
				_document(seo_title=empty, meta_description=DESCRIPTION), YOAST
			)
			self.assertEqual(document["meta_data"], [{"key": "_yoast_wpseo_metadesc", "value": DESCRIPTION}])
		document, note = search_fields.for_store(_document(seo_title=" ", meta_description=None), RANK_MATH)
		self.assertNotIn("meta_data", document)
		self.assertEqual(
			note,
			" The listing has no search title or description, so nothing went into Rank Math's fields. To "
			"send them, add them to the product's text in the PIM, and prepare the listing again once it is "
			"approved.",
		)

	def test_a_snapshot_without_the_texts_sends_none(self):
		document = _document()
		del document["catalogue_seo"]
		sent, note = search_fields.for_store(document, YOAST)
		self.assertNotIn("meta_data", sent)
		self.assertIn("no search title or description", note)

	def test_line_breaks_and_runs_of_spaces_become_one_space(self):
		document, _note = search_fields.for_store(
			_document(seo_title="Hammer  drill\n18 V", meta_description="Line one\r\nline\ttwo "), YOAST
		)
		self.assertEqual(
			[row["value"] for row in document["meta_data"]], ["Hammer drill 18 V", "Line one line two"]
		)

	def test_reading_back_says_what_went_and_what_differs(self):
		sent, _note = search_fields.for_store(_document(), YOAST)
		back = {"meta_data": [dict(row, id=1) for row in sent["meta_data"]]}
		self.assertEqual(
			search_fields.read_back(sent, back),
			([], " Its search title and description went into Yoast SEO's fields."),
		)
		back["meta_data"][0]["value"] = "Something else"
		differ, sentence = search_fields.read_back(sent, back)
		self.assertEqual(differ, [f"search title: sent {TITLE}, the store shows Something else"])
		self.assertEqual(sentence, "")
		self.assertEqual(
			search_fields.read_back(sent, {"meta_data": []})[0][1],
			f"search description: sent {DESCRIPTION}, the store shows (none)",
		)
		only_title, _note = search_fields.for_store(_document(seo_title=TITLE), RANK_MATH)
		self.assertEqual(
			search_fields.read_back(only_title, {"meta_data": only_title["meta_data"]})[1],
			" Its search title went into Rank Math's fields.",
		)
		self.assertEqual(search_fields.read_back(_document(), {}), ([], ""))


class SearchCase(SenderCase):
	def setUp(self):
		super().setUp()
		self.shop = StoreWithPlugins()
		for target, stand_in in ((GET, self.shop.get), (WRITE, self.shop.request)):
			patcher = patch(target, side_effect=stand_in)
			patcher.start()
			self.addCleanup(patcher.stop)

	def choose(self, connection, plugin):
		frappe.db.set_value(CONNECTION, connection, "seo_fields", plugin)

	def message(self, name):
		return self.attempt(name).error_message


class TestSendingAProduct(SearchCase):
	def setUp(self):
		super().setUp()
		self.connection = self.connect()

	def test_a_new_connection_sends_none_as_before(self):
		self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, "seo_fields"), "None")
		name = self.product_change(self.model().name, document=_document())
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = self.shop.writes
		self.assertNotIn("meta_data", body)
		self.assertNotIn("catalogue_seo", body)
		self.assertNotIn("search", self.message(name))

	def test_yoast_seo_gets_them_in_its_fields_and_they_are_read_back(self):
		self.choose(self.connection, YOAST)
		name = self.product_change(self.model().name, document=_document())
		self.assertEqual(process_change(name, commit=False), "sent")
		((method, path, body),) = self.shop.writes
		self.assertEqual((method, path), ("POST", "products"))
		self.assertEqual(
			body["meta_data"],
			[
				{"key": "_yoast_wpseo_title", "value": TITLE},
				{"key": "_yoast_wpseo_metadesc", "value": DESCRIPTION},
			],
		)
		self.assertNotIn("catalogue_seo", body)
		self.assertEqual((body["status"], body["catalog_visibility"]), ("draft", "hidden"))
		message = self.message(name)
		self.assertIn(
			"Read back: as sent. Its search title and description went into Yoast SEO's fields.", message
		)

	def test_rank_math_gets_them_in_its_fields(self):
		self.choose(self.connection, RANK_MATH)
		name = self.product_change(self.model().name, document=_document())
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = self.shop.writes
		self.assertEqual(
			[(row["key"], row["value"]) for row in body["meta_data"]],
			[("rank_math_title", TITLE), ("rank_math_description", DESCRIPTION)],
		)
		self.assertIn("went into Rank Math's fields", self.message(name))

	def test_a_listing_without_the_texts_sends_none_and_says_so(self):
		self.choose(self.connection, YOAST)
		name = self.product_change(self.model().name, document=_document(seo_title="", meta_description=None))
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = self.shop.writes
		self.assertNotIn("meta_data", body)
		self.assertIn(
			"The listing has no search title or description, so nothing went into Yoast SEO's fields.",
			self.message(name),
		)

	def test_what_the_store_shows_otherwise_is_reported(self):
		self.shop.clean = True
		self.choose(self.connection, YOAST)
		name = self.product_change(
			self.model().name,
			document=_document(seo_title="<b>Hammer</b> drill", meta_description=DESCRIPTION),
		)
		self.assertEqual(process_change(name, commit=False), "sent")
		message = self.message(name)
		self.assertIn(
			"Read back, it differs: search title: sent <b>Hammer</b> drill, the store shows Hammer drill.",
			message,
		)
		self.assertNotIn("went into", message)

	def test_the_choice_at_the_moment_of_sending_decides(self):
		self.choose(self.connection, YOAST)
		name = self.product_change(self.model().name, document=_document(), extra={"search_fields": YOAST})
		self.choose(self.connection, "None")
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = self.shop.writes
		self.assertNotIn("meta_data", body)
		self.assertNotIn("search_fields", body)

	def test_a_choice_of_a_product_gets_none(self):
		self.choose(self.connection, YOAST)
		main = self.shop.add(name="Main", type="variable")
		document = {"sku": "CT-910002", "description": "Box of 50", "catalogue_seo": {"seo_title": TITLE}}
		result = Sender().send(
			{
				"operation": VARIATION,
				"payload": {"document": document},
				"store": {"external_instance": self.store.name, "waits_for_reference": str(main)},
			}
		)
		self.assertEqual(result.outcome, OUTCOME_SENT)
		((_method, path, body),) = self.shop.writes
		self.assertEqual(path, f"products/{main}/variations")
		self.assertNotIn("meta_data", body)
		self.assertNotIn("catalogue_seo", body)
		self.assertNotIn("search", result.message)


class TestChangingAProductTheStoreHas(SearchCase):
	def setUp(self):
		super().setUp()
		self.connection = self.connect()
		self.choose(self.connection, YOAST)
		self.model_doc = self.model()
		self.number = self.shop.add(
			name="Old name",
			sku="CT-910001",
			meta_data=[
				{"id": 11, "key": "_yoast_wpseo_title", "value": "The store's old title"},
				{"id": 12, "key": "_yoast_wpseo_metadesc", "value": "The store's own description"},
				{"id": 13, "key": "b2bking_regular_product_price_group_599", "value": "12.50"},
			],
		)
		make_mapping(self.store.name, MODEL, self.model_doc.name, str(self.number), entity_type="product")

	def test_the_title_is_changed_and_an_empty_description_leaves_the_stores_own(self):
		name = self.product_change(
			self.model_doc.name, document=_document(seo_title="New title", meta_description="  ")
		)
		self.assertEqual(process_change(name, commit=False), "sent")
		((method, path, body),) = self.shop.writes
		self.assertEqual((method, path), ("PUT", f"products/{self.number}"))
		self.assertEqual(body["meta_data"], [{"key": "_yoast_wpseo_title", "value": "New title"}])
		self.assertNotIn("status", body)
		self.assertNotIn("catalog_visibility", body)
		held = {row["key"]: (row["id"], row["value"]) for row in self.shop.products[self.number]["meta_data"]}
		self.assertEqual(
			held,
			{
				"_yoast_wpseo_title": (11, "New title"),
				"_yoast_wpseo_metadesc": (12, "The store's own description"),
				"b2bking_regular_product_price_group_599": (13, "12.50"),
			},
		)
		self.assertEqual(self.shop.products[self.number]["status"], "publish")
		self.assertIn("Changed at the store", self.message(name))
		self.assertIn("Its search title went into Yoast SEO's fields.", self.message(name))

	def test_with_none_chosen_the_stores_fields_are_left_as_they_are(self):
		self.choose(self.connection, "None")
		name = self.product_change(self.model_doc.name, document=_document())
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = self.shop.writes
		self.assertNotIn("meta_data", body)
		self.assertEqual(self.shop.products[self.number]["meta_data"][0]["value"], "The store's old title")


class TestFromTheSealedListing(PIMTestCase):
	"""Send to the store, from an approved listing's sealed copy, to a stand-in store."""

	_catalogue = test_woocommerce.TestWooCommerceProvider._catalogue
	_approved = test_woocommerce.TestWooCommerceProvider._approved
	_approve = test_woocommerce.TestWooCommerceProvider._approve
	_act = test_woocommerce.TestWooCommerceProvider._act
	_profile = test_woocommerce.TestWooCommerceProvider._profile
	ready = test_sender.TestSendToTheStore.ready

	def live_store(self, built, plugin):
		instance = built["instance"].name
		frappe.db.set_value(
			"PIM External Instance",
			instance,
			{"outbound_mode": "Live", "base_url": "https://shop.example.com/"},
		)
		connection = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": instance,
				"consumer_key": KEY,
				"consumer_secret": SECRET,
				"key_access": "Read and Write",
				"sending_allowed": 1,
				"seo_fields": plugin,
			}
		).insert(ignore_permissions=True)
		shop = StoreWithPlugins()
		code = frappe.db.get_value(
			"PIM External System",
			frappe.db.get_value("PIM External Instance", instance, "external_system"),
			"system_code",
		)
		for target, stand_in in ((GET, shop.get), (WRITE, shop.request)):
			patcher = patch(target, side_effect=stand_in)
			patcher.start()
			self.addCleanup(patcher.stop)
		patcher = patch(SENDERS, return_value={code: REAL_SENDER})
		patcher.start()
		self.addCleanup(patcher.stop)
		return connection.name, shop

	def test_the_text_comes_from_the_sealed_copy_not_the_live_record(self):
		built, profile = self.ready("seosealed")
		_connection, shop = self.live_store(built, YOAST)
		sealed = json.loads(latest_snapshot(built["listing"].name).canonical_payload)["content"]
		self.assertTrue(sealed["seo_title"] and sealed["meta_description"])
		name = send_to_store(profile.name)["changes"][0]
		payload = json.loads(frappe.db.get_value(CHANGE, name, "payload"))
		self.assertEqual(payload["search_fields"], YOAST)
		self.assertEqual(
			payload["document"]["catalogue_seo"],
			{"seo_title": sealed["seo_title"], "meta_description": sealed["meta_description"]},
		)
		# A later edit of the live text, not approved, changes nothing that goes.
		content = frappe.db.get_value(
			"PIM Localized Content", {"product_model": built["model"].name, "locale": "en-GH"}, "name"
		)
		frappe.db.set_value("PIM Localized Content", content, "seo_title", "Live text, not approved")
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = shop.writes
		self.assertEqual(
			body["meta_data"],
			[
				{"key": "_yoast_wpseo_title", "value": sealed["seo_title"]},
				{"key": "_yoast_wpseo_metadesc", "value": sealed["meta_description"]},
			],
		)
		self.assertNotIn("catalogue_seo", body)
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), SENT)

	def test_without_a_choice_the_listed_change_is_as_before(self):
		built, profile = self.ready("seonone")
		_connection, shop = self.live_store(built, "None")
		name = send_to_store(profile.name)["changes"][0]
		payload = json.loads(frappe.db.get_value(CHANGE, name, "payload"))
		self.assertEqual(set(payload), {"profile", "plan_hash", "document", "listing"})
		self.assertEqual(process_change(name, commit=False), "sent")
		((_method, _path, body),) = shop.writes
		self.assertNotIn("meta_data", body)
		self.assertNotIn("catalogue_seo", body)

	def test_choosing_a_plugin_lists_a_product_again_once(self):
		built, profile = self.ready("seoagain")
		connection, _shop = self.live_store(built, "None")
		first = send_to_store(profile.name)
		self.assertEqual((first["listed"], first["already"]), (1, 0))
		self.assertEqual(send_to_store(profile.name)["listed"], 0)
		frappe.db.set_value(CONNECTION, connection, "seo_fields", RANK_MATH)
		again = send_to_store(profile.name)
		self.assertEqual((again["listed"], again["already"]), (1, 0))
		self.assertEqual(
			json.loads(frappe.db.get_value(CHANGE, again["changes"][0], "payload"))["search_fields"],
			RANK_MATH,
		)
		self.assertEqual(send_to_store(profile.name)["listed"], 0)
		self.assertEqual(frappe.db.get_value(CHANGE, again["changes"][0], "operation"), PRODUCT)

	def test_a_product_changed_back_to_how_it_was_goes_again(self):
		built, profile = self.ready("seoback")
		connection, shop = self.live_store(built, "None")
		names = []
		for plugin in ("None", RANK_MATH, "None"):
			frappe.db.set_value(CONNECTION, connection, "seo_fields", plugin)
			listed = send_to_store(profile.name)
			self.assertEqual((listed["listed"], listed["already"]), (1, 0), plugin)
			names += listed["changes"]
			self.assertEqual(process_change(names[-1], commit=False), "sent")
		self.assertEqual(len(set(names)), 3)
		first, last = (json.loads(frappe.db.get_value(CHANGE, name, "payload")) for name in names[::2])
		self.assertEqual(first, last, "the same content, sent a second time")
		self.assertEqual(len(shop.writes), 3)
		self.assertEqual(send_to_store(profile.name)["listed"], 0, "pressing again lists nothing")
