# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The WooCommerce sender, and Send to the store on a store plan.

No store is reached: a stand-in answers as WooCommerce does, and remembers what it was sent.
"""

import json
import re
from unittest.mock import patch

import frappe
import requests
from cetech_pim.publication.snapshots import prepare_publication_snapshot
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import (
	make_attribute,
	make_category,
	make_family,
	make_group,
	make_instance,
	make_mapping,
	make_media_asset,
	make_model,
	make_private_file,
	make_system,
	make_user,
)

from cetech_commerce_bridge.sending import (
	CHANGE,
	HELD_NO_CONNECTION,
	HELD_SENDING_NOT_ALLOWED,
	HELD_STORE_NOT_LIVE,
	HELD_WAITS_FOR,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	SENT,
	WILL_RETRY,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change, held_reason
from cetech_commerce_bridge.sending.store_ids import reference_of
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import test_woocommerce
from cetech_commerce_bridge.woocommerce.client import SendingNotAllowed, StoreWriter
from cetech_commerce_bridge.woocommerce.publishing import send_missing_categories, send_to_store
from cetech_commerce_bridge.woocommerce.sender import CATEGORY, PRODUCT, VARIATION

CONNECTION = "Bridge Store Connection"
MODEL = "PIM Product Model"
SKU = "PIM SKU"
KEY = "ck_" + "3" * 40
SECRET = "cs_" + "4" * 40
GET = "cetech_commerce_bridge.woocommerce.client.requests.get"
WRITE = "cetech_commerce_bridge.woocommerce.client.requests.request"
SENDERS = "cetech_commerce_bridge.sending.senders.registered_senders"
REAL_SENDER = "cetech_commerce_bridge.woocommerce.sender.Sender"


class Answer:
	def __init__(self, status=200, body=None):
		self.status_code = status
		self._body = body if body is not None else {}
		self.headers = {}

	def json(self):
		return self._body


class StandInStore:
	"""Answers as a WooCommerce store would, from what it holds. Deletes nothing, ever."""

	def __init__(self):
		self.products = {}
		self.categories = {}
		self.parents = {}  # a choice's main product
		self.next_id = 500
		self.writes = []
		self.reads = []
		self.write_trouble = None

	def add(self, **product):
		product.setdefault("id", self._number())
		product.setdefault("status", "publish")
		product.setdefault("catalog_visibility", "visible")
		self.products[product["id"]] = product
		return product["id"]

	def _number(self):
		self.next_id += 1
		return self.next_id

	def get(self, url, params=None, **kwargs):
		path = url.split("/wp-json/wc/v3/", 1)[1]
		self.reads.append((path, dict(params or {})))
		one = re.fullmatch(r"products(?:/\d+/variations)?/(\d+)", path)
		if one:
			found = self.products.get(int(one.group(1)))
			return (
				Answer(200, found) if found else Answer(404, {"code": "woocommerce_rest_product_invalid_id"})
			)
		choices = re.fullmatch(r"products/(\d+)/variations", path)
		if choices:
			main = int(choices.group(1))
			return Answer(
				200, [row for number, row in self.products.items() if self.parents.get(number) == main]
			)
		if path == "products/categories":
			rows = [
				row
				for row in self.categories.values()
				if (params or {}).get("search", "").lower() in row["name"].lower()
				and ("parent" not in (params or {}) or row["parent"] == params["parent"])
			]
			return Answer(200, rows)
		if path == "products":
			rows = list(self.products.values())
			for field in ("sku", "slug"):
				if (params or {}).get(field):
					rows = [row for row in rows if row.get(field) == params[field]]
			return Answer(200, rows)
		return Answer(404, {"code": "rest_no_route"})

	def request(self, method, url, json=None, **kwargs):
		path = url.split("/wp-json/wc/v3/", 1)[1]
		self.writes.append((method, path, json))
		if self.write_trouble:
			trouble = self.write_trouble
			if isinstance(trouble, Exception):
				raise trouble
			return Answer(trouble, {"code": "trouble"})
		if method == "POST" and path == "products/categories":
			body = dict(json, id=self._number())
			self.categories[body["id"]] = body
			return Answer(201, body)
		if json and json.get("images"):
			json = dict(
				json, images=[dict(image, id=image.get("id") or self._number()) for image in json["images"]]
			)
		if method == "POST" and re.fullmatch(r"products(/\d+/variations)?", path):
			body = dict(json, id=self._number())
			self.products[body["id"]] = body
			if main := re.fullmatch(r"products/(\d+)/variations", path):
				self.parents[body["id"]] = int(main.group(1))
			return Answer(201, body)
		one = re.fullmatch(r"products(?:/\d+/variations)?/(\d+)", path)
		if method == "PUT" and one:
			number = int(one.group(1))
			if number not in self.products:
				# As WooCommerce 11.3.1 answers a change to a number it does not have (staging, 30 Nov 2026).
				return Answer(
					getattr(self, "gone_status", 400), {"code": "woocommerce_rest_product_invalid_id"}
				)
			self.products[number].update(json)
			return Answer(200, self.products[number])
		return Answer(404, {"code": "rest_no_route"})


def page_sent(store, number):
	"""A product's own page went to the shop from here, so its first price goes without a person."""
	name = enqueue_change(
		external_instance=store,
		operation=PRODUCT,
		business_key=f"product:{number}",
		payload={"document": {"name": str(number)}},
		title=f"Product {number}",
	)["name"]
	frappe.db.set_value(CHANGE, name, {"status": "Sent", "external_reference": str(number)})


class SenderCase(PIMTestCase):
	def setUp(self):
		super().setUp()
		code = "woocommerce"
		system = frappe.db.get_value("PIM External System", {"system_code": code}, "name")
		self.system = system or make_system(code, "WooCommerce").name
		self.store = make_instance(
			"sender_store",
			"Sender Store",
			self.system,
			outbound_mode="Live",
			base_url="https://shop.example.com/",
		)
		self.shop = StandInStore()
		for target, stand_in in ((GET, self.shop.get), (WRITE, self.shop.request)):
			patcher = patch(target, side_effect=stand_in)
			patcher.start()
			self.addCleanup(patcher.stop)

	def connect(self, access="Read and Write", allowed=1):
		doc = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": self.store.name,
				"consumer_key": KEY,
				"consumer_secret": SECRET,
				"key_access": access,
				"sending_allowed": allowed,
			}
		).insert(ignore_permissions=True)
		return doc.name

	def model(self, name="Sender Hammer"):
		if not getattr(self, "_family", None):
			group = make_group("sender_group", "Sender")
			size = make_attribute("sender_size", "Size", group.name, "Text")
			self._family = make_family("sender_tools", "Sender Tools", [{"attribute": size.name}]).name
		self._models = getattr(self, "_models", 0) + 1
		return make_model(f"sender_model_{self._models}", name, self._family, no_manufacturer_model=1)

	def product_change(self, model, document=None, **kwargs):
		document = document or {
			"name": "Sender Hammer",
			"sku": "CT-900001",
			"slug": "sender-hammer",
			"type": "simple",
			"status": "draft",
			"catalog_visibility": "hidden",
			"description": "Long",
			"images": [],
			"categories": [{"id": 15}],
		}
		return enqueue_change(
			external_instance=self.store.name,
			operation=kwargs.pop("operation", PRODUCT),
			business_key=kwargs.pop("business_key", f"product:{MODEL}:{model}"),
			payload={"document": document, **kwargs.pop("extra", {})},
			title=document.get("name"),
			subject_doctype=kwargs.pop("subject_doctype", MODEL),
			subject_name=model,
			store_entity_type=kwargs.pop("entity_type", "product"),
		)["name"]

	def attempt(self, name):
		return frappe.get_all(
			"Bridge Send Attempt",
			filters={"outgoing_change": name},
			fields=["outcome", "error_code", "error_message", "external_reference"],
			order_by="attempt_number desc",
			limit=1,
		)[0]


class TestWhenAStoreMayBeSentTo(SenderCase):
	def test_without_a_connection_the_change_waits_and_says_why(self):
		model = self.model()
		name = self.product_change(model.name)
		self.assertEqual(frappe.db.get_value(CHANGE, name, "held_for"), HELD_NO_CONNECTION)
		self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual(self.shop.writes, [])

	def test_a_read_only_key_or_an_unticked_switch_holds_every_change(self):
		connection = self.connect(access="Read Only", allowed=0)
		name = self.product_change(self.model().name)
		self.assertEqual(held_reason(name), HELD_SENDING_NOT_ALLOWED)
		frappe.db.set_value(CONNECTION, connection, "key_access", "Read and Write")
		self.assertEqual(held_reason(name), HELD_SENDING_NOT_ALLOWED)
		self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual(self.shop.writes, [])

	def test_a_store_that_is_not_live_holds_even_with_sending_allowed(self):
		self.connect()
		frappe.db.set_value("PIM External Instance", self.store.name, "outbound_mode", "Dry Run")
		name = self.product_change(self.model().name)
		self.assertEqual(held_reason(name), HELD_STORE_NOT_LIVE)
		self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual(self.shop.writes, [])

	def test_sending_cannot_be_allowed_with_a_read_only_key(self):
		with self.assertRaises(frappe.ValidationError):
			self.connect(access="Read Only", allowed=1)

	def test_the_writing_client_refuses_a_store_that_does_not_allow_it(self):
		connection = self.connect(access="Read and Write", allowed=0)
		with self.assertRaises(SendingNotAllowed):
			StoreWriter(connection)
		self.assertEqual(self.shop.writes, [])


class TestCreating(SenderCase):
	def setUp(self):
		super().setUp()
		self.connect()

	def test_a_new_product_is_created_as_a_hidden_draft_read_back_and_its_number_kept(self):
		model = self.model()
		name = self.product_change(model.name)
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(len(self.shop.writes), 1)
		method, path, body = self.shop.writes[0]
		self.assertEqual((method, path), ("POST", "products"))
		self.assertEqual((body["status"], body["catalog_visibility"]), ("draft", "hidden"))
		for absent in ("regular_price", "price", "stock_quantity", "manage_stock"):
			self.assertNotIn(absent, body)
		number = frappe.db.get_value(CHANGE, name, "external_reference")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), SENT)
		self.assertEqual(reference_of(self.store.name, MODEL, model.name, "product"), number)
		attempt = self.attempt(name)
		self.assertIn(f"Created at the store as number {number} (draft, hidden)", attempt.error_message)
		self.assertIn("Read back: as sent", attempt.error_message)
		self.assertIn((f"products/{number}", {}), self.shop.reads)

	def test_a_product_the_store_already_has_is_not_made_twice(self):
		self.shop.add(name="Hammer at the store", sku="CT-900001")
		name = self.product_change(self.model().name)
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertEqual(self.shop.writes, [])
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), NEEDS_ATTENTION)
		self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "already_at_store")
		self.assertIn("Match it to this PIM product", frappe.db.get_value(CHANGE, name, "last_error"))

	def test_without_a_sku_the_web_address_is_looked_up_first(self):
		self.shop.add(name="Main product", slug="sender-hammer")
		document = {"name": "Sender Hammer", "slug": "sender-hammer", "type": "variable"}
		name = self.product_change(self.model().name, document=document)
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertEqual(self.shop.writes, [])
		said = frappe.db.get_value(CHANGE, name, "last_error")
		self.assertIn("The store already has a product with the web path sender-hammer (number", said)
		self.assertNotIn("web address", said)

	def test_a_store_that_says_something_else_than_was_sent_is_reported(self):
		original = self.shop.request

		def renamed(method, url, json=None, **kwargs):
			answer = original(method, url, json=json, **kwargs)
			self.shop.products[answer._body["id"]]["name"] = "Hammer (renamed)"
			return answer

		self.shop.request = renamed
		patcher = patch(WRITE, side_effect=renamed)
		patcher.start()
		self.addCleanup(patcher.stop)
		name = self.product_change(self.model().name)
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertIn(
			"name: sent Sender Hammer, the store shows Hammer (renamed)", self.attempt(name).error_message
		)


class TestPictures(SenderCase):
	def setUp(self):
		super().setUp()
		self.connect()
		picture = make_private_file("sender drill.png", content=b"\x89PNG-sender")
		self.asset = make_media_asset("sender_drill_pic", "Drill", file=picture.name).name

	def test_a_picture_the_store_lacks_goes_as_a_link_and_its_number_is_kept(self):
		document = {
			"name": "Sender Drill",
			"sku": "CT-900009",
			"type": "simple",
			"images": [{"pim_media_asset": self.asset, "name": "sender drill.png", "position": 0}],
		}
		name = self.product_change(self.model().name, document=document)
		self.assertEqual(process_change(name, commit=False), "sent")
		_method, _path, body = self.shop.writes[0]
		image = body["images"][0]
		self.assertNotIn("pim_media_asset", image)
		self.assertIn("/bridge-picture/sender_drill_pic/", image["src"])
		self.assertTrue(image["src"].endswith("/sender-drill.png"))
		number = self.shop.products[int(frappe.db.get_value(CHANGE, name, "external_reference"))]["images"][
			0
		]["id"]
		self.assertEqual(reference_of(self.store.name, "PIM Media Asset", self.asset, "media"), str(number))
		self.assertIn("fetched 1 picture and gave it a number.", self.attempt(name).error_message)

	def test_a_picture_given_by_its_address_keeps_the_number_the_store_gave_it(self):
		address = "https://pictures.example.com/sender-drill.png"
		asset = make_media_asset(
			"sender_drill_address", "Drill", source_type="External URL", external_url=address
		).name
		document = {
			"name": "Sender Drill",
			"sku": "CT-900011",
			"type": "simple",
			"images": [{"src": address, "name": None, "position": 0, "keep_number_of": asset}],
		}
		name = self.product_change(self.model().name, document=document)
		self.assertEqual(process_change(name, commit=False), "sent")
		_method, _path, body = self.shop.writes[0]
		# No name: the PIM holds no file name for it, and WooCommerce refuses a null one.
		self.assertEqual(body["images"], [{"src": address, "position": 0}])
		number = self.shop.products[int(frappe.db.get_value(CHANGE, name, "external_reference"))]["images"][
			0
		]["id"]
		self.assertEqual(reference_of(self.store.name, "PIM Media Asset", asset, "media"), str(number))
		self.assertIn("fetched 1 picture and gave it a number.", self.attempt(name).error_message)

	def test_a_picture_the_store_has_is_never_marked_to_be_fetched(self):
		from cetech_commerce_bridge.woocommerce.publishing import _with_private_pictures

		plan = {
			"media_dependencies": [
				{"asset_code": "by_number", "image": {"id": 41, "name": "a.png", "position": 0}},
				{
					"asset_code": "by_address",
					"image": {"src": "https://pictures.example.com/b.png", "name": None, "position": 1},
				},
			],
			"simple_product": {"document": {"name": "Pump", "images": []}},
		}
		images = _with_private_pictures(plan)["simple_product"]["document"]["images"]
		self.assertNotIn("keep_number_of", images[0])
		self.assertEqual(images[1]["keep_number_of"], "by_address")

	def test_a_picture_the_store_could_not_fetch_stops_for_a_person(self):
		self.shop.write_trouble = 400
		original = self.shop.request

		def no_picture(method, url, json=None, **kwargs):
			self.shop.writes.append((method, url, json))
			return Answer(400, {"code": "woocommerce_product_image_upload_error"})

		patcher = patch(WRITE, side_effect=no_picture)
		patcher.start()
		self.addCleanup(patcher.stop)
		del original
		document = {
			"name": "Sender Drill",
			"sku": "CT-900010",
			"images": [{"pim_media_asset": self.asset, "position": 0}],
		}
		name = self.product_change(self.model().name, document=document)
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "picture_not_fetched")
		self.assertIsNone(reference_of(self.store.name, "PIM Media Asset", self.asset, "media"))


class TestChanging(SenderCase):
	def setUp(self):
		super().setUp()
		self.connect()
		self.model_doc = self.model()
		self.number = self.shop.add(name="Old name", sku="CT-900001", images=[{"id": 7}])
		make_mapping(self.store.name, MODEL, self.model_doc.name, str(self.number), entity_type="product")

	def test_a_product_the_store_has_is_changed_but_its_status_and_pictures_are_left(self):
		name = self.product_change(self.model_doc.name)
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(len(self.shop.writes), 1)
		method, path, body = self.shop.writes[0]
		self.assertEqual((method, path), ("PUT", f"products/{self.number}"))
		self.assertNotIn("status", body)
		self.assertNotIn("catalog_visibility", body)
		self.assertNotIn("images", body)
		product = self.shop.products[self.number]
		self.assertEqual((product["name"], product["status"]), ("Sender Hammer", "publish"))
		self.assertEqual(product["images"], [{"id": 7}])
		self.assertEqual(frappe.db.get_value(CHANGE, name, "external_reference"), str(self.number))
		self.assertIn("Changed at the store", self.attempt(name).error_message)

	def test_a_product_gone_from_the_store_stops_for_a_person(self):
		# WooCommerce 11.3.1 answers 400 woocommerce_rest_product_invalid_id to a change at a number
		# it does not have (staging, 30 Nov 2026).
		self.gone_from_the_store(400)

	def test_a_404_for_a_product_gone_from_the_store_is_read_the_same_way(self):
		self.gone_from_the_store(404)

	def gone_from_the_store(self, status):
		self.shop.gone_status = status
		del self.shop.products[self.number]
		name = self.product_change(self.model_doc.name)
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "not_at_store")
		self.assertIn("any more", frappe.db.get_value(CHANGE, name, "last_error"))


class TestWhenTheLineOrTheStoreFails(SenderCase):
	def setUp(self):
		super().setUp()
		self.connect()

	def outcome(self, trouble):
		self.shop.write_trouble = trouble
		name = self.product_change(self.model().name)
		process_change(name, commit=False)
		return frappe.db.get_value(CHANGE, name, ["status", "last_error_code"], as_dict=True)

	def test_no_answer_after_sending_is_never_sent_again_on_a_guess(self):
		self.assertEqual(self.outcome(requests.ReadTimeout("slow")).status, NOT_CONFIRMED)

	def test_a_store_that_could_not_be_reached_is_tried_again(self):
		row = self.outcome(requests.ConnectTimeout("no line"))
		self.assertEqual((row.status, row.last_error_code), (WILL_RETRY, "unreachable"))

	def test_a_busy_store_is_tried_again(self):
		self.assertEqual(self.outcome(503).status, WILL_RETRY)

	def test_a_store_that_broke_while_handling_it_needs_a_person_to_look(self):
		self.assertEqual(self.outcome(500).status, NOT_CONFIRMED)

	def test_a_key_the_store_does_not_accept_stops_for_a_person(self):
		row = self.outcome(401)
		self.assertEqual((row.status, row.last_error_code), (NEEDS_ATTENTION, "http_401"))


class TestVariations(SenderCase):
	def setUp(self):
		super().setUp()
		self.connect()

	def test_a_variation_waits_for_its_main_product_then_goes_under_it(self):
		model = self.model()
		sku_name = self._sku(model)
		document = {"sku": "CT-900002", "description": "Red", "status": "draft", "attributes": []}
		name = self.product_change(
			sku_name,
			document=document,
			operation=VARIATION,
			business_key=f"variation:{SKU}:{sku_name}",
			subject_doctype=SKU,
			entity_type="variation",
			extra={"waits_for": {"doctype": MODEL, "name": model.name, "entity_type": "product"}},
		)
		self.assertEqual(held_reason(name), HELD_WAITS_FOR)
		self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual(self.shop.writes, [])
		parent = self.shop.add(name="Main", type="variable")
		make_mapping(self.store.name, MODEL, model.name, str(parent), entity_type="product")
		self.assertIsNone(held_reason(name))
		self.assertEqual(process_change(name, commit=False), "sent")
		method, path, _body = self.shop.writes[0]
		self.assertEqual((method, path), ("POST", f"products/{parent}/variations"))
		number = frappe.db.get_value(CHANGE, name, "external_reference")
		self.assertEqual(reference_of(self.store.name, SKU, sku_name, "variation"), number)

	def _sku(self, model):
		from cetech_pim.tests.factories import make_item, make_sku

		item = make_item("SENDER-RED", item_name="Sender Red")
		return make_sku(model.name, item.name, variant_label="Red").name


class TestCategories(SenderCase):
	def setUp(self):
		super().setUp()
		self.connect()
		self.top = make_category("sender_tools_cat", "Tools", is_group=1).name
		self.drills = make_category("sender_drills_cat", "Drills", parent=self.top).name

	def category_change(self, category, name, parent=None):
		payload = {"document": {"name": name}}
		if parent:
			payload["waits_for"] = {"doctype": "PIM Category", "name": parent, "entity_type": "category"}
		return enqueue_change(
			external_instance=self.store.name,
			operation=CATEGORY,
			business_key=f"category:PIM Category:{category}",
			payload=payload,
			subject_doctype="PIM Category",
			subject_name=category,
			store_entity_type="category",
		)["name"]

	def test_a_category_goes_after_the_one_above_it_and_under_it(self):
		top = self.category_change(self.top, "Tools")
		drills = self.category_change(self.drills, "Drills", parent=self.top)
		self.assertEqual(held_reason(drills), HELD_WAITS_FOR)
		self.assertEqual(process_change(top, commit=False), "sent")
		top_number = frappe.db.get_value(CHANGE, top, "external_reference")
		self.assertEqual(reference_of(self.store.name, "PIM Category", self.top, "category"), top_number)
		self.assertEqual(self.shop.categories[int(top_number)]["parent"], 0)
		self.assertIsNone(held_reason(drills))
		self.assertEqual(process_change(drills, commit=False), "sent")
		number = frappe.db.get_value(CHANGE, drills, "external_reference")
		self.assertEqual(self.shop.categories[int(number)]["parent"], int(top_number))
		self.assertIn(f"under number {top_number}", self.attempt(drills).error_message)

	def test_a_category_the_store_has_under_the_same_name_is_not_made_twice(self):
		self.shop.categories[90] = {"id": 90, "name": "Tools", "parent": 0}
		name = self.category_change(self.top, "Tools")
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "already_at_store")
		self.assertIn("The Map", frappe.db.get_value(CHANGE, name, "last_error"))
		self.assertEqual(self.shop.writes, [])

	def test_a_category_the_pim_has_a_number_for_is_never_changed(self):
		make_mapping(self.store.name, "PIM Category", self.top, "91", entity_type="category")
		name = self.category_change(self.top, "Tools")
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.shop.writes, [])
		self.assertIn("left as it is", self.attempt(name).error_message)


class TestSendToTheStore(PIMTestCase):
	"""The button on a store plan: what goes on the list, and what does not."""

	# The plan tests' helpers, without their tests: an approved product with a store plan.
	_catalogue = test_woocommerce.TestWooCommerceProvider._catalogue
	_approved = test_woocommerce.TestWooCommerceProvider._approved
	_approve = test_woocommerce.TestWooCommerceProvider._approve
	_act = test_woocommerce.TestWooCommerceProvider._act
	_profile = test_woocommerce.TestWooCommerceProvider._profile

	def ready(self, code):
		built = self._approved(code, title=f"{code.upper()} Pump")
		profile = self._profile(built, "Simple", [built["listing"].name])
		category = frappe.db.get_value("PIM Category", {"category_code": f"{code}_pumps"}, "name")
		make_mapping(
			built["instance"].name, "PIM Category", category, "15", entity_type="category", locale="en-GH"
		)
		for role, number in (("primary_image", "88"), ("alternate_image", "89")):
			asset = frappe.db.get_value(
				"PIM Product Media", {"product_model": built["model"].name, "media_role": role}, "media_asset"
			)
			make_mapping(
				built["instance"].name, "PIM Media Asset", asset, number, entity_type="media", locale="en-GH"
			)
		return built, profile

	def test_a_ready_product_goes_on_the_list_once_and_waits_for_the_store(self):
		built, profile = self.ready("sendpump")
		frappe.set_user(built["manager"].name)
		self.addCleanup(frappe.set_user, "Administrator")
		first = send_to_store(profile.name)
		self.assertEqual((first["listed"], first["already"]), (1, 0))
		change = frappe.get_doc(CHANGE, first["changes"][0])
		self.assertEqual(change.operation, PRODUCT)
		self.assertEqual((change.subject_doctype, change.subject_name), (MODEL, built["model"].name))
		self.assertEqual(change.store_entity_type, "product")
		document = json.loads(change.payload)["document"]
		self.assertEqual((document["status"], document["catalog_visibility"]), ("draft", "hidden"))
		self.assertEqual(document["categories"], [{"id": 15}])
		self.assertTrue(change.held_for, "a store with no WooCommerce sender or connection holds it")
		again = send_to_store(profile.name)
		self.assertEqual((again["listed"], again["already"]), (0, 1))

	def test_private_pictures_the_store_lacks_do_not_stop_a_product(self):
		built = self._approved("sendpics", title="SENDPICS Pump")
		profile = self._profile(built, "Simple", [built["listing"].name])
		category = frappe.db.get_value("PIM Category", {"category_code": "sendpics_pumps"}, "name")
		make_mapping(
			built["instance"].name, "PIM Category", category, "15", entity_type="category", locale="en-GH"
		)
		change = frappe.get_doc(CHANGE, send_to_store(profile.name)["changes"][0])
		images = json.loads(change.payload)["document"]["images"]
		self.assertEqual([image["position"] for image in images], [0, 1])
		self.assertTrue(all(image.get("pim_media_asset") for image in images))
		self.assertTrue(all("src" not in image for image in images))

	def test_a_product_matched_to_its_listing_keeps_its_number_there(self):
		built, profile = self.ready("sendlisted")
		make_mapping(
			built["instance"].name, "PIM Listing", built["listing"].name, "77", entity_type="product"
		)
		change = frappe.get_doc(CHANGE, send_to_store(profile.name)["changes"][0])
		self.assertEqual(
			(change.subject_doctype, change.subject_name), ("PIM Listing", built["listing"].name)
		)

	def test_missing_categories_go_on_the_list_parents_first(self):
		built = self._catalogue("sendcats", "SENDCATS Pump")
		top = make_category("sendcats_water", "Water", is_group=1).name
		pumps = frappe.get_doc("PIM Category", {"category_code": "sendcats_pumps"})
		pumps.parent_pim_category = top
		pumps.save()
		built["model"] = self._approve(built["model"], built["editor"], built["reviewer"], built["manager"])
		built["listing"] = self._approve(
			built["listing"], built["editor"], built["reviewer"], built["manager"]
		)
		prepare_publication_snapshot(built["listing"].name)
		profile = self._profile(built, "Simple", [built["listing"].name])
		with self.assertRaises(frappe.ValidationError) as caught:
			send_to_store(profile.name)
		self.assertIn("Send missing categories first", str(caught.exception))
		answer = send_missing_categories(profile.name)
		self.assertEqual(answer["listed"], 2)
		first, second = (frappe.get_doc(CHANGE, name) for name in answer["changes"])
		self.assertEqual((first.subject_name, first.operation), (top, CATEGORY))
		self.assertEqual(second.subject_name, pumps.name)
		self.assertEqual(json.loads(second.payload)["waits_for"]["name"], top)
		self.assertNotIn("waits_for", json.loads(first.payload))
		self.assertEqual(send_missing_categories(profile.name)["already"], 2)

	def test_a_product_not_ready_is_refused_with_the_reasons(self):
		built = self._approved("sendblocked", title="Blocked Pump")
		profile = self._profile(built, "Simple", [built["listing"].name])
		with self.assertRaises(frappe.ValidationError) as caught:
			send_to_store(profile.name)
		self.assertIn("cannot be sent yet", str(caught.exception))
		self.assertEqual(frappe.db.count(CHANGE, {"external_instance": built["instance"].name}), 0)

	def test_only_a_manager_may_send(self):
		built, profile = self.ready("sendeditor")
		frappe.set_user(built["editor"].name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			send_to_store(profile.name)

	def test_end_to_end_with_the_real_sender_against_a_stand_in_store(self):
		built, profile = self.ready("sendlive")
		instance = built["instance"].name
		frappe.db.set_value(
			"PIM External Instance",
			instance,
			{"outbound_mode": "Live", "base_url": "https://shop.example.com/"},
		)
		frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": instance,
				"consumer_key": KEY,
				"consumer_secret": SECRET,
				"key_access": "Read and Write",
				"sending_allowed": 1,
			}
		).insert(ignore_permissions=True)
		shop = StandInStore()
		code = frappe.db.get_value(
			"PIM External System",
			frappe.db.get_value("PIM External Instance", instance, "external_system"),
			"system_code",
		)
		for target, stand_in in ((GET, shop.get), (WRITE, shop.request), (SENDERS, None)):
			patcher = (
				patch(SENDERS, return_value={code: REAL_SENDER})
				if target == SENDERS
				else patch(target, side_effect=stand_in)
			)
			patcher.start()
			self.addCleanup(patcher.stop)
		name = send_to_store(profile.name)["changes"][0]
		self.assertEqual(process_change(name, commit=False), "sent")
		((method, path, body),) = shop.writes
		self.assertEqual(
			(method, path, body["status"], body["name"]), ("POST", "products", "draft", "SENDLIVE Pump")
		)
		self.assertEqual(body["images"][0]["id"], 88)
		number = frappe.db.get_value(CHANGE, name, "external_reference")
		self.assertEqual(reference_of(instance, MODEL, built["model"].name, "product"), number)
