# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Whether the goods of an order are on the shelf, said before anybody promises or packs them.

The last piece can go at the till while a web order for it still waits: the till never refuses the
customer who has it in hand (``till_warning.py``). The order's page then still said "Submitting it holds
the goods for this customer", and the storekeeper was told to pack what is not there and met ERPNext's
refusal at the Delivery Note. Now the card says so first, with what else is known: what a supplier is
still to bring, and which other store of the same company holds some.

Read from ERPNext's own counts (Bin), which can be wrong: nothing is refused here and every press stays.
For a draft Sales Order the pieces that submitted orders asked for are taken off, as the shops are told
their stock. Among submitted ones that the shelf cannot serve together, who came first comes first
(``turns.py``), so that two orders are not both sent to pack the last piece.

Goods that are truly not there are asked for from here, and the order then waits for them and says how far
they are (``for_orders.py``). What is there can go before the rest (``part.py``).
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.guided import turns

SALES_ORDER = "Sales Order"
NOT_THERE = "not_on_the_shelf"
ENOUGH = 1e-9
# More names than this and nobody reads the sentence.
MOST_NAMED = 2


def short(sales_orders, only=None):
	"""``{sales order: [line]}`` for those that need more than the shelf holds for them. A line has ``item``,
	``title``, ``warehouse``, ``needs``, ``holds``, ``ordered`` (what suppliers still bring there), ``there``
	(what the books have) and ``first`` (the other orders that some of it is for). ``only``: the names of the
	Sales Orders' lines that are asked about, for one part of an order that goes both ways (``both_ways.py``)."""
	names = sorted({name for name in sales_orders if name})
	if not names:
		return {}
	state = dict(
		frappe.get_all(
			SALES_ORDER, filters={"name": ("in", names)}, fields=["name", "docstatus"], as_list=True
		)
	)
	needed = _needed(names, state, only)
	bins = _bins(needed)
	contested = {
		(item, warehouse)
		for (name, item, warehouse) in needed
		if state[name] == 1
		and (held := bins.get((item, warehouse)))
		and flt(held.reserved_qty) > flt(held.actual_qty) + ENOUGH
	}
	given = turns.given(contested)
	found = {}
	for (name, item, warehouse), row in needed.items():
		held = bins.get((item, warehouse)) or frappe._dict()
		holds = there = flt(held.actual_qty)
		mine = given.get((name, item, warehouse))
		if state[name] == 0:
			holds -= flt(held.reserved_qty)
		elif mine:
			holds = mine.pieces
		if holds + ENOUGH < row.needs:
			row.update(
				holds=max(holds, 0),
				ordered=flt(held.ordered_qty),
				there=max(there, 0),
				first=mine.first if mine else [],
			)
			found.setdefault(name, []).append(row)
	return found


def _needed(names, state, only=None):
	"""What is still to go of each stock Item of these orders, from each warehouse."""
	rows = frappe.get_all(
		"Sales Order Item",
		filters={"parent": ("in", names), "parenttype": SALES_ORDER, "delivered_by_supplier": 0},
		fields=[
			"name",
			"parent",
			"item_code",
			"item_name",
			"warehouse",
			"stock_qty",
			"delivered_qty",
			"conversion_factor",
		],
		order_by="parent asc, idx asc",
	)
	if only is not None:
		rows = [row for row in rows if row.name in only]
	stocked = set(
		frappe.get_all(
			"Item",
			filters={"name": ("in", list({row.item_code for row in rows}) or [""]), "is_stock_item": 1},
			pluck="name",
		)
	)
	elsewhere = _ordered_from_a_business([name for name in names if state.get(name) == 0])
	needed = {}
	for row in rows:
		if not row.warehouse or row.item_code not in stocked or (row.parent, row.item_code) in elsewhere:
			continue
		left = flt(row.stock_qty) - flt(row.delivered_qty) * (flt(row.conversion_factor) or 1)
		if left <= ENOUGH:
			continue
		line = needed.setdefault(
			(row.parent, row.item_code, row.warehouse),
			frappe._dict(
				item=row.item_code, title=row.item_name or row.item_code, warehouse=row.warehouse, needs=0
			),
		)
		line.needs += left
	return needed


def _ordered_from_a_business(drafts):
	"""The goods of a draft that its owner supplies order by order (``supply_orders.py``): they are
	never on the shop's shelf before the Sales Order is submitted, and submitting it orders them."""
	from cetech_commerce_bridge.order_tags import has_field
	from cetech_commerce_bridge.supply_orders import OWNER, SUPPLIES, lines_by_owner

	if not drafts or not has_field("Item", OWNER) or not has_field("Company", SUPPLIES):
		return set()
	if not frappe.db.exists("Company", {SUPPLIES: 1}):
		return set()
	return {
		(name, row.item_code)
		for name in drafts
		for rows in lines_by_owner(frappe.get_doc(SALES_ORDER, name)).values()
		for row in rows
	}


def _bins(needed):
	if not needed:
		return {}
	return {
		(row.item_code, row.warehouse): row
		for row in frappe.get_all(
			"Bin",
			filters={
				"item_code": ("in", list({key[1] for key in needed})),
				"warehouse": ("in", list({key[2] for key in needed})),
			},
			fields=["item_code", "warehouse", "actual_qty", "reserved_qty", "ordered_qty"],
		)
	}


def others_come_first(lines):
	"""Whether the shelf has as many as the order needs, and all that is short is for orders that come
	first."""
	return bool(lines) and all(row.first and row.there + ENOUGH >= row.needs for row in lines)


def say_so(card, facts):
	"""The card of an order whose goods are not on the shelf, by the books: that is what is said first.
	The buttons stay, since the books can be wrong and the goods can still come. Whoever may count goods in
	ERPNext gets a press for it (``counting.py``)."""
	sales_order = facts.sales_order
	if not sales_order or sales_order.docstatus > 1 or facts.get("withdrawn") or card.get("tone") == "gray":
		return
	# A payment to check, a question of the shop or an order on hold comes before the goods.
	if card.get("tone") not in ("blue", None) or flt(sales_order.per_delivered) >= 100:
		return
	if cint(sales_order.skip_delivery_note):
		return
	only = facts.get("rows")
	lines = short([sales_order.name], only).get(sales_order.name)
	if not lines:
		return
	from cetech_commerce_bridge.guided import between, counting, for_orders, part

	in_part = None
	packed = next((note.name for note in facts.notes if note.docstatus == 0), None)
	if sales_order.docstatus == 1:
		if packed and (rest := part.of_the_draft(packed, sales_order.name, lines, only)):
			# What is on the draft is there: it goes, and what is missing is the next thing.
			card["why"] = " ".join(filter(None, (card.get("why"), rest)))
			return
		if not others_come_first(lines):
			in_part = part.offer(card, sales_order, lines, facts.kind == "collect", only)
	counts, asks, brings, coming = counting.may_count(), None, None, []
	passes = passing = None
	turn = sales_order.docstatus == 1 and others_come_first(lines)
	# What stands in the books of another company of ours is passed on, not counted a second time.
	others = {} if turn else between.holders(lines, sales_order.company)
	all_theirs = bool(others) and all(row.item in others for row in lines)
	count = counting.button(sales_order.name, turn) if counts else None
	if sales_order.docstatus == 1:
		rows = for_orders.look(sales_order, lines)
		if between.say_so(card, sales_order, (for_orders.button(sales_order.name, rows, turn),)):
			return
		if for_orders.say_so(card, sales_order, rows, count):
			return
		passes, passing = between.button(sales_order, rows, others)
		asks, brings = (
			for_orders.button(sales_order.name, rows, turn),
			for_orders.bring_button(sales_order, rows),
		)
		coming = for_orders.on_their_way(rows, sales_order.company)
	card.update(
		tone="orange",
		case=NOT_THERE,
		title=_("Other orders come first for these goods") if turn else _("The goods are not on the shelf"),
	)
	said = [_line(row, sales_order.docstatus == 0) for row in lines[:MOST_NAMED]]
	if len(lines) > MOST_NAMED:
		said.append(_("{0} more of its products are short too.").format(len(lines) - MOST_NAMED))
	said += coming[:MOST_NAMED]
	said += list(filter(None, (_known(row, sales_order.company) for row in lines[:MOST_NAMED])))
	said += between.words(lines[:MOST_NAMED], others)
	if counts and others:
		said.append(_("Count only what belongs to {0}.").format(sales_order.company))
	elif counts and not turn:
		said.append(_("Look on the shelf first, because the books can be wrong. Are they there? Count them."))
	if passing:
		said.append(passing)
	if turn:
		said.append(_what_to_do_meanwhile(asks, brings))
		if counts:
			said.append(_("Are there more on the shelf than the books say? Count them."))
	elif sales_order.docstatus == 0 and all_theirs:
		said.append(_("Check and submit the Sales Order: what comes next is on its page then."))
	elif sales_order.docstatus == 0:
		said.append(
			_(
				"Can they come? Then check and submit the Sales Order: the order's page asks the buyer for them next. If they cannot, agree with the customer, then cancel or refund the order at the shop."
			)
		)
	elif not (all_theirs and passing):
		if not counts:
			said.append(
				_("Look on the shelf first: the count can be wrong, and then the stock is to be counted.")
			)
		said.append(
			_(
				"If they are not there, have them brought from the other store: a storekeeper finds them on the first page, and this order waits. Nothing has to be bought."
			)
			if brings and brings["whole"]
			else _(
				"If they are not there, have what the other store has brought first. What is missing after that is asked for here: a buyer finds it on the first page, and this order waits."
			)
			if brings
			else _(
				"If they are not there, ask for them here: a buyer finds them on the first page, and this order waits. If they cannot come, agree with the customer and cancel or refund the order at the shop."
			)
			if asks
			else _(
				"If they are not there, ask whoever keeps the store whether they can come, or agree with the customer and cancel or refund the order at the shop."
			)
			if frappe.has_permission(SALES_ORDER, "write")
			else _(
				"If they are not there, tell whoever looks after the shop's orders. The customer waits for new goods, or gets the money back at the shop."
			)
		)
	if in_part:
		said.append(in_part)
	if packed and any(row.holds > ENOUGH for row in lines):
		said.append(_("To send only what is there now, lower the quantities on the draft Delivery Note."))
	if sales_order.docstatus == 1:
		for button in card.get("buttons") or []:
			button["minor"] = 1
			if turn and button.get("make_note"):
				button["does"] = _(
					"It packs this order all the same, and the orders that come first wait longer. The goods leave the books when it is submitted."
				)
	# First once the order is the storekeeper's; before that, whoever checks the order submits it.
	# The answers to one question. Counting leads: a wrong count is the commoner reason, and quicker. Where the
	# goods are there and are for other orders, it comes last. To bring goods from another store comes before
	# buying them.
	first = []
	# Where another company of ours has them, to count them is last, and nothing leads where somebody else has
	# to have them passed on.
	order = (brings, asks, count) if turn or others else (count, brings, asks)
	waits = bool(all_theirs and passing and not passes)
	for answer in filter(None, (passes, *order)):
		first.append(dict(answer, minor=1) if first or waits else answer)
	before = card.get("buttons") or []
	card["buttons"] = before + first if sales_order.docstatus == 0 else first + before
	card["why"] = " ".join(said)
	for button in card.get("buttons") or []:
		if sales_order.docstatus == 0 and button.get("doctype") == SALES_ORDER:
			button["does"] = _(
				"It opens the draft. Submitting it puts this customer in line for the goods; it books no money."
			)


def _what_to_do_meanwhile(asks, brings):
	if brings and brings["whole"]:
		return _(
			"Have more brought from the other store: a storekeeper finds them on the first page, and this order waits. Nothing has to be bought."
		)
	if brings:
		return _(
			"Have what the other store has brought first. What is missing after that is asked for here: a buyer finds it on the first page, and this order waits."
		)
	if asks:
		return _(
			"Ask for more here: a buyer finds them on the first page, and this order waits. If they cannot come, agree with the customer and cancel or refund the order at the shop."
		)
	return _("Ask whoever keeps the store whether more can come.")


def named(lines):
	"""For the row of a list: which goods are not there, or None."""
	if not lines:
		return None
	titles = list(dict.fromkeys(row.title for row in lines))
	more = _(" and {0} more").format(len(titles) - MOST_NAMED) if len(titles) > MOST_NAMED else ""
	words = _("for other orders first: {0}") if others_come_first(lines) else _("not on the shelf: {0}")
	return words.format(", ".join(titles[:MOST_NAMED]) + more)


def _line(row, draft):
	words = (
		_("This order needs {0} of {1}. {2} has {3} that no other order has asked for.")
		if draft
		else _("This order needs {0} of {1}. By the books {2} has {3}.")
	)
	said = words.format(
		_count(row.needs), row.title, row.warehouse, _count(row.holds if draft else row.there)
	)
	return " ".join(filter(None, (said, None if draft else after_the_others(row))))


def after_the_others(row):
	"""What the orders that come first leave for this one, in a sentence, or None where there are none."""
	if not row.first or row.there <= ENOUGH:
		return None
	words = (
		_("Those for {0} go first, which leaves {1} for this one.")
		if row.holds > ENOUGH
		else _("Those for {0} go first, which leaves none for this one.")
	)
	return words.format(_who(row.first), _count(row.holds))


def _who(orders):
	names = [
		_("order {0}").format(order.number) if order.number else _("Sales Order {0}").format(order.name)
		for order in orders[:MOST_NAMED]
	]
	if len(orders) > MOST_NAMED:
		return _("{0} and {1} more").format(", ".join(names), len(orders) - MOST_NAMED)
	return _("{0} and {1}").format(*names) if len(names) > 1 else names[0]


def _known(row, company):
	"""Where else some are, in a sentence, or None."""
	said = []
	if row.ordered > ENOUGH:
		said.append(_("{0} more of {1} are on order from a supplier.").format(_count(row.ordered), row.title))
	stores = _other_stores(row, company)
	if stores:
		said.append(
			_("Another store has some: {0}.").format(
				", ".join(f"{store.warehouse} ({_count(store.free)})" for store in stores)
			)
		)
	return " ".join(said) or None


def _other_stores(row, company):
	"""The company's other shops and stores with free pieces, the fullest first. Goods that wait to be
	checked, were turned down, are on the road or are promised elsewhere are free nowhere."""
	from cetech_commerce_bridge import customer_requests

	found = [
		frappe._dict(warehouse=place["warehouse"], title=place["title"], free=flt(place["pieces"]))
		for place in customer_requests.places_of(row.item, company)
		if place["warehouse"] != row.warehouse and place["pieces"] > ENOUGH and not place["wait"]
	]
	return sorted(found, key=lambda place: -place.free)[:MOST_NAMED]


def _count(value):
	return f"{flt(value):g}"
