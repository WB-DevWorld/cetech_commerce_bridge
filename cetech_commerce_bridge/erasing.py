# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Erase one customer's details from the store app's own records, because the customer asked.

Only a System Manager does it, for one customer at a time, by pressing a button and typing a word
(docs/PERSONAL_DATA.md; Frank, 5 Dec 2026: on a person's request, never by a clock). Nothing here is
on a timer, and nothing here is called by one.

- ``look`` shows what the store app holds about the customer of one Store Order, Store Customer,
  Trade Account Request or Customer Request. It changes nothing.
- ``erase`` blanks it, once the word is typed and what was shown is still what is there.

**Whose records.** Those of the same customer number at the same store, and those with the same
email at any store. Orders that share only a phone number or an ERPNext Customer may be somebody
else's (a household, a business), so they are named for the person to look at and never erased with it.

**Customer Requests** (customer_requests.py) are found the same way: those with one of the customer's
emails are theirs, and those that share only a phone number or an ERPNext Customer are named and left.
A request loses the name, phone, email and town, and keeps what was asked for, how many and where it
stands. One that is still open is finished first, as an order that waits is: after the erasure nobody
could be told. A line an online shop added up names nobody, so it is never found and has nothing to erase.

**What stays**, because the books need it: the order's number, dates, amounts, what was bought, how
and with which reference it was paid, its Sales Order and its links to ERPNext. ERPNext's own records
(Customer, Contact, Address, Lead, Sales Order and what follows it) are never touched: they are listed
for the person to handle.

**Reading the order again** (``erased_record``) does not bring the details back.
"""

import hashlib
import json
import re

import frappe
from frappe import _
from frappe.utils import format_date, now_datetime

from cetech_commerce_bridge import customer_details
from cetech_commerce_bridge.receiving import HANDLED, HANDLING, MESSAGE, SET_ASIDE
from cetech_commerce_bridge.sending import ATTEMPT, CHANGE
from cetech_commerce_bridge.wording import in_words

ORDER = "Bridge Store Order"
STORE_CUSTOMER = "Bridge Store Customer"
REQUEST = "Bridge Trade Request"
TRADE_CUSTOMER = "Bridge Trade Customer"
# What a customer asked for and could not get (customer_requests.py).
ASK = "Bridge Customer Request"
ASK_FINISHED = ("Customer told", "Closed without goods")
LOG = "Bridge Erasure"
STARTS = (ORDER, STORE_CUSTOMER, REQUEST, ASK)

WORD = "ERASE"
ERASED = "(erased)"

# Of a store's own record of an order, only these are kept: WooCommerce's names, then Medusa's.
KEPT = frozenset(
	"""id parent_id number created_via version status currency currency_symbol prices_include_tax
	date_created date_created_gmt date_modified date_modified_gmt date_paid date_paid_gmt
	date_completed date_completed_gmt discount_total discount_tax shipping_total shipping_tax cart_tax
	total total_tax customer_id payment_method payment_method_title transaction_id line_items
	tax_lines shipping_lines fee_lines coupon_lines refunds

	display_id payment_status fulfillment_status currency_code created_at updated_at canceled_at
	sales_channel_id region_id subtotal tax_total items shipping_methods payment_collections cetech_part
	order_id event""".split()
)
# Plugins write names, phones and streets on an order's lines too, and a refund's reason is free text.
DROPPED_ON_LINES = frozenset({"meta_data", "data", "reason"})
# Of a Medusa line's metadata, whose goods they are.
KEPT_ON_LINES = ("owner", "company", "cetech_seller")

PERSONAL = {
	ORDER: ("customer_name", "customer_email", "customer_phone", "customer_note", "de_area"),
	REQUEST: (
		"business_name",
		"contact_name",
		"phone",
		"email",
		"town",
		"region",
		"tin",
		"registration_number",
		"what_the_business_does",
		"what_and_how_much",
	),
	STORE_CUSTOMER: (),
	TRADE_CUSTOMER: (),
	# What was asked for, how many, where and how it stands are kept: they name nobody.
	ASK: ("customer_name", "phone", "email", "town"),
}
# Words people and stores wrote, where the customer's name, email and phone are taken out.
FREE_TEXT = {
	ORDER: ("problem", "dealt_with_note", "payment_check_note", "paystack_note"),
	REQUEST: ("why_check",),
	ASK: ("note", "closed_why"),
	STORE_CUSTOMER: ("group_note",),
	TRADE_CUSTOMER: ("last_note",),
	MESSAGE: ("result_note", "last_error", "decision_note"),
	CHANGE: ("last_error", "decision_note"),
}
# An order that is waiting for its payment at the store: nothing here is being done with it.
UNPAID = ("pending", "failed", "checkout-draft")
UNPAID_AT_MEDUSA = ("not_paid", "awaiting", "-")
MOST_SHOWN = 20


# What a System Manager presses
# -----------------------------


@frappe.whitelist()
def look(doctype, name):
	"""What the store app holds about this customer, and what would be left. Changes nothing."""
	_check()
	return _shown(_held(doctype, name))


@frappe.whitelist(methods=["POST"])
def erase(doctype, name, seen, typed):
	"""Blank this customer's details in the store app. ``seen`` is what ``look`` gave with its list."""
	_check()
	if str(typed or "").strip() != WORD:
		frappe.throw(
			_("Nothing was erased. Type {0} in capital letters to confirm.").format(WORD),
			frappe.ValidationError,
		)
	held = _held(doctype, name)
	if held.blocked:
		frappe.throw(_("Nothing was erased. {0}").format(" ".join(held.blocked)), frappe.ValidationError)
	if seen != held.seen:
		frappe.throw(
			_("Nothing was erased: something has changed since the list was shown. Look at it again."),
			frappe.ValidationError,
		)
	without = _taker_out(held)
	now = now_datetime()
	_erase_orders(held, without, now)
	_erase_messages(held, without)
	_erase_changes(held, without)
	for request in held.requests:
		_blank(REQUEST, request, without)
	for customer in held.customers:
		number = frappe.db.get_value(STORE_CUSTOMER, customer, "store_customer_id")
		_blank(STORE_CUSTOMER, customer, without, title=_("Customer {0}").format(number)[:140])
	for customer in held.trade_customers:
		_blank(TRADE_CUSTOMER, customer, without)
	for ask in held.asks:
		_blank(ASK, ask.name, without, details_erased_on=now)
		# The note under the bell to whoever wrote the request down names the customer.
		frappe.db.delete("Notification Log", {"document_type": ASK, "document_name": ask.name})
	log = frappe.get_doc(
		{
			"doctype": LOG,
			"erased_on": now,
			"erased_by": frappe.session.user,
			"store_orders": len(held.orders),
			"incoming_messages": len(held.messages),
			"store_customers": len(held.customers),
			"trade_requests": len(held.requests),
			"customer_requests": len(held.asks),
			"left_in_erpnext": ", ".join(f"{row['label']}: {row['total']}" for row in held.erpnext) or None,
		}
	)
	log.flags.from_erasing = True
	log.insert(ignore_permissions=True)
	return {"log": log.name, "erpnext": held.erpnext, "words": _words(held)}


def _check():
	"""System Managers only."""
	if frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles():
		frappe.throw(
			_("Only a System Manager may erase a customer's details. Ask one."), frappe.PermissionError
		)


# An order that comes again
# -------------------------


def is_erased(store, number):
	"""Whether the details of this order's customer were erased."""
	return bool(
		number
		and frappe.db.exists(
			ORDER,
			{"external_instance": store, "store_order_id": str(number), "details_erased_on": ("is", "set")},
		)
	)


def erased_record(record):
	"""The store's record of an order with only what the books need."""
	kept = {key: value for key, value in (record or {}).items() if key in KEPT}
	for key, value in kept.items():
		if isinstance(value, list) and key != "payment_collections":
			kept[key] = [line_kept(row) for row in value]
	return kept


def erased_words():
	return _(
		"The customer asked for their details to be erased, so no Sales Order is made from this order. If it is still to be sent, make the Sales Order by hand, then press Dealt With by Hand."
	)


def line_kept(row):
	"""One line, delivery, fee or refund of an order, without what may name a person."""
	if not isinstance(row, dict):
		return row
	kept = {key: value for key, value in row.items() if key not in DROPPED_ON_LINES}
	if "metadata" in kept:
		metadata = kept.get("metadata") or {}
		kept["metadata"] = {key: metadata[key] for key in KEPT_ON_LINES if metadata.get(key)}
	return kept


# What is held
# ------------


def _held(doctype, name):
	if doctype not in STARTS or not frappe.db.exists(doctype, name):
		frappe.throw(_("This record does not exist. Load the page again."), frappe.DoesNotExistError)
	numbers, emails, start = set(), set(), None
	if doctype == ASK:
		start = frappe.db.get_value(ASK, name, ["customer_name", "phone", "email"], as_dict=True)
		if not (start.customer_name or start.phone or start.email):
			frappe.throw(
				_(
					"This request names no customer, so there is nothing to erase. A line an online shop added up holds no name, phone or email."
				),
				frappe.ValidationError,
			)
		emails.add(start.email)
	elif doctype == ORDER:
		start = frappe.db.get_value(
			ORDER, name, ["external_instance", "store_customer_id", "customer_email"], as_dict=True
		)
		numbers.add((start.external_instance, start.store_customer_id))
		emails.add(start.customer_email)
	elif doctype == STORE_CUSTOMER:
		numbers.add(frappe.db.get_value(doctype, name, ["external_instance", "store_customer_id"]))
	else:
		start = frappe.db.get_value(
			REQUEST, name, ["external_instance", "medusa_customer_id", "email"], as_dict=True
		)
		numbers.add((start.external_instance, start.medusa_customer_id))
		emails.add(start.email)
	numbers = {(store, str(number)) for store, number in numbers if store and number}

	orders = {name} if doctype == ORDER else set()
	requests = {name} if doctype == REQUEST else set()
	asks = {name} if doctype == ASK else set()
	for store, number in numbers:
		of_number = {"external_instance": store, "store_customer_id": number}
		orders.update(frappe.get_all(ORDER, filters=of_number, pluck="name"))
		requests.update(
			frappe.get_all(
				REQUEST, filters={"external_instance": store, "medusa_customer_id": number}, pluck="name"
			)
		)
	# The emails that customer number was used with; then every record with one of these emails.
	emails.update(_values(ORDER, orders, "customer_email"))
	emails.update(_values(REQUEST, requests, "email"))
	emails = sorted({str(email).strip().lower() for email in emails if email and str(email).strip()})
	if emails:
		orders.update(frappe.get_all(ORDER, filters={"customer_email": ("in", emails)}, pluck="name"))
		requests.update(frappe.get_all(REQUEST, filters={"email": ("in", emails)}, pluck="name"))
		asks.update(frappe.get_all(ASK, filters={"email": ("in", emails)}, pluck="name"))

	held = frappe._dict(numbers=numbers, emails=emails, requests=sorted(requests))
	held.asks = frappe.get_all(
		ASK,
		filters={"name": ("in", sorted(asks) or [""])},
		fields=["name", "customer_name", "phone", "email", "customer", "status", "creation"],
		order_by="creation asc, name asc",
		limit=0,
	)
	held.orders = frappe.get_all(
		ORDER,
		filters={"name": ("in", sorted(orders) or [""])},
		fields=[
			"name",
			"external_instance",
			"store_order_id",
			"order_number",
			"store_status",
			"intake_state",
			"date_created",
			"date_paid",
			"customer_name",
			"customer_phone",
			"customer",
			"sales_order",
			"store_record",
		],
		order_by="date_created asc, name asc",
		limit=0,
	)
	held.customers, held.trade_customers = [], []
	for store, number in sorted(numbers):
		held.customers += frappe.get_all(
			STORE_CUSTOMER, filters={"external_instance": store, "store_customer_id": number}, pluck="name"
		)
		held.trade_customers += frappe.get_all(
			TRADE_CUSTOMER, filters={"external_instance": store, "medusa_customer_id": number}, pluck="name"
		)
	held.messages = _messages(held)
	held.maybe = _maybe(held)
	held.maybe_asks = _maybe_asks(held)
	held.erpnext = _in_erpnext(held)
	held.blocked = _blocked(held)
	names = [
		*(row.name for row in held.orders),
		*(row.name for row in held.messages),
		*(row.name for row in held.asks),
		*held.requests,
		*held.customers,
		*held.trade_customers,
	]
	held.seen = hashlib.sha256("|".join(sorted(names)).encode()).hexdigest()
	return held


def _values(doctype, names, field):
	return frappe.get_all(doctype, filters={"name": ("in", sorted(names) or [""])}, pluck=field)


def _messages(held):
	"""The messages about these orders, and any other whose content is this customer's."""
	fields = ["name", "status", "business_key", "external_instance"]
	found = {}
	keys = {}
	for order in held.orders:
		keys.setdefault(order.external_instance, set()).add(f"order:{order.store_order_id}")
	for store, about in keys.items():
		for row in frappe.get_all(
			MESSAGE,
			filters={"external_instance": store, "business_key": ("in", sorted(about))},
			fields=fields,
			limit=0,
		):
			found[row.name] = row
	marks = [(None, email) for email in held.emails]
	marks += [(store, f'"customer_id":{json.dumps(number)}') for store, number in held.numbers]
	marks += [(store, f'"customer_id":{number}') for store, number in held.numbers if number.isdigit()]
	for store, mark in marks:
		like = "%" + re.sub(r"([\\%_])", r"\\\1", mark) + "%"
		filters = {"payload": ("like", like), **({"external_instance": store} if store else {})}
		for row in frappe.get_all(MESSAGE, filters=filters, fields=[*fields, "payload"], limit=0):
			# 55 is not 551, and another customer's email may end with this one.
			if re.search(rf"(?<![\w.+-]){re.escape(mark)}(?![\w-])", row.pop("payload") or "", re.IGNORECASE):
				found.setdefault(row.name, row)
	return sorted(found.values(), key=lambda row: row.name)


def _phones(held):
	"""The phone numbers of the records that are surely this customer's, each as its last digits."""
	phones = {_last_digits(number) for row in held.orders for number in _numbers(row.customer_phone)}
	phones.update(_last_digits(number) for row in held.asks for number in _numbers(row.phone))
	return phones - {""}


def _erpnext_customers(held):
	return sorted({row.customer for row in (*held.orders, *held.asks) if row.customer})


def _maybe_asks(held):
	"""Customer Requests that share a phone number or an ERPNext Customer with these, and nothing surer."""
	ours = [row.name for row in held.asks] or [""]
	fields = ["name", "customer_name", "creation"]
	found = {}
	for digits in _phones(held):
		for row in frappe.db.sql(
			f"""select {", ".join(fields)} from `tab{ASK}`
			where regexp_replace(ifnull(phone, ''), '[^0-9]', '') like %s and name not in %s""",
			(f"%{digits}", ours),
			as_dict=True,
		):
			found[row.name] = row
	customers = _erpnext_customers(held)
	if customers:
		for row in frappe.get_all(
			ASK, filters={"customer": ("in", customers), "name": ("not in", ours)}, fields=fields, limit=0
		):
			found[row.name] = row
	return sorted(found.values(), key=lambda row: row.name)


def _maybe(held):
	"""Orders that share a phone number or an ERPNext Customer with these, and nothing surer."""
	ours = [row.name for row in held.orders] or [""]
	fields = ["name", "order_number", "customer_name", "external_instance"]
	found = {}
	for digits in _phones(held):
		for row in frappe.db.sql(
			f"""select {", ".join(fields)} from `tab{ORDER}`
			where regexp_replace(ifnull(customer_phone, ''), '[^0-9]', '') like %s and name not in %s""",
			(f"%{digits}", ours),
			as_dict=True,
		):
			found[row.name] = row
	customers = _erpnext_customers(held)
	if customers:
		for row in frappe.get_all(
			ORDER,
			filters={"customer": ("in", customers), "name": ("not in", ours)},
			fields=fields,
			limit=0,
		):
			found[row.name] = row
	return sorted(found.values(), key=lambda row: row.name)


def _blocked(held):
	"""Why this may not be erased yet, in sentences."""
	blocked = []
	waiting = [
		row.order_number
		for row in held.orders
		if row.intake_state == "Needs a Person" or (row.intake_state == "Waiting" and not _unpaid(row))
	]
	if waiting:
		blocked.append(
			_(
				"Store orders still waiting to be dealt with: {0}. Make their Sales Orders or press Dealt With by Hand first."
			).format(_some(waiting))
		)
	open_asks = [row.name for row in held.asks if row.status not in ASK_FINISHED]
	if open_asks:
		blocked.append(
			_(
				"Customer requests still open: {0}. Tell the customer and press Customer Told, or press Close Without Goods, on each first."
			).format(_some(open_asks))
		)
	unfinished = [row for row in held.messages if row.status not in (HANDLED, SET_ASIDE)]
	if unfinished:
		blocked.append(
			in_words(
				len(unfinished),
				_(
					"1 incoming message about this customer is not finished. Wait a few minutes, or set it aside."
				),
				_(
					"{0} incoming messages about this customer are not finished. Wait a few minutes, or set them aside."
				),
			)
		)
	return blocked


def _unpaid(row):
	status = str(row.store_status or "")
	if status == "on-hold" and not row.get("date_paid"):
		# A WooCommerce shop holds it until a person has seen its money: the rule of
		# woocommerce/orders.py (`waits_for_its_money`), which imports this file and so is not asked.
		return True
	return status in UNPAID or status.rpartition(" / ")[2] in UNPAID_AT_MEDUSA


def _in_erpnext(held):
	"""ERPNext's records that hold this customer, which only a person changes: ``[{doctype, label, total, names}]``."""
	emails = held.emails or [""]
	customers = set(_erpnext_customers(held))
	customers.update(_values(STORE_CUSTOMER, held.customers, "customer"))
	customers.update(_values(TRADE_CUSTOMER, held.trade_customers, "customer"))
	customers.update(_values(REQUEST, held.requests, "customer"))
	customers = sorted(customer for customer in customers if customer) or [""]
	sales_orders = {row.sales_order for row in held.orders if row.sales_order}
	sales_orders.update(frappe.get_all("Sales Order", filters={"customer": ("in", customers)}, pluck="name"))

	def linked(parenttype):
		return frappe.get_all(
			"Dynamic Link",
			filters={"parenttype": parenttype, "link_doctype": "Customer", "link_name": ("in", customers)},
			pluck="parent",
		)

	leads = set(_values(REQUEST, held.requests, "lead"))
	leads.update(frappe.get_all("Lead", filters={"email_id": ("in", emails)}, pluck="name"))
	contacts = set(linked("Contact"))
	contacts.update(frappe.get_all("Contact Email", filters={"email_id": ("in", emails)}, pluck="parent"))
	addresses = set(linked("Address"))
	addresses.update(frappe.get_all("Address", filters={"email_id": ("in", emails)}, pluck="name"))
	of_customer = {"customer": ("in", customers)}
	ours = [row.name for row in (*held.orders, *held.asks)] + held.requests
	rows = (
		("Customer", _("Customers"), set(customers)),
		("Contact", _("Contacts"), contacts),
		("Address", _("Addresses"), addresses),
		("Lead", _("Leads"), leads),
		("Sales Order", _("Sales Orders"), sales_orders),
		(
			"Delivery Note",
			_("Delivery Notes"),
			set(frappe.get_all("Delivery Note", filters=of_customer, pluck="name")),
		),
		(
			"Sales Invoice",
			_("Sales Invoices"),
			set(frappe.get_all("Sales Invoice", filters=of_customer, pluck="name")),
		),
		(
			"Payment Entry",
			_("Payment Entries"),
			set(
				frappe.get_all(
					"Payment Entry",
					filters={"party_type": "Customer", "party": ("in", customers)},
					pluck="name",
				)
			),
		),
		(
			"File",
			_("Files attached to these records"),
			set(frappe.get_all("File", filters={"attached_to_name": ("in", ours or [""])}, pluck="name")),
		),
		(
			"Communication",
			_("Emails about these records"),
			set(
				frappe.get_all(
					"Communication", filters={"reference_name": ("in", ours or [""])}, pluck="name"
				)
			),
		),
	)
	result = []
	for doctype, label, names in rows:
		names = sorted(name for name in names if name)
		if names:
			result.append(
				{"doctype": doctype, "label": label, "total": len(names), "names": names[:MOST_SHOWN]}
			)
	return result


def _shown(held):
	names = {" ".join(str(row.customer_name or "").lower().split()) for row in held.orders} - {""}
	maybe = len(held.maybe) + len(held.maybe_asks)
	return {
		"seen": held.seen,
		"word": WORD,
		"blocked": held.blocked,
		"words": _words(held),
		"emails": held.emails,
		"several_names": len(names) if len(names) > 1 else 0,
		"orders": [_order_shown(row) for row in held.orders],
		"requests": [_ask_shown(row) for row in held.asks],
		"maybe": [_order_shown(row) for row in held.maybe[:MOST_SHOWN]],
		"maybe_requests": [_ask_shown(row) for row in held.maybe_asks[:MOST_SHOWN]],
		"maybe_words": in_words(
			maybe,
			_(
				"1 other order or customer request has the same phone number or the same ERPNext Customer. It may be somebody else's, so it is not erased with these. If it is this customer's, open it and erase from there."
			),
			_(
				"{0} other orders or customer requests have the same phone number or the same ERPNext Customer. They may be somebody else's, so they are not erased with these. If one is this customer's, open it and erase from there."
			),
		),
		"erpnext": held.erpnext,
	}


def _order_shown(row):
	return {
		"name": row.name,
		"number": row.order_number,
		"store": row.external_instance,
		"who": row.customer_name,
		"placed": format_date(row.date_created) if row.get("date_created") else None,
	}


def _ask_shown(row):
	return {
		"name": row.name,
		"who": row.customer_name,
		"asked": format_date(row.creation) if row.get("creation") else None,
	}


def _words(held):
	parts = [
		in_words(len(held.orders), _("1 store order"), _("{0} store orders")),
		in_words(len(held.messages), _("1 incoming message"), _("{0} incoming messages")),
	]
	if held.customers:
		parts.append(in_words(len(held.customers), _("1 store customer"), _("{0} store customers")))
	if held.requests:
		parts.append(
			in_words(len(held.requests), _("1 trade account request"), _("{0} trade account requests"))
		)
	if held.asks:
		parts.append(in_words(len(held.asks), _("1 customer request"), _("{0} customer requests")))
	return ", ".join(parts)


def _some(values):
	values = [str(value) for value in values]
	more = len(values) - MOST_SHOWN
	text = ", ".join(values[:MOST_SHOWN])
	return _("{0} and {1} more").format(text, more) if more > 0 else text


# Blanking
# --------


def _erase_orders(held, without, now):
	for row in held.orders:
		_blank(
			ORDER,
			row.name,
			without,
			title=_("Order {0}: details erased").format(row.order_number or row.store_order_id)[:140],
			store_record=json.dumps(
				erased_record(frappe.parse_json(row.store_record or "{}")), sort_keys=True, default=str
			),
			details_erased_on=now,
			details_erased_by=frappe.session.user,
		)


def _erase_messages(held, without):
	for row in held.messages:
		payload = frappe.parse_json(frappe.db.get_value(MESSAGE, row.name, "payload") or "{}")
		_blank(MESSAGE, row.name, without, payload=erased_payload(payload))
		_attempts(HANDLING, "incoming_message", row.name, without)


def erased_payload(payload):
	"""The content of a message about an order, with only what the books need."""
	return json.dumps(erased_record(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _erase_changes(held, without):
	"""What was sent to the store about these orders holds no details; what a store answered may."""
	ours = {row.name for row in held.orders}
	stores = sorted({row.external_instance for row in held.orders}) or [""]
	for change in frappe.get_all(
		CHANGE,
		filters={"operation": ("like", "order.%"), "external_instance": ("in", stores)},
		fields=["name", "payload"],
		limit=0,
	):
		if (frappe.parse_json(change.payload or "{}") or {}).get("store_order") in ours:
			_blank(CHANGE, change.name, without)
			_attempts(ATTEMPT, "outgoing_change", change.name, without)


def _attempts(doctype, field, parent, without):
	for row in frappe.get_all(doctype, filters={field: parent}, fields=["name", "error_message"], limit=0):
		if row.error_message and without(row.error_message) != row.error_message:
			frappe.db.set_value(
				doctype, row.name, "error_message", without(row.error_message), update_modified=False
			)


def _blank(doctype, name, without, **values):
	"""Empty the personal fields of one record, its comments and its kept versions."""
	personal = PERSONAL.get(doctype, ())
	values.update(dict.fromkeys(personal))
	fields = FREE_TEXT[doctype]
	texts = frappe.db.get_value(doctype, name, fields, as_dict=True)
	values.update({field: without(texts[field]) for field in fields if texts.get(field)})
	if values:
		frappe.db.set_value(doctype, name, values, update_modified=False)
	about = {"reference_doctype": doctype, "reference_name": name}
	for comment in frappe.get_all("Comment", filters=about, fields=["name", "content"], limit=0):
		if comment.content and without(comment.content) != comment.content:
			frappe.db.set_value(
				"Comment", comment.name, "content", without(comment.content), update_modified=False
			)
	hidden = {*personal, "title", "store_record"}
	for version in frappe.get_all(
		"Version", filters={"ref_doctype": doctype, "docname": name}, fields=["name", "data"], limit=0
	):
		data = frappe.parse_json(version.data or "{}")
		for change in data.get("changed") or []:
			change[1:] = [
				ERASED
				if value and change[0] in hidden
				else without(value)
				if isinstance(value, str)
				else value
				for value in change[1:]
			]
		frappe.db.set_value("Version", version.name, "data", frappe.as_json(data), update_modified=False)


def _taker_out(held):
	"""A function that takes this customer's names, emails and phones out of a text."""
	names, emails, phones = set(), set(held.emails), set()
	blocks = [{"name": row.customer_name, "phone": row.customer_phone, "email": None} for row in held.orders]
	blocks += [{"name": row.customer_name, "phone": row.phone, "email": row.email} for row in held.asks]
	for row in held.orders:
		record = frappe.parse_json(row.store_record or "{}") or {}
		blocks += [
			record.get(key) or {}
			for key in ("billing", "shipping", "billing_address", "shipping_address", "customer")
		]
		# As it was typed, also where ERPNext takes it for no email address (customer_details.py).
		blocks.append({"email": record.get("email")})
	for request in held.requests:
		values = frappe.db.get_value(
			REQUEST, request, ["contact_name", "business_name", "phone", "email"], as_dict=True
		)
		blocks.append({"name": values.contact_name, "company": values.business_name, **values})
	for block in blocks:
		if not isinstance(block, dict):
			continue
		for key in ("name", "first_name", "last_name"):
			names.update(re.findall(r"[^\W\d_]{3,}", str(block.get(key) or "")))
		for key in ("company", "company_name"):
			if len(str(block.get(key) or "").strip()) > 2:
				names.add(str(block[key]).strip())
		emails.add(str(block.get("email") or "").strip().lower())
		phones.update(_last_digits(number) for number in _numbers(block.get("phone")))
	patterns = [rf"(?<![\w.+-]){re.escape(email)}(?![\w-])" for email in sorted(emails - {""})]
	patterns += [
		r"(?<!\d)\+?(?:\d[\s().-]*){0,4}" + r"[\s().-]*".join(phone) + r"(?!\d)"
		for phone in sorted(phones - {""})
	]
	# The longest first, so that a business's whole name goes before a word of it.
	patterns += [rf"(?<!\w){re.escape(name)}(?!\w)" for name in sorted(names, key=lambda n: (-len(n), n))]
	if not patterns:
		return lambda text: text
	pattern = re.compile("|".join(patterns), re.IGNORECASE)
	return lambda text: pattern.sub(ERASED, text)


def _numbers(typed):
	"""Each phone number in what somebody typed: a customer may give two in one box."""
	return customer_details.phones(typed) or [typed]


def _last_digits(phone):
	"""The part of a phone number that stays the same however it is written: 020 000 0000, +233 20..."""
	digits = re.sub(r"\D", "", str(phone or ""))
	return digits[-9:] if len(digits) >= 9 else ""
