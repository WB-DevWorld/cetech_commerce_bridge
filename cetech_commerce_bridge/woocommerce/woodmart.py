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


def quantity_lines(store, client=None):
	"""WoodMart's quantity discounts beside ERPNext's, for each product the store has. Reads only."""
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
	lines = [_draft_line(rule) for rule in rules if rule["status"] != "publish"]
	in_use = sorted(
		(rule for rule in rules if rule["status"] == "publish"), key=lambda rule: -rule["priority"]
	)
	if enabled is False:
		return lines, _(
			"WoodMart's quantity discounts are switched off at the store, so none of its rules is in use. Nothing was compared."
		)
	lines += product_lines(store, in_use)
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


def product_lines(store, rules):
	"""One line for each product the store has with a quantity discount at the store or in ERPNext."""
	items = price_lines.items_by_number(store)
	store_list = store_values(store, "store_price_list")
	products = _products(store)
	lines = []
	for number in sorted(items, key=cint):
		item, pack = items[number]
		product = products.get(number)
		erp_tiers = price_lines.in_store_units(price_lines.erpnext_tiers(item, None, store_list), pack)
		base = {"source": SOURCE, "erpnext_item": item, "store_reference": number}
		if not product:
			if erp_tiers:
				lines.append(
					{
						**base,
						"agreement": NOT_COMPARED,
						"title": _("Quantity prices: {0}").format(price_lines.item_words(item)),
						"erpnext_value": _summary(erp_tiers)[:140],
						"detail": _(
							"The store product is not in the list of store products brought in, so its rule is not known. Bring in products, then read the price rules again."
						),
					}
				)
			continue
		rule, unknown = rule_for(product, rules)
		if rule is UNKNOWN:
			lines.append(
				{
					**base,
					"agreement": NOT_COMPARED,
					"title": _("Quantity prices: {0}").format(price_lines.item_words(item)),
					"erpnext_value": _summary(erp_tiers)[:140],
					"detail": _(
						"Rule {0} at the store has a condition the store app cannot follow (by attribute or by a category's sub-categories). Look at the rule at the store."
					).format(unknown["id"]),
				}
			)
			continue
		store_tiers = rule["tiers"] if rule else []
		if not store_tiers and not erp_tiers:
			continue
		store_base = _store_price_now(product)
		erp_base = store_price(item, store_list, pack) if store_list else None
		compared = list(price_lines.compare_tiers(store_tiers, erp_tiers, store_base, erp_base))
		if not erp_tiers:
			agreement = ONLY_AT_STORE
		elif not store_tiers:
			agreement = ONLY_IN_ERPNEXT
		elif all(found == AGREES for _tier, _twin, found in compared):
			agreement = AGREES
		else:
			agreement = DIFFERS
		detail = [_tier_words(tier, twin, found) for tier, twin, found in compared]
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
				"title": _("Quantity prices: {0}").format(price_lines.item_words(item)),
				"store_reference": f"{number} ({_('rule {0}').format(rule['id'])})" if rule else number,
				**_quantities(store_tiers or erp_tiers),
				"store_value": _summary(store_tiers)[:140],
				"erpnext_value": _summary(erp_tiers)[:140],
				"detail": "\n".join(detail)[:1000],
			}
		)
	return lines


def _products(store):
	"""{store number: what WoodMart looks at} for the store's products and choices, from the holding list."""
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
			}
	return found


def _store_price_now(product):
	price = (product or {}).get("sale_price") or (product or {}).get("regular_price")
	return flt(price) if flt(price) > 0 else None


def _summary(tiers):
	return "; ".join(
		f"{price_lines.describe(tier['kind'], tier['value'])} {price_lines.quantities(tier['from'], tier['to'])}"
		for tier in tiers
	)


def _tier_words(tier, twin, found):
	shown = tier or twin
	where = price_lines.quantities(shown["from"], shown["to"])
	if found == AGREES:
		return _("{0}: the same on both sides.").format(where)
	if found == ONLY_AT_STORE:
		return _("{0}: {1} at the store; nothing in ERPNext.").format(
			where, price_lines.describe(tier["kind"], tier["value"])
		)
	if found == ONLY_IN_ERPNEXT:
		return _("{0}: {1} in ERPNext ({2}); nothing at the store.").format(
			where, price_lines.describe(twin["kind"], twin["value"]), price_lines.rule_words(twin)
		)
	return _("{0}: {1} at the store, {2} in ERPNext ({3}).").format(
		where,
		price_lines.describe(tier["kind"], tier["value"]),
		price_lines.describe(twin["kind"], twin["value"]),
		price_lines.rule_words(twin),
	)


def _quantities(tiers):
	"""The quantities a line covers: from its first tier's start to its last tier's end (0: no end)."""
	if not tiers:
		return {}
	return {"from_quantity": tiers[0]["from"], "to_quantity": tiers[-1]["to"] or 0}


def _draft_line(rule):
	return {
		"source": SOURCE,
		"agreement": NOT_COMPARED,
		"title": _("Rule {0}: {1}").format(rule["id"], rule["title"])[:140],
		"store_reference": str(rule["id"]),
		**_quantities(rule["tiers"]),
		"store_value": _summary(rule["tiers"])[:140],
		"detail": _("Not published at the store ({0}), so not in use.").format(
			rule["status"] or _("no state")
		),
	}
