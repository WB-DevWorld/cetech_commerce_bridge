# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order whose goods are not in the store: the buyer is asked for them, and the order says how far they are.

The page of such an order said "ask whoever keeps the store whether they can come". Whoever read that had
to find the buyer, and the order said the same the next day, whether the goods were on order or forgotten.

Now whoever works on orders presses **They are not there: ask for them**. What this order lacks goes onto
ERPNext's own draft Material Request, each row with its Sales Order, as ERPNext's own Create, Material
Request does. A buyer checks that draft, orders and receives as for any other goods (``requests.py``), each
of those forms names the order it is for, and the order says **Waits for its goods** with the buyer's or the
storekeeper's own next press on it, until the goods stand on the shelf.

- Only what nobody has asked for yet is asked for. What is on its way for the company serves the customers'
  requests first that it was asked for, then the submitted Sales Orders the shelf cannot fill (``missing``).
  So a second order for the same goods asks for its own, and goods that are on order anyway are not bought
  twice.
- One draft collects the orders of a company, so that a buyer orders them together. It is never the draft that
  collects customers' requests, whose rows are counted by Item and warehouse (``customer_requests.py``), and
  never one that a colleague made.
- Where another shop or store of the company holds the goods free, they are brought and not bought
  (**Have them brought from ...**): ERPNext's own Material Request for a move, submitted at once for this one
  order, which a storekeeper finds under Goods to bring (``bring.py``). When they cannot be brought, one press
  stops the move and the order asks again.
- An order that is cancelled takes its goods off a draft, and a move for it is taken back. ERPNext refuses to save a draft that names a closed
  Sales Order; the form says which one, with one press that takes its goods off.

Nothing is stored here, and no right is new: whoever may write down what a customer asks for may ask.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

from cetech_commerce_bridge import customer_requests
from cetech_commerce_bridge.guided import bring as moves
from cetech_commerce_bridge.guided import checking
from cetech_commerce_bridge.wording import in_words

SALES_ORDER = "Sales Order"
REQUEST = "Material Request"
ORDER = "Purchase Order"
STORE_ORDER = "Bridge Store Order"
CASE = "goods_on_the_way"
HERE = "cetech_commerce_bridge.guided.for_orders."
STORE_APP = "Administrator"
TINY = 1e-6
MOST_NAMED = 3


def may_ask():
	"""Whoever may write down what a customer asks for, or may make a Material Request in ERPNext."""
	from cetech_commerce_bridge.guided import requests as guided

	works = guided._has(guided.SELLING | guided.BUYING | guided.STOCK)
	return bool(works and (guided._may_write() or frappe.has_permission(REQUEST, "create")))


# How much nobody has asked for yet
# ---------------------------------


def missing(item, company):
	"""How many pieces of an Item are still to be asked for, for everybody who waits: the customers'
	requests and the submitted Sales Orders that their shelf cannot fill, less what is asked for, on order
	or waits to be checked."""
	return max(_waits_beyond_what_comes(item, company), 0)


def _waits_beyond_what_comes(item, company):
	waits = customer_requests.waiting_pieces(item, company) + lacking(item, company)
	comes = customer_requests.coming_pieces(item, company) + customer_requests.draft_pieces(item, company)
	return waits - comes - _on_drafts(item, company)


def lacking(item, company):
	"""What submitted Sales Orders need of an Item beyond what stands in their warehouses (Bin)."""
	found = frappe.db.sql(
		"""select sum(greatest(bin.reserved_qty - bin.actual_qty, 0)) from `tabBin` bin
		join `tabWarehouse` warehouse on warehouse.name = bin.warehouse
		where bin.item_code = %s and warehouse.company = %s""",
		(item, company),
	)
	return flt(found[0][0]) if found else 0


def spoken_for(item, company):
	"""Of what comes, the pieces that submitted Sales Orders wait for: they are no customer's request's. What
	stands on a draft for an order is not counted as coming anywhere, so it is not taken off either."""
	return max(lacking(item, company) - _on_drafts(item, company), 0)


def _on_drafts(item, company):
	found = frappe.db.sql(
		"""select sum(line.stock_qty) from `tabMaterial Request Item` line
		join `tabMaterial Request` mr on mr.name = line.parent
		where mr.docstatus = 0 and mr.material_request_type = 'Purchase' and mr.company = %s
		and line.item_code = %s and ifnull(line.sales_order, '') != ''""",
		(company, item),
	)
	return flt(found[0][0]) if found else 0


def _own(sales_orders):
	"""What was asked for in the name of these Sales Orders: ``{(sales order, item): {request, open, asked,
	drafts, came, day}}``. ``request`` is the newest Material Request that still brings some, else the newest;
	``open`` the pieces that are asked for or on order; ``asked`` what ERPNext counts against the order, also
	where nothing comes of it any more; ``came`` what was received; ``day`` when a supplier is to bring the
	first of them. What another store of the company is to give: ``moving`` pieces with ``move``, the newest
	Material Request for them; they are part of ``open``. ``moved``: what such a move has brought."""
	names = tuple({name for name in sales_orders if name})
	if not names:
		return {}
	found = {}
	for row in frappe.db.sql(
		"""select line.sales_order, line.item_code, mr.name, mr.docstatus, mr.status,
			mr.material_request_type as kind, sum(line.stock_qty) as pieces, sum(greatest(line.stock_qty - line.ordered_qty, 0)) as open
		from `tabMaterial Request Item` line join `tabMaterial Request` mr on mr.name = line.parent
		where line.sales_order in %s and mr.docstatus < 2
		and mr.material_request_type in ('Purchase', 'Material Transfer')
		group by line.sales_order, line.item_code, mr.name, mr.docstatus, mr.status, mr.material_request_type
		order by mr.creation asc, mr.name asc""",
		(names,),
		as_dict=True,
	):
		own = found.setdefault((row.sales_order, row.item_code), _nothing_asked())
		pieces = 0 if row.status == "Stopped" else flt(row.open)
		own["asked" if row.docstatus else "drafts"] += flt(row.pieces)
		own.open += pieces
		if row.kind == moves.TRANSFER and row.docstatus:
			own.moved += flt(row.pieces) - flt(row.open)
		if row.kind == moves.TRANSFER and pieces > TINY:
			own.moving += pieces
			own.move = row.name
		elif pieces > TINY or not own.brings:
			own.update(request=row.name, brings=pieces > TINY)
	for row in frappe.db.sql(
		"""select asked.sales_order, asked.item_code, asked.parent as request,
			sum(line.received_qty * coalesce(nullif(line.conversion_factor, 0), 1)) as came,
			sum(if(po.status in ('Closed', 'On Hold'), 0, greatest(line.qty - line.received_qty, 0))
				* coalesce(nullif(line.conversion_factor, 0), 1)) as open,
			min(if(po.status in ('Closed', 'On Hold') or line.received_qty >= line.qty, null, line.schedule_date))
				as day
		from `tabPurchase Order Item` line join `tabPurchase Order` po on po.name = line.parent
		join `tabMaterial Request Item` asked on asked.name = line.material_request_item
		where asked.sales_order in %s and po.docstatus = 1
		group by asked.sales_order, asked.item_code, asked.parent""",
		(names,),
		as_dict=True,
	):
		own = found.get((row.sales_order, row.item_code))
		if not own:
			continue
		own.open += flt(row.open)
		own.came += flt(row.came)
		if flt(row.open) > TINY:
			own.request = row.request
			own.day = min(filter(None, (own.day, row.day)), default=None)
	return found


def _nothing_asked():
	return frappe._dict(
		request=None, brings=False, move=None, moving=0, moved=0, open=0, asked=0, drafts=0, came=0, day=None
	)


def look(sales_order, lines):
	"""The lines a submitted Sales Order lacks (``shelf.short``), each with ``ask``: how many are still to be
	asked for, ``refused``: that ERPNext takes no second request for them, and ``own``."""
	own = _own([sales_order.name])
	left, found = {}, []
	for line in lines:
		mine = own.get((sales_order.name, line.item)) or _nothing_asked()
		if line.item not in left:
			here = sum(checking.standing(sales_order.company, line.item).values())
			left[line.item] = frappe._dict(
				coming=mine.open + min(mine.came, here),
				missing=missing(line.item, sales_order.company),
				# ERPNext counts what was ever asked for against the order, also on a stopped request.
				allowed=_ordered_by_the_customer(sales_order.name, line.item) - mine.asked - mine.drafts,
			)
		item, short = left[line.item], line.needs - line.holds
		row = frappe._dict(line, short=short, own=mine, ask=0, refused=False)
		if item.coming + TINY < short:
			wanted = min(short - item.coming, item.missing)
			row.ask = max(min(wanted, item.allowed), 0) if wanted > TINY else 0
			row.refused = wanted > TINY >= row.ask
			item.missing -= row.ask
			item.allowed -= row.ask
		item.coming = max(item.coming - short, 0)
		found.append(row)
	_where_they_stand_free(found, sales_order.company)
	return found


def _where_they_stand_free(rows, company):
	"""``place`` on each line that is still to be asked for: another shop or store of the company that holds
	some of it free, the fullest first, and ``bring``, how many of them come from there. A second store is
	offered once the first was asked."""
	taken = {}
	for row in rows:
		row.place, row.bring = None, 0
		if row.ask <= TINY:
			continue
		for place in _other_places(row.item, company, row.warehouse):
			key = (row.item, place["warehouse"])
			free = flt(place["pieces"]) - taken.get(key, 0)
			if free > TINY:
				row.place, row.bring = place, min(free, row.ask)
				taken[key] = taken.get(key, 0) + row.bring
				break


def _other_places(item, company, warehouse):
	found = [
		place
		for place in customer_requests.places_of(item, company)
		if place["warehouse"] != warehouse and flt(place["pieces"]) > TINY and not place["wait"]
	]
	return sorted(found, key=lambda place: -flt(place["pieces"]))


def _ordered_by_the_customer(sales_order, item):
	found = frappe.db.sql(
		"""select sum(stock_qty) from `tabSales Order Item`
		where parent = %s and item_code = %s and docstatus = 1""",
		(sales_order, item),
	)
	return flt(found[0][0]) if found else 0


# The order's own page
# --------------------


def button(sales_order, rows, others_first=False):
	"""The press for the goods nobody has asked for yet, or None. ``others_first``: the shelf has them, and
	they are for orders that come first (``turns.py``)."""
	from cetech_commerce_bridge.guided import requests as guided

	open_ones = [row for row in rows if row.ask > TINY]
	if not open_ones or not may_ask():
		return None
	goods = _several([guided._times(row.ask, row.title) for row in open_ones])
	return {
		"action": "post",
		"label": _("Ask for more") if others_first else _("They are not there: ask for them"),
		"does": _(
			"It puts what is missing on the buyer's list. Nothing is ordered yet, and this order waits for its goods."
		),
		"method": HERE + "ask",
		"args": {"sales_order": sales_order},
		"ask": None,
		"confirm": " ".join(
			(
				_("Did you look on the shelf? Then ask for {0}.").format(goods),
				_("A buyer checks it before anything is ordered."),
			)
		),
	}


def bring_button(sales_order, rows):
	"""The press that has the goods brought from another shop or store, or None. ``whole``: that is all the
	order lacks. Else the rest is asked for afterwards, on the same card."""
	from cetech_commerce_bridge.guided import requests as guided

	open_ones = [row for row in rows if row.ask > TINY]
	there = [row for row in open_ones if row.place]
	if not there or not may_ask():
		return None
	all_of = [row for row in there if row.bring + TINY >= row.ask]
	whole, stores = len(all_of) == len(open_ones), list(dict.fromkeys(row.place["title"] for row in there))
	goods = [
		_("{0} from {1}").format(guided._times(row.bring, row.title), row.place["title"]) for row in there
	]
	if len(stores) > 1:
		label = _("Have them brought from other stores")
	elif whole:
		label = _("Have them brought from {0}").format(stores[0])
	else:
		some = [row.title if row in all_of else guided._times(row.bring, row.title) for row in there]
		label = _("Have {0} brought from {1}").format(_several(some), stores[0])
	return {
		"action": "post",
		"label": label,
		"does": _("A storekeeper finds the move on their first page. Nothing is moved yet."),
		"method": HERE + "bring",
		"args": {"sales_order": sales_order.name},
		"ask": None,
		"confirm": _("Did you look on the shelf? Then have {0} brought.").format(_several(goods)),
		"whole": whole,
	}


def stands(row, company, memo):
	"""How far the goods of one line are: ``[(sentence, task)]``, the task being the one of
	``requests.bought``, or None where ERPNext names no record that brings them. Two of them where another
	store gives a part and a supplier the rest."""
	from cetech_commerce_bridge.guided import requests as guided

	own = row.own
	bought = own.open - own.moving
	parts = []
	if own.move:
		parts.append((own.move, own.moving))
	if bought > TINY or own.came > TINY or not own.move:
		parts.append((own.request, bought))
	# With a count where only a part is meant. Else without: more may be on its way than the shelf lacks at
	# this moment.
	counts = len(parts) > 1 or row.ask > TINY
	return [
		_stands(
			row,
			request,
			guided._times(pieces, row.title) if counts and pieces > TINY else row.title,
			company,
			memo,
		)
		for request, pieces in parts
	]


def _stands(row, request, goods, company, memo):
	from cetech_commerce_bridge.guided import requests as guided

	doc = frappe._dict(
		item=row.item,
		company=company,
		warehouse=row.warehouse,
		stock_qty=row.short,
		material_request=request,
		status=customer_requests.ON_REQUEST,
	)
	found = guided._buying(doc, memo)
	if found["stage"] == "nothing_coming" and not guided._to_check(doc, found["stage"], memo):
		if row.refused and frappe.db.get_value(REQUEST, request, "status") != "Stopped":
			return _(
				"{0}: what came for this order with Material Request {1} was sold or sent to somebody else since. ERPNext takes no second request in the name of one order: a buyer makes a Material Request of their own for them."
			).format(goods, request), None
		if row.refused:
			return _(
				"{0}: Material Request {1} asked for this and nothing more comes with it. A buyer opens it again or tells why."
			).format(goods, request), None
		return _("{0}: asked for or on order already.").format(goods), None
	task = guided.bought(doc, memo)
	record = (task.get("record") or {}).get("name")
	if task["key"] == "to_move":
		return _("{0}: to be brought from {1}.").format(goods, _from_where(record, row.item)), task
	said = {
		"request_draft": _("{0}: on Material Request {1}, which a buyer checks first."),
		"prices": _("{0}: suppliers are asked for their prices."),
		"to_order": _("{0}: on Material Request {1}, still to be ordered."),
		"order_draft": _("{0}: on the draft Purchase Order {1}, not placed yet."),
		"to_receive": _("{0}: on order with Purchase Order {1}."),
		"receipt_draft": _("{0}: being counted now on Purchase Receipt {1}."),
		"to_shelf": _("{0}: here, and to be checked before they go on the shelf."),
		"damaged": _("{0}: came damaged or wrong. A buyer settles it with the supplier."),
	}[task["key"]].format(goods, record)
	if task["key"] == "to_receive":
		said = " ".join(filter(None, (said, guided._expected_words(task.get("expected")))))
	return said, task


def _from_where(move, item):
	stands = moves.how_it_stands(move)
	stores = [line.source for line in stands.rows if line.item == item and line.source] if stands else []
	return ", ".join(dict.fromkeys(stores)) or _("another store")


def say_so(card, sales_order, rows, counting=None):
	"""The card of an order all of whose missing goods are asked for: it waits, and says for what. The next
	press of the buying stands on it for the person whose turn that is. False where something is still to be
	asked for: then ``shelf.say_so`` goes on."""
	if any(row.ask > TINY for row in rows):
		return False
	memo = {}
	told = [one for row in rows for one in stands(row, sales_order.company, memo)]
	tasks = [task for _said, task in told if task]
	mine = next((task for task in tasks if task["mine"] and task["key"] != "to_receive"), None)
	# A storekeeper can receive nothing before the supplier comes: the press is there, and nothing leads.
	later = next((task for task in tasks if task["mine"] and task is not mine and task["action"]), None)
	stopped = any(row.refused for row in rows) and not tasks
	said = [sentence for sentence, _task in told[:MOST_NAMED]]
	if len(told) > MOST_NAMED:
		said.append(_("{0} more of its products are on their way too.").format(len(told) - MOST_NAMED))
	said.append(
		_("Does the customer still wait? If not, cancel or refund the order at the shop.")
		if stopped
		else _("When they come, count them and make the Purchase Receipt. Then this order can be packed.")
		if later and not mine
		else _("Once they stand on the shelf, this order can be packed.")
	)
	if not stopped and any(row.first and row.there > TINY for row in rows):
		said.append(_("What stands there now is for other orders, which come first."))
	when_they_come = _pressed(later["action"]) if later and not mine else None
	brought = {task["record"]["name"] for task in tasks if task["key"] == "to_move"}
	others = [
		dict(button, minor=1)
		for button in (
			when_they_come,
			*(_pressed(press) for press in instead(sorted(brought))),
			counting,
			*(card.get("buttons") or []),
		)
		if button
	]
	card.update(
		tone="orange" if stopped else "blue",
		case=CASE,
		title=_("Its goods are not coming") if stopped else _("Waits for its goods"),
		why=" ".join(said),
		tip=None,
		mine=bool(mine),
		who=None if mine or when_they_come else next((task["who"] for task in tasks if task["who"]), None),
		buttons=([_pressed(mine["action"])] if mine and mine["action"] else []) + others,
	)
	return True


def _pressed(action):
	"""A press of the buying side, as the order's page and the line over its forms carry it out."""
	return {
		"action": "post" if action["kind"] == "call" else action["kind"],
		"label": action["label"],
		"does": action.get("does"),
		"ask": None,
		**{key: action[key] for key in ("doctype", "name", "method", "args") if key in action},
	}


# What the press does
# -------------------


@frappe.whitelist(methods=["POST"])
def ask(sales_order):
	"""Put what this order lacks, and nobody has asked for, on the company's draft Material Request for
	orders. The draft is the store app's own, as for a customer's request (``_as_the_store_app``): a buyer
	checks it and submits it with their own rights."""
	doc, rows = _still_lacks(sales_order)
	request = _collecting_draft(doc.company) or frappe.get_doc(
		{
			"doctype": REQUEST,
			"material_request_type": "Purchase",
			"company": doc.company,
			"transaction_date": getdate(nowdate()),
		}
	)
	for row in rows:
		_put_on(request, doc, row)
	customer_requests._as_the_store_app(request.save)
	goods = _goods_of(rows)
	request.add_comment("Comment", _("{0}: {1} asked for.").format(_called_by_name(doc.name), goods))
	doc.add_comment(
		"Comment", _("{0} not in the store: asked for on Material Request {1}.").format(goods, request.name)
	)
	return {"made": request.name, "said": _("{0}: on the buyer's list now.").format(goods)}


def _still_lacks(sales_order):
	"""The Sales Order and those of its lines that somebody still has to be asked for, looked at afresh with the
	company held, so that two people do not ask for the same goods."""
	from cetech_commerce_bridge.guided import shelf

	doc = frappe.get_doc(SALES_ORDER, sales_order)
	doc.check_permission("read")
	if not may_ask():
		frappe.throw(_("Sales, buying or stock staff ask for the goods of an order."), frappe.PermissionError)
	frappe.db.get_value("Company", doc.company, "name", for_update=True)
	doc.reload()
	if doc.docstatus != 1 or doc.status in ("Closed", "On Hold"):
		frappe.throw(
			_("Sales Order {0} does not wait for goods now. Open the order again.").format(sales_order),
			title=_("Nothing was asked for"),
		)
	rows = [row for row in look(doc, shelf.short([doc.name]).get(doc.name) or []) if row.ask > TINY]
	if not rows:
		frappe.throw(
			_("Everything this order needs is there or asked for already. Open the order again."),
			title=_("Done already"),
		)
	return doc, rows


def _goods_of(rows):
	from cetech_commerce_bridge.guided import requests as guided

	return ", ".join(guided._times(row.ask, row.title) for row in rows)


def on_their_way(rows, company):
	"""For an order that still lacks some: what of the same goods is asked for already, in sentences."""
	memo = {}
	return [
		said
		for row in rows
		if row.ask > TINY and row.own.open > TINY
		for said, task in stands(row, company, memo)
		if task
	]


def _called_by_name(sales_order):
	number = _number_of(sales_order)
	return _("Order {0}").format(number) if number else _("Sales Order {0}").format(sales_order)


@frappe.whitelist(methods=["POST"])
def bring(sales_order):
	"""Have what this order lacks brought from the shops or stores of the company that hold it free: one
	Material Request for a move, for this order alone. The store app submits it, as for a customer's request
	(``bring.py``): it buys nothing and moves nothing, and the move itself is a storekeeper's Stock Entry."""
	doc, rows = _still_lacks(sales_order)
	rows = [frappe._dict(row, ask=row.bring) for row in rows if row.place]
	if not rows:
		frappe.throw(
			_("No other shop or store of {0} holds them free any more. Open the order again.").format(
				doc.company
			),
			title=_("Nothing was asked for"),
		)
	move = frappe.get_doc(
		{
			"doctype": REQUEST,
			"material_request_type": moves.TRANSFER,
			"company": doc.company,
			"transaction_date": getdate(nowdate()),
		}
	)
	for row in rows:
		_put_on(move, doc, row, row.place["warehouse"])
	customer_requests._as_the_store_app(move.insert)
	customer_requests._as_the_store_app(move.submit)
	goods = "; ".join(_("{0} from {1}").format(_goods_of([row]), row.place["warehouse"]) for row in rows)
	move.add_comment("Comment", _("{0}: {1}.").format(_called_by_name(doc.name), goods))
	doc.add_comment("Comment", _("To be brought with Material Request {0}: {1}.").format(move.name, goods))
	return {
		"made": move.name,
		"said": _("Asked for. A storekeeper finds it on their first page and brings the goods."),
	}


@frappe.whitelist(methods=["POST"])
def not_brought(name):
	"""The goods of a move for an order cannot be brought, or nobody waits for them any more: it is taken
	back, and an order that still waits asks again."""
	move = frappe.get_doc(REQUEST, name)
	if not may_ask():
		frappe.throw(_("Sales, buying or stock staff ask for the goods of an order."), frappe.PermissionError)
	if not _is_our_move(move) or not moves.still_open([name]).get(name):
		frappe.throw(
			_("Nothing is left to bring with Material Request {0}. Open the order again.").format(name),
			title=_("Nothing was changed"),
		)
	_take_back(move)
	for sales_order in {row.sales_order for row in move.items}:
		frappe.get_doc(SALES_ORDER, sales_order).add_comment(
			"Comment", _("Not brought: Material Request {0} is taken back.").format(name)
		)
	return {"kept": False, "said": _("Nothing is brought any more. An order that still waits asks again.")}


def _is_our_move(move):
	return (
		move.docstatus == 1
		and move.owner == STORE_APP
		and move.material_request_type == moves.TRANSFER
		and all(row.sales_order for row in move.items)
	)


def _take_back(move):
	"""Cancelled, so that ERPNext no longer counts its pieces against the Sales Order. One of which some were
	brought is stopped instead."""
	if any(flt(row.ordered_qty) > TINY for row in move.items):
		return customer_requests._as_the_store_app(lambda: move.update_status("Stopped"))
	return customer_requests._as_the_store_app(move.cancel)


def instead(names):
	"""The press for goods that cannot be brought, on an order and on ERPNext's forms of the move."""
	if len(names) != 1 or not may_ask() or not _is_our_move(frappe.get_doc(REQUEST, names[0])):
		return []
	return [
		{
			"kind": "call",
			"method": HERE + "not_brought",
			"args": {"name": names[0]},
			"label": _("They cannot be brought"),
			"does": _("Takes the move back. The order then asks for its goods in another way."),
		}
	]


def leave_them(name):
	return {
		"kind": "call",
		"method": HERE + "not_brought",
		"args": {"name": name},
		"label": _("Stop the move"),
		"does": _("Nothing is moved. The goods stay free to sell where they stand."),
	}


def _collecting_draft(company):
	"""The company's draft that collects what orders lack: the oldest of the store app's own, all of whose
	rows name a Sales Order."""
	found = frappe.db.sql(
		"""select mr.name from `tabMaterial Request` mr
		where mr.docstatus = 0 and mr.material_request_type = 'Purchase' and mr.company = %s and mr.owner = %s
		and exists (select 1 from `tabMaterial Request Item` line where line.parent = mr.name)
		and not exists (select 1 from `tabMaterial Request Item` line
			where line.parent = mr.name and ifnull(line.sales_order, '') = '')
		order by mr.creation asc, mr.name asc limit 1""",
		(company, STORE_APP),
	)
	if not found:
		return None
	request = frappe.get_doc(REQUEST, found[0][0])
	# ERPNext saves no draft that names a cancelled or closed Sales Order.
	_without(request, _gone(request))
	return request


def _put_on(request, doc, row, source=None):
	"""The pieces of one line, on a row for each row of the Sales Order they are for. ``source``: the store
	they are brought from."""
	about = frappe.db.get_value(
		"Item",
		row.item,
		["item_name", "description", "stock_uom", "item_group", "brand", "lead_time_days"],
		as_dict=True,
	)
	left = row.ask
	theirs = [line for line in doc.items if line.item_code == row.item and line.warehouse == row.warehouse]
	for line in theirs:
		pieces = left if line is theirs[-1] else min(left, flt(line.stock_qty))
		left -= pieces
		if pieces <= TINY:
			continue
		day = max(
			getdate(line.delivery_date or doc.delivery_date or nowdate()),
			getdate(add_days(nowdate(), 0 if source else cint(about.lead_time_days))),
		)
		request.append(
			"items",
			{
				"item_code": row.item,
				"item_name": about.item_name,
				"description": about.description or about.item_name,
				"item_group": about.item_group,
				"brand": about.brand,
				"qty": pieces,
				"uom": about.stock_uom,
				"stock_uom": about.stock_uom,
				"conversion_factor": 1,
				"warehouse": row.warehouse,
				**({"from_warehouse": source} if source else {}),
				"schedule_date": day,
				"sales_order": doc.name,
				"sales_order_item": line.name,
			},
		)


# An order that is taken back
# ---------------------------


def on_sales_order_cancel(doc, method=None):
	"""Its goods go off the store app's drafts, and a move for it is taken back, before ERPNext looks for what
	still names the order. A Material Request that was passed to buying stands: ERPNext cancels no Sales Order
	that one names, and it is closed instead (guided/withdrawn.py)."""
	let_go(doc.name)


def let_go(sales_order):
	"""Take the goods of an order that needs none off the store app's draft Material Requests, and take back
	what was to be brought for it."""
	for name in frappe.db.sql(
		"""select distinct mr.name from `tabMaterial Request Item` line
		join `tabMaterial Request` mr on mr.name = line.parent
		where line.sales_order = %s and mr.docstatus = 1 and mr.owner = %s and mr.status != 'Stopped'
		and mr.material_request_type = 'Material Transfer' and line.stock_qty > line.ordered_qty""",
		(sales_order, STORE_APP),
		pluck=True,
	):
		_take_back(frappe.get_doc(REQUEST, name))
	for name in frappe.db.sql(
		"""select distinct mr.name from `tabMaterial Request Item` line
		join `tabMaterial Request` mr on mr.name = line.parent
		where line.sales_order = %s and mr.docstatus = 0 and mr.owner = %s""",
		(sales_order, STORE_APP),
		pluck=True,
	):
		request = frappe.get_doc(REQUEST, name)
		_without(request, {sales_order})
		_kept(request)


def is_with_buying(sales_order):
	"""Whether a submitted Material Request or Purchase Order names this Sales Order: ERPNext then cancels it
	no more. A move of which nothing was brought yet is taken back with the order (``let_go``)."""
	return bool(
		frappe.db.exists(ORDER + " Item", {"sales_order": sales_order, "docstatus": 1})
		or frappe.db.sql(
			"""select 1 from `tabMaterial Request Item` line join `tabMaterial Request` mr on mr.name = line.parent
			where line.sales_order = %s and mr.docstatus = 1 and not (mr.owner = %s
				and mr.material_request_type = 'Material Transfer' and mr.status = 'Pending') limit 1""",
			(sales_order, STORE_APP),
		)
	)


@frappe.whitelist(methods=["POST"])
def take_off(name):
	"""Take the goods of cancelled and closed Sales Orders off a draft Material Request."""
	request = frappe.get_doc(REQUEST, name)
	request.check_permission("write")
	gone = _gone(request) if request.docstatus == 0 else set()
	if not gone:
		frappe.throw(_("Every order on it still waits. Nothing was changed."), title=_("Nothing to take off"))
	_without(request, gone)
	return {"kept": _kept(request)}


def _gone(request):
	return taken_back({row.sales_order for row in request.items if row.get("sales_order")})


def taken_back(sales_orders):
	"""Those of these Sales Orders that need nothing any more: cancelled, closed, or taken back at the shop
	while the Sales Order still stands here."""
	from cetech_commerce_bridge.simple import withdrawn_at_the_shop

	if not sales_orders:
		return set()
	rows = frappe.db.sql(
		"""select so.name, so.docstatus, so.status, bo.store_status from `tabSales Order` so
		left join `tabBridge Store Order` bo on bo.sales_order = so.name where so.name in %s""",
		(tuple(sales_orders),),
		as_dict=True,
	)
	return {
		row.name for row in rows if row.docstatus == 2 or row.status == "Closed" or withdrawn_at_the_shop(row)
	}


def _without(request, sales_orders):
	if sales_orders:
		request.set("items", [row for row in request.items if row.get("sales_order") not in sales_orders])


def _kept(request):
	"""Save what is left of a draft, or delete it where nothing is. Returns whether it stands."""
	if request.items:
		customer_requests._as_the_store_app(request.save)
		return True
	customer_requests._as_the_store_app(lambda: frappe.delete_doc(REQUEST, request.name))
	return False


# On ERPNext's own forms, and in the lists
# ----------------------------------------


def behind(chain, items):
	"""The Sales Orders that the goods on a form are for, by the Material Requests they come from
	(``requests._chain``), the oldest first: ``{sales_order, order, number, shop, pieces: {item: count},
	gone}``. ``gone``: cancelled or closed, or taken back at the shop while its Sales Order still stands.
	One that has all its goods is not named any more."""
	if not chain or not items:
		return []
	rows = frappe.db.sql(
		"""select line.sales_order, line.item_code, sum(line.stock_qty) as pieces, so.docstatus, so.status,
			so.per_delivered
		from `tabMaterial Request Item` line join `tabSales Order` so on so.name = line.sales_order
		where line.parent in %s and line.item_code in %s
		group by line.sales_order, line.item_code, so.docstatus, so.status, so.per_delivered
		order by min(so.creation) asc, line.item_code asc""",
		(tuple(chain), tuple(items)),
		as_dict=True,
	)
	names = [row.sales_order for row in rows]
	stores, back = _stores(names), taken_back(names)
	found = {}
	for row in rows:
		gone = row.docstatus == 2 or row.status == "Closed"
		if not gone and flt(row.per_delivered) >= 100:
			continue
		store = stores.get(row.sales_order) or frappe._dict()
		order = found.setdefault(
			row.sales_order,
			frappe._dict(
				sales_order=row.sales_order,
				order=store.name,
				number=store.order_number,
				shop=store.store_name or store.external_instance,
				gone=row.sales_order in back,
				pieces={},
			),
		)
		order.pieces[row.item_code] = flt(row.pieces)
	return list(found.values())


def _stores(sales_orders):
	if not sales_orders:
		return {}
	return {
		row.sales_order: row
		for row in frappe.get_all(
			STORE_ORDER,
			filters={"sales_order": ("in", list(set(sales_orders)))},
			fields=["name", "order_number", "store_name", "external_instance", "sales_order"],
		)
	}


def _number_of(sales_order):
	return frappe.db.get_value(STORE_ORDER, {"sales_order": sales_order}, "order_number")


def called(order):
	"""An order in the words of the shop, or of ERPNext where no shop stands behind it."""
	if order.number:
		return _("Order {0}").format(order.number)
	return _("Sales Order {0}").format(order.sales_order)


def about(orders, name_of):
	"""Which orders the goods on a form are for, in a sentence or two. ``name_of``: an Item's name."""
	from cetech_commerce_bridge.guided import requests as guided

	def goods(order):
		return _several([guided._times(count, name_of(item)) for item, count in order.pieces.items()])

	said = [
		_("{0} waits for {1}.").format(called(order), goods(order)) for order in orders if not order.gone
	][:MOST_NAMED]
	left = sum(not order.gone for order in orders) - len(said)
	if left > 0:
		said.append(in_words(left, _("One more order waits too."), _("{0} more orders wait too.")))
	said += [
		_("{0} was taken back and needs its {1} no more.").format(called(order), goods(order))
		for order in orders
		if order.gone
	][:MOST_NAMED]
	return " ".join(said) or None


def entries(orders, most):
	"""The orders behind a form as links: to their own pages for whoever may open them there, else to their
	Sales Order."""
	reads, sells = frappe.has_permission(STORE_ORDER, "read"), frappe.has_permission(SALES_ORDER, "read")
	there = _have_their_goods(orders)
	return [
		{
			"name": order.sales_order,
			"back": _("Return to order {0}").format(order.number),
			"title": " · ".join(filter(None, (called(order), order.shop))),
			"status": _("Taken back")
			if order.gone
			else (_("Its goods are there") if order.sales_order in there else _("Waits for its goods")),
			"go": "order/" + order.order if order.order and reads else None,
			"form": order.sales_order if sells and not (order.order and reads) else None,
		}
		for order in orders[:most]
	]


def _have_their_goods(orders):
	from cetech_commerce_bridge.guided import shelf

	names = [order.sales_order for order in orders if not order.gone]
	return set(names) - set(shelf.short(names))


def to_pack(orders):
	"""Once goods came: the presses that lead to the orders which have all of theirs now, for whoever packs
	them, and that in a sentence. ``([], None)`` where there is none."""
	if not orders or not frappe.has_permission("Delivery Note", "create"):
		return [], None
	there = _have_their_goods(orders)
	ready = [order for order in orders if order.sales_order in there]
	presses = [
		{
			"kind": "open",
			"doctype": SALES_ORDER,
			"name": order.sales_order,
			"label": _("Go on to order {0}").format(order.number)
			if order.number
			else _("Go on to Sales Order {0}").format(order.sales_order),
			"does": _("Opens its Sales Order, which says how it is packed."),
		}
		for order in ready[:MOST_NAMED]
	]
	if not presses:
		return [], None
	return presses, in_words(
		len(ready),
		_("{0} has all its goods now and can be packed.").format(called(ready[0])),
		_("{0} orders have all their goods now and can be packed."),
	)


def mark(doctype, name):
	"""For a buyer's or storekeeper's list: that orders wait for the goods on this record, or None."""
	field = {REQUEST: "asked.parent", ORDER: "line.parent"}.get(doctype)
	if not field:
		return None
	joined = (
		"join `tabPurchase Order Item` line on line.material_request_item = asked.name"
		if doctype == ORDER
		else ""
	)
	found = frappe.db.sql(
		f"""select distinct so.name from `tabMaterial Request Item` asked {joined}
		join `tabSales Order` so on so.name = asked.sales_order
		where {field} = %s and so.docstatus = 1 and so.status != 'Closed' and so.per_delivered < 100""",
		(name,),
		pluck=True,
	)
	waiting = len(set(found) - taken_back(found))
	return in_words(waiting, _("An order waits for this"), _("{0} orders wait for this")) if waiting else None


def all_taken_back(name):
	"""Whether a Material Request asks only for goods of orders, and every one of them was taken back since."""
	names = frappe.get_all("Material Request Item", {"parent": name}, pluck="sales_order", distinct=True)
	return bool(names) and all(names) and set(names) == taken_back(names)


def nobody_waits(name):
	"""Whether a submitted Material Request asks only for goods of orders that were all taken back since, and
	of no other order or customer's request that counts on what it still brings."""
	if not all_taken_back(name):
		return False
	rows = frappe.db.sql(
		"""select line.item_code, mr.company, sum(greatest(line.stock_qty - line.ordered_qty, 0)) as open
		from `tabMaterial Request Item` line join `tabMaterial Request` mr on mr.name = line.parent
		where line.parent = %s group by line.item_code, mr.company""",
		(name,),
		as_dict=True,
	)
	return all(
		_waits_beyond_what_comes(row.item_code, row.company) + flt(row.open) <= TINY
		for row in rows
		if flt(row.open) > TINY
	)


def for_rows(short):
	"""For the list of orders to pack: ``{sales order: words}`` of those whose missing goods were all asked for
	in their own name (``short``: what ``shelf.short`` found). One look for the whole list."""
	from cetech_commerce_bridge.guided import requests as guided

	own, said = _own(list(short)), {}
	for name, lines in short.items():
		rows = [own.get((name, line.item)) for line in lines]
		if not all(
			row and row.open + TINY >= line.needs - line.holds for row, line in zip(rows, lines, strict=True)
		):
			continue
		goods = _several(list(dict.fromkeys(line.title for line in lines)))
		days = [row.day for row in rows]
		if all(row.moving + TINY >= row.open for row in rows):
			said[name] = _("to be brought from another store: {0}").format(goods)
		elif all(days):
			said[name] = _("on order, expected {0}: {1}").format(guided._date(max(days)), goods)
		else:
			said[name] = _("asked for: {0}").format(goods)
	return said


def _several(words):
	return ", ".join([*words[:MOST_NAMED], _("and more")] if len(words) > MOST_NAMED else words)
