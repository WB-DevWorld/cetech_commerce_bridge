# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The product file in Google's format, made from real sealed copies, price lists and stock.

The sealed copies are made by the PIM's own steps (three roles approve; a Manager prepares).
Price and stock are ERPNext's own records. Nothing is sent: the file is made on the site.
"""

import json
import socket
import urllib.request
from xml.etree import ElementTree

import cetech_pim.api
import frappe
from cetech_pim.publication.snapshots import prepare_publication_snapshot
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import (
	ensure_measured_uom,
	make_attribute,
	make_catalogue_complete,
	make_category,
	make_family,
	make_group,
	make_item,
	make_listing,
	make_localized_content,
	make_mapping,
	make_media_asset,
	make_model,
	make_offer,
	make_option,
	make_private_file,
	make_product_media,
	make_sku,
	make_user,
)
from frappe.model.workflow import apply_workflow
from frappe.utils import add_days, nowdate

from cetech_commerce_bridge.google_feed import (
	FEED,
	GOOGLE_NAMESPACE,
	HAS_PROBLEMS,
	IN_FILE,
	LEFT_OUT,
	PASSES,
)
from cetech_commerce_bridge.google_feed.feed import google_time, make_feed_file, make_file
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_company_skus import give_code
from cetech_commerce_bridge.tests.test_medusa import SECOND
from cetech_commerce_bridge.tests.test_product_feed_record import erp_counts, feed_surface, new_feed

SNAPSHOT = "PIM Publication Snapshot"
G = "{" + GOOGLE_NAMESPACE + "}"
SHOP = "https://shop.example.com"
CONNECTION = "Bridge Store Connection"


def read_file(url):
	doc = frappe.get_doc("File", {"file_url": url})
	content = doc.get_content()
	return content.decode("utf-8") if isinstance(content, bytes) else content


def products_in(xml_text):
	"""Each product of an XML file as {attribute: value, or a list for a repeated one}."""
	root = ElementTree.fromstring(xml_text.encode("utf-8"))
	products = []
	for item in root.find("channel").findall("item"):
		found = {}
		for element in item:
			name = element.tag.replace(G, "")
			if name in found:
				found[name] = [
					*(found[name] if isinstance(found[name], list) else [found[name]]),
					element.text,
				]
			else:
				found[name] = element.text
		products.append(found)
	return products


class FeedCase(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		erp.test_company()
		erp.selling_setup()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		self.warehouse = erp.warehouse("Feed Stores")
		self.editor = make_user("feedtest.editor@example.com", "PIM Editor")
		self.reviewer = make_user("feedtest.reviewer@example.com", "PIM Reviewer")
		self.manager = make_user("feedtest.manager@example.com", "PIM Manager")
		self.surface = feed_surface("feedtest")
		self.instance = self.surface.external_instance
		self.group = make_group("feedtest_group", "Feed")
		self.material = make_attribute("feedtest_material", "Material", self.group.name, "Text")
		if not frappe.db.exists("Brand", "_Feed Brand"):
			frappe.get_doc({"doctype": "Brand", "brand": "_Feed Brand"}).insert(ignore_permissions=True)
		self.counter = 0

	# ---- building approved products, the PIM's way

	def approve(self, doc):
		for action, user in (
			("Begin Enrichment", self.editor),
			("Submit for Review", self.editor),
			("Mark Reviewed", self.reviewer),
			("Approve", self.manager),
		):
			current = frappe.get_doc(doc.doctype, doc.name)
			state = current.editorial_state
			if (action, state) not in (
				("Begin Enrichment", "Draft"),
				("Submit for Review", "Enrichment"),
				("Mark Reviewed", "Ready for Review"),
				("Approve", "Reviewed"),
			):
				continue
			frappe.set_user(user.name)
			try:
				apply_workflow(current, action)
			finally:
				frappe.set_user("Administrator")

	def picture(self, model, public=True, code=None):
		code = code or f"{model.name}_main"
		file_doc = make_private_file(
			f"{code}.png", content=f"png {code}".encode(), is_private=0 if public else 1
		)
		asset = make_media_asset(code, code, file=file_doc.name)
		make_product_media(model.name, asset.name, "primary_image")
		return file_doc

	def product(
		self, code, title, family=None, values=None, brand="_Feed Brand", slug=True, public=True, mpn=None
	):
		family = family or make_family(
			f"{code}_family", code, [{"attribute": self.material.name, "required": 1, "sort_order": 10}]
		)
		model = make_model(
			code,
			title,
			family.name,
			values if values is not None else [{"attribute": self.material.name, "value_text": "Steel"}],
			manufacturer_model=mpn if mpn is not None else code.upper(),
			brand=brand or None,
		)
		model.primary_category = make_category(f"{code}_cat", "Power tools").name
		model.save()
		self.picture(model, public=public)
		make_localized_content(
			model.name,
			locale="en-GH",
			title=title,
			short_description="Short words",
			long_description="<p>A <b>strong</b> tool &amp; more.</p><ul><li>Fast</li><li>Light</li></ul>",
			seo_title=title,
			meta_description="Meta",
			slug=f"{code}-page" if slug else None,
		)
		make_catalogue_complete(model)
		return frappe.get_doc("PIM Product Model", model.name)

	def listing_for(
		self, model, item_code, label="1 piece", quantity=1, variant_values=None, sku=None, **offer
	):
		sku = sku or make_sku(model.name, make_item(item_code).name, variant_values=variant_values or [])
		self.counter += 1
		made = make_offer(f"{item_code.lower()}-{self.counter}", sku.name, label, quantity=quantity, **offer)
		listing = make_listing(made.name, self.surface.name, locale="en-GH", audiences=["retail"])
		return listing, sku

	def ready(self, model, *listings, prepare=True, on_shop=True):
		self.approve(model)
		for listing in listings:
			self.approve(listing)
			if prepare:
				prepare_publication_snapshot(listing.name)
		if on_shop:
			make_mapping(
				self.instance,
				"PIM Product Model",
				model.name,
				f"9{self.counter}{len(listings)}",
				entity_type="product",
			)

	def price(self, item, rate):
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item,
				"price_list": erp.PRICE_LIST,
				"price_list_rate": rate,
			}
		).insert(ignore_permissions=True)

	def drill(self, code="feed_drill", rate=12.5, stock=3, **values):
		model = self.product(code, "Cordless Drill 18 V", **values)
		item = code.upper()
		listing, _sku = self.listing_for(model, item)
		self.ready(model, listing)
		if rate is not None:
			self.price(item, rate)
		if stock is not None:
			erp.stock(item, self.warehouse, stock)
		return model, listing, item

	def feed(self, **values):
		values.setdefault("warehouses", [self.warehouse])
		values.setdefault("shop_address", SHOP)
		values.setdefault("no_condition_is_new", 1)
		return new_feed(self.surface.name, **values).insert()

	def make(self, feed):
		make_file(feed.name)
		return frappe.get_doc(FEED, feed.name)


class TestWhatGoesIntoTheFile(FeedCase):
	def test_an_approved_product_goes_in_with_its_price_stock_link_and_picture(self):
		_model, listing, _item = self.drill()
		feed = self.make(self.feed())
		self.assertEqual(feed.check_result, PASSES, [line.details for line in feed.lines])
		self.assertEqual((feed.items_in, feed.items_left_out, feed.items_with_problems), (1, 0, 0))
		[product] = products_in(read_file(feed.xml_file))
		store_sku = frappe.db.get_value("PIM Listing", listing.name, "store_sku")
		self.assertRegex(store_sku, r"^(PIM|CT)-")
		self.assertEqual(product["id"], store_sku)
		self.assertEqual(product["title"], "Cordless Drill 18 V")
		self.assertEqual(product["description"], "A strong tool & more.\n- Fast\n- Light")
		self.assertEqual(product["link"], f"{SHOP}/product/feed-drill-page/")
		self.assertTrue(product["image_link"].endswith("/files/feed_drill_main.png"), product["image_link"])
		self.assertTrue(product["image_link"].startswith(("http://", "https://")))
		self.assertEqual(product["availability"], "in_stock")
		self.assertEqual(product["price"], f"12.50 {erp.currency()}")
		self.assertEqual(product["brand"], "_Feed Brand")
		self.assertEqual(product["mpn"], "FEED_DRILL")
		self.assertNotIn("identifier_exists", product)
		self.assertEqual(product["condition"], "new")
		self.assertEqual(product["product_type"], "Power tools")
		self.assertNotIn("item_group_id", product)
		self.assertEqual(product["material"], "Steel")
		[line] = feed.lines
		self.assertEqual((line.listing, line.item_id, line.outcome), (listing.name, store_sku, IN_FILE))
		self.assertEqual(line.price, f"12.50 {erp.currency()}")
		self.assertEqual(line.availability, "in_stock")
		self.assertEqual(feed.last_made_by, "Administrator")

	def test_a_product_with_no_condition_stays_out_until_a_person_says_all_are_new(self):
		self.drill()
		feed = self.make(self.feed(no_condition_is_new=0))
		self.assertEqual((feed.items_in, feed.items_left_out), (0, 1))
		self.assertIn("Products With No Condition Are New", feed.lines[0].details)

	def test_the_file_is_rss_with_googles_namespace_and_kept_privately_on_the_feed(self):
		self.drill()
		feed = self.make(self.feed(feed_name="Google, Retail"))
		text = read_file(feed.xml_file)
		self.assertTrue(
			text.startswith(
				'<?xml version="1.0" encoding="UTF-8"?>\n<rss xmlns:g="http://base.google.com/ns/1.0" version="2.0">'
			)
		)
		root = ElementTree.fromstring(text.encode("utf-8"))
		self.assertEqual(root.tag, "rss")
		self.assertEqual(root.find("channel/title").text, "Google, Retail")
		self.assertEqual(root.find("channel/link").text, SHOP)
		self.assertTrue(feed.xml_file.startswith("/private/files/google_retail"))
		self.assertTrue(feed.xml_file.endswith(".xml"))
		self.assertTrue(feed.tsv_file.endswith(".txt"))
		for url in (feed.xml_file, feed.tsv_file):
			row = frappe.db.get_value(
				"File",
				{"file_url": url},
				["is_private", "attached_to_doctype", "attached_to_name"],
				as_dict=True,
			)
			self.assertEqual(
				(row.is_private, row.attached_to_doctype, row.attached_to_name), (1, FEED, feed.name)
			)

	def test_the_tab_separated_file_holds_the_same_products(self):
		self.drill()
		self.drill("feed_saw", rate=40, stock=0)
		feed = self.make(self.feed())
		lines = read_file(feed.tsv_file).rstrip("\n").split("\n")
		header = lines[0].split("\t")
		self.assertEqual(header[0], "id")
		self.assertEqual(header[-1], "condition")
		self.assertEqual(len(lines), 3)
		rows = [dict(zip(header, line.split("\t"), strict=True)) for line in lines[1:]]
		for line in lines:
			self.assertFalse(line.endswith("\t"))
		self.assertEqual(sorted(row["availability"] for row in rows), ["in_stock", "out_of_stock"])
		# The description's lines run together: a tab-separated file has one line for a product.
		self.assertIn("A strong tool & more. - Fast - Light", [row["description"] for row in rows])
		self.assertEqual(
			{row["id"] for row in rows}, {p["id"] for p in products_in(read_file(feed.xml_file))}
		)

	def test_stock_says_only_in_or_out_and_counts_what_is_not_promised(self):
		_model, _listing, item = self.drill(stock=None)
		erp.stock(item, self.warehouse, 2, reserved=2)
		feed = self.make(self.feed())
		self.assertEqual(products_in(read_file(feed.xml_file))[0]["availability"], "out_of_stock")
		erp.stock(item, self.warehouse, 3, reserved=2)
		feed = self.make(feed)
		text = read_file(feed.xml_file)
		self.assertEqual(products_in(text)[0]["availability"], "in_stock")
		self.assertNotIn("<g:quantity", text)
		# A warehouse that is not the feed's does not count.
		other = erp.warehouse("Feed Elsewhere")
		erp.stock(item, self.warehouse, 0)
		erp.stock(item, other, 50)
		feed = self.make(feed)
		self.assertEqual(products_in(read_file(feed.xml_file))[0]["availability"], "out_of_stock")

	def test_a_pack_is_its_own_product_at_its_quantitys_price_with_whole_packs_in_stock(self):
		model = self.product("feed_screws", "Bronze Screws 4 x 70 mm")
		piece, sku = self.listing_for(model, "FEED_SCREWS")
		box, _sku = self.listing_for(model, "FEED_SCREWS", label="Box (50 pieces)", quantity=50, sku=sku)
		big, _sku = self.listing_for(model, "FEED_SCREWS", label="Box (200 pieces)", quantity=200, sku=sku)
		self.ready(model, piece, box, big)
		self.price("FEED_SCREWS", 0.4)
		erp.stock("FEED_SCREWS", self.warehouse, 120)
		feed = self.make(self.feed())
		self.assertEqual(feed.check_result, PASSES, [line.details for line in feed.lines])
		by_title = {p["title"]: p for p in products_in(read_file(feed.xml_file))}
		self.assertEqual(
			set(by_title),
			{
				"Bronze Screws 4 x 70 mm",
				"Bronze Screws 4 x 70 mm, Box (50 pieces)",
				"Bronze Screws 4 x 70 mm, Box (200 pieces)",
			},
		)
		piece_row = by_title["Bronze Screws 4 x 70 mm"]
		box_row = by_title["Bronze Screws 4 x 70 mm, Box (50 pieces)"]
		big_row = by_title["Bronze Screws 4 x 70 mm, Box (200 pieces)"]
		self.assertEqual(box_row["price"], f"20.00 {erp.currency()}")
		self.assertEqual(box_row["multipack"], "50")
		self.assertEqual(box_row["availability"], "in_stock")
		self.assertEqual(big_row["availability"], "out_of_stock")
		self.assertNotIn("multipack", piece_row)
		self.assertEqual(len({piece_row["id"], box_row["id"], big_row["id"]}), 3)
		for row in by_title.values():
			self.assertNotIn("item_group_id", row)

	def test_a_shop_given_its_companys_skus_has_them_in_the_file_too(self):
		_model, listing, item = self.drill()
		usual = frappe.db.get_value("PIM Listing", listing.name, "store_sku")
		mine = give_code(item, erp.COMPANY, self.manager.name)
		self.assertNotEqual(mine, usual)
		frappe.db.set_value("PIM External Instance", self.instance, "base_url", SHOP)
		connection = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": self.instance,
				"key_access": "Read Only",
				"order_company": erp.COMPANY,
			}
		)
		connection.flags.ignore_mandatory = True
		connection.insert(ignore_permissions=True)
		feed = self.feed()

		def id_in_the_file():
			[product] = products_in(read_file(self.make(feed).xml_file))
			return product["id"]

		self.assertEqual(id_in_the_file(), usual)
		frappe.db.set_value(CONNECTION, connection.name, "send_company_skus", 1)
		self.assertEqual(id_in_the_file(), mine)
		# A company without a SKU for it: the PIM's code, as at the shop.
		frappe.db.set_value(CONNECTION, connection.name, "order_company", SECOND)
		self.assertEqual(id_in_the_file(), usual)

	def test_items_of_one_product_that_differ_share_an_item_group_with_colour_and_size(self):
		litre = ensure_measured_uom("Feed Test Litre", "Volume")
		frappe.db.set_value("UOM", litre, "symbol", "L")
		volume = make_attribute("feedtest_volume", "Volume", self.group.name, "Measurement")
		colour = make_attribute("feedtest_colour", "Colour", self.group.name, "Select")
		cream = make_option(colour.name, "cream", "Cream")
		grey = make_option(colour.name, "grey", "Grey")
		family = make_family(
			"feedtest_paint",
			"Feed Paint",
			[
				{"attribute": volume.name, "required": 1, "variant_dimension": 1, "sort_order": 10},
				{"attribute": colour.name, "required": 1, "variant_dimension": 1, "sort_order": 20},
				{"attribute": self.material.name, "required": 1, "sort_order": 30},
			],
		)
		model = self.product("feed_paint", "Vinyl Matt Paint", family=family)
		listings = []
		for code, option in (("FEED-4-CREAM", cream), ("FEED-4-GREY", grey)):
			listing, _sku = self.listing_for(
				model,
				code,
				label="1 bucket",
				variant_values=[
					{"attribute": volume.name, "measurement_value": 4, "measurement_uom": litre},
					{"attribute": colour.name, "value_option": option.name},
				],
			)
			listings.append(listing)
			self.price(code, 55)
			erp.stock(code, self.warehouse, 5)
		self.ready(model, *listings)
		feed = self.make(self.feed())
		self.assertEqual(feed.check_result, PASSES, [line.details for line in feed.lines])
		products = sorted(products_in(read_file(feed.xml_file)), key=lambda p: p["color"])
		self.assertEqual([p["color"] for p in products], ["Cream", "Grey"])
		self.assertEqual([p["size"] for p in products], [f"4 {litre}", f"4 {litre}"])
		self.assertEqual({p["item_group_id"] for p in products}, {model.product_model_code})
		self.assertEqual(products[0]["title"], "Vinyl Matt Paint, 4 L / Cream")
		# Items that differ have no MPN of the product's: it would name each the same.
		self.assertNotIn("mpn", products[0])
		self.assertEqual(products[0]["identifier_exists"], "no")

	def test_a_barcode_that_is_a_real_gtin_goes_in_and_one_that_is_not_does_not(self):
		_model, _listing, item = self.drill()
		doc = frappe.get_doc("Item", item)
		doc.append("barcodes", {"barcode": "2000000000008", "barcode_type": "EAN"})
		doc.append("barcodes", {"barcode": "4006381333931", "barcode_type": "EAN"})
		doc.save(ignore_permissions=True)
		feed = self.make(self.feed())
		[product] = products_in(read_file(feed.xml_file))
		self.assertEqual(product["gtin"], "4006381333931")
		self.assertNotIn("identifier_exists", product)

	def test_without_brand_mpn_or_gtin_the_file_says_the_product_has_no_code_and_warns_on_the_brand(self):
		self.drill(brand=None, mpn="")
		feed = self.make(self.feed())
		[product] = products_in(read_file(feed.xml_file))
		self.assertEqual(product["identifier_exists"], "no")
		self.assertNotIn("brand", product)
		self.assertEqual(feed.check_result, PASSES)
		self.assertIn("No brand is given", feed.lines[0].details)


class TestWhatIsLeftOutAndWhy(FeedCase):
	def test_a_product_with_no_price_in_the_list_is_left_out_and_named(self):
		_model, listing, item = self.drill(rate=None)
		feed = self.make(self.feed())
		self.assertEqual((feed.items_in, feed.items_left_out), (0, 1))
		[line] = feed.lines
		self.assertEqual((line.listing, line.outcome), (listing.name, LEFT_OUT))
		self.assertIn(f"Its item {item} has no price in the price list {erp.PRICE_LIST}", line.details)
		self.assertFalse(line.price)
		# A file with nothing in it is still saved, and says what giving it to Google would do.
		self.assertEqual(feed.check_result, HAS_PROBLEMS)
		self.assertIn("The file holds no product", feed.file_problems)
		self.assertEqual(products_in(read_file(feed.xml_file)), [])

	def test_a_private_main_picture_leaves_the_product_out(self):
		self.drill(public=False)
		feed = self.make(self.feed())
		self.assertIn("Its main picture is private", feed.lines[0].details)
		self.assertEqual(feed.lines[0].outcome, LEFT_OUT)

	def test_a_product_with_no_slug_has_no_link_and_is_left_out(self):
		self.drill(slug=False)
		feed = self.make(self.feed())
		details = feed.lines[0].details
		self.assertIn(
			"Its product has no web path, so its page on the shop is not known. Fill in Web Path on the product's text",
			details,
		)
		self.assertNotRegex(details, r"(?i)slug")

	def test_a_product_the_shop_does_not_have_is_left_out_unless_the_manager_says_every_page_is_there(self):
		model = self.product("feed_hose", "Gas Hose 8 mm")
		listing, _sku = self.listing_for(model, "FEED_HOSE")
		self.ready(model, listing, on_shop=False)
		self.price("FEED_HOSE", 30)
		feed = self.make(self.feed())
		self.assertIn("The PIM keeps no number of the shop's for this product", feed.lines[0].details)
		feed.only_products_the_shop_has = 0
		feed.save()
		feed = self.make(feed)
		self.assertEqual(feed.lines[0].outcome, IN_FILE)
		self.assertEqual(products_in(read_file(feed.xml_file))[0]["link"], f"{SHOP}/product/feed-hose-page/")

	def test_an_approved_listing_not_prepared_is_left_out_with_what_to_do(self):
		model = self.product("feed_level", "Spirit Level 60 cm")
		listing, _sku = self.listing_for(model, "FEED_LEVEL")
		self.ready(model, listing, prepare=False)
		self.price("FEED_LEVEL", 9)
		feed = self.make(self.feed())
		self.assertIn("Its sealed copy has not been prepared", feed.lines[0].details)
		self.assertIn("Actions > Prepare catalogue snapshots", feed.lines[0].details)

	def test_a_sealed_copy_from_an_older_version_of_the_pim_says_so(self):
		_model, listing, _item = self.drill()
		snapshot = frappe.db.get_value(SNAPSHOT, {"listing": listing.name}, "name")
		# What every copy is after the PIM changes what a sealed copy holds (1.3 to 1.4, say).
		frappe.db.set_value(SNAPSHOT, snapshot, "contract_version", "1.0", update_modified=False)
		feed = self.make(self.feed())
		self.assertIn("made by an older version of the PIM", feed.lines[0].details)
		self.assertIn("Prepare it again", feed.lines[0].details)
		self.assertNotIn("changed or approved again", feed.lines[0].details)

	def test_a_sealed_copy_of_what_was_since_changed_says_so(self):
		_model, listing, _item = self.drill()
		snapshot = frappe.db.get_value(SNAPSHOT, {"listing": listing.name}, "name")
		# Same version of the PIM, other content: the listing or product changed since it was sealed.
		frappe.db.set_value(SNAPSHOT, snapshot, "payload_hash", "0" * 64, update_modified=False)
		feed = self.make(self.feed())
		self.assertIn("changed or approved again after its sealed copy was made", feed.lines[0].details)

	def test_a_listing_changed_after_approval_is_left_out_and_drafts_are_only_counted(self):
		model, listing, _item = self.drill()
		draft, _sku = self.listing_for(model, "FEED_DRILL_DRAFT")
		frappe.db.set_value("PIM Listing", listing.name, "editorial_state", "Enrichment")
		feed = self.make(self.feed())
		self.assertEqual(feed.not_approved_count, 1)
		self.assertEqual([line.listing for line in feed.lines], [listing.name])
		self.assertIn("It is not approved as it is now", feed.lines[0].details)
		self.assertNotIn(draft.name, [line.listing for line in feed.lines])

	def test_only_listings_of_the_feeds_surface_and_language_are_considered(self):
		_model, listing, _item = self.drill()
		other = feed_surface("feedtest_other")
		elsewhere = make_listing(
			frappe.db.get_value("PIM Listing", listing.name, "sellable_offer"),
			other.name,
			locale="en-GH",
			audiences=["retail"],
		)
		self.approve(elsewhere)
		prepare_publication_snapshot(elsewhere.name)
		feed = self.make(self.feed())
		self.assertEqual([line.listing for line in feed.lines], [listing.name])


class TestSealedCopiesOfBothContracts(FeedCase):
	def test_a_copy_without_a_google_category_and_one_with_it(self):
		_model, listing, _item = self.drill()
		feed = self.make(self.feed())
		self.assertNotIn("google_product_category", products_in(read_file(feed.xml_file))[0])
		snapshot = frappe.db.get_value(SNAPSHOT, {"listing": listing.name}, "name")
		payload = json.loads(frappe.db.get_value(SNAPSHOT, snapshot, "canonical_payload"))
		self.assertNotIn("google_product_category", {k for k, v in payload["product"].items() if v})
		# Contract 1.4 adds the product's Google category: {"id", "path", "path_fr"} or null.
		payload["product"]["google_product_category"] = {
			"id": 1169,
			"path": "Hardware > Tools > Anvils",
			"path_fr": "Quincaillerie > Outils > Enclumes",
		}
		frappe.db.set_value(
			SNAPSHOT, snapshot, "canonical_payload", json.dumps(payload), update_modified=False
		)
		feed = self.make(feed)
		self.assertEqual(products_in(read_file(feed.xml_file))[0]["google_product_category"], "1169")
		# One with more exact categories below it is left out (PIM D58).
		if hasattr(cetech_pim.api, "broad_google_categories"):
			payload["product"]["google_product_category"]["id"] = 1167
			frappe.db.set_value(
				SNAPSHOT, snapshot, "canonical_payload", json.dumps(payload), update_modified=False
			)
			feed = self.make(feed)
			self.assertNotIn("google_product_category", products_in(read_file(feed.xml_file))[0])
		payload["product"]["google_product_category"] = None
		frappe.db.set_value(
			SNAPSHOT, snapshot, "canonical_payload", json.dumps(payload), update_modified=False
		)
		feed = self.make(feed)
		self.assertNotIn("google_product_category", products_in(read_file(feed.xml_file))[0])


class TestTheFeedTouchesNothingElse(FeedCase):
	def test_making_the_file_writes_nothing_in_erpnext_and_reaches_no_other_machine(self):
		self.drill()
		feed = self.feed()
		before = erp_counts()
		calls = []

		def blocked(*args, **kwargs):
			calls.append(args)
			raise AssertionError("A product feed must not reach another machine.")

		import requests

		originals = (urllib.request.urlopen, socket.create_connection, requests.Session.request)
		urllib.request.urlopen = blocked
		socket.create_connection = blocked
		requests.Session.request = blocked
		try:
			make_file(feed.name)
		finally:
			urllib.request.urlopen, socket.create_connection, requests.Session.request = originals
		self.assertEqual(calls, [])
		self.assertEqual(erp_counts(), before)

	def test_making_it_again_replaces_the_last_file(self):
		self.drill()
		feed = self.make(self.feed())
		feed = self.make(feed)
		for field in ("xml_file", "tsv_file"):
			self.assertEqual(
				frappe.db.count(
					"File",
					{"attached_to_doctype": FEED, "attached_to_name": feed.name, "attached_to_field": field},
				),
				1,
				field,
			)
		self.assertEqual(len(products_in(read_file(feed.xml_file))), 1)

	def test_a_price_list_whose_currency_changed_since_is_refused_when_the_file_is_made(self):
		self.drill()
		feed = self.feed()
		other = "USD" if erp.currency() != "USD" else "EUR"
		frappe.db.set_value("Currency", other, "enabled", 1)
		frappe.db.set_value("Price List", erp.PRICE_LIST, "currency", other)
		with self.assertRaises(frappe.ValidationError) as caught:
			make_file(feed.name)
		self.assertIn("Choose a price list in", str(caught.exception))


class TestWhoMayMakeTheFile(FeedCase):
	def test_a_manager_may_and_an_editor_may_not(self):
		self.drill()
		feed = self.feed()
		frappe.set_user(self.editor.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				make_feed_file(feed.name)
		finally:
			frappe.set_user("Administrator")
		frappe.set_user(self.manager.name)
		try:
			result = make_feed_file(feed.name)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(result["items_in"], 1)
		self.assertEqual(frappe.db.get_value(FEED, feed.name, "last_made_by"), self.manager.name)


class TestTheBenchCommand(FeedCase):
	def test_bench_finds_the_command(self):
		from frappe.utils.bench_helper import get_app_commands

		self.assertIn("make-product-feed", get_app_commands("cetech_commerce_bridge"))

	def test_a_feed_is_found_by_its_name_or_its_reference_and_none_means_every_feed(self):
		from cetech_commerce_bridge.google_feed.feed import find_feeds

		first = self.feed(feed_name="Google, Retail")
		second = self.feed(feed_name="Google, Trade")
		self.assertEqual(find_feeds("Google, Trade"), [second.name])
		self.assertEqual(find_feeds(first.name), [first.name])
		self.assertEqual(find_feeds("Nothing like it"), [])
		self.assertEqual(
			[name for name in find_feeds() if name in (first.name, second.name)], [first.name, second.name]
		)

	def test_the_line_it_prints_says_what_went_in_and_where_the_files_are(self):
		from cetech_commerce_bridge.commands import describe

		self.drill()
		feed = self.feed()
		line = describe(make_file(feed.name))
		self.assertTrue(
			line.startswith("1 item in the file, 0 listings left out, 0 listings not approved yet."), line
		)
		self.assertIn("Google's rules: Passes Google's Rules.", line)
		self.assertIn("XML: /private/files/", line)


SALE_LIST = "_Bridge Test Sale"


def with_check(body):
	"""A number with its GS1 check digit added."""
	total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
	return body + str((10 - total % 10) % 10)


class TestSalePrices(FeedCase):
	"""The sale the shop is sent goes into the file, so that the file and the shop's page agree."""

	def shop_sends_prices(self, send=1, store_list=None, sale=True):
		# A store connection needs the store's address on https.
		frappe.db.set_value("PIM External Instance", self.instance, "base_url", "https://shop.example.com")
		if not frappe.db.exists("Price List", SALE_LIST):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": SALE_LIST,
					"selling": 1,
					"currency": erp.currency(),
				}
			).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Bridge Store Connection",
				"external_instance": self.instance,
				"key_access": "Read Only",
				"send_prices": send,
				"store_price_list": store_list or erp.PRICE_LIST,
				"sale_price_list": SALE_LIST if sale else None,
			}
		).insert(ignore_permissions=True)

	def sale(self, item, rate, start=None, end=None):
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item,
				"price_list": SALE_LIST,
				"price_list_rate": rate,
				"valid_from": start or nowdate(),
				"valid_upto": end,
			}
		).insert(ignore_permissions=True)

	def product_row(self, feed):
		return products_in(read_file(feed.xml_file))[0]

	def test_a_sale_the_shop_is_sent_goes_in_with_its_dates(self):
		_model, _listing, item = self.drill()
		self.shop_sends_prices()
		end = add_days(nowdate(), 10)
		self.sale(item, 9.5, end=end)
		feed = self.make(self.feed())
		self.assertEqual(feed.check_result, PASSES, [line.details for line in feed.lines])
		row = self.product_row(feed)
		self.assertEqual(row["price"], f"12.50 {erp.currency()}")
		self.assertEqual(row["sale_price"], f"9.50 {erp.currency()}")
		self.assertEqual(
			row["sale_price_effective_date"], f"{google_time(nowdate(), 0, 0)}/{google_time(end, 23, 59)}"
		)
		self.assertRegex(
			row["sale_price_effective_date"],
			r"^\d{4}-\d\d-\d\dT00:00[+-]\d{4}/\d{4}-\d\d-\d\dT23:59[+-]\d{4}$",
		)
		header = read_file(feed.tsv_file).split("\n", 1)[0].split("\t")
		self.assertIn("sale_price", header)

	def test_a_store_with_a_market_gives_the_feed_the_markets_lists(self):
		# From 0.12.1: the store app sends a store with a market its prices from the market's lists,
		# so the feed takes them from there too.
		_model, _listing, item = self.drill()
		self.shop_sends_prices(sale=False)
		currency = erp.currency()
		market = frappe.get_doc(
			{
				"doctype": "Bridge Market",
				"market_name": "Feed Market (test)",
				"country": "Ghana",
				"currency": currency,
				"order_company": erp.COMPANY,
				"order_warehouse": erp.warehouse("Feed Market Orders"),
				"store_price_list": erp.PRICE_LIST,
				"sale_price_list": SALE_LIST,
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			"Bridge Store Connection",
			self.instance,
			{"store_currency": currency, "store_main_currency": currency, "last_test_result": "Works"},
		)
		connection = frappe.get_doc("Bridge Store Connection", self.instance)
		connection.market = market.name
		connection.save(ignore_permissions=True)
		self.sale(item, 9.5)
		feed = self.make(self.feed())
		self.assertEqual(feed.check_result, PASSES, [line.details for line in feed.lines])
		self.assertEqual(self.product_row(feed)["sale_price"], f"9.50 {currency}")

	def test_a_pack_has_its_sale_at_its_quantity(self):
		model = self.product("feed_nails", "Wire Nails 3 in")
		piece, sku = self.listing_for(model, "FEED_NAILS")
		box, _sku = self.listing_for(model, "FEED_NAILS", label="Box (100 pieces)", quantity=100, sku=sku)
		self.ready(model, piece, box)
		self.price("FEED_NAILS", 0.5)
		erp.stock("FEED_NAILS", self.warehouse, 500)
		self.shop_sends_prices()
		self.sale("FEED_NAILS", 0.4, end=add_days(nowdate(), 3))
		feed = self.make(self.feed())
		by_title = {p["title"]: p for p in products_in(read_file(feed.xml_file))}
		self.assertEqual(
			by_title["Wire Nails 3 in, Box (100 pieces)"]["sale_price"], f"40.00 {erp.currency()}"
		)
		self.assertEqual(by_title["Wire Nails 3 in"]["sale_price"], f"0.40 {erp.currency()}")

	def test_a_sale_running_with_no_end_has_no_dates(self):
		_model, _listing, item = self.drill()
		self.shop_sends_prices()
		self.sale(item, 9.5)
		row = self.product_row(self.make(self.feed()))
		self.assertEqual(row["sale_price"], f"9.50 {erp.currency()}")
		self.assertNotIn("sale_price_effective_date", row)

	def test_a_later_sale_with_no_end_keeps_the_normal_price_and_says_why(self):
		_model, _listing, item = self.drill()
		self.shop_sends_prices()
		self.sale(item, 9.5, start=add_days(nowdate(), 5))
		feed = self.make(self.feed())
		self.assertNotIn("sale_price", self.product_row(feed))
		self.assertEqual((feed.check_result, feed.lines[0].outcome), (PASSES, IN_FILE))
		self.assertIn("with no end date", feed.lines[0].details)
		self.assertIn("give the sale a Valid Upto date", feed.lines[0].details)

	def test_a_sale_starting_later_with_an_end_goes_in_with_its_dates(self):
		_model, _listing, item = self.drill()
		self.shop_sends_prices()
		start, end = add_days(nowdate(), 5), add_days(nowdate(), 9)
		self.sale(item, 9.5, start=start, end=end)
		row = self.product_row(self.make(self.feed()))
		self.assertEqual(
			row["sale_price_effective_date"], f"{google_time(start, 0, 0)}/{google_time(end, 23, 59)}"
		)

	def test_no_sale_when_it_is_not_lower_or_the_shop_is_not_sent_prices(self):
		_model, _listing, item = self.drill()
		self.shop_sends_prices()
		self.sale(item, 15)
		self.assertNotIn("sale_price", self.product_row(self.make(self.feed())))
		frappe.db.set_value("Bridge Store Connection", self.instance, "send_prices", 0)
		frappe.db.set_value("Item Price", {"price_list": SALE_LIST, "item_code": item}, "price_list_rate", 9)
		self.assertNotIn("sale_price", self.product_row(self.make(self.feed())))

	def test_a_feed_that_takes_other_prices_than_the_shop_is_told(self):
		self.drill()
		other = "_Bridge Test Shop Prices"
		if not frappe.db.exists("Price List", other):
			frappe.get_doc(
				{"doctype": "Price List", "price_list_name": other, "selling": 1, "currency": erp.currency()}
			).insert(ignore_permissions=True)
		self.shop_sends_prices(store_list=other, sale=False)
		feed = self.make(self.feed())
		self.assertIn(f"The shop is sent its prices from the price list {other}", feed.file_problems)
		# Worth knowing, not a problem Google refuses the file for: it cannot know the prices differ.
		self.assertEqual(feed.check_result, PASSES)


class TestPacksCarryAGtin(FeedCase):
	def test_a_pack_the_shop_made_up_carries_its_items_gtin(self):
		model = self.product("feed_bolts", "Hex Bolts M8")
		piece, sku = self.listing_for(model, "FEED_BOLTS")
		box, _sku = self.listing_for(model, "FEED_BOLTS", label="Box (50 pieces)", quantity=50, sku=sku)
		self.ready(model, piece, box)
		self.price("FEED_BOLTS", 1)
		item = frappe.get_doc("Item", "FEED_BOLTS")
		item.append("barcodes", {"barcode": "4006381333931", "barcode_type": "EAN"})
		item.save(ignore_permissions=True)
		feed = self.make(self.feed())
		self.assertEqual(feed.check_result, PASSES, [line.details for line in feed.lines])
		rows = {p.get("multipack", ""): p for p in products_in(read_file(feed.xml_file))}
		self.assertEqual(rows[""]["gtin"], "4006381333931")
		self.assertEqual((rows["50"]["gtin"], rows["50"]["mpn"]), ("4006381333931", "FEED_BOLTS"))
		self.assertNotIn("identifier_exists", rows["50"])

	def test_a_pack_with_a_barcode_of_its_own_unit_carries_that_one(self):
		from cetech_pim.tests.factories import add_item_conversion, ensure_uom

		model = self.product("feed_tiles", "Floor Tiles 60 x 60")
		box_unit = ensure_uom("Feed Tile Box")
		piece, sku = self.listing_for(model, "FEED_TILES")
		add_item_conversion("FEED_TILES", box_unit, 4)
		box, _sku = self.listing_for(
			model, "FEED_TILES", label="Box (4 tiles)", quantity=4, sku=sku, erp_uom=box_unit
		)
		self.ready(model, piece, box)
		self.price("FEED_TILES", 20)
		makers_box = with_check("1400638133393")
		item = frappe.get_doc("Item", "FEED_TILES")
		item.append("barcodes", {"barcode": "4006381333931", "barcode_type": "EAN"})
		item.append("barcodes", {"barcode": makers_box, "barcode_type": "GTIN-14", "uom": box_unit})
		item.save(ignore_permissions=True)
		rows = {p.get("multipack", ""): p for p in products_in(read_file(self.make(self.feed()).xml_file))}
		self.assertEqual(rows[""]["gtin"], "4006381333931")
		self.assertEqual(rows["4"]["gtin"], makers_box)


class TestPicturesAndReading(FeedCase):
	def test_a_main_picture_given_by_its_web_address_is_used_and_a_private_extra_one_is_not(self):
		model = self.product("feed_saw2", "Hand Saw 22 in")
		web = make_media_asset(
			"feed_saw2_web",
			"Hand Saw",
			source_type="External URL",
			external_url="https://cdn.example.com/saw 22.jpg",
		)
		# The product has one main picture; it becomes the one given by its web address.
		frappe.db.set_value(
			"PIM Product Media",
			{"product_model": model.name, "media_role": "primary_image"},
			"media_asset",
			web.name,
		)
		hidden = make_private_file("feed_saw2_side.png", content=b"png side private", is_private=1)
		side = make_media_asset("feed_saw2_side", "Side", file=hidden.name)
		make_product_media(model.name, side.name, "alternate_image")
		shown = make_private_file("feed_saw2_top.png", content=b"png top public", is_private=0)
		top = make_media_asset("feed_saw2_top", "Top", file=shown.name)
		make_product_media(model.name, top.name, "alternate_image")
		listing, _sku = self.listing_for(model, "FEED_SAW2")
		self.ready(model, listing)
		self.price("FEED_SAW2", 30)
		feed = self.make(self.feed())
		self.assertEqual(feed.lines[0].outcome, IN_FILE, feed.lines[0].details)
		row = products_in(read_file(feed.xml_file))[0]
		self.assertEqual(row["image_link"], "https://cdn.example.com/saw%2022.jpg")
		more = row.get("additional_image_link")
		more = more if isinstance(more, list) else [more]
		self.assertEqual(len(more), 1, more)
		self.assertTrue(more[0].endswith("/files/feed_saw2_top.png"), more)

	def test_a_listing_this_login_may_not_read_in_full_is_left_out_and_says_whom_to_ask(self):
		from unittest.mock import patch

		self.drill()

		def refused(listing):
			raise frappe.PermissionError("not this login")

		with patch("cetech_commerce_bridge.google_feed.feed.evaluate_publication_eligibility", refused):
			feed = self.make(self.feed())
		self.assertEqual(feed.lines[0].outcome, LEFT_OUT)
		self.assertIn("may not read everything this listing is made from", feed.lines[0].details)
		self.assertIn("whoever looks after the site", feed.lines[0].details)
