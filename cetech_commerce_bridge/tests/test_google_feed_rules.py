# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The check against Google's format rules: every rule, once passing and once failing.

No site data is needed: the check reads nothing. Each entry is the attributes of one product,
in Google's names, as the feed writes them.
"""

from frappe.tests import UnitTestCase

from cetech_commerce_bridge.google_feed.gtin import gtin_problem
from cetech_commerce_bridge.google_feed.rules import PROBLEM, WARNING, check_feed, check_item


def good(**changes):
	entry = {
		"id": "CT-000012",
		"title": "Cordless Drill 18 V",
		"description": "A strong drill.",
		"link": "https://shop.example.com/product/drill/",
		"image_link": "https://pim.example.com/files/drill.png",
		"additional_image_link": ["https://pim.example.com/files/drill-side.jpg"],
		"availability": "in_stock",
		"price": "120.50 GHS",
		"brand": "TOTAL",
		"gtin": "",
		"mpn": "TIDLI20668",
		"identifier_exists": "",
		"condition": "new",
		"google_product_category": "",
		"product_type": "Tools > Drills",
		"item_group_id": "",
		"color": "",
		"size": "",
		"material": "",
		"pattern": "",
		"multipack": "",
	}
	entry.update(changes)
	return entry


def with_check(body):
	"""A number with its GS1 check digit added."""
	total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
	return body + str((10 - total % 10) % 10)


def problems(entry, currency="GHS"):
	return [finding for finding in check_item(entry, currency) if finding.level == PROBLEM]


def warnings(entry, currency="GHS"):
	return [finding for finding in check_item(entry, currency) if finding.level == WARNING]


class TestAGoodProductPasses(UnitTestCase):
	def test_a_product_as_the_feed_writes_it_has_no_finding(self):
		self.assertEqual(check_item(good(), "GHS"), [])
		per_item, whole = check_feed([good(), good(id="CT-000013")], "GHS")
		self.assertEqual((per_item, whole), ([[], []], []))


class TestWhatGoogleNeeds(UnitTestCase):
	def test_each_required_attribute(self):
		for name in ("id", "title", "description", "link", "image_link", "availability", "price"):
			found = problems(good(**{name: ""}))
			self.assertEqual([f.attribute for f in found], [name], name)
			self.assertIn("which Google needs for every product", found[0].text)

	def test_no_brand_is_a_warning_and_a_word_that_is_not_a_brand_is_a_problem(self):
		self.assertEqual(problems(good(brand="")), [])
		self.assertEqual([f.attribute for f in warnings(good(brand=""))], ["brand"])
		for word in ("N/A", "Generic", "no brand"):
			self.assertEqual([f.attribute for f in problems(good(brand=word))], ["brand"], word)

	def test_an_empty_file_is_a_problem_for_the_whole_file(self):
		_per_item, whole = check_feed([], "GHS")
		self.assertEqual([f.level for f in whole], [PROBLEM])
		self.assertIn("would remove every product", whole[0].text)


class TestLengths(UnitTestCase):
	def test_each_limit_both_ways(self):
		for name, limit in (
			("id", 50),
			("title", 150),
			("description", 5000),
			("brand", 70),
			("mpn", 70),
			("product_type", 750),
			("item_group_id", 50),
			("size", 100),
			("material", 200),
			("pattern", 100),
		):
			at_limit = "a" * limit if name != "id" else "C" * limit
			over = at_limit + "a"
			self.assertEqual([f for f in problems(good(**{name: at_limit})) if f.attribute == name], [], name)
			found = [f for f in problems(good(**{name: over})) if f.attribute == name]
			self.assertEqual(len(found), 1, name)
			self.assertIn(f"Google takes at most {limit}", found[0].text)

	def test_colour_has_100_in_all_and_40_a_colour(self):
		self.assertEqual(problems(good(color="Red/Pink/Blue")), [])
		self.assertEqual(problems(good(color="a" * 40)), [])
		self.assertEqual([f.attribute for f in problems(good(color="a" * 41))], ["color"])
		self.assertEqual(
			[f.attribute for f in problems(good(color="/".join(["abcdefghij"] * 10)))], ["color"]
		)

	def test_ten_more_pictures_at_most(self):
		ten = [f"https://pim.example.com/files/{n}.png" for n in range(10)]
		self.assertEqual(problems(good(additional_image_link=ten)), [])
		found = problems(good(additional_image_link=[*ten, "https://pim.example.com/files/x.png"]))
		self.assertEqual([f.attribute for f in found], ["additional_image_link"])


class TestFormats(UnitTestCase):
	def test_links_start_with_http_are_ascii_and_have_no_spaces(self):
		for name in ("link", "image_link"):
			for wrong in (
				"shop.example.com/x.png",
				"ftp://shop.example.com/x.png",
				"https://shop.example.com/pâte.png",
				"https://shop.example.com/a b.png",
				"https://shop.example.com/" + "a" * 1990 + ".png",
			):
				self.assertTrue(
					[f for f in problems(good(**{name: wrong})) if f.attribute == name], (name, wrong)
				)
		self.assertEqual(problems(good(link="http://shop.example.com/product/a%20b/")), [])

	def test_a_wrong_link_points_to_the_web_path_by_its_name_in_the_pim(self):
		# The PIM's box Slug is called Web Path from cetech_pim 0.20.4; the store app says the same.
		(found,) = problems(good(link="shop.example.com/product/drill/"))
		self.assertIn(
			"Check the Shop Address on this feed and the Web Path on the product's text", found.text
		)
		self.assertNotRegex(found.text, r"(?i)slug")

	def test_a_picture_is_a_kind_of_image_google_takes(self):
		for fine in ("x.jpg", "x.JPEG", "x.webp", "x.png", "x.gif", "x.bmp", "x.tif", "x.tiff", "picture"):
			self.assertEqual(problems(good(image_link=f"https://pim.example.com/files/{fine}")), [], fine)
		for wrong in ("x.svg", "x.pdf", "x.heic"):
			found = problems(good(image_link=f"https://pim.example.com/files/{wrong}"))
			self.assertEqual([f.attribute for f in found], ["image_link"], wrong)
		found = problems(good(additional_image_link=["https://pim.example.com/files/x.svg"]))
		self.assertEqual([f.attribute for f in found], ["additional_image_link"])

	def test_availability_is_one_of_googles_four_and_ordering_ahead_needs_a_date(self):
		for fine in ("in_stock", "out_of_stock"):
			self.assertEqual(problems(good(availability=fine)), [], fine)
		for wrong in ("in stock", "available", "5"):
			self.assertEqual(
				[f.attribute for f in problems(good(availability=wrong))], ["availability"], wrong
			)
		self.assertEqual([f.attribute for f in problems(good(availability="preorder"))], ["availability"])
		self.assertEqual(problems(good(availability="backorder", availability_date="2026-12-24T09:00Z")), [])

	def test_price_is_a_number_with_a_period_two_decimals_and_the_files_currency(self):
		for fine in ("120.50 GHS", "120 GHS", "0.5 GHS", "1250.00 GHS"):
			self.assertEqual(problems(good(price=fine)), [], fine)
		for wrong in (
			"120,50 GHS",
			"120.505 GHS",
			"GHS 120.50",
			"120.50",
			"1,250.00 GHS",
			"120.50 ghs",
			"0.00 GHS",
			"0 GHS",
		):
			self.assertEqual([f.attribute for f in problems(good(price=wrong))], ["price"], wrong)
		found = problems(good(price="120.50 USD"))
		self.assertEqual([f.attribute for f in found], ["price"])
		self.assertIn("this file is in GHS", found[0].text)

	def test_condition_is_new_refurbished_or_used(self):
		for fine in ("new", "refurbished", "used"):
			self.assertEqual(problems(good(condition=fine)), [], fine)
		self.assertEqual([f.attribute for f in problems(good(condition="second hand"))], ["condition"])

	def test_a_gtin_has_its_length_check_digit_and_is_not_a_shops_own_or_a_coupon(self):
		for fine in (
			"4006381333931",
			"036000291452",
			with_check("950110153000"),
			"00012345600012",
			"9780306406157",
		):
			self.assertIsNone(gtin_problem(fine), fine)
			self.assertEqual(problems(good(gtin=fine)), [], fine)
		self.assertIsNone(gtin_problem("4006-3813 33931"))
		cases = {
			"40063813339": "length",
			"4006381333932": "check",
			with_check("200000000000"): "restricted",
			with_check("20000000000"): "restricted",
			with_check("040000000000"): "restricted",
			with_check("2000000"): "restricted",
			with_check("050000000000"): "coupon",
			with_check("980000000000"): "coupon",
			with_check("990000000000"): "coupon",
		}
		for number, why in cases.items():
			self.assertEqual(gtin_problem(number), why, number)
			self.assertEqual([f.attribute for f in problems(good(gtin=number))], ["gtin"], number)

	def test_identifier_exists_takes_googles_words_and_is_not_no_beside_a_gtin(self):
		for fine in ("yes", "no", "true", "false"):
			self.assertEqual(problems(good(identifier_exists=fine)), [], fine)
		self.assertEqual(
			[f.attribute for f in problems(good(identifier_exists="maybe"))], ["identifier_exists"]
		)
		found = problems(good(identifier_exists="no", gtin="4006381333931"))
		self.assertEqual([f.attribute for f in found], ["identifier_exists"])

	def test_googles_category_is_one_number_or_one_path(self):
		for fine in ("1167", "Hardware > Tools > Drills"):
			self.assertEqual(problems(good(google_product_category=fine)), [], fine)
		for wrong in ("0", "-5", "12.5"):
			found = problems(good(google_product_category=wrong))
			self.assertEqual([f.attribute for f in found], ["google_product_category"], wrong)

	def test_no_html_and_no_shouting_in_the_title_and_description(self):
		for name in ("title", "description"):
			self.assertEqual([f.attribute for f in problems(good(**{name: "A <b>strong</b> drill"}))], [name])
			self.assertEqual([f.attribute for f in problems(good(**{name: "CORDLESS DRILL 18 V"}))], [name])
			self.assertEqual(problems(good(**{name: "TOTAL cordless drill, 2 < 3"})), [], name)

	def test_a_colour_is_a_colours_name(self):
		for wrong in ("Red 2", "#FF0000", "multicolour", "Multicolor", "N/A", "R", "Red/B"):
			self.assertEqual([f.attribute for f in problems(good(color=wrong))], ["color"], wrong)

	def test_a_multipack_is_a_whole_number_of_two_or_more(self):
		self.assertEqual(problems(good(multipack="50")), [])
		for wrong in ("1", "2.5", "box"):
			self.assertEqual([f.attribute for f in problems(good(multipack=wrong))], ["multipack"], wrong)

	def test_a_store_sku_of_letters_numbers_and_dashes_is_advised(self):
		self.assertEqual(warnings(good(id="CT-000012")), [])
		self.assertEqual([f.attribute for f in warnings(good(id="CT 000012"))], ["id"])
		self.assertEqual([f.attribute for f in problems(good(id=" CT-000012"))], ["id"])


class TestTheFileAsAWhole(UnitTestCase):
	def test_each_store_sku_once_even_in_other_capitals(self):
		per_item, _whole = check_feed(
			[good(id="CT-000012"), good(id="ct-000012"), good(id="CT-000013")], "GHS"
		)
		self.assertEqual([[f.attribute for f in found] for found in per_item], [["id"], ["id"], []])
		self.assertIn("ct-000012", per_item[0][0].text)

	def test_an_item_group_needs_two_items_that_can_be_told_apart(self):
		alone, _whole = check_feed([good(item_group_id="PIM-PM-00001", color="Cream")], "GHS")
		self.assertEqual([f.attribute for f in alone[0]], ["item_group_id"])
		apart, _whole = check_feed(
			[
				good(id="CT-1", item_group_id="PIM-PM-00001", color="Cream", size="4 Litre"),
				good(id="CT-2", item_group_id="PIM-PM-00001", color="Grey", size="4 Litre"),
				good(id="CT-3", item_group_id="PIM-PM-00001", color="Cream", size="10 Litre"),
			],
			"GHS",
		)
		self.assertEqual(apart, [[], [], []])
		same, _whole = check_feed(
			[
				good(id="CT-1", item_group_id="PIM-PM-00001", color="Cream"),
				good(id="CT-2", item_group_id="pim-pm-00001", color="cream"),
				good(id="CT-3", item_group_id="PIM-PM-00001", color="Grey"),
			],
			"GHS",
		)
		self.assertEqual(
			[[f.attribute for f in found] for found in same], [["item_group_id"], ["item_group_id"], []]
		)
		self.assertIn("CT-2", same[0][0].text)


class TestSalePrice(UnitTestCase):
	DATES = "2026-12-01T00:00+0000/2026-12-31T23:59+0000"

	def test_a_sale_lower_than_the_price_with_or_without_its_dates_passes(self):
		self.assertEqual(problems(good(sale_price="99.00 GHS", sale_price_effective_date=self.DATES)), [])
		self.assertEqual(problems(good(sale_price="99 GHS")), [])
		self.assertEqual(
			problems(
				good(sale_price="99.00 GHS", sale_price_effective_date="2026-12-01T00:00Z/2026-12-31T23:59Z")
			),
			[],
		)

	def test_a_sale_not_lower_or_badly_written_or_in_another_currency(self):
		for wrong in ("120.50 GHS", "130.00 GHS", "99,00 GHS", "99.00 USD", "0.00 GHS"):
			found = problems(good(sale_price=wrong))
			self.assertEqual([f.attribute for f in found], ["sale_price"], wrong)
		self.assertIn("not lower than the price", problems(good(sale_price="130.00 GHS"))[0].text)

	def test_a_sale_needs_the_normal_price_beside_it(self):
		found = problems(good(price="", sale_price="99.00 GHS"))
		self.assertEqual(sorted(f.attribute for f in found), ["price", "sale_price"])

	def test_the_dates_of_a_sale_are_googles_start_slash_end_the_start_first(self):
		for wrong in (
			"2026-12-01/2026-12-31",
			"2026-12-01T00:00+0000",
			"2026-12-01T00:00/2026-12-31T23:59",
			"2026-12-01T00:00+0000/2026-12-31T23:59+0000/2027-01-01T00:00+0000",
			"2026-13-01T00:00+0000/2026-12-31T23:59+0000",
		):
			found = problems(good(sale_price="99.00 GHS", sale_price_effective_date=wrong))
			self.assertEqual([f.attribute for f in found], ["sale_price_effective_date"], wrong)
		backwards = problems(
			good(
				sale_price="99.00 GHS",
				sale_price_effective_date="2026-12-31T23:59+0000/2026-12-01T00:00+0000",
			)
		)
		self.assertIn("ends before it starts", backwards[0].text)
		found = problems(good(sale_price_effective_date=self.DATES))
		self.assertEqual([f.attribute for f in found], ["sale_price_effective_date"])
