# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Suppliers' prices: asked for, written down, compared, and the goods ordered from one of them.

ERPNext keeps this in two records that lie apart in its menus. A Request for Quotation names the goods
and the suppliers who are asked; a Supplier Quotation is what one supplier answered; the Purchase Order
is made from the answer that is chosen. Nothing said which of them came next, a draft stood on nobody's
page, and the answers had to be found one by one. This module reads where the asking stands and says it
in one place, for the list on the buyer's first page (guided/buying.py), for the Material Request and
the customers' requests behind it (guided/requests.py), and for the two forms themselves:

- ``read``: one Request for Quotation with its suppliers, their answers and the Purchase Orders made
  from them.
- ``step``: what is next with it and whose turn that is.
- ``standing``: those that are not finished, for the buyer's first page.
- ``asked``: the one that stands between a Material Request and its Purchase Order.
- ``order_from``: ERPNext's own Purchase Order from one answer, for the goods that have a price there
  and are still to order. ERPNext takes every line of the answer, also one without a price and one that
  another supplier has in the meantime.

It holds no rule and stores nothing. ERPNext lets a Purchase User write a Request for Quotation and a
Purchase Manager send it, and both write down prices and order: this is read from ERPNext's permissions
and not repeated here. The lowest price is named as the lowest, and a person chooses.

ERPNext sends an e-mail only to a supplier whose line has Send Email ticked and an address, and only
where the system can send e-mail. Without that it refuses the whole Request for Quotation, so the tick is
taken off by the same press, and the page says who hears nothing from here (``_letters``).
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

from cetech_commerce_bridge import own_limits
from cetech_commerce_bridge.amounts import amount_said
from cetech_commerce_bridge.customer_requests import MATERIAL_REQUEST
from cetech_commerce_bridge.guided import once
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.guided.requests import ORDER

RFQ = "Request for Quotation"
ANSWER = "Supplier Quotation"
MAKE_ANSWER = "cetech_commerce_bridge.guided.prices.write_answer"
MAKE_ORDER = "cetech_commerce_bridge.guided.prices.order_from"
COMPARISON = "Supplier Quotation Comparison"
# A Request for Quotation that no Material Request stands behind is finished by a Purchase Order. Where
# nobody ever orders, it leaves the first page after this many days, and stays in ERPNext's own list.
DAYS_ON_THE_PAGE = 60
MOST_NAMED = 3


# Which ones
# ----------


def standing():
	"""The Requests for Quotation that are not finished and that this person may read, oldest first:
	drafts, and submitted ones whose goods no Purchase Order holds yet."""
	if not guided._may(RFQ, "read"):
		return []
	drafts = frappe.get_list(
		RFQ, filters={"docstatus": 0}, pluck="name", limit_page_length=guided.MOST_LOOKED_AT
	)
	sent = frappe.db.sql(
		f"""select rfq.name, max(wanted.name is not null) from `tabRequest for Quotation` rfq
		join `tabRequest for Quotation Item` line on line.parent = rfq.name
		left join `tabMaterial Request Item` wanted on wanted.name = line.material_request_item
		left join `tabMaterial Request` request on request.name = wanted.parent
		where rfq.docstatus = 1 and (
			(request.docstatus = 1 and request.status != 'Stopped'
				and wanted.stock_qty > greatest(wanted.ordered_qty, wanted.received_qty))
			or (wanted.name is null and rfq.transaction_date >= %s)
		){own_limits.only(RFQ, "rfq")} group by rfq.name limit %s""",
		(add_days(nowdate(), -DAYS_ON_THE_PAGE), guided.MOST_LOOKED_AT),
	)
	begun, placed = _with_an_order([name for name, _wanted in sent])
	# A draft Purchase Order is the next thing to finish, and stands on the page itself. A placed one ends
	# the asking only where no Material Request says that more is wanted.
	drafts += [name for name, wanted in sent if name not in begun and (wanted or name not in placed)]
	return _may_read(RFQ, drafts)


def loose_answers():
	"""Draft Supplier Quotations that answer no Request for Quotation, and that this person may read."""
	found = frappe.db.sql(
		f"""select answer.name from `tabSupplier Quotation` answer where answer.docstatus = 0
		and not exists (select 1 from `tabSupplier Quotation Item` line where line.parent = answer.name
			and ifnull(line.request_for_quotation, '') != ''){own_limits.only(ANSWER, "answer")}
		limit %s""",
		(guided.MOST_LOOKED_AT,),
		pluck=True,
	)
	return _may_read(ANSWER, found)


def asked(requests):
	"""``{Material Request: Request for Quotation}`` for those of these whose goods, not ordered yet, are
	being asked for: the newest one, where there are several. Only what this person may read."""
	if not requests:
		return {}
	rows = frappe.db.sql(
		"""select line.material_request, rfq.name from `tabRequest for Quotation Item` line
		join `tabRequest for Quotation` rfq on rfq.name = line.parent
		join `tabMaterial Request Item` wanted on wanted.name = line.material_request_item
		where line.material_request in %s and rfq.docstatus < 2
		and wanted.stock_qty > greatest(wanted.ordered_qty, wanted.received_qty)
		order by rfq.creation asc, rfq.name asc""",
		(tuple(requests),),
	)
	seen = set(_may_read(RFQ, [name for _request, name in rows]))
	return {request: name for request, name in rows if name in seen}


def _with_an_order(names):
	"""Those of these Requests for Quotation from whose answers a Purchase Order was begun, and those from
	whose answers one was placed: ``(begun, placed)``."""
	if not names:
		return set(), set()
	rows = frappe.db.sql(
		"""select distinct answer.request_for_quotation, line.docstatus from `tabPurchase Order Item` line
		join `tabSupplier Quotation Item` answer on answer.name = line.supplier_quotation_item
		where line.docstatus < 2 and answer.request_for_quotation in %s""",
		(tuple(names),),
	)
	return {name for name, state in rows if not state}, {name for name, state in rows if state}


def _may_read(doctype, names):
	if not names or not guided._may(doctype, "read"):
		return []
	return frappe.get_list(
		doctype,
		filters={"name": ("in", sorted(set(names)))},
		pluck="name",
		order_by="creation asc, name asc",
		limit_page_length=guided.MOST_LOOKED_AT,
	)


# Where one of them stands
# ------------------------


def read(name):
	"""One Request for Quotation with what is known about it: ``lines`` (the goods), ``suppliers`` in the
	order they were asked, each with its newest ``answer`` that is submitted and a ``draft``, ``orders``
	(Purchase Orders made from its answers) and ``left`` (the goods that are still to order)."""
	found = frappe.db.get_value(RFQ, name, ["name", "docstatus", "company", "transaction_date"], as_dict=True)
	found.lines = frappe.get_all(
		RFQ + " Item",
		filters={"parent": name, "parenttype": RFQ},
		fields=[
			"name",
			"item_code",
			"item_name",
			"qty",
			"uom",
			"stock_uom",
			"material_request",
			"material_request_item",
		],
		order_by="idx asc",
	)
	found.requests = sorted({line.material_request for line in found.lines if line.material_request})
	found.suppliers = frappe.get_all(
		RFQ + " Supplier",
		filters={"parent": name, "parenttype": RFQ},
		fields=["name", "supplier", "supplier_name", "send_email", "email_id", "email_sent"],
		order_by="idx asc",
	)
	found.orders = _orders(found.name)
	found.left = _still_to_order(found)
	answers = _answers(found)
	for asked_one in found.suppliers:
		theirs = [answer for answer in answers if answer.supplier == asked_one.supplier]
		asked_one.title = asked_one.supplier_name or asked_one.supplier
		asked_one.answer = next((answer for answer in reversed(theirs) if answer.docstatus == 1), None)
		asked_one.draft = next((answer.name for answer in theirs if answer.docstatus == 0), None)
	return found


def _orders(name):
	return frappe.db.sql(
		"""select distinct po.name, po.docstatus, po.creation, po.supplier_name
		from `tabPurchase Order Item` line
		join `tabPurchase Order` po on po.name = line.parent
		join `tabSupplier Quotation Item` answer on answer.name = line.supplier_quotation_item
		where answer.request_for_quotation = %s and po.docstatus < 2
		order by po.creation asc, po.name asc""",
		(name,),
		as_dict=True,
	)


def _answers(found):
	"""What the suppliers answered to it, oldest first: how much, which day, until when, and what has no
	price. Once a part is ordered, the rest is compared: ``total`` is then the sum of those lines."""
	part = len(found.left) not in (0, len(found.lines))
	looked_at = found.left or found.lines
	wanted = {line.name for line in looked_at}
	rows = frappe.db.sql(
		"""select answer.name, answer.supplier, answer.docstatus, answer.valid_till, answer.currency,
			answer.grand_total, answer.base_grand_total, answer.base_total_taxes_and_charges,
			answer.transaction_date, line.base_rate, line.base_amount, line.lead_time_days,
			line.expected_delivery_date, line.request_for_quotation_item as line
		from `tabSupplier Quotation Item` line join `tabSupplier Quotation` answer on answer.name = line.parent
		where line.request_for_quotation = %s and answer.docstatus < 2
		order by answer.creation asc, answer.name asc, line.idx asc""",
		(found.name,),
		as_dict=True,
	)
	answers = {}
	for row in rows:
		answer = answers.setdefault(row.name, frappe._dict(row, priced=set(), days=[], total=0, part=part))
		if row.line not in wanted or flt(row.base_rate) <= 0:
			continue
		answer.priced.add(row.line)
		answer.total += flt(row.base_amount)
		if day := _day_named(row, row.transaction_date):
			answer.days.append(day)
	for answer in answers.values():
		if not part:
			answer.total = flt(answer.base_grand_total)
		answer.without = [line for line in looked_at if line.name not in answer.priced]
		answer.expired = bool(answer.valid_till) and getdate(answer.valid_till) < getdate(nowdate())
	return list(answers.values())


def _still_to_order(found):
	"""The lines whose goods are still to order: by their Material Requests where they have them, otherwise
	all of them until a Purchase Order was placed from one of the answers."""
	wanted = [line.material_request_item for line in found.lines if line.material_request_item]
	if not wanted:
		return [] if any(order.docstatus == 1 for order in found.orders) else list(found.lines)
	left = _open_lines(wanted)
	return [line for line in found.lines if line.material_request_item in left]


def _open_lines(wanted):
	"""Those of these lines of Material Requests whose goods are neither ordered nor here."""
	return set(
		frappe.db.sql(
			"""select line.name from `tabMaterial Request Item` line join `tabMaterial Request` request
			on request.name = line.parent where line.name in %s and request.docstatus = 1
			and request.status != 'Stopped'
			and line.stock_qty > greatest(line.ordered_qty, line.received_qty)""",
			(tuple(wanted),),
			pluck=True,
		)
	)


# The presses that make a document
# -------------------------------


@frappe.whitelist()
def ask_for(source_name, target_doc=None):
	"""ERPNext's own Request for Quotation from a Material Request, not saved. Where somebody asks for the
	prices of its goods already, that one is opened: a page a few minutes old still offered a second."""
	from erpnext.stock.doctype.material_request.material_request import make_request_for_quotation

	once.still_to_order(source_name)
	begun = once.draft(RFQ, asked([source_name]).get(source_name))
	return begun or make_request_for_quotation(source_name, target_doc)


@frappe.whitelist()
def write_answer(source_name, target_doc=None, for_supplier=None):
	"""ERPNext's own Supplier Quotation of one supplier who was asked, not saved. A draft that somebody has
	begun for this supplier is opened. A newer price beside a submitted one is a new answer, as before."""
	from erpnext.buying.doctype.request_for_quotation.request_for_quotation import (
		make_supplier_quotation_from_rfq,
	)

	frappe.has_permission(RFQ, "read", source_name, throw=True)
	begun = frappe.db.sql(
		"""select answer.name from `tabSupplier Quotation` answer
		join `tabSupplier Quotation Item` line on line.parent = answer.name
		where answer.docstatus = 0 and answer.supplier = %s and line.request_for_quotation = %s
		order by answer.creation asc limit 1""",
		(for_supplier, source_name),
		pluck=True,
	)
	return once.draft(ANSWER, begun[0] if begun else None) or _without_a_price(
		make_supplier_quotation_from_rfq(source_name, target_doc, for_supplier)
	)


def _without_a_price(answer):
	"""ERPNext fills in the price of its price list. That is an older one, or the one that another supplier
	named a minute ago, and saved unread it stood as this supplier's own word."""
	for row in answer.items:
		row.price_list_rate = row.rate = row.discount_percentage = row.discount_amount = 0
	answer.run_method("calculate_taxes_and_totals")
	return answer


@frappe.whitelist()
def order_from(source_name, target_doc=None):
	"""ERPNext's own Purchase Order from this Supplier Quotation, not saved: only the goods that have a
	price there and are still to order."""
	from erpnext.buying.doctype.supplier_quotation.supplier_quotation import make_purchase_order

	doc = frappe.get_doc(ANSWER, source_name)
	doc.check_permission("read")
	started = frappe.db.get_value(
		"Purchase Order Item", {"supplier_quotation": source_name, "docstatus": 0}, "parent"
	)
	if begun := once.draft("Purchase Order", started):
		return begun
	wanted = [row.material_request_item for row in doc.items if row.material_request_item]
	left = _open_lines(wanted) if wanted else set()
	rows = [
		row.name
		for row in doc.items
		if flt(row.base_rate) > 0 and (not row.material_request_item or row.material_request_item in left)
	]
	if not rows:
		frappe.throw(_("Nothing on Supplier Quotation {0} is still to order.").format(source_name))
	order = make_purchase_order(source_name, target_doc, args={"filtered_children": rows})
	_with_the_suppliers_day(order, doc)
	return order


def _with_the_suppliers_day(order, answer):
	"""The day the supplier named goes on the order's own rows: ERPNext fills in the day the goods were
	needed by, which may have passed, and a late order is told by this day (guided/late.py)."""
	named = {row.name: _day_named(row, answer.transaction_date) for row in answer.items}
	for row in order.items:
		day = named.get(row.get("supplier_quotation_item"))
		if day and day >= getdate(nowdate()):
			row.schedule_date = day
	days = [getdate(row.schedule_date) for row in order.items if row.schedule_date]
	if days:
		order.schedule_date = min(days)


def _day_named(row, asked_on):
	if row.expected_delivery_date:
		return getdate(row.expected_delivery_date)
	return getdate(add_days(asked_on, cint(row.lead_time_days))) if cint(row.lead_time_days) else None


# What is next with it
# --------------------


def step(name):
	"""What is next with one Request for Quotation: ``{key, title, why, help, mine, who, action, also,
	answers, open, goods}``. ``action`` and ``also`` are the presses on its own form, ``open`` the one that
	leads to that form from anywhere else, ``answers`` one line for each supplier who gave a price, and
	``goods`` what is still to order, in words."""
	found = read(name)
	said = _next(found)
	return said and dict(said, goods=_goods(found))


def _next(found):
	drafts = [order for order in found.orders if order.docstatus == 0]
	if found.docstatus == 2:
		return None
	if found.docstatus == 0:
		return _to_ask(found)
	if drafts:
		return _to_finish(found, drafts[0])
	if not found.left:
		return _over(found)
	written = [row for row in found.suppliers if row.draft]
	if written:
		return _to_keep(found, written[0])
	waiting = [row for row in found.suppliers if not row.answer or row.answer.expired]
	if waiting:
		return _to_write(found, waiting)
	return _to_choose(found) if _in_order(found.suppliers) else _nobody(found)


def _goods(found):
	words = []
	for line in found.left or found.lines:
		unit = f" {line.uom}" if line.uom and line.uom != line.stock_uom else ""
		words.append(
			f"{guided._number(flt(line.qty))}{unit} {guided.TIMES} {line.item_name or line.item_code}"
		)
	return ", ".join([*words[:MOST_NAMED], _("and more")] if len(words) > MOST_NAMED else words)


def _good(answer):
	return bool(answer) and not answer.expired and bool(answer.priced)


def _said(key, title, why, mine, who, action, opens, does, name, also=(), light=(), help=(), answers=()):
	return {
		"key": key,
		"title": title,
		"why": why,
		"mine": bool(mine),
		"who": None if mine else who,
		"action": action if mine else None,
		"also": list(also if mine else light),
		"help": [line for line in help if line],
		"answers": list(answers),
		"open": guided._open(RFQ, name, opens, does),
	}


def _to_ask(found):
	mine = guided._my_turn("ask")
	letters, untick, sends = _letters(found.suppliers)
	return _said(
		"to_ask",
		_("Check it, then ask the suppliers for their prices")
		if mine
		else _("It waits for a head of buying"),
		_(
			"Check the goods, how many, and which suppliers are asked. Nothing is ordered by this: you order from the answer you choose."
		),
		mine,
		_("A head of buying checks it and asks the suppliers."),
		{
			"kind": "submit",
			"label": _("Send it to the suppliers") if sends else _("Start asking for prices"),
			"does": _(
				"Submits this Request for Quotation. You then write down each supplier's price as it comes."
			),
			"untick": untick,
		},
		_("Check whom to ask"),
		_("It opens the draft. Nobody is asked until it is submitted."),
		found.name,
		also=_without_prices(found),
		light=_without_prices(found),
		help=letters if mine else (),
	)


def _letters(suppliers):
	"""Who hears from ERPNext when it is submitted and who does not, in sentences, and the lines whose
	Send Email is to be taken off because ERPNext would refuse the whole record, and whether anybody gets
	an e-mail."""
	addressed = [row for row in suppliers if row.send_email and row.email_id]
	others = [row for row in suppliers if row not in addressed]
	can = _can_send()
	said = []
	if addressed and can:
		said.append(_("ERPNext sends an e-mail to {0}.").format(_people(addressed)))
	if addressed and not can:
		said.append(_("This system does not send e-mail."))
		others = suppliers
	if others:
		said.append(
			_("Ask {0} yourself, by phone or by message: nothing is sent to them from here.").format(
				_people(others)
			)
		)
	return said, [] if can else [row.name for row in addressed], bool(addressed and can)


def _can_send():
	from frappe.email.doctype.email_account.email_account import EmailAccount

	return not frappe.are_emails_muted() and bool(EmailAccount.find_outgoing(match_by_doctype=RFQ))


def _to_write(found, waiting):
	mine = guided._my_turn("write_price")
	came = [row for row in found.suppliers if _good(row.answer)]
	unasked = [row for row in waiting if not row.email_sent and not row.answer]
	ways = [_write(found, row) for row in waiting]
	return _said(
		"to_write",
		_("Write down the price of {0} when it comes").format(_people(waiting)),
		_(
			"{0} of the {1} suppliers answered so far. You need not wait for the rest: order from one of the prices below whenever you like."
		).format(len(came), len(found.suppliers))
		if came
		else _(
			"No supplier has answered yet. When one does, write the price down here, and the prices stand side by side."
		),
		mine,
		_("The suppliers have it now. A buyer writes down their prices as they come."),
		ways[0],
		_("Write down a price"),
		_("It opens the Request for Quotation, which names the suppliers. Nothing is changed by opening it."),
		found.name,
		also=[*ways[1:MOST_NAMED], *(() if came else _without_prices(found))],
		help=[
			_("Nothing was sent to {0} from here: ask them yourself, by phone or by message.").format(
				_people(unasked)
			)
			if unasked
			else None,
			_("For a message, Tools and then Download PDF makes the list of goods for one supplier.")
			if unasked
			else None,
		],
		answers=_table(found, came + [row for row in waiting if row.answer]),
	)


def _write(found, row):
	return {
		"kind": "answer",
		"method": MAKE_ANSWER,
		"name": found.name,
		"supplier": row.supplier,
		"label": _("Write down the new price of {0}").format(row.title)
		if row.answer
		else _("Write down the price of {0}").format(row.title),
		"does": _(
			"Opens a new Supplier Quotation with these goods filled in. Nothing is saved until you press Save."
		),
	}


def _to_keep(found, row):
	return _said(
		"to_keep",
		_("Finish the price of {0}").format(row.title),
		_("Their Supplier Quotation {0} is a draft. It counts among the prices once it is submitted.").format(
			row.draft
		),
		guided._my_turn("keep_price"),
		_("A buyer checks the draft Supplier Quotation and submits it."),
		guided._open(
			ANSWER,
			row.draft,
			_("Check the price"),
			_("Opens {0}. There you check each price and keep it.").format(row.draft),
		),
		_("Finish the price"),
		_("It opens the Request for Quotation, which leads to the draft."),
		found.name,
		answers=_table(found, [other for other in found.suppliers if _good(other.answer)]),
	)


def _to_choose(found):
	good = _in_order(found.suppliers)
	best = good[0]
	only = len(found.suppliers) == 1
	return _said(
		"to_choose",
		_("Order from {0}").format(best.title)
		if only
		else _("Compare the prices, then order from one supplier"),
		_how_they_compare(found, good),
		guided._my_turn("order"),
		_("A buyer chooses the supplier and orders the goods."),
		_order_from(best),
		_("Compare the prices"),
		_(
			"It opens the Request for Quotation with the prices side by side. Nothing is changed by opening it."
		),
		found.name,
		also=[_line_by_line(found)] if len(found.left) > 1 and not only else [],
		answers=_table(found, found.suppliers, best),
	)


def _how_they_compare(found, good):
	"""What can be said of the answers without choosing for anybody."""
	whole = [row for row in good if not row.answer.without]
	everything = _("all that is left") if good[0].answer.part else _("all of it")
	said = []
	if len(found.suppliers) > 1:
		said.append(_("Every supplier you asked has answered."))
	if len(whole) > 1:
		said.append(_("{0} asks the least for {1}.").format(whole[0].title, everything))
	elif whole and len(found.suppliers) > 1:
		said.append(_("Only {0} has a price for {1}.").format(whole[0].title, everything))
	if not whole:
		said.append(_("No answer has a price for {0}.").format(everything))
	if not whole and found.requests:
		said.append(_("What you do not order now stays on the Material Request."))
	if len(good) > 1:
		said.append(_("The day and the quality are yours to judge."))
	return " ".join(said)


def _nobody(found):
	"""Everybody asked has answered, and nobody has a price for what is still to order."""
	past = _without_prices(found)
	asking = guided._ask_for_prices(found.requests[0]) if len(found.requests) == 1 else []
	ways = [
		*(
			dict(
				way,
				label=_("Ask other suppliers"),
				does=_(
					"Opens a new Request for Quotation with these goods filled in. Nothing is saved until you press Save."
				),
			)
			for way in asking
		),
		*past,
	]
	return _said(
		"nobody",
		_("Nobody you asked has these goods"),
		_(
			"Every supplier has answered, and none has a price for what is still to order. Ask others, or order it from a supplier you know."
		),
		bool(ways),
		_("A buyer asks other suppliers."),
		ways[0] if ways else None,
		_("Ask other suppliers"),
		_("It opens the Request for Quotation. Nothing is changed by opening it."),
		found.name,
		also=ways[1:],
		answers=_table(found, found.suppliers),
	)


def _order_from(row, instead=False):
	return guided._make(
		MAKE_ORDER,
		ANSWER,
		row.answer.name,
		(_("Order from {0} instead") if instead else _("Order from {0}")).format(row.title),
		_(
			"Opens a new Purchase Order with these goods and prices filled in. Nothing is saved until you press Save."
		),
	)


def _line_by_line(found):
	return {
		"kind": "report",
		"report": COMPARISON,
		"filters": {
			"company": found.company,
			"request_for_quotation": found.name,
			"from_date": str(found.transaction_date),
			"to_date": nowdate(),
			"categorize_by": "Categorize by Item",
		},
		"label": _("Compare line by line"),
	}


def _to_finish(found, order):
	mine = guided._my_turn("place")
	return {
		"key": "to_finish",
		"title": _("Finish the Purchase Order for {0}").format(order.supplier_name),
		"why": _(
			"Purchase Order {0} was made from one of these prices and is a draft. Nothing is ordered until it is submitted."
		).format(order.name),
		"mine": mine,
		"who": None if mine else _("A buyer checks the draft Purchase Order and submits it."),
		"action": guided._open(
			ORDER,
			order.name,
			_("Check the Purchase Order"),
			_("Opens {0}. There you check it and place the order.").format(order.name),
		)
		if mine
		else None,
		"also": [],
		"help": [_("To take another price instead, delete that draft first: its menu … has Delete.")],
		"answers": _table(found, [row for row in found.suppliers if row.answer], ways=False),
		"open": guided._open(ORDER, order.name, _("Check the Purchase Order"), None),
	}


def _over(found):
	orders = [order.name for order in found.orders if order.docstatus == 1]
	return {
		"key": "over",
		"title": _("The goods are ordered") if orders or found.requests else _("Nothing more to do here"),
		"why": _("They are on Purchase Order {0}. The storekeeper receives them from there.").format(
			", ".join(orders)
		)
		if orders
		else _("Nothing of it is still to order."),
		"mine": False,
		"who": None,
		"action": None,
		"also": [guided._open(ORDER, orders[0], _("Open Purchase Order {0}").format(orders[0]), None)]
		if orders
		else [],
		"help": [],
		"answers": _table(found, [row for row in found.suppliers if row.answer], ways=False),
		"open": guided._open(RFQ, found.name, _("Open the Request for Quotation"), None),
	}


def _without_prices(found):
	"""The way past the asking: the Purchase Order straight from the one Material Request behind it."""
	if len(found.requests) != 1 or not guided._my_turn("order"):
		return []
	return [
		guided._make(
			guided.MAKE_ORDER,
			MATERIAL_REQUEST,
			found.requests[0],
			_("Order without comparing prices"),
			_(
				"Opens a new Purchase Order with these goods filled in. Nothing is saved until you press Save."
			),
		)
	]


# The prices side by side
# -----------------------


def _in_order(suppliers):
	"""Prices for all the goods first, the lowest of them first; then those with most of the goods."""
	good = [row for row in suppliers if _good(row.answer)]
	return sorted(good, key=lambda row: (len(row.answer.without), flt(row.answer.total)))


def _table(found, rows, best=None, ways=True):
	"""One line for each supplier who answered: ``[{title, price, line, lowest, action}]``. Nothing for a
	login that ERPNext lets read who was asked and not what they answered."""
	if not guided._may(ANSWER, "read"):
		return []
	may = ways and guided._my_turn("order")
	ours = frappe.get_cached_value("Company", found.company, "default_currency")
	in_order = _in_order(rows)
	whole = [row for row in in_order if not row.answer.without]
	said = []
	for row in [*in_order, *(row for row in rows if row.answer and row not in in_order)]:
		good = _good(row.answer)
		said.append(
			{
				"title": row.title,
				"price": _price(row.answer, ours),
				"line": " · ".join(
					filter(None, (_missing(row.answer), _days(row.answer), _until(row.answer)))
				)
				if row.answer.priced
				else _("has none of what is still to order"),
				# Only where there is something to be lower than.
				"lowest": bool(whole) and row is whole[0] and len(whole) > 1,
				"action": _order_from(row, instead=bool(best)) if may and good and row is not best else None,
			}
		)
	return said


def _price(answer, ours):
	if not answer.priced:
		return _("no price")
	total = amount_said(answer.total, ours)
	if answer.part and flt(answer.base_total_taxes_and_charges):
		# The tax of an answer is written for all of it, not for each line.
		return _("{0} before tax").format(total)
	if not answer.part and answer.currency and answer.currency != ours:
		return _("{0}, asked in {1}").format(total, amount_said(answer.grand_total, answer.currency))
	return total


def _missing(answer):
	if not answer.without:
		return _("for all that is left") if answer.part else _("for all of it")
	names = [line.item_name or line.item_code for line in answer.without]
	more = [_("and more")] if len(names) > MOST_NAMED else []
	return _("no price for {0}").format(", ".join([*names[:MOST_NAMED], *more]))


def _days(answer):
	return _("brings it by {0}").format(guided._date(max(answer.days))) if answer.days else _("no day named")


def _until(answer):
	if not answer.valid_till:
		return None
	words = _("the price ended on {0}") if answer.expired else _("the price holds until {0}")
	return words.format(guided._date(answer.valid_till))


def _people(rows):
	names = [row.title or row.supplier_name or row.supplier for row in rows]
	if len(names) > MOST_NAMED:
		return _("{0} and {1} more").format(", ".join(names[:MOST_NAMED]), len(names) - MOST_NAMED)
	return _("{0} and {1}").format(", ".join(names[:-1]), names[-1]) if len(names) > 1 else names[0]


# The two forms
# -------------


def on_request(form, behind):
	"""The line on a Request for Quotation, new or saved."""
	if form.docstatus == 2:
		return None
	if form.new:
		return guided._form_task(
			"request",
			"order",
			_("Choose the suppliers to ask, then save"),
			_(
				"Add one row for each supplier under Suppliers. The goods are filled in from the Material Request. Nobody is asked and nothing is ordered by saving."
			)
			if any(row.material_request for row in form.rows)
			else _(
				"Add one row for each supplier under Suppliers, and the goods under Items. Nobody is asked and nothing is ordered by saving."
			),
			True,
			None,
			{"kind": "save", "label": _("Save the list of suppliers"), "does": _("Saves it as a draft.")},
		)
	return _on_form(step(form.name))


def _on_form(said):
	task = guided._form_task(
		"request",
		"order",
		said["title"],
		said["why"],
		said["mine"],
		said["who"],
		said["action"],
		said["also"],
		said["also"],
	)
	task["help"], task["answers"] = said["help"], said["answers"]
	return task


def on_answer(form, behind):
	"""The line on a Supplier Quotation, new or saved."""
	if form.docstatus == 2:
		return None
	if form.new:
		return guided._form_task(
			"request",
			"order",
			_("Write the supplier's price on each line, then save"),
			_(
				"The price goes under Rate, for one of the unit on the line. Remove the row of anything this supplier does not have. Open a row to write the day they bring it, under Expected Delivery Date. Valid Till is the last day the price holds: change it to the day the supplier names."
			),
			True,
			None,
			{
				"kind": "save",
				"label": _("Save the price"),
				"does": _("Saves it as a draft. Nothing is ordered by it."),
			},
		)
	doc = frappe.get_doc(ANSWER, form.name)
	if form.docstatus == 0:
		free = [row.item_name or row.item_code for row in doc.items if flt(row.base_rate) <= 0]
		if len(free) == len(doc.items):
			return guided._form_task(
				"request",
				"order",
				_("Write the supplier's price on each line, then save"),
				_("No line has a price yet. The price goes under Rate, for one of the unit on the line."),
				False,
				None,
				None,
			)
		return guided._form_task(
			"request",
			"order",
			_("Check each price, then keep it"),
			_(
				"No price stands on the line of {0}. Write it under Rate, or remove the row if the supplier does not have it."
			).format(", ".join(free[:MOST_NAMED]))
			if free
			else _(
				"It is {0} for all of it. Nothing is ordered by keeping a price: you choose afterwards."
			).format(amount_said(doc.grand_total, doc.currency)),
			guided._my_turn("keep_price"),
			_("A buyer checks the draft Supplier Quotation and submits it."),
			{"kind": "submit", "label": _("Keep this price"), "does": _("Submits this Supplier Quotation.")},
		)
	asked_by = {row.request_for_quotation for row in form.rows if row.request_for_quotation}
	if len(asked_by) == 1 and _may_read(RFQ, asked_by):
		return _kept(doc, asked_by.pop())
	return _loose(doc)


def _kept(doc, name):
	"""A price that is written down, among those of the same Request for Quotation."""
	said = step(name)
	if not said or said["key"] == "over":
		return _loose(doc)
	action = said["open"]
	return guided._form_task(
		"request",
		"order",
		_("This price is written down"),
		_("Next to it: {0}.").format(said["title"]),
		True,
		None,
		dict(action, label=_("See all the prices") if action["doctype"] == RFQ else action["label"]),
	)


def _loose(doc):
	"""A price that nobody asked for with a Request for Quotation: it is ordered from, or not."""
	# Asked afresh: ERPNext writes Expired down only once a day.
	status = doc.get_status()["status"]
	if status in ("Ordered", "Stopped", "Expired"):
		titles = {
			"Expired": _("The price ended on {0}").format(guided._date(doc.valid_till)),
			"Stopped": _("This Supplier Quotation is stopped"),
		}
		return guided._form_task(
			"request",
			"order",
			titles.get(status, _("The goods are ordered")),
			_("Nothing more is ordered from this price."),
			False,
			None,
			None,
		)
	return guided._form_task(
		"request",
		"order",
		_("Order from {0}").format(doc.supplier_name or doc.supplier),
		_("This price is written down. Order from it if you choose this supplier."),
		guided._my_turn("order"),
		_("A buyer chooses the supplier and orders the goods."),
		guided._make(
			MAKE_ORDER,
			ANSWER,
			doc.name,
			_("Make the Purchase Order"),
			_(
				"Opens a new Purchase Order with these goods and prices filled in. Nothing is saved until you press Save."
			),
		),
	)
