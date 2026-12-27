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
- An order that is cancelled takes its goods off a draft. ERPNext refuses to save a draft that names a closed
  Sales Order; the form says which one, with one press that takes its goods off.

Nothing is stored here, and no right is new: whoever may write down what a customer asks for may ask.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

from cetech_commerce_bridge import customer_requests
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
	first of them."""
	names = tuple({name for name in sales_orders if name})
	if not names:
		return {}
	found = {}
	for row in frappe.db.sql(
		"""select line.sales_order, line.item_code, mr.name, mr.docstatus, mr.status,
			sum(line.stock_qty) as pieces, sum(greatest(line.stock_qty - line.ordered_qty, 0)) as open
		from `tabMaterial Request Item` line join `tabMaterial Request` mr on mr.name = line.parent
		where line.sales_order in %s and mr.docstatus < 2 and mr.material_request_type = 'Purchase'
		group by line.sales_order, line.item_code, mr.name, mr.docstatus, mr.status
		order by mr.creation asc, mr.name asc""",
		(names,),
		as_dict=True,
	):
		own = found.setdefault((row.sales_order, row.item_code), _nothing_asked())
		pieces = 0 if row.status == "Stopped" else flt(row.open)
		own["asked" if row.docstatus else "drafts"] += flt(row.pieces)
		own.open += pieces
		if pieces > TINY or not own.brings:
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
	return frappe._dict(request=None, brings=False, open=0, asked=0, drafts=0, came=0, day=None)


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
			wanted = min(line.needs - item.coming, item.missing)
			row.ask = max(min(wanted, item.allowed), 0) if wanted > TINY else 0
			row.refused = wanted > TINY >= row.ask
			item.missing -= row.ask
			item.allowed -= row.ask
		item.coming = max(item.coming - short, 0)
		found.append(row)
	return found


def _ordered_by_the_customer(sales_order, item):
	found = frappe.db.sql(
		"""select sum(stock_qty) from `tabSales Order Item`
		where parent = %s and item_code = %s and docstatus = 1""",
		(sales_order, item),
	)
	return flt(found[0][0]) if found else 0


# The order's own page
# --------------------


def button(sales_order, rows):
	"""The press for the goods nobody has asked for yet, or None."""
	from cetech_commerce_bridge.guided import requests as guided

	open_ones = [row for row in rows if row.ask > TINY]
	if not open_ones or not may_ask():
		return None
	goods = _several([guided._times(row.ask, row.title) for row in open_ones])
	more = _more_than_short(open_ones)
	return {
		"action": "post",
		"label": _("They are not there: ask for them"),
		"does": _(
			"It puts what is missing on the buyer's list. Nothing is ordered yet, and this order waits for its goods."
		),
		"method": HERE + "ask",
		"args": {"sales_order": sales_order},
		"ask": None,
		"confirm": " ".join(
			filter(
				None,
				(
					_("Did you look on the shelf? Then ask for {0}.").format(goods),
					more,
					_("A buyer checks it before anything is ordered."),
				),
			)
		),
	}


def _more_than_short(rows):
	"""Why more is asked for than the shelf lacks at this moment."""
	if all(row.ask <= row.short + TINY for row in rows):
		return None
	return _("What stands on the shelf is held for other orders too.")


def stands(row, company, memo):
	"""How far the goods of one line are: ``(sentence, task)``, the task being the one of
	``requests.bought``, or None where ERPNext names no record that brings them."""
	from cetech_commerce_bridge.guided import requests as guided

	doc = frappe._dict(
		item=row.item,
		company=company,
		warehouse=row.warehouse,
		stock_qty=row.short,
		material_request=row.own.request,
		status=customer_requests.ON_REQUEST,
	)
	# Without a count: more may be asked for than the shelf lacks at this moment (``_more_than_short``).
	goods = row.title
	found = guided._buying(doc, memo)
	if found["stage"] == "nothing_coming" and not guided._to_check(doc, found["stage"], memo):
		if row.refused:
			return _(
				"{0}: Material Request {1} asked for this and nothing more comes with it. A buyer opens it again or tells why."
			).format(goods, row.own.request), None
		return _("{0}: asked for or on order already.").format(goods), None
	task = guided.bought(doc, memo)
	record = (task.get("record") or {}).get("name")
	said = {
		"request_draft": _("{0}: on Material Request {1}, which a buyer checks first."),
		"prices": _("{0}: suppliers are asked for their prices."),
		"to_order": _("{0}: on Material Request {1}, still to be ordered."),
		"to_move": _("{0}: to be brought with Material Request {1}."),
		"order_draft": _("{0}: on the draft Purchase Order {1}, not placed yet."),
		"to_receive": _("{0}: on order with Purchase Order {1}."),
		"receipt_draft": _("{0}: being counted now on Purchase Receipt {1}."),
		"to_shelf": _("{0}: here, and to be checked before they go on the shelf."),
		"damaged": _("{0}: came damaged or wrong. A buyer settles it with the supplier."),
	}[task["key"]].format(goods, record)
	if task["key"] == "to_receive":
		said = " ".join(filter(None, (said, guided._expected_words(task.get("expected")))))
	return said, task


def say_so(card, sales_order, rows, counting=None):
	"""The card of an order all of whose missing goods are asked for: it waits, and says for what. The next
	press of the buying stands on it for the person whose turn that is. False where something is still to be
	asked for: then ``shelf.say_so`` goes on."""
	if any(row.ask > TINY for row in rows):
		return False
	memo = {}
	told = [stands(row, sales_order.company, memo) for row in rows]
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
	when_they_come = _pressed(later["action"]) if later and not mine else None
	others = [
		dict(button, minor=1) for button in (when_they_come, counting, *(card.get("buttons") or [])) if button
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
		"action": action["kind"],
		"label": action["label"],
		"does": action.get("does"),
		"ask": None,
		**{key: action[key] for key in ("doctype", "name", "method") if key in action},
	}


# What the press does
# -------------------


@frappe.whitelist(methods=["POST"])
def ask(sales_order):
	"""Put what this order lacks, and nobody has asked for, on the company's draft Material Request for
	orders. The draft is the store app's own, as for a customer's request (``_as_the_store_app``): a buyer
	checks it and submits it with their own rights."""
	from cetech_commerce_bridge.guided import requests as guided
	from cetech_commerce_bridge.guided import shelf

	doc = frappe.get_doc(SALES_ORDER, sales_order)
	doc.check_permission("read")
	if not may_ask():
		frappe.throw(_("Sales, buying or stock staff ask for the goods of an order."), frappe.PermissionError)
	# One at a time for a company, so that the same goods are not asked for twice and orders share a draft.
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
	goods = ", ".join(guided._times(row.ask, row.title) for row in rows)
	number = _number_of(doc.name)
	request.add_comment(
		"Comment",
		_("Order {0}: {1} asked for.").format(number, goods)
		if number
		else _("Sales Order {0}: {1} asked for.").format(doc.name, goods),
	)
	doc.add_comment(
		"Comment", _("{0} not in the store: asked for on Material Request {1}.").format(goods, request.name)
	)
	return {"made": request.name, "said": _("{0}: on the buyer's list now.").format(goods)}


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


def _put_on(request, doc, row):
	"""The pieces of one line, on a row for each row of the Sales Order they are for."""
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
			getdate(add_days(nowdate(), cint(about.lead_time_days))),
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
				"schedule_date": day,
				"sales_order": doc.name,
				"sales_order_item": line.name,
			},
		)


# An order that is taken back
# ---------------------------


def on_sales_order_cancel(doc, method=None):
	"""Its goods go off the store app's drafts. A Material Request that was passed to buying stands: ERPNext
	cancels no Sales Order that one names, and it is closed instead (guided/withdrawn.py)."""
	let_go(doc.name)


def let_go(sales_order):
	"""Take the goods of an order that needs none off the store app's draft Material Requests."""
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
	no more."""
	return any(
		frappe.db.exists(doctype + " Item", {"sales_order": sales_order, "docstatus": 1})
		for doctype in (REQUEST, ORDER)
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
	"""The Sales Orders on a Material Request that need nothing any more."""
	names = {row.sales_order for row in request.items if row.get("sales_order")}
	if not names:
		return set()
	return set(
		frappe.db.sql(
			"select name from `tabSales Order` where name in %s and (docstatus = 2 or status = 'Closed')",
			(tuple(names),),
			pluck=True,
		)
	)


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
	gone}``. ``gone``: cancelled or closed. One that has all its goods is not named any more."""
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
	stores = _stores([row.sales_order for row in rows])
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
				gone=gone,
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
		f"""select count(distinct so.name) from `tabMaterial Request Item` asked {joined}
		join `tabSales Order` so on so.name = asked.sales_order
		where {field} = %s and so.docstatus = 1 and so.status != 'Closed' and so.per_delivered < 100""",
		(name,),
	)
	waiting = cint(found[0][0]) if found else 0
	return in_words(waiting, _("An order waits for this"), _("{0} orders wait for this")) if waiting else None


def nobody_waits(name):
	"""Whether a submitted Material Request asks only for goods of orders that were all taken back since, and
	of no other order or customer's request that counts on what it still brings."""
	rows = frappe.db.sql(
		"""select line.item_code, mr.company, sum(greatest(line.stock_qty - line.ordered_qty, 0)) as open,
			sum(so.name is null or (so.docstatus = 1 and so.status != 'Closed')) as still
		from `tabMaterial Request Item` line join `tabMaterial Request` mr on mr.name = line.parent
		left join `tabSales Order` so on so.name = line.sales_order
		where line.parent = %s group by line.item_code, mr.company""",
		(name,),
		as_dict=True,
	)
	if not rows or any(cint(row.still) for row in rows):
		return False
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
		said[name] = (
			_("on order, expected {0}: {1}").format(guided._date(max(days)), goods)
			if all(days)
			else _("asked for: {0}").format(goods)
		)
	return said


def _several(words):
	return ", ".join([*words[:MOST_NAMED], _("and more")] if len(words) > MOST_NAMED else words)
