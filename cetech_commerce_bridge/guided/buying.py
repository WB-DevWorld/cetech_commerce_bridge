# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Each person's own buying and receiving on Orders and Shops.

guided/requests.py leads the work that a customer's request stands behind. Most goods are bought
without one: a shelf runs low, a supplier brings a standing order. A storekeeper, a buyer and a head
of buying find that work here, in the same rows on the same first page, with what customers wait
for marked and first:

- **Goods to receive**: draft Purchase Receipts to finish, and submitted Purchase Orders with goods
  still to come.
- **Goods to check and put on the shelf**: what came into a checking area and can be sold by nobody
  until it is moved (guided/checking.py).
- **Goods to bring from another shop or store**: submitted Material Requests that ask for goods to be
  moved, for a customer or by ERPNext's own reorder (guided/bring.py).
- **Goods that are late**: submitted Purchase Orders whose goods should have come before today, for
  whoever buys to ask the supplier (guided/late.py).
- **Goods that came damaged or wrong**: what was turned down and still stands here, for whoever buys
  to settle with the supplier (guided/damaged.py).
- **Purchase Orders that wait for your approval**: drafts above the amount of an ERPNext
  Authorization Rule that names this person as the one who approves.
- **Material Requests to check**: draft purchase requests.
- **Suppliers' prices**: Requests for Quotation to send, prices to write down as they come, and answers
  to compare before the order (guided/prices.py).
- **Material Requests to order**: submitted purchase requests that no Purchase Order holds all of and
  whose prices nobody is asking for.
- **Purchase Orders to finish**: drafts.
- **Suppliers' bills to write down** and **Suppliers' bills to pay**: the part of accounts, from the
  delivery that no bill holds yet to the payment (guided/bills.py).

Every list is read with ERPNext's own rights (``frappe.get_list``) from ERPNext's own records and
statuses, and whose turn a task is comes from ``guided.requests.TURNS``. Nothing is stored and
nothing is changed by looking. A list shows its first rows, says how many more there are, and
leads to ERPNext's own list under the same filter.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from cetech_commerce_bridge.guided import bills, bring, checking, damaged, for_orders, late, prices
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.guided.late import TO_RECEIVE
from cetech_commerce_bridge.guided.requests import BILL, MATERIAL_REQUEST, ORDER, PAYMENT, RECEIPT
from cetech_commerce_bridge.one_page import once_a_page, one_page

RULE = "Authorization Rule"
# ERPNext's own statuses of a submitted Material Request that no Purchase Order holds all of.
TO_ORDER = ("Pending", "Partially Ordered")
MOST_NAMED = 3

GROUPS = {
	"receive": "Goods to receive",
	"shelf": "Goods to check and put on the shelf",
	"bring": "Goods to bring from another shop or store",
	"late": "Goods that are late",
	"damaged": "Goods that came damaged or wrong",
	"approve": "Purchase Orders that wait for your approval",
	"check": "Material Requests to check",
	"prices": "Suppliers' prices to ask for and compare",
	"order": "Material Requests to order",
	"finish": "Purchase Orders to finish",
	"bills": "Suppliers' bills to write down",
	"pay": "Suppliers' bills to pay",
}
# The lists of guided/requests.py whose rows are shown here, so that nothing stands on the page twice.
TAKES = ("receive", "shelf", "bring", "damaged", "order", "pass_on")
# The groups that hold rows of theirs, for which the customers' requests are looked through.
TAKES_FROM = ("receive", "shelf", "bring", "damaged", "check", "prices", "order", "finish")


def home(queues=None):
	"""The groups of buying and receiving that are this person's turn, each with its first rows.

	``queues``: what ``guided.requests._queues()`` found for this person, whose rows for goods to
	receive, to order and to check are put first and marked. A group is ``{key, title, count,
	rows, more, lists}``; ``lists`` are ERPNext's own lists with the same filter, for the rest."""
	groups = (find() for find in _groups(queues or {}).values())
	return [_shown(group) for group in groups if group and group["entries"]]


def _groups(queues):
	"""``{key: how it is found}``, so that one list can be asked for alone. Each gives ``{key, entries,
	makers, lists}`` or None: every piece of work in it, none of them written out yet."""
	ordering = queues.get("order") or []

	def of(*doctypes):
		return [row for row in ordering if _of(row) in doctypes]

	return {
		"receive": lambda: _receive(queues.get("receive") or []),
		"shelf": lambda: _shelf(queues.get("shelf") or []),
		"bring": lambda: _bring(queues.get("bring") or []),
		"late": _late,
		"damaged": lambda: _damaged(queues.get("damaged") or []),
		"approve": lambda: _approve(_draft_orders()),
		"check": lambda: _check(queues.get("pass_on") or []),
		"prices": lambda: _prices(of(prices.RFQ, prices.ANSWER)),
		"order": lambda: _to_order(of(MATERIAL_REQUEST)),
		"finish": lambda: _finish(of(ORDER), _draft_orders()),
		"bills": _bills,
		"pay": _pay,
	}


@frappe.whitelist()
@one_page()
def next_in(group, record, following=None, made=0):
	"""The next piece of work in the list somebody works through, once ``record`` has left that list:
	``{title, left, next}``, ``left`` being how many others wait there and ``next`` a row, or None when
	nothing does. None while the record is still in it: then it is the work.

	``made``: the person has just submitted a document made from the record. A supplier brings a part, and
	the rest of that order goes on waiting: its own row is not the next thing to do then. ``following``:
	the records that stood after it on the person's screen, so that they go on from where they were. When
	none of those waits any more, the list's first one is next."""
	if group not in GROUPS:
		return None
	asked_for = group in TAKES_FROM and guided._may(guided.REQUEST, "read")
	found = _groups(guided._queues() if asked_for else {})[group]() or {"entries": []}
	waiting = {_record_of(kind, what): (kind, what) for kind, what in found["entries"]}
	still = waiting.pop(record, None)
	if still and not (cint(made) and waiting):
		return None
	name = next((name for name in frappe.parse_json(following) or [] if name in waiting), None)
	name = name or next(iter(waiting), None)
	return {
		"title": _(GROUPS[group]),
		"left": len(waiting),
		"next": _written(found, *waiting[name]) if name else None,
	}


def approval(company, total):
	"""Who approves a Purchase Order of this total, by ERPNext's Authorization Rules on its Grand
	Total: ``{"mine", "who"}``, or None when no rule's amount is passed. The rules are read as
	ERPNext reads them: those for this person first, then those for a role they hold, then those
	for everybody, and of these the one with the highest amount."""
	rules = [
		rule
		for rule in frappe.get_all(
			RULE,
			filters={"transaction": ORDER, "based_on": "Grand Total", "docstatus": ("<", 2)},
			fields=["value", "company", "system_user", "system_role", "approving_user", "approving_role"],
		)
		if (not rule.company or rule.company == company) and flt(rule.value) < flt(total)
	]
	roles = set(frappe.get_roles())
	me = frappe.session.user
	tiers = (
		[rule for rule in rules if rule.system_user == me],
		[rule for rule in rules if rule.system_role and rule.system_role in roles],
		[rule for rule in rules if not rule.system_user and not rule.system_role],
	)
	found = next((tier for tier in tiers if tier), None)
	if not found:
		return None
	top = max(flt(rule.value) for rule in found)
	approvers = [rule for rule in found if flt(rule.value) == top]
	who = []
	for rule in approvers:
		if rule.approving_user:
			who.append(frappe.db.get_value("User", rule.approving_user, "full_name") or rule.approving_user)
		elif rule.approving_role:
			who.append(_("someone with the {0} role").format(_(rule.approving_role)))
	return {
		"mine": any(
			rule.approving_user == me or (rule.approving_role and rule.approving_role in roles)
			for rule in approvers
		),
		"who": _(" or ").join(dict.fromkeys(who)) or _("the person its approval rule names"),
	}


# The groups
# ----------


def _receive(customers):
	mine = guided._my_turn("receive") or guided._my_turn("put_in")
	if not mine and not customers:
		return None
	drafts = _names(RECEIPT, _drafts_filter(RECEIPT), "creation asc") if mine else []
	orders = _names(ORDER, _to_receive_filter(), "schedule_date asc, creation asc") if mine else []
	counted = _orders_on_a_draft(orders, drafts)
	entries = [("customers", row) for row in customers]
	entries += [("draft", name) for name in drafts if name not in _named(customers, RECEIPT)]
	theirs = _named(customers, ORDER) | counted
	entries += [("order", name) for name in orders if name not in theirs]
	return _group(
		"receive",
		entries,
		{"draft": _receipt_row, "order": _order_row},
		[
			_list(
				_("All Purchase Orders with goods still to come"), ORDER, _to_receive_filter(), len(orders)
			),
			_list(_("All draft Purchase Receipts"), RECEIPT, _drafts_filter(RECEIPT), len(drafts)),
		],
	)


def _shelf(customers):
	mine = guided._my_turn("move")
	if not mine and not customers:
		return None
	receipts, rest = checking.waiting() if mine else ({}, {})
	# ERPNext's own rights say which receipts and which warehouses this person may see.
	seen = (
		_names(RECEIPT, {"name": ("in", list(receipts))}, "posting_date asc, creation asc")
		if receipts
		else []
	)
	places = [place for place in sorted(rest) if frappe.has_permission("Warehouse", doc=place)]
	begun = checking.drafts(seen)
	theirs = {row.get("about") for row in customers}
	entries = [("customers", row) for row in customers]
	entries += [("came", (name, receipts[name], begun.get(name))) for name in seen if name not in theirs]
	entries += [("rest", (place, rest[place])) for place in places if place not in theirs]
	return _group(
		"shelf",
		entries,
		{"came": _came_row, "rest": _rest_row},
		[
			_list(
				_("All Purchase Receipts with goods to check"),
				RECEIPT,
				{"name": ["in", seen]},
				len(seen),
			)
		],
	)


def _bring(customers):
	mine = guided._my_turn("move")
	if not mine and not customers:
		return None
	filters = {
		"docstatus": 1,
		"material_request_type": bring.TRANSFER,
		"status": ["in", list(bring.TO_BRING)],
	}
	names = _names(MATERIAL_REQUEST, filters, "schedule_date asc, creation asc") if mine else []
	theirs = {row.get("about") for row in customers}
	entries = [("customers", row) for row in customers]
	entries += [("bring", name) for name in names if name not in theirs]
	return _group(
		"bring",
		entries,
		{"bring": _bring_row},
		[_list(_("All Material Requests with goods to bring"), MATERIAL_REQUEST, filters, len(names))],
	)


def _late():
	"""For whoever buys: a customer may wait for them or not, the supplier is asked all the same."""
	found = late.standing() if late.may_write() else []
	names = _names(ORDER, {"name": ("in", found)}, "creation asc") if found else []
	# The longest late first, as they were found.
	names = [name for name in found if name in set(names)]
	return _group(
		"late",
		[("late", name) for name in names],
		{"late": _late_row},
		[_list(_("All Purchase Orders whose goods are late"), ORDER, {"name": ["in", names]}, len(names))],
	)


def _damaged(customers):
	mine = guided._my_turn("send_back")
	if not mine and not customers:
		return None
	found = damaged.standing() if mine else {}
	seen = _names(RECEIPT, {"name": ("in", list(found))}, "posting_date asc, creation asc") if found else []
	begun = damaged.begun(seen)
	theirs = {row.get("about") for row in customers}
	entries = [("customers", row) for row in customers]
	entries += [("damaged", (name, found[name], begun.get(name))) for name in seen if name not in theirs]
	return _group(
		"damaged",
		entries,
		{"damaged": _damaged_row},
		[_list(_("All Purchase Receipts with goods to settle"), RECEIPT, {"name": ["in", seen]}, len(seen))],
	)


def _approve(drafts):
	rows = [row for row in drafts if row.approval and row.approval["mine"]]
	return _group(
		"approve",
		[("approve", row) for row in rows],
		{"approve": _approve_row},
		[_list(_("All draft Purchase Orders"), ORDER, _drafts_filter(ORDER), len(drafts))],
	)


def _check(customers):
	mine = guided._my_turn("pass_on")
	if not mine and not customers:
		return None
	filters = {"docstatus": 0, "material_request_type": "Purchase"}
	names = _names(MATERIAL_REQUEST, filters, "creation asc") if mine else []
	theirs = _named(customers, MATERIAL_REQUEST)
	entries = [("customers", row) for row in customers]
	entries += [("check", name) for name in names if name not in theirs]
	return _group(
		"check",
		entries,
		{"check": _check_row},
		[_list(_("All draft Material Requests for buying"), MATERIAL_REQUEST, filters, len(names))],
	)


def _prices(customers):
	mine = guided._my_turn("begin_asking") or guided._my_turn("write_price")
	if not mine and not customers:
		return None
	asking = prices.standing() if mine else []
	loose = prices.loose_answers() if mine else []
	theirs = _named(customers, prices.RFQ)
	entries = [("customers", row) for row in customers]
	entries += [("asking", name) for name in asking if name not in theirs]
	entries += [("loose", name) for name in loose]
	return _group(
		"prices",
		entries,
		{"asking": _asking_row, "loose": _loose_row},
		[
			_list(
				_("All Requests for Quotation that are not finished"),
				prices.RFQ,
				{"name": ["in", asking]},
				len(asking),
			),
			_list(_("All draft Supplier Quotations"), prices.ANSWER, {"docstatus": 0}, len(loose)),
		],
	)


def _to_order(customers):
	mine = guided._my_turn("order")
	if not mine and not customers:
		return None
	filters = {"docstatus": 1, "material_request_type": "Purchase", "status": ["in", list(TO_ORDER)]}
	names = _names(MATERIAL_REQUEST, filters, "schedule_date asc, creation asc") if mine else []
	# A draft Purchase Order that holds its goods is the next thing to finish, not a second order.
	# One whose prices are being asked for stands under Suppliers' prices.
	theirs = _named(customers, MATERIAL_REQUEST) | _requests_on_a_draft(names) | set(prices.asked(names))
	entries = [("customers", row) for row in customers]
	entries += [("to_order", name) for name in names if name not in theirs]
	return _group(
		"order",
		entries,
		{"to_order": _to_order_row},
		[_list(_("All Material Requests still to order"), MATERIAL_REQUEST, filters, len(names))],
	)


def _finish(customers, drafts):
	mine = guided._my_turn("place") or guided._my_turn("order")
	if not mine and not customers:
		return None
	theirs = _named(customers, ORDER)
	entries = [("customers", row) for row in customers]
	entries += [
		("finish", row)
		for row in (drafts if mine else [])
		if row.name not in theirs and not (row.approval and row.approval["mine"])
	]
	return _group(
		"finish",
		entries,
		{"finish": _finish_row},
		[_list(_("All draft Purchase Orders"), ORDER, _drafts_filter(ORDER), len(drafts))],
	)


def _group(key, entries, makers, lists):
	return {"key": key, "entries": entries, "makers": makers, "lists": lists}


def _shown(group):
	"""A bounded group: its first rows are written out, the rest are only counted."""
	entries = group["entries"]
	rows = [_written(group, kind, what) for kind, what in entries[: guided.ROWS_ON_HOME]]
	more = len(entries) - len(rows)
	return {
		"key": group["key"],
		"title": _(GROUPS[group["key"]]),
		"count": len(entries),
		"rows": rows,
		"more": more,
		"lists": [found for found in group["lists"] if found["count"]] if more else [],
	}


def _written(group, kind, what):
	if kind == "customers":
		row = dict(what, mark=_("A customer waits for this"))
	else:
		row = group["makers"][kind](what)
	return {**row, "record": _record_of(kind, what)}


def _record_of(kind, what):
	"""Which piece of work a row is, whatever was begun for it since: the record it is about, or the
	warehouse or the customer's request where there is none."""
	if kind == "customers":
		return what.get("about") or what["go"]
	if isinstance(what, tuple):
		return what[0]
	return what if isinstance(what, str) else what["name"]


def _list(label, doctype, filters, count):
	return {"label": label, "doctype": doctype, "filters": filters, "count": count}


def _bills():
	"""For accounts: the draft bills, the deliveries that no bill holds yet, and the goods that went back
	after a bill had counted them."""
	if not guided._my_turn("bill"):
		return None
	ours = {"is_internal_supplier": 0}
	drafts_of = {"docstatus": 0, **ours}
	drafts = _names(BILL, drafts_of, "creation asc")
	came = {"docstatus": 1, "is_return": 0, "status": ["in", list(bills.NOT_BILLED)], **ours}
	receipts = bills.to_write(_names(RECEIPT, came, "posting_date asc, creation asc"))
	went = {"docstatus": 1, "is_return": 1, "per_billed": ["<", 100], **ours}
	returns = bills.to_credit(_names(RECEIPT, went, "posting_date asc, creation asc"))
	held = bills.on_a_draft(receipts)
	receipts = [name for name in receipts if name not in held]
	entries = [("draft", name) for name in drafts]
	# Money to get back is forgotten first, and it is little: it stands before the deliveries.
	entries += [("return", name) for name in returns]
	entries += [("receipt", name) for name in receipts]
	return _group(
		"bills",
		entries,
		{"draft": _draft_bill_row, "receipt": _bill_row, "return": _note_row},
		[
			_list(_("All draft bills"), BILL, drafts_of, len(drafts)),
			_list(_("All deliveries without a bill"), RECEIPT, {"name": ["in", receipts]}, len(receipts)),
			_list(_("All goods that went back"), RECEIPT, {"name": ["in", returns]}, len(returns)),
		],
	)


def _pay():
	"""For accounts: what is owed on suppliers' bills, the first that is due first, and what a supplier
	owes us for goods that went back."""
	if not guided._my_turn("pay"):
		return None
	ours = {"docstatus": 1, "is_internal_supplier": 0}
	owed = {**ours, "is_return": 0, "on_hold": 0, "outstanding_amount": [">", 0]}
	back = {**ours, "is_return": 1, "outstanding_amount": ["<", 0]}
	open_bills = _names(BILL, owed, "due_date asc, creation asc")
	owed_to_us = _names(BILL, back, "posting_date asc, creation asc")
	begun = bills.being_paid([*open_bills, *owed_to_us])
	return _group(
		"pay",
		[("bill", (name, begun.get(name))) for name in [*open_bills, *owed_to_us]],
		{"bill": _pay_row},
		[
			_list(_("All bills that are not paid"), BILL, owed, len(open_bills)),
			_list(_("All debit notes that are open"), BILL, back, len(owed_to_us)),
		],
	)


# The rows
# --------


def _receipt_row(name):
	doc = frappe.db.get_value(RECEIPT, name, ["supplier_name"], as_dict=True)
	return {
		"title": _("Check the count, then put the goods into stock"),
		"line": _line(_("Purchase Receipt {0}").format(name), doc.supplier_name, _goods(RECEIPT, name)),
		# Said on the row for a login ERPNext would refuse at the submit; the form says it again.
		"stuck": guided._not_refused("put_in", RECEIPT, name)[1],
		"action": guided._open(
			RECEIPT,
			name,
			_("Check the count"),
			_("It opens the draft. Nothing is in stock until it is submitted."),
		),
	}


def _waits(doctype, name, customers=0):
	"""The mark of a row whose goods customers or orders wait for, or nothing."""
	mark = (
		guided.in_words(customers, _("A customer waits for this"), _("{0} customers wait for this"))
		if customers
		else for_orders.mark(doctype, name)
	)
	return {"mark": mark} if mark else {}


def _order_row(name):
	doc = frappe.db.get_value(ORDER, name, ["supplier_name"], as_dict=True)
	mine, refused = guided._not_refused("receive", ORDER, name)
	if mine:
		action = guided._make(
			guided._receipt_method(name),
			ORDER,
			name,
			_("Receive the goods"),
			_(
				"Opens a new Purchase Receipt with these goods filled in. Nothing is in stock until it is submitted."
			),
		)
	else:
		action = guided._open(ORDER, name, _("Open the Purchase Order"), None)
	return {
		"title": _("Receive the goods from {0}").format(doc.supplier_name)
		if doc.supplier_name
		else _("Receive the goods"),
		"line": _line(_("Purchase Order {0}").format(name), _goods(ORDER, name, left=True)),
		**_waits(ORDER, name),
		**_by(late.day_of(name), _("Expected by {0}"), _("Expected by {0}: that day has passed.")),
		# For a login ERPNext would refuse: the row opens the order and says who receives the goods.
		"stuck": refused,
		"action": action,
	}


def _late_row(name):
	supplier = frappe.db.get_value(ORDER, name, "supplier_name")
	waiting = late.customers_behind(name)
	return {
		"title": _("Ask {0} when the goods come").format(supplier)
		if supplier
		else _("Ask the supplier when the goods come"),
		"line": _line(_("Purchase Order {0}").format(name), _goods(ORDER, name, left=True)),
		**_waits(ORDER, name, waiting),
		**_by(late.day_of(name), _("Expected by {0}"), _("Expected by {0}: that day has passed.")),
		"action": guided._open(
			ORDER, name, _("Open the Purchase Order"), _("There you write the day the supplier names now.")
		),
	}


def _came_row(what):
	name, rows, begun = what
	doc = frappe.db.get_value(RECEIPT, name, ["supplier_name", "posting_date"], as_dict=True)
	pieces = {}
	for row in rows.values():
		pieces[row.item] = pieces.get(row.item, 0) + row.pieces
	return {
		"title": _("Finish the move to the shelf")
		if begun
		else _("Check the goods, then put them on the shelf"),
		"line": _line(_("Purchase Receipt {0}").format(name), doc.supplier_name, _pieces(pieces)),
		"late": None,
		"needed": _("Came on {0}. Nobody can sell them yet.").format(guided._date(doc.posting_date)),
		"action": guided._shelf_action(name),
	}


def _bring_row(name):
	row = bring.row(name)
	return {
		**row,
		**_waits(MATERIAL_REQUEST, name),
		**_by(row.pop("day"), _("Needed by {0}"), _("Needed by {0}: that day has passed.")),
	}


def _damaged_row(what):
	name, rows, begun = what
	doc = frappe.db.get_value(RECEIPT, name, ["supplier_name", "posting_date"], as_dict=True)
	pieces = {}
	for row in rows.values():
		pieces[row.item] = pieces.get(row.item, 0) + row.pieces
	return {
		"title": _("Finish the return to {0}").format(doc.supplier_name)
		if begun
		else _("Settle with {0} what came damaged or wrong").format(doc.supplier_name),
		"line": _line(_("Purchase Receipt {0}").format(name), _pieces(pieces)),
		"late": None,
		"needed": _("Came on {0}. Not for sale.").format(guided._date(doc.posting_date)),
		"action": guided._open(
			RECEIPT,
			begun or name,
			_("Finish the return") if begun else _("Settle the damaged goods"),
			_("It opens the draft. Nothing leaves stock until it is submitted.")
			if begun
			else _("It opens the receipt, which says how. Nothing is changed by opening it."),
		),
	}


def _rest_row(what):
	place, pieces = what
	return {
		"title": _("Check the goods, then put them on the shelf"),
		"line": _line(place, _pieces(pieces)),
		"late": None,
		"needed": _("They came without a Purchase Receipt. Nobody can sell them yet."),
		"action": guided._shelf_action(None, place),
	}


def _pieces(pieces):
	memo = {}
	words = [guided._times(count, guided._item_name(item, memo)) for item, count in pieces.items()]
	return ", ".join([*words[:MOST_NAMED], _("and more")] if len(words) > MOST_NAMED else words)


def _check_row(name):
	day = frappe.db.get_value(MATERIAL_REQUEST, name, "schedule_date")
	return {
		"title": _("Check each line, then pass it to buying"),
		"line": _line(_("Material Request {0}").format(name), _goods(MATERIAL_REQUEST, name)),
		**_waits(MATERIAL_REQUEST, name),
		**_by(day, _("Needed by {0}"), _("Needed by {0}: that day has passed.")),
		"action": guided._open(
			MATERIAL_REQUEST,
			name,
			_("Check the Material Request"),
			_("It opens the draft. Nothing is ordered until a Purchase Order is placed."),
		),
	}


def _asking_row(name):
	said = prices.step(name)
	return {
		"title": said["title"],
		"line": _line(_("Request for Quotation {0}").format(name), said["goods"]),
		**_by(
			frappe.db.get_value(prices.RFQ, name, "schedule_date"),
			_("Needed by {0}"),
			_("Needed by {0}: that day has passed."),
		),
		# For a login that may write it and not send it: who does.
		"stuck": said["who"],
		"action": said["open"],
	}


def _loose_row(name):
	return {
		"title": _("Finish the price of {0}").format(
			frappe.db.get_value(prices.ANSWER, name, "supplier_name")
		),
		"line": _line(_("Supplier Quotation {0}").format(name), _goods(prices.ANSWER, name)),
		"late": None,
		"needed": None,
		"action": guided._open(
			prices.ANSWER,
			name,
			_("Check the price"),
			_("It opens the draft. Nothing is ordered by keeping a price."),
		),
	}


def _to_order_row(name):
	day = frappe.db.get_value(MATERIAL_REQUEST, name, "schedule_date")
	if for_orders.nobody_waits(name):
		return {
			"title": _("Nobody waits for these goods any more"),
			"line": _line(
				_("Material Request {0}").format(name), _goods(MATERIAL_REQUEST, name, ordered=True)
			),
			"late": None,
			"needed": None,
			"action": guided._open(
				MATERIAL_REQUEST,
				name,
				_("Open the Material Request"),
				_("There you stop it, or order the goods for the shop."),
			),
		}
	return {
		"title": _("Order these goods"),
		"line": _line(_("Material Request {0}").format(name), _goods(MATERIAL_REQUEST, name, ordered=True)),
		**_waits(MATERIAL_REQUEST, name),
		**_by(day, _("Needed by {0}"), _("Needed by {0}: that day has passed.")),
		"action": guided._make(
			guided.MAKE_ORDER,
			MATERIAL_REQUEST,
			name,
			_("Make the Purchase Order"),
			_(
				"Opens a new Purchase Order with these goods filled in. Nothing is saved until you press Save."
			),
		),
	}


def _draft_bill_row(name):
	doc = bills.facts(name)
	title = (
		_("Check what {0} takes off, then book the debit note")
		if doc.is_return
		else _("Compare it with the paper, then book the bill of {0}")
	)
	return {
		"title": title.format(doc.supplier_name),
		"line": _line(
			_("Purchase Invoice {0}").format(name),
			bills.money(doc.rounded_total or doc.grand_total, doc.currency),
		),
		"late": None,
		"needed": None,
		"action": guided._open(
			BILL, name, _("Open the draft"), _("Nothing is booked until it is submitted.")
		),
	}


def _bill_row(name):
	doc = frappe.db.get_value(RECEIPT, name, ["supplier_name", "posting_date"], as_dict=True)
	return {
		"title": _("Write down the bill of {0}").format(doc.supplier_name),
		"line": _line(_("Purchase Receipt {0}").format(name), _goods(RECEIPT, name)),
		"late": None,
		"needed": _("The goods came on {0}.").format(guided._date(doc.posting_date)),
		"action": bills.write(name),
	}


def _note_row(name):
	doc = frappe.db.get_value(RECEIPT, name, ["supplier_name", "posting_date"], as_dict=True)
	return {
		"title": _("Write the debit note for what went back to {0}").format(doc.supplier_name),
		"line": _line(_("Purchase Receipt {0}").format(name), _goods(RECEIPT, name, back=True)),
		"late": None,
		"needed": _("It went back on {0}, and a bill counts it.").format(guided._date(doc.posting_date)),
		"action": bills.write_note(name),
	}


def _pay_row(what):
	name, begun = what
	doc = bills.facts(name)
	amount = bills.money(doc.outstanding_amount, doc.currency)
	ours = flt(doc.outstanding_amount) < 0
	if begun:
		title = _("Finish the payment with {0}").format(doc.supplier_name)
	else:
		title = (_("Get back {0} from {1}") if ours else _("Pay {0} to {1}")).format(
			amount, doc.supplier_name
		)
	return {
		"title": title,
		"line": _line(
			_("Purchase Invoice {0}").format(name),
			_("supplier's number {0}").format(doc.bill_no) if doc.bill_no else None,
		),
		**(
			{"late": None, "needed": _("For goods that went back.")}
			if ours
			else _by(doc.due_date, _("Due by {0}"), _("Due by {0}: that day has passed."))
		),
		"action": guided._open(
			PAYMENT, begun, _("Finish the payment"), _("It opens the draft. Nothing is booked yet.")
		)
		if begun
		else guided._open(
			BILL, name, _("Open the bill"), _("It says what is open, and you write the payment down there.")
		),
	}


def _finish_row(row):
	waits = row.approval and not row.approval["mine"]
	return {
		"title": _("Waits for approval") if waits else _("Check it, then place the order"),
		"line": _line(_("Purchase Order {0}").format(row.name), row.supplier_name, _goods(ORDER, row.name)),
		"late": _("It is above what you may place: {0} approves it.").format(row.approval["who"])
		if waits
		else None,
		"action": guided._open(
			ORDER,
			row.name,
			_("Check the Purchase Order"),
			_("It opens the draft. Nothing is ordered until it is submitted."),
		),
	}


def _approve_row(row):
	return {
		"title": _("Check it, then approve and place the order"),
		"line": _line(
			_("Purchase Order {0}").format(row.name),
			row.supplier_name,
			_goods(ORDER, row.name),
			_("above what a buyer may place"),
		),
		"action": guided._open(
			ORDER,
			row.name,
			_("Check the Purchase Order"),
			_("It opens the draft. Nothing is ordered until it is submitted."),
		),
	}


# What is read
# ------------


def _names(doctype, filters, order_by):
	"""The names this person may read, by ERPNext's own rights. Nobody's first page reads past
	``MOST_LOOKED_AT`` of them."""
	if not guided._may(doctype, "read"):
		return []
	return frappe.get_list(
		doctype,
		filters=filters,
		pluck="name",
		order_by=order_by,
		limit_page_length=guided.MOST_LOOKED_AT,
	)


@once_a_page
def _draft_orders():
	"""The draft Purchase Orders this person may read, each with who approves it where a rule says so.
	Only read for whoever places orders or approves them."""
	if not (guided._has(guided.BUYING) and guided._may(ORDER, "read")):
		return []
	rows = frappe.get_list(
		ORDER,
		filters=_drafts_filter(ORDER),
		fields=["name", "supplier_name", "company", "base_grand_total"],
		order_by="creation asc",
		limit_page_length=guided.MOST_LOOKED_AT,
	)
	has_rules = bool(frappe.get_all(RULE, filters={"transaction": ORDER}, limit_page_length=1))
	for row in rows:
		row.approval = approval(row.company, row.base_grand_total) if has_rules else None
	return rows


def _drafts_filter(doctype):
	return {"docstatus": 0, "is_return": 0} if doctype == RECEIPT else {"docstatus": 0}


def _to_receive_filter():
	return {"docstatus": 1, "status": ["in", list(TO_RECEIVE)]}


def _orders_on_a_draft(orders, drafts):
	"""The Purchase Orders whose goods a draft Purchase Receipt already counts: the draft is the row."""
	if not orders or not drafts:
		return set()
	return set(
		frappe.get_all(
			"Purchase Receipt Item",
			filters={"parent": ("in", drafts), "parenttype": RECEIPT, "purchase_order": ("in", orders)},
			pluck="purchase_order",
		)
	)


def _requests_on_a_draft(requests):
	"""The Material Requests whose goods stand on a draft Purchase Order already."""
	if not requests:
		return set()
	return set(
		frappe.get_all(
			"Purchase Order Item",
			filters={"docstatus": 0, "parenttype": ORDER, "material_request": ("in", requests)},
			pluck="material_request",
		)
	)


def _of(row):
	return (row.get("action") or {}).get("doctype")


def _named(rows, doctype):
	"""The records of one kind that the customers' rows are about."""
	return {row["action"]["name"] for row in rows if _of(row) == doctype}


def _goods(doctype, name, left=False, ordered=False, back=False):
	"""The first goods of a record in words, in the unit of its row: for a Purchase Order what is
	still to come, for a Material Request what is still to order, for a return what went ``back``."""
	fields = ["item_code", "item_name", "qty", "uom", "stock_uom"]
	if left:
		fields.append("received_qty")
	if ordered:
		fields += ["ordered_qty", "conversion_factor"]
	rows = frappe.get_all(
		doctype + " Item",
		filters={"parent": name, "parenttype": doctype},
		fields=fields,
		order_by="idx asc",
		limit_page_length=50,
	)
	words = []
	for row in rows:
		quantity = -flt(row.qty) if back else flt(row.qty)
		if left:
			quantity -= flt(row.received_qty)
		if ordered:
			# What is ordered is kept in pieces; the row is in its own unit.
			quantity -= flt(row.ordered_qty) / (flt(row.conversion_factor) or 1)
		if quantity <= 0:
			continue
		unit = f" {row.uom}" if row.uom and row.uom != row.stock_uom else ""
		words.append(f"{guided._number(quantity)}{unit} {guided.TIMES} {row.item_name or row.item_code}")
	if len(words) > MOST_NAMED:
		words = [*words[:MOST_NAMED], _("and more")]
	return ", ".join(words)


def _by(day, soon, passed):
	if not day:
		return {"late": None, "needed": None}
	if getdate(day) < getdate(nowdate()):
		return {"late": passed.format(guided._date(day)), "needed": None}
	return {"late": None, "needed": soon.format(guided._date(day))}


def _line(*parts):
	return " · ".join(str(part) for part in parts if part)
