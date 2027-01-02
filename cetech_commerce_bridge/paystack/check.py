# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Does Paystack agree that a store order was paid? (docs/ORDERS.md, Checked with Paystack.)

Off until **Check Payments with Paystack** is ticked on the Store Connection and its key is typed there.
Then each paid order that arrives is looked up once, by its payment reference. When Paystack does not hold
the payment, says it did not succeed, or took another amount or currency, the order waits for a person as
any payment that needs checking does. When Paystack agrees, that is written on the order and nothing else
changes: an agreeing answer never takes away what a person has to look at.

Nothing is changed at Paystack or at the store.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from cetech_commerce_bridge.paystack.client import PaystackUnavailable, verify
from cetech_commerce_bridge.store_kinds import READING_LINE

CONNECTION = "Bridge Store Connection"
ORDER = "Bridge Store Order"

AGREES = "Agrees"
DOES_NOT_AGREE = "Does Not Agree"
# Orders looked up for one store in one run, the newest first.
AT_ONCE = 50


def stands_against(order):
	"""Whether Paystack's answer still makes this order wait for a person. A person's word is above it."""
	from cetech_commerce_bridge.woocommerce.orders import DEALT_WITH, NOT_FOR_ERPNEXT

	return (
		order.get("paystack_result") == DOES_NOT_AGREE
		and not order.get("payment_checked_on")
		and order.get("intake_state") not in (DEALT_WITH, NOT_FOR_ERPNEXT)
	)


def queue_due_stores():
	"""Every five minutes: a job for each store that is ticked and has a payment to look up."""
	for store in frappe.get_all(CONNECTION, filters={"check_paystack": 1}, pluck="name"):
		if _due(store, limit=1):
			frappe.enqueue(
				"cetech_commerce_bridge.paystack.check.check_store",
				queue=READING_LINE,
				timeout=25 * 60,
				connection=store,
				job_id=f"bridge-paystack-{store}",
				deduplicate=True,
			)


def check_store(connection, commit=True):
	"""Look up this store's paid orders that were not looked up yet. Returns counts."""
	counts = {AGREES: 0, DOES_NOT_AGREE: 0, "not found yet": 0}
	if not cint(frappe.db.get_value(CONNECTION, connection, "check_paystack")):
		return counts
	key_works = _has_found_one(connection)
	note = None
	for row in _due(connection):
		try:
			found = verify(connection, row.transaction_id)
		except PaystackUnavailable as error:
			# The next ones would get the same answer: all are asked about again in five minutes.
			note = _("{0} No payment was checked; it is tried again every five minutes.").format(error)
			break
		if found is None and not key_works:
			# A key of another Paystack account finds nothing. That must not stop every order of the store.
			counts["not found yet"] += 1
			continue
		key_works = True
		counts[_keep(row.name, row.transaction_id, found)] += 1
		if commit:
			frappe.db.commit()
	if not note and counts["not found yet"]:
		note = _(
			"Paystack has not found any payment of this store with this key ({0} asked about). Check that the key is of the Paystack account this store is paid into. No order was stopped for it."
		).format(counts["not found yet"])
	if note or counts[AGREES] or counts[DOES_NOT_AGREE]:
		frappe.db.set_value(
			CONNECTION,
			connection,
			{
				"paystack_checked_on": now_datetime(),
				"paystack_note": note
				or _("{0} agreed, {1} did not agree.").format(counts[AGREES], counts[DOES_NOT_AGREE]),
			},
			update_modified=False,
		)
		if commit:
			frappe.db.commit()
	return counts


@frappe.whitelist(methods=["POST"])
def check_order(name):
	"""Ask Paystack about one order now, on a person's press. Returns what it said, in words."""
	from cetech_commerce_bridge.woocommerce.orders import READERS, _check

	_check(READERS)
	order = frappe.db.get_value(
		ORDER,
		name,
		["external_instance", "transaction_id", "payment_method", "payment_method_title"],
		as_dict=True,
	)
	if not order or not may_be_checked(order):
		frappe.throw(
			_(
				"Paystack cannot be asked about this order: it was not paid with Paystack, it has no payment reference, or Check Payments with Paystack is not ticked on its Store Connection."
			),
			frappe.ValidationError,
		)
	try:
		found = verify(order.external_instance, order.transaction_id)
	except PaystackUnavailable as error:
		frappe.throw(_("{0} Nothing was changed. Try again later.").format(error), frappe.ValidationError)
	result = _keep(name, order.transaction_id, found)
	return {"result": result, "note": frappe.db.get_value(ORDER, name, "paystack_note")}


def may_be_checked(order):
	"""Whether this order was paid with Paystack, has a reference, and its store's check is on."""
	method = f"{order.get('payment_method') or ''} {order.get('payment_method_title') or ''}".lower()
	return bool(
		order.get("transaction_id")
		and "paystack" in method
		and cint(frappe.db.get_value(CONNECTION, order.get("external_instance"), "check_paystack"))
	)


def _due(connection, limit=AT_ONCE):
	from cetech_commerce_bridge.woocommerce.orders import DEALT_WITH, NOT_FOR_ERPNEXT

	since = frappe.db.get_value(CONNECTION, connection, "paystack_since")
	if not since:
		return []
	return frappe.get_all(
		ORDER,
		filters={
			"external_instance": connection,
			"creation": (">=", since),
			"date_paid": ("is", "set"),
			"transaction_id": ("is", "set"),
			"paystack_checked_on": ("is", "not set"),
			"payment_checked_on": ("is", "not set"),
			"intake_state": ("not in", (DEALT_WITH, NOT_FOR_ERPNEXT)),
		},
		or_filters={"payment_method": ("like", "%paystack%"), "payment_method_title": ("like", "%paystack%")},
		fields=["name", "transaction_id"],
		order_by="creation desc",
		limit=limit,
	)


def _has_found_one(connection):
	return bool(frappe.db.exists(ORDER, {"external_instance": connection, "paystack_result": ("is", "set")}))


def _keep(name, reference, found):
	"""Write Paystack's answer on the order, and make it wait for a person when it does not agree."""
	from cetech_commerce_bridge.woocommerce.orders import NEEDS_A_PERSON

	order = frappe.get_doc(ORDER, name, for_update=True)
	if order.transaction_id != reference:
		# The store named another payment meanwhile: that one is looked up in the next run.
		return order.paystack_result or AGREES
	problem = _disagreement(order, found)
	order.paystack_result = DOES_NOT_AGREE if problem else AGREES
	order.paystack_checked_on = now_datetime()
	note = problem or _("Paystack holds this payment as successful, for {0}.").format(
		_money(found["amount"], found["currency"])
	)
	if found and found["test"]:
		note = _("{0} It was made in Paystack's test mode: no money moved.").format(note)
	order.paystack_note = note
	if stands_against(order):
		order.payment_problem = 1
		order.problem = _("{0} Check it in Paystack, then press The payment is right.").format(note)
		if order.payment_entry:
			order.problem = _("{0} Do not submit the draft Payment Entry {1} before that.").format(
				order.problem, order.payment_entry
			)
		order.intake_state = NEEDS_A_PERSON
	order.flags.from_orders = True
	order.save(ignore_permissions=True)
	return order.paystack_result


def _disagreement(order, found):
	"""Why Paystack's answer does not fit the order, or None."""
	if found is None:
		return _("Paystack holds no payment with the reference {0}.").format(order.transaction_id)
	if found["status"] != "success":
		return _('Paystack does not hold this payment as successful: it says "{0}".').format(
			found["status"] or "-"
		)
	amount, currency = expected(order)
	if found["currency"] != currency:
		return _("Paystack took this payment in {0}, but the store says {1}.").format(
			found["currency"] or "-", currency or "-"
		)
	wanted = round(amount * 100)
	# With the customer paying Paystack's fee, more is taken than was asked for: then what was asked counts.
	took = found["amount"] or 0
	if wanted > 0 and (took == wanted or (found["requested_amount"] == wanted and took >= wanted)):
		return None
	return _("Paystack took {0}, but the store says {1} was paid.").format(
		_money(took, currency), f"{currency} {amount:,.2f}"
	)


def expected(order):
	"""(amount, currency) the store says was paid with this order's reference.

	A Medusa order is one company's part, so the payment itself is read, and what the card was charged when
	that was another currency.
	"""
	if order.charged_currency:
		return flt(order.charged_amount), order.charged_currency.upper()
	record = json.loads(order.store_record or "{}")
	paid = [
		payment
		for collection in record.get("payment_collections") or []
		for payment in collection.get("payments") or []
		if payment.get("captured_at")
		and not payment.get("canceled_at")
		and payment.get("reference") == order.transaction_id
	]
	currency = str(order.currency or "").upper()
	if paid:
		return sum(flt(payment.get("amount")) for payment in paid), str(
			paid[0].get("currency_code") or currency
		).upper()
	return flt(order.total), currency


def _money(amount, currency):
	return f"{currency} {(amount or 0) / 100:,.2f}"
