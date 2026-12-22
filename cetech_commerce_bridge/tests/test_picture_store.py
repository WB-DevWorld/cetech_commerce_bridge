# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The public picture store: sizes, signing, copying, and what Medusa, Google and WooCommerce get."""

import io
import json
from unittest.mock import patch

import frappe
import requests
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_media_asset, make_private_file, make_user
from PIL import Image

from cetech_commerce_bridge.google_feed.feed import pictures_of
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.picture_store import copies
from cetech_commerce_bridge.picture_store.client import SETTINGS, PictureStoreClient, signed_headers
from cetech_commerce_bridge.tests.test_medusa_products import ProductCase
from cetech_commerce_bridge.woocommerce.sender import _with_picture_links

ENDPOINT = "https://account.storage.example.com"
PUBLIC = "https://media.example.com"
SECRET = "not-a-real-secret"


class Answer:
	def __init__(self, status_code, content=b""):
		self.status_code = status_code
		self.content = content


class StandInStore:
	"""Keeps what is put, and hands it out at the public address."""

	def __init__(self):
		self.files = {}
		self.kinds = {}
		self.answer = None

	def put(self, url, data=None, headers=None, **_kwargs):
		if isinstance(self.answer, Exception):
			raise self.answer
		if self.answer:
			return Answer(self.answer)
		key = url.removeprefix(f"{ENDPOINT}/pictures/")
		self.files[key] = data
		self.kinds[key] = headers
		return Answer(200)

	def get(self, url, **_kwargs):
		key = url.removeprefix(f"{PUBLIC}/")
		return Answer(200, self.files[key]) if key in self.files else Answer(404)


def photo(width, height, kind="JPEG", mode="RGB", colour=(200, 30, 30), **options):
	out = io.BytesIO()
	Image.new(mode, (width, height), colour).save(out, kind, **options)
	return out.getvalue()


def switch_on(enabled=1):
	settings = frappe.get_single(SETTINGS)
	settings.update(
		{
			"enabled": enabled,
			"endpoint": ENDPOINT,
			"bucket": "pictures",
			"public_address": PUBLIC,
			"access_key_id": "KEYID",
			"secret_access_key": SECRET,
		}
	)
	settings.save(ignore_permissions=True)


class WithStore:
	"""Mixed into a test case: a store that stands in, and rounds run by hand."""

	def stand_in(self):
		self.store_files = StandInStore()
		for target, effect in (
			("client.requests.put", self.store_files.put),
			("client.requests.get", self.store_files.get),
			("copies.start_round", lambda: None),
			("copies._tell_the_stores", lambda: None),
		):
			patcher = patch(f"cetech_commerce_bridge.picture_store.{target}", side_effect=effect)
			patcher.start()
			self.addCleanup(patcher.stop)

	def media(self, code, content=None, private=1, ending="jpg"):
		file = make_private_file(f"{code}.{ending}", content=content or photo(3000, 1500), is_private=private)
		asset = make_media_asset(code, "Yellow Pump, 2\u2033", file=file.name)
		return frappe._dict(
			asset_code=asset.asset_code,
			asset_kind="Image",
			source_type="Frappe File",
			file=file.name,
			content_hash=frappe.db.get_value("File", file.name, "content_hash"),
			media_role="primary_image",
			asset=asset.name,
		)


class TestTheSignature(PIMTestCase):
	def test_it_is_the_one_amazon_publishes_for_its_example(self):
		"""AWS, "Signature Calculations for the Authorization Header", the GET Object example.

		The key's id is no part of the signature, so it stands as a placeholder here."""
		headers = signed_headers(
			"GET",
			"/test.txt",
			{"host": "examplebucket.s3.amazonaws.com", "range": "bytes=0-9"},
			b"",
			"KEYID",
			"wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
			"us-east-1",
			"20130524T000000Z",
		)
		self.assertTrue(
			headers["authorization"].endswith(
				"Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
			),
			headers["authorization"],
		)


class TestTheSizes(PIMTestCase):
	def sizes(self, content):
		return [(file.ending, file.width, file.height) for file in copies.renditions(content)]

	def test_a_large_photo_gives_one_jpeg_and_three_sizes_for_pages(self):
		self.assertEqual(
			self.sizes(photo(4000, 3000)),
			[("jpg", 2048, 1536), ("webp", 400, 300), ("webp", 800, 600), ("webp", 1600, 1200)],
		)

	def test_a_small_photo_is_never_enlarged(self):
		self.assertEqual(self.sizes(photo(300, 200)), [("jpg", 300, 200), ("webp", 300, 200)])
		self.assertEqual(
			self.sizes(photo(900, 900)),
			[("jpg", 900, 900), ("webp", 400, 400), ("webp", 800, 800), ("webp", 900, 900)],
		)

	def test_a_phone_photo_lying_on_its_side_is_turned_and_tells_nothing_of_the_phone(self):
		exif = Image.Exif()
		exif[0x0112] = 6
		exif[0x010F] = "PhoneMaker"
		files = copies.renditions(photo(1000, 500, exif=exif))
		self.assertEqual((files[0].width, files[0].height), (500, 1000))
		for file in files:
			self.assertNotIn(b"PhoneMaker", file.content)

	def test_a_clear_background_becomes_white(self):
		for file in copies.renditions(photo(500, 500, "PNG", "RGBA", (0, 0, 0, 0))):
			shown = Image.open(io.BytesIO(file.content)).convert("RGB").getpixel((10, 10))
			self.assertTrue(all(part >= 250 for part in shown), shown)

	def test_the_file_name_is_the_title_in_plain_letters(self):
		self.assertEqual(copies.file_stem("Yellow Pump, 2″ (Été)"), "yellow-pump-2-ete")
		self.assertEqual(copies.file_stem("″"), "picture")


class TestCopying(WithStore, PIMTestCase):
	def setUp(self):
		super().setUp()
		self.stand_in()

	def test_while_it_is_off_nothing_is_asked_kept_or_sent(self):
		switch_on(enabled=0)
		media = self.media("ps_off")
		self.assertIsNone(copies.copy_of(media))
		self.assertIsNone(copies.ready_jpeg(media.asset))
		self.assertEqual(copies.copy_waiting(commit=False), 0)
		self.assertFalse(frappe.db.exists(copies.COPY, {"media_asset": media.asset}))
		self.assertEqual(self.store_files.files, {})

	def test_a_picture_is_copied_once_and_its_addresses_last(self):
		switch_on()
		media = self.media("ps_once")
		self.assertEqual(copies.copy_of(media).state, copies.WAITING)
		self.assertEqual(copies.copy_of(media).state, copies.WAITING)
		self.assertEqual(copies.copy_waiting(commit=False), 1)
		found = copies.copy_of(media)
		self.assertEqual(found.state, copies.READY)
		self.assertRegex(found.jpeg, rf"^{PUBLIC}/p1/[0-9a-f]{{20}}/yellow-pump-2-2048\.jpg$")
		self.assertEqual([size["width"] for size in found.sizes], [400, 800, 1600])
		self.assertEqual(copies.ready_jpeg(media.asset), found.jpeg)
		self.assertEqual(len(self.store_files.files), 4)
		for headers in self.store_files.kinds.values():
			self.assertEqual(headers["cache-control"], "public, max-age=31536000, immutable")
			self.assertNotIn(SECRET, json.dumps(headers))
		self.assertEqual(copies.copy_waiting(commit=False), 0)

	def test_a_replaced_file_is_another_picture_and_the_old_one_is_not_copied(self):
		switch_on()
		media = self.media("ps_replaced")
		copies.copy_of(media)
		other = make_private_file("ps_other.jpg", content=photo(600, 600), is_private=1)
		frappe.db.set_value("PIM Media Asset", media.asset, "file", other.name)
		self.assertEqual(copies.copy_waiting(commit=False), 0)
		self.assertEqual(copies.copy_of(media).state, copies.FAILED)
		self.assertIsNone(copies.ready_jpeg(media.asset))
		self.assertEqual(self.store_files.files, {})

	def test_a_file_changed_since_the_approval_is_never_made_public(self):
		switch_on()
		media = self.media("ps_changed")
		media.content_hash = "0" * 32
		copies.copy_of(media)
		copies.copy_waiting(commit=False)
		row = frappe.get_doc(copies.COPY, {"media_asset": media.asset})
		self.assertEqual(row.state, copies.FAILED)
		self.assertIn("changed after", row.problem)
		self.assertEqual(self.store_files.files, {})

	def test_a_broken_picture_fails_after_five_tries_and_can_be_tried_again(self):
		switch_on()
		media = self.media("ps_broken", content=b"not a picture", ending="png")
		copies.copy_of(media)
		for _round in range(4):
			copies.copy_waiting(commit=False)
			self.assertEqual(copies.copy_of(media).state, copies.WAITING)
		copies.copy_waiting(commit=False)
		self.assertEqual(copies.copy_of(media).state, copies.FAILED)
		name = frappe.db.get_value(copies.COPY, {"media_asset": media.asset})
		frappe.set_user(make_user("pictures.editor@example.com", "PIM Editor").name)
		try:
			self.assertRaises(frappe.PermissionError, copies.try_again, name)
		finally:
			frappe.set_user("Administrator")
		copies.try_again(name)
		self.assertEqual(copies.copy_of(media).state, copies.WAITING)

	def test_trouble_with_the_store_uses_up_no_try_and_is_shown_without_the_key(self):
		switch_on()
		media = self.media("ps_trouble")
		copies.copy_of(media)
		for answer, words in (
			(403, "did not accept the key"),
			(404, "no bucket"),
			(503, "busy"),
			(requests.ConnectionError(SECRET), "could not be reached"),
		):
			self.store_files.answer = answer
			self.assertEqual(copies.copy_waiting(commit=False), 0)
			problem = frappe.db.get_single_value(SETTINGS, "last_problem")
			self.assertIn(words, problem)
			self.assertNotIn(SECRET, problem)
		row = frappe.get_doc(copies.COPY, {"media_asset": media.asset})
		self.assertEqual((row.state, row.tries), (copies.WAITING, 0))
		self.store_files.answer = None
		self.assertEqual(copies.copy_waiting(commit=False), 1)
		self.assertFalse(frappe.db.get_single_value(SETTINGS, "last_problem"))

	def test_one_file_the_store_refuses_does_not_hold_up_the_others(self):
		switch_on()
		first, second = self.media("ps_refused"), self.media("ps_taken", content=photo(500, 500))
		copies.copy_of(first)
		copies.copy_of(second)
		put = self.store_files.put
		with patch(
			"cetech_commerce_bridge.picture_store.client.requests.put",
			side_effect=lambda url, **kwargs: Answer(400) if "2048" in url else put(url, **kwargs),
		):
			self.assertEqual(copies.copy_waiting(commit=False), 1)
		self.assertEqual(copies.copy_of(first).state, copies.WAITING)
		self.assertEqual(copies.copy_of(second).state, copies.READY)


class TestTheSettings(WithStore, PIMTestCase):
	def setUp(self):
		super().setUp()
		self.stand_in()

	def test_it_is_not_switched_on_half_filled_in_or_with_a_wrong_address(self):
		settings = frappe.get_single(SETTINGS)
		settings.update({"enabled": 1, "endpoint": ENDPOINT, "bucket": "", "public_address": PUBLIC})
		self.assertRaises(frappe.ValidationError, settings.save)
		for field, value in (
			("endpoint", "http://account.storage.example.com"),
			("endpoint", f"{ENDPOINT}/pictures"),
			("public_address", "media.example.com"),
			("bucket", "My Pictures"),
		):
			settings = frappe.get_single(SETTINGS)
			settings.update({"enabled": 0, field: value})
			self.assertRaises(frappe.ValidationError, settings.save)

	def test_the_test_button_stores_a_file_and_reads_it_back(self):
		switch_on(enabled=0)
		self.assertTrue(copies.test_picture_store()["ok"])
		self.store_files.get = None
		with patch(
			"cetech_commerce_bridge.picture_store.client.requests.get",
			side_effect=lambda *a, **k: Answer(404),
		):
			answer = copies.test_picture_store()
		self.assertFalse(answer["ok"])
		self.assertIn("404", answer["message"])
		frappe.set_user(make_user("pictures.manager@example.com", "PIM Manager").name)
		try:
			self.assertRaises(frappe.PermissionError, copies.test_picture_store)
		finally:
			frappe.set_user("Administrator")

	def test_the_client_puts_only_names_of_its_own_making(self):
		switch_on()
		client = PictureStoreClient()
		for key in ("../x.jpg", "p1/a.php", "P1/a.jpg", "p1/a b.jpg", "p1//a.jpg"):
			self.assertRaises(ValueError, client.put, key, b"", "image/jpeg")


class TestGoogleAndWooCommerce(WithStore, PIMTestCase):
	def setUp(self):
		super().setUp()
		self.stand_in()

	def test_google_gets_the_jpeg_and_is_told_to_wait_for_it(self):
		switch_on()
		media = self.media("ps_google")
		first = pictures_of({"media": [media]})
		self.assertIsNone(first["main_picture"])
		self.assertIn("being copied", first["picture_missing"])
		copies.copy_waiting(commit=False)
		self.assertEqual(pictures_of({"media": [media]})["main_picture"], copies.ready_jpeg(media.asset))

	def test_woocommerce_fetches_the_copy_when_there_is_one(self):
		media = self.media("ps_woo")
		document = {"images": [{"pim_media_asset": media.asset, "position": 0}]}
		self.assertIn("/bridge-picture/", _with_picture_links(document)[0]["images"][0]["src"])
		switch_on()
		copies.copy_of(media)
		self.assertIn("/bridge-picture/", _with_picture_links(document)[0]["images"][0]["src"])
		copies.copy_waiting(commit=False)
		sent, pictures = _with_picture_links(document)
		self.assertEqual(sent["images"][0]["src"], copies.ready_jpeg(media.asset))
		self.assertEqual(pictures, [(0, media.asset)])


class TestMedusa(WithStore, ProductCase):
	def setUp(self):
		super().setUp()
		self.stand_in()

	def with_photo(self, code):
		"""An approved product whose one picture is a real, private photo."""
		real = make_private_file

		def photo_file(name, content=None, **values):
			return real(name.replace(".png", ".jpg"), content=photo(2000, 1000), **values)

		with patch("cetech_commerce_bridge.tests.test_medusa_products.make_private_file", photo_file):
			return self.product(code, f"Pump {code}", public=False)

	def sent_product(self):
		return frappe.parse_json(self.changes()[-1].payload)["product"]

	def test_a_product_waits_for_its_pictures_then_goes_with_them(self):
		switch_on()
		self.with_photo("psmedusa_wait")
		self.connect_products()
		counts = queue_products(self.store.name, commit=False)
		self.assertEqual((counts.waiting_pictures, counts.listed), (1, 0))
		copies.copy_waiting(commit=False)
		counts = queue_products(self.store.name, commit=False)
		self.assertEqual((counts.waiting_pictures, counts.listed), (0, 1))
		product = self.sent_product()
		self.assertRegex(product["thumbnail"], rf"^{PUBLIC}/.*-1600\.webp$")
		self.assertEqual(product["images"], [{"url": product["thumbnail"]}])
		picture = product["metadata"]["cetech_pictures"][0]
		self.assertEqual(picture["url"], product["thumbnail"])
		self.assertEqual([size["width"] for size in picture["sizes"]], [400, 800, 1600])
		self.assertTrue(picture["jpeg"].endswith("-2000.jpg"))
		self.assertEqual(queue_products(self.store.name, commit=False).unchanged, 1)

	def test_after_an_hour_it_goes_and_says_nothing_about_pictures(self):
		switch_on()
		self.with_photo("psmedusa_late")
		self.connect_products()
		queue_products(self.store.name, commit=False)
		frappe.db.sql(f"update `tab{copies.COPY}` set creation = creation - interval 2 hour")
		self.assertEqual(queue_products(self.store.name, commit=False).listed, 1)
		product = self.sent_product()
		self.assertNotIn("images", product)
		self.assertNotIn("thumbnail", product)

	def test_while_the_store_is_off_a_product_goes_as_before(self):
		switch_on(enabled=0)
		self.with_photo("psmedusa_off")
		self.connect_products()
		counts = queue_products(self.store.name, commit=False)
		self.assertEqual((counts.listed, counts.private_pictures, counts.waiting_pictures), (1, 1, 0))
		product = self.sent_product()
		self.assertEqual((product["images"], product["thumbnail"]), ([], None))
		self.assertNotIn("cetech_pictures", product["metadata"])
