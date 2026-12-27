# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The public picture store: sizes, signing, copying, and what Medusa, Google and WooCommerce get."""

import datetime
import io
import json
import runpy
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

import frappe
import requests
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_item, make_media_asset, make_private_file, make_user
from frappe.utils import add_days, now_datetime
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from pypdf import PdfWriter

from cetech_commerce_bridge.google_feed.feed import pictures_of
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.picture_store import cleaning, copies, take_down
from cetech_commerce_bridge.picture_store.client import SETTINGS, PictureStoreClient, signed_headers
from cetech_commerce_bridge.picture_store.documents import documents_of
from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.store_ids import reference_of
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests.test_medusa_products import ProductCase
from cetech_commerce_bridge.tests.test_sender import GET, WRITE, SenderCase
from cetech_commerce_bridge.tests.test_sender import Answer as ShopAnswer
from cetech_commerce_bridge.woocommerce.picture_links import make_link, read_picture
from cetech_commerce_bridge.woocommerce.sender import _with_picture_links

ENDPOINT = "https://account.storage.example.com"
PUBLIC = "https://media.example.com"
SECRET = "not-a-real-secret"


class Answer:
	def __init__(self, status_code, content=b"", headers=None):
		self.status_code = status_code
		self.content = content
		self.headers = headers or {}

	def __enter__(self):
		return self

	def __exit__(self, *_exc):
		return False

	def iter_content(self, _size):
		yield self.content


class StandInStore:
	"""Keeps what is put, and hands it out at the public address."""

	def __init__(self):
		self.files = {}
		self.kinds = {}
		self.answer = None
		self.website = {}
		self.asked = []
		self.put_on = "2026-12-01T10:00:00.000Z"

	def request(self, method, url, data=None, headers=None, **kwargs):
		if not url.startswith(ENDPOINT):
			# A shop's stand-in: every client uses the one web library.
			return self.shop(method, url, headers=headers, **kwargs)
		if isinstance(self.answer, Exception):
			raise self.answer
		if self.answer:
			return Answer(self.answer)
		address, _mark, query = url.removeprefix(f"{ENDPOINT}/pictures").partition("?")
		key = address.lstrip("/")
		if query:
			return Answer(200, self.listing())
		if method == "PUT":
			self.files[key] = data
			self.kinds[key] = headers
			return Answer(200)
		if method == "DELETE":
			self.files.pop(key, None)
			return Answer(204)
		return Answer(200, self.files[key]) if key in self.files else Answer(404)

	def listing(self):
		rows = "".join(
			f"<Contents><Key>{key}</Key><LastModified>{self.put_on}</LastModified><Size>{len(content)}</Size></Contents>"
			for key, content in self.files.items()
		)
		return f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">{rows}</ListBucketResult>'.encode()

	def get(self, url, **_kwargs):
		"""The public address, and one website with pictures."""
		self.asked.append(url)
		if url in self.website:
			return Answer(*self.website[url])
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
		self.store_files.shop = requests.request
		for target, effect in (
			("client.requests.request", self.store_files.request),
			("client.requests.get", self.store_files.get),
			("copies.start_round", lambda: None),
			("copies._tell_the_stores", lambda: None),
		):
			patcher = patch(f"cetech_commerce_bridge.picture_store.{target}", side_effect=effect)
			patcher.start()
			self.addCleanup(patcher.stop)

	def keep_uncommitted(self):
		"""Taking a file down saves at once, which would end the test's own transaction."""
		patcher = patch("cetech_commerce_bridge.picture_store.take_down.frappe.db.commit")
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
			[("jpg", 2000, 1500), ("webp", 400, 300), ("webp", 800, 600), ("webp", 1600, 1200)],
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

	def test_the_mark_made_with_ai_stays_and_nothing_else_of_its_text_does(self):
		term = "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
		described = (
			'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
			'<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/"'
			' xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/"{}>'
			"<dc:creator>Private Person</dc:creator>{}</rdf:Description></rdf:RDF></x:xmpmeta>"
		)
		attribute = described.format(f' Iptc4xmpExt:DigitalSourceType="{term}"', "")
		element = described.format(
			"", f"<Iptc4xmpExt:DigitalSourceType>{term}</Iptc4xmpExt:DigitalSourceType>"
		)
		linked = described.format("", f'<Iptc4xmpExt:DigitalSourceType rdf:resource="{term}"/>')
		alone = described.format(" Iptc4xmpExt:DigitalSourceType='trainedAlgorithmicMedia'", "")
		in_png = PngInfo()
		in_png.add_itxt("XML:com.adobe.xmp", attribute, zip=True)
		# As it stands in a Content Credentials block: the key, the length of what follows, the address.
		signed = b"Private Person\x71digitalSourceType\x78\x45" + term.encode() + b"\x6bPrivate"
		block = b"\xff\xeb" + (len(signed) + 2).to_bytes(2, "big") + signed
		plain = photo(1000, 800)
		for content in (
			photo(1000, 800, xmp=attribute.encode()),
			photo(1000, 800, xmp=element.encode()),
			photo(1000, 800, xmp=alone.encode()),
			photo(1000, 800, xmp=attribute.replace(f'"{term}"', f"'{term}'").encode()),
			plain[:2] + block + plain[2:],
			photo(1000, 800, "WEBP", xmp=linked.encode()),
			photo(1000, 800, "PNG", mode="RGBA", colour=(9, 9, 9, 90), pnginfo=in_png),
		):
			for file in copies.renditions(content):
				kept = Image.open(io.BytesIO(file.content)).info["xmp"]
				self.assertIn(f"DigitalSourceType>{term}<".encode(), kept)
				self.assertNotIn(b"Private", file.content)
		other = described.format(' Iptc4xmpExt:DigitalSourceType="PrivatePerson"', "")
		for content in (photo(1000, 800, xmp=other.encode()), photo(1000, 800)):
			for file in copies.renditions(content):
				self.assertNotIn("xmp", Image.open(io.BytesIO(file.content)).info)
				self.assertNotIn(b"Private", file.content)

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
		self.assertRegex(found.url, rf"^{PUBLIC}/p1/[0-9a-f]{{20}}/yellow-pump-2-2000\.jpg$")
		self.assertEqual([size["width"] for size in found.sizes], [400, 800, 1600])
		self.assertEqual(copies.ready_jpeg(media.asset), found.url)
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
		put = self.store_files.request
		with patch(
			"cetech_commerce_bridge.picture_store.client.requests.request",
			side_effect=lambda method, url, **kwargs: (
				Answer(400) if "2000.jpg" in url else put(method, url, **kwargs)
			),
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
		self.assertEqual(picture["kind"], "primary_image")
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


def pdf():
	out = io.BytesIO()
	writer = PdfWriter()
	writer.add_blank_page(100, 100)
	writer.write(out)
	return out.getvalue()


SITE = "old.example.com"
LINK = f"https://{SITE}/wp-content/uploads/pump.jpg"


class TestOneFileOnce(WithStore, PIMTestCase):
	def setUp(self):
		super().setUp()
		self.stand_in()
		switch_on()
		settings = frappe.get_single(SETTINGS)
		settings.copy_from_sites = f"https://{SITE}/"
		settings.save(ignore_permissions=True)

	def linked(self, address=LINK):
		return frappe._dict(asset_code="ps_link", asset_kind="Image", external_url=address)

	def test_the_same_file_on_two_products_is_stored_once(self):
		content = photo(900, 900)
		first, second = self.media("ps_same_a", content), self.media("ps_same_b", content)
		copies.copy_of(first), copies.copy_of(second)
		self.assertEqual(copies.copy_waiting(commit=False), 2)
		self.assertEqual(copies.copy_of(first).url, copies.copy_of(second).url)
		self.assertEqual(copies.copy_of(first).sizes, copies.copy_of(second).sizes)
		self.assertEqual(len(self.store_files.files), 4)

	def test_a_linked_picture_of_a_named_site_is_copied(self):
		self.store_files.website[LINK] = (200, photo(500, 500))
		self.assertEqual(copies.copy_of(self.linked()).state, copies.WAITING)
		copies.copy_waiting(commit=False)
		found = copies.copy_of(self.linked())
		self.assertRegex(found.url, rf"^{PUBLIC}/p1/.*/pump-500\.jpg$")
		# Its own address in the store, held as a link, is the same copy and not a new one.
		self.assertEqual(copies.copy_of(self.linked(found.url)).url, found.url)

	def test_a_link_to_any_other_place_is_never_opened(self):
		for address in (
			"https://elsewhere.example.com/a.jpg",
			f"https://{SITE}:8443/a.jpg",
			f"https://user@{SITE}/a.jpg",
			f"https://{SITE}/x/%2e%2e/a.jpg",
			"https://i0.wp.com/elsewhere.example.com/a.jpg",
			f"file://{SITE}/a.jpg",
			"http://127.0.0.1/a.jpg",
		):
			self.assertIsNone(copies.copy_of(self.linked(address)), address)
		self.assertEqual(self.store_files.asked, [])

	def test_a_picture_behind_wordpress_picture_service_is_read_from_the_site(self):
		self.store_files.website[LINK] = (200, photo(500, 500))
		copies.copy_of(self.linked(f"https://i0.wp.com/{SITE}/wp-content/uploads/pump.jpg?w=300"))
		self.assertEqual(copies.copy_waiting(commit=False), 1)
		self.assertEqual(self.store_files.asked, [LINK])

	def test_a_site_that_is_down_uses_up_no_try_and_is_asked_once_a_round(self):
		copies.copy_of(self.linked()), copies.copy_of(self.linked(LINK.replace("pump", "drill")))
		with patch(
			"cetech_commerce_bridge.picture_store.client.requests.get", side_effect=requests.ConnectTimeout
		) as asked:
			copies.copy_waiting(commit=False)
		self.assertEqual(asked.call_count, 1)
		self.assertEqual(frappe.get_all(copies.COPY, {"source_url": LINK}, pluck="tries"), [0])

	def test_the_items_of_the_old_website_are_copied_and_then_show_the_copy(self):
		self.store_files.website[LINK] = (200, photo(500, 500))
		item = make_item("PS-LINKED-1")
		frappe.db.set_value("Item", item.name, "image", LINK)
		self.assertGreaterEqual(copies.copy_linked_pictures()["asked"], 1)
		copies.copy_waiting(commit=False)
		self.assertGreaterEqual(copies.show_copies_on_items(), 1)
		self.assertTrue(frappe.db.get_value("Item", item.name, "image").startswith(f"{PUBLIC}/p1/"))
		# Still used, now through the Item's own address.
		self.assertIn(self.folder_of(LINK), cleaning.in_use()[1])

	def test_a_whole_website_is_asked_for_in_few_statements(self):
		links = [LINK.replace("pump", f"pump\u2013{number}") for number in range(300)]
		addresses = {*links, "https://elsewhere.example.com/a.jpg"}
		with (
			patch.object(copies, "_linked_addresses", return_value=addresses),
			patch.object(copies, "_ask", side_effect=AssertionError("one by one")),
		):
			self.assertEqual(copies.copy_linked_pictures(), {"asked": 300, "ready": 0, "elsewhere": 1})
			# Pressed twice: the same ones wait, and none stands there twice.
			self.assertEqual(copies.copy_linked_pictures()["asked"], 300)
		rows = frappe.get_all(copies.COPY, {"source_url": ("in", links)}, ["state", "kind", "tries"])
		self.assertEqual(len(rows), 300)
		self.assertEqual({(row.state, row.kind, row.tries) for row in rows}, {(copies.WAITING, "Image", 0)})
		self.store_files.website[links[7]] = (200, photo(500, 500))
		copies._copy_round(None, commit=False)
		self.assertEqual(copies.copy_of(self.linked(links[7])).state, copies.READY)

	def test_one_that_failed_is_asked_again_and_one_taken_down_is_not(self):
		down = LINK.replace("pump", "drill")
		copies.copy_of(self.linked()), copies.copy_of(self.linked(down))
		for link, state in ((LINK, copies.FAILED), (down, copies.TAKEN_DOWN)):
			frappe.db.set_value(copies.COPY, {"source_url": link}, {"state": state, "tries": 5})
		with patch.object(copies, "_linked_addresses", return_value={LINK, down}):
			self.assertEqual(copies.copy_linked_pictures(), {"asked": 1, "ready": 0, "elsewhere": 0})
		states = dict(frappe.get_all(copies.COPY, fields=["source_url", "state"], as_list=True))
		self.assertEqual((states[LINK], states[down]), (copies.WAITING, copies.TAKEN_DOWN))
		self.assertEqual(frappe.db.get_value(copies.COPY, {"source_url": LINK}, "tries"), 0)

	def test_a_product_does_not_wait_behind_the_links_of_a_whole_website(self):
		older, newer = LINK, LINK.replace("pump", "drill")
		copies.copy_of(self.linked(older))
		frappe.db.set_value(copies.COPY, {"source_url": older}, "creation", "2026-12-01 10:00:00")
		copies.copy_of(self.linked(newer))
		copies.copy_of(self.media("ps_before_links"))
		done = []
		with patch.object(copies, "_copy", side_effect=lambda doc, *_: done.append(doc.source_url) or 0):
			copies.copy_waiting(commit=False)
		self.assertFalse(done[0])
		self.assertEqual([link for link in done if link in (older, newer)], [newer, older])
		# When their share of the round is over, links wait; the products' files are still copied.
		done.clear()
		with (
			patch.object(copies, "LINK_SECONDS", -1),
			patch.object(copies, "_copy", side_effect=lambda doc, *_: done.append(doc.source_url) or 0),
		):
			copies.copy_waiting(commit=False)
		self.assertTrue(done)
		self.assertFalse(any(done))

	def test_a_website_that_is_overloaded_or_checks_visitors_uses_up_no_try(self):
		copies.copy_of(self.linked())
		for answer in ((503,), (522,), (403, b"check", {"cf-mitigated": "challenge"})):
			self.store_files.website[LINK] = answer
			copies.copy_waiting(commit=False)
			row = frappe.db.get_value(copies.COPY, {"source_url": LINK}, ["state", "tries"])
			self.assertEqual(row, (copies.WAITING, 0), answer)
		self.store_files.website[LINK] = (403,)
		copies.copy_waiting(commit=False)
		self.assertEqual(frappe.db.get_value(copies.COPY, {"source_url": LINK}, "tries"), 1)

	def folder_of(self, link):
		return frappe.db.get_value(copies.COPY, {"source_url": link}, "original_digest")[:20]

	def test_a_site_is_named_plainly(self):
		settings = frappe.get_single(SETTINGS)
		self.assertEqual(settings.copy_from_sites, SITE)
		for wrong in ("localhost", "127.0.0.1", "shop.example.com/x"):
			settings.copy_from_sites = wrong
			self.assertRaises(frappe.ValidationError, settings.save, ignore_permissions=True)


class TestDocuments(WithStore, PIMTestCase):
	def setUp(self):
		super().setUp()
		self.stand_in()

	def manual(self):
		file = make_private_file("ps_manual.pdf", content=pdf())
		asset = make_media_asset("ps_manual", "Pump (Manual)", file=file.name, asset_kind="Document")
		return frappe._dict(
			asset_code=asset.asset_code,
			asset_kind="Document",
			media_role="manual",
			file=file.name,
			file_type="PDF",
			content_hash=frappe.db.get_value("File", file.name, "content_hash"),
		)

	def test_a_manual_is_copied_as_it_is_and_linked_by_its_title(self):
		switch_on()
		row = self.manual()
		self.assertTrue(documents_of([row]).patient)
		copies.copy_waiting(commit=False)
		(line,) = documents_of([row]).documents
		self.assertEqual((line["title"], line["kind"]), ("Pump (Manual)", "manual"))
		self.assertRegex(line["url"], rf"^{PUBLIC}/d1/[0-9a-f]{{20}}/pump-manual\.pdf$")
		self.assertEqual(list(self.store_files.files.values()), [pdf()])

	def test_a_file_that_only_calls_itself_a_pdf_is_not_made_public(self):
		switch_on()
		row = self.manual()
		Path(frappe.get_doc("File", row.file).get_full_path()).write_bytes(b"<html>")
		documents_of([row])
		copies.copy_waiting(commit=False)
		self.assertEqual(documents_of([row]).documents, [])
		self.assertEqual(self.store_files.files, {})

	def test_a_video_is_a_link_and_a_private_manual_is_left_out_while_the_store_is_off(self):
		switch_on(enabled=0)
		video = {"asset_kind": "Video", "asset_code": "ps_video", "external_url": "https://youtu.be/abc"}
		found = documents_of([self.manual(), video])
		self.assertEqual(found.documents, [])
		self.assertEqual([line["url"] for line in found.videos], ["https://youtu.be/abc"])


class TestTheShopHelper(WithStore, SenderCase):
	"""WooCommerce shows the shared picture itself where the shop has the helper file."""

	def setUp(self):
		super().setUp()
		self.stand_in()
		switch_on()
		self.connect()
		self.photo = self.media("ps_helper")
		copies.copy_of(self.photo)
		self.helper = True
		self.entries = []
		plain = self.shop.request

		def with_helper(method, url, json=None, **kwargs):
			if url.startswith(ENDPOINT):
				return self.store_files.request(method, url, **kwargs)
			if url.endswith("/cetech/shared-pictures") and self.helper:
				self.entries.append(json["pictures"])
				rows = [{"key": row["key"], "id": row.get("id") or 77} for row in json["pictures"]]
				return ShopAnswer(200, {"pictures": rows})
			return plain(method, url, json=json, **kwargs)

		# Every client uses the one web library, so one stand-in answers for the shop and for the store.
		for target, effect in ((WRITE, with_helper), (GET, self.shop.get)):
			patcher = patch(target, side_effect=effect)
			patcher.start()
			self.addCleanup(patcher.stop)

	def send(self, sku="CT-900020", **document):
		image = {"pim_media_asset": self.photo.asset, "name": "pump.jpg", "alt": "A pump", "position": 0}
		name = self.product_change(
			self.model(f"Pump {sku}").name,
			document={"name": "Pump", "sku": sku, "type": "simple", "images": [image], **document},
		)
		return name, process_change(name, commit=False)

	def sent(self):
		return [body for _method, path, body in self.shop.writes if path.startswith("products")][-1]

	def test_it_waits_for_the_copy_then_names_the_entry_and_the_shop_fetches_nothing(self):
		name, outcome = self.send()
		self.assertEqual(outcome, "failed")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "pictures_being_copied")
		self.assertEqual(self.shop.writes, [])
		copies.copy_waiting(commit=False)
		frappe.db.set_value(CHANGE, name, "next_attempt_after", None)
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(
			self.sent()["images"], [{"id": 77, "name": "pump.jpg", "alt": "A pump", "position": 0}]
		)
		(entry,) = self.entries[0]
		self.assertEqual((entry["width"], entry["height"]), (2000, 1000))
		self.assertEqual(entry["url"], copies.ready_jpeg(self.photo.asset))
		self.assertEqual(reference_of(self.store.name, "PIM Media Asset", self.photo.asset, "media"), "77")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "files_shown"), entry["url"])

	def test_a_picture_the_shop_has_its_own_copy_of_gives_way_to_the_shared_one(self):
		copies.copy_waiting(commit=False)
		image = {"id": 41, "pim_media_asset": self.photo.asset, "position": 0}
		self.assertEqual(self.send(images=[image])[1], "sent")
		self.assertEqual(self.entries[0][0]["id"], 41)
		self.assertEqual(self.sent()["images"], [{"id": 41, "position": 0}])

	def test_a_shop_without_the_helper_fetches_a_copy_as_before(self):
		self.helper = False
		copies.copy_waiting(commit=False)
		name, outcome = self.send()
		self.assertEqual(outcome, "sent")
		self.assertEqual(self.sent()["images"][0]["src"], copies.ready_jpeg(self.photo.asset))
		self.assertFalse(frappe.db.get_value(CHANGE, name, "files_shown"))

	def test_a_picture_taken_down_leaves_the_shops_page(self):
		self.keep_uncommitted()
		copies.copy_waiting(commit=False)
		link = make_link(self.photo.asset).split("/", 3)[3]
		self.assertIsNotNone(read_picture(link)[0])
		take_down.take_down(frappe.db.get_value(copies.COPY, {"media_asset": self.photo.asset}, "name"))
		self.assertIsNone(read_picture(link)[0])
		images = [{"id": 41, "pim_media_asset": self.photo.asset, "position": 0}, {"id": 42, "position": 1}]
		self.assertEqual(self.send(images=images)[1], "sent")
		self.assertEqual(self.sent()["images"], [{"id": 42, "position": 1}])
		self.assertEqual(self.entries, [])

	def test_the_documents_go_as_the_products_own_data_and_none_takes_them_back(self):
		copies.copy_waiting(commit=False)
		video = {
			"asset_kind": "Video",
			"asset_code": "v",
			"media_role": "video",
			"external_url": "https://youtu.be/abc",
		}
		self.send(pim_documents=[video])
		(row,) = self.sent()["meta_data"]
		self.assertEqual(row["key"], "_cetech_documents")
		self.assertEqual(json.loads(row["value"])[0]["url"], "https://youtu.be/abc")
		self.assertNotIn("pim_documents", self.sent())
		self.send(sku="CT-900021", pim_documents=[])
		self.assertEqual(self.sent()["meta_data"][0]["value"], "[]")

	def test_the_helper_file_takes_what_is_sent(self):
		php = (
			Path(__file__).resolve().parents[2] / "shop_helpers" / "cetech-shared-pictures.php"
		).read_text()
		self.assertIn("'/cetech/shared-pictures',", php)
		self.assertIn("'_cetech_documents'", php)
		copies.copy_waiting(commit=False)
		self.send()
		for field in self.entries[0][0]:
			self.assertIn(f"$row['{field}']", php)
		for field in self.entries[0][0]["sizes"][0]:
			self.assertIn(f"$row['{field}']", php)

	def test_the_connector_plugin_holds_every_helper(self):
		helpers = Path(__file__).resolve().parents[2] / "shop_helpers"
		build = runpy.run_path(str(helpers / "build_connector.py"))["build"]
		with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(build(folder)) as packed:
			names = set(packed.namelist())
			main = packed.read("cetech-store-connector/cetech-store-connector.php").decode()
		for helper in helpers.glob("*.php"):
			self.assertIn(f"cetech-store-connector/parts/{helper.name}", names)
			self.assertIn(f"require_once __DIR__ . '/parts/{helper.name}';", main)


class TestTheCleanUp(WithStore, ProductCase):
	def setUp(self):
		super().setUp()
		self.stand_in()
		switch_on()

	def old_copy(self, code="ps_old", content=None, days=31):
		"""A copy whose picture is on no product, unused for ``days``."""
		media = self.media(code, content)
		copies.copy_of(media)
		copies.copy_waiting(commit=False)
		name = frappe.db.get_value(copies.COPY, {"media_asset": media.asset}, "name")
		frappe.db.set_value(copies.COPY, name, "unused_since", add_days(now_datetime(), -days))
		return name, media

	def round(self, **kwargs):
		return cleaning.clean_up(commit=False, **kwargs)

	def pictures(self):
		return [key for key in self.store_files.files if key != "owner.txt"]

	def test_what_nothing_uses_is_deleted_after_its_days(self):
		name, media = self.old_copy(days=1)
		frappe.db.set_single_value(SETTINGS, "clean_up_after_days", 0)  # left empty: 30
		self.round()
		self.assertTrue(frappe.db.exists(copies.COPY, name))
		frappe.db.set_value(copies.COPY, name, "unused_since", add_days(now_datetime(), -31))
		gone = self.round()
		self.assertEqual((gone.copies, gone.files), (1, 4))
		self.assertGreater(gone.bytes, 0)
		self.assertEqual(self.pictures(), [])
		self.assertFalse(frappe.db.exists(copies.COPY, name))
		# The original stays, and the picture can be copied again.
		self.assertTrue(frappe.db.exists("File", media.file))
		self.assertEqual(copies.copy_of(media).state, copies.WAITING)

	def test_a_picture_on_a_product_is_never_marked(self):
		TestMedusa.with_photo(self, "psclean_used")
		self.connect_products()
		queue_products(self.store.name, commit=False)
		copies.copy_waiting(commit=False)
		with patch.object(cleaning, "MANY", 0):
			self.assertEqual(cleaning._due(frappe._dict(kept=0)), [])
			gone = self.round()
		self.assertEqual((gone.copies, gone.kept, len(self.pictures())), (0, 0, 4))
		self.assertEqual(frappe.get_all(copies.COPY, {"unused_since": ("is", "set")}), [])

	def test_a_picture_a_shop_still_shows_waits_until_the_shop_gets_others(self):
		TestMedusa.with_photo(self, "psclean_shop")
		self.connect_products()
		queue_products(self.store.name, commit=False)
		copies.copy_waiting(commit=False)
		queue_products(self.store.name, commit=False)
		change = self.changes()[-1]
		frappe.db.set_value(CHANGE, change.name, "status", "Sent")
		model = frappe.db.get_value(CHANGE, change.name, "subject_name")
		frappe.db.set_value("PIM Product Model", model, "enabled", 0)
		self.round()
		frappe.db.set_value(copies.COPY, {"state": "Ready"}, "unused_since", add_days(now_datetime(), -31))
		self.assertEqual((self.round().kept, len(self.pictures())), (1, 4))
		self.assertIn("1 are kept", frappe.db.get_single_value(SETTINGS, "last_clean_up"))
		payload = frappe.parse_json(change.payload)
		payload["product"]["sales_channels"] = []
		frappe.db.set_value(CHANGE, change.name, "payload", json.dumps(payload))
		self.assertEqual((self.round().copies, len(self.pictures())), (1, 0))

	def test_a_shop_shows_a_picture_until_a_later_change_gave_it_others(self):
		def change(revision, status, **product):
			name = enqueue_change(
				external_instance=self.store.name,
				operation="catalogue.product.save",
				business_key="product:shown",
				payload={
					"product": {"title": f"Pump {revision}", "sales_channels": [{"id": "sc"}], **product}
				},
				title="Pump",
				revision=revision,
			)["name"]
			frappe.db.set_value(CHANGE, name, "status", status)

		folder = "0123456789abcdef0123"
		shown = [(self.store.name, "product:shown")]
		self.assertEqual(cleaning.shops_showing(folder), [])
		change(1, "Sent", images=[{"url": f"{PUBLIC}/p1/{folder}/pump-400.webp"}])
		self.assertEqual(cleaning.shops_showing(folder), shown)
		change(2, "Sent")
		self.assertEqual(cleaning.shops_showing(folder), shown, "it said nothing about pictures")
		change(3, "Needs Attention", images=[])
		self.assertEqual(cleaning.shops_showing(folder), shown, "the shop never took it")
		change(4, "Sent", images=[])
		self.assertEqual(cleaning.shops_showing(folder), [])

	def test_a_picture_an_order_names_stays_until_a_person_says_otherwise(self):
		name, _media = self.old_copy()
		sizes = frappe.parse_json(frappe.db.get_value(copies.COPY, name, "sizes"))
		order = frappe.get_doc(
			{
				"doctype": cleaning.ORDER,
				"title": "Order 41: Ama Example",
				"external_instance": self.store.name,
				"store_order_id": "order_ps41",
				"order_number": "41",
				"intake_state": "Waiting",
				"store_record": json.dumps({"items": [{"title": "Pump", "thumbnail": sizes[-1]["url"]}]}),
			}
		)
		order.flags.from_orders = True
		order.insert(ignore_permissions=True, set_name="ps-order-41")
		gone = self.round(strays=True)
		self.assertEqual((gone.copies, gone.ordered, len(self.pictures())), (0, 1, 4))
		self.assertIn("an order shows them", frappe.db.get_single_value(SETTINGS, "last_clean_up"))
		self.assertEqual(cleaning.delete_now(name), {"orders": ["41"]})
		self.assertEqual(len(self.pictures()), 4)
		cleaning.delete_now(name, also_ordered=1)
		self.assertEqual(self.pictures(), [])
		again, _media = self.old_copy("ps_old_again", photo(700, 700))
		frappe.db.delete(cleaning.ORDER, order.name)
		self.assertEqual(self.round().copies, 1)
		self.assertFalse(frappe.db.exists(copies.COPY, again))

	def test_files_two_records_share_stay_while_one_is_used(self):
		content = photo(900, 900)
		self.old_copy("ps_share_a", content)
		used, _media = self.old_copy("ps_share_b", content, days=1)
		gone = self.round()
		self.assertEqual((gone.copies, gone.files, len(self.pictures())), (1, 0, 4))
		self.assertTrue(frappe.db.exists(copies.COPY, used))

	def test_a_practice_site_deletes_nothing_in_the_real_ones_bucket(self):
		name, _media = self.old_copy()
		self.store_files.files["owner.txt"] = b"another site"
		self.assertEqual(self.round(strays=True).files, 0)
		self.assertTrue(frappe.db.exists(copies.COPY, name))
		self.assertIn("another site", frappe.db.get_single_value(SETTINGS, "last_clean_up"))

	def test_unusually_many_are_left_for_a_person(self):
		self.old_copy()
		with patch.object(cleaning, "MANY", 0):
			self.assertEqual(self.round().copies, 0)
			self.assertIn("unusually many", frappe.db.get_single_value(SETTINGS, "last_clean_up"))
			self.assertEqual(self.round(even_many=True).copies, 1)

	def test_stray_files_go_and_everything_else_in_the_bucket_stays(self):
		self.old_copy(days=1)
		stray = "p1/ffffffffffffffffffff/lost-400.webp"
		self.store_files.files.update({stray: b"x", "p1/test/store-test.txt": b"x", "backups/site.sql": b"x"})
		kept = {key for key in self.store_files.files if key != stray} | {"owner.txt"}
		self.assertEqual(self.round(strays=True).files, 1)
		self.assertEqual(set(self.store_files.files), kept)
		self.store_files.files[stray] = b"x"
		self.store_files.put_on = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
		self.assertEqual(self.round(strays=True).files, 0)

	def test_the_button_deletes_at_once_only_what_nothing_uses(self):
		name, media = self.old_copy(days=0)
		item = make_item("PS-CLEAN-1")
		frappe.db.set_value("Item", item.name, "image", copies.ready_jpeg(media.asset))
		self.assertRaises(frappe.ValidationError, cleaning.delete_now, name)
		frappe.db.set_value("Item", item.name, "image", None)
		frappe.set_user(make_user("ps-editor@example.com", "PIM Editor").name)
		try:
			self.assertRaises(frappe.PermissionError, cleaning.delete_now, name)
		finally:
			frappe.set_user("Administrator")
		cleaning.delete_now(name)
		self.assertEqual(self.pictures(), [])


class TestTakeDownNow(WithStore, ProductCase):
	"""A file published by mistake goes at once, and does not come back by itself."""

	def setUp(self):
		super().setUp()
		self.stand_in()
		switch_on()
		self.keep_uncommitted()

	def copied(self, code, content=None, **options):
		media = self.media(code, content, **options)
		copies.copy_of(media)
		copies.copy_waiting(commit=False)
		return frappe.db.get_value(copies.COPY, {"media_asset": media.asset}, "name"), media

	def pictures(self):
		return [key for key in self.store_files.files if key != "owner.txt"]

	def test_it_goes_whatever_uses_it_and_says_what_to_repair(self):
		TestMedusa.with_photo(self, "pstake_used")
		self.connect_products()
		queue_products(self.store.name, commit=False)
		copies.copy_waiting(commit=False)
		queue_products(self.store.name, commit=False)
		change = self.changes()[-1]
		frappe.db.set_value(CHANGE, change.name, "status", "Sent")
		name = frappe.db.get_value(copies.COPY, {"state": copies.READY}, "name")
		url = frappe.db.get_value(copies.COPY, name, "public_url")
		item = make_item("PS-TAKE-1")
		frappe.db.set_value("Item", item.name, "image", url)
		self.assertRaises(frappe.ValidationError, cleaning.delete_now, name)
		told = take_down.take_down(name)
		self.assertEqual((told.files, told.problem, self.pictures()), (4, None, []))
		self.assertEqual(
			[row["name"] for row in told.products], [frappe.db.get_value(CHANGE, change.name, "subject_name")]
		)
		self.assertEqual((told["items"], told.shops), ([item.name], [self.store.name]))
		self.assertEqual(len(told.addresses), 4)
		self.assertIn(url, told.addresses)
		self.assertEqual(told.still_open, [])
		# The shop is told to let go of it, though the product still has it.
		self.assertEqual(queue_products(self.store.name, commit=False).listed, 1)
		product = frappe.parse_json(self.changes()[-1].payload)["product"]
		self.assertEqual(product["images"], [])
		self.assertNotIn("media.example.com", json.dumps(product))
		copies.copy_waiting(commit=False)
		self.assertEqual(self.pictures(), [])

	def test_the_same_file_elsewhere_goes_too_and_is_not_copied_again(self):
		content = photo(900, 900)
		first, media = self.copied("ps_take_a", content)
		second, _media = self.copied("ps_take_b", content)
		take_down.take_down(first)
		self.assertEqual(frappe.db.get_value(copies.COPY, second, "state"), copies.TAKEN_DOWN)
		_third, again = self.copied("ps_take_c", content, private=0)
		self.assertEqual(copies.copy_of(again).state, copies.TAKEN_DOWN)
		self.assertEqual(self.pictures(), [])
		# Its original is a public file here: Google's file does not fall back on that.
		found = pictures_of({"media": [again]})
		self.assertIsNone(found["main_picture"])
		self.assertIn("taken down", found["picture_missing"])
		# The clean-up leaves the record, which is what holds the file back.
		frappe.db.set_value(copies.COPY, first, "unused_since", add_days(now_datetime(), -99))
		cleaning.clean_up(commit=False)
		self.assertEqual(copies.copy_of(media).state, copies.TAKEN_DOWN)
		self.assertRaises(frappe.ValidationError, cleaning.delete_now, first)
		self.assertEqual(len(take_down.take_down(first).still_open), 1)
		take_down.allow_again(first)
		copies.copy_waiting(commit=False)
		self.assertEqual(copies.copy_of(media).state, copies.READY)
		self.assertEqual(copies.copy_of(again).state, copies.READY)
		self.assertRaises(frappe.ValidationError, take_down.allow_again, first)

	def test_one_pressed_while_it_is_being_copied_is_not_left_behind(self):
		media = self.media("ps_take_busy")
		copies.copy_of(media)
		name = frappe.db.get_value(copies.COPY, {"media_asset": media.asset}, "name")
		real = PictureStoreClient.put

		def put(client, key, *args, **kwargs):
			real(client, key, *args, **kwargs)
			if key.endswith("-400.webp"):
				take_down.take_down(name)

		with patch.object(PictureStoreClient, "put", put):
			self.assertEqual(copies.copy_waiting(commit=False), 0)
		self.assertEqual(copies.copy_of(media).state, copies.TAKEN_DOWN)
		self.assertEqual(self.pictures(), [])

	def test_a_store_that_does_not_answer_holds_it_back_and_says_so(self):
		name, media = self.copied("ps_take_away")
		self.store_files.answer = 503
		told = take_down.take_down(name)
		self.assertIn("busy or in trouble", told.problem)
		self.assertEqual(copies.copy_of(media).state, copies.TAKEN_DOWN)
		self.store_files.answer = None
		self.assertEqual(take_down.take_down(name).files, 4)
		self.assertEqual(self.pictures(), [])

	def test_a_document_goes_too(self):
		name, media = self.copied("ps_take_pdf", photo(700, 700), private=0)
		frappe.db.set_value(copies.COPY, name, "state", copies.TAKEN_DOWN)
		media.asset_kind, media.file_type = "Document", "pdf"
		self.assertEqual(documents_of([media]).documents, [])

	def test_only_a_manager_may(self):
		name, _media = self.copied("ps_take_who")
		frappe.set_user(make_user("ps-editor@example.com", "PIM Editor").name)
		try:
			self.assertRaises(frappe.PermissionError, take_down.take_down, name)
			self.assertRaises(frappe.PermissionError, take_down.allow_again, name)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(len(self.pictures()), 4)
