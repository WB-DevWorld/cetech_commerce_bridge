# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The goods of an order stand with another of our own companies: they are passed on, not counted again.

A Sales Order draws on the stock of its own company. Where the goods are in the books of another one, its page
said "The goods are not on the shelf" and invited whoever saw them there to count them: the same pieces would
then have stood in the books of two companies (walked on the practice shop, 28 Dec 2026). The right way was
four ERPNext forms that a person had to know, in the right order, with the right customer, price list and
warehouses (CETECH-ERPNext ``erpnext/companies/README.md``, "How a business supplies the shop").

Now the card names the company that has them and leads through that way:

1. ``order``: the Purchase Order to that company and its Sales Order, as ``supply_orders.py`` makes them by
   itself for a company with "Supplies the shop per online order". Here a buyer presses for one order.
2. ``invoice``: that company's Sales Invoice, which takes the goods out of its stock.
3. ``take_in``: from it, ERPNext's own inter-company Purchase Invoice, which puts them on the order's shelf.

Then the order can be packed. Everything is ERPNext's own document, linked by ERPNext's own fields: where a
chain stands is read from them and stored nowhere. The invoice and the bill open filled in and are checked,
saved and booked by a person with ERPNext's own rights. The two companies have to be set up as each other's
internal customer and supplier, and the goods need a price on "Shop transfer (before VAT)"; without either
nothing is made and the page says what is missing.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from cetech_commerce_bridge import customer_requests, supply_orders
from cetech_commerce_bridge.guided import for_orders, once

SALES_ORDER, PURCHASE_ORDER = "Sales Order", "Purchase Order"
INVOICE, BILL = "Sales Invoice", "Purchase Invoice"
HERE = "cetech_commerce_bridge.guided.between."
CASE = "passed_on"
TINY = 1e-6
# How far a chain is.
CHECK, WRITE, BOOK, TAKE_IN, BOOK_IN, OTHERWISE = "check", "write", "book", "take_in", "book_in", "otherwise"


# Who has them
# ------------


def holder(item, company):
	"""The company of ours that holds some of this Item free, not this one: the one that owns it, else the one
	with most. ``company``, ``warehouse`` (its fullest) and ``pieces``, or None."""
	found = []
	for other in frappe.db.sql_list(
		"""select distinct warehouse.company from `tabBin` bin
		join `tabWarehouse` warehouse on warehouse.name = bin.warehouse
		where bin.item_code = %s and bin.actual_qty > 0 and warehouse.company != %s
		order by warehouse.company asc""",
		(item, company),
	):
		places = [
			place
			for place in customer_requests.places_of(item, other)
			if flt(place["pieces"]) > TINY and not place["wait"]
		]
		if places:
			fullest = max(places, key=lambda place: flt(place["pieces"]))
			found.append(
				frappe._dict(company=other, warehouse=fullest["warehouse"], pieces=flt(fullest["pieces"]))
			)
	owner = _owner(item)
	return max(found, key=lambda one: (one.company == owner, one.pieces), default=None)


def _owner(item):
	field = supply_orders.OWNER
	return frappe.db.get_value("Item", item, field) if supply_orders.has_field("Item", field) else None


def holders(lines, company):
	"""``{Item: holder}`` for the lines of an order that this company's shelf lacks."""
	found = {}
	for row in lines:
		if row.item not in found:
			found[row.item] = holder(row.item, company)
	return {item: other for item, other in found.items() if other}


def known(item, title, company):
	"""Which company has some, in a sentence, or None: for whoever is about to count them."""
	other = holder(item, company)
	return _said(other, title) if other else None


def _said(other, title):
	return _("{0} has {1} of {2} in {3}. They are in that company's books: do not count them here.").format(
		other.company, f"{other.pieces:g}", title, other.warehouse
	)


def words(lines, others):
	"""``known`` for each line, once for each product."""
	titles = {row.item: row.title for row in lines}
	return [_said(others[item], title) for item, title in titles.items() if item in others]


def _offers(sales_order, rows, others):
	"""``{company: [row]}``: what the order lacks, nobody was asked for and no other store of its own company
	has, and another company of ours holds. ``rows``: as ``for_orders.look`` gives them. What is packed as a
	part of a bundle stands on no line of the order, and is left to a person."""
	found, left = {}, {item: other.pieces for item, other in others.items()}
	on_lines = set(
		frappe.get_all(
			SALES_ORDER + " Item",
			filters={"parent": sales_order.name},
			fields=["item_code", "warehouse"],
			as_list=True,
		)
	)
	for row in rows:
		pieces = min(row.ask, left.get(row.item, 0))
		if row.place or pieces <= TINY or (row.item, row.warehouse) not in on_lines:
			continue
		left[row.item] -= pieces
		other = others[row.item]
		found.setdefault(other.company, []).append(frappe._dict(row, there=other.warehouse, pieces=pieces))
	return found


def may_order():
	"""Ordering from another company of ours is buying: ERPNext's own right for a Purchase Order."""
	return bool(
		frappe.has_permission(PURCHASE_ORDER, "create") and frappe.has_permission(PURCHASE_ORDER, "submit")
	)


def button(sales_order, rows, others):
	"""``(the press that has the goods passed on, or None; a sentence, or None)``. ``others``: ``holders``."""
	offers = _offers(sales_order, rows, others)
	if not offers:
		return None, None
	company, lines = next(iter(offers.items()))
	why = _why_not(sales_order, company, lines)
	if why:
		return None, why
	if not may_order():
		return None, _(
			"{0} can pass them on. Tell whoever buys for {1}: it is one press on this order."
		).format(company, sales_order.company)
	return {
		"action": "post",
		"label": _("Have them passed on from {0}").format(company),
		"does": _(
			"It orders them from {0} for this order. The goods stay where they are until {0}'s invoice is booked."
		).format(company),
		"method": HERE + "order",
		"args": {"sales_order": sales_order.name, "company": company},
		"ask": None,
		"confirm": _(
			"Order {0} from {1} for this order? It makes {2}'s Purchase Order, at the price between the companies, and {1}'s Sales Order. The goods pass with {1}'s invoice, which comes next."
		).format(_goods(lines), company, sales_order.company),
	}, _("{0} can pass them on: this order waits for them.").format(company)


def _why_not(sales_order, company, lines):
	"""Why the goods cannot be passed on by a press, in a sentence, or None."""
	supplier = supply_orders.internal_supplier(company, sales_order.company)
	if not supplier or not _internal_customer(sales_order.company, company):
		return _(
			"{0} cannot pass them on to {1} yet: the two are not set up to trade with each other. Ask a System Manager."
		).format(company, sales_order.company)
	if supply_orders.already_ordered(sales_order.name, supplier):
		return _("{0} was asked for goods of this order before. Ask it for the rest.").format(company)
	bare = [row.title for row in lines if not _transfer_price(row.item)]
	if bare:
		return _(
			"{0} can pass them on once {1} has a price on the list {2}: ask whoever looks after prices."
		).format(company, ", ".join(bare), supply_orders.TRANSFER_LIST)
	return None


def _internal_customer(company, seller):
	for name in frappe.get_all(
		"Customer",
		filters={"is_internal_customer": 1, "represents_company": company, "disabled": 0},
		pluck="name",
	):
		if frappe.db.exists(
			"Allowed To Transact With", {"parenttype": "Customer", "parent": name, "company": seller}
		):
			return name
	return None


def _transfer_price(item):
	"""The price between the companies that holds today, or 0."""
	today = getdate(nowdate())
	for price in frappe.get_all(
		"Item Price",
		filters={"item_code": item, "price_list": supply_orders.TRANSFER_LIST, "price_list_rate": (">", 0)},
		fields=["price_list_rate", "valid_from", "valid_upto"],
	):
		if getdate(price.valid_from or today) <= today <= getdate(price.valid_upto or today):
			return flt(price.price_list_rate)
	return 0


def _goods(rows):
	from cetech_commerce_bridge.guided import requests as guided

	return for_orders._several([guided._times(row.pieces, row.title) for row in rows])


# What the presses do
# -------------------


@frappe.whitelist(methods=["POST"])
def order(sales_order, company):
	"""Order what this order lacks from another company of ours that holds it: the Purchase Order and that
	company's Sales Order, for this order alone. Looked at afresh with the company held, as every asking."""
	if not may_order():
		frappe.throw(_("Whoever buys orders goods from another company."), frappe.PermissionError)
	doc, rows = for_orders._still_lacks(sales_order)
	lines = _offers(doc, rows, holders(rows, doc.company)).get(company)
	why = (
		_why_not(doc, company, lines) if lines else _("{0} holds none of them free any more.").format(company)
	)
	if why:
		frappe.throw(why, title=_("Nothing was ordered"))
	ours = {(line.item_code, line.warehouse): line for line in reversed(doc.items)}
	made, why = supply_orders.order_from(
		doc,
		company,
		[
			frappe._dict(
				item_code=row.item,
				qty=row.pieces,
				uom=ours[(row.item, row.warehouse)].stock_uom,
				conversion_factor=1,
				warehouse=row.warehouse,
				name=ours[(row.item, row.warehouse)].name,
			)
			for row in lines
		],
		placed_on=nowdate(),
	)
	if not made:
		frappe.throw(
			why or _("They are ordered already. Open the order again."), title=_("Nothing was ordered")
		)
	purchase, theirs = made
	theirs = frappe.get_doc(SALES_ORDER, theirs)
	places = {row.item: row.there for row in lines}
	for line in theirs.items:
		line.warehouse = places.get(line.item_code) or line.warehouse
	theirs.flags.ignore_permissions = True
	theirs.save()
	if frappe.has_permission(SALES_ORDER, "submit", doc=theirs.name):
		theirs.submit()
	doc.add_comment(
		"Comment",
		_("{0} ordered from {1} for this order: Purchase Order {2}, {1}'s Sales Order {3}.").format(
			_goods(lines), company, purchase, theirs.name
		),
	)
	return {"made": purchase, "said": _("Ordered from {0}. Its invoice comes next.").format(company)}


@frappe.whitelist()
def invoice(source_name, target_doc=None):
	"""The Sales Invoice of the company that passes goods on, from its Sales Order, not saved: it takes them
	out of that company's stock."""
	from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

	frappe.has_permission(SALES_ORDER, "read", source_name, throw=True)
	kept = _invoice_of(source_name)
	if kept and kept.docstatus == 0:
		return once.draft(INVOICE, kept.name)
	if kept:
		once.done_already(source_name)
	doc = make_sales_invoice(source_name, target_doc)
	doc.update_stock = 1
	places = dict(
		frappe.get_all(
			SALES_ORDER + " Item",
			filters={"parent": source_name},
			fields=["name", "warehouse"],
			as_list=True,
		)
	)
	for row in doc.items:
		row.warehouse = places.get(row.so_detail) or row.warehouse
	return doc


@frappe.whitelist()
def take_in(source_name, target_doc=None):
	"""ERPNext's own inter-company Purchase Invoice from that invoice, not saved: it puts the goods on the
	shelf the order goes out of."""
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_inter_company_purchase_invoice

	frappe.has_permission(INVOICE, "read", source_name, throw=True)
	kept = _bill_of(source_name)
	if kept and kept.docstatus == 0:
		return once.draft(BILL, kept.name)
	if kept:
		once.done_already(source_name)
	doc = make_inter_company_purchase_invoice(source_name, target_doc)
	doc.update({"update_stock": 1, "bill_no": source_name})
	chain = behind(INVOICE, source_name)
	places = dict(
		frappe.get_all(
			PURCHASE_ORDER + " Item",
			filters={"parent": chain.purchase_order if chain else ""},
			fields=["item_code", "warehouse"],
			as_list=True,
		)
	)
	for row in doc.items:
		row.warehouse = places.get(row.item_code) or row.warehouse
	return doc


# Where it stands
# ---------------


def standing(sales_orders):
	"""``{Sales Order: chain}`` of goods that another company of ours still passes on for these orders. A
	chain has ``purchase_order``, ``company`` (that passes them on), ``ours``, ``theirs``, ``invoice``,
	``bill`` and ``step``."""
	if not sales_orders:
		return {}
	found = {}
	for row in frappe.db.sql(
		"""select distinct line.sales_order, po.name as purchase_order, po.company as ours,
			supplier.represents_company as company, po.creation
		from `tabPurchase Order Item` line join `tabPurchase Order` po on po.name = line.parent
		join `tabSupplier` supplier on supplier.name = po.supplier
		where line.sales_order in %s and po.docstatus = 1 and po.status != 'Closed'
			and po.per_received < 100 and supplier.is_internal_supplier = 1
		order by po.creation asc""",
		(tuple(sales_orders),),
		as_dict=True,
	):
		found.setdefault(row.sales_order, _chain(row))
	return found


def _chain(row):
	row.theirs = frappe.db.get_value(
		SALES_ORDER,
		{"inter_company_order_reference": row.purchase_order, "docstatus": ("<", 2)},
		["name", "docstatus", "per_delivered"],
		as_dict=True,
	)
	row.invoice = _invoice_of(row.theirs.name) if row.theirs else None
	row.bill = _bill_of(row.invoice.name) if row.invoice else None
	if not row.theirs or (row.bill and row.bill.docstatus == 1):
		row.step = OTHERWISE
	elif row.theirs.docstatus == 0:
		row.step = CHECK
	elif not row.invoice:
		# Sent with a Delivery Note of its own: ERPNext's Purchase Receipt takes them in.
		row.step = OTHERWISE if flt(row.theirs.per_delivered) > TINY else WRITE
	elif row.invoice.docstatus == 0:
		row.step = BOOK
	else:
		row.step = BOOK_IN if row.bill else TAKE_IN
	return row


def _invoice_of(sales_order):
	found = frappe.db.sql(
		"""select invoice.name, invoice.docstatus from `tabSales Invoice Item` line
		join `tabSales Invoice` invoice on invoice.name = line.parent
		where line.sales_order = %s and invoice.docstatus < 2 and invoice.is_return = 0
		order by invoice.creation desc limit 1""",
		(sales_order,),
		as_dict=True,
	)
	return found[0] if found else None


def _bill_of(sales_invoice):
	return frappe.db.get_value(
		BILL,
		{"inter_company_invoice_reference": sales_invoice, "docstatus": ("<", 2)},
		["name", "docstatus"],
		as_dict=True,
	)


def behind(doctype, name):
	"""The chain a document belongs to, with ``sales_order``, the order it is for; or None for every document
	that passes no goods on for an order."""
	if not name:
		return None
	if doctype == INVOICE:
		orders = frappe.get_all(
			INVOICE + " Item",
			filters={"parent": name, "sales_order": ("is", "set")},
			pluck="sales_order",
			limit=1,
		)
		return behind(SALES_ORDER, orders[0]) if orders else None
	if doctype == SALES_ORDER:
		name = frappe.db.get_value(SALES_ORDER, name, "inter_company_order_reference")
		if not name:
			return None
	rows = frappe.db.sql(
		"""select line.sales_order, po.name as purchase_order, po.company as ours,
			supplier.represents_company as company
		from `tabPurchase Order Item` line join `tabPurchase Order` po on po.name = line.parent
		join `tabSupplier` supplier on supplier.name = po.supplier
		where po.name = %s and po.docstatus < 2 and supplier.is_internal_supplier = 1
			and coalesce(line.sales_order, '') != '' limit 1""",
		(name,),
		as_dict=True,
	)
	return _chain(rows[0]) if rows else None


# What is said
# ------------


def next_of(chain):
	"""The next press of a chain, for the person who looks: ``title``, ``why``, ``button`` or None, ``who``."""
	from cetech_commerce_bridge.guided import invoices

	them, us = chain.company, chain.ours
	if chain.step == CHECK:
		may = frappe.has_permission(SALES_ORDER, "submit", doc=chain.theirs.name)
		return frappe._dict(
			why=_(
				"{0}'s Sales Order {1} for these goods is a draft: it is checked and submitted first."
			).format(them, chain.theirs.name),
			button=_open(SALES_ORDER, chain.theirs.name, _("Check {0}'s Sales Order").format(them)),
			may=may,
			who=_("Whoever checks the Sales Orders of {0} does this.").format(them),
		)
	if chain.step in (WRITE, BOOK):
		return frappe._dict(
			why=_("Take the goods from {0}'s shelf. Its invoice to {1} takes them out of its stock.").format(
				them, us
			),
			button={
				"action": "make",
				"label": _("Make {0}'s invoice").format(them),
				"does": _("It opens the Sales Invoice, filled in. Nothing is booked until it is submitted."),
				"method": HERE + "invoice",
				"name": chain.theirs.name,
			}
			if chain.step == WRITE
			else _open(INVOICE, chain.invoice.name, _("Check and book {0}'s invoice").format(them)),
			may=invoices.writes() and _may_open(chain),
			who=_("Accounts make {0}'s invoice.").format(them),
		)
	if chain.step in (TAKE_IN, BOOK_IN):
		books = frappe.has_permission(BILL, "create") and frappe.has_permission(BILL, "submit")
		opens = _may_open(chain)
		return frappe._dict(
			why=_("{0}'s invoice {1} is booked. {2}'s Purchase Invoice puts the goods on the shelf.").format(
				them, chain.invoice.name, us
			),
			button={
				"action": "make",
				"label": _("Take the goods in for {0}").format(us),
				"does": _(
					"It opens the Purchase Invoice, filled in. Nothing is booked until it is submitted."
				),
				"method": HERE + "take_in",
				"name": chain.invoice.name,
			}
			if chain.step == TAKE_IN
			else _open(BILL, chain.bill.name, _("Finish taking the goods in for {0}").format(us)),
			may=bool(books and opens),
			# Somebody in accounts whose login is kept to one company reads why the press is not theirs.
			who=_(
				"Accounts take the goods in for {0}, with a login that covers {1} too: the bill starts from its invoice."
			).format(us, them)
			if books and not opens
			else _("Accounts take the goods in for {0}.").format(us),
		)
	return frappe._dict(
		why=_("They are ordered from {0} with Purchase Order {1} and not received yet.").format(
			them, chain.purchase_order
		),
		button=_open(PURCHASE_ORDER, chain.purchase_order, _("Open the Purchase Order")),
		may=frappe.has_permission(PURCHASE_ORDER, "read"),
		who=None,
	)


def _open(doctype, name, label):
	return {"action": "open", "label": label, "doctype": doctype, "name": name}


def say_so(card, sales_order, lights=()):
	"""The card of an order whose goods another company passes on: how far that is and its next press. False
	where nothing of the kind stands. ``lights``: other answers, light."""
	chain = standing([sales_order.name]).get(sales_order.name)
	if not chain:
		return False
	then = next_of(chain)
	card.update(
		tone="blue",
		case=CASE,
		title=_("{0} passes the goods on").format(chain.company),
		why=" ".join((then.why, _("Then this order can be packed."))),
		tip=None,
		mine=bool(then.may),
		who=None if then.may else then.who,
		buttons=([then.button] if then.may else [])
		+ [dict(button, minor=1) for button in (*lights, *(card.get("buttons") or [])) if button],
	)
	return True


def for_rows(sales_orders):
	"""``{Sales Order: words}`` for the rows of a list."""
	words = {
		CHECK: _("{0} passes the goods on: its Sales Order is to be checked"),
		WRITE: _("{0} passes the goods on: its invoice is to be made"),
		BOOK: _("{0} passes the goods on: its invoice is to be booked"),
		TAKE_IN: _("{0} passes the goods on: they are to be taken in"),
		BOOK_IN: _("{0} passes the goods on: they are to be taken in"),
		OTHERWISE: _("ordered from {0}"),
	}
	return {
		name: words[chain.step].format(chain.company) for name, chain in standing(list(sales_orders)).items()
	}


def home_group():
	"""What each person has to do so that such goods pass, for the first page (``orders.home_groups``): the
	order that waits longest first. None for whoever has no part in it."""
	from cetech_commerce_bridge.guided import invoices, orders

	if not (
		invoices.writes()
		or frappe.has_permission(BILL, "submit")
		or frappe.has_permission(SALES_ORDER, "submit")
	):
		return None
	waiting = frappe.db.sql(
		"""select line.sales_order, min(bo.order_number), min(bo.store_name) from `tabPurchase Order Item` line
		join `tabPurchase Order` po on po.name = line.parent
		join `tabSupplier` supplier on supplier.name = po.supplier
		join `tabBridge Store Order` bo on bo.sales_order = line.sales_order
		where po.docstatus = 1 and po.status != 'Closed' and po.per_received < 100
			and supplier.is_internal_supplier = 1
		group by line.sales_order order by min(po.creation) asc"""
	)
	chains = standing([row[0] for row in waiting])
	over = for_orders.taken_back(list(chains))
	words = {
		CHECK: _("Order {0}: check {1}'s Sales Order"),
		WRITE: _("Order {0}: make {1}'s invoice"),
		BOOK: _("Order {0}: check and book {1}'s invoice"),
		TAKE_IN: _("Order {0}: take the goods in from {1}"),
		BOOK_IN: _("Order {0}: finish taking the goods in from {1}"),
	}
	rows = []
	for name, number, shop in waiting:
		chain = chains.get(name)
		if not chain or chain.step == OTHERWISE or name in over:
			continue
		then = next_of(chain)
		if then.may:
			opens = _opens(chain)
			rows.append(
				orders._row(
					words[chain.step].format(number, chain.company),
					(shop, _("for {0}").format(chain.ours), opens[1]),
					*opens,
					make=then.button.get("method"),
				)
			)
	return orders._group(
		"between",
		_(
			"The goods of these orders are in the books of another of our companies. Its invoice takes them out of its stock, and the bill for it puts them on the shelf the order goes out of."
		),
		rows,
	)


def _may_open(chain):
	"""Whether this person may read what the next press starts from. A login kept to one company may not open
	the other one's invoice, and ERPNext would refuse the press."""
	doctype, name = _opens(chain)
	return bool(frappe.has_permission(doctype, "read", doc=name))


def _opens(chain):
	"""The document that the next press opens or starts from."""
	if chain.step == TAKE_IN:
		return INVOICE, chain.invoice.name
	return {
		CHECK: (SALES_ORDER, chain.theirs.name),
		WRITE: (SALES_ORDER, chain.theirs.name),
		BOOK: (INVOICE, chain.invoice and chain.invoice.name),
		BOOK_IN: (BILL, chain.bill and chain.bill.name),
	}[chain.step]


# On ERPNext's own forms
# ----------------------


def on_form(doctype, name, made_from=None):
	"""``(chain, card)`` for the Sales Order or the Sales Invoice of a company that passes goods on for an
	order; (None, None) for any other. ``made_from``: for an invoice that is not saved yet, its Sales Order."""
	chain = behind(SALES_ORDER, made_from) if made_from else behind(doctype, name)
	if not chain:
		return None, None
	if for_orders.taken_back([chain.sales_order]):
		return chain, _card(
			_("{0} was taken back").format(for_orders._called_by_name(chain.sales_order)),
			_(
				"The goods are not needed for it any more. If nothing is booked yet, cancel or delete this document, then cancel Purchase Order {0}. If the goods have passed already, they stay with {1}."
			).format(chain.purchase_order, chain.ours),
			None,
			tone="orange",
		)
	if made_from:
		return chain, _card(
			_("Save {0}'s invoice").format(chain.company),
			_(
				"It is filled in: the goods leave {0}'s stock with it, at the price between the companies."
			).format(chain.company),
			{
				"action": "save_here",
				"label": _("Save the draft invoice"),
				"does": _("Saving moves no goods and books nothing."),
			},
		)
	then = next_of(chain) if chain.step != OTHERWISE else None
	if not then:
		return chain, _card(
			_("The goods have passed to {0}").format(chain.ours)
			if chain.bill
			else _("They are for an order of {0}").format(chain.ours),
			_("Go on with the order they are for."),
			_back_to_the_order(chain),
			tone="green" if chain.bill else "blue",
		)
	button = then.button
	if then.may and button.get("action") == "open" and (button["doctype"], button["name"]) == (doctype, name):
		button = {
			"action": "submit_here",
			"label": _("Book it: the goods leave {0}").format(chain.company)
			if doctype == INVOICE
			else _("Submit {0}'s Sales Order").format(chain.company),
			"does": _("Compare the goods and their number with what you hand over first.")
			if doctype == INVOICE
			else _("It moves no goods and books no money."),
		}
	card = _card(_("{0} passes the goods on").format(chain.company), then.why, button if then.may else None)
	card["who"] = None if then.may else then.who
	return chain, card


def _card(title, why, button, tone="blue"):
	return {
		"tone": tone,
		"title": title,
		"why": why,
		"tip": None,
		"who": None,
		"buttons": [dict(button, ask=None)] if button else [],
	}


def _back_to_the_order(chain):
	return _open(SALES_ORDER, chain.sales_order, _("Go on with {0}").format(_the_order(chain.sales_order)))


def _the_order(sales_order):
	return for_orders._called_by_name(sales_order).replace("Order", "order", 1)


def on_bill(form):
	"""The line over the Purchase Invoice that takes such goods in, as ``bills.on_bill`` gives it, or None for
	any other bill between our companies."""
	from cetech_commerce_bridge.guided import bills
	from cetech_commerce_bridge.guided import requests as guided

	orders = [row.purchase_order for row in form.rows if row.purchase_order]
	chain = behind(PURCHASE_ORDER, orders[0]) if orders else None
	if not chain:
		return None
	who = _("Accounts take the goods in for {0}.").format(chain.ours)
	about = _("They come from {0} for {1}.").format(chain.company, _the_order(chain.sales_order))
	if form.docstatus == 1:
		return bills._task(
			_("The goods are on the shelf"),
			about,
			True,
			None,
			guided._open(
				SALES_ORDER,
				chain.sales_order,
				_("Go on with {0}").format(_the_order(chain.sales_order)),
				_("It can be packed now."),
			),
		)
	return bills._task(
		_("Save it, then take the goods in") if form.new else _("Take the goods in"),
		about,
		bool(frappe.has_permission(BILL, "submit")),
		who,
		{
			"kind": "save",
			"label": _("Save the draft bill"),
			"does": _("Saves it as a draft. Nothing is booked yet."),
		}
		if form.new
		else {
			"kind": "submit",
			"label": _("Take the goods in"),
			"does": _("Submits this Purchase Invoice: the goods stand on the shelf of {0}.").format(
				chain.ours
			),
		},
	)
