# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A warehouse for goods that were turned down, that are on the road, or that wait to be checked, is
no shop shelf (26 Dec 2026).

A Store Connection names the warehouses a shop sells from: **Warehouse for Order Lines**, which its
orders take their goods from, **Warehouses Whose Stock the Store Shows**, which are added up into
the stock figure the shop's customers see, and, where one store holds several shops, the **Shop or
Store Its Requests Are For** on a shop's line, where the goods its customers ask for are counted. The buying set-up of CETECH-ERPNext
(`erpnext/buying/buying_setup.py`, step `warehouses`) gives each company two warehouses beside its
Stores that nothing is sold from, "Goods Received, To Check" and "Damaged on Arrival"; its fulfilment
set-up adds "In Transit" and "Returns Quarantine". Chosen on a connection by mistake, such a warehouse
would put goods on offer that are broken, not counted yet or not there.

**What ERPNext itself can tell from a selling warehouse**, without anybody reading a name:

- **Is Rejected Warehouse** is ticked on "Damaged on Arrival" and "Returns Quarantine". ERPNext's own
  pick list never picks from such a warehouse.
- **Warehouse Type Transit** is on "In Transit". ERPNext knows goods on the road by it, and its pick
  list leaves them out too.
- **Warehouse Type Receiving** is on "Goods Received, To Check": goods wait there from the delivery
  until a person has counted and checked them. ERPNext gives that type no rule of its own (it knows
  only Transit); the buying set-up makes the type and puts it on the warehouse, as the sign by which
  this module can tell it from a shelf without reading its name.

A name is never read: a shop may call its shelf anything. So a warehouse called "Goods Received, To
Check" that has no type (a site whose set-up has not run since the type came, or a warehouse made by
hand) is **not refused**, and neither is one a person gave another type.

**The rule.** A warehouse with one of the three signs is refused on a Store Connection, with words
that say why, only where it is **newly chosen**: Warehouse for Order Lines is changed to it, it is added
to the warehouses whose stock the store shows, or a shop's line newly names it for its requests. A connection that already names one is saved as before,
whatever else is changed on it: nothing that works today stops because of this. Nothing is switched
on or off, and no record is changed by it.
"""

import frappe
from frappe import _

TRANSIT = "Transit"
# The type the suite's buying set-up gives "Goods Received, To Check" (CETECH-ERPNext,
# erpnext/buying/buying_setup.py).
RECEIVING = "Receiving"
ORDER_WAREHOUSE = "order_warehouse"
STOCK_WAREHOUSES = "stock_warehouses"
# The lines of a store that holds several shops, and the box on a line (customer_requests.py).
CHANNELS = "medusa_channels"
REQUESTS_WAREHOUSE = "requests_warehouse"
REQUESTS_LABEL = "Shop or Store Its Requests Are For"


def check_connection(connection):
	"""Store Connection, validate: a newly chosen warehouse that nothing is sold from is refused."""
	for label, warehouse in _newly_chosen(connection):
		why = why_no_shelf(warehouse)
		if why:
			frappe.throw(
				_(
					"{0} A shop cannot sell from it, so it cannot be chosen under {1}. Choose the shop or store the goods are sold from."
				).format(why, _(label)),
				frappe.ValidationError,
			)


def why_no_shelf(warehouse):
	"""Why nothing is sold from this warehouse, in words; None when ERPNext shows no sign of it."""
	found = frappe.db.get_value(
		"Warehouse", warehouse, ["is_rejected_warehouse", "warehouse_type"], as_dict=True
	)
	if not found:
		return None
	if found.is_rejected_warehouse:
		return _(
			"{0} is a warehouse for goods that were turned down: Is Rejected Warehouse is ticked on it in ERPNext."
		).format(warehouse)
	if found.warehouse_type == TRANSIT:
		return _(
			"{0} is a warehouse for goods on the road: its Warehouse Type in ERPNext is Transit."
		).format(warehouse)
	if found.warehouse_type == RECEIVING:
		return _(
			"{0} is a warehouse for goods that have arrived and still wait to be counted and checked: its Warehouse Type in ERPNext is Receiving."
		).format(warehouse)
	return None


def _newly_chosen(connection):
	"""``[(the box's name on the form, warehouse)]`` for the warehouses this save puts on the
	connection. One that was there before the save is not among them."""
	before = None if connection.is_new() else connection.get_doc_before_save()
	chosen = []
	order_warehouse = connection.get(ORDER_WAREHOUSE)
	if order_warehouse and (not before or before.get(ORDER_WAREHOUSE) != order_warehouse):
		chosen.append((connection.meta.get_label(ORDER_WAREHOUSE), order_warehouse))
	had = {row.warehouse for row in (before.get(STOCK_WAREHOUSES) or [])} if before else set()
	for row in connection.get(STOCK_WAREHOUSES) or []:
		if row.warehouse and row.warehouse not in had:
			chosen.append((connection.meta.get_label(STOCK_WAREHOUSES), row.warehouse))
	had = {row.get(REQUESTS_WAREHOUSE) for row in (before.get(CHANNELS) or [])} if before else set()
	for row in connection.get(CHANNELS) or []:
		if row.get(REQUESTS_WAREHOUSE) and row.get(REQUESTS_WAREHOUSE) not in had:
			chosen.append((REQUESTS_LABEL, row.get(REQUESTS_WAREHOUSE)))
	return chosen
