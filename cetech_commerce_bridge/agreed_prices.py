# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods sent or invoiced in parts keep the price their Sales Order agreed.

A customer orders ten and gets the price for ten. When four are sent first, ERPNext looks at the
four, finds no price for so few, and puts the full price on the Delivery Note and on the invoice:
the customer pays more than was agreed, and no message says so (found 25 Dec 2026 with ERPNext
16.60.0). An online order is not touched by it, because the store app writes its prices in without
a pricing rule.

Here a line made from a Sales Order line that had a pricing rule keeps that line's price, or gets it
back where ERPNext took the rule off. A price that a person typed stays. Where every line comes from an
order, the document looks for no pricing rules of its own. Where other goods were added, their own rules
still count; then a part big enough for a smaller step of the same rule gets the price of that step.
Returns are left alone: ERPNext takes their prices from what is returned.
"""

import frappe
from frappe.utils import flt

PRICE_FIELDS = (
	"price_list_rate",
	"margin_type",
	"margin_rate_or_amount",
	"discount_percentage",
	"discount_amount",
	"rate",
)


def keep_agreed_prices(doc, method=None):
	"""Delivery Note and Sales Invoice ``before_validate``."""
	if doc.get("is_return") or doc.get("is_pos") or doc.docstatus:
		return
	rows = doc.get("items") or []
	agreed = _agreed({row.so_detail for row in rows if row.get("so_detail")})
	ours = [row for row in rows if row.get("so_detail") in agreed]
	if not ours:
		return
	for row in ours:
		line = agreed[row.so_detail]
		if _lost_its_rule(row, line):
			row.update({field: line.get(field) for field in PRICE_FIELDS})
		# With a rule named in the line, ERPNext would take the rule's price off.
		row.pricing_rules = None
	if all(row.get("so_detail") for row in rows):
		doc.ignore_pricing_rule = 1


def _agreed(names):
	"""The order lines that a pricing rule gave their price, by name."""
	if not names:
		return {}
	return {
		line.name: line
		for line in frappe.get_all(
			"Sales Order Item",
			filters={"name": ("in", list(names)), "docstatus": 1},
			fields=["name", "uom", "pricing_rules", *PRICE_FIELDS],
		)
		# Kept as a list in JSON; without a rule it is empty or "[]".
		if frappe.parse_json(line.pricing_rules or "[]")
	}


def _lost_its_rule(row, line):
	"""True when the line stands at the full price only because its quantity is smaller now."""
	return (
		row.uom == line.uom
		and flt(row.rate, 6) != flt(line.rate, 6)
		and flt(row.rate, 2) == flt(row.price_list_rate, 2)
		and not flt(row.discount_percentage)
		and not flt(row.discount_amount)
	)
