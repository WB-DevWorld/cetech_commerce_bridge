# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The store's wholesale prices, quantity prices and price rules, listed beside ERPNext's for a person.

Read the store's price rules, on a Store Connection, fills `Bridge Store Price Line` for that store
again from scratch:

- B2BKing's published rules, from the shop's public list (`woocommerce/b2bking.py`): listed, never
  compared or written;
- B2BKing's group prices, group sale prices and tiered prices on each product, from the holding
  list of store products (Bring in products, or Compare with the store now, refreshes it): each
  group price beside the item's price in the group's price list; each tier beside ERPNext's Pricing
  Rules for the group's Customer Group;
- WoodMart's quantity discounts (`woocommerce/woodmart.py`), when the shop can show them.

It reads only. Nothing is written to the store or to ERPNext, and nothing is put on the send list.
What ERPNext holds comes from ERPNext alone: the store's figures never become an ERPNext price.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime, nowdate
from frappe.utils.nestedset import get_root_of

from cetech_commerce_bridge.markets import market_problem, store_values
from cetech_commerce_bridge.sending import MANAGER_ROLES
from cetech_commerce_bridge.woocommerce.client import CONNECTION

LINE = "Bridge Store Price Line"
PRODUCT = "Bridge Store Product"
AGREES = "Agrees"
DIFFERS = "Differs"
ONLY_AT_STORE = "Only at the Store"
ONLY_IN_ERPNEXT = "Only in ERPNext"
NOT_COMPARED = "Not Compared"
# What a quantity price is: a price, a percentage off, or an amount off the price.
PRICE = "Price"
PERCENT_OFF = "Percentage Off"
AMOUNT_OFF = "Amount Off"
READERS = MANAGER_ROLES | {"Sales Manager"}
# Whether WoodMart's quantity discounts were read, as B2BKing's lines say it (`woodmart_seen`).
WOODMART_READ = "read"
WOODMART_OFF = "switched off"
WOODMART_NOT_READ = "not read"
# A Pricing Rule's title is shortened to this on a line, so that its code beside it stays in the box.
RULE_TITLE_LENGTH = 60
# A text box (Small Text) is a column of 65,535 bytes: at most 16,383 characters of four bytes each.
SMALL_TEXT_LENGTH = 16000


@frappe.whitelist(methods=["POST"])
def read_price_rules(store):
	"""Read what the store holds about wholesale and quantity prices, and list it.

	Returns counts, and in ``note`` what was found and what could not be read, so that the page
	can say it where the person is (the staff guide's walk of 30 Nov 2026: an empty list, with the
	reason only on the connection).
	"""
	_check_reader()
	from cetech_commerce_bridge.woocommerce import b2bking, woodmart

	lines, notes = [], []
	found, note = b2bking.rule_lines(store)
	lines += found
	notes.append(note)
	# WoodMart is worked out first, and listed last as before. B2BKing's tiered prices for everyone
	# and WoodMart's rules are both set beside ERPNext's Pricing Rules for everyone on the item, and
	# each such Pricing Rule is listed once (the WoodMart reading of 5 Dec 2026, F2: one Pricing Rule
	# both "Agrees" and "the store has none"): one that B2BKing's tier starts beside is judged there,
	# and WoodMart's line leaves it out; every other one is on WoodMart's line, and B2BKing's tiers
	# leave it out. Both judge it when both have a quantity price starting at its quantity, and then
	# both lines say that the store has two set-ups there (`woodmart_seen`). B2BKing's lines also say
	# when WoodMart's discounts were not read, rather than "the store has none" (the review of
	# 5 Dec 2026, points 7 and 8).
	seen = woodmart_seen()
	woodmart_found, woodmart_note = woodmart.quantity_lines(store, seen=seen)
	found, note = b2bking.holding_list_lines(store, woodmart=seen)
	lines += found
	notes.append(note)
	lines += woodmart_found
	notes.append(woodmart_note)
	counts = replace_lines(store, lines)
	text = " ".join(part for part in notes if part)
	frappe.db.set_value(
		CONNECTION,
		store,
		{"last_price_lines_on": now_datetime(), "last_price_lines_note": text},
		update_modified=False,
	)
	frappe.db.commit()
	return {**counts, "note": text}


def woodmart_seen():
	"""What WoodMart's reading hands to B2BKing's lines in one reading of the store's price rules.

	- `state`: WoodMart's quantity discounts were read (`WOODMART_READ`), are switched off at the
	  store (`WOODMART_OFF`), or were not read (`WOODMART_NOT_READ`: no helper, no key, refused,
	  unreachable). B2BKing's lines say which, and never "the store has none" when they were not read.
	- `rules`: (Item, Pricing Rule) for each ERPNext Pricing Rule that WoodMart's lines show.
	- `starts`: {store number: (WoodMart rule, quantities its tiers start at)} for each product whose
	  rule in use has tiers: where a B2BKing price for everyone starts at one of them too, the store
	  has two set-ups at that quantity.
	"""
	return frappe._dict(state=WOODMART_NOT_READ, rules=set(), starts={})


def replace_lines(store, lines):
	"""The store's lines, as just read, in place of the last reading's. Returns counts by agreement."""
	frappe.db.delete(LINE, {"external_instance": store})
	now = now_datetime()
	counts = {"lines": 0}
	for line in lines:
		doc = frappe.get_doc({"doctype": LINE, "external_instance": store, "read_on": now, **line})
		doc.title = doc.title or doc.source
		within_lengths(doc)
		doc.insert(ignore_permissions=True)
		counts["lines"] += 1
		counts[line["agreement"]] = counts.get(line["agreement"], 0) + 1
	return counts


def within_lengths(doc):
	"""Each text box of a line cut to what its column holds, so that one long value cannot stop the
	whole reading (the review of 0.13.1: a Pricing Rule's title longer than about 98 characters made
	In ERPNext too long, and Read the price rules failed for the whole store).

	Cut after a whole word, ending in "…" (`shorten`): never in the middle of a word or a figure (the
	review of 5 Dec 2026, point 6: "price 1048.00" was cut to "price 10").
	"""
	for field in doc.meta.fields:
		if field.fieldtype == "Data":
			limit = cint(field.length) or frappe.db.VARCHAR_LEN
		elif field.fieldtype == "Small Text":
			limit = SMALL_TEXT_LENGTH
		else:
			continue
		value = doc.get(field.fieldname)
		if isinstance(value, str) and len(value) > limit:
			doc.set(field.fieldname, shorten(value, limit))
	return doc


# What ERPNext holds
# ------------------


def erpnext_tiers(item, customer_group=None, price_list=None, company=None, every_rule=False):
	"""ERPNext's quantity prices for an item, for everyone (or for one Customer Group), valid today.

	From selling Pricing Rules on the item itself (Apply On: Item Code), giving a price or a discount
	(not free items), with a From Quantity (Min Qty) above 1 or an Up to Quantity (Max Qty). A rule
	for a price list other than the store's is left out; so is one for a customer, a territory, or
	another group. A rule for "All Customer Groups" or "All Territories" (the top of ERPNext's tree)
	is for everyone, as ERPNext applies it (the review of 5 Dec 2026, point 9). With `company` (the
	store's: its orders are that company's), a rule for another company is left out, as ERPNext
	leaves it out of that company's orders. Each as {from, to, kind, value, rule, rule_title,
	currency}, in the item's own unit, lowest first. The currency is the Pricing Rule's own: ERPNext
	gives its price or amount in it. Rules in every currency come back; `in_currency` picks the
	store's. With `every_rule`, rules that ask for no quantity come too (`tiers_in_use` needs them).
	"""
	today = getdate(nowdate())
	values = {
		"item": item,
		"today": today,
		"group": customer_group or "",
		"price_list": price_list or "",
		"company": company or "",
		"all_groups": get_root_of("Customer Group") or "",
		"all_territories": get_root_of("Territory") or "",
	}
	who = (
		"rule.applicable_for = 'Customer Group' and rule.customer_group = %(group)s"
		if customer_group
		else """(ifnull(rule.applicable_for, '') = ''
			or (rule.applicable_for = 'Customer Group' and rule.customer_group = %(all_groups)s)
			or (rule.applicable_for = 'Territory' and rule.territory = %(all_territories)s))"""
	)
	whose = "and ifnull(rule.company, '') in ('', %(company)s)" if company else ""
	quantities_only = "" if every_rule else "and (ifnull(rule.min_qty, 0) > 1 or ifnull(rule.max_qty, 0) > 0)"
	rows = frappe.db.sql(
		f"""select rule.name, rule.title, rule.min_qty, rule.max_qty, rule.rate_or_discount, rule.rate,
			rule.discount_percentage, rule.discount_amount, rule.currency, rule.priority, code.uom,
			rule.apply_multiple_pricing_rules, rule.coupon_code_based, rule.warehouse, rule.min_amt,
			rule.max_amt, rule.`condition`, rule.mixed_conditions, rule.is_cumulative
		from `tabPricing Rule` rule
		join `tabPricing Rule Item Code` code on code.parent = rule.name and code.parenttype = 'Pricing Rule'
		where code.item_code = %(item)s and rule.selling = 1 and rule.disable = 0
			and rule.apply_on = 'Item Code' and ifnull(rule.price_or_product_discount, 'Price') = 'Price'
			and {who} {whose}
			and (ifnull(rule.for_price_list, '') = '' or rule.for_price_list = %(price_list)s)
			and (rule.valid_from is null or rule.valid_from <= %(today)s)
			and (rule.valid_upto is null or rule.valid_upto >= %(today)s)
			{quantities_only}
		order by rule.min_qty asc, rule.name asc""",
		values,
		as_dict=True,
	)
	tiers = []
	for row in rows:
		kind, value = {
			"Rate": (PRICE, row.rate),
			"Discount Percentage": (PERCENT_OFF, row.discount_percentage),
			"Discount Amount": (AMOUNT_OFF, row.discount_amount),
		}.get(row.rate_or_discount, (None, None))
		if kind is None:
			continue
		tiers.append(
			{
				"from": flt(row.min_qty) or 1,
				"to": flt(row.max_qty),
				"kind": kind,
				"value": flt(value),
				"rule": row.name,
				"rule_title": row.title,
				"currency": row.currency,
				"unit": row.uom or None,
				"priority": cint(row.priority),
				"with_others": cint(row.apply_multiple_pricing_rules),
				"asks_more": any(_asks(row.get(field)) for field in MORE_THAN_A_QUANTITY),
			}
		)
	return tiers


# Boxes of a Pricing Rule that ask for more than a quantity of the item.
MORE_THAN_A_QUANTITY = (
	"coupon_code_based",
	"warehouse",
	"min_amt",
	"max_amt",
	"condition",
	"mixed_conditions",
	"is_cumulative",
)


def _asks(value):
	return bool(value.strip()) if isinstance(value, str) else bool(flt(value))


def tiers_in_use(item, customer_group=None, price_list=None, company=None):
	"""(ERPNext's quantity prices for an item as ERPNext uses them, those it never uses).

	As `erpnext_tiers`, counted for one piece, lowest first, and:

	- a rule set for another unit (a Box) counts its quantities and its price or amount in that unit, as
	  ERPNext does: "from 2 Box, 90.00" on a Box of 100 is from 200 pieces, 0.90 each;
	- a rule that begins right after another ends, at the same price, only lets that price go on
	  (``bulk_prices.py``): the two are one tier, under the first one's name;
	- where a rule with a higher priority always applies too, ERPNext never uses the lower one. It is not
	  a tier, but comes back in the second list with the rule that is used in its place (`instead`).
	"""
	every = [
		_per_piece(item, tier)
		for tier in erpnext_tiers(item, customer_group, price_list, company, every_rule=True)
	]
	used, unused = [], []
	for tier in every:
		if not tier["asks_a_quantity"]:
			continue
		instead = next((other for other in every if _always_before(other, tier)), None)
		if instead:
			unused.append({**tier, "instead": instead})
		else:
			used.append(tier)
	return _joined(sorted(used, key=lambda tier: tier["from"])), unused


def _joined(tiers):
	"""Tiers, lowest first, with those that only let the one before go on taken into it."""
	joined = []
	for tier in tiers:
		before = joined[-1] if joined else None
		if (
			before
			and before["to"]
			and 0 < tier["from"] - before["to"] <= 1
			and all(before[key] == tier[key] for key in ("kind", "value", "currency", "asks_more"))
		):
			joined[-1] = {**before, "to": tier["to"]}
		else:
			joined.append(tier)
	return joined


def _per_piece(item, tier):
	tier = {**tier, "asks_a_quantity": tier["from"] > 1 or tier["to"] > 0}
	if not tier["unit"] or tier["unit"] == frappe.get_cached_value("Item", item, "stock_uom"):
		return {**tier, "unit": None}
	from erpnext.stock.get_item_details import get_conversion_factor

	pieces = flt(get_conversion_factor(item, tier["unit"]).get("conversion_factor")) or 1
	return {
		**tier,
		"pieces": pieces,
		"from": tier["from"] * pieces,
		"to": tier["to"] * pieces,
		"value": tier["value"] if tier["kind"] == PERCENT_OFF else tier["value"] / pieces,
	}


def _always_before(other, tier):
	"""Whether ERPNext uses `other` at every quantity of `tier`, because its priority is higher."""
	return (
		other["priority"] > tier["priority"]
		and other["currency"] == tier["currency"]
		and not other["asks_more"]
		and not (other["with_others"] and tier["with_others"])
		and other["unit"] in (None, tier["unit"])
		and other["from"] <= tier["from"]
		and (not other["to"] or (tier["to"] and tier["to"] <= other["to"]))
	)


def not_used_words(tier):
	"""A quantity price that ERPNext never uses, and which Pricing Rule it uses in its place."""
	return _("ERPNext does not use {0}: {1} has a higher priority.").format(
		rule_words(tier), rule_words(tier["instead"])
	)


def store_currency(store):
	"""The currency the store's prices are in, as the store itself reports it, or None when it is not
	known yet: its main currency, else the one the last connection test read.

	Not its market's: a store whose main currency is not its market's is not compared at all
	(`market_stop`), and its figures are named in the currency the store itself reports (the review
	of 5 Dec 2026, point 2: a USD shop on a GHS market was compared as GHS).
	"""
	known = store_values(store, ("store_main_currency", "store_currency"), as_dict=True) or frappe._dict()
	return known.store_main_currency or known.store_currency or None


def store_company(store):
	"""The company whose orders the store's become (its market's when it has one), or None."""
	return store_values(store, "order_company") or None


def market_stop(store):
	"""Why nothing of a store with a market is compared now, in words, or None.

	The rest of the store app stops for a person when a market's settings do not agree with the store
	(`markets.market_problem`), and so does the comparison (the review of 5 Dec 2026, point 2).
	"""
	problem = market_problem(store)
	if not problem:
		return None
	words = _("Not compared. {0}").format(problem)
	connection = frappe.db.get_value(CONNECTION, store, ["market", "store_main_currency"], as_dict=True)
	theirs = frappe.db.get_value("Bridge Market", connection.market, "currency") if connection else None
	if connection and connection.store_main_currency and theirs and theirs != connection.store_main_currency:
		words += " " + _wrong_store_currency()
	return words


def in_currency(tiers, currency):
	"""ERPNext's tiers split by currency: (those in the store's `currency`, those in another).

	A Pricing Rule in another currency is for another market: it is neither set beside the store's
	figures nor stops their comparison (the review of 5 Dec 2026, point 4). ERPNext itself prefers
	rules in an order's currency and applies a Rate only in its own. While the store's currency is not
	known, every tier is kept, and `currency_problem` says why none is compared.
	"""
	if not currency:
		return list(tiers), []
	return (
		[tier for tier in tiers if tier.get("currency") == currency],
		[tier for tier in tiers if tier.get("currency") != currency],
	)


def other_currency_words(tier, others, currency):
	"""For a store tier that nothing in ERPNext starts beside in the store's currency: ERPNext's Pricing
	Rules in another currency that start at its quantity, in words, or None.

	Said only there (the review of 5 Dec 2026, point 4): a rule for another market is no concern of
	this store, unless it is the store's own currency that is wrong.
	"""
	there = [twin for twin in others if abs(twin["from"] - tier["from"]) < 0.0001]
	if not there:
		return None
	said = (
		_(
			"ERPNext's quantity price from {1} ({0}) is in {2}, not in the store's {3}, so it is taken to be for another market and is not set beside the store's quantity price."
		)
		if len(there) == 1
		else _(
			"ERPNext's quantity prices from {1} ({0}) are in {2}, not in the store's {3}, so they are taken to be for other markets and are not set beside the store's quantity price."
		)
	)
	return " ".join(
		[
			said.format(
				"; ".join(rule_words(twin) for twin in there),
				number(tier["from"]),
				", ".join(sorted({str(twin.get("currency")) for twin in there})),
				currency,
			),
			_wrong_store_currency(),
		]
	)


def _wrong_store_currency():
	return _(
		"If it is the store's own currency that is wrong, whoever looks after the shop puts it right there; then a PIM Manager or System Manager presses Test the connection on the Store Connection."
	)


def two_set_ups(starts, both):
	"""Where WoodMart's quantity discount and B2BKing's price for everyone on one product start at the
	same quantity: the store has two set-ups there, and what the cart charges is not known. Said on
	both lines (the review of 5 Dec 2026, point 8; Frank's questions 33 and 34: which one ERPNext
	should match is his, and a test order at the store has not been made).

	`starts` are the quantities; `both` names the two set-ups.
	"""
	shown = [number(start) for start in starts]
	where = (
		_("at quantity {0}").format(shown[0])
		if len(shown) == 1
		else _("at quantities {0}").format(", ".join(shown))
	)
	return _(
		"The store has two set-ups {0} on this product: {1}. What the cart charges when both apply has not been tried, so neither line says what a customer pays there."
	).format(where, both)


def same_starts(tiers, others):
	"""The quantities at which a tier of `tiers` and one of `others` both start, lowest first."""
	return sorted(
		{
			tier["from"]
			for tier in tiers
			if any(abs(other["from"] - tier["from"]) < 0.0001 for other in others)
		}
	)


def line_agreement(found):
	"""One line's agreement from its tiers' (`compare_tiers`): Agrees when every tier agrees; Differs
	when anything is known to differ, a tier on one side only included; else Not Compared."""
	found = list(found)
	if all(agreement == AGREES for agreement in found):
		return AGREES
	if any(agreement not in (AGREES, NOT_COMPARED) for agreement in found):
		return DIFFERS
	return NOT_COMPARED


def set_beside(store_tiers, erp_tiers):
	"""The ERPNext Pricing Rules that `compare_tiers` sets beside one of the store's tiers."""
	return {twin["rule"] for tier, twin, _found in compare_tiers(store_tiers, erp_tiers) if tier and twin}


def currency_problem(currency, sides, remedy=None):
	"""Why the store's figures and ERPNext's are not compared, in words, or None when they can be.

	`sides` holds (currency, words) for each ERPNext figure set beside the store's: a Pricing Rule
	(`rule_side`) or a price list (`list_side`). Only figures in the store's currency (`store_currency`)
	are compared, for WoodMart's lines and B2BKing's alike: the store app converts nothing (the WoodMart
	reading of 5 Dec 2026, F1: 2.00 off in USD was "the same" as 2.00 off in GHS). `remedy` says who
	puts ERPNext's side right; the store's own currency may be the mistake, so comparing by hand is
	never offered (the review of 5 Dec 2026, point 11).
	"""
	if not currency:
		return _(
			"Not compared: the store app does not know yet which currency the store's prices are in. A PIM Manager or System Manager presses Test the connection on the Store Connection, then reads the store's price rules again."
		)
	others = [(theirs, words) for theirs, words in sides if theirs != currency]
	if not others:
		return None
	words = [
		_(
			"Not compared: the store's prices are in {0}, ERPNext's in {1} ({2}). The store app converts nothing between currencies."
		).format(
			currency,
			", ".join(sorted({str(theirs) for theirs, _words in others})),
			"; ".join(words for _theirs, words in others),
		)
	]
	if remedy:
		words.append(remedy)
	words.append(_wrong_store_currency())
	return " ".join(words)


def rule_side(tier):
	"""An ERPNext tier as `currency_problem` takes it: its Pricing Rule's currency, and the rule."""
	return tier.get("currency"), rule_words(tier)


def list_side(price_list):
	"""A price list as `currency_problem` takes it: its currency, and its name."""
	return list_currency(price_list), _("price list {0}").format(price_list)


def list_currency(price_list):
	return frappe.db.get_value("Price List", price_list, "currency") if price_list else None


def money_in(value, currency=None):
	"""An amount as the lines show it: "8.50 GHS", or "8.50" while the currency is not known."""
	return f"{money(value)} {currency}" if currency else money(value)


def store_list_problem(store, store_list, currency):
	"""Why ERPNext's prices in the Price List for the Store's Prices cannot be set beside the store's,
	or None. It says where a System Manager chooses the list: on the store's market when it has one
	(`markets.store_values` takes the market's), else on the Store Connection.
	"""
	market = frappe.db.get_value(CONNECTION, store, "market")
	if not store_list:
		if market:
			return _(
				"The market {0} has no Price List for the Store's Prices; a System Manager chooses one there."
			).format(market)
		return _(
			"The Store Connection has no Price List for the Store's Prices; a System Manager chooses one there."
		)
	theirs = list_currency(store_list)
	if currency and theirs != currency:
		where = _("the market {0}").format(market) if market else _("the Store Connection")
		return _(
			"The Price List for the Store's Prices, {0}, is in {1}, not in the store's {2}; a System Manager chooses one in {2} on {3}."
		).format(store_list, theirs, currency, where)
	return None


def no_item_price(price_list):
	"""ERPNext has no price for the item in `price_list`: what is missing, who adds it, what comes next.

	The WoodMart reading of 5 Dec 2026: the line said what was missing, not who puts it right.
	"""
	return _(
		"ERPNext has no price for the item in {0}. Someone with ERPNext's Sales Master Manager role adds it there (Selling, Item Price), then a PIM Manager or System Manager reads the store's price rules again."
	).format(price_list)


def no_store_price():
	"""The store product has no price in the holding list: where its price comes from, and who fetches it."""
	return _(
		"The store product has no price in the list of store products brought in. Its price comes from the store with Bring in products: a PIM Manager or System Manager presses it on the Store Connection, then reads the store's price rules again."
	)


def in_store_units(tiers, pack):
	"""ERPNext's tiers counted as the store counts: in packs, with prices and amounts per pack."""
	pack = flt(pack) or 1
	if pack == 1:
		return tiers
	converted = []
	for tier in tiers:
		converted.append(
			{
				**tier,
				"from": tier["from"] / pack,
				"to": tier["to"] / pack if tier["to"] else 0,
				"value": tier["value"] if tier["kind"] == PERCENT_OFF else tier["value"] * pack,
			}
		)
	return converted


def price_after(base, kind, value):
	"""The price of one at a tier, from the price before it. None when the base is not known."""
	if kind == PRICE:
		return flt(value)
	if base is None:
		return None
	if kind == PERCENT_OFF:
		return flt(base) - flt(base) * flt(value) / 100
	if kind == AMOUNT_OFF:
		return flt(base) - flt(value)
	return None


def describe(kind, value, currency=None, each=False):
	"""A quantity price in words: "price 9.70", "3% off", "2.00 off".

	With a currency, a price or an amount names it ("price 9.70 GHS", "2.00 USD off"); a percentage
	has none. With `each`, an amount off says that it comes off the price of one ("2.00 off each").
	"""
	figure = f"{money(value)} {currency}" if currency else money(value)
	if kind == PRICE:
		return _("price {0}").format(figure)
	if kind == PERCENT_OFF:
		return _("{0}% off").format(number(value))
	if kind == AMOUNT_OFF:
		return _("{0} off each").format(figure) if each else _("{0} off").format(figure)
	return str(value)


def rule_words(tier):
	"""ERPNext's Pricing Rule of a tier, by its title, with its code beside it to find it by.

	The re-run of 4 Dec 2026 read "Pricing Rule PRLE-0001", a code only.
	"""
	title = (tier.get("rule_title") or "").strip()
	words = (
		_('Pricing Rule "{0}", {1}').format(shorten(title, RULE_TITLE_LENGTH), tier["rule"])
		if title and title != tier["rule"]
		else _("Pricing Rule {0}").format(tier["rule"])
	)
	if tier.get("unit") and tier.get("pieces"):
		# Its own figures are for that unit: the line shows them for one.
		words = _("{0}, set for a {1} of {2}").format(words, tier["unit"], number(tier["pieces"]))
	return words


def shorten(text, length):
	"""`text` in at most `length` characters, ending in "…" where it was cut.

	Cut after the last whole word that fits, so that no word or figure is cut in two (the review of
	5 Dec 2026, point 6). Only a text with no space in the room at all is cut inside its first word.
	"""
	text = text or ""
	if len(text) <= length:
		return text
	room = text[: length - 1]
	if not text[length - 1].isspace():
		# The last word in the room runs on past it: leave it out, back to the space before it.
		space = max(room.rfind(" "), room.rfind("\n"))
		if space > 0:
			room = room[:space]
	return room.rstrip(" ;,:\n") + "…"


def join_within(parts, length, separator="; "):
	"""`parts` joined, each kept whole: as many as fit in `length` characters, then "…" for the rest.

	For At the Store and In ERPNext, cut between whole tiers (the review of 5 Dec 2026, point 6).
	"""
	text = separator.join(parts)
	if len(text) <= length:
		return text
	kept = []
	for part in parts:
		if len(separator.join([*kept, part])) + len(separator) + 1 > length:
			break
		kept.append(part)
	if not kept:
		return shorten(parts[0], length)
	return separator.join(kept) + separator + "…"


def lines_within(parts, rules=(), item=None, length=SMALL_TEXT_LENGTH):
	"""`parts` one to a line, each kept whole, in at most `length` characters.

	When they do not all fit, the last ones are left out, and a last line says how many of ERPNext's
	Pricing Rules that leaves unnamed and where to see them all (the review of 5 Dec 2026, point 6).
	`rules` gives, for each part, the Pricing Rule it names, or None.
	"""
	text = "\n".join(parts)
	if len(text) <= length:
		return text
	rules = [*rules, *([None] * (len(parts) - len(rules)))]
	for kept in range(len(parts) - 1, -1, -1):
		named = {rule for rule in rules[:kept] if rule}
		left = len({rule for rule in rules[kept:] if rule} - named)
		note = _more_rules(left, item)
		text = "\n".join([*parts[:kept], note])
		if len(text) <= length:
			return text
	return shorten(note, length)


def _more_rules(count, item):
	where = _(
		"All of them are in ERPNext under Selling, Pricing Rule, with a filter on the item {0}."
	).format(item or "")
	if count == 1:
		return _("1 more of ERPNext's Pricing Rules is left out here, for lack of room.") + " " + where
	if count:
		return (
			_("{0} more of ERPNext's Pricing Rules are left out here, for lack of room.").format(count)
			+ " "
			+ where
		)
	return _("The rest of what was found is left out here, for lack of room.")


def item_words(item):
	"""An ERPNext Item as staff read it: its name, with its code beside it to find it by.

	The re-run of 4 Dec 2026 read "Quantity prices: SHEET-ROPE", a code only.
	"""
	if not item:
		return ""
	name = (frappe.get_cached_value("Item", item, "item_name") or "").strip()
	return _("{0} ({1})").format(name, item) if name and name != item else item


def quantities(start, end):
	if end:
		return _("from {0} to {1}").format(number(start), number(end))
	return _("from {0}").format(number(start))


def compare_tiers(store_tiers, erp_tiers, store_base=None, erp_base=None):
	"""Each store tier beside ERPNext's tier that starts at the same quantity, and what is left over.

	Yields (store tier or None, ERPNext tier or None, agreement). Two tiers agree when they start
	and end at the same quantities and give the same price of one: the same kind and figure, or,
	when both prices before the tier are known, the same price after it. They differ when something
	is known to differ. Over the same quantities, where the price of one cannot be worked out on one
	side, they are not compared: they may well agree (the review of 5 Dec 2026, point 3).
	"""
	left = list(erp_tiers)
	for tier in store_tiers:
		twin = next((other for other in left if abs(other["from"] - tier["from"]) < 0.0001), None)
		if twin is None:
			yield tier, None, ONLY_AT_STORE
			continue
		left.remove(twin)
		quantities_differ, price_differs = differences(tier, twin, store_base, erp_base)
		if quantities_differ or price_differs:
			yield tier, twin, DIFFERS
		else:
			yield tier, twin, AGREES if price_differs is False else NOT_COMPARED
	for twin in left:
		yield None, twin, ONLY_IN_ERPNEXT


def differences(tier, twin, store_base=None, erp_base=None):
	"""What differs between a store tier and ERPNext's tier that starts at the same quantity.

	Returns (whether they end at different quantities, whether the price of one differs). The price
	of one is the same when the kind and figure are, or when both prices after the tier are known and
	equal; it is None when it cannot be said: an amount or a percentage off a price that is not known.
	A store tier that runs to where the next one starts (B2BKing's) ends as ERPNext's with no end does.
	"""
	same_range = abs(flt(twin["to"]) - flt(tier["to"])) < 0.0001 or bool(
		tier.get("implied_to") and not flt(twin["to"])
	)
	if twin["kind"] == tier["kind"] and abs(twin["value"] - tier["value"]) < 0.005:
		return not same_range, False
	store_price = price_after(store_base, tier["kind"], tier["value"])
	erp_price = price_after(erp_base, twin["kind"], twin["value"])
	if store_price is None or erp_price is None:
		return not same_range, None
	return not same_range, abs(store_price - erp_price) >= 0.005


def tier_line(source, tier, twin, agreement, currency=None, **values):
	"""One line for a tier at the store and its ERPNext twin.

	Money names its currency: the store's (`currency`, when known) and the Pricing Rule's own.
	"""
	shown = tier or twin
	return {
		"source": source,
		"agreement": agreement,
		"from_quantity": shown["from"],
		"to_quantity": shown["to"] or 0,
		"store_value": describe(tier["kind"], tier["value"], currency) if tier else "",
		"erpnext_value": (
			describe(twin["kind"], twin["value"], twin.get("currency")) + " (" + rule_words(twin) + ")"
			if twin
			else ""
		),
		**values,
	}


def holding_rows(store, mark):
	"""(store number, kind, holding record) of the store's products and choices whose record holds `mark`."""
	for row in frappe.get_all(
		PRODUCT,
		filters={"external_instance": store, "gone_from_store": 0, "store_record": ("like", f"%{mark}%")},
		fields=["store_id", "kind", "store_record", "regular_price", "sale_price"],
		order_by="store_id asc",
	):
		try:
			record = json.loads(row.store_record or "{}")
		except ValueError:
			continue
		yield row.store_id, row.kind, record, row


def items_by_number(store):
	"""{store number: (ERPNext Item, pack size)} for the products and choices the store has."""
	from cetech_commerce_bridge.woocommerce.stock import store_records

	found = {}
	for record in store_records(store):
		if record["item"]:
			found[record["path"].rsplit("/", 1)[-1]] = (record["item"], record["pack"])
	return found


def money(value):
	return f"{flt(value):.2f}"


def number(value):
	value = flt(value)
	return str(cint(value)) if value == int(value) else f"{value:g}"


def _check_reader():
	user = frappe.session.user
	if user != "Administrator" and not (READERS & set(frappe.get_roles(user))):
		frappe.throw(
			_("Your login may not do this. Ask a PIM Manager or a Sales Manager."), frappe.PermissionError
		)
