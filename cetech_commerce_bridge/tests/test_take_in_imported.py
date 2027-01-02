# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Take in as imported: the whole holding list into the PIM as draft products, as the store has them.

No store is reached: the holding list is filled by a stand-in store, and pictures come from a
stand-in client. Needs cetech_pim with the imported mark (`cetech_pim.services.imported`).
"""

import base64
import hashlib
import io
import json
import os
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_category, make_item, make_model, make_sku, make_user

from cetech_commerce_bridge.tests.test_catalogue_import import StandInStore, product
from cetech_commerce_bridge.tests.test_take_in import TakeInCase
from cetech_commerce_bridge.woocommerce import take_in_imported
from cetech_commerce_bridge.woocommerce.catalogue_import import PRODUCT
from cetech_commerce_bridge.woocommerce.client import Picture, StoreRefused, StoreUnreachable
from cetech_commerce_bridge.woocommerce.intake import (
	BATCH,
	LINE,
	MAPPING,
	MODEL,
	build_map,
	confirm_matches,
	undo_batch,
)
from cetech_commerce_bridge.woocommerce.take_in_imported import (
	EVIDENCE,
	EXCEPTION,
	RUN,
	TAKEN_IN_AS_IMPORTED,
	mark_dealt_with,
	run_take_in,
	start_take_in,
	undo_imported_batch,
	undo_in_the_background,
	without_block_markers,
)

# A picture of one pixel, as a store would hand one out.
PIXEL = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def picture_of(address):
	"""A picture of one pixel, of a colour of its own for each address, so that no two share a file."""
	from PIL import Image

	colour = tuple(hashlib.sha1(address.encode()).digest()[:3])
	out = io.BytesIO()
	Image.new("RGB", (1, 1), colour).save(out, format="PNG")
	return out.getvalue()


class StandInPictures:
	"""Hands out a picture for every address on the store's own host, and refuses the rest."""

	def __init__(self, refuse=()):
		self.refuse = set(refuse)
		self.unreachable = False
		self.asked = []
		self.given = {}  # address: (content, kind), for a picture other than the usual one
		self.on_read = None

	def read_picture(self, address):
		self.asked.append(address)
		if self.on_read:
			self.on_read(address)
		if self.unreachable:
			raise StoreUnreachable("SSLError")
		if address in self.refuse or not address.startswith("https://shop.example.com/"):
			raise StoreRefused(0, "The picture is not at the store's own address.")
		content, kind = self.given.get(address) or (picture_of(address), "image/png")
		return Picture(content=content, kind=kind, file_name=address.rsplit("/", 1)[-1])


class ImportedCase(TakeInCase):
	def setUp(self):
		super().setUp()
		if not take_in_imported._pim_takes_imports():
			self.skipTest("this cetech_pim does not mark imported products yet")
		self.pictures = StandInPictures()
		patcher = patch.object(frappe, "log_error")
		self.log_error = patcher.start()
		self.addCleanup(patcher.stop)

	def new_run(self, with_pictures=1):
		run = frappe.get_doc(
			{
				"doctype": RUN,
				"external_instance": self.store,
				"status": "Waiting",
				"with_pictures": with_pictures,
			}
		)
		run.flags.from_take_in = True
		run.insert(ignore_permissions=True)
		return run.name

	def take_in(self, with_pictures=1, batch_size=None):
		run = self.new_run(with_pictures)
		status = run_take_in(run, client=self.pictures, commit=False, batch_size=batch_size)
		return frappe.get_doc(RUN, run), status

	def model_of(self, number):
		return frappe.db.get_value(
			MAPPING,
			{"external_instance": self.store, "external_id": str(number), "external_entity_type": "product"},
			"internal_name",
		)

	def exceptions(self, number=None, **filters):
		filters["external_instance"] = self.store
		if number is not None:
			filters["store_product"] = f"{self.store}-{number}"
		return frappe.get_all(
			EXCEPTION,
			filters=filters,
			fields=["name", "what_kind", "held_back", "state", "written_at_store", "reason", "pim_product"],
		)

	def counts(self):
		doctypes = [
			MODEL,
			"PIM SKU",
			"Item",
			MAPPING,
			"PIM Localized Content",
			"PIM Product Media",
			EXCEPTION,
			"File",
		]
		if frappe.db.table_exists(EVIDENCE):
			doctypes.append(EVIDENCE)
		return {doctype: frappe.db.count(doctype) for doctype in doctypes}

	def rake(self, number=1, sku=None, **extra):
		"""A simple product in a mapped category, with a mapped brand and a picture."""
		fields = {
			"name": f"Garden Rake {number} – strong steel",  # noqa: RUF001 (the en dash the store uses)
			"categories": [{"id": 40, "name": "Garden"}],
			"short_description": "<p>A <b>strong</b> rake.</p>",
			"description": "<p>Steel head, wooden handle.</p>",
			"images": [{"id": 9, "src": f"https://shop.example.com/rake-{number}.png", "alt": ""}],
		}
		return product(number, sku or f"RAKE-{number}", **{**fields, **extra})

	def map_garden(self, brand=True):
		build_map(self.store)
		self.mapped("Category", "40", pim_family=self.plain)
		if brand:
			if not frappe.db.exists("Brand", "Takein Test Brand"):
				frappe.get_doc({"doctype": "Brand", "brand": "Takein Test Brand"}).insert()
			self.mapped("Brand", "5", brand="Takein Test Brand")


class TestTakingInAsImported(ImportedCase):
	def test_a_simple_product_becomes_an_imported_draft_with_its_text_picture_and_linked_item(self):
		self.run_with(StandInStore([self.rake(1)]))
		self.map_garden()
		item = make_item("RAKE-1", item_name="Garden Rake 1")
		item_modified = frappe.db.get_value("Item", "RAKE-1", "modified")
		run, status = self.take_in()
		self.assertEqual(status, "Finished")
		model = self.model_of(1)
		row = frappe.db.get_value(
			MODEL,
			model,
			["product_name", "product_family", "brand", "editorial_state", "imported_state", "imported_from"],
			as_dict=True,
		)
		# The store's name, whole (Frank, 5 Dec 2026).
		self.assertEqual(row.product_name, "Garden Rake 1 \u2013 strong steel")
		self.assertEqual(row.product_family, self.plain)
		self.assertEqual(row.brand, "Takein Test Brand")
		self.assertEqual(row.editorial_state, "Draft")
		self.assertEqual(row.imported_state, "Imported, not yet refined")
		self.assertEqual(row.imported_from, self.store)
		text = frappe.db.get_value(
			"PIM Localized Content",
			{"product_model": model},
			["title", "short_description", "long_description", "slug"],
			as_dict=True,
		)
		if text:
			self.assertEqual(text.title, "Garden Rake 1 – strong steel")  # noqa: RUF001
			self.assertEqual(text.short_description, "A strong rake.")
			self.assertIn("Steel head", text.long_description)
			self.assertEqual(text.slug, "product-1")
		self.assertTrue(
			frappe.db.exists("PIM Product Media", {"product_model": model, "media_role": "primary_image"})
		)
		sku = frappe.db.get_value(
			"PIM SKU", {"product_model": model}, ["erp_item", "item_made_by_pim"], as_dict=True
		)
		self.assertEqual((sku.erp_item, sku.item_made_by_pim), (item.name, 0))
		self.assertEqual(frappe.db.get_value("Item", "RAKE-1", "modified"), item_modified)
		self.assertEqual(
			frappe.db.get_value(PRODUCT, f"{self.store}-1", "intake_state"), TAKEN_IN_AS_IMPORTED
		)
		self.assertEqual(
			(run.taken_in, run.held_back, run.items_linked, run.items_made, run.pictures_taken),
			(1, 0, 1, 0, 1),
		)
		self.assertEqual(run.shop_products, 1)
		batch = frappe.get_doc(BATCH, {"take_in_run": run.name})
		self.assertEqual((batch.action, batch.item_count), ("Take In As Imported", 1))

	def test_without_an_item_of_that_code_the_pim_makes_the_item(self):
		self.run_with(StandInStore([self.rake(2)]))
		self.map_garden()
		run, _status = self.take_in()
		sku = frappe.db.get_value(
			"PIM SKU",
			{"product_model": self.model_of(2)},
			["erp_item", "sku_code", "item_made_by_pim"],
			as_dict=True,
		)
		self.assertEqual((sku.erp_item, sku.item_made_by_pim), (sku.sku_code, 1))
		self.assertEqual((run.items_linked, run.items_made), (0, 1))

	def test_a_product_whose_category_is_not_confirmed_is_held_back_with_the_suggestion(self):
		self.run_with(
			StandInStore(
				[product(3, "", name="Drill Bits Set", categories=[{"id": 43, "name": "Drill Bits"}])]
			)
		)
		build_map(self.store)
		self.assertEqual(frappe.db.get_value(LINE, f"{self.store}-c-43", "state"), "Suggested")
		run, _status = self.take_in()
		self.assertFalse(self.model_of(3))
		held = self.exceptions(3)
		self.assertEqual(
			[(e.what_kind, e.held_back, e.state) for e in held], [("Category Not Mapped", 1, "Open")]
		)
		self.assertIn("Drill Bits", held[0].reason)
		self.assertIn("not confirmed", held[0].reason)
		self.assertEqual((run.taken_in, run.held_back), (0, 1))
		self.assertEqual(frappe.db.get_value(PRODUCT, f"{self.store}-3", "intake_state"), "Waiting")

		# Once a person confirms the line, the next run takes it in and closes the exception.
		self.mapped("Category", "43", pim_family=self.plain)
		run, _status = self.take_in()
		self.assertTrue(self.model_of(3))
		self.assertEqual(frappe.db.get_value(EXCEPTION, held[0].name, "state"), "Dealt With")
		self.assertEqual(run.taken_in, 1)

	def test_what_cannot_be_read_is_kept_as_written_and_listed(self):
		self.bits_product(sizes=("50mm", "half an inch"))
		run, _status = self.take_in()
		model = self.model_of(2)
		self.assertTrue(model)
		skus = frappe.get_all("PIM SKU", filters={"product_model": model}, fields=["name", "variant_label"])
		self.assertEqual(len(skus), 2)
		self.assertIn("Size: half an inch", {sku.variant_label for sku in skus})
		listed = self.exceptions(2)
		kinds = {e.what_kind for e in listed}
		self.assertIn("Choice Not Read", kinds)
		self.assertIn("Brand Not Mapped", kinds)
		unread = next(e for e in listed if "half an inch" in (e.written_at_store or ""))
		self.assertIn("not a number with a unit", unread.reason)
		self.assertEqual(unread.pim_product, model)
		self.assertFalse(any(e.held_back for e in listed))
		self.assertEqual(run.taken_in, 1)

	def test_items_get_their_values_from_plural_unit_words(self):
		# The staging shop writes "2600 Watts", "4 Liters", "50 Millimeters": none was read before.
		self.bits_product(sizes=("50 Millimeters", "60 millimetres"))
		self.take_in()
		model = self.model_of(2)
		values = frappe.get_all(
			"PIM Product Attribute Value",
			filters={"parenttype": "PIM SKU", "attribute": self.size},
			fields=["parent", "measurement_value", "measurement_uom"],
		)
		mine = {
			(row.measurement_value, row.measurement_uom)
			for row in values
			if frappe.db.get_value("PIM SKU", row.parent, "product_model") == model
		}
		self.assertEqual(mine, {(50.0, "Millimeter"), (60.0, "Millimeter")})
		self.assertFalse(self.exceptions(2, what_kind="Choice Not Read"))

	def test_a_long_address_name_is_cut_at_a_hyphen_and_listed(self):
		# Seen on the staging shop: two products whose address name was longer than the PIM takes.
		rake = self.rake(14, slug="garden-hand-tool-set-" + "-".join(["short-garden-rake-and-fork"] * 8))
		self.run_with(StandInStore([rake]))
		self.map_garden()
		self.take_in()
		slug = frappe.db.get_value("PIM Localized Content", {"product_model": self.model_of(14)}, "slug")
		if slug is not None:
			self.assertLessEqual(len(slug), 140)
			self.assertFalse(slug.endswith("-"))
			self.assertTrue(slug.startswith("garden-hand-tool-set-short-garden-rake"))
		said = self.exceptions(14, what_kind="Text Kept as Written")[0].reason
		self.assertIn("longer than the PIM takes in a web path (140 letters), so it was cut", said)
		self.assertNotRegex(said, r"(?i)slug")

	def test_a_grouped_product_is_held_back_and_said_so(self):
		self.run_with(StandInStore([product(4, "", "grouped", categories=[{"id": 40, "name": "Garden"}])]))
		self.map_garden()
		run, _status = self.take_in()
		self.assertEqual([e.what_kind for e in self.exceptions(4)], ["Not a Single Product"])
		self.assertEqual(run.held_back, 1)

	def test_a_second_product_of_the_same_name_gets_its_store_number_and_is_listed(self):
		first, second = self.rake(5), self.rake(6)
		second["name"] = first["name"]
		self.run_with(StandInStore([first, second]))
		self.map_garden()
		self.take_in()
		self.assertEqual(
			frappe.db.get_value(MODEL, self.model_of(6), "product_name"),
			"Garden Rake 5 \u2013 strong steel (6)",
		)
		self.assertEqual([e.what_kind for e in self.exceptions(6)], ["Name Changed"])

	def test_a_picture_that_cannot_be_read_is_listed_and_the_product_still_comes_in(self):
		rake = self.rake(7)
		rake["images"].append({"id": 10, "src": "https://elsewhere.example.com/rake.png"})
		self.run_with(StandInStore([rake]))
		self.map_garden()
		run, _status = self.take_in()
		self.assertTrue(self.model_of(7))
		listed = self.exceptions(7, what_kind="Picture Not Taken In")
		self.assertEqual([e.written_at_store for e in listed], ["https://elsewhere.example.com/rake.png"])
		self.assertEqual((run.pictures_taken, run.pictures_not_taken), (1, 1))

	def test_without_pictures_none_is_read_and_a_later_run_fetches_them_once(self):
		self.run_with(StandInStore([self.rake(8)]))
		self.map_garden()
		self.take_in(with_pictures=0)
		model = self.model_of(8)
		self.assertEqual(self.pictures.asked, [])
		self.assertFalse(frappe.db.exists("PIM Product Media", {"product_model": model}))
		kept = self.exceptions(8, what_kind="Pictures Not Fetched Yet")
		self.assertEqual([e.written_at_store for e in kept], ["https://shop.example.com/rake-8.png"])

		run, _status = self.take_in(with_pictures=1)
		self.assertEqual((run.already_taken_in, run.pictures_taken), (1, 1))
		self.assertTrue(
			frappe.db.exists("PIM Product Media", {"product_model": model, "media_role": "primary_image"})
		)
		self.assertEqual(frappe.db.get_value(EXCEPTION, kept[0].name, "state"), "Dealt With")
		before = self.counts()
		self.take_in(with_pictures=1)
		self.assertEqual(self.counts(), before)

	def test_pictures_the_store_cannot_hand_out_now_are_kept_and_fetched_later(self):
		self.run_with(StandInStore([self.rake(13)]))
		self.map_garden()
		self.pictures.unreachable = True
		run, _status = self.take_in()
		model = self.model_of(13)
		self.assertTrue(model)
		kept = self.exceptions(13, what_kind="Pictures Not Fetched Yet")
		self.assertEqual(len(kept), 1)
		self.assertIn("certificate", kept[0].reason)
		self.assertEqual(run.pictures_not_taken, 1)
		# Still not reachable: nothing is written.
		before = self.counts()
		self.take_in()
		self.assertEqual(self.counts(), before)
		# Reachable again: fetched once, kept with the batch that made the product.
		self.pictures.unreachable = False
		self.take_in()
		self.assertEqual(frappe.db.count("PIM Product Media", {"product_model": model}), 1)
		self.assertEqual(frappe.db.get_value(EXCEPTION, kept[0].name, "state"), "Dealt With")
		batch = frappe.db.get_value(PRODUCT, f"{self.store}-13", "intake_batch")
		self.assertEqual(undo_imported_batch(batch), "Undone")
		self.assertFalse(frappe.db.exists(MODEL, model))
		self.assertFalse(frappe.db.exists("PIM Product Media", {"product_model": model}))

	def test_an_item_already_another_products_is_listed_and_not_linked_twice(self):
		# Two store products with one SKU: the first taken in gets the Item, the second is listed.
		self.run_with(StandInStore([self.rake(9), self.rake(10, sku="RAKE-9")]))
		self.map_garden()
		make_item("RAKE-9")
		run, _status = self.take_in()
		listed = self.exceptions(what_kind="Item Not Taken In")
		self.assertEqual(len(listed), 1)
		self.assertIn("RAKE-9", listed[0].reason)
		self.assertEqual(frappe.db.count("PIM SKU", {"erp_item": "RAKE-9"}), 1)
		self.assertEqual((run.taken_in, run.items_linked, run.items_not_taken_in), (2, 1, 1))

	def test_the_stores_name_is_kept_whole(self):
		# Before, "Wall Plug (M12) - 1pcs" came in as "Wall Plug", and its M14 brother as
		# "Wall Plug (10144)": they differed only by number (rehearsal of 5 Dec 2026).
		self.run_with(
			StandInStore(
				[
					self.rake(31, name="Wall Plug (M12) - 1pcs"),
					self.rake(32, name="Wall Plug (M14) - 1pcs"),
					self.rake(33, name="Wall Plug (M14) - 1pcs"),
				]
			)
		)
		self.map_garden()
		self.take_in()
		names = [frappe.db.get_value(MODEL, self.model_of(n), "product_name") for n in (31, 32, 33)]
		# Two of one name in one family: the second keeps the whole name, with its number at the store.
		self.assertEqual(
			names, ["Wall Plug (M12) - 1pcs", "Wall Plug (M14) - 1pcs", "Wall Plug (M14) - 1pcs (33)"]
		)
		self.assertFalse(self.exceptions(31, what_kind="Name Changed"))
		self.assertFalse(self.exceptions(32, what_kind="Name Changed"))
		self.assertEqual(len(self.exceptions(33, what_kind="Name Changed")), 1)

	def test_a_name_longer_than_the_pim_takes_is_cut_between_two_words_and_listed(self):
		long_name = "Coach Screw Hex Lag Screw " + " ".join(["Heavy-Duty Corrosion-Resistant Steel"] * 5)
		# No space in its first 141 letters (review of 0.13.3: it came out one letter too long, and
		# the PIM refused it).
		part_number = "HSS-" + "0123456789" * 15
		self.run_with(StandInStore([self.rake(34, name=long_name), self.rake(35, name=part_number)]))
		self.map_garden()
		self.take_in()
		name = frappe.db.get_value(MODEL, self.model_of(34), "product_name")
		self.assertLessEqual(len(name), 140)
		self.assertTrue(long_name.startswith(name + " "), name)
		kept = self.exceptions(34, what_kind="Text Kept as Written")
		self.assertEqual([e.written_at_store for e in kept], [long_name])
		self.assertEqual(frappe.db.get_value(MODEL, self.model_of(35), "product_name"), part_number[:140])
		self.assertFalse(self.exceptions(35, what_kind="Could Not Be Taken In"))

	def test_a_name_or_web_path_is_cut_to_the_limit_at_most(self):
		cut, web_path = take_in_imported.cut_at_a_word, take_in_imported.web_path
		for length in (140, 141, 142, 200):
			no_space = "x" * length
			self.assertEqual(cut(no_space, 140), no_space[:140], length)
			self.assertEqual(web_path(no_space), (no_space[:140], length > 140), length)
		self.assertEqual(cut("x" * 150 + " tail", 140), "x" * 140)
		self.assertEqual(cut("x" * 139 + " tail", 140), "x" * 139)
		# The space just after the limit: all 140 letters before it.
		self.assertEqual(cut("x" * 140 + " tail", 140), "x" * 140)
		# A second product of the same name: its store number fits too.
		self.assertEqual(len(cut("x" * 200, 140 - len(" (33)")) + " (33)"), 140)
		self.assertEqual(web_path("ab-" + "x" * 150), ("ab-" + "x" * 137, True))

	def test_html_codes_and_wordpress_block_markers_are_left_out(self):
		# As the staging shop hands them out (5 Dec 2026).
		bearing = self.rake(
			36,
			name="Deep Groove Ball Bearing 6200Z (2&quot; diameter) - XH&amp;ZPI",
			short_description="<p>Red &amp; Black, it&#8217;s 5M&nbsp;long</p>",
			description=(
				"<p><!-- wp:heading --></p>\n"
				'<h2 class="wp-block-heading">Durable and Reliable</h2>\n'
				"<p><!-- /wp:heading --></p>\n"
				'<p><!-- wp:paragraph {"style":{"elements":{"link":{"color":{"text":"black"}}}}} --></p>\n'
				"<p>Steel balls, double shielded.</p>\n"
				"<p><!-- /wp:paragraph --></p>\n"
				"<!-- wp:list --><ul><li>Quiet</li></ul><!-- /wp:list -->\n"
				# As 1,077 of the staging shop's products have it: the first item's marker after the
				# list's own tag, with a closing paragraph tag that closes nothing, and the last
				# item's marker in a paragraph never closed before the end of the list.
				"<p><!-- wp:list --></p>\n"
				'<ul class="wp-block-list"><!-- wp:list-item --></p>\n'
				"<li>Shielded</li>\n"
				"<p><!-- /wp:list-item --></p>\n"
				"<p><!-- wp:list-item --></p>\n"
				"<li>Sealed</li>\n"
				"<p><!-- /wp:list-item --></ul>\n"
				"<p><!-- /wp:list --></p>"
			),
			categories=[{"id": 40, "name": "Garden &amp; Outdoor"}],
		)
		# The take-in writes a product's text in the PIM's main language. setUp saves the PIM's
		# settings, which the PIM refuses without one, so the text is there to be checked.
		self.assertTrue(frappe.db.get_single_value("PIM Settings", "primary_locale"))
		self.run_with(StandInStore([bearing]))
		self.map_garden()
		self.take_in()
		whole = 'Deep Groove Ball Bearing 6200Z (2" diameter) - XH&ZPI'
		line = frappe.db.get_value(PRODUCT, f"{self.store}-36", ["title", "categories"], as_dict=True)
		self.assertEqual((line.title, line.categories), (whole, "Garden & Outdoor"))
		model = self.model_of(36)
		self.assertEqual(frappe.db.get_value(MODEL, model, "product_name"), whole)
		text = frappe.db.get_value(
			"PIM Localized Content",
			{"product_model": model},
			["title", "short_description", "long_description"],
			as_dict=True,
		)
		self.assertTrue(text, "the take-in wrote no text in the main language")
		self.assertEqual(text.title, whole)
		self.assertEqual(text.short_description, "Red & Black, it\u2019s 5M long")
		self.assertNotIn("wp:", text.long_description)
		self.assertNotIn("<!--", text.long_description)
		self.assertNotIn("<p></p>", text.long_description.replace(" ", ""))
		for kept in (
			"Durable and Reliable</h2>",
			"<p>Steel balls, double shielded.</p>",
			"<li>Quiet</li>",
			"<li>Shielded</li>",
			"<li>Sealed</li>",
		):
			self.assertIn(kept, text.long_description)
		if not frappe.db.table_exists(EVIDENCE):
			self.skipTest("this cetech_pim keeps no evidence for write-ups: the evidence was not checked")
		evidence = frappe.db.get_value(EVIDENCE, {"product_model": model}, "text") or ""
		self.assertIn("Red & Black, it\u2019s 5M long", evidence)
		self.assertNotIn("&amp;", evidence)

	def test_block_markers_go_with_the_half_paragraph_round_them(self):
		# Seen on the laptop, 5 Dec 2026: the PIM kept that half as an empty paragraph at the top
		# or the bottom of the lists of 22 of 228 products.
		self.assertEqual(
			without_block_markers('<ul class="wp-block-list"><!-- wp:list-item --></p>\n<li>A</li>\n</ul>'),
			'<ul class="wp-block-list">\n<li>A</li>\n</ul>',
		)
		self.assertEqual(
			without_block_markers("<ol><!-- wp:list-item --> </p><li>B</li></ol>"), "<ol><li>B</li></ol>"
		)
		self.assertEqual(
			without_block_markers("<ul><li>C</li>\n<p><!-- /wp:list-item --></ul>"), "<ul><li>C</li>\n</ul>"
		)
		# Of a list inside a list item, too.
		self.assertEqual(
			without_block_markers("<li>D<ul><li>E</li></ul>\n<p><!-- /wp:list-item --></li>"),
			"<li>D<ul><li>E</li></ul>\n</li>",
		)
		# A closing paragraph tag that closes a paragraph is kept.
		self.assertEqual(
			without_block_markers("<p>Strong<br><!-- /wp:paragraph --></p>"), "<p>Strong<br></p>"
		)
		self.assertEqual(
			without_block_markers("<p>Set includes:<!-- wp:list --></p>"), "<p>Set includes:</p>"
		)
		# A paragraph opened by one marker and closed after another keeps the shop's words between
		# them (WoodMart's button, 3 of the staging shop's products).
		button = without_block_markers(
			"<p><!-- wp:wd/button --><br />\n"
			'<a class="btn"><span>Read more</span></a><br />\n'
			"<!-- /wp:wd/button --></div>\n"
			"<p><!-- /wp:wd/collapsible-content --></p>\n"
		)
		self.assertIn("<span>Read more</span>", button)
		self.assertNotIn("wp:", button)

	def test_only_products_the_shop_has_published_are_taken_in(self):
		# Frank, 5 Dec 2026: staging has 810 products pending review, 66 drafts and 1 private one.
		shop = [
			self.rake(41),
			self.rake(42, status="pending"),
			self.rake(43, status="draft"),
			self.rake(44, status="private"),
			self.rake(45, status="future"),
		]
		self.run_with(StandInStore(shop))
		self.map_garden()
		run, _status = self.take_in()
		self.assertTrue(self.model_of(41))
		self.assertFalse(any(self.model_of(n) for n in (42, 43, 44, 45)))
		self.assertEqual((run.taken_in, run.held_back), (1, 4))
		held = {
			n: [(e.what_kind, e.held_back, e.state, e.written_at_store) for e in self.exceptions(n)]
			for n in (42, 43, 44, 45)
		}
		self.assertEqual(
			held,
			{
				42: [("Not Published at the Store", 1, "Open", "Pending review")],
				43: [("Not Published at the Store", 1, "Open", "Draft")],
				44: [("Not Published at the Store", 1, "Open", "Private")],
				45: [("Not Published at the Store", 1, "Open", "Scheduled")],
			},
		)
		reason = self.exceptions(42)[0].reason
		self.assertIn("At the store this product is marked Pending review, not published", reason)
		# Who brings the products in again, and which run takes it in (the wording check of 0.13.3, F11).
		self.assertTrue(
			reason.endswith(
				"If it is to be sold, whoever looks after the shop publishes it there; then a PIM Manager or "
				"System Manager presses Bring in products on the Store Connection, and the next run of Take "
				"in as imported takes it in. If it is not to be sold, nothing needs doing."
			),
			reason,
		)
		# A product with no status is not "marked no status" (review of 0.13.3, finding 9).
		self.assertEqual(take_in_imported.status_in_words(None), "No status")
		self.assertEqual(take_in_imported.status_in_words("trash"), "In the bin")
		none = take_in_imported.not_published_reason(None)
		self.assertTrue(
			none.startswith("At the store this product has no status, so it was not taken in: "), none
		)
		self.assertNotIn("marked", none)
		self.assertEqual(none.split(": ", 1)[1], reason.split(": ", 1)[1])
		# Nothing of them was read from the store.
		self.assertEqual(self.pictures.asked, ["https://shop.example.com/rake-41.png"])

		# Once the shop publishes it and its products are brought in again, the next run takes it in.
		shop[1] = self.rake(42)
		self.run_with(StandInStore(shop))
		run, _status = self.take_in()
		self.assertTrue(self.model_of(42))
		self.assertEqual(
			[e.state for e in self.exceptions(42, what_kind="Not Published at the Store")], ["Dealt With"]
		)
		self.assertEqual((run.taken_in, run.already_taken_in, run.held_back), (1, 1, 3))

	def test_a_choice_named_by_its_option_alone_is_compared_with_its_products_name(self):
		# The staging shop names every variation by its choices alone ("Gold"). Its Item 21420,
		# "OXFORD Stainless Steel Door Hinges Gold", was said to have little in common with "Gold".
		hinge = product(
			60,
			"",
			"variable",
			name="OXFORD Stainless Steel Door Hinges",
			categories=[{"id": 40, "name": "Garden"}],
			attributes=[{"id": 3, "name": "Colour", "slug": "pa_colour", "options": ["Gold", "Silver"]}],
		)
		choices = [
			{
				"id": number,
				"name": colour,
				"sku": sku,
				"regular_price": "5",
				"status": "publish",
				"attributes": [{"id": 3, "name": "Colour", "slug": "pa_colour", "option": colour}],
			}
			for number, colour, sku in ((601, "Gold", "HINGE-GOLD"), (602, "Silver", "HINGE-SILVER"))
		]
		self.run_with(StandInStore([hinge], {60: choices}))
		self.map_garden()
		make_item("HINGE-GOLD", item_name="OXFORD Stainless Steel Door Hinges Gold")
		make_item("HINGE-SILVER", item_name="Office swivel chair")
		run, _status = self.take_in()
		self.assertEqual(run.items_linked, 2)
		listed = self.exceptions(60, what_kind="Check the Linked Item")
		# Only the Item that really is something else is said, with the choice's whole name.
		self.assertEqual(
			[e.written_at_store for e in listed],
			["OXFORD Stainless Steel Door Hinges Silver / Office swivel chair"],
		)

	def test_a_product_that_fails_is_held_back_whole_and_the_others_come_in(self):
		self.run_with(StandInStore([self.rake(11), self.rake(12)]))
		self.map_garden()
		real = take_in_imported._text

		def failing(model, record, plan, made, notes):
			if record.get("id") == 11:
				raise RuntimeError("the disk is full")
			return real(model, record, plan, made, notes)

		with patch.object(take_in_imported, "_text", failing):
			run, _status = self.take_in()
		self.assertFalse(self.model_of(11))
		self.assertFalse(frappe.db.exists(MODEL, {"product_name": "Garden Rake 11 \u2013 strong steel"}))
		self.assertTrue(self.model_of(12))
		held = self.exceptions(11)
		self.assertEqual([(e.what_kind, e.held_back) for e in held], [("Could Not Be Taken In", 1)])
		self.assertIn("Error Log", held[0].reason)
		self.assertEqual((run.taken_in, run.held_back, run.pictures_taken), (1, 1, 1))
		self.assertEqual(frappe.get_doc(BATCH, {"take_in_run": run.name}).item_count, 1)


class TestShortTransactions(ImportedCase):
	"""Found by the review of 4 Dec 2026: a batch of 50 products was one transaction, pictures and all,
	so the PIM's code counters stayed locked for minutes; a picture the site could not open held its
	product back; a failed run's Error Log went with the rollback."""

	def test_each_product_is_kept_on_its_own_and_its_pictures_are_read_before_it_is_written(self):
		self.run_with(StandInStore([self.rake(1), self.rake(2), self.rake(3)]))
		self.map_garden()
		run = self.new_run()
		start = frappe.db.count(MODEL)
		kept = []  # at each commit: PIM products, the run's last product looked at, its count taken in
		reads = []  # at each picture read: PIM products now, and at the last commit

		def commit(*args, **kwargs):
			place, taken_in = frappe.db.get_value(RUN, run, ["last_store_product", "taken_in"])
			kept.append((frappe.db.count(MODEL) - start, place, taken_in))

		self.pictures.on_read = lambda address: reads.append(
			(address, frappe.db.count(MODEL) - start, kept[-1][0] if kept else 0)
		)
		with patch.object(frappe.db, "commit", commit):
			self.assertEqual(run_take_in(run, client=self.pictures, commit=True), "Finished")
		self.assertEqual(len(reads), 3)
		for address, now, committed in reads:
			self.assertEqual(now, committed, f"{address} was read while a product was written and not kept")
		for number in (1, 2, 3):
			self.assertIn((number, f"{self.store}-{number}", number), kept)
		self.assertEqual(frappe.db.get_value(RUN, run, ["taken_in", "batches_made"]), (3, 1))
		self.assertEqual(frappe.get_doc(BATCH, {"take_in_run": run}).item_count, 3)

	def test_a_picture_the_site_cannot_open_is_listed_and_the_product_comes_in(self):
		broken = "https://shop.example.com/broken.jpg"
		rake = self.rake(20)
		rake["images"].append({"id": 11, "src": broken})
		self.run_with(StandInStore([rake]))
		self.map_garden()
		self.pictures.given[broken] = (b"<html>Not found</html>", "image/jpeg")
		run, _status = self.take_in()
		self.assertTrue(self.model_of(20))
		listed = self.exceptions(20, what_kind="Picture Not Taken In")
		self.assertEqual([e.written_at_store for e in listed], [broken])
		self.assertIn("the file could not be opened as a picture", listed[0].reason)
		self.assertEqual(
			(run.taken_in, run.held_back, run.pictures_taken, run.pictures_not_taken), (1, 0, 1, 1)
		)

	def test_a_failed_runs_error_log_is_written_after_the_rollback(self):
		self.run_with(StandInStore([self.rake(1)]))
		run = self.new_run(with_pictures=0)
		order = []
		self.log_error.side_effect = lambda *args, **kwargs: order.append("Error Log")

		def rollback(*args, **kwargs):
			if not kwargs.get("save_point"):
				order.append("rollback")

		with (
			patch.object(frappe.db, "commit", lambda *args, **kwargs: order.append("commit")),
			patch.object(frappe.db, "rollback", rollback),
			patch.object(take_in_imported, "_next_rows", side_effect=RuntimeError("the database went away")),
		):
			self.assertEqual(run_take_in(run, client=self.pictures, commit=True), "Failed")
		self.assertEqual(order[-3:], ["rollback", "Error Log", "commit"])
		self.assertIn("the database went away", frappe.db.get_value(RUN, run, "error"))


class TestPossiblyAlreadyInThePIM(ImportedCase):
	"""Found by the review of 4 Dec 2026: a product the PIM already had was made a second time."""

	def pim_rake(self, code="RAKE-30"):
		"""A product entered in the PIM by hand, with an item whose ERPNext Item has this code."""
		model = make_model("takein_pim_rake", "Garden Rake Thirty", self.plain, no_manufacturer_model=1).name
		make_sku(model, make_item(code).name)
		return model

	def possibly(self, number):
		return self.exceptions(number, what_kind="Possibly Already in the PIM")

	def test_a_product_whose_sku_is_in_the_pim_is_held_back_and_names_the_pim_product(self):
		model = self.pim_rake("RAKE-30")
		self.run_with(StandInStore([self.rake(30)]))
		self.map_garden()
		self.assertEqual(frappe.db.get_value(PRODUCT, f"{self.store}-30", "match_status"), "Matched")
		before = self.counts()
		run, _status = self.take_in()
		self.assertFalse(self.model_of(30))
		listed = self.possibly(30)
		self.assertEqual(len(listed), 1)
		self.assertEqual((listed[0].held_back, listed[0].pim_product), (1, model))
		self.assertEqual(listed[0].written_at_store, "RAKE-30")
		self.assertIn(
			f"its SKU at the store, RAKE-30, is in the PIM, on Garden Rake Thirty ({model})", listed[0].reason
		)
		self.assertIn("Intake > Match to another PIM product", listed[0].reason)
		self.assertIn("Intake > Take in as new", listed[0].reason)
		self.assertEqual((run.taken_in, run.held_back), (0, 1))
		self.assertEqual(
			{k: v for k, v in self.counts().items() if k != EXCEPTION},
			{k: v for k, v in before.items() if k != EXCEPTION},
		)
		self.assertEqual(self.pictures.asked, [])

	def test_a_choice_whose_sku_is_in_the_pim_holds_its_product_back(self):
		model = self.pim_rake("RAKE-30")
		rake = self.rake(35, type="variable")
		self.run_with(
			StandInStore(
				[rake],
				{
					35: [
						{
							"id": 351,
							"sku": "RAKE-30",
							"regular_price": "5",
							"status": "publish",
							"attributes": [],
						}
					]
				},
			)
		)
		self.map_garden()
		run, _status = self.take_in()
		self.assertFalse(self.model_of(35))
		listed = self.possibly(35)
		self.assertEqual([e.pim_product for e in listed], [model])
		self.assertIn("the SKU of one of its choices at the store, RAKE-30, is in the PIM", listed[0].reason)
		self.assertEqual(run.held_back, 1)

	def test_more_than_one_or_a_suggestion_holds_it_back_too(self):
		model = self.pim_rake("RAKE-OTHER")
		sku = frappe.db.get_value("PIM SKU", {"product_model": model})
		self.run_with(StandInStore([self.rake(31), self.rake(32), self.rake(33), self.rake(34)]))
		self.map_garden()
		frappe.db.set_value(
			PRODUCT,
			f"{self.store}-31",
			{
				"match_status": "More Than One Possible",
				"possible_matches": f"PIM SKU: {sku}\nPIM Product Model: {model}",
			},
		)
		frappe.db.set_value(
			PRODUCT, f"{self.store}-32", {"suggestion": "Same Product", "suggested_model": model}
		)
		frappe.db.set_value(
			PRODUCT, f"{self.store}-33", {"suggestion": "Possibly the Same", "suggested_model": model}
		)
		run, _status = self.take_in()
		self.assertEqual((run.taken_in, run.held_back), (1, 3))
		self.assertTrue(self.model_of(34))
		self.assertIn("is in the PIM more than once, on Garden Rake Thirty", self.possibly(31)[0].reason)
		same = self.possibly(32)[0].reason
		self.assertIn(f"Suggest matches found it to be Garden Rake Thirty ({model})", same)
		self.assertIn("Intake > Confirm the suggested PIM product", same)
		self.assertIn("Suggest matches found it may be Garden Rake Thirty", self.possibly(33)[0].reason)

	def test_once_a_person_has_matched_it_the_line_is_closed(self):
		model = self.pim_rake("RAKE-30")
		self.run_with(StandInStore([self.rake(30)]))
		self.map_garden()
		self.take_in()
		confirm_matches([f"{self.store}-30"], pim_product=model)
		run, _status = self.take_in()
		name = self.possibly(30)[0].name
		state, note = frappe.db.get_value(EXCEPTION, name, ["state", "dealt_with_note"])
		self.assertEqual(state, "Dealt With")
		self.assertIn("A person has decided since: the store product is now Matched by a Person", note)
		self.assertEqual((run.already_in_pim, run.held_back), (1, 0))


class TestRunningItAgain(ImportedCase):
	def test_a_second_run_makes_nothing_twice(self):
		self.bits_product(sizes=("50mm", "half an inch"))
		self.run_with(
			StandInStore(
				[
					self.rake(1),
					product(3, "", name="Drill Bits Set", categories=[{"id": 43, "name": "Drill Bits"}]),
				]
			)
		)
		self.map_garden()
		first, _status = self.take_in()
		before = self.counts()
		second, status = self.take_in()
		self.assertEqual(status, "Finished")
		self.assertEqual(self.counts(), before)
		self.assertEqual(
			(
				second.taken_in,
				second.already_taken_in,
				second.held_back,
				second.exceptions_listed,
				second.batches_made,
			),
			(0, first.taken_in, first.held_back, 0, 0),
		)

	def test_a_product_changed_at_the_store_is_listed_once_and_left_as_it_is(self):
		self.run_with(StandInStore([self.rake(1)]))
		self.map_garden()
		self.take_in()
		model = self.model_of(1)
		self.store_changes(1, name="Garden Rake 1 – now in blue")  # noqa: RUF001
		name_before = frappe.db.get_value(MODEL, model, "product_name")
		run, _status = self.take_in()
		listed = self.exceptions(1, what_kind="Changed at the Store")
		self.assertEqual(len(listed), 1)
		self.assertIn("Nobody has refined it", listed[0].reason)
		# The second way says how much it undoes, and who does it.
		self.assertIn(
			"a PIM Manager can undo that batch (it removes all its products, up to 50)", listed[0].reason
		)
		self.assertEqual(listed[0].pim_product, model)
		self.assertEqual(run.changed_at_store, 1)
		self.assertEqual(frappe.db.get_value(MODEL, model, "product_name"), name_before)
		self.take_in()
		self.assertEqual(len(self.exceptions(1, what_kind="Changed at the Store")), 1)

	def test_a_change_dealt_with_is_not_listed_again_but_a_later_change_is(self):
		# Found by the review of 4 Dec 2026: it came back on every run after a Manager dealt with it.
		self.run_with(StandInStore([self.rake(1)]))
		self.map_garden()
		self.take_in()
		self.store_changes(1, name="Garden Rake 1 – now in blue")  # noqa: RUF001
		self.take_in()
		listed = self.exceptions(1, what_kind="Changed at the Store")
		mark_dealt_with([listed[0].name], note="Name changed by hand")
		run, _status = self.take_in()
		self.assertEqual(len(self.exceptions(1, what_kind="Changed at the Store")), 1)
		self.assertEqual(len(self.exceptions(1, what_kind="Changed at the Store", state="Open")), 0)
		self.assertEqual(run.exceptions_listed, 0)
		self.store_changes(1, name="Garden Rake 1 – now in red")  # noqa: RUF001
		self.take_in()
		now = self.exceptions(1, what_kind="Changed at the Store", state="Open")
		self.assertEqual(len(now), 1)
		self.assertNotEqual(now[0].name, listed[0].name)

	def store_changes(self, number, meta=None, **fields):
		"""The store's record as a later reading would bring it."""
		name = f"{self.store}-{number}"
		record = json.loads(frappe.db.get_value(PRODUCT, name, "store_record"))
		record.update(fields)
		if meta:
			record["meta_data"] = [
				*record.get("meta_data", []),
				*({"key": k, "value": v} for k, v in meta.items()),
			]
		frappe.db.set_value(PRODUCT, name, {"store_record": json.dumps(record), "content_hash": "read again"})

	def test_a_change_the_take_in_does_not_read_is_not_a_change(self):
		self.run_with(StandInStore([self.rake(1)]))
		self.map_garden()
		self.take_in()
		# A view counter, a theme setting, a price: none of them is what the take-in reads.
		self.store_changes(1, meta={"iawp_total_views": "8"}, regular_price="12.00")
		run, _status = self.take_in()
		self.assertEqual((run.already_taken_in, run.changed_at_store), (1, 0))
		self.assertFalse(self.exceptions(1, what_kind="Changed at the Store"))

	def test_the_stores_own_product_fields_are_kept_as_written_and_listed(self):
		rake = self.rake(1)
		rake["meta_data"] = [
			{"key": "key_benefits", "value": "Light; strong; rust-free"},
			{"key": "datasheet_url", "value": "https://shop.example.com/rake.pdf"},
			{"key": "warranty_period", "value": ""},
		]
		self.run_with(StandInStore([rake]))
		self.map_garden()
		self.take_in()
		listed = [
			e
			for e in self.exceptions(1, what_kind="Text Kept as Written")
			if "Key benefits" in e.written_at_store
		]
		self.assertEqual(len(listed), 1)
		self.assertEqual(
			listed[0].written_at_store,
			"Key benefits: Light; strong; rust-free\nDatasheet: https://shop.example.com/rake.pdf",
		)
		# A change to one of them is a change of the product.
		self.store_changes(1, meta={"key_benefits": "Light; strong"})
		run, _status = self.take_in()
		self.assertEqual(run.changed_at_store, 1)

	def test_a_new_choice_at_the_store_is_listed_as_a_change(self):
		self.bits_product()
		self.take_in()
		frappe.db.set_value(PRODUCT, f"{self.store}-22", "taken_in_hash", None)
		run, _status = self.take_in()
		self.assertEqual(run.changed_at_store, 1)
		self.assertIn(
			"new at the store", self.exceptions(2, what_kind="Changed at the Store")[0].written_at_store
		)

	def test_a_product_matched_by_a_person_or_left_for_later_is_not_taken_in(self):
		self.run_with(StandInStore([self.rake(1), self.rake(2)]))
		self.map_garden()
		frappe.db.set_value(PRODUCT, f"{self.store}-2", "intake_state", "Left for Later")
		run, _status = self.take_in()
		self.assertFalse(self.model_of(2))
		self.assertEqual((run.taken_in, run.left_for_later), (1, 1))

	def test_a_stopped_run_goes_on_from_where_it_stood(self):
		self.run_with(StandInStore([self.rake(1), self.rake(2), self.rake(3)]))
		self.map_garden()
		run = frappe.get_doc(
			{"doctype": RUN, "external_instance": self.store, "status": "Waiting", "with_pictures": 0}
		)
		run.flags.from_take_in = True
		run.insert(ignore_permissions=True)
		real = take_in_imported._one_product

		def stop_after_the_first(row, context):
			outcome = real(row, context)
			frappe.db.set_value(RUN, run.name, "stop_requested", 1)
			return outcome

		with patch.object(take_in_imported, "_one_product", stop_after_the_first):
			self.assertEqual(
				run_take_in(run.name, client=self.pictures, commit=False, batch_size=1), "Stopped"
			)
		self.assertEqual(frappe.db.get_value(RUN, run.name, "taken_in"), 1)
		self.assertEqual(frappe.db.get_value(RUN, run.name, "last_store_product"), f"{self.store}-1")
		self.assertEqual(run_take_in(run.name, client=self.pictures, commit=False, batch_size=1), "Finished")
		done = frappe.get_doc(RUN, run.name)
		self.assertEqual((done.taken_in, done.looked_at, done.batches_made), (3, 3, 3))
		self.assertTrue(all(self.model_of(n) for n in (1, 2, 3)))


class TestUndoingABatch(ImportedCase):
	def test_undo_removes_what_the_batch_made_and_keeps_an_item_that_was_there(self):
		self.run_with(StandInStore([self.rake(1), self.rake(2)]))
		self.map_garden(brand=False)
		make_item("RAKE-1")
		before = self.counts()
		run, _status = self.take_in()
		made_item = frappe.db.get_value("PIM SKU", {"product_model": self.model_of(2)}, "erp_item")
		self.assertTrue(self.exceptions(1))
		batch = frappe.db.get_value(BATCH, {"take_in_run": run.name})
		self.assertEqual(undo_imported_batch(batch), "Undone")
		self.assertEqual(self.counts(), before)
		self.assertTrue(frappe.db.exists("Item", "RAKE-1"))
		self.assertFalse(frappe.db.exists("Item", made_item))
		# The batch says what the undo removed and what it kept, and still what it had made.
		self.assertEqual(
			frappe.db.get_value(BATCH, batch, "undo_note"),
			"2 products removed, with their text, pictures and items; 1 ERPNext Item the PIM had made"
			" removed; 1 ERPNext Item that was there before kept.",
		)
		words = {row.store_product: row.made_in_words for row in frappe.get_doc(BATCH, batch).items}
		self.assertIn("Product: Garden Rake 1", words[f"{self.store}-1"])
		for number in (1, 2):
			row = frappe.db.get_value(
				PRODUCT,
				f"{self.store}-{number}",
				["intake_state", "match_status", "taken_in_hash"],
				as_dict=True,
			)
			self.assertEqual((row.intake_state, row.taken_in_hash), ("Waiting", None))
		self.assertEqual(frappe.db.get_value(BATCH, batch, "status"), "Undone")
		# The run's page says what was undone since; its own numbers stay as the run left them.
		page = frappe.get_doc(RUN, run.name)
		page.run_method("onload")
		self.assertEqual(page.get_onload().undone, {"batches": 1, "products": 2})
		self.assertEqual(frappe.db.get_value(RUN, run.name, "taken_in"), 2)
		# And it can be taken in again.
		again, _status = self.take_in()
		self.assertEqual(again.taken_in, 2)
		page = frappe.get_doc(RUN, again.name)
		page.run_method("onload")
		self.assertEqual(page.get_onload().undone, {"batches": 0, "products": 0})
		# Taken in again, they are in the PIM: the first run's page no longer counts them as out
		# of it (review of 0.13.3, finding 5).
		page = frappe.get_doc(RUN, run.name)
		page.run_method("onload")
		self.assertEqual(page.get_onload().undone, {"batches": 1, "products": 0})

	def test_undo_gives_the_variations_back_the_match_they_had_before(self):
		# After an undo the rehearsal of 5 Dec 2026 read every variation as "Not Matched Yet".
		hook = product(
			70,
			"",
			"variable",
			name="Wall Hook",
			categories=[{"id": 40, "name": "Garden"}],
			attributes=[
				{"id": 3, "name": "Colour", "slug": "pa_colour", "options": ["Gold", "Silver", "Bronze"]}
			],
		)
		choices = [
			{
				"id": number,
				"name": colour,
				"sku": sku,
				"regular_price": "5",
				"status": "publish",
				"attributes": [{"id": 3, "name": "Colour", "slug": "pa_colour", "option": colour}],
			}
			for number, colour, sku in (
				(701, "Gold", ""),
				(702, "Silver", "HOOK-SILVER"),
				(703, "Bronze", "HOOK-BRONZE"),
			)
		]
		make_item("HOOK-SILVER", item_name="Wall Hook Silver")
		self.run_with(StandInStore([hook], {70: choices}))
		self.map_garden()
		fields = [
			"match_status",
			"matched_doctype",
			"matched_record",
			"matched_by",
			"possible_matches",
			"erpnext_item",
		]

		def variations():
			return {
				number: frappe.db.get_value(PRODUCT, f"{self.store}-{number}", fields, as_dict=True)
				for number in (701, 702, 703)
			}

		before = variations()
		self.assertEqual(
			[before[n].match_status for n in (701, 702, 703)], ["No SKU", "No Match", "No Match"]
		)
		self.assertEqual(before[702].erpnext_item, "HOOK-SILVER")
		run, _status = self.take_in()
		self.assertEqual({row.match_status for row in variations().values()}, {"Matched"})
		self.assertEqual(undo_imported_batch(frappe.db.get_value(BATCH, {"take_in_run": run.name})), "Undone")
		self.assertEqual(variations(), before)
		self.assertTrue(frappe.db.exists("Item", "HOOK-SILVER"))
		# What an undo of 0.13.2 or before left, the upgrade puts right once.
		from cetech_commerce_bridge.patches.v0_13 import variations_matched_after_undo

		frappe.db.sql(
			f"""update `tab{PRODUCT}` set match_status = 'Not Matched Yet', matched_doctype = null,
			matched_record = null, matched_by = null where parent_product = %s""",
			f"{self.store}-70",
		)
		variations_matched_after_undo.execute()
		self.assertEqual(variations(), before)
		# Run a second time, it changes nothing (review of 0.13.3, finding 8).
		from cetech_commerce_bridge.tests.test_patches_v0_13 import what_the_patches_touch

		once = what_the_patches_touch()
		variations_matched_after_undo.execute()
		self.assertEqual(what_the_patches_touch(), once)

	def test_the_undo_button_starts_the_undo_in_the_background(self):
		self.run_with(StandInStore([self.rake(1)]))
		self.map_garden()
		run, _status = self.take_in()
		batch = frappe.db.get_value(BATCH, {"take_in_run": run.name})
		with patch.object(take_in_imported.frappe, "enqueue") as enqueue:
			self.assertEqual(undo_batch(batch), "Started")
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		self.assertEqual(enqueue.call_args.kwargs["batch"], batch)
		self.assertIn("Being undone", frappe.db.get_value(BATCH, batch, "undo_note"))
		self.assertTrue(self.model_of(1))
		with patch.object(frappe.db, "commit"):
			undo_in_the_background(batch)
		self.assertFalse(self.model_of(1))
		self.assertEqual(
			frappe.db.get_value(BATCH, batch, ["status", "undo_note"]),
			(
				"Undone",
				"1 product removed, with its text, pictures and items; 1 ERPNext Item the PIM had made removed.",
			),
		)

	def test_an_undo_that_fails_in_the_background_says_why_on_the_batch(self):
		self.run_with(StandInStore([self.rake(1)]))
		self.map_garden()
		run, _status = self.take_in()
		batch = frappe.db.get_value(BATCH, {"take_in_run": run.name})
		frappe.db.set_value(MODEL, self.model_of(1), "imported_state", "Refined after import")
		with patch.object(frappe.db, "commit"), patch.object(frappe.db, "rollback"):
			undo_in_the_background(batch)
		self.assertIn("did not go through", frappe.db.get_value(BATCH, batch, "undo_note"))
		self.assertEqual(frappe.db.get_value(BATCH, batch, "status"), "Done")

	def test_undo_is_refused_once_a_product_was_sent_for_review(self):
		self.run_with(StandInStore([self.rake(1)]))
		self.map_garden()
		run, _status = self.take_in()
		frappe.db.set_value(MODEL, self.model_of(1), "imported_state", "Refined after import")
		batch = frappe.db.get_value(BATCH, {"take_in_run": run.name})
		with self.assertRaises(frappe.ValidationError) as caught:
			undo_batch(batch)  # refused at once, before anything goes to the background
		self.assertIn("sent for review", str(caught.exception))
		self.assertTrue(self.model_of(1))
		self.assertEqual(frappe.db.get_value(BATCH, batch, "status"), "Done")


class TestUndoChecksFirst(ImportedCase):
	"""Found by the review of 4 Dec 2026: on PIM 0.20 the undo met the store's text kept as evidence,
	and a refusal part-way had already taken picture files off the disk."""

	def taken_in(self, *numbers):
		self.run_with(StandInStore([self.rake(number) for number in numbers]))
		self.map_garden(brand=False)
		run, _status = self.take_in()
		return frappe.db.get_value(BATCH, {"take_in_run": run.name})

	def picture_paths(self, model):
		return [
			frappe.get_doc("File", name).get_full_path()
			for name in frappe.get_all(
				"File", filters={"attached_to_doctype": MODEL, "attached_to_name": model}, pluck="name"
			)
		]

	def refused(self, batch):
		with self.assertRaises(frappe.ValidationError) as caught:
			undo_imported_batch(batch)
		self.assertEqual(frappe.db.get_value(BATCH, batch, "status"), "Done")
		return str(caught.exception)

	def test_an_undo_stopped_by_a_refusal_without_words_is_logged_and_says_when(self):
		# Review of 0.13.3: a bare permission refusal is not "just now"; it goes to the Error Log,
		# named after the batch, and the person is given its time for the System Manager.
		from cetech_commerce_bridge.woocommerce import take_in

		batch = self.taken_in(1)
		model = self.model_of(1)
		logged = frappe._dict(creation="2026-12-05 11:30:00")
		with (
			patch.object(take_in, "jobs_queue_full", return_value=False),
			patch.object(frappe, "log_error", return_value=logged) as log_error,
			patch.object(frappe, "delete_doc", side_effect=frappe.PermissionError),
		):
			with self.assertRaises(frappe.ValidationError) as caught:
				undo_imported_batch(batch)
		message = str(caught.exception)
		self.assertIn("The undo of this batch was refused, and nothing was removed.", message)
		self.assertIn(frappe.utils.format_datetime("2026-12-05 11:30:00"), message)
		self.assertIn("the Error Log says why", message)
		self.assertNotIn("just now", message)
		self.assertNotIn("()", message)
		self.assertEqual(log_error.call_count, 1)
		self.assertEqual(log_error.call_args.kwargs["reference_name"], batch)
		self.assertIn(batch, log_error.call_args.kwargs["title"])
		self.assertTrue(frappe.db.exists(MODEL, model))
		self.assertEqual(frappe.db.get_value(BATCH, batch, "status"), "Done")

	def test_an_undo_stopped_because_the_servers_waiting_work_is_full_says_try_again(self):
		# Seen on the laptop, 5 Dec 2026: Frappe 16 refuses a removal's clean-up job when its list
		# of waiting work is full. A System Manager gets QueueOverloaded; anyone else a bare refusal
		# from Frappe's own check of the queue. Neither is logged: it passes.
		from cetech_commerce_bridge.woocommerce import take_in

		batch = self.taken_in(1)
		model = self.model_of(1)
		full = frappe.QueueOverloaded("Too many queued background jobs (650). Please retry after some time.")
		for refusal, queue_full in ((full, False), (frappe.PermissionError, True)):
			with (
				patch.object(take_in, "jobs_queue_full", return_value=queue_full),
				patch.object(frappe, "log_error") as log_error,
				patch.object(frappe, "delete_doc", side_effect=refusal),
			):
				with self.assertRaises(frappe.ValidationError) as caught:
					undo_imported_batch(batch)
			message = str(caught.exception)
			self.assertIn("could not be undone just now, and nothing was removed", message)
			self.assertIn("the server has too much work waiting", message)
			self.assertIn("Try again in a few minutes", message)
			self.assertNotIn("in use", message)
			self.assertFalse(log_error.called)
		self.assertTrue(frappe.db.exists(MODEL, model))
		self.assertEqual(frappe.db.get_value(BATCH, batch, "status"), "Done")

	def test_the_stores_text_kept_as_evidence_goes_with_the_product(self):
		if not frappe.db.table_exists(EVIDENCE):
			self.skipTest("this cetech_pim keeps no evidence for write-ups")
		if not frappe.db.get_single_value("PIM Settings", "primary_locale"):
			self.skipTest("no main language: the take-in writes no text")
		batch = self.taken_in(1)
		model = self.model_of(1)
		evidence = frappe.get_all(EVIDENCE, filters={"product_model": model}, fields=["name", "kind"])
		self.assertEqual([row.kind for row in evidence], ["Shop text"])
		line = frappe.get_doc(BATCH, batch).items[0]
		self.assertIn(f"{EVIDENCE}: {evidence[0].name}", line.created)
		self.assertEqual(undo_imported_batch(batch), "Undone")
		self.assertFalse(frappe.db.exists(MODEL, model))
		self.assertFalse(frappe.db.exists(EVIDENCE, evidence[0].name))

	def test_an_item_the_pim_made_that_now_has_a_price_is_kept_and_the_undo_goes_through(self):
		batch = self.taken_in(2)
		model = self.model_of(2)
		code = frappe.db.get_value("PIM SKU", {"product_model": model}, "erp_item")
		if not frappe.db.exists("Price List", "Takein Selling"):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": "Takein Selling",
					"selling": 1,
					"currency": "GHS",
				}
			).insert()
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": code,
				"price_list": "Takein Selling",
				"price_list_rate": 12,
			}
		).insert()
		self.assertEqual(undo_imported_batch(batch), "Undone")
		self.assertFalse(frappe.db.exists(MODEL, model))
		self.assertFalse(frappe.db.exists("PIM SKU", {"erp_item": code}))
		self.assertTrue(frappe.db.exists("Item", code))
		note = frappe.db.get_value(BATCH, batch, "undo_note")
		self.assertIn("1 product removed", note)
		self.assertIn(f"Kept: ERPNext Item {code} is in use in ERPNext (it has a price)", note)

	def test_a_picture_a_person_added_refuses_the_undo_before_anything_is_removed(self):
		from cetech_pim.services.media import OTHER_PICTURE_ROLE, add_product_picture

		batch = self.taken_in(1, 2)
		first, second = self.model_of(1), self.model_of(2)
		paths = self.picture_paths(first)
		self.assertTrue(paths and all(os.path.exists(path) for path in paths))
		added = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "by-hand.png",
				"attached_to_doctype": MODEL,
				"attached_to_name": second,
				"content": picture_of("by hand"),
				"is_private": 1,
				"decode": False,
			}
		).insert()
		add_product_picture(second, added.name, OTHER_PICTURE_ROLE)
		before = self.counts()
		said = self.refused(batch)
		# The first product's picture is still on disk: nothing was taken away before the refusal.
		self.assertTrue(all(os.path.exists(path) for path in paths))
		self.assertEqual(self.counts(), before)
		self.assertIn("Garden Rake 2 \u2013 strong steel: a picture or document was added to it", said)
		self.assertIn("Nothing was removed", said)
		self.assertNotIn("Garden Rake 1", said)

	def test_evidence_a_person_added_refuses_the_undo(self):
		if not frappe.db.table_exists(EVIDENCE):
			self.skipTest("this cetech_pim keeps no evidence for write-ups")
		from cetech_pim.services.evidence import add_evidence

		batch = self.taken_in(1)
		add_evidence(self.model_of(1), "note", text="The box says 60 cm.")
		said = self.refused(batch)
		self.assertIn("Garden Rake 1 \u2013 strong steel: evidence for write-ups was added to it", said)
		self.assertTrue(self.model_of(1))

	def test_evidence_a_write_up_proposal_names_refuses_the_undo(self):
		if not frappe.db.table_exists(EVIDENCE):
			self.skipTest("this cetech_pim keeps no evidence for write-ups")
		if not frappe.db.get_single_value("PIM Settings", "primary_locale"):
			self.skipTest("no main language: the take-in writes no text")
		from cetech_pim.pim.doctype.pim_ai_run.pim_ai_run import WRITER_FLAG

		batch = self.taken_in(1)
		model = self.model_of(1)
		evidence = frappe.db.get_value(EVIDENCE, {"product_model": model})
		proposal = frappe.get_doc(
			{
				"doctype": "PIM AI Proposal",
				"product_model": model,
				"values": [
					{"target": "short_description", "proposed_value": "A rake.", "evidence": evidence}
				],
			}
		)
		proposal.flags[WRITER_FLAG] = True
		proposal.insert(ignore_permissions=True)
		said = self.refused(batch)
		self.assertIn("a write-up proposal names its evidence", said)
		self.assertIn("a write-up proposal was made for it", said)

	def test_the_pictures_leave_the_disk_only_once_the_undo_is_committed(self):
		batch = self.taken_in(1)
		model = self.model_of(1)
		paths = self.picture_paths(model)
		self.assertTrue(paths)
		self.assertEqual(undo_imported_batch(batch), "Undone")
		self.assertFalse(frappe.db.count("File", {"attached_to_doctype": MODEL, "attached_to_name": model}))
		# Not committed yet: the files are still there, so a rollback loses none.
		self.assertTrue(all(os.path.exists(path) for path in paths))
		after = [
			call
			for call in list(frappe.db.after_commit._functions)
			if getattr(call, "func", None) is take_in_imported.remove_file_contents
		]
		self.assertEqual(len(after), 1)
		after[0]()  # what the commit runs
		self.assertFalse(any(os.path.exists(path) for path in paths))


class TestTheList(ImportedCase):
	def test_a_manager_marks_exceptions_dealt_with(self):
		self.run_with(
			StandInStore(
				[product(3, "", name="Drill Bits Set", categories=[{"id": 43, "name": "Drill Bits"}])]
			)
		)
		build_map(self.store)
		self.take_in()
		name = self.exceptions(3)[0].name
		self.assertEqual(mark_dealt_with([name], "Mapped the category."), 1)
		row = frappe.db.get_value(
			EXCEPTION, name, ["state", "dealt_with_note", "dealt_with_by"], as_dict=True
		)
		self.assertEqual(
			(row.state, row.dealt_with_note, row.dealt_with_by),
			("Dealt With", "Mapped the category.", "Administrator"),
		)
		self.assertEqual(mark_dealt_with([name], "again"), 0)

	def test_an_exception_cannot_be_written_or_deleted_by_hand(self):
		self.run_with(
			StandInStore(
				[product(3, "", name="Drill Bits Set", categories=[{"id": 43, "name": "Drill Bits"}])]
			)
		)
		build_map(self.store)
		self.take_in()
		doc = frappe.get_doc(EXCEPTION, self.exceptions(3)[0].name)
		doc.reason = "changed"
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		with self.assertRaises(frappe.ValidationError):
			doc.delete()

	def test_exceptions_are_found_by_their_store_product_through_an_index(self):
		# Review of 4 Dec 2026: every product of every run looks its exceptions up by store product.
		indexed = frappe.db.sql(
			"""select index_name from information_schema.statistics
			where table_schema = database() and table_name = %s and column_name = 'store_product'""",
			f"tab{EXCEPTION}",
		)
		self.assertTrue(indexed)

	def test_only_a_manager_may_start_a_take_in(self):
		self.run_with(StandInStore([self.rake(1)]))
		editor = make_user("takein.editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				start_take_in(self.store, with_pictures=0)
		finally:
			frappe.set_user("Administrator")

	def test_a_start_is_queued_and_a_second_is_refused_while_it_waits(self):
		self.run_with(StandInStore([self.rake(1)]))
		with (
			patch.object(take_in_imported.frappe, "enqueue") as enqueue,
			patch.object(take_in_imported, "_job_is_there", return_value=True),
		):
			run = start_take_in(self.store, with_pictures=0)
			self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
			self.assertEqual(frappe.db.get_value(RUN, run, ["status", "shop_products"]), ("Waiting", 1))
			with self.assertRaisesRegex(frappe.ValidationError, "press once more in two minutes"):
				start_take_in(self.store, with_pictures=0)

	def test_pictures_need_the_stores_connection(self):
		self.run_with(StandInStore([self.rake(1)]))
		with self.assertRaises(frappe.ValidationError) as caught:
			start_take_in(self.store, with_pictures=1)
		self.assertIn("Store Connection", str(caught.exception))


class TestItemsThePIMCannotMake(ImportedCase):
	"""Found by the review of 4 Dec 2026: with the PIM not making Items, products came in without their items."""

	def test_start_is_refused_while_the_pim_does_not_make_items(self):
		self.run_with(StandInStore([self.rake(1)]))
		self.switch(0)
		with self.assertRaises(frappe.ValidationError) as caught:
			start_take_in(self.store, with_pictures=0)
		self.assertIn(
			"A PIM Manager ticks The PIM Makes ERPNext Items in PIM Settings, under ERPNext Items",
			str(caught.exception),
		)
		self.assertFalse(frappe.db.exists(RUN, {"external_instance": self.store}))

	def test_an_item_refused_for_more_than_its_values_is_listed_once_as_not_taken_in(self):
		self.bits_product()
		frappe.db.set_single_value("PIM Settings", "new_item_group", None)
		run, _status = self.take_in(with_pictures=0)
		self.assertTrue(self.model_of(2))
		listed = self.exceptions(2)
		kinds = [e.what_kind for e in listed]
		self.assertNotIn("Choice Not Read", kinds)
		self.assertEqual(kinds.count("Item Not Taken In"), 2)
		self.assertTrue(all("item group" in e.reason for e in listed if e.what_kind == "Item Not Taken In"))
		self.assertEqual(run.items_not_taken_in, 2)


class TestWhatTheListSays(ImportedCase):
	"""Found on screen by the checker on 30 Nov 2026: what Intake Exceptions and the batches say."""

	def drills(self, number=15, code="takein_drills_cat"):
		"""A product whose only category is in The Map with a PIM category but no PIM family."""
		self.run_with(
			StandInStore(
				[product(number, "", name="Cordless Drill", categories=[{"id": 44, "name": "Drills"}])]
			)
		)
		build_map(self.store)
		self.mapped("Category", "44", pim_category=make_category(code, "Drills").name)
		return f"{self.store}-c-44"

	def test_a_product_held_back_by_a_line_with_no_family_is_found_from_that_line(self):
		line = self.drills()
		self.assertEqual(frappe.db.get_value(LINE, line, ["state", "pim_family"]), ("Mapped", None))
		run, _status = self.take_in()
		# What the line's button "Products held back for this line" opens.
		held = frappe.get_all(
			EXCEPTION,
			filters={"map_line": line, "held_back": 1, "state": "Open"},
			fields=["what_kind", "reason", "product_name"],
		)
		self.assertEqual(len(held), 1)
		self.assertEqual(held[0].what_kind, "Category Not Mapped")
		self.assertIn("Drills is in The Map with a PIM category but no PIM family", held[0].reason)
		self.assertIn("A PIM Manager chooses the PIM family on one of these lines", held[0].reason)
		self.assertNotIn("is mapped, but", held[0].reason)
		self.assertEqual(held[0].product_name, "Cordless Drill")
		self.assertEqual(run.held_back, 1)

	def test_a_product_in_no_category_is_listed_as_such(self):
		self.run_with(StandInStore([product(16, "", name="Loose Thing", categories=[])]))
		build_map(self.store)
		run, _status = self.take_in()
		held = self.exceptions(16)
		self.assertEqual([(e.what_kind, e.held_back) for e in held], [("No Category at the Store", 1)])
		self.assertIn("in no category", held[0].reason)
		self.assertEqual(run.held_back, 1)

	def test_an_exception_listed_without_its_map_line_gets_it_when_found_again(self):
		line = self.drills()
		self.take_in()
		name = frappe.db.get_value(EXCEPTION, {"map_line": line})
		frappe.db.set_value(EXCEPTION, name, "map_line", None)
		run, _status = self.take_in()
		self.assertEqual(frappe.db.get_value(EXCEPTION, name, ["state", "map_line"]), ("Open", line))
		self.assertEqual(run.exceptions_listed, 0)

	def test_every_exception_carries_the_products_name(self):
		self.bits_product(sizes=("50mm", "half an inch"))
		self.take_in()
		names = set(
			frappe.get_all(EXCEPTION, filters={"store_product": f"{self.store}-2"}, pluck="product_name")
		)
		self.assertEqual(names, {"Masonry Drill Bit – for concrete"})  # noqa: RUF001 (as the store has it)
		self.assertEqual(frappe.get_meta(EXCEPTION).title_field, "product_name")

	def test_a_brand_not_mapped_says_who_puts_it_right(self):
		self.run_with(StandInStore([self.rake(1)]))
		self.map_garden(brand=False)
		self.take_in()
		reason = self.exceptions(1, what_kind="Brand Not Mapped")[0].reason
		# Suggested where ERPNext has a brand of that name, otherwise to be mapped.
		self.assertRegex(reason, r"[Aa] PIM Manager (confirms|maps) it there")
		self.assertIn("Then a PIM Editor chooses the brand on the product.", reason)

	def test_the_web_path_says_which_reason_applies(self):
		if not frappe.db.get_single_value("PIM Settings", "primary_locale"):
			self.skipTest("no main language: the take-in writes no text")
		taken = self.rake(17)
		same = self.rake(18, slug="product-17")
		unusable = self.rake(19, slug="%E6%97%A5%E6%9C%AC")  # Japanese letters only
		self.run_with(StandInStore([taken, same, unusable]))
		self.map_garden()
		self.take_in()
		said = self.exceptions(18, what_kind="Text Kept as Written")[0].reason
		self.assertIn("Another product's text already has the web path product-17, and no two", said)
		self.assertNotRegex(said, r"(?i)slug")
		said = self.exceptions(19, what_kind="Text Kept as Written")[0].reason
		self.assertIn("has no letter or digit the PIM can use in a web path, which takes", said)
		self.assertNotRegex(said, r"(?i)slug")

	def test_a_batch_says_in_words_what_it_made(self):
		self.run_with(StandInStore([self.rake(1), self.rake(2)]))
		self.map_garden()
		make_item("RAKE-1", item_name="Garden Rake 1")
		run, _status = self.take_in()
		batch = frappe.get_doc(BATCH, {"take_in_run": run.name})
		words = {row.store_product: row.made_in_words for row in batch.items}
		first, second = words[f"{self.store}-1"], words[f"{self.store}-2"]
		self.assertIn("Product: Garden Rake 1", first)
		self.assertRegex(first, r"Item (PIM|CT)-\d+, linked to ERPNext Item RAKE-1, which was there before")
		self.assertIn("1 picture", first)
		self.assertIn("The store's number for the product, kept in the PIM", first)
		self.assertRegex(second, r"Item (PIM|CT)-\d+, with the ERPNext Item the PIM made for it")
		for said in (first, second):
			self.assertNotIn("PIM Product Model", said)
			# No record name (PIM-PM-00001, PIM-SKU-00001); the item code PIM-000069 is what staff use.
			self.assertNotRegex(said, r"PIM-[A-Z]")


# What the take-in of 28 Nov 2026 wrote, for the patch's test.
OLD_HELD_BACK = (
	"Not taken in: a product needs a PIM family, and none of its categories is mapped to one. Drills is "
	"mapped, but to no PIM family. Confirm or map the line in The Map, and the next run takes it in."
)
OLD_BRAND = (
	"The store's brand is not mapped to an ERPNext Brand in The Map, so the product has no brand in the "
	"PIM yet. Then choose the brand on the product."
)
NEW_CHANGED_END = (
	"The change was not copied: compare the two and change the PIM product by hand. Or, if nobody has "
	"worked on the products of its intake batch yet, a PIM Manager can undo that batch (it removes all "
	"its products, up to 50) and the next run of Take in as imported takes them in again, as the store "
	"has them now."
)
SEEN = ["name", "reason", "note_key", "map_line", "product_name", "what_kind"]


class TestRecordsListedBefore(ImportedCase):
	"""The patch of 30 Nov 2026 for what the take-in listed before: names, map lines, today's words."""

	def test_the_patch_brings_older_records_to_todays_words_once(self):
		from cetech_commerce_bridge.patches.v0_12 import intake_records_in_plain_words as patch_module

		drills = product(15, "", name="Cordless Drill", categories=[{"id": 44, "name": "Drills"}])
		self.run_with(StandInStore([self.rake(1), drills]))
		self.map_garden(brand=False)
		self.mapped("Category", "44", pim_category=make_category("takein_drills_old", "Drills").name)
		run, _status = self.take_in()
		TestRunningItAgain.store_changes(self, 1, name="Garden Rake 1 – now in blue")  # noqa: RUF001
		self.take_in()
		mine = {"external_instance": self.store}
		held = frappe.db.get_value(EXCEPTION, {**mine, "store_product": f"{self.store}-15", "held_back": 1})
		brand = frappe.db.get_value(EXCEPTION, {**mine, "what_kind": "Brand Not Mapped"})
		changed = frappe.db.get_value(
			EXCEPTION, {**mine, "what_kind": "Changed at the Store", "state": "Open"}
		)
		today = {
			name: frappe.db.get_value(EXCEPTION, name, ["reason", "note_key", "map_line"], as_dict=True)
			for name in (held, brand, changed)
		}
		self.assertTrue(today[held].map_line)
		# Put them back as the take-in of 28 Nov 2026 wrote them.
		old_changed = today[changed].reason.replace(NEW_CHANGED_END, patch_module.OLD_CHANGED_END)
		self.assertNotEqual(old_changed, today[changed].reason)
		frappe.db.set_value(EXCEPTION, held, {"map_line": None, "reason": OLD_HELD_BACK, "note_key": "old"})
		old_brand = OLD_BRAND
		if "The Map suggests the brand " in today[brand].reason:
			suggested = today[brand].reason.split("The Map suggests the brand ", 1)[1].split(":", 1)[0]
			old_brand = OLD_BRAND.replace(
				" Then choose",
				f" The Map suggests the brand {suggested}; a person confirms it there. Then choose",
			)
		frappe.db.set_value(EXCEPTION, brand, {"reason": old_brand, "note_key": "old"})
		frappe.db.set_value(EXCEPTION, changed, {"reason": old_changed, "note_key": "old"})
		frappe.db.sql(
			f"update `tab{EXCEPTION}` set product_name = null where external_instance = %s", self.store
		)
		frappe.db.sql(
			"""update `tabBridge Intake Batch Item` set made_in_words = null
			where parent in (select name from `tabBridge Intake Batch` where take_in_run = %s)""",
			run.name,
		)

		patch_module.execute()
		for name in (held, brand, changed):
			now = frappe.db.get_value(EXCEPTION, name, ["reason", "note_key", "map_line"], as_dict=True)
			self.assertEqual(now, today[name], name)
		self.assertFalse(frappe.db.count(EXCEPTION, {**mine, "product_name": ("is", "not set")}))
		words = frappe.get_doc(BATCH, {"take_in_run": run.name}).items[0].made_in_words
		self.assertIn("Product: Garden Rake 1", words)

		# A later run finds each where it is and lists nothing again.
		before = frappe.db.count(EXCEPTION, mine)
		again, _status = self.take_in()
		self.assertEqual((again.exceptions_listed, frappe.db.count(EXCEPTION, mine)), (0, before))
		self.assertEqual(frappe.db.get_value(EXCEPTION, changed, "state"), "Open")

		# And the patch a second time changes nothing.
		rows = frappe.get_all(EXCEPTION, filters=mine, fields=SEEN, order_by="name")
		patch_module.execute()
		self.assertEqual(frappe.get_all(EXCEPTION, filters=mine, fields=SEEN, order_by="name"), rows)
