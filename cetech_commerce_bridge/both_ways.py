# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order that goes both ways: the customer collects a part of it, and the rest is delivered.

A WooCommerce shop with the Delivery Engine lets the customer choose for each product. ERPNext makes one
Sales Order of it, which is right, and nothing on it said which product is collected: the order's page said
"Deliver it", Ready to Collect was refused with "Deliver it as usual", and the draft Delivery Note held all
of it, so that the storekeeper had to know which row to delete (walked on the practice shop, 31 Dec 2026).

The engine writes its record on each line of the order. Here each line of the Sales Order is matched with
the shop's line it was made from (``of_order``), and whoever packs, sets aside, hands over or tells the
customer asks here which goods are meant:

- each part has a Delivery Note of its own (``pack_delivered``, ``pack_collected``), either may be first, and
  the Sales Order is finished once ERPNext counts both;
- Ready to Collect is about the collected part (``collection.py``).

**Nothing is guessed.** Where the Sales Order was changed so that a line can no longer be matched, the order
is not split here (``told`` is false): the page names what the shop's record says of each product, and a
person sees to it. No field, record, status or switch is new: it is read from the store's own record of the
order, so it also holds for orders that were read before this was built. An order of a Medusa store names its
shipping options for the whole order, not for a product, and is never one of these.
"""

import json

import frappe
from frappe import _
from frappe.utils import flt

from cetech_commerce_bridge import sold_by
from cetech_commerce_bridge.one_page import once_a_page
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of

ORDER, SALES_ORDER, NOTE = "Bridge Store Order", "Sales Order", "Delivery Note"
COLLECT, DELIVER = "collect", "deliver"
WAYS = (DELIVER, COLLECT)
HERE = "cetech_commerce_bridge.both_ways."
# ERPNext's own box on a line of the Sales Order.
NOTES = "additional_notes"
TINY = 1e-6
MOST_NAMED = 3


# What the shop's record says
# ---------------------------


def of_order(order):
	"""How an order goes that goes both ways, or None for every other one.

	``lines``: what the shop's record says, each with ``way`` (``collect``, ``deliver`` or None where the
	record does not say), ``name`` and ``quantity``. ``place``: where the customer collects, or None.
	``option``: the delivery they chose for the rest, or None.
	``rows``: the lines of its Sales Order, each with ``name``, ``title``, ``qty``, ``delivered_qty`` and
	``way``. ``told``: whether it is known of each of those rows which way it goes. A person may have taken
	all the goods of one part off the Sales Order: that part has no rows then, and nothing of it is open."""
	if not order or kind_of(order.get("external_instance")) == MEDUSA:
		return None
	return _read(order.external_instance, order.get("store_record") or "", order.get("sales_order") or "")


@once_a_page
def _read(store, store_record, sales_order):
	from cetech_commerce_bridge.woocommerce import delivery

	# Most orders go one way, and their record is not taken apart.
	if delivery.PICKUP not in store_record:
		return None
	try:
		record = json.loads(store_record)
	except ValueError:
		return None
	if not isinstance(record, dict) or set(delivery.fulfilment_choices(record)) != {
		delivery.DELIVERY,
		delivery.PICKUP,
	}:
		return None
	lines, places, options = [], [], []
	for line in record.get("line_items") or []:
		if not isinstance(line, dict) or flt(line.get("quantity")) <= 0:
			continue
		said = delivery.line_record(line)
		choice = said.get("fulfilment_choice")
		lines.append(
			frappe._dict(
				way={delivery.PICKUP: COLLECT, delivery.DELIVERY: DELIVER}.get(choice),
				name=" ".join(str(line.get("name") or "").split()) or _("No name given"),
				quantity=flt(line.get("quantity")),
				line=line,
			)
		)
		if choice == delivery.PICKUP and (place := delivery.pickup_place(said)) and place not in places:
			places.append(place)
		option = " ".join(str(said.get("delivery_offer_public_label") or "").split())
		if choice == delivery.DELIVERY and option and option not in options:
			options.append(option)
	rows = _rows(sales_order)
	_match(store, rows, lines)
	return frappe._dict(
		lines=lines,
		place="; ".join(places) or None,
		option=", ".join(options) or None,
		rows=rows,
		told=bool(rows) and all(row.way for row in rows),
	)


def _rows(sales_order):
	"""The lines of a Sales Order that this company sends itself."""
	if not sales_order:
		return []
	rows = frappe.get_all(
		SALES_ORDER + " Item",
		filters={"parent": sales_order, "parenttype": SALES_ORDER, "delivered_by_supplier": 0},
		fields=["name", *sold_by.FIELDS, "qty", "delivered_qty"],
		order_by="idx asc",
	)
	for row in rows:
		row.title = sold_by.title(row)
	return rows


def _match(store, rows, lines):
	"""Give each row the way of the shop's line it was made from. By its Item first, because a person may
	have added, removed or moved rows; one product bought both ways goes by the order of its rows. A row
	whose Item no line leads to, such as one a person put in place of another, goes by its place in the
	order, where there are as many rows as lines."""
	from cetech_commerce_bridge.woocommerce.orders import _line_item

	for line in lines:
		line.item = _line_item(store, line.line)[0] if rows else None
	for row in rows:
		row.way = None
		same = [line for line in lines if line.item == row.item_code]
		twins = [other for other in rows if other.item_code == row.item_code]
		if len({line.way for line in same}) == 1:
			row.way = same[0].way
		elif same and len(same) == len(twins):
			row.way = same[twins.index(row)].way
	if len(rows) != len(lines):
		return
	codes = {row.item_code for row in rows}
	for row, line in zip(rows, lines, strict=True):
		if row.way is None and line.item not in codes:
			row.way = line.way


# The two parts
# -------------


def part(both, way):
	"""The rows of the Sales Order that go this way."""
	return [row for row in both.rows if row.way == way]


def ways_of(both):
	"""The ways that goods of the Sales Order go: both, unless a person took one part off it."""
	return [way for way in WAYS if part(both, way)]


def names(both, way):
	"""The names of those rows, for whoever asks ERPNext about them."""
	return {row.name for row in part(both, way)}


def share(both, way):
	"""How much of this part ERPNext counts as delivered, of 100, as ``per_delivered`` says it of all."""
	rows = part(both, way)
	wanted = sum(flt(row.qty) for row in rows)
	gone = sum(min(flt(row.delivered_qty), flt(row.qty)) for row in rows)
	return 100.0 if gone + TINY >= wanted else 100.0 * gone / wanted


def is_open(both, way):
	return share(both, way) < 100


def first(both):
	"""The part that comes first where nothing else says so: what is delivered, because somebody waits at home
	for it, then what the customer collects."""
	return DELIVER if is_open(both, DELIVER) else COLLECT


def goods(both, way, left=False):
	"""The goods of one part in words: "2 of Hammer and 1 of Tape". ``left``: only what is still to go."""
	if both.told:
		rows = [
			(flt(row.qty) - (flt(row.delivered_qty) if left else 0), row.title) for row in part(both, way)
		]
	else:
		rows = [(line.quantity, line.name) for line in both.lines if line.way == way]
	said = [_("{0} of {1}").format(f"{count:g}", title) for count, title in rows if count > TINY]
	if len(said) > MOST_NAMED:
		return _("{0} and {1} more").format(", ".join(said[:MOST_NAMED]), len(said) - MOST_NAMED)
	return _("{0} and {1}").format(", ".join(said[:-1]), said[-1]) if len(said) > 1 else "".join(said)


def collected_words(both):
	"""What the customer collects and where, in a sentence."""
	collected = goods(both, COLLECT)
	if both.place:
		return _("The customer collects {0} at {1}.").format(collected, both.place)
	return _("The customer collects {0}.").format(collected)


def words(both):
	"""Which products go which way, in two sentences."""
	delivered = goods(both, DELIVER)
	return " ".join(
		filter(
			None,
			(
				collected_words(both) if goods(both, COLLECT) else None,
				_("To be delivered: {0}.").format(delivered) if delivered else None,
			),
		)
	)


def not_told_words(both):
	"""For a Sales Order whose lines cannot be matched with the shop's any more."""
	return " ".join(
		(
			_("The shop's order goes both ways."),
			words(both),
			_(
				"The lines of the Sales Order were changed since, so the two parts are not kept apart here: make a Delivery Note for each part, and take out the lines of the other one."
			),
		)
	)


def way_of_rows(both, rows):
	"""The way of a Delivery Note with these rows of the Sales Order; None where it holds both, or neither."""
	found = {row.way for row in both.rows if row.name in set(rows)}
	return found.pop() if len(found) == 1 else None


def rows_of_note(note):
	"""``so_detail`` of each row of a Delivery Note."""
	return frappe.get_all(
		NOTE + " Item", filters={"parent": note, "parenttype": NOTE}, pluck="so_detail", distinct=True
	)


def way_of_note(order, note):
	"""How the goods of a saved Delivery Note go: ``collect`` or ``deliver``, or None where the order goes one
	way, the note holds goods of both parts, or it cannot be told."""
	both = of_order(order)
	return way_of_rows(both, rows_of_note(note)) if both and both.told else None


# On the Sales Order
# ------------------


def write_on_sales_order(sales_order, order):
	"""Say on the draft Sales Order which product goes which way: on each line, in ERPNext's own box for notes,
	and in a comment. Nothing else of it is touched. Called for a draft that was just made from an order of a
	WooCommerce shop, before the order knows its Sales Order."""
	both = _read(order.external_instance, order.get("store_record") or "", sales_order.name)
	if not both:
		return
	if both.told and frappe.get_meta(SALES_ORDER + " Item").has_field(NOTES):
		collected = (
			_("The customer collects it at {0}.").format(both.place)
			if both.place
			else _("The customer collects it.")
		)
		for row in both.rows:
			frappe.db.set_value(
				SALES_ORDER + " Item",
				row.name,
				NOTES,
				collected if row.way == COLLECT else _("It is delivered to the customer."),
				update_modified=False,
			)
	sales_order.add_comment(
		"Comment",
		" ".join(
			(
				_("This order goes both ways."),
				frappe.utils.escape_html(words(both)),
				_("Each part gets a Delivery Note of its own."),
			)
		),
	)


# The Delivery Note of each part
# ------------------------------


@frappe.whitelist()
def pack_delivered(source_name, target_doc=None):
	"""ERPNext's own Delivery Note from a Sales Order, not saved, with the goods that are delivered."""
	return _pack(source_name, DELIVER)


@frappe.whitelist()
def pack_collected(source_name, target_doc=None):
	"""The same with the goods that the customer collects."""
	return _pack(source_name, COLLECT)


def press(way):
	"""The function behind Make its Delivery Note for one part."""
	return HERE + ("pack_collected" if way == COLLECT else "pack_delivered")


def _pack(sales_order, way):
	"""The Delivery Note of one part. A draft of it that somebody has begun is opened; what is done is not
	made again (``guided/once.py``). Where the shelf holds only some of it, what is there goes now
	(``guided/part.py``)."""
	from cetech_commerce_bridge.guided import once, shelf
	from cetech_commerce_bridge.guided import part as in_part

	frappe.has_permission(SALES_ORDER, "read", sales_order, throw=True)
	order = order_of(sales_order)
	both = of_order(order)
	if not both or not both.told:
		return in_part.pack(sales_order)
	if begun := begun_note(both, sales_order, way):
		return once.draft(NOTE, begun)
	if not is_open(both, way):
		once.done_already(sales_order)
	note = map_part(sales_order, both, way)
	short = shelf.short([sales_order], names(both, way)).get(sales_order)
	if short:
		in_part.only_what_is_there(note, sales_order, short, names(both, way))
	note.instructions = instructions(order, both, way)
	return note


def begun_note(both, sales_order, way):
	"""The oldest draft Delivery Note that holds goods of this part, or None."""
	wanted = names(both, way)
	return next(
		(
			row.parent
			for row in frappe.get_all(
				NOTE + " Item",
				filters={"against_sales_order": sales_order, "parenttype": NOTE, "docstatus": 0},
				fields=["parent", "so_detail"],
				order_by="creation asc",
			)
			if row.so_detail in wanted
		),
		None,
	)


def map_part(sales_order, both, way):
	"""ERPNext's own mapping, for the rows of one part. It asks for ERPNext's own rights."""
	from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

	return make_delivery_note(sales_order, kwargs={"filtered_children": sorted(names(both, way))})


def instructions(order, both, way):
	"""What the Instructions of the Delivery Note of one part say."""
	from cetech_commerce_bridge.woocommerce import delivery

	if way == COLLECT:
		what = _(
			"These are the goods that the customer collects{0}. The rest of the order is delivered."
		).format(_(" at {0}").format(both.place) if both.place else "")
	else:
		what = " ".join(
			(
				_("These are the goods that are delivered."),
				collected_words(both),
				_("They are not in this parcel."),
			)
		)
	return "\n".join((what, delivery.instructions(order)))


def order_of(sales_order):
	name = frappe.db.get_value(ORDER, {"sales_order": sales_order}, "name")
	return frappe.get_doc(ORDER, name) if name else None
