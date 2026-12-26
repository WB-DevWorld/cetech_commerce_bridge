# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Draft Payment Entries for store orders paid online (ADR-0010 in CETECH-ERPNext).

Off by default, per Store Connection (Make Draft Payment Entries for Paid Orders). When a person
submits a Sales Order the store app made from a paid store order, a draft Payment Entry for what the
store was paid is made against it, into the account chosen for the order's payment method. A person
checks the draft and submits it: the store app never submits a Payment Entry, and nothing here can
stop a Sales Order being submitted. ERPNext takes a payment against a Sales Order only once the order
is submitted, which is why the draft is made then and not with the draft Sales Order.

No Payment Entry is made, and a note on the Sales Order says why, when the store has no date paid
(cash on delivery), when the store refunded part of the order, when the order's payment still needs
checking, when no account is chosen for its payment method, when the account's currency or the
customer's account currency is not the order's, or when a Payment Entry against the Sales Order is
already there. Nothing is converted, with one exception: a store that charged the card in another currency
than the order's (a dollar order charged in cedis) says how much, and then an account in that currency takes
exactly what was charged. `docs/ORDERS.md`.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from cetech_commerce_bridge.channels import carry_tags
from cetech_commerce_bridge.markets import CONNECTION, MARKET
from cetech_commerce_bridge.medusa.shared_payments import (
	kept_of,
	line_for,
	make_owed_entry,
	owed_entry_there,
	why_not,
)

ORDER = "Bridge Store Order"
CASH_OR_BANK = ("Bank", "Cash")


def on_sales_order_submit(doc, method=None):
	"""Sales Order, on submit: a draft Payment Entry for a paid store order, when its store asks for one.

	Never stops the submit: whatever goes wrong is noted on the Sales Order for a person.
	"""
	order = _store_order(doc)
	if not order or not frappe.db.get_value(CONNECTION, order.external_instance, "make_payment_entries"):
		return None
	frappe.db.savepoint("bridge_payment_entry")
	try:
		made, why = make_draft_payment_entry(doc, order)
	except Exception as error:
		frappe.db.rollback(save_point="bridge_payment_entry")
		frappe.clear_last_message()
		frappe.log_error(title=_("Store app: draft Payment Entry not made"), message=frappe.get_traceback())
		made, why = None, _("ERPNext refused it: {0}").format(_plain(error))
	if made:
		frappe.db.set_value(ORDER, order.name, "payment_entry", made, update_modified=False)
		_note(
			doc,
			_(
				"The store app made the draft Payment Entry {0} for what the store was paid. Check it and submit it."
			).format(made),
		)
	elif why:
		_note(doc, _("No draft Payment Entry was made for this order: {0}").format(why))
	return made


def make_draft_payment_entry(sales_order, order):
	"""(name of the draft Payment Entry, None), or (None, why not, in plain words)."""
	if not order.date_paid:
		return None, _(
			"the store has no date it was paid (cash on delivery, a payment not taken yet, or not paid online)."
		)
	if flt(order.refunded_total) > 0:
		return None, _("the store refunded part of it. Make the Payment Entry by hand.")
	if order.payment_problem:
		return None, _("its payment still needs checking on the store order {0}.").format(order.name)
	if _payment_already_there(sales_order.name):
		return None, None
	account = account_for(order, sales_order.company)
	# Another company took the payment for this one (medusa/shared_payments.py).
	shared = line_for(order, sales_order.company)
	if shared:
		paid_into = account_for(order, shared.collecting_company)
		if why := why_not(order, shared, paid_into):
			return None, why
		account = frappe._dict(account=shared.held_account, mode_of_payment=paid_into.mode_of_payment)
	if not account:
		return None, _(
			'no account is chosen for the payment method "{0}" on the Store Connection. Make the Payment Entry by hand, or ask a System Manager to add the method there.'
		).format(order.payment_method_title or order.payment_method or "-")
	if frappe.db.get_value("Account", account.account, "company") != sales_order.company:
		return None, _("the account {0} belongs to another company than {1}.").format(
			account.account, sales_order.company
		)
	from erpnext.accounts.party import get_party_account

	party_account = get_party_account("Customer", sales_order.customer, sales_order.company)
	account_currency = frappe.db.get_value("Account", account.account, "account_currency")
	# A dollar order charged in cedis: the account holds the cedis that came in, and nothing is guessed.
	charged = flt(order.charged_amount) if order.charged_currency else 0
	paid_in_all = flt((frappe.parse_json(order.store_record or "{}") or {}).get("total"))
	if charged and paid_in_all and abs(paid_in_all - flt(order.total)) > 0.05:
		return None, _(
			"the card was charged once, in {0}, for goods of more than one company. Make the entries by hand."
		).format(order.charged_currency)
	if charged and account_currency != order.charged_currency:
		return None, _(
			"the card was charged in {0}, and the account {1} is in {2}. Choose an account in {0} for this payment method on the Store Connection, or make the Payment Entry by hand."
		).format(order.charged_currency, account.account, account_currency)
	currencies = {
		sales_order.currency,
		sales_order.currency if charged else account_currency,
		frappe.db.get_value("Account", party_account, "account_currency"),
		frappe.db.get_value("Company", sales_order.company, "default_currency"),
	}
	if len(currencies) != 1:
		return None, _(
			"the order, the accounts and the company are not all in {0}. Nothing is converted."
		).format(sales_order.currency)
	outstanding = flt(sales_order.grand_total) - flt(sales_order.advance_paid)
	amount = min(flt(order.total), outstanding)
	if amount <= 0:
		return None, _("nothing is left to pay on it.")
	if charged and amount < flt(order.total) - 0.05:
		return None, _("less is left to pay on it than the card was charged for. Make it by hand.")
	paid_on = getdate(order.date_paid)
	owed = owed_entry_there(order) if shared else None
	if owed and abs(flt(owed.total_debit) - amount) > 0.005:
		return None, _(
			"the Journal Entry {0} at {1} is for another amount. Correct or cancel it, then make the Payment Entry by hand."
		).format(owed.name, shared.collecting_company)
	# What the company that took the payment keeps is the seller's cost, not money held for it.
	kept = kept_of(order, shared, amount) if shared else []
	held_back = sum(row[0] for row in kept)
	cost_center = sales_order.get("cost_center") or frappe.db.get_value(
		"Company", sales_order.company, "cost_center"
	)
	entry = frappe.get_doc(
		{
			"doctype": "Payment Entry",
			"payment_type": "Receive",
			"company": sales_order.company,
			"posting_date": paid_on,
			"mode_of_payment": account.mode_of_payment,
			"party_type": "Customer",
			"party": sales_order.customer,
			"paid_from": party_account,
			"paid_to": account.account,
			"paid_amount": flt(amount - held_back, 2),
			"received_amount": charged or flt(amount - held_back, 2),
			"source_exchange_rate": 1,
			"target_exchange_rate": amount / charged if charged else 1,
			"reference_no": (order.transaction_id or _("Store order {0}").format(order.order_number))[:140],
			"reference_date": paid_on,
			"cost_center": sales_order.get("cost_center"),
			"remarks": _("Paid at the store for store order {0} ({1}).").format(
				order.order_number, order.payment_method_title or order.payment_method or "-"
			),
			"references": [
				{
					"reference_doctype": "Sales Order",
					"reference_name": sales_order.name,
					"allocated_amount": amount,
				}
			],
			"deductions": [
				{"account": here, "cost_center": cost_center, "amount": value} for value, _there, here in kept
			],
		}
	)
	carry_tags(sales_order, entry)
	entry.flags.ignore_permissions = True
	entry.insert()
	if shared and not owed:
		made = make_owed_entry(order, shared, paid_into.account, amount, paid_on, kept)
		frappe.db.set_value(order.doctype, order.name, "owed_entry", made, update_modified=False)
		_note(
			sales_order,
			_(
				"{0} took this payment. The store app made the draft Journal Entry {1} in its books: it owes {2} to {3}. Check it and submit it together with the Payment Entry."
			).format(
				shared.collecting_company,
				made,
				f"{sales_order.currency} {amount - held_back:,.2f}",
				sales_order.company,
			),
		)
	return entry.name, None


def account_for(order, company=None):
	"""The Store Connection's row for this order's payment method, or None.

	The store's method code (paystack) or its title (Paystack), capitals not counted. A store that
	sells for two companies (Medusa) lists a method once for each: the row whose account is of the
	Sales Order's company is taken.
	"""
	names = {
		" ".join(str(value).split()).lower()
		for value in (order.payment_method, order.payment_method_title)
		if value
	}
	if not names:
		return None
	rows = frappe.get_all(
		"Bridge Payment Account",
		filters={"parenttype": CONNECTION, "parent": order.external_instance},
		fields=["payment_method", "mode_of_payment", "account"],
		order_by="idx",
	)
	matching = [row for row in rows if " ".join(row.payment_method.split()).lower() in names]
	if company:
		for row in matching:
			if frappe.db.get_value("Account", row.account, "company") == company:
				return row
	return matching[0] if matching else None


def check_payment_accounts(connection):
	"""Store Connection, on save: each method once for each company, into a bank or cash account of a
	company that sells at this store.

	Which company that is, is asked of each row. A WooCommerce shop sells for one company: its Company
	for Orders, or its market's, read from the market the connection names as it is being saved (read
	from the stored record, a market's company was not asked at the first save and for ever after it).
	A Medusa store's orders take their company from the store's stock locations and from who sells
	(``medusa/orders.py``), so its Company for Orders, which it holds for customer requests and trade
	prices, is not the only company that is paid there: it lists a method once for each company, and
	the row whose account is of the Sales Order's company is taken (``account_for``). Only where the
	connection's own lines name the Company for Orders as the one company that sells, an account of
	another company is a slip, and is refused there too. Whatever is saved here, a Payment Entry is
	never made into an account of another company than its Sales Order's (``make_draft_payment_entry``).
	"""
	rows = connection.get("payment_accounts") or []
	if connection.make_payment_entries and not rows:
		frappe.throw(
			_(
				"Add at least one payment method and the account it is paid into, or untick Make Draft Payment Entries for Paid Orders."
			),
			frappe.ValidationError,
		)
	company = (
		frappe.db.get_value(MARKET, connection.market, "order_company")
		if connection.market
		else connection.order_company
	)
	named = companies_named(connection)
	several = connection.store_kind == "medusa" and (not named or bool(named - {company}))
	seen = set()
	for row in rows:
		method = " ".join((row.payment_method or "").split()).lower()
		account = frappe.db.get_value(
			"Account", row.account, ["company", "account_type", "is_group"], as_dict=True
		)
		if (method, account and account.company) in seen:
			frappe.throw(
				_("The payment method {0} is listed twice. Remove one of the two rows.").format(
					row.payment_method
				),
				frappe.ValidationError,
			)
		seen.add((method, account and account.company))
		if not account or account.is_group or account.account_type not in CASH_OR_BANK:
			frappe.throw(
				_("{0} is not a bank or cash account. Choose one that payments are paid into.").format(
					row.account
				),
				frappe.ValidationError,
			)
		if not company or account.company == company or several:
			continue
		if connection.store_kind == "medusa":
			frappe.throw(
				_(
					"The account {0} belongs to {1}, and this connection names {2} alone as the company that sells at this store. Choose one of {2}'s accounts. If {1} sells there too, name it first under Which Company Each Sales Surface Sells For."
				).format(row.account, account.company, company),
				frappe.ValidationError,
			)
		frappe.throw(
			_("The account {0} belongs to another company than {1}. Choose one of {1}'s.").format(
				row.account, company
			),
			frappe.ValidationError,
		)


def companies_named(connection):
	"""The companies a Medusa store's own lines say sell or are paid there: Which Company Each Sales
	Surface Sells For, Who Sells in Each Shop and One Payment for Several Companies. A company that
	sells from its stock location alone (paid plans) is in none of them: only the store knows it."""
	named = set()
	for table, fields in (
		("medusa_surfaces", ("company",)),
		("medusa_sellers", ("company",)),
		("shared_payments", ("collecting_company", "company")),
	):
		for row in connection.get(table) or []:
			named.update(row.get(field) for field in fields if row.get(field))
	return named


def forget_payment_entry(doc, method=None):
	"""Payment Entry, on delete: a store order forgets the draft it made, so that it never stands in the way."""
	for name in frappe.get_all(ORDER, filters={"payment_entry": doc.name}, pluck="name"):
		frappe.db.set_value(ORDER, name, "payment_entry", None, update_modified=False)


def _store_order(sales_order):
	names = [name for name in (sales_order.name, sales_order.get("amended_from")) if name]
	found = frappe.get_all(ORDER, filters={"sales_order": ("in", names)}, pluck="name", limit=1)
	return frappe.get_doc(ORDER, found[0]) if found else None


def _payment_already_there(sales_order):
	return bool(
		frappe.db.sql(
			"""select entry.name from `tabPayment Entry` entry
			join `tabPayment Entry Reference` row on row.parent = entry.name
			where row.reference_doctype = 'Sales Order' and row.reference_name = %s
			and entry.docstatus < 2 limit 1""",
			sales_order,
		)
	)


def _note(sales_order, text):
	sales_order.add_comment("Comment", text)


def _plain(error):
	return " ".join(frappe.utils.strip_html(str(error)).split())[:300] or error.__class__.__name__
