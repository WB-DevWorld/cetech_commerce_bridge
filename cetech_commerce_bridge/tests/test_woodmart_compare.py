# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""WoodMart's quantity discounts beside ERPNext's: what the reading of the staging shop on
5 December 2026 found, put right (`Claude outputs/cb_lanes_2026-12-04/evidence_woodmart_staging/`).

F1 the currencies; F2 one Pricing Rule judged twice; F3 a rule whose product is not matched;
F4 the rule's own title; F6 what "the same on both sides" compared. No store is reached: the rule
is the staging shop's real answer through the helper (`helper_answer_2026-12-05.json`), word for
word; the products, items and Pricing Rules are made up in its likeness.
"""

import copy
from unittest.mock import patch

import frappe

from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_markets import second_currency
from cetech_commerce_bridge.tests.test_quantity_prices import (
	CONNECTION,
	DRAFT,
	SAMPLE_ANSWER,
	Helper,
	QuantityCase,
	pricing_rule,
)
from cetech_commerce_bridge.woocommerce import b2bking, price_lines, woodmart
from cetech_commerce_bridge.woocommerce.price_lines import store_currency

# Rule 54395 as the helper gave it from the staging shop on 5 Dec 2026. Its title has two en dashes.
STAGING_TITLE = "Bulk Discount \u2013 2% (5\u20139 Units)"
STAGING_RULE = {
	"id": 54395,
	"title": STAGING_TITLE,
	"status": "publish",
	"_woodmart_rule_type": "bulk",
	"discount_rules": [
		{
			"_woodmart_discount_rules_from": "5",
			"_woodmart_discount_rules_to": "9",
			"_woodmart_discount_type": "amount",
			"_woodmart_discount_amount_value": "2",
			"_woodmart_discount_percentage_value": "",
		}
	],
	"discount_condition": [
		{"comparison": "include", "type": "product", "query": "53532", "product-type-query": "simple"}
	],
	"woodmart_discount_priority": "1",
	"discount_quantities": "individual_variation",
}
STAGING_PRODUCT = 53532
# B2BKing's tiered prices for everyone on the same product at the staging shop (RESULTS.md, part 1).
EVERYONE = [{"key": "b2bking_product_pricetiers_group_b2c", "value": "11:49;20:47;50:45;"}]
STAND_IN = "Stand-in SC-1589 from 5 to 9"


def staging_rule(**changed):
	rule = copy.deepcopy(STAGING_RULE)
	rule.update(changed)
	return rule


class WoodMartCase(QuantityCase):
	def setUp(self):
		super().setUp()
		self.home, self.away = erp.currency(), second_currency()
		frappe.db.set_value("Currency", self.away, "enabled", 1)

	def silver_crest(self, **values):
		"""Product 53532 as staging has it: 50.00 at the store; 50.00 in ERPNext's store price list."""
		values = {"number": STAGING_PRODUCT, "price": "50.00", "erp_price": 50, **values}
		return self.product("sc-1589", **values)

	def stand_in(self, item, kind="Discount Amount", value=2, minimum=5, maximum=9, title=STAND_IN):
		"""The stand-in Pricing Rule of the reading, for everyone on the item."""
		return pricing_rule(item, minimum, maximum, kind, value, title=title).name

	def woodmart_line(self, rules=None, currency=None, item=None):
		lines, _note = self.lines([STAGING_RULE] if rules is None else rules, currency=currency)
		return next(line for line in lines if line.get("erpnext_item") == item)

	def read_all(self, rules=None, helper=None):
		"""Read the store's price rules as the button does: B2BKing's rules left out, the helper (or
		`helper`) standing in for the shop. Returns the note and the lines as they were kept."""
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"store_price_list": erp.PRICE_LIST, "store_main_currency": self.home},
		)
		helper = helper or Helper([STAGING_RULE] if rules is None else rules)
		with (
			patch.object(b2bking, "rule_lines", return_value=([], "")),
			patch.object(woodmart, "ReadOnlyClient", return_value=helper),
			patch.object(frappe.db, "commit"),
		):
			note = price_lines.read_price_rules(self.store)["note"]
		return note, frappe.get_all(
			price_lines.LINE,
			filters={"external_instance": self.store},
			fields=[
				"source",
				"title",
				"agreement",
				"from_quantity",
				"store_value",
				"erpnext_value",
				"detail",
			],
			order_by="creation asc",
		)


class TestTheStagingAnswer(WoodMartCase):
	def test_the_staging_rule_has_the_helpers_shape_and_reads_as_two_off_each(self):
		sample = frappe.parse_json(SAMPLE_ANSWER.read_text(encoding="utf-8"))
		self.assertEqual(set(STAGING_RULE), set(sample["rules"][0]))
		rule = woodmart.parse_rule(STAGING_RULE)
		self.assertEqual(rule["title"], STAGING_TITLE)
		self.assertEqual(
			[(tier["from"], tier["to"], tier["kind"], tier["value"]) for tier in rule["tiers"]],
			[(5, 9, "Amount Off", 2)],
		)


class TestCurrencies(WoodMartCase):
	"""F1: 2.00 off in USD at the store and 2.00 off in GHS in ERPNext were "the same on both sides"."""

	def test_figures_in_two_currencies_are_not_compared_and_both_are_named(self):
		item = self.silver_crest()
		rule = self.stand_in(item)
		# The store's prices in another currency than the Pricing Rule's, as staging's on 5 Dec.
		line = self.woodmart_line(currency=self.away, item=item)
		self.assertEqual(line["agreement"], "Not Compared")
		self.assertEqual(line["store_value"], f"2.00 {self.away} off each from 5 to 9")
		self.assertEqual(line["erpnext_value"], f"2.00 {self.home} off each from 5 to 9")
		self.assertEqual(
			line["detail"],
			f"Not compared: the store's prices are in {self.away}, ERPNext's in {self.home} "
			f'(Pricing Rule "{STAND_IN}", {rule}). The store app converts nothing between currencies, '
			"so a Sales Manager compares them by hand.",
		)
		# Round C: a price of 48.00 against 50.00 less 2.00 is not compared across currencies either.
		frappe.db.set_value(
			"Pricing Rule", rule, {"rate_or_discount": "Rate", "rate": 48, "discount_amount": 0}
		)
		line = self.woodmart_line(currency=self.away, item=item)
		self.assertEqual(line["agreement"], "Not Compared")
		self.assertEqual(line["erpnext_value"], f"price 48.00 {self.home} from 5 to 9")

	def test_in_one_currency_they_are_compared_and_the_line_names_it(self):
		item = self.silver_crest()
		rule = self.stand_in(item)
		line = self.woodmart_line(item=item)
		self.assertEqual(line["agreement"], "Agrees")
		self.assertEqual(line["store_value"], f"2.00 {self.home} off each from 5 to 9")
		self.assertEqual(line["erpnext_value"], f"2.00 {self.home} off each from 5 to 9")
		self.assertEqual(
			line["detail"],
			f'from 5 to 9: 2.00 {self.home} off each at the store and in ERPNext (Pricing Rule "{STAND_IN}", {rule}).',
		)

	def test_until_the_stores_currency_is_known_nothing_is_compared(self):
		item = self.silver_crest()
		self.stand_in(item)
		line = self.woodmart_line(currency="", item=item)
		self.assertEqual(line["agreement"], "Not Compared")
		self.assertEqual(line["store_value"], "2.00 off each from 5 to 9")
		self.assertTrue(
			line["detail"].startswith(
				"Not compared: the store app does not know yet which currency the store's prices are in. "
				"A PIM Manager or System Manager presses Test the connection"
			)
		)
		# With nothing in ERPNext there is nothing to compare: the store's line is listed as before.
		frappe.db.delete("Pricing Rule", {"title": STAND_IN})
		self.assertEqual(self.woodmart_line(currency="", item=item)["agreement"], "Only at the Store")

	def test_a_percentage_in_another_currency_is_not_compared_either(self):
		"""The plain rule: only one currency is compared, also where both sides give a percentage."""
		item = self.silver_crest()
		percent = staging_rule(
			discount_rules=[
				dict(
					STAGING_RULE["discount_rules"][0],
					_woodmart_discount_type="percentage",
					_woodmart_discount_amount_value="",
					_woodmart_discount_percentage_value="2",
				)
			]
		)
		self.stand_in(item, kind="Discount Percentage", value=2)
		line = self.woodmart_line([percent], currency=self.away, item=item)
		self.assertEqual(line["agreement"], "Not Compared")
		self.assertEqual(self.woodmart_line([percent], item=item)["agreement"], "Agrees")

	def test_the_stores_currency_is_its_markets_then_its_main_then_the_tested(self):
		"""As B2BKing's group price lists are checked against it (`b2bking._check_group_price_list`)."""
		frappe.db.set_value(
			CONNECTION, self.connection, {"store_currency": self.away, "store_main_currency": None}
		)
		self.assertEqual(store_currency(self.store), self.away)
		frappe.db.set_value(CONNECTION, self.connection, "store_main_currency", self.home)
		self.assertEqual(store_currency(self.store), self.home)
		market = frappe.get_doc(
			{
				"doctype": "Bridge Market",
				"market_name": "WoodMart Compare Market",
				"country": "Ghana",
				"currency": self.home,
				"language": "en",
				"order_company": erp.COMPANY,
				"order_warehouse": self.warehouse,
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			CONNECTION, self.connection, {"market": market.name, "store_main_currency": self.away}
		)
		self.assertEqual(store_currency(self.store), self.home)

	def test_erpnexts_price_in_another_currency_is_not_used_to_work_out_a_price(self):
		away_list = frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": "_WoodMart Compare Away",
				"selling": 1,
				"currency": self.away,
			}
		).insert(ignore_permissions=True)
		item = self.silver_crest()
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item,
				"price_list": away_list.name,
				"price_list_rate": 50,
			}
		).insert(ignore_permissions=True)
		self.stand_in(item, kind="Discount Percentage", value=2)
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"store_price_list": away_list.name, "store_main_currency": self.home},
		)
		lines, _note = woodmart.quantity_lines(self.store, client=Helper([STAGING_RULE]))
		line = next(line for line in lines if line.get("erpnext_item") == item)
		self.assertEqual(line["agreement"], "Differs")
		self.assertIn(
			"The price of one could not be worked out to compare them. The Price List for the Store's "
			f"Prices, {away_list.name}, is in {self.away}, not in the store's {self.home}; a System "
			f"Manager chooses one in {self.home} on the Store Connection.",
			line["detail"],
		)

	def test_a_store_with_a_market_is_told_to_choose_the_list_on_its_market(self):
		"""A store with a market takes its Price List for the Store's Prices from the market."""
		item = self.silver_crest()
		self.stand_in(item, kind="Discount Percentage", value=2)
		market = frappe.get_doc(
			{
				"doctype": "Bridge Market",
				"market_name": "WoodMart Compare No List",
				"country": "Ghana",
				"currency": self.home,
				"language": "en",
				"order_company": erp.COMPANY,
				"order_warehouse": self.warehouse,
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			CONNECTION, self.connection, {"market": market.name, "store_main_currency": self.home}
		)
		lines, _note = woodmart.quantity_lines(self.store, client=Helper([STAGING_RULE]))
		line = next(line for line in lines if line.get("erpnext_item") == item)
		self.assertTrue(
			line["detail"].endswith(
				f"The market {market.name} has no Price List for the Store's Prices; a System Manager "
				"chooses one there."
			)
		)


class TestOnePricingRuleJudgedOnce(WoodMartCase):
	"""F2: PRLE-0001 "Agrees" with WoodMart's rule and was also "Everyone tier from 5 to 9: Only in
	ERPNext ... for the group; the store has none", and the note counted 4 wholesale prices found."""

	def test_a_pricing_rule_beside_woodmarts_tier_is_not_listed_again_among_b2bkings(self):
		item = self.silver_crest(meta=EVERYONE)
		self.stand_in(item)
		note, lines = self.read_all()
		woodmart_lines = [line for line in lines if line.source == woodmart.SOURCE]
		self.assertEqual([line.agreement for line in woodmart_lines], ["Agrees"])
		tiers = sorted(
			(line for line in lines if line.source == b2bking.TIER_LINE), key=lambda line: line.from_quantity
		)
		self.assertEqual(
			[(line.from_quantity, line.agreement) for line in tiers],
			[(11, "Only at the Store"), (20, "Only at the Store"), (50, "Only at the Store")],
		)
		self.assertIn("Wholesale prices found in the store products already brought in: 3.", note)
		self.assertNotIn("only in ERPNext", note)

	def test_a_pricing_rule_beside_b2bkings_tier_is_not_listed_again_on_woodmarts_line(self):
		item = self.silver_crest(meta=EVERYONE)
		self.stand_in(item)
		self.stand_in(item, kind="Rate", value=49, minimum=11, maximum=19, title="Stand-in from 11")
		_note, lines = self.read_all()
		line = next(line for line in lines if line.source == woodmart.SOURCE)
		self.assertEqual(line.agreement, "Agrees")
		self.assertEqual(line.erpnext_value, f"2.00 {self.home} off each from 5 to 9")
		self.assertNotIn("from 11", line.detail)
		eleven = next(line for line in lines if line.source == b2bking.TIER_LINE and line.from_quantity == 11)
		self.assertEqual(eleven.agreement, "Agrees")
		# With no WoodMart rule for the product, WoodMart's line has only what no store price starts
		# beside (from 5 to 9), and the Pricing Rule from 11 is judged on B2BKing's line alone.
		_note, lines = self.read_all(rules=[])
		line = next(line for line in lines if line.source == woodmart.SOURCE)
		self.assertEqual(line.agreement, "Only in ERPNext")
		self.assertEqual(line.erpnext_value, f"2.00 {self.home} off each from 5 to 9")
		self.assertEqual(
			sorted(line.from_quantity for line in lines if line.source == b2bking.TIER_LINE), [11, 20, 50]
		)

	def test_a_pricing_rule_no_store_price_starts_beside_is_listed_once(self):
		item = self.silver_crest(meta=EVERYONE)
		self.stand_in(item, kind="Rate", value=44, minimum=100, maximum=0, title="Stand-in from 100")
		note, lines = self.read_all()
		hundred = [line for line in lines if "from 100" in (line.erpnext_value or "")]
		self.assertEqual([line.source for line in hundred], [woodmart.SOURCE])
		self.assertIn("Wholesale prices found in the store products already brought in: 3.", note)
		self.assertNotIn("only in ERPNext", note)
		# Where WoodMart's discounts cannot be read, B2BKing's tiers list it, for everyone, counted apart.
		note, lines = self.read_all(helper=Helper(None))
		hundred = next(
			line for line in lines if line.source == b2bking.TIER_LINE and line.from_quantity == 100
		)
		self.assertEqual(hundred.agreement, "Only in ERPNext")
		self.assertEqual(hundred.detail, "ERPNext has this quantity price for everyone; the store has none.")
		self.assertIn(
			"Wholesale prices found in the store products already brought in: 3. "
			"Wholesale prices only in ERPNext: 1.",
			note,
		)


class TestARuleNoProductLineShows(WoodMartCase):
	"""F3: before 53532 was matched, the note said "1 rule in use at the store; 0 lines" and no more."""

	def test_a_rule_for_a_product_not_matched_is_listed_with_why_and_what_to_do(self):
		lines, note = self.lines([STAGING_RULE])
		self.assertEqual(len(lines), 1)
		line = lines[0]
		self.assertEqual(
			(line["title"], line["agreement"], line["store_reference"]),
			(f"Rule 54395: {STAGING_TITLE}", "Not Compared", "53532 (rule 54395)"),
		)
		self.assertEqual((line["from_quantity"], line["to_quantity"]), (5, 9))
		self.assertEqual(line["store_value"], f"2.00 {self.home} off each from 5 to 9")
		self.assertEqual(
			line["detail"],
			"Not compared: store product 53532 is not matched to a PIM product with an ERPNext Item, so "
			"ERPNext has nothing to set beside this rule. A PIM Manager matches it to its PIM product in "
			"Store Products (after Bring in products, if it is not listed there), then reads the store's "
			"price rules again.",
		)
		self.assertEqual(note, "WoodMart's quantity discounts: 1 rule in use at the store; 1 line.")

	def test_once_the_product_is_matched_its_own_line_shows_the_rule(self):
		item = self.silver_crest()
		lines, _note = self.lines([STAGING_RULE])
		self.assertEqual([line.get("erpnext_item") for line in lines], [item])
		self.assertEqual(lines[0]["agreement"], "Only at the Store")

	def test_a_product_matched_but_not_brought_in_says_to_bring_products_in(self):
		self.silver_crest(brought_in=False)
		lines, _note = self.lines([STAGING_RULE])
		self.assertEqual(
			lines[0]["detail"],
			"Not compared: store product 53532 is not in the list of store products brought in, so the "
			"store app cannot tell which rule the store uses for it. A PIM Manager or System Manager "
			"presses Bring in products on the Store Connection, then reads the store's price rules again.",
		)

	def test_a_rule_another_comes_before_says_so(self):
		self.silver_crest()
		first = staging_rule(id=54400, title="Ten or more", woodmart_discount_priority="5")
		lines, _note = self.lines([first, STAGING_RULE])
		unseen = next(line for line in lines if line["title"].startswith("Rule 54395"))
		self.assertEqual(
			unseen["detail"],
			"Not compared: at the store another rule comes first for store product 53532, so this rule is "
			"not used for it. That product's line shows the rule the store uses.",
		)

	def test_a_rule_for_a_category_with_no_matched_product_in_it_says_so(self):
		self.silver_crest(categories=(12,))
		cables = staging_rule(
			id=54401, discount_condition=[{"comparison": "include", "type": "product_cat", "query": "77"}]
		)
		lines, _note = self.lines([cables])
		unseen = next(line for line in lines if line["title"].startswith("Rule 54401"))
		self.assertEqual(unseen["store_reference"], "54401")
		self.assertIn(
			"none of the store products matched to a PIM product with an ERPNext Item", unseen["detail"]
		)


class TestTheRulesOwnTitle(WoodMartCase):
	"""F4: the rule's title says "2%" while it gives 2.00 off each; the title was shown nowhere."""

	def test_the_line_shows_woodmarts_title_beside_the_rule_and_the_amount(self):
		item = self.silver_crest()
		line = self.woodmart_line(item=item)
		self.assertEqual(line["store_reference"], f'53532 (rule 54395, "{STAGING_TITLE}")')
		self.assertEqual(line["store_value"], f"2.00 {self.home} off each from 5 to 9")

	def test_a_long_title_is_shortened_and_a_rule_without_one_shows_its_number(self):
		item = self.silver_crest()
		line = self.woodmart_line([staging_rule(title="Bulk " * 40)], item=item)
		self.assertTrue(line["store_reference"].endswith('…")'))
		self.assertLess(len(line["store_reference"]), 140)
		line = self.woodmart_line([staging_rule(title="")], item=item)
		self.assertEqual(line["store_reference"], "53532 (rule 54395)")
		lines, _note = self.lines([dict(DRAFT, title="")])
		self.assertEqual(lines[0]["title"], "Rule 49273")


class TestWhatWasCompared(WoodMartCase):
	"""F6: "the same on both sides" for "2.00 off" against "price 48.00" did not say how."""

	def test_a_price_against_an_amount_off_shows_the_figures_compared(self):
		item = self.silver_crest()
		rule = self.stand_in(item, kind="Rate", value=48)
		line = self.woodmart_line(item=item)
		self.assertEqual(line["agreement"], "Agrees")
		self.assertEqual(
			line["detail"],
			f"from 5 to 9: 48.00 {self.home} each on both sides: the store's 50.00 less 2.00, "
			f'ERPNext\'s price 48.00 (Pricing Rule "{STAND_IN}", {rule}).',
		)

	def test_a_percentage_against_an_amount_off_says_what_each_comes_to(self):
		item = self.silver_crest()
		rule = self.stand_in(item, kind="Discount Percentage", value=2)
		line = self.woodmart_line(item=item)
		self.assertEqual(line["agreement"], "Differs")
		self.assertEqual(
			line["detail"],
			f"from 5 to 9: 2.00 {self.home} off each at the store, 2% off in ERPNext "
			f'(Pricing Rule "{STAND_IN}", {rule}). That is 48.00 {self.home} each at the store '
			f"(50.00 less 2.00) and 49.00 {self.home} each in ERPNext (50.00 less 2%).",
		)

	def test_without_erpnexts_price_it_says_what_is_missing_and_who_adds_it(self):
		"""What is missing, who puts it right, and what comes next (rule 12; the session, 5 Dec 2026)."""
		item = self.silver_crest(erp_price=None)
		self.stand_in(item, kind="Discount Percentage", value=2)
		line = self.woodmart_line(item=item)
		self.assertTrue(
			line["detail"].endswith(
				"The price of one could not be worked out to compare them. ERPNext has no price for the "
				f"item in {erp.PRICE_LIST}. Someone with ERPNext's Sales Master Manager role adds it there "
				"(Selling, Item Price), then a PIM Manager or System Manager reads the store's price rules again."
			),
			line["detail"],
		)
		frappe.db.set_value(CONNECTION, self.connection, "store_price_list", None)
		lines, _note = woodmart.quantity_lines(self.store, client=Helper([STAGING_RULE]))
		self.assertTrue(
			lines[0]["detail"].endswith(
				"The Store Connection has no Price List for the Store's Prices; a System Manager chooses one there."
			)
		)

	def test_without_the_stores_price_it_says_where_that_price_comes_from(self):
		item = self.silver_crest(price="")
		self.stand_in(item, kind="Discount Percentage", value=2)
		line = self.woodmart_line(item=item)
		self.assertTrue(
			line["detail"].endswith(
				"The price of one could not be worked out to compare them. The store product has no price "
				"in the list of store products brought in. Its price comes from the store with Bring in "
				"products: a PIM Manager or System Manager presses it on the Store Connection, then reads "
				"the store's price rules again."
			),
			line["detail"],
		)

	def test_quantities_that_end_elsewhere_are_said(self):
		item = self.silver_crest()
		self.stand_in(item, maximum=10)
		line = self.woodmart_line(item=item)
		self.assertEqual(line["agreement"], "Differs")
		self.assertIn(
			f"from 5 to 9: 2.00 {self.home} off each at the store, 2.00 {self.home} off each in ERPNext",
			line["detail"],
		)
		self.assertIn("The quantities differ: the store from 5 to 9, ERPNext from 5 to 10.", line["detail"])
