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

from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.store_kinds import CONNECTION, MEDUSA, kind_of

REQUEST = "Bridge Customer Request"
MATERIAL_REQUEST = "Material Request"
ROLE = "Customer Request Sender"

NEW = "New"
WAITS_FOR_PRODUCT = "Waits for the product to be added"
IN_STOCK = "In stock, tell the customer"
ON_REQUEST = "On a Material Request"
ARRIVED = "Arrived, tell the customer"
TOLD = "Customer told"
CLOSED = "Closed without goods"
# Not placed yet: saving such a request places it.
NOT_PLACED = (NEW, WAITS_FOR_PRODUCT)
# The goods are here and nobody has told the customer.
TO_TELL = (IN_STOCK, ARRIVED)
# Still without their goods.
STILL_WAIT = (NEW, WAITS_FOR_PRODUCT, ON_REQUEST)
FINISHED = (TOLD, CLOSED)

# What only the rules write, and what only the online door writes.
SET_BY_THE_RULES = (
	"status",
	"material_request",
	"added_qty",
	"covered_by",
	"told_on",
	"told_by",
	"closed_why",
)
FROM_THE_DOOR = ("external_instance", "request_id")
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
	"buying_as",
	"needed_by",
	"town",
)
REQUEST_NUMBER = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MOST_AT_ONCE = 100000
BUYING_AS = {"retail": "For themselves", "bulk": "In bulk", "business": "For a business"}
AT_THE_ONLINE_SHOP = "At the online shop"
FOR_THE_SHOP = {
	NEW: "waiting",
	WAITS_FOR_PRODUCT: "waiting",
	IN_STOCK: "in_stock",
	ON_REQUEST: "on_order",
	ARRIVED: "arrived",
	TOLD: "told",
	CLOSED: "closed",
}


# Saving a request
# ----------------


def check(doc):
	"""Validate: who asked, what for, and where. What the rules set cannot be typed."""
	_keep_what_the_rules_set(doc)
	for field in ("customer_name", "phone", "email", "asked_for", "town", "note"):
		doc.set(field, str(doc.get(field) or "").strip() or None)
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


def _keep_what_the_rules_set(doc):
	"""A box the rules fill keeps what they put there, whatever a person or a program sends."""
	before = None if doc.is_new() else doc.get_doc_before_save()
	for field in (*SET_BY_THE_RULES, *FROM_THE_DOOR):
		if before:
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
	changed = [_(doc.meta.get_label(field)) for field in PLACED if doc.has_value_changed(field)]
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
	"""On save: a request that is not placed yet is placed by rules 1 to 3. Never stops the save."""
	if doc.status not in NOT_PLACED:
		return
	if not doc.item:
		if doc.status != WAITS_FOR_PRODUCT:
			doc.db_set("status", WAITS_FOR_PRODUCT)
		return
	# Whoever asked before comes first: goods that are here and not yet looked at are theirs.
	mark_arrived(doc.item, doc.warehouse)
	free = free_pieces(doc.item, doc.warehouse)
	if free + TINY >= flt(doc.stock_qty):
		doc.db_set("status", IN_STOCK)
		_note(
			doc,
			_(
				"{0} holds {1} that nobody else waits for. No Material Request was needed. Tell the customer."
			).format(doc.warehouse, _number(free)),
		)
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


def forget(doc):
	"""On trash: what the request added goes off its draft Material Request, as when it is closed."""
	_take_off(doc)


# The Material Request
# --------------------


def _join_material_request(doc):
	"""Rule 2: add what is not covered to the company's collecting draft, or say what covers it."""
	# One request at a time for a company, so that two saved at the same moment share one draft.
	frappe.db.get_value("Company", doc.company, "name", for_update=True)
	mine = flt(doc.stock_qty)
	waiting = waiting_pieces(doc.item, doc.company, apart_from=doc.name)
	held = draft_pieces(doc.item, doc.company)
	coming = coming_pieces(doc.item, doc.company)
	# What is asked for or on order beyond what earlier requests wait for counts for this one.
	spare = max(held + coming - waiting, 0)
	add = max(mine - spare, 0)
	if add <= TINY:
		# What ERPNext says is on the way is named first; the collecting draft only where that is not enough.
		covered = _what_covers(doc.item, doc.company)
		ours = None if covered and coming + TINY >= mine else _draft_holding(doc.item, doc.company)
		doc.db_set({"status": ON_REQUEST, "material_request": ours, "added_qty": 0, "covered_by": covered})
		words = [covered, _("the draft Material Request {0}").format(ours) if ours else None]
		_note(
			doc,
			_(
				"Covered by what is already asked for or on order ({0}). Nothing was added to a Material Request."
			).format(", ".join(filter(None, words)) or _("it is not named: look at the Item's stock levels")),
		)
		return
	request = _collecting_draft(doc.company) or frappe.get_doc(
		{
			"doctype": MATERIAL_REQUEST,
			"material_request_type": "Purchase",
			"company": doc.company,
			"transaction_date": getdate(nowdate()),
		}
	)
	row = _row(request, doc.item, doc.warehouse)
	if row:
		row.qty = flt(row.qty) + add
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
				"schedule_date": getdate(add_days(nowdate(), cint(item.lead_time_days))),
			},
		)
	if day := _earliest_day(doc, request):
		row.schedule_date = day
	_as_the_store_app(request.save)
	rest = mine - add
	covered = _what_covers(doc.item, doc.company) if rest > TINY else None
	doc.db_set(
		{"status": ON_REQUEST, "material_request": request.name, "added_qty": add, "covered_by": covered}
	)
	words = _("{0} added to the draft Material Request {1}. A buyer checks it and submits it.").format(
		_number(add), request.name
	)
	if rest > TINY:
		words += " " + _("The other {0} are covered by what is already asked for or on order.").format(
			_number(rest)
		)
	_note(doc, words)
	request.add_comment(
		"Comment",
		_("Customer request {0}: {1} of {2} for {3}.").format(
			doc.name, _number(add), doc.item, doc.warehouse
		),
	)


def _as_the_store_app(work):
	"""Save or delete a Material Request as the store app itself, not as the person at the screen.

	ERPNext fills a Material Request's lines through its own item details, which refuses a login that
	may not read Items: the shop's login at the online door may read nothing, and ERPNext gives a Sales
	Manager no right to Items. Whoever may write a request down may have its goods asked for, so the
	draft is the store app's own, as a Store Order's draft Sales Order is. Only this one save or delete
	runs so, and the person is put back whatever happens."""
	person = frappe.session.user
	frappe.session.user = "Administrator"
	try:
		return work()
	finally:
		frappe.session.user = person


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
	"""What ERPNext says is asked for or on order of an Item in the company's warehouses (Bin)."""
	found = frappe.db.sql(
		"""select sum(bin.indented_qty + bin.ordered_qty) from `tabBin` bin
		join `tabWarehouse` warehouse on warehouse.name = bin.warehouse
		where bin.item_code = %s and warehouse.company = %s""",
		(item, company),
	)
	return max(flt(found[0][0]) if found else 0, 0)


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
	be changed and deleted as before."""
	found = frappe.db.sql(
		"""select mr.name from `tabMaterial Request Item` line
		join `tabMaterial Request` mr on mr.name = line.parent
		join `tabWarehouse` warehouse on warehouse.name = line.warehouse
		where line.item_code = %s and warehouse.company = %s and mr.docstatus = 1
		and mr.status != 'Stopped' and mr.material_request_type != 'Material Issue'
		and line.stock_qty > line.ordered_qty
		order by mr.creation asc limit 1""",
		(item, company),
	)
	if found:
		return _("Material Request {0}").format(found[0][0])
	found = frappe.db.sql(
		"""select po.name from `tabPurchase Order Item` line
		join `tabPurchase Order` po on po.name = line.parent
		where line.item_code = %s and po.company = %s and po.docstatus = 1
		and po.status not in ('Closed', 'On Hold') and line.qty > line.received_qty
		order by po.creation asc limit 1""",
		(item, company),
	)
	return _("Purchase Order {0}").format(found[0][0]) if found else None


def _take_off(doc):
	"""Take what a request added off its Material Request while that is a draft.

	Returns what happened, in words, or None when the request had nothing on one."""
	if doc.status != ON_REQUEST or not doc.material_request or flt(doc.added_qty) <= TINY:
		return None
	state = frappe.db.get_value(MATERIAL_REQUEST, doc.material_request, "docstatus")
	if state is None:
		return None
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
		_("Customer request {0} was closed: {1} of {2} taken off.").format(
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
	hold (Bin), less what stands ready for customers who asked and have not been told yet."""
	held = frappe.db.get_value(
		"Bin", {"item_code": item, "warehouse": warehouse}, ["actual_qty", "reserved_qty"], as_dict=True
	)
	on_hand = flt(held.actual_qty) - flt(held.reserved_qty) if held else 0
	return max(on_hand - _ready_pieces(item, [warehouse]).get(warehouse, 0), 0)


def _ready_pieces(item, warehouses):
	"""``{warehouse: pieces}`` that stand ready for customers who have not been told yet."""
	if not warehouses:
		return {}
	return dict(
		frappe.db.sql(
			f"""select warehouse, sum(stock_qty) from `tab{REQUEST}`
			where item = %(item)s and warehouse in %(warehouses)s and status in %(to_tell)s
			group by warehouse""",
			{"item": item, "warehouses": tuple(warehouses), "to_tell": TO_TELL},
		)
	)


@frappe.whitelist()
def where_is_it(item, company):
	"""How many free pieces of an Item each shop and store of one company holds:
	``[{"warehouse", "title", "pieces"}]``, counted as rule 1 counts them.

	Warehouse groups and warehouses for goods that were turned down are left out. No other company's
	stock is shown, and none of a company this person may not see."""
	_check_reader(company)
	if not item or not frappe.db.exists("Item", item):
		return []
	rows = frappe.db.sql(
		"""select warehouse.name, warehouse.warehouse_name,
			coalesce(bin.actual_qty, 0) - coalesce(bin.reserved_qty, 0)
		from `tabWarehouse` warehouse
		left join `tabBin` bin on bin.warehouse = warehouse.name and bin.item_code = %s
		where warehouse.company = %s and warehouse.is_group = 0 and warehouse.disabled = 0
		and warehouse.is_rejected_warehouse = 0
		order by warehouse.warehouse_name asc, warehouse.name asc""",
		(item, company),
	)
	ready = _ready_pieces(item, [row[0] for row in rows])
	return [
		{"warehouse": name, "title": title or name, "pieces": max(flt(on_hand) - flt(ready.get(name)), 0)}
		for name, title, on_hand in rows
	]


@frappe.whitelist()
def already_asked_for(item, company):
	"""What customers of one company already wait for of an Item, and what is asked for or on order:
	``{"customers", "waiting", "on_draft", "coming"}``, in pieces."""
	_check_reader(company)
	if not item or not frappe.db.exists("Item", item):
		return {"customers": 0, "waiting": 0, "on_draft": 0, "coming": 0}
	return {
		"customers": frappe.db.count(REQUEST, {"item": item, "company": company, "status": ON_REQUEST}),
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


def mark_arrived(item, warehouse):
	"""Rule 4 for one Item at one warehouse. Returns the requests marked.

	A request is marked only when all its pieces are there. One that asks for more than is free is
	passed over, and a later, smaller one may be marked."""
	waiting = frappe.get_all(
		REQUEST,
		filters={"item": item, "warehouse": warehouse, "status": ON_REQUEST},
		fields=["name", "stock_qty", "owner", "customer_name"],
		order_by="creation asc, name asc",
	)
	if not waiting:
		return []
	free = free_pieces(item, warehouse)
	marked = []
	for row in waiting:
		if flt(row.stock_qty) > free + TINY:
			continue
		free -= flt(row.stock_qty)
		request = frappe.get_doc(REQUEST, row.name)
		request.db_set("status", ARRIVED)
		_note(
			request, _("The goods are at {0}. Tell the customer, then press Customer Told.").format(warehouse)
		)
		_tell_who_wrote_it(row, warehouse)
		marked.append(row.name)
	return marked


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
	"""Somebody told the customer that the goods are here. Returns ``{"status"}``."""
	doc = frappe.get_doc(REQUEST, name)
	doc.check_permission("write")
	if doc.status not in TO_TELL:
		frappe.throw(
			_('Customer Told is for a request whose goods are here. This one stands as "{0}".').format(
				_(doc.status)
			),
			frappe.ValidationError,
		)
	doc.db_set({"status": TOLD, "told_on": now_datetime(), "told_by": frappe.session.user})
	_note(doc, _("The customer was told that the goods are here."))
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
	said = _take_off(doc)
	doc.db_set({"status": CLOSED, "closed_why": why})
	_note(doc, " ".join(filter(None, (_("Closed without goods: {0}").format(why), said))))
	return {"status": CLOSED, "said": said}


# The online door
# ---------------


@frappe.whitelist(methods=["POST"])
def receive(**body):
	"""A shop's request for one of its customers. Returns ``{"received": True, "reference": <name>}``."""
	store = _store_of_the_login()
	values = _checked(body)
	found = frappe.db.get_value(
		REQUEST, {"request_id": values["request_id"]}, ["name", "external_instance"], as_dict=True
	)
	if found:
		if found.external_instance != store:
			frappe.throw(_("That request number belongs to another shop."), frappe.ValidationError)
		return {"received": True, "reference": found.name}
	company, warehouse = store_values(store, ["order_company", "order_warehouse"])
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
			"company": company,
			"warehouse": warehouse,
			"asked_through": AT_THE_ONLINE_SHOP,
			"external_instance": store,
			"note": note,
		}
	)
	doc.flags.from_the_door = True
	doc.insert(ignore_permissions=True)
	return {"received": True, "reference": doc.name}


@frappe.whitelist(methods=["GET"])
def status(request_id=None):
	"""Where one of the shop's own requests stands: ``{"status": <one word>}`` and nothing else."""
	store = _store_of_the_login()
	number = str(request_id or "").strip()
	found = number and frappe.db.get_value(
		REQUEST, {"request_id": number, "external_instance": store}, "status"
	)
	if not found:
		frappe.throw(_("This shop sent no request with that number."), frappe.DoesNotExistError)
	return {"status": FOR_THE_SHOP[found]}


def _store_of_the_login():
	"""The store whose connection names this login, with its switch on. Anybody else is turned away."""
	user = frappe.session.user
	if user == "Guest" or ROLE not in frappe.get_roles(user):
		frappe.throw(_("This login may not send customers' requests."), frappe.PermissionError)
	store = frappe.db.get_value(
		CONNECTION, {"customer_requests_from": user, "receive_customer_requests": 1}, "name"
	)
	if not store:
		frappe.throw(_("The shop's customer requests are not switched on."), frappe.PermissionError)
	return store


def _checked(body):
	values, missing = {}, []
	for field in TEXTS:
		value = body.get(field)
		value = "" if value is None else str(value).strip()
		if len(value) > LONGEST.get(field, SHORT):
			frappe.throw(_("{0} is too long.").format(field), frappe.ValidationError)
		values[field] = value
	for field in ("request_id", "customer_name"):
		if not values[field]:
			missing.append(field)
	if not values["phone"] and not values["email"]:
		missing.append("phone or email")
	if not values["sku"] and not values["asked_for"]:
		missing.append("sku or asked_for")
	if body.get("quantity") in (None, ""):
		missing.append("quantity")
	if missing:
		frappe.throw(_("Missing: {0}.").format(", ".join(missing)), frappe.ValidationError)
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
	buying_as = values["buying_as"] or "retail"
	if buying_as not in BUYING_AS:
		frappe.throw(_("buying_as is retail, bulk or business."), frappe.ValidationError)
	values["buying_as"] = BUYING_AS[buying_as]
	values["needed_by"] = _day(values["needed_by"])
	for field in ("phone", "email", "asked_for", "town"):
		values[field] = values[field] or None
	return values


def _day(value):
	"""The day the customer needs it by, or None. A day that has passed is left out: as soon as it can be."""
	if not value:
		return None
	try:
		day = getdate(value) if DAY.match(value) else None
	except Exception:
		day = None
	if not day:
		frappe.throw(_("needed_by is a day written like 2027-01-31."), frappe.ValidationError)
	return day if day >= getdate(nowdate()) else None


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

	Only while the switch is ticked: a connection that does not take requests is never held up."""
	if not connection.get("receive_customer_requests"):
		return
	login = connection.get("customer_requests_from")
	if not login:
		frappe.throw(
			_(
				"Choose The Shop's Login for Customer Requests, or untick Receive Customer Requests from This Store."
			),
			frappe.ValidationError,
		)
	other = frappe.db.get_value(
		CONNECTION,
		{"customer_requests_from": login, "receive_customer_requests": 1, "name": ("!=", connection.name)},
		"name",
	)
	if other:
		frappe.throw(
			_(
				"{0} already sends the customer requests of {1}. Give each shop its own login, so that a request is never taken for another shop's."
			).format(login, other),
			frappe.ValidationError,
		)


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
