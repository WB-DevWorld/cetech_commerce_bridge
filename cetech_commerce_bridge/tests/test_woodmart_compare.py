# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""WoodMart's quantity discounts beside ERPNext's: what the reading of the staging shop on
5 December 2026 found, put right (`Claude outputs/cb_lanes_2026-12-04/evidence_woodmart_staging/`).

F1 the currencies; F2 one Pricing Rule judged twice; F3 a rule whose product is not matched;
F4 the rule's own title; F6 what "the same on both sides" compared. Then the review of those fixes
(`evidence_review_0133/REVIEW_WOODMART.md`, 5 Dec 2026), point by point as the coordinator decided
them. No store is reached: the rule is the staging shop's real answer through the helper
(`helper_answer_2026-12-05.json`), word for word; the products, items and Pricing Rules are made up
in its likeness.
"""

import copy
import json
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_item, make_mapping, make_model, make_sku

from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_markets import second_company, second_currency
from cetech_commerce_bridge.tests.test_quantity_prices import (
	CONNECTION,
	DRAFT,
	SAMPLE_ANSWER,
	Helper,
	QuantityCase,
	pricing_rule,
)
from cetech_commerce_bridge.woocommerce import b2bking, price_lines, woodmart
from cetech_commerce_bridge.woocommerce.client import NoKey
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
# What both lines say where WoodMart and B2BKing start a price at the same quantity (point 8).
NOT_TRIED = (
	"What the cart charges when both apply has not been tried, so neither line says what a customer "
	"pays there."
)
WRONG_CURRENCY = (
	"If it is the store's own currency that is wrong, whoever looks after the shop puts it right "
	"there; then a PIM Manager or System Manager presses Test the connection on the Store Connection."
)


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

	def stand_in(self, item, kind="Discount Amount", value=2, minimum=5, maximum=9, title=STAND_IN, **extra):
		"""The stand-in Pricing Rule of the reading, for everyone on the item."""
		return pricing_rule(item, minimum, maximum, kind, value, title=title, **extra).name

	def hold(self, number, categories=()):
		"""A store product of the store's own in the list of store products brought in."""
		doc = frappe.get_doc(
			{
				"doctype": "Bridge Store Product",
				"title": f"Store product {number}",
				"external_instance": self.store,
				"store_id": str(number),
				"kind": "Simple",
				"match_status": "Matched",
				"regular_price": "10.00",
				"store_record": json.dumps(
					{"id": number, "type": "simple", "categories": [{"id": c} for c in categories]}
				),
			}
		)
		doc.flags.from_import = True
		doc.insert(ignore_permissions=True)

	def market(self, name, currency):
		"""A market of the tests' company in `currency`, with no price lists."""
		return (
			frappe.get_doc(
				{
					"doctype": "Bridge Market",
					"market_name": name,
					"country": "Ghana",
					"currency": currency,
					"language": "en",
					"order_company": erp.COMPANY,
					"order_warehouse": self.warehouse,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def woodmart_line(self, rules=None, currency=None, item=None):
		lines, _note = self.lines([STAGING_RULE] if rules is None else rules, currency=currency)
		return next(line for line in lines if line.get("erpnext_item") == item)

	def read_all(self, rules=None, helper=None, currency=None):
		"""Read the store's price rules as the button does: B2BKing's rules left out, the helper (or
		`helper`) standing in for the shop. Returns the note and the lines as they were kept."""
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"store_price_list": erp.PRICE_LIST, "store_main_currency": currency or self.home},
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
	"""F1: 2.00 off in USD at the store and 2.00 off in GHS in ERPNext were "the same on both sides".

	The review of 5 Dec 2026, point 4: one Pricing Rule in another currency stopped the whole line,
	and the rules in the store's currency were then judged nowhere. A rule in another currency is
	for another market: it is neither set beside the store's figures nor stops their comparison.
	"""

	def test_a_pricing_rule_in_another_currency_is_for_another_market_and_named_where_a_tier_starts(self):
		item = self.silver_crest()
		rule = self.stand_in(item)
		# The store's prices in another currency than the Pricing Rule's, as staging's on 5 Dec.
		line = self.woodmart_line(currency=self.away, item=item)
		self.assertEqual(line["agreement"], "Only at the Store")
		self.assertEqual(line["store_value"], f"2.00 {self.away} off each from 5 to 9")
		self.assertEqual(line["erpnext_value"], "")
		self.assertEqual(
			line["detail"],
			f"from 5 to 9: 2.00 {self.away} off each at the store; nothing in ERPNext in {self.away}. "
			f'ERPNext\'s quantity price from 5 (Pricing Rule "{STAND_IN}", {rule}) is in {self.home}, '
			f"not in the store's {self.away}, so it is taken to be for another market and is not set "
			"beside the store's quantity price. " + WRONG_CURRENCY,
		)
		# Never "compare them by hand": the store's own currency may be the mistake (point 11).
		self.assertNotIn("by hand", line["detail"])
		# Round C: a price of 48.00 is never "the same" as 50.00 less 2.00 across currencies either.
		frappe.db.set_value(
			"Pricing Rule", rule, {"rate_or_discount": "Rate", "rate": 48, "discount_amount": 0}
		)
		line = self.woodmart_line(currency=self.away, item=item)
		self.assertEqual(line["agreement"], "Only at the Store")
		self.assertIn(f'from 5 (Pricing Rule "{STAND_IN}", {rule}) is in {self.home}', line["detail"])

	def test_rules_in_two_currencies_on_one_item_only_the_stores_is_judged(self):
		"""Point 4: a rule for a Ghana market and one for a Nigeria market on one item."""
		frappe.db.set_value("Currency", "NGN", "enabled", 1)
		item = self.silver_crest()
		# The Nigerian rule is made first, so that its code sorts first, as in the review's case.
		naira = self.stand_in(item, kind="Rate", value=7000, title="Nigeria from 5", currency="NGN")
		cedi = self.stand_in(item)
		line = self.woodmart_line(item=item)
		self.assertEqual(line["agreement"], "Agrees")
		self.assertEqual(line["erpnext_value"], f"2.00 {self.home} off each from 5 to 9")
		self.assertIn(cedi, line["detail"])
		self.assertNotIn(naira, line["detail"])
		# A store in NGN is set beside the NGN rule alone.
		line = self.woodmart_line(currency="NGN", item=item)
		self.assertEqual(line["agreement"], "Differs")
		self.assertEqual(line["erpnext_value"], "price 7000.00 NGN from 5 to 9")
		self.assertIn(naira, line["detail"])
		self.assertNotIn(cedi, line["detail"])

	def test_two_rules_for_other_markets_at_one_quantity_are_named_together(self):
		others = [
			{"from": 5, "rule": "PRLE-0001", "rule_title": "Nigeria from 5", "currency": "NGN"},
			{"from": 5, "rule": "PRLE-0002", "rule_title": "Togo from 5", "currency": "XOF"},
			{"from": 10, "rule": "PRLE-0003", "rule_title": "Nigeria from 10", "currency": "NGN"},
		]
		self.assertEqual(
			price_lines.other_currency_words({"from": 5}, others, "GHS"),
			'ERPNext\'s quantity prices from 5 (Pricing Rule "Nigeria from 5", PRLE-0001; Pricing Rule '
			'"Togo from 5", PRLE-0002) are in NGN, XOF, not in the store\'s GHS, so they are taken to be '
			"for other markets and are not set beside the store's quantity price. " + WRONG_CURRENCY,
		)
		self.assertIsNone(price_lines.other_currency_words({"from": 20}, others, "GHS"))

	def test_a_pricing_rule_for_another_company_is_left_out(self):
		"""Point 4: only the rules for the store's company (its orders are that company's)."""
		frappe.db.set_value(CONNECTION, self.connection, "order_company", erp.COMPANY)
		item = self.silver_crest()
		self.stand_in(item, company=second_company())
		self.assertEqual(self.woodmart_line(item=item)["agreement"], "Only at the Store")
		self.stand_in(item, title="For every company", company=None)
		self.assertEqual(self.woodmart_line(item=item)["agreement"], "Agrees")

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
		self.assertEqual(line["agreement"], "Only at the Store")
		self.assertEqual(self.woodmart_line([percent], item=item)["agreement"], "Agrees")

	def test_a_store_whose_own_currency_is_not_its_markets_is_not_compared(self):
		"""Point 2: a USD shop on a GHS market was compared as GHS. The store's currency is the one it
		reports itself (its main currency, else the one the test read), and while it is not its
		market's, nothing is compared, on WoodMart's lines or B2BKing's."""
		frappe.db.set_value(
			CONNECTION, self.connection, {"store_currency": self.away, "store_main_currency": None}
		)
		self.assertEqual(store_currency(self.store), self.away)
		frappe.db.set_value(CONNECTION, self.connection, "store_main_currency", self.home)
		self.assertEqual(store_currency(self.store), self.home)
		item = self.silver_crest(meta=EVERYONE)
		self.stand_in(item)
		self.stand_in(item, kind="Rate", value=49, minimum=11, maximum=19, title="Stand-in from 11")
		market = self.market("WoodMart Compare Market", self.home)
		frappe.db.set_value(CONNECTION, self.connection, "market", market)
		# The shop reports another main currency than its market's, as staging's USD on 5 Dec.
		_note, lines = self.read_all(currency=self.away)
		self.assertEqual(store_currency(self.store), self.away)
		stop = (
			f"Not compared. This store's main currency is {self.away}, but its market {market} is in "
			f"{self.home}. Nothing is worked out for the store until they agree: a System Manager "
			f"chooses a market in {self.away} on the Store Connection. Ask one. " + WRONG_CURRENCY
		)
		line = next(line for line in lines if line.source == woodmart.SOURCE)
		self.assertEqual((line.agreement, line.detail), ("Not Compared", stop))
		# The store's figures are named in the currency the store itself reports.
		self.assertEqual(line.store_value, f"2.00 {self.away} off each from 5 to 9")
		eleven = next(line for line in lines if line.source == b2bking.TIER_LINE and line.from_quantity == 11)
		self.assertEqual(eleven.agreement, "Not Compared")
		self.assertTrue(eleven.detail.startswith(stop), eleven.detail)
		# Once they agree, the lines are compared again.
		_note, lines = self.read_all(currency=self.home)
		line = next(line for line in lines if line.source == woodmart.SOURCE)
		self.assertEqual(line.agreement, "Agrees")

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
		# Point 3: the price of one could not be worked out, so the two may well agree: Not Compared.
		self.assertEqual(line["agreement"], "Not Compared")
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
		self.assertEqual(hundred.detail, NOT_READ)
		self.assertIn(
			"Wholesale prices found in the store products already brought in: 3. "
			"Wholesale prices only in ERPNext: 1.",
			note,
		)

	def test_b2bkings_line_says_whether_woodmarts_discounts_were_read(self):
		"""Point 7: "the store has none" was said while WoodMart's discounts had not been read."""
		item = self.silver_crest(meta=EVERYONE)
		self.stand_in(item, kind="Rate", value=44, minimum=100, maximum=0, title="Stand-in from 100")

		class NoKeyStore:
			def get(self, path, params=None):
				raise NoKey()

		def hundred(helper):
			_note, lines = self.read_all(helper=helper)
			return next(
				line for line in lines if line.source == b2bking.TIER_LINE and line.from_quantity == 100
			).detail

		self.assertEqual(hundred(Helper(None)), NOT_READ)
		self.assertEqual(hundred(NoKeyStore()), NOT_READ)
		self.assertEqual(
			hundred(Helper([STAGING_RULE], enabled=False)),
			"ERPNext has this quantity price for everyone. B2BKing at the store has none from this "
			"quantity, and WoodMart's quantity discounts are switched off at the store.",
		)

	def test_where_both_start_at_one_quantity_both_lines_say_the_store_has_two_set_ups(self):
		"""Point 8 (Frank's questions 33 and 34): one Pricing Rule judged on both lines, and neither
		verdict is what the cart charges, which has not been tried."""
		item = self.silver_crest(meta=EVERYONE)
		self.stand_in(item, minimum=11, maximum=19, title="Stand-in from 11")
		eleven = staging_rule(
			discount_rules=[
				dict(
					STAGING_RULE["discount_rules"][0],
					_woodmart_discount_rules_from="11",
					_woodmart_discount_rules_to="19",
				)
			]
		)
		_note, lines = self.read_all(rules=[eleven])
		on_woodmart = next(line for line in lines if line.source == woodmart.SOURCE)
		on_b2bking = next(
			line for line in lines if line.source == b2bking.TIER_LINE and line.from_quantity == 11
		)
		self.assertEqual((on_woodmart.agreement, on_b2bking.agreement), ("Agrees", "Differs"))
		self.assertIn(
			"The store has two set-ups at quantity 11 on this product: this WoodMart rule and B2BKing's "
			"price for everyone. " + NOT_TRIED,
			on_woodmart.detail,
		)
		# WoodMart's rule by its title too, as WoodMart's own line names it (the wording check of
		# 0.13.3, F13); a rule with no title by its number.
		self.assertIn(
			"The store has two set-ups at quantity 11 on this product: this B2BKing price for everyone "
			f'and WoodMart\'s rule 54395, "{STAGING_TITLE}". ' + NOT_TRIED,
			on_b2bking.detail,
		)
		_note, lines = self.read_all(rules=[dict(eleven, title="")])
		on_b2bking = next(
			line for line in lines if line.source == b2bking.TIER_LINE and line.from_quantity == 11
		)
		self.assertIn(
			"this B2BKing price for everyone and WoodMart's rule 54395. " + NOT_TRIED, on_b2bking.detail
		)
		# Where they start apart, neither line says so.
		_note, lines = self.read_all()
		self.assertFalse([line for line in lines if "two set-ups" in (line.detail or "")])


NOT_READ = (
	"ERPNext has this quantity price for everyone. B2BKing at the store has none from this quantity; "
	"WoodMart's quantity discounts were not read, so the store may have one there. A PIM Manager or "
	"System Manager sees why on the Store Connection."
)


class TestARuleNoProductLineShows(WoodMartCase):
	"""F3: before 53532 was matched, the note said "1 rule in use at the store; 0 lines" and no more.

	The review of 5 Dec 2026, point 5: three of the reasons were not the true one.
	"""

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
			"Not compared: store product 53532 is not matched to a PIM product, so ERPNext has nothing to "
			"set beside this rule for it. A PIM Manager matches it to its PIM product in Store Products "
			"(after Bring in products, if it is not listed there), then reads the store's price rules again.",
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

	def test_a_rule_for_a_category_says_what_it_is_for_and_the_true_reason(self):
		"""Point 5(b): a matched product not brought in may be under the rule: Bring in products."""
		self.silver_crest(categories=(12,))
		cables = staging_rule(
			id=54401, discount_condition=[{"comparison": "include", "type": "product_cat", "query": "77"}]
		)
		lines, _note = self.lines([cables])
		unseen = next(line for line in lines if line["title"].startswith("Rule 54401"))
		self.assertEqual(unseen["store_reference"], "54401")
		# The tests' store has product 901 matched and never brought in: it may be in category 77.
		self.assertEqual(
			unseen["detail"],
			"Not compared: store product 901 is matched but not in the list of store products brought "
			"in, so the store app cannot tell whether this rule is for it. A PIM Manager or System "
			"Manager presses Bring in products on the Store Connection, then reads the store's price "
			"rules again. At the store this rule is for category 77.",
		)
		# Brought in, and outside category 77: no product comes under the rule.
		self.hold(901, categories=(12,))
		lines, _note = self.lines([cables])
		unseen = next(line for line in lines if line["title"].startswith("Rule 54401"))
		self.assertEqual(
			unseen["detail"],
			"Not compared: none of the store products brought in comes under this rule, so ERPNext has "
			"nothing to set beside it. If the store has products under it, a PIM Manager or System "
			"Manager presses Bring in products on the Store Connection, then reads the store's price "
			"rules again. At the store this rule is for category 77.",
		)
		# In category 77 and matched, it is on its product's line, not here.
		self.product("cable-902", number=902, categories=(77,))
		lines, _note = self.lines([cables])
		self.assertFalse([line for line in lines if line["title"].startswith("Rule 54401")])

	def test_after_a_rule_the_store_app_cannot_follow_it_says_it_cannot_tell(self):
		"""Point 5(a): "another rule comes first" was said where the store app cannot tell."""
		self.silver_crest()
		blue = staging_rule(
			id=54402,
			title="Blue things",
			woodmart_discount_priority="5",
			discount_condition=[{"comparison": "include", "type": "product_attr_term", "query": "3"}],
		)
		lines, _note = self.lines([blue, STAGING_RULE])
		unseen = next(line for line in lines if line["title"].startswith("Rule 54395"))
		self.assertEqual(
			unseen["detail"],
			"Not compared: the store app cannot tell whether this rule is used for store product 53532: "
			"rule 54402, which comes before it at the store, has a condition the store app cannot follow "
			"(by attribute or by a category's sub-categories). Whoever looks after the shop checks both "
			"rules there.",
		)
		# The product's own line says who checks the rule too (rule 12; test sheet line Q.6).
		own = next(line for line in lines if line["store_reference"].startswith("53532 (rule 54402"))
		self.assertEqual(
			own["detail"],
			"Rule 54402 at the store has a condition the store app cannot follow (by attribute or by a "
			"category's sub-categories). Whoever looks after the shop checks the rule there.",
		)
		# Two products: their numbers, not how many (found by the wording check of 0.13.3, whose
		# plural gave "store products 2"; with a rule number as well, it could not be made at all).
		for number in (902, 903):
			self.product(f"cable-{number}", number=number, categories=(77,))
		cables = staging_rule(
			id=54401, discount_condition=[{"comparison": "include", "type": "product_cat", "query": "77"}]
		)
		lines, _note = self.lines([blue, cables])
		unseen = next(line for line in lines if line["title"].startswith("Rule 54401"))
		self.assertIn(
			"the store app cannot tell whether this rule is used for store products 902, 903: rule 54402, "
			"which comes before it at the store, has a condition the store app cannot follow",
			unseen["detail"],
		)

	def test_a_product_matched_without_an_erpnext_item_says_who_gives_it_one(self):
		"""Point 5(c): "a PIM Manager matches it" was said of a product already matched."""
		model = make_model("qty_no_item", "Quantity no item", self.family, no_manufacturer_model=1).name
		make_mapping(self.store, "PIM Product Model", model, "53533", entity_type="product")
		rule = staging_rule(
			discount_condition=[{"comparison": "include", "type": "product", "query": "53533"}]
		)
		lines, _note = self.lines([rule])
		# What `stock.item_of` needs, said whole: the wording check of 0.13.3, F8 ("gives its item its
		# ERPNext Item" did not help a PIM product with no item or several switched on).
		self.assertEqual(
			lines[0]["detail"],
			"Not compared: store product 53533 is matched to a PIM product, but no ERPNext Item is found "
			"through it. The store app needs that PIM product to have exactly one item switched on, with "
			"its ERPNext Item; for a choice, the item matched to that choice needs its ERPNext Item. A PIM "
			"Manager opens that PIM product and puts that right; an Item that ERPNext does not have yet is "
			"added by whoever looks after ERPNext Items. Then a PIM Manager or System Manager reads the "
			"store's price rules again.",
		)
		# Two items switched on, each with its Item: no Item is taken either.
		two = make_model("qty_two_items", "Quantity two items", self.family, no_manufacturer_model=1).name
		for code in ("QTY-TWO-A", "QTY-TWO-B"):
			make_sku(two, make_item(code, item_name=code).name)
		make_mapping(self.store, "PIM Product Model", two, "53534", entity_type="product")
		rule = staging_rule(
			discount_condition=[
				{"comparison": "include", "type": "product", "query": "53533"},
				{"comparison": "include", "type": "product", "query": "53534"},
			]
		)
		lines, _note = self.lines([rule])
		self.assertEqual(
			lines[0]["detail"],
			"Not compared: store products 53533, 53534 are matched to PIM products, but no ERPNext Item is "
			"found through them. The store app needs each of those PIM products to have exactly one item "
			"switched on, with its ERPNext Item; for a choice, the item matched to that choice needs its "
			"ERPNext Item. A PIM Manager opens those PIM products and puts that right; an Item that "
			"ERPNext does not have yet is added by whoever looks after ERPNext Items. Then a PIM Manager "
			"or System Manager reads the store's price rules again.",
		)

	def test_a_named_product_the_rule_does_not_cover_says_so_in_words_of_its_own(self):
		"""The wording check of 0.13.3, F5: "does not take in" read as Take in as new or as imported;
		and "Look at the rule at the store." did not say who does it (the on-screen check)."""
		self.silver_crest()
		# The rule names 53532 and leaves it out again: as WoodMart reads it, it is not for 53532.
		rule = staging_rule(
			discount_condition=[
				{"comparison": "exclude", "type": "product", "query": "53532"},
				{"comparison": "include", "type": "product", "query": "53532"},
			]
		)
		lines, _note = self.lines([rule])
		unseen = next(line for line in lines if line["title"].startswith("Rule 54395"))
		self.assertEqual(
			unseen["detail"],
			"Not compared: as the store app reads this rule, it does not cover store product 53532. "
			"Whoever looks after the shop checks the rule there.",
		)

	def test_a_rule_names_the_store_category_as_the_map_has_it_and_the_kind_as_shown(self):
		"""The wording check of 0.13.3, F10: "category 77" and "products of the kind variable"."""
		self.hold(901, categories=(12,))
		for kind, number, name in (("Category", "77", "Cables"), ("Brand", "12", "Bosch")):
			line = frappe.get_doc(
				{
					"doctype": "Bridge Map Line",
					"external_instance": self.store,
					"kind": kind,
					"shop_key": number,
					"shop_name": name,
				}
			)
			line.flags.from_intake = True
			line.insert(ignore_permissions=True)
		rule = staging_rule(
			id=54403,
			discount_condition=[
				{"comparison": "include", "type": "product_cat", "query": "77"},
				{"comparison": "include", "type": "product_cat", "query": "78"},
				{"comparison": "exclude", "type": "product_brand", "query": "12"},
				{"comparison": "include", "type": "product_type", "product-type-query": "variable"},
				{"comparison": "include", "type": "product_tag", "query": "5"},
			],
		)
		lines, _note = self.lines([rule])
		unseen = next(line for line in lines if line["title"].startswith("Rule 54403"))
		# The Map's name with the store's number beside it; a category The Map has no line for, and
		# a tag, which the store app keeps no name for, by the number alone.
		self.assertTrue(
			unseen["detail"].endswith(
				"At the store this rule is for category Cables (77), category 78, not brand Bosch (12), "
				"products of the kind Variable, tag 5."
			),
			unseen["detail"],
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

	def test_a_line_differs_only_where_something_is_known_to_differ(self):
		"""Point 3: a tier whose price of one cannot be worked out makes the line Not Compared."""
		self.assertEqual(price_lines.line_agreement(["Agrees", "Agrees"]), "Agrees")
		self.assertEqual(price_lines.line_agreement(["Agrees", "Not Compared"]), "Not Compared")
		self.assertEqual(price_lines.line_agreement(["Not Compared", "Only in ERPNext"]), "Differs")
		self.assertEqual(price_lines.line_agreement(["Not Compared", "Differs"]), "Differs")
		item = self.silver_crest(erp_price=None)
		self.stand_in(item, kind="Discount Percentage", value=2)
		self.assertEqual(self.woodmart_line(item=item)["agreement"], "Not Compared")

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


class TestNothingIsCutInTwo(WoodMartCase):
	"""Point 6: In ERPNext was cut at a fixed letter ("price 1048.00" read "price 10"), and What Was
	Found stopped at 1,000 characters without a word."""

	def test_many_tiers_are_cut_between_whole_tiers(self):
		item = self.silver_crest(price="1000.00", erp_price=1000)
		tiers = ((10, 19, 1048), (20, 49, 1000), (50, 99, 990), (100, 199, 980), (200, 0, 970))
		rules = [
			self.stand_in(item, kind="Rate", value=rate, minimum=low, maximum=high, title=f"Big from {low}")
			for low, high, rate in tiers
		]
		whole = [
			f"price {rate:.2f} {self.home} {price_lines.quantities(low, high)}" for low, high, rate in tiers
		]
		line = self.woodmart_line(rules=[], item=item)
		value = line["erpnext_value"]
		self.assertLessEqual(len(value), 140)
		self.assertTrue(value.endswith("; …"), value)
		kept = value[: -len("; …")].split("; ")
		self.assertEqual(kept, whole[: len(kept)])
		self.assertLess(len(kept), len(whole))
		# What Was Found names every Pricing Rule, each whole.
		for rule in rules:
			self.assertIn(rule, line["detail"])

	def test_what_was_found_says_how_many_pricing_rules_it_leaves_out_and_where_they_are(self):
		rules = [f"PRLE-{start:04d}" for start in range(10, 210, 10)]
		parts = [f"from {rule[5:]}: price 9.00 GHS in ERPNext (Pricing Rule {rule})." for rule in rules]
		text = price_lines.lines_within(parts, rules, "SC-1589", length=500)
		said = text.split("\n")
		self.assertLessEqual(len(text), 500)
		self.assertEqual(said[:-1], parts[: len(said) - 1])
		self.assertEqual(
			said[-1],
			f"{len(parts) - len(said) + 1} more of ERPNext's Pricing Rules are left out here, for lack of "
			"room. All of them are in ERPNext under Selling, Pricing Rule, with a filter on the item "
			"SC-1589.",
		)
		self.assertEqual(
			price_lines.lines_within(parts[:2], rules[:2], "SC-1589", length=500), "\n".join(parts[:2])
		)

	def test_a_box_is_cut_after_a_whole_word(self):
		self.assertEqual(price_lines.shorten("price 1048.00 GHS from 10 to 19", 12), "price…")
		self.assertEqual(price_lines.shorten("price 1048.00 GHS from 10 to 19", 19), "price 1048.00 GHS…")
		self.assertEqual(price_lines.shorten("price 9.00", 140), "price 9.00")
