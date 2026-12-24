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
and its tiers are set beside ERPNext's selling Pricing Rules on the item (`price_lines.tiers_in_use`).
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime

from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.woocommerce import price_lines
from cetech_commerce_bridge.woocommerce.b2bking import everyone_tiers
from cetech_commerce_bridge.woocommerce.catalogue_import import KINDS
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	NoKey,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
	refusal_words,
	why_unreachable,
)
from cetech_commerce_bridge.woocommerce.orders import in_gmt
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
MAPPING = "PIM External Entity Mapping"
MAP_LINE = "Bridge Map Line"
# A rule's condition on a store category or a brand, by the kind of line The Map keeps its name on.
NAMED_IN_THE_MAP = {"product_cat": "Category", "product_cat_children": "Category", "product_brand": "Brand"}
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
# The line's short boxes (Store's Number, At the Store, In ERPNext) hold 140 characters.
VALUE_LENGTH = 140
# A rule's line names at most this many store products by number, then says how many more.
NAMED_AT_MOST = 10


def counting_words(counting):
	"""How WoodMart counts the cart's quantities for a rule, in words, when it is not item by item."""
	if counting == "individual_product":
		return _("the quantities of all choices of one product in the cart are added up")
	if counting == "cart_items":
		return _("the quantities of every item under this rule in the cart are added up")
	return None


def quantity_lines(store, client=None, seen=None):
	"""WoodMart's quantity discounts beside ERPNext's, for each product the store has. Reads only.

	`seen` (`price_lines.woodmart_seen`), when given, gets what B2BKing's lines need: whether the
	discounts were read, each ERPNext Pricing Rule that WoodMart's lines show (so that B2BKing's tiers
	for everyone do not list it again as only in ERPNext), and where each product's rule starts.
	"""
	seen = price_lines.woodmart_seen() if seen is None else seen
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
		seen.state = price_lines.WOODMART_OFF
		return lines, _(
			"WoodMart's quantity discounts are switched off at the store, so none of its rules is in use. Nothing was compared."
		)
	seen.state = price_lines.WOODMART_READ
	lines += product_lines(store, in_use, seen)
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


def product_lines(store, rules, seen=None):
	"""One line for each product the store has with a quantity discount at the store or in ERPNext,
	then one for each rule in use that no product's line shows, saying why.

	The store's tiers and ERPNext's are compared only in one currency: the store's
	(`price_lines.store_currency`). The store app converts nothing (the WoodMart reading of
	5 Dec 2026, F1: 2.00 off in USD was "the same" as 2.00 off in GHS). Only ERPNext's Pricing Rules
	in the store's currency, and for its company, are set beside the store's; one in another
	currency is for another market (the review of 5 Dec 2026, point 4). A store whose settings do not
	agree with its market is not compared at all (`price_lines.market_stop`, point 2).

	Each ERPNext Pricing Rule for everyone is listed once (F2: one Pricing Rule was both "Agrees" and
	"the store has none"). One that B2BKing's tiered price for everyone on the product starts beside
	is judged on B2BKing's line, and left out here unless a WoodMart tier starts beside it too (then
	both lines say that the store has two set-ups there). Every other one is on this product's line,
	and `seen.rules` gets (Item, Pricing Rule) for it, so that B2BKing's tiers do not list it again
	as only in ERPNext.
	"""
	seen = price_lines.woodmart_seen() if seen is None else seen
	shown = seen.rules
	items = price_lines.items_by_number(store)
	store_list = store_values(store, "store_price_list")
	currency = price_lines.store_currency(store)
	company = price_lines.store_company(store)
	stop = price_lines.market_stop(store)
	list_problem = price_lines.store_list_problem(store, store_list, currency)
	products = _products(store)
	lines, used, decided = [], set(), {}
	for number in sorted(items, key=cint):
		item, pack = items[number]
		product = products.get(number)
		in_use, not_used = price_lines.tiers_in_use(item, None, store_list, company)
		every = price_lines.in_store_units(in_use, pack)
		# While the store's settings do not agree with its market, every one is shown and none compared.
		erp_tiers, other_tiers = (every, []) if stop else price_lines.in_currency(every, currency)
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
						"erpnext_value": _summary(erp_tiers),
						"detail": _(
							"The store product is not in the list of store products brought in, so its rule is not known. Bring in products, then read the price rules again."
						),
					}
				)
			continue
		on_b2bking = price_lines.set_beside(product["everyone_tiers"], erp_tiers)
		rule, unknown = rule_for(product, rules)
		decided[number] = (rule, unknown)
		if rule is UNKNOWN:
			used.add(unknown["id"])
			left = [twin for twin in erp_tiers if twin["rule"] not in on_b2bking]
			shown.update((item, twin["rule"]) for twin in left)
			lines.append(
				{
					**base,
					"agreement": NOT_COMPARED,
					"store_reference": _reference(number, unknown),
					"erpnext_value": _summary(left),
					"detail": _(
						"Rule {0} at the store has a condition the store app cannot follow (by attribute or by a category's sub-categories). Whoever looks after the shop checks the rule there."
					).format(unknown["id"]),
				}
			)
			continue
		if rule:
			used.add(rule["id"])
		store_tiers = rule["tiers"] if rule else []
		if store_tiers:
			seen.starts[number] = (rule, [tier["from"] for tier in store_tiers])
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
		problem = None
		if store_tiers and erp_shown:
			problem = stop or price_lines.currency_problem(
				currency, [price_lines.rule_side(twin) for twin in erp_shown]
			)
		if problem:
			agreement, detail, named = NOT_COMPARED, [problem], [None]
		else:
			if not erp_shown:
				agreement = ONLY_AT_STORE
			elif not store_tiers:
				agreement = ONLY_IN_ERPNEXT
			else:
				agreement = price_lines.line_agreement(found for _tier, _twin, found in compared)
			sides = frappe._dict(
				currency=currency,
				store_base=store_base,
				erp_base=erp_base,
				no_store_base=price_lines.no_store_price(),
				no_erp_base=list_problem or price_lines.no_item_price(store_list),
			)
			detail, named = [], []
			for tier, twin, found in compared:
				other = (
					price_lines.other_currency_words(tier, other_tiers, currency)
					if found == ONLY_AT_STORE
					else None
				)
				if other:
					# Nothing in the store's currency; a rule for another market starts there (point 4).
					words = _("{0}: {1} at the store; nothing in ERPNext in {2}.").format(
						price_lines.quantities(tier["from"], tier["to"]), _figure(tier, currency), currency
					)
					detail.append(f"{words} {other}")
				else:
					detail.append(_tier_words(tier, twin, found, sides))
				named.append(twin["rule"] if twin else None)
		both = price_lines.same_starts(store_tiers, product["everyone_tiers"])
		if both:
			detail.append(
				price_lines.two_set_ups(both, _("this WoodMart rule and B2BKing's price for everyone"))
			)
			named.append(None)
		if store_tiers:
			for twin in not_used:
				if not currency or twin["currency"] == currency:
					detail.append(price_lines.not_used_words(twin))
					named.append(twin["rule"])
		counting = counting_words(rule["counting"]) if rule else None
		if counting:
			detail.append(
				_(
					"At the store {0}; ERPNext counts each item on its own unless its Pricing Rule says otherwise."
				).format(counting)
			)
			named.append(None)
		lines.append(
			{
				**base,
				"agreement": agreement,
				"store_reference": _reference(number, rule) if rule else number,
				**_quantities(store_tiers or erp_shown),
				"store_value": _summary(store_tiers, currency),
				"erpnext_value": _summary(erp_shown),
				"detail": price_lines.lines_within(detail, named, item),
			}
		)
	return lines + _rules_not_seen(store, rules, used, items, products, currency, decided)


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
			"sale_price": row.sale_price if sale_runs_now(record) else None,
			"everyone_tiers": everyone_tiers(record),
			"parent": row.parent_product if row.kind == "Variation" else None,
			"has_choices": row.kind == "Variable",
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
				"main": parents.get(product["parent"]),
				"has_choices": False,
			}
	return found


def sale_runs_now(record):
	"""Whether a product's sale price is the one a customer pays now, by the sale's first and last moment
	at the store. WoodMart takes its discount off the price as it stands."""
	now = in_gmt(now_datetime())
	start, end = (_moment(record.get(f"date_on_sale_{side}_gmt")) for side in ("from", "to"))
	return not ((start and start > now) or (end and end < now))


def _moment(value):
	try:
		return get_datetime(value) if value else None
	except Exception:
		return None


def _store_price_now(product):
	price = (product or {}).get("sale_price") or (product or {}).get("regular_price")
	return flt(price) if flt(price) > 0 else None


def _figure(tier, currency=None):
	"""One tier's figure in words: money in `currency`, or in the tier's own (ERPNext's: its Pricing
	Rule's); an amount off "each", as WoodMart and ERPNext both take it off the price of one."""
	return price_lines.describe(tier["kind"], tier["value"], currency or tier.get("currency"), each=True)


def _summary(tiers, currency=None):
	"""The tiers in words, for At the Store or In ERPNext: cut between whole tiers, with "…" for the
	rest, where they do not all fit in the box (the review of 5 Dec 2026, point 6)."""
	return price_lines.join_within(
		[f"{_figure(tier, currency)} {price_lines.quantities(tier['from'], tier['to'])}" for tier in tiers],
		VALUE_LENGTH,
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
	if price_differs is None:
		# Not compared (or Differs on its quantities alone): what is missing, and who puts it right.
		why = sides.no_store_base if store_price is None else sides.no_erp_base
		words.append(_("The price of one could not be worked out to compare them. {0}").format(why))
	elif not same_kind:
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
		return price_lines.shorten(_("Rule {0}: {1}").format(rule["id"], rule["title"]), VALUE_LENGTH)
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
		"store_value": _summary(rule["tiers"], currency),
		"detail": _("Not published at the store ({0}), so not in use.").format(
			rule["status"] or _("no state")
		),
	}


def _rules_not_seen(store, rules, used, items, products, currency, decided):
	"""A line for each rule in use at the store that no product's line shows, saying why and what to do.

	The WoodMart reading of 5 Dec 2026 (F3): before product 53532 was matched, the note said only
	"1 rule in use at the store; 0 lines", and the rule was seen nowhere. `decided` holds, for each
	product worked out, the rule the store uses for it, or UNKNOWN and the rule that stopped it.
	"""
	lines, known = [], None
	for rule in rules:
		if rule["id"] in used or not rule["tiers"]:
			continue
		known = known or _store_numbers(store)
		named = _named_products(rule)
		which = _("(rule {0})").format(rule["id"])
		lines.append(
			{
				"source": SOURCE,
				"agreement": NOT_COMPARED,
				"title": _rule_title(rule),
				"store_reference": (
					price_lines.shorten(", ".join(named), VALUE_LENGTH - len(which) - 1) + " " + which
					if named
					else str(rule["id"])
				),
				**_quantities(rule["tiers"]),
				"store_value": _summary(rule["tiers"], currency),
				"detail": _why_not_seen(rule, named, items, products, decided, known),
			}
		)
	return lines


def _store_numbers(store):
	"""The store's numbers matched to a PIM product (with an ERPNext Item or not), those the last
	Bring in products found gone from the store, and the names The Map keeps for the store's
	categories and brands, by (kind, the store's number). Read once for all the rules not seen."""
	return frappe._dict(
		names={
			(line.kind, str(line.shop_key)): line.shop_name
			for line in frappe.get_all(
				MAP_LINE,
				filters={"external_instance": store, "kind": ("in", ("Category", "Brand"))},
				fields=["kind", "shop_key", "shop_name"],
			)
			if line.shop_name
		},
		matched={
			str(number)
			for number in frappe.get_all(
				MAPPING,
				filters={
					"external_instance": store,
					"external_entity_type": ("in", ("product", "variation")),
				},
				pluck="external_id",
			)
		},
		gone={
			str(number)
			for number in frappe.get_all(
				price_lines.PRODUCT,
				filters={"external_instance": store, "gone_from_store": 1},
				pluck="store_id",
			)
		},
	)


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


def _why_not_seen(rule, named, items, products, decided, known):
	"""Why a rule in use at the store is on no product's line, and what to do, in words.

	Each reason is found, product by product, not guessed (the review of 5 Dec 2026, point 5): a
	product not matched to a PIM product; matched, with no ERPNext Item; not brought in; gone from the
	store; under a rule that comes first; or, where the store app cannot tell, under an earlier rule
	whose condition it cannot follow. A rule for a category, a tag or the like says what it is for.
	"""
	if named:
		reasons = _reasons(_with_choices(named, products), items, products, decided, known)
	else:
		# A product with choices is in the cart as one of its choices, which carry its terms.
		under = sorted(
			(
				number
				for number, product in products.items()
				if not product.get("has_choices") and fits_condition(product, rule["conditions"]) is not False
			),
			key=cint,
		)
		reasons = _reasons(under, items, products, decided, known)
		missing = sorted(
			(number for number in items if number not in products and number not in known.gone), key=cint
		)
		if missing:
			reasons.append(
				_for_numbers(
					missing,
					_(
						"store product {0} is matched but not in the list of store products brought in, so the store app cannot tell whether this rule is for it. A PIM Manager or System Manager presses Bring in products on the Store Connection, then reads the store's price rules again."
					),
					_(
						"store products {0} are matched but not in the list of store products brought in, so the store app cannot tell whether this rule is for them. A PIM Manager or System Manager presses Bring in products on the Store Connection, then reads the store's price rules again."
					),
				)
			)
		if not reasons:
			reasons.append(
				_(
					"none of the store products brought in comes under this rule, so ERPNext has nothing to set beside it. If the store has products under it, a PIM Manager or System Manager presses Bring in products on the Store Connection, then reads the store's price rules again."
				)
			)
		reasons.append(_("At the store this rule is for {0}.").format(_condition_words(rule, known.names)))
	return _("Not compared: {0}").format(
		" ".join([reasons[0], *(_capital(reason) for reason in reasons[1:])])
	)


def _reasons(numbers, items, products, decided, known):
	"""Why each of `numbers` (store products) shows not this rule, in sentences, grouped by reason."""
	groups = {
		"unmatched": [],
		"no item": [],
		"not brought in": [],
		"choices": [],
		"gone": [],
		"first": [],
		"not under": [],
	}
	cannot_tell = {}
	for number in numbers:
		if (products.get(number) or {}).get("has_choices"):
			groups["choices"].append(number)
		elif number not in items:
			groups["no item" if number in known.matched else "unmatched"].append(number)
		elif number not in products:
			groups["gone" if number in known.gone else "not brought in"].append(number)
		else:
			rule, unknown = decided.get(number, (None, None))
			if rule is UNKNOWN:
				cannot_tell.setdefault(unknown["id"], []).append(number)
			elif rule:
				groups["first"].append(number)
			else:
				groups["not under"].append(number)
	reasons = []
	for key, one, many in (
		(
			"unmatched",
			_(
				"store product {0} is not matched to a PIM product, so ERPNext has nothing to set beside this rule for it. A PIM Manager matches it to its PIM product in Store Products (after Bring in products, if it is not listed there), then reads the store's price rules again."
			),
			_(
				"store products {0} are not matched to PIM products, so ERPNext has nothing to set beside this rule for them. A PIM Manager matches them to their PIM products in Store Products (after Bring in products, if they are not listed there), then reads the store's price rules again."
			),
		),
		(
			# What `stock.item_of` needs: a store product matched to a PIM product takes the Item of
			# that product's one item switched on; a choice takes the Item of the item it is matched to.
			"no item",
			_(
				"store product {0} is matched to a PIM product, but no ERPNext Item is found through it. The store app needs that PIM product to have exactly one item switched on, with its ERPNext Item; for a choice, the item matched to that choice needs its ERPNext Item. A PIM Manager opens that PIM product and puts that right; an Item that ERPNext does not have yet is added by whoever looks after ERPNext Items. Then a PIM Manager or System Manager reads the store's price rules again."
			),
			_(
				"store products {0} are matched to PIM products, but no ERPNext Item is found through them. The store app needs each of those PIM products to have exactly one item switched on, with its ERPNext Item; for a choice, the item matched to that choice needs its ERPNext Item. A PIM Manager opens those PIM products and puts that right; an Item that ERPNext does not have yet is added by whoever looks after ERPNext Items. Then a PIM Manager or System Manager reads the store's price rules again."
			),
		),
		(
			"not brought in",
			_(
				"store product {0} is not in the list of store products brought in, so the store app cannot tell which rule the store uses for it. A PIM Manager or System Manager presses Bring in products on the Store Connection, then reads the store's price rules again."
			),
			_(
				"store products {0} are not in the list of store products brought in, so the store app cannot tell which rule the store uses for them. A PIM Manager or System Manager presses Bring in products on the Store Connection, then reads the store's price rules again."
			),
		),
		(
			"choices",
			_(
				"store product {0} has choices at the store, and none of them is in the list of store products brought in, so the store app cannot tell which rule the store uses for them. A PIM Manager or System Manager presses Bring in products on the Store Connection, then reads the store's price rules again."
			),
			_(
				"store products {0} have choices at the store, and none of them is in the list of store products brought in, so the store app cannot tell which rule the store uses for them. A PIM Manager or System Manager presses Bring in products on the Store Connection, then reads the store's price rules again."
			),
		),
		(
			"gone",
			_(
				"store product {0} was gone from the store when products were last brought in, so there is nothing to set beside this rule for it."
			),
			_(
				"store products {0} were gone from the store when products were last brought in, so there is nothing to set beside this rule for them."
			),
		),
		(
			"first",
			_(
				"at the store another rule comes first for store product {0}, so this rule is not used for it. That product's line shows the rule the store uses."
			),
			_(
				"at the store another rule comes first for store products {0}, so this rule is not used for them. Their lines show the rule the store uses."
			),
		),
		(
			"not under",
			_(
				"as the store app reads this rule, it does not cover store product {0}. Whoever looks after the shop checks the rule there."
			),
			_(
				"as the store app reads this rule, it does not cover store products {0}. Whoever looks after the shop checks the rule there."
			),
		),
	):
		found = groups[key]
		if found:
			reasons.append(_for_numbers(found, one, many))
		if key == "not brought in":
			# Then those the store app cannot tell about: an earlier rule's condition it cannot follow.
			for earlier, these in cannot_tell.items():
				reasons.append(
					_for_numbers(
						these,
						_(
							"the store app cannot tell whether this rule is used for store product {0}: rule {1}, which comes before it at the store, has a condition the store app cannot follow (by attribute or by a category's sub-categories). Whoever looks after the shop checks both rules there."
						),
						_(
							"the store app cannot tell whether this rule is used for store products {0}: rule {1}, which comes before it at the store, has a condition the store app cannot follow (by attribute or by a category's sub-categories). Whoever looks after the shop checks both rules there."
						),
						earlier,
					)
				)
	return reasons


def _for_numbers(numbers, one, many, *more):
	"""`one` or `many` by how many store numbers there are, with the numbers in place of {0}.

	Not `in_words`, which puts the count in place of {0}: "store products 2 are matched" said the
	count where the numbers were meant, and a sentence with a {1} as well could not be made at all.
	"""
	return (one if len(numbers) == 1 else many).format(_numbers(numbers), *more)


def _with_choices(numbers, products):
	"""Store numbers, each product with choices in its place by its choices in the list brought in."""
	found = []
	for number in numbers:
		choices = (
			[other for other, product in products.items() if product.get("main") == number]
			if (products.get(number) or {}).get("has_choices")
			else []
		)
		found += sorted(choices, key=cint) or [number]
	return list(dict.fromkeys(found))


def _numbers(numbers):
	"""Store numbers in words: "53532, 53533", or the first few and how many more."""
	shown = ", ".join(numbers[:NAMED_AT_MOST])
	if len(numbers) > NAMED_AT_MOST:
		return _("{0} and {1} more").format(shown, len(numbers) - NAMED_AT_MOST)
	return shown


def _capital(sentence):
	return sentence[:1].upper() + sentence[1:]


def _condition_words(rule, names=None):
	"""What a rule is for at the store: "category Building Materials (77), not tag 12".

	A store category or brand is named as The Map keeps it (`names`, by kind and the store's
	number), with WoodMart's number beside it; one The Map has no line for, and a tag, a shipping
	class or an attribute term, which the store app keeps no name for, by the number alone. A kind
	of product is named as Store Products shows it ("Variable").
	"""
	names = names or {}
	kinds = {
		"all": _("every product"),
		"product": _("store product {0}"),
		"product_cat": _("category {0}"),
		"product_cat_children": _("category {0} and its sub-categories"),
		"product_tag": _("tag {0}"),
		"product_brand": _("brand {0}"),
		"product_shipping_class": _("shipping class {0}"),
		"product_attr_term": _("attribute term {0}"),
		"product_type": _("products of the kind {0}"),
	}
	words = []
	for condition in rule["conditions"]:
		kind = condition.get("type")
		query = condition.get("product-type-query") if kind == "product_type" else condition.get("query")
		query = str(query or "").strip()
		if kind == "product_type" and query in KINDS:
			query = _(KINDS[query])
		elif name := names.get((NAMED_IN_THE_MAP.get(kind), query)):
			query = _("{0} ({1})").format(name, query)
		said = kinds.get(kind, _("a condition the store app does not know")).format(query)
		words.append(_("not {0}").format(said) if condition.get("comparison") == "exclude" else said)
	return ", ".join(words) or _("no product")
