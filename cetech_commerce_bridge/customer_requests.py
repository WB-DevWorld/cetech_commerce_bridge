# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A customer asks for something we do not have (Frank, 26 Dec 2026; docs/CUSTOMER_REQUESTS.md).

A customer asks at a shop, by phone or at an online shop for goods we cannot give them: ours but out
of stock, or new to us. Staff write it down as a **Bridge Customer Request**: who asked, for what, how
many, and at which shop or store of which company they want it. ERPNext's own Material Request stays
the buying document. This module keeps only who asked, and the link.

1. **In stock already.** The request names an Item and its shop or store holds enough that nobody else
   waits for (ERPNext's Bin: on hand less what Sales Orders hold, less what stands ready for customers
   who asked before and have not been told yet): no Material Request; the request says In stock, tell
   the customer.
2. **Known product, not in stock.** The request joins the one **draft** Material Request (Purchase) of
   its company that collects customers' requests, one row for each Item and warehouse, in the Item's
   own unit. Only what is not covered is added: what all waiting requests for that Item and company
   need, this one included, less what such drafts already hold, less what ERPNext says is asked for or
   on order in the company's warehouses (Bin: indented and ordered). A request never adds more than its
   own pieces, so goods that came in at another warehouse are not asked for a second time. Where
   nothing is left to add, the request says what covers it and adds nothing. The draft stays a draft:
   a buyer checks it and submits it. Once it is submitted, the next request starts a new draft. A
   submitted Material Request is never changed from here.
3. **New product.** With no Item there is nothing ERPNext can ask for: the request waits for the
   product to be added. When a person puts the Item on it and saves, rules 1 and 2 apply.
4. **Arrival.** When goods come into a warehouse, they are noted (a Stock Ledger Entry never waits for
   this), and within about a minute the requests that wait for that Item at that warehouse are marked
   Arrived, tell the customer: the oldest first, as far as the free pieces reach. Whoever wrote the
   request down gets a note under the bell. Goods in another warehouse do not count. Once an hour every
   waiting request is looked at again, in case a note was lost.
5. **Told, or closed.** A person tells the customer and presses Customer Told. Close Without Goods takes
   what the request added off its Material Request while that is a draft, and says so when it is not.

Which Material Requests are ours is read from the requests themselves: a request holds the Material
Request it was put on, as a Store Order holds its Sales Order. No box is added to ERPNext's record.
A draft made here can be deleted as usual: its requests forget it and stand as New again.

**The online door.** A shop sends ``POST /api/method/cetech_commerce_bridge.customer_requests.receive``
with the login named on its Store Connection, whose only role is **Customer Request Sender**. Off
until a System Manager ticks Receive Customer Requests from This Store. The company and the warehouse
are the Store Connection's (Company for Orders, Warehouse for Order Lines, or its market's), never the
body's. The same ``request_id`` again answers the same and makes nothing new. ``status`` tells the shop
where one of its own requests stands, in one word.

**A store that holds several shops** (26 Dec 2026). One Medusa store serves several shops, each a sales
channel, built by teams of their own and selling for companies of their own. So a line under Sales
Channel for Each Medusa Sales Channel may name **This Shop's Login for Customer Requests** and the
**Shop or Store Its Requests Are For**. A request sent with that login is that shop's: it goes to that
shop or store, in the books of the company the shop or store belongs to, and it carries the shop's
sales channel (``shop_channel``). The connection's own Company for Orders is not asked for, so a store
like that leaves it empty. A shop reads, changes, finishes and takes back its own lines only: another
shop of the same store is another shop. The login named for the whole store goes on working beside
them, for the Company for Orders, and its lines are not any one shop's.

**A line the shop answers for itself** (decision D75, second part; the shop teams' CETECH-ERPNext
issues 202 and 206). A shop adds equal wishes up into one line and sends ``customers``, how many of
its customers stand behind it, with no name and no contact: it tells its own customers.

6. **Nobody here has to ring anyone for such a line.** Its goods count as any request's do, but when
   they are here it stands as "In stock" or "Arrived, the shop tells its customers": it is never among
   Customers to Tell, and nobody gets a note under the bell. It is finished when the shop says so
   (``told``), or when a person presses The Shop Has Told Them or closes it.
7. **More customers joined.** The shop sends the same ``request_id`` with other numbers. While the
   line's goods are not on a Material Request that is no longer a draft, and are not here yet, its
   quantity, ``customers``, ``needed_by`` and ``buying_as`` are taken and it is placed afresh by rules 1
   and 2: what it added before comes off its row of the draft in the same save, so the draft keeps
   its number. Only this door may do that. A person at the screen still closes a placed request and
   writes a new one, and a request for one named customer stays as it was first sent. A line that can
   no longer change answers why in one word: ``ordered`` or ``finished``.
8. ``status`` also names the request's Material Request and the day its row asks the goods for, while
   it waits on one. ``statuses`` answers for up to a hundred of the shop's own requests at once. For a
   line both also say how many pieces, as the shop counts them, for how many customers stand on it
   (asked by the Matlao team, CETECH-ERPNext issue 202): a shop whose last answer was lost reads there
   which of its messages was taken.
9. **Goods that came without their Material Request.** Goods a submitted Material Request asks for may
   be bought with a cash bill (a Purchase Invoice with Update Stock), which cannot name it: they come
   in, the request is marked, and ERPNext goes on counting them as asked for, because the Material
   Request stays Pending. So pieces the store app's own requests added to a submitted Material Request
   no longer count as coming once those requests have arrived, been told or been closed, as far as its
   row is still open, and never below nought. What another request still waits for there, a buyer's own
   pieces and what is on a Purchase Order stay counted. The Material Request is never changed: at the
   moment the request is marked it gets one comment, which says that it can be stopped if nothing more
   is to be bought.
10. **A shop takes a line back** (agreed with the Matlao team, CETECH-ERPNext issue 202). None of the
   shop's customers wants the goods any more: it sends the same ``request_id`` with ``quantity`` 0. A
   line it answers for itself is closed without goods, with a reason that says so, and what it added
   comes off the draft Material Request, as when a person closes it. Once the goods are ordered or
   here the answer is ``"changed": false, "why": "ordered"`` and nothing changes: the goods come and
   are sold as stock, and a note on the request tells staff so. A request that names a customer is
   not closed this way: staff close it.
11. **A shop finishes a line whose goods came only in part** (asked by the storefront team,
   CETECH-ERPNext issue 206). A line is marked as arrived only when all its pieces are there (rule 4).
   Where the last pieces never come, for example because they arrived broken and nobody sends new
   ones, the shop may have told and served all its customers from the rest. Only the shop knows that,
   so ``told`` is also taken for a line it answers for itself whose goods are ordered and of which
   some have come into its warehouse since the line was written down. The line is finished as
   Customer told, a note says how it was finished, and what still comes for it is sold as stock.
   Where its pieces are still asked for on a submitted Material Request they no longer count as coming
   (rule 9), and that Material Request gets one comment. With none of its goods here ``told`` is
   refused as before: a line nobody wants any more is rule 10's, and after the order it is staff's.
12. **Goods that came and wait to be checked** (27 Dec 2026) stand in a warehouse of the type
   Receiving, which nothing is sold from (``guided/checking.py``). They are off the Purchase Order and on
   no shelf, so for a while ERPNext shows nothing on the way. They count as coming, so that the next
   customer who asks is covered by them and nobody buys them twice. A request is marked as arrived when
   they reach its own shop or store (rule 4), not before.
13. **From the customer's words to the Item** (27 Dec 2026; ``new_products.py``). A request that waits
   for a product (rule 3) shows to whoever adds products, in the PIM. Once it is added, the request
   names it, with every other waiting request in the same words, and takes its Item by itself as soon
   as there is nothing to choose. Where the product has versions a person chooses on the request.
14. **Brought instead of bought** (27 Dec 2026; ``guided/bring.py``). Where another shop or store of the
   company holds all that a request waits for, a person may have it brought. What the request added comes
   off its draft, and the request goes on a Material Request of ERPNext's kind Material Transfer, made for
   it alone and submitted at once: it buys nothing and moves nothing. Until a storekeeper has booked the
   move those pieces are free to nobody where they stand. The goods are for that customer: when they come,
   a request whose move is booked is marked before the others. Where it is marked from other goods, told
   or closed before, its move is stopped. For the shop this is still ``on_order``, with no day.

Nothing here sends the customer a message, takes a payment or holds goods back for anyone.
"""

import json
import math
import re

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.utils import (
	add_days,
	cint,
	escape_html,
	flt,
	getdate,
	now_datetime,
	nowdate,
	validate_email_address,
)

from cetech_commerce_bridge.guided import bring, checking
from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.shop_shelves import RECEIVING, TRANSIT
from cetech_commerce_bridge.store_kinds import CONNECTION, MEDUSA, kind_of

REQUEST = "Bridge Customer Request"
MATERIAL_REQUEST = "Material Request"
ROLE = "Customer Request Sender"

NEW = "New"
WAITS_FOR_PRODUCT = "Waits for the product to be added"
IN_STOCK = "In stock, tell the customer"
IN_STOCK_SHOP = "In stock, the shop tells its customers"
ON_REQUEST = "On a Material Request"
ARRIVED = "Arrived, tell the customer"
ARRIVED_SHOP = "Arrived, the shop tells its customers"
TOLD = "Customer told"
CLOSED = "Closed without goods"
# Not placed yet: saving such a request places it.
NOT_PLACED = (NEW, WAITS_FOR_PRODUCT)
# The goods are here and nobody has told the customer: somebody here has to.
TO_TELL = (IN_STOCK, ARRIVED)
# The goods are here for a line an online shop answers for itself: nobody here has to ring anyone.
SHOP_TELLS = (IN_STOCK_SHOP, ARRIVED_SHOP)
# The goods stand ready, whoever tells the customers.
READY = (*TO_TELL, *SHOP_TELLS)
# Still without their goods.
STILL_WAIT = (NEW, WAITS_FOR_PRODUCT, ON_REQUEST)
FINISHED = (TOLD, CLOSED)
# No longer waiting for goods of a Material Request: they are here, or are not wanted any more (rule 9).
GOODS_NOT_AWAITED = (ARRIVED, ARRIVED_SHOP, TOLD, CLOSED)

# What only the rules write, and what only the online door writes.
SET_BY_THE_RULES = (
	"status",
	"material_request",
	"added_qty",
	"covered_by",
	"told_on",
	"told_by",
	"closed_why",
	"details_erased_on",
	"new_product",
)
FROM_THE_DOOR = (
	"external_instance",
	"shop_channel",
	"request_id",
	"shop_quantity",
	"customers",
	"missing",
	"buying_kinds",
)
# A store that holds several shops: the lines of its connection, and what says whose a request is.
CHANNEL_ROW = "Bridge Medusa Channel"
CHANNELS = "medusa_channels"
ITS_SHOP = ("external_instance", "shop_channel")
# What the door writes again when a shop sends new numbers for a line it answers for itself.
AGAIN_FROM_THE_DOOR = ("shop_quantity", "customers", "buying_kinds")
# What cannot change once the request is placed: the Material Request holds it.
PLACED = ("item", "quantity", "uom", "company", "warehouse")

# Goods that came in, for the round of every minute: [Item, warehouse] as JSON.
ARRIVALS = "bridge_customer_request_arrivals"
TINY = 0.000001

# The door: what a shop may send, and how long.
SHORT = 140
LONGEST = {"asked_for": 1000}
TEXTS = (
	"request_id",
	"customer_name",
	"phone",
	"email",
	"sku",
	"asked_for",
	"missing",
	"needed_by",
	"town",
)
REQUEST_NUMBER = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MOST_AT_ONCE = 100000
BUYING_AS = {"retail": "For themselves", "bulk": "In bulk", "business": "For a business"}
# A shop that calls its business customers wholesale is understood.
ALSO_BUYING_AS = {"wholesale": "business"}
SEVERAL_WAYS = "In several of these ways"
# Why the shop could not give it, as the shop says it and as staff read it.
MISSING = {
	"sold_out": "It was sold out",
	"version": "The version they wanted is not there",
	"unknown": "The shop does not have this product",
}
AT_THE_ONLINE_SHOP = "At the online shop"
FOR_THE_SHOP = {
	NEW: "waiting",
	WAITS_FOR_PRODUCT: "waiting",
	IN_STOCK: "in_stock",
	IN_STOCK_SHOP: "in_stock",
	ON_REQUEST: "on_order",
	ARRIVED: "arrived",
	ARRIVED_SHOP: "arrived",
	TOLD: "told",
	CLOSED: "closed",
}
# Why a line's numbers stay as they are, for the shop, in one word.
ORDERED = "ordered"
IS_FINISHED = "finished"
MOST_ASKED_ABOUT = 100


# Saving a request
# ----------------


def check(doc):
	"""Validate: who asked, what for, and where. What the rules set cannot be typed."""
	_keep_what_the_rules_set(doc)
	for field in ("customer_name", "phone", "email", "asked_for", "town", "note"):
		doc.set(field, str(doc.get(field) or "").strip() or None)
	# A line the shop answers for itself names nobody, and a customer who was erased is named no more.
	if not shop_tells(doc) and not doc.details_erased_on:
		if not doc.customer_name:
			frappe.throw(_("Enter the customer's name."), frappe.ValidationError)
		if not doc.phone and not doc.email:
			frappe.throw(
				_(
					"Enter the customer's phone number or email, so that somebody can tell them when the goods are here."
				),
				frappe.ValidationError,
			)
	if doc.email and not validate_email_address(doc.email):
		frappe.throw(
			_("The email address is not one. Correct it, or leave it empty."), frappe.ValidationError
		)
	if not doc.item and not doc.asked_for:
		frappe.throw(_("Choose the Item, or write what the customer asked for."), frappe.ValidationError)
	if flt(doc.quantity) <= 0:
		frappe.throw(_("How Many has to be more than nought."), frappe.ValidationError)
	_check_once_placed(doc)
	_check_place(doc)
	_check_item(doc)
	if doc.needed_by and _changed(doc, "needed_by") and getdate(doc.needed_by) < getdate(nowdate()):
		frappe.throw(
			_("Needed By is a day that has passed. Choose today or a later day, or leave it empty."),
			frappe.ValidationError,
		)


def _changed(doc, *fields):
	return doc.is_new() or any(doc.has_value_changed(field) for field in fields)


def shop_tells(doc):
	"""Whether an online shop answers for this line itself: it said how many customers stand behind it."""
	return cint(doc.get("customers")) > 0


def _keep_what_the_rules_set(doc):
	"""A box the rules fill keeps what they put there, whatever a person or a program sends."""
	before = None if doc.is_new() else doc.get_doc_before_save()
	for field in (*SET_BY_THE_RULES, *FROM_THE_DOOR):
		if before:
			if field in AGAIN_FROM_THE_DOOR and doc.flags.new_numbers_from_the_door:
				continue
			doc.set(field, before.get(field))
		elif field in FROM_THE_DOOR and doc.flags.from_the_door:
			continue
		elif field == "status":
			doc.status = NEW
		else:
			doc.set(field, None)


def _check_once_placed(doc):
	before = None if doc.is_new() else doc.get_doc_before_save()
	if not before or before.status in NOT_PLACED:
		return
	# Only the online door changes How Many of a placed line, and only after `_why_not` let it.
	unlocked = ("quantity",) if doc.flags.new_numbers_from_the_door else ()
	changed = [
		_(doc.meta.get_label(field))
		for field in PLACED
		if field not in unlocked and doc.has_value_changed(field)
	]
	if changed:
		frappe.throw(
			_(
				'This request already stands as "{0}", so {1} cannot be changed. Press Close Without Goods and write a new request.'
			).format(_(before.status), ", ".join(changed)),
			frappe.ValidationError,
		)


def _check_place(doc):
	if not doc.company or not doc.warehouse or not _changed(doc, "company", "warehouse"):
		return
	found = frappe.db.get_value(
		"Warehouse",
		doc.warehouse,
		["company", "is_group", "disabled", "is_rejected_warehouse"],
		as_dict=True,
	)
	if not found:
		return
	if found.company != doc.company:
		frappe.throw(
			_("{0} is not a shop or store of {1}. Choose one of {1}'s.").format(doc.warehouse, doc.company),
			frappe.ValidationError,
		)
	if found.is_group:
		frappe.throw(
			_("{0} is a group of warehouses. Choose the shop or store itself.").format(doc.warehouse),
			frappe.ValidationError,
		)
	if found.disabled or found.is_rejected_warehouse:
		frappe.throw(
			_("Nothing is sold from {0}. Choose the shop or store the customer wants it at.").format(
				doc.warehouse
			),
			frappe.ValidationError,
		)


def _check_item(doc):
	"""The Item can be asked for, and How Many is counted in its own unit (``stock_qty``)."""
	if not doc.item:
		doc.stock_qty = flt(doc.quantity)
		return
	item = frappe.db.get_value("Item", doc.item, ["disabled", "has_variants", "stock_uom"], as_dict=True)
	if not item:
		return
	if _changed(doc, "item"):
		if why := item_problem(doc.item, item):
			frappe.throw(why, frappe.ValidationError)
	factor = 1
	if doc.uom and doc.uom != item.stock_uom:
		factor = flt(
			frappe.db.get_value(
				"UOM Conversion Detail",
				{"parent": doc.item, "parenttype": "Item", "uom": doc.uom},
				"conversion_factor",
			)
		)
		if not factor:
			frappe.throw(
				_(
					"{0} is not counted in {1}. Choose one of its units, or leave Unit empty to count in {2}."
				).format(doc.item, doc.uom, item.stock_uom),
				frappe.ValidationError,
			)
	doc.stock_qty = flt(flt(doc.quantity) * factor, 6)
	whole = frappe.db.get_value("UOM", item.stock_uom, "must_be_whole_number")
	if (
		whole
		and abs(doc.stock_qty - round(doc.stock_qty)) > TINY
		and _changed(doc, "item", "quantity", "uom")
	):
		frappe.throw(
			_("{0} is counted in whole {1}. Type a whole number.").format(doc.item, item.stock_uom),
			frappe.ValidationError,
		)


def item_problem(code, item=None):
	"""Why this Item cannot be asked for, in plain words; None when it can."""
	item = item or frappe.db.get_value("Item", code, ["disabled", "has_variants"], as_dict=True)
	if not item:
		return _("ERPNext has no Item {0}.").format(code)
	if item.disabled:
		return _(
			"{0} is switched off in ERPNext, so it cannot be asked for. Choose another Item, or leave Item empty and write what the customer asked for."
		).format(code)
	if item.has_variants:
		return _("{0} has several versions. Choose the version the customer wants.").format(code)
	return None


def place(doc):
	"""On save: a request that is not placed yet is placed by rules 1 to 3. Never stops the save.

	A line whose numbers its shop sent again (rule 7) is placed afresh by rules 1 and 2. That one does
	stop the save when ERPNext refuses: the shop is answered with the fault and the line stays as it was."""
	again = (
		bool(doc.flags.new_numbers_from_the_door)
		and doc.status == ON_REQUEST
		# Another count of customers alone asks for nothing else.
		and (doc.has_value_changed("stock_qty") or doc.has_value_changed("needed_by"))
	)
	if doc.status not in NOT_PLACED and not again:
		return
	if not doc.item:
		if doc.status != WAITS_FOR_PRODUCT:
			doc.db_set("status", WAITS_FOR_PRODUCT)
		# Rule 13. That module reads this one, so it is asked for here.
		from cetech_commerce_bridge import new_products

		new_products.look_for_the_same(doc)
		return
	# Whoever asked before comes first: goods that are here and not yet looked at are theirs.
	mark_arrived(doc.item, doc.warehouse, apart_from=doc.name)
	free = free_pieces(doc.item, doc.warehouse)
	if free + TINY >= flt(doc.stock_qty):
		said = None
		if again:
			said = _take_off(
				doc, _("Customer request {0} has new numbers and is in stock now: {1} of {2} taken off.")
			)
			doc.db_set({"material_request": None, "added_qty": 0, "covered_by": None})
		doc.db_set("status", IN_STOCK_SHOP if shop_tells(doc) else IN_STOCK)
		words = _("{0} holds {1} that nobody else waits for. No Material Request was needed.").format(
			doc.warehouse, _number(free)
		)
		_note(doc, " ".join(filter(None, (words, _whose_turn(doc), said))))
		return
	if again:
		_join_material_request(doc)
		return
	frappe.db.savepoint("bridge_customer_request")
	try:
		_join_material_request(doc)
	except Exception as error:
		frappe.db.rollback(save_point="bridge_customer_request")
		frappe.clear_last_message()
		frappe.log_error(
			title=_("Store app: customer request not put on a Material Request"),
			message=frappe.get_traceback(),
		)
		if doc.status != NEW:
			doc.db_set("status", NEW)
		_note(
			doc,
			_(
				"It could not be put on a Material Request. ERPNext said: {0} Put that right, then save this request again."
			).format(str(error)[:300]),
		)


def _whose_turn(doc):
	"""Who tells the customers now that the goods are here, in words."""
	if shop_tells(doc):
		return _("The shop tells its customers itself: nobody here has to ring anyone.")
	return _("Tell the customer.")


def forget(doc):
	"""On trash: what the request added goes off its draft Material Request, as when it is closed.

	A request an online shop sent is closed before it is deleted. The shop asks for it by its number, and
	of a deleted one it is told nothing: it would never learn that nobody works on it any more."""
	if doc.request_id and doc.status not in FINISHED:
		frappe.throw(
			_(
				"An online shop sent this request and asks how it stands. Press Close Without Goods and write why: then the shop reads that it is closed."
			),
			frappe.ValidationError,
		)
	_take_off(doc)


# The Material Request
# --------------------


def _join_material_request(doc):
	"""Rule 2: add what is not covered to the company's collecting draft, or say what covers it.

	A line that is placed afresh (rule 7) stays on the draft it is on. What it added before is counted
	off and its row is set to what it needs now, in one save, so the draft keeps its number."""
	from cetech_commerce_bridge.guided import for_orders

	# One request at a time for a company, so that two saved at the same moment share one draft.
	frappe.db.get_value("Company", doc.company, "name", for_update=True)
	mine = flt(doc.stock_qty)
	request, row, before = _own_row(doc)
	waiting = waiting_pieces(doc.item, doc.company, apart_from=doc.name)
	held = draft_pieces(doc.item, doc.company) - before
	coming = coming_pieces(doc.item, doc.company)
	# What is asked for or on order beyond what earlier requests wait for counts for this one, and beyond
	# what orders wait for that the shelf cannot fill. What is brought for another customer stands on both
	# sides.
	spare = max(held + coming - waiting - for_orders.spoken_for(doc.item, doc.company), 0)
	add = max(mine - spare, 0)
	if add <= TINY:
		said = None
		if before:
			said = _take_off(
				doc, _("Customer request {0} has new numbers and is covered now: {1} of {2} taken off.")
			)
		# What ERPNext says is on the way is named first; the collecting draft only where that is not enough.
		covered = _what_covers(doc.item, doc.company)
		ours = None if covered and coming + TINY >= mine else _draft_holding(doc.item, doc.company)
		doc.db_set({"status": ON_REQUEST, "material_request": ours, "added_qty": 0, "covered_by": covered})
		words = [covered, _("the draft Material Request {0}").format(ours) if ours else None]
		words = _(
			"Covered by what is already asked for or on order ({0}). Nothing was added to a Material Request."
		).format(", ".join(filter(None, words)) or _("it is not named: look at the Item's stock levels"))
		_note(doc, " ".join(filter(None, (words, said))))
		return
	request = (
		request
		or _collecting_draft(doc.company)
		or frappe.get_doc(
			{
				"doctype": MATERIAL_REQUEST,
				"material_request_type": "Purchase",
				"company": doc.company,
				"transaction_date": getdate(nowdate()),
			}
		)
	)
	row = row or _row(request, doc.item, doc.warehouse)
	was = (flt(row.qty), getdate(row.schedule_date)) if row else None
	if row:
		row.qty = flt(row.qty) - before + add
	else:
		item = frappe.db.get_value(
			"Item",
			doc.item,
			["item_name", "description", "stock_uom", "item_group", "brand", "lead_time_days"],
			as_dict=True,
		)
		row = request.append(
			"items",
			{
				"item_code": doc.item,
				"item_name": item.item_name,
				"description": item.description or item.item_name,
				"item_group": item.item_group,
				"brand": item.brand,
				"qty": add,
				"uom": item.stock_uom,
				"stock_uom": item.stock_uom,
				"conversion_factor": 1,
				"warehouse": doc.warehouse,
				# ERPNext's own default: the Item's lead time from today.
				"schedule_date": _default_day(item.lead_time_days),
			},
		)
	if day := _earliest_day(doc, request):
		row.schedule_date = day
	elif before and not doc.needed_by and doc.has_value_changed("needed_by"):
		# The line named the row's day and names none now, and nobody else does: ERPNext's default again.
		row.schedule_date = _default_day(frappe.db.get_value("Item", doc.item, "lead_time_days"))
	follows = was != (flt(row.qty), getdate(row.schedule_date))
	if follows:
		_as_the_store_app(request.save)
	rest = mine - add
	covered = _what_covers(doc.item, doc.company) if rest > TINY else None
	doc.db_set(
		{"status": ON_REQUEST, "material_request": request.name, "added_qty": add, "covered_by": covered}
	)
	if doc.flags.new_numbers_from_the_door:
		words = _("This line has {0} on the draft Material Request {1} now. It had {2}.").format(
			_number(add), request.name, _number(before)
		)
		said = _("Customer request {0} has new numbers: {1} of {2} for {3} now. It had {4}.").format(
			doc.name, _number(add), doc.item, doc.warehouse, _number(before)
		)
	else:
		words = _("{0} added to the draft Material Request {1}. A buyer checks it and submits it.").format(
			_number(add), request.name
		)
		said = _("Customer request {0}: {1} of {2} for {3}.").format(
			doc.name, _number(add), doc.item, doc.warehouse
		)
	if rest > TINY:
		words += " " + _("The other {0} are covered by what is already asked for or on order.").format(
			_number(rest)
		)
	_note(doc, words)
	if follows:
		request.add_comment("Comment", said)


def _own_row(doc):
	"""For a placed line: the draft it is on, its row there, and the pieces it added that are still on
	that row. A request that is placed for the first time has none of the three."""
	if doc.status != ON_REQUEST or not doc.material_request:
		return None, None, 0
	if frappe.db.get_value(MATERIAL_REQUEST, doc.material_request, "docstatus") != 0:
		return None, None, 0
	request = frappe.get_doc(MATERIAL_REQUEST, doc.material_request)
	row = _row(request, doc.item, doc.warehouse)
	return request, row, min(flt(doc.added_qty), flt(row.qty)) if row else 0


def _default_day(lead_time_days):
	"""ERPNext's own Required By for a new row: the Item's lead time from today."""
	return getdate(add_days(nowdate(), cint(lead_time_days)))


def _as_the_store_app(work):
	"""Save or delete a Material Request as the store app itself, not as the person at the screen.

	ERPNext fills a Material Request's lines through its own item details, which refuses a login that
	may not read Items: the shop's login at the online door may read nothing, and ERPNext gives a Sales
	Manager no right to Items. Whoever may write a request down may have its goods asked for, so the
	draft is the store app's own, as a Store Order's draft Sales Order is. Only this one save or delete
	runs so, and the person is put back whatever happens.

	What ERPNext tells whoever saved it in passing ("Item rates have been updated based on the selected
	Buying Price List…") is not shown: sales staff wrote a request down and saved no such draft. A
	refusal and every other message stay."""
	person = frappe.session.user
	said = len(frappe.local.message_log or [])
	frappe.session.user = "Administrator"
	try:
		done = work()
	finally:
		frappe.session.user = person
	log = frappe.local.message_log or []
	frappe.local.message_log = log[:said] + [row for row in log[said:] if not row.get("alert")]
	return done


def _row(request, item, warehouse):
	"""The draft's row for this Item and warehouse that is counted in the Item's own unit, or None."""
	for row in request.get("items") or []:
		if row.item_code == item and row.warehouse == warehouse and flt(row.conversion_factor or 1) == 1:
			return row
	return None


def _earliest_day(doc, request):
	"""The earliest day a customer on this row named, never before the Material Request's own day.
	None when nobody named one: the row keeps ERPNext's default."""
	days = [getdate(doc.needed_by)] if doc.needed_by else []
	if not request.is_new():
		days += [
			getdate(day)
			for day in frappe.get_all(
				REQUEST,
				filters={
					"material_request": request.name,
					"item": doc.item,
					"warehouse": doc.warehouse,
					"status": ON_REQUEST,
					"needed_by": ("is", "set"),
					"name": ("!=", doc.name),
				},
				pluck="needed_by",
			)
		]
	if not days:
		return None
	return max(min(days), getdate(request.transaction_date or nowdate()))


# A move that the store app asked for, for one request alone (rule 14) or for one order (guided/for_orders.py).
FOR_ONE_CUSTOMER = (
	"mr.material_request_type = 'Material Transfer' and (ifnull(line.sales_order, '') != '' or exists "
	f"(select 1 from `tab{REQUEST}` asked where asked.material_request = mr.name))"
)
OURS = f"exists (select 1 from `tab{REQUEST}` asked where asked.material_request = mr.name)"


def _collecting_draft(company):
	"""The company's draft Material Request that collects customers' requests: the oldest, or None."""
	found = frappe.db.sql(
		f"""select mr.name from `tabMaterial Request` mr
		where mr.docstatus = 0 and mr.material_request_type = 'Purchase' and mr.company = %s and {OURS}
		order by mr.creation asc, mr.name asc limit 1""",
		(company,),
	)
	return frappe.get_doc(MATERIAL_REQUEST, found[0][0]) if found else None


def _draft_holding(item, company):
	"""Such a draft that has this Item on it, or None."""
	found = frappe.db.sql(
		f"""select mr.name from `tabMaterial Request` mr
		join `tabMaterial Request Item` line on line.parent = mr.name
		where mr.docstatus = 0 and mr.material_request_type = 'Purchase' and mr.company = %s
		and line.item_code = %s and {OURS}
		order by mr.creation asc, mr.name asc limit 1""",
		(company, item),
	)
	return found[0][0] if found else None


def draft_pieces(item, company):
	"""How many pieces of an Item the company's collecting drafts hold."""
	found = frappe.db.sql(
		f"""select sum(line.stock_qty) from `tabMaterial Request Item` line
		join `tabMaterial Request` mr on mr.name = line.parent
		where mr.docstatus = 0 and mr.material_request_type = 'Purchase' and mr.company = %s
		and line.item_code = %s and {OURS}""",
		(company, item),
	)
	return flt(found[0][0]) if found else 0


def coming_pieces(item, company):
	"""What ERPNext says is asked for or on order of an Item in the company's warehouses (Bin), less
	what will not come that way any more (rule 9), and what came and waits to be checked: it is on no
	shelf yet, and nobody buys it a second time (rule 12). Never below nought."""
	found = frappe.db.sql(
		"""select sum(bin.indented_qty + bin.ordered_qty) from `tabBin` bin
		join `tabWarehouse` warehouse on warehouse.name = bin.warehouse
		where bin.item_code = %s and warehouse.company = %s""",
		(item, company),
	)
	coming = flt(found[0][0]) if found else 0
	coming = max(coming - sum(_no_longer_coming(item, company).values()), 0)
	return coming + sum(checking.standing(company, item).values())


def _no_longer_coming(item, company):
	"""Rule 9: ``{(Material Request, warehouse): pieces}`` of an Item that ERPNext still counts as asked
	for, and that nobody waits for through that Material Request any more.

	Only pieces the store app's own requests added, on a submitted Material Request that is not
	stopped, and only as far as its row is still open (asked for, with no Purchase Order yet): goods
	that came through their Purchase Order are counted off by ERPNext itself, and are not counted off
	twice. What a request that still waits there added is left, and so is what a buyer added himself."""
	done, still = {}, {}
	for row in frappe.get_all(
		REQUEST,
		filters={
			"item": item,
			"company": company,
			"material_request": ("is", "set"),
			"added_qty": (">", 0),
			"status": ("in", (ON_REQUEST, *GOODS_NOT_AWAITED)),
		},
		fields=["material_request", "warehouse", "status", "added_qty"],
	):
		pieces = still if row.status == ON_REQUEST else done
		key = (row.material_request, row.warehouse)
		pieces[key] = pieces.get(key, 0) + flt(row.added_qty)
	if not done:
		return {}
	open_rows = frappe.db.sql(
		"""select line.parent, line.warehouse, sum(line.stock_qty - line.ordered_qty)
		from `tabMaterial Request Item` line
		join `tabMaterial Request` mr on mr.name = line.parent
		where line.item_code = %(item)s and line.parent in %(names)s and mr.docstatus = 1
		and mr.status != 'Stopped' and mr.material_request_type = 'Purchase'
		and line.stock_qty > line.ordered_qty
		group by line.parent, line.warehouse""",
		{"item": item, "names": sorted({name for name, _warehouse in done})},
	)
	gone = {}
	for name, warehouse, still_open in open_rows:
		key = (name, warehouse)
		pieces = min(done.get(key, 0), max(flt(still_open) - still.get(key, 0), 0))
		if pieces > TINY:
			gone[key] = pieces
	return gone


def waiting_pieces(item, company, apart_from=None):
	"""How many pieces of an Item the requests of a company still wait for."""
	found = frappe.db.sql(
		f"""select sum(stock_qty) from `tab{REQUEST}`
		where item = %s and company = %s and status = %s and name != %s""",
		(item, company, ON_REQUEST, apart_from or ""),
	)
	return flt(found[0][0]) if found else 0


def _what_covers(item, company):
	"""The Material Request or Purchase Order that still has this Item to come, in words, or None.

	Only its number is kept, as text: a buyer's own record is never linked from here, so that it can
	be changed and deleted as before. A Material Request whose pieces no longer count as coming
	(rule 9) is passed over, and so is a move that is made for one customer (rule 14)."""
	found = frappe.db.sql(
		f"""select mr.name, line.warehouse, sum(line.stock_qty - line.ordered_qty)
		from `tabMaterial Request Item` line
		join `tabMaterial Request` mr on mr.name = line.parent
		join `tabWarehouse` warehouse on warehouse.name = line.warehouse
		where line.item_code = %s and warehouse.company = %s and mr.docstatus = 1
		and mr.status != 'Stopped' and mr.material_request_type != 'Material Issue'
		and line.stock_qty > line.ordered_qty and not ({FOR_ONE_CUSTOMER})
		group by mr.name, line.warehouse
		order by mr.creation asc, mr.name asc""",
		(item, company),
	)
	gone = _no_longer_coming(item, company) if found else {}
	for name, warehouse, still_open in found:
		if flt(still_open) - gone.get((name, warehouse), 0) > TINY:
			return _("Material Request {0}").format(name)
	found = frappe.db.sql(
		"""select po.name from `tabPurchase Order Item` line
		join `tabPurchase Order` po on po.name = line.parent
		where line.item_code = %s and po.company = %s and po.docstatus = 1
		and po.status not in ('Closed', 'On Hold') and line.qty > line.received_qty
		order by po.creation asc limit 1""",
		(item, company),
	)
	if found:
		return _("Purchase Order {0}").format(found[0][0])
	for (_item, warehouse), pieces in checking.standing(company, item).items():
		return _("{0} that came and wait to be checked in {1}").format(_number(pieces), warehouse)
	return None


def _take_off(doc, said=None):
	"""Take what a request added off its Material Request while that is a draft.

	Returns what happened, in words, or None when the request had nothing on one. ``said`` is what
	the Material Request's activity says when the request is not being closed (rule 7)."""
	if doc.status != ON_REQUEST or not doc.material_request or flt(doc.added_qty) <= TINY:
		return None
	state = frappe.db.get_value(MATERIAL_REQUEST, doc.material_request, "docstatus")
	if state is None:
		return None
	if bring.is_move(doc.material_request):
		return bring.let_go(doc)
	if state != 0:
		return _(
			"The Material Request {0} is no longer a draft, so nothing was changed on it. Tell the buyer if these goods are not wanted any more."
		).format(doc.material_request)
	request = frappe.get_doc(MATERIAL_REQUEST, doc.material_request)
	row = _row(request, doc.item, doc.warehouse)
	if not row:
		return _("The draft Material Request {0} no longer had these goods on it.").format(request.name)
	taken = min(flt(doc.added_qty), flt(row.qty))
	if flt(row.qty) - taken <= TINY:
		request.remove(row)
	else:
		row.qty = flt(row.qty) - taken
	if not request.get("items"):
		# Nothing is left on it. Whatever else points at it added nothing, and only forgets it.
		request.flags.bridge_emptied = True
		_as_the_store_app(request.delete)
		return _(
			"{0} taken off the draft Material Request {1}, which was empty then and was removed."
		).format(_number(taken), request.name)
	_as_the_store_app(request.save)
	request.add_comment(
		"Comment",
		(said or _("Customer request {0} was closed: {1} of {2} taken off.")).format(
			doc.name, _number(taken), doc.item
		),
	)
	return _("{0} taken off the draft Material Request {1}.").format(_number(taken), request.name)


def forget_material_request(doc, method=None):
	"""Material Request, on trash: a draft made here can be deleted as usual.

	The requests on it forget it. One that still waited stands as New again, with a note, so that a
	person sees that its goods are no longer asked for: saving it puts it on a new draft."""
	for name in frappe.get_all(REQUEST, filters={"material_request": doc.name}, pluck="name"):
		request = frappe.get_doc(REQUEST, name)
		values = {"material_request": None, "added_qty": 0}
		if request.status == ON_REQUEST and not doc.flags.bridge_emptied:
			values["status"] = NEW
			_note(
				request,
				_(
					"The draft Material Request {0} was deleted, so these goods are no longer asked for. Save this request again to put it on a new one, or close it."
				).format(doc.name),
			)
		request.db_set(values)


# Stock
# -----


def free_pieces(item, warehouse):
	"""What a warehouse holds of an Item that is promised to nobody: on hand, less what Sales Orders
	hold (Bin), less what stands ready for customers who asked and have not been told yet, less what is
	to be brought to another shop for a customer (rule 14)."""
	held = frappe.db.get_value(
		"Bin", {"item_code": item, "warehouse": warehouse}, ["actual_qty", "reserved_qty"], as_dict=True
	)
	on_hand = flt(held.actual_qty) - flt(held.reserved_qty) if held else 0
	return max(on_hand - _ready_pieces(item, [warehouse]).get(warehouse, 0), 0)


def _ready_pieces(item, warehouses):
	"""``{warehouse: pieces}`` that stand ready for customers who have not been told yet, by staff or
	by their shop, or that are to be brought to a customer elsewhere."""
	if not warehouses:
		return {}
	ready = dict(
		frappe.db.sql(
			f"""select warehouse, sum(stock_qty) from `tab{REQUEST}`
			where item = %(item)s and warehouse in %(warehouses)s and status in %(ready)s
			group by warehouse""",
			{"item": item, "warehouses": tuple(warehouses), "ready": READY},
		)
	)
	for warehouse, pieces in bring.promised(item, warehouses).items():
		ready[warehouse] = flt(ready.get(warehouse)) + pieces
	return ready


def ready_and_gone():
	"""``{request: pieces}`` of the requests whose goods came and do not all stand there any more, with what
	is left for each. Nothing is kept back for a customer, so a till or a web order may have sold them since.
	Whoever asked first has the first of what is there."""
	left, gone = {}, {}
	for name, item, warehouse, wanted, held in frappe.db.sql(
		f"""select request.name, request.item, request.warehouse, request.stock_qty,
			coalesce(bin.actual_qty, 0) - coalesce(bin.reserved_qty, 0)
		from `tab{REQUEST}` request
		left join `tabBin` bin on bin.item_code = request.item and bin.warehouse = request.warehouse
		where request.status in %(ready)s and coalesce(request.item, '') != ''
		order by request.creation asc, request.name asc""",
		{"ready": READY},
	):
		there = left.setdefault((item, warehouse), max(flt(held), 0))
		left[item, warehouse] = max(there - flt(wanted), 0)
		if there + TINY < flt(wanted):
			gone[name] = there
	return gone


@frappe.whitelist()
def where_is_it(item, company):
	"""How many free pieces of an Item each shop and store of one company holds:
	``[{"warehouse", "title", "pieces", "wait"}]``, counted as rule 1 counts them.

	``wait`` is "check" where goods stand that nobody has counted and checked yet, and "road" for goods on
	the road: they are the company's, and free to sell nowhere. Warehouse groups and warehouses for goods
	that were turned down are left out. No other company's stock is shown, and none of a company this
	person may not see."""
	_check_reader(company)
	if not item or not frappe.db.exists("Item", item):
		return []
	return places_of(item, company)


def places_of(item, company):
	"""The same without asking who reads it, for a page that this person may see anyway."""
	rows = frappe.db.sql(
		"""select warehouse.name, warehouse.warehouse_name,
			coalesce(bin.actual_qty, 0) - coalesce(bin.reserved_qty, 0), warehouse.warehouse_type
		from `tabWarehouse` warehouse
		left join `tabBin` bin on bin.warehouse = warehouse.name and bin.item_code = %s
		where warehouse.company = %s and warehouse.is_group = 0 and warehouse.disabled = 0
		and warehouse.is_rejected_warehouse = 0
		order by warehouse.warehouse_name asc, warehouse.name asc""",
		(item, company),
	)
	ready = _ready_pieces(item, [row[0] for row in rows])
	return [
		{
			"warehouse": name,
			"title": title or name,
			"pieces": max(flt(on_hand) - flt(ready.get(name)), 0),
			"wait": {RECEIVING: "check", TRANSIT: "road"}.get(kind),
		}
		for name, title, on_hand, kind in rows
	]


@frappe.whitelist()
def already_asked_for(item, company):
	"""What customers of one company already wait for of an Item, and what is asked for or on order:
	``{"customers", "waiting", "on_draft", "coming"}``, in pieces."""
	_check_reader(company)
	if not item or not frappe.db.exists("Item", item):
		return {"customers": 0, "waiting": 0, "on_draft": 0, "coming": 0}
	behind = frappe.get_all(
		REQUEST, filters={"item": item, "company": company, "status": ON_REQUEST}, pluck="customers"
	)
	return {
		# A line a shop added up counts for as many customers as stand behind it.
		"customers": sum(max(cint(customers), 1) for customers in behind),
		"waiting": waiting_pieces(item, company),
		"on_draft": draft_pieces(item, company),
		"coming": coming_pieces(item, company),
	}


def _check_reader(company):
	"""Somebody who may read requests, and those of this company (ERPNext's own company restriction)."""
	frappe.has_permission(REQUEST, "read", throw=True)
	probe = frappe.new_doc(REQUEST)
	probe.company = company
	if not company or not frappe.db.exists("Company", company) or not probe.has_permission("read"):
		frappe.throw(
			_("Your login may not see the stock of {0}. Choose your own company.").format(company or "-"),
			frappe.PermissionError,
		)


# Arrival
# -------


def on_stock_ledger_entry(doc, method=None):
	"""Stock Ledger Entry, on submit: goods that come in are noted for the round of every minute.

	Only a note: it never stops or slows a stock movement. Should the note be lost, the hourly round
	finds the goods anyway."""
	if flt(doc.actual_qty) <= 0 or not doc.item_code or not doc.warehouse:
		return
	try:
		frappe.cache.sadd(ARRIVALS, json.dumps([doc.item_code, doc.warehouse]))
	except Exception:
		pass


def look_at_arrivals(commit=True):
	"""Scheduler, every minute: the goods noted since the last round."""
	noted = frappe.cache.smembers(ARRIVALS) or set()
	if not noted:
		return []
	frappe.cache.srem(ARRIVALS, *noted)
	pairs = {tuple(json.loads(pair.decode() if isinstance(pair, bytes) else pair)) for pair in noted}
	return _look_at(sorted(pairs), commit)


def look_at_all_waiting(commit=True):
	"""Scheduler, hourly: every Item and warehouse a customer waits at, in case a note was lost or
	goods became free without coming in (a Sales Order that held them was cancelled)."""
	pairs = frappe.db.sql(
		f"select distinct item, warehouse from `tab{REQUEST}` where status = %s and item is not null",
		(ON_REQUEST,),
	)
	return _look_at(pairs, commit)


def _look_at(pairs, commit):
	marked = []
	for item, warehouse in pairs:
		try:
			marked += mark_arrived(item, warehouse)
			if commit:
				frappe.db.commit()
		except Exception:
			if commit:
				frappe.db.rollback()
			frappe.log_error(title=f"Bridge: customer requests for {item} at {warehouse}")
	return marked


def mark_arrived(item, warehouse, apart_from=None):
	"""Rule 4 for one Item at one warehouse. Returns the requests marked.

	A request is marked only when all its pieces are there. One that asks for more than is free is
	passed over, and a later, smaller one may be marked. Goods that were brought for one customer are that
	customer's: such a request comes first, and one whose goods are still to be brought comes last (rule
	14). ``apart_from`` is the request that is being placed just now, which has its own turn afterwards."""
	waiting = frappe.get_all(
		REQUEST,
		filters={
			"item": item,
			"warehouse": warehouse,
			"status": ON_REQUEST,
			"name": ("!=", apart_from or ""),
		},
		fields=["name", "stock_qty", "owner", "customer_name", "customers", "material_request"],
		order_by="creation asc, name asc",
	)
	if not waiting:
		return []
	moves = bring.still_open(row.material_request for row in waiting)
	waiting.sort(key=lambda row: _turn_by_its_move(moves.get(row.material_request)))
	free = free_pieces(item, warehouse)
	marked = []
	for row in waiting:
		if flt(row.stock_qty) > free + TINY:
			continue
		free -= flt(row.stock_qty)
		request = frappe.get_doc(REQUEST, row.name)
		key = (request.material_request, warehouse)
		before = _no_longer_coming(item, request.company).get(key, 0) if request.material_request else 0
		if shop_tells(row):
			# Rule 6: the shop reads that the goods are here and tells its own customers. No note under the bell.
			request.db_set("status", ARRIVED_SHOP)
			_note(request, " ".join((_("The goods are at {0}.").format(warehouse), _whose_turn(row))))
		else:
			request.db_set("status", ARRIVED)
			_note(
				request,
				_("The goods are at {0}. Tell the customer, then press Customer Told.").format(warehouse),
			)
			_tell_who_wrote_it(row, warehouse)
		if said := bring.let_go(request):
			_note(request, said)
		if request.material_request:
			_say_it_came_without(request, before)
		marked.append(row.name)
	return marked


def _turn_by_its_move(left):
	"""Rule 14: 0 for a request whose goods were brought for it, 2 while they are still to be brought, 1
	for every other, whose goods are bought."""
	if left is None:
		return 1
	return 2 if left > TINY else 0


def _say_it_came_without(request, before):
	"""Rule 9: the goods of a request came in while its submitted Material Request still asks for them.
	One comment there for a person, at the moment the request is marked, so once for a request.
	``before`` is what that Material Request had counted off before this request was marked."""
	pieces = _newly_counted_off(request, before)
	if pieces <= TINY:
		return
	frappe.get_doc(MATERIAL_REQUEST, request.material_request).add_comment(
		"Comment",
		_(
			"Customer request {0}: its goods came into {1} without this Material Request, for example bought with a cash bill. {2} of {3} are still asked for here, and the store app no longer counts them as on the way: the next customer's goods are asked for afresh. If nothing more is to be bought on this Material Request, stop it (the button Stop)."
		).format(request.name, request.warehouse, _number(pieces), request.item),
	)


def _say_the_shop_finished_it(request, before):
	"""Rules 9 and 11: the shop finished a line while its submitted Material Request still asks for
	pieces of it. One comment there for a person, at the moment the line is finished."""
	pieces = _newly_counted_off(request, before)
	if pieces <= TINY:
		return
	frappe.get_doc(MATERIAL_REQUEST, request.material_request).add_comment(
		"Comment",
		_(
			"Customer request {0}: the shop has told its customers and finished this line before all its goods had come into {1}. {2} of {3} are still asked for here, and the store app no longer counts them as on the way: the next customer's goods are asked for afresh. If nothing more is to be bought on this Material Request, stop it (the button Stop)."
		).format(request.name, request.warehouse, _number(pieces), request.item),
	)


def _newly_counted_off(request, before):
	"""How many pieces a Material Request no longer counts as coming for this request's Item and
	warehouse, beyond ``before``, which is what it had counted off before the request changed."""
	gone = _no_longer_coming(request.item, request.company).get(
		(request.material_request, request.warehouse), 0
	)
	return gone - before


def _tell_who_wrote_it(row, warehouse):
	"""A note under the bell for the person who wrote the request down. An online shop's own login
	is nobody at a desk, and gets none: such a request shows under Customers to Tell."""
	if not frappe.db.exists("User", {"name": row.owner, "enabled": 1, "user_type": "System User"}):
		return
	enqueue_create_notification(
		[row.owner],
		{
			"type": "Alert",
			"subject": _("The goods {0} asked for are at {1}. Tell the customer.").format(
				escape_html(row.customer_name or ""), escape_html(warehouse)
			),
			"document_type": REQUEST,
			"document_name": row.name,
		},
	)


# What a person presses
# ---------------------


@frappe.whitelist(methods=["POST"])
def customer_told(name):
	"""Somebody told the customer that the goods are here. Returns ``{"status"}``.

	For a line the shop answers for itself the person only says that the shop has told its customers,
	where the shop did not say so itself (``told``)."""
	doc = frappe.get_doc(REQUEST, name)
	doc.check_permission("write")
	if doc.status not in READY:
		frappe.throw(
			_('Customer Told is for a request whose goods are here. This one stands as "{0}".').format(
				_(doc.status)
			),
			frappe.ValidationError,
		)
	by_the_shop = doc.status in SHOP_TELLS
	doc.db_set({"status": TOLD, "told_on": now_datetime(), "told_by": frappe.session.user})
	_note(
		doc,
		_("A person here said that the shop has told its customers.")
		if by_the_shop
		else _("The customer was told that the goods are here."),
	)
	return {"status": TOLD}


@frappe.whitelist(methods=["POST"])
def close_without_goods(name, why):
	"""Close a request whose goods are not wanted any more, or will not come.

	What it added goes off its Material Request while that is a draft; a submitted one is never
	changed, and the answer says so. Returns ``{"status", "said"}``."""
	doc = frappe.get_doc(REQUEST, name)
	doc.check_permission("write")
	why = " ".join(str(why or "").split())[:500]
	if not why:
		frappe.throw(_("Say why it is closed, so that the next person knows."), frappe.ValidationError)
	if doc.status in FINISHED:
		frappe.throw(
			_('This request is finished already: it stands as "{0}".').format(_(doc.status)),
			frappe.ValidationError,
		)
	said = _close(doc, why)
	_note(doc, " ".join(filter(None, (_("Closed without goods: {0}").format(why), said))))
	return {"status": CLOSED, "said": said}


def _close(doc, why):
	"""Close a request: what it added comes off its draft Material Request. Returns what happened there.

	Once its pieces are off the draft, the request says that it has none on it, so that nothing is
	counted off for it when that draft is submitted later (rule 9)."""
	on_a_draft = (
		doc.status == ON_REQUEST
		and doc.material_request
		and frappe.db.get_value(MATERIAL_REQUEST, doc.material_request, "docstatus") == 0
	)
	said = _take_off(doc)
	values = {"status": CLOSED, "closed_why": why}
	if on_a_draft:
		values["added_qty"] = 0
	doc.db_set(values)
	return said


# The online door
# ---------------


@frappe.whitelist(methods=["POST"])
def receive(**body):
	"""A shop's request: for one named customer, or a line it added up and answers for itself.

	Returns ``{"received": True, "reference": <name>}``. When the shop sends other numbers for a line
	it answers for itself, the answer also has ``"changed"``, and ``"why"`` in one word when that is
	False (rule 7). ``quantity`` 0 takes such a line back (rule 10)."""
	shop = _shop_of_the_login()
	store = shop.store
	if _is_nought(body.get("quantity")):
		return _taken_back(shop, body)
	values = _checked(body)
	found = frappe.db.get_value(
		REQUEST, {"request_id": values["request_id"]}, [*ITS_SHOP, "name"], as_dict=True
	)
	if found:
		if not _is_of(found, shop):
			frappe.throw(_("That request number belongs to another shop."), frappe.ValidationError)
		return {"received": True, "reference": found.name, **_new_numbers(found.name, store, values, body)}
	company, warehouse = shop.company, shop.warehouse
	if not company or not warehouse:
		frappe.throw(
			_(
				"The shop's Store Connection names no Company for Orders and Warehouse for Order Lines, so the request has nowhere to go. A System Manager fills them in."
			),
			frappe.ValidationError,
		)
	sku = values.pop("sku")
	item, units = _item_of(store, sku)
	if item and item_problem(item):
		item = None
	note = None
	if sku and not item:
		note = _(
			"The shop's code for it: {0}. ERPNext has no Item for that code that can be asked for."
		).format(sku)
		values["asked_for"] = values["asked_for"] or sku
	elif units != 1:
		note = _("The shop's code {0} is a pack of {1}: How Many is counted in single pieces.").format(
			sku, _number(units)
		)
	doc = frappe.get_doc(
		{
			"doctype": REQUEST,
			**values,
			"item": item,
			"quantity": values["quantity"] * (units if item else 1),
			"shop_quantity": values["quantity"],
			"company": company,
			"warehouse": warehouse,
			"asked_through": AT_THE_ONLINE_SHOP,
			"external_instance": store,
			"shop_channel": shop.channel,
			"note": note,
		}
	)
	doc.flags.from_the_door = True
	doc.insert(ignore_permissions=True)
	return {"received": True, "reference": doc.name}


def _new_numbers(name, store, values, body):
	"""Rule 7: the shop sent a ``request_id`` again. What is added to the answer.

	Nothing, when the request is one named customer's or nothing differs: as it always was. Else
	``{"changed": True}`` once the line has its new numbers and is placed afresh, or
	``{"changed": False, "why": <one word>}`` and the numbers that stand when they can no longer change.
	``needed_by`` and ``buying_as`` are taken when the message has them, and stay as they are when it
	leaves them out."""
	if not values["customers"]:
		return {}
	doc = frappe.get_doc(REQUEST, name)
	if not shop_tells(doc):
		return {}
	new = {}
	pieces = _pieces(doc, store, values)
	if abs(flt(doc.stock_qty) - pieces) > TINY:
		# Counted in single pieces, as the line first came in.
		new.update(quantity=pieces, uom=None, shop_quantity=values["quantity"])
	elif flt(doc.shop_quantity) != values["quantity"]:
		# The same pieces: a line from before this number was kept, or a code that is a pack only now.
		doc.db_set("shop_quantity", values["quantity"], update_modified=False)
	if cint(doc.customers) != values["customers"]:
		new["customers"] = values["customers"]
	if "needed_by" in body:
		# A day that has passed since it was first sent is the same day, not a new one.
		sent = _day_sent(str(body.get("needed_by") or "").strip())
		has = getdate(doc.needed_by) if doc.needed_by else None
		if sent != has and values["needed_by"] != has:
			new["needed_by"] = values["needed_by"]
	if "buying_as" in body:
		for field in ("buying_as", "buying_kinds"):
			if (doc.get(field) or None) != values[field]:
				new[field] = values[field]
	if not new:
		return {}
	if why := _why_not(doc):
		return {"changed": False, "why": why, **_numbers_that_stand(doc)}
	_note(
		doc,
		_("The shop sent new numbers for this line: {0} for {1}. It had {2} for {3}.").format(
			_number(pieces),
			_customers_in_words(values["customers"]),
			_number(doc.stock_qty),
			_customers_in_words(cint(doc.customers)),
		),
	)
	doc.update(new)
	doc.flags.new_numbers_from_the_door = True
	doc.save(ignore_permissions=True)
	return {"changed": True}


def _numbers_that_stand(line):
	"""What the shop reads back of a line it answers for itself: how many pieces, as the shop counts them,
	for how many customers. A shop whose last answer was lost learns from it which of its messages was
	taken. Nothing for one named customer's request."""
	if not shop_tells(line):
		return {}
	stand = {"customers": cint(line.customers)}
	# A line that came in before the number was kept has none until the shop sends it once more.
	if sent := flt(line.shop_quantity):
		stand["quantity"] = int(sent) if sent == int(sent) else sent
	return stand


def _is_nought(value):
	"""True when a shop sent ``quantity`` as nought, as a number or as text."""
	if value is None or isinstance(value, bool):
		return False
	try:
		return float(str(value).strip()) == 0
	except ValueError:
		return False


def _taken_back(shop, body):
	"""Rule 10: the shop sent a ``request_id`` again with ``quantity`` 0, because none of its customers
	wants the goods any more. The answer, in the shape of rule 7.

	Only ``request_id`` is read. A line the shop answers for itself is closed without goods, and what
	it added comes off its draft Material Request: ``{"changed": True}``. Once its goods are ordered
	or here, or it is finished, nothing changes and the answer says why in one word. A request that
	names a customer is CETECH's staff's to close, and is refused in words."""
	number = str(body.get("request_id") or "").strip()
	if not number:
		frappe.throw(_("Missing: {0}.").format("request_id"), frappe.ValidationError)
	if len(number) > SHORT or not REQUEST_NUMBER.match(number):
		frappe.throw(_("request_id has letters, digits and _ . : - only."), frappe.ValidationError)
	found = frappe.db.get_value(REQUEST, {"request_id": number}, [*ITS_SHOP, "name"], as_dict=True)
	if not found:
		frappe.throw(
			_(
				"quantity 0 takes a line back, and this shop has sent no line with that request_id. A new line needs a quantity above 0."
			),
			frappe.ValidationError,
		)
	if not _is_of(found, shop):
		frappe.throw(_("That request number belongs to another shop."), frappe.ValidationError)
	doc = frappe.get_doc(REQUEST, found.name)
	if not shop_tells(doc):
		frappe.throw(
			_(
				"quantity 0 takes back a line the shop added up for its own customers (one sent with customers). This request names a customer: CETECH's staff close it. Tell them that the customer no longer wants it."
			),
			frappe.ValidationError,
		)
	answer = {"received": True, "reference": doc.name}
	if why := _why_not(doc):
		if why == ORDERED:
			_say_once(
				doc,
				_(
					"The shop said that none of its customers wants this any more. The goods are ordered or here already, so the line stays as it is and nothing was changed: the goods are sold as stock. Press Close Without Goods, or The Shop Has Told Them once they are here, so that they are free for the next customer."
				),
			)
		return {**answer, "changed": False, "why": why, **_numbers_that_stand(doc)}
	why = _("The shop took this line back: none of its customers wants it any more.")
	said = _close(doc, why)
	_note(doc, " ".join(filter(None, (why, said))))
	return {**answer, "changed": True}


def _say_once(doc, text):
	"""A note on a request that is written once, however often its cause comes again."""
	if not frappe.db.exists(
		"Comment",
		{"reference_doctype": doc.doctype, "reference_name": doc.name, "content": ("like", f"%{text}%")},
	):
		_note(doc, text)


def _why_not(doc):
	"""Why a line's numbers stay as they are, in one word for the shop, or None when they may change.

	``finished``: told or closed. ``ordered``: its goods are on a Material Request that is no longer
	a draft, or are here already. The shop sends the customers who joined since as a new line."""
	if doc.status in FINISHED:
		return IS_FINISHED
	if doc.status in READY:
		return ORDERED
	if doc.material_request:
		state = frappe.db.get_value(MATERIAL_REQUEST, doc.material_request, "docstatus")
		if state not in (None, 0):
			return ORDERED
	return None


def _pieces(doc, store, values):
	"""How many single pieces the message asks for, counted as the line first was."""
	item, units = _item_of(store, values["sku"])
	if doc.item and item and item != doc.item:
		frappe.throw(
			_(
				"sku is not the product this request was first sent for. Send another product with a request_id of its own."
			),
			frappe.ValidationError,
		)
	if doc.item and not item and flt(doc.shop_quantity):
		# The code stands for nothing any more, such as a pack that is no longer sold: one of it is still
		# as many pieces as when the line came in.
		return flt(values["quantity"] * flt(doc.stock_qty) / flt(doc.shop_quantity), 6)
	return values["quantity"] * (units if item and item == doc.item else 1)


def _customers_in_words(count):
	return _("1 customer") if count == 1 else _("{0} customers").format(count)


@frappe.whitelist(methods=["POST"])
def told(request_id=None):
	"""The shop says it has told its customers that the goods of a line are here (rules 6 and 11).

	Returns ``{"status": "told"}``. Only for a line the shop answers for itself, once its goods are
	here, or once they are ordered and some of them have come. Said a second time, it answers the same."""
	shop = _shop_of_the_login()
	number = str(request_id or "").strip()
	name = number and frappe.db.get_value(REQUEST, {"request_id": number, **_of(shop)}, "name")
	if not name:
		frappe.throw(_("This shop sent no request with that number."), frappe.DoesNotExistError)
	doc = frappe.get_doc(REQUEST, name)
	if doc.status == TOLD:
		return {"status": FOR_THE_SHOP[TOLD]}
	if not shop_tells(doc):
		frappe.throw(
			_("This request names one customer, whom staff tell. The shop cannot finish it."),
			frappe.ValidationError,
		)
	if doc.status == ON_REQUEST and doc.item and doc.warehouse:
		# All its goods may have come within the last minute, before the round has looked (rule 4).
		mark_arrived(doc.item, doc.warehouse)
		doc.reload()
	if doc.status not in SHOP_TELLS:
		if not _came_in_part(doc):
			frappe.throw(_why_not_told(doc), frappe.ValidationError)
		return _finish_with_a_part(doc)
	doc.db_set({"status": TOLD, "told_on": now_datetime(), "told_by": frappe.session.user})
	_note(doc, _("The shop said that it has told its customers that the goods are here."))
	return {"status": FOR_THE_SHOP[TOLD]}


def _came_in_part(doc):
	"""Rule 11: True for a line whose goods are ordered and not all here, of which some have come into
	its warehouse since it was written down. What the warehouse holds now is not asked: the shop's
	customers may have bought every piece that came."""
	if doc.status != ON_REQUEST or _why_not(doc) != ORDERED or not doc.item or not doc.warehouse:
		return False
	return bool(
		frappe.db.exists(
			"Stock Ledger Entry",
			{
				"item_code": doc.item,
				"warehouse": doc.warehouse,
				"actual_qty": (">", 0),
				"is_cancelled": 0,
				"creation": (">=", doc.creation),
			},
		)
	)


def _why_not_told(doc):
	"""Why ``told`` is refused for a line whose goods are not here, with what the shop can do."""
	words = [_("The goods of this request are not here: its status is {0}.").format(FOR_THE_SHOP[doc.status])]
	if doc.status == ON_REQUEST and _why_not(doc) == ORDERED:
		words.append(
			_(
				"They are ordered and none of them has come yet. Once some have come and your customers are served, told finishes the line. If your customers no longer want it, tell CETECH's staff, who close it."
			)
		)
	elif doc.status in STILL_WAIT:
		words.append(
			_(
				"The line can still be changed: send it again with other numbers, or with quantity 0 to take it back."
			)
		)
	return " ".join(words)


def _finish_with_a_part(doc):
	"""Rule 11: finish a line the shop has served although not all its goods came."""
	key = (doc.material_request, doc.warehouse)
	before = _no_longer_coming(doc.item, doc.company).get(key, 0)
	free = min(free_pieces(doc.item, doc.warehouse), flt(doc.stock_qty))
	doc.db_set({"status": TOLD, "told_on": now_datetime(), "told_by": frappe.session.user})
	_note(
		doc,
		_(
			"The shop said that it has told its customers, although not all {0} pieces of this line had come: {1} are free at {2} now. The line is finished. What still comes for it is sold as stock."
		).format(_number(doc.stock_qty), _number(free), doc.warehouse),
	)
	if said := bring.let_go(doc):
		_note(doc, said)
	_say_the_shop_finished_it(doc, before)
	return {"status": FOR_THE_SHOP[TOLD]}


@frappe.whitelist(methods=["GET"])
def status(request_id=None):
	"""Where one of the shop's own requests stands: ``{"status": <one word>}``, for a line it added up the
	``"quantity"`` and ``"customers"`` that stand, and while it waits on a Material Request also
	``"material_request"`` and ``"expected_by"`` (rule 8). No names, no stock."""
	shop = _shop_of_the_login()
	number = str(request_id or "").strip()
	found = _standing(shop, [number]).get(number) if number else None
	if not found:
		frappe.throw(_("This shop sent no request with that number."), frappe.DoesNotExistError)
	return found


@frappe.whitelist(methods=["GET"])
def statuses(request_ids=None):
	"""Where up to a hundred of the shop's own requests stand: ``{<request_id>: {"status", ...}}``,
	each as ``status`` answers. A number this shop did not send is left out."""
	shop = _shop_of_the_login()
	numbers = request_ids
	if isinstance(numbers, str):
		try:
			numbers = json.loads(numbers)
		except ValueError:
			numbers = None
	if not isinstance(numbers, list) or len(numbers) > MOST_ASKED_ABOUT:
		frappe.throw(
			_("request_ids is a JSON list of at most {0} request numbers.").format(MOST_ASKED_ABOUT),
			frappe.ValidationError,
		)
	return _standing(shop, [str(number).strip() for number in numbers if isinstance(number, str | int)])


def _standing(shop, numbers):
	"""``{request_id: what the shop is told}`` for those of the numbers that are this shop's."""
	numbers = sorted({number for number in numbers if number})
	if not numbers:
		return {}
	told_to_the_shop = {}
	for row in frappe.get_all(
		REQUEST,
		filters={**_of(shop), "request_id": ("in", numbers)},
		fields=[
			"request_id",
			"status",
			"material_request",
			"item",
			"warehouse",
			"customers",
			"shop_quantity",
		],
	):
		answer = {"status": FOR_THE_SHOP[row.status], **_numbers_that_stand(row)}
		if row.status == ON_REQUEST and row.material_request:
			answer["material_request"] = row.material_request
			if day := _asked_for_by(row.material_request, row.item, row.warehouse):
				answer["expected_by"] = str(getdate(day))
		told_to_the_shop[row.request_id] = answer
	return told_to_the_shop


def _asked_for_by(material_request, item, warehouse):
	"""The day the goods are expected: the one its Purchase Order says once an order holds them, and the
	supplier's new day where a buyer wrote one (guided/late.py). Before that the day a Material Request
	asks an Item for (Required By): on its row for that warehouse, else on any row of the Item, else on
	the Material Request itself. None when it names no day, and for goods that are brought from another
	store: nobody named a day for that (rule 14)."""
	if bring.is_move(material_request):
		return None
	ordered = frappe.db.sql(
		"""select min(line.schedule_date) from `tabPurchase Order Item` line
		join `tabPurchase Order` po on po.name = line.parent
		where line.material_request = %s and line.item_code = %s and po.docstatus = 1
		and po.status not in ('Closed', 'On Hold') and line.qty > line.received_qty""",
		(material_request, item),
	)
	if ordered and ordered[0][0]:
		return ordered[0][0]
	days = frappe.get_all(
		"Material Request Item",
		filters={"parent": material_request, "item_code": item, "schedule_date": ("is", "set")},
		fields=["warehouse", "schedule_date"],
	)
	here = [row.schedule_date for row in days if row.warehouse == warehouse]
	found = here or [row.schedule_date for row in days]
	return min(found) if found else frappe.db.get_value(MATERIAL_REQUEST, material_request, "schedule_date")


def _shop_of_the_login():
	"""The shop this login sends for, with its store's switch on. Anybody else is turned away.

	``{store, channel, company, warehouse}``. A login named for a whole store: no ``channel``, and the
	connection's Company for Orders and Warehouse for Order Lines, or its market's. A login named on a
	line of a store that holds several shops: that line's Medusa sales channel and its shop or store,
	with the company the shop or store belongs to."""
	user = frappe.session.user
	if user == "Guest" or ROLE not in frappe.get_roles(user):
		frappe.throw(_("This login may not send customers' requests."), frappe.PermissionError)
	store = frappe.db.get_value(
		CONNECTION, {"customer_requests_from": user, "receive_customer_requests": 1}, "name"
	)
	if store:
		company, warehouse = store_values(store, ["order_company", "order_warehouse"])
		return frappe._dict(store=store, channel=None, company=company, warehouse=warehouse)
	for line in _lines_of(user):
		if cint(frappe.db.get_value(CONNECTION, line.parent, "receive_customer_requests")):
			return frappe._dict(
				store=line.parent,
				channel=(line.medusa_sales_channel or "").strip() or None,
				company=line.requests_warehouse
				and frappe.db.get_value("Warehouse", line.requests_warehouse, "company"),
				warehouse=line.requests_warehouse,
			)
	frappe.throw(_("The shop's customer requests are not switched on."), frappe.PermissionError)


def _lines_of(login, apart_from=None):
	"""The lines of Store Connections that name this login as one shop's, in their order."""
	filters = {"requests_login": login, "parenttype": CONNECTION, "parentfield": CHANNELS}
	if apart_from:
		filters["parent"] = ("!=", apart_from)
	return frappe.get_all(
		CHANNEL_ROW,
		filters=filters,
		fields=["parent", "medusa_sales_channel", "requests_warehouse"],
		order_by="parent asc, idx asc",
	)


def _of(shop):
	"""The filters that find this shop's own requests: its store's, and its sales channel's or none's."""
	return {"external_instance": shop.store, "shop_channel": shop.channel or ("is", "not set")}


def _is_of(found, shop):
	return found.external_instance == shop.store and (found.shop_channel or None) == (shop.channel or None)


def _checked(body):
	values, lacking = {}, []
	for field in TEXTS:
		value = body.get(field)
		value = "" if value is None else str(value).strip()
		if len(value) > LONGEST.get(field, SHORT):
			frappe.throw(_("{0} is too long.").format(field), frappe.ValidationError)
		values[field] = value
	values["customers"] = _customers(body.get("customers"))
	if not values["request_id"]:
		lacking.append("request_id")
	# Without `customers` staff tell the customer, and have to know whom and how.
	if not values["customers"]:
		if not values["customer_name"]:
			lacking.append("customer_name")
		if not values["phone"] and not values["email"]:
			lacking.append("phone or email")
	if not values["sku"] and not values["asked_for"]:
		lacking.append("sku or asked_for")
	if body.get("quantity") in (None, ""):
		lacking.append("quantity")
	if lacking:
		frappe.throw(_("Missing: {0}.").format(", ".join(lacking)), frappe.ValidationError)
	if not REQUEST_NUMBER.match(values["request_id"]):
		frappe.throw(_("request_id has letters, digits and _ . : - only."), frappe.ValidationError)
	if values["email"] and not validate_email_address(values["email"]):
		frappe.throw(_("The email address is not one."), frappe.ValidationError)
	try:
		quantity = float(str(body.get("quantity")).strip())
	except ValueError:
		quantity = math.nan
	if not math.isfinite(quantity) or quantity <= 0 or quantity > MOST_AT_ONCE:
		frappe.throw(
			_("quantity is a number above 0, at most {0}.").format(MOST_AT_ONCE), frappe.ValidationError
		)
	values["quantity"] = quantity
	if values["missing"] and values["missing"] not in MISSING:
		frappe.throw(_("missing is sold_out, version or unknown."), frappe.ValidationError)
	values["missing"] = MISSING.get(values["missing"])
	values["buying_as"], values["buying_kinds"] = _buying(body.get("buying_as"))
	values["needed_by"] = _day(values["needed_by"])
	# What is sent empty is not kept.
	for field in ("customer_name", "phone", "email", "asked_for", "town"):
		values[field] = values[field] or None
	return values


def _customers(value):
	"""How many customers stand behind a line the shop added up: a whole number, 1 or more. None when
	the shop sent none: the request is one named customer's."""
	if value is None or value == "":
		return None
	try:
		count = math.nan if isinstance(value, bool) else float(str(value).strip())
	except ValueError:
		count = math.nan
	if not math.isfinite(count) or count != int(count) or not 1 <= count <= MOST_AT_ONCE:
		frappe.throw(
			_("customers is a whole number from 1 to {0}.").format(MOST_AT_ONCE), frappe.ValidationError
		)
	return int(count)


def _buying(value):
	"""(Buying, The Ways They Buy) from one word or a list of ``retail``, ``bulk`` and ``business``.

	Left out, it is ``retail``. One way is the Select's own word and no list. Several ways are "In
	several of these ways", with each way in words, in the order of the Select."""
	if isinstance(value, str) and value.strip().startswith("["):
		try:
			value = json.loads(value)
		except ValueError:
			value = None
	words = value if isinstance(value, list) else [value]
	words = [str(word).strip() for word in words if word is not None and str(word).strip()]
	words = [ALSO_BUYING_AS.get(word, word) for word in words[:SHORT]] or ["retail"]
	if any(word not in BUYING_AS for word in words):
		frappe.throw(_("buying_as is retail, bulk or business, or a list of these."), frappe.ValidationError)
	kinds = [BUYING_AS[word] for word in BUYING_AS if word in words]
	return (kinds[0], None) if len(kinds) == 1 else (SEVERAL_WAYS, ", ".join(kinds))


def _day_sent(value):
	"""The day a message names, or None when it names none. Refused when it is not written as a day."""
	if not value:
		return None
	try:
		day = getdate(value) if DAY.match(value) else None
	except Exception:
		day = None
	if not day:
		frappe.throw(_("needed_by is a day written like 2027-01-31."), frappe.ValidationError)
	return day


def _day(value):
	"""The day the customer needs it by, or None. A day that has passed is left out: as soon as it can be."""
	day = _day_sent(value)
	return day if day and day >= getdate(nowdate()) else None


def _item_of(store, sku):
	"""(ERPNext Item, pieces in one) for a shop's code, as a line of that shop's orders is matched."""
	if not sku:
		return None, 1
	if kind_of(store) == MEDUSA:
		from cetech_commerce_bridge.medusa.packs import sold_item

		return sold_item(sku)
	from cetech_commerce_bridge.woocommerce.orders import _line_item

	return _line_item(store, {"sku": sku})


def check_connection(connection):
	"""Store Connection, validate: the door needs the login it lets in, and a login is one shop's.

	Only while the switch is ticked: a connection that does not take requests is never held up. The
	login is the one named for the whole store, or the one on a shop's line where the store holds
	several shops; a line that names one names its shop or store too, and the other way round."""
	if not connection.get("receive_customer_requests"):
		return
	login = connection.get("customer_requests_from")
	lines = [
		row
		for row in connection.get(CHANNELS) or []
		if row.get("requests_login") or row.get("requests_warehouse")
	]
	if not login and not lines:
		frappe.throw(
			_(
				"Choose The Shop's Login for Customer Requests, or untick Receive Customer Requests from This Store. Where this store holds several shops, name each shop's own login on its line under Sales Channel for Each Medusa Sales Channel instead."
			),
			frappe.ValidationError,
		)
	logins = [login] if login else []
	channels = set()
	for row in lines:
		channel = (row.get("medusa_sales_channel") or "").strip()
		if not row.get("requests_login") or not row.get("requests_warehouse"):
			frappe.throw(
				_(
					"The line for the sales channel {0} needs both This Shop's Login for Customer Requests and the Shop or Store Its Requests Are For, or neither."
				).format(channel),
				frappe.ValidationError,
			)
		if row.requests_login in logins:
			frappe.throw(
				_(
					"{0} is named twice on this connection. Give each shop its own login, so that a request is never taken for another shop's."
				).format(row.requests_login),
				frappe.ValidationError,
			)
		if channel in channels:
			frappe.throw(
				_(
					"The sales channel {0} has two lines with a login for customer requests. One shop has one login: take it off one of the two lines."
				).format(channel),
				frappe.ValidationError,
			)
		if why := _no_place_for_requests(row.requests_warehouse):
			frappe.throw(why, frappe.ValidationError)
		logins.append(row.requests_login)
		channels.add(channel)
	for name in logins:
		other = frappe.db.get_value(
			CONNECTION,
			{"customer_requests_from": name, "receive_customer_requests": 1, "name": ("!=", connection.name)},
			"name",
		) or next(
			(
				line.parent
				for line in _lines_of(name, apart_from=connection.name)
				if cint(frappe.db.get_value(CONNECTION, line.parent, "receive_customer_requests"))
			),
			None,
		)
		if other:
			frappe.throw(
				_(
					"{0} already sends the customer requests of {1}. Give each shop its own login, so that a request is never taken for another shop's."
				).format(name, other),
				frappe.ValidationError,
			)


def _no_place_for_requests(warehouse):
	"""Why a shop's requests cannot be for this warehouse, in words; None when they can."""
	found = frappe.db.get_value("Warehouse", warehouse, ["is_group", "disabled", "company"], as_dict=True)
	if not found:
		return _("The shop or store {0} does not exist.").format(warehouse)
	if found.is_group:
		return _(
			"{0} is a group of shops and stores. Choose the shop or store in it that the shop's goods are sold from."
		).format(warehouse)
	if found.disabled:
		return _("{0} is switched off in ERPNext. Choose a shop or store that is in use.").format(warehouse)
	return None


def ensure_role():
	"""The role the shop's login has, and nothing else: it may send requests here and read nothing."""
	if not frappe.db.exists("Role", ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 0}).insert(
			ignore_permissions=True
		)


# Small things
# ------------


def _note(doc, text):
	doc.add_comment("Comment", escape_html(text))


def _number(value):
	"""A quantity as a person writes it: 3, not 3.0; 2.5 stays."""
	return f"{flt(value, 3):g}"
