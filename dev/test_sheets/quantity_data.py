# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Stand-in data for the quantity prices sheet (docs/test_sheets/QUANTITY_PRICES_TEST_SHEET.md).

Only the staging shop has the helper that shows WoodMart's quantity discounts (docs/QUANTITY_PRICES.md),
and the laptop reaches no shop. The stand-in answers as the helper is written up to answer, `{"enabled": true, "rules": [...]}`, each rule
with WoodMart 8.6.8's own fields; or as a shop without the helper ("not found").
"""

import frappe
from sheets_base import (
	QUANTITY_STORE,
	StandInShop,
	line,
	order,
	read_into,
	say,
	shop_in_place,
	show_orders,
	store_product,
)
from wholesale_data import show_lines

from cetech_commerce_bridge.woocommerce.price_lines import read_price_rules
from cetech_commerce_bridge.woocommerce.woodmart import HELPER_PATH


def tier(start, end, kind, value):
	return {
		"_woodmart_discount_rules_from": str(start),
		"_woodmart_discount_rules_to": str(end),
		"_woodmart_discount_type": kind,
		"_woodmart_discount_amount_value": value if kind == "amount" else "",
		"_woodmart_discount_percentage_value": value if kind == "percentage" else "",
	}


def rule(number, title, status, tiers, condition, counting="individual_variation", priority="2"):
	return {
		"id": number,
		"title": title,
		"status": status,
		"_woodmart_rule_type": "bulk",
		"woodmart_discount_priority": priority,
		"discount_quantities": counting,
		"discount_rules": tiers,
		"discount_condition": [{"comparison": "include", **condition}],
	}


RULES = [
	rule(
		9001,
		"Drill ten or more",
		"publish",
		[tier(10, "", "percentage", "3")],
		{"type": "product", "query": "7001"},
	),
	rule(
		9002,
		"Saw five to nine",
		"publish",
		[tier(5, 9, "amount", "2")],
		{"type": "product", "query": "7002"},
		counting="individual_product",
	),
	rule(
		9003,
		"Rope five or more",
		"draft",
		[tier(5, "", "percentage", "5")],
		{"type": "product", "query": "7003"},
	),
	# By an attribute's value: a condition the store app cannot follow.
	rule(
		9004,
		"Blue things",
		"publish",
		[tier(3, "", "percentage", "4")],
		{"type": "product_attr_term", "query": "88"},
		priority="1",
	),
	# For store product 7009, which the PIM does not know: a rule on no product's line.
	rule(
		9005,
		"Hammer three or more",
		"publish",
		[tier(3, "", "amount", "2")],
		{"type": "product", "query": "7009"},
	),
]


def holding_list():
	"""The store's products, as Bring in products keeps them: their prices at the store."""
	store_product(QUANTITY_STORE, "SHEET-DRILL", 7001, "10.00")
	store_product(QUANTITY_STORE, "SHEET-SAW", 7002, "400.00")
	store_product(QUANTITY_STORE, "SHEET-ROPE", 7003, "15.00")
	frappe.db.commit()


def reading(shop):
	holding_list()
	with shop_in_place(shop):
		found = read_price_rules(QUANTITY_STORE)
	say(f"Lines listed: {found['lines']}.")
	show_lines(QUANTITY_STORE, found["note"])


def without_helper():
	"""A shop without the helper: its route is not found."""
	reading(StandInShop(public={"b2bking_rule": []}))


def with_helper():
	reading(
		StandInShop(answers={HELPER_PATH: {"enabled": True, "rules": RULES}}, public={"b2bking_rule": []})
	)


def order_step():
	"""A made-up web order of 12 drills at 9.70 each: the store's quantity price (rule 9001, 3% off 10.00)."""
	read_into(QUANTITY_STORE, [order(8301, [line("SHEET-DRILL", 12, 9.70, 83011)], "116.40")])
	show_orders(QUANTITY_STORE, (8301,))


STEPS = {
	"quantity-read-no-helper": without_helper,
	"quantity-read": with_helper,
	"quantity-order": order_step,
}
