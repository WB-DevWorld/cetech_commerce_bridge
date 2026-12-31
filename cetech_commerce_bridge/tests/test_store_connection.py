# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A store's connection: the key is kept encrypted, the test only reads, and says what it found.

No store is reached. The web answers here are stand-ins.
"""

from unittest.mock import patch

import frappe
import requests
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_instance, make_system, make_user
from frappe.utils.password import get_decrypted_password

from cetech_commerce_bridge.woocommerce.client import ReadOnlyClient, StoreRefused
from cetech_commerce_bridge.woocommerce.connection import test_connection as try_connection

CONNECTION = "Bridge Store Connection"
GET = "cetech_commerce_bridge.woocommerce.client.requests.get"
KEY = "ck_" + "1" * 40
SECRET = "cs_" + "2" * 40


class Answer:
	def __init__(self, status=200, body=None, headers=None):
		self.status_code = status
		self._body = body if body is not None else {}
		self.headers = headers or {}

	def json(self):
		if isinstance(self._body, Exception):
			raise self._body
		return self._body


def shop(path_answers):
	"""A stand-in for requests.get that answers by the last part of the address."""
	calls = []

	def get(url, **kwargs):
		calls.append({"url": url, **kwargs})
		for ending, answer in path_answers.items():
			if url.endswith(ending):
				if isinstance(answer, Exception):
					raise answer
				return answer
		return Answer(404, {"code": "rest_no_route"})

	get.calls = calls
	return get


GOOD = {
	"system_status": Answer(200, {"environment": {"version": "11.2.1"}, "settings": {"currency": "GHS"}}),
	"products": Answer(200, [{"id": 1}], {"X-WP-Total": "4633", "X-WP-TotalPages": "4633"}),
}


class ConnectionCase(PIMTestCase):
	def setUp(self):
		super().setUp()
		system = make_system("connection_shop", "Connection Shop")
		self.store = make_instance("connection_store", "Connection Store", system.name)
		frappe.db.set_value("PIM External Instance", self.store.name, "base_url", "https://shop.example.com/")

	def connect(self, key=KEY, secret=SECRET):
		doc = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": self.store.name,
				"consumer_key": key,
				"consumer_secret": secret,
			}
		)
		doc.insert(ignore_permissions=True)
		return doc.name

	def row(self, name, field):
		return frappe.db.get_value(CONNECTION, name, field)


class TestKeepingTheKey(ConnectionCase):
	def test_the_key_is_kept_encrypted_and_not_in_the_record(self):
		name = self.connect()
		self.assertNotEqual(self.row(name, "consumer_key"), KEY)
		self.assertNotIn(KEY, str(frappe.db.sql(f"select * from `tab{CONNECTION}` where name=%s", name)))
		self.assertEqual(get_decrypted_password(CONNECTION, name, "consumer_key"), KEY)
		self.assertEqual(get_decrypted_password(CONNECTION, name, "consumer_secret"), SECRET)
		self.assertEqual(self.row(name, "store_address"), "https://shop.example.com/")
		self.assertEqual(self.row(name, "last_test_result"), "Not Tested")

	def test_the_page_is_told_whether_a_key_is_held(self):
		# The re-run of 4 Dec 2026: the page spoke of "the key it holds" when none was held.
		name = self.connect(key=None, secret=None)
		doc = frappe.get_doc(CONNECTION, name)
		doc.run_method("onload")
		self.assertIs(doc.get_onload().key_held, False)
		doc.consumer_key = KEY
		doc.save(ignore_permissions=True)
		doc.run_method("onload")
		self.assertIs(doc.get_onload().key_held, False, "half a key is no key")
		doc.consumer_secret = SECRET
		doc.save(ignore_permissions=True)
		doc = frappe.get_doc(CONNECTION, name)
		doc.run_method("onload")
		self.assertIs(doc.get_onload().key_held, True)

	def test_the_page_is_told_why_nothing_goes_to_the_store(self):
		# For What Is On at the top of the page (public/js/store_connection_set_ups.js).
		name = self.connect()
		doc = frappe.get_doc(CONNECTION, name)
		doc.run_method("onload")
		self.assertEqual(doc.get_onload().sending_held, "Store Not Live")
		frappe.db.set_value("PIM External Instance", self.store.name, "outbound_mode", "Live")
		doc.run_method("onload")
		self.assertNotEqual(doc.get_onload().sending_held, "Store Not Live")

	def test_the_boxes_whose_use_is_counted_are_there(self):
		# The PIM reads these two hooks for its report What Is Used (its D67).
		self.assertIn("cetech_commerce_bridge", frappe.get_hooks("pim_counts_use_of"))
		for doctype in frappe.get_hooks("pim_switches_on"):
			self.assertTrue(frappe.get_meta(doctype).get("fields", {"fieldtype": "Check"}), doctype)

	def test_the_page_is_titled_by_the_stores_name(self):
		# The re-run of 4 Dec 2026 read the store's code in the browser tab (M.23).
		from cetech_commerce_bridge.patches.v0_13 import fill_connection_store_names

		name = self.connect()
		store_name = frappe.db.get_value("PIM External Instance", self.store.name, "instance_name")
		self.assertTrue(store_name)
		self.assertEqual(self.row(name, "store_name"), store_name)
		self.assertEqual(frappe.get_meta(CONNECTION).title_field, "store_name")
		# A connection made before it kept one is given it, and its last change stays as it was.
		frappe.db.set_value(CONNECTION, name, "store_name", None, update_modified=False)
		modified = self.row(name, "modified")
		fill_connection_store_names.execute()
		self.assertEqual((self.row(name, "store_name"), self.row(name, "modified")), (store_name, modified))

	def test_a_store_without_https_is_refused(self):
		frappe.db.set_value("PIM External Instance", self.store.name, "base_url", "http://shop.example.com")
		with self.assertRaises(frappe.ValidationError):
			self.connect()

	def test_a_key_in_the_wrong_box_is_caught(self):
		with self.assertRaises(frappe.ValidationError):
			self.connect(key=SECRET, secret=KEY)

	def test_a_new_key_has_not_been_tested(self):
		name = self.connect()
		with patch(GET, shop(GOOD)):
			try_connection(name)
		self.assertEqual(self.row(name, "last_test_result"), "Works")
		doc = frappe.get_doc(CONNECTION, name)
		doc.consumer_key = "ck_" + "3" * 40
		doc.save(ignore_permissions=True)
		self.assertEqual(self.row(name, "last_test_result"), "Not Tested")
		self.assertIsNone(self.row(name, "store_version"))

	def test_only_a_system_manager_may_enter_a_key(self):
		meta = frappe.get_meta(CONNECTION)
		writers = {row.role for row in meta.permissions if row.write or row.create}
		readers = {row.role for row in meta.permissions if row.read}
		self.assertEqual(writers, {"System Manager"})
		self.assertEqual(readers, {"System Manager", "PIM Manager"})


class TestTheConnectionTest(ConnectionCase):
	def test_a_working_connection_says_what_it_found(self):
		name = self.connect()
		get = shop(GOOD)
		with patch(GET, get):
			self.assertEqual(try_connection(name), "Works")
		self.assertEqual(self.row(name, "store_version"), "11.2.1")
		self.assertEqual(self.row(name, "store_currency"), "GHS")
		self.assertEqual(self.row(name, "products_at_store"), 4633)
		self.assertEqual(self.row(name, "last_tested_by"), "Administrator")
		self.assertEqual(
			[call["url"] for call in get.calls],
			[
				"https://shop.example.com/wp-json/wc/v3/system_status",
				"https://shop.example.com/wp-json/wc/v3/products",
				"https://shop.example.com/wp-json/wc/v3/settings/general/woocommerce_currency",
				"https://shop.example.com/wp-json/wc/v3/settings/general/woocommerce_calc_taxes",
			],
		)
		self.assertEqual(get.calls[0]["auth"], (KEY, SECRET))
		self.assertFalse(get.calls[0]["allow_redirects"])

	def test_a_refused_key_says_so_without_the_key(self):
		name = self.connect()
		refused = {"system_status": Answer(401, {"code": "woocommerce_rest_cannot_view"})}
		with patch(GET, shop(refused)):
			self.assertEqual(try_connection(name), "Refused")
		note = self.row(name, "last_test_note")
		self.assertIn("did not accept the key", note)
		self.assertIn("woocommerce_rest_cannot_view", note)
		self.assertNotIn(KEY, note)
		self.assertNotIn(SECRET, note)

	def test_a_store_that_does_not_answer(self):
		name = self.connect()
		with patch(GET, shop({"system_status": requests.ConnectTimeout("timed out")})):
			self.assertEqual(try_connection(name), "Could Not Reach")
		# In words: the library's name for it (ConnectTimeout) is not shown (check of 30 Nov 2026).
		self.assertIn("could not be reached: it did not answer in time", self.row(name, "last_test_note"))
		self.assertNotIn("ConnectTimeout", self.row(name, "last_test_note"))

	def test_a_test_without_a_key_says_no_key_was_entered(self):
		name = self.connect(key=None, secret=None)
		get = shop(GOOD)
		with patch(GET, get):
			# Its own result since the staff guide's walk of 30 Nov 2026: the store was not reached.
			self.assertEqual(try_connection(name), "No Key")
		self.assertEqual(get.calls, [])
		note = self.row(name, "last_test_note")
		self.assertIn("No key has been entered on this store's connection yet", note)
		self.assertNotIn("answered", note)

	def test_an_editor_may_not_test(self):
		name = self.connect()
		editor = make_user("connection.editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			try_connection(name)

	def test_the_client_stays_inside_the_stores_api(self):
		name = self.connect()
		client = ReadOnlyClient(name)
		for path in ("../../wp-admin", "https://elsewhere.example.com/x"):
			with self.subTest(path=path), self.assertRaises(ValueError):
				client.get(path)

	def test_without_a_key_nothing_is_asked(self):
		name = self.connect(key=None, secret=None)
		get = shop(GOOD)
		with patch(GET, get), self.assertRaises(StoreRefused):
			ReadOnlyClient(name).get("products")
		self.assertEqual(get.calls, [])


class TestWhenTheStoreCannotBeAsked(ConnectionCase):
	"""Reading groups, rules and quantity discounts: plain words, no code, and who acts
	(check of 30 Nov 2026, wording 1 and 2)."""

	def test_with_no_key_nothing_is_asked_and_it_says_who_enters_one(self):
		from cetech_commerce_bridge.woocommerce import b2bking, woodmart

		self.connect(key=None, secret=None)
		get = shop(GOOD)
		with patch(GET, get):
			with self.assertRaises(frappe.ValidationError) as caught:
				b2bking.read_groups(self.store.name, commit=False)
			_lines, note = woodmart.quantity_lines(self.store.name)
		self.assertEqual(get.calls, [])
		self.assertIn(
			"No key has been entered on this store's connection yet, so nothing was asked of the store.",
			str(caught.exception),
		)
		# WoodMart's part is said beside B2BKing's, whose public list needs no key (W.26, Q.1).
		self.assertIn("reading them needs the store's key, and none has been entered", note)
		for said in (str(caught.exception), note):
			self.assertIn(
				"A System Manager enters the store's key under The Store's Key on the Store Connection and saves",
				said,
			)
			self.assertNotIn("said no", said)
			self.assertNotIn("still works", said)

	def test_a_store_that_cannot_be_reached_is_said_in_words(self):
		from cetech_commerce_bridge.woocommerce import b2bking, woodmart

		self.connect()
		with patch(GET, shop({"": requests.ConnectionError("Connection refused")})):
			with self.assertRaises(frappe.ValidationError) as caught:
				b2bking.read_groups(self.store.name, commit=False)
			_lines, rules_note = b2bking.rule_lines(self.store.name)
			_lines, discounts_note = woodmart.quantity_lines(self.store.name)
		for said in (str(caught.exception), rules_note, discounts_note):
			self.assertIn("could not be reached: no connection could be made to it", said)
			self.assertNotIn("ConnectionError", said)

	def test_a_refusal_says_what_it_means_without_the_stores_code(self):
		from cetech_commerce_bridge.woocommerce import b2bking, woodmart

		self.connect()
		refused = {
			"b2bking/status": Answer(403, {"code": "woocommerce_rest_cannot_view"}),
			"quantity-discounts": Answer(500, {"code": "internal_server_error"}),
		}
		with patch(GET, shop(refused)):
			with self.assertRaises(frappe.ValidationError) as caught:
				b2bking.read_groups(self.store.name, commit=False)
			_lines, note = woodmart.quantity_lines(self.store.name)
		self.assertIn(
			"The store did not let this connection's key read B2BKing's groups", str(caught.exception)
		)
		self.assertIn("The store had a fault while answering", note)
		for said in (str(caught.exception), note):
			self.assertNotIn("HTTP", said)
			self.assertNotIn("woocommerce_rest", said)
			self.assertNotIn("internal_server_error", said)


class PictureAnswer:
	def __init__(self, status=200, kind="image/png", content=b"\x89PNG picture", raises=None):
		self.status_code = status
		self.headers = {"Content-Type": kind}
		self._content = content
		self._raises = raises
		self.closed = False

	def iter_content(self, size):
		if self._raises:
			raise self._raises
		for start in range(0, len(self._content), size):
			yield self._content[start : start + size]

	def close(self):
		self.closed = True


class TestReadingAPicture(ConnectionCase):
	"""A product's pictures are read from the store's own address, without the key, and only pictures."""

	def read(self, address, answer):
		self.connect()
		calls = []

		def get(url, **kwargs):
			calls.append({"url": url, **kwargs})
			return answer

		with patch(GET, get):
			picture = ReadOnlyClient(self.store.name).read_picture(address)
		return picture, calls

	def test_a_picture_on_the_stores_own_address_is_read_without_the_key(self):
		answer = PictureAnswer()
		picture, calls = self.read("https://shop.example.com/wp-content/uploads/rake%20one.png", answer)
		self.assertEqual(
			(picture.content, picture.kind, picture.file_name),
			(b"\x89PNG picture", "image/png", "rake one.png"),
		)
		self.assertIsNone(calls[0]["auth"])
		self.assertFalse(calls[0]["allow_redirects"])
		self.assertTrue(calls[0]["stream"])
		self.assertNotIn(KEY, repr(calls))
		self.assertTrue(answer.closed)

	def test_a_picture_from_wordpresss_picture_service_is_read_from_the_store_itself(self):
		# Review of 4 Dec 2026: nothing is asked of wp.com; the store's own address, without the
		# service's query.
		picture, calls = self.read(
			"https://i0.wp.com/shop.example.com/wp-content/uploads/Rake%20One.png?fit=600%2C600&ssl=1",
			PictureAnswer(),
		)
		self.assertEqual(calls[0]["url"], "https://shop.example.com/wp-content/uploads/Rake%20One.png")
		self.assertIsNone(calls[0]["params"])
		self.assertEqual(picture.file_name, "Rake One.png")
		self.assertIsNone(calls[0]["auth"])

	def test_an_address_elsewhere_is_never_asked(self):
		for address in (
			"https://elsewhere.example.com/rake.png",
			"https://i0.wp.com/cetechbpa.com/wp-content/uploads/rake.png",
			"https://i9.wp.com/shop.example.com/rake.png",
			"https://i0.wp.com.example.org/shop.example.com/rake.png",
			"http://shop.example.com/rake.png",
			"https://user:pass@shop.example.com/rake.png",
			"https://shop.example.com:8443/rake.png",
			"",
		):
			with self.subTest(address=address), self.assertRaises(StoreRefused):
				self.read(address, PictureAnswer())
			frappe.db.delete(CONNECTION, {"external_instance": self.store.name})

	def test_an_address_with_a_dot_part_is_never_asked(self):
		# Review of 4 Dec 2026: this one passed, and `requests` asked i0.wp.com/other.example.
		self.connect()
		client = ReadOnlyClient(self.store.name)
		calls = []
		for address in (
			"https://i0.wp.com/shop.example.com/../other.example/x.jpg",
			"https://i0.wp.com/shop.example.com/%2e%2e/other.example/x.jpg",
			"https://i0.wp.com/shop.example.com/wp-content/%252E%252E/%252E%252E/x.jpg",
			"https://shop.example.com/wp-content/../../x.png",
			"https://shop.example.com/wp-content/./x.png",
			"https://shop.example.com/wp-content/..%2Fx.png",
			"https://shop.example.com/wp-content/..%5Cx.png",
		):
			with (
				self.subTest(address=address),
				patch(GET, lambda url, **kwargs: calls.append(url)),
				self.assertRaises(StoreRefused) as refused,
			):
				client.read_picture(address)
			self.assertIn('"." or ".." part', str(refused.exception))
		self.assertEqual(calls, [])
		# A dot inside a name is not a dot part.
		frappe.db.delete(CONNECTION, {"external_instance": self.store.name})
		picture, _calls = self.read("https://shop.example.com/wp-content/rake..v2.png", PictureAnswer())
		self.assertEqual(picture.file_name, "rake..v2.png")

	def test_what_is_not_a_picture_or_too_large_is_refused(self):
		from cetech_commerce_bridge.woocommerce import client

		with self.assertRaises(StoreRefused):
			self.read("https://shop.example.com/page.html", PictureAnswer(kind="text/html"))
		frappe.db.delete(CONNECTION, {"external_instance": self.store.name})
		with patch.object(client, "MAX_PICTURE_BYTES", 4), self.assertRaises(StoreRefused):
			self.read("https://shop.example.com/big.png", PictureAnswer(content=b"12345678"))
		frappe.db.delete(CONNECTION, {"external_instance": self.store.name})
		with self.assertRaises(StoreRefused):
			self.read("https://shop.example.com/gone.png", PictureAnswer(status=404))
