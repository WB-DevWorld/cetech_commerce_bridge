# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A paid web order whose draft Sales Order submits itself (D79).

Off until a System Manager ticks **Submit a Paid Order by Itself** on a shop's connection. The tick
writes the moment it was set (Only Orders Placed From); an order placed before that moment is never
touched. Every five minutes, for each such shop, the draft Sales Orders the store app made are looked
at, and one is submitted by the store app only when **all** of these hold:

- the store order stands at Made: the store app wrote no warning on it (a line without an Item, a
  total that differs, a draft ERPNext refused, a company that is not known, a payment to check);
- the shop says it is **paid in full**, through a payment the shop did not take by hand. A
  WooCommerce order has a day paid, stands at processing or completed, carries a payment reference,
  is not cash on delivery and was paid through a payment service the store app knows
  (`PAYMENT_SERVICES`: a transfer or Mobile Money that the shop's staff confirm may carry a
  reference too, the one a person typed). A Medusa order's payment is captured, not through Medusa's manual
  payment, in the order's own currency, and what was captured is the order's total to the cent;
- where Check Payments with Paystack is on for the shop, Paystack itself has agreed with the
  payment. While Paystack has not answered yet, the order simply waits for the next round;
- nothing was refunded, and nobody had to check the payment by hand before;
- every line of the shop's order found its Item, and the draft still holds exactly those Items and
  quantities: a draft a person changed is theirs to submit;
- the draft's total is what the customer paid, to the cent, in the same currency;
- the goods are there: each warehouse on the draft holds as many of each stock Item as the order
  needs, not counting what submitted orders have already asked for. ERPNext itself submits a Sales
  Order whatever the shelf holds and refuses only the Delivery Note, so without this rule an order
  whose last piece the till sold meanwhile would look ready to pack (found on the practice system,
  26 Dec 2026);
- for a Medusa order: it is not an order in parts (goods of two companies), and the shop names no
  other owner for a line than its Item has.

An order that is not paid (cash on delivery, a transfer or Mobile Money nobody has confirmed) has no
day paid and is never looked at: it stays a draft for a person, as before.

**Once, then a person.** When a rule does not hold, the store order says so (Left for a Person, with
the reason), one plain comment goes on the draft, and the store app never tries that order again.
The same when ERPNext refuses the submit: the draft stays a draft, with ERPNext's reason. A database
that was busy for a moment is no refusal: that order is looked at again in the next round.

**Money stays as it is** (CETECH-ERPNext ADR-0010). Submitting the Sales Order books no money. With
Make Draft Payment Entries for Paid Orders ticked, the submit makes a *draft* Payment Entry as it
does when a person submits (``payments.py``); a person in Accounts checks that draft and submits it.
The store app never submits a Payment Entry or an invoice.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from cetech_commerce_bridge.refused_drafts import PASSING
from cetech_commerce_bridge.store_kinds import CONNECTION, MEDUSA, READING_LINE, kind_of

ORDER = "Bridge Store Order"
SWITCH = "submit_paid_orders"
SINCE = "submit_paid_orders_from"
MADE = "Made"
SUBMITTED = "Submitted by the Store App"
LEFT = "Left for a Person"
WAITS = "waits"
SKIPPED = "skipped"
YES, WAIT, NO = "yes", "wait", "no"
AT_ONCE = 25
SAVEPOINT = "bridge_paid_order"
# What a WooCommerce shop marks an order it has been paid for, and its cash on delivery.
PAID_AT_WOOCOMMERCE = ("processing", "completed")
CASH_ON_DELIVERY = "cod"
# The payment services whose word a WooCommerce shop's order is taken on, as a word of the payment
# method's code or name. Any other method may be one a person confirms by hand.
PAYMENT_SERVICES = ("paystack",)


def is_on(store):
	return bool(cint(frappe.db.get_value(CONNECTION, store, SWITCH)))


def check_connection(connection):
	"""Store Connection, on save: the tick keeps the moment it was set, and loses it when unticked, so
	that an order placed while it was off is never submitted by the store app."""
	if not cint(connection.get(SWITCH)):
		connection.set(SINCE, None)
	elif not connection.get(SINCE):
		connection.set(SINCE, now_datetime())


def submit_due_stores():
	"""Every five minutes: a job for each shop that is ticked and has a draft to look at."""
	for store in frappe.get_all(CONNECTION, filters={SWITCH: 1}, pluck="name"):
		if _due(store, limit=1):
			frappe.enqueue(
				"cetech_commerce_bridge.paid_orders.submit_for_store",
				queue=READING_LINE,
				timeout=25 * 60,
				connection=store,
				job_id=f"bridge-paid-orders-{store}",
				deduplicate=True,
			)


def submit_for_store(connection, commit=True):
	"""Look at this shop's paid orders whose draft nobody has looked at yet. Returns counts."""
	counts = {SUBMITTED: 0, LEFT: 0, WAITS: 0}
	if not is_on(connection):
		return counts
	for name in _due(connection):
		done = look_at(name)
		if done in counts:
			counts[done] += 1
		if commit:
			frappe.db.commit()
	return counts


def look_at(name):
	"""One store order: submit its draft Sales Order when every rule holds, or say once why not.

	Returns Submitted by the Store App, Left for a Person, ``waits`` or ``skipped``.
	"""
	order = frappe.get_doc(ORDER, name)
	if order.self_submit_on or order.intake_state != MADE or not order.sales_order:
		return SKIPPED
	if not is_on(order.external_instance) or not _placed_since(order):
		return SKIPPED
	if not frappe.db.exists("Sales Order", order.sales_order):
		return SKIPPED
	sales_order = frappe.get_doc("Sales Order", order.sales_order)
	if sales_order.docstatus != 0:
		return SKIPPED
	answer, why = judge(order, sales_order)
	if answer == WAIT:
		return WAITS
	if answer == NO:
		return _leave(order, why)
	frappe.db.savepoint(SAVEPOINT)
	try:
		sales_order.flags.ignore_permissions = True
		sales_order.submit()
	except PASSING:
		# The database was busy: no refusal. The order is looked at again in the next round.
		frappe.db.rollback(save_point=SAVEPOINT)
		return WAITS
	except Exception as error:
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.clear_last_message()
		frappe.log_error(title=_("Store app: a paid order's Sales Order was not submitted"))
		return _leave(order, _("ERPNext did not take the submit: {0}").format(_plain(error)))
	_mark(order.name, SUBMITTED, _("Paid in full, and its draft was as the shop's order."))
	sales_order.add_comment(
		"Comment",
		_(
			"Submitted by the store app: the shop says store order {0} is paid in full, and this Sales Order is the shop's order to the cent. No payment was booked: a person checks and submits its Payment Entry."
		).format(frappe.utils.escape_html(str(order.order_number or order.name))),
	)
	return SUBMITTED


def judge(order, sales_order):
	"""(yes, None) when every rule holds; (wait, None) while Paystack has not answered; else (no, why)."""
	if order.intake_state != MADE or order.problem or cint(order.payment_problem):
		return NO, _("The store app wrote a warning on this order.")
	if order.details_erased_on:
		return NO, _("The customer's details were erased from this order.")
	if order.payment_checked_on:
		return NO, _("A person had to check this order's payment.")
	if flt(order.refunded_total) > 0:
		return NO, _("The shop refunded part of this order.")
	if not order.date_paid:
		return NO, _("The shop does not say that this order is paid.")
	try:
		record = json.loads(order.store_record or "{}")
	except ValueError:
		record = None
	if not isinstance(record, dict) or not record:
		return NO, _("The shop's record of this order cannot be read.")
	medusa = kind_of(order.external_instance) == MEDUSA
	paid, why = _paid_at_medusa(order, record) if medusa else _paid_at_woocommerce(order)
	if why:
		return NO, why
	if (order.currency or "") != (sales_order.currency or ""):
		return NO, _("The draft is in another currency than the shop's order.")
	if _cents(sales_order.grand_total) != _cents(order.total) or _cents(paid) != _cents(order.total):
		return NO, _("The draft's total is not what the customer paid, to the cent.")
	wanted, why = _medusa_lines(record) if medusa else _woocommerce_lines(order, record)
	if why:
		return NO, why
	if wanted != _draft_lines(sales_order):
		return NO, _("The draft no longer holds exactly the Items and quantities of the shop's order.")
	if short := _short_of_goods(sales_order):
		return NO, short
	return _paystack(order)


# Paid in full
# ------------


def _paid_at_woocommerce(order):
	"""(what was paid, None), or (None, why it is not taken as paid in full)."""
	if order.store_status not in PAID_AT_WOOCOMMERCE:
		return None, _('The shop marks this order "{0}", which does not say it is paid.').format(
			order.store_status
		)
	if (order.payment_method or "").strip().lower() == CASH_ON_DELIVERY or cint(order.de_cash_on_delivery):
		return None, _("It is cash on delivery: the money comes with the delivery.")
	if not order.transaction_id:
		return None, _(
			"The shop holds no payment reference for it, as for a payment somebody confirmed by hand."
		)
	method = " ".join(filter(None, (order.payment_method, order.payment_method_title))).lower()
	if not any(word in method for word in PAYMENT_SERVICES):
		return None, _(
			"It was not paid through a payment service the store app knows ({0}): a payment that the shop's staff confirm is checked by a person here too."
		).format(order.payment_method_title or order.payment_method or _("no payment method named"))
	return flt(order.total), None


def _paid_at_medusa(order, record):
	from cetech_commerce_bridge.medusa.orders import MANUAL_PAYMENT

	if record.get("payment_status") != "captured":
		return None, _(
			'The shop gives this order the payment status "{0}", which is not paid in full.'
		).format(record.get("payment_status") or "-")
	provider = (order.payment_method or "").strip()
	if not provider or provider == MANUAL_PAYMENT:
		return None, _("Its payment was taken by hand at the shop, not through a payment service.")
	if order.charged_currency:
		return None, _("The card was charged in another currency than the order's.")
	part = record.get("cetech_part") or {}
	companies = [company for company in part.get("companies") or [] if company]
	others = frappe.db.count(
		ORDER,
		{
			"external_instance": order.external_instance,
			"store_order_id": order.store_order_id,
			"name": ("!=", order.name),
		},
	)
	if len(companies) > 1 or others or part.get("problem"):
		return None, _("It is an order in parts: goods of more than one company, with one payment.")
	payments = [
		payment
		for collection in record.get("payment_collections") or []
		for payment in collection.get("payments") or []
		if not payment.get("canceled_at") and payment.get("captured_at")
	]
	currency = str(record.get("currency_code") or "").upper()
	if not payments or any(
		str(payment.get("currency_code") or "").upper() != currency for payment in payments
	):
		return None, _("The shop's record does not show a captured payment in the order's own currency.")
	return sum(flt(payment.get("amount")) for payment in payments), None


def _paystack(order):
	"""The last rule: where the shop's payments are checked with Paystack, Paystack has agreed."""
	from cetech_commerce_bridge.paystack.check import AGREES, may_be_checked

	if not cint(frappe.db.get_value(CONNECTION, order.external_instance, "check_paystack")):
		return YES, None
	if not may_be_checked(order):
		return NO, _(
			"Check Payments with Paystack is on for this shop, and this payment is not one Paystack can be asked about."
		)
	if not order.paystack_result:
		return WAIT, None
	if order.paystack_result != AGREES:
		return NO, _("Paystack does not agree with this payment.")
	return YES, None


# The lines
# ---------


def _woocommerce_lines(order, record):
	"""({Item: units} of the shop's order, None), or (None, why) when a line has no Item."""
	from cetech_commerce_bridge.woocommerce.orders import _line_item

	if record.get("fee_lines"):
		return None, _("The shop's order has fees.")
	found = {}
	for line in record.get("line_items") or []:
		item, pack = _line_item(order.external_instance, line)
		quantity = flt(line.get("quantity"))
		if not item or quantity <= 0:
			return None, _("A line of the shop's order has no ERPNext Item.")
		found[item] = found.get(item, 0) + quantity * (flt(pack) or 1)
	return _rounded(found), None if found else _("The shop's order has no lines.")


def _medusa_lines(record):
	from cetech_commerce_bridge.medusa.owners import owner_differences
	from cetech_commerce_bridge.medusa.packs import sold_item

	found, owned = {}, []
	for line in record.get("items") or []:
		item, units = sold_item(str(line.get("variant_sku") or "").strip())
		quantity = flt(line.get("quantity")) * units
		if not item or quantity <= 0:
			return None, _("A line of the shop's order has no ERPNext Item.")
		owned.append((line, item))
		found[item] = found.get(item, 0) + quantity
	if not found:
		return None, _("The shop's order has no lines.")
	part = record.get("cetech_part") or {}
	location = part.get("location") or {}
	if owner_differences(owned, part.get("company"), location.get("company_key")):
		return None, _("The shop names another owner for a line than its Item has.")
	return _rounded(found), None


def _draft_lines(sales_order):
	found = {}
	for row in sales_order.items:
		found[row.item_code] = found.get(row.item_code, 0) + flt(row.stock_qty or row.qty)
	return _rounded(found)


def _short_of_goods(sales_order):
	"""Why not, where a warehouse on the draft holds fewer of a stock Item than the order needs once
	what submitted orders have asked for is taken off (as the shops are told their stock); else None."""
	wanted = {}
	for row in sales_order.items:
		if not row.warehouse or cint(row.get("delivered_by_supplier")):
			continue
		if not cint(frappe.get_cached_value("Item", row.item_code, "is_stock_item")):
			continue
		key = (row.item_code, row.warehouse)
		wanted[key] = wanted.get(key, 0) + flt(row.stock_qty or row.qty)
	for (item, warehouse), needed in wanted.items():
		held = frappe.db.get_value(
			"Bin", {"item_code": item, "warehouse": warehouse}, ["actual_qty", "reserved_qty"], as_dict=True
		)
		free = max(flt(held.actual_qty) - flt(held.reserved_qty), 0) if held else 0
		if free + 1e-9 < needed:
			return _(
				"The goods are not all there: {0} holds {1} of {2} that no other order has asked for, and this order needs {3}."
			).format(warehouse, f"{free:g}", item, f"{needed:g}")
	return None


# Inside
# ------


def _due(connection, limit=AT_ONCE):
	"""The store orders of this shop whose draft Sales Order nobody has looked at: paid, at Made,
	placed since the tick was set, the oldest first."""
	since = frappe.db.get_value(CONNECTION, connection, SINCE)
	if not since:
		return []
	from cetech_commerce_bridge.woocommerce.orders import in_gmt

	order = frappe.qb.DocType(ORDER)
	sales_order = frappe.qb.DocType("Sales Order")
	rows = (
		frappe.qb.from_(order)
		.join(sales_order)
		.on(sales_order.name == order.sales_order)
		.select(order.name)
		.where(order.external_instance == connection)
		.where(order.intake_state == MADE)
		.where(order.payment_problem == 0)
		.where(order.date_paid.isnotnull())
		.where(order.self_submit_on.isnull())
		.where(order.date_created >= in_gmt(since))
		.where(sales_order.docstatus == 0)
		.orderby(order.date_created)
		.limit(limit)
		.run()
	)
	return [row[0] for row in rows]


def _placed_since(order):
	from cetech_commerce_bridge.woocommerce.orders import in_gmt

	since = frappe.db.get_value(CONNECTION, order.external_instance, SINCE)
	return bool(since and order.date_created and order.date_created >= in_gmt(since))


def _leave(order, why):
	"""Once, then a person: the store order says why, the draft gets one comment, and it is not tried again."""
	why = (why or "").strip()
	if why and why[-1] not in ".!?":
		# ERPNext's own reasons often end without one, and the next sentence follows on the comment.
		why += "."
	_mark(order.name, LEFT, why)
	if frappe.db.exists("Sales Order", order.sales_order):
		frappe.get_doc("Sales Order", order.sales_order).add_comment(
			"Comment",
			_(
				"The store app did not submit this Sales Order by itself. {0} A person checks it and submits it."
			).format(frappe.utils.escape_html(why)),
		)
	return LEFT


def _mark(name, result, why):
	frappe.db.set_value(
		ORDER,
		name,
		{"self_submit_result": result, "self_submit_on": now_datetime(), "self_submit_note": why[:500]},
		update_modified=False,
	)


def _cents(amount):
	return round(flt(amount) * 100)


def _rounded(lines):
	return {item: round(flt(units), 6) for item, units in lines.items()}


def _plain(error):
	text = " ".join(frappe.utils.strip_html(str(error) or "").split())
	return text[:300] or error.__class__.__name__
