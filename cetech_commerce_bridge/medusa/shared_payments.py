# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""One payment for a basket with goods of several companies (Frank, 24 Dec 2026: "One payment, settled
between companies"; ADR-0014 in CETECH-ERPNext).

A shop may take every payment into one company's account, whoever sells. **One Payment for Several
Companies** on the Store Connection says so, for each Medusa sales channel: the company that is paid,
each other company that sells there, and two accounts. While it is empty nothing here does anything, and
a payment for two companies waits for a person.

What is booked when a person submits a seller's Sales Order, each a draft for a person (``payments.py``):

- the seller's Payment Entry: the customer has paid, into the seller's account of what the other company
  holds for it;
- at the company that was paid, a Journal Entry: the money came into its account for the payment
  method, and is owed to the seller.

So the two accounts always show the same figure, one in each company's books, until the money is sent
over. The company that is paid may keep a share of the seller's goods, and the seller may bear the
payment fee: two percentages on the line, both 0 unless a person fills them in. What is kept is never
owed; each company books it on its own account. The part of the company that is paid is booked as before. An order in another currency than the
two companies keep their books in is for a person: nothing is converted.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

CONNECTION = "Bridge Store Connection"
ORDER = "Bridge Store Order"
ROW = "Bridge Shared Payment"
CASH_OR_BANK = ("Bank", "Cash")
# What the company that is paid keeps: (its percentage, its account there, the seller's account).
KEPT = (
	("share_percent", "share_income_account", "share_cost_account"),
	("fee_percent", "fee_recovered_account", "fee_cost_account"),
)
KEPT_FIELDS = [field for row in KEPT for field in row]


def lines_of(store, channel):
	"""``{seller: its line}`` of one shop."""
	channel = str(channel or "").strip()
	if not channel:
		return {}
	return {
		row.company: row
		for row in frappe.get_all(
			ROW,
			filters={"parent": store, "parenttype": CONNECTION, "medusa_sales_channel": channel},
			fields=["collecting_company", "company", "held_account", "owed_account", *KEPT_FIELDS],
			order_by="idx",
		)
	}


def may_be_shared(store, channel, companies):
	"""Whether one payment may cover the parts of all these companies in this shop."""
	lines = lines_of(store, channel)
	collecting = {line.collecting_company for line in lines.values()}
	return len(collecting) == 1 and all(company in lines or company in collecting for company in companies)


def line_for(order, company):
	"""The line under which another company was paid for this company's store order, or None."""
	record = frappe.parse_json(order.store_record or "{}") or {}
	return lines_of(order.external_instance, record.get("sales_channel_id")).get(company)


def owed_entry_there(order):
	"""The Journal Entry already made for this order, draft or submitted, or None."""
	if not order.owed_entry:
		return None
	return frappe.db.get_value(
		"Journal Entry",
		{"name": order.owed_entry, "docstatus": ("<", 2)},
		["name", "total_debit"],
		as_dict=True,
	)


def kept_of(order, line, amount):
	"""``[(what is kept, the account at the company that is paid, the seller's account)]`` of ``amount``."""
	paid = flt(order.total)
	part = amount / paid if paid else 0
	goods = paid - flt(order.total_tax) - flt(order.shipping_total)
	kept = []
	for (percent, there, here), base in zip(KEPT, (goods, paid), strict=True):
		if (value := flt(base * part * flt(line[percent]) / 100, 2)) > 0:
			kept.append((value, line[there], line[here]))
	return kept


def make_owed_entry(order, line, paid_into, amount, paid_on, kept=()):
	"""The draft at the company that was paid: ``amount`` came into ``paid_into`` and is owed to the
	seller, less what is ``kept``."""
	cost_center = frappe.db.get_value("Company", line.collecting_company, "cost_center")
	entry = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": "Journal Entry",
			"company": line.collecting_company,
			"posting_date": paid_on,
			"cheque_no": (order.transaction_id or _("Store order {0}").format(order.order_number))[:140],
			"cheque_date": paid_on,
			"user_remark": _("Received for {0}, which sold it on store order {1}. Owed to {0}.").format(
				line.company, order.order_number
			),
			"accounts": [
				{"account": paid_into, "debit_in_account_currency": amount},
				{
					"account": line.owed_account,
					"credit_in_account_currency": flt(amount - sum(row[0] for row in kept), 2),
				},
				*(
					{"account": there, "credit_in_account_currency": value, "cost_center": cost_center}
					for value, there, _here in kept
				),
			],
		}
	)
	entry.flags.ignore_permissions = True
	entry.insert()
	return entry.name


def why_not(order, line, paid_into):
	"""Why the payment cannot be booked at the company that was paid, or None."""
	if (
		not paid_into
		or frappe.db.get_value("Account", paid_into.account, "company") != line.collecting_company
	):
		return _(
			'{0} takes the payments of this shop, but none of its accounts is chosen for the payment method "{1}" on the Store Connection. Make the entries by hand, or ask a System Manager to add it there.'
		).format(line.collecting_company, order.payment_method_title or order.payment_method or "-")
	if order.charged_currency:
		return _(
			"the card was charged in {0}, and {1} took the payment for {2}. Make the entries by hand."
		).format(order.charged_currency, line.collecting_company, line.company)
	currencies = {
		order.currency,
		frappe.db.get_value("Company", line.collecting_company, "default_currency"),
		*(
			frappe.db.get_value("Account", account, "account_currency")
			for account in (
				paid_into.account,
				line.held_account,
				line.owed_account,
				*(line[field] for row in KEPT if flt(line[row[0]]) for field in row[1:]),
			)
		),
	}
	if len(currencies) != 1:
		return _(
			"{0} took the payment, and its accounts and those of {1} are not all in {2}. Nothing is converted."
		).format(line.collecting_company, line.company, order.currency)
	return None


def check_shared_payments(connection):
	"""Store Connection, on save: what each line must hold."""
	rows = connection.get("shared_payments") or []
	if not rows:
		return
	if connection.store_kind != "medusa":
		frappe.throw(
			_("One Payment for Several Companies is for a Medusa store only. Remove its lines."),
			frappe.ValidationError,
		)
	if not cint(connection.make_payment_entries):
		frappe.throw(
			_(
				"Tick Make Draft Payment Entries for Paid Orders first, or remove the lines of One Payment for Several Companies. Without the drafts nobody would see what one company owes another."
			),
			frappe.ValidationError,
		)
	seen, paid = set(), {}
	for row in rows:
		row.medusa_sales_channel = (row.medusa_sales_channel or "").strip()
		if row.company == row.collecting_company:
			_refuse(row, _("{0} cannot owe money to itself. Name another seller.").format(row.company))
		if (row.medusa_sales_channel, row.company) in seen:
			_refuse(row, _("{0} is listed twice for the same shop. Keep one line.").format(row.company))
		seen.add((row.medusa_sales_channel, row.company))
		if paid.setdefault(row.medusa_sales_channel, row.collecting_company) != row.collecting_company:
			_refuse(row, _("one shop's payments go to one company. Name the same one on each of its lines."))
		held = _account(row.held_account)
		if held.company != row.company or held.is_group or held.account_type not in CASH_OR_BANK:
			_refuse(row, _("{0} is not a bank or cash account of {1}.").format(row.held_account, row.company))
		owed = _account(row.owed_account)
		if (
			owed.company != row.collecting_company
			or owed.is_group
			or owed.root_type != "Liability"
			or owed.account_type in ("Payable", "Receivable")
		):
			_refuse(
				row,
				_("{0} is not a liability account of {1} that can be used without a party.").format(
					row.owed_account, row.collecting_company
				),
			)
		_check_kept(row)
	for channel, company in paid.items():
		if (channel, company) in seen:
			frappe.throw(
				_(
					"One Payment for Several Companies: {0} is paid in the shop {1}, so it needs no line there as a seller."
				).format(company, channel),
				frappe.ValidationError,
			)


def _check_kept(row):
	if any(flt(row.get(percent)) < 0 for percent, _there, _here in KEPT) or (
		sum(flt(row.get(percent)) for percent, _there, _here in KEPT) >= 100
	):
		_refuse(row, _("the two percentages have to be 0 or more, and less than 100 together."))
	for percent, there, here in KEPT:
		if not flt(row.get(percent)):
			continue
		for field, company, roots in (
			(there, row.collecting_company, ("Income", "Expense")),
			(here, row.company, ("Expense",)),
		):
			account = _account(row.get(field))
			if account.company != company or account.is_group or account.root_type not in roots:
				_refuse(
					row,
					_("choose an account of {0} under {1}: {2}.").format(
						company, _(row.meta.get_label(field)), " / ".join(_(root) for root in roots)
					),
				)


def _account(name):
	return (
		frappe.db.get_value(
			"Account", name, ["company", "account_type", "root_type", "is_group"], as_dict=True
		)
		or frappe._dict()
	)


def _refuse(row, why):
	frappe.throw(
		_("One Payment for Several Companies, line {0}: {1}").format(row.idx, why), frappe.ValidationError
	)


def forget_owed_entry(doc, method=None):
	"""Journal Entry, on delete: a store order forgets the draft it made, so that it never stands in the way."""
	for name in frappe.get_all(ORDER, filters={"owed_entry": doc.name}, pluck="name"):
		frappe.db.set_value(ORDER, name, "owed_entry", None, update_modified=False)
