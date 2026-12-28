# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A shop's order comes to the same total in ERPNext, to the last pesewa.

ERPNext keeps the price of one piece to two decimals; a shop keeps the total of a line. Three pieces
sold for 10.00 together, because a coupon was shared over them, are 3.33 each and come to 9.99. A
price with its VAT inside does the same: thirty pieces at 10.00 are 260.87 before VAT, and thirty
times 8.70 are 261.00. Until 28 Dec 2026 such an order waited for a person, who could do nothing about
it (WooCommerce always, Medusa from six pesewas on, which nearly every bulk order reaches).

What is lost by rounding the price of one piece is known exactly for each line. When that explains the
difference to the shop's total, but for five pesewas that a shop's own rounding of its taxes can make,
the difference goes on the company's Round Off account, as ERPNext does with its own tax-inclusive
prices. Anything else is no rounding: it stays, and the order waits for a person as before.
"""

import frappe
from frappe import _
from frappe.utils import flt

A_SHOPS_OWN_ROUNDING = 0.05


def to_the_shops_total(sales_order, order, lines):
	"""Bring a draft just made to the total the customer paid. ``lines`` are the order's lines as the shop
	has them (``qty`` and an unrounded ``rate``), in the order of the draft's rows."""
	gap = flt(flt(order.total) - flt(sales_order.grand_total), 2)
	lost = sum(
		flt(line["qty"]) * flt(line["rate"]) - flt(row.amount)
		for row, line in zip(sales_order.items, lines, strict=True)
	)
	if not gap or abs(gap - lost) > A_SHOPS_OWN_ROUNDING + 0.0001:
		return
	account, cost_center = frappe.get_cached_value(
		"Company", sales_order.company, ["round_off_account", "round_off_cost_center"]
	)
	if not account:
		return
	sales_order.append(
		"taxes",
		{
			"charge_type": "Actual",
			"account_head": account,
			"description": _("Rounding, to the total the customer paid"),
			"tax_amount": gap,
			"cost_center": cost_center or order.order_cost_center or sales_order.items[0].cost_center,
		},
	)
	sales_order.save()
