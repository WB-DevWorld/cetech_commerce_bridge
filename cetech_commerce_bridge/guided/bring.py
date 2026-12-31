# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods brought from another shop or store of the same company (27 Dec 2026; rule 14 of
``customer_requests.py``).

A customer asks at one shop for what stands free in another. The request's page said so in a sentence,
offered nothing to press, and the goods were bought a second time. Now whoever may work on the request
has them brought:

- **The record is ERPNext's own**: a Material Request of the kind Material Transfer, made for this one
  request, with the pieces, from where and to where. It is submitted at once, because it buys nothing and
  moves nothing. What the request had added to its draft purchase comes off.
- **The storekeeper** finds it on the first page and books ERPNext's own Stock Entry, filled in, with the
  rights of their own login. The request is marked when the goods stand in its shop (rule 4).
- **Promised once**: until they are moved, those pieces are not free where they stand, for the next
  customer who asks there or for another request.
- **They cannot be brought** (sold meanwhile, damaged, too far): one press stops the move and asks for
  the goods to be bought.

The same line leads a move that somebody else asked for on a submitted Material Request, ERPNext's own
reorder from a central store for example.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from cetech_commerce_bridge.guided import numbers, once

REQUEST = "Bridge Customer Request"
MATERIAL_REQUEST = "Material Request"
MOVE = "Stock Entry"
TRANSFER = "Material Transfer"
ON_REQUEST = "On a Material Request"
TINY = 1e-6
MAKE_MOVE = "cetech_commerce_bridge.guided.bring.to_bring"
BRING = "cetech_commerce_bridge.guided.bring.bring"
BUY_INSTEAD = "cetech_commerce_bridge.guided.bring.buy_instead"
ASK_AGAIN = "cetech_commerce_bridge.guided.bring.ask_again"
# How many places are offered: whoever chooses knows which one is near.
MOST_PLACES = 5
# Where nothing is ordered at a supplier yet (the keys of guided.requests.next_task).
NOT_ORDERED = ("request_draft", "to_order")
# ERPNext's own statuses of a submitted move that is not finished.
TO_BRING = ("Pending", "Partially Received")


# The move, as ERPNext keeps it
# -----------------------------


def is_move(name):
	"""Whether this Material Request asks for goods to be moved, not bought."""
	return bool(name) and frappe.db.get_value(MATERIAL_REQUEST, name, "material_request_type") == TRANSFER


def for_one_customer(name):
	"""Whether this move was asked for by the store app for one customer's request (rule 14), and not by
	ERPNext's reorder or a colleague."""
	return is_move(name) and bool(frappe.db.exists(REQUEST, {"material_request": name}))


def how_it_stands(name):
	"""Where a move stands: ``{name, stopped, rows, left, begun, on_the_road}``, None for anything that is
	not a submitted Material Request for a move. ``rows`` are the ones with goods still to bring, each
	``{name, item, title, source, to, pieces}``; ``begun`` is a draft Stock Entry that books it."""
	about = frappe.db.get_value(
		MATERIAL_REQUEST,
		name,
		["docstatus", "status", "material_request_type", "transfer_status", "company", "schedule_date"],
		as_dict=True,
	)
	if not about or about.material_request_type != TRANSFER or about.docstatus == 0:
		return None
	stopped = about.docstatus == 2 or about.status == "Stopped"
	rows = [
		frappe._dict(
			name=row.name,
			item=row.item_code,
			title=row.item_name or row.item_code,
			source=row.from_warehouse,
			to=row.warehouse,
			pieces=flt(row.stock_qty) - flt(row.ordered_qty),
		)
		for row in frappe.get_all(
			"Material Request Item",
			filters={"parent": name, "parenttype": MATERIAL_REQUEST},
			fields=[
				"name",
				"item_code",
				"item_name",
				"from_warehouse",
				"warehouse",
				"stock_qty",
				"ordered_qty",
			],
			order_by="idx asc",
		)
		if flt(row.stock_qty) - flt(row.ordered_qty) > TINY
	]
	begun = frappe.db.sql(
		"""select move.name from `tabStock Entry Detail` line
		join `tabStock Entry` move on move.name = line.parent
		where line.material_request = %s and move.docstatus = 0
		order by move.creation asc limit 1""",
		(name,),
	)
	return frappe._dict(
		name=name,
		stopped=stopped,
		company=about.company,
		day=about.schedule_date,
		rows=rows,
		left=0 if stopped else sum(row.pieces for row in rows),
		begun=begun[0][0] if begun else None,
		# ERPNext's own second way, which a person may choose on the Stock Entry (Add to Transit).
		on_the_road=about.transfer_status == "In Transit",
	)


def still_open(names):
	"""``{Material Request: pieces still to bring}`` for those of these that are moves. Nought for one that
	is finished, stopped or cancelled."""
	names = sorted({name for name in names if name})
	if not names:
		return {}
	return {
		name: flt(pieces)
		for name, pieces in frappe.db.sql(
			"""select mr.name, sum(if(mr.docstatus = 1 and mr.status != 'Stopped',
				greatest(line.stock_qty - line.ordered_qty, 0), 0))
			from `tabMaterial Request` mr join `tabMaterial Request Item` line on line.parent = mr.name
			where mr.name in %s and mr.material_request_type = %s group by mr.name""",
			(tuple(names), TRANSFER),
		)
	}


def promised(item, places):
	"""``{warehouse: pieces}`` of an Item that are to be brought from there for a customer who asked
	elsewhere, or for an order that is sent from elsewhere. They still stand there, and are promised."""
	if not places:
		return {}
	return {
		place: flt(pieces)
		for place, pieces in frappe.db.sql(
			f"""select line.from_warehouse, sum(line.stock_qty - line.ordered_qty)
			from `tabMaterial Request Item` line join `tabMaterial Request` mr on mr.name = line.parent
			where line.item_code = %(item)s and line.from_warehouse in %(places)s and mr.docstatus = 1
			and mr.status != 'Stopped' and mr.material_request_type = %(kind)s
			and line.stock_qty > line.ordered_qty
			and (ifnull(line.sales_order, '') != '' or exists (select 1 from `tab{REQUEST}` asked
				where asked.material_request = mr.name and asked.status = %(waits)s))
			group by line.from_warehouse""",
			{"item": item, "places": tuple(places), "kind": TRANSFER, "waits": ON_REQUEST},
		)
	}


def booked_with(name):
	"""The Stock Entries that brought goods of this Material Request, or are to: drafts and submitted."""
	return frappe.db.sql(
		"""select distinct move.name from `tabStock Entry Detail` line
		join `tabStock Entry` move on move.name = line.parent
		where line.material_request = %s and move.docstatus < 2 order by move.creation asc limit 5""",
		(name,),
		pluck=True,
	)


def let_go(doc):
	"""Stop the move of a request whose goods need not be brought any more. Returns what happened, in
	words, or None when nothing was left to bring. ERPNext refuses a Stock Entry for a stopped one, so a
	draft that somebody began moves nothing by mistake."""
	name = doc.get("material_request")
	if not still_open([name]).get(name):
		return None
	from cetech_commerce_bridge import customer_requests

	move = frappe.get_doc(MATERIAL_REQUEST, name)
	customer_requests._as_the_store_app(lambda: move.update_status("Stopped"))
	return _("Nothing more is brought for it: Material Request {0} is stopped.").format(name)


# Where the goods stand free
# --------------------------


def places(doc):
	"""The company's other shops and stores that hold free all that a request waits for, the fullest
	first: ``[{warehouse, title, pieces}]``. Goods that wait to be checked, were turned down or are on the
	road are free nowhere. Empty for whoever may not see this company's stock."""
	from cetech_commerce_bridge import customer_requests

	if not doc.item or not doc.company:
		return []
	try:
		found = customer_requests.where_is_it(doc.item, doc.company)
	except frappe.PermissionError:
		return []
	held = [
		place
		for place in found
		if place["warehouse"] != doc.warehouse
		and flt(place["pieces"]) + TINY >= flt(doc.stock_qty) > TINY
		and not place["wait"]
	]
	return sorted(held, key=lambda place: -flt(place["pieces"]))[:MOST_PLACES]


def _given_up(doc):
	"""The stores that this customer's goods were to be brought from, and were not: somebody stopped the
	move. ERPNext keeps it, with the request's name in its comment (``_ask_for_the_move``)."""
	return [
		place
		for (place,) in frappe.db.sql(
			"""select distinct line.from_warehouse from `tabMaterial Request Item` line
			join `tabMaterial Request` mr on mr.name = line.parent
			join `tabComment` said on said.reference_doctype = 'Material Request' and said.reference_name = mr.name
			where line.item_code = %s and line.warehouse = %s and mr.docstatus = 1
			and mr.material_request_type = 'Material Transfer' and mr.status = 'Stopped'
			and said.content like %s""",
			(doc.item, doc.warehouse, f"%{doc.name}:%"),
		)
		if place
	]


# What a person presses
# ---------------------


def _may_decide(doc):
	"""Who may say that goods are brought instead of bought: whoever works on requests."""
	from cetech_commerce_bridge.guided import requests as guided

	return bool(
		guided._may_write()
		and (guided._has(guided.SELLING | guided.BUYING | guided.STOCK) or guided._wrote(doc))
	)


def _asked_by_name(name):
	doc = frappe.get_doc(REQUEST, name)
	doc.check_permission("write")
	if not _may_decide(doc):
		frappe.throw(
			_("Sales, buying or stock staff, or whoever wrote the request down, decide this."),
			frappe.PermissionError,
		)
	# One at a time for a company, so that the same pieces are not promised to two customers.
	frappe.db.get_value("Company", doc.company, "name", for_update=True)
	doc.reload()
	return doc


@frappe.whitelist(methods=["POST"])
def bring(name: str, place: str | None = None):
	"""Have the goods of a request brought from another shop or store of its company. Returns the
	request's page afresh."""
	from cetech_commerce_bridge import customer_requests
	from cetech_commerce_bridge.guided import requests as guided

	doc = _asked_by_name(name)
	if doc.status != ON_REQUEST or not doc.item:
		frappe.throw(
			_(
				'Only a request that waits for its goods can have them brought. This one stands as "{0}".'
			).format(_(doc.status)),
			frappe.ValidationError,
		)
	if still_open([doc.material_request]).get(doc.material_request):
		frappe.throw(_("These goods are being brought already."), frappe.ValidationError)
	found = places(doc)
	chosen = next((one for one in found if not place or one["warehouse"] == place), None)
	if not chosen:
		frappe.throw(
			_("{0} does not hold {1} free any more: they were sold or promised meanwhile.").format(
				place or _("No other shop or store of {0}").format(doc.company),
				customer_requests._number(doc.stock_qty),
			)
			if place
			else _("No other shop or store of {0} holds {1} free any more.").format(
				doc.company, customer_requests._number(doc.stock_qty)
			),
			frappe.ValidationError,
		)
	source = chosen["warehouse"]
	# The move first: a draft that is emptied is deleted, and ERPNext would give its number to the next record.
	move = _ask_for_the_move(doc, source)
	said = _off_the_purchase(doc, source)
	doc.db_set({"material_request": move, "added_qty": flt(doc.stock_qty), "covered_by": None})
	customer_requests._note(
		doc,
		" ".join(
			filter(
				None,
				(
					_("{0} are to be brought from {1} to {2}, with Material Request {3}.").format(
						customer_requests._number(doc.stock_qty), source, doc.warehouse, move
					),
					said,
				),
			)
		),
	)
	return guided.request(doc.name) | {
		"did": _(
			"Asked for. A storekeeper finds it on their first page and brings the goods from {0}."
		).format(source)
	}


def _off_the_purchase(doc, source):
	"""What the request asked to be bought is not needed for it any more. A draft is lowered; a Material
	Request that a buyer passed on is never changed from here, and gets one comment."""
	from cetech_commerce_bridge import customer_requests

	request, pieces = doc.material_request, flt(doc.added_qty)
	if not request or pieces <= TINY or is_move(request):
		return None
	state = frappe.db.get_value(MATERIAL_REQUEST, request, "docstatus")
	if state == 0:
		return customer_requests._take_off(
			doc, _("Customer request {0} gets its goods from another store: {1} of {2} taken off.")
		)
	if state != 1:
		return None
	frappe.get_doc(MATERIAL_REQUEST, request).add_comment(
		"Comment",
		_(
			"Customer request {0} gets its goods from {1} now. {2} of {3} were asked for here for it. They are not needed for that customer any more: they come for the shelf, or a buyer orders fewer."
		).format(doc.name, source, customer_requests._number(pieces), doc.item),
	)
	return _("Material Request {0} is with buying already and was not changed: it says so there.").format(
		request
	)


def _ask_for_the_move(doc, source):
	"""ERPNext's own request for a move, for this one customer's request. Submitted by the store app, as
	it writes the draft that asks for buying: it promises the pieces, and the move itself is a
	storekeeper's Stock Entry with their own rights."""
	from cetech_commerce_bridge import customer_requests

	about = frappe.db.get_value(
		"Item", doc.item, ["item_name", "description", "stock_uom", "item_group", "brand"], as_dict=True
	)
	day = max(getdate(doc.needed_by), getdate(nowdate())) if doc.needed_by else getdate(nowdate())
	move = frappe.get_doc(
		{
			"doctype": MATERIAL_REQUEST,
			"material_request_type": TRANSFER,
			"company": doc.company,
			"transaction_date": getdate(nowdate()),
			"schedule_date": day,
			"set_from_warehouse": source,
			"set_warehouse": doc.warehouse,
			"items": [
				{
					"item_code": doc.item,
					"item_name": about.item_name,
					"description": about.description or about.item_name,
					"item_group": about.item_group,
					"brand": about.brand,
					"qty": flt(doc.stock_qty),
					"uom": about.stock_uom,
					"stock_uom": about.stock_uom,
					"conversion_factor": 1,
					"from_warehouse": source,
					"warehouse": doc.warehouse,
					"schedule_date": day,
				}
			],
		}
	)
	customer_requests._as_the_store_app(move.insert)
	customer_requests._as_the_store_app(move.submit)
	move.add_comment(
		"Comment",
		_("Customer request {0}: {1} of {2} for {3}.").format(
			doc.name, customer_requests._number(doc.stock_qty), doc.item, doc.warehouse
		),
	)
	return move.name


@frappe.whitelist(methods=["POST"])
def buy_instead(name: str):
	"""The goods cannot be brought: the move is stopped, and they are asked for to be bought, or found in
	stock by now. Returns the request's page afresh."""
	doc = _asked_by_name(name)
	if doc.status != ON_REQUEST or not is_move(doc.material_request):
		frappe.throw(
			_("The goods of this request are not being brought any more. Open the request again."),
			frappe.ValidationError,
		)
	return _afresh(doc, let_go(doc) or _("Its goods are not brought any more.")) | {
		"did": _("The move is stopped. This is where the goods stand now.")
	}


@frappe.whitelist(methods=["POST"])
def ask_again(name: str):
	"""What covered a waiting request was stopped, closed or cancelled, or its goods went to somebody
	else: it is checked against stock and asked for afresh. Returns the request's page afresh."""
	from cetech_commerce_bridge.guided import requests as guided

	doc = _asked_by_name(name)
	key = guided.next_task(doc)["key"]
	if key == "gone":
		return _afresh(
			doc, _("The goods that had come were sold or promised since, so it is asked for afresh.")
		)
	if doc.status != ON_REQUEST or key != "nothing_coming":
		frappe.throw(
			_(
				"The goods of this request are there or on their way. Open the request again to see where they stand."
			),
			frappe.ValidationError,
		)
	return _afresh(doc, _("Nothing was on its way for it any more, so it is asked for afresh."))


def _afresh(doc, said):
	from cetech_commerce_bridge import customer_requests
	from cetech_commerce_bridge.guided import requests as guided

	customer_requests._note(doc, said)
	doc.db_set(
		{"status": customer_requests.NEW, "material_request": None, "added_qty": 0, "covered_by": None}
	)
	doc.reload()
	customer_requests.place(doc)
	return guided.request(doc.name)


# On the request's page
# ---------------------


def offer(doc, task):
	"""Beside whatever is next for a request that waits to be bought: the goods stand free elsewhere, and
	whoever works on the request may have them brought. Said on its page only, not in the lists."""
	if doc.status != ON_REQUEST or task["key"] in ("bring", "marking", "to_shelf") or not _may_decide(doc):
		return
	found = places(doc)
	if not found:
		return
	where = ", ".join(_free_at(one) for one in found)
	# Stopped in ERPNext itself while the request still names it, a move is asked for again as before.
	given_up = [] if task["key"] == "nothing_coming" else _given_up(doc)
	said = (
		_("They were to be brought from {0}, and that was stopped. Free to sell elsewhere: {1}.").format(
			", ".join(given_up), where
		)
		if given_up
		else _("Free to sell elsewhere: {0}. So they need not be bought.").format(where)
	)
	task["why"] = " ".join((task["why"], said))
	way = {
		"kind": "bring",
		"method": BRING,
		"places": [{"value": one["warehouse"], "label": _free_at(one)} for one in found],
		"label": _("Have them brought from {0}").format(found[0]["title"])
		if len(found) == 1
		else _("Have them brought from another store"),
	}
	does = {"does": _("A storekeeper finds the move on their first page. Nothing is moved yet.")}
	if given_up:
		# Somebody said that they cannot be brought: it stays possible, and is not what is next.
		task["also"] = [*task["also"], way]
	elif task["key"] == "nothing_coming" and task["action"]:
		# Nothing is being bought: bringing them is quicker than asking a supplier.
		task["also"] = [task["action"], *task["also"]]
		task["action"] = way | does
	elif task["key"] in NOT_ORDERED and not task["action"]:
		# Whoever waits for a buyer need not wait: this is the quicker way, and the one thing to press.
		task["title"] = _("Have them brought, or wait until a buyer orders them")
		task["action"] = way | does
	else:
		task["also"] = [*task["also"], way]


def _free_at(place):
	from cetech_commerce_bridge import customer_requests

	return _("{0} at {1}").format(customer_requests._number(place["pieces"]), place["title"])


def free_elsewhere(behind):
	"""For whoever checks a Material Request: which of its customers' goods stand free elsewhere, and of
	which some stand in the customer's own shop already."""
	from cetech_commerce_bridge import customer_requests
	from cetech_commerce_bridge.guided import requests as guided

	memo, said, partly = {}, [], {}
	for doc in behind[: guided.MOST_NAMED]:
		if doc.status != ON_REQUEST or is_move(doc.material_request):
			continue
		if (found := places(doc)) and not _given_up(doc):
			said.append(
				_(
					"{0} {1} need not be bought: {2} free. Open that request above to have them brought."
				).format(guided._goods(doc, memo), guided._for_whom(doc) or "", _free_at(found[0]))
			)
			continue
		here = customer_requests.free_pieces(doc.item, doc.warehouse)
		if TINY < here < flt(doc.stock_qty):
			partly.setdefault((doc.item, doc.warehouse), (here, []))[1].append(doc)
	for (_item, warehouse), (here, docs) in partly.items():
		# The whole request is asked for (rule 2): what stands there may be sold before the rest comes.
		names = [" ".join(filter(None, (guided._goods(doc, memo), guided._for_whom(doc)))) for doc in docs]
		words = (
			_(
				"{0}: {1} of them stand free in {2} already, and nothing keeps them for this customer. Lower the quantity if that is safe."
			)
			if len(docs) == 1
			else _(
				"{0}: {1} of them stand free in {2} already, counted once for all of these customers, and nothing keeps them for anybody. Lower the quantity by {1} in all, not on each line, if that is safe."
			)
		)
		said.append(words.format(" · ".join(names), customer_requests._number(here), warehouse))
	return said


def next_task(doc, memo):
	"""What is next for a request whose goods are brought, or None for one whose goods are bought."""
	from cetech_commerce_bridge.guided import requests as guided

	key = ("bring", doc.get("material_request"))
	if key not in memo:
		memo[key] = how_it_stands(doc.material_request) if doc.get("material_request") else None
	stands = memo[key]
	if not stands:
		return None
	if stands.stopped:
		return _lost(
			doc,
			_("These goods are not brought any more"),
			_("The move with Material Request {0} was stopped or cancelled.").format(stands.name),
		)
	if stands.left <= TINY:
		if there := marking(doc):
			return there
		if stands.on_the_road:
			return _on_the_road(doc, stands)
		return _lost(
			doc,
			_("These goods came and are not free any more"),
			_("They were brought to {0}, and somebody else has bought them or was promised them.").format(
				doc.warehouse
			),
		)
	mine = guided._my_turn("move")
	source = stands.rows[0].source
	short = _short(stands.rows)
	goods = guided._times(stands.left, stands.rows[0].title)
	task = guided._task(
		"bring",
		"came",
		guided._turn(mine),
		_("Bring {0} from {1} to {2}").format(goods, source, doc.warehouse)
		if source
		else _("Bring {0} to {1}").format(goods, doc.warehouse),
		short
		or _(
			"They stand free in {0}. Take them from the shelf there. The request is marked once the move is booked."
		).format(source),
		queue="bring",
		mine=mine,
		who=_("A storekeeper takes them from {0} to {1}.").format(source, doc.warehouse),
		then=guided._know(doc),
		action=None if short and not stands.begun else book(stands),
		ways_out=[_not_possible()] if _may_decide(doc) else [],
	)
	if mine and not task["action"] and task["also"]:
		# The shelf is empty: the only sensible press is the one that has the goods bought.
		task["action"] = task["also"].pop(0)
	task["record"], task["pieces"] = guided._record(MATERIAL_REQUEST, stands.name), stands.left
	return task


def _instead(behind, names):
	"""The same press on an ERPNext form, for the customer whose goods these moves bring."""
	return [
		_not_possible() | {"request": doc.name}
		for doc in behind[:1]
		if doc.get("material_request") in names and _may_decide(doc)
	]


def _not_possible():
	return {
		"kind": "press",
		"method": BUY_INSTEAD,
		"label": _("They cannot be brought: buy them instead"),
		"does": _("Stops the move and puts the goods on the list that a buyer checks."),
	}


def marking(doc):
	"""The goods of a request stand free in its shop and the round of every minute has not looked yet."""
	from cetech_commerce_bridge import customer_requests
	from cetech_commerce_bridge.guided import requests as guided

	if customer_requests.free_pieces(doc.item, doc.warehouse) + TINY < flt(doc.stock_qty):
		return None
	return guided._task(
		"marking",
		"came",
		guided.WAITING,
		_("The goods are at {0}").format(doc.warehouse),
		_(
			"This request is marked by itself within a few minutes, the customer who asked first before others."
		),
		who=_("The store app. Nothing to do here."),
		then=guided._know(doc),
	)


def _on_the_road(doc, stands):
	from cetech_commerce_bridge.guided import requests as guided

	entry = frappe.db.sql(
		"""select move.name from `tabStock Entry Detail` line
		join `tabStock Entry` move on move.name = line.parent
		where line.material_request = %s and move.docstatus = 1 and move.add_to_transit = 1
		order by move.creation desc limit 1""",
		(stands.name,),
	)
	mine = bool(entry) and guided._my_turn("move")
	return guided._task(
		"bring",
		"came",
		guided._turn(mine),
		_("Receive the goods that are on the road to {0}").format(doc.warehouse),
		_(
			"They left with a Stock Entry that puts them in transit. Once they are here, press End Transit on it."
		),
		queue="bring",
		mine=mine,
		who=_("A storekeeper of {0} receives them.").format(doc.warehouse),
		then=guided._know(doc),
		action=guided._open(MOVE, entry[0][0], _("Open the Stock Entry"), None) if entry else None,
	)


def _lost(doc, title, why):
	from cetech_commerce_bridge.guided import requests as guided

	return guided._look_again(doc, "nothing_coming", title, why, again())


def again():
	"""One press for a request that nothing is on its way for."""
	return {
		"kind": "press",
		"method": ASK_AGAIN,
		"label": _("Ask for the goods again"),
		"does": _(
			"Checks the stock first. What is not there goes on the draft Material Request that a buyer checks."
		),
	}


def _short(rows):
	"""The place holds fewer than are to be brought, in words, or None."""
	from cetech_commerce_bridge import customer_requests

	for row in rows:
		if not row.source:
			continue
		held = flt(frappe.db.get_value("Bin", {"item_code": row.item, "warehouse": row.source}, "actual_qty"))
		if held + TINY < row.pieces:
			return _("{0} holds only {1} of {2} now: the others were sold or moved meanwhile.").format(
				row.source, customer_requests._number(max(held, 0)), row.title
			)
	return None


def book(stands):
	"""The one press that books the move: the draft somebody began, or a new one filled in."""
	from cetech_commerce_bridge.guided import requests as guided

	if stands.begun:
		return guided._open(
			MOVE,
			stands.begun,
			_("Finish the move"),
			_("Opens the draft {0}. Nothing is moved until it is submitted.").format(stands.begun),
		)
	return guided._make(
		MAKE_MOVE,
		MATERIAL_REQUEST,
		stands.name,
		_("Book the move"),
		_("Opens a new Stock Entry with these goods filled in. Nothing is moved until it is submitted."),
	)


# The move, filled in
# -------------------


@frappe.whitelist()
def to_bring(source_name: str, target_doc: str | dict | None = None):
	"""A new Stock Entry (Material Transfer) with what a Material Request still asks to be brought.

	ERPNext's own mapping wants the right to read the Material Request, which a storekeeper may not have;
	moving goods is the right to make a Stock Entry, and that one is asked for here. Goods with a batch get
	the one ERPNext would take; of goods with a serial number the person ticks the pieces that go."""
	from cetech_commerce_bridge.guided import checking
	from cetech_commerce_bridge.guided import requests as guided

	frappe.has_permission(MOVE, "create", throw=True)
	stands = how_it_stands(source_name)
	if not stands:
		frappe.throw(_("{0} asks for no move.").format(source_name), frappe.ValidationError)
	if not (frappe.has_permission(MATERIAL_REQUEST, "read", source_name) or _requests_of(source_name)):
		frappe.throw(_("Your login may not see this move."), frappe.PermissionError)
	if draft := once.draft(MOVE, stands.begun):
		return draft
	if stands.left <= TINY:
		frappe.throw(
			_("Nothing is left to bring with Material Request {0}: it was moved or stopped already.").format(
				source_name
			),
			title=_("Moved already"),
		)
	move, rows = frappe.new_doc(MOVE), []
	for wanted in stands.rows:
		unit = frappe.get_cached_value("Item", wanted.item, "stock_uom")
		row = move.append(
			"items",
			{
				"item_code": wanted.item,
				"item_name": wanted.title,
				"qty": wanted.pieces,
				"transfer_qty": wanted.pieces,
				"uom": unit,
				"stock_uom": unit,
				"conversion_factor": 1,
				"s_warehouse": wanted.source,
				"t_warehouse": wanted.to,
				"material_request": source_name,
				"material_request_item": wanted.name,
			},
		)
		rows.extend(numbers.to_take(row, wanted.source, wanted.pieces, checking._in_pieces))
	return checking._filled(move, rows, stands.company)


def _requests_of(material_request):
	"""The customers' requests behind this move that this person may read."""
	if not frappe.has_permission(REQUEST, "read"):
		return []
	return frappe.get_list(REQUEST, filters={"material_request": material_request}, pluck="name")


# On ERPNext's own forms
# ----------------------


def concerns(form):
	"""Whether this Stock Entry brings goods that a Material Request asked to be moved."""
	return form.kind == TRANSFER and bool(_moves_of(form))


def _moves_of(form):
	names = sorted({row.material_request for row in form.rows if row.get("material_request")})
	return [name for name in names if is_move(name)]


def on_request(form, behind):
	"""A submitted Material Request for a move: bring the goods."""
	from cetech_commerce_bridge.guided import for_orders
	from cetech_commerce_bridge.guided import requests as guided

	stands = how_it_stands(form.name)
	if not stands:
		return None
	if stands.stopped:
		return guided._form_task(
			"request",
			"bring",
			_("This move is stopped"),
			_("Nothing more is brought with it. A customer who still waits: open their request above.")
			if behind
			else _("Nothing more is brought with it."),
			False,
			None,
			None,
		)
	if stands.left <= TINY:
		return guided._form_task(
			"receiving",
			"bring",
			_("The goods are on the road") if stands.on_the_road else _("All of it was brought"),
			_("Once they are here, press End Transit on the Stock Entry they left with.")
			if stands.on_the_road
			else _("Nothing more to do here."),
			False,
			None,
			None,
		)
	if form.orders and not behind and all(order.gone for order in form.orders):
		return _nobody_waits(form.name)
	mine, short = guided._my_turn("move"), _short(stands.rows)
	others = _instead(behind, [form.name]) or for_orders.instead([form.name])
	press = None if short and not stands.begun else book(stands)
	if mine and not press and others:
		press = others.pop(0)
	return guided._form_task(
		"receiving",
		"bring",
		_("Bring the goods, then book the move"),
		" ".join(
			filter(
				None,
				(short, _("{0}. Take them from the shelf there.").format("; ".join(ways(stands.rows)))),
			)
		),
		mine,
		_("A storekeeper brings the goods."),
		press,
		also=others,
		light=others,
	)


def ways(rows):
	from cetech_commerce_bridge.guided import requests as guided

	said = [
		_("{0} from {1} to {2}").format(guided._times(row.pieces, row.title), row.source, row.to)
		if row.source
		else _("{0} to {1}").format(guided._times(row.pieces, row.title), row.to)
		for row in rows[: guided.MOST_NAMED]
	]
	return [*said, _("and more")] if len(rows) > guided.MOST_NAMED else said


def _nobody_waits(move):
	"""Every order that the goods were to be brought for was taken back: the box says so, with the one press."""
	from cetech_commerce_bridge.guided import for_orders
	from cetech_commerce_bridge.guided import requests as guided

	return guided._form_task(
		"receiving",
		"bring",
		_("Nobody waits for these goods any more"),
		_("The order they were to be brought for was taken back. Leave them where they are."),
		for_orders.may_ask(),
		_("Sales, buying or stock staff stop this move."),
		for_orders.leave_them(move),
	)


def on_move(form, behind):
	"""The Stock Entry that brings the goods: take them, save, and book it when they are there."""
	from cetech_commerce_bridge.guided import for_orders
	from cetech_commerce_bridge.guided import requests as guided

	if form.docstatus == 2:
		return None
	to = ", ".join(sorted({row.to for row in form.rows if row.to}))
	if form.docstatus == 1:
		waits = any(doc.status == ON_REQUEST for doc in behind)
		return guided._form_task(
			"receiving",
			"bring",
			_("The goods stand in {0} now").format(to),
			_(
				"The request named above is marked by itself within a few minutes, and shows under Customers to tell."
			)
			if waits
			else _("Nothing more to do here."),
			False,
			None,
			None,
		)
	mine = guided._my_turn("move") and guided._may(MOVE, "submit")
	who = _("A storekeeper brings the goods and books the move.")
	asked = _moves_of(form)
	stopped = [name for name in asked if _is_over(name)]
	if stopped:
		return guided._form_task(
			"receiving",
			"bring",
			_("These goods are not to be brought any more"),
			_(
				"Material Request {0} was taken back after this draft was made. Leave the goods where they are and delete this draft: the menu with the three dots, then Delete."
			).format(", ".join(stopped)),
			False,
			None,
			None,
		)
	if len(asked) == 1 and not behind and form.orders and all(order.gone for order in form.orders):
		return _nobody_waits(asked[0])
	rows = [
		frappe._dict(
			item=row.item_code,
			title=guided._item_name(row.item_code, {}),
			source=row.warehouse,
			to=row.to,
			pieces=flt(row.count) * (flt(row.factor) or 1) if form.new else flt(row.qty),
		)
		for row in form.rows
	]
	goes = _("{0}.").format("; ".join(ways(rows)))
	others = _instead(behind, asked) or for_orders.instead(asked)
	if short := _short(_together(rows)):
		return guided._form_task(
			"receiving",
			"bring",
			_("There are not enough of them there any more"),
			" ".join((short, _("ERPNext books no more than are there."))),
			mine,
			who,
			others[0] if others else None,
			light=others,
		)
	unsaid = [] if form.new else numbers.unsaid(frappe.get_doc(MOVE, form.name))
	if mine and unsaid:
		return guided._which_pieces(
			"bring",
			_("Say which pieces go to {0}").format(to),
			_("{0}. The others stay where they are.").format(guided._too_many_numbers(unsaid)),
		)
	if form.new:
		task = guided._form_task(
			"receiving",
			"bring",
			_("Take the goods from the shelf, then save"),
			" ".join((goes, _("Nothing is moved until this is saved and then submitted."))),
			mine,
			who,
			{
				"kind": "save",
				"label": _("Save the move"),
				"does": _("Saves it as a draft. ERPNext still counts the goods where they were."),
			},
			also=others,
		)
		if mine:
			task["help"] = [
				_(
					"Fewer on the shelf than that? Write how many you take in Qty below. The rest stays asked for."
				)
			]
		return task
	return guided._form_task(
		"receiving",
		"bring",
		_("Are the goods in {0}? Then book the move").format(to),
		" ".join(
			(goes, _("Once this is submitted they can be sold there, and not any more where they were."))
		),
		mine,
		who,
		{
			"kind": "submit",
			"label": _("They are there: book the move"),
			"does": _("Submits this Stock Entry."),
		},
		also=others,
	)


def _is_over(move):
	"""Whether nothing is brought with this Material Request any more: stopped or cancelled."""
	docstatus, status = frappe.db.get_value(MATERIAL_REQUEST, move, ["docstatus", "status"]) or (2, None)
	return docstatus == 2 or status == "Stopped"


def _together(rows):
	"""The rows of one Item from one place as one: they come off the same shelf."""
	found = {}
	for row in rows:
		one = found.setdefault((row.item, row.source), frappe._dict(row, pieces=0))
		one.pieces += row.pieces
	return list(found.values())


# On the first page, for a move that no customer waits for
# --------------------------------------------------------


def row(name):
	"""One row under Goods to bring: a move that ERPNext's reorder or a colleague asked for."""
	from cetech_commerce_bridge.guided import for_orders
	from cetech_commerce_bridge.guided import requests as guided

	stands = how_it_stands(name)
	if for_orders.all_taken_back(name):
		return {
			"title": _("Nobody waits for these goods any more"),
			"line": " · ".join((_("Material Request {0}").format(name), "; ".join(ways(stands.rows)))),
			"stuck": None,
			"action": guided._open(
				MATERIAL_REQUEST,
				name,
				_("Open the Material Request"),
				_("There you stop the move. The goods stay where they are."),
			),
			"day": stands.day,
		}
	return {
		"title": _("Finish the move") if stands.begun else _("Bring the goods, then book the move"),
		"line": " · ".join((_("Material Request {0}").format(name), "; ".join(ways(stands.rows)))),
		"stuck": _short(stands.rows),
		"action": book(stands),
		"day": stands.day,
	}
