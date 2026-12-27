# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An amount worked out here has no more decimals than its currency."""

import frappe

from cetech_commerce_bridge.amounts import amount_said, digits_of, in_currency
from cetech_commerce_bridge.medusa.quantity_prices import _price_of_one
from cetech_commerce_bridge.medusa.trade_prices import with_tax
from cetech_commerce_bridge.woocommerce.price_lines import AMOUNT_OFF, PERCENT_OFF


class TestAmounts(frappe.tests.UnitTestCase):
	def test_the_decimals_of_a_currency(self):
		self.assertEqual(
			[digits_of(c) for c in ("GHS", "usd", "XOF", "xaf", "KWD", None)], [2, 2, 0, 0, 3, 2]
		)
		self.assertEqual(in_currency("1234.56", "XOF"), 1235)
		self.assertEqual(in_currency("1234.567", "GHS"), 1234.57)

	def test_an_amount_is_said_with_the_name_of_its_currency(self):
		self.assertEqual(amount_said(1250, "GHS"), "GHS 1,250.00")
		self.assertEqual(amount_said("1250.4", "XOF"), "XOF 1,250")
		self.assertEqual(amount_said(None, None), "0.00")

	def test_a_step_price_in_cfa_francs_is_whole(self):
		self.assertEqual(_price_of_one({"kind": PERCENT_OFF, "value": 7}, 2550, "XOF"), 2372)
		self.assertEqual(_price_of_one({"kind": PERCENT_OFF, "value": 7}, 25.50, "GHS"), 23.72)
		self.assertEqual(_price_of_one({"kind": AMOUNT_OFF, "value": 0.6}, 2550, "XOF"), 2549)

	def test_a_price_with_tax_in_cfa_francs_is_whole(self):
		self.assertEqual(with_tax(1999, 18, "XOF"), 2359)
		self.assertEqual(with_tax(19.99, 18, "GHS"), 23.59)
