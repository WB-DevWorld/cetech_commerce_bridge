# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Each company's tax lines, from ERPNext to a Medusa store, and back again on its orders.

Frank's "yes" of 18 Dec 2026: ERPNext is the one source of tax. Medusa shows the tax lines that
ERPNext keeps for each company, inside the price, and keeps no switch of its own (CETECH_Medusa,
``docs/handover/GHANA-TAX.md``). Off until a System Manager ticks Send Tax Lines to This Store on the
connection; and, as for everything sent, nothing leaves until the store is Live, its key is Read and
Write and Sending to This Store Is Allowed is ticked.

- **Which template.** A company's sales template with its tax inside the price: every row "On Net
  Total" and "Is this Tax included in Basic Rate?" ticked. On CETECH's set-up that is "Inclusive -
  Ghana Standard Sales 2026", the tills' template (CETECH-ERPNext ``erpnext/tax/company_tax.py``).
  One enabled template: the company charges its rows. None enabled but one switched off (the VAT
  switch disables it): the company charges no tax, and Medusa is told so. None at all, or two
  enabled: nothing is sent for that company, and the note says why.
- **Each line.** One for each row of the template with a rate above nought, in its order: its name
  is the row's account name without "Output" and "Payable" (``Output VAT Payable`` gives ``VAT``),
  its code that name in capitals (``VAT``, ``NHIL``, ``GETFUND``), its rate the row's rate, a
  percentage of the net, not compounded.
- **Which company at Medusa.** The short word (``company`` metadata) of the company's stock
  locations at Medusa, as for products: ``cetech`` for CETECH Ghana, ``cb`` for Consolidated
  Businesses.
- **When.** Every hour, and soon after a sales template is saved, a company's lines go on the send
  list when they differ from the last ones put there. Send tax lines now sends every company's
  again: Medusa asks for that after it adds delivery options. Sending the same lines twice changes
  nothing at Medusa.

On a Medusa order, each line and delivery carries its tax lines by code. ``medusa/orders.py`` books
each code to the account of the same row of the template (``tax_accounts``), so VAT, NHIL and
GETFund each reach their own account.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from cetech_commerce_bridge.medusa.client import (
	CONNECTION,
	MedusaClient,
	NoKey,
	StoreRefused,
	StoreUnreachable,
	no_key_words,
	why_unreachable,
)
from cetech_commerce_bridge.medusa.locations import location_map
from cetech_commerce_bridge.sending import CHANGE, MANAGER_ROLES, WITHDRAWN_STATUSES
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.store_kinds import MEDUSA, stores

TAX_LINES = "tax.lines.save"
TEMPLATE = "Sales Taxes and Charges Template"
TEMPLATE_ROW = "Sales Taxes and Charges"
ON_NET_TOTAL = "On Net Total"


def queue_due_stores():
	"""Scheduler, hourly: put changed tax lines on the send list for every Medusa store that asks."""
	for store in stores({"send_tax_lines": 1}, kind=MEDUSA):
		try:
			queue_tax_lines(store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: Medusa tax lines for {store}")


def on_template_change(doc, method=None):
	"""A sales template was saved: work the tax lines out again soon. Only a note: it stops nothing."""
	if stores({"send_tax_lines": 1}, kind=MEDUSA):
		frappe.enqueue(
			"cetech_commerce_bridge.medusa.tax_lines.queue_due_stores",
			queue="short",
			enqueue_after_commit=True,
			job_id="bridge-medusa-tax-lines",
			deduplicate=True,
		)


@frappe.whitelist(methods=["POST"])
def send_tax_lines_now(store):
	"""Work out the tax lines of one Medusa store now. Returns what was found."""
	_check_manager()
	if not frappe.db.get_value(CONNECTION, store, "send_tax_lines"):
		frappe.throw(_("Tick Send Tax Lines to This Store on the connection first."), frappe.ValidationError)
	# Pressed by a person: sent again even when unchanged, for delivery options new at Medusa.
	return queue_tax_lines(store, again=True)


def queue_tax_lines(store, client=None, commit=True, again=False):
	"""Put each company's tax lines that changed (``again``: every company's) on the send list. Returns counts."""
	counts = frappe._dict(companies=0, listed=0, unchanged=0, set_aside=0)
	try:
		client = client or MedusaClient(store)
		locations = location_map(client)
	except NoKey:
		_note(store, no_key_words(), commit)
		return counts
	except StoreUnreachable as exc:
		_note(
			store,
			_("The store could not be reached: {0}. No tax line was worked out.").format(
				why_unreachable(exc)
			),
			commit,
		)
		return counts
	except StoreRefused as exc:
		_note(
			store, _("The store refused the reading ({0}). No tax line was worked out.").format(exc), commit
		)
		return counts
	problems, said = [], []
	for word, company in sorted(company_words(locations, problems).items()):
		counts.companies += 1
		body, problem = body_for(word, company)
		if problem:
			counts.set_aside += 1
			problems.append(problem)
			continue
		key = f"tax:{word}"
		said.append(_describe(body, company))
		if not again and last_body(store, key) == body:
			counts.unchanged += 1
			continue
		enqueue_change(
			external_instance=store,
			operation=TAX_LINES,
			business_key=key,
			payload=body,
			title=_("Tax lines of {0}: {1}").format(company, _short(body)),
			revision=next_revision(store, key),
		)
		counts.listed += 1
	words = [
		_("{0} companies; {1} put on the send list; {2} unchanged; {3} set aside.").format(
			counts.companies, counts.listed, counts.unchanged, counts.set_aside
		),
		*said,
		*problems,
	]
	_note(store, " ".join(words), commit)
	return counts


def company_words(locations, problems):
	"""``{Medusa company word: ERPNext Company}`` from the store's usable stock locations."""
	found = {}
	for location in locations.values():
		if location.problem or not location.company_key:
			continue
		if found.setdefault(location.company_key, location.company) != location.company:
			problems.append(
				_(
					"The company word {0} is on Medusa stock locations of two ERPNext companies ({1}, {2}): no tax line is sent for it."
				).format(location.company_key, found[location.company_key], location.company)
			)
			found[location.company_key] = None
	return {word: company for word, company in found.items() if company}


def body_for(word, company):
	"""What Medusa is to hold for one company, and None; or None and why not, in words."""
	template, enabled, problem = company_template(company)
	if problem:
		return None, problem
	lines = template_lines(template) if enabled else []
	if enabled and not lines:
		return None, _("The template {0} of {1} has no row with a rate: nothing is sent for it.").format(
			template, company
		)
	codes = [line["code"] for line in lines]
	if len(set(codes)) != len(codes):
		return None, _(
			"Two rows of the template {0} of {1} come to the same tax code ({2}): nothing is sent for it. Each row needs its own tax account."
		).format(template, company, ", ".join(codes))
	return {
		"company": word,
		"enabled": bool(enabled),
		"included_in_price": True,
		"lines": lines,
		"source": {"erpnext_company": company[:140], "template": template[:140]},
	}, None


def company_template(company):
	"""The company's tax-inside-the-price sales template: (name, enabled, problem)."""
	enabled, switched_off = [], []
	for template in frappe.get_all(
		TEMPLATE, filters={"company": company}, fields=["name", "disabled"], order_by="name"
	):
		rows = _rows(template.name)
		if rows and all(cint(row.included_in_print_rate) and row.charge_type == ON_NET_TOTAL for row in rows):
			(switched_off if cint(template.disabled) else enabled).append(template.name)
	if len(enabled) == 1:
		return enabled[0], True, None
	if len(enabled) > 1:
		return (
			None,
			False,
			_(
				"{0} has {1} enabled sales templates with the tax inside the price ({2}): Medusa can be told only one. Disable the others."
			).format(company, len(enabled), ", ".join(enabled)),
		)
	if switched_off:
		return switched_off[0], False, None
	return (
		None,
		False,
		_(
			'{0} has no sales template with the tax inside the price (every row "On Net Total", included in the rate): nothing is sent for it, and Medusa keeps its standard Ghana rates.'
		).format(company),
	)


def template_lines(template):
	"""Medusa's tax lines for one template: one for each row with a rate."""
	return [
		{"code": tax_code(name), "name": name, "rate": flt(row.rate, 4)}
		for row in _rows(template)
		if flt(row.rate) > 0
		for name in (tax_name(row.account_head),)
	]


def tax_accounts(company):
	"""``{tax code: account}`` from the company's template, switched off or not; {} without one."""
	template, _enabled, problem = company_template(company)
	if problem:
		return {}
	return {tax_code(tax_name(row.account_head)): row.account_head for row in _rows(template)}


def tax_name(account):
	"""``Output VAT Payable - CETECH`` gives ``VAT``: the account's own name, without Output and Payable."""
	name = frappe.db.get_value("Account", account, "account_name") or str(account or "").rsplit(" - ", 1)[0]
	short = re.sub(r"(?i)^output\s+|\s+payable$", "", name.strip()).strip()
	return (short or name.strip())[:60]


def tax_code(name):
	"""``GETFund`` gives ``GETFUND``: capitals, digits, - and _ only, as Medusa keeps a code."""
	return re.sub(r"[^A-Z0-9_-]+", "_", str(name).upper()).strip("_")[:32] or "TAX"


def _rows(template):
	return frappe.get_all(
		TEMPLATE_ROW,
		filters={"parent": template, "parenttype": TEMPLATE},
		fields=["charge_type", "account_head", "rate", "included_in_print_rate"],
		order_by="idx",
	)


def _short(body):
	if not body["enabled"]:
		return _("no tax")
	return ", ".join(f"{line['name']} {line['rate']:g}%" for line in body["lines"])


def _describe(body, company):
	return _("{0} ({1} at Medusa): {2}.").format(company, body["company"], _short(body))


def last_body(store, key, operation=TAX_LINES):
	"""What was last put on the send list under this key and not taken back, or None."""
	payload = frappe.db.get_value(
		CHANGE,
		{
			"external_instance": store,
			"operation": operation,
			"business_key": key,
			"status": ("not in", WITHDRAWN_STATUSES),
		},
		"payload",
		order_by="revision desc, creation desc",
	)
	return frappe.parse_json(payload) if payload else None


def next_revision(store, key, operation=TAX_LINES):
	newest = frappe.db.sql(
		f"""select max(revision) from `tab{CHANGE}`
		where external_instance = %s and operation = %s and business_key = %s""",
		(store, operation, key),
	)[0][0]
	return int(newest or 0) + 1


def _note(store, text, commit):
	frappe.db.set_value(
		CONNECTION,
		store,
		{"last_tax_lines_on": now_datetime(), "last_tax_lines_note": text[:2000]},
		update_modified=False,
	)
	if commit:
		frappe.db.commit()


def _check_manager():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
