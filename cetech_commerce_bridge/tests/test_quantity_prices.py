# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Quantity prices: WoodMart's Dynamic Discounts read and set beside ERPNext's Pricing Rules,
and a web order at a quantity price arriving at that price.

No store is reached. The rules here have the shapes WoodMart 8.6.6 keeps on the training shop
(read over SSH on 28 Nov 2026); products, items and orders are made up. The stand-in for the shop
answers as the helper in `shop_helpers/` does; `TestTheHelperFile` holds the two to one shape.
"""

import json
import re
from pathlib import Path
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import (
	make_attribute,
	make_family,
	make_group,
	make_item,
	make_mapping,
	make_model,
	make_sku,
)
from frappe.utils import add_days, nowdate

from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests import test_orders as orders_base
from cetech_commerce_bridge.woocommerce import woodmart
from cetech_commerce_bridge.woocommerce.client import API_ROOT, Answer, StoreRefused
from cetech_commerce_bridge.woocommerce.orders import MADE, make_sales_order
from cetech_commerce_bridge.woocommerce.price_lines import erpnext_tiers, tiers_in_use
from cetech_commerce_bridge.woocommerce.woodmart import UNKNOWN, fits_condition, parse_rule, quantity_lines

CONNECTION = "Bridge Store Connection"
MODEL = "PIM Product Model"
# The helper a shop would need, kept beside the app, with one sample of its answer.
SHOP_HELPERS = Path(__file__).resolve().parents[2] / "shop_helpers"
HELPER_FILE = SHOP_HELPERS / "cetech-quantity-discounts-read.php"
SAMPLE_ANSWER = SHOP_HELPERS / "cetech-quantity-discounts-read.sample.json"

# Rule 50439 on the training shop, as WoodMart keeps it.
FOR_ALL = {
	"id": 50439,
	"title": "Bulk savings",
	"status": "publish",
	"_woodmart_rule_type": "bulk",
	"woodmart_discount_priority": "1",
	"discount_quantities": "individual_product",
	"discount_rules": {
		"0": {
			"_woodmart_discount_rules_from": "10",
			"_woodmart_discount_rules_to": "20",
			"_woodmart_discount_type": "percentage",
			"_woodmart_discount_amount_value": "",
			"_woodmart_discount_percentage_value": "3",
		},
		"1795877484746": {
			"_woodmart_discount_rules_from": "21",
			"_woodmart_discount_rules_to": "",
			"_woodmart_discount_type": "percentage",
			"_woodmart_discount_amount_value": "",
			"_woodmart_discount_percentage_value": "5",
		},
	},
	"discount_condition": {
		"1795876401500": {"comparison": "include", "type": "all", "product-type-query": "simple"}
	},
}
# The same rule, keeping one category out: WoodMart looks at a category before "all".
ALL_BUT_CABLES = dict(
	FOR_ALL,
	discount_condition=[
		{"comparison": "include", "type": "all"},
		{"comparison": "exclude", "type": "product_cat", "query": "77"},
	],
)
DRAFT = {
	"id": 49273,
	"title": "Five to nine",
	"status": "draft",
	"_woodmart_rule_type": "bulk",
	"woodmart_discount_priority": "1",
	"discount_quantities": "individual_product",
	"discount_rules": [
		{
			"_woodmart_discount_rules_from": "5",
			"_woodmart_discount_rules_to": "9",
			"_woodmart_discount_type": "percentage",
			"_woodmart_discount_amount_value": "5",
			"_woodmart_discount_percentage_value": "5",
		}
	],
	"discount_condition": [{"comparison": "include", "type": "product", "query": "49150"}],
}


class Helper:
	"""Answers as the helper in shop_helpers/ does (all in one page), or as a shop without it."""

	def __init__(self, rules=None, enabled=True):
		self.rules = rules
		self.enabled = enabled

	def get(self, path, params=None):
		if path != woodmart.HELPER_PATH or self.rules is None:
			raise StoreRefused(404, "HTTP 404: rest_no_route")
		return Answer(data={"enabled": self.enabled, "rules": self.rules}, total=None, pages=None)


def pricing_rule(item, minimum, maximum, kind, value, **extra):
	field = {
		"Rate": "rate",
		"Discount Percentage": "discount_percentage",
		"Discount Amount": "discount_amount",
	}[kind]
	return frappe.get_doc(
		{
			"doctype": "Pricing Rule",
			"title": f"{item} from {minimum}",
			"apply_on": "Item Code",
			"items": [{"item_code": item}],
			"selling": 1,
			"min_qty": minimum,
			"max_qty": maximum,
			"price_or_product_discount": "Price",
			"rate_or_discount": kind,
			field: value,
			"company": erp.COMPANY,
			"currency": erp.currency(),
			**extra,
		}
	).insert(ignore_permissions=True)


class QuantityCase(orders_base.OrdersCase):
	def setUp(self):
		super().setUp()
		self.number = 2900
		group = make_group("qty_group", "Quantity")
		size = make_attribute("qty_size", "Size", group.name, "Text")
		self.family = make_family("qty_tools", "Quantity Tools", [{"attribute": size.name}]).name

	def product(
		self, code, categories=(), price="10.00", number=None, erp_price=10, meta=(), brought_in=True
	):
		"""A matched product with its Item, as the PIM keeps it, and the store's own record of it in
		the holding list (unless not `brought_in`), with `meta` among its fields. `erp_price` is the
		item's price in the store's price list (none when None)."""
		self.number += 1
		number = number or self.number
		model = make_model(
			f"qty_{code.replace('-', '_')}", f"Quantity {code}", self.family, no_manufacturer_model=1
		).name
		item = make_item(code.upper(), item_name=code).name
		make_sku(model, item)
		make_mapping(self.store, MODEL, model, str(number), entity_type="product")
		if brought_in:
			record = {
				"id": number,
				"type": "simple",
				"categories": [{"id": c} for c in categories],
				"meta_data": list(meta),
			}
			doc = frappe.get_doc(
				{
					"doctype": "Bridge Store Product",
					"title": code,
					"external_instance": self.store,
					"store_id": str(number),
					"kind": "Simple",
					"match_status": "Matched",
					"regular_price": price,
					"store_record": json.dumps(record),
				}
			)
			doc.flags.from_import = True
			doc.insert(ignore_permissions=True)
		if erp_price is not None:
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item,
					"price_list": erp.PRICE_LIST,
					"price_list_rate": erp_price,
				}
			).insert(ignore_permissions=True)
		return item

	def lines(self, rules, enabled=True, currency=None):
		"""WoodMart's lines for the stand-in's rules. The store's prices are in the tests' company's
		currency, as a connection test leaves it known, unless `currency` says otherwise ("": not known)."""
		currency = erp.currency() if currency is None else currency
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{
				"store_price_list": erp.PRICE_LIST,
				"store_main_currency": currency or None,
				"store_currency": currency or None,
			},
		)
		return quantity_lines(self.store, client=Helper(rules, enabled))


class TestReadingWoodMart(QuantityCase):
	def test_without_the_helper_nothing_is_read_and_the_note_says_why(self):
		lines, note = quantity_lines(self.store, client=Helper(None))
		self.assertEqual(lines, [])
		self.assertIn("needs a small addition to the shop", note)

	def test_without_a_key_the_note_says_one_true_thing(self):
		# The re-run of 4 Dec 2026 (W.26, Q.1): the note said the store "could not be reached",
		# then that "nothing was asked of the store". B2BKing's public list needs no key and is
		# read first, so WoodMart's part says only what it needs.
		from cetech_commerce_bridge.woocommerce import b2bking
		from cetech_commerce_bridge.woocommerce.client import NoKey
		from cetech_commerce_bridge.woocommerce.price_lines import read_price_rules

		class NoKeyStore:
			def get(self, path, params=None):
				raise NoKey()

		lines, note = quantity_lines(self.store, client=NoKeyStore())
		self.assertEqual(lines, [])
		self.assertEqual(
			note,
			"WoodMart's quantity discounts were not read: reading them needs the store's key, and none has been entered on this store's connection yet. A System Manager enters the store's key under The Store's Key on the Store Connection and saves, then presses Test the connection.",
		)
		unreachable = "B2BKing's rules were not read, because the store could not be reached: no connection could be made to it."
		with (
			patch.object(b2bking, "rule_lines", return_value=([], unreachable)),
			patch.object(woodmart, "ReadOnlyClient", return_value=NoKeyStore()),
			patch.object(frappe.db, "commit"),
		):
			said = read_price_rules(self.store)["note"]
		self.assertNotIn("nothing was asked", said)
		self.assertIn("could not be reached", said)
		self.assertIn("Wholesale prices found in the store products already brought in: 0.", said)

	def test_a_rule_is_read_as_woodmart_keeps_it(self):
		rule = parse_rule(FOR_ALL)
		self.assertEqual(
			[(tier["from"], tier["to"], tier["kind"], tier["value"]) for tier in rule["tiers"]],
			[(10.0, 20.0, "Percentage Off", 3.0), (21.0, 0.0, "Percentage Off", 5.0)],
		)
		self.assertEqual(
			(rule["counting"], rule["priority"], rule["status"]), ("individual_product", 1, "publish")
		)

	def test_a_tier_with_no_end_that_is_not_the_last_never_applies(self):
		rule = dict(
			FOR_ALL,
			discount_rules=[
				dict(FOR_ALL["discount_rules"]["1795877484746"]),
				dict(FOR_ALL["discount_rules"]["0"]),
			],
		)
		self.assertEqual([tier["from"] for tier in parse_rule(rule)["tiers"]], [10.0])

	def test_conditions_are_followed_in_woodmarts_order(self):
		cable = {"id": 5, "type": "simple", "terms": {77}}
		other = {"id": 6, "type": "simple", "terms": {12}}
		all_but_cables = [
			{"comparison": "include", "type": "all"},
			{"comparison": "exclude", "type": "product_cat", "query": "77"},
		]
		self.assertFalse(fits_condition(cable, all_but_cables))
		self.assertTrue(fits_condition(other, all_but_cables))
		this_cable_too = [*all_but_cables, {"comparison": "include", "type": "product", "query": "5"}]
		self.assertTrue(fits_condition(cable, this_cable_too))
		self.assertIs(
			fits_condition(other, [{"comparison": "include", "type": "product_attr_term", "query": "3"}]),
			UNKNOWN,
		)
		self.assertFalse(fits_condition(other, [{"comparison": "include", "type": "product", "query": "9"}]))


class TestComparingWithERPNext(QuantityCase):
	def test_each_product_is_set_beside_its_pricing_rules(self):
		same = self.product("qty-same")
		pricing_rule(same, 10, 20, "Discount Percentage", 3)
		pricing_rule(same, 21, 0, "Discount Percentage", 5)
		other = self.product("qty-other")
		pricing_rule(other, 10, 20, "Discount Percentage", 4)
		none_in_erpnext = self.product("qty-none")
		cable = self.product("qty-cable", categories=(77,))
		pricing_rule(cable, 10, 0, "Rate", 9)
		lines, note = self.lines([ALL_BUT_CABLES, DRAFT])
		found = {line.get("erpnext_item") or line["store_reference"]: line for line in lines}
		self.assertEqual(found[same]["agreement"], "Agrees")
		self.assertEqual(found[other]["agreement"], "Differs")
		self.assertIn("3% off at the store, 4% off in ERPNext", found[other]["detail"])
		self.assertIn("added up", found[other]["detail"])
		# Named as staff read them, each code beside its name (the re-run of 4 Dec 2026).
		self.assertEqual(found[other]["title"], f"Quantity prices: qty-other ({other})")
		rule = frappe.db.get_value("Pricing Rule", {"title": f"{other} from 10"})
		self.assertIn(f'(Pricing Rule "{other} from 10", {rule}).', found[other]["detail"])
		self.assertEqual(found[none_in_erpnext]["agreement"], "Only at the Store")
		self.assertEqual(found[cable]["agreement"], "Only in ERPNext")
		self.assertEqual(found["49273"]["agreement"], "Not Compared")
		self.assertIn("1 rule in use at the store", note)

	def test_the_same_price_by_another_route_agrees(self):
		item = self.product("qty-rate")
		# 3% off 10.00 is 9.70 at the store; ERPNext gives the price 9.70 itself.
		pricing_rule(item, 10, 20, "Rate", 9.7)
		pricing_rule(item, 21, 0, "Discount Amount", 0.5)
		lines, _note = self.lines([FOR_ALL])
		self.assertEqual(lines[0]["agreement"], "Agrees")

	def test_the_lines_quantities_run_from_the_rules_first_to_its_last(self):
		"""A rule "2.00 off from 5 to 9" gives Up to Quantity 9; one whose last tier runs on gives 0
		(no upper limit), as the field's help says (check of 30 Nov 2026, 4.11)."""
		item = self.product("qty-upto")
		five_to_nine = dict(
			DRAFT,
			id=49290,
			status="publish",
			discount_condition=[{"comparison": "include", "type": "all"}],
			discount_rules=[
				{
					"_woodmart_discount_rules_from": "5",
					"_woodmart_discount_rules_to": "9",
					"_woodmart_discount_type": "amount",
					"_woodmart_discount_amount_value": "2",
					"_woodmart_discount_percentage_value": "",
				}
			],
		)
		lines, _note = self.lines([five_to_nine])
		line = next(line for line in lines if line.get("erpnext_item") == item)
		self.assertEqual((line["from_quantity"], line["to_quantity"]), (5, 9))
		# In the store's currency, and taken off the price of one (the WoodMart reading of 5 Dec 2026).
		self.assertEqual(line["store_value"], f"2.00 {erp.currency()} off each from 5 to 9")
		lines, _note = self.lines([FOR_ALL])
		line = next(line for line in lines if line.get("erpnext_item") == item)
		self.assertEqual((line["from_quantity"], line["to_quantity"]), (10, 0))
		# A draft rule's line says its quantities too.
		lines, _note = self.lines([DRAFT])
		self.assertEqual((lines[0]["from_quantity"], lines[0]["to_quantity"]), (5, 9))

	def test_switched_off_at_the_store_nothing_is_compared(self):
		item = self.product("qty-off")
		pricing_rule(item, 10, 20, "Discount Percentage", 3)
		lines, note = self.lines([FOR_ALL, DRAFT], enabled=False)
		self.assertEqual([line["agreement"] for line in lines], ["Not Compared"])
		self.assertIn("switched off at the store", note)

	def test_only_pricing_rules_for_everyone_on_the_item_and_valid_today_count(self):
		item = self.product("qty-only")
		pricing_rule(item, 10, 0, "Discount Percentage", 3)
		pricing_rule(
			item,
			30,
			0,
			"Discount Percentage",
			9,
			applicable_for="Customer Group",
			customer_group="_Bridge Customers",
		)
		pricing_rule(item, 40, 0, "Discount Percentage", 9, valid_from="2026-01-01", valid_upto="2026-01-31")
		pricing_rule(item, 50, 0, "Discount Percentage", 9, disable=1)
		pricing_rule(item, 1, 0, "Discount Percentage", 2)
		self.assertEqual([tier["from"] for tier in erpnext_tiers(item, None, erp.PRICE_LIST)], [10.0])
		self.assertEqual(
			[tier["from"] for tier in erpnext_tiers(item, "_Bridge Customers", erp.PRICE_LIST)], [30.0]
		)

	def test_a_rule_for_all_customer_groups_or_all_territories_is_for_everyone(self):
		"""The review of 5 Dec 2026, point 9: ERPNext gives such a rule to every customer, so it is a
		quantity price for everyone, as one for no group is."""
		from frappe.utils.nestedset import get_root_of

		item = self.product("qty-all")
		groups = pricing_rule(
			item,
			10,
			20,
			"Discount Percentage",
			3,
			applicable_for="Customer Group",
			customer_group=get_root_of("Customer Group"),
		)
		pricing_rule(
			item,
			21,
			0,
			"Discount Percentage",
			5,
			applicable_for="Territory",
			territory=get_root_of("Territory"),
		)
		self.assertEqual([tier["from"] for tier in erpnext_tiers(item, None, erp.PRICE_LIST)], [10.0, 21.0])
		# A group's own tiers are still its own Customer Group's.
		self.assertEqual(erpnext_tiers(item, "_Bridge Customers", erp.PRICE_LIST), [])
		lines, _note = self.lines([FOR_ALL])
		line = next(line for line in lines if line.get("erpnext_item") == item)
		self.assertEqual(line["agreement"], "Agrees")
		self.assertIn(groups.name, line["detail"])

	def test_a_rule_for_another_company_is_left_out(self):
		"""The review of 5 Dec 2026, point 4: as ERPNext leaves it out of the store's company's orders."""
		from cetech_commerce_bridge.tests.test_markets import second_company

		item = self.product("qty-company")
		pricing_rule(item, 10, 0, "Discount Percentage", 3)
		pricing_rule(item, 20, 0, "Discount Percentage", 4, company=second_company())
		self.assertEqual(
			[tier["from"] for tier in erpnext_tiers(item, None, erp.PRICE_LIST, erp.COMPANY)], [10.0]
		)
		# Without a company (a store whose orders are not set up), every company's is read.
		self.assertEqual([tier["from"] for tier in erpnext_tiers(item, None, erp.PRICE_LIST)], [10.0, 20.0])


class TestAnOrderAtAQuantityPrice(QuantityCase):
	def test_a_web_order_at_a_quantity_price_arrives_at_that_price(self):
		"""WoodMart lowers the cart's price; the order line keeps it; ERPNext's rules do not redo it."""
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": self.item,
				"price_list": erp.PRICE_LIST,
				"price_list_rate": 10,
			}
		).insert(ignore_permissions=True)
		# ERPNext's own rule would give 8.00 for 10 or more; the store gave 9.00 (10% off 10.00).
		pricing_rule(self.item, 10, 0, "Discount Percentage", 20)
		record = orders_base.order(
			7201,
			total="108.00",
			lines=[
				{
					"name": "Drill",
					"product_id": 901,
					"variation_id": 0,
					"quantity": 12,
					"subtotal": "108.00",
					"total": "108.00",
					"price": 9,
					"sku": "ORD-DRILL",
				}
			],
		)
		self.read(record)
		self.assertEqual(make_sales_order(f"{self.store}-o-7201"), MADE)
		sales_order = frappe.get_doc("Sales Order", self.state(7201).sales_order)
		self.assertEqual(sales_order.docstatus, 0)
		self.assertEqual([(row.qty, row.rate) for row in sales_order.items], [(12, 9)])
		self.assertEqual(sales_order.grand_total, 108)
		self.assertFalse(any(row.pricing_rules for row in sales_order.items))


class TestTheStoreIsNeverAskedToChange(QuantityCase):
	def test_reading_woodmart_asks_only_to_read(self):
		asked = []

		class Watching(Helper):
			def get(self, path, params=None):
				asked.append(path)
				return super().get(path, params)

		self.product("qty-watch")
		frappe.db.set_value(CONNECTION, self.connection, "store_price_list", erp.PRICE_LIST)
		quantity_lines(self.store, client=Watching([FOR_ALL]))
		self.assertEqual(asked, [woodmart.HELPER_PATH])


class PagedHelper(Helper):
	"""Answers page by page, as the helper does: up to per_page rules, and how many pages in all."""

	def __init__(self, rules, enabled=True):
		super().__init__(rules, enabled)
		self.asked = []

	def get(self, path, params=None):
		self.asked.append((path, dict(params or {})))
		size, page = (params or {}).get("per_page", 100), (params or {}).get("page", 1)
		rows = self.rules[(page - 1) * size : page * size]
		pages = -(-len(self.rules) // size)
		data = {"enabled": self.enabled, "rules": rows}
		return Answer(data=data, total=len(self.rules), pages=pages)


def _php_keys(php, opening):
	"""The keys written in one PHP array of the helper, from its opening (a pattern) to its closing ");"."""
	found = re.search(opening + r"(.*?)\);", php, re.S)
	return re.findall(r"'([\w-]+)'\s*=>", found.group(1)) if found else []


def _php_fields(php):
	"""WoodMart's five fields, as the helper lists them."""
	found = re.search(
		r"function cetech_quantity_discounts_fields\(\)\s*\{\s*return array\((.*?)\);", php, re.S
	)
	return re.findall(r"'([\w-]+)'", found.group(1)) if found else []


class TestTheHelperFile(QuantityCase):
	"""The helper a shop would need is kept in shop_helpers/, beside one sample of its answer. The
	stand-in these tests use must answer in the same shape, or the tests prove nothing about a shop."""

	def setUp(self):
		super().setUp()
		self.php = HELPER_FILE.read_text(encoding="utf-8")
		self.sample = json.loads(SAMPLE_ANSWER.read_text(encoding="utf-8"))

	def test_the_helper_answers_on_the_address_the_store_app_asks(self):
		self.assertTrue(API_ROOT.endswith("/wc/v3/"))
		self.assertIn("'wc/v3',", self.php)
		self.assertIn(f"'/{woodmart.HELPER_PATH}',", self.php)
		self.assertRegex(self.php, r"'methods'\s*=>\s*'GET',")
		per_page = _php_keys(self.php, r"'per_page'\s*=>\s*array\(")
		self.assertEqual(per_page, ["type", "default", "minimum", "maximum"])
		self.assertRegex(self.php, rf"'maximum'\s*=>\s*{woodmart.PAGE_SIZE},")

	def test_the_sample_is_the_shape_the_helper_gives(self):
		fields = _php_fields(self.php)
		self.assertEqual(
			fields,
			[
				"_woodmart_rule_type",
				"discount_rules",
				"discount_condition",
				"woodmart_discount_priority",
				"discount_quantities",
			],
		)
		rule_keys = {*_php_keys(self.php, r"\$rule\s*=\s*array\("), *fields}
		self.assertEqual(rule_keys, {"id", "title", "status", *fields})
		self.assertEqual(set(self.sample), set(_php_keys(self.php, r"\$answer\s*=\s*array\(")))
		self.assertEqual(set(self.sample), {"enabled", "rules"})
		self.assertIsInstance(self.sample["enabled"], bool)
		self.assertTrue(self.sample["rules"])
		for rule in self.sample["rules"]:
			self.assertEqual(set(rule), rule_keys, rule["id"])

	def test_the_stand_in_answers_in_the_same_shape_as_the_sample(self):
		answer = Helper([FOR_ALL, DRAFT]).get(woodmart.HELPER_PATH).data
		self.assertEqual(set(answer), set(self.sample))
		self.assertIsInstance(answer["enabled"], type(self.sample["enabled"]))
		model = self.sample["rules"][0]
		for rule in (FOR_ALL, DRAFT, ALL_BUT_CABLES):
			self.assertEqual(set(rule), set(model), rule["id"])
			for key in ("id", "title", "status", "_woodmart_rule_type", "woodmart_discount_priority"):
				self.assertIsInstance(rule[key], type(model[key]), key)

	def test_the_sample_reads_as_the_rules_it_holds(self):
		read = [parse_rule(row) for row in self.sample["rules"]]
		self.assertEqual(
			[(rule["id"], rule["status"], len(rule["tiers"])) for rule in read],
			[(49273, "draft", 1), (50439, "publish", 4)],
		)
		item = self.product("qty-sample")
		lines, note = self.lines(self.sample["rules"], enabled=self.sample["enabled"])
		found = {line.get("erpnext_item") or line["store_reference"]: line for line in lines}
		self.assertEqual(found[item]["agreement"], "Only at the Store")
		self.assertTrue(found[item]["store_value"].startswith("3% off from 10 to 20"))
		self.assertEqual(found["49273"]["agreement"], "Not Compared")
		self.assertIn("1 rule in use at the store", note)

	def test_the_readme_shows_the_sample_and_how_to_check_the_helper(self):
		readme = (SHOP_HELPERS / "README.md").read_text(encoding="utf-8")
		for said in (
			HELPER_FILE.name,
			SAMPLE_ANSWER.name,
			"wp-content/mu-plugins/",
			f"/wp-json/wc/v3/{woodmart.HELPER_PATH}",
			# Where it is: on the staging shop since 5 Dec 2026, 09:24 (Frank's answer 12), nowhere else.
			"on the staging shop since 5 December 2026",
			"Nothing is on any other shop.",
		):
			self.assertIn(said, readme)


class TestEveryPageIsRead(QuantityCase):
	def test_each_page_of_rules_is_read_until_the_last(self):
		"""The helper gives 100 rules a page; a shop with more must not lose the rest (4 Dec 2026)."""
		self.product("qty-pages")
		frappe.db.set_value(CONNECTION, self.connection, "store_price_list", erp.PRICE_LIST)
		shop = PagedHelper([DRAFT, FOR_ALL, dict(DRAFT, id=49274)])
		with patch.object(woodmart, "PAGE_SIZE", 2):
			lines, note = quantity_lines(self.store, client=shop)
		self.assertEqual(
			shop.asked,
			[
				(woodmart.HELPER_PATH, {"per_page": 2, "page": 1}),
				(woodmart.HELPER_PATH, {"per_page": 2, "page": 2}),
			],
		)
		self.assertEqual(
			sorted(line["store_reference"] for line in lines if line["agreement"] == "Not Compared"),
			["49273", "49274"],
		)
		self.assertIn("1 rule in use at the store", note)

	def test_one_page_is_one_request(self):
		shop = PagedHelper([FOR_ALL, DRAFT])
		enabled, rules = woodmart.read_rules(shop)
		self.assertEqual((enabled, [rule["id"] for rule in rules]), (True, [50439, 49273]))
		self.assertEqual(shop.asked, [(woodmart.HELPER_PATH, {"per_page": 100, "page": 1})])


class TestAsErpnextUsesItsRules(QuantityCase):
	"""24 Dec 2026: a rule for a Box, a rule's priority, and a sale's days at the store."""

	def boxed(self, code, **values):
		item = self.product(code, **values)
		doc = frappe.get_doc("Item", item)
		doc.append("uoms", {"uom": "Box", "conversion_factor": 100})
		doc.save(ignore_permissions=True)
		return item

	def for_a_box(self, item, minimum, kind, value):
		return pricing_rule(item, minimum, 0, kind, value, items=[{"item_code": item, "uom": "Box"}])

	def line(self, item, *tiers):
		lines, _note = self.lines([store_rule(*tiers)])
		return next(line for line in lines if line.get("erpnext_item") == item)

	def test_a_rule_for_a_box_is_counted_and_priced_for_one(self):
		item = self.boxed("qty-box")
		self.for_a_box(item, 2, "Rate", 900)
		((tier,), unused) = tiers_in_use(item, None, erp.PRICE_LIST, erp.COMPANY)
		self.assertEqual((tier["from"], tier["value"], unused), (200, 9, []))
		line = self.line(item, (200, "", 1))
		self.assertEqual(line["agreement"], "Agrees")
		self.assertIn("set for a Box of 100", line["detail"])

	def test_a_percentage_for_a_box_stays_a_percentage(self):
		item = self.boxed("qty-box-percent")
		self.for_a_box(item, 2, "Discount Percentage", 5)
		((tier,), _unused) = tiers_in_use(item, None, erp.PRICE_LIST, erp.COMPANY)
		self.assertEqual((tier["from"], tier["value"]), (200, 5))

	def test_of_two_rules_erpnext_uses_the_one_with_the_higher_priority(self):
		item = self.product("qty-priority")
		low = pricing_rule(item, 10, 0, "Discount Amount", 3, has_priority=1, priority="1")
		high = pricing_rule(item, 10, 0, "Discount Amount", 1, has_priority=1, priority="5")
		line = self.line(item, (10, "", 1))
		self.assertEqual(line["agreement"], "Agrees")
		self.assertNotIn(low.name, line["erpnext_value"])
		self.assertIn(high.name, line["detail"])
		self.assertIn("ERPNext does not use", line["detail"])

	def test_a_rule_without_a_quantity_can_come_before_too(self):
		item = self.product("qty-plain")
		pricing_rule(item, 10, 0, "Discount Amount", 1, has_priority=1, priority="1")
		pricing_rule(item, 0, 0, "Discount Amount", 2, has_priority=1, priority="5")
		used, unused = tiers_in_use(item, None, erp.PRICE_LIST, erp.COMPANY)
		self.assertEqual((used, len(unused)), ([], 1))
		self.assertEqual(self.line(item, (10, "", 1))["agreement"], "Only at the Store")

	def test_a_higher_priority_that_does_not_always_apply_hides_nothing(self):
		item = self.product("qty-sometimes")
		pricing_rule(item, 10, 0, "Discount Amount", 1, has_priority=1, priority="1")
		pricing_rule(item, 10, 20, "Discount Amount", 2, has_priority=1, priority="5")
		pricing_rule(item, 10, 0, "Discount Amount", 3, has_priority=1, priority="6", min_amt=5000)
		used, unused = tiers_in_use(item, None, erp.PRICE_LIST, erp.COMPANY)
		self.assertEqual((len(used), unused), (3, []))

	def test_a_sale_counts_only_on_its_days(self):
		self.assertTrue(woodmart.sale_runs_now({}))

		def day(days):
			return f"{add_days(nowdate(), days)}T00:00:00"

		for start, end, runs in (
			(day(-3), day(3), True),
			(None, day(3), True),
			(day(3), None, False),
			(day(-9), day(-3), False),
		):
			record = {"date_on_sale_from_gmt": start, "date_on_sale_to_gmt": end}
			self.assertIs(woodmart.sale_runs_now(record), runs)

	def test_a_sale_that_has_ended_is_not_the_price_a_discount_comes_off(self):
		item = self.product("qty-old-sale")
		pricing_rule(item, 10, 0, "Rate", 9)
		name = frappe.db.get_value("Bridge Store Product", {"store_id": str(self.number)})
		record = json.loads(frappe.db.get_value("Bridge Store Product", name, "store_record"))
		record["date_on_sale_to_gmt"] = "2026-01-02T00:00:00"
		values = {"sale_price": "6.00", "store_record": json.dumps(record)}
		frappe.db.set_value("Bridge Store Product", name, values)
		self.assertEqual(self.line(item, (10, "", 1))["agreement"], "Agrees")
		record["date_on_sale_to_gmt"] = None
		frappe.db.set_value("Bridge Store Product", name, "store_record", json.dumps(record))
		self.assertEqual(self.line(item, (10, "", 1))["agreement"], "Differs")


def store_rule(*tiers):
	"""A WoodMart rule for every product, each tier (from, to, amount off each)."""
	return dict(
		FOR_ALL,
		discount_rules=[
			{
				"_woodmart_discount_rules_from": str(start),
				"_woodmart_discount_rules_to": str(end),
				"_woodmart_discount_type": "amount",
				"_woodmart_discount_amount_value": str(amount),
				"_woodmart_discount_percentage_value": "",
			}
			for start, end, amount in tiers
		],
	)
