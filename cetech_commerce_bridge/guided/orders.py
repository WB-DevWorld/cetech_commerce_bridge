# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order's way from paid to handed over: its steps, who did what, and the next task for the
person who looks.

The owner walked staging on 26 Dec 2026 and found that staff hunt for buttons, work out which step
comes next and guess the way back. So every place that shows an order of a shop says the same five
things, from this one function (``path``): which order it is and of which shop and business; its
named steps with what is done and what remains; the one action that comes next and what it does; who
acts when it is somebody else; and the way back. The queue on Orders and Shops, the order's own page
there and the line on ERPNext's forms (Sales Order, Delivery Note, Payment Entry, Sales Invoice) all
ask here, so they cannot disagree.

**No rule and no status is made here.** What may be pressed, and by whom, is decided where it always
was: ``simple.next_step`` for the store order's own buttons (with ``woocommerce/orders.py``,
``collection.py`` and ``paid_orders.py`` behind it), ERPNext's own rights for its documents. This
module reads their answers and the records, and puts them in order:

1. **Order from the shop**: read, and its draft Sales Order made.
2. **Sales Order checked**: a person submits it, or the store app does where Submit a Paid Order by
   Itself is ticked and every rule holds (D79).
3. **Payment booked**: where the shop's connection makes draft Payment Entries (ADR-0010), accounts
   check the draft and submit it. The store app never does. The step is there only when a Payment
   Entry stands against the Sales Order, or the connection makes them.
4. For an order the customer collects (``collection.py`` decides which): **Packed and set aside**,
   the press Ready to Collect, by a person; then **Handed over**, the Delivery Note submitted at the
   counter. For an order that is delivered: **Packed**, its draft Delivery Note; then **Sent out**,
   that note submitted when the goods leave; and **Arrived**, only for an order whose Delivery Note
   an ERPNext Shipment or Delivery Trip names, from the Shipment's Tracking Status or the trip's stop.
   A Shipment that says Returned or Lost is a failed delivery: a person decides what happens next.
   An order that goes both ways (``both_ways.py``) has the steps of both, each part a Delivery Note of
   its own, and either part may be first. The part that comes next leads; the other one is said beside
   it for as long as it is open.
5. **Invoiced**: accounts book the customer's Sales Invoice for the goods that left, or for an order
   with nothing to deliver, and a credit note for goods that came back after it (guided/invoices.py).

Payment and packing do not wait for each other: no rule orders them, so both can be open at once,
each for the person who may do it.

**Who sees it.** The steps of an order hold no customer details. They are shown to a person who may
read the store order, and also to one who may read the ERPNext document they are looking at (a
storekeeper on a Delivery Note, accounts on a Payment Entry) though not the store order itself: the
customer's name and total are then left out. Nothing here gives anyone a right to press: each press
is checked again where it is made.

Viewing is safe: nothing here writes, and opening a step only opens its record.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, format_date, get_datetime, getdate

from cetech_commerce_bridge import (
	address_changes,
	both_ways,
	collection,
	own_limits,
	paid_orders,
	waiting_money,
)
from cetech_commerce_bridge.both_ways import COLLECT, DELIVER
from cetech_commerce_bridge.guided import (
	abroad,
	addresses,
	after_sale,
	between,
	came_back,
	cash,
	changed,
	completed,
	for_orders,
	invoices,
	line_items,
	lowered,
	shelf,
	shop_settings,
	where_to,
	withdrawn,
)
from cetech_commerce_bridge.one_page import once_a_page, one_page
from cetech_commerce_bridge.store_kinds import CONNECTION
from cetech_commerce_bridge.woocommerce.orders import only_a_charge

ORDER = "Bridge Store Order"
SALES_ORDER, DELIVERY_NOTE, PAYMENT_ENTRY, SALES_INVOICE = (
	"Sales Order",
	"Delivery Note",
	"Payment Entry",
	"Sales Invoice",
)
# The ERPNext forms that carry the line of an order of a shop.
SHIPMENT = "Shipment"
RUN = "Bridge Dispatch Run"
# What is asked after the goods left: the order then stands at Support on the whole way.
SUPPORT = (*after_sale.CASES, came_back.CASE, withdrawn.CASE)
FORMS = (SALES_ORDER, DELIVERY_NOTE, PAYMENT_ENTRY, SALES_INVOICE, SHIPMENT, after_sale.CLAIM)
# Those on which goods are packed and sent: they say where the goods go (guided/where_to.py).
GOODS_FORMS = (SALES_ORDER, DELIVERY_NOTE, SHIPMENT)

WAITING = "Waiting"
MADE = "Made"
NEEDS_A_PERSON = "Needs a Person"
NOT_FOR_ERPNEXT = "Not for ERPNext"
DEALT_WITH = "Dealt With by Hand"

# The keys of the steps. `ORDER_STEP` is the store order itself.
ORDER_STEP, CHECKED, PAID, READY, HANDED, PACKED, SENT, ARRIVED, INVOICED = (
	"order",
	"sales_order",
	"payment",
	"ready",
	"handed_over",
	"packed",
	"sent",
	"arrived",
	"invoiced",
)
# The steps of the goods, for an order that is delivered and for one that is collected.
STEPS_OF = {DELIVER: (PACKED, SENT, ARRIVED), COLLECT: (READY, HANDED)}
DONE, HERE, TODO, OPEN, WAITS, BLOCKED = "done", "here", "todo", "open", "waiting", "blocked"
# ERPNext's own words for a Shipment that did not reach the customer.
RETURNED, LOST = "Returned", "Lost"
FAILED_DELIVERY = (RETURNED, LOST)
ON_ITS_WAY = "In Progress"
DELIVERED = "Delivered"

ROWS_ON_LIST = 20
MOST_LOOKED_AT = 500


# The one function
# ----------------


def path(order, lines=(), here=None, way=None):
	"""Where one order stands, for whoever looks: its steps, who did what, the next action and the way
	back.

	``order``: the store order (a Bridge Store Order). The caller has checked that the person may see
	it, through the store order or through the ERPNext document they have open.
	``lines``: what was bought, as ``simple._lines`` gives it, for the page that shows them.
	``here``: ``(doctype, name)`` of the ERPNext document on screen, for its form's line.
	``way``: ``collect`` or ``deliver``, for a Delivery Note that is not saved yet and holds that part of an
	order that goes both ways.

	Returns ``name`` (only for a person who may read the store order), ``sales_order`` (only for one
	who may read it: whoever packs an order presses Ready to Collect by it, ``collection.packs``),
	``number``, ``shop``, ``company``, ``kind`` (``collect`` or ``deliver``; of an order that goes both ways,
	the part that comes next) with ``kind_words``,
	``phase`` (the part of the whole way it stands at: ``fulfilment``, or ``support``),
	``customer`` and ``total`` (only for a person who may read the store order), ``where_to`` (over a
	form about the goods: the delivery the customer chose, who gets it, the place, the phone, their note and
	the paper for the parcel), ``steps`` (each
	``key``, ``label``, ``number``, ``state``, ``note``, ``shown``, and ``record`` when the person may
	open one), ``did`` (sentences), ``next`` (the card ``simple.next_step`` gives, its first button
	named by its outcome, and ``work``: ``accounts``, ``stock`` or ``orders``), ``also`` (what else is open for this person), ``others`` (what waits for
	somebody else), ``back`` and ``queue``.
	"""
	reads_order = bool(frappe.has_permission(ORDER, "read", doc=order.name))
	facts, card, booking, invoicing, also, others, goods = _decide(order, lines, here, way)
	steps = _steps(order, facts, goods, booking, invoicing, here)
	reads_sales_order = bool(
		order.sales_order
		and frappe.db.exists(SALES_ORDER, order.sales_order)
		and frappe.has_permission(SALES_ORDER, "read", doc=order.sales_order)
	)
	goes = (
		here
		and here[0] in GOODS_FORMS
		and not _is_return(here, facts)
		and not _nothing_to_deliver(order, facts.sales_order)
	)
	moved = address_changes.last([order.sales_order]).get(order.sales_order)
	there = where_to.on_form(order, _goods_on(here, facts)) if goes else None
	if there:
		if _goods_on(here, facts) != COLLECT and facts.kind != COLLECT:
			way_there = _on_the_way(facts)
			left = facts.sales_order and flt(facts.sales_order.per_delivered) >= 100
			arrived = left and way_there and way_there[0] == DONE
			there["changed"] = address_changes.words(moved, _day, here, left=left, arrived=arrived)
		there["paper"] = where_to.paper(here, facts.notes)
		said = " ".join(f"{one.get('why')} {one.get('tip')}" for one in (card, *also))
		if there["collected"] and there["collected"] in said:
			# Said once: a card names it, as long as it is still to be handed over.
			there["collected"] = None
	return {
		"name": order.name if reads_order else None,
		"sales_order": order.sales_order if reads_sales_order else None,
		"number": order.order_number,
		"shop": order.store_name or order.external_instance,
		"company": facts.company,
		"kind": facts.kind,
		"kind_words": _kind_words(facts),
		# Where the order stands on the whole way that every page shows on top.
		"phase": "support" if card.get("case") in SUPPORT or facts.get("withdrawn") else "fulfilment",
		"customer": (order.customer_name or None) if reads_order else None,
		"total": _money_of(order) if reads_order else None,
		# For whoever packs and sends: the store order's own page shows it too.
		"where_to": there,
		"steps": steps,
		"did": _did(order, facts, moved),
		"next": card,
		"also": also,
		"others": [line for line in others if line],
		"asks": after_sale.offer(order, facts, here),
		"back": _back(steps, here, order, reads_order),
		"queue": _queue(order, facts, reads_order, invoicing),
	}


def _kind_words(facts):
	if facts.sales_order and cint(facts.sales_order.skip_delivery_note):
		return _("There is nothing to deliver")
	if facts.both or facts.unclear:
		return _("A part is delivered, and the customer collects the rest")
	if facts.kind == COLLECT:
		return _("The customer collects it")
	if facts.abroad:
		return _("It is sent abroad, to {0}").format(facts.abroad)
	return _("It is delivered to the customer")


def _is_return(here, facts):
	"""Whether the Delivery Note on screen brings goods back: they go nowhere from here."""
	rows = [*(facts.get("returns") or []), *(facts.get("return_drafts") or [])]
	return here[0] == DELIVERY_NOTE and any(row.name == here[1] for row in rows)


def _goods_on(here, facts):
	"""Which part of an order that goes both ways the form on screen is about: that of its Delivery Note, what
	is delivered on a courier's Shipment, and on the Sales Order what is still to go, or None for both parts."""
	if not facts.both:
		return None
	if here[0] == SALES_ORDER:
		still = [way for way in both_ways.WAYS if both_ways.is_open(facts.both, way)]
		return still[0] if len(still) == 1 else None
	if here[0] == SHIPMENT:
		return DELIVER
	return next((note.way for note in facts.notes if note.name == here[1]), None) or facts.kind


def _decide(order, lines=(), here=None, way=None):
	"""The next action of an order for the person who looks, and what else is open: the part of
	``path`` that the row of a list needs too. Returns the facts, the card, the booking of the payment,
	the customer's invoice as a task, what else this person may do, sentences on what waits for
	somebody else, and the card of the goods, which says whether this person is the one the goods
	wait for."""
	from cetech_commerce_bridge import simple

	facts = _facts(order, here, way)
	card = simple.next_step(order, lines, facts.kind if facts.both else None)
	over = withdrawn.is_over(order, facts.sales_order)
	facts.withdrawn = over or card.get("case") == simple.WITHDRAWN_AFTER
	# Of an order that goes both ways, the card is about the part that comes next.
	of_card = _of_part(facts, facts.kind) if facts.both else facts
	_name_by_outcome(card, of_card)
	withdrawn.say_so(card, order, facts)
	_not_into_a_refusal(card, facts)
	if not (
		line_items.say_so(card, order, lines)
		or shop_settings.say_so(card, order)
		or came_back.say_so(card, order, facts)
	):
		shelf.say_so(card, of_card)
	second = None if _on_one_part(here, facts) else _other_part(order, facts, lines)
	_say_which_part(card, facts, facts.kind, beside=second)
	where_to.say_so(card, order, facts)
	checks = order.intake_state == NEEDS_A_PERSON and cint(order.payment_problem) and not facts.withdrawn
	known = checks and (
		invoices.refund_is_in_the_books(order, facts) or came_back.after_a_refund(order, facts)
	)
	if checks and not known and not changed.say_so(card, order, facts):
		came_back.before_all_is_sent(card, order, facts)
	if known:
		# The shop's sentence says to change the Sales Order: nothing of it is left to change.
		card.update(title=_("Look at the money the shop gave back"), why=known)
		if card.get("buttons"):
			card["why"] += " " + _("Is that right? Then press The payment is right.")
			if facts.get("back"):
				# Its goods came back: nobody packs them again before somebody says so.
				card["buttons"] = [
					button for button in card["buttons"] if button.get("doctype") != SALES_ORDER
				]
	booking = _booking(order, facts)
	parcel, refund = withdrawn.parcel(order, facts), withdrawn.refund(order, facts)
	facts.refund = refund
	invoicing = invoices.task(order, facts)
	_say_what_left(card, order, facts, invoicing)
	cash.say_so(card, order, facts, invoicing, here)
	failed = _failed_delivery(facts)
	lost = bool(facts.withdrawn and failed and _lost(facts))
	asks = bool((checks or facts.withdrawn) and card.get("buttons") and not lost)
	if failed and facts.both and facts.kind == COLLECT and not asks:
		# The parcel came back while the customer's own part still waits here: both are said.
		second = card
	moving = failed or _still_on_the_way(card, facts)
	also, others = after_sale.claims(facts)
	out = facts.withdrawn and goods_on_the_way(facts)
	if out and out.here and not lost:
		# The shop took the order back: nobody is offered to send its parcel.
		pass
	elif asks and moving is not card:
		# The shop asks something of whoever decides it, while the goods are on their way: that stays first, or
		# the order stands on a list of theirs without a press for it.
		(also if moving["buttons"] else others).append(moving if moving["buttons"] else _then(moving))
	else:
		card = moving
	if second:
		(also if second["buttons"] else others).append(second if second["buttons"] else _then(second))
	if asked := after_sale.card(order, facts):
		if order.intake_state == NEEDS_A_PERSON and card.get("buttons"):
			# What the shop asks comes first; what the customer said stands beside it.
			(also if asked["buttons"] else others).append(asked if asked["buttons"] else _then(asked))
		else:
			card = asked
	goods = card
	form = here[0] if here and here[1] else None
	on_payment = bool(form == PAYMENT_ENTRY and facts.payment and here[1] == facts.payment.name)
	# Accounts have their parts of an order: the payment, money that went back, the invoice. The one whose
	# form is on screen leads. The same for a person who has nothing to press for the goods: their own part
	# of it leads. A parcel that is not sent after all is the storekeeper's.
	for task, on_it in (
		(parcel, form == DELIVERY_NOTE),
		(booking, on_payment),
		(refund, form == PAYMENT_ENTRY and not (booking and on_payment)),
		(invoicing, form == SALES_INVOICE),
	):
		if not task:
			continue
		if not task["mine"]:
			others.append(task["sentence"])
		elif card is goods and (on_it or card.get("aside") or not card.get("buttons")):
			if not over and not (facts.sales_order and cint(facts.sales_order.skip_delivery_note)):
				others.append(_then(card))
			card = task["card"]
		else:
			also.append(task["card"])
	if form:
		card = _on_its_shipment(card, here, facts)
		card = _on_its_return(card, here)
		card = _on_its_invoice(card, here, order, facts, also)
		card = after_sale.on_its_claim(card, here)
		if form == after_sale.CLAIM:
			also = [task for task in also if task["buttons"][0].get("name") != here[1]]
		_act_here(card, here, facts, order)
	papers = [task["card"] for task in (booking, refund, invoicing) if task]
	card["work"] = _whose_work(card, card is goods, papers, form, facts)
	# A claim comes long after the goods; what its form says is about the claim.
	if form != after_sale.CLAIM:
		completed.say_so(card, also, order, facts, goods_on_the_way(facts))
	return facts, card, booking, invoicing, also, others, goods


def _whose_work(card, is_goods, papers, form, facts):
	"""What kind of work the next action is: ``accounts``, ``stock``, or ``orders`` for the order itself.
	Somebody who works through a list is led on to its next row, unless what is left on this order is the
	same kind of work. In a small shop one login holds all three, so rights do not say it."""
	if card.get("case") in SUPPORT:
		return "orders"
	if any(card is paper for paper in papers) or (not is_goods and form in (PAYMENT_ENTRY, SALES_INVOICE)):
		return "accounts"
	submitted = facts.sales_order and facts.sales_order.docstatus == 1
	return "stock" if submitted else "orders"


def _of_part(facts, way):
	"""The facts as they stand for one part of an order that goes both ways: its own Delivery Notes, its own
	lines of the Sales Order (``rows``), and how much of it is delivered."""
	part = frappe._dict(facts)
	part.update(
		kind=way,
		collect=facts.standing if way == COLLECT else None,
		rows=both_ways.names(facts.both, way),
		# A Delivery Note that holds goods of both parts is a note of either.
		notes=[note for note in facts.notes if note.way in (None, way)],
	)
	if facts.sales_order:
		part.sales_order = frappe._dict(facts.sales_order, per_delivered=both_ways.share(facts.both, way))
	return part


def _on_one_part(here, facts):
	"""Whether a Delivery Note that is not submitted yet is on screen, new or saved: whoever has it open does that
	one thing, and what is said of the other part needs no buttons beside it."""
	if not facts.both or not here or here[0] != DELIVERY_NOTE:
		return False
	return not here[1] or any(note.name == here[1] and note.docstatus == 0 for note in facts.notes)


def _say_which_part(card, facts, way, beside=None):
	"""What the card of an order that goes both ways is about, and what the other part is: whoever packs reads
	here which goods stay out of the parcel. ``beside``: the other part's own card, where it stands on the same
	page and names its goods."""
	sales_order = facts.sales_order
	if not sales_order or sales_order.docstatus > 1 or facts.withdrawn or card.get("tone") == "gray":
		return
	if facts.unclear:
		_add_tip(card, both_ways.not_told_words(facts.unclear))
		return
	both = facts.both
	if not both or flt(sales_order.per_delivered) >= 100:
		return
	if sales_order.docstatus == 0:
		_add_tip(card, _("This order goes both ways."), both_ways.words(both))
		return
	if card.get("tone") not in ("blue", None) and not card.get("case"):
		return
	usual = not card.get("case")
	draft = _draft_note(_of_part(facts, way))
	other = COLLECT if way == DELIVER else DELIVER
	if usual and way == DELIVER:
		card["title"] = (
			_("Send out the part that is delivered") if draft else _("Pack the part that is delivered")
		)
		card["why"] = " ".join(
			filter(
				None,
				(_("To be delivered: {0}.").format(both_ways.goods(both, DELIVER, left=True)), card["why"]),
			)
		)
	elif usual and facts.standing and facts.standing.get("open"):
		card["title"] = _("Get the part that the customer collects ready")
	if draft and not draft.way and both_ways.is_open(both, other):
		_add_tip(
			card,
			_("Delivery Note {0} holds goods of both parts.").format(draft.name),
			both_ways.collected_words(both),
			_("Take them out of it, unless all of the order goes at once."),
		)
	elif both_ways.is_open(both, other):
		if beside and other == COLLECT:
			what = _("Leave out what the customer collects.")
		elif other == COLLECT:
			what = both_ways.collected_words(both)
		else:
			what = (
				None
				if beside
				else _("To be delivered: {0}.").format(both_ways.goods(both, DELIVER, left=True))
			)
		_add_tip(
			card, what, _("The other part has a Delivery Note of its own, and either part may be first.")
		)


def _add_tip(card, *words):
	card["tip"] = " ".join(filter(None, (card.get("tip"), *words)))


def _other_part(order, facts, lines=()):
	"""The card of the part that does not come next, for as long as it is open: whoever packs may do it first,
	and the customer may come before the parcel leaves. None for every other order."""
	from cetech_commerce_bridge import simple

	sales_order = facts.sales_order
	if not facts.both or not sales_order or sales_order.docstatus != 1:
		return None
	way = COLLECT if facts.kind == DELIVER else DELIVER
	if (
		facts.withdrawn
		or facts.get("back")
		or order.intake_state not in (MADE, DEALT_WITH)
		or sales_order.status in ("On Hold", "Closed")
		or not both_ways.is_open(facts.both, way)
	):
		return None
	card, part = simple.next_step(order, lines, way), _of_part(facts, way)
	_name_by_outcome(card, part)
	_not_into_a_refusal(card, part)
	shelf.say_so(card, part)
	_say_which_part(card, facts, way)
	# What is said of the other part stands on the card that leads.
	card["tip"] = None
	card["every_button"] = 1
	return card


@frappe.whitelist()
@one_page()
def for_document(
	doctype,
	name=None,
	sales_order=None,
	delivery_note=None,
	return_against=None,
	sales_invoice=None,
	rows=None,
):
	"""The same for the ERPNext form a person has open: a Sales Order, Delivery Note, Payment Entry,
	Sales Invoice or courier's Shipment that belongs to an order of a shop. None for any other
	document, and for a person who may not read that document. It reads only.

	``sales_order``: for a Delivery Note that is not saved yet, the Sales Order it was made from, and ``rows``
	which lines of it.
	``delivery_note``: for a Shipment or an invoice that is not saved yet, the Delivery Note it was made
	from. ``sales_order``: the same for the invoice of an order with nothing to deliver.
	``sales_invoice``: for a Payment Entry that is not saved yet, the invoice it is for.
	``return_against``: for a return of goods or a credit note that is not saved yet, what it is against."""
	if doctype not in FORMS:
		return None
	fresh = not (name and frappe.db.exists(doctype, name))
	if doctype in (SALES_ORDER, SALES_INVOICE) and (
		found := _that_passes_goods_on(doctype, name, sales_order if fresh else None)
	):
		return found
	if doctype == DELIVERY_NOTE and return_against and not (name and frappe.db.exists(doctype, name)):
		return _for_new_return(return_against)
	if doctype == DELIVERY_NOTE and sales_order and not (name and frappe.db.exists(doctype, name)):
		return _for_new_delivery_note(sales_order, frappe.parse_json(rows) if rows else ())
	if doctype == SHIPMENT and delivery_note and not (name and frappe.db.exists(doctype, name)):
		return _for_new_shipment(delivery_note)
	if doctype == SALES_INVOICE and return_against and not (name and frappe.db.exists(doctype, name)):
		return _for_new_credit(return_against, delivery_note)
	if (
		doctype == SALES_INVOICE
		and (delivery_note or sales_order)
		and not (name and frappe.db.exists(doctype, name))
	):
		return _for_new_invoice(delivery_note, sales_order)
	if doctype == PAYMENT_ENTRY and sales_invoice and not (name and frappe.db.exists(doctype, name)):
		return _for_new_payment(sales_invoice)
	if not name or not frappe.db.exists(doctype, name):
		return None
	if not frappe.has_permission(doctype, "read", doc=name):
		return None
	order = order_of(doctype, name)
	if not order:
		return None
	return path(frappe.get_doc(ORDER, order), here=(doctype, name))


def _for_new_delivery_note(sales_order, rows=()):
	"""A Delivery Note just made from the Sales Order and not saved yet: the one thing to do is save it."""
	if not frappe.db.exists(SALES_ORDER, sales_order):
		return None
	if not frappe.has_permission(SALES_ORDER, "read", doc=sales_order):
		return None
	order = order_of(SALES_ORDER, sales_order)
	if not order or not frappe.has_permission(DELIVERY_NOTE, "create"):
		return None
	doc = frappe.get_doc(ORDER, order)
	both = both_ways.of_order(doc)
	both = both if both and both.told else None
	way = both_ways.way_of_rows(both, rows) if both else None
	found = path(doc, here=(DELIVERY_NOTE, None), way=way)
	collects = found["kind"] == COLLECT and (way or not both)
	amount = cash.to_collect(doc)
	per_delivered = frappe.db.get_value(SALES_ORDER, sales_order, "per_delivered")
	in_parts = amount and (cash.goes_in_parts(both, per_delivered) or shelf.short([sales_order]))
	if not both:
		found["others"] = [_then(found["next"]), *found["others"]]
	found["next"] = {
		"tone": "blue",
		"title": _("Save this draft Delivery Note"),
		"why": _(
			"It is made from the Sales Order and not saved yet. Check the quantities against the goods you packed."
		),
		"tip": _(
			"Not paid yet: {0} for the whole order. Once this is saved, the page says how much of it to collect with these goods. Tell whoever brings them, or write it on the paper that goes with the parcel."
		).format(amount)
		if in_parts
		else _(
			"Not paid yet: collect {0} from the customer when the goods are handed over. Tell whoever brings them, or write it on the paper that goes with the parcel."
		).format(amount)
		if amount
		else None,
		"who": None,
		"buttons": [
			{
				"action": "save_here",
				"label": _("Save the draft Delivery Note"),
				"ask": None,
				"does": _(
					"Saving moves no stock. The goods leave stock when it is submitted at the hand-over."
				)
				if collects
				else _("Saving moves no stock. The goods leave stock when it is submitted as they go out."),
			}
		],
	}
	if both:
		_say_what_is_on_it(found["next"], both, way)
	found["back"] = {"label": _("Back to the Sales Order"), "doctype": SALES_ORDER, "name": sales_order}
	return found


def _say_what_is_on_it(card, both, way):
	"""Which part of an order that goes both ways a new Delivery Note holds."""
	if way == COLLECT:
		card["why"] = _(
			"It holds what the customer collects: {0}. It is not saved yet. Check the quantities against the goods you set aside."
		).format(both_ways.goods(both, COLLECT, left=True))
	elif way == DELIVER:
		card["why"] = _(
			"It holds what is delivered: {0}. It is not saved yet. Check the quantities against the goods you packed."
		).format(both_ways.goods(both, DELIVER, left=True))
		if both_ways.is_open(both, COLLECT):
			_add_tip(card, both_ways.collected_words(both), _("They are not on it."))
	else:
		_add_tip(
			card,
			_("It holds goods of both parts."),
			both_ways.collected_words(both),
			_("Take them out of it before you save, unless all of the order goes at once."),
		)


def _for_new_return(delivery_note):
	"""A return of goods just made against a Delivery Note and not saved yet. It is a Delivery Note
	too, and nothing of what the line says about packing fits it."""
	if not frappe.db.exists(DELIVERY_NOTE, delivery_note):
		return None
	if not frappe.has_permission(DELIVERY_NOTE, "read", doc=delivery_note):
		return None
	order = order_of(DELIVERY_NOTE, delivery_note)
	if not order or not frappe.has_permission(DELIVERY_NOTE, "create"):
		return None
	found = path(frappe.get_doc(ORDER, order), here=(DELIVERY_NOTE, None))
	if found["next"].get("case") != after_sale.TAKE_CASE:
		found["others"] = [_then(found["next"]), *found["others"]]
	found["next"] = {
		"tone": "blue",
		"title": _("Check this return and save it"),
		"why": _(
			"It is a return against Delivery Note {0} and not saved yet. Keep the lines of the goods that came back, with how many, and take out a line whose goods did not."
		).format(delivery_note),
		"tip": _("Look at the goods: broken ones do not go back on the shelf."),
		"who": None,
		"buttons": [
			{
				"action": "save_here",
				"label": _("Save the draft return"),
				"ask": None,
				"does": _(
					"Saving moves no stock. The goods are in stock again once the return is submitted."
				),
			}
		],
	}
	if apart := after_sale.broken(found["company"]):
		found["next"]["buttons"].append(apart)
	# The goods come here: where they went, and the paper for the parcel, belong to the Delivery Note.
	found["where_to"] = None
	found["back"] = {
		"label": _("Back to the Delivery Note"),
		"doctype": DELIVERY_NOTE,
		"name": delivery_note,
	}
	return found


def _for_new_shipment(delivery_note):
	"""A courier's Shipment just made from a Delivery Note and not saved yet. ERPNext's form asks for
	four things and names none of them as the next thing to do: the line does."""
	if not frappe.db.exists(DELIVERY_NOTE, delivery_note):
		return None
	if not frappe.has_permission(DELIVERY_NOTE, "read", doc=delivery_note):
		return None
	order = order_of(DELIVERY_NOTE, delivery_note)
	if not order or not frappe.has_permission(SHIPMENT, "create"):
		return None
	found = path(frappe.get_doc(ORDER, order), here=(SHIPMENT, None))
	found["others"] = [_then(found["next"]), *found["others"]]
	found["next"] = {
		"tone": "blue",
		"title": _("Fill in this Shipment and save it"),
		"why": _(
			"It is made from Delivery Note {0} and not saved yet. ERPNext asks for four things: the address the courier collects from, the day of collection, what is in the parcel, and one line under Parcels with its weight and how many there are."
		).format(delivery_note),
		"tip": None,
		"who": None,
		"buttons": [
			{
				"action": "save_here",
				"label": _("Save the draft Shipment"),
				"ask": None,
				"does": _(
					"Saving sends nothing and tells nobody. The goods count as with the courier once the Shipment is submitted."
				),
			}
		],
	}
	found["back"] = {
		"label": _("Back to the Delivery Note"),
		"doctype": DELIVERY_NOTE,
		"name": delivery_note,
	}
	return found


def _for_new_invoice(delivery_note, sales_order):
	"""A Sales Invoice just made from a Delivery Note, or from an order with nothing to deliver, and not
	saved yet; or a credit note from goods that came back (guided/invoices.py)."""
	source = (DELIVERY_NOTE, delivery_note) if delivery_note else (SALES_ORDER, sales_order)
	if not frappe.db.exists(*source) or not frappe.has_permission(source[0], "read", doc=source[1]):
		return None
	order = order_of(*source)
	if not order or not invoices.writes():
		return None
	if delivery_note and frappe.db.get_value(DELIVERY_NOTE, delivery_note, "is_return"):
		card = invoices.new_credit(delivery_note, None, frappe.get_doc(ORDER, order))
	else:
		sent_on = delivery_note and frappe.db.get_value(DELIVERY_NOTE, delivery_note, "posting_date")
		card = invoices.new_invoice(delivery_note, sent_on)
	return _not_saved_yet(order, SALES_INVOICE, card, source)


def _that_passes_goods_on(doctype, name, made_from):
	"""The Sales Order or invoice of another company of ours that passes goods on for an order of a shop
	(guided/between.py): the line of that order, with this document's own next press."""
	asked = (SALES_ORDER, made_from) if made_from else (doctype, name)
	if (
		not asked[1]
		or not frappe.db.exists(*asked)
		or not frappe.has_permission(*asked[:1], "read", doc=asked[1])
	):
		return None
	chain, card = between.on_form(doctype, name, made_from)
	order = order_of(SALES_ORDER, chain.sales_order) if chain else None
	if not order:
		return None
	found = _not_saved_yet(order, doctype, card, (SALES_ORDER, chain.sales_order))
	# This form is a Sales Order or an invoice as well, though not the customer's: the goods are on their way to
	# be packed, and the way back names the order they are for.
	for step in found["steps"]:
		step["shown"] = step["key"] in (PACKED, READY)
	found["back"]["label"] = _("Back to order {0}").format(frappe.db.get_value(ORDER, order, "order_number"))
	return found


def _for_new_credit(sales_invoice, delivery_note):
	"""A credit note just made against an invoice of an order and not saved yet: for the goods of a return
	that is booked, or for money that was given back without goods."""
	if not frappe.db.exists(SALES_INVOICE, sales_invoice):
		return None
	if not frappe.has_permission(SALES_INVOICE, "read", doc=sales_invoice):
		return None
	order = order_of(SALES_INVOICE, sales_invoice)
	if not order or not invoices.writes():
		return None
	came_back = bool(delivery_note and frappe.db.get_value(DELIVERY_NOTE, delivery_note, "is_return"))
	card = invoices.new_credit(
		delivery_note if came_back else None, sales_invoice, frappe.get_doc(ORDER, order)
	)
	source = (DELIVERY_NOTE, delivery_note) if came_back else (SALES_INVOICE, sales_invoice)
	return _not_saved_yet(order, SALES_INVOICE, card, source)


def _for_new_payment(sales_invoice):
	"""A Payment Entry just made from the invoice or the credit note of an order and not saved yet."""
	if not frappe.db.exists(SALES_INVOICE, sales_invoice):
		return None
	if not frappe.has_permission(SALES_INVOICE, "read", doc=sales_invoice):
		return None
	order = order_of(SALES_INVOICE, sales_invoice)
	if not order or not frappe.has_permission(PAYMENT_ENTRY, "create"):
		return None
	comes = not cint(frappe.db.get_value(SALES_INVOICE, sales_invoice, "is_return"))
	return _not_saved_yet(order, PAYMENT_ENTRY, invoices.new_payment(comes), (SALES_INVOICE, sales_invoice))


def _not_saved_yet(order, doctype, card, source):
	"""The line over a document that was just made from another and is not saved: that is the one thing to do,
	and the way back is what it was made from."""
	found = path(frappe.get_doc(ORDER, order), here=(doctype, None))
	found.update(next=card, also=[], others=[])
	found["back"] = {
		"label": _("Back to {0}").format(_step_name({"record": {"doctype": source[0]}, "label": source[1]})),
		"doctype": source[0],
		"name": source[1],
	}
	return found


def order_of(doctype, name):
	"""The store order an ERPNext document belongs to, or None."""
	sales_orders = []
	if doctype == after_sale.CLAIM:
		return after_sale.order_of_claim(name)
	if doctype == SHIPMENT:
		notes = frappe.get_all(
			"Shipment Delivery Note",
			filters={"parent": name, "parenttype": SHIPMENT},
			pluck="delivery_note",
		)
		sales_orders = _against(DELIVERY_NOTE, notes, "against_sales_order")
	elif doctype == SALES_ORDER:
		sales_orders = [name, frappe.db.get_value(SALES_ORDER, name, "amended_from")]
	elif doctype == DELIVERY_NOTE:
		against = frappe.db.get_value(DELIVERY_NOTE, name, "return_against")
		sales_orders = _against(DELIVERY_NOTE, [name, against], "against_sales_order")
	elif doctype == SALES_INVOICE:
		sales_orders = _sold_with([name])
	elif doctype == PAYMENT_ENTRY:
		kept = frappe.db.get_value(ORDER, {"payment_entry": name}, "name") or frappe.db.get_value(
			ORDER, {"refund_entry": name}, "name"
		)
		if kept:
			return kept
		paid = frappe.get_all(
			"Payment Entry Reference",
			filters={
				"parent": name,
				"parenttype": PAYMENT_ENTRY,
				"reference_doctype": ("in", (SALES_ORDER, SALES_INVOICE)),
			},
			fields=["reference_doctype", "reference_name"],
		)
		sales_orders = [row.reference_name for row in paid if row.reference_doctype == SALES_ORDER]
		sales_orders += _sold_with(
			[row.reference_name for row in paid if row.reference_doctype == SALES_INVOICE]
		)
	sales_orders = [one for one in sales_orders if one]
	if not sales_orders:
		return None
	found = frappe.get_all(
		ORDER, filters={"sales_order": ("in", sales_orders)}, pluck="name", order_by="creation asc", limit=1
	)
	return found[0] if found else None


def _sold_with(names):
	"""The Sales Orders whose goods these Sales Invoices and credit notes hold."""
	notes = _against(SALES_INVOICE, names, "delivery_note")
	return [
		*_against(SALES_INVOICE, names, "sales_order"),
		*_against(DELIVERY_NOTE, notes, "against_sales_order"),
	]


def _against(doctype, names, field):
	"""What the lines of these documents were made from: their Sales Orders, or their Delivery Notes."""
	names = [name for name in names if name]
	if not names:
		return []
	found = frappe.get_all(
		f"{doctype} Item", filters={"parent": ("in", names), "parenttype": doctype}, pluck=field
	)
	return list(dict.fromkeys(one for one in found if one))


# What the records say
# --------------------


def _facts(order, here=None, way=None):
	"""Everything the steps are read from, gathered once. Read without asking who looks: the steps of
	an order are the same for everybody, and what a person may open or press is asked separately.
	``here`` and ``way``: which part of an order that goes both ways is on screen (``path``)."""
	facts = frappe._dict(
		sales_order=None,
		notes=[],
		returns=[],
		return_drafts=[],
		payment=None,
		shipments=[],
		shipment_drafts=[],
		stops=[],
		visited=[],
		on_board=False,
		tries=[],
		failed={},
		collect=None,
		invoices=None,
		# An order that goes both ways (both_ways.py), and one of which it is no longer known what goes how.
		both=None,
		unclear=None,
	)
	if both := both_ways.of_order(order):
		facts["both" if both.told else "unclear"] = both
	if order.sales_order:
		facts.sales_order = frappe.db.get_value(
			SALES_ORDER,
			order.sales_order,
			[
				"name",
				"docstatus",
				"status",
				"per_delivered",
				"per_billed",
				"grand_total",
				"skip_delivery_note",
				"company",
				"creation",
				"customer",
				"customer_address",
				"shipping_address_name",
			],
			as_dict=True,
		)
	facts.company = (
		(facts.sales_order and facts.sales_order.company)
		or order.get("order_company")
		or frappe.db.get_value(CONNECTION, order.external_instance, "order_company")
	)
	if facts.sales_order:
		names = _notes_of(order.sales_order)
		rows = (
			frappe.get_all(
				DELIVERY_NOTE,
				filters={"name": ("in", names), "docstatus": ("<", 2)},
				fields=[
					"name",
					"docstatus",
					"is_return",
					"return_against",
					"posting_date",
					"creation",
					"rounded_total",
					"grand_total",
					"per_returned",
				],
				order_by="creation asc",
			)
			if names
			else []
		)
		facts.notes = [row for row in rows if not cint(row.is_return)]
		facts.returns = [row for row in rows if cint(row.is_return) and row.docstatus == 1]
		facts.return_drafts = [row for row in rows if cint(row.is_return) and row.docstatus == 0]
		for row in facts.notes if facts.both else ():
			row.way = both_ways.way_of_rows(facts.both, both_ways.rows_of_note(row.name))
		sent = [row.name for row in facts.notes if row.docstatus == 1]
		facts.invoices = invoices.of_order(facts.sales_order, sent, [row.name for row in facts.returns])
		facts.payment = _payment(order, facts.invoices)
		if sent:
			facts.shipments = _shipments(sent)
			facts.shipment_drafts = _shipments(sent, drafts=True)
			facts.stops = _stops(sent)
			facts.on_board = _on_the_board(
				facts.sales_order.company, [row.posting_date for row in facts.notes if row.docstatus == 1]
			)
			_read_the_riders(facts, sent)
	facts.invoices = facts.invoices or invoices.of_order(None)
	facts.standing = collection.standing(order)
	if facts.both:
		facts.kind = way or _part_that_leads(facts, here)
		facts.collect = facts.standing if facts.kind == COLLECT else None
	else:
		facts.collect = facts.standing
		facts.kind = COLLECT if facts.collect else DELIVER
	facts.abroad = abroad.country(order, facts.company) if facts.both or not facts.collect else None
	# What the customer takes at the counter waits for no rider: the board leaves it out too.
	facts.on_board = facts.on_board and (bool(facts.both) or facts.kind == DELIVER)
	after_sale.read(order, facts)
	# An order that a coupon made free has no money to book, and no draft payment to miss.
	facts.makes_payments = flt(order.total) > 0 and bool(
		cint(frappe.db.get_value(CONNECTION, order.external_instance, "make_payment_entries"))
	)
	return facts


def _part_that_leads(facts, here):
	"""Which part of an order that goes both ways comes next: that of the Delivery Note on screen, until all of
	it has gone; the one that is still open; the one somebody has begun; and what is delivered before what is
	collected, unless only the goods to collect are on the shelf."""
	both, sales_order = facts.both, facts.sales_order
	note = (
		here and here[0] == DELIVERY_NOTE and next((row for row in facts.notes if row.name == here[1]), None)
	)
	still = [way for way in both_ways.WAYS if both_ways.is_open(both, way)]
	if note and note.way and (note.docstatus == 0 or note.way in still):
		return note.way
	if len(still) != 2 or not sales_order or sales_order.docstatus != 1:
		return both_ways.first(both)
	begun = {row.way for row in facts.notes if row.docstatus == 0}
	if len(begun) == 1 and (way := begun.pop()):
		return way
	set_aside = facts.standing and facts.standing.get("ready_on")
	if not begun and not set_aside and _is_short(sales_order, both, DELIVER):
		return DELIVER if _is_short(sales_order, both, COLLECT) else COLLECT
	return DELIVER


def _is_short(sales_order, both, way):
	return bool(shelf.short([sales_order.name], both_ways.names(both, way)))


def _notes_of(sales_order):
	"""The Delivery Notes made from a Sales Order, and the returns against them."""
	names = _from_sales_order(DELIVERY_NOTE, sales_order)
	if names:
		names += frappe.get_all(
			DELIVERY_NOTE, filters={"return_against": ("in", names), "docstatus": ("<", 2)}, pluck="name"
		)
	return list(dict.fromkeys(names))


def _from_sales_order(doctype, sales_order):
	return list(
		dict.fromkeys(
			frappe.get_all(
				f"{doctype} Item",
				filters={"against_sales_order": sales_order, "parenttype": doctype, "docstatus": ("<", 2)},
				pluck="parent",
			)
		)
	)


def _payment(order, found):
	"""The Payment Entry for what the customer paid: the draft the store app made, or another. ERPNext moves
	a payment from the Sales Order to the invoice that takes it off, so both are asked."""
	names = [order.payment_entry] if order.payment_entry else []
	billed = [row.name for row in [*found.booked, *found.drafts] if not cint(row.is_return)]
	for doctype, documents in ((SALES_ORDER, [order.sales_order]), (SALES_INVOICE, billed)):
		if documents:
			names += frappe.get_all(
				"Payment Entry Reference",
				filters={
					"reference_doctype": doctype,
					"reference_name": ("in", documents),
					"docstatus": ("<", 2),
				},
				pluck="parent",
			)
	names = list(dict.fromkeys(names))
	if not names:
		return None
	rows = frappe.get_all(
		PAYMENT_ENTRY,
		filters={"name": ("in", names), "docstatus": ("<", 2), "payment_type": "Receive"},
		fields=["name", "docstatus", "paid_amount", "paid_to_account_currency", "posting_date"],
		order_by="docstatus asc, creation asc",
	)
	return rows[0] if rows else None


def _stops(notes):
	"""The stops of riders' runs (Delivery Trips that are not cancelled) that name these Delivery Notes. The
	trip itself is asked: the rows of a draft that was discarded stay drafts."""
	if not notes:
		return []
	return frappe.db.sql(
		"""select stop.delivery_note, stop.visited, stop.parent, stop.creation, trip.docstatus
		from `tabDelivery Stop` stop join `tabDelivery Trip` trip on trip.name = stop.parent
		where stop.delivery_note in %s and trip.docstatus < 2 order by stop.creation asc""",
		(tuple(notes),),
		as_dict=True,
	)


def _on_the_board(company, days):
	"""True where the Dispatch Board is on for this company (dispatch/, ADR-0013) and was when the goods left:
	a submitted Delivery Note then waits there for a rider's run or a courier."""
	from cetech_commerce_bridge.dispatch import board

	return bool(company) and board.follows(company, days)


def _read_the_riders(facts, sent):
	"""How the deliveries with our own riders went: ``visited`` (the customer has the goods, also where the
	shop said so without a rider), ``tries`` (each one that failed) and ``failed`` (the Delivery Notes whose
	last way out is such a try, with it). ``stops`` keeps the runs that brought the goods or still may."""
	from cetech_commerce_bridge.dispatch import board

	facts.tries = board.tries(sent)
	gave_up = {(row["delivery_note"], row["trip"]) for row in facts.tries}
	facts.stops = [
		row for row in facts.stops if cint(row.visited) or (row.delivery_note, row.parent) not in gave_up
	]
	facts.visited = [row.delivery_note for row in facts.stops if cint(row.visited)]
	facts.visited += [note for note in board.customer_has(sent) if note not in facts.visited]
	again = {row.delivery_note for row in facts.stops}
	for row in facts.tries:
		note = row["delivery_note"]
		with_a_courier = any(
			note in parcel.notes and parcel.creation > row["when"]
			for parcel in [*facts.shipments, *facts.shipment_drafts]
		)
		if note not in again and note not in facts.visited and not with_a_courier:
			facts.failed[note] = row


def _shipments(notes, drafts=False):
	"""The submitted Shipments that carry these Delivery Notes, oldest first, each with ``notes``: the
	ones of these it carries. ``drafts``: the ones not submitted yet instead."""
	carried = {}
	for row in frappe.get_all(
		"Shipment Delivery Note",
		filters={"delivery_note": ("in", notes), "parenttype": "Shipment"},
		fields=["parent", "delivery_note"],
	):
		carried.setdefault(row.parent, []).append(row.delivery_note)
	if not carried:
		return []
	rows = frappe.get_all(
		"Shipment",
		filters={"name": ("in", list(carried)), "docstatus": 0 if drafts else 1},
		fields=["name", "tracking_status", "creation", "modified"],
		order_by="creation asc",
	)
	told = {} if drafts else _told_of([row.name for row in rows])
	for row in rows:
		row.notes = carried[row.name]
		row.told = told.get(row.name, [])
	return rows


def _told_of(names):
	"""What was said about each of these Shipments after it was submitted, oldest first, as
	``(when, who, before, now)``: each change of its Tracking Status in ERPNext's own record of its
	changes. That record is the only place that keeps a delivery that failed once the same Shipment is
	on its way again."""
	told = {}
	if not names:
		return told
	for version in frappe.get_all(
		"Version",
		filters={"ref_doctype": SHIPMENT, "docname": ("in", names), "data": ("like", "%tracking_status%")},
		fields=["docname", "owner", "creation", "data"],
		order_by="creation asc",
	):
		try:
			changed = (json.loads(version.data or "{}") or {}).get("changed") or []
		except ValueError:
			continue
		for row in changed:
			if row and row[0] == "tracking_status" and len(row) >= 3:
				told.setdefault(version.docname, []).append(
					(version.creation, version.owner, row[1] or "", row[2] or "")
				)
	return told


def _failed_before(row):
	"""Whether this Shipment, which is on its way, said before that its delivery failed."""
	return row.tracking_status not in FAILED_DELIVERY and any(
		now in FAILED_DELIVERY for _when, _who, _before, now in row.get("told") or []
	)


# The steps
# ---------


def _steps(order, facts, card, booking, invoicing, here):
	"""The named steps of this order, each with where it stands in words."""
	sales_order = facts.sales_order
	over = facts.get("back") == came_back.OVER
	steps = [_order_step(order, sales_order), _checked_step(order, sales_order, over)]
	if facts.payment or (facts.makes_payments and order.date_paid):
		steps.append(_payment_step(facts, booking))
	after = bool(sales_order and sales_order.docstatus == 1)
	delivered = over or (after and flt(sales_order.per_delivered) >= 100)
	nothing_to_deliver = _nothing_to_deliver(order, sales_order)
	aside = ()
	if facts.both:
		steps += _steps_of_both(order, facts, after, over)
		if len(both_ways.ways_of(facts.both)) == 2:
			aside = STEPS_OF[COLLECT if facts.kind == DELIVER else DELIVER]
	elif facts.kind == COLLECT:
		steps += _collect_steps(order, facts, after, delivered)
	elif not nothing_to_deliver:
		steps += _deliver_steps(facts, after, delivered)
	left = delivered or nothing_to_deliver or facts.get("back") == came_back.CASE
	steps.append(_invoice_step(facts, invoicing, left))
	if facts.get("back"):
		_say_it_came_back(steps, facts)
	_stopped(steps, order, sales_order, facts.get("withdrawn"))
	for_whom = addresses.step_words() if facts.get("address_closed") else card.get("waits_for")
	_mark_current(steps, card, for_whom, aside)
	shown = _one_present(
		steps, _step_of(here, facts) if here else _current(steps, aside), booking, invoicing, bool(here), card
	)
	for number, step in enumerate(steps, start=1):
		step["number"] = number
		step["shown"] = step["key"] == shown
		step["record"] = _may_open(step.pop("opens", None))
		# Where the step stands is said in words, never by its colour alone.
		if not step.pop("gone", False):
			words = state_words(step["state"])
			step["note"] = f"{words}: {step['note']}" if step["note"] else words
	return steps


def _nothing_to_deliver(order, sales_order):
	"""Whether nobody packs anything for this order: its Sales Order says so, also while it is a draft, or
	the shop's order holds a charge and no goods and has none yet."""
	if sales_order:
		return sales_order.docstatus < 2 and bool(cint(sales_order.skip_delivery_note))
	return bool(only_a_charge(frappe.parse_json(order.store_record or "{}")))


def _say_it_came_back(steps, facts):
	"""The goods had left and came back: the steps of the goods say that, and not that they are to be
	packed."""
	keys = (SENT, HANDED)
	if facts.both:
		# Of an order that goes both ways, the part that came back.
		notes = {row.name: row.way for row in facts.notes}
		way = notes.get(facts.returns[-1].return_against) or facts.kind
		keys = STEPS_OF[way][:2]
	last = next(step for step in reversed(steps) if step["key"] in keys)
	for step in steps:
		if step["key"] in (PACKED, READY) and (not facts.both or step["key"] in keys):
			step.update(state=DONE, note=None)
	back = _("it came back on {0}").format(_date(facts.returns[-1].posting_date))
	if facts.back == came_back.OVER:
		last["note"] = _("{0}, and is not sent again").format(back)
	else:
		last.update(state=TODO, note=back)


def _one_present(steps, shown, booking, invoicing, on_form, card):
	"""Only one step says "You are here": the one shown as present. A draft payment or an invoice that
	waits for this person is that step when they have it open, or when nothing of the goods is theirs to
	do; beside a step of the goods that is theirs it is said as one more thing to do. Returns the key
	of the step shown as present."""
	own = [
		step
		for key, task in ((PAID, booking), (INVOICED, invoicing))
		for step in steps
		if task
		and task["mine"]
		and not task.get("taken_back")
		and step["key"] == key
		and step["state"] == OPEN
	]
	goods = any(step["state"] == HERE for step in steps)
	if card.get("buttons") and not any(task and task["card"] is card for task in (booking, invoicing)):
		# A question of the shop leads, such as a refund to look at: its step is the one shown.
		goods = goods or any(step["state"] == BLOCKED for step in steps)
	# What a customer came back about has no step of its own: no other one is shown as the present one.
	goods = goods or card.get("case") in after_sale.CASES
	lead = next(
		(step for step in own if step["key"] == shown and card.get("case") not in after_sale.CASES), None
	)
	if not lead and own and not (on_form or goods):
		lead = own[0]
	if lead:
		lead["state"] = HERE
		shown = lead["key"]
	for step in steps:
		if step["state"] == HERE and step["key"] != shown:
			# The note of a step is half a sentence of its own ("when the goods leave", "the customer has
			# not come yet"): in brackets it reads right behind "you do this next", whatever it says.
			mine = _("you do this next")
			step.update(state=TODO, note=f"{mine} ({step['note']})" if step["note"] else mine)
	if any(step["state"] == HERE for step in steps):
		for step in own:
			if step["state"] == OPEN:
				too = _("its draft waits for you too") if step["key"] == PAID else _("this waits for you too")
				step.update(state=TODO, note=too)
	return shown


def _current(steps, aside=()):
	"""The step an order stands at, for its own page: the first of the goods that is not done, or the
	last one when all are. ``aside``: the steps of the part that does not come next."""
	for step in steps:
		if step["state"] != DONE and step["key"] != PAID and step["key"] not in aside:
			return step["key"]
	return steps[-1]["key"]


def state_words(state):
	return {
		DONE: _("Done"),
		HERE: _("You are here"),
		TODO: _("To do"),
		OPEN: _("Open"),
		WAITS: _("Waiting"),
		BLOCKED: _("Blocked"),
	}[state]


def _step(key, label, state=TODO, note=None, opens=None):
	return {"key": key, "label": label, "state": state, "note": note, "opens": opens}


def _order_step(order, sales_order):
	step = _step(ORDER_STEP, _("Order from the shop"), opens=(ORDER, order.name))
	state = order.intake_state
	if state == NOT_FOR_ERPNEXT:
		step.update(state=BLOCKED, note=_("cancelled at the shop"))
	elif cint(order.payment_problem) and state != DEALT_WITH:
		step.update(state=BLOCKED, note=_("its payment needs checking"))
	elif state == NEEDS_A_PERSON:
		step.update(state=BLOCKED, note=_("it needs help"))
	elif sales_order or state == DEALT_WITH:
		step.update(state=DONE, note=_("read on {0}").format(_short(order.first_seen_on or order.creation)))
	elif state == WAITING and not _is_paid(order):
		step.update(state=WAITS, note=_("not paid yet at the shop"))
	else:
		step.update(note=_("its draft Sales Order is still to make"))
	return step


def _checked_step(order, sales_order, over=False):
	"""``over``: goods came back, and somebody said that nothing more is sent."""
	step = _step(CHECKED, _("Sales Order checked"))
	if not sales_order:
		return step
	step["opens"] = (SALES_ORDER, sales_order.name)
	if sales_order.docstatus == 2:
		step.update(state=BLOCKED, note=_("its Sales Order was cancelled"))
	elif sales_order.docstatus == 1:
		by_itself = order.self_submit_result == paid_orders.SUBMITTED
		step.update(
			state=DONE,
			note=_("submitted by the store app") if by_itself else _("submitted"),
		)
		if over:
			step["note"] = _("submitted, and closed after goods came back")
		elif sales_order.status in ("On Hold", "Closed"):
			step.update(state=BLOCKED, note=_("on hold") if sales_order.status == "On Hold" else _("closed"))
	elif order.self_submit_result == paid_orders.LEFT:
		step["note"] = _("a draft, left for a person to check")
	elif _may_submit_itself(order):
		step["note"] = _("a draft. The store app looks at it within five minutes")
	else:
		step["note"] = _("a draft to check")
	return step


def _may_submit_itself(order):
	"""True while the store app may still submit this order's draft by itself (``paid_orders.py``)."""
	return bool(
		not order.self_submit_on
		and order.intake_state == MADE
		and order.date_paid
		and paid_orders.is_on(order.external_instance)
		and paid_orders._placed_since(order)
	)


def _payment_step(facts, booking):
	step = _step(PAID, _("Payment booked"))
	payment = facts.payment
	if not payment:
		step["note"] = _("after the Sales Order is submitted")
		if facts.sales_order and facts.sales_order.docstatus == 1:
			step.update(
				state=OPEN,
				note=_("no draft was made. The Sales Order's comments say why"),
			)
		return step
	step["opens"] = (PAYMENT_ENTRY, payment.name)
	if payment.docstatus == 1:
		step.update(state=DONE, note=_("booked on {0}").format(_date(payment.posting_date)))
		if facts.get("refund") and facts.refund.get("note"):
			step.update(state=OPEN, note=facts.refund["note"])
	elif booking and booking.get("taken_back"):
		step.update(state=OPEN, note=_("the shop cancelled or refunded this order"))
	elif booking and booking["mine"]:
		step.update(state=OPEN, note=_("its draft waits for you"))
	elif booking and booking.get("waits"):
		step.update(state=WAITS, note=_("until it is clear whether the order is cancelled"))
	else:
		step.update(state=WAITS, note=_("for accounts to book it"))
	return step


def _invoice_step(facts, invoicing, gone):
	"""``gone``: whether everything of the order has left, or there is nothing to deliver on it."""
	step = _step(INVOICED, _("Invoiced"))
	found = facts.invoices
	last = next((row for row in reversed([*found.booked, *found.drafts])), None)
	if last:
		step["opens"] = (SALES_INVOICE, (found.drafts or [last])[0].name)
	if invoicing:
		if invoicing["mine"]:
			step.update(state=OPEN, note=invoicing["note"])
		else:
			step.update(state=WAITS, note=invoicing.get("waits") or _("for accounts"))
	elif invoices.done(found, gone):
		sold = [row for row in found.booked if not cint(row.is_return)] or found.booked
		step.update(state=DONE, note=_("booked on {0}").format(_date(sold[-1].posting_date)))
	elif found.to_write or found.services:
		step["note"] = _("once its payment is booked")
	elif found.booked:
		step["note"] = _("part of it is invoiced. The rest once it has left")
	else:
		step["note"] = _("once the goods have left")
	return step


def _steps_of_both(order, facts, after, over):
	"""The steps of an order that goes both ways: first those of what is delivered, then those of what the
	customer collects, always in this order. A part that a person took off the Sales Order has none."""
	steps = []
	for way in both_ways.ways_of(facts.both):
		part = _of_part(facts, way)
		done = over or (after and not both_ways.is_open(facts.both, way))
		if way == DELIVER:
			steps += _deliver_steps(part, after, done)
		else:
			steps += _collect_steps(order, part, after, done)
	names = {PACKED: _("Packed, to deliver"), READY: _("Set aside, to collect")}
	for step in steps:
		step["label"] = names.get(step["key"], step["label"])
	return steps


def _collect_steps(order, facts, after, delivered):
	found = facts.collect or {}
	ready = _step(READY, _("Packed and set aside"), opens=(ORDER, order.name))
	handed = _step(HANDED, _("Handed over"))
	note = _draft_note(facts) or _last_note(facts)
	if note:
		handed["opens"] = (DELIVERY_NOTE, note.name)
	if found.get("ready_on"):
		ready.update(state=DONE, note=_("ready since {0}").format(_date(found["ready_on"])))
	elif delivered:
		# Handed over without the press: nobody said it was set aside, and it is gone all the same.
		ready.update(state=DONE, note=_("handed over without Ready to Collect"))
	elif after:
		ready["note"] = _("to pack and set aside")
	if delivered:
		handed.update(state=DONE, note=_handed_words(facts, _("handed over on {0}")))
	elif found.get("waits"):
		if found.get("late"):
			handed["note"] = _("past its last day to collect, {0}").format(_date(found["collect_by"]))
		elif found.get("collect_by"):
			handed["note"] = _("last day to collect {0}").format(_date(found["collect_by"]))
		else:
			handed["note"] = _("the customer has not come yet")
	return [ready, handed]


def _deliver_steps(facts, after, delivered):
	packed = _step(PACKED, _("Packed"))
	sent = _step(SENT, _("Sent out"))
	draft, last = _draft_note(facts), _last_note(facts)
	if facts.notes:
		packed["opens"] = (DELIVERY_NOTE, (draft or last).name)
		sent["opens"] = (DELIVERY_NOTE, (draft or last).name)
	part = after and flt(facts.sales_order.per_delivered) > 0
	if delivered:
		packed.update(state=DONE)
		sent.update(state=DONE, note=_handed_words(facts, _("sent out on {0}")))
	elif draft:
		packed.update(state=DONE, note=_("draft Delivery Note made"))
		sent["note"] = _("when the goods leave")
	elif part:
		packed["note"] = _("part of it is sent. The rest is still to pack")
	steps = [packed, sent]
	way = _on_the_way(facts)
	if way:
		step = _step(ARRIVED, _("Arrived"), state=way[0], note=way[1])
		if facts.shipments:
			step["opens"] = ("Shipment", facts.shipments[-1].name)
		elif facts.stops:
			step["opens"] = _run_of(facts)
		steps.append(step)
	return steps


def _on_the_way(facts):
	"""How the goods that left stand, as ``(state, words)``, from what ERPNext keeps: a rider's run (a
	Delivery Trip, whose stop the rider marks), a courier's Shipment and its Tracking Status, or the
	Dispatch Board where it is on. None for an order that none of them names: nothing then says
	whether the customer has the goods, and the order has no step for it."""
	sent = _still_out(facts)
	drafts = facts.get("shipment_drafts")
	shipments = _shipments_out(facts)
	if not sent or not (shipments or facts.stops or facts.on_board or facts.failed or drafts):
		return None
	gave_up = _failed_with_a_rider(facts)
	if gave_up:
		return BLOCKED, _("the rider could not deliver it: {0}").format(gave_up["why"])
	statuses = [row.tracking_status for row in shipments]
	if statuses and statuses[-1] in FAILED_DELIVERY and not (facts.visited or _with_a_rider_since(facts)):
		return BLOCKED, _("its Shipment says {0}. The delivery failed").format(_(statuses[-1]))
	arrived = set(facts.visited)
	# The last Shipment that carried a Delivery Note says where its goods are: a delivery that failed
	# and was sent again has arrived once the second Shipment says Delivered.
	last = {}
	for row in shipments:
		for note in row.get("notes") or sent:
			last[note] = row.tracking_status
	arrived.update(note for note in sent if last.get(note) == DELIVERED)
	if arrived.issuperset(sent):
		return DONE, _("the customer has it")
	if any(_failed_before(row) for row in shipments):
		return WAITS, _("with the courier again, after a delivery that failed")
	if _with_a_rider_since(facts) and facts.tries:
		return WAITS, _("on a rider's run again, after a delivery that failed")
	if facts.stops:
		if all(not row.docstatus for row in facts.stops):
			return WAITS, _("on a rider's run that has not left yet")
		return WAITS, _("on a rider's run")
	if shipments:
		return WAITS, _("with the courier")
	if drafts:
		return WAITS, _("not with the courier yet: their Shipment is a draft")
	return WAITS, _("on the Dispatch Board, for a rider's run or a courier")


def goods_on_the_way(facts):
	"""Where goods are that left the books and that the customer does not have: ``words``, and ``here`` where no
	rider and no courier has them. None once the customer has them, and where nothing says."""
	way = _on_the_way(facts)
	if not way or way[0] == DONE:
		return None
	taken = facts.stops or facts.shipments or facts.get("shipment_drafts")
	return frappe._dict(words=way[1], here=way[0] == BLOCKED or not taken)


def _run_of(facts):
	"""The page of the run that has the goods, or ERPNext's trip where somebody made it there."""
	trip = facts.stops[-1].parent
	return (RUN if frappe.db.exists(RUN, trip) else "Delivery Trip", trip)


def _failed_with_a_rider(facts):
	"""The last delivery with a rider that failed, of goods that are still out, or None."""
	out = set(_still_out(facts))
	return next((row for note, row in facts.failed.items() if note in out), None)


def _with_a_rider_since(facts):
	"""Whether a rider's run has the goods, and no courier was given them after it."""
	last = max((row.creation for row in facts.shipments), default=None)
	return any(not cint(row.visited) and (last is None or row.creation > last) for row in facts.stops)


def _back_after_failing(facts):
	"""The Delivery Notes whose delivery failed and whose goods were then booked back into stock with
	a return: nothing of them is on its way any more. The order is packed and sent anew, as its Sales
	Order says, and what happened stays in "Everything so far"."""
	back = {row.get("return_against") for row in facts.get("returns") or []}
	last = {}
	for row in facts.shipments:
		for note in row.get("notes") or []:
			last[note] = row.tracking_status
	return {note for note in back if note and (last.get(note) in FAILED_DELIVERY or note in facts.failed)}


def _still_out(facts):
	"""The submitted Delivery Notes whose goods did not come back after a failed delivery, and were not all
	brought back by the customer: the Dispatch Board leaves those out too (board._nobody_took)."""
	back = _back_after_failing(facts)
	return [
		row.name
		for row in facts.notes
		# Of an order that goes both ways, what the customer took at the counter was never on its way.
		if row.docstatus == 1
		and row.name not in back
		and row.get("way") != COLLECT
		and flt(row.get("per_returned")) < 100
	]


def _shipments_out(facts):
	"""The Shipments that carry goods which are still out, oldest first."""
	out = set(_still_out(facts))
	return [row for row in facts.shipments if not row.get("notes") or out & set(row.notes)]


def _draft_note(facts):
	return next((row for row in facts.notes if row.docstatus == 0), None)


def _last_note(facts):
	sent = [row for row in facts.notes if row.docstatus == 1]
	return sent[-1] if sent else None


def _handed_words(facts, words):
	last = _last_note(facts)
	return words.format(_date(last.posting_date)) if last else None


def _stopped(steps, order, sales_order, withdrawn=False):
	"""An order that goes no further says so on every step that was still to come. Its money is another matter:
	a payment that came in and went back is still to be written down."""
	steps = [step for step in steps if not (step["key"] == PAID and step["state"] == OPEN)]
	gone = order.intake_state == NOT_FOR_ERPNEXT or bool(sales_order and sales_order.docstatus == 2)
	if not gone and withdrawn:
		# Its Sales Order still stands, and nothing more is to be packed or handed over for it.
		for step in steps:
			if step["state"] in (TODO, WAITS, OPEN):
				step.update(state=BLOCKED, note=_("the shop cancelled or refunded this order"))
		return
	if not gone:
		return
	for step in steps:
		if step["state"] in (TODO, WAITS, OPEN):
			step.update(state=TODO, note=_("Not done: the order was cancelled"), gone=True)


def _mark_current(steps, card, for_whom=None, aside=()):
	"""The first step of the goods that is not done is where the order stands: "you are here" when this
	person has the next action, "waiting" when somebody else has. A step that is blocked keeps its
	word. The payment and the invoice have their own words: they are the part of accounts.

	A press that only takes something back is not the next action: with nothing else to press, the
	step waits for somebody else. ``for_whom``: who that is in a few words, where the card says it at
	length. ``aside``: the steps of the part of an order that goes both ways that does not come next."""
	for step in steps:
		if step["state"] == DONE or step["key"] in (PAID, INVOICED, *aside) or step.get("gone"):
			continue
		if step["state"] == TODO:
			mine = any(not button.get("minor") for button in card.get("buttons") or [])
			step["state"] = HERE if mine else WAITS
			if step["state"] == WAITS and (for_whom or card.get("who")):
				step["note"] = for_whom or card["who"]
		return


def _step_of(here, facts):
	"""Which step the document on screen is."""
	doctype, name = here
	if doctype == SALES_ORDER:
		return CHECKED
	if doctype == PAYMENT_ENTRY:
		return PAID
	if doctype == DELIVERY_NOTE:
		if facts.kind == COLLECT:
			return HANDED
		note = next((row for row in facts.notes if row.name == name), None)
		return PACKED if not name or (note and note.docstatus == 0) else SENT
	if doctype == SHIPMENT:
		return ARRIVED
	if doctype == SALES_INVOICE:
		return INVOICED
	return None


def _may_open(record):
	"""The record of a step, for a person who may read it; else None."""
	if not record or not record[1]:
		return None
	doctype, name = record
	if not frappe.has_permission(doctype, "read", doc=name):
		return None
	return {"doctype": doctype, "name": name}


# The next action
# ---------------


def _name_by_outcome(card, facts):
	"""A button that only opens a record is named by what the person goes there to do. The buttons
	that press something keep the names the staff guide and the full page use."""
	draft = _draft_note(facts)
	sales_order = facts.sales_order
	for button in card.get("buttons") or []:
		if button.get("action") != "open":
			button["does"] = _what_a_press_does(button.get("action")) or button.get("does")
			if button.get("action") == "not_ready_after_all":
				# Taking it back is the rarer press. It is never drawn as the one thing to do, also
				# where it is the only button this person has.
				button["minor"] = 1
			continue
		if facts.get("withdrawn"):
			# The shop took the order back: what undoes it here is said by guided/withdrawn.py.
			continue
		if (
			draft
			and button.get("doctype") == SALES_ORDER
			and sales_order
			and sales_order.docstatus == 1
			and sales_order.status not in ("On Hold", "Closed")
			and frappe.has_permission(DELIVERY_NOTE, "read", doc=draft.name)
		):
			# Its Delivery Note is already made as a draft: that one is used, not a second one.
			button.update(doctype=DELIVERY_NOTE, name=draft.name)
			made = _("Its Delivery Note is made as a draft. Submit it when the goods go.")
			if facts.kind == COLLECT:
				# What the card says about collecting stays; the draft is said beside it.
				card["tip"] = card.get("tip") or made
			else:
				card["why"] = made
		if button.get("doctype") == DELIVERY_NOTE and draft and button.get("name") == draft.name:
			button["label"] = _hand_over_label(facts)
			button["does"] = _hand_over_does(facts)
		elif button.get("doctype") == SALES_ORDER and sales_order and sales_order.docstatus == 0:
			button["label"] = _("Check and submit the Sales Order")
			button["does"] = (
				_("It opens the draft. Submitting it books no money.")
				if cint(sales_order.skip_delivery_note)
				else _(
					"It opens the draft. Submitting it holds the goods for this customer; it books no money."
				)
			)
		elif button.get("doctype") == SALES_ORDER and sales_order and sales_order.docstatus == 1:
			if (
				sales_order.status in ("On Hold", "Closed")
				or flt(sales_order.per_delivered) >= 100
				or not frappe.has_permission(DELIVERY_NOTE, "create")
			):
				continue
			# ERPNext's own "Create, Delivery Note" of the Sales Order, in one press from wherever the
			# order is looked at. The note opens filled in, and is the person's to check and save.
			button.update(
				action="make_note",
				make_note=1,
				label=_("Make its Delivery Note"),
				does=_(
					"It opens a new Delivery Note, filled in from the Sales Order. It is a draft: nothing leaves stock yet."
				),
			)
			if card.get("why") == _("On the Sales Order, choose Create, then Delivery Note."):
				card["why"] = _("Pack the goods. Then make its Delivery Note.")
			if facts.get("rows") is not None:
				button["part"] = both_ways.press(facts.kind)
				if facts.kind == COLLECT:
					# Both parts may be open on one page, so the two buttons do not share a name.
					button["label"] = _("Make the Delivery Note for what they collect")
				button["does"] = (
					_(
						"It opens a new Delivery Note with the goods that the customer collects, and nothing else. It is a draft: nothing leaves stock yet."
					)
					if facts.kind == COLLECT
					else _(
						"It opens a new Delivery Note with the goods that are delivered, and nothing else. It is a draft: nothing leaves stock yet."
					)
				)
			if facts.kind == DELIVER and _back_after_failing(facts):
				# What to agree with the customer comes before a second try.
				card["title"] = _("Send it again")
				card["why"] = _(
					"The delivery failed and the goods are back in stock. Agree a new delivery with the customer, pack the goods and make a new Delivery Note. If they no longer want them, cancel and refund the order at the shop."
				)


def _not_into_a_refusal(card, facts):
	"""A button that makes, saves or submits the order's Delivery Note is taken off for a login that
	ERPNext would refuse there, because it may not read the customer's address (``guided/addresses.py``).
	The card says who does it instead. What needs no address stays: Ready to Collect, and whatever is
	this person's on the store order."""
	sales_order = facts.sales_order
	buttons = card.get("buttons") or []
	for_the_note = [
		button
		for button in buttons
		if button.get("make_note")
		or button.get("action") == "delivery_note"
		or button.get("doctype") == DELIVERY_NOTE
	]
	if not for_the_note or not sales_order or sales_order.docstatus != 1:
		return
	if not addresses.of_selling(sales_order):
		return
	card["buttons"] = [button for button in buttons if not any(button is one for one in for_the_note)]
	card["who"] = addresses.delivery_note_words()
	facts.address_closed = True


def _what_a_press_does(action):
	"""What a press on the order's own page does, in a sentence, as its function says it."""
	return {
		"make": _(
			"It makes the draft Sales Order from the shop's order. Nothing is held or booked until that draft is submitted."
		),
		"accept_payment": _(
			"It records that you checked the payment and what you checked. The order then goes on."
		),
		"deal_with": _(
			"It records what you did by hand and takes the order off the lists. Nothing is made from it."
		),
		"delivery_note": _("It makes the draft Delivery Note. Nothing leaves stock until it is submitted."),
		"ready_to_collect": _(
			"It records that the goods are packed and set aside, with you as the person who said so. No stock moves. Where the shop is told, it may tell the customer."
		),
		"not_ready_after_all": _(
			"It takes Ready to Collect back. The order waits to be made ready again. No stock moves."
		),
	}.get(action)


def _hand_over_label(facts):
	return _("Hand it over") if facts.kind == COLLECT else _("Send it out")


def _hand_over_does(facts):
	if facts.kind == COLLECT:
		return _(
			"It opens the Delivery Note. Submit it when the customer takes the goods: that books them out of stock and records the hand-over, once."
		)
	return _(
		"It opens the Delivery Note. Submit it when the goods leave: that books them out of stock, once."
	)


def _booking(order, facts):
	"""The draft Payment Entry of the order as a task: for whoever may submit it, and as a sentence for
	everybody else. None when there is no draft."""
	payment = facts.payment
	if not payment or payment.docstatus != 0:
		return None
	mine = bool(frappe.has_permission(PAYMENT_ENTRY, "submit", doc=payment.name))
	if facts.get("withdrawn"):
		return withdrawn.payment(order, facts)
	if after_sale.wants_to_cancel(facts):
		return {
			"mine": False,
			"card": None,
			"sentence": _(
				"Its draft Payment Entry waits: nobody books it until it is clear whether the order is cancelled."
			),
			"waits": True,
		}
	if billed := invoices.pays_the_order(payment.name, facts):
		return _booking_after_the_invoice(payment, mine, billed)
	if smaller := lowered.task(order, facts, mine):
		return smaller
	why = _(
		"The store app made a draft Payment Entry for what the shop was paid. Check it against the shop's payment, then submit it: that books the money."
	)
	card = {
		"tone": "blue",
		"title": _("Book the payment"),
		"why": why,
		"tip": None,
		"who": None,
		"buttons": [
			{
				"action": "open",
				"label": _("Check and book the payment"),
				"doctype": PAYMENT_ENTRY,
				"name": payment.name,
				"ask": None,
				"does": _("It opens the draft Payment Entry. Nothing is booked until you submit it."),
			}
		],
	}
	sentence = _(
		"Accounts book the payment: its draft Payment Entry waits for someone with the Accounts User role."
	)
	return {"mine": mine, "card": card, "sentence": sentence}


def _booking_after_the_invoice(payment, mine, billed):
	"""The draft names the Sales Order, and the invoice of all of it was booked first. ERPNext then refuses
	the payment with "has already been fully paid", which nobody can act on: the draft is to name the
	invoice instead, in one press (guided/invoices.py, ``take_it_off_the_invoice``)."""
	card = {
		"tone": "blue",
		"title": _("Put this payment on its invoice"),
		"why": _(
			"Invoice {0} was booked before this payment, so ERPNext takes the money only against the invoice, not against the Sales Order. One press changes the draft. Then you book it."
		).format(billed),
		"tip": None,
		"who": None,
		"buttons": [
			{
				"action": "payment_to_invoice",
				"label": _("Put it on the invoice"),
				"doctype": PAYMENT_ENTRY,
				"name": payment.name,
				"ask": None,
				"does": _("It changes the draft Payment Entry to name the invoice. No money is booked yet."),
			}
		],
	}
	sentence = _(
		"Accounts book the payment: its draft Payment Entry waits for someone with the Accounts User role."
	)
	return {"mine": mine, "card": card, "sentence": sentence}


def _then(card):
	"""What comes for the goods, in a sentence, for the person who is busy with something else."""
	if not card.get("title"):
		return None
	return " ".join(filter(None, (_("For the goods: {0}.").format(card["title"]), card.get("who"))))


def _say_what_left(card, order, facts, invoicing):
	"""Once all the goods have left stock, the card says so in the words of the order's own steps:
	Handed over for an order the customer collected, Sent out for one that is brought. "Delivered"
	is kept for an order whose run or Shipment says the customer has it: nothing else records that.
	And "Nothing more needs doing" is said only when that is so: a payment that is still to book and an
	invoice that is still to write are named, since the row of steps shows them open."""
	sales_order = facts.sales_order
	if not sales_order or sales_order.docstatus != 1:
		return
	nothing_to_deliver = cint(sales_order.skip_delivery_note)
	if flt(sales_order.per_delivered) < 100 and not nothing_to_deliver:
		return
	if card.get("buttons") or card.get("tone") != "green" or facts.get("withdrawn"):
		return
	way = _on_the_way(facts)
	if nothing_to_deliver:
		pass
	elif facts.both and len(both_ways.ways_of(facts.both)) == 2:
		if not way or way[0] != DONE:
			card["title"] = _("Sent out and handed over")
	elif facts.kind == COLLECT:
		card["title"] = _("Handed over")
	elif not way or way[0] != DONE:
		card["title"] = _("Sent out")
	payment = facts.payment
	goods = (
		_("There is nothing to deliver on it.")
		if nothing_to_deliver
		else _("Nothing more needs doing for the goods.")
	)
	if payment and payment.docstatus == 0:
		card["tone"] = "blue"
		card["why"] = " ".join((goods, _("Its payment is still to book.")))
	elif not payment and facts.makes_payments and order.get("date_paid"):
		card["tone"] = "orange"
		card["why"] = " ".join(
			(
				goods,
				_("No draft Payment Entry was made for its payment: the Sales Order's comments say why."),
			)
		)
	elif invoicing:
		card["tone"] = "blue"
		card["why"] = " ".join((goods, invoicing.get("left") or _("Its invoice is still to book.")))


def _still_on_the_way(card, facts):
	"""All of it has left stock, and a run, a Shipment or the Dispatch Board says it is not with the
	customer yet: the card says that, not that nothing more needs doing."""
	way = _on_the_way(facts)
	sales_order = facts.sales_order
	if not way or way[0] != WAITS or not sales_order or flt(sales_order.per_delivered) < 100:
		return card
	from cetech_commerce_bridge.dispatch import board

	card = {
		"tone": "blue",
		"title": _("Sent out, not with the customer yet"),
		"why": _("The goods have left stock. They are {0}.").format(way[1]),
		"tip": None,
		"who": None,
		"buttons": [],
	}
	drafts = facts.get("shipment_drafts")
	if drafts and not (facts.stops or facts.shipments):
		draft = drafts[-1]
		if frappe.has_permission(SHIPMENT, "write", doc=draft.name):
			card["buttons"].append(
				{
					"action": "open",
					"label": _("Finish its Shipment"),
					"doctype": SHIPMENT,
					"name": draft.name,
					"ask": None,
					"does": _("It opens the draft Shipment. Nothing is sent until you submit it."),
				}
			)
		else:
			card["who"] = _("Someone with the Stock Manager role finishes its Shipment.")
	elif not (facts.stops or facts.shipments):
		if board.may_use():
			card["buttons"].append(
				{
					"action": "route",
					"label": _("Send it with a rider or a courier"),
					"route": board.board_for(_still_out(facts)),
					"ask": None,
					"does": _("It opens the Dispatch Board. Opening it changes nothing."),
				}
			)
		else:
			card["who"] = _("Stock staff do this on the Dispatch Board.")
	elif _with_a_rider_since(facts):
		kind, trip = _run_of(facts)
		left = any(row.docstatus for row in facts.stops)
		card["who"] = _("The rider says at the door how it went.") if left else None
		if kind == RUN and board.may_use():
			card["buttons"].append(
				{
					"action": "route",
					"label": _("Open the rider's run"),
					"route": f"store-home/run/{trip}",
					"ask": None,
					"minor": 1 if left else 0,
					"does": _(
						"It shows who has the parcels and how each delivery went. Opening it changes nothing."
					),
				}
			)
	else:
		card["who"] = _("The rider or the courier's Shipment says when it has arrived.")
		if facts.shipments and frappe.has_permission("Shipment", "write"):
			# Whoever keeps the courier's Shipment says how it ended, on ERPNext's own form.
			last = facts.shipments[-1]
			card["buttons"].append(
				{
					"action": "open",
					"label": _("Say whether it arrived"),
					"doctype": "Shipment",
					"name": last.name,
					"ask": None,
					"does": _(
						"It opens Shipment {0}. Set its Tracking Status to Delivered once the customer has the goods, or to Returned or Lost if the delivery failed, then save."
					).format(last.name),
				}
			)
	return card


def _failed_delivery(facts):
	"""A Shipment that says Returned or Lost: a person decides what happens. None while no delivery
	has failed, once it is on its way again, and once the goods were booked back into stock.

	ERPNext lets a Delivery Note be in one submitted Shipment only, so goods that came back go out
	again with the same Shipment: a new day of collection, and In Progress again (guided/courier.py).
	The other way is ERPNext's return against the Delivery Note. A parcel the courier lost is neither
	sent again nor booked back: the goods are gone, and a person decides what the customer gets."""
	gave_up = _failed_with_a_rider(facts)
	if gave_up:
		return _failed_by_the_rider(facts, gave_up)
	shipments = _shipments_out(facts)
	if not shipments or facts.visited or _with_a_rider_since(facts):
		return None
	last = shipments[-1]
	if last.tracking_status not in FAILED_DELIVERY:
		return None
	reads = bool(frappe.has_permission(SHIPMENT, "read", doc=last.name))
	opens = {
		"action": "open",
		"label": _("Open the Shipment"),
		"doctype": SHIPMENT,
		"name": last.name,
		"ask": None,
		"minor": 1,
		"does": _("It opens the Shipment. Opening it changes nothing."),
	}
	if last.tracking_status == LOST:
		return {
			"tone": "orange",
			"title": _("The courier lost the parcel"),
			"why": _(
				"Shipment {0} says Lost. The goods are gone, so a person decides what the customer gets: the money back at the shop, or the same goods again on a new Sales Order. If the parcel turns up, say so on the Shipment: set its Tracking Status to what happened."
			).format(last.name),
			"tip": None,
			"who": None,
			"buttons": [opens] if reads else [],
		}
	card = {
		"tone": "orange",
		"title": _("The delivery failed"),
		"why": _(
			"Shipment {0} says Returned: the goods came back. Send them again with the same Shipment, or book them back into stock with a return against the Delivery Note."
		).format(last.name),
		"tip": None,
		"who": None,
		"buttons": [],
	}
	sent = _still_out(facts)
	note = next((name for name in last.get("notes") or [] if name in sent), None) or (
		sent[-1] if sent else None
	)
	if frappe.has_permission(SHIPMENT, "write", doc=last.name):
		card["buttons"].append(
			{
				"action": "send_again",
				"label": _("Send it again"),
				"doctype": SHIPMENT,
				"name": last.name,
				"ask": None,
				"ask_day": _("Which day does the courier collect it again?"),
				"does": _(
					"It asks for the day the courier collects the goods again, writes it on Shipment {0} and sets its Tracking Status to In Progress. The order then says With the courier."
				).format(last.name),
			}
		)
	else:
		card["who"] = _("Someone with the Stock Manager role sends it again.")
	_or_book_it_back(
		card,
		facts,
		note,
		_("Shipment {0} says Returned: the goods came back.").format(last.name),
	)
	if reads:
		card["buttons"].append(opens)
	return card


def _lost(facts):
	shipments = _shipments_out(facts)
	return bool(shipments and shipments[-1].tracking_status == LOST)


def _failed_by_the_rider(facts, gave_up):
	"""Our own rider could not deliver it: it goes out again from the Dispatch Board, with a rider or a
	courier, or its goods are booked back into stock. ERPNext's trip has given its Delivery Note free."""
	from cetech_commerce_bridge.dispatch import board

	card = {
		"tone": "orange",
		"title": _("The delivery failed"),
		"why": " ".join(
			(
				gave_up["words"].rstrip(".") + ".",
				_(
					"Take the parcel back from the rider and agree a new day with the customer. Then send it again, or book the goods back into stock."
				),
			)
		),
		"tip": None,
		"who": None,
		"buttons": [],
	}
	if board.may_use():
		card["buttons"].append(
			{
				"action": "route",
				"label": _("Send it again"),
				"route": board.board_for([gave_up["delivery_note"]]),
				"ask": None,
				"does": _("It opens the Dispatch Board, where it waits for another run or a courier."),
			}
		)
	else:
		card["who"] = _("Stock staff send it again from the Dispatch Board.")
	_or_book_it_back(card, facts, gave_up["delivery_note"], gave_up["words"].rstrip(".") + ".")
	return card


def _or_book_it_back(card, facts, note, what):
	"""The other way after a delivery that failed: ERPNext's return against the Delivery Note ``note``, or
	the draft of it that somebody has begun."""
	begun = next((row for row in facts.get("return_drafts") or [] if row.get("return_against") == note), None)
	if begun and frappe.has_permission(DELIVERY_NOTE, "read", doc=begun.name):
		# Booking back was begun: that draft is finished, not a second one made.
		card["why"] = " ".join(
			(
				what,
				_(
					"A return, {0}, is made as a draft: check it and submit it, and the goods are in stock again."
				).format(begun.name),
			)
		)
		card["buttons"] = [
			{
				"action": "open",
				"label": _("Finish booking the goods back"),
				"doctype": DELIVERY_NOTE,
				"name": begun.name,
				"ask": None,
				"does": _("It opens the draft return. Nothing is booked until you submit it."),
			}
		]
	elif (
		note
		and frappe.has_permission(DELIVERY_NOTE, "create")
		and not addresses.of_selling(facts.sales_order)
	):
		# A return is a Delivery Note too: it is not offered to a login ERPNext would refuse over the
		# customer's address (guided/addresses.py).
		card["buttons"].append(
			{
				"action": "goods_back",
				"label": _("Book the goods back into stock"),
				"doctype": DELIVERY_NOTE,
				"name": note,
				"ask": None,
				"minor": 1,
				"does": _(
					"It opens a return against Delivery Note {0}. Nothing is booked until you submit it."
				).format(note),
			}
		)


def _on_its_shipment(card, here, facts):
	"""On the form of a courier's Shipment of this order the card is about that Shipment: a draft is
	submitted once the courier has the goods, and one that is with the courier is told how it ended.
	Both are the form's own Submit and Save, so ERPNext checks as it always does. A Shipment that has
	ended keeps the order's own card, without a button that would open the form it stands on."""
	doctype, name = here
	if doctype != SHIPMENT:
		return card
	row = frappe.db.get_value(SHIPMENT, name, ["docstatus", "tracking_status"], as_dict=True)
	if not row:
		return card
	if row.docstatus == 0:
		mine = bool(frappe.has_permission(SHIPMENT, "submit", doc=name))
		return {
			"tone": "blue",
			"title": _("Give it to the courier"),
			"why": _(
				"This Shipment is a draft. Check the address the courier collects from, the day and the parcel. Submit it once the courier has the goods."
			),
			"tip": None,
			"who": None if mine else _("Someone with the Stock Manager role submits it."),
			"buttons": [
				{
					"action": "submit_here",
					"label": _("Say it is with the courier"),
					"ask": None,
					"does": _(
						"It submits this Shipment. The order then says that its goods are with the courier."
					),
				}
			]
			if mine
			else [],
		}
	newest = facts.shipments[-1].name if facts.shipments else None
	if row.docstatus == 1 and name == newest and row.tracking_status not in (DELIVERED, *FAILED_DELIVERY):
		mine = bool(frappe.has_permission(SHIPMENT, "write", doc=name))
		return {
			"tone": "blue",
			"title": _("With the courier"),
			"why": _(
				"When the courier reports, say here how it ended. For a parcel the courier lost, set Tracking Status to Lost in the form and save."
			),
			"tip": _(
				"Proof from the courier, such as a signed slip or a photo, can be attached to this Shipment, beside the form, before you say how it ended."
			),
			"who": None if mine else _("Someone with the Stock Manager role says how it ended."),
			"buttons": [
				{
					"action": "set_here",
					"field": "tracking_status",
					"value": DELIVERED,
					"label": _("The customer has the goods"),
					"ask": None,
					"confirm": _(
						"Say that the customer has the goods? It sets this Shipment's Tracking Status to Delivered and saves it. A shop that is told how deliveries go is told at once."
					),
					"does": _(
						"It sets Tracking Status to Delivered and saves. The order then says Delivered."
					),
				},
				{
					"action": "set_here",
					"field": "tracking_status",
					"value": RETURNED,
					"label": _("The delivery failed"),
					"ask": None,
					"minor": 1,
					"confirm": _(
						"Say that the delivery failed and the goods came back? It sets this Shipment's Tracking Status to Returned and saves it. The order then asks whether to send them again or to book them back into stock."
					),
					"does": _("It sets Tracking Status to Returned and saves."),
				},
			]
			if mine
			else [],
		}
	card["buttons"] = [
		button
		for button in card.get("buttons") or []
		if not (
			button.get("action") == "open"
			and button.get("doctype") == SHIPMENT
			and button.get("name") == name
		)
	]
	return card


def _on_its_return(card, here):
	"""On the form of a draft return of this order's goods, the card is about that return: check it
	and submit it. The submit is the form's own. A submitted return keeps the order's card."""
	doctype, name = here
	if doctype != DELIVERY_NOTE:
		return card
	row = frappe.db.get_value(
		doctype, name, ["docstatus", "is_return", "return_against", "company"], as_dict=True
	)
	if not row or not cint(row.is_return) or row.docstatus != 0:
		return card
	mine = bool(frappe.has_permission(DELIVERY_NOTE, "submit", doc=name))
	from cetech_commerce_bridge.guided import numbers

	if mine and (unsaid := numbers.unsaid(frappe.get_doc(DELIVERY_NOTE, name))):
		return {
			"tone": "blue",
			"title": _("Say which pieces came back"),
			"why": _("Fewer came back than went out: {0}. Look at the number on the piece.").format(
				", ".join(dict.fromkeys(row.item_name or row.item_code for row in unsaid))
			),
			"tip": None,
			"who": None,
			"buttons": [
				{
					"action": "which_here",
					"label": _("Tick the pieces that came back"),
					"does": _("The quantity follows what you tick. Nothing is in stock yet."),
				}
			],
		}
	apart = after_sale.broken(row.company) if mine else None
	return {
		"tone": "blue",
		"title": _("Book the goods back into stock"),
		"why": _(
			"This is a draft return against Delivery Note {0}. Check that its lines are the goods that came back, with how many."
		).format(row.return_against),
		"tip": after_sale.where_they_go(name, apart),
		"who": None if mine else _("Someone with the Stock User or the Sales User role submits it."),
		"buttons": [
			{
				"action": "submit_here",
				"label": _("Book the goods back into stock"),
				"ask": None,
				"does": _(
					"It submits this return: the goods are booked into the warehouse of their line, once. The order then says what comes next."
				),
			},
			*([apart] if apart else []),
		]
		if mine
		else [],
	}


def _on_its_invoice(card, here, order, facts, also):
	"""On the form of an invoice or a credit note of this order the card is about that document; what the
	order asks of this person elsewhere stays beside it. A document with nothing left to do keeps the
	order's card."""
	doctype, name = here
	if doctype != SALES_INVOICE:
		return card
	own = invoices.on_invoice(name, order, facts)
	if not own or (not own["buttons"] and own["tone"] == "green" and card.get("buttons")):
		# Nothing is left to do with this document, and the order has something for this person.
		return card
	opens_it = any(button.get("name") == name for button in card.get("buttons") or [])
	if card.get("buttons") and not opens_it and not _same_press(card, own):
		also.append(card)
	also[:] = [
		other
		for other in also
		if not _same_press(other, own) and not any(button.get("name") == name for button in other["buttons"])
	]
	return own


def _same_press(one, other):
	"""Whether the first button of both cards opens or makes the same."""
	return [(button.get("action"), button.get("name")) for button in (one.get("buttons") or [])[:1]] == [
		(button.get("action"), button.get("name")) for button in (other.get("buttons") or [])[:1]
	]


def _act_here(card, here, facts, order):
	"""On an ERPNext form, the button that would open this very document becomes the press on it:
	the form's own Submit, named by its outcome. ERPNext asks and checks as it always does.

	An order that waits for a person keeps its reason there, and while its payment is in question the line
	over its draft Sales Order offers no submit: until 31 Dec 2026 it read "Check it, then submit it" there,
	also when the shop had changed the order or given money back."""
	doctype, name = here
	waits = order.intake_state == NEEDS_A_PERSON
	for button in list(card.get("buttons") or []):
		if button.get("action") != "open" or button.get("doctype") != doctype or button.get("name") != name:
			continue
		if frappe.db.get_value(doctype, name, "docstatus") != 0:
			continue
		if not frappe.has_permission(doctype, "submit", doc=name):
			continue
		if doctype == SALES_ORDER and waits and cint(order.payment_problem):
			card["buttons"].remove(button)
			continue
		button["action"] = "submit_here"
		if doctype == SALES_ORDER:
			button["label"] = _("Submit the Sales Order")
			words = _("It is a draft made from the shop's order. Check it, then submit it.")
			if not waits:
				card["why"] = f"{facts.cash_words} {words}" if facts.get("cash_words") else words
			button["does"] = (
				_("Check it against the shop's order first. Submitting books no money.")
				if facts.sales_order and cint(facts.sales_order.skip_delivery_note)
				else _(
					"Check it against the shop's order first. Submitting holds the goods for this customer; it books no money."
				)
			)
		elif doctype == PAYMENT_ENTRY:
			if frappe.db.get_value(doctype, name, "payment_type") == "Pay":
				button["label"] = _("Book the money that went back")
				button["does"] = _(
					"Check the amount, the account the money left and the reference first. Submitting books it; it sends no money."
				)
				continue
			button["label"] = _("Book the payment")
			button["does"] = _(
				"Check the amount, the account and the reference against the shop's payment first. Submitting books the money."
			)
		elif doctype == DELIVERY_NOTE:
			button["label"] = _hand_over_label(facts)
			button["does"] = (
				_(
					"Press it when the customer takes the goods. It books them out of stock and records the hand-over, once."
				)
				if facts.kind == COLLECT
				else _("Press it when the goods leave. It books them out of stock, once.")
			)
			_which_pieces(card, button, frappe.get_doc(doctype, name))


def _which_pieces(card, button, note):
	"""Goods with a serial number: which pieces are in the parcel comes before they are booked out, because
	ERPNext takes the oldest numbers by itself. Goods with a batch: which batch it books (guided/numbers.py)."""
	from cetech_commerce_bridge.guided import numbers

	if tip := numbers.batches_to_pack(note):
		card["tip"] = " ".join(filter(None, (card.get("tip"), tip)))
	lines = numbers.of_delivery(note)
	if not lines or not frappe.has_permission(numbers.BUNDLE, "create"):
		return
	ask = {
		"label": _("Write which pieces you packed"),
		"action": "numbers_here",
		"does": _("Opens a window for their serial numbers. Nothing leaves stock yet."),
	}
	open_ones = [line for line in lines if not line.done]
	if not open_ones:
		card["buttons"].insert(
			card["buttons"].index(button) + 1, {**ask, "label": _("Correct the serial numbers")}
		)
		return
	card["buttons"].insert(card["buttons"].index(button), ask)
	card["buttons"].remove(button)
	card["why"] = _(
		"Write the serial number of each piece of {0}, so that this customer's guarantee and a return go by the piece they have."
	).format(", ".join(dict.fromkeys(line.title for line in open_ones)))


# Who did what
# ------------


def _did(order, facts, moved=None):
	"""What has happened to the order so far, oldest first, in sentences. ``moved``: its last change of
	address at the shop (address_changes.py)."""
	shop = order.store_name or order.external_instance
	did = [
		_("Ordered at {0} on {1}.").format(shop, _day(order.date_created))
		if order.date_created
		else _("Ordered at {0}.").format(shop)
	]
	if order.date_paid:
		how = order.payment_method_title or order.payment_method
		did.append(
			_("Paid at the shop on {0}, by {1}.").format(_day(order.date_paid), how)
			if how
			else _("Paid at the shop on {0}.").format(_day(order.date_paid))
		)
	elif waiting_money.waits(order):
		did.append(_("Its money was not confirmed at the shop yet."))
	elif order.intake_state != NOT_FOR_ERPNEXT and order.currency:
		did.append(
			_("Cash on delivery: the customer pays when the goods are handed over.")
			if cash.is_cash_on_delivery(order)
			else _("The shop has no day on which it was paid.")
		)
	sales_order = facts.sales_order
	checked = None
	if order.payment_checked_on:
		checked = _("{0} checked the payment on {1}.").format(
			_person(order.payment_checked_by), _day(order.payment_checked_on)
		)
		if not (sales_order and get_datetime(order.payment_checked_on) > get_datetime(sales_order.creation)):
			# Checked before its Sales Order was made: told before it. A check after it is told below,
			# by its time.
			did.append(checked)
			checked = None
	if sales_order:
		did.append(
			_("Draft Sales Order {0} made on {1}.").format(sales_order.name, _day(sales_order.creation))
		)
		if sales_order.docstatus == 1 and order.self_submit_result == paid_orders.SUBMITTED:
			did.append(
				_("The store app submitted it on {0}: paid in full, and as the shop's order.").format(
					_day(order.self_submit_on)
				)
			)
		elif sales_order.docstatus >= 1:
			did.append(
				_submitted(
					SALES_ORDER,
					sales_order.name,
					_("{0} submitted the Sales Order on {1}."),
					_("The Sales Order was submitted."),
				)[1]
			)
		if sales_order.docstatus == 2:
			did.append(_("The Sales Order was cancelled."))
	# What happens after the Sales Order has no fixed order: a payment is booked before the goods leave
	# or after. Each of these has ERPNext's own time, so they are told as they happened, and the line
	# "Last:" names the last of them.
	later = []
	if moved:
		later.append(
			(moved.when, _("The delivery address changed at the shop on {0}.").format(_day(moved.when)))
		)
	payment = facts.payment
	if payment and payment.docstatus == 1:
		later.append(
			_submitted(
				PAYMENT_ENTRY, payment.name, _("{0} booked the payment on {1}."), _("The payment was booked.")
			)
		)
	if order.ready_to_collect_on:
		later.append(
			(
				order.ready_to_collect_on,
				(
					_("{0} marked what the customer collects ready on {1}.")
					if facts.both
					else _("{0} marked it ready to collect on {1}.")
				).format(_person(order.ready_to_collect_by), _day(order.ready_to_collect_on)),
			)
		)
	if facts.kind == COLLECT or facts.both:
		for when, who in collection.taken_back(order.name):
			later.append(
				(
					when,
					_("{0} said on {1} that it was not ready to collect after all.").format(
						_person(who), _day(when)
					),
				)
			)
	for note in facts.notes:
		if note.docstatus != 1:
			continue
		when, words = _submitted(
			DELIVERY_NOTE,
			note.name,
			*_how_a_note_left(facts, note),
		)
		# Where no record of its changes tells when it was submitted, the note's own time places it.
		later.append((when or note.creation, words))
	for row in facts.shipments:
		when, words = _submitted(
			SHIPMENT,
			row.name,
			_("{0} gave it to the courier on {1}."),
			_("It was given to the courier."),
		)
		later.append((when or row.get("creation") or row.modified, words))
		told = row.get("told") or []
		for when, who, before, now in told:
			sentence = _said_of_a_shipment(before, now)
			if sentence:
				later.append((when, sentence.format(_person(who), _day(when), row.name)))
		if row.tracking_status in (DELIVERED, *FAILED_DELIVERY) and not any(
			now == row.tracking_status for _when, _who, _before, now in told
		):
			# Said when the Shipment was made, or where no record of its changes is kept.
			plain = {
				DELIVERED: _("The courier delivered it (Shipment {0})."),
				RETURNED: _("The delivery failed and the goods came back (Shipment {0})."),
				LOST: _("The courier lost the parcel (Shipment {0})."),
			}[row.tracking_status]
			later.append((row.modified, plain.format(row.name)))
	later += _riders_said(facts)
	for row in facts.invoices.booked:
		later.append(
			_submitted(
				SALES_INVOICE,
				row.name,
				_("{0} booked a credit note on {1}.")
				if cint(row.is_return)
				else _("{0} booked the customer's invoice on {1}."),
				_("A credit note was booked.")
				if cint(row.is_return)
				else _("The customer's invoice was booked."),
			)
		)
		if not later[-1][0]:
			later[-1] = (row.creation, later[-1][1])
	if order.get("refund_entry") and frappe.db.get_value(PAYMENT_ENTRY, order.refund_entry, "docstatus") == 1:
		later.append(
			_submitted(
				PAYMENT_ENTRY,
				order.refund_entry,
				_("{0} wrote down on {1} the money that went back."),
				_("The money that went back was written down."),
			)
		)
	for row in invoices.went_back(facts):
		when, words = _submitted(
			PAYMENT_ENTRY,
			row.name,
			_("{0} wrote down on {1} the money that went back."),
			_("The money that went back was written down."),
		)
		later.append((when or row.creation, words))
	for note in facts.returns:
		later.append(
			(
				note.creation,
				_("The goods were booked back into stock on {0} (return {1}).").format(
					_date(note.posting_date), note.name
				),
			)
		)
	later += after_sale.settled(facts)
	for say in facts.says:
		# While it is open, the card right under this holds the words.
		words = (
			_("{0} wrote on {1} what the customer wants.")
			if say is facts.asked
			else _("{0} wrote on {1}: {2}")
		)
		later.append((say.when, words.format(_person(say.who), _day(say.when), say.words)))
	if facts.returns:
		for when, who, words in came_back.said(sales_order.name):
			# With what was agreed: "Nothing more is sent. She gets the money for one."
			later.append((when, _("{0} on {1}: {2}").format(_person(who), _day(when), words)))
	# What a person answered the shop with has its time too: "Last:" names the check of a payment once
	# it is made, not the refund it answered.
	if checked:
		later.append((order.payment_checked_on, checked))
	dealt = None
	if order.dealt_with_on:
		dealt = _("{0} dealt with it by hand on {1}.").format(
			_person(order.dealt_with_by), _day(order.dealt_with_on)
		)
		if withdrawn.is_over(order, facts.sales_order) and order.dealt_with_note:
			# The press that undid the Sales Order says what it did.
			dealt = _("{0} on {1}: {2}").format(
				_person(order.dealt_with_by), _day(order.dealt_with_on), order.dealt_with_note
			)
		later.append((order.dealt_with_on, dealt))
	refund = None
	if flt(order.refunded_total) > 0:
		from cetech_commerce_bridge.simple import _money

		amount, when = _money(order.refunded_total, order.currency), _refunded_on(order)
		if when:
			later.append((when, _("The shop refunded {0} on {1}.").format(amount, _day(when))))
		else:
			refund = _("The shop refunded {0}.").format(amount)
	did += _as_they_happened(later)
	if refund:
		# The shop's record does not tell when. While the order waits for a person over it, it is the
		# last thing that happened; once a person answered, it is told right before that answer.
		answered = [did.index(line) for line in (checked, dealt) if line and line in did]
		if order.intake_state == NEEDS_A_PERSON or not answered:
			did.append(refund)
		else:
			did.insert(min(answered), refund)
	return [line for line in did if line]


def _how_a_note_left(facts, note):
	"""Handed over or sent out, by a person's name and plainly: of an order that goes both ways, which part."""
	if facts.both and note.way == COLLECT:
		return _("{0} handed over what the customer collects on {1}."), _(
			"What the customer collects was handed over."
		)
	if facts.both and note.way == DELIVER:
		return _("{0} sent out what is delivered on {1}."), _("What is delivered was sent out.")
	if not facts.both and facts.kind == COLLECT:
		return _("{0} handed it over on {1}."), _("It was handed over.")
	return _("{0} sent it out on {1}."), _("It was sent out.")


def _riders_said(facts):
	"""How each delivery with our own riders went, for "Everything so far"."""
	said = []
	for row in facts.tries:
		words = row["words"].rstrip(".") + "."
		if row["by"]:
			words += " " + _("Written down by {0}.").format(_person(row["by"]))
		said.append((row["when"], words))
	trips = [row.parent for row in facts.stops if cint(row.visited)]
	if trips:
		for row in frappe.get_all(
			"Bridge Dispatch Run Stop",
			filters={
				"parent": ("in", trips),
				"parenttype": RUN,
				"delivery_note": ("in", facts.visited),
				"delivered_on": ("is", "set"),
			},
			fields=["parent", "delivered_on"],
		):
			driver = frappe.db.get_value(RUN, row.parent, "driver")
			who = frappe.db.get_value("Driver", driver, "full_name") or driver
			said.append((row.delivered_on, _("{0} delivered it on {1}.").format(who, _day(row.delivered_on))))
	return said


def _said_of_a_shipment(before, now):
	"""The sentence for one change of a Shipment's Tracking Status, to be filled with who, when and
	the Shipment. None for a change that tells the customer nothing new."""
	if now == DELIVERED:
		return _("{0} said on {1} that the customer has the goods (Shipment {2}).")
	if now == RETURNED:
		return _("{0} said on {1} that the delivery failed and the goods came back (Shipment {2}).")
	if now == LOST:
		return _("{0} said on {1} that the courier lost the parcel (Shipment {2}).")
	if now == ON_ITS_WAY and before in FAILED_DELIVERY:
		return _("{0} sent it out again on {1} (Shipment {2}).")
	return None


def _refunded_on(order):
	"""When the shop last gave money back, in this site's time, where its record of the order tells:
	Medusa's does, on each refund of a payment; WooCommerce's does not."""
	try:
		record = json.loads(order.get("store_record") or "{}") or {}
	except ValueError:
		return None
	times = [
		str(refund.get("created_at"))
		for collection in (record.get("payment_collections") or [] if isinstance(record, dict) else [])
		for payment in collection.get("payments") or []
		for refund in payment.get("refunds") or []
		if refund.get("created_at")
	]
	if not times:
		return None
	try:
		utc = get_datetime(max(times).replace("T", " ").replace("Z", "")[:19])
		return frappe.utils.convert_utc_to_system_timezone(utc).replace(tzinfo=None)
	except Exception:
		return None


def _as_they_happened(later):
	"""Sentences with the time each happened, oldest first. One whose time nothing tells stays right
	behind the one it was named after."""
	rows, before = [], None
	for place, (when, line) in enumerate(later):
		when = get_datetime(when) if when else before
		before = when or before
		rows.append((when is not None, when, place, line))
	known = sorted((row for row in rows if row[0]), key=lambda row: (row[1], row[2]))
	return [row[3] for row in rows if not row[0]] + [row[3] for row in known]


def _submitted(doctype, name, by_whom, plainly):
	"""When a document was submitted and the sentence that says who did it, from ERPNext's own record
	of its changes; no time, and said without a name, where that record does not tell."""
	for version in frappe.get_all(
		"Version",
		filters={"ref_doctype": doctype, "docname": name},
		fields=["owner", "creation", "data"],
		order_by="creation desc",
		limit=20,
	):
		try:
			changed = (json.loads(version.data or "{}") or {}).get("changed") or []
		except ValueError:
			continue
		if any(row and row[0] == "docstatus" and cint(row[-1]) == 1 for row in changed):
			return version.creation, by_whom.format(_person(version.owner), _day(version.creation))
	return None, plainly


def _person(login):
	if not login:
		return _("Somebody")
	return frappe.db.get_value("User", login, "full_name") or login


# The way back
# ------------


def _back(steps, here, order, reads_order):
	"""Back to the step before the one on screen: its record, where this person may open one."""
	shown = next((index for index, step in enumerate(steps) if step["shown"]), None)
	if shown is None:
		current = next((index for index, step in enumerate(steps) if step["state"] != DONE), len(steps))
		shown = current
	for step in reversed(steps[:shown]):
		record = step.get("record")
		if not record or (here and (record["doctype"], record["name"]) == tuple(here)):
			continue
		if here and here[0] == DELIVERY_NOTE == record["doctype"]:
			# Goods that go in two parts have two: the way back is the order's, not from one to the other.
			continue
		if record["doctype"] == ORDER:
			if not here:
				continue
			return {"label": _("Back to order {0}").format(order.order_number), **record}
		return {"label": _("Back to {0}").format(_step_name(step)), **record}
	if here and reads_order:
		return {
			"label": _("Back to order {0}").format(order.order_number),
			"doctype": ORDER,
			"name": order.name,
		}
	return None


def _step_name(step):
	record = step.get("record") or {}
	return {
		SALES_ORDER: _("the Sales Order"),
		PAYMENT_ENTRY: _("the Payment Entry"),
		DELIVERY_NOTE: _("the Delivery Note"),
		SALES_INVOICE: _("the Sales Invoice"),
	}.get(record.get("doctype"), step["label"])


def _queue(order, facts, reads_order, invoicing=None):
	"""The list this order is in for the person who looks, by its real name: where Return goes."""
	if not reads_order or (invoicing and invoicing["mine"]):
		from cetech_commerce_bridge.permissions import has_app_permission

		return {"key": "", "label": _("Orders and Shops"), "route": ""} if has_app_permission() else None
	sales_order = facts.sales_order
	key = ""
	if order.intake_state == NEEDS_A_PERSON:
		key = "payments" if cint(order.payment_problem) else "stopped"
	elif order.intake_state == WAITING and _is_paid(order):
		key = "paid"
	elif waiting_money.waits(order):
		key = "money"
	elif sales_order and sales_order.docstatus == 0:
		key = "submit"
	elif facts.asked:
		key = "asked"
	elif came_back.waits(sales_order):
		key = "back"
	elif facts.collect and facts.collect.get("waits"):
		key = "collect"
	elif sales_order and sales_order.docstatus == 1 and flt(sales_order.per_delivered) < 100:
		key = "deliver"
	return {"key": key, "label": queue_title(key), "route": f"orders/{key}" if key else "orders"}


def queue_title(key):
	return {
		"payments": _("Check these payments"),
		"stopped": _("Orders that need help"),
		"paid": _("Paid orders to start"),
		"money": _("Orders that wait for their money"),
		"submit": _("Sales Orders to check"),
		"deliver": _("Orders to deliver"),
		"back": _("Goods that came back"),
		"asked": _("Customers who came back about an order"),
		"claims": _("Warranty Claims to settle"),
		"stay": _("Parcels that stay here"),
		"collect": _("Waiting to be collected"),
		"book": _("Payments to book"),
		"invoices": _("Customers' invoices"),
		"between": _("Goods that pass between our companies"),
		"pack": _("Orders to pack"),
		"hand": _("Delivery Notes to hand over or send out"),
		"courier": _("Parcels with a courier"),
	}.get(key, _("All orders"))


def _is_paid(order):
	from cetech_commerce_bridge.simple import _is_paid as is_paid

	return is_paid(order)


def _money_of(order):
	from cetech_commerce_bridge.simple import _money

	# An order that could not be taken over has no currency yet, and no total that anybody read.
	return _money(order.total, order.currency) if order.currency else None


def _date(value):
	return format_date(getdate(value), "d MMM yyyy") if value else None


def _short(value):
	return frappe.utils.format_datetime(get_datetime(value), "d MMM") if value else None


def _day(value):
	return frappe.utils.format_datetime(get_datetime(value), "d MMM, HH:mm") if value else None


# The queue
# ---------


def todo(order):
	"""What needs doing on one order, in a few words, for its row in a list: the name of the next
	action when this person has one, else where the order stands and who acts."""
	from cetech_commerce_bridge import simple

	decided = _decide(order)
	card, also = decided[1], decided[4]
	buttons = card.get("buttons") or []
	if card.get("case") in after_sale.CASES:
		return {"words": card["title"], "mine": not card.get("who")}
	named = (
		shelf.NOT_THERE,
		came_back.CASE,
		line_items.CASE,
		shop_settings.CASE,
		waiting_money.CASE,
		simple.SET_ASIDE,
	)
	if buttons and card.get("case") in named:
		# Not "Pack it" or "Submit it" in the list, for what the order's own page calls missing, and not
		# one of two answers where the page asks a question.
		return {"words": card["title"], "mine": card["case"] == shelf.NOT_THERE or not card.get("who")}
	if card.get("case") == for_orders.CASE:
		# It waits for the buyer or for a delivery. What this person can do for that is named; else the wait.
		mine = bool(card.get("mine") and buttons)
		return {"words": buttons[0]["label"] if mine else card["title"], "mine": mine}
	if buttons:
		return {"words": buttons[0]["label"], "mine": True}
	if also:
		return {"words": also[0]["buttons"][0]["label"], "mine": True}
	return {"words": ". ".join(filter(None, (card.get("title"), card.get("who")))), "mine": False}


def todo_of(names):
	"""The same for the rows of a list, by the name of each store order."""
	return {name: todo(frappe.get_doc(ORDER, name)) for name in names}


def home_groups(reads_orders):
	"""The groups of Orders and Shops that come from ERPNext's own documents, for the people whose part
	of an order is there: accounts (draft Payment Entries to check and book, and the customers'
	invoices), and, for somebody who
	may not read store orders, the Sales Orders to pack and the Delivery Notes to hand over or send
	out. Each row opens its document in one press, where the line of the order says what to do.

	Somebody who reads store orders has those two in Orders to deliver and Waiting to be collected."""
	groups = [make() for make in _group_makers(reads_orders).values()]
	return [group | {"rows": group["rows"][:ROWS_ON_LIST]} for group in groups if group and group["count"]]


def whole_group(key, reads_orders):
	"""One of `home_groups` with every row, for the page of its own that "See all 43" opens. None for a
	group this person does not have."""
	make = _group_makers(reads_orders).get(key)
	return make and make()


def _group_makers(reads_orders):
	"""``{key: a function that gives the group with all its rows, or None}``, in the page's order."""
	from cetech_commerce_bridge.dispatch import board, cash

	makers = {
		"book": _book_group,
		"invoices": _invoice_group,
		"between": between.home_group,
		"rider_cash": cash.home_group,
		"runs": board.home_group,
		"courier": _courier_group,
		"claims": _claims_group,
	}
	if not reads_orders and frappe.has_permission(DELIVERY_NOTE, "create"):
		# Somebody stands at the counter with those goods, or is about to.
		makers |= {
			"asked": _asked_group,
			"stay": _stay_group,
			"pack": lambda: _pack_group(_open_sales_orders()),
			"hand": lambda: _hand_group(_open_sales_orders()),
		}
	return makers


def _group(key, note, rows):
	return {
		"key": key,
		"title": queue_title(key),
		"note": note,
		"count": len(rows),
		"rows": rows,
		"mine": True,
		"kind": "tasks",
	}


def _row(title, parts, doctype, name, end=None, make=None, waits=False):
	"""``make``: the function that fills in a new document from this one, for a row whose press is that.
	``waits``: nothing can be finished there today, because goods or money are still to come. It stands last
	and is named as the next piece of work only when there is no other (``simple.next_in``)."""
	return {
		"title": title,
		"line": " · ".join(str(part) for part in parts if part),
		"end": end,
		"doctype": doctype,
		"name": name,
		**({"make": make} if make else {}),
		**({"waits": 1} if waits else {}),
	}


def _book_group():
	"""Draft Payment Entries the store app made for orders of a shop, for whoever may submit them."""
	if not frappe.has_permission(PAYMENT_ENTRY, "submit"):
		return None
	# The drafts first, then their orders: a shop has thousands of paid orders, and few drafts.
	ours = frappe.db.sql(
		f"""select bo.payment_entry from `tabBridge Store Order` bo
		join `tabPayment Entry` pe on pe.name = bo.payment_entry
		where pe.docstatus = 0{own_limits.only(PAYMENT_ENTRY, "pe")} order by bo.date_created asc limit %s""",
		MOST_LOOKED_AT,
		pluck=True,
	)
	if not ours:
		return None
	cancelled = after_sale.to_cancel()
	orders = frappe.get_all(
		ORDER,
		filters={"payment_entry": ("in", ours)},
		fields=[
			"name",
			"order_number",
			"store_name",
			"external_instance",
			"payment_entry",
			"transaction_id",
			"intake_state",
			"store_status",
			"sales_order",
		],
		order_by="date_created asc",
	)
	from cetech_commerce_bridge.simple import _money, withdrawn_at_the_shop

	drafts = {
		row.name: row
		for row in frappe.get_list(
			PAYMENT_ENTRY,
			filters={"name": ("in", ours), "docstatus": 0},
			fields=["name", "paid_amount", "paid_to_account_currency", "posting_date"],
			limit_page_length=MOST_LOOKED_AT,
		)
	}
	rows = []
	for order in orders:
		draft = drafts.get(order.payment_entry)
		if not draft or order.name in cancelled:
			continue
		# An order the shop took back after its Sales Order: its draft is not for booking as it is.
		back = (
			order.intake_state in (NEEDS_A_PERSON, DEALT_WITH)
			and order.sales_order
			and withdrawn_at_the_shop(order)
		)
		rows.append(
			_row(
				_("Order {0}: cancelled at the shop, look at its payment").format(order.order_number)
				if back
				else _("Order {0}: check and book the payment").format(order.order_number),
				(
					order.store_name or order.external_instance,
					_("the shop cancelled or refunded this order")
					if back
					else _("paid on {0}").format(_date(draft.posting_date)),
					order.transaction_id,
				),
				PAYMENT_ENTRY,
				draft.name,
				end=_money(draft.paid_amount, draft.paid_to_account_currency),
			)
		)
	return _group(
		"book",
		_(
			"Each is a draft the store app made. Check it against the shop's payment, then submit it. A row says when the shop took the order back: that draft is deleted, or the refund is booked."
		),
		rows,
	)


def _invoice_group():
	"""What the customers' invoices of shops' orders ask for, for whoever writes them (guided/invoices.py).
	A row that has a draft opens it; the others open the new document filled in, in one press."""
	if not invoices.writes():
		return None
	from cetech_commerce_bridge.simple import _money

	words = {
		"draft": (_("Order {0}: check and book the invoice"), _("made on {0}"), SALES_INVOICE, None),
		"credit_draft": (
			_("Order {0}: check and book the credit note"),
			_("made on {0}"),
			SALES_INVOICE,
			None,
		),
		"credit": (
			_("Order {0}: write the credit note for what came back"),
			_("came back on {0}"),
			DELIVERY_NOTE,
			invoices.MAKE_INVOICE,
		),
		"money": (
			_("Order {0}: write the credit note for the money that went back"),
			_("the shop's order changed on {0}"),
			SALES_INVOICE,
			invoices.MAKE_CREDIT,
		),
		"owed": (
			_("Order {0}: write down the money that went back"),
			_("credit note of {0}"),
			SALES_INVOICE,
			None,
		),
		"refund": (
			_("Order {0}: write down the money that went back"),
			_("the shop's order changed on {0}"),
			PAYMENT_ENTRY,
			withdrawn.HERE + "refund_for",
		),
		"give_back": (
			_("Order {0}: give the customer their money back"),
			_("the shop's order changed on {0}"),
			PAYMENT_ENTRY,
			None,
		),
		"refund_draft": (
			_("Order {0}: check and book the money that went back"),
			_("the shop's order changed on {0}"),
			PAYMENT_ENTRY,
			None,
		),
		"note": (
			_("Order {0}: write the customer's invoice"),
			_("left on {0}"),
			DELIVERY_NOTE,
			invoices.MAKE_INVOICE,
		),
		"services": (
			_("Order {0}: write the customer's invoice"),
			_("nothing to deliver, ordered on {0}"),
			SALES_ORDER,
			invoices.MAKE_FROM_ORDER,
		),
		"unpaid": (
			_("Order {0}: write down the payment once the money is there"),
			_("invoice of {0}"),
			SALES_INVOICE,
			None,
		),
	}
	rows = []
	for found in invoices.rows():
		title, when, doctype, make = words[found.kind]
		rows.append(
			_row(
				title.format(found.order_number),
				(found.shop, when.format(_date(found.day)), found.name),
				doctype,
				found.name,
				end=_money(abs(flt(found.amount)), found.currency),
				make=make,
				waits=found.kind == "unpaid",
			)
		)
	return _group(
		"invoices",
		_(
			"Until the customer's invoice is booked, the sale and its VAT are not in the books. Each row opens what is to be written, filled in. Invoices that wait for their money stand last."
		),
		rows,
	)


def _courier_group():
	"""The Shipments of shops' orders that have not ended well yet, for whoever may change a Shipment:
	a delivery that failed first, then drafts to finish, then the ones a courier has. Each row opens
	its Shipment, where the order's line says what to do. Only the newest Shipment of a Delivery Note
	counts: a failed one whose goods were sent again or booked back asks for nothing."""
	if not frappe.has_permission(SHIPMENT, "write"):
		return None
	# Those of a shop's order, and not every Shipment nobody ever said an end of: the oldest come first.
	ours = frappe.db.sql(
		f"""select parcel.name from `tabShipment` parcel
		where parcel.docstatus < 2{own_limits.only(SHIPMENT, "parcel")} and ifnull(parcel.tracking_status, '') != %s
		and exists (select 1 from `tabShipment Delivery Note` carried
			join `tabDelivery Note Item` line on line.parent = carried.delivery_note
			join `tabBridge Store Order` bo on bo.sales_order = line.against_sales_order
			where carried.parent = parcel.name
			and not exists (select 1 from `tabDelivery Note` back where back.return_against = carried.delivery_note
				and back.docstatus = 1 and back.is_return = 1 and ifnull(parcel.tracking_status, '') in %s))
		order by parcel.creation asc limit %s""",
		(DELIVERED, tuple(FAILED_DELIVERY), MOST_LOOKED_AT),
		pluck=True,
	)
	if not ours:
		return None
	open_ = frappe.get_list(
		SHIPMENT,
		filters={"name": ("in", ours)},
		fields=["name", "docstatus", "tracking_status", "creation", "modified"],
		order_by="creation asc",
		limit_page_length=MOST_LOOKED_AT,
	)
	if not open_:
		return None
	carried = {}
	for row in frappe.get_all(
		"Shipment Delivery Note",
		filters={"parent": ("in", [row.name for row in open_]), "parenttype": SHIPMENT},
		fields=["parent", "delivery_note"],
	):
		carried.setdefault(row.parent, []).append(row.delivery_note)
	notes = list(dict.fromkeys(note for names in carried.values() for note in names))
	if not notes:
		return None
	newest = {}
	for row in _shipments(notes) + _shipments(notes, drafts=True):
		for note in row.notes:
			if note not in newest or row.creation > newest[note].creation:
				newest[note] = row
	back = set(
		frappe.get_all(
			DELIVERY_NOTE,
			filters={"return_against": ("in", notes), "docstatus": 1, "is_return": 1},
			pluck="return_against",
		)
	)
	of_note = {}
	for row in frappe.get_all(
		f"{DELIVERY_NOTE} Item",
		filters={"parent": ("in", notes), "parenttype": DELIVERY_NOTE},
		fields=["parent", "against_sales_order"],
	):
		if row.against_sales_order:
			of_note.setdefault(row.parent, row.against_sales_order)
	orders = (
		{
			row.sales_order: row
			for row in frappe.get_all(
				ORDER,
				filters={"sales_order": ("in", list(set(of_note.values())))},
				fields=["order_number", "store_name", "external_instance", "sales_order"],
				order_by="creation desc",
			)
		}
		if of_note
		else {}
	)
	failed, drafts, out = [], [], []
	for row in open_:
		mine = [
			note for note in carried.get(row.name, []) if newest.get(note) and newest[note].name == row.name
		]
		order = next((orders[of_note[note]] for note in mine if of_note.get(note) in orders), None)
		if not order:
			continue
		shop = order.store_name or order.external_instance
		if row.tracking_status in FAILED_DELIVERY:
			if all(note in back for note in mine):
				continue
			failed.append(
				_row(
					_("Order {0}: the delivery failed").format(order.order_number),
					(
						shop,
						_("Shipment {0} says {1}").format(row.name, _(row.tracking_status)),
						_("send it again or book the goods back"),
					),
					SHIPMENT,
					row.name,
				)
			)
		elif row.docstatus == 0:
			drafts.append(
				_row(
					_("Order {0}: finish its Shipment").format(order.order_number),
					(shop, _("a draft, not with the courier yet"), row.name),
					SHIPMENT,
					row.name,
				)
			)
		else:
			out.append(
				_row(
					_("Order {0}: say whether it arrived").format(order.order_number),
					(shop, _("with the courier since {0}").format(_day(row.creation)), row.name),
					SHIPMENT,
					row.name,
				)
			)
	return _group(
		"courier",
		_("Each opens its Shipment, which says what to do. A delivery that failed comes first."),
		failed + drafts + out,
	)


@once_a_page
def _open_sales_orders():
	"""The store orders whose submitted Sales Order still has goods to hand over or send, the oldest
	first, among the Sales Orders this person may read, each with its draft Delivery Notes."""
	from cetech_commerce_bridge.simple import _at_stage

	names = _at_stage("deliver", whose=SALES_ORDER)
	if not names:
		return []
	orders = frappe.get_all(
		ORDER,
		filters={"name": ("in", names)},
		fields=[
			"name",
			"order_number",
			"store_name",
			"external_instance",
			"sales_order",
			"ready_to_collect_on",
			"collect_by",
			"store_record",
			"delivery_method",
			"de_delivery_option",
			*cash.FIELDS,
		],
		order_by="date_created asc",
	)
	may = {
		row.name: row
		for row in frappe.get_list(
			SALES_ORDER,
			filters={"name": ("in", [row.sales_order for row in orders])},
			fields=["name", "company", "per_delivered"],
			limit_page_length=MOST_LOOKED_AT,
		)
	}
	back = came_back.undecided(set(may))
	cancelled = after_sale.to_cancel()
	drafts = _packed_drafts(may)
	found = []
	for order in orders:
		if order.sales_order not in may or order.name in cancelled:
			# The customer wants it cancelled: sales staff stop it (guided/after_sale.py).
			continue
		if order.sales_order in back:
			# Sales staff say first whether it is sent again (guided/came_back.py).
			continue
		order.drafts = drafts.get(order.sales_order, [])
		both = both_ways.of_order(order)
		order.both = both if both and both.told and len(both_ways.ways_of(both)) == 2 else None
		order.collects = not order.both and (bool(order.ready_to_collect_on) or collection.is_pick_up(order))
		order.abroad = None if order.collects else abroad.country(order, may[order.sales_order].company)
		order.shop = order.store_name or order.external_instance
		order.in_parts = cash.goes_in_parts(order.both, may[order.sales_order].per_delivered)
		found.append(order)
	return found


def _packed_drafts(sales_orders):
	"""``{Sales Order: its draft Delivery Notes, the oldest first}``."""
	found = {}
	if not sales_orders:
		return found
	for order, note, _when in frappe.db.sql(
		"""select distinct line.against_sales_order, note.name, note.creation
		from `tabDelivery Note Item` line join `tabDelivery Note` note on note.name = line.parent
		where line.against_sales_order in %s and note.docstatus = 0 and note.is_return = 0
		order by note.creation asc, note.name asc""",
		(tuple(sales_orders),),
	):
		found.setdefault(order, []).append(note)
	return found


def _pack_group(waiting):
	rows = _pack_in_parts([order for order in waiting if order.both])
	waiting = [order for order in waiting if not order.drafts and not order.both]
	missing = shelf.short([order.sales_order for order in waiting])
	asked = {**for_orders.for_rows(missing), **between.for_rows(missing)}
	# What is left here of goods that came back is after a delivery that failed.
	back = came_back.pieces([order.sales_order for order in waiting])
	# What can be packed comes first; an order whose goods are not there says so before it is opened.
	for order in sorted(waiting, key=lambda order: order.sales_order in missing):
		waits = order.sales_order in asked or shelf.others_come_first(missing.get(order.sales_order))
		if order.sales_order in asked:
			what = _("Order {0}: waits for its goods")
		elif shelf.others_come_first(missing.get(order.sales_order)):
			what = _("Order {0}: other orders come first for its goods")
		elif order.sales_order in missing:
			what = _("Order {0}: its goods are not on the shelf")
		elif order.collects and order.ready_to_collect_on:
			what = _("Order {0}: make its Delivery Note for the hand-over")
		elif order.collects:
			what = _("Order {0}: pack it and set it aside")
		elif order.sales_order in back:
			what = _("Order {0}: agree a new delivery, then send it again")
		else:
			what = _("Order {0}: pack it")
		rows.append(
			_row(
				what.format(order.order_number),
				(
					order.shop,
					_how_it_goes(order),
					order.collect_by and _("last day to collect {0}").format(_date(order.collect_by)),
					cash.for_a_row(order, in_parts=order.in_parts),
					asked.get(order.sales_order) or shelf.named(missing.get(order.sales_order)),
				),
				SALES_ORDER,
				order.sales_order,
				waits=waits,
			)
		)
	rows.sort(key=lambda row: bool(row.get("waits")))
	return _group(
		"pack", _("Checked by sales staff. Each opens its Sales Order, which says what to do."), rows
	)


def _pack_in_parts(waiting):
	"""The rows of orders that go both ways: one for each order, which names what is still to do for either
	part and which goods those are."""
	rows = []
	for order in waiting:
		both = order.both
		begun = {both_ways.way_of_note(order, note) for note in order.drafts}
		if None in begun:
			# One draft holds goods of both parts: it stands under Delivery Notes to hand over or send out.
			continue
		to_do = [way for way in both_ways.WAYS if both_ways.is_open(both, way) and way not in begun]
		missing = {
			way: shelf.short([order.sales_order], both_ways.names(both, way)).get(order.sales_order)
			for way in to_do
		}
		there = [way for way in to_do if not missing[way]]
		if not to_do:
			continue
		asked = {}
		for way in to_do:
			short = {order.sales_order: missing[way]} if missing[way] else {}
			asked[way] = {**for_orders.for_rows(short), **between.for_rows(short)}.get(order.sales_order)
		if not there:
			what = (
				_("Order {0}: waits for its goods")
				if all(asked.values())
				else _("Order {0}: other orders come first for its goods")
				if all(shelf.others_come_first(missing[way]) for way in to_do)
				else _("Order {0}: its goods are not on the shelf")
			)
		elif there == list(both_ways.WAYS) and not order.ready_to_collect_on:
			what = _("Order {0}: pack it in two parts")
		elif DELIVER in there:
			what = _("Order {0}: pack the part that is delivered")
		elif order.ready_to_collect_on:
			what = _("Order {0}: make the Delivery Note for the hand-over")
		else:
			what = _("Order {0}: set aside what the customer collects")
		rows.append(
			_row(
				what.format(order.order_number),
				(
					order.shop,
					*(_how_a_part_goes(order, way) for way in to_do),
					order.ready_to_collect_on and COLLECT in to_do and _("ready to collect"),
					order.collect_by
					and COLLECT in to_do
					and _("last day to collect {0}").format(_date(order.collect_by)),
					cash.for_a_row(order, in_parts=order.in_parts),
					*(asked[way] or shelf.named(missing[way]) for way in to_do),
				),
				SALES_ORDER,
				order.sales_order,
				waits=not there and all(asked[way] or shelf.others_come_first(missing[way]) for way in to_do),
			)
		)
	return rows


def _how_a_part_goes(order, way):
	"""For the row of a list: which goods of an order that goes both ways go this way."""
	goods = both_ways.goods(order.both, way, left=True)
	if way == COLLECT:
		return _("the customer collects {0}").format(goods)
	chosen = order.both.option or where_to.for_a_row(order)
	return _("to deliver: {0} ({1})").format(goods, chosen) if chosen else _("to deliver: {0}").format(goods)


def _how_it_goes(order):
	if order.collects:
		return _("the customer collects it")
	chosen = where_to.for_a_row(order)
	if not order.abroad:
		return chosen or _("it is delivered")
	return " · ".join(part for part in (_("sent abroad, to {0}").format(order.abroad), chosen) if part)


def _hand_group(waiting):
	if not frappe.has_permission(DELIVERY_NOTE, "submit"):
		return None
	rows = []
	for order in waiting:
		for draft in order.drafts:
			way = both_ways.way_of_note(order, draft) if order.both else None
			collects = order.collects or way == COLLECT
			rows.append(
				_row(
					(_("Order {0}: hand it over") if collects else _("Order {0}: send it out")).format(
						order.order_number
					),
					(
						order.shop,
						_("ready to collect")
						if order.ready_to_collect_on and (collects or not order.both)
						else (_("not marked ready to collect yet") if collects else None),
						_("goods of both parts are on it: look before it goes")
						if order.both and not way
						else way and _how_a_part_goes(order, way),
						not collects
						and not way
						and (order.abroad or where_to.for_a_row(order))
						and _how_it_goes(order),
						cash.for_a_row(order, draft),
						draft,
					),
					DELIVERY_NOTE,
					draft,
				)
			)
	return _group(
		"hand",
		_("Each is a draft Delivery Note. Submit it when the goods go: that books them out of stock."),
		rows,
	)


def _asked_group():
	"""Goods that customers bring back, for somebody who does not read store orders: each opens the Delivery
	Note they went out with, whose line says what the customer wants and takes them back."""
	return _group(
		"asked",
		_("They bring goods back. Each opens the Delivery Note the goods went out with."),
		[
			_row(
				_("Order {0}: take the goods back when they are here").format(order.order_number),
				(order.store_name or order.external_instance, say.words),
				DELIVERY_NOTE,
				note,
			)
			for order, say, note in after_sale.for_the_storekeeper()
		],
	)


def _stay_group():
	"""Packed goods of orders that are not sent after all: a parcel that is in no list any more would stand on
	the table until somebody asks about it."""
	return _group(
		"stay",
		_("They are packed and not sent after all. Each opens its Delivery Note, which says what to do."),
		[
			_row(
				(
					_("Order {0}: put the goods back on the shelf")
					if back
					else _("Order {0}: keep the parcel here for now")
				).format(order.order_number),
				(
					order.store_name or order.external_instance,
					_("the shop cancelled or refunded it") if back else _("the customer wants to cancel"),
					note,
				),
				DELIVERY_NOTE,
				note,
			)
			for order, note, back in withdrawn.parcels()
		],
	)


def _claims_group():
	return _group(
		"claims",
		_("Each opens its claim. Write how it ended, and say there that it is settled."),
		[
			_row(
				f"{claim.item_name or claim.name}",
				(claim.customer_name, _date(claim.complaint_date), claim.name),
				after_sale.CLAIM,
				claim.name,
			)
			for claim in after_sale.open_claims()
		],
	)
