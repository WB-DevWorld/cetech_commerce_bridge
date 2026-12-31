# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A supplier's bill, from the delivery it belongs to until it is paid: the part of accounts.

Buying ended at the shelf. The goods were in stock, the supplier's paper lay on somebody's desk, and
nothing said to accounts that a delivery had no bill yet. ERPNext knows it: each Purchase Receipt says
how much of it was billed, each Purchase Invoice how much of it is unpaid. This module reads both and
says what is next, for the first page of whoever books bills (guided/buying.py) and on three forms:

- ``to_write``: the deliveries whose goods no bill holds yet.
- ``to_credit``: the goods that went back to the supplier after a bill had counted them.
- ``bill_for``: ERPNext's own bill from a delivery, filled in; for goods from the market paid from the
  cash box (guided/market.py); for goods that went back the debit note against their bill.
- ``payment_for``: ERPNext's own payment of a bill, or of what the supplier gives back.
- ``on_bill``, ``on_payment``: the line over the Purchase Invoice and the supplier's Payment Entry.

It holds no rule and stores nothing. Who may write, book and pay is ERPNext's own right (Accounts User).
Nothing is paid from here: a Payment Entry says that money left, a person sends it.
"""

from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from cetech_commerce_bridge.amounts import amount_said
from cetech_commerce_bridge.guided import between, market, once
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.guided.requests import BILL, PAYMENT, RECEIPT

SUPPLIER = "Supplier"
MAKE_BILL = "cetech_commerce_bridge.guided.bills.bill_for"
MAKE_PAYMENT = "cetech_commerce_bridge.guided.bills.payment_for"
CASH = "Cash"
# ERPNext's own statuses of a submitted Purchase Receipt that no bill holds all of.
NOT_BILLED = ("To Bill", "Partly Billed")
TINY = 1e-6
# How many debit notes a sentence names.
MOST_NAMED = 3


# Which ones
# ----------


def to_write(receipts):
	"""Those of these Purchase Receipts that hold goods no bill counts yet, in their order. ERPNext's own
	share billed is not enough: goods that went back before the bill came are never billed."""
	left = _left(receipts)
	return [name for name in receipts if left.get(name, (0, 0))[0] > TINY]


def to_credit(returns):
	"""Those of these returns (Purchase Receipts with Is Return) whose goods a bill counts and no debit
	note took off yet."""
	if not returns:
		return []
	against = dict(
		frappe.get_all(
			RECEIPT, filters={"name": ("in", returns)}, fields=["name", "return_against"], as_list=1
		)
	)
	left = _left(sorted(filter(None, against.values())))
	credited = set(
		frappe.get_all(
			BILL + " Item",
			filters={"purchase_receipt": ("in", returns), "docstatus": ("<", 2)},
			pluck="purchase_receipt",
		)
	)
	return [
		name for name in returns if name not in credited and left.get(against.get(name), (0, 0))[1] > TINY
	]


def _left(receipts):
	"""``{Purchase Receipt: (pieces no bill counts yet, pieces a bill counts and that went back)}``, without
	what the supplier replaced (``_replaced``)."""
	if not receipts:
		return {}
	lines = _lines(receipts)
	replaced = _replaced(lines)
	found = {}
	for name, line in lines.items():
		write, credit = found.get(line.receipt, (0, 0))
		new, old = replaced.get(name, (0, 0))
		found[line.receipt] = (write + line.write - new, credit + line.credit - old)
	return found


def _replaced(lines):
	"""``{line: (its pieces that replace others, its pieces that were replaced)}``.

	The supplier's paper counts all three, one of them broken. It went back, and a new one came for it on the
	same row of the Purchase Order. Nobody gets a second paper, ERPNext refuses a fourth piece on the bills of
	three, and the books are even: what came in the place of a piece that a bill counts needs no bill, and
	the piece that went back no debit note. A debit note that was booked before the new one came took that
	piece off, so the new one is then billed."""
	rows = {line.order_row for line in lines.values() if line.order_row}
	returned = set(
		frappe.get_all(
			RECEIPT + " Item",
			filters={
				"purchase_order_item": ("in", list(rows) or [""]),
				"purchase_receipt_item": ("is", "set"),
				"docstatus": 1,
			},
			pluck="purchase_order_item",
		)
	)
	if not returned:
		return {}
	theirs = frappe.get_all(
		RECEIPT + " Item",
		filters={"purchase_order_item": ("in", list(returned)), "docstatus": 1, "received_qty": (">", 0)},
		pluck="parent",
		distinct=True,
	)
	replaced, by_row = {}, {}
	for name, line in _lines(sorted(theirs)).items():
		if line.order_row in returned:
			by_row.setdefault(line.order_row, []).append((name, line))
	for found in by_row.values():
		new = old = min(sum(line.write for _name, line in found), sum(line.credit for _name, line in found))
		# A delivery whose bill left them out holds the pieces that came in the place of others, else the
		# one that came last.
		for name, line in sorted(reversed(found), key=lambda one: not one[1].begun):
			came, went = min(new, line.write), min(old, line.credit)
			new, old = new - came, old - went
			replaced[name] = (came, went)
	return replaced


def _lines(receipts):
	"""``{row of a Purchase Receipt: {receipt, order_row, begun, write, credit}}``, the oldest delivery
	first: whether a bill counts any of it, the pieces no bill counts yet, and those a bill counts and that
	went back.

	Money a supplier takes off without goods going back (a debit note made from the bill) does not ask for
	the bill again, though ERPNext then calls the delivery partly billed."""
	# ERPNext bills what was delivered or only what was accepted, by one box in Buying Settings.
	all_delivered = cint(
		frappe.db.get_single_value("Buying Settings", "bill_for_rejected_quantity_in_purchase_invoice")
	)
	rows = frappe.db.sql(
		"""select line.name, line.parent, coalesce(nullif(line.conversion_factor, 0), 1) * line.received_qty,
			coalesce(nullif(line.conversion_factor, 0), 1) * line.qty, line.purchase_order_item
		from `tabPurchase Receipt Item` line join `tabPurchase Receipt` pr on pr.name = line.parent
		where line.parent in %s order by pr.posting_date asc, pr.creation asc, line.idx asc""",
		(tuple(receipts),),
	)
	names = [row[0] for row in rows]
	came_from, went_back, billed, stands = {}, {}, {}, {}
	for back, origin, pieces in frappe.db.sql(
		"""select line.name, line.purchase_receipt_item,
			-line.received_qty * coalesce(nullif(line.conversion_factor, 0), 1)
		from `tabPurchase Receipt Item` line join `tabPurchase Receipt` pr on pr.name = line.parent
		where pr.docstatus = 1 and pr.is_return = 1 and line.purchase_receipt_item in %s""",
		(tuple(names) or ("",),),
	):
		came_from[back] = origin
		went_back[origin] = went_back.get(origin, 0) + flt(pieces)
	for detail, bought, pieces in frappe.db.sql(
		"""select line.pr_detail, sum(greatest(line.stock_qty, 0)), sum(line.stock_qty)
		from `tabPurchase Invoice Item` line
		join `tabPurchase Invoice` pi on pi.name = line.parent
		where pi.docstatus = 1 and line.pr_detail in %s group by line.pr_detail""",
		(tuple([*names, *came_from]) or ("",),),
	):
		# A debit note's rows name the goods that went back, with a minus before their number.
		origin = came_from.get(detail, detail)
		billed[origin] = billed.get(origin, 0) + flt(bought)
		stands[origin] = stands.get(origin, 0) + flt(pieces)
	found = {}
	for name, receipt, received, accepted, order_row in rows:
		kept = flt(received) - flt(went_back.get(name))
		if not all_delivered:
			kept = min(kept, flt(accepted))
		found[name] = frappe._dict(
			receipt=receipt,
			order_row=order_row,
			begun=flt(billed.get(name)) > TINY,
			write=max(kept - flt(billed.get(name)), 0),
			credit=max(flt(stands.get(name)) - kept, 0),
		)
	return found


def on_a_draft(receipts):
	"""Those of these Purchase Receipts that a draft bill holds already: the draft is the next thing."""
	if not receipts:
		return set()
	return set(
		frappe.get_all(
			BILL + " Item",
			filters={"purchase_receipt": ("in", list(receipts)), "docstatus": 0},
			pluck="purchase_receipt",
		)
	)


def being_paid(bills):
	"""``{Purchase Invoice: draft Payment Entry}`` of the bills a draft payment holds already."""
	if not bills:
		return {}
	return dict(
		frappe.get_all(
			PAYMENT + " Reference",
			filters={"reference_doctype": BILL, "reference_name": ("in", list(bills)), "docstatus": 0},
			fields=["reference_name", "parent"],
			as_list=1,
		)
	)


# What the presses open
# ---------------------


@frappe.whitelist()
def bill_for(source_name, target_doc=None):
	"""ERPNext's own Purchase Invoice from a delivery, or its debit note from goods that went back. Not
	saved: a person compares it with the supplier's paper."""
	from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

	receipt = frappe.get_doc(RECEIPT, source_name)
	receipt.check_permission("read")
	frappe.has_permission(BILL, "create", throw=True)
	if begun := once.draft(BILL, _draft_of(receipt.name)):
		return begun
	if not (to_credit([receipt.name]) if receipt.is_return else to_write([receipt.name])):
		once.done_already(receipt.name)
	bill = make_purchase_invoice(source_name, target_doc)
	if receipt.is_return:
		_against(bill, receipt.return_against)
		# The Purchase Order expects these goods again. Without this tick ERPNext goes on counting them as
		# billed, and refuses the bill for those that come in their place.
		bill.update_billed_amount_in_purchase_order = 1
		return bill
	_leave_out_what_replaces(bill, receipt.name)
	if market.is_market(receipt.supplier):
		_paid_in_cash(bill)
	return bill


def _leave_out_what_replaces(bill, receipt):
	"""Pieces that came in the place of others that a bill counts already are not billed again."""
	replaced = {name: came for name, (came, _went) in _replaced(_lines([receipt])).items() if came > TINY}
	rows = [row for row in bill.items if row.pr_detail in replaced]
	if not rows:
		return
	for row in rows:
		pack = flt(row.conversion_factor) or 1
		row.qty = row.received_qty = flt(row.qty) - replaced[row.pr_detail] / pack
		row.stock_qty = row.qty * pack
	bill.set("items", [row for row in bill.items if row.qty > TINY])
	bill.run_method("calculate_taxes_and_totals")
	bill.set_payment_schedule()


def _against(note, receipt):
	"""Which bill the debit note takes something off. Where that bill is still to be paid, less is paid
	for it; where it was paid, the supplier owes the money."""
	bills = _bills_of(receipt)
	if len(bills) != 1:
		return
	open_amount = flt(frappe.db.get_value(BILL, bills[0], "outstanding_amount"))
	note.return_against = bills[0]
	note.update_outstanding_for_self = int(
		abs(flt(note.rounded_total) or flt(note.grand_total)) > open_amount
	)
	_name_the_rows(note, bills[0])


def _name_the_rows(note, bill):
	"""ERPNext looks for each row that goes back on the bill it is against, by the bill's own row. The
	debit note names the delivery that went back, so the way leads over the first delivery's row."""
	details = [row.pr_detail for row in note.items if row.pr_detail]
	came_from = dict(
		frappe.get_all(
			RECEIPT + " Item",
			filters={"name": ("in", details)},
			fields=["name", "purchase_receipt_item"],
			as_list=1,
		)
	)
	billed = {
		(row.pr_detail, row.uom): row.name
		for row in frappe.get_all(
			BILL + " Item", filters={"parent": bill}, fields=["name", "pr_detail", "uom"]
		)
	}
	for row in note.items:
		# ERPNext compares the numbers as they stand, so pieces against a bill in cartons stay unnamed.
		row.purchase_invoice_item = billed.get((came_from.get(row.pr_detail), row.uom))


def _bills_of(receipt):
	"""The submitted bills that count goods of this delivery."""
	if not receipt:
		return []
	return frappe.db.sql(
		"""select distinct pi.name from `tabPurchase Invoice` pi
		join `tabPurchase Invoice Item` line on line.parent = pi.name
		where line.purchase_receipt = %s and pi.docstatus = 1 and pi.is_return = 0 order by pi.name asc""",
		(receipt,),
		pluck=True,
	)


def _paid_in_cash(bill):
	"""Goods from the market were paid on the spot, and without a tax invoice nobody charged VAT."""
	account = cash_account(bill.company)
	market.without_tax(bill)
	bill.run_method("calculate_taxes_and_totals")
	if not account:
		return
	bill.update(
		{
			"is_paid": 1,
			"cash_bank_account": account,
			"paid_amount": flt(bill.rounded_total) or flt(bill.grand_total),
			"allocate_advances_automatically": 0,
			"payment_terms_template": None,
			"payment_schedule": [],
		}
	)
	if frappe.db.exists("Mode of Payment", {"name": CASH, "enabled": 1}):
		bill.mode_of_payment = CASH
	bill.run_method("calculate_taxes_and_totals")


def cash_account(company):
	"""The company's cash box: the account of the way of paying Cash, else the company's own."""
	return frappe.db.get_value(
		"Mode of Payment Account", {"parent": CASH, "company": company}, "default_account"
	) or frappe.get_cached_value("Company", company, "default_cash_account")


@frappe.whitelist()
def payment_for(source_name, target_doc=None):
	"""ERPNext's own Payment Entry for a bill that is not paid, or for money a supplier gives back."""
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	if begun := once.draft(PAYMENT, being_paid([source_name]).get(source_name)):
		return begun
	if abs(flt(frappe.db.get_value(BILL, source_name, "outstanding_amount"))) <= TINY:
		once.done_already(source_name)
	return get_payment_entry(BILL, source_name)


# The line over the forms
# -----------------------


def money(amount, currency):
	return amount_said(abs(flt(amount)), currency)


def on_bill(form):
	"""A Purchase Invoice for goods. One that no delivery and no Purchase Order stands behind (rent, a
	repair) stays as ERPNext has it, and so does a bill between our own companies."""
	if form.docstatus == 2 or not any(row.receipt or row.purchase_order for row in form.rows):
		return None
	if form.internal:
		# But for the one that takes goods in for an order of a shop.
		return None if form.is_return else between.on_bill(form)
	if form.is_return:
		return _on_debit_note(form)
	if form.new:
		return _new_bill(form)
	if form.docstatus == 0:
		return _draft_bill(form)
	return _booked_bill(form)


def _task(title, why, mine, who, action):
	return guided._form_task(None, None, title, why, mine, who, action)


def _new_bill(form):
	cash = market.is_market(form.supplier)
	help_ = []
	if cash:
		title = _("Check the prices against the cash bill, then save")
		why = _(
			"The goods, the prices the buyer wrote and the cash box are filled in. Nothing is booked until this bill is saved and then submitted."
		)
		help_.append(
			_(
				"Paid from another cash box or by Mobile Money? Change Cash/Bank Account under Payments before you save."
			)
		)
	else:
		title = _("Compare it with the supplier's bill, write its number and day, then save")
		why = _(
			"The goods and prices are filled in from the delivery and its Purchase Order. The supplier's own number goes under Supplier Invoice No and its day under Supplier Invoice Date. Nothing is booked until this bill is saved and then submitted."
		)
		help_.append(_another_price())
		help_.append(
			_("One paper for several deliveries? Add the others with Get Items From, then Purchase Receipt.")
		)
	task = _task(
		title,
		why,
		True,
		None,
		{
			"kind": "save",
			"label": _("Save the bill"),
			"does": _("Saves it as a draft. Nothing is booked yet."),
		},
	)
	task["help"] = [*_what_came_wrong(form), *help_]
	return task


def _another_price():
	if cint(frappe.db.get_single_value("Buying Settings", "maintain_same_rate")):
		return _(
			"The paper asks for another price? ERPNext keeps the price of the Purchase Order here. Do not book it: give the paper back to the buyer, who settles it with the supplier."
		)
	return _("The paper asks for another price than the buyer agreed? Ask the buyer before you change it.")


def _what_came_wrong(form):
	"""What of these deliveries the supplier's paper and this bill may count differently, in sentences."""
	receipts = sorted({row.receipt for row in form.rows if row.receipt})
	if not receipts:
		return []
	all_delivered = cint(
		frappe.db.get_single_value("Buying Settings", "bill_for_rejected_quantity_in_purchase_invoice")
	)
	memo, wrong, back = {}, [], []
	for item, pieces in frappe.db.sql(
		"""select item_code, sum(rejected_qty * coalesce(nullif(conversion_factor, 0), 1))
		from `tabPurchase Receipt Item` where parent in %s and rejected_qty > 0
		group by item_code order by min(idx) asc""",
		(tuple(receipts),),
	):
		wrong.append(guided._times(flt(pieces), guided._item_name(item, memo)))
	for item, pieces in frappe.db.sql(
		"""select line.item_code, sum(-line.received_qty * coalesce(nullif(line.conversion_factor, 0), 1))
		from `tabPurchase Receipt Item` line join `tabPurchase Receipt` pr on pr.name = line.parent
		where pr.docstatus = 1 and pr.is_return = 1 and pr.return_against in %s
		group by line.item_code order by min(line.idx) asc""",
		(tuple(receipts),),
	):
		back.append(guided._times(flt(pieces), guided._item_name(item, memo)))
	said = []
	if back:
		said.append(
			_(
				"{0} went back to the supplier. Does the paper still charge for them? Then leave them on this bill: a debit note takes them off afterwards. If it does not, take them off the quantity here."
			).format(", ".join(back))
			if all_delivered
			else _(
				"{0} went back to the supplier and are not on this bill. Does the paper charge for them? Ask for a new bill or a credit note."
			).format(", ".join(back))
		)
	elif wrong:
		said.append(
			_(
				"{0} came damaged or wrong. This bill counts them, as the supplier's paper does: a debit note takes them off once they went back."
			).format(", ".join(wrong))
			if all_delivered
			else _(
				"{0} came damaged or wrong and are not on this bill. Does the paper charge for them? Ask for a new bill or a credit note."
			).format(", ".join(wrong))
		)
	return [*said, *_what_replaces(receipts, memo)]


def _what_replaces(receipts, memo):
	"""What on these deliveries came in the place of goods that went back, for whoever has the paper."""
	lines = _lines(receipts)
	replaced = _replaced(lines)
	items = {
		row.name: row
		for row in frappe.get_all(
			RECEIPT + " Item",
			filters={"name": ("in", list(lines))},
			fields=["name", "item_code", "purchase_order_item"],
			order_by="idx asc",
		)
	}
	counted = [
		guided._times(replaced[name][0], guided._item_name(row.item_code, memo))
		for name, row in items.items()
		if replaced.get(name, (0, 0))[0] > TINY
	]
	said = []
	if counted:
		said.append(
			_(
				"{0} came in the place of goods that went back. A bill counts them already, so they are not on this one. Does the paper charge for them all the same? Then add them to the quantity here."
			).format(", ".join(counted))
		)
	notes = frappe.get_all(
		BILL + " Item",
		filters={
			"po_detail": ("in", [row.purchase_order_item for row in items.values()] or [""]),
			"qty": ("<", 0),
			"docstatus": 1,
		},
		pluck="parent",
		distinct=True,
		order_by="parent asc",
	)
	if notes:
		said.append(
			_(
				"Debit note {0} took off goods of the same Purchase Order that went back. Did these come in their place, without a paper of their own? Then save this bill without a number."
			).format(", ".join(notes[:MOST_NAMED]))
		)
	return said


def _draft_bill(form):
	doc = facts(form.name)
	amount = money(doc.rounded_total or doc.grand_total, doc.currency)
	if doc.is_paid:
		does = _("Submits this Purchase Invoice. {0} leaves {1} in the books.").format(
			amount, doc.cash_bank_account
		)
	else:
		does = _("Submits this Purchase Invoice. {0} is then owed to {1}. Nothing is paid by it.").format(
			amount, doc.supplier_name
		)
	why = " ".join(filter(None, (market.taxed_words(form), _("It is {0} for all of it.").format(amount))))
	if not doc.bill_no and not market.is_market(doc.supplier):
		why += " " + _("Supplier Invoice No is empty: write the number that stands on the paper.")
	return _task(
		_("Compare the amount with the paper, then book the bill"),
		why,
		guided._my_turn("book_bill"),
		_("Accounts check the draft bill and submit it."),
		{"kind": "submit", "label": _("Book the bill"), "does": does},
	)


def _booked_bill(form):
	doc = facts(form.name)
	if doc.on_hold:
		return _task(
			_("This bill is on hold"),
			_("It is not to be paid until {0}.").format(guided._date(doc.release_date))
			if doc.release_date
			else _("It is not to be paid for now."),
			False,
			None,
			None,
		)
	amount = money(doc.outstanding_amount, doc.currency)
	if flt(doc.outstanding_amount) <= TINY:
		return _task(
			_("This bill is paid") if not _notes_of(form.name) else _("Nothing more is owed on this bill"),
			_("Nothing more to do here."),
			False,
			None,
			None,
		)
	begun = being_paid([form.name]).get(form.name)
	first = None if begun else _debit_note_first(form)
	if first:
		return first
	late = doc.due_date and getdate(doc.due_date) < getdate(nowdate())
	task = _task(
		(_("Pay {0}") if late else _("Pay {0} when it is due")).format(doc.supplier_name),
		" ".join(filter(None, (_("{0} is open.").format(amount), _due(doc.due_date)))),
		guided._my_turn("pay"),
		_("Accounts pay it."),
		guided._open(PAYMENT, begun, _("Finish the payment"), _("Opens the draft {0}.").format(begun))
		if begun
		else guided._make(
			MAKE_PAYMENT,
			BILL,
			form.name,
			_("Write down the payment"),
			_(
				"Opens a new Payment Entry with the amount filled in. Nothing is booked until it is submitted."
			),
		),
	)
	owed, notes = _open_notes(form.company, doc.supplier)
	if notes:
		task["help"] = [
			_(
				"{0} owes us {1} for goods that went back ({2}). Take it off before you pay: match it with this bill in Payment Reconciliation, or pay that much less."
			).format(doc.supplier_name, money(owed, doc.currency), notes)
		]
		if task["mine"]:
			task["also"] = [_reconcile(form.company, doc.supplier)]
	return task


def _debit_note_first(form):
	"""The task before this bill is paid, where it counts goods that went back and nobody took them off
	yet. It used to say "Pay ..." with the whole amount."""
	draft = frappe.db.get_value(BILL, {"return_against": form.name, "is_return": 1, "docstatus": 0})
	back = None
	if not draft:
		receipts = {row.receipt for row in form.rows if row.receipt}
		returns = (
			frappe.get_all(
				RECEIPT,
				filters={"return_against": ("in", sorted(receipts)), "is_return": 1, "docstatus": 1},
				order_by="creation asc",
				pluck="name",
			)
			if receipts
			else []
		)
		back = next(iter(to_credit(returns)), None)
		if not back:
			return None
	return _task(
		_("Take off what went back before you pay"),
		_(
			"This bill counts goods that went back to the supplier. Their debit note lowers it, so that nobody pays for them."
		),
		guided._my_turn("bill"),
		_("Accounts write the debit note."),
		guided._open(BILL, draft, _("Finish the debit note"), _("Opens the draft {0}.").format(draft))
		if draft
		else write_note(back),
	)


def _open_notes(company, supplier):
	"""``(what the supplier owes us, the debit notes in words)`` where no bill took it off yet."""
	notes = frappe.get_all(
		BILL,
		filters={
			"company": company,
			"supplier": supplier,
			"docstatus": 1,
			"is_return": 1,
			"outstanding_amount": ("<", 0),
		},
		fields=["name", "outstanding_amount"],
		order_by="posting_date asc, creation asc",
	)
	named = ", ".join(note.name for note in notes[:MOST_NAMED])
	if len(notes) > MOST_NAMED:
		named = _("{0} and {1} more").format(named, len(notes) - MOST_NAMED)
	return sum(flt(note.outstanding_amount) for note in notes), named


def _on_debit_note(form):
	"""Goods that went back after their bill: what the supplier takes off, or gives back."""
	if form.new or form.docstatus == 0:
		doc = facts(form.name) if form.name else None
		against = doc.return_against if doc else form.against
		mine = True if form.new else guided._my_turn("book_bill")
		owes = True
		if not against:
			why = _(
				"The goods that went back are filled in with a minus before their number. Several bills hold goods of this delivery, so it names none of them: the supplier owes the amount until it is matched under Payment Reconciliation."
			)
		elif owes := _supplier_owes_it(doc, against):
			why = _(
				"The goods that went back are filled in with a minus before their number. Bill {0} was paid already, so the supplier owes us the amount."
			).format(against)
		else:
			why = _(
				"The goods that went back are filled in with a minus before their number. It takes them off bill {0}: that much less is paid."
			).format(against)
		return _task(
			_("Check what the supplier takes off, then save")
			if form.new
			else _("Check what the supplier takes off, then book it"),
			why,
			mine,
			_("Accounts check the draft debit note and submit it."),
			{
				"kind": "save",
				"label": _("Save the debit note"),
				"does": _("Saves it as a draft. Nothing is booked yet."),
			}
			if form.new
			else {
				"kind": "submit",
				"label": _("Book the debit note"),
				"does": (
					_("Submits this Purchase Invoice. {1} then owes us {0}.")
					if owes
					else _("Submits this Purchase Invoice. We then owe {1} {0} less.")
				).format(money(doc.rounded_total or doc.grand_total, doc.currency), doc.supplier_name),
			},
		)
	doc = facts(form.name)
	if flt(doc.outstanding_amount) >= -TINY:
		return _task(
			_("The debit note is booked"),
			_("Bill {0} is lower by {1} now.").format(
				doc.return_against, money(doc.rounded_total or doc.grand_total, doc.currency)
			)
			if doc.return_against
			else _("Nothing more to do here."),
			False,
			None,
			None,
		)
	begun = being_paid([form.name]).get(form.name)
	task = _task(
		_("{0} owes us {1}").format(doc.supplier_name, money(doc.outstanding_amount, doc.currency)),
		_("The bill was paid before the goods went back. When the money comes, write it down here."),
		guided._my_turn("pay"),
		_("Accounts settle it with the supplier."),
		guided._open(PAYMENT, begun, _("Finish writing it down"), _("Opens the draft {0}.").format(begun))
		if begun
		else guided._make(
			MAKE_PAYMENT,
			BILL,
			form.name,
			_("Write down the money that came back"),
			_(
				"Opens a new Payment Entry with the amount filled in. Nothing is booked until it is submitted."
			),
		),
	)
	task["help"] = [
		_(
			"The supplier takes it off a bill instead? Open Payment Reconciliation and match this debit note with that bill."
		)
	]
	if task["mine"]:
		task["also"] = [_reconcile(form.company, doc.supplier)]
	return task


def _supplier_owes_it(doc, against):
	"""A debit note against a bill with nothing left to pay stands for itself: the money comes back."""
	if doc:
		return bool(cint(doc.update_outstanding_for_self))
	return flt(frappe.db.get_value(BILL, against, "outstanding_amount")) <= TINY


def _reconcile(company, supplier):
	"""ERPNext's own page for matching, with the supplier filled in: it then looks for what is open."""
	asked = urlencode({"company": company, "party_type": SUPPLIER, "party": supplier})
	return {
		"kind": "link",
		"href": "/desk/payment-reconciliation?" + asked,
		"label": _("Open Payment Reconciliation"),
	}


def on_payment(form):
	"""A Payment Entry between us and a supplier for bills."""
	if form.docstatus == 2 or form.party_type != SUPPLIER or not form.bills:
		return None
	comes = form.kind == "Receive"
	if form.new:
		task = _task(
			_("Check the amount and the account the money comes to, then save")
			if comes
			else _("Check the amount and the account the money leaves, then save"),
			_("The amount and the debit note are filled in. The account is under Account Paid To.")
			if comes
			else _(
				"The amount and the bill are filled in, and the account is under Account Paid From. Nothing is sent from here: the money goes the way you usually send it."
			),
			True,
			None,
			{
				"kind": "save",
				"label": _("Save the payment"),
				"does": _("Saves it as a draft. Nothing is booked yet."),
			},
		)
		task["help"] = [
			_(
				"For a bank account ERPNext asks for Cheque/Reference No and its date: write the bank's reference."
			)
		]
		return task
	if form.docstatus == 0:
		doc = frappe.db.get_value(
			PAYMENT,
			form.name,
			[
				"paid_amount",
				"received_amount",
				"paid_from",
				"paid_to",
				"paid_from_account_currency",
				"paid_to_account_currency",
			],
			as_dict=True,
		)
		return _task(
			_("Book it when the money is here") if comes else _("Book it when the money has gone out"),
			_("The books then say that {0} came to {1}.").format(
				money(doc.received_amount, doc.paid_to_account_currency), doc.paid_to
			)
			if comes
			else _("The books then say that {0} left {1}. Nothing is sent from here.").format(
				money(doc.paid_amount, doc.paid_from_account_currency), doc.paid_from
			),
			guided._my_turn("book_payment"),
			_("Accounts check the draft payment and submit it."),
			{
				"kind": "submit",
				"label": _("The money is here") if comes else _("The money has gone out"),
				"does": _("Submits this Payment Entry."),
			},
		)
	return _task(_("The payment is booked"), _("Nothing more to do here."), False, None, None)


def on_receipt(form):
	"""The bill's part of a submitted delivery, or of goods that went back, for whoever books bills:
	``{title, why, action}``, or None."""
	if form.docstatus != 1 or form.internal or not guided._my_turn("bill"):
		return None
	waits = to_credit([form.name]) if form.is_return else to_write([form.name])
	draft = _draft_of(form.name)
	if draft:
		return {
			"title": _("Finish the supplier's bill"),
			"why": _("Its draft {0} holds these goods already.").format(draft),
			"action": guided._open(
				BILL, draft, _("Finish the bill"), _("Opens the draft {0}.").format(draft)
			),
		}
	if form.is_return and waits:
		return {
			"title": _("Write the debit note for these goods"),
			"why": _("They went back to the supplier, and a bill counts them."),
			"action": write_note(form.name),
		}
	if not form.is_return and waits and form.status in NOT_BILLED:
		return {
			"title": _("Write down the supplier's bill"),
			"why": _("These goods came, and no bill holds them yet."),
			"action": write(form.name),
		}
	if not waits and (words := _nothing_to_write(form)):
		return {"title": None, "why": words, "action": None}
	return None


def _nothing_to_write(form):
	"""Why goods that ERPNext calls not billed need no paper: they came in the place of others, or others
	came in theirs."""
	receipt = frappe.db.get_value(RECEIPT, form.name, "return_against") if form.is_return else form.name
	if not receipt:
		return None
	new, old = 0, 0
	for name, (came, went) in _replaced(_lines([receipt])).items():
		if frappe.db.get_value(RECEIPT + " Item", name, "parent") == receipt:
			new, old = new + came, old + went
	if form.is_return and old > TINY:
		return _("For accounts: the supplier replaced these goods, so no debit note is needed.")
	if not form.is_return and new > TINY:
		return _(
			"For accounts: these came in the place of goods that went back, and a bill counts them already. No other bill is needed."
		)
	return None


def write(receipt):
	return guided._make(
		MAKE_BILL,
		RECEIPT,
		receipt,
		_("Write down the bill"),
		_(
			"Opens a new Purchase Invoice with these goods filled in. Nothing is booked until it is submitted."
		),
	)


def write_note(receipt):
	return guided._make(
		MAKE_BILL,
		RECEIPT,
		receipt,
		_("Write the debit note"),
		_("Opens it with the goods that went back filled in. Nothing is booked until it is submitted."),
	)


def _draft_of(receipt):
	return frappe.db.get_value(BILL + " Item", {"purchase_receipt": receipt, "docstatus": 0}, "parent")


def _notes_of(bill):
	return frappe.db.exists(BILL, {"return_against": bill, "docstatus": 1})


def _due(day):
	if not day:
		return None
	if getdate(day) < getdate(nowdate()):
		return _("It was due on {0}: that day has passed.").format(guided._date(day))
	return _("It is due by {0}.").format(guided._date(day))


def facts(name):
	"""What the lines and rows say of one bill."""
	return frappe.db.get_value(
		BILL,
		name,
		[
			"supplier",
			"supplier_name",
			"currency",
			"grand_total",
			"rounded_total",
			"outstanding_amount",
			"due_date",
			"on_hold",
			"release_date",
			"is_paid",
			"cash_bank_account",
			"bill_no",
			"is_return",
			"return_against",
			"update_outstanding_for_self",
		],
		as_dict=True,
	)
