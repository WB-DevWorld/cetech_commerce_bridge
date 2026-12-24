# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The product feed record: what it asks for, what it refuses, and who may open it."""

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_instance, make_surface, make_system, make_user

from cetech_commerce_bridge.google_feed import DEFAULT_PRODUCT_PAGE, FEED, NOT_MADE
from cetech_commerce_bridge.tests import erp


def feed_surface(code):
	system = make_system(f"{code}_system", code)
	instance = make_instance(f"{code}_instance", code, system.name, environment="Staging")
	return make_surface(f"{code}_surface", code, instance.name, audiences=["retail"])


def new_feed(surface, **values):
	doc = frappe.get_doc(
		{
			"doctype": FEED,
			"feed_name": values.pop("feed_name", "Google, Retail"),
			"sales_surface": surface,
			"language": values.pop("language", "en-GH"),
			"price_list": values.pop("price_list", erp.PRICE_LIST),
			"currency": values.pop("currency", erp.currency()),
			"shop_address": values.pop("shop_address", "https://shop.example.com"),
			"warehouses": [{"warehouse": name} for name in values.pop("warehouses", [erp.warehouse("Feed")])],
			**values,
		}
	)
	return doc


class FeedRecordCase(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		erp.test_company()
		erp.selling_setup()
		frappe.db.commit()


class TestWhatAFeedAsksFor(FeedRecordCase):
	def test_a_feed_saves_with_the_shops_address_tidied_and_waits_for_its_first_file(self):
		surface = feed_surface("feedrec_a")
		doc = new_feed(surface.name, shop_address="  https://shop.example.com/ ").insert()
		self.assertEqual(doc.shop_address, "https://shop.example.com")
		self.assertEqual(doc.product_page, DEFAULT_PRODUCT_PAGE)
		self.assertEqual(doc.check_result, NOT_MADE)
		self.assertEqual(int(doc.only_products_the_shop_has), 1)
		self.assertEqual(int(doc.no_condition_is_new), 0)
		self.assertFalse(doc.xml_file)
		# The name is a random reference; the feed is known by its name in words.
		self.assertNotEqual(doc.name, doc.feed_name)

	def test_a_laptop_address_with_a_port_is_a_web_address(self):
		surface = feed_surface("feedrec_b")
		doc = new_feed(surface.name, shop_address="http://lane5.localhost:8000").insert()
		self.assertEqual(doc.shop_address, "http://lane5.localhost:8000")

	def test_an_address_that_is_not_a_shop_address_is_refused(self):
		surface = feed_surface("feedrec_c")
		for wrong in ("cetechbpa.com", "ftp://shop.example.com", "https://shop.example.com/shop", "https://"):
			with self.assertRaises(frappe.ValidationError, msg=wrong):
				new_feed(surface.name, shop_address=wrong).insert()

	def test_a_product_page_without_its_slug_is_refused(self):
		surface = feed_surface("feedrec_d")
		for wrong in ("/product/", "product/{slug}/", "/p/{slug}/{slug}", "/product /{slug}"):
			with self.assertRaises(frappe.ValidationError, msg=wrong):
				new_feed(surface.name, product_page=wrong).insert()
		doc = new_feed(surface.name, product_page="/shop/{slug}").insert()
		self.assertEqual(doc.product_page, "/shop/{slug}")

	def test_a_price_list_in_another_currency_is_refused(self):
		surface = feed_surface("feedrec_e")
		other = "USD" if erp.currency() != "USD" else "EUR"
		frappe.db.set_value("Currency", other, "enabled", 1)
		with self.assertRaises(frappe.ValidationError) as caught:
			new_feed(surface.name, currency=other).insert()
		self.assertIn("Choose a price list in", str(caught.exception))

	def test_a_buying_price_list_is_refused(self):
		surface = feed_surface("feedrec_f")
		if not frappe.db.exists("Price List", "_Bridge Test Buying"):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": "_Bridge Test Buying",
					"buying": 1,
					"selling": 0,
					"currency": erp.currency(),
				}
			).insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError) as caught:
			new_feed(surface.name, price_list="_Bridge Test Buying").insert()
		self.assertIn("not for selling", str(caught.exception))

	def test_a_warehouse_twice_is_refused_and_one_is_needed(self):
		surface = feed_surface("feedrec_g")
		one = erp.warehouse("Feed")
		with self.assertRaises(frappe.ValidationError):
			new_feed(surface.name, warehouses=[one, one]).insert()
		with self.assertRaises(frappe.MandatoryError):
			new_feed(surface.name, warehouses=[]).insert()

	def test_saving_a_feed_changes_nothing_in_erpnext(self):
		surface = feed_surface("feedrec_h")
		warehouse = erp.warehouse("Feed")
		before = erp_counts()
		new_feed(surface.name, warehouses=[warehouse]).insert()
		self.assertEqual(erp_counts(), before)


class TestWhoMayOpenAFeed(FeedRecordCase):
	def test_a_pim_manager_may_make_a_feed_and_editors_and_reviewers_may_not_see_one(self):
		manager = make_user("feed.manager@example.com", "PIM Manager")
		editor = make_user("feed.editor@example.com", "PIM Editor")
		reviewer = make_user("feed.reviewer@example.com", "PIM Reviewer")
		self.assertTrue(frappe.has_permission(FEED, "create", user=manager.name))
		for user in (editor, reviewer):
			# The file carries prices: catalogue staff without the Manager's role do not see it.
			self.assertFalse(frappe.has_permission(FEED, "read", user=user.name), user.name)
		self.assertTrue(frappe.has_permission(FEED, "read", user="Administrator"))

	def test_a_new_feed_starts_in_the_catalogues_language(self):
		from cetech_commerce_bridge.install import ensure_locale_default

		ensure_locale_default()
		self.assertEqual(frappe.get_meta(FEED).get_field("language").default, "en-GH")


def erp_counts():
	"""How many of each ERPNext record that holds price, stock or money there are, and the newest change."""
	counts = {}
	for doctype in (
		"Item",
		"Item Price",
		"Price List",
		"Bin",
		"Stock Ledger Entry",
		"GL Entry",
		"Pricing Rule",
		"Item Barcode",
		"Warehouse",
	):
		counts[doctype] = frappe.db.count(doctype)
		counts[f"{doctype} newest"] = frappe.db.sql(f"select max(modified) from `tab{doctype}`")[0][0]
	return counts
