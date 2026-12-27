# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a customer pays who buys more than the last bulk price ends at.

The owner's rule (Frank, 26 Dec 2026): whoever wants more pieces than the last bulk price is for "can
still go ahead but price at the unit price of the last bulk retail tier", and better prices are for
business customers. ERPNext reads a Pricing Rule that ends at 30 to the letter: the 31st piece brings
the full price back for all of them, at the till and at the desk (seen on the till's screen, 27 Dec
2026: 30 for 324.00, 31 for 372.00).

So the form of such a rule says it, and offers a second rule that goes on at the same price without an
end. Two rules at one price, the second beginning where the first ends, have one meaning only: more may
be bought at this price, and wholesale begins there. That is what a Medusa store is told
(``medusa/quantity_prices.py``, ``goes_on_from``). Nothing is made without a person's press.
"""

import math

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.woocommerce.price_lines import erpnext_tiers

RULE = "Pricing Rule"


def _asked_about(rule):
	"""Whether this is a bulk price that ends: on items, for everyone or for one Customer Group."""
	return bool(
		cint(rule.selling)
		and not cint(rule.disable)
		and rule.apply_on == "Item Code"
		and (rule.price_or_product_discount or "Price") == "Price"
		and (rule.applicable_for or "") in ("", "Customer Group")
		and not rule.get("promotional_scheme")
		and flt(rule.max_qty) > 0
	)


def _ends_for(rule, start):
	"""The rows of the rule whose item no other rule prices from ``start`` pieces, for the same buyers."""
	group = rule.customer_group if rule.applicable_for == "Customer Group" else None
	ends = []
	for row in rule.items:
		tiers = erpnext_tiers(row.item_code, group, rule.for_price_list, rule.company, every_rule=True)
		if not any(
			tier["rule"] != rule.name
			and (tier["unit"] or "") == (row.uom or "")
			and tier["from"] <= start
			and (not tier["to"] or tier["to"] >= start)
			for tier in tiers
		):
			ends.append(row)
	return ends


def _whole(row):
	unit = row.uom or frappe.get_cached_value("Item", row.item_code, "stock_uom")
	return bool(cint(frappe.db.get_value("UOM", unit, "must_be_whole_number")))


@frappe.whitelist()
def above(rule):
	"""For the form of a Pricing Rule: ``{"ends", "start", "may"}`` where the full price comes back after
	it, else None. ``may``: this person can have the price go on with one press."""
	rule = frappe.get_doc(RULE, rule)
	rule.check_permission("read")
	if not _asked_about(rule):
		return None
	start = math.floor(flt(rule.max_qty)) + 1
	ends = _ends_for(rule, start)
	if not ends:
		return None
	whole = all(_whole(row) for row in ends)
	return {
		"ends": flt(rule.max_qty),
		"start": start,
		"may": bool(whole and frappe.has_permission(RULE, "create")),
	}


@frappe.whitelist(methods=["POST"])
def go_on(rule):
	"""The press **Let this price go on**: a second rule at the same price, from the next piece, without an
	end, for the items where nothing follows. ERPNext checks the person's right to make one."""
	rule = frappe.get_doc(RULE, rule)
	rule.check_permission("read")
	start = math.floor(flt(rule.max_qty)) + 1
	ends = _ends_for(rule, start) if _asked_about(rule) else []
	if not ends or not all(_whole(row) for row in ends):
		frappe.throw(_("This price does not end, or another price already follows it. Reload the page."))
	more = frappe.copy_doc(rule)
	more.update(
		{
			"title": _("{0}, above {1}").format(rule.title, cint(rule.max_qty))[:140],
			"min_qty": start,
			"max_qty": 0,
			"items": [{"item_code": row.item_code, "uom": row.uom} for row in ends],
		}
	)
	return more.insert().name
