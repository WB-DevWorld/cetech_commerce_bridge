# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""ERPNext's quantity prices for everyone, as the price steps of a Medusa variant.

Off until a System Manager ticks **Quantity Prices** on a shop's line under Sales Channel for Each
Medusa Sales Channel. Medusa keeps the steps on the variant, for every channel, so a product gets them
only when every channel it goes in is ticked: one also sold in a shop without the tick gets none (the
CETECH shop has quantity prices, Matlao has none: 24 Dec 2026). Then each variant carries, after its price of one, a line for each step:
``{currency_code, amount, min_quantity, max_quantity}`` (``max_quantity`` is null on a step that
runs on). Medusa 2.24 charges the lowest price whose quantities hold the cart line's quantity, and
replaces all of a variant's prices with the list it is sent, so a step that ended in ERPNext goes
from the store with the product's next change.

The steps come from the selling Pricing Rules on the Item (``price_lines.erpnext_tiers``: for
everyone, valid today, for this company or for none), as the comparison with WooCommerce's quantity
discounts reads them. What a customer is charged must be what the rule means, so a rule is left out,
and counted for the note on the connection, when a Medusa step cannot say the same:

- it is in another currency than the price list;
- it gives a price or an amount off without naming the store's price list, because nothing then says
  whether its figure has the tax inside, as the store's prices do. A percentage needs no list;
- it counts another unit than the Item's own;
- it also asks for a coupon, a warehouse, an amount spent, a condition, or quantities added up over
  items or over time.

Where rules overlap, the one that starts at the higher quantity holds (from 10 and from 50, both
without an end: 50 pieces get the second). Two rules that start at the same quantity with different
prices leave out all of the Item's steps: a person has to say which one is right. A step that is
not below the price of one is left out, because Medusa would charge the lower price anyway.

An order keeps the price Medusa charged: the draft Sales Order ignores Pricing Rules.
"""

import math

import frappe
from frappe.utils import cint, flt

from cetech_commerce_bridge.amounts import in_currency
from cetech_commerce_bridge.woocommerce.price_lines import AMOUNT_OFF, PERCENT_OFF, erpnext_tiers

# Boxes of a Pricing Rule that ask for more than a quantity of this item.
MORE_THAN_A_QUANTITY = (
	"coupon_code_based",
	"warehouse",
	"min_amt",
	"max_amt",
	"condition",
	"mixed_conditions",
	"is_cumulative",
)


def quantity_steps(item, price, price_list, currency, company, customer_group=None):
	"""``(steps, left out)`` for an Item whose price of one is ``price``: each step as a Medusa price
	line, lowest quantity first, and how many Pricing Rules were left out. ``price_list``, ``currency`` and
	``company`` are the seller's: one item sold in two currencies is asked about once for each. With
	``customer_group``, that group's own rules instead of everyone's (trade prices, medusa/trade_prices.py)."""
	tiers = erpnext_tiers(item, customer_group=customer_group, price_list=price_list, company=company)
	if not tiers:
		return [], 0
	rules = {
		row.name: row
		for row in frappe.get_all(
			"Pricing Rule",
			filters={"name": ("in", [tier["rule"] for tier in tiers])},
			fields=["name", "for_price_list", *MORE_THAN_A_QUANTITY],
		)
	}
	units = _units(item, list(rules))
	stock_uom = frappe.db.get_value("Item", item, "stock_uom")
	usable, left_out = [], 0
	for tier in tiers:
		rule = rules[tier["rule"]]
		amount = _price_of_one(tier, price, currency)
		start = max(1, math.ceil(tier["from"]))
		end = math.floor(tier["to"]) if tier["to"] else None
		if (
			tier["currency"] != currency
			or (tier["kind"] != PERCENT_OFF and rule.for_price_list != price_list)
			or units[tier["rule"]] - {"", stock_uom}
			or any(_asks(rule.get(field)) for field in MORE_THAN_A_QUANTITY)
			or amount <= 0
			or amount >= in_currency(price, currency)
			or (end is not None and end < start)
		):
			left_out += 1
			continue
		usable.append(frappe._dict(start=start, end=end, amount=amount))
	by_start = {}
	for tier in usable:
		if by_start.setdefault(tier.start, tier).amount != tier.amount:
			return [], len(tiers)
	return _steps(usable, currency), left_out


def _steps(tiers, currency):
	"""Steps that never overlap: at each quantity, the tier that starts highest among those that hold it."""
	edges = sorted({tier.start for tier in tiers} | {tier.end + 1 for tier in tiers if tier.end is not None})
	steps = []
	for number, start in enumerate(edges):
		holding = [tier for tier in tiers if tier.start <= start and (tier.end is None or tier.end >= start)]
		if not holding:
			continue
		amount = max(holding, key=lambda tier: tier.start).amount
		end = edges[number + 1] - 1 if number + 1 < len(edges) else None
		if steps and steps[-1]["amount"] == amount and steps[-1]["max_quantity"] == start - 1:
			steps[-1]["max_quantity"] = end
			continue
		steps.append(
			{
				"currency_code": currency.lower(),
				"amount": amount,
				"min_quantity": start,
				"max_quantity": end,
			}
		)
	return steps


def _price_of_one(tier, price, currency):
	amount = tier["value"]
	if tier["kind"] == PERCENT_OFF:
		amount = flt(price) * (100 - tier["value"]) / 100
	elif tier["kind"] == AMOUNT_OFF:
		amount = flt(price) - tier["value"]
	return in_currency(amount, currency)


def _units(item, rules):
	"""``{rule: the units it counts this Item in}``; "" where the rule names none."""
	units = {rule: set() for rule in rules}
	for row in frappe.get_all(
		"Pricing Rule Item Code",
		filters={"parent": ("in", rules), "parenttype": "Pricing Rule", "item_code": item},
		fields=["parent", "uom"],
	):
		units[row.parent].add(row.uom or "")
	return units


def _asks(value):
	"""True for a ticked box, an amount or a text; ERPNext keeps an empty amount as nought."""
	if isinstance(value, str):
		return bool(value.strip())
	return bool(cint(value) or flt(value))
