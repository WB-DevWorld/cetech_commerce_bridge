# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Variant values entered in the PIM reach the WooCommerce plan.

The PIM half of this walk, up to the sealed snapshot, is tested in CETECH PIM
(`cetech_pim.tests.test_variants`). This is the store half: the same real records, three
roles, snapshots, and then the plan a WooCommerce store would be given.
"""

import frappe
from cetech_pim.publication import CONTRACT_VERSION
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import (
	ensure_measured_uom,
	make_attribute,
	make_catalogue_complete,
	make_family,
	make_group,
	make_item,
	make_model,
	make_option,
	make_sku,
	make_user,
)


class TestVariantsReachTheStorePlan(PIMTestCase):
	"""Real records, three roles, snapshots and a plan: paint in two volumes and two colours."""

	def test_listings_are_named_and_the_plan_offers_both_choices(self):
		from cetech_pim.publication.contract import build_publication_contract
		from cetech_pim.publication.snapshots import prepare_publication_snapshot
		from cetech_pim.tests.factories import (
			make_category,
			make_instance,
			make_listing,
			make_offer,
			make_surface,
			make_system,
		)
		from frappe.model.workflow import apply_workflow

		from cetech_commerce_bridge.woocommerce.plan import preflight_woocommerce_plan

		litre = ensure_measured_uom("PIM Plan Litre", "Volume")
		frappe.db.set_value("UOM", litre, "symbol", "L")
		group = make_group("plan_group", "Plan")
		volume = make_attribute("plan_volume", "Volume", group.name, "Measurement")
		colour = make_attribute("plan_colour", "Colour", group.name, "Select")
		finish = make_attribute("plan_finish", "Finish", group.name, "Select")
		cream = make_option(colour.name, "cream", "Cream")
		grey = make_option(colour.name, "grey", "Grey")
		matt = make_option(finish.name, "vinyl_matt", "Vinyl matt")
		family = make_family(
			"plan_paint",
			"Plan Paint",
			[
				{"attribute": volume.name, "required": 1, "variant_dimension": 1, "sort_order": 10},
				{"attribute": colour.name, "required": 1, "variant_dimension": 1, "sort_order": 20},
				{"attribute": finish.name, "required": 1, "sort_order": 30},
			],
		)
		model = make_model(
			"plan_paint_model",
			"Plan Paint",
			family.name,
			[{"attribute": finish.name, "value_option": matt.name}],
			manufacturer_model="PP-1",
		)
		model.primary_category = make_category("plan_paint_cat", "Paint").name
		model.save()
		system = make_system("plan_system", "Plan")
		instance = make_instance("plan_instance", "Plan", system.name, environment="Staging")
		surface = make_surface("plan_surface", "Plan", instance.name, audiences=["retail"])
		editor = make_user("plan.editor@example.com", "PIM Editor")
		reviewer = make_user("plan.reviewer@example.com", "PIM Reviewer")
		manager = make_user("plan.manager@example.com", "PIM Manager")

		listings = []
		for code, litres, option in (
			("PLAN-4-CREAM", 4, cream),
			("PLAN-4-GREY", 4, grey),
			("PLAN-10-CREAM", 10, cream),
		):
			sku = make_sku(
				model.name,
				make_item(code).name,
				variant_values=[
					{"attribute": volume.name, "measurement_value": litres, "measurement_uom": litre},
					{"attribute": colour.name, "value_option": option.name},
				],
			)
			offer = make_offer(f"{code.lower()}-bucket", sku.name, "1 bucket", quantity=1)
			listings.append(make_listing(offer.name, surface.name, locale="en-GH", audiences=["retail"]))
		self.assertEqual(
			[listing.listing_title for listing in listings],
			[
				"Plan Paint - 4 L / Cream - 1 bucket",
				"Plan Paint - 4 L / Grey - 1 bucket",
				"Plan Paint - 10 L / Cream - 1 bucket",
			],
		)

		make_catalogue_complete(model)
		model.reload()
		self.assertEqual(model.base_publication_readiness, "Ready")

		def approve(doc):
			for action, user in (
				("Begin Enrichment", editor),
				("Submit for Review", editor),
				("Mark Reviewed", reviewer),
				("Approve", manager),
			):
				frappe.set_user(user.name)
				try:
					apply_workflow(frappe.get_doc(doc.doctype, doc.name), action)
				finally:
					frappe.set_user("Administrator")

		approve(model)
		for listing in listings:
			approve(listing)
			prepare_publication_snapshot(listing.name)

		payload = build_publication_contract(listings[0].name)
		self.assertEqual(payload["contract"]["contract_version"], CONTRACT_VERSION)
		# The label inside the PIM keeps the short form of the unit.
		self.assertEqual(payload["variant"]["label"], "4 L / Cream")
		by_code = {row["attribute_code"]: row for row in payload["variant"]["values"]}
		self.assertEqual(
			[row["attribute_code"] for row in payload["variant"]["values"]], [volume.name, colour.name]
		)
		self.assertEqual(by_code[volume.name]["value"], 4.0)
		self.assertEqual(by_code[volume.name]["unit"], litre)
		self.assertEqual(by_code[volume.name]["unit_symbol"], "L")
		self.assertEqual(by_code[colour.name]["option_code"], "cream")
		self.assertEqual(by_code[colour.name]["option_label"], "Cream")
		# The product's own specification carries its label too, and no variant value is repeated there.
		self.assertEqual([row["attribute_code"] for row in payload["attributes"]], [finish.name])
		self.assertEqual(payload["attributes"][0]["option_label"], "Vinyl matt")

		profile = frappe.get_doc(
			{
				"doctype": "PIM WooCommerce Publication Profile",
				"external_instance": instance.name,
				"sales_surface": surface.name,
				"product_model": model.name,
				"locale": "en-GH",
				"topology": "Variable",
				"participating_listings": [{"listing": listing.name} for listing in listings],
			}
		).insert()
		plan = preflight_woocommerce_plan(profile.name)
		self.assertTrue(plan["transformable"])
		self.assertEqual(plan["blocking_dependencies"], [])
		self.assertEqual(plan["adapter"]["adapter_contract"], "1.3")
		parent = plan["variable_parent"]["document"]
		selectors = {row["name"]: row["options"] for row in parent["attributes"] if row["variation"]}
		# What the customer chooses from writes the unit out in full.
		self.assertEqual(selectors, {"Colour": ["Cream", "Grey"], "Volume": [f"4 {litre}", f"10 {litre}"]})
		specifications = {row["name"]: row["options"] for row in parent["attributes"] if not row["variation"]}
		self.assertEqual(specifications, {"Finish": ["Vinyl matt"]})
		chosen = [
			{row["name"]: row["option"] for row in variation["document"]["attributes"]}
			for variation in plan["variations"]
		]
		self.assertEqual(
			chosen,
			[
				{"Colour": "Cream", "Volume": f"4 {litre}"},
				{"Colour": "Grey", "Volume": f"4 {litre}"},
				{"Colour": "Cream", "Volume": f"10 {litre}"},
			],
		)
		self.assertEqual(plan["warnings"], [])
