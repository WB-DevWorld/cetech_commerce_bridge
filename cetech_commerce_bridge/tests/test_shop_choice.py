# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Each shop shows what the PIM chose for it (PIM D42): shared, its own choice, or left as it is."""

from unittest.mock import patch

import frappe
from cetech_pim.publication.snapshots import prepare_publication_snapshot
from cetech_pim.services import shop_media
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_media_asset, make_product_media, make_surface

from cetech_commerce_bridge.medusa.products import BY_CHANNEL, DOCUMENTS, PICTURES, VIDEOS, queue_products
from cetech_commerce_bridge.picture_store import copies, items
from cetech_commerce_bridge.picture_store.client import SETTINGS
from cetech_commerce_bridge.tests.test_medusa_products import MATLAO, NEXTJS, ProductCase
from cetech_commerce_bridge.tests.test_picture_store import PUBLIC, WithStore, photo, switch_on
from cetech_commerce_bridge.tests.test_sales_channel import APP, WEB, sales_channel
from cetech_commerce_bridge.woocommerce.publishing import _with_private_pictures, _with_shared_files
from cetech_commerce_bridge.woocommerce.transform import _pictures_field

KEPT = {"media_choice": {"pictures": "kept", "videos_and_documents": "kept"}}
VIDEO = "https://video.example/one"


class TestWooCommerce(PIMTestCase):
	def test_a_shop_that_keeps_its_pictures_is_told_nothing_about_them(self):
		media = [{"image": {"id": 5}, "asset_code": "a"}]
		self.assertEqual(_pictures_field({}, media), {"images": [{"id": 5}]})
		self.assertEqual(_pictures_field({"media_choice": {"pictures": "own"}}, []), {"images": []})
		self.assertEqual(_pictures_field(KEPT, []), {})
		plan = {"media_dependencies": [], "simple_product": {"document": {"name": "Pump"}}}
		self.assertEqual(_with_private_pictures(plan)["simple_product"]["document"], {"name": "Pump"})

	def test_and_the_same_for_its_documents(self):
		def named(payload):
			plan = {"simple_product": {"document": {}, "listing": "L"}}
			with patch(
				"cetech_commerce_bridge.woocommerce.publishing.latest_snapshot",
				return_value=frappe._dict(canonical_payload=frappe.as_json(payload)),
			):
				_with_shared_files(plan)
			return plan["simple_product"]["document"]

		self.assertEqual(named({"media": []}), {"pim_documents": []})
		self.assertEqual(named({"media": [], **KEPT}), {})


class TestMedusa(WithStore, ProductCase):
	def setUp(self):
		super().setUp()
		self.stand_in()
		switch_on(enabled=0)
		self.app = make_surface(
			"shopchoice_app", "Matlao app", self.store.name, audiences=["retail"], surface_kind="Marketplace"
		)
		self.lines = [
			{
				"medusa_sales_channel": MATLAO,
				"sales_channel": sales_channel(APP),
				"sales_surface": self.app.name,
			},
			{"medusa_sales_channel": NEXTJS, "sales_channel": sales_channel(WEB)},
		]

	def with_side_picture(self, code):
		"""An approved product with a main picture, one from the side that comes first by its order, and
		a video."""
		real = frappe.get_doc

		def before_approval(model):
			for role, kind, address in (
				("alternate_image", "Image", f"https://p.example/{code}-side.jpg"),
				("video", "Video", VIDEO),
			):
				asset = make_media_asset(
					f"{code}_{kind.lower()}2", "Side", kind, source_type="External URL", external_url=address
				)
				make_product_media(model.name, asset.name, role)

		approve = self.approve

		def approve_with_pictures(doc):
			if doc.doctype == "PIM Product Model":
				before_approval(doc)
				doc = real(doc.doctype, doc.name)
			return approve(doc)

		with patch.object(self, "approve", approve_with_pictures):
			model, listings = self.product(code, f"Pump {code}")
		return model, listings[0]

	def sent(self):
		return frappe.parse_json(self.changes()[-1].payload)["product"]

	def queue(self):
		return queue_products(self.store.name, commit=False)

	def test_the_main_picture_is_the_first_whatever_the_order_in_the_pim(self):
		self.with_side_picture("sc_first")
		self.connect_products()
		with patch(
			"cetech_commerce_bridge.medusa.products.get_url", lambda path: f"https://erp.example{path}"
		):
			self.queue()
		product = self.sent()
		self.assertIn("sc_first", product["thumbnail"])
		self.assertTrue(product["thumbnail"].startswith("https://erp.example/files/"))
		self.assertTrue(product["images"][1]["url"].endswith("-side.jpg"))

	def test_a_storefront_with_its_own_choice_gets_it_beside_the_shared_ones(self):
		model, _listing = self.with_side_picture("sc_own")
		self.connect_products(medusa_channels=self.lines)
		self.queue()
		self.assertNotIn(BY_CHANNEL, self.sent()["metadata"])
		side = frappe.db.get_value(
			"PIM Product Media", {"product_model": model.name, "media_role": "alternate_image"}
		)
		shop_media.choose(model.name, self.app.name, pictures=shop_media.OWN)
		shop_media.choose(model.name, self.app.name, chosen=frappe.as_json([side]))
		self.queue()
		product = self.sent()
		self.assertEqual(
			product["metadata"][BY_CHANNEL],
			{MATLAO: {PICTURES: [{"url": "https://p.example/sc_own-side.jpg"}]}},
		)
		self.assertEqual(product["metadata"][VIDEOS][0]["url"], VIDEO)
		shop_media.choose(model.name, self.app.name, videos_and_documents=shop_media.OWN)
		shop_media.choose(model.name, self.app.name, chosen=frappe.as_json([side]))
		self.queue()
		mine = self.sent()["metadata"][BY_CHANNEL][MATLAO]
		self.assertEqual((mine[DOCUMENTS], mine[VIDEOS]), ([], []))
		shop_media.choose(
			model.name, self.app.name, pictures=shop_media.SHARED, videos_and_documents=shop_media.SHARED
		)
		self.queue()
		self.assertEqual(self.sent()["metadata"][BY_CHANNEL], {}, "the storefront's own list is taken back")

	def test_pictures_kept_at_medusa_are_not_mentioned(self):
		model, listing = self.with_side_picture("sc_kept")
		self.connect_products()
		self.queue()
		self.assertIn("images", self.sent())
		surface = frappe.db.get_value("PIM Listing", listing.name, "sales_surface")
		shop_media.choose(model.name, surface, pictures=shop_media.KEPT, videos_and_documents=shop_media.KEPT)
		prepare_publication_snapshot(listing.name)
		self.queue()
		product = self.sent()
		self.assertNotIn("images", product)
		self.assertNotIn("thumbnail", product)
		self.assertNotIn(VIDEOS, product["metadata"])


class TestItems(WithStore, ProductCase):
	def setUp(self):
		super().setUp()
		self.stand_in()
		switch_on()
		frappe.db.set_single_value(SETTINGS, "show_on_items", 1)

	def shown(self, item):
		return frappe.db.get_value("Item", item, "image")

	def test_an_item_shows_the_main_picture_and_an_uploaded_one_stays(self):
		from cetech_pim.tests.factories import make_private_file as real

		def photo_file(name, content=None, **values):
			return real(name.replace(".png", ".jpg"), content=photo(900, 900), **values)

		with patch("cetech_commerce_bridge.tests.test_medusa_products.make_private_file", photo_file):
			model, _listings = self.product("sc_item", "Pump", public=False)
		asset = frappe.db.get_value(
			"PIM Product Media", {"product_model": model.name, "media_role": "primary_image"}, "media_asset"
		)
		row = frappe.db.get_value(
			"PIM Media Asset", asset, ["asset_code", "file", "content_hash"], as_dict=True
		)
		copies.copy_of({**row, "asset_kind": "Image"})
		items.show_main_pictures(commit=False)
		self.assertFalse(self.shown("SC_ITEM"), "its copy is not there yet")
		copies.copy_waiting(commit=False)
		items.show_main_pictures(commit=False)
		self.assertTrue(self.shown("SC_ITEM").startswith(PUBLIC))
		self.assertEqual(items.show_main_pictures(commit=False), 0)
		frappe.db.set_value("Item", "SC_ITEM", "image", "/files/by-hand.jpg")
		items.show_main_pictures(commit=False)
		self.assertEqual(self.shown("SC_ITEM"), "/files/by-hand.jpg")
		frappe.db.set_value("Item", "SC_ITEM", "image", "")
		frappe.db.set_single_value(SETTINGS, "show_on_items", 0)
		self.assertEqual(items.show_main_pictures(commit=False), 0)
