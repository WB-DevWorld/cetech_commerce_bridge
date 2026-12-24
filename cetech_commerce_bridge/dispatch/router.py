# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Where each line of a paid order will come from (fulfilment blueprint G5, ADR-0013).

Off until **Plan Each Paid Order** is ticked on Bridge Dispatch Settings. Then, when a Sales Order
of the Company That Delivers is submitted, one comment on it lists each line's route:

- **shelf**: the shop's shelf holds enough, after what is already reserved for other orders;
- **supply per order**: the business that owns the Item supplies the shop order by order
  (its Company has "Supplies the shop per online order" ticked; ``supply_orders.py``);
- **ship direct**: the line is ticked Supplier Delivers to Customer (ERPNext drop shipping);
- **a person decides**: none of these, such as too little on the shelf.

Only a comment: no stock, reservation, order or price changes, and it never stops a submit.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.dispatch import settings
from cetech_commerce_bridge.order_tags import has_field
from cetech_commerce_bridge.supply_orders import OWNER, SUPPLIES

SHELF = "shelf"
SUPPLY = "supply per order"
DIRECT = "ship direct"
PERSON = "a person decides"
SAVEPOINT = "bridge_dispatch_router"


def route(lines, on_shelf, supplying_owners):
	"""[(row, item, qty, owner, direct)] -> [(row, item, qty, route, why)]. No database.

	`on_shelf`: {item: units the shelf may still give}; taken from line by line, so two lines of
	one Item share it. `supplying_owners`: companies that supply the shop per order.
	"""
	left = {item: flt(units) for item, units in (on_shelf or {}).items()}
	plan = []
	for row, item, qty, owner, direct in lines:
		qty = flt(qty)
		if cint(direct):
			plan.append((row, item, qty, DIRECT, _("the supplier delivers it to the customer")))
		elif left.get(item, 0) >= qty:
			left[item] -= qty
			plan.append((row, item, qty, SHELF, _("{0:g} on the shelf").format(left[item] + qty)))
		elif owner and owner in supplying_owners:
			plan.append((row, item, qty, SUPPLY, _("{0} supplies it for this order").format(owner)))
		else:
			plan.append(
				(
					row,
					item,
					qty,
					PERSON,
					_("only {0:g} on the shelf, and no one supplies it per order").format(left.get(item, 0)),
				)
			)
	return plan


def words(plan):
	lines = [_("Where each line comes from (Plan Each Paid Order):")]
	for _row, item, qty, where, why in plan:
		lines.append(f"- {item} x {qty:g}: {where} ({why})")
	if any(where == PERSON for *_rest, where, _why in plan):
		lines.append(
			_("A person decides the lines marked so: wait for stock, buy it in, or tell the customer.")
		)
	return "\n".join(lines)


def plan_for(sales_order):
	"""The plan of a Sales Order, read now. Reads only."""
	doc = frappe.get_doc("Sales Order", sales_order) if isinstance(sales_order, str) else sales_order
	config = settings()
	shelf = config.shelf_warehouse or doc.set_warehouse
	items = sorted({row.item_code for row in doc.items})
	on_shelf = {}
	for item in items:
		bin_row = frappe.db.get_value(
			"Bin",
			{"item_code": item, "warehouse": shelf},
			["actual_qty", "reserved_qty", "reserved_stock"],
			as_dict=True,
		)
		if bin_row:
			# This order's own reservation is in reserved_qty once submitted: give it back.
			mine = sum(
				flt(row.stock_qty) for row in doc.items if row.item_code == item and doc.docstatus == 1
			)
			on_shelf[item] = (
				flt(bin_row.actual_qty) - flt(bin_row.reserved_qty) - flt(bin_row.reserved_stock) + mine
			)
	owners = {}
	if has_field("Item", OWNER):
		owners = dict(
			frappe.get_all("Item", filters={"name": ["in", items]}, fields=["name", OWNER], as_list=True)
		)
	supplying = set()
	if has_field("Company", SUPPLIES):
		supplying = set(frappe.get_all("Company", filters={SUPPLIES: 1}, pluck="name"))
	lines = [
		(
			row.name,
			row.item_code,
			row.stock_qty or row.qty,
			owners.get(row.item_code),
			row.get("delivered_by_supplier"),
		)
		for row in doc.items
	]
	return route(lines, on_shelf, supplying)


def on_sales_order_submit(doc, method=None):
	"""Sales Order, on submit: a comment with the plan, when Plan Each Paid Order is ticked."""
	config = settings()
	if not cint(config.router_enabled) or doc.company != config.company:
		return
	frappe.db.savepoint(SAVEPOINT)
	try:
		doc.add_comment("Comment", words(plan_for(doc)))
	except Exception:
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.log_error(title=f"Bridge: planning {doc.name}")
