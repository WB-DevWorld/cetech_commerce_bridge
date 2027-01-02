# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Bringing a store's products into the holding list: what is kept, what is left out, how each matches.

No store is reached. A stand-in client answers with pages of products as WooCommerce gives them.
"""

import json
from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import (
	make_attribute,
	make_family,
	make_group,
	make_instance,
	make_item,
	make_mapping,
	make_model,
	make_offer,
	make_sku,
	make_system,
	make_user,
)

from cetech_commerce_bridge.woocommerce import catalogue_import
from cetech_commerce_bridge.woocommerce.catalogue_import import (
	MATCHED,
	MORE_THAN_ONE,
	NO_MATCH,
	NO_SKU,
	PRODUCT,
	RUN,
	clean,
	recheck,
	run_import,
	start_import,
	stop_import,
	under_way,
)
from cetech_commerce_bridge.woocommerce.client import Answer, StoreUnreachable

STORE = "import_store"


def product(number, sku="", kind="simple", **extra):
	return {
		"id": number,
		"name": f"Product {number}",
		"type": kind,
		"status": "publish",
		"sku": sku,
		"slug": f"product-{number}",
		"permalink": f"https://shop.example.com/product-{number}/",
		"regular_price": "10.00",
		"sale_price": "",
		"categories": [{"id": 1, "name": "Paint"}],
		"brands": [{"id": 5, "name": "Azar"}],
		"images": [{"id": 9, "src": "https://shop.example.com/p.jpg", "alt": ""}],
		"attributes": [],
		"stock_quantity": 37,
		"total_sales": 120,
		"meta_data": [{"id": 1, "key": "woodmart_sguide_select", "value": "none"}],
		"_links": {"self": [{"href": "x"}]},
		"date_modified_gmt": "2026-10-01T10:00:00",
		**extra,
	}


class StandInStore:
	"""Answers `products` and `products/<id>/variations` from what the test gives it."""

	def __init__(self, products, variations=None, fail_on=None):
		self.products = products
		self.variations = variations or {}
		self.fail_on = fail_on
		self.asked = []

	def get(self, path, params=None):
		self.asked.append(path)
		if self.fail_on and path == self.fail_on:
			raise StoreUnreachable("ConnectTimeout")
		page = (params or {}).get("page", 1)
		size = (params or {}).get("per_page", 100)
		rows = self.products if path == "products" else self.variations.get(int(path.split("/")[1]), [])
		chunk = rows[(page - 1) * size : page * size]
		pages = max(1, -(-len(rows) // size))
		return Answer(data=chunk, total=len(rows), pages=pages)


class ImportCase(PIMTestCase):
	def setUp(self):
		super().setUp()
		system = make_system("import_shop", "Import Shop")
		self.store = make_instance(
			STORE, "Import Store", system.name, base_url="https://shop.example.com"
		).name
		patcher = patch.object(catalogue_import, "PAUSE", 0)
		patcher.start()
		self.addCleanup(patcher.stop)

	def run_with(self, store):
		run = frappe.get_doc({"doctype": RUN, "external_instance": self.store, "status": "Waiting"})
		run.flags.from_import = True
		run.insert(ignore_permissions=True)
		result = run_import(run.name, client=store, commit=False)
		return run.name, result

	def line(self, number):
		return frappe.get_doc(PRODUCT, f"{self.store}-{number}")

	def catalogue(self, code):
		"""One CETECH SKU and one listing offer, as the PIM keeps them."""
		group = make_group(f"{code}_group", code)
		size = make_attribute(f"{code}_size", "Size", group.name, "Text")
		family = make_family(f"{code}_family", code, [{"attribute": size.name, "variant_dimension": 1}])
		model = make_model(
			code, f"{code} paint", family.name, [{"attribute": size.name, "value_text": "4 L"}]
		)
		item = make_item(code.upper(), item_name=code)
		sku = make_sku(model.name, item.name, variant_label="4 L")
		offer = make_offer(f"{code}-each", sku.name, "4 L", quantity=1)
		return frappe.get_doc("PIM SKU", sku.name), offer


class TestWhatIsKept(ImportCase):
	def test_every_product_and_variation_is_kept_once(self):
		store = StandInStore(
			[
				product(1, "A-1"),
				product(
					2,
					"",
					"variable",
					attributes=[
						{
							"id": 3,
							"name": "Size",
							"slug": "pa_size",
							"options": ["1 L", "4 L"],
							"variation": True,
						}
					],
				),
			],
			{
				2: [
					{
						"id": 21,
						"sku": "A-2-1",
						"regular_price": "5",
						"attributes": [{"id": 3, "name": "Size", "option": "1 L"}],
						"status": "publish",
					},
					{
						"id": 22,
						"sku": "A-2-4",
						"regular_price": "15",
						"attributes": [{"id": 3, "name": "Size", "option": "4 L"}],
						"status": "publish",
					},
				]
			},
		)
		run, result = self.run_with(store)
		self.assertEqual(result, "Finished")
		self.assertEqual(frappe.db.count(PRODUCT, {"external_instance": self.store}), 4)
		self.assertEqual(self.line(22).parent_product, f"{self.store}-2")
		self.assertEqual(self.line(22).title, "Product 2 (4 L)")
		self.assertEqual(self.line(22).kind, "Variation")
		self.assertEqual(self.line(2).kind, "Variable")
		counts = frappe.db.get_value(
			RUN, run, ["products_read", "variations_read", "new_records", "requests_made"], as_dict=True
		)
		self.assertEqual((counts.products_read, counts.variations_read, counts.new_records), (2, 2, 4))
		self.assertEqual(counts.requests_made, 2)
		self.assertEqual(store.asked, ["products", "products/2/variations"])

	def test_cost_and_stock_figures_are_never_kept(self):
		record = product(
			1,
			"A-1",
			meta_data=[
				{"id": 1, "key": "cost price", "value": "6.50"},
				{"id": 2, "key": "_wc_cog_cost", "value": "6.50"},
				{"id": 3, "key": "woodmart_sguide_select", "value": "none"},
			],
			purchase_price="6.50",
		)
		kept, dropped = clean(record)
		self.assertTrue(dropped)
		text = json.dumps(kept)
		self.assertNotIn("6.50", text)
		self.assertNotIn("stock_quantity", kept)
		self.assertNotIn("total_sales", kept)
		self.assertNotIn("_links", kept)
		self.assertEqual([row["key"] for row in kept["meta_data"]], ["woodmart_sguide_select"])
		self.run_with(StandInStore([record]))
		line = self.line(1)
		self.assertNotIn("6.50", line.store_record)
		self.assertNotIn("37", json.loads(line.store_record).get("stock_quantity", "") or "")
		self.assertIn("Cost was left out", line.problems)

	def test_woocommerces_own_cost_field_is_always_left_out_and_noted_only_with_a_value(self):
		empty = {"values": [], "total_value": 0, "defined_value_is_additive": False}
		kept, found = clean(product(1, "A-1", cost_of_goods_sold=empty))
		self.assertNotIn("cost_of_goods_sold", kept)
		self.assertFalse(found)
		kept, found = clean(
			product(2, "A-2", cost_of_goods_sold={"values": [{"defined_value": 6.5}], "total_value": 6.5})
		)
		self.assertNotIn("cost_of_goods_sold", kept)
		self.assertTrue(found)
		_kept, found = clean(product(3, "A-3", meta_data=[{"key": "cost price", "value": ""}]))
		self.assertFalse(found)

	def test_no_profit_no_tills_stock_and_no_visitors_address_is_kept(self):
		"""Seen on the staging shop on 30 Nov 2026: a cost plugin's profit, a till's stock, visitors' addresses."""
		kept, cost_found = clean(
			{
				"id": 1,
				"stock_status": "instock",
				"meta_data": [
					{"key": "_alg_wc_cog_profit", "value": "28"},
					{"key": "_alg_wc_cog_profit_percent", "value": "0"},
					{"key": "_vt_stocks", "value": {"1": 56}},
					{"key": "woodmart_history_of_visits", "value": {"203.0.113.45": 1793549495}},
					{"key": "_vt_barcode", "value": "10013"},
					{"key": "key_benefits", "value": "Strong"},
				],
			}
		)
		keys = [row["key"] for row in kept["meta_data"]]
		self.assertEqual(keys, ["_vt_barcode", "key_benefits"])
		self.assertTrue(cost_found)
		self.assertEqual(kept["stock_status"], "instock")

	def test_a_plugins_stock_figure_is_left_out_too(self):
		kept, _found = clean(
			product(
				1,
				"A-1",
				meta_data=[
					{"key": "woodmart_total_stock_quantity", "value": "12"},
					{"key": "keep_me", "value": "x"},
				],
			)
		)
		self.assertEqual([row["key"] for row in kept["meta_data"]], ["keep_me"])

	def test_an_empty_cost_is_not_a_thing_to_tidy(self):
		self.run_with(StandInStore([product(1, "A-1", cost_of_goods_sold={"values": [], "total_value": 0})]))
		self.assertNotIn("cost", self.line(1).problems or "")

	def test_a_long_variation_address_is_kept_whole(self):
		address = "https://shop.example.com/buy/vest/?attribute_pa_colour=lemon-green&attribute_pa_size-1=extra-extra-extra-large&attribute_pa_product-type=with-pocket"
		self.run_with(StandInStore([product(1, "A-1", permalink=address)]))
		self.assertEqual(self.line(1).permalink, address)

	def test_a_key_shaped_field_is_not_kept(self):
		kept, _dropped = clean(product(1, "A-1", meta_data=[{"key": "x", "value": {"password": "p"}}]))
		self.assertEqual(kept["meta_data"][0]["value"]["password"], "(not kept)")

	def test_reading_again_counts_unchanged_and_changed(self):
		self.run_with(StandInStore([product(1, "A-1"), product(2, "A-2")]))
		run, _result = self.run_with(
			StandInStore([product(1, "A-1"), product(2, "A-2", regular_price="12.00")])
		)
		counts = frappe.db.get_value(
			RUN, run, ["new_records", "changed_records", "unchanged_records"], as_dict=True
		)
		self.assertEqual((counts.new_records, counts.changed_records, counts.unchanged_records), (0, 1, 1))
		self.assertEqual(self.line(2).regular_price, "12.00")

	def test_a_product_the_store_no_longer_has_is_marked_not_deleted(self):
		self.run_with(StandInStore([product(1, "A-1"), product(2, "A-2")]))
		run, _result = self.run_with(StandInStore([product(1, "A-1")]))
		self.assertEqual(self.line(2).gone_from_store, 1)
		self.assertEqual(self.line(1).gone_from_store, 0)
		self.assertEqual(frappe.db.get_value(RUN, run, "gone_records"), 1)

	def test_many_pages_are_all_read(self):
		store = StandInStore([product(n, f"S-{n}") for n in range(1, 251)])
		run, _result = self.run_with(store)
		self.assertEqual(frappe.db.get_value(RUN, run, "products_read"), 250)
		self.assertEqual(store.asked, ["products"] * 10)

	def test_a_store_that_stops_answering_fails_the_run_and_says_why(self):
		with patch.object(catalogue_import.time, "sleep"):
			run, result = self.run_with(StandInStore([product(1)], fail_on="products"))
		self.assertEqual(result, "Failed")
		self.assertIn("ConnectTimeout", frappe.db.get_value(RUN, run, "error"))
		self.assertEqual(frappe.db.get_value(RUN, run, "requests_made"), 4)

	def test_nothing_is_made_in_the_pim_or_in_erpnext(self):
		before = {
			doctype: frappe.db.count(doctype)
			for doctype in (
				"PIM Product Model",
				"PIM SKU",
				"PIM Sellable Offer",
				"Item",
				"PIM External Entity Mapping",
			)
		}
		self.run_with(StandInStore([product(1, "A-1"), product(2, "")]))
		after = {doctype: frappe.db.count(doctype) for doctype in before}
		self.assertEqual(before, after)


class TestMatching(ImportCase):
	def test_a_listings_store_sku_matches(self):
		_sku, offer = self.catalogue("imp_a")
		frappe.db.set_value("PIM Sellable Offer", offer.name, "store_sku", "SHOP-A")
		self.run_with(StandInStore([product(1, "SHOP-A")]))
		line = self.line(1)
		self.assertEqual(
			(line.match_status, line.matched_doctype, line.matched_record),
			(MATCHED, "PIM Sellable Offer", offer.name),
		)
		self.assertIn("store SKU", line.matched_by)

	def test_a_listing_wins_over_its_own_cetech_sku(self):
		sku, offer = self.catalogue("imp_b")
		store_sku = frappe.db.get_value("PIM Sellable Offer", offer.name, "store_sku") or sku.sku_code
		frappe.db.set_value("PIM Sellable Offer", offer.name, "store_sku", store_sku)
		self.run_with(StandInStore([product(1, store_sku)]))
		self.assertEqual((self.line(1).match_status, self.line(1).matched_record), (MATCHED, offer.name))

	def test_a_cetech_sku_or_item_code_matches_when_no_listing_does(self):
		sku, offer = self.catalogue("imp_e")
		frappe.db.set_value("PIM Sellable Offer", offer.name, "store_sku", "SOMETHING-ELSE")
		self.run_with(StandInStore([product(1, sku.sku_code), product(2, sku.item_code)]))
		self.assertEqual((self.line(1).match_status, self.line(1).matched_record), (MATCHED, sku.name))
		self.assertEqual((self.line(2).match_status, self.line(2).matched_record), (MATCHED, sku.name))
		self.assertIn("item code", self.line(2).matched_by)
		self.assertEqual(self.line(2).erpnext_item, sku.item_code)

	def test_the_stores_number_kept_in_the_pim_wins(self):
		_sku, offer = self.catalogue("imp_c")
		make_mapping(self.store, "PIM Sellable Offer", offer.name, "7", entity_type="product")
		self.run_with(StandInStore([product(7, "SOMETHING-ELSE")]))
		line = self.line(7)
		self.assertEqual((line.match_status, line.matched_record), (MATCHED, offer.name))
		self.assertIn("number", line.matched_by)

	def test_when_two_listings_fit_none_is_chosen(self):
		_one, first = self.catalogue("imp_d")
		_two, second = self.catalogue("imp_f")
		for offer in (first, second):
			frappe.db.set_value("PIM Sellable Offer", offer.name, "store_sku", "SHARED")
		self.run_with(StandInStore([product(1, "SHARED")]))
		line = self.line(1)
		self.assertEqual(line.match_status, MORE_THAN_ONE)
		self.assertFalse(line.matched_record)
		self.assertIn(first.name, line.possible_matches)
		self.assertIn(second.name, line.possible_matches)

	def test_no_match_and_no_sku(self):
		self.run_with(StandInStore([product(1, "NOBODY-HAS-THIS"), product(2, "")]))
		self.assertEqual(self.line(1).match_status, NO_MATCH)
		self.assertEqual(self.line(2).match_status, NO_SKU)
		self.assertIn("No SKU", self.line(2).problems)


class TestWhatToTidy(ImportCase):
	def test_the_problems_are_named(self):
		self.run_with(
			StandInStore(
				[
					product(1, "", images=[], regular_price=""),
					product(
						2,
						"B-2",
						attributes=[{"id": 9, "name": "Size", "slug": "pa_size-4", "options": ["4 L"]}],
					),
					product(3, "B-2"),
				]
			)
		)
		one = self.line(1).problems
		self.assertIn("No SKU", one)
		self.assertIn("No regular price", one)
		self.assertIn("No picture", one)
		self.assertEqual(self.line(1).problem_count, 3)
		self.assertIn("numbered copy of size", self.line(2).problems)
		self.assertIn("same SKU is on another product", self.line(3).problems)


class TestWhatIsReallyItsOwnSku(ImportCase):
	def variable(self, parent_sku, variation_skus):
		return StandInStore(
			[product(2, parent_sku, "variable")],
			{
				2: [
					{
						"id": 20 + n,
						"sku": sku,
						"regular_price": "5",
						"status": "publish",
						"attributes": [{"name": "Size", "option": f"{n} L"}],
					}
					for n, sku in enumerate(variation_skus, start=1)
				]
			},
		)

	def test_a_variation_showing_its_main_products_sku_has_none_of_its_own(self):
		self.run_with(self.variable("PAINT-2", ["PAINT-2", "PAINT-2", "PAINT-2-4L"]))
		first, third = self.line(21), self.line(23)
		self.assertIsNone(first.sku)
		self.assertEqual(first.match_status, NO_SKU)
		self.assertIn("No SKU of its own", first.problems)
		self.assertIn("PAINT-2", first.problems)
		self.assertNotIn("same SKU", first.problems)
		self.assertNotIn("same SKU", self.line(2).problems or "")
		self.assertEqual(third.sku, "PAINT-2-4L")

	def test_a_sku_that_is_only_the_stores_number_is_named(self):
		self.run_with(StandInStore([product(8651, "8651"), product(8652, "REAL-1")]))
		self.assertIn("only the store's own number", self.line(8651).problems)
		self.assertNotIn("own number", self.line(8652).problems or "")


class TestCheckingAgain(ImportCase):
	def test_check_again_matches_from_what_is_kept_without_asking_the_store(self):
		self.run_with(StandInStore([product(1, "SHOP-Z", cost_of_goods_sold={"total_value": 4})]))
		self.assertEqual(self.line(1).match_status, NO_MATCH)
		self.assertEqual(self.line(1).cost_at_store, 1)
		_sku, offer = self.catalogue("imp_g")
		frappe.db.set_value("PIM Sellable Offer", offer.name, "store_sku", "SHOP-Z")
		before = frappe.db.get_value(PRODUCT, f"{self.store}-1", ["last_run", "last_seen_on", "content_hash"])
		self.assertEqual(recheck(self.store, commit=False), 1)
		line = self.line(1)
		self.assertEqual((line.match_status, line.matched_record), (MATCHED, offer.name))
		self.assertIn("keeps a cost", line.problems)
		self.assertEqual(
			frappe.db.get_value(PRODUCT, line.name, ["last_run", "last_seen_on", "content_hash"]), before
		)

	def test_check_again_does_not_count_a_borrowed_sku_as_shared(self):
		store = StandInStore(
			[product(2, "P-2", "variable")],
			{2: [{"id": 21, "sku": "P-2", "regular_price": "5", "status": "publish", "attributes": []}]},
		)
		self.run_with(store)
		# As kept before the import knew about borrowed SKUs: the variation still carries its main product's.
		frappe.db.set_value(PRODUCT, f"{self.store}-21", "sku", "P-2")
		run = frappe.db.get_value(RUN, {"external_instance": self.store}, "name")
		frappe.db.set_value(RUN, run, "status", "Finished")
		recheck(self.store, commit=False)
		self.assertNotIn("same SKU", self.line(2).problems or "")
		self.assertIsNone(self.line(21).sku)
		self.assertEqual(frappe.db.get_value(RUN, run, "no_sku"), 1)

	def test_names_are_kept_without_the_stores_html_codes_and_check_again_puts_old_ones_right(self):
		# As the staging shop hands them out (5 Dec 2026): "XH&amp;ZPI", "Business &amp; Industrial".
		store = StandInStore(
			[
				product(
					3,
					"P-3",
					"variable",
					name="Ball Bearing 6200Z (2&quot; diameter) - XH&amp;ZPI",
					categories=[{"id": 7, "name": "Business &amp; Industrial"}],
					brands=[{"id": 8, "name": "Black &amp; Decker"}],
					attributes=[{"id": 1, "name": "Colour", "options": ["Red &amp; Black"]}],
				)
			],
			{
				3: [
					{
						"id": 31,
						"sku": "P-31",
						"regular_price": "5",
						"status": "publish",
						"attributes": [{"id": 1, "name": "Colour", "option": "Red &amp; Black"}],
					}
				]
			},
		)
		self.run_with(store)
		main, choice = self.line(3), self.line(31)
		self.assertEqual(main.title, 'Ball Bearing 6200Z (2" diameter) - XH&ZPI')
		self.assertEqual(
			(main.categories, main.brands, main.attributes_text),
			("Business & Industrial", "Black & Decker", "Colour: Red & Black"),
		)
		self.assertEqual(choice.title, 'Ball Bearing 6200Z (2" diameter) - XH&ZPI (Red & Black)')
		# Lines kept before 0.13.3 carry the codes; Check the products again puts them right.
		frappe.db.set_value(
			PRODUCT,
			main.name,
			{"title": "Ball Bearing - XH&amp;ZPI", "categories": "Business &amp; Industrial"},
		)
		recheck(self.store, commit=False)
		main = self.line(3)
		self.assertEqual(
			(main.title, main.categories),
			('Ball Bearing 6200Z (2" diameter) - XH&ZPI', "Business & Industrial"),
		)
		# The upgrade does the same once, for every holding list, without changing `modified`.
		from cetech_commerce_bridge.patches.v0_13 import holding_list_without_html_codes

		frappe.db.set_value(
			PRODUCT,
			choice.name,
			"title",
			"Ball Bearing - XH&amp;ZPI (Red &amp; Black)",
			update_modified=False,
		)
		modified = frappe.db.get_value(PRODUCT, choice.name, "modified")
		holding_list_without_html_codes.execute()
		self.assertEqual(
			frappe.db.get_value(PRODUCT, choice.name, ["title", "modified"]),
			('Ball Bearing 6200Z (2" diameter) - XH&ZPI (Red & Black)', modified),
		)
		# Run a second time, it changes nothing (review of 0.13.3, finding 8).
		from cetech_commerce_bridge.tests.test_patches_v0_13 import what_the_patches_touch

		once = what_the_patches_touch()
		holding_list_without_html_codes.execute()
		self.assertEqual(what_the_patches_touch(), once)
		# Angle brackets keep their codes, so that nothing the store wrote is read as a tag.
		from cetech_commerce_bridge.woocommerce.catalogue_import import plain_words

		self.assertEqual(
			plain_words("Hose &lt;img src=x&gt; &amp; Reel <b>"), "Hose &lt;img src=x&gt; & Reel &lt;b&gt;"
		)

	def test_check_again_reads_variations_against_their_own_main_product(self):
		store = StandInStore(
			[product(2, "P-2", "variable")],
			{2: [{"id": 21, "sku": "P-2", "regular_price": "5", "status": "publish", "attributes": []}]},
		)
		self.run_with(store)
		frappe.db.set_value(PRODUCT, f"{self.store}-21", {"problems": None, "problem_count": 0})
		recheck(self.store, commit=False)
		self.assertIn("No SKU of its own", self.line(21).problems)


class TestItGivesWay(ImportCase):
	"""One worker serves the line for long jobs. On staging a reading held it for 26 minutes, and a paid
	order waited behind it (2 Jan 2027)."""

	def setUp(self):
		super().setUp()
		patcher = patch.object(catalogue_import, "PAGE_SIZE", 2)
		patcher.start()
		self.addCleanup(patcher.stop)

	def test_it_goes_on_behind_what_came_into_the_line_and_reads_everything_once(self):
		self.run_with(StandInStore([product(9, "A-9")]))  # read once before, and deleted at the shop since
		shop = StandInStore([product(number, f"A-{number}") for number in range(1, 6)])
		run = frappe.get_doc({"doctype": RUN, "external_instance": self.store, "status": "Waiting"})
		run.flags.from_import = True
		run.insert(ignore_permissions=True)
		page, turns = 1, []
		with patch.object(catalogue_import.frappe, "enqueue") as enqueue:
			while page:
				enqueue.reset_mock()
				turns.append(run_import(run.name, client=shop, commit=False, page=page, seconds=0))
				run.reload()
				page = enqueue.call_args.kwargs["page"] if enqueue.called else None
				if page:
					self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
					self.assertEqual(run.status, "Running")
					began = run.started_on
		self.assertEqual(turns, ["Goes On", "Goes On", "Finished"])
		self.assertEqual(
			(run.products_read, run.new_records, run.gone_records, run.started_on), (5, 5, 1, began)
		)

	def test_each_turn_is_a_job_of_its_own(self):
		"""Put in the line under its own name while it still works, a job would be written over at its end."""
		with patch.object(catalogue_import.frappe, "enqueue") as enqueue:
			catalogue_import._enqueue("RUN-1")
			catalogue_import._enqueue("RUN-1", 7)
		first, second = (call.kwargs["job_id"] for call in enqueue.call_args_list)
		self.assertNotEqual(first, second)

	def test_a_reading_of_changes_for_the_comparison_reads_to_the_end(self):
		shop = StandInStore([product(number, f"A-{number}") for number in range(1, 6)])
		with patch.object(catalogue_import, "TURN_SECONDS", 0):
			_run, result = self.run_with(shop)
		self.assertEqual(result, "Finished")


def _update(run, **values):
	frappe.db.set_value(RUN, run, values)


class TestWhoMayStartIt(ImportCase):
	def test_a_manager_starts_it_in_the_background_and_may_stop_it(self):
		frappe.db.set_value("PIM External Instance", self.store, "base_url", "https://shop.example.com")
		connection = frappe.get_doc({"doctype": "Bridge Store Connection", "external_instance": self.store})
		connection.insert(ignore_permissions=True)
		with patch.object(catalogue_import.frappe, "enqueue") as enqueue:
			run = start_import(self.store)
		self.assertEqual(enqueue.call_args.kwargs["run"], run)
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		with patch.object(catalogue_import, "_is_in_line", return_value=True):
			# A job that a restart ended still counts as there for about two minutes.
			with self.assertRaisesRegex(frappe.ValidationError, "press once more in two minutes"):
				start_import(self.store)
			self.assertEqual(stop_import(run), "Stop asked for")
		self.assertEqual(frappe.db.get_value(RUN, run, "stop_requested"), 1)

	def test_one_whose_job_is_gone_stands_in_nobodys_way(self):
		"""The server was started again in the middle of a reading: the run said Running for ever."""
		frappe.db.set_value("PIM External Instance", self.store, "base_url", "https://shop.example.com")
		frappe.get_doc({"doctype": "Bridge Store Connection", "external_instance": self.store}).insert(
			ignore_permissions=True
		)
		site = frappe.local.site
		with (
			patch.object(catalogue_import.frappe, "enqueue"),
			patch.object(catalogue_import, "get_jobs", return_value={site: []}) as jobs,
		):
			left = start_import(self.store)
			_update(left, status="Running", products_read=75)
			again = start_import(self.store)
			self.assertNotEqual(again, left)
			closed = frappe.db.get_value(RUN, left, ["status", "error", "products_read"], as_dict=True)
			self.assertEqual((closed.status, closed.products_read), ("Failed", 75))
			self.assertIn("Bring the products in again", closed.error)
			# Somebody who presses Stop on such a run is not left waiting for a job that is not there.
			self.assertEqual(stop_import(again), "Stopped")
			self.assertEqual(frappe.db.get_value(RUN, again, "status"), "Stopped")
			# One whose job waits or works is left alone.
			going = start_import(self.store)
			jobs.return_value = {site: [going]}
			self.assertEqual(under_way(self.store), going)
			# And where the line can't be read, nothing is closed.
			jobs.side_effect = ConnectionError("no line")
			self.assertEqual(under_way(self.store), going)

	def test_a_store_without_a_connection_cannot_be_imported(self):
		with self.assertRaises(frappe.ValidationError):
			start_import(self.store)

	def test_an_editor_may_not_start_one(self):
		editor = make_user("import.editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			start_import(self.store)

	def test_a_line_cannot_be_written_by_hand(self):
		self.run_with(StandInStore([product(1, "A-1")]))
		line = self.line(1)
		line.sku = "CHANGED"
		with self.assertRaises(frappe.ValidationError):
			line.save(ignore_permissions=True)
