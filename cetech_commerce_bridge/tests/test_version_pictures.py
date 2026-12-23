# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Choosing a colour in a shop shows that colour's pictures (PIM D43)."""

import json
from unittest.mock import patch

import frappe
from cetech_pim.services import version_pictures as marks
from cetech_pim.tests.factories import make_mapping, make_media_asset, make_private_file, make_product_media

from cetech_commerce_bridge.google_feed.feed import pictures_of
from cetech_commerce_bridge.medusa.product_sender import VERSION_PICTURES
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.picture_store import copies, items
from cetech_commerce_bridge.picture_store.client import SETTINGS
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests.test_medusa_products import ProductCase
from cetech_commerce_bridge.tests.test_picture_store import WithStore, photo, switch_on
from cetech_commerce_bridge.tests.test_sender import MODEL, SKU, VARIATION, SenderCase
from cetech_commerce_bridge.woocommerce.publishing import _with_private_pictures


class MarkedPaint(ProductCase):
	def marked(self, code, **values):
		"""Paint in red and blue: a main picture, and one of the red tin. Marked before it is approved."""

		def place(model, *_args, **_kwargs):
			file = make_private_file(f"{code}_red.jpg", content=photo(900, 700), is_private=0)
			asset = make_media_asset(f"{code}_red", "Red tin", file=file.name)
			self.red_picture = make_product_media(model, asset.name, "alternate_image", sort_order=10).name
			self.red_asset = asset

		from cetech_commerce_bridge.tests import test_medusa_products as base

		real = base.make_localized_content

		def content(model, **words):
			place(model)
			return real(model, **words)

		approve = self.approve

		def approve_marked(doc):
			if doc.doctype == "PIM Product Model" and doc.editorial_state == "Draft":
				marks.mark(
					self.red_picture, json.dumps([{"attribute": self.colour.name, "key": self.red.name}])
				)
				doc = frappe.get_doc(doc.doctype, doc.name)
			approve(doc)

		with (
			patch.object(base, "make_localized_content", content),
			patch.object(self, "approve", approve_marked),
		):
			return self.product(code, "Paint", colours=[self.red, self.blue], **values)


class TestMedusa(MarkedPaint):
	def test_each_variant_has_the_picture_of_its_colour(self):
		self.marked("vp_paint")
		connection = self.connect_products()
		queue_products(connection, commit=False)
		self.send_all()
		[made] = self.medusa.catalogue
		by_colour = {row["options"]["Colour"]: row for row in made["variants"]}
		self.assertEqual(len(made["images"]), 2)
		self.assertIn("vp_paint_red", by_colour["Red"]["thumbnail"])
		self.assertEqual(by_colour["Red"]["metadata"][VERSION_PICTURES], [by_colour["Red"]["thumbnail"]])
		self.assertIsNone(by_colour["Blue"].get("thumbnail"))
		self.assertEqual(by_colour["Blue"]["metadata"][VERSION_PICTURES], [])
		for _method, path, _params, body, _auth in self.medusa.product_writes():
			if path == "products":
				self.assertFalse(
					any("thumbnail" in row for row in body["variants"]), "Medusa refuses it there"
				)

	def test_nothing_is_said_while_no_picture_is_marked(self):
		self.product("vp_plain", "Paint", colours=[self.red, self.blue])
		queue_products(self.connect_products(), commit=False)
		self.send_all()
		[made] = self.medusa.catalogue
		self.assertFalse(any("thumbnail" in row for row in made["variants"]))
		self.assertFalse(any(VERSION_PICTURES in row["metadata"] for row in made["variants"]))


class TestItems(WithStore, MarkedPaint):
	def test_each_item_shows_its_own_colour(self):
		self.stand_in()
		switch_on()
		frappe.db.set_single_value(SETTINGS, "show_on_items", 1)
		self.marked("vp_item")
		row = frappe.db.get_value(
			"PIM Media Asset", self.red_asset.name, ["asset_code", "file", "content_hash"], as_dict=True
		)
		copies.copy_of({**row, "asset_kind": "Image"})
		copies.copy_waiting(commit=False)
		items.show_main_pictures(commit=False)
		self.assertEqual(
			frappe.db.get_value("Item", "VP_ITEM-RED", "image"), copies.current_copy(self.red_asset.name).url
		)
		self.assertNotEqual(
			frappe.db.get_value("Item", "VP_ITEM-BLUE", "image"),
			frappe.db.get_value("Item", "VP_ITEM-RED", "image"),
		)


class TestWooCommerce(SenderCase):
	def choice(self, codes):
		model = self.model()
		sku = self._sku(model)
		parent = self.shop.add(name="Main", type="variable")
		make_mapping(self.store.name, MODEL, model.name, str(parent), entity_type="product")
		return self.product_change(
			sku,
			document={"sku": "CT-1", "description": "Red", "status": "draft", "pim_version_pictures": codes},
			operation=VARIATION,
			business_key=f"variation:{SKU}:{sku}",
			subject_doctype=SKU,
			entity_type="variation",
			extra={"waits_for": {"doctype": MODEL, "name": model.name, "entity_type": "product"}},
		)

	def _sku(self, model):
		from cetech_pim.tests.factories import make_item, make_sku

		return make_sku(model.name, make_item("VP-WOO", item_name="Red").name, variant_label="Red").name

	def picture(self, code, number=None):
		asset = make_media_asset(
			code, code, source_type="External URL", external_url=f"https://p.example/{code}.jpg"
		)
		if number:
			make_mapping(self.store.name, "PIM Media Asset", asset.name, str(number), entity_type="media")
		return code

	def test_a_choice_shows_its_pictures_by_the_numbers_the_shop_has(self):
		self.connect()
		name = self.choice([self.picture("vp_w1", 71), self.picture("vp_w2", 72)])
		self.assertEqual(process_change(name, commit=False), "sent")
		_method, _path, body = self.shop.writes[-1]
		self.assertEqual((body["image"], body["gallery_image_ids"]), ({"id": 71}, [72]))
		self.assertNotIn("pim_version_pictures", body)

	def test_it_waits_for_a_picture_the_main_product_has_not_brought_yet(self):
		self.connect()
		name = self.choice([self.picture("vp_w3")])
		self.assertEqual(process_change(name, commit=False), "failed")
		self.assertEqual(self.shop.writes, [])
		self.assertEqual(self.attempt(name).error_code, "pictures_not_there")

	def test_a_choice_without_one_shows_the_main_product_s(self):
		self.connect()
		name = self.choice([])
		self.assertEqual(process_change(name, commit=False), "sent")
		body = self.shop.writes[-1][2]
		self.assertEqual((body["image"], body["gallery_image_ids"]), ({"id": 0}, []))

	def test_only_pictures_that_go_with_the_main_product_are_named(self):
		plan = {
			"media_dependencies": [
				{"asset_code": "a", "image": {"id": 5}},
				{"asset_code": "b", "image": None},
			],
			"variable_parent": {"document": {"images": []}},
			"variations": [
				{"pictures": ["b", "a"], "document": {"sku": "1"}},
				{"document": {"sku": "2"}},
			],
		}
		first, second = _with_private_pictures(plan)["variations"]
		self.assertEqual(first["document"], {"sku": "1", "pim_version_pictures": ["a"]})
		self.assertEqual(second["document"], {"sku": "2"})


class TestGoogle(ProductCase):
	def test_an_item_leads_with_its_own_colour_and_shows_no_other(self):
		def entry(code, role="alternate_image"):
			return {
				"asset_code": code,
				"asset_kind": "Image",
				"media_role": role,
				"source_type": "External URL",
				"external_url": f"https://p.example/{code}.jpg",
			}

		media = [entry("red"), entry("main", "primary_image"), entry("blue"), entry("side")]
		red = {"media": media, "variant": {"pictures": ["red"], "pictures_of_others": ["blue"]}}
		found = pictures_of(red)
		self.assertIn("red", found["main_picture"])
		self.assertEqual([url.split("/")[-1] for url in found["more_pictures"]], ["main.jpg", "side.jpg"])
		self.assertIn("main", pictures_of({"media": media})["main_picture"])
		media[0]["external_url"] = None
		self.assertIn("main", pictures_of(red)["main_picture"], "a picture Google cannot open does not lead")
		green = {"media": media, "variant": {"pictures": [], "pictures_of_others": ["red", "blue"]}}
		self.assertIn("main", pictures_of(green)["main_picture"])
