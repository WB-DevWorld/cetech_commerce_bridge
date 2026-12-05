# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""WoodMart's quantity discounts ("Dynamic Discounts"): read and compared with ERPNext. Never written.

Found in WoodMart 8.6.8's code on the staging shop (28 Nov 2026; `docs/QUANTITY_PRICES.md` says
where): each rule is a post of the kind ``wd_woo_discounts``, published or draft, with five fields
kept by the theme's own settings boxes: ``_woodmart_rule_type`` (only "bulk"), ``discount_rules``
(the tiers: from, to, percentage or amount off), ``discount_condition`` (which products: all, a
product, a category, a tag, a brand, a kind of product...), ``woodmart_discount_priority`` and
``discount_quantities`` (how the cart's quantities are counted). In the cart, the first published
rule by priority whose condition fits the product lowers its price; the order keeps that price.

The store's key cannot read them, and nothing can write them from outside: the post kind is shown
in WordPress's public list, but none of its fields is, and WooCommerce's key is not accepted there.
So the store app reads them only through the small helper kept in this repository,
`shop_helpers/cetech-quantity-discounts-read.php` (`wc/v3/cetech/quantity-discounts`, 100 rules a
page), once Frank has had it put on a shop. Until then the reading says so and reads nothing.

For each product the store has, the rule that would apply to it is worked out as WoodMart does,
and its tiers are set beside ERPNext's selling Pricing Rules on the item (`price_lines.erpnext_tiers`).
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.woocommerce import price_lines
from cetech_commerce_bridge.woocommerce.b2bking import everyone_tiers
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	NoKey,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
	refusal_words,
	why_unreachable,
)
from cetech_commerce_bridge.woocommerce.price_lines import (
	AGREES,
	AMOUNT_OFF,
	DIFFERS,
	NOT_COMPARED,
	ONLY_AT_STORE,
	ONLY_IN_ERPNEXT,
	PERCENT_OFF,
	PRICE,
)
from cetech_commerce_bridge.woocommerce.prices import store_price

HELPER_PATH = "cetech/quantity-discounts"
# The helper gives up to 100 rules a page. 100 pages is far beyond any shop's list of discounts.
PAGE_SIZE = 100
MAX_PAGES = 100
SOURCE = "WoodMart Quantity Discount"
# WoodMart's own order of conditions: a product's own rule first, then its terms, then "all".
CONDITION_PRIORITY = {
	"all": 10,
	"product_cat_children": 20,
	"product_type": 30,
	"product_cat": 30,
	"product_tag": 30,
	"product_brand": 30,
	"product_attr_term": 30,
	"product_shipping_class": 30,
	"product": 40,
}
TERM_CONDITIONS = ("product_cat", "product_tag", "product_brand", "product_shipping_class")
UNKNOWN = "unknown"


def counting_words(counting):
	"""How WoodMart counts the cart's quantities for a rule, in words, when it is not item by item."""
	if counting == "individual_product":
		return _("the quantities of all choices of one product in the cart are added up")
	if counting == "cart_items":
		return _("the quantities of every item under this rule in the cart are added up")
	return None


def quantity_lines(store, client=None, shown=None):
	"""WoodMart's quantity discounts beside ERPNext's, for each product the store has. Reads only.

	`shown`, when given, gets (Item, Pricing Rule) for each ERPNext Pricing Rule that WoodMart's lines
	show, so that B2BKing's tiers for everyone do not list it again as only in ERPNext.
	"""
	client = client or ReadOnlyClient(store)
	try:
		enabled, rules = read_rules(client)
	except StoreUnreachable as exc:
		return [], _(
			"WoodMart's quantity discounts were not read, because the store could not be reached: {0}. Check the address on the store's External Instance, and that the store is up."
		).format(why_unreachable(exc))
	except NoKey:
		# Said without "nothing was asked of the store": B2BKing's public list, read just before in
		# the same reading, needs no key and may have reached the store, or found it unreachable (the
		# re-run of 4 Dec 2026, W.26 and Q.1, read the two as one contradiction).
		return [], _(
			"WoodMart's quantity discounts were not read: reading them needs the store's key, and none has been entered on this store's connection yet. A System Manager enters the store's key under The Store's Key on the Store Connection and saves, then presses Test the connection."
		)
	except StoreRefused as exc:
		if exc.status == 404:
			return [], _(
				"WoodMart's quantity discounts: the shop does not show them to the store app yet. That needs a small addition to the shop, which only the owner can approve. Nothing was read."
			)
		return [], _("WoodMart's quantity discounts were not read. {0}").format(
			refusal_words(exc, _("The store did not let this connection's key read the quantity discounts."))
		)
	currency = price_lines.store_currency(store)
	lines = [_draft_line(rule, currency) for rule in rules if rule["status"] != "publish"]
	in_use = sorted(
		(rule for rule in rules if rule["status"] == "publish"), key=lambda rule: -rule["priority"]
	)
	if enabled is False:
		return lines, _(
			"WoodMart's quantity discounts are switched off at the store, so none of its rules is in use. Nothing was compared."
		)
	lines += product_lines(store, in_use, shown)
	rules_text = (
		_("1 rule in use at the store")
		if len(in_use) == 1
		else _("{0} rules in use at the store").format(len(in_use))
	)
	lines_text = _("1 line") if len(lines) == 1 else _("{0} lines").format(len(lines))
	return lines, _("WoodMart's quantity discounts: {0}; {1}.").format(rules_text, lines_text)


def read_rules(client):
	"""Whether WoodMart's discounts are on at the store, and every rule the helper gives, page by page.

	Reads only. Raises StoreUnreachable or StoreRefused as the client does.
	"""
	enabled, rows = None, []
	for page in range(1, MAX_PAGES + 1):
		answer = client.get(HELPER_PATH, {"per_page": PAGE_SIZE, "page": page})
		data = answer.data if isinstance(answer.data, dict) else {}
		if page == 1:
			enabled = data.get("enabled")
		found = data.get("rules")
		found = found if isinstance(found, list) else []
		rows += found
		if len(found) < PAGE_SIZE or not answer.pages or page >= answer.pages:
			break
	return enabled, [rule for rule in (parse_rule(row) for row in rows) if rule]


def parse_rule(row):
	"""One rule as the helper gives it (WoodMart's own fields), in the store app's terms. None if empty."""
	if not isinstance(row, dict) or not cint(row.get("id")):
		return None
	stored = row.get("discount_rules")
	stored = list(stored.values()) if isinstance(stored, dict) else list(stored or [])
	tiers = []
	for index, tier in enumerate(stored):
		if not isinstance(tier, dict):
			continue
		kind = PERCENT_OFF if tier.get("_woodmart_discount_type") == "percentage" else AMOUNT_OFF
		value = flt(
			tier.get("_woodmart_discount_percentage_value")
			if kind == PERCENT_OFF
			else tier.get("_woodmart_discount_amount_value")
		)
		start, end = (
			flt(tier.get("_woodmart_discount_rules_from")),
			flt(tier.get("_woodmart_discount_rules_to")),
		)
		last = index == len(stored) - 1
		if not end and not last:
			# WoodMart lets only the last tier run without an upper limit; this one never applies.
			continue
		if value > 0:
			tiers.append({"from": start or 1, "to": end, "kind": kind, "value": value})
	conditions = row.get("discount_condition")
	conditions = list(conditions.values()) if isinstance(conditions, dict) else list(conditions or [])
	return {
		"id": cint(row["id"]),
		"title": str(row.get("title") or "").strip(),
		"status": str(row.get("status") or ""),
		"priority": cint(row.get("woodmart_discount_priority") or 1),
		"counting": str(row.get("discount_quantities") or "individual_variation"),
		"tiers": tiers,
		"conditions": [condition for condition in conditions if isinstance(condition, dict)],
	}


def rule_for(product, rules):
	"""The first rule (by priority) whose condition fits the product, UNKNOWN, or None. As WoodMart does."""
	for rule in rules:
		fits = fits_condition(product, rule["conditions"])
		if fits is UNKNOWN:
			return UNKNOWN, rule
		if fits:
			return rule, None
	return None, None


def fits_condition(product, conditions):
	"""Whether a rule's condition takes in the product: True, False or UNKNOWN (one the app cannot follow)."""
	ordered = sorted(conditions, key=lambda condition: -CONDITION_PRIORITY.get(condition.get("type"), 50))
	terms = product["terms"]
	for condition in ordered:
		kind = condition.get("type")
		exclude = condition.get("comparison") == "exclude"
		if kind == "all":
			return not exclude
		if kind == "product":
			hit = cint(condition.get("query")) == product["id"]
		elif kind == "product_type":
			hit = condition.get("product-type-query") == product["type"]
		elif kind in TERM_CONDITIONS:
			hit = cint(condition.get("query")) in terms
		else:
			return UNKNOWN
		if hit:
			return not exclude
	return False


def product_lines(store, rules, shown=None):
	"""One line for each product the store has with a quantity discount at the store or in ERPNext,
	then one for each rule in use that no product's line shows, saying why.

	The store's tiers and ERPNext's are compared only in one currency: the store's
	(`price_lines.store_currency`) against each Pricing Rule's own. The store app converts nothing
	(the WoodMart reading of 5 Dec 2026, F1: 2.00 off in USD was "the same" as 2.00 off in GHS).

	Each ERPNext Pricing Rule for everyone is listed once (F2: one Pricing Rule was both "Agrees" and
	"the store has none"). One that B2BKing's tiered price for everyone on the product starts beside
	is judged on B2BKing's line, and left out here unless a WoodMart tier starts beside it too. Every
	other one is on this product's line, and `shown` gets (Item, Pricing Rule) for it, so that
	B2BKing's tiers do not list it again as only in ERPNext.
	"""
	items = price_lines.items_by_number(store)
	store_list = store_values(store, "store_price_list")
	currency = price_lines.store_currency(store)
	list_problem = _price_list_problem(store, store_list, currency)
	products = _products(store)
	shown = set() if shown is None else shown
	lines, used = [], set()
	for number in sorted(items, key=cint):
		item, pack = items[number]
		product = products.get(number)
		erp_tiers = price_lines.in_store_units(price_lines.erpnext_tiers(item, None, store_list), pack)
		base = {
			"source": SOURCE,
			"erpnext_item": item,
			"store_reference": number,
			"title": _("Quantity prices: {0}").format(price_lines.item_words(item)),
		}
		if not product:
			if erp_tiers:
				shown.update((item, twin["rule"]) for twin in erp_tiers)
				lines.append(
					{
						**base,
						"agreement": NOT_COMPARED,
						"erpnext_value": _summary(erp_tiers)[:140],
						"detail": _(
							"The store product is not in the list of store products brought in, so its rule is not known. Bring in products, then read the price rules again."
						),
					}
				)
			continue
		on_b2bking = price_lines.set_beside(product["everyone_tiers"], erp_tiers)
		rule, unknown = rule_for(product, rules)
		if rule is UNKNOWN:
			used.add(unknown["id"])
			left = [twin for twin in erp_tiers if twin["rule"] not in on_b2bking]
			shown.update((item, twin["rule"]) for twin in left)
			lines.append(
				{
					**base,
					"agreement": NOT_COMPARED,
					"store_reference": _reference(number, unknown),
					"erpnext_value": _summary(left)[:140],
					"detail": _(
						"Rule {0} at the store has a condition the store app cannot follow (by attribute or by a category's sub-categories). Look at the rule at the store."
					).format(unknown["id"]),
				}
			)
			continue
		if rule:
			used.add(rule["id"])
		store_tiers = rule["tiers"] if rule else []
		store_base = _store_price_now(product)
		erp_base = store_price(item, store_list, pack) if store_list and not list_problem else None
		compared = [
			(tier, twin, found)
			for tier, twin, found in price_lines.compare_tiers(store_tiers, erp_tiers, store_base, erp_base)
			if not (found == ONLY_IN_ERPNEXT and twin["rule"] in on_b2bking)
		]
		if not compared:
			continue
		erp_shown = sorted((twin for _tier, twin, _found in compared if twin), key=lambda twin: twin["from"])
		shown.update((item, twin["rule"]) for twin in erp_shown)
		problem = _currency_problem(currency, erp_shown) if store_tiers and erp_shown else None
		if problem:
			agreement, detail = NOT_COMPARED, [problem]
		else:
			if not erp_shown:
				agreement = ONLY_AT_STORE
			elif not store_tiers:
				agreement = ONLY_IN_ERPNEXT
			elif all(found == AGREES for _tier, _twin, found in compared):
				agreement = AGREES
			else:
				agreement = DIFFERS
			sides = frappe._dict(
				currency=currency,
				store_base=store_base,
				erp_base=erp_base,
				no_store_base=_("the store product has no price in the list of store products brought in"),
				no_erp_base=list_problem
				or _("ERPNext has no price for the item in {0}").format(store_list or ""),
			)
			detail = [_tier_words(tier, twin, found, sides) for tier, twin, found in compared]
		counting = counting_words(rule["counting"]) if rule else None
		if counting:
			detail.append(
				_(
					"At the store {0}; ERPNext counts each item on its own unless its Pricing Rule says otherwise."
				).format(counting)
			)
		lines.append(
			{
				**base,
				"agreement": agreement,
				"store_reference": _reference(number, rule) if rule else number,
				**_quantities(store_tiers or erp_shown),
				"store_value": _summary(store_tiers, currency)[:140],
				"erpnext_value": _summary(erp_shown)[:140],
				"detail": "\n".join(detail)[:1000],
			}
		)
	return lines + _rules_not_seen(rules, used, items, products, currency)


def _price_list_problem(store, store_list, currency):
	"""Why ERPNext's price of an item cannot be used to work out a price of one, or None.

	It says where the list is chosen: on the store's market when it has one (`markets.store_values`
	takes the market's), else on the Store Connection.
	"""
	market = frappe.db.get_value(CONNECTION, store, "market")
	if not store_list:
		if market:
			return _(
				"the market {0} has no Price List for the Store's Prices; a System Manager chooses one there"
			).format(market)
		return _(
			"the Store Connection has no Price List for the Store's Prices; a System Manager chooses one there"
		)
	list_currency = frappe.db.get_value("Price List", store_list, "currency")
	if currency and list_currency != currency:
		where = _("the market {0}").format(market) if market else _("the Store Connection")
		return _(
			"the Price List for the Store's Prices, {0}, is in {1}, not in the store's {2}; a System Manager chooses one in {2} on {3}"
		).format(store_list, list_currency, currency, where)
	return None


def _currency_problem(currency, erp_tiers):
	"""Why the store's tiers and ERPNext's are not compared, in words, or None when they can be.

	Only figures in one currency are compared, as B2BKing's group price lists are kept to the store's
	currency (`b2bking._check_group_price_list`): the store app converts nothing.
	"""
	if not currency:
		return _(
			"Not compared: the store app does not know yet which currency the store's prices are in. A PIM Manager or System Manager presses Test the connection on the Store Connection, then reads the store's price rules again."
		)
	others = [twin for twin in erp_tiers if twin.get("currency") != currency]
	if not others:
		return None
	return _(
		"Not compared: the store's prices are in {0}, ERPNext's in {1} ({2}). The store app converts nothing between currencies, so a Sales Manager compares them by hand."
	).format(
		currency,
		", ".join(sorted({str(twin.get("currency")) for twin in others})),
		"; ".join(price_lines.rule_words(twin) for twin in others),
	)


def _products(store):
	"""{store number: what WoodMart looks at} for the store's products and choices, from the holding list.

	With each, B2BKing's tiered prices for everyone that it holds (`everyone_tiers`): ERPNext's
	Pricing Rules set beside those are judged on B2BKing's lines.
	"""
	found, parents = {}, {}
	for row in frappe.get_all(
		price_lines.PRODUCT,
		filters={"external_instance": store, "gone_from_store": 0},
		fields=["name", "store_id", "kind", "parent_product", "store_record", "regular_price", "sale_price"],
	):
		record = frappe.parse_json(row.store_record or "{}") or {}
		terms = set()
		for field in ("categories", "tags", "brands"):
			terms |= {cint(term.get("id")) for term in record.get(field) or [] if isinstance(term, dict)}
		if cint(record.get("shipping_class_id")):
			terms.add(cint(record.get("shipping_class_id")))
		found[str(row.store_id)] = {
			"id": cint(row.store_id),
			"type": record.get("type") or "",
			"terms": terms,
			"regular_price": row.regular_price,
			"sale_price": row.sale_price,
			"everyone_tiers": everyone_tiers(record),
			"parent": row.parent_product if row.kind == "Variation" else None,
		}
		parents[row.name] = str(row.store_id)
	for number, product in found.items():
		parent = found.get(parents.get(product["parent"])) if product["parent"] else None
		if parent:
			# WoodMart looks at the main product of a choice, for its terms and its kind.
			found[number] = {
				**parent,
				"regular_price": product["regular_price"],
				"sale_price": product["sale_price"],
				"everyone_tiers": product["everyone_tiers"],
			}
	return found


def _store_price_now(product):
	price = (product or {}).get("sale_price") or (product or {}).get("regular_price")
	return flt(price) if flt(price) > 0 else None


def _figure(tier, currency=None):
	"""One tier's figure in words: money in `currency`, or in the tier's own (ERPNext's: its Pricing
	Rule's); an amount off "each", as WoodMart and ERPNext both take it off the price of one."""
	return price_lines.describe(tier["kind"], tier["value"], currency or tier.get("currency"), each=True)


def _summary(tiers, currency=None):
	return "; ".join(
		f"{_figure(tier, currency)} {price_lines.quantities(tier['from'], tier['to'])}" for tier in tiers
	)


def _money(value, currency):
	return f"{price_lines.money(value)} {currency}" if currency else price_lines.money(value)


def _working(tier, base):
	"""How a tier gives its price of one: "price 48.00", "50.00 less 2.00", "10.00 less 3%"."""
	if tier["kind"] == PRICE:
		return _("price {0}").format(price_lines.money(tier["value"]))
	if tier["kind"] == PERCENT_OFF:
		return _("{0} less {1}%").format(price_lines.money(base), price_lines.number(tier["value"]))
	return _("{0} less {1}").format(price_lines.money(base), price_lines.money(tier["value"]))


def _tier_words(tier, twin, found, sides):
	"""What Was Found for one tier: each side's figure, and for a pair, what was compared.

	The WoodMart reading of 5 Dec 2026 (F6): "the same on both sides" for "2.00 off" against
	"price 48.00" did not say how; and an Agrees line did not name the Pricing Rule.
	"""
	shown = tier or twin
	where = price_lines.quantities(shown["from"], shown["to"])
	if found == ONLY_AT_STORE:
		return _("{0}: {1} at the store; nothing in ERPNext.").format(where, _figure(tier, sides.currency))
	rule = price_lines.rule_words(twin)
	if found == ONLY_IN_ERPNEXT:
		return _("{0}: {1} in ERPNext ({2}); nothing at the store.").format(where, _figure(twin), rule)
	same_kind = tier["kind"] == twin["kind"]
	store_price = price_lines.price_after(sides.store_base, tier["kind"], tier["value"])
	erp_price = price_lines.price_after(sides.erp_base, twin["kind"], twin["value"])
	if found == AGREES:
		if same_kind and abs(tier["value"] - twin["value"]) < 0.005:
			return _("{0}: {1} at the store and in ERPNext ({2}).").format(
				where, _figure(tier, sides.currency), rule
			)
		return _("{0}: {1} each on both sides: the store's {2}, ERPNext's {3} ({4}).").format(
			where,
			_money(store_price, sides.currency),
			_working(tier, sides.store_base),
			_working(twin, sides.erp_base),
			rule,
		)
	quantities_differ, price_differs = price_lines.differences(tier, twin, sides.store_base, sides.erp_base)
	words = [
		_("{0}: {1} at the store, {2} in ERPNext ({3}).").format(
			where, _figure(tier, sides.currency), _figure(twin), rule
		)
	]
	if quantities_differ:
		words.append(
			_("The quantities differ: the store {0}, ERPNext {1}.").format(
				price_lines.quantities(tier["from"], tier["to"]),
				price_lines.quantities(twin["from"], twin["to"]),
			)
		)
	if not same_kind:
		if price_differs is None:
			why = sides.no_store_base if store_price is None else sides.no_erp_base
			words.append(_("The price of one could not be worked out to compare them: {0}.").format(why))
		else:
			# What each side that takes something off comes to; a price says it already.
			worked = []
			if tier["kind"] != PRICE:
				worked.append(
					_("{0} each at the store ({1})").format(
						_money(store_price, sides.currency), _working(tier, sides.store_base)
					)
				)
			if twin["kind"] != PRICE:
				worked.append(
					_("{0} each in ERPNext ({1})").format(
						_money(erp_price, sides.currency), _working(twin, sides.erp_base)
					)
				)
			words.append(
				_("That is {0}.").format(worked[0])
				if len(worked) == 1
				else _("That is {0} and {1}.").format(*worked)
			)
	return " ".join(words)


def _quantities(tiers):
	"""The quantities a line covers: from its first tier's start to its last tier's end (0: no end)."""
	if not tiers:
		return {}
	return {"from_quantity": tiers[0]["from"], "to_quantity": tiers[-1]["to"] or 0}


def _rule_title(rule):
	"""A rule as staff find it at the store: its number and WoodMart's own title."""
	if rule["title"]:
		return _("Rule {0}: {1}").format(rule["id"], rule["title"])[:140]
	return _("Rule {0}").format(rule["id"])


def _reference(number, rule):
	"""The store's number for a product, with the rule the store uses for it, by WoodMart's own title.

	The WoodMart reading of 5 Dec 2026 (F4): the title of rule 54395 says "2%" while the rule gives
	2.00 off each, and the title was shown nowhere. It is shown as WoodMart keeps it, not judged.
	"""
	title = price_lines.shorten(rule["title"], price_lines.RULE_TITLE_LENGTH)
	if title:
		return _('{0} (rule {1}, "{2}")').format(number, rule["id"], title)
	return _("{0} (rule {1})").format(number, rule["id"])


def _draft_line(rule, currency=None):
	return {
		"source": SOURCE,
		"agreement": NOT_COMPARED,
		"title": _rule_title(rule),
		"store_reference": str(rule["id"]),
		**_quantities(rule["tiers"]),
		"store_value": _summary(rule["tiers"], currency)[:140],
		"detail": _("Not published at the store ({0}), so not in use.").format(
			rule["status"] or _("no state")
		),
	}


def _rules_not_seen(rules, used, items, products, currency):
	"""A line for each rule in use at the store that no product's line shows, saying why and what to do.

	The WoodMart reading of 5 Dec 2026 (F3): before product 53532 was matched, the note said only
	"1 rule in use at the store; 0 lines", and the rule was seen nowhere.
	"""
	lines = []
	for rule in rules:
		if rule["id"] in used or not rule["tiers"]:
			continue
		named = _named_products(rule)
		lines.append(
			{
				"source": SOURCE,
				"agreement": NOT_COMPARED,
				"title": _rule_title(rule),
				"store_reference": (
					_("{0} (rule {1})").format(", ".join(named), rule["id"]) if named else str(rule["id"])
				),
				**_quantities(rule["tiers"]),
				"store_value": _summary(rule["tiers"], currency)[:140],
				"detail": _why_not_seen(rule, named, items, products),
			}
		)
	return lines


def _named_products(rule):
	"""The store's numbers of the products a rule takes in one by one, in the rule's own order."""
	named = []
	for condition in rule["conditions"]:
		number = str(cint(condition.get("query")))
		if (
			condition.get("type") == "product"
			and condition.get("comparison") != "exclude"
			and number != "0"
			and number not in named
		):
			named.append(number)
	return named


def _why_not_seen(rule, named, items, products):
	"""Why a rule in use at the store is on no product's line, and what to do, in words."""
	unmatched = [number for number in named if number not in items]
	if unmatched:
		text = (
			_(
				"Not compared: store product {0} is not matched to a PIM product with an ERPNext Item, so ERPNext has nothing to set beside this rule. A PIM Manager matches it to its PIM product in Store Products (after Bring in products, if it is not listed there), then reads the store's price rules again."
			)
			if len(unmatched) == 1
			else _(
				"Not compared: store products {0} are not matched to PIM products with an ERPNext Item, so ERPNext has nothing to set beside this rule. A PIM Manager matches them to their PIM products in Store Products (after Bring in products, if they are not listed there), then reads the store's price rules again."
			)
		)
		return text.format(", ".join(unmatched))
	missing = [number for number in named if number not in products]
	if missing:
		text = (
			_(
				"Not compared: store product {0} is not in the list of store products brought in, so the store app cannot tell which rule the store uses for it. A PIM Manager or System Manager presses Bring in products on the Store Connection, then reads the store's price rules again."
			)
			if len(missing) == 1
			else _(
				"Not compared: store products {0} are not in the list of store products brought in, so the store app cannot tell which rule the store uses for them. A PIM Manager or System Manager presses Bring in products on the Store Connection, then reads the store's price rules again."
			)
		)
		return text.format(", ".join(missing))
	if named:
		text = (
			_(
				"Not compared: at the store another rule comes first for store product {0}, so this rule is not used for it. That product's line shows the rule the store uses."
			)
			if len(named) == 1
			else _(
				"Not compared: at the store another rule comes first for store products {0}, so this rule is not used for them. Their lines show the rule the store uses."
			)
		)
		return text.format(", ".join(named))
	if any(
		number in products and fits_condition(products[number], rule["conditions"]) is not False
		for number in items
	):
		return _(
			"Not compared: at the store another rule comes first for every matched store product under this rule, so it is not used for them. Their lines show the rule the store uses."
		)
	return _(
		"Not compared: none of the store products matched to a PIM product with an ERPNext Item comes under this rule, so ERPNext has nothing to set beside it. A PIM Manager matches the store products it is for in Store Products, then reads the store's price rules again."
	)
