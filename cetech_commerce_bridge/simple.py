# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The simple pages of the store app (`store-home`): what needs this person, one order on one page,
whether a product has reached each shop, and the way to write down what a customer asked for.

It holds no rule of its own. It reads the ordinary records with the person's own rights, and the
buttons of its pages call the same functions the full pages call (woocommerce/orders.py,
woocommerce/delivery.py, sending/outbox.py), which check again who may do what.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, get_datetime

from cetech_commerce_bridge import (
	both_ways,
	collection,
	customer_details,
	customer_requests,
	delivery_setup,
	ghana_regions,
	off_sale,
	order_addresses,
	own_limits,
	refused_drafts,
	waiting_money,
)
from cetech_commerce_bridge.amounts import amount_said
from cetech_commerce_bridge.dispatch import board as dispatch_board
from cetech_commerce_bridge.guided import abroad, came_back, cash, product_shops, where_to
from cetech_commerce_bridge.guided import buying as guided_buying
from cetech_commerce_bridge.guided import market as guided_market
from cetech_commerce_bridge.guided import orders as guided_orders
from cetech_commerce_bridge.guided import requests as guided_requests
from cetech_commerce_bridge.medusa.stock import erpnext_item
from cetech_commerce_bridge.one_page import one_page
from cetech_commerce_bridge.permissions import has_app_permission
from cetech_commerce_bridge.sending import (
	CHANGE,
	HELD_EARLIER_CHANGE,
	HELD_NO_CONNECTION,
	HELD_NO_DELIVERY_SETUP,
	HELD_NO_PICK_UP,
	HELD_NO_SENDER,
	HELD_SENDING_NOT_ALLOWED,
	HELD_STORE_NOT_LIVE,
	HELD_STORE_OFF,
	HELD_WAITS_FOR,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	SENT,
	WITHDRAWN_STATUSES,
)
from cetech_commerce_bridge.sending.outbox import store_held_reason
from cetech_commerce_bridge.store_kinds import CONNECTION, MEDUSA, kind_of
from cetech_commerce_bridge.woocommerce import admin_pages, arrivals, auto_send, delivery, promise
from cetech_commerce_bridge.woocommerce.orders import (
	DEALT_WITH,
	MADE,
	NEEDS_A_PERSON,
	NOT_FOR_ERPNEXT,
	ORDER,
	READERS,
	TO_MAKE,
	WAITING,
	_line_item,
	_numbered_item,
	only_a_charge,
	sold_in,
	waits_for_its_money,
)
from cetech_commerce_bridge.wording import in_words

INSTANCE = "PIM External Instance"
SALES_ORDER = "Sales Order"
# The card of an order the shop cancelled or refunded after its Sales Order was made.
WITHDRAWN_AFTER = "withdrawn"
# An order that ERPNext could not keep when it was read (refused_drafts.py).
SET_ASIDE = "set_aside"
MODEL = "PIM Product Model"
LISTING = "PIM Listing"
SKU = "PIM SKU"
OFFER = "PIM Sellable Offer"
SURFACE = "PIM Sales Surface"
SURFACE_ROW = "Bridge Medusa Surface"
MAPPING = "PIM External Entity Mapping"
MESSAGE = "Bridge Incoming Message"
DIFFERENCE = "Bridge Difference"
STORE_PRODUCT = "Bridge Store Product"
REQUEST = customer_requests.REQUEST

# The group of orders whose money nobody at the shop has confirmed yet (waiting_money.py).
MONEY = "money"
# Orders made ready that the customer has not collected yet (collection.py, D79). They wait for the
# customer, so none of them is anybody's next piece of work.
COLLECT = "collect"
# The lists that are work: whoever has waited longest for it stands first. All orders, and the ones whose
# money somebody looks for, show the newest first.
LONGEST_WAIT_FIRST = frozenset({"payments", "stopped", "paid", "submit", "deliver", "back", "asked"})

ROWS_ON_HOME = 5
ROWS_ON_LIST = 20
# The most orders of one list. Where more wait, the ones that waited longest are in it.
MOST_LOOKED_AT = 500
OLDEST_FIRST = "date_created asc, name asc"

ROW_FIELDS = (
	"name",
	"order_number",
	"customer_name",
	"store_name",
	"external_instance",
	"intake_state",
	"store_status",
	"problem",
	"payment_problem",
	"sales_order",
	"total",
	"currency",
	"date_created",
	"date_paid",
	"payment_method",
	"de_cash_on_delivery",
	"refunded_total",
	"delivery_method",
	"de_delivery_option",
)


# The first page
# --------------


@frappe.whitelist()
@one_page()
def home():
	"""What needs this person, most urgent first. A group with nothing in it is left out."""
	_require_user()
	groups = [
		group
		for group in [*_order_groups(), *_guided_groups(), *_request_groups(), *_shop_groups()]
		if group["count"]
	]
	# Requests are looked through once: for the customers' lists and for buying and receiving.
	queues = guided_requests._queues() if frappe.has_permission(REQUEST, "read") else {}
	requests = guided_requests.home(queues)
	buying = guided_buying.home(queues)
	if requests:
		# Goods to receive, to order and to check stand among each person's own buying work, with
		# what customers wait for marked and first.
		requests["groups"] = [
			group for group in requests["groups"] if group["key"] not in guided_buying.TAKES
		]
		requests["mine"] = sum(group["count"] for group in requests["groups"])
	return {
		"first_name": frappe.db.get_value("User", frappe.session.user, "first_name") or "",
		"groups": groups,
		"shops": _shops(),
		"sees_orders": _may(ORDER),
		"sees_products": _may(MODEL),
		# Whoever may write down what a customer asked for and could not get (customer_requests.py).
		"takes_requests": bool(frappe.has_permission(REQUEST, "create")),
		# This person's part of the way before the product: requests, buying, receiving (guided/requests.py).
		"requests": requests,
		# Each person's own buying and receiving, with or without a customer behind it (guided/buying.py).
		"buying": buying,
		# What somebody brought from the market with no Material Request behind it (guided/market.py).
		"market": guided_market.start(),
		# Whose work stands first on the page, by the roles ERPNext gives the person.
		"lead": _lead(),
	}


def _lead():
	"""Which work a person's first page starts with: ``sales``, ``stock``, ``buying`` or ``accounts``.
	It only orders what the page shows; what a person may see or do is ERPNext's own rights."""
	roles = set(frappe.get_roles())
	accounts = roles & guided_requests.ACCOUNTS
	if roles & guided_requests.SELLING:
		return "sales"
	# ERPNext lets only a Stock Manager add freight and duty to a delivery, so accounts often hold that
	# role too. It does not make them a storekeeper.
	if accounts and not roles & (guided_requests.BUYING | {"Stock User"}):
		return "accounts"
	if roles & guided_requests.STOCK:
		return "stock"
	if roles & guided_requests.BUYING:
		return "buying"
	return "accounts" if accounts else "sales"


def _guided_groups():
	"""An order's part for accounts and for a storekeeper, from ERPNext's own documents
	(guided/orders.py): payments to book, orders to pack, Delivery Notes to hand over or send out."""
	return guided_orders.home_groups(_may(ORDER))


@frappe.whitelist()
@one_page()
def tasks(group):
	"""One group of ERPNext's documents with every row, on a page of its own. The first page shows the
	first ones only, and the rest were out of reach until those were done."""
	_require_user()
	found = guided_orders.whole_group(cstr(group), _may(ORDER))
	return found or {"key": cstr(group), "title": "", "note": None, "count": 0, "rows": [], "kind": "tasks"}


def _order_groups():
	if not _may(ORDER):
		return []
	decides = _decides()
	groups = [
		_orders_group(
			"payments",
			_("Check these payments"),
			{"intake_state": NEEDS_A_PERSON, "payment_problem": 1},
			mine=decides,
		),
		_orders_group(
			"stopped",
			_("Orders that need help"),
			{"intake_state": NEEDS_A_PERSON, "payment_problem": 0},
			mine=decides,
		),
		_orders_group("paid", _("Paid orders to start"), _paid_filters(), mine=decides),
		_money_group(),
	]
	if frappe.has_permission("Sales Order", "submit"):
		groups.append(_orders_group("submit", _("Sales Orders to check"), _names(_at_stage("submit"))))
		groups.append(_orders_group("back", _("Goods that came back"), _names(_at_stage("back"))))
	if frappe.has_permission("Sales Order", "submit") or frappe.has_permission("Delivery Note", "create"):
		# What a customer wants done about an order: cancel it, or take goods back (guided/after_sale.py).
		groups.append(
			_orders_group(
				"asked", guided_orders.queue_title("asked"), _names(list(guided_orders.after_sale.waiting()))
			)
		)
	if frappe.has_permission("Delivery Note", "create"):
		groups.append(_orders_group("deliver", _("Orders to deliver"), _names(_at_stage("deliver"))))
	# Orders a person made ready that the customer has not collected yet (collection.py, D79).
	groups.append(_collect_group())
	# What a Sales Manager has to do comes after what this person can do.
	return [group for group in groups if group["mine"]] + [group for group in groups if not group["mine"]]


def _orders_group(key, title, filters, mine=True):
	# The number is that of the rows behind it: the ones this person may open.
	count = own_limits.how_many(ORDER, filters)
	rows = _order_rows(filters, ROWS_ON_HOME, oldest_first=key in LONGEST_WAIT_FIRST) if count else []
	return {
		"key": key,
		"title": title,
		"count": count,
		"rows": rows,
		"mine": bool(mine),
		"note": None,
		"kind": "orders",
	}


def _money_group():
	"""Orders whose money a person still has to confirm at the shop: one line, for whoever sees orders.
	Nothing is pressed for them here, so they have no rows on the first page."""
	return {
		"key": MONEY,
		"title": _("Orders that wait for their money"),
		"note": _(
			"Mobile Money or a transfer that nobody has confirmed. Look for the money, then confirm or refuse the payment in the shop's own admin. An order paid too little by card waits here too: its page says what to do. Pack nothing yet."
		),
		"count": len(waiting_money.names(MOST_LOOKED_AT)),
		"rows": [],
		"mine": True,
		"kind": "line",
	}


def _request_groups():
	"""Customers whose goods are here and who have not been told, among the requests this person may see."""
	if not _may(REQUEST):
		return []
	filters = {"status": ("in", customer_requests.TO_TELL)}
	found = frappe.get_list(REQUEST, filters=filters, pluck="name", limit_page_length=MOST_LOOKED_AT)
	return [
		{
			"key": "tell",
			"title": _("Customers to tell"),
			"note": _("Their goods are here. Tell each one, then press Customer Told."),
			"count": len(found),
			"rows": [],
			"mine": True,
			"kind": "list",
			"list": REQUEST,
			"filters": {"status": ["in", list(customer_requests.TO_TELL)]},
		}
	]


def _shop_groups():
	"""What waits at the shops, for a PIM Manager or System Manager: one line for each kind."""
	groups = []
	for key, doctype, title, note, filters in (
		(
			"refused",
			CHANGE,
			_("Updates a shop did not take"),
			_("Read why, put it right, then send them again."),
			{"status": NEEDS_ATTENTION},
		),
		(
			"unsure",
			CHANGE,
			_("Updates that may not have arrived"),
			_("Look at the shop, then say whether each one is there."),
			{"status": NOT_CONFIRMED},
		),
		(
			"numbers",
			CHANGE,
			_("Products whose number at the shop does not agree"),
			_("The shop has them. Each one says what to check."),
			{"status": SENT, "id_problem": ("is", "set")},
		),
		(
			"messages",
			MESSAGE,
			_("Messages from a shop that could not be used"),
			_("Each one says why, and what to do."),
			{"status": NEEDS_ATTENTION},
		),
		(
			"differences",
			DIFFERENCE,
			_("Things a shop shows differently"),
			_("Another price, title or stock than was sent."),
			{"state": "Open"},
		),
		(
			"approved",
			auto_send.RECORD,
			_("Approved products that cannot go to a shop yet"),
			_("Each one says what it waits for."),
			{"state": auto_send.WAITS},
		),
		(
			"arrivals",
			arrivals.RECORD,
			_("New products at a shop that are not complete yet"),
			_("Each one says what is missing before it goes on sale by itself."),
			{"state": arrivals.WAITS},
		),
		(
			"match",
			STORE_PRODUCT,
			_("Shop products to match"),
			_("Say which of our products each one is."),
			{"match_status": ("in", ["No Match", "More Than One Possible"])},
		),
	):
		if not _may(doctype):
			continue
		groups.append(
			{
				"key": key,
				"title": title,
				"note": note,
				"count": own_limits.how_many(doctype, filters),
				"rows": [],
				"mine": True,
				"kind": "list",
				"list": doctype,
				"filters": {
					field: list(value) if isinstance(value, tuple) else value
					for field, value in filters.items()
				},
			}
		)
	if _may(CHANGE) and _may(CONNECTION):
		# New products that wait for a shop's delivery set-up, a line for each such shop.
		groups += delivery_setup.home_groups()
	return groups


def _shops():
	"""Each shop in one line: whether it answers and whether anything goes to it."""
	if not _may(CONNECTION):
		return []
	rows = []
	for row in frappe.get_all(
		CONNECTION,
		fields=["name", "external_instance", "store_name", "last_test_result"],
		order_by="store_name asc",
	):
		held = store_held_reason(row.external_instance)
		if row.last_test_result == "Refused":
			line, tone = _("The shop refused our key at the last test"), "orange"
		elif row.last_test_result == "Could Not Reach":
			line, tone = _("The shop did not answer at the last test"), "orange"
		elif held:
			line, tone = held_words(held), "gray"
		else:
			line, tone = _("Switched on: updates go to this shop"), "green"
		rows.append(
			{"name": row.name, "title": row.store_name or row.external_instance, "line": line, "tone": tone}
		)
	return rows


def held_words(reason):
	"""Why an update waits, for somebody who has never seen the send list."""
	return {
		HELD_STORE_OFF: _("Switched off: nothing goes to this shop"),
		HELD_STORE_NOT_LIVE: _("Not switched on yet: updates wait"),
		HELD_NO_CONNECTION: _("Not connected yet: updates wait"),
		HELD_SENDING_NOT_ALLOWED: _("Sending is not allowed yet: updates wait"),
		HELD_NO_SENDER: _("This kind of shop cannot be sent to yet"),
		HELD_EARLIER_CHANGE: _("Waits for an earlier update to finish"),
		HELD_WAITS_FOR: _("Waits until its main product is at the shop"),
		HELD_NO_DELIVERY_SETUP: _("Waits until a delivery set-up for this shop has been checked"),
		HELD_NO_PICK_UP: _("Waits until this shop's delivery set-up has a pick-up choice"),
	}.get(reason, reason)


# Orders
# ------


@frappe.whitelist()
@one_page()
def orders(group=None, search=None, start=0):
	"""One group of the first page, whoever has waited longest first; or all orders, or the ones whose
	number, customer or phone holds the words searched for, the newest first."""
	_require(ORDER)
	if group == COLLECT:
		return _collect_list(search, start)
	filters, or_filters = _group_filters(group), None
	search = " ".join(str(search or "").split())[:80]
	if search:
		like = ("like", f"%{search}%")
		or_filters = {"order_number": like, "customer_name": like, "customer_phone": like}
	start = max(cint(start), 0)
	# Whoever types an order's number means that order. Phone numbers hold the same digits, so without this
	# order 20 stood behind every newer order of a customer whose number begins with 020.
	exact = _order_rows({**filters, "order_number": search.lstrip("#")}, ROWS_ON_LIST) if search else []
	if exact:
		filters = [
			*(
				[field, *(value if isinstance(value, tuple) else ("=", value))]
				for field, value in filters.items()
			),
			["name", "not in", [row["name"] for row in exact]],
		]
	rows = exact if not start else []
	rows = rows + _order_rows(
		filters,
		ROWS_ON_LIST + 1 - len(rows),
		or_filters=or_filters,
		start=start and max(start - len(exact), 0),
		oldest_first=group in LONGEST_WAIT_FIRST and not search,
	)
	return {"rows": rows[:ROWS_ON_LIST], "more": len(rows) > ROWS_ON_LIST}


def _group_filters(group):
	"""Which orders a group of the first page holds; every order for any other word."""
	if group == "payments":
		return {"intake_state": NEEDS_A_PERSON, "payment_problem": 1}
	if group == "stopped":
		return {"intake_state": NEEDS_A_PERSON, "payment_problem": 0}
	if group == "paid":
		return _paid_filters()
	if group == MONEY:
		return _names(waiting_money.names(MOST_LOOKED_AT))
	if group in ("submit", "deliver", "back"):
		return _names(_at_stage(group))
	if group == "asked":
		return _names(list(guided_orders.after_sale.waiting()))
	return {}


@frappe.whitelist()
@one_page()
def next_in(group, record, following=None):
	"""The next piece of work in the list somebody works through, once ``record`` has left that list:
	``{"left": how many wait there, "next": …}``. None while it is still in it: then it is the work.

	``group``: the list's address, ``tasks/book`` or ``orders/submit``. ``following``: the records that
	stood after it on the person's screen, so that they go on from where they were. When none of those
	waits any more, the list's first one is next. A row where nothing can be finished yet (its goods or its
	money are still to come) is named only when the list holds no other."""
	_require_user()
	kind, _slash, key = cstr(group).partition("/")
	if kind == "tasks":
		found = guided_orders.whole_group(key, _may(ORDER)) or {"rows": []}
		waiting = {f"{row['doctype']}/{row['name']}": row for row in found["rows"] if row.get("doctype")}
	elif key in LONGEST_WAIT_FIRST and _may(ORDER):
		fields = ["name", "order_number"]
		rows = frappe.get_list(ORDER, _group_filters(key), fields, order_by=OLDEST_FIRST, limit=0)
		waiting = {row.name: row for row in rows}
	else:
		return None
	if record in waiting:
		return None
	rows = [row for row in frappe.parse_json(following) or [] if row in waiting] + list(waiting)
	name = next((row for row in rows if not waiting[row].get("waits")), rows[0] if rows else None)
	return {"left": len(waiting), "next": _next_row(waiting[name]) if name else None}


def _next_row(row):
	if row.get("doctype"):
		return {key: row.get(key) for key in ("title", "doctype", "name", "make")}
	return {"title": _("Order {0}").format(row.order_number), "doctype": ORDER, "name": row.name}


def _paid_filters():
	"""Orders the shop has been paid for, or is handling, that have no Sales Order yet. A payment that
	is only promised (Medusa's "authorized") is not counted: nobody has seen that money."""
	rows = frappe.get_list(
		ORDER,
		filters={"intake_state": WAITING},
		or_filters=[["store_status", "in", TO_MAKE], ["store_status", "like", "% / captured"]],
		fields=["name", "store_status", "date_paid"],
		limit=0,
	)
	# An order a WooCommerce shop holds until a person has seen its money is not paid yet.
	return _names([row.name for row in rows if _is_paid(row)])


def _names(names):
	return {"name": ("in", names or [""])}


def _at_stage(stage, whose=ORDER):
	"""The orders whose Sales Order waits to be submitted (``submit``), to be delivered (``deliver``), or
	for somebody to say whether goods that came back are sent again (``back``).

	Only the ones that wait are read, and the oldest count first. Looking through the newest orders of a
	shop for them lost the ones that had waited longest, once there were five hundred newer ones.

	``whose``: the record that decides what this person may see. A storekeeper reads no store orders and
	goes by the Sales Order. It is asked here, before the oldest are taken: another company's old orders
	would take the places of this person's own."""
	mine = own_limits.only(SALES_ORDER, "so") if whose == SALES_ORDER else own_limits.only(ORDER, "bo")
	waits = (
		"so.docstatus = 0"
		if stage == "submit"
		else """so.docstatus = 1 and so.per_delivered < 100 and coalesce(so.skip_delivery_note, 0) = 0
		and so.status not in ('On Hold', 'Closed', 'Completed')"""
	)
	made = frappe.db.sql(
		f"""select bo.name, bo.sales_order from `tabBridge Store Order` bo
		join `tabSales Order` so on so.name = bo.sales_order
		where bo.intake_state in %s and {waits}{mine}
		order by bo.date_created asc, bo.name asc limit {MOST_LOOKED_AT}""",
		((MADE, DEALT_WITH),),
		as_dict=True,
	)
	if stage == "submit":
		return [row.name for row in made]
	back = came_back.undecided({row.sales_order for row in made})
	return [row.name for row in made if (row.sales_order in back) == (stage == "back")]


def _order_rows(filters, limit, or_filters=None, start=0, oldest_first=False):
	rows = frappe.get_list(
		ORDER,
		filters=filters,
		or_filters=or_filters,
		fields=list(ROW_FIELDS),
		order_by=OLDEST_FIRST if oldest_first else "date_created desc, name desc",
		limit_start=start,
		limit_page_length=limit,
	)
	# What needs doing on each, for the person who looks (guided/orders.py).
	todo = guided_orders.todo_of([row.name for row in rows])
	return [
		{
			"name": row.name,
			"number": row.order_number,
			"customer": row.customer_name or _("No name given"),
			"shop": row.store_name or row.external_instance,
			"total": _money(row.total, row.currency) if row.currency else None,
			"placed": _day(row.date_created),
			"why": row.problem if row.intake_state == NEEDS_A_PERSON else None,
			# What was promised to the customer decides which order is looked at first.
			"way": where_to.for_a_row(row),
			"collect": cash.for_a_row(row),
			"state": _short_state(row),
			"todo": todo[row.name],
		}
		for row in rows
	]


def _short_state(row):
	if row.intake_state == NEEDS_A_PERSON:
		if row.payment_problem:
			return {"label": _("Check payment"), "tone": "orange"}
		return {"label": _("Needs help"), "tone": "orange"}
	if row.intake_state == WAITING:
		if _is_paid(row):
			return {"label": _("Ready to start"), "tone": "blue"}
		if waiting_money.waits(row):
			return {"label": _("Waits for its money"), "tone": "gray"}
		return {"label": _("Not paid yet"), "tone": "gray"}
	if row.intake_state == MADE:
		return {"label": _("Sales Order made"), "tone": "green"}
	if row.intake_state == NOT_FOR_ERPNEXT:
		return {"label": _("Cancelled"), "tone": "gray"}
	return {"label": _("Dealt with"), "tone": "gray"}


def _is_paid(order):
	"""Whether the shop has been paid for this order, or is handling it. An order a WooCommerce
	shop holds until a person has seen its money (on hold, no day paid) is not."""
	status = order.store_status
	if waits_for_its_money(status, order.date_paid):
		return False
	return status in TO_MAKE or str(status or "").endswith("/ captured")


@frappe.whitelist()
def order(name):
	"""One order on one page: where it stands, what to do now, who bought what."""
	doc = frappe.get_doc(ORDER, name)
	doc.check_permission("read")
	record = _record(doc)
	lines = _lines(doc, record)
	return {
		"name": doc.name,
		"number": doc.order_number,
		"shop": doc.store_name or doc.external_instance,
		"placed": _day(doc.date_created),
		"next": next_step(doc, lines),
		"lines": lines,
		"money": _money_lines(doc, record),
		"total": _money(doc.total, doc.currency) if doc.currency else None,
		"paid_by": doc.payment_method_title or doc.payment_method,
		"payment_reference": doc.transaction_id,
		"customer": {
			"name": doc.customer_name,
			"phone": doc.customer_phone,
			"email": doc.customer_email,
			# As the customer typed it, where ERPNext takes it for no email address.
			"email_mistyped": customer_details.email_as_typed(customer_details.typed_email(record)),
			"note": doc.customer_note,
		},
		"delivery": _delivery(doc, record),
		"papers": _papers(doc),
		"at_the_shop": admin_pages.order_page(doc),
		# Its steps, who did what, the one next action and the way back (guided/orders.py). `next`
		# above stays as it was for whoever reads it.
		"path": guided_orders.path(doc, lines),
	}


@frappe.whitelist()
@one_page()
def opened(what, args=None):
	"""What a page of Orders and Shops shows, for its address: ``{"answer": …}``. Somebody passes such an
	address on, and the other person's login may not read what it is about. The refusal is an answer then, and
	not an error: ``{"refused": True, "instead": …}``, with where this person does their part of an order. For
	an error Frappe opens a box that names a record type and a permission, and leads away from the page."""
	pages = {
		"order": order,
		"orders": orders,
		"tasks": tasks,
		"products": products,
		"request": guided_requests.request,
		"queue": guided_requests.queue,
		"runs": dispatch_board.page,
		"run": dispatch_board.run,
	}
	if what not in pages:
		frappe.throw(_("There is no such page."), frappe.DoesNotExistError)
	args = frappe.parse_json(args) or {}
	try:
		return {"answer": frappe.call(pages[what], **args)}
	except frappe.PermissionError:
		found = {"refused": True, "instead": _instead(args.get("name")) if what == "order" else None}
		if what == "order" and _may(ORDER) and own_limits.companies():
			# They sell orders too, and this one is another company's.
			found["another_company"] = True
	except frappe.DoesNotExistError:
		found = {"gone": True}
	frappe.clear_messages()
	return found


def _instead(name):
	"""The Sales Order of an order whose own page this login may not open, where ERPNext lets them read it."""
	found = frappe.db.get_value(ORDER, name, ["order_number", "sales_order"], as_dict=True)
	if not found or not found.sales_order or not frappe.db.exists("Sales Order", found.sales_order):
		return None
	if not frappe.has_permission("Sales Order", "read", doc=found.sales_order):
		return None
	return {"number": found.order_number, "sales_order": found.sales_order}


def next_step(doc, lines=(), way=None):
	"""Where the order stands, in one line, why, and the buttons for it. The first button is the usual
	one. The buttons carry the names the full page and the staff guide use. ``way``: ``collect`` or ``deliver``
	for that part of an order that goes both ways (``both_ways.py``); left out, the part that comes first."""
	state = doc.intake_state
	decides = _decides()
	step = {"tone": "blue", "title": "", "why": None, "tip": None, "buttons": [], "who": None}
	standing = _sales_order(doc)

	if state == NEEDS_A_PERSON and doc.sales_order and withdrawn_at_the_shop(doc):
		# The shop cancelled or refunded the whole order after its Sales Order was made. No payment is
		# left to accept: what there is to do is on the Sales Order, and after that the note of it.
		step.update(
			tone="orange",
			title=_("Cancelled or refunded at the shop"),
			why=doc.problem,
			case=WITHDRAWN_AFTER,
		)
		if decides:
			if standing and standing.docstatus != 2:
				step["buttons"].append(_open("Sales Order", doc.sales_order, _("Open the Sales Order")))
			step["buttons"].append(_dealt_button())
	elif doc.payment_problem and state != DEALT_WITH:
		# An order a person dealt with by hand asks for nothing more, whatever its payment still shows.
		step.update(tone="orange", title=_("Check the payment"), why=doc.problem)
		if decides:
			step["buttons"].append(
				_button("accept_payment", _("The payment is right"), ask=_("What did you check?"))
			)
			if standing and standing.docstatus != 2:
				# After a part was refunded the sentence above says to change the Sales Order first.
				step["buttons"].append(_open("Sales Order", doc.sales_order, _("Open the Sales Order")))
			if state == NEEDS_A_PERSON:
				step["buttons"].append(_dealt_button())
	elif refused_drafts.was_set_aside(doc):
		# There is nothing yet to make a draft from. What stops it stands in the shop.
		step.update(
			tone="orange",
			title=_("The shop's order could not be taken over"),
			why=doc.problem,
			case=SET_ASIDE,
		)
		if decides:
			step["buttons"] += admin_pages.order_button(doc)
			if kind_of(doc.external_instance) != MEDUSA:
				# Every order of a Medusa store is read again in each round by itself.
				again = _button("make", _("Read the order from the shop again"))
				again["does"] = _("If it is right by then, the draft Sales Order is made.")
				step["buttons"].append(again)
			step["buttons"].append(_dealt_button())
	elif state == NEEDS_A_PERSON:
		step.update(tone="orange", title=_("This order needs help"), why=doc.problem)
		unknown = [line["name"] for line in lines if not line["known"]]
		if unknown and not doc.sales_order:
			step["tip"] = _(
				"Ask a PIM Manager to match the shop's product to ours. Then press Make its draft Sales Order."
			)
		if decides:
			if not doc.sales_order:
				step["buttons"].append(_button("make", _("Make its draft Sales Order")))
			elif standing and standing.docstatus == 0:
				step["buttons"].append(_open("Sales Order", doc.sales_order, _("Open the Sales Order")))
			step["buttons"].append(_dealt_button())
	elif state == WAITING:
		if _is_paid(doc):
			step.update(
				title=_("Ready to start"),
				why=_("Make its draft Sales Order, then check it and submit it."),
			)
			if decides:
				step["buttons"].append(_button("make", _("Make its draft Sales Order")))
		else:
			step.update(
				tone="gray",
				title=_("Waits for its money") if waiting_money.waits(doc) else _("Not paid yet"),
				why=doc.problem or _("Nothing to do until the shop says the money is there."),
			)
			if decides and waiting_money.waits(doc):
				# Whoever looks after payments confirms this one at the shop, so the page leads there.
				step.update(buttons=admin_pages.money_button(doc), case=waiting_money.CASE)
			return step
	elif state == NOT_FOR_ERPNEXT:
		step.update(tone="gray", title=_("Cancelled at the shop"), why=_("Nothing needs doing."))
		return step
	else:
		both = both_ways.of_order(doc)
		if not both or not both.told:
			return _collecting(doc, _after_sales_order(doc, standing, step))
		way = way or both_ways.first(both)
		step = _after_sales_order(doc, standing, step, both_ways.share(both, way))
		return _collecting(doc, step) if way == both_ways.COLLECT else step

	if not decides:
		step["who"] = _("A Sales Manager does this.")
	return step


def withdrawn_at_the_shop(doc):
	"""Whether the shop says the whole order was cancelled or refunded. It is read from the status
	the shop sent: one word from WooCommerce, "order status / payment status" from Medusa. A part
	refunded is not this: that order goes on with a changed Sales Order."""
	from cetech_commerce_bridge.medusa.orders import WITHDRAWN_ORDER, WITHDRAWN_PAYMENT
	from cetech_commerce_bridge.woocommerce.orders import WITHDRAWN

	status = str(doc.store_status or "").strip()
	if " / " in status:
		order_status, payment = (part.strip() for part in status.split(" / ", 1))
		return order_status in WITHDRAWN_ORDER or payment in WITHDRAWN_PAYMENT
	return status in WITHDRAWN


def _after_sales_order(doc, standing, step, of_part=None):
	"""The same for an order whose Sales Order is made, or that a person dealt with by hand. ``of_part``: how
	much of one part of an order that goes both ways is delivered, of 100. Its Delivery Note is made on the
	Sales Order's own press, which knows the parts (guided/orders.py)."""
	dealt = doc.intake_state == DEALT_WITH
	undone = standing and standing.status == "Closed" and dealt and withdrawn_at_the_shop(doc)
	if not standing or standing.docstatus == 2 or undone:
		if dealt:
			step.update(
				tone="gray",
				title=_("Dealt with by hand"),
				why=doc.dealt_with_note or _("Nothing needs doing."),
			)
		else:
			step.update(
				tone="orange",
				title=_("Its Sales Order was cancelled"),
				why=_("If this is still a sale, make its Sales Order by hand."),
			)
		return step
	if standing.docstatus == 0:
		step.update(
			title=_("Check the Sales Order"),
			why=_("It is made as a draft. Check it against this page, then submit it."),
		)
		if frappe.has_permission("Sales Order", "submit", doc=doc.sales_order):
			step["buttons"].append(_open("Sales Order", doc.sales_order, _("Open the Sales Order")))
		else:
			step["who"] = _("Someone with the Sales User role does this.")
		return step
	if flt(standing.per_delivered) >= 100:
		step.update(tone="green", title=_("Delivered"), why=_("Nothing more needs doing."))
		return step
	if cint(standing.skip_delivery_note):
		step.update(
			tone="green", title=_("Sales Order submitted"), why=_("There is nothing to deliver on it.")
		)
		return step
	if standing.status in ("On Hold", "Closed"):
		step.update(
			tone="orange",
			title=_("On hold") if standing.status == "On Hold" else _("Closed"),
			why=_("Open the Sales Order. Under Status, choose Resume or Re-open when it may go on."),
		)
		if frappe.has_permission("Sales Order", "read", doc=doc.sales_order):
			step["buttons"].append(_open("Sales Order", doc.sales_order, _("Open the Sales Order")))
		return step
	step.update(
		title=_("Deliver the rest")
		if flt(standing.per_delivered if of_part is None else of_part)
		else _("Deliver it"),
		why=_("Make its Delivery Note, check it, and submit it when the goods leave."),
	)
	if (
		of_part is None
		and doc.delivery_note
		and frappe.db.get_value("Delivery Note", doc.delivery_note, "docstatus") == 0
	):
		step["why"] = _("Its Delivery Note is made as a draft. Submit it when the goods leave.")
		if frappe.has_permission("Delivery Note", "submit"):
			step["buttons"].append(_open("Delivery Note", doc.delivery_note, _("Open the Delivery Note")))
	elif of_part is None and _decides() and doc.de_record and delivery.may_make_delivery_note():
		step["buttons"].append(_button("delivery_note", _("Make its draft Delivery Note")))
	elif frappe.has_permission("Delivery Note", "create"):
		step["why"] = _("On the Sales Order, choose Create, then Delivery Note.")
		step["buttons"].append(_open("Sales Order", doc.sales_order, _("Open the Sales Order")))
	if not step["buttons"]:
		step["who"] = _("Someone with the Sales User or Stock User role does this.")
	return step


# Orders the customer collects (collection.py, D79)
# -------------------------------------------------
# One group on the first page, its list, and the order's own step. An order that is delivered to the
# customer shows exactly as before.


def _collect_group():
	"""Waiting to be collected: how many, the ones past their last day first and named so."""
	found = _to_collect()
	late = sum(1 for row in found if row.late)
	return {
		"key": COLLECT,
		"title": _("Waiting to be collected"),
		"count": len(found),
		"rows": _collect_rows(found[:ROWS_ON_HOME]),
		# Whoever hands goods over, or may say that an order is ready.
		"mine": bool(
			frappe.has_permission("Delivery Note", "submit") or frappe.has_permission("Sales Order", "write")
		),
		"note": (
			in_words(
				late, _("1 is past its last day to collect"), _("{0} are past their last day to collect")
			)
			if late
			else None
		),
		"kind": "orders",
	}


def _to_collect():
	"""The orders that wait to be collected, in their order, among those this person may open."""
	found = collection.waiting()
	if not found:
		return []
	mine = set(frappe.get_list(ORDER, filters=_names([row.name for row in found]), pluck="name", limit=0))
	return [row for row in found if row.name in mine]


def _collect_list(search, start):
	"""The same orders as a list, in the same order; with words searched for, only those that hold them."""
	found = _to_collect()
	search = " ".join(str(search or "").split())[:80].lower()
	rows = _collect_rows(found)
	if search:
		wanted = set(
			frappe.get_list(
				ORDER,
				filters=_names([row.name for row in found]),
				or_filters={
					field: ("like", f"%{search}%")
					for field in ("order_number", "customer_name", "customer_phone")
				},
				pluck="name",
			)
		)
		rows = [row for row in rows if row["name"] in wanted]
		# The order of exactly that number first, as in ``orders``.
		rows.sort(key=lambda row: str(row["number"]) != search.lstrip("#"))
	start = max(cint(start), 0)
	page = rows[start : start + ROWS_ON_LIST + 1]
	return {"rows": page[:ROWS_ON_LIST], "more": len(page) > ROWS_ON_LIST}


def _collect_rows(found):
	"""The rows of these orders, kept in their order, each saying its last day."""
	by_name = {row["name"]: row for row in _order_rows(_names([row.name for row in found]), len(found) or 1)}
	rows = []
	for one in found:
		row = by_name.get(one.name)
		if not row:
			continue
		if one.late:
			row["why"] = _("Past its last day to collect, {0}.").format(_date(one.collect_by))
			if one.get("ask_the_shop"):
				row["why"] += " " + _("Ask the shop before putting the goods back: it may keep them longer.")
			row["state"] = {"label": _("Past its last day"), "tone": "orange"}
		elif one.collect_by:
			row["state"] = {"label": _("Collect by {0}").format(_date(one.collect_by)), "tone": "blue"}
		else:
			row["state"] = {"label": _("Ready to collect"), "tone": "blue"}
		rows.append(row)
	return rows


def _date(value):
	return frappe.utils.format_date(value, "d MMM yyyy") if value else None


def _collecting(doc, step):
	"""The step of an order the customer collects: Ready to Collect while it is not, and the hand-over
	once it is, with Not Ready After All for whoever may press. Every other order keeps the step it had."""
	found = collection.standing(doc)
	if not found:
		return step
	if found["waits"]:
		step.update(
			tone="orange" if found["late"] else "blue",
			title=_("Past its last day to collect") if found["late"] else _("Waiting to be collected"),
			why=found["words"],
		)
		if found["take_back"]:
			# After the hand-over's own buttons: it is the rarer press.
			button = _button("not_ready_after_all", _("Not Ready After All"))
			button["confirm"] = _(
				"Is this order not ready to collect after all? It then waits to be made ready again. A shop that was already told cannot be untold: you are then told what to do."
			)
			step["buttons"].append(button)
	elif found["open"]:
		# It can be made ready now. The Delivery Note stays offered as before: it is the hand-over.
		step.update(title=_("Get it ready to collect"), why=found["words"])
		if found["offer"]:
			button = _button("ready_to_collect", _("Ready to Collect"))
			button["confirm"] = found["question"]
			step["buttons"].insert(0, button)
			step["who"] = None
	return step


def _button(action, label, ask=None):
	return {"action": action, "label": label, "ask": ask}


def _dealt_button():
	return _button("deal_with", _("Dealt With by Hand"), ask=_("What did you do?"))


def _open(doctype, name, label):
	return {"action": "open", "label": label, "doctype": doctype, "name": name}


def _sales_order(doc):
	if not doc.sales_order:
		return None
	return frappe.db.get_value(
		"Sales Order",
		doc.sales_order,
		["docstatus", "status", "per_delivered", "skip_delivery_note"],
		as_dict=True,
	)


def _record(doc):
	try:
		record = json.loads(doc.store_record or "{}")
	except ValueError:
		return {}
	return record if isinstance(record, dict) else {}


def _lines(doc, record):
	"""What was bought. `item` is its ERPNext Item, and `known` is False where there is none."""
	rows = []
	if kind_of(doc.external_instance) == MEDUSA:
		for line in record.get("items") or []:
			sku = str(line.get("variant_sku") or "").strip()
			item = erpnext_item(sku)
			rows.append(
				{
					"name": " ".join(filter(None, (line.get("title"), _other_words(line)))),
					"code": sku,
					"quantity": flt(line.get("quantity")),
					"total": _money(line.get("total"), doc.currency),
					"item": item,
					"known": bool(item),
				}
			)
		return rows
	both = both_ways.of_order(doc)
	for line in record.get("line_items") or []:
		item, _pack = _line_item(doc.external_instance, line)
		rows.append(
			{
				"name": line.get("name"),
				"code": line.get("sku"),
				"quantity": flt(line.get("quantity")),
				"total": _money(flt(line.get("total")) + flt(line.get("total_tax")), doc.currency),
				"item": item,
				"known": bool(item),
				# How it goes, of an order that goes both ways.
				"way": _way_words(line) if both else None,
				# What the shop itself calls it: the version's number, then the product's.
				"numbers": [str(line[key]) for key in ("variation_id", "product_id") if line.get(key)],
				"shop_product": line.get("product_id"),
				# Two Items it may be, where the shop's number and its SKU lead to different ones.
				"either": [] if item else list(_numbered_item(doc.external_instance, line)[1] or []),
				# The Item and the unit it is sold by, where the Item has that unit no more.
				"no_unit": None if item else _unit_that_is_gone(doc.external_instance, line),
			}
		)
	# An order that holds a charge and no goods, such as a delivery fee agreed later.
	rows += [
		{
			"name": charge.label,
			"code": None,
			"quantity": 1,
			"total": _money(charge.amount, doc.currency),
			"item": None,
			"known": True,
			"charge": True,
		}
		for charge in only_a_charge(record)
	]
	return rows


def _unit_that_is_gone(store, line):
	unit, pieces = sold_in(store, line)
	return [_numbered_item(store, line)[0], unit] if unit and not pieces else None


def _way_words(line):
	return {
		delivery.PICKUP: _("The customer collects it"),
		delivery.DELIVERY: _("It is delivered"),
	}.get(delivery.line_record(line).get("fulfilment_choice"))


def _other_words(line):
	"""The chosen version of a Medusa line ("Red / XL"), where the title does not say it already."""
	version = str(line.get("variant_title") or "").strip()
	if not version or version in str(line.get("title") or "") or version.lower().startswith("default"):
		return None
	return f"({version})"


def _money_lines(doc, record):
	"""The parts of the total that are not nothing. A delivery that is the order's only charge stands among
	what was bought already."""
	return [
		{"label": label, "amount": _money(amount, doc.currency)}
		for label, amount in (
			(_("Delivery"), 0 if only_a_charge(record) else doc.shipping_total),
			(_("Tax"), doc.total_tax),
			(_("Discount"), doc.discount_total),
			(_("Refunded at the shop"), doc.refunded_total),
		)
		if flt(amount)
	]


def _delivery(doc, record):
	address = abroad.address_of(record)
	parts = [address.get(key) for key in ("address_1", "address_2", "city")]
	parts.append(ghana_regions.name_of(address))
	company = doc.sales_order and frappe.db.get_value("Sales Order", doc.sales_order, "company")
	company = company or frappe.db.get_value(
		"Bridge Store Connection", doc.external_instance, "order_company"
	)
	if there := abroad.country(doc, company):
		parts += [address.get("postcode") or address.get("postal_code"), there]
	phone = str(address.get("phone") or "").strip()
	who = order_addresses.person(address)
	other = bool(who and who.lower() != (doc.customer_name or "").strip().lower())
	where = ", ".join(str(part) for part in parts if part)
	both = both_ways.of_order(doc)
	return {
		"how": (both and both.option) or doc.de_delivery_option or doc.delivery_method,
		"when": promise.when(doc, record) or doc.de_estimate,
		# Who gets the goods, where that is not whoever ordered them, and the number to ring: a checkout
		# asks for one phone number, the buyer's.
		"who": who if other else None,
		"phone": phone or doc.customer_phone,
		"phone_of": doc.customer_name if other and not phone else None,
		"where": where if both else doc.de_pickup_location or where,
		# Of an order that goes both ways: what the customer collects, and where. The rest goes to the address.
		"collected": both_ways.collected_words(both) if both else None,
		"collect": cash.to_collect(doc),
	}


def _papers(doc):
	"""The ERPNext records made from the order that this person may open."""
	return [
		{"doctype": doctype, "name": name, "label": label}
		for doctype, name, label in (
			("Sales Order", doc.sales_order, _("Sales Order")),
			("Delivery Note", doc.delivery_note, _("Delivery Note")),
			("Payment Entry", doc.payment_entry, _("Payment Entry")),
			("Journal Entry", doc.owed_entry, _("What Is Owed")),
			("Customer", doc.customer, _("Customer")),
		)
		if name and frappe.db.exists(doctype, name) and frappe.has_permission(doctype, "read", doc=name)
	]


# Is it in the shop?
# ------------------


@frappe.whitelist()
def products(search=None):
	"""Products by name or code, each with where it stands at every shop."""
	_require(MODEL)
	search = " ".join(str(search or "").split())[:80]
	or_filters = None
	if search:
		like = ("like", f"%{search}%")
		or_filters = {"product_name": like, "name": like}
	found = frappe.get_list(
		MODEL,
		or_filters=or_filters,
		fields=["name", "product_name", "editorial_state"],
		order_by="modified desc",
		limit_page_length=ROWS_ON_LIST,
	)
	return {
		"rows": [
			{
				"name": row.name,
				"title": row.product_name or row.name,
				"approved": row.editorial_state == "Approved",
				"shops": product_in_shops(row.name),
			}
			for row in found
		]
	}


def product_in_shops(product):
	"""Where a product stands at each shop: [{shop, title, key, label, tone, note}], and beside those
	six how far it has come there ({surfaces, sellers, stage, stages, last, who, retry, newer, go};
	`guided/product_shops.py`, `docs/FOR_THE_PIM.md`).

	Says only what is known here. "Sent" is the shop's own answer that it took the product; what a
	customer sees there is another matter, so nothing here claims that it is on sale unless a later
	reading of the shop found it published, and then with the day of that reading. The PIM shows
	the same lines on the product's own page (its hook `pim_product_in_shops`), to a person who may
	read the product. Only records of this site are read: no shop is asked.
	"""
	if not frappe.has_permission(MODEL, "read", doc=product):
		return []
	records = _records_of(product)
	rows = []
	for shop in frappe.get_all(
		CONNECTION, fields=["external_instance", "store_name"], order_by="store_name asc"
	):
		store = shop.external_instance
		changes = product_shops.changes(store, records)
		row = {"shop": store, "title": shop.store_name or store, **_at_shop(product, store, records, changes)}
		rows.append({**row, **product_shops.reach(product, store, records, row, changes)})
	return rows


def _records_of(product):
	"""The PIM records of a product that an update can be about."""
	listings = frappe.get_all(LISTING, filters={"product_model": product}, pluck="name")
	skus = frappe.get_all(SKU, filters={"product_model": product}, pluck="name")
	offers = frappe.get_all(OFFER, filters={"sku": ("in", skus)}, pluck="name") if skus else []
	return {MODEL: [product], LISTING: listings, SKU: skus, OFFER: offers}


def _at_shop(product, store, records, changes):
	latest = {}
	for change in changes:
		latest.setdefault(change.business_key, change)
	states = {change.status for change in latest.values()}
	arrived = [change for change in changes if change.status == SENT]
	there = bool(arrived) or _has_number(store, records)
	surfaces = _surfaces_of(store)
	listed = _listed_at(product, surfaces)
	if off_sale.is_stopped(product, store):
		held = store_held_reason(store)
		return off_sale.stopped_row(
			product, store, there or bool(states), _standing, _day, held_words(held) if held else None
		)
	if NEEDS_ATTENTION in states:
		failed = next(change for change in latest.values() if change.status == NEEDS_ATTENTION)
		return _standing(
			"stopped",
			_("The shop did not take it"),
			"orange",
			product_shops.why_not_taken(failed, there),
		)
	if NOT_CONFIRMED in states:
		return _standing(
			"unsure",
			_("Not sure it arrived"),
			"orange",
			_("The update went out and the shop's answer never came. Look whether the shop has it."),
		)
	if not listed and SENT in states:
		return _standing("off", _("Taken off this shop's list"), "gray")
	waiting = [change for change in latest.values() if change.status != SENT]
	if waiting:
		held = store_held_reason(store)
		note = held_words(held) if held else product_shops.tried_already(waiting)
		if not there:
			return _standing("waiting", _("On its way"), "blue", note)
		newer = any(change.operation in (off_sale.PRODUCT, off_sale.VARIATION) for change in waiting)
		if newer:
			what = _("A newer version waits to be sent.")
		elif all(change.operation == arrivals.PUBLISH for change in waiting):
			what = _("It is about to go on sale there.")
		else:
			what = _("A new price or stock waits to be sent.")
		return _standing("waiting", _("The shop has it"), "blue", " ".join(filter(None, (what, note))))
	if there:
		if off := off_sale.sold_again_row(product, store, _standing, _day):
			return off
		when = max((change.sent_on for change in arrived if change.sent_on), default=None)
		whole = [
			change.creation
			for change in arrived
			if change.operation in (off_sale.PRODUCT, off_sale.VARIATION)
		]
		newer = off_sale.newer_version(product, store, surfaces, max(whole, default=None)) if listed else None
		notes = (
			newer,
			arrivals.words_for(store, product),
			off_sale.put_back_note(product, store, _day),
			_("Last update: {0}").format(_day(when)) if when else None,
		)
		row = _standing(
			"sent" if arrived else "there",
			_("The shop has it"),
			"blue" if newer else "green",
			" ".join(filter(None, notes)) or None,
		)
		row["newer"] = bool(newer)
		return row
	if listed:
		return _standing("not_sent", _("Not sent yet"), "gray", auto_send.words_for(store, product))
	return _standing("not_listed", _("Not for this shop"), "gray")


def _standing(key, label, tone, note=None):
	return {"key": key, "label": label, "tone": tone, "note": note}


def _surfaces_of(store):
	"""The PIM Sales Surfaces that are this shop's, or that its connection names."""
	surfaces = set(frappe.get_all(SURFACE, filters={"external_instance": store}, pluck="name"))
	surfaces.update(
		frappe.get_all(
			SURFACE_ROW, filters={"parent": store, "parenttype": CONNECTION}, pluck="sales_surface"
		)
	)
	surfaces.discard(None)
	return surfaces


def _listed_at(product, surfaces):
	return bool(
		surfaces
		and frappe.db.exists(
			LISTING, {"product_model": product, "enabled": 1, "sales_surface": ("in", sorted(surfaces))}
		)
	)


def _has_number(store, records):
	return any(
		names
		and frappe.db.exists(
			MAPPING,
			{"external_instance": store, "internal_doctype": doctype, "internal_name": ("in", names)},
		)
		for doctype, names in records.items()
	)


# Small things
# ------------


def _money(amount, currency):
	return amount_said(amount, currency)


def _day(value):
	return frappe.utils.format_datetime(get_datetime(value), "d MMM, HH:mm") if value else None


def _decides():
	"""Whether this person has the buttons of a store order."""
	return frappe.session.user == "Administrator" or bool(READERS & set(frappe.get_roles()))


def _may(doctype):
	return bool(frappe.has_permission(doctype, "read"))


def _require(doctype):
	frappe.has_permission(doctype, "read", throw=True)


def _require_user():
	if not has_app_permission():
		frappe.throw(_("Your login may not open the store app."), frappe.PermissionError)
