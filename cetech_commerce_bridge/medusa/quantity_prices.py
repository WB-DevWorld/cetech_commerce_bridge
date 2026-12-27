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

An open rule holds again where a later one ends: with "from 6" without an end and "13 to 30", the
price from 6 is charged again from 31 pieces, so 31 cost more each than 30. That is what the rules
mean, in ERPNext as in the store, and it is sent as it is; the note on the connection counts each
such item (``dearer_for_more``), so that a person gives the earlier rule its last quantity.

An order keeps the price Medusa charged: the draft Sales Order ignores Pricing Rules.

**Where wholesale begins** (PIM D80; the box **Say Where Wholesale Begins** on the Store Connection,
off). The owner's rule: above the last bulk price a customer may still buy, at the price of that
last step, and the shop says that wholesale prices begin there. Medusa does otherwise by itself: a
step that ends at 30 leaves 31 pieces at the price of one. So with the box ticked, when the last
step of an Item has an end in ERPNext (21 to 30), that step is sent without its end, and the variant
carries ``metadata.cetech_wholesale_from``: the end plus one (31), a whole number of pieces. A
pack's steps follow, as they follow every step, and a pack carries the same number, in pieces: the
shop multiplies the packs in the basket by ``cetech_units_in_pack``. Nothing changes for an Item
whose last step has no end, and nothing where the item is sold in two currencies whose last steps
end at different quantities, because one number cannot be true of both.
"""

import math

import frappe
from frappe.utils import cint, flt

from cetech_commerce_bridge.amounts import in_currency
from cetech_commerce_bridge.woocommerce.price_lines import (
	AMOUNT_OFF,
	MORE_THAN_A_QUANTITY,
	PERCENT_OFF,
	erpnext_tiers,
)

CONNECTION = "Bridge Store Connection"
WHOLESALE_SWITCH = "say_wholesale_from"
# The variant's metadata field: the number of pieces from which wholesale prices begin.
WHOLESALE_FROM = "cetech_wholesale_from"


def says_wholesale(store):
	return bool(cint(frappe.db.get_value(CONNECTION, store, WHOLESALE_SWITCH)))


def last_step_runs_on(steps):
	"""``(steps, where wholesale begins)`` for one variant with Say Where Wholesale Begins ticked.

	``steps``: its quantity steps in every currency, as ``quantity_steps`` and ``sellers.steps_of_all``
	give them. Where the last step of each currency ends at the same quantity, the steps come back
	with those last ones running on, and that quantity plus one. Otherwise the steps as they were, and None."""
	last = {}
	for step in steps:
		held = last.get(step["currency_code"])
		if held is None or step["min_quantity"] > held["min_quantity"]:
			last[step["currency_code"]] = step
	ends = {step["max_quantity"] for step in last.values()}
	if len(ends) != 1 or None in ends:
		return steps, None
	return [
		{**step, "max_quantity": None} if step is last[step["currency_code"]] else step for step in steps
	], cint(ends.pop()) + 1


def dearer_for_more(steps):
	"""True where a step asks more for each piece than the step before it in its currency: an open rule
	that holds again after a later one has ended. Then no last bulk price ends either, so nothing says
	where wholesale begins. Asked of the steps as ERPNext's rules give them."""
	before = {}
	for step in sorted(steps, key=lambda step: step["min_quantity"]):
		earlier = before.get(step["currency_code"])
		if earlier is not None and step["amount"] > earlier["amount"]:
			return True
		before[step["currency_code"]] = step
	return False


def quantity_steps(item, price, price_list, currency, company, customer_group=None):
	"""``(steps, left out)`` for an Item whose price of one is ``price``: each step as a Medusa price
	line, lowest quantity first, and how many Pricing Rules were left out. ``price_list``, ``currency`` and
	``company`` are the seller's: one item sold in two currencies is asked about once for each. With
	``customer_group``, that group's own rules instead of everyone's (trade prices, medusa/trade_prices.py)."""
	usable, left_out = _usable(item, price, price_list, currency, company, customer_group)
	by_start = {}
	for tier in usable:
		if by_start.setdefault(tier.start, tier).amount != tier.amount:
			return [], left_out + len(usable)
	return _steps(usable, currency), left_out


def goes_on_from(item, price, price_list, currency, company):
	"""The quantity from which the last bulk price goes on, or None (PIM D80; ``bulk_prices.py``).

	A rule without an end that begins right after one that ends, at the same price, has one meaning:
	more may be bought at this price, and wholesale begins there. The steps hold the two as one."""
	usable, _left_out = _usable(item, price, price_list, currency, company)
	last = max(usable, key=lambda tier: tier.start, default=None)
	if not last or last.end is not None:
		return None
	return (
		last.start
		if any(tier.end == last.start - 1 and tier.amount == last.amount for tier in usable)
		else None
	)


def _usable(item, price, price_list, currency, company, customer_group=None):
	"""``(tiers, left out)``: the rules that a price step can say, each with its first and last quantity
	and the price of one, and how many cannot be said."""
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
	return usable, left_out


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
