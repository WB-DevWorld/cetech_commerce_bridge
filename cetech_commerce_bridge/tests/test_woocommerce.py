# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import socket
import urllib.request

import frappe
from cetech_pim.publication import CONTRACT_VERSION
from cetech_pim.publication.adapter import get_adapter, registered_adapters
from cetech_pim.publication.contract import assert_no_secrets, build_publication_contract
from cetech_pim.publication.snapshots import prepare_publication_snapshot, snapshot_is_current
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import (
	make_attribute,
	make_catalogue_complete,
	make_category,
	make_family,
	make_group,
	make_instance,
	make_item,
	make_listing,
	make_localized_content,
	make_mapping,
	make_media_asset,
	make_model,
	make_offer,
	make_private_file,
	make_product_media,
	make_sku,
	make_surface,
	make_system,
	make_user,
)
from frappe.model.workflow import apply_workflow

from cetech_commerce_bridge.woocommerce import ADAPTER_CONTRACT
from cetech_commerce_bridge.woocommerce.plan import preflight_woocommerce_plan, prepare_woocommerce_plan
from cetech_commerce_bridge.woocommerce.transform import (
	WooCommerceAdapter,
	build_woocommerce_plan,
	contains_price_or_stock,
)


class TestWooCommerceProvider(PIMTestCase):
	def test_publication_media_uses_role_validity_and_password_copy_is_allowed(self):
		built = self._catalogue("lock")
		content = frappe.get_doc(
			"PIM Localized Content", {"product_model": built["model"].name, "locale": "en-GH"}
		)
		content.title = "Smart Door Lock"
		content.long_description = "Supports fingerprint, card, PIN and password access."
		content.append("benefits", {"benefit_text": "Password access", "sort_order": 1})
		content.save()
		alternate = frappe.db.get_value(
			"PIM Product Media",
			{"product_model": built["model"].name, "media_role": "alternate_image"},
			"name",
		)
		self.assertTrue(alternate)
		role = frappe.get_doc("PIM Media Role", "alternate_image")
		role.enabled = 0
		role.save()
		payload = build_publication_contract(built["listing"].name)
		roles = [row["media_role"] for row in payload["media"]]
		self.assertNotIn("alternate_image", roles)
		self.assertIn("primary_image", roles)
		role.enabled = 1
		role.save()
		placement = frappe.get_doc("PIM Product Media", alternate)
		placement.enabled = 0
		placement.save()
		payload = build_publication_contract(built["listing"].name)
		self.assertNotIn("alternate_image", [row["media_role"] for row in payload["media"]])
		asset_name = frappe.db.get_value("PIM Product Media", alternate, "media_asset")
		frappe.db.set_value("PIM Media Asset", asset_name, "file", "missing-file", update_modified=False)
		frappe.db.set_value("PIM Product Media", alternate, "enabled", 1, update_modified=False)
		payload = build_publication_contract(built["listing"].name)
		self.assertNotIn(asset_name, [row["asset_code"] for row in payload["media"]])
		listing = self._approve_existing(built)
		snapshot = prepare_publication_snapshot(listing.name)
		self.assertIn("password access", snapshot.canonical_payload)
		with self.assertRaises(frappe.ValidationError):
			assert_no_secrets({"content": {"title": "Smart Door Lock", "consumer" + "_key": "secret"}})

	def test_simple_plan_is_deterministic_and_has_no_price_or_stock(self):
		built = self._catalogue("sd50", title="SD-50 Hand Test Pump")
		make_localized_content(
			built["model"].name,
			locale="fr-FR",
			title="Pompe",
			short_description="Courte",
			long_description="Longue",
			slug="sd50-pompe",
		)
		built["model"] = self._approve(built["model"], built["editor"], built["reviewer"], built["manager"])
		built["listing"] = self._approve(
			built["listing"], built["editor"], built["reviewer"], built["manager"]
		)
		prepare_publication_snapshot(built["listing"].name)
		profile = self._profile(built, "Simple", [built["listing"].name])
		before = self._review(built)
		erp = self._erp(built["item"])
		first = self._without_network(lambda: prepare_woocommerce_plan(profile.name))
		second = preflight_woocommerce_plan(profile.name)
		self.assertEqual(first["provider_document_hash"], second["provider_document_hash"])
		self.assertEqual(first["adapter"]["adapter_contract"], ADAPTER_CONTRACT)
		self.assertEqual(first["inputs"]["publication_contract"], CONTRACT_VERSION)
		self.assertIn("adapter_contract", first["adapter"])
		self.assertIn("publication_contract", first["inputs"])
		document = first["simple_product"]["document"]
		self.assertEqual(document["type"], "simple")
		self.assertEqual(document["status"], "draft")
		self.assertEqual(document["catalog_visibility"], "hidden")
		self.assertEqual(document["name"], "SD-50 Hand Test Pump")
		self.assertNotEqual(document["name"], "Pompe")
		sku_code = frappe.db.get_value("PIM SKU", built["sku"].name, "sku_code")
		self.assertRegex(sku_code, r"^(PIM|CT)-\d{6}$")
		self.assertEqual(document["sku"], sku_code)
		self.assertNotEqual(document["sku"], built["item"].item_code)
		self.assertFalse(contains_price_or_stock(first))
		self.assertEqual(first["simple_product"]["remote_identity"]["verified"], False)
		self.assertEqual(self._review(built), before)
		self.assertEqual(self._erp(built["item"]), erp)
		self.assertEqual(
			frappe.db.get_value(
				"PIM Publication Snapshot", first["simple_product"]["snapshot"], "canonical_payload"
			),
			prepare_publication_snapshot(built["listing"].name).canonical_payload,
		)
		self.assertFalse(
			frappe.has_permission("PIM WooCommerce Publication Profile", "write", user=built["editor"].name)
		)
		# The PIM finds this app's adapter through the hook, and names no store itself.
		self.assertEqual(
			registered_adapters()["woocommerce"],
			"cetech_commerce_bridge.woocommerce.transform.WooCommerceAdapter",
		)
		self.assertIs(get_adapter("woocommerce").__class__, WooCommerceAdapter)
		with self.assertRaises(KeyError):
			get_adapter("not-a-provider")
		self.assertNotIn(
			"module",
			{field.fieldname for field in frappe.get_meta("PIM WooCommerce Publication Profile").fields},
		)

	def test_variable_plan_uses_variant_dimensions_and_current_snapshots(self):
		built = self._catalogue("paint", title="Leyland Paint")
		second = self._sibling_listing(built, "20L", "20 L")
		built["model"] = self._approve(built["model"], built["editor"], built["reviewer"], built["manager"])
		built["listing"] = self._approve(
			built["listing"], built["editor"], built["reviewer"], built["manager"]
		)
		second = self._approve(second, built["editor"], built["reviewer"], built["manager"])
		prepare_publication_snapshot(built["listing"].name)
		prepare_publication_snapshot(second.name)
		volume = f"{built['code']}_volume"
		colour = f"{built['code']}_colour"
		profile = self._profile(built, "Variable", [built["listing"].name, second.name])
		plan = preflight_woocommerce_plan(profile.name)
		self.assertTrue(plan["transformable"])
		parent = plan["variable_parent"]["document"]
		self.assertEqual(parent["type"], "variable")
		self.assertIsNone(parent.get("sku"))
		selectors = [row for row in parent["attributes"] if row["variation"]]
		specs = [row for row in parent["attributes"] if not row["variation"]]
		self.assertEqual([row["name"] for row in selectors], ["Volume"])
		self.assertEqual(selectors[0]["options"], ["20 L", "4.5 L"])
		self.assertTrue(all(row["name"] != "Volume" for row in specs))
		self.assertTrue(any(row["name"] == "Colour" and row["variation"] is False for row in specs))
		self.assertEqual(len(plan["variations"]), 2)
		self.assertEqual(
			sorted(row["document"]["sku"] for row in plan["variations"]),
			sorted(
				frappe.db.get_value("PIM SKU", name, "sku_code") for name in (built["sku"].name, second.sku)
			),
		)
		self.assertEqual(plan["variable_parent"]["remote_identity"]["internal_doctype"], "PIM Product Model")
		self.assertEqual(plan["variations"][0]["remote_identity"]["entity_type"], "variation")
		unconfigured = build_woocommerce_plan(
			{
				"topology": "Unconfigured",
				"snapshots": [],
				"variant_dimensions": [],
				"mappings": {},
			}
		)
		self.assertFalse(unconfigured["transformable"])
		self.assertFalse(unconfigured["transportable"])
		lone = self._catalogue("lone", title="One Can")
		missing = self._sibling_listing(lone, "missing", "Missing")
		lone["model"] = self._approve(lone["model"], lone["editor"], lone["reviewer"], lone["manager"])
		lone["listing"] = self._approve(lone["listing"], lone["editor"], lone["reviewer"], lone["manager"])
		prepare_publication_snapshot(lone["listing"].name)
		gap = self._profile(lone, "Variable", [lone["listing"].name, missing.name])
		gapped = preflight_woocommerce_plan(gap.name)
		self.assertFalse(gapped["transformable"])
		self.assertIn(
			"has to be prepared",
			" ".join(row["message"] for row in gapped["blocking_dependencies"]),
		)
		self._act(frappe.get_doc("PIM Product Model", built["model"].name), "Reopen", built["manager"].name)
		model = frappe.get_doc("PIM Product Model", built["model"].name)
		model.lifecycle_status = "Discontinued"
		model.save()
		self._approve(model, built["editor"], built["reviewer"], built["manager"])
		stale = preflight_woocommerce_plan(profile.name)
		self.assertFalse(stale["transformable"])
		self.assertNotIn(volume, [row["name"] for row in specs])
		self.assertNotEqual(colour, volume)

	def test_packaging_offers_are_not_automatic_variations(self):
		built = self._catalogue("tape", title="Masking Tape")
		built["offer"].display_label = "Single Piece"
		built["offer"].save()
		roll = make_offer(f"{built['code']}-roll", built["sku"].name, "Roll of 5", quantity=5)
		roll_listing = make_listing(roll.name, built["surface"].name, locale="en-GH", audiences=["retail"])
		built["model"] = self._approve(built["model"], built["editor"], built["reviewer"], built["manager"])
		built["listing"] = self._approve(
			built["listing"], built["editor"], built["reviewer"], built["manager"]
		)
		prepare_publication_snapshot(built["listing"].name)
		profile = self._profile(built, "Simple", [built["listing"].name])
		plan = preflight_woocommerce_plan(profile.name)
		text = frappe.as_json(plan)
		self.assertEqual(plan["simple_product"]["document"]["type"], "simple")
		self.assertNotIn("Roll of 5", text)
		self.assertNotIn(roll_listing.name, text)
		self.assertEqual(plan["variations"], [])

	def test_piece_box_and_carton_of_one_item_are_three_choices(self):
		"""One Item sold three ways: the customer picks the pack, and each pack has its own SKU."""
		from cetech_commerce_bridge.woocommerce.plan_snapshots import capture_woocommerce_plan

		built = self._catalogue("screw", title="Bronze Wood Screw")
		built["offer"].display_label = "Single screw"
		built["offer"].save()
		box = make_offer(f"{built['code']}-box", built["sku"].name, "Box of 50", quantity=50, pack_unit="Box")
		carton = make_offer(
			f"{built['code']}-carton", built["sku"].name, "Carton of 500", quantity=500, pack_unit="Carton"
		)
		listings = [built["listing"]]
		for offer in (carton, box):
			listings.append(
				make_listing(offer.name, built["surface"].name, locale="en-GH", audiences=["retail"])
			)
		built["model"] = self._approve(built["model"], built["editor"], built["reviewer"], built["manager"])
		names = []
		for listing in listings:
			approved = self._approve(listing, built["editor"], built["reviewer"], built["manager"])
			names.append(approved.name)
		profile = self._profile(built, "Variable", names)

		# Before the listings are prepared, the refusal says why.
		frappe.set_user(built["manager"].name)
		with self.assertRaises(frappe.ValidationError) as caught:
			capture_woocommerce_plan(profile.name)
		frappe.set_user("Administrator")
		self.assertIn("was not captured", str(caught.exception))
		self.assertIn("Not prepared yet: " + ", ".join(sorted(names)), str(caught.exception))
		self.assertIn("Local preparation, Prepare", str(caught.exception))
		self.assertNotIn("family", str(caught.exception))

		for name in names:
			prepare_publication_snapshot(name)
		# An offer label changed after preparing: the refusal names that listing.
		frappe.db.set_value(
			"PIM Sellable Offer", box.name, "display_label", "Box (50)", update_modified=False
		)
		frappe.set_user(built["manager"].name)
		with self.assertRaises(frappe.ValidationError) as caught:
			capture_woocommerce_plan(profile.name)
		frappe.set_user("Administrator")
		self.assertIn("Prepared, but changed or no longer approved since: " + names[2], str(caught.exception))
		frappe.db.set_value(
			"PIM Sellable Offer", box.name, "display_label", "Box of 50", update_modified=False
		)
		plan = preflight_woocommerce_plan(profile.name)
		code = frappe.db.get_value("PIM SKU", built["sku"].name, "sku_code")
		self.assertTrue(plan["transformable"])
		self.assertEqual(plan["blocking_dependencies"], [])
		selectors = [row for row in plan["variable_parent"]["document"]["attributes"] if row["variation"]]
		self.assertEqual(
			[(row["name"], row["options"]) for row in selectors],
			[("Pack size", ["Single screw", "Box of 50", "Carton of 500"])],
		)
		self.assertEqual(
			plan["variable_parent"]["document"]["default_attributes"],
			[{"name": "Pack size", "option": "Single screw"}],
		)
		by_pack = {
			row["document"]["attributes"][0]["option"]: row["document"]["sku"] for row in plan["variations"]
		}
		# One unit carries the item's code; each pack has a plain code of its own.
		stored = {
			label: frappe.db.get_value("PIM Sellable Offer", offer.name, "store_sku")
			for label, offer in (("Box of 50", box), ("Carton of 500", carton))
		}
		self.assertEqual(by_pack, {"Single screw": code, **stored})
		self.assertEqual(len(set(by_pack.values())), 3)
		for value in by_pack.values():
			self.assertRegex(value, r"^(PIM|CT)-\d{6}$")
		self.assertFalse(contains_price_or_stock(plan))
		for offer in (built["offer"], box, carton):
			self.assertEqual(frappe.db.get_value("PIM Sellable Offer", offer.name, "store_sku_locked"), 1)
		self.assertEqual(frappe.db.count("Item", {"name": built["item"].name}), 1)

	def test_dependencies_block_transport_without_touching_the_snapshot(self):
		built = self._approved("pump", title="Surface Pump")
		profile = self._profile(built, "Simple", [built["listing"].name])
		stored = prepare_publication_snapshot(built["listing"].name).canonical_payload
		blocked = preflight_woocommerce_plan(profile.name)
		self.assertTrue(blocked["transformable"])
		self.assertFalse(blocked["transportable"])
		self.assertTrue(
			any(row["dependency_type"] == "category" for row in blocked["unresolved_dependencies"])
		)
		self.assertTrue(any(row["dependency_type"] == "media" for row in blocked["unresolved_dependencies"]))
		self.assertTrue(snapshot_is_current(blocked["simple_product"]["snapshot"]))
		category = frappe.db.get_value("PIM Category", {"category_code": f"{built['code']}_pumps"}, "name")
		make_mapping(
			built["instance"].name, "PIM Category", category, "15", entity_type="category", locale="en-GH"
		)
		asset = frappe.db.get_value(
			"PIM Product Media",
			{"product_model": built["model"].name, "media_role": "primary_image"},
			"media_asset",
		)
		alternate = frappe.db.get_value(
			"PIM Product Media",
			{"product_model": built["model"].name, "media_role": "alternate_image"},
			"media_asset",
		)
		file_name = frappe.db.get_value("PIM Media Asset", asset, "file")
		self.assertEqual(int(frappe.db.get_value("File", file_name, "is_private")), 1)
		make_mapping(
			built["instance"].name, "PIM Media Asset", asset, "88", entity_type="media", locale="en-GH"
		)
		make_mapping(
			built["instance"].name, "PIM Media Asset", alternate, "89", entity_type="media", locale="en-GH"
		)
		resolved = preflight_woocommerce_plan(profile.name)
		self.assertTrue(resolved["transportable"])
		self.assertEqual(resolved["simple_product"]["document"]["categories"], [{"id": 15}])
		self.assertEqual(resolved["simple_product"]["document"]["images"][0]["id"], 88)
		self.assertEqual(resolved["simple_product"]["document"]["images"][0]["position"], 0)
		self.assertEqual(resolved["media_dependencies"][0]["media_role"], "primary_image")
		self.assertGreater(len(resolved["media_dependencies"]), 1)
		self.assertEqual(resolved["media_dependencies"][1]["media_role"], "alternate_image")
		self.assertNotEqual(resolved["provider_document_hash"], blocked["provider_document_hash"])
		self.assertEqual(
			frappe.db.get_value(
				"PIM Publication Snapshot", resolved["simple_product"]["snapshot"], "canonical_payload"
			),
			stored,
		)
		self.assertEqual(int(frappe.db.get_value("File", file_name, "is_private")), 1)
		mapping = frappe.db.get_value(
			"PIM External Entity Mapping",
			{"external_instance": built["instance"].name, "external_id": "15"},
			"name",
		)
		frappe.db.set_value(
			"PIM External Entity Mapping", mapping, "modified", frappe.utils.now(), update_modified=False
		)
		self.assertEqual(
			preflight_woocommerce_plan(profile.name)["provider_document_hash"],
			resolved["provider_document_hash"],
		)

	def test_training_and_production_plans_stay_apart_and_live_does_not_send(self):
		built = self._approved("lane", title="Lane Pump")
		production = self._production_target(built)
		prod_listing = make_listing(
			built["offer"].name, production["surface"].name, locale="en-GH", audiences=["retail"]
		)
		prod_listing = self._approve(prod_listing, built["editor"], built["reviewer"], built["manager"])
		prepare_publication_snapshot(prod_listing.name)
		left = self._profile(built, "Simple", [built["listing"].name])
		right_built = dict(built)
		right_built["instance"] = production["instance"]
		right_built["surface"] = production["surface"]
		right = self._profile(right_built, "Simple", [prod_listing.name])
		make_mapping(
			built["instance"].name,
			"PIM Listing",
			built["listing"].name,
			"410",
			entity_type="product",
			locale="en-GH",
		)
		make_mapping(
			production["instance"].name,
			"PIM Listing",
			prod_listing.name,
			"410",
			entity_type="product",
			locale="en-GH",
		)
		training = preflight_woocommerce_plan(left.name)
		live = preflight_woocommerce_plan(right.name)
		self.assertNotEqual(
			training["target"]["external_instance_code"], live["target"]["external_instance_code"]
		)
		self.assertNotEqual(training["provider_document_hash"], live["provider_document_hash"])
		self.assertEqual(training["simple_product"]["remote_identity"]["external_id"], "410")
		self.assertEqual(live["simple_product"]["remote_identity"]["external_id"], "410")
		instance = frappe.get_doc("PIM External Instance", built["instance"].name)
		instance.outbound_mode = "Live"
		instance.save()
		self._without_network(lambda: prepare_woocommerce_plan(left.name))
		self._item_price(built["item"])
		self._stock(built["item"])
		self.assertEqual(
			preflight_woocommerce_plan(left.name)["provider_document_hash"],
			training["provider_document_hash"],
		)
		changed = dict(training)
		spec = {
			"adapter_contract": "0.9-another-adapter",
			"topology": "Simple",
			"profile": left.name,
			"variant_dimensions": [],
			"mappings": {},
			"snapshots": [
				{
					"name": training["simple_product"]["snapshot"],
					"snapshot_key": "same",
					"payload_hash": training["inputs"]["snapshots"][0]["payload_hash"],
					"current": True,
					"payload": frappe.parse_json(
						frappe.db.get_value(
							"PIM Publication Snapshot",
							training["simple_product"]["snapshot"],
							"canonical_payload",
						)
					),
				}
			],
		}
		other = build_woocommerce_plan(spec)
		self.assertNotEqual(other["provider_document_hash"], training["provider_document_hash"])
		spec["adapter_contract"] = ADAPTER_CONTRACT
		spec["topology"] = "Variable"
		spec["variant_dimensions"] = [{"attribute_code": "size", "attribute_name": "Size"}]
		spec["snapshots"] = spec["snapshots"] + spec["snapshots"]
		variable = build_woocommerce_plan(spec)
		self.assertNotEqual(variable["provider_document_hash"], other["provider_document_hash"])
		self.assertFalse(changed["transportable"])

	def _catalogue(self, code, title="Silverine water pump"):
		group = make_group(f"{code}_group", code)
		voltage = make_attribute(f"{code}_voltage", "Voltage", group.name, "Decimal")
		colour = make_attribute(f"{code}_colour", "Colour", group.name, "Text")
		volume = make_attribute(f"{code}_volume", "Volume", group.name, "Text")
		family = make_family(
			f"{code}_family",
			code,
			[
				{"attribute": voltage.name, "required": 1, "sort_order": 30},
				{"attribute": colour.name, "sort_order": 10},
				{"attribute": volume.name, "variant_dimension": 1, "sort_order": 20},
			],
		)
		model = make_model(
			code,
			title,
			family.name,
			[
				{"attribute": voltage.name, "value_decimal": 240},
				{"attribute": colour.name, "value_text": "Chocolate"},
				{"attribute": volume.name, "value_text": "mixed"},
			],
			manufacturer_model=code.upper(),
		)
		category = make_category(f"{code}_pumps", "Pumps")
		model.primary_category = category.name
		model.save()
		item = make_item(code.upper(), item_name=code)
		sku = make_sku(model.name, item.name, variant_label="4.5 L")
		offer = make_offer(f"{code}-each", sku.name, "4.5 L", quantity=1)
		make_catalogue_complete(model)
		content = frappe.get_doc("PIM Localized Content", {"product_model": model.name, "locale": "en-GH"})
		content.title = title
		content.short_description = "Short"
		content.long_description = "Long"
		content.slug = f"{code}-product"
		content.save()
		primary = frappe.db.get_value(
			"PIM Product Media",
			{"product_model": model.name, "media_role": "primary_image"},
			"name",
		)
		frappe.db.set_value("PIM Product Media", primary, "sort_order", 20, update_modified=False)
		alternate_file = make_private_file(f"{code}-alt.png", content=b"alt-image")
		alternate = make_media_asset(f"{code}_alt", "Alternate", file=alternate_file.name)
		make_product_media(model.name, alternate.name, "alternate_image", sort_order=10)
		system = make_system(f"{code}_system", code)
		instance = make_instance(f"{code}_instance", code, system.name, environment="Staging")
		surface = make_surface(f"{code}_surface", code, instance.name, audiences=["retail"])
		listing = make_listing(offer.name, surface.name, locale="en-GH", audiences=["retail"])
		editor = make_user(f"woo.editor.{code}@example.com", "PIM Editor")
		reviewer = make_user(f"woo.reviewer.{code}@example.com", "PIM Reviewer")
		manager = make_user(f"woo.manager.{code}@example.com", "PIM Manager")
		return {
			"code": code,
			"model": model,
			"item": item,
			"sku": sku,
			"offer": offer,
			"surface": surface,
			"instance": instance,
			"listing": listing,
			"editor": editor,
			"reviewer": reviewer,
			"manager": manager,
		}

	def _approved(self, code, title):
		built = self._catalogue(code, title)
		built["model"] = self._approve(built["model"], built["editor"], built["reviewer"], built["manager"])
		built["listing"] = self._approve(
			built["listing"], built["editor"], built["reviewer"], built["manager"]
		)
		prepare_publication_snapshot(built["listing"].name)
		return built

	def _approve_existing(self, built):
		built["model"] = self._approve(built["model"], built["editor"], built["reviewer"], built["manager"])
		return self._approve(built["listing"], built["editor"], built["reviewer"], built["manager"])

	def _sibling_listing(self, built, suffix, label):
		item = make_item(f"{built['code']}{suffix}".upper(), item_name=suffix)
		sku = make_sku(built["model"].name, item.name, variant_label=label)
		offer = make_offer(f"{built['code']}-{suffix.lower()}", sku.name, label, quantity=1)
		listing = make_listing(offer.name, built["surface"].name, locale="en-GH", audiences=["retail"])
		listing.item_code = item.item_code
		return listing

	def _profile(self, built, topology, listings):
		return frappe.get_doc(
			{
				"doctype": "PIM WooCommerce Publication Profile",
				"external_instance": built["instance"].name,
				"sales_surface": built["surface"].name,
				"product_model": built["model"].name,
				"locale": "en-GH",
				"topology": topology,
				"participating_listings": [{"listing": name} for name in listings],
			}
		).insert()

	def _production_target(self, built):
		instance = make_instance(
			f"{built['code']}_prod",
			f"{built['code']} production",
			frappe.db.get_value("PIM External Instance", built["instance"].name, "external_system"),
			environment="Production",
		)
		surface = make_surface(
			f"{built['code']}_prod_surface", "Production", instance.name, audiences=["retail"]
		)
		return {"instance": instance, "surface": surface}

	def _act(self, doc, action, user):
		frappe.set_user(user)
		try:
			apply_workflow(doc, action)
		finally:
			frappe.set_user("Administrator")
		return frappe.get_doc(doc.doctype, doc.name)

	def _approve(self, doc, editor, reviewer, manager):
		current = frappe.get_doc(doc.doctype, doc.name)
		if current.editorial_state == "Draft":
			current = self._act(current, "Begin Enrichment", editor.name)
		if current.editorial_state == "Enrichment":
			current = self._act(current, "Submit for Review", editor.name)
		if current.editorial_state == "Ready for Review":
			current = self._act(current, "Mark Reviewed", reviewer.name)
		if current.editorial_state == "Reviewed":
			current = self._act(current, "Approve", manager.name)
		return current

	def _review(self, built):
		return {
			"product": frappe.db.get_value(
				"PIM Product Model",
				built["model"].name,
				["editorial_revision", "approval_current"],
				as_dict=True,
			),
			"listing": frappe.db.get_value(
				"PIM Listing",
				built["listing"].name,
				["editorial_revision", "approval_current"],
				as_dict=True,
			),
		}

	def _erp(self, item):
		return {
			"item": frappe.db.get_value(
				"Item", item.name, ["item_code", "item_group", "stock_uom"], as_dict=True
			),
			"stock_ledger": frappe.db.count("Stock Ledger Entry"),
			"bin": frappe.db.count("Bin"),
			"gl_entry": frappe.db.count("GL Entry"),
			"item_price": frappe.db.count("Item Price"),
			"pricing_rule": frappe.db.count("Pricing Rule"),
			"conversion": frappe.db.count("UOM Conversion Detail"),
		}

	def _item_price(self, item):
		if not frappe.db.exists("Price List", "Standard Selling"):
			currency = frappe.db.get_value("Currency", {"enabled": 1}, "name") or "USD"
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": "Standard Selling",
					"currency": currency,
					"selling": 1,
					"enabled": 1,
				}
			).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item.item_code,
				"price_list": "Standard Selling",
				"price_list_rate": 19.5,
			}
		).insert(ignore_permissions=True)

	def _stock(self, item):
		warehouse = frappe.db.get_value("Warehouse", {"is_group": 0}, "name")
		if not warehouse:
			return
		existing = frappe.db.get_value("Bin", {"item_code": item.item_code, "warehouse": warehouse}, "name")
		if existing:
			frappe.db.set_value("Bin", existing, "actual_qty", 8, update_modified=False)
			return
		frappe.get_doc(
			{"doctype": "Bin", "item_code": item.item_code, "warehouse": warehouse, "actual_qty": 8}
		).insert(ignore_permissions=True)

	def _without_network(self, fn):
		calls = {"n": 0}

		def blocked(*args, **kwargs):
			calls["n"] += 1
			raise AssertionError("network")

		original_open = urllib.request.urlopen
		original_socket = socket.create_connection
		urllib.request.urlopen = blocked
		socket.create_connection = blocked
		try:
			result = fn()
		finally:
			urllib.request.urlopen = original_open
			socket.create_connection = original_socket
		self.assertEqual(calls["n"], 0)
		return result
