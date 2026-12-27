# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Whose turn it is, where several orders wait for the same goods and the shelf cannot serve them all.

Each order used to be held against the whole shelf by itself. With 131 pumps there, an order for 90 and one
for 60 both read "Pack it", and the receipt that brought the last of them said that two orders had all their
goods. The storekeeper packed one of them, met the shortage at the other, and only then was a buyer asked
for what had been missing since the morning (walked on the practice shop, 27 Dec 2026).

Now the pieces of a shelf are given out once, in this order:

1. to orders that are packed: set aside for the customer to collect, or with a draft Delivery Note;
2. what came for an order in its own name (``for_orders.py``) is that order's;
3. by who came first, by the day and hour the customer ordered. An order whose missing pieces are on their
   way keeps the rest of what it needs. One that lacks some, and for which nobody has asked yet, waits for a
   supplier in any case: it holds nobody back whose order can be packed whole today, and what is left after
   them is its own.

Nothing is reserved in ERPNext by this and nothing is refused: it says what is right to do first, and
whoever packs a later order all the same can. Orders the shop took back, closed ones, and goods that came
back and wait for an answer take no part. Where the books have enough for everybody, nobody is asked.
"""

import frappe
from frappe.utils import flt, get_datetime

from cetech_commerce_bridge.one_page import once_a_page

SALES_ORDER = "Sales Order"
STORE_ORDER = "Bridge Store Order"
ENOUGH = 1e-9


def given(places):
	"""``{(sales order, item, warehouse): {pieces, first}}`` for the submitted orders that wait at these
	``(item, warehouse)`` places: how many pieces of that shelf are for the order, and ``first``, the others
	that some are for, whoever comes first leading. Only for places where the books have too few."""
	return _given(tuple(sorted(places))) if places else {}


@once_a_page
def _given(places):
	lines = _waiting(places)
	from cetech_commerce_bridge.guided import checking, for_orders

	own = for_orders._own([line.name for line in lines])
	bins = _held(places)
	found, unchecked = {}, {}
	for place in dict.fromkeys((line.item, line.warehouse) for line in lines):
		here = [line for line in lines if (line.item, line.warehouse) == place]
		for line in here:
			mine = own.get((line.name, line.item)) or frappe._dict()
			if mine.came and (line.company, line.item) not in unchecked:
				standing = checking.standing(line.company, line.item)
				unchecked[(line.company, line.item)] = sum(standing.values())
			# What came and still waits to be checked stands on no shelf yet.
			came = max(flt(mine.came) - unchecked.get((line.company, line.item), 0), 0) + flt(mine.moved)
			line.update(taken=0, came=came, coming=flt(mine.open))
		_give(here, bins.get(place, 0))
		served = [line for line in here if line.taken > ENOUGH]
		for line in here:
			found[(line.name, *place)] = frappe._dict(
				pieces=line.taken,
				first=[
					frappe._dict(name=other.name, number=other.number)
					for other in served
					if other is not line
				],
			)
	return found


def _give(lines, left):
	"""Give out ``left`` pieces of one shelf among the lines that want some, who came first leading."""

	def give(line, wanted, whole=False):
		nonlocal left
		more = max(wanted - line.taken, 0)
		if whole and more > left + ENOUGH:
			return
		more = min(more, left)
		line.taken += more
		left -= more

	for line in lines:
		if line.packed:
			give(line, line.needs)
	for line in lines:
		give(line, min(line.came, line.needs))
	for line in lines:
		give(line, line.needs - line.coming, whole=not line.coming)
	for line in lines:
		give(line, line.needs)


def _waiting(places):
	"""What every submitted order still needs at these places, who came first leading."""
	from cetech_commerce_bridge.guided import came_back, for_orders
	from cetech_commerce_bridge.guided.orders import _packed_drafts

	rows = frappe.db.sql(
		"""select so.name, so.company, so.creation, line.item_code as item, line.warehouse,
			sum(line.stock_qty - line.delivered_qty * coalesce(nullif(line.conversion_factor, 0), 1)) as needs
		from `tabSales Order Item` line join `tabSales Order` so on so.name = line.parent
		where line.item_code in %s and line.warehouse in %s and so.docstatus = 1
			and so.status not in ('Closed', 'Completed') and so.skip_delivery_note = 0
			and line.delivered_by_supplier = 0
		group by so.name, so.company, so.creation, line.item_code, line.warehouse""",
		(tuple({item for item, _place in places}), tuple({place for _item, place in places})),
		as_dict=True,
	)
	rows = [row for row in rows if flt(row.needs) > ENOUGH and (row.item, row.warehouse) in places]
	names = list({row.name for row in rows})
	out = for_orders.taken_back(names) | set(came_back.undecided(names))
	at_the_shop = {
		order.sales_order: order
		for order in frappe.get_all(
			STORE_ORDER,
			filters={"sales_order": ("in", names or [""])},
			fields=["sales_order", "order_number", "date_created", "ready_to_collect_on"],
		)
	}
	packed = _packed_drafts(names)
	for row in rows:
		order = at_the_shop.get(row.name) or frappe._dict()
		row.update(
			number=order.order_number,
			packed=bool(order.ready_to_collect_on or row.name in packed),
			since=get_datetime(order.date_created or row.creation),
		)
	return sorted(
		(row for row in rows if row.name not in out),
		key=lambda row: (row.since, get_datetime(row.creation), row.name),
	)


def _held(places):
	return {
		(row.item_code, row.warehouse): max(flt(row.actual_qty), 0)
		for row in frappe.get_all(
			"Bin",
			filters={
				"item_code": ("in", list({item for item, _place in places})),
				"warehouse": ("in", list({place for _item, place in places})),
			},
			fields=["item_code", "warehouse", "actual_qty"],
		)
	}
