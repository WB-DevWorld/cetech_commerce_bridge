# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Products to a Medusa store, from the PIM's approved listings, with ERPNext's prices (18 Dec 2026).

The listings are approved and prepared the PIM's own way (three roles; a Manager prepares). No
store is reached: a stand-in answers as Medusa 2.24's admin API does, and never deletes.
"""

import itertools
import json
from unittest.mock import patch

import frappe
from cetech_pim.publication.snapshots import prepare_publication_snapshot
from cetech_pim.tests.factories import (
	make_attribute,
	make_catalogue_complete,
	make_category,
	make_family,
	make_group,
	make_item,
	make_listing,
	make_localized_content,
	make_media_asset,
	make_model,
	make_offer,
	make_option,
	make_private_file,
	make_product_media,
	make_sku,
	make_surface,
	make_user,
)
from frappe.model.workflow import apply_workflow

from cetech_commerce_bridge.medusa import client as medusa_client
from cetech_commerce_bridge.medusa.products import PRODUCT, queue_products, send_products_now
from cetech_commerce_bridge.sending import (
	CANCELLED,
	CHANGE,
	HELD_SENDING_NOT_ALLOWED,
	NEEDS_ATTENTION,
	SENT,
	TURN_REST,
	TURN_STOP,
)
from cetech_commerce_bridge.sending.outbox import held_reason
from cetech_commerce_bridge.sending.store_ids import reference_of
from cetech_commerce_bridge.sending.worker import process_change, process_due
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import (
	CONNECTION,
	FRONT,
	OTHER,
	SECOND,
	Answer,
	MedusaCase,
	StandInMedusa,
)

MATLAO = "sc_MATLAO1"
NEXTJS = "sc_NEXTJS2"


class StandInWithProducts(StandInMedusa):
	"""The stand-in Medusa, with a store, sales channels, shipping profiles and products it keeps."""

	def __init__(self):
		super().__init__()
		self.catalogue = []
		self.channel_companies = {MATLAO: ["first", "second"], NEXTJS: ["first"]}
		self.numbers = itertools.count(1)

	def number(self, prefix):
		return f"{prefix}{next(self.numbers)}"

	def request(self, method, url, params=None, json=None, auth=None, **kwargs):
		path = url.split("/admin/", 1)[1]
		if auth == (medusa_client_key(), "") and not self.trouble:
			answer = self._products(method, path, params or {}, json)
			if answer is not None:
				self.calls.append((method, path, dict(params or {}), json, auth))
				return answer
		return super().request(method, url, params=params, json=json, auth=auth, **kwargs)

	def _products(self, method, path, params, body):
		parts = path.split("/")
		if method == "GET" and path == "stores":
			return self._page(
				"stores",
				[{"id": "store_1", "metadata": {"channel_companies": self.channel_companies}}],
				params,
			)
		if method == "GET" and path == "sales-channels":
			return self._page("sales_channels", [{"id": MATLAO}, {"id": NEXTJS}], params)
		if method == "GET" and path == "shipping-profiles":
			return self._page("shipping_profiles", [{"id": "sp_DEFAULT", "type": "default"}], params)
		if method == "GET" and path == "products":
			# As Medusa 2.24 does: a bare `sku` filter is ignored (every product comes back);
			# `variants[sku]` filters.
			rows = self.catalogue
			if params.get("external_id"):
				rows = [row for row in rows if row.get("external_id") == params["external_id"]]
			sku = params.get("variants[sku]")
			if sku:
				rows = [row for row in rows if any(v["sku"] == sku for v in row["variants"])]
			return self._page("products", rows, params)
		if method == "GET" and parts[0] == "products" and len(parts) == 2:
			found = self._product(parts[1])
			return Answer(200, {"product": found}) if found else Answer(404, {"type": "not_found"})
		if method == "GET" and parts[0] == "inventory-items" and len(parts) == 2:
			for item in self.items:
				if item["id"] == parts[1]:
					return Answer(200, {"inventory_item": item})
			return Answer(404, {"type": "not_found"})
		if method != "POST":
			return None
		if path == "products":
			if any(
				v["sku"] == variant["sku"]
				for row in self.catalogue
				for v in row["variants"]
				for variant in body["variants"]
			):
				return Answer(400, {"type": "invalid_data"})
			product = {
				"id": self.number("prod_A"),
				"status": body["status"],
				"options": [
					{
						"id": self.number("opt_A"),
						"title": o["title"],
						"values": [{"value": v} for v in o["values"]],
					}
					for o in body["options"]
				],
				"variants": [],
				**{k: v for k, v in body.items() if k not in ("options", "variants", "status")},
			}
			self.catalogue.append(product)
			for variant in body["variants"]:
				self._add_variant(product, variant)
			return Answer(200, {"product": product})
		if parts[0] == "products" and len(parts) == 2:
			product = self._product(parts[1])
			product.update(body)
			return Answer(200, {"product": product})
		if parts[0] == "products" and parts[2] == "variants":
			product = self._product(parts[1])
			if len(parts) == 3:
				self._add_variant(product, body)
			else:
				variant = next(v for v in product["variants"] if v["id"] == parts[3])
				variant.update({k: v for k, v in body.items()})
			return Answer(200, {"product": product})
		if parts[0] == "products" and parts[2] == "options":
			product = self._product(parts[1])
			option = next(o for o in product["options"] if o["id"] == parts[3])
			option["values"] = [{"value": v} for v in body["values"]]
			return Answer(200, {"product": product})
		if parts[0] == "inventory-items" and parts[-1] == "location-levels":
			item = next(row for row in self.items if row["id"] == parts[1])
			item["location_levels"].append(
				{"location_id": body["location_id"], "stocked_quantity": 0, "reserved_quantity": 0}
			)
			return Answer(200, {"inventory_item": item})
		return None

	def _product(self, product_id):
		for product in self.catalogue:
			if product["id"] == product_id:
				return product
		return None

	def _add_variant(self, product, body):
		for option, value in (body.get("options") or {}).items():
			held = [o for o in product["options"] if o["title"] == option]
			if not held or value not in [v["value"] for v in held[0]["values"]]:
				raise AssertionError(f"Medusa would refuse the value {value} of {option}")
		# A variant made with inventory items is counted from them (a kit); else Medusa makes one of its own.
		counted_from = body.get("inventory_items")
		if not counted_from:
			item = {"id": self.number("iitem_A"), "sku": body["sku"], "location_levels": []}
			self.items.append(item)
			counted_from = [{"inventory_item_id": item["id"], "required_quantity": 1}]
		product["variants"].append({"id": self.number("variant_A"), **body, "inventory_items": counted_from})

	def product_writes(self):
		return [
			call
			for call in self.writes()
			if not call[1].startswith("inventory-items/iitem_") or call[1].endswith("location-levels")
		]


def medusa_client_key():
	from cetech_commerce_bridge.tests.test_medusa import KEY

	return KEY


class ProductCase(MedusaCase):
	def setUp(self):
		super().setUp()
		# The stand-in of MedusaCase, with products: it keeps the locations made there.
		locations = self.medusa.locations
		self.medusa = StandInWithProducts()
		self.medusa.locations = locations
		patcher = patch(
			"cetech_commerce_bridge.medusa.client.requests.request", side_effect=self.medusa.request
		)
		patcher.start()
		self.addCleanup(patcher.stop)
		# The site of the tests answers on http; a picture's address must be https for Matlao.
		address = patch(
			"cetech_commerce_bridge.medusa.products.get_url",
			side_effect=lambda path="": "https://erp.example.com" + path,
		)
		address.start()
		self.addCleanup(address.stop)
		self.editor = make_user("medusaprod.editor@example.com", "PIM Editor")
		self.reviewer = make_user("medusaprod.reviewer@example.com", "PIM Reviewer")
		self.manager = make_user("medusaprod.manager@example.com", "PIM Manager")
		self.group = make_group("medusaprod_group", "Medusa products")
		self.material = make_attribute("medusaprod_material", "Material", self.group.name, "Text")
		self.colour = make_attribute("medusaprod_colour", "Colour", self.group.name, "Select")
		self.red = make_option(self.colour.name, "red", "Red")
		self.blue = make_option(self.colour.name, "blue", "Blue")
		self.first_surface = make_surface(
			"medusaprod_first", "First on Medusa", self.store.name, audiences=["retail"]
		)
		self.second_surface = make_surface(
			"medusaprod_second", "Second on Medusa", self.store.name, audiences=["retail"]
		)
		self.counter = 0

	def approve(self, doc):
		for action, user in (
			("Begin Enrichment", self.editor),
			("Submit for Review", self.editor),
			("Mark Reviewed", self.reviewer),
			("Approve", self.manager),
		):
			current = frappe.get_doc(doc.doctype, doc.name)
			if (action, current.editorial_state) not in (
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

	def connect_products(self, rows=None, **values):
		rows = (
			rows if rows is not None else [{"sales_surface": self.first_surface.name, "company": erp.COMPANY}]
		)
		return self.connect(
			send_products=1,
			store_price_list=erp.PRICE_LIST,
			store_currency=erp.currency(),
			medusa_surfaces=rows,
			**values,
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

	def product(self, code, title, surface=None, colours=None, public=True, rate=25, prepare=None):
		"""An approved product with one listing (or one for each colour), each prepared, and its prices."""
		surface = surface or self.first_surface
		rows = [{"attribute": self.material.name, "required": 1, "sort_order": 10}]
		if colours:
			rows.append(
				{"attribute": self.colour.name, "required": 1, "variant_dimension": 1, "sort_order": 20}
			)
		family = make_family(f"{code}_family", code, rows)
		model = make_model(
			code,
			title,
			family.name,
			[{"attribute": self.material.name, "value_text": "Steel"}],
			manufacturer_model=code.upper(),
		)
		model.primary_category = make_category(f"{code}_cat", "Tools").name
		model.save()
		picture = make_private_file(
			f"{code}.png", content=f"png {code}".encode(), is_private=0 if public else 1
		)
		asset = make_media_asset(f"{code}_main", f"{code}_main", file=picture.name)
		make_product_media(model.name, asset.name, "primary_image")
		make_localized_content(
			model.name,
			locale="en-GH",
			title=title,
			short_description="Short words",
			long_description="<p>Long words</p>",
			seo_title=title,
			meta_description="Meta",
			slug=f"{code}-page",
		)
		make_catalogue_complete(model)
		listings = []
		for colour in colours or [None]:
			item = f"{code.upper()}-{colour.option_code.upper()}" if colour else code.upper()
			values = [{"attribute": self.colour.name, "value_option": colour.name}] if colour else []
			sku = make_sku(model.name, make_item(item).name, variant_values=values)
			self.counter += 1
			offer = make_offer(f"{item.lower()}-{self.counter}", sku.name, "1 piece", quantity=1)
			listings.append(make_listing(offer.name, surface.name, locale="en-GH", audiences=["retail"]))
			if rate:
				self.price(item, rate)
		self.approve(frappe.get_doc("PIM Product Model", model.name))
		for number, listing in enumerate(listings):
			if prepare is None or number in prepare:
				self.approve(listing)
				prepare_publication_snapshot(listing.name)
		return frappe.get_doc("PIM Product Model", model.name), listings

	def changes(self, store=None):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": store or self.store.name, "operation": PRODUCT},
			fields=["name", "status", "payload", "business_key", "held_for", "decision_note"],
			order_by="creation",
		)

	def said(self):
		"""What each attempt said, for a failing check to show."""
		return frappe.get_all("Bridge Send Attempt", fields=["outcome", "error_code", "error_message"])

	def send_all(self):
		for change in self.changes():
			if change.status not in (SENT, CANCELLED, "Replaced"):
				process_change(change.name, commit=False)


class TestProductsToMedusa(ProductCase):
	def test_nothing_is_worked_out_until_the_tick_and_nothing_goes_until_sending_is_allowed(self):
		_model, _listings = self.product("mp_hammer", "Claw Hammer")
		connection = self.connect_products(allowed=0)
		counts = queue_products(connection, commit=False)
		self.assertEqual(counts.listed, 1)
		change = self.changes()[0]
		self.assertEqual(held_reason(change.name), HELD_SENDING_NOT_ALLOWED)
		self.assertEqual(self.medusa.product_writes(), [])

	def test_a_new_product_is_made_as_a_draft_in_its_company_s_channels_with_its_price_and_a_stock_level(
		self,
	):
		model, _listings = self.product("mp_saw", "Hand Saw", rate=40)
		connection = self.connect_products()
		queue_products(connection, commit=False)
		payload = frappe.parse_json(self.changes()[0].payload)
		self.assertEqual(payload["product"]["metadata"]["company"], "first")
		self.assertEqual(payload["product"]["metadata"]["company_name"], erp.COMPANY)
		self.assertEqual(payload["product"]["external_id"], model.product_model_code)
		self.assertEqual(sorted(c["id"] for c in payload["product"]["sales_channels"]), [MATLAO, NEXTJS])
		self.assertTrue(payload["product"]["images"][0]["url"].startswith("https://erp.example.com/files/"))
		self.send_all()
		self.assertEqual(self.changes()[0].status, SENT, self.said())
		[made] = self.medusa.catalogue
		self.assertEqual(made["status"], "draft")
		self.assertEqual(made["title"], "Hand Saw")
		self.assertTrue(made["handle"].startswith("mp"))
		self.assertEqual(made["shipping_profile_id"], "sp_DEFAULT")
		[variant] = made["variants"]
		self.assertEqual(variant["prices"], [{"currency_code": erp.currency().lower(), "amount": 40.0}])
		self.assertTrue(variant["manage_inventory"])
		self.assertEqual(variant["options"], {"Default option": "Default option value"})
		item = next(row for row in self.medusa.items if row["sku"] == variant["sku"])
		self.assertEqual(
			item["location_levels"], [{"location_id": FRONT, "stocked_quantity": 0, "reserved_quantity": 0}]
		)
		self.assertEqual(
			reference_of(self.store.name, "PIM Product Model", model.name, "product"), made["id"]
		)
		sku = frappe.db.get_value("PIM SKU", {"product_model": model.name}, "name")
		self.assertEqual(reference_of(self.store.name, "PIM SKU", sku, "variation"), variant["id"])
		self.assertFalse([call for call in self.medusa.calls if call[0] not in ("GET", "POST")])

	def test_published_at_once_when_the_connection_says_so(self):
		self.product("mp_file", "Flat File")
		queue_products(self.connect_products(publish_new_products=1), commit=False)
		self.send_all()
		self.assertEqual(self.medusa.catalogue[0]["status"], "published")

	def test_the_second_company_goes_only_to_the_channels_that_sell_it(self):
		self.product("mp_drill", "Drill", surface=self.second_surface)
		connection = self.connect_products([{"sales_surface": self.second_surface.name, "company": SECOND}])
		queue_products(connection, commit=False)
		self.send_all()
		[made] = self.medusa.catalogue
		self.assertEqual(made["metadata"]["company"], "second")
		self.assertEqual(made["sales_channels"], [{"id": MATLAO}])
		item = self.medusa.items[-1]
		self.assertEqual(item["location_levels"][0]["location_id"], OTHER)

	def test_variants_carry_their_choices_and_a_new_colour_is_added_to_the_product_the_store_has(self):
		_model, [_red, blue] = self.product("mp_paint", "Paint", colours=[self.red, self.blue], prepare=[0])
		connection = self.connect_products()
		first = queue_products(connection, commit=False)
		# The blue listing is not approved and prepared yet: only red goes.
		self.assertEqual(first.not_current, 1)
		self.send_all()
		[made] = self.medusa.catalogue
		self.assertEqual([o["title"] for o in made["options"]], ["Colour"])
		self.assertEqual([v["options"] for v in made["variants"]], [{"Colour": "Red"}])
		# Blue, approved later: the product the store has gets the value and the variant.
		self.approve(blue)
		prepare_publication_snapshot(blue.name)
		queue_products(connection, commit=False)
		self.send_all()
		self.assertEqual(len(self.medusa.catalogue), 1)
		self.assertEqual(sorted(v["value"] for v in made["options"][0]["values"]), ["Blue", "Red"])
		self.assertEqual(sorted(v["options"]["Colour"] for v in made["variants"]), ["Blue", "Red"])
		self.assertEqual(made["status"], "draft")
		self.assertTrue(all(change.status == SENT for change in self.changes()), self.said())

	def test_nothing_changed_puts_nothing_new_on_the_list_and_a_price_change_does(self):
		self.product("mp_tape", "Tape Measure", rate=10)
		connection = self.connect_products()
		queue_products(connection, commit=False)
		again = queue_products(connection, commit=False)
		self.assertEqual((again.listed, again.unchanged), (0, 1))
		frappe.db.set_value("Item Price", {"item_code": "MP_TAPE"}, "price_list_rate", 12)
		third = queue_products(connection, commit=False)
		self.assertEqual(third.listed, 1)

	def test_words_for_a_place_go_with_the_product_and_are_taken_back(self):
		model, _listings = self.product("mp_hammer", "Claw Hammer", rate=10)
		connection = self.connect_products()
		queue_products(connection, commit=False)
		self.assertNotIn("cetech_local_texts", self.last_metadata())

		row = {
			"place": "togo-lome",
			"place_name": "Lomé",
			"kind": "city",
			"inside": "togo",
			"country": "TG",
			"only_here": False,
			"locale": "fr",
			"text": {"title": "Marteau"},
			"approved_on": "2026-12-22 10:00:00",
		}
		with patch("cetech_pim.api.approved_local_texts", return_value=[row], create=True) as asked:
			self.assertEqual(queue_products(connection, commit=False).listed, 1)
			self.assertEqual(queue_products(connection, commit=False).unchanged, 1)
		self.assertEqual(asked.call_args.args, (model.name, self.first_surface.name))
		sent = self.last_metadata()["cetech_local_texts"]
		self.assertEqual((sent[0]["place"], sent[0]["text"]), ("togo-lome", {"title": "Marteau"}))
		self.assertNotIn("approved_on", sent[0])

		# Taken out in the PIM: an empty list goes once, so the store drops its words too.
		with patch("cetech_pim.api.approved_local_texts", return_value=[], create=True):
			self.assertEqual(queue_products(connection, commit=False).listed, 1)
			self.assertEqual(self.last_metadata()["cetech_local_texts"], [])
			self.assertEqual(queue_products(connection, commit=False).unchanged, 1)

	def last_metadata(self):
		payload = frappe.get_all(
			CHANGE,
			filters={"operation": "catalogue.product.save"},
			pluck="payload",
			order_by="revision desc",
			limit=1,
		)[0]
		return json.loads(payload)["product"]["metadata"]

	def test_a_product_the_store_already_has_by_sku_is_not_made_twice(self):
		self.product("mp_level", "Spirit Level")
		self.medusa.catalogue.append(
			{
				"id": "prod_THEIRS",
				"title": "Theirs",
				"external_id": None,
				"variants": [{"id": "variant_X", "sku": "MP_LEVEL"}],
			}
		)
		sku_code = frappe.db.get_value("PIM SKU", {"erp_item": "MP_LEVEL"}, "sku_code")
		self.medusa.catalogue[0]["variants"][0]["sku"] = sku_code
		queue_products(self.connect_products(), commit=False)
		self.send_all()
		change = self.changes()[0]
		self.assertEqual(change.status, NEEDS_ATTENTION)
		self.assertEqual(len(self.medusa.catalogue), 1)
		self.assertFalse([call for call in self.medusa.writes() if call[1] == "products"])

	def test_other_products_at_the_store_do_not_stop_a_new_one(self):
		# Found on staging, 18 Dec 2026: the store held two sample products, and the SKU check
		# took them for a clash because Medusa ignored the filter it was sent.
		self.product("mp_glove", "Work Glove")
		for number in (1, 2):
			self.medusa.catalogue.append(
				{
					"id": f"prod_SAMPLE{number}",
					"title": f"Sample {number}",
					"external_id": None,
					"variants": [{"id": f"variant_S{number}", "sku": f"SAMPLE-{number}"}],
				}
			)
		queue_products(self.connect_products(), commit=False)
		self.send_all()
		self.assertEqual(self.changes()[0].status, SENT, self.said())
		self.assertEqual(len(self.medusa.catalogue), 3)
		lookups = [call[2] for call in self.medusa.calls if call[0] == "GET" and call[1] == "products"]
		self.assertFalse([params for params in lookups if "sku" in params or "sku[]" in params])

	def test_an_answer_lost_on_making_is_found_again_by_its_pim_code(self):
		model, _listings = self.product("mp_chisel", "Chisel")
		queue_products(self.connect_products(), commit=False)
		# The store made the product, but its answer never came back.
		self.medusa.catalogue.append(
			{
				"id": "prod_LOST",
				"title": "Chisel",
				"status": "draft",
				"external_id": model.product_model_code,
				"options": [
					{"id": "opt_L", "title": "Default option", "values": [{"value": "Default option value"}]}
				],
				"variants": [],
			}
		)
		self.send_all()
		self.assertEqual(len(self.medusa.catalogue), 1)
		self.assertEqual(len(self.medusa.catalogue[0]["variants"]), 1)
		self.assertEqual(
			reference_of(self.store.name, "PIM Product Model", model.name, "product"), "prod_LOST"
		)

	def test_no_price_and_two_companies_are_left_out_and_said(self):
		self.product("mp_nails", "Nails", rate=0)
		_model, [listing] = self.product("mp_glue", "Glue", surface=self.second_surface)
		# The same item listed for the first company too: one Medusa product sells for one company.
		twice = make_listing(
			listing.sellable_offer, self.first_surface.name, locale="en-GH", audiences=["retail"]
		)
		self.approve(twice)
		prepare_publication_snapshot(twice.name)
		self.product("mp_awl", "Awl")
		connection = self.connect_products(
			[
				{"sales_surface": self.first_surface.name, "company": erp.COMPANY},
				{"sales_surface": self.second_surface.name, "company": SECOND},
			]
		)
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.no_price, counts.two_companies, counts.listed), (1, 1, 1))
		note = frappe.db.get_value(CONNECTION, connection, "last_products_note")
		self.assertIn("1 with no price", note)
		self.assertIn("two companies", note)

	def test_one_product_can_be_sent_alone(self):
		model, _listings = self.product("mp_alone", "Alone")
		self.product("mp_other", "Other")
		connection = self.connect_products()
		counts = queue_products(connection, commit=False, product=model.name)
		self.assertEqual((counts.products, counts.listed), (1, 1))
		self.assertEqual([c.business_key for c in self.changes()], [f"product:{model.product_model_code}"])
		note = frappe.db.get_value(CONNECTION, connection, "last_products_note")
		self.assertTrue(note.startswith("Only Alone was worked out: 1 product;"), note)
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		with self.assertRaises(frappe.ValidationError):
			send_products_now(connection, product="no-such-product")

	def test_a_picture_without_https_is_not_called_private(self):
		self.product("mp_http", "No https")
		connection = self.connect_products()
		with patch(
			"cetech_commerce_bridge.medusa.products.get_url", side_effect=lambda url="": f"http://site{url}"
		):
			counts = queue_products(connection, commit=False)
		self.assertEqual((counts.private_pictures, counts.pictures_not_https), (0, 1))
		note = frappe.db.get_value(CONNECTION, connection, "last_products_note")
		self.assertIn("1 picture was left out because its web address does not start with https.", note)
		self.assertIn("set host_name", note)

	def test_a_surface_of_another_store_or_named_twice_is_refused_on_save(self):
		with self.assertRaises(frappe.ValidationError):
			self.connect_products(
				[
					{"sales_surface": self.first_surface.name, "company": erp.COMPANY},
					{"sales_surface": self.first_surface.name, "company": SECOND},
				]
			)
		with self.assertRaises(frappe.ValidationError):
			self.connect_products([])

	def test_unticking_takes_back_what_waits(self):
		self.product("mp_rasp", "Rasp")
		connection = self.connect_products(allowed=0)
		queue_products(connection, commit=False)
		doc = frappe.get_doc(CONNECTION, connection)
		doc.send_products = 0
		doc.save(ignore_permissions=True)
		self.assertEqual(self.changes()[0].status, CANCELLED)

	def test_the_writer_never_replaces_variants_or_sends_a_status_to_a_product_the_store_has(self):
		writer = medusa_client.MedusaWriter(self.connect_products())
		with self.assertRaises(ValueError):
			writer.update_product("prod_1", {"title": "x", "variants": []})
		with self.assertRaises(ValueError):
			writer.update_product("prod_1", {"status": "draft"})
		with self.assertRaises(ValueError):
			writer._call("POST", "products/prod_1/delete", body={})
		with self.assertRaises(ValueError):
			writer._call("POST", "products/prod_1/variants/variant_1/delete", body={})
		self.assertEqual(self.medusa.writes(), [])


class TestWhereThePimSaysNo(ProductCase):
	"""PIM D33 (Frank, 21 Dec 2026): upstream can say no, Matlao can say no, only upstream can say yes.
	A Medusa sales channel whose line names a PIM Sales Surface gets only what the PIM lets be sold there."""

	def setUp(self):
		super().setUp()
		from cetech_commerce_bridge.tests.test_sales_channel import APP, WEB, sales_channel

		self.app_surface = make_surface(
			"medusaprod_app", "Matlao app", self.store.name, audiences=["retail"], surface_kind="Marketplace"
		)
		self.lines = [
			{
				"medusa_sales_channel": MATLAO,
				"sales_channel": sales_channel(APP),
				"sales_surface": self.app_surface.name,
			},
			{"medusa_sales_channel": NEXTJS, "sales_channel": sales_channel(WEB)},
		]

	def channels(self, number=-1):
		payload = frappe.parse_json(self.changes()[number].payload)
		return sorted(c["id"] for c in payload["product"]["sales_channels"])

	def keep_off(self, model, surface, reason="Brand rule"):
		doc = frappe.get_doc("PIM Product Model", model.name)
		doc.append("not_sold_on", {"sales_surface": surface.name, "reason": reason})
		doc.save()

	def test_a_line_without_a_surface_changes_nothing(self):
		self.product("mp_plain", "Plain")
		lines = [{**line, "sales_surface": None} for line in self.lines]
		queue_products(self.connect_products(medusa_channels=lines), commit=False)
		self.assertEqual(self.channels(), [MATLAO, NEXTJS])

	def test_a_product_the_pim_keeps_off_the_app_goes_only_to_the_other_channel(self):
		model, _listings = self.product("mp_nomatlao", "Not on Matlao")
		self.assertEqual(sorted(self.medusa.channel_companies), [MATLAO, NEXTJS])
		connection = self.connect_products(medusa_channels=self.lines)
		queue_products(connection, commit=False)
		self.assertEqual(self.channels(), [MATLAO, NEXTJS])
		self.keep_off(model, self.app_surface)
		queue_products(connection, commit=False)
		self.assertEqual(self.channels(), [NEXTJS])
		note = frappe.db.get_value(CONNECTION, connection, "last_products_note")
		self.assertIn("kept 1 product out of one or more sales channels", note)
		self.send_all()
		self.assertEqual(self.medusa.catalogue[0]["sales_channels"], [{"id": NEXTJS}])

	def listed_on_both(self, code, title):
		"""A product in two colours, each listed on the web store's surface and on the app's."""
		model, listings = self.product(code, title, colours=[self.red, self.blue])
		for listing in listings:
			offer = frappe.db.get_value("PIM Listing", listing.name, "sellable_offer")
			second = make_listing(offer, self.app_surface.name, locale="en-GH", audiences=["retail"])
			self.approve(second)
			prepare_publication_snapshot(second.name)
		rows = [
			{"sales_surface": surface.name, "company": erp.COMPANY}
			for surface in (self.first_surface, self.app_surface)
		]
		return model, rows

	def test_an_item_listed_on_two_surfaces_of_a_company_is_one_variant(self):
		_model, rows = self.listed_on_both("mp_both", "On both")
		connection = self.connect_products(rows, medusa_channels=self.lines)
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		self.send_all()
		[made] = self.medusa.catalogue
		self.assertEqual(sorted(v["options"]["Colour"] for v in made["variants"]), ["Blue", "Red"])
		self.assertEqual(self.channels(), [MATLAO, NEXTJS])
		self.assertTrue(all(change.status == SENT for change in self.changes()), self.said())

	def test_kept_off_one_of_two_surfaces_closes_only_that_channel(self):
		model, rows = self.listed_on_both("mp_oneoff", "Off the app")
		connection = self.connect_products(rows, medusa_channels=self.lines)
		self.keep_off(model, self.app_surface)
		queue_products(connection, commit=False)
		self.assertEqual(self.channels(), [NEXTJS])

	def test_kept_off_a_surface_no_channel_answers_to_goes_nowhere(self):
		model, rows = self.listed_on_both("mp_nogate", "No line for the app")
		connection = self.connect_products(rows)
		queue_products(connection, commit=False)
		self.keep_off(model, self.app_surface)
		self.send_all()
		queue_products(connection, commit=False)
		self.assertEqual(self.channels(), [])

	def test_a_business_kept_off_the_app_surface(self):
		model, _listings = self.product("mp_owner", "Owner's goods")
		frappe.db.set_value("PIM Product Model", model.name, "owning_business", erp.COMPANY)
		surface = frappe.get_doc("PIM Sales Surface", self.app_surface.name)
		surface.append(
			"businesses_not_sold_here", {"owning_business": erp.COMPANY, "reason": "Own shop only"}
		)
		surface.save()
		queue_products(self.connect_products(medusa_channels=self.lines), commit=False)
		self.assertEqual(self.channels(), [NEXTJS])

	def test_a_switched_off_surface_lets_nothing_into_its_channel(self):
		self.product("mp_off", "Off")
		frappe.db.set_value("PIM Sales Surface", self.app_surface.name, "enabled", 0)
		queue_products(self.connect_products(medusa_channels=self.lines), commit=False)
		self.assertEqual(self.channels(), [NEXTJS])

	def test_not_sold_online_takes_a_product_the_store_has_out_of_every_channel(self):
		model, _listings = self.product("mp_inperson", "In person only")
		connection = self.connect_products(medusa_channels=self.lines)
		queue_products(connection, commit=False)
		self.send_all()
		self.assertEqual(len(self.medusa.catalogue), 1)
		doc = frappe.get_doc("PIM Product Model", model.name)
		doc.not_sold_online = 1
		doc.save()
		queue_products(connection, commit=False)
		self.assertEqual(self.channels(), [])
		self.send_all()
		self.assertEqual(self.medusa.catalogue[0]["sales_channels"], [])
		self.assertTrue(all(change.status == SENT for change in self.changes()), self.said())

	def turns(self):
		"""``{product: its turn}`` of what waits on the send list."""
		return {
			row.business_key.removeprefix("product:"): row.turn
			for row in frappe.get_all(
				CHANGE,
				filters={"external_instance": self.store.name, "operation": PRODUCT, "status": "Waiting"},
				fields=["business_key", "turn"],
			)
		}

	def test_a_stop_goes_before_everything_and_takes_the_place_of_an_older_save(self):
		model, _listings = self.product("mp_first", "Stopped soon")
		connection = self.connect_products(medusa_channels=self.lines)
		queue_products(connection, commit=False)
		self.assertEqual(self.turns(), {"mp_first": TURN_REST})
		self.send_all()
		# A new price waits when the stop comes, behind another product.
		self.product("mp_other", "Another")
		frappe.db.set_value("Item Price", {"item_code": "MP_FIRST"}, "price_list_rate", 77)
		queue_products(connection, commit=False)
		self.assertEqual(self.turns(), {"mp_first": TURN_REST, "mp_other": TURN_REST})
		doc = frappe.get_doc("PIM Product Model", model.name)
		doc.not_sold_online = 1
		doc.save()
		queue_products(connection, commit=False)
		self.assertEqual(self.turns(), {"mp_first": TURN_STOP, "mp_other": TURN_REST})
		process_due(commit=False)
		self.assertEqual([row["title"] for row in self.medusa.catalogue], ["Stopped soon", "Another"])
		self.assertEqual(self.medusa.catalogue[0]["sales_channels"], [])
		# Sold again: that is not a stop.
		doc.reload()
		doc.not_sold_online = 0
		doc.save()
		queue_products(connection, commit=False)
		self.assertEqual(self.turns(), {"mp_first": TURN_REST})

	def test_one_channel_less_is_a_stop_too(self):
		model, _listings = self.product("mp_less", "One shop less")
		connection = self.connect_products(medusa_channels=self.lines)
		queue_products(connection, commit=False)
		self.send_all()
		self.keep_off(model, self.app_surface)
		queue_products(connection, commit=False)
		self.assertEqual(self.turns(), {"mp_less": TURN_STOP})

	def test_a_product_stopped_before_it_was_first_sent_does_not_go_on_sale(self):
		model, _listings = self.product("mp_early", "Stopped early")
		connection = self.connect_products(medusa_channels=self.lines)
		queue_products(connection, commit=False)
		doc = frappe.get_doc("PIM Product Model", model.name)
		doc.not_sold_online = 1
		doc.save()
		queue_products(connection, commit=False)
		self.send_all()
		self.assertEqual([row["sales_channels"] for row in self.medusa.catalogue], [[]])

	def no_price_any_more(self, item):
		frappe.db.set_value("Item Price", {"item_code": item}, "price_list_rate", 0)

	def test_a_stop_needs_no_price(self):
		"""A product that is stopped and has lost its price leaves the shop all the same."""
		model, _listings = self.product("mp_stopped", "Stopped, no price")
		self.product("mp_goes_on", "Goes on, no price")
		connection = self.connect_products(medusa_channels=self.lines)
		queue_products(connection, commit=False)
		self.send_all()
		for item in ("MP_STOPPED", "MP_GOES_ON"):
			self.no_price_any_more(item)
		doc = frappe.get_doc("PIM Product Model", model.name)
		doc.not_sold_online = 1
		doc.save()
		self.assertEqual(queue_products(connection, commit=False).stopped, 1)
		self.send_all()
		there = {row["title"]: row["sales_channels"] for row in self.medusa.catalogue}
		self.assertEqual(there["Stopped, no price"], [])
		self.assertEqual(len(there["Goes on, no price"]), 2)
		self.assertEqual(queue_products(connection, commit=False).stopped, 0)

	def test_a_stop_on_one_channel_needs_no_price(self):
		model, _listings = self.product("mp_offapp", "Off the app, no price")
		connection = self.connect_products(medusa_channels=self.lines)
		queue_products(connection, commit=False)
		self.send_all()
		self.no_price_any_more("MP_OFFAPP")
		self.keep_off(model, self.app_surface)
		queue_products(connection, commit=False)
		self.send_all()
		self.assertEqual(self.medusa.catalogue[0]["sales_channels"], [{"id": NEXTJS}])

	def test_a_stop_reaches_a_product_listed_for_two_companies(self):
		model, [listing] = self.product("mp_twice", "Two companies")
		connection = self.connect_products(
			[
				{"sales_surface": self.first_surface.name, "company": erp.COMPANY},
				{"sales_surface": self.second_surface.name, "company": SECOND},
			],
			medusa_channels=self.lines,
		)
		queue_products(connection, commit=False)
		self.send_all()
		second = make_listing(
			listing.sellable_offer, self.second_surface.name, locale="en-GH", audiences=["retail"]
		)
		self.approve(second)
		prepare_publication_snapshot(second.name)
		doc = frappe.get_doc("PIM Product Model", model.name)
		doc.not_sold_online = 1
		doc.save()
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.two_companies, counts.stopped), (1, 1))
		note = frappe.db.get_value(CONNECTION, connection, "last_products_note")
		# Stopped everywhere: nothing is left for a person to do, so no advice is given.
		self.assertIn("one Medusa product sells for one company. It was left out.", note)
		self.assertNotIn("Not Sold On list", note)
		self.send_all()
		self.assertEqual(self.medusa.catalogue[0]["sales_channels"], [])

	def for_two_companies(self, code, title):
		"""A product of the first company, approved for the app's surface as well, which the second company
		sells on: the model, and Which Company Each Sales Surface Sells For."""
		model, [listing] = self.product(code, title)
		second = make_listing(
			listing.sellable_offer, self.app_surface.name, locale="en-GH", audiences=["retail"]
		)
		self.approve(second)
		prepare_publication_snapshot(second.name)
		rows = [
			{"sales_surface": self.first_surface.name, "company": erp.COMPANY},
			{"sales_surface": self.app_surface.name, "company": SECOND},
		]
		return model, rows

	def test_kept_off_the_other_companys_surface_it_goes_on_for_its_own_company(self):
		"""Not Sold On is how an approved product is taken off a surface. Found on the practice system
		on 26 Dec 2026: such a product was still left out, and told to be taken off one surface."""
		model, rows = self.for_two_companies("mp_theirs", "Kept off theirs")
		connection = self.connect_products(rows, medusa_channels=self.lines)
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.two_companies, counts.listed), (1, 0))
		note = frappe.db.get_value(CONNECTION, connection, "last_products_note")
		self.assertIn("put the surface of one company on the product's Not Sold On list", note)
		self.keep_off(model, self.app_surface)
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.two_companies, counts.listed), (0, 1))
		self.assertNotIn("two companies", frappe.db.get_value(CONNECTION, connection, "last_products_note"))
		# Its own company sells it, and the channel that answers to the surface it is kept off stays closed.
		self.assertEqual(self.channels(), [NEXTJS])
		sent = frappe.parse_json(self.changes()[-1].payload)["product"]["metadata"]
		self.assertEqual(sent["company_name"], erp.COMPANY)

	def test_kept_off_a_surface_no_channel_answers_to_says_what_is_missing(self):
		"""The Not Sold On list already names the other company's surface: the advice is not given twice."""
		model, rows = self.for_two_companies("mp_noline", "No line for theirs")
		connection = self.connect_products(rows)
		self.keep_off(model, self.app_surface)
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.two_companies, counts.listed), (1, 0))
		note = frappe.db.get_value(CONNECTION, connection, "last_products_note")
		self.assertIn("no line under Sales Channel for Each Medusa Sales Channel names that surface", note)
		self.assertNotIn("put the surface of one company", note)

	def test_a_stop_needs_no_approval(self):
		"""Edited and not approved again, and kept off the app: the app's channel closes at once."""
		model, _listings = self.product("mp_edited", "Edited and stopped")
		connection = self.connect_products(medusa_channels=self.lines)
		queue_products(connection, commit=False)
		self.send_all()
		self.reopen(model)
		self.keep_off(model, self.app_surface)
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.not_current, counts.stopped), (1, 1))
		self.send_all()
		self.assertEqual(self.medusa.catalogue[0]["sales_channels"], [{"id": NEXTJS}])

	def reopen(self, model):
		frappe.set_user(self.manager.name)
		apply_workflow(frappe.get_doc("PIM Product Model", model.name), "Reopen")
		frappe.set_user("Administrator")

	def test_without_a_stop_nothing_is_taken_off(self):
		"""No price, no approval, two companies or a surface switched off: none of these is a stop."""
		self.product("mp_noprice", "No price")
		edited, _listings = self.product("mp_reopened", "Reopened")
		_model, [listing] = self.product("mp_two", "Two companies")
		connection = self.connect_products(
			[
				{"sales_surface": self.first_surface.name, "company": erp.COMPANY},
				{"sales_surface": self.second_surface.name, "company": SECOND},
			],
			medusa_channels=self.lines,
		)
		queue_products(connection, commit=False)
		self.send_all()
		sent = len(self.changes())
		self.no_price_any_more("MP_NOPRICE")
		self.reopen(edited)
		second = make_listing(
			listing.sellable_offer, self.second_surface.name, locale="en-GH", audiences=["retail"]
		)
		self.approve(second)
		prepare_publication_snapshot(second.name)
		frappe.db.set_value("PIM Sales Surface", self.app_surface.name, "enabled", 0)
		counts = queue_products(connection, commit=False)
		self.assertEqual(
			(counts.no_price, counts.not_current, counts.two_companies, counts.stopped), (1, 1, 1, 0)
		)
		self.assertEqual(len(self.changes()), sent)
		self.assertTrue(all(len(row["sales_channels"]) == 2 for row in self.medusa.catalogue))

	def test_kept_off_one_surface_and_waiting_on_the_other_closes_one_channel(self):
		model, rows = self.listed_on_both("mp_half", "Off the app, reopened")
		connection = self.connect_products(rows, medusa_channels=self.lines)
		queue_products(connection, commit=False)
		self.send_all()
		self.reopen(model)
		self.keep_off(model, self.app_surface)
		self.assertEqual(queue_products(connection, commit=False).stopped, 1)
		self.send_all()
		self.assertEqual(self.medusa.catalogue[0]["sales_channels"], [{"id": NEXTJS}])

	def test_a_new_product_kept_out_of_every_channel_is_not_made(self):
		model, _listings = self.product("mp_never", "Never online")
		frappe.db.set_value("PIM Product Model", model.name, "not_sold_online", 1)
		for listing in _listings:
			frappe.get_doc("PIM Listing", listing.name).save()
		queue_products(self.connect_products(medusa_channels=self.lines), commit=False)
		self.assertEqual(self.changes(), [])
		self.assertEqual(self.medusa.catalogue, [])

	def switch_listings(self, listings, enabled):
		for listing in listings:
			frappe.db.set_value("PIM Listing", listing.name, "enabled", enabled)

	def test_a_product_no_longer_listed_goes_off_sale_once_and_comes_back_when_listed_again(self):
		_model, listings = self.product("mp_unlisted", "No longer listed")
		_other, _listings = self.product("mp_stays", "Stays")
		connection = self.connect_products(medusa_channels=self.lines)
		queue_products(connection, commit=False)
		self.send_all()
		self.switch_listings(listings, 0)
		self.assertEqual(queue_products(connection, commit=False).taken_off, 1)
		self.assertIn(
			"1 product that the PIM no longer lists",
			frappe.db.get_value(CONNECTION, connection, "last_products_note"),
		)
		self.send_all()
		there = {row["title"]: row for row in self.medusa.catalogue}
		self.assertEqual(there["No longer listed"]["sales_channels"], [])
		self.assertEqual(len(there["Stays"]["sales_channels"]), 2)
		self.assertEqual(queue_products(connection, commit=False).taken_off, 0)
		self.switch_listings(listings, 1)
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		self.send_all()
		there = {row["title"]: row for row in self.medusa.catalogue}
		self.assertEqual(len(there["No longer listed"]["sales_channels"]), 2)
		self.assertTrue(all(change.status == SENT for change in self.changes()), self.said())

	def test_working_out_one_product_takes_no_other_off_sale(self):
		_model, listings = self.product("mp_other_gone", "Other")
		one, _listings = self.product("mp_this_one", "This one")
		connection = self.connect_products(medusa_channels=self.lines)
		queue_products(connection, commit=False)
		self.send_all()
		self.switch_listings(listings, 0)
		self.assertEqual(queue_products(connection, commit=False, product=one.name).taken_off, 0)

	def test_a_surface_switched_off_or_taken_from_the_connection_takes_no_product_off_sale(self):
		self.product("mp_surface", "On a surface")
		connection = self.connect_products(medusa_channels=self.lines)
		queue_products(connection, commit=False)
		self.send_all()
		frappe.db.set_value("PIM Sales Surface", self.first_surface.name, "enabled", 0)
		self.assertEqual(queue_products(connection, commit=False).taken_off, 0)
		doc = frappe.get_doc(CONNECTION, connection)
		doc.medusa_surfaces[0].sales_surface = self.app_surface.name
		doc.save()
		self.assertEqual(queue_products(connection, commit=False).taken_off, 0)
