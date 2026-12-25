# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A sealed copy into one product of the file, and the two file formats. No site data is needed."""

import csv
import io
from xml.etree import ElementTree

from frappe.tests import UnitTestCase

from cetech_commerce_bridge.google_feed.entries import build_entry, plain_text, value_text
from cetech_commerce_bridge.google_feed.files import make_tsv, make_xml

G = "{http://base.google.com/ns/1.0}"


def payload(**parts):
	"""A sealed copy as the PIM writes it (contract 1.3), with the parts a test changes."""
	base = {
		"contract": {"contract_name": "cetech_pim_publication", "contract_version": "1.3"},
		"listing": {"listing": "PIM-LIST-00001", "locale": "en-GH"},
		"product": {
			"product_model_code": "PIM-PM-00007",
			"product_name": "Vinyl Matt Paint",
			"brand": "Azar",
			"manufacturer_model": "AZ-VM",
		},
		"offer": {"display_label": "1 bucket", "quantity": 1.0, "erp_uom": None},
		"content": {
			"title": "Vinyl Matt Paint",
			"long_description": "<p>Covers well.</p>",
			"slug": "vinyl-matt",
		},
		"taxonomy": {
			"primary_category_path": [
				{"category_code": "building", "category_name": "Building"},
				{"category_code": "paint", "category_name": "Paint"},
			]
		},
		"attributes": [
			{"attribute_code": "pnt_finish", "attribute_name": "Finish", "data_type": "Text", "value": "Matt"}
		],
		"variant": {"label": None, "values": []},
		"identity": {"sku_code": "CT-000002", "store_sku": "CT-000002", "single_unit": True},
		"media": [],
		"erp_reference": {"item_code": "CT-000002"},
	}
	for key, value in parts.items():
		base[key] = value
	return base


FACTS = {
	"no_condition_is_new": True,
	"item": "CT-000002",
	"price": "55.00",
	"currency": "GHS",
	"price_list": "Standard Selling",
	"in_stock": True,
	"link": "https://shop.example.com/product/vinyl-matt/",
	"main_picture": "https://pim.example.com/files/paint.png",
	"more_pictures": [],
	"gtin": None,
}

VOLUME = {
	"attribute_code": "pnt_volume",
	"attribute_name": "Volume",
	"data_type": "Measurement",
	"value": 4.0,
	"unit": "Litre",
	"unit_symbol": "L",
	"option_code": None,
}
COLOUR = {
	"attribute_code": "pnt_colour",
	"attribute_name": "Colour",
	"data_type": "Select",
	"value": "cream",
	"option_code": "cream",
	"option_label": "Cream",
}


def choice(code, option, label="x"):
	return {
		"attribute_code": code,
		"attribute_name": label,
		"data_type": "Select",
		"value": option,
		"option_code": option,
		"option_label": label,
	}


class TestDetailsOfTheKind(UnitTestCase):
	"""What the PIM's ready-made kinds of product ask for, in Google's words."""

	def attributes(self, **parts):
		return build_entry("L", payload(**parts), FACTS).attributes

	def test_a_shoe_says_whose_it_is_and_whose_sizes_these_are(self):
		a = self.attributes(
			attributes=[
				choice("gender", "women"),
				choice("age_group", "adult"),
				choice("size_system", "uk"),
				choice("size_type", "plus_size"),
				{"attribute_code": "sole_material", "attribute_name": "Sole", "value": "Rubber"},
				{"attribute_code": "material", "attribute_name": "Material", "value": "Leather"},
			],
			variant={
				"label": "6 / Black",
				"values": [
					{"attribute_code": "size_label", "attribute_name": "Size on the label", "value": "6"},
					{"attribute_code": "colour", "attribute_name": "Colour", "value": "Black"},
				],
			},
		)
		self.assertEqual((a["gender"], a["age_group"]), ("female", "adult"))
		self.assertEqual((a["size"], a["size_system"], a["size_type"]), ("6", "UK", "plus"))
		self.assertEqual((a["color"], a["material"]), ("Black", "Leather"))

	def test_used_goods_are_not_called_new(self):
		for said, google in (("used", "used"), ("open_box", "used"), ("refurbished", "refurbished")):
			self.assertEqual(self.attributes(attributes=[choice("condition", said)])["condition"], google)
		self.assertEqual(self.attributes()["condition"], "new")

	def test_nobody_said_new_or_used_so_it_is_left_out(self):
		facts = {**FACTS, "no_condition_is_new": False}
		[reason] = build_entry("L", payload(), facts).left_out
		self.assertIn("new or used", reason)
		said = build_entry("L", payload(attributes=[choice("condition", "new")]), facts)
		self.assertEqual((said.left_out, said.attributes["condition"]), ([], "new"))

	def test_a_choice_google_has_no_word_for_is_left_out(self):
		a = self.attributes(attributes=[choice("size_system", "maker_s_own"), choice("gender", "other")])
		self.assertEqual((a["size_system"], a["gender"]), ("", ""))

	def test_what_is_inside_is_multiplied_for_a_pack(self):
		drink = {"attribute_code": "net_volume", "attribute_name": "Net volume", "value": 330.0}
		drink = {**drink, "data_type": "Measurement", "unit": "Millilitre"}
		self.assertEqual(self.attributes(attributes=[drink])["unit_pricing_measure"], "330ml")
		pack = self.attributes(
			attributes=[drink],
			offer={"display_label": "Carton of 24", "quantity": 24.0},
			identity={"store_sku": "S", "single_unit": False},
		)
		self.assertEqual(pack["unit_pricing_measure"], "7920ml")
		self.assertEqual(self.attributes(attributes=[{**drink, "unit": "Nos"}])["unit_pricing_measure"], "")

	def test_an_amount_may_be_a_weight_or_a_volume(self):
		amount = {"attribute_code": "net_amount", "attribute_name": "Amount inside", "value": 200.0}
		amount = {**amount, "data_type": "Measurement"}
		for unit, said in (("Gram", "200g"), ("Millilitre", "200ml")):
			found = self.attributes(attributes=[{**amount, "unit": unit}])
			self.assertEqual(found["unit_pricing_measure"], said)
			self.assertEqual(found["product_detail"], [])

	def test_one_highlight_alone_is_not_given(self):
		content = {"title": "T", "short_description": "D"}
		self.assertEqual(
			self.attributes(content={**content, "benefits": ["Dries fast"]})["product_highlight"], []
		)
		two = {**content, "benefits": ["Dries fast", "x" * 151, "Covers well", "Dries fast"]}
		self.assertEqual(self.attributes(content=two)["product_highlight"], ["Dries fast", "Covers well"])

	def test_other_specifications_go_as_details_in_both_files(self):
		rows = [
			choice("condition", "used", "Used"),
			{"attribute_code": "ports", "attribute_name": "Ports", "value": 'USB, "HDMI"'},
			{"attribute_code": "in_the_box", "attribute_name": "Box", "data_type": "Long Text", "value": "A"},
			{"attribute_code": "dimmable", "attribute_name": "Dimmable", "value": False},
		]
		a = self.attributes(attributes=rows)
		self.assertEqual(a["product_detail"], [("Ports", 'USB, "HDMI"')])
		xml = make_xml([a], "F", "https://shop.example.com", "d")
		detail = ElementTree.fromstring(xml).find(f".//{G}product_detail")
		self.assertEqual(detail.find(f"{G}attribute_name").text, "Ports")
		self.assertEqual(detail.find(f"{G}attribute_value").text, 'USB, "HDMI"')
		row = next(csv.DictReader(io.StringIO(make_tsv([a])), delimiter="\t"))
		self.assertEqual(row["product_detail"], ':Ports:"USB, ""HDMI"""')
		self.assertEqual(row["condition"], "used")


class TestOneProduct(UnitTestCase):
	def test_a_simple_product(self):
		entry = build_entry("PIM-LIST-00001", payload(), FACTS)
		self.assertEqual(entry.left_out, [])
		a = entry.attributes
		self.assertEqual(a["id"], "CT-000002")
		self.assertEqual(a["title"], "Vinyl Matt Paint")
		self.assertEqual(a["description"], "Covers well.")
		self.assertEqual(a["price"], "55.00 GHS")
		self.assertEqual(a["availability"], "in_stock")
		self.assertEqual((a["brand"], a["mpn"], a["identifier_exists"]), ("Azar", "AZ-VM", ""))
		self.assertEqual(a["product_type"], "Building > Paint")
		self.assertEqual(a["condition"], "new")
		self.assertEqual(a["google_product_category"], "")
		self.assertEqual(a["multipack"], "")
		self.assertFalse(entry.differs)

	def test_an_item_that_differs_carries_its_label_colour_and_size_and_no_mpn(self):
		entry = build_entry(
			"PIM-LIST-00002", payload(variant={"label": "4 L / Cream", "values": [VOLUME, COLOUR]}), FACTS
		)
		a = entry.attributes
		self.assertEqual(a["title"], "Vinyl Matt Paint, 4 L / Cream")
		self.assertEqual((a["color"], a["size"]), ("Cream", "4 Litre"))
		self.assertEqual((a["mpn"], a["identifier_exists"]), ("", "no"))
		self.assertTrue(entry.differs)

	def test_a_size_value_is_the_size_and_another_value_then_goes_in_the_title_only(self):
		size = {
			**COLOUR,
			"attribute_code": "ovl_size",
			"attribute_name": "Size",
			"option_code": "xl",
			"option_label": "XL",
		}
		reflector = {
			**COLOUR,
			"attribute_code": "ovl_reflector",
			"attribute_name": "Reflector",
			"option_code": "yes",
			"option_label": "With reflector",
		}
		entry = build_entry(
			"L", payload(variant={"label": "XL / With reflector", "values": [size, reflector]}), FACTS
		)
		self.assertEqual((entry.attributes["size"], entry.attributes["color"]), ("XL", ""))

	def test_a_product_level_material_is_used_when_the_item_has_none(self):
		material = {
			"attribute_code": "x_material",
			"attribute_name": "Material",
			"data_type": "Text",
			"value": "Bronze",
		}
		entry = build_entry("L", payload(attributes=[material]), FACTS)
		self.assertEqual(entry.attributes["material"], "Bronze")

	def test_several_choices_of_a_detail_are_all_told_and_other_is_not(self):
		def choices(code, name, *labels):
			return [
				{
					"attribute_code": code,
					"attribute_name": name,
					"data_type": "Multi Select",
					"option_code": label.lower(),
					"option_label": label,
					"value": label.lower(),
				}
				for label in labels
			]

		rows = choices("material", "Material", "Steel", "Other", "Wood", "Glass", "Brass")
		rows += choices("works_on", "Works on", "Metal", "Other", "Stone")
		entry = build_entry("L", payload(attributes=rows), FACTS)
		self.assertEqual(entry.attributes["material"], "Steel/Wood/Glass")
		self.assertEqual(entry.attributes["product_detail"], [("Works on", "Metal, Stone")])
		entry = build_entry("L", payload(attributes=choices("material", "Material", "Other")), FACTS)
		self.assertEqual(entry.attributes["material"], "")

	def test_a_pack_has_its_quantity_and_its_name_in_the_title(self):
		entry = build_entry(
			"L",
			payload(
				offer={"display_label": "Box (4 buckets)", "quantity": 4.0},
				identity={"sku_code": "CT-000002", "store_sku": "CT-000031", "single_unit": False},
			),
			FACTS,
		)
		self.assertEqual(entry.attributes["id"], "CT-000031")
		self.assertEqual(entry.attributes["title"], "Vinyl Matt Paint, Box (4 buckets)")
		self.assertEqual(entry.attributes["multipack"], "4")
		self.assertFalse(entry.single_unit)

	def test_googles_category_from_a_1_4_copy(self):
		product = {
			**payload()["product"],
			"google_product_category": {
				"id": 2277,
				"path": "Hardware > Paint",
				"path_fr": "Quincaillerie > Peinture",
			},
		}
		self.assertEqual(
			build_entry("L", payload(product=product), FACTS).attributes["google_product_category"], "2277"
		)
		broad = build_entry("L", payload(product=product), {**FACTS, "broad_google_category": True})
		self.assertEqual(broad.attributes["google_product_category"], "")
		self.assertTrue(broad.attributes["product_type"])
		no_number = {
			**product,
			"google_product_category": {
				"id": None,
				"path": "Hardware > Paint",
				"path_fr": "Quincaillerie > Peinture",
			},
		}
		french = payload(product=no_number, listing={"listing": "L", "locale": "fr-FR"})
		self.assertEqual(
			build_entry("L", french, FACTS).attributes["google_product_category"], "Quincaillerie > Peinture"
		)
		empty = {**product, "google_product_category": None}
		self.assertEqual(
			build_entry("L", payload(product=empty), FACTS).attributes["google_product_category"], ""
		)

	def test_every_missing_value_is_a_reason_and_nothing_is_made_up(self):
		entry = build_entry(
			"L",
			payload(
				content={"title": None, "long_description": None, "short_description": None, "slug": None},
				product={"product_model_code": "PIM-PM-00007", "product_name": None},
				identity={"store_sku": None},
			),
			{
				**FACTS,
				"price": None,
				"link": None,
				"link_missing": "No page.",
				"main_picture": None,
				"picture_missing": "No picture.",
			},
		)
		self.assertEqual(len(entry.left_out), 6)
		self.assertIn("No page.", entry.left_out)
		self.assertIn("No picture.", entry.left_out)
		self.assertEqual(
			(entry.attributes["title"], entry.attributes["link"], entry.attributes["price"]), ("", "", "")
		)
		no_item = build_entry("L", payload(), {**FACTS, "item": None})
		self.assertEqual(len(no_item.left_out), 1)
		self.assertIn("no ERPNext Item", no_item.left_out[0])

	def test_text_and_values_as_a_customer_reads_them(self):
		self.assertEqual(plain_text("<p>One &amp; two</p><ul><li>Fast</li></ul><br>  "), "One & two\n- Fast")
		self.assertEqual(plain_text(None), "")
		table = "<table><thead><tr><th>Power</th><th>Weight</th></tr></thead><tbody><tr><td>750 W</td><td>2 kg</td></tr></tbody></table>"
		self.assertEqual(plain_text(f"<p>In short</p>{table}"), "In short\nPower, Weight\n750 W, 2 kg")
		self.assertEqual(value_text(VOLUME), "4 Litre")
		self.assertEqual(value_text({**VOLUME, "value": 2.5}), "2.5 Litre")
		self.assertEqual(value_text(COLOUR), "Cream")
		self.assertEqual(value_text({"data_type": "Boolean", "value": True}), "")


class TestTheFormats(UnitTestCase):
	def test_xml_escapes_text_drops_what_xml_cannot_hold_and_repeats_pictures(self):
		a = build_entry(
			"L",
			payload(content={"title": "Tape <2 in> & \x0bglue", "long_description": "x"}),
			{**FACTS, "more_pictures": ["https://p/1.png", "https://p/2.png"]},
		).attributes
		text = make_xml([a], "Feed & co", "https://shop.example.com", "Products")
		root = ElementTree.fromstring(text.encode("utf-8"))
		item = root.find("channel/item")
		self.assertEqual(item.find(f"{G}title").text, "Tape <2 in> & glue")
		self.assertEqual(
			[e.text for e in item.findall(f"{G}additional_image_link")],
			["https://p/1.png", "https://p/2.png"],
		)
		self.assertEqual(root.find("channel/title").text, "Feed & co")
		self.assertIsNone(item.find(f"{G}gtin"))

	def test_tab_separated_cells_have_no_tab_or_break_and_quote_what_needs_it(self):
		a = build_entry(
			"L",
			payload(content={"title": 'Pipe 1/2" long', "long_description": "<p>One</p><p>Two\tthree</p>"}),
			{**FACTS, "more_pictures": ["https://p/a,b.png", "https://p/c.png"]},
		).attributes
		a["product_type"] = "Tools, hand > Saws"
		text = make_tsv([a])
		header, row = text.rstrip("\n").split("\n")
		cells = dict(zip(header.split("\t"), row.split("\t"), strict=True))
		self.assertEqual(cells["title"], '"Pipe 1/2"" long"')
		self.assertEqual(cells["description"], "One Two three")
		self.assertEqual(cells["additional_image_link"], "https://p/a%2Cb.png,https://p/c.png")
		self.assertEqual(cells["product_type"], '"Tools, hand > Saws"')
		self.assertEqual(header.split("\t")[-1], "condition")
		self.assertNotIn("gtin", header.split("\t"))
		self.assertFalse(row.endswith("\t"))


class TestTheSale(UnitTestCase):
	def test_a_sale_the_feed_found_goes_in_beside_the_normal_price(self):
		dates = "2026-12-01T00:00+0000/2026-12-31T23:59+0000"
		a = build_entry("L", payload(), {**FACTS, "sale_price": "45.00", "sale_dates": dates}).attributes
		self.assertEqual(
			(a["price"], a["sale_price"], a["sale_price_effective_date"]), ("55.00 GHS", "45.00 GHS", dates)
		)
		self.assertLess(list(a).index("price"), list(a).index("sale_price"))

	def test_no_sale_without_a_normal_price_and_notes_are_kept(self):
		entry = build_entry(
			"L", payload(), {**FACTS, "price": None, "sale_price": "45.00", "notes": ["Worth knowing."]}
		)
		self.assertEqual(
			(entry.attributes["sale_price"], entry.attributes["sale_price_effective_date"]), ("", "")
		)
		self.assertEqual(entry.notes, ["Worth knowing."])
		plain = build_entry("L", payload(), FACTS).attributes
		self.assertEqual((plain["sale_price"], plain["sale_price_effective_date"]), ("", ""))


class TestWrittenWithAI(UnitTestCase):
	def entry(self, by_ai, **content):
		text = {"title": "Vinyl Matt Paint", "long_description": '<p>Covers: 12 "m2".</p>', **content}
		return build_entry("L", payload(content=text), {**FACTS, "written_with_ai": by_ai}).attributes

	def test_the_files_give_it_as_google_asks(self):
		entries = [self.entry(["title", "long_description"]), self.entry([])]
		items = ElementTree.fromstring(make_xml(entries, "F", "https://s.example.com", "D")).findall(
			"channel/item"
		)
		title = items[0].find(f"{G}structured_title")
		self.assertEqual(title.find(f"{G}digital_source_type").text, "trained_algorithmic_media")
		self.assertEqual(title.find(f"{G}content").text, "Vinyl Matt Paint")
		self.assertIsNotNone(items[0].find(f"{G}structured_description"))
		self.assertIsNone(items[0].find(f"{G}title"))
		self.assertEqual(items[1].find(f"{G}title").text, "Vinyl Matt Paint")
		self.assertIsNone(items[1].find(f"{G}structured_title"))

		rows = list(csv.DictReader(io.StringIO(make_tsv(entries)), delimiter="\t"))
		self.assertEqual(rows[0]["structured_title"], "trained_algorithmic_media:Vinyl Matt Paint")
		self.assertEqual(rows[0]["structured_description"], 'trained_algorithmic_media:"Covers: 12 ""m2""."')
		self.assertEqual((rows[0]["title"], rows[1]["structured_title"]), ("", ""))
		self.assertEqual(rows[1]["title"], "Vinyl Matt Paint")

	def test_only_the_text_that_is_used_counts(self):
		self.assertNotIn("written_with_ai", self.entry(["short_description"]))
		short = self.entry(["short_description"], long_description="", short_description="Covers well.")
		self.assertEqual(short["written_with_ai"], ["description"])
		self.assertNotIn("written_with_ai", self.entry(["title"], title=""))
