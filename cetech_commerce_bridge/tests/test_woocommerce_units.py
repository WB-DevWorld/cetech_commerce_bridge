# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Store text keeps the unit of a measurement.

The plan builder is a pure function of snapshot payloads, so these tests
build payloads by hand and need no site data.
"""

import unittest

from cetech_commerce_bridge.woocommerce.transform import _option_text, build_woocommerce_plan


def _attribute(code, name, data_type, value, unit=None):
	return {
		"attribute_code": code,
		"attribute_name": name,
		"data_type": data_type,
		"value": value,
		"unit": unit,
		"option_code": None,
	}


def _payload(listing, item_code, label, attributes):
	return {
		"attributes": attributes,
		"content": {"title": "Cordless drill"},
		"erp_reference": {"item_code": item_code},
		"listing": {"listing": listing},
		"offer": {"display_label": label},
		"product": {"product_model_code": "drill", "family_code": "power_drills"},
	}


def _spec(topology, payloads, dimensions=()):
	return {
		"topology": topology,
		"profile": "PIM-WOO-TEST",
		"variant_dimensions": list(dimensions),
		"mappings": {},
		"snapshots": [
			{
				"name": f"SNAP-{index}",
				"snapshot_key": f"key-{index}",
				"payload_hash": f"hash-{index}",
				"current": True,
				"payload": payload,
			}
			for index, payload in enumerate(payloads)
		],
	}


def _options(document):
	return {row["name"]: row["options"] for row in document["attributes"]}


class TestWooCommerceUnits(unittest.TestCase):
	def test_option_text_appends_the_unit_to_a_measurement(self):
		self.assertEqual(_option_text(18.0, "V"), "18 V")
		self.assertEqual(_option_text(4.5, "Litre"), "4.5 Litre")
		self.assertEqual(_option_text(0.25, "Millimeter"), "0.25 Millimeter")
		self.assertEqual(_option_text(66.0, " Newton Meter "), "66 Newton Meter")

	def test_option_text_without_a_unit_is_unchanged(self):
		self.assertEqual(_option_text(18.0), "18")
		self.assertEqual(_option_text(18.0, None), "18")
		self.assertEqual(_option_text(18.0, ""), "18")
		self.assertEqual(_option_text(7), "7")
		self.assertEqual(_option_text("Brushless"), "Brushless")
		self.assertEqual(_option_text(True), "true")
		self.assertIsNone(_option_text(None, "V"))
		self.assertIsNone(_option_text({"doctype": "Item", "name": "X"}, "V"))

	def test_a_choice_or_specification_writes_the_unit_out_in_full(self):
		from cetech_commerce_bridge.woocommerce.transform import _entry_text

		entry = _attribute("volume", "Volume", "Measurement", 4.0, "Litre")
		entry["unit_symbol"] = "L"
		self.assertEqual(_entry_text(entry), "4 Litre")
		# A snapshot that carries only the short form is read with it.
		entry["unit"] = None
		self.assertEqual(_entry_text(entry), "4 L")
		# A Select reads as its label, as before.
		choice = _attribute("colour", "Colour", "Select", "cream")
		choice["option_label"] = "Cream"
		self.assertEqual(_entry_text(choice), "Cream")

	def test_the_customers_word_for_a_unit_is_used_where_the_snapshot_has_one(self):
		volts = dict(_attribute("voltage", "Voltage", "Measurement", 18.0, "Volt"), unit_name="Volts")
		pieces = dict(_attribute("count", "Count", "Measurement", 4.0, "Nos"), unit_name="Piece")
		same = dict(
			_attribute("torque", "Torque", "Measurement", 66.0, "Newton Meter"), unit_name="Newton Meter"
		)
		blank = dict(_attribute("length", "Length", "Measurement", 2.0, "Meter"), unit_name="  ")
		payload = _payload("PIM-LIST-W", "DRILL-W", "1 unit", [volts, pieces, same, blank])
		plan = build_woocommerce_plan(_spec("Simple", [payload]))
		options = _options(plan["simple_product"]["document"])
		self.assertEqual(options["Voltage"], ["18 Volts"])
		self.assertEqual(options["Count"], ["4 Piece"])
		self.assertEqual(options["Torque"], ["66 Newton Meter"])
		self.assertEqual(options["Length"], ["2 Meter"])

	def test_option_text_drops_trailing_zeros(self):
		self.assertEqual(_option_text(4.5), "4.5")
		self.assertEqual(_option_text(1.25, "Kg"), "1.25 Kg")

	def test_simple_plan_shows_units_on_specifications(self):
		payload = _payload(
			"PIM-LIST-1",
			"DRILL-18V",
			"1 unit",
			[
				_attribute("voltage", "Voltage", "Measurement", 18.0, "V"),
				_attribute("max_torque", "Maximum torque", "Measurement", 66.0, "Newton Meter"),
				_attribute("motor_type", "Motor type", "Select", "brushless"),
				_attribute("speeds", "Speeds", "Integer", 2),
			],
		)
		plan = build_woocommerce_plan(_spec("Simple", [payload]))
		self.assertTrue(plan["transformable"])
		options = _options(plan["simple_product"]["document"])
		self.assertEqual(options["Voltage"], ["18 V"])
		self.assertEqual(options["Maximum torque"], ["66 Newton Meter"])
		self.assertEqual(options["Motor type"], ["brushless"])
		self.assertEqual(options["Speeds"], ["2"])

	def test_every_choice_of_a_detail_is_shown(self):
		"""A detail with several choices comes as one entry for each; only the first was sent."""
		choices = [
			{
				**_attribute("material", "Material", "Multi Select", label),
				"option_code": code,
				"option_label": label,
			}
			for code, label in (("steel", "Steel"), ("wood", "Wood"), ("steel", "Steel"))
		]
		plan = build_woocommerce_plan(_spec("Simple", [_payload("PIM-LIST-1", "HAMMER", "1 unit", choices)]))
		rows = plan["simple_product"]["document"]["attributes"]
		self.assertEqual([(row["name"], row["options"]) for row in rows], [("Material", ["Steel", "Wood"])])

	def test_variable_plan_shows_units_on_the_varying_dimension(self):
		dimension = {"attribute_code": "power", "attribute_name": "Power"}
		payloads = [
			_payload(
				"PIM-LIST-1",
				"DRILL-850",
				"850 W",
				[_attribute("power", "Power", "Measurement", 850.0, "Watt")],
			),
			_payload(
				"PIM-LIST-2",
				"DRILL-1200",
				"1200 W",
				[_attribute("power", "Power", "Measurement", 1200.0, "Watt")],
			),
		]
		plan = build_woocommerce_plan(_spec("Variable", payloads, [dimension]))
		self.assertTrue(plan["transformable"])
		self.assertEqual(plan["blocking_dependencies"], [])
		self.assertEqual(plan["warnings"], [])
		parent = _options(plan["variable_parent"]["document"])
		self.assertEqual(parent["Power"], ["850 Watt", "1200 Watt"])
		chosen = [row["document"]["attributes"][0]["option"] for row in plan["variations"]]
		self.assertEqual(chosen, ["850 Watt", "1200 Watt"])

	def test_same_number_in_different_units_is_two_options(self):
		dimension = {"attribute_code": "length", "attribute_name": "Length"}
		payloads = [
			_payload(
				"PIM-LIST-1", "HOSE-M", "25 m", [_attribute("length", "Length", "Measurement", 25.0, "Meter")]
			),
			_payload(
				"PIM-LIST-2", "HOSE-Y", "25 yd", [_attribute("length", "Length", "Measurement", 25.0, "Yard")]
			),
		]
		plan = build_woocommerce_plan(_spec("Variable", payloads, [dimension]))
		self.assertEqual(plan["blocking_dependencies"], [])
		self.assertEqual(_options(plan["variable_parent"]["document"])["Length"], ["25 Meter", "25 Yard"])


def _variant_payload(listing, item_code, label, volume, colour, shared=None, extra=None):
	"""A contract 1.1 payload: the item's own values sit under `variant`."""
	values = []
	if volume is not None:
		entry = _attribute("volume", "Volume", "Measurement", volume, "Litre")
		entry["unit_symbol"] = "L"
		values.append(entry)
	if colour is not None:
		entry = _attribute("colour", "Colour", "Select", colour.lower())
		entry["option_code"] = colour.lower()
		entry["option_label"] = colour
		values.append(entry)
	if shared is not None:
		values.append(_attribute("base", "Base", "Text", shared))
	payload = _payload(listing, item_code, label, list(extra or []))
	payload["variant"] = {"label": label, "values": values}
	return payload


PAINT_DIMENSIONS = [
	{"attribute_code": "base", "attribute_name": "Base"},
	{"attribute_code": "colour", "attribute_name": "Colour"},
	{"attribute_code": "volume", "attribute_name": "Volume"},
]


class TestWooCommerceVariants(unittest.TestCase):
	def _paint(self, rows, extra=None):
		payloads = [
			_variant_payload(
				f"PIM-LIST-{index}", f"PAINT-{index}", "1 bucket", volume, colour, "Water", extra
			)
			for index, (volume, colour) in enumerate(rows, start=1)
		]
		return build_woocommerce_plan(_spec("Variable", payloads, PAINT_DIMENSIONS))

	def test_every_differing_dimension_is_a_selector(self):
		"""Four of six volume and colour combinations, every offer called "1 bucket"."""
		plan = self._paint([(4.0, "Cream"), (4.0, "Grey"), (10.0, "Cream"), (20.0, "Grey")])
		self.assertTrue(plan["transformable"])
		self.assertEqual(plan["blocking_dependencies"], [])
		parent = plan["variable_parent"]["document"]
		selectors = {row["name"]: row["options"] for row in parent["attributes"] if row["variation"]}
		# Volumes read by size, not as text, where "10 Litre" would come before "4 Litre".
		self.assertEqual(
			selectors, {"Colour": ["Cream", "Grey"], "Volume": ["4 Litre", "10 Litre", "20 Litre"]}
		)
		chosen = [
			{row["name"]: row["option"] for row in variation["document"]["attributes"]}
			for variation in plan["variations"]
		]
		self.assertEqual(
			chosen,
			[
				{"Colour": "Cream", "Volume": "4 Litre"},
				{"Colour": "Grey", "Volume": "4 Litre"},
				{"Colour": "Cream", "Volume": "10 Litre"},
				{"Colour": "Grey", "Volume": "20 Litre"},
			],
		)
		self.assertEqual(
			[variation["document"]["sku"] for variation in plan["variations"]],
			[
				"PAINT-1",
				"PAINT-2",
				"PAINT-3",
				"PAINT-4",
			],
		)

	def test_the_preselected_choice_is_a_combination_that_exists(self):
		plan = self._paint([(4.0, "Grey"), (10.0, "Cream"), (20.0, "Grey")])
		default = {
			row["name"]: row["option"] for row in plan["variable_parent"]["document"]["default_attributes"]
		}
		offered = [
			{row["name"]: row["option"] for row in variation["document"]["attributes"]}
			for variation in plan["variations"]
		]
		self.assertIn(default, offered)
		# "Cream" and "10 Litre" are each first in their own list, and that pair does exist here.
		self.assertEqual(default, {"Colour": "Cream", "Volume": "10 Litre"})
		gap = self._paint([(4.0, "Grey"), (10.0, "Cream")])
		default = {
			row["name"]: row["option"] for row in gap["variable_parent"]["document"]["default_attributes"]
		}
		self.assertIn(
			default, [{"Colour": "Grey", "Volume": "4 Litre"}, {"Colour": "Cream", "Volume": "10 Litre"}]
		)

	def test_a_value_every_item_shares_is_a_specification_not_a_selector(self):
		plan = self._paint([(4.0, "Cream"), (10.0, "Cream")])
		parent = plan["variable_parent"]["document"]
		selectors = [row["name"] for row in parent["attributes"] if row["variation"]]
		specifications = {row["name"]: row["options"] for row in parent["attributes"] if not row["variation"]}
		self.assertEqual(selectors, ["Volume"])
		self.assertEqual(specifications["Colour"], ["Cream"])
		self.assertEqual(specifications["Base"], ["Water"])
		self.assertEqual(plan["blocking_dependencies"], [])
		self.assertIn("colour is marked as a variant dimension but does not vary.", plan["warnings"])

	def test_an_item_without_a_value_for_a_differing_dimension_blocks_and_is_named(self):
		plan = self._paint([(4.0, "Cream"), (10.0, "Grey"), (20.0, None)])
		messages = [row["message"] for row in plan["blocking_dependencies"]]
		self.assertEqual(messages, ["Listing PIM-LIST-3 has no value for Colour. Enter it on the SKU."])
		self.assertEqual(plan["blocking_dependencies"][0]["code"], "colour")
		self.assertFalse(plan["transportable"])

	def test_the_same_combination_twice_blocks(self):
		plan = self._paint([(4.0, "Cream"), (4.0, "Cream"), (10.0, "Grey")])
		blocking = plan["blocking_dependencies"]
		self.assertEqual(
			[row["message"] for row in blocking],
			[
				"Listings PIM-LIST-1 and PIM-LIST-2 would be the same choice for the customer: "
				"Cream / 4 Litre. Their items need different variant values, or their offers must be "
				"different packs."
			],
		)
		self.assertEqual(blocking[0]["code"], "Cream / 4 Litre")

	def test_the_item_value_wins_over_one_left_on_the_product(self):
		"""A product that still carries Volume from before step 4 does not hide the items' own."""
		legacy = [_attribute("volume", "Volume", "Text", "mixed")]
		plan = self._paint([(4.0, "Cream"), (10.0, "Grey")], extra=legacy)
		parent = plan["variable_parent"]["document"]
		selectors = {row["name"]: row["options"] for row in parent["attributes"] if row["variation"]}
		self.assertEqual(selectors["Volume"], ["4 Litre", "10 Litre"])
		self.assertTrue(all(row["name"] != "Volume" for row in parent["attributes"] if not row["variation"]))

	def test_the_store_sku_is_the_pim_code_the_snapshot_carries(self):
		payloads = [
			_variant_payload("PIM-LIST-1", "PAINT-1", "1 bucket", 4.0, "Cream"),
			_variant_payload("PIM-LIST-2", "PAINT-2", "1 bucket", 4.0, "Grey"),
		]
		payloads[0]["identity"] = {"sku_code": "CT-000041", "store_sku": "CT-000041"}
		payloads[1]["identity"] = {"sku_code": "CT-000042", "store_sku": "CT-000042"}
		plan = build_woocommerce_plan(_spec("Variable", payloads, PAINT_DIMENSIONS))
		self.assertEqual(plan["blocking_dependencies"], [])
		self.assertEqual(
			[variation["document"]["sku"] for variation in plan["variations"]], ["CT-000041", "CT-000042"]
		)
		simple = build_woocommerce_plan(_spec("Simple", payloads[:1]))
		self.assertEqual(simple["simple_product"]["document"]["sku"], "CT-000041")

	def test_a_snapshot_made_before_pim_codes_keeps_the_item_code(self):
		payloads = [
			_variant_payload("PIM-LIST-1", "PAINT-1", "1 bucket", 4.0, "Cream"),
			_variant_payload("PIM-LIST-2", "PAINT-2", "1 bucket", 4.0, "Grey"),
		]
		payloads[1]["identity"] = {"sku_code": None, "store_sku": None}
		plan = build_woocommerce_plan(_spec("Variable", payloads, PAINT_DIMENSIONS))
		self.assertEqual(
			[variation["document"]["sku"] for variation in plan["variations"]], ["PAINT-1", "PAINT-2"]
		)

	def test_two_listings_with_one_store_sku_block_and_are_named(self):
		"""The same pack of the same item listed twice under two labels."""
		payloads = [
			_variant_payload("PIM-LIST-1", "PAINT-1", "1 bucket", 4.0, "Cream"),
			_variant_payload("PIM-LIST-2", "PAINT-1", "One bucket", 4.0, "Grey"),
		]
		for payload in payloads:
			payload["identity"] = {"sku_code": "CT-000041", "store_sku": "CT-000041"}
		plan = build_woocommerce_plan(_spec("Variable", payloads, PAINT_DIMENSIONS))
		self.assertEqual(
			[(row["dependency_type"], row["code"], row["message"]) for row in plan["blocking_dependencies"]],
			[
				(
					"sku",
					"CT-000041",
					"Listings PIM-LIST-1 and PIM-LIST-2 would both use store SKU CT-000041. They are "
					"the same pack of the same item. Keep one of them on this profile, or give one "
					"offer a different quantity or pack unit.",
				)
			],
		)


def _pack_payload(listing, label, quantity, pack_code, colour=None, sku_code="CT-000007"):
	payload = _variant_payload(listing, "SCREW-1", label, None, colour)
	payload["offer"]["quantity"] = quantity
	payload["identity"] = {
		"sku_code": sku_code,
		"store_sku": f"{sku_code}-{pack_code}" if pack_code else sku_code,
		"pack_unit": None,
		"pack_code": pack_code,
	}
	return payload


class TestWooCommerceChoiceOrder(unittest.TestCase):
	"""Choices read in the order staff would expect, not in alphabetical order."""

	SIZES = (("L", "l", 10), ("XL", "xl", 20), ("2XL", "xxl", 30))

	def _overall(self, listing, label, code, order, with_order=True):
		entry = _attribute("size", "Size", "Select", code)
		entry["option_code"] = code
		entry["option_label"] = label
		if with_order:
			entry["option_sort_order"] = order
		payload = _payload(listing, f"ITEM-{code}", "1 piece", [])
		payload["variant"] = {"label": label, "values": [entry]}
		return payload

	def _plan(self, with_order=True):
		# Entered largest first on purpose.
		payloads = [
			self._overall(f"PIM-LIST-{index}", label, code, order, with_order)
			for index, (label, code, order) in enumerate(reversed(self.SIZES), start=1)
		]
		return build_woocommerce_plan(
			_spec("Variable", payloads, [{"attribute_code": "size", "attribute_name": "Size"}])
		)

	def test_select_choices_follow_the_order_given_to_the_options(self):
		parent = self._plan()["variable_parent"]["document"]
		self.assertEqual(_options(parent)["Size"], ["L", "XL", "2XL"])
		self.assertEqual(parent["default_attributes"], [{"name": "Size", "option": "L"}])

	def test_a_snapshot_without_an_order_reads_alphabetically_as_before(self):
		parent = self._plan(with_order=False)["variable_parent"]["document"]
		self.assertEqual(_options(parent)["Size"], ["2XL", "L", "XL"])

	def test_numbers_read_by_size_and_the_smallest_is_preselected(self):
		payloads = [
			_variant_payload(f"PIM-LIST-{index}", f"PAINT-{index}", "1 bucket", volume, "Cream")
			for index, volume in enumerate((20.0, 4.0, 10.0, 4.5), start=1)
		]
		parent = build_woocommerce_plan(_spec("Variable", payloads, PAINT_DIMENSIONS))["variable_parent"][
			"document"
		]
		self.assertEqual(_options(parent)["Volume"], ["4 Litre", "4.5 Litre", "10 Litre", "20 Litre"])
		self.assertEqual(parent["default_attributes"], [{"name": "Volume", "option": "4 Litre"}])


class TestWooCommercePacks(unittest.TestCase):
	"""One item sold as a piece, a box and a carton."""

	def _three(self):
		# Given out of order on purpose: the plan lists packs smallest first.
		return [
			_pack_payload("PIM-LIST-3", "Carton of 500", "500", "CTN500"),
			_pack_payload("PIM-LIST-1", "Single screw", "1", None),
			_pack_payload("PIM-LIST-2", "Box of 50", "50", "BX50"),
		]

	def test_packs_of_one_item_are_a_choice_in_a_family_without_variant_dimensions(self):
		plan = build_woocommerce_plan(_spec("Variable", self._three()))
		self.assertTrue(plan["transformable"])
		self.assertEqual(plan["blocking_dependencies"], [])
		self.assertEqual(plan["warnings"], [])
		parent = plan["variable_parent"]["document"]
		selectors = [(row["name"], row["options"]) for row in parent["attributes"] if row["variation"]]
		self.assertEqual(selectors, [("Pack size", ["Single screw", "Box of 50", "Carton of 500"])])
		self.assertEqual(
			[
				(row["listing"], row["document"]["attributes"], row["document"]["sku"])
				for row in plan["variations"]
			],
			[
				("PIM-LIST-3", [{"name": "Pack size", "option": "Carton of 500"}], "CT-000007-CTN500"),
				("PIM-LIST-1", [{"name": "Pack size", "option": "Single screw"}], "CT-000007"),
				("PIM-LIST-2", [{"name": "Pack size", "option": "Box of 50"}], "CT-000007-BX50"),
			],
		)

	def test_packs_combine_with_a_variant_dimension(self):
		payloads = [
			_pack_payload("PIM-LIST-1", "Single", "1", None, "Cream", "CT-000001"),
			_pack_payload("PIM-LIST-2", "Box of 6", "6", "BX6", "Cream", "CT-000001"),
			_pack_payload("PIM-LIST-3", "Single", "1", None, "Grey", "CT-000002"),
			_pack_payload("PIM-LIST-4", "Box of 6", "6", "BX6", "Grey", "CT-000002"),
		]
		plan = build_woocommerce_plan(_spec("Variable", payloads, PAINT_DIMENSIONS))
		self.assertEqual(plan["blocking_dependencies"], [])
		parent = plan["variable_parent"]["document"]
		selectors = {row["name"]: row["options"] for row in parent["attributes"] if row["variation"]}
		self.assertEqual(selectors, {"Colour": ["Cream", "Grey"], "Pack size": ["Single", "Box of 6"]})
		self.assertEqual(
			[row["document"]["sku"] for row in plan["variations"]],
			["CT-000001", "CT-000001-BX6", "CT-000002", "CT-000002-BX6"],
		)
		self.assertEqual(
			plan["variations"][1]["document"]["attributes"],
			[{"name": "Colour", "option": "Cream"}, {"name": "Pack size", "option": "Box of 6"}],
		)

	def test_one_pack_for_every_item_adds_no_choice(self):
		payloads = [
			_pack_payload("PIM-LIST-1", "1 bucket", "1", None, "Cream", "CT-000001"),
			_pack_payload("PIM-LIST-2", "1 bucket", "1", None, "Grey", "CT-000002"),
		]
		plan = build_woocommerce_plan(_spec("Variable", payloads, PAINT_DIMENSIONS))
		parent = plan["variable_parent"]["document"]
		self.assertEqual([row["name"] for row in parent["attributes"] if row["variation"]], ["Colour"])

	def test_the_same_pack_under_two_labels_blocks_and_names_both(self):
		payloads = self._three()
		payloads.append(_pack_payload("PIM-LIST-4", "Fifty in a box", "50", "BX50"))
		plan = build_woocommerce_plan(_spec("Variable", payloads))
		self.assertEqual(
			[row["message"] for row in plan["blocking_dependencies"]],
			[
				"Listings PIM-LIST-2 and PIM-LIST-4 would both use store SKU CT-000007-BX50. They are "
				"the same pack of the same item. Keep one of them on this profile, or give one offer "
				"a different quantity or pack unit."
			],
		)

	def test_nothing_to_choose_between_is_said_in_plain_words(self):
		payloads = [
			_pack_payload("PIM-LIST-1", "Single", "1", None),
			_pack_payload("PIM-LIST-2", "One", "1", None),
		]
		plan = build_woocommerce_plan(_spec("Variable", payloads))
		self.assertFalse(plan["transformable"])
		self.assertEqual(
			[row["message"] for row in plan["blocking_dependencies"]],
			[
				"A variable product needs something for the customer to choose between: a variant "
				"dimension on the family, such as Colour, or listings that are different packs of one item."
			],
		)

	def test_a_snapshot_made_before_packs_changes_nothing(self):
		payloads = self._three()
		del payloads[0]["identity"]["pack_code"]
		plan = build_woocommerce_plan(_spec("Variable", payloads))
		self.assertFalse(plan["transformable"])
		plan = build_woocommerce_plan(_spec("Variable", payloads, PAINT_DIMENSIONS))
		parent = plan["variable_parent"]["document"]
		self.assertNotIn("Pack size", [row["name"] for row in parent["attributes"]])

	def test_a_snapshot_made_before_variants_still_plans_as_it_did(self):
		"""Contract 1.0: no `variant` key, values on the product, offers told apart by label."""
		dimension = {"attribute_code": "volume", "attribute_name": "Volume"}
		payloads = [
			_payload("PIM-LIST-1", "CAN-45", "4.5 Litre", [_attribute("volume", "Volume", "Text", "mixed")]),
			_payload("PIM-LIST-2", "CAN-20", "20 Litre", [_attribute("volume", "Volume", "Text", "mixed")]),
		]
		plan = build_woocommerce_plan(_spec("Variable", payloads, [dimension]))
		parent = plan["variable_parent"]["document"]
		selectors = {row["name"]: row["options"] for row in parent["attributes"] if row["variation"]}
		self.assertEqual(selectors, {"Volume": ["20 Litre", "4.5 Litre"]})
		self.assertEqual(plan["blocking_dependencies"], [])
		self.assertEqual(
			plan["warnings"],
			["volume does not vary on the product model. Variation options use each offer display label."],
		)

	def test_a_simple_product_shows_its_one_items_values_and_labels(self):
		payload = _variant_payload("PIM-LIST-1", "DRILL-1200", "1 unit", 4.0, "Cream", None)
		payload["attributes"] = [_attribute("motor", "Motor type", "Select", "brushless")]
		payload["attributes"][0]["option_label"] = "Brushless"
		plan = build_woocommerce_plan(_spec("Simple", [payload]))
		options = _options(plan["simple_product"]["document"])
		self.assertEqual(options, {"Motor type": ["Brushless"], "Volume": ["4 Litre"], "Colour": ["Cream"]})
