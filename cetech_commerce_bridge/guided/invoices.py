# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The customer's invoice of a shop's order: the last part of accounts, after the goods have left.

A web order was packed, sent and paid, and nothing asked for its invoice: the order's page said that
nothing more needed doing. Until a Sales Invoice is booked the sale is in no report, its VAT is owed by
nobody in the books, the payment stands as money a customer lent us, and a business whose goods the shop
sold does not find them in its report (found 27 Dec 2026; CETECH-ERPNext ADR-0011 has the shop company sell
every item on its own Sales Invoice). ERPNext knows it: a Delivery Note says how much of it was billed.
This module reads that and says what is next, for whoever books invoices:

- ``of_order``: where the invoice of one order stands. ``task``: what is to be done about it, for the
  person who looks. Both are read by the order's steps and card (guided/orders.py).
- ``rows``: the list on the first page.
- ``invoice_for``, ``payment_for``: ERPNext's own Sales Invoice from a Delivery Note, its credit note from
  goods that came back, and the payment of what is still open. Filled in, never saved.
- ``on_invoice``, ``new_invoice``, ``new_payment``: what the line over those forms says.

It holds no rule and stores nothing. Who may write and book is ERPNext's own right (Accounts User), and the
store app books no invoice. What an order's parts carry of its taxes and delivery fee is worked out in
order_parts.py when the invoice is saved.
"""

from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.utils import cint, flt, format_date, getdate, nowdate

from cetech_commerce_bridge import own_limits
from cetech_commerce_bridge.amounts import amount_said
from cetech_commerce_bridge.guided import once
from cetech_commerce_bridge.order_parts import share_fixed_amounts

SALES_ORDER, NOTE, INVOICE, PAYMENT = "Sales Order", "Delivery Note", "Sales Invoice", "Payment Entry"
ORDER = "Bridge Store Order"
MAKE_INVOICE = "cetech_commerce_bridge.guided.invoices.invoice_for"
MAKE_FROM_ORDER = "cetech_commerce_bridge.guided.invoices.invoice_for_services"
MAKE_CREDIT = "cetech_commerce_bridge.guided.invoices.credit_for"
MAKE_PAYMENT = "cetech_commerce_bridge.guided.invoices.payment_for"
# ERPNext's own statuses of a submitted Delivery Note that no invoice holds all of.
NOT_BILLED = ("To Bill", "Partially Billed")
# A Sales Order in one of these takes no invoice: ERPNext refuses it.
STANDS_STILL = ("Closed", "On Hold")
TINY = 1e-6
A_PESEWA = 0.005
MOST_LOOKED_AT = 500


def writes():
	"""Whether this person writes customers' invoices: ERPNext's own right. A cashier holds it for the till
	only (``tills.refuse_desk_invoice_for_cashier``)."""
	from cetech_commerce_bridge import tills

	return bool(
		frappe.has_permission(INVOICE, "create")
		and frappe.has_permission(INVOICE, "submit")
		# What an invoice is written from. A till's role may write invoices and read no delivery.
		and frappe.has_permission(NOTE, "read")
		and not tills.is_cashier_only()
	)


# Which ones
# ----------


def to_write(notes):
	"""Those of these Delivery Notes that hold goods no invoice counts yet, in their order. ERPNext's own
	share billed is not enough: goods that came back before the invoice are never invoiced."""
	left = _left(notes)
	return [name for name in notes if left.get(name, (0, 0))[0] > TINY]


def to_credit(returns):
	"""Those of these returns (Delivery Notes with Is Return) whose goods an invoice counts and no credit
	note took off yet. Once a credit note was written for money without goods, the next ones follow the
	money (``money_back``), so that nothing is given back twice when the goods come after it."""
	if not returns:
		return []
	against = dict(
		frappe.get_all(NOTE, filters={"name": ("in", returns)}, fields=["name", "return_against"], as_list=1)
	)
	left = _left(sorted(set(filter(None, against.values()))))
	credited = set(
		frappe.get_all(
			INVOICE + " Item",
			filters={"delivery_note": ("in", returns), "docstatus": ("<", 2)},
			pluck="delivery_note",
		)
	)
	return [
		name
		for name in returns
		if name not in credited
		and left.get(against.get(name), (0, 0))[1] > TINY
		and not any(_money_only(invoice) for invoice in _invoices_of(against[name]))
	]


def _money_only(invoice):
	"""Whether a booked credit note took money off this invoice without goods (``_only``)."""
	return bool(
		frappe.db.sql(
			"""select 1 from `tabSales Invoice Item` line join `tabSales Invoice` si on si.name = line.parent
			where si.return_against = %s and si.docstatus = 1 and si.is_return = 1
			and coalesce(line.item_code, '') = '' limit 1""",
			(invoice,),
		)
	)


def _left(notes):
	"""``{Delivery Note: (pieces no invoice counts yet, pieces an invoice counts and that came back)}``.

	Money given back without the goods (a credit note made from the invoice) does not ask for the invoice
	again, though ERPNext then calls the delivery partly billed."""
	if not notes:
		return {}
	rows = frappe.db.sql(
		"""select line.name, line.parent, line.qty * coalesce(nullif(line.conversion_factor, 0), 1)
		from `tabDelivery Note Item` line where line.parent in %s""",
		(tuple(notes),),
	)
	names = [row[0] for row in rows]
	came_from, came_back, billed, stands = {}, {}, {}, {}
	for back, origin, pieces in frappe.db.sql(
		"""select line.name, line.dn_detail, -line.qty * coalesce(nullif(line.conversion_factor, 0), 1)
		from `tabDelivery Note Item` line join `tabDelivery Note` dn on dn.name = line.parent
		where dn.docstatus = 1 and dn.is_return = 1 and line.dn_detail in %s""",
		(tuple(names) or ("",),),
	):
		came_from[back] = origin
		came_back[origin] = came_back.get(origin, 0) + flt(pieces)
	for detail, sold, pieces in frappe.db.sql(
		"""select line.dn_detail, sum(greatest(line.qty, 0) * coalesce(nullif(line.conversion_factor, 0), 1)),
			sum(line.qty * coalesce(nullif(line.conversion_factor, 0), 1))
		from `tabSales Invoice Item` line join `tabSales Invoice` si on si.name = line.parent
		where si.docstatus = 1 and line.dn_detail in %s group by line.dn_detail""",
		(tuple([*names, *came_from]) or ("",),),
	):
		# A credit note's rows name the goods that came back, with a minus before their number.
		origin = came_from.get(detail, detail)
		billed[origin] = billed.get(origin, 0) + flt(sold)
		stands[origin] = stands.get(origin, 0) + flt(pieces)
	found = {}
	for name, note, sent in rows:
		kept = flt(sent) - flt(came_back.get(name))
		write, credit = found.get(note, (0, 0))
		found[note] = (
			write + max(kept - flt(billed.get(name)), 0),
			credit + max(flt(stands.get(name)) - kept, 0),
		)
	return found


# One order
# ---------


def of_order(sales_order, notes=(), returns=()):
	"""Where the customer's invoice of one order stands: ``drafts`` and ``booked`` (Sales Invoices and
	credit notes, oldest first), ``to_write`` and ``to_credit`` (Delivery Notes), and ``services``: an
	order with nothing to deliver, whose invoice is made from the Sales Order itself.

	``sales_order``: its row as guided/orders.py read it. ``notes``, ``returns``: its submitted Delivery
	Notes and the submitted returns against them, by name."""
	found = frappe._dict(drafts=[], booked=[], to_write=[], to_credit=[], services=False)
	if not sales_order or sales_order.docstatus != 1:
		return found
	names = set(
		frappe.get_all(
			INVOICE + " Item",
			filters={"sales_order": sales_order.name, "docstatus": ("<", 2)},
			pluck="parent",
		)
	)
	delivered = [*notes, *returns]
	held = set()
	if delivered:
		for row in frappe.get_all(
			INVOICE + " Item",
			filters={"delivery_note": ("in", delivered), "docstatus": ("<", 2)},
			fields=["parent", "delivery_note", "docstatus"],
		):
			names.add(row.parent)
			if not row.docstatus:
				held.add(row.delivery_note)
	if names:
		rows = frappe.get_all(
			INVOICE,
			filters={"name": ("in", list(names))},
			fields=[
				"name",
				"docstatus",
				"is_return",
				"return_against",
				"posting_date",
				"outstanding_amount",
				"grand_total",
				"rounded_total",
				"currency",
				"company",
				"customer",
				"creation",
			],
			order_by="creation asc",
		)
		found.drafts = [row for row in rows if row.docstatus == 0]
		found.booked = [row for row in rows if row.docstatus == 1]
	# ERPNext takes no invoice for a Sales Order that is on hold or closed, and takes a credit note.
	stands_still = sales_order.status in STANDS_STILL
	if notes and not stands_still:
		open_ = set(
			frappe.get_all(
				NOTE, filters={"name": ("in", list(notes)), "status": ("in", NOT_BILLED)}, pluck="name"
			)
		)
		found.to_write = [
			name for name in to_write([name for name in notes if name in open_]) if name not in held
		]
	if returns:
		found.to_credit = [name for name in to_credit(list(returns)) if name not in held]
	if (
		cint(sales_order.skip_delivery_note)
		and flt(sales_order.per_billed) < 100
		and not (found.drafts or stands_still)
	):
		found.services = True
	return found


def pays_the_order(payment, facts):
	"""The invoice a draft Payment Entry should name, or None: every line of the Sales Order it names is
	invoiced already, and ERPNext takes no payment against such an order."""
	if not facts.sales_order or flt(facts.sales_order.per_billed) < 100:
		return None
	if not frappe.db.exists(
		PAYMENT + " Reference",
		{"parent": payment, "reference_doctype": SALES_ORDER, "reference_name": facts.sales_order.name},
	):
		return None
	return next((row.name for row in facts.invoices.booked if _is_open(row)), None)


def _is_open(row):
	return not cint(row.is_return) and flt(row.outstanding_amount) > A_PESEWA


def done(found, delivered):
	"""Whether everything of the order that left is invoiced, and nothing of it is still to leave."""
	return bool(
		found.booked
		and delivered
		and not (found.drafts or found.to_write or found.to_credit or found.services)
	)


def money_back(order, found):
	"""``(invoice, amount)`` where the shop gave money back on this order and its invoices still count it as
	sold; else None. Without the goods coming back nothing else in ERPNext tells of it. It does not matter
	whether the refund came before the invoice or after it, nor who looked at it first: until 27 Dec 2026 it
	was asked for only while the order waited for a person, and an invoice written after that stood too high.
	Whoever presses Dealt With by Hand on the order has said that it is done, so there only what an invoice
	still asks of the customer counts: nobody has written it down in any way.

	What the invoices may count is what the customer paid less what went back. So goods that came back before
	the invoice, and a Sales Order that was lowered for the refund, ask for nothing."""
	if flt(order.refunded_total) <= A_PESEWA:
		return None
	credited = {}
	for row in found.booked:
		if cint(row.is_return):
			credited[row.return_against] = credited.get(row.return_against, 0) + abs(total(row))
	missing = flt(order.refunded_total) - sum(credited.values())
	if flt(order.total) > 0:
		counted = sum(total(row) for row in found.booked if not cint(row.is_return)) - sum(credited.values())
		missing = min(missing, counted - (flt(order.total) - flt(order.refunded_total)))
	left = [
		(total(row) - credited.get(row.name, 0), row.name)
		for row in found.booked
		if not cint(row.is_return)
		and total(row) - credited.get(row.name, 0) > A_PESEWA
		and (order.intake_state != "Dealt With by Hand" or flt(row.outstanding_amount) > missing - A_PESEWA)
	]
	if missing <= A_PESEWA or not left:
		return None
	return max(left)[1], missing


def _standing(sales_order):
	"""``of_order`` for a Sales Order by its name: its invoices, its credit notes and what is to credit."""
	notes = frappe.get_all(
		NOTE + " Item", filters={"against_sales_order": sales_order, "docstatus": 1}, pluck="parent"
	)
	backs = frappe.get_all(
		NOTE, filters={"name": ("in", notes or [""]), "is_return": 1, "docstatus": 1}, pluck="name"
	)
	return of_order(frappe._dict(name=sales_order, docstatus=1, status="", per_billed=100), [], backs)


def _owed_on(order, facts):
	"""A booked credit note of this order whose money the shop says it gave back, where the order's payment is
	in the books: until the money that went back is written down too, the books say that it is still here."""
	if flt(order.refunded_total) <= A_PESEWA or not facts.payment or facts.payment.docstatus != 1:
		return None
	return next(
		(
			row
			for row in facts.invoices.booked
			if cint(row.is_return) and flt(row.outstanding_amount) < -A_PESEWA
		),
		None,
	)


def refund_is_in_the_books(order, facts):
	"""Where the shop gave money back and a person is still to answer it: what ERPNext shows of it, in a
	sentence, once nothing of it is left to do for the invoices. Else None."""
	found = facts.invoices
	given = flt(order.refunded_total)
	if given <= A_PESEWA or found.to_credit or found.drafts or money_back(order, found):
		return None
	credits = [row.name for row in found.booked if cint(row.is_return)]
	amount = _money(given, order.currency)
	if credits:
		return _("The shop gave back {0}, and credit note {1} takes it off the invoice.").format(
			amount, ", ".join(credits)
		)
	if facts.get("back") == "came_back_and_closed":
		return _(
			"The shop gave back {0}. What came back is not sent again, and no invoice counts it."
		).format(amount)
	return None


def total(row):
	return flt(row.rounded_total) or flt(row.grand_total)


def task(order, facts):
	"""What is to be done about the customer's invoice of this order, or None: ``mine`` (this person does
	it), ``card``, ``sentence`` (for everybody else) and ``note``, a few words for the order's step.

	While an order waits for a person at the shop's end (a payment that needs checking, a cancellation, a
	refund) no invoice is written: what is decided there comes first. What came back or was given back is
	part of deciding it, so its credit note is asked for all the same. And no invoice is asked for while the
	payment is a draft: a payment that is booked first is taken off the invoice by itself."""
	found = facts.invoices
	stands = order.intake_state == "Needs a Person" or facts.get("withdrawn")
	drafts = [row for row in found.drafts if cint(row.is_return) or not stands]
	mine = writes()
	unbooked = facts.payment and facts.payment.docstatus == 0
	if drafts:
		draft = drafts[0]
		credit = cint(draft.is_return)
		return _task(
			mine,
			_("Book the credit note") if credit else _("Book the customer's invoice"),
			_("Its draft {0} is made. Check it, then submit it.").format(draft.name),
			{
				"action": "open",
				"label": _("Check and book the credit note") if credit else _("Check and book the invoice"),
				"doctype": INVOICE,
				"name": draft.name,
				"ask": None,
				"does": _("It opens the draft. Nothing is booked until you submit it."),
			},
			_("Accounts check the draft {0} and book it.").format(draft.name),
			_("its draft is made"),
		)
	if found.to_credit:
		back = found.to_credit[0]
		return _task(
			mine,
			_("Write the credit note for what came back"),
			_("Goods came back with {0}, and an invoice still counts them as sold.").format(back),
			_make(
				MAKE_INVOICE,
				back,
				_("Write the credit note"),
				_(
					"It opens a new credit note with the goods that came back. Nothing is booked until it is submitted."
				),
			),
			_("Accounts write a credit note for the goods that came back."),
			_("a credit note is still to write"),
			_("Its credit note is still to write."),
		)
	if given := money_back(order, found):
		return _task(
			mine,
			_("Write the credit note for the money that went back"),
			_("The shop gave back {0}, and invoice {1} still counts it as sold.").format(
				_money(given[1], order.currency), given[0]
			),
			_make(
				MAKE_CREDIT,
				given[0],
				_("Write the credit note"),
				_(
					"It opens a new credit note filled in with what was given back. Nothing is booked until it is submitted."
				),
			),
			_("Accounts write a credit note for the {0} that the shop gave back.").format(
				_money(given[1], order.currency)
			),
			_("a credit note is still to write"),
			_("Its credit note is still to write."),
		)
	if owed := _owed_on(order, facts):
		amount = _money(owed.outstanding_amount, owed.currency)
		return {
			"mine": _pays(),
			"card": _card(
				_("Write down the money that went back"),
				_(
					"The shop gave back {0}. Credit note {1} still says that {2} is owed to the customer."
				).format(_money(order.refunded_total, order.currency), owed.name, amount),
				_payment_buttons(owed, _begun(owed.name), _("Write down the money that went back")),
			),
			"sentence": _("Accounts write down the {0} that went back to the customer.").format(amount),
			"note": _("the money that went back is still to write down"),
			"left": _("The money that went back is still to write down."),
		}
	if stands or unbooked:
		return None
	if not (found.to_write or found.services):
		return _money_to_come(facts)
	if found.to_write:
		note = found.to_write[0]
		return _task(
			mine,
			_("Write the customer's invoice"),
			_(
				"The goods left with Delivery Note {0}. Until their invoice is booked, this sale and its VAT are not in the books."
			).format(note),
			_make(
				MAKE_INVOICE,
				note,
				_("Write the customer's invoice"),
				_(
					"It opens a new Sales Invoice with these goods filled in. Nothing is booked until it is submitted."
				),
			),
			_("Accounts write the customer's invoice for the goods that left."),
			_("still to write"),
		)
	return _task(
		mine,
		_("Write the customer's invoice"),
		_(
			"There is nothing to deliver on this order. Until its invoice is booked, this sale and its VAT are not in the books."
		),
		_make(
			MAKE_FROM_ORDER,
			facts.sales_order.name,
			_("Write the customer's invoice"),
			_(
				"It opens a new Sales Invoice filled in from the Sales Order. Nothing is booked until it is submitted."
			),
		),
		_("Accounts write the customer's invoice."),
		_("still to write"),
	)


def _money_to_come(facts):
	"""The booked invoice that has money still to come in, as a task, or None: paid at the door, or paid in a
	way that the store app makes no payment for."""
	invoice = next((row for row in facts.invoices.booked if _is_open(row)), None)
	if not invoice:
		return None
	left = _("{0} is still to come in.").format(_money(invoice.outstanding_amount, invoice.currency))
	return {
		"mine": _pays(),
		"card": _booked_invoice(invoice, facts),
		"sentence": _("Accounts write down the payment once the money is there."),
		"note": left.rstrip("."),
		"waits": _("for its money"),
		"left": left,
	}


def _task(mine, title, why, button, sentence, note, left=None):
	card = {"tone": "blue", "title": title, "why": why, "tip": None, "who": None, "buttons": [button]}
	return {"mine": mine, "card": card, "sentence": sentence, "note": note, "left": left}


def _make(method, name, label, does, minor=0):
	return {
		"action": "make",
		"method": method,
		"name": name,
		"label": label,
		"ask": None,
		"does": does,
		"minor": minor,
	}


# What the presses open
# ---------------------


@frappe.whitelist()
def invoice_for(source_name, target_doc=None):
	"""ERPNext's own Sales Invoice from a Delivery Note, or its credit note from goods that came back. Not
	saved: a person compares it with the order."""
	from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

	note = frappe.get_doc(NOTE, source_name)
	note.check_permission("read")
	frappe.has_permission(INVOICE, "create", throw=True)
	if begun := once.draft(INVOICE, _draft_with("delivery_note", source_name)):
		return begun
	if not (to_credit([note.name]) if note.is_return else to_write([note.name])):
		once.done_already(note.name)
	invoice = make_sales_invoice(source_name, target_doc)
	if note.is_return:
		_against(invoice, note.return_against)
		return invoice
	return _payment_taken_off(invoice)


@frappe.whitelist()
def invoice_for_services(source_name, target_doc=None):
	"""The same from the Sales Order, for an order with nothing to deliver."""
	from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

	order = frappe.get_doc(SALES_ORDER, source_name)
	order.check_permission("read")
	frappe.has_permission(INVOICE, "create", throw=True)
	if begun := once.draft(INVOICE, _draft_with("sales_order", source_name)):
		return begun
	if flt(order.per_billed) >= 100:
		once.done_already(order.name)
	return _payment_taken_off(make_sales_invoice(source_name, target_doc))


def _draft_with(field, name):
	"""The draft invoice or credit note that holds this Delivery Note or Sales Order already."""
	return frappe.db.get_value(INVOICE + " Item", {field: name, "docstatus": 0}, "parent")


def _payment_taken_off(invoice):
	"""ERPNext's own two boxes: what was paid for this very order is taken off the invoice when it is saved.
	A payment for another order of the same customer is not. The invoice first gets the taxes and charges it
	is saved with (order_parts.py): ERPNext refuses one that is smaller than the payment taken off it."""
	share_fixed_amounts(invoice)
	invoice.run_method("calculate_taxes_and_totals")
	invoice.update({"allocate_advances_automatically": 1, "only_include_allocated_payments": 1})
	invoice.set_advances()
	invoice.run_method("calculate_taxes_and_totals")
	return invoice


def _against(note, delivered):
	"""Which invoice the credit note takes something off. Where that invoice is still to be paid, less is
	paid for it; where it was paid, the customer is owed the money."""
	invoices = _invoices_of(delivered)
	if len(invoices) != 1:
		return
	note.return_against = invoices[0]
	note.update_outstanding_for_self = _owes_the_customer(note, invoices[0])
	# ERPNext looks for each row on the invoice it is against, by the invoice's own row. The credit note
	# names the goods that came back, so the way leads over the row they were delivered with.
	came_from = dict(
		frappe.get_all(
			NOTE + " Item",
			filters={"name": ("in", [row.dn_detail for row in note.items if row.dn_detail])},
			fields=["name", "dn_detail"],
			as_list=1,
		)
	)
	billed = {
		(row.dn_detail, row.uom): row.name
		for row in frappe.get_all(
			INVOICE + " Item", filters={"parent": invoices[0]}, fields=["name", "dn_detail", "uom"]
		)
	}
	for row in note.items:
		row.sales_invoice_item = billed.get((came_from.get(row.dn_detail), row.uom))


def _invoices_of(note):
	"""The submitted invoices that count goods of this delivery."""
	if not note:
		return []
	return frappe.db.sql(
		"""select distinct si.name from `tabSales Invoice` si
		join `tabSales Invoice Item` line on line.parent = si.name
		where line.delivery_note = %s and si.docstatus = 1 and si.is_return = 0 order by si.name asc""",
		(note,),
		pluck=True,
	)


@frappe.whitelist()
def credit_for(source_name, target_doc=None):
	"""ERPNext's own credit note from an invoice, for money that the shop gave back without goods. Its total is
	what was given back: the lines, the delivery fee and the taxes each carry the same part of it. A person
	checks it, and may change it where the money was for one product only."""
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

	frappe.get_doc(INVOICE, source_name).check_permission("read")
	frappe.has_permission(INVOICE, "create", throw=True)
	started = frappe.db.get_value(INVOICE, {"return_against": source_name, "docstatus": 0}, "name")
	if begun := once.draft(INVOICE, started):
		return begun
	order = _the_order_of(source_name)
	amount = order and _still_to_credit(source_name, order)
	if order and not amount:
		once.done_already(source_name)
	note = make_sales_return(source_name, target_doc)
	# The goods stay with the customer, and what was delivered stays invoiced.
	note.update_billed_amount_in_delivery_note = 0
	if amount:
		_only(note, amount)
	note.update_outstanding_for_self = _owes_the_customer(note, source_name)
	return note


def _the_order_of(invoice):
	"""The shop's order this invoice is for, or None where it is for several, or for none of a shop."""
	orders = frappe.get_all(
		INVOICE + " Item",
		filters={"parent": invoice, "sales_order": ("is", "set")},
		pluck="sales_order",
		distinct=True,
	)
	if len(orders) != 1:
		return None
	return frappe.db.get_value(
		ORDER,
		{"sales_order": orders[0]},
		["sales_order", "intake_state", "refunded_total", "total"],
		as_dict=True,
	)


def _still_to_credit(invoice, order):
	"""How much of the money the shop gave back this invoice still counts as sold, or None."""
	given = money_back(order, _standing(order.sales_order))
	return given[1] if given and given[0] == invoice else None


def _only(note, amount):
	"""The credit note is lowered to ``amount``, its VAT and delivery fee in the same part as its goods.

	ERPNext counts every product on a credit note as brought back, and refuses the credit note for goods
	that do come back later. So the money stands on a row of its own, without the product."""
	whole = abs(total(note))
	if amount >= whole - A_PESEWA:
		return
	part = amount / whole
	worth = {}
	for row in note.items:
		key = (row.income_account, row.cost_center)
		worth.setdefault(key, [row, 0])[1] += abs(flt(row.qty) * flt(row.rate)) * part
	note.set("items", [])
	words = _("Money given back, the goods stay with the customer")
	for (income, centre), (row, value) in worth.items():
		note.append(
			"items",
			{
				"item_name": words,
				"description": words,
				"qty": -1,
				"uom": row.uom,
				"conversion_factor": 1,
				"rate": flt(value, 2),
				"income_account": income,
				"cost_center": centre,
				"sales_order": row.sales_order,
			},
		)
	fixed = [row for row in note.get("taxes") or [] if row.charge_type == "Actual"]
	for row in fixed:
		row.tax_amount = flt(flt(row.tax_amount) * part, 2)
	note.ignore_pricing_rule = 1
	note.run_method("calculate_taxes_and_totals")
	left = flt(amount - abs(total(note)), 2)
	if left and fixed:
		# Rounding leaves a pesewa or two: on the delivery fee where there is one, not on the VAT.
		fee = next(
			(
				row
				for row in fixed
				if frappe.get_cached_value("Account", row.account_head, "account_type") != "Tax"
			),
			fixed[0],
		)
		fee.tax_amount = flt(fee.tax_amount) - left
		note.run_method("calculate_taxes_and_totals")


def _owes_the_customer(note, invoice):
	"""Whether the money of a credit note is owed to the customer, because their invoice was paid. Where more
	than that is still open on the invoice, the credit note makes the invoice lower instead."""
	open_amount = flt(frappe.db.get_value(note.doctype, invoice, "outstanding_amount"))
	return int(abs(total(note)) > open_amount + A_PESEWA)


def drop_void_advice(doc, method=None):
	"""On every save and submit of a credit note ERPNext opens a window that says to untick "Update Outstanding
	for Self" if the invoice is to be made lower. Where that invoice was paid there is nothing to make lower,
	and ERPNext ticks the box again: following the advice changes nothing, and the window stands before the
	next step. The same for a debit note against a supplier's bill that was paid."""
	if not (cint(doc.get("is_return")) and doc.return_against and cint(doc.update_outstanding_for_self)):
		return
	if not _owes_the_customer(doc, doc.return_against):
		return
	named = frappe.bold(_("Update Outstanding for Self"))
	frappe.local.message_log = [
		row for row in frappe.local.message_log or [] if named not in str(row.get("message"))
	]


@frappe.whitelist()
def payment_for(source_name, target_doc=None):
	"""ERPNext's own Payment Entry for an invoice that is not paid, or for money that goes back. Money that
	goes back is filled in as leaving the account it had come into; a person may choose another."""
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	if begun := once.draft(PAYMENT, _begun(source_name)):
		return begun
	if abs(flt(frappe.db.get_value(INVOICE, source_name, "outstanding_amount"))) <= A_PESEWA:
		once.done_already(source_name)
	came = _came_into(source_name) if frappe.db.get_value(INVOICE, source_name, "is_return") else None
	payment = get_payment_entry(INVOICE, source_name, bank_account=came and came.paid_to)
	if came and not payment.mode_of_payment:
		payment.mode_of_payment = came.mode_of_payment
	return payment


def _came_into(credit_note):
	"""``paid_to`` and ``mode_of_payment`` of the booked payment of the order this credit note is for."""
	orders = frappe.get_all(
		INVOICE + " Item",
		filters={"parent": credit_note, "sales_order": ("is", "set")},
		pluck="sales_order",
		distinct=True,
	)
	payment = orders and frappe.db.get_value(
		ORDER, {"sales_order": ("in", orders), "payment_entry": ("is", "set")}, "payment_entry"
	)
	if not payment:
		return None
	return frappe.db.get_value(
		PAYMENT,
		{"name": payment, "docstatus": 1, "payment_type": "Receive"},
		["paid_to", "mode_of_payment"],
		as_dict=True,
	)


def went_back(facts):
	"""The booked Payment Entries that wrote down money which went back on this order's credit notes."""
	credits = [row.name for row in facts.invoices.booked if cint(row.is_return)]
	if not credits:
		return []
	return frappe.get_all(
		PAYMENT,
		filters=[
			["Payment Entry", "docstatus", "=", 1],
			["Payment Entry", "payment_type", "=", "Pay"],
			["Payment Entry Reference", "reference_doctype", "=", INVOICE],
			["Payment Entry Reference", "reference_name", "in", credits],
		],
		fields=["name", "creation"],
		distinct=True,
	)


@frappe.whitelist(methods=["POST"])
def take_it_off_the_invoice(payment):
	"""A draft Payment Entry that names a Sales Order whose goods are all invoiced names the open invoices of
	that order instead, oldest first. It stays a draft: a person checks it and books it."""
	doc = frappe.get_doc(PAYMENT, payment)
	doc.check_permission("write")
	if doc.docstatus != 0:
		frappe.throw(_("This payment is booked already. Nothing was changed."))
	orders = [row.reference_name for row in doc.references if row.reference_doctype == SALES_ORDER]
	billed = frappe.get_all(
		INVOICE + " Item",
		filters={"sales_order": ("in", orders or [""]), "docstatus": 1},
		pluck="parent",
		distinct=True,
	)
	open_ = [
		row
		for row in frappe.get_all(
			INVOICE,
			filters={
				"name": ("in", billed or [""]),
				"docstatus": 1,
				"company": doc.company,
				"customer": doc.party,
			},
			fields=["name", "is_return", "outstanding_amount"],
			order_by="posting_date asc, creation asc",
		)
		if _is_open(row)
	]
	if not open_:
		frappe.throw(_("No invoice of this order is open. Nothing was changed."))
	left = sum(flt(row.allocated_amount) for row in doc.references if row.reference_doctype == SALES_ORDER)
	others = [row for row in doc.references if row.reference_doctype != SALES_ORDER]
	doc.set("references", others)
	for row in open_:
		amount = flt(min(left, flt(row.outstanding_amount)), 2)
		if amount <= 0:
			break
		doc.append(
			"references",
			{"reference_doctype": INVOICE, "reference_name": row.name, "allocated_amount": amount},
		)
		left -= amount
	doc.save()
	return doc.name


# The line over the forms
# -----------------------


def _button(action, label, does, **more):
	return {"action": action, "label": label, "ask": None, "does": does, **more}


def _card(title, why, buttons=(), tone="blue", tip=None, who=None):
	return {"tone": tone, "title": title, "why": why, "tip": tip, "who": who, "buttons": list(buttons)}


def _money(amount, currency):
	return amount_said(abs(flt(amount)), currency)


def _day(value):
	return format_date(getdate(value), "d MMM yyyy")


def new_invoice(delivered, sent_on=None):
	"""The card over a Sales Invoice that was just made and is not saved yet. ``delivered``: the Delivery
	Note, or None for an order with nothing to deliver; ``sent_on``: the day the goods left."""
	return _card(
		_("Check the goods, then save the invoice"),
		_(
			"The goods, prices and taxes are filled in as the shop sold them, and a payment that is booked for this order is taken off by itself. Change no price here."
		),
		[_button("save_here", _("Save the invoice"), _("It is a draft. Nothing is booked yet."))],
		tip=_(
			"These goods left on {0}, in an earlier month. Should the sale count in that month? Tick Edit Posting Date and Time and write that day."
		).format(_day(sent_on))
		if delivered and sent_on and _in_an_earlier_month(sent_on)
		else None,
	)


def _in_an_earlier_month(day):
	day, today = getdate(day), getdate(nowdate())
	return (day.year, day.month) < (today.year, today.month)


def new_credit(goods, invoice, order):
	"""The card over a credit note that was just made and is not saved yet. ``goods``: the return its lines
	come from, or None where money was given back without goods."""
	fee = _("The delivery fee was not given back? Type 0 in its row under Taxes and Charges before you save.")
	save = [_button("save_here", _("Save the credit note"), _("It is a draft. Nothing is booked yet."))]
	if goods:
		return _card(
			_("Check what came back, then save the credit note"),
			_(
				"The goods of {0} are filled in with a minus before their number. Their share of the VAT and of the delivery fee is worked out when you save."
			).format(goods),
			save,
			tip=fee,
		)
	return _card(
		_("Check the credit note, then save it"),
		_(
			"The shop gave back {0} on this order in all. What invoice {1} still counts of it is filled in: the goods, the delivery fee and the VAT each carry their part, and the goods stay with the customer."
		).format(_money(order.refunded_total, order.currency), invoice),
		save,
		tip=_(
			"Are the goods coming back? Then leave this page and wait until they are booked back into stock: the credit note is made from that return."
		),
	)


def new_payment(comes):
	"""The card over a Payment Entry that was just made from an invoice and is not saved yet."""
	return _card(
		_("Check the amount and the account the money came to, then save")
		if comes
		else _("Check the amount and the account the money left, then save"),
		_("The customer and the invoice are filled in. The account is under Account Paid To.")
		if comes
		else _(
			"The customer and the credit note are filled in. The account is under Account Paid From. Nothing is sent from here: the shop or the bank gives the money back."
		),
		[_button("save_here", _("Save the payment"), _("It is a draft. Nothing is booked yet."))],
		tip=_(
			"For a bank account ERPNext asks for Cheque/Reference No and its date: write the reference of the payment."
		)
		if comes
		else _(
			"For a bank account ERPNext asks for Cheque/Reference No: write the reference of the refund, as the payment service, the bank or the phone shows it."
		),
	)


def on_invoice(name, order, facts):
	"""The card over a saved Sales Invoice of this order, or None where the order's own card says it."""
	doc = frappe.db.get_value(
		INVOICE,
		name,
		[
			"docstatus",
			"is_return",
			"return_against",
			"grand_total",
			"rounded_total",
			"outstanding_amount",
			"currency",
			"company",
			"customer",
			"customer_name",
			"update_outstanding_for_self",
		],
		as_dict=True,
	)
	if not doc or doc.docstatus == 2:
		return None
	doc.name = name
	# The total on a draft is written before ERPNext looks for the payments: its rows tell what is taken off.
	doc.total_advance = sum(
		flt(amount)
		for amount in frappe.get_all(
			INVOICE + " Advance", filters={"parent": name, "parenttype": INVOICE}, pluck="allocated_amount"
		)
	)
	doc.amount = flt(doc.rounded_total) or flt(doc.grand_total)
	if doc.docstatus == 0:
		return _draft_credit(doc, order, facts) if doc.is_return else _draft_invoice(doc, order, facts)
	if doc.is_return:
		return _booked_credit(doc, order)
	found = facts.invoices
	if not found.drafts and not found.to_credit and (given := money_back(order, found)):
		if given[0] == doc.name:
			owed = task(order, facts)
			if not owed["mine"]:
				owed["card"].update(who=owed["sentence"], buttons=[])
			return owed["card"]
	return _booked_invoice(doc, facts)


def _draft_invoice(doc, order, facts):
	mine = writes()
	payment = facts.payment
	if payment and payment.docstatus == 0 and frappe.has_permission(PAYMENT, "submit", doc=payment.name):
		return _card(
			_("Book the payment before this invoice"),
			_(
				"The payment of this order is still a draft. Once it is booked, this invoice takes it off by itself and nothing is left open."
			),
			[
				_button(
					"open",
					_("Check and book the payment"),
					_("It opens the draft Payment Entry. Come back here with the browser's back button."),
					doctype=PAYMENT,
					name=payment.name,
				)
			],
		)
	open_amount = doc.amount - flt(doc.total_advance)
	if open_amount <= A_PESEWA:
		paid = _("It is paid: nothing stays open.")
	elif flt(doc.total_advance) > A_PESEWA:
		paid = _("{0} was paid and is taken off. {1} stays open.").format(
			_money(doc.total_advance, doc.currency), _money(open_amount, doc.currency)
		)
	else:
		paid = _("No payment for this order is booked, so all of it stays open.")
	credited = sum(abs(total(row)) for row in facts.invoices.booked if cint(row.is_return))
	if A_PESEWA < open_amount <= flt(order.refunded_total) - credited + A_PESEWA:
		paid += " " + _(
			"The shop gave that money back, so the customer does not owe it: once this invoice is booked, this line asks for the credit note."
		)
	over = _over(doc, facts)
	return _card(
		_("Check the amount, then book the invoice"),
		" ".join(
			(
				_("This invoice is for {0}. The Sales Order is for {1}.").format(
					_money(doc.amount, doc.currency), _money(facts.sales_order.grand_total, doc.currency)
				),
				paid,
			)
		),
		[
			_button(
				"submit_here",
				_("Book the invoice"),
				_(
					"It submits this invoice: the sale and its VAT are in the books. Nothing is sent to the customer."
				),
			)
		]
		if mine
		else [],
		tone="orange" if over else "blue",
		tip=_(
			"With what is invoiced already this is {0} more than the order. Check the quantities and the rows under Taxes and Charges before you book it."
		).format(_money(over, doc.currency))
		if over
		else None,
		who=None if mine else _("Accounts check it and submit it."),
	)


def _over(doc, facts):
	"""How much more than the Sales Order this draft and the booked invoices come to, or 0."""
	booked = sum(
		flt(row.rounded_total) or flt(row.grand_total)
		for row in facts.invoices.booked
		if not cint(row.is_return) and row.name != doc.name
	)
	over = doc.amount + booked - flt(facts.sales_order.grand_total)
	return over if over > A_PESEWA else 0


def _draft_credit(doc, order, facts):
	mine = writes()
	amount = _money(doc.amount, doc.currency)
	given = flt(order.refunded_total)
	credited = sum(abs(total(row)) for row in facts.invoices.booked if cint(row.is_return))
	in_all = credited + abs(doc.amount)
	more = given > A_PESEWA and in_all - given > A_PESEWA
	if not doc.return_against:
		why = _(
			"It is for {0}. It names no invoice, so the customer is owed the amount until it is matched under Payment Reconciliation."
		).format(amount)
	elif cint(doc.update_outstanding_for_self):
		why = _("It is for {0}. Invoice {1} was paid, so the customer is owed this amount.").format(
			amount, doc.return_against
		)
	else:
		why = _("It is for {0} and makes invoice {1} that much lower.").format(amount, doc.return_against)
	if credited:
		why += " " + _("With the credit notes booked before it that is {0} in all.").format(
			_money(in_all, doc.currency)
		)
	if given > A_PESEWA and abs(given - in_all) > A_PESEWA:
		why += " " + _("The shop says it gave back {0} on this order in all.").format(
			_money(given, order.currency)
		)
	return _card(
		_("Check what goes back to the customer, then book the credit note"),
		why,
		[
			_button(
				"submit_here",
				_("Book the credit note"),
				_(
					"It submits this credit note: the sale and its VAT are lower in the books. No money is sent."
				),
			)
		]
		if mine
		else [],
		tone="orange" if more else "blue",
		tip=_(
			"That is {0} more than the shop gave back. Is more money still to go back? If not, lower the prices in the rows, or delete this draft."
		).format(_money(in_all - given, doc.currency))
		if more
		else None,
		who=None if mine else _("Accounts check it and submit it."),
	)


def _booked_credit(doc, order):
	if flt(doc.outstanding_amount) >= -A_PESEWA:
		return _card(_("The credit note is booked"), _("Nothing more to do here."), tone="green")
	amount = _money(doc.outstanding_amount, doc.currency)
	begun = _begun(doc.name)
	why = _("The invoice was paid, so {0} is owed to the customer.").format(amount)
	if flt(order.refunded_total) > A_PESEWA:
		why += " " + _("The shop says it gave back {0}.").format(_money(order.refunded_total, order.currency))
	return _card(
		_("Write down the money that went back"),
		why,
		_payment_buttons(doc, begun, _("Write down the money that went back")),
		who=None if _pays() else _("Accounts write it down once the money has gone back."),
	)


def _booked_invoice(doc, facts):
	if flt(doc.outstanding_amount) <= A_PESEWA:
		return _card(
			_("The invoice is booked, and nothing is open on it"), _("Nothing more to do here."), tone="green"
		)
	amount = _money(doc.outstanding_amount, doc.currency)
	payment = facts.payment
	begun = _begun(doc.name)
	if payment and payment.docstatus == 0 and payment.name != begun:
		mine = bool(frappe.has_permission(PAYMENT, "submit", doc=payment.name))
		return _card(
			_("Book its payment"),
			_("{0} is open on this invoice, and the payment of the order is still a draft.").format(amount),
			[
				_button(
					"open",
					_("Check and book the payment"),
					_("It opens the draft Payment Entry, which says what to do with it."),
					doctype=PAYMENT,
					name=payment.name,
				)
			]
			if mine
			else [],
			who=None if mine else _("Accounts book it."),
		)
	if payment and payment.docstatus == 1 and not begun and _not_used(payment):
		# Booked against the Sales Order after this invoice was: ERPNext leaves the two side by side.
		return _card(
			_("Match the payment with this invoice"),
			_("{0} is open on this invoice, and the payment {1} of this order is booked beside it.").format(
				amount, payment.name
			),
			[_reconcile(doc)] if _pays() else [],
			who=None if _pays() else _("Accounts match them."),
		)
	card = _card(
		_("{0} is still to come in").format(amount),
		_("No payment is booked for it. When the money is there, write it down here."),
		_payment_buttons(doc, begun, _("Write down the payment")),
		who=None if _pays() else _("Accounts write it down when the money is there."),
	)
	# Nobody can do anything about it today: whoever works through a list is led on to the next one.
	card["waits"] = int(not begun)
	return card


def _not_used(payment):
	"""What of a booked payment is on no invoice yet: only that can be matched with one."""
	used = frappe.get_all(
		PAYMENT + " Reference",
		filters={"parent": payment.name, "reference_doctype": INVOICE},
		pluck="allocated_amount",
	)
	return flt(payment.paid_amount) - sum(map(flt, used)) > A_PESEWA


def _pays():
	return bool(frappe.has_permission(PAYMENT, "create") and frappe.has_permission(PAYMENT, "submit"))


def _begun(invoice):
	"""The draft Payment Entry that holds this invoice or credit note already."""
	return frappe.db.get_value(
		PAYMENT + " Reference",
		{"reference_doctype": INVOICE, "reference_name": invoice, "docstatus": 0},
		"parent",
	)


def _payment_buttons(doc, begun, label):
	if not _pays():
		return []
	if begun:
		return [
			_button(
				"open",
				_("Finish the payment"),
				_("It opens the draft {0}. Nothing is booked until you submit it.").format(begun),
				doctype=PAYMENT,
				name=begun,
			)
		]
	return [
		_make(
			MAKE_PAYMENT,
			doc.name,
			label,
			_(
				"It opens a new Payment Entry with the amount filled in. Nothing is booked until it is submitted."
			),
		)
	]


def _reconcile(doc):
	"""ERPNext's own page for matching, with the customer filled in."""
	asked = urlencode({"company": doc.company, "party_type": "Customer", "party": doc.customer})
	return _button(
		"route",
		_("Open Payment Reconciliation"),
		_("It opens ERPNext's page for matching payments with invoices, with this customer filled in."),
		route="/desk/payment-reconciliation?" + asked,
	)


# The list on the first page
# --------------------------


def rows():
	"""What is to be written and booked for shops' orders, for whoever writes customers' invoices, oldest
	first: drafts to book, credit notes, money that went back, deliveries without an invoice, then booked
	invoices that wait for their money. Each is a dict: ``kind`` (``draft``, ``credit_draft``, ``credit``,
	``money``, ``owed``, ``refund``, ``refund_draft``, ``note``, ``services``, ``unpaid``), ``name`` (the document), ``order_number``,
	``shop``, ``day``, ``amount`` and ``currency``."""
	from cetech_commerce_bridge.guided import withdrawn

	found = [
		*_drafts(),
		*_backs(),
		*_given_back(),
		*_owed(),
		*withdrawn.refunds(),
		*_sent(),
		*_services(),
		*_unpaid(),
	]
	# While a credit note is still to write for an invoice, what stands open on it is not the customer's to pay.
	lowered = {row.get("lowers") or row.name for row in found if row.kind in ("credit", "money")}
	found = [row for row in found if row.kind != "unpaid" or row.name not in lowered]
	seen, kept = set(), []
	for row in found:
		if (row.kind, row.name) not in seen:
			seen.add((row.kind, row.name))
			kept.append(row)
	return kept


# No invoice is asked for while the order waits for a person at the shop's end, or while its payment is a
# draft: that one stands under Payments to book until it is booked. ``task`` has the same rules.
_OF_A_SHOP = "join `tabBridge Store Order` bo on bo.sales_order = {order}"
_MAY_GO_ON = _OF_A_SHOP + " and bo.intake_state != 'Needs a Person'"
_FIELDS = "bo.name as store_order, bo.order_number, coalesce(nullif(bo.store_name, ''), bo.external_instance) as shop"
_PAYMENT_BOOKED = """not exists (select 1 from `tabPayment Entry` pe
	where pe.name = bo.payment_entry and pe.docstatus = 0)"""


def _drafts():
	rows = frappe.db.sql(
		f"""select distinct si.name, si.is_return, si.creation as day, si.currency,
			coalesce(nullif(si.rounded_total, 0), si.grand_total) as amount, {_FIELDS}
		from `tabSales Invoice` si join `tabSales Invoice Item` line on line.parent = si.name
		{_OF_A_SHOP.format(order="line.sales_order")}
		where si.docstatus = 0 and (si.is_return = 1 or bo.intake_state != 'Needs a Person'){own_limits.only(INVOICE, "si")}
		order by si.creation asc limit {MOST_LOOKED_AT}""",
		{},
		as_dict=True,
	)
	for row in rows:
		row.kind = "credit_draft" if cint(row.is_return) else "draft"
	return _may_read(INVOICE, rows)


# ``straight_join`` below: the few documents that wait are read first, by ERPNext's own index, and then the
# order each belongs to. Left to itself the database begins with every order the shops ever had.


def _backs():
	rows = frappe.db.sql(
		f"""select straight_join distinct dn.name, dn.posting_date as day, dn.currency, dn.grand_total as amount, {_FIELDS},
			(select max(sold.parent) from `tabSales Invoice Item` sold
				where sold.delivery_note = dn.return_against and sold.docstatus = 1) as lowers
		from `tabDelivery Note` dn join `tabDelivery Note Item` line on line.parent = dn.name
		{_OF_A_SHOP.format(order="line.against_sales_order")}
		where dn.return_against > '' and dn.docstatus = 1 and dn.is_return = 1{own_limits.only(NOTE, "dn")}
		and exists (select 1 from `tabSales Invoice Item` sold
			where sold.delivery_note = dn.return_against and sold.docstatus = 1)
		and not exists (select 1 from `tabSales Invoice Item` taken
			where taken.delivery_note = dn.name and taken.docstatus < 2)
		order by dn.posting_date asc, dn.creation asc limit {MOST_LOOKED_AT}""",
		{},
		as_dict=True,
	)
	waiting = set(to_credit([row.name for row in rows]))
	return _may_read(NOTE, [frappe._dict(row, kind="credit") for row in rows if row.name in waiting])


def _given_back():
	"""Orders on which the shop gave money back and whose invoices still count it."""
	rows = frappe.db.sql(
		f"""select distinct bo.modified as day, bo.currency, bo.sales_order, bo.intake_state,
			bo.refunded_total, bo.total, {_FIELDS}
		from `tabBridge Store Order` bo join `tabSales Invoice Item` line on line.sales_order = bo.sales_order
		join `tabSales Invoice` billed on billed.name = line.parent
		where bo.refunded_total > {A_PESEWA} and line.docstatus = 1{own_limits.only(INVOICE, "billed")}
		and (select sum(coalesce(nullif(si.rounded_total, 0), si.grand_total)) from `tabSales Invoice` si
			where si.docstatus = 1 and si.name in (select sold.parent from `tabSales Invoice Item` sold
				where sold.sales_order = bo.sales_order and sold.docstatus = 1)
		) > coalesce(bo.total, 0) - bo.refunded_total + {A_PESEWA}
		order by bo.modified asc limit {MOST_LOOKED_AT}""",
		{},
		as_dict=True,
	)
	found = []
	for row in rows:
		standing = _standing(row.sales_order)
		given = money_back(row, standing)
		if given and not standing.to_credit and not any(cint(one.is_return) for one in standing.drafts):
			found.append(frappe._dict(row, kind="money", name=given[0], amount=given[1]))
	return _may_read(INVOICE, found)


def _owed():
	"""Booked credit notes whose money the shop says it gave back, where the order's payment is in the books:
	until the money that went back is written down too, the books say that it is still here."""
	rows = frappe.db.sql(
		f"""select distinct si.name, si.posting_date as day, si.currency, si.outstanding_amount as amount, {_FIELDS}
		from `tabSales Invoice` si join `tabSales Invoice Item` line on line.parent = si.name
		{_OF_A_SHOP.format(order="line.sales_order")}
		join `tabPayment Entry` paid on paid.name = bo.payment_entry and paid.docstatus = 1
		where si.docstatus = 1 and si.is_return = 1 and si.outstanding_amount < -{A_PESEWA}
		and bo.refunded_total > 0{own_limits.only(INVOICE, "si")}
		order by si.posting_date asc, si.creation asc limit {MOST_LOOKED_AT}""",
		{},
		as_dict=True,
	)
	if not rows or not _pays():
		return []
	return _may_read(INVOICE, [frappe._dict(row, kind="owed") for row in rows])


def _unpaid():
	"""Booked invoices of shops' orders with money still to come in: paid at the door, or paid in a way that
	the store app makes no payment for."""
	rows = frappe.db.sql(
		f"""select distinct si.name, si.posting_date as day, si.currency, si.outstanding_amount as amount, {_FIELDS}
		from `tabSales Invoice` si join `tabSales Invoice Item` line on line.parent = si.name
		{_MAY_GO_ON.format(order="line.sales_order")}
		where si.docstatus = 1 and si.is_return = 0 and si.outstanding_amount > {A_PESEWA} and {_PAYMENT_BOOKED}{own_limits.only(INVOICE, "si")}
		order by si.posting_date asc, si.creation asc limit {MOST_LOOKED_AT}""",
		{},
		as_dict=True,
	)
	if not rows or not _pays():
		return []
	return _may_read(INVOICE, [frappe._dict(row, kind="unpaid") for row in rows])


def _sent():
	rows = frappe.db.sql(
		f"""select straight_join distinct dn.name, dn.posting_date as day, dn.currency, dn.grand_total as amount, {_FIELDS}
		from `tabDelivery Note` dn join `tabDelivery Note Item` line on line.parent = dn.name
		{_MAY_GO_ON.format(order="line.against_sales_order")}
		join `tabSales Order` so on so.name = bo.sales_order and so.docstatus = 1 and so.status not in %(still)s
		where dn.docstatus = 1 and dn.is_return = 0 and dn.status in %(open)s and {_PAYMENT_BOOKED}{own_limits.only(NOTE, "dn")}
		and not exists (select 1 from `tabSales Invoice Item` held
			where held.delivery_note = dn.name and held.docstatus = 0)
		order by dn.posting_date asc, dn.creation asc limit {MOST_LOOKED_AT}""",
		{"open": NOT_BILLED, "still": STANDS_STILL},
		as_dict=True,
	)
	waiting = set(to_write([row.name for row in rows]))
	return _may_read(NOTE, [frappe._dict(row, kind="note") for row in rows if row.name in waiting])


def _services():
	rows = frappe.db.sql(
		f"""select so.name, so.transaction_date as day, so.currency, so.grand_total as amount, {_FIELDS}
		from `tabSales Order` so {_MAY_GO_ON.format(order="so.name")}
		where so.docstatus = 1 and so.skip_delivery_note = 1 and so.per_billed < 100
		and so.status not in %(still)s and {_PAYMENT_BOOKED}{own_limits.only(SALES_ORDER, "so")}
		and not exists (select 1 from `tabSales Invoice Item` held
			where held.sales_order = so.name and held.docstatus = 0)
		order by so.transaction_date asc, so.creation asc limit {MOST_LOOKED_AT}""",
		{"still": STANDS_STILL},
		as_dict=True,
	)
	return _may_read(SALES_ORDER, [frappe._dict(row, kind="services") for row in rows])


def _may_read(doctype, rows):
	"""Those this person may read, by ERPNext's own rights and the companies they may open."""
	if not rows or not frappe.has_permission(doctype, "read"):
		return []
	may = set(
		frappe.get_list(
			doctype,
			filters={"name": ("in", [row.name for row in rows])},
			pluck="name",
			limit_page_length=MOST_LOOKED_AT,
		)
	)
	return [row for row in rows if row.name in may]
