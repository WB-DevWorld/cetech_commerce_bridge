# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What the rider page (``/rider?run=<link>``) reads and writes (ADR-0013). Riders need no login.

Everything here works only by a run's link, only while it has not expired, only for that run's
submitted Delivery Trip, and only while **Use the Dispatch Board and the Rider Page** is ticked.
A rider sees each drop's customer, address, phone and what is left to pay, and says how it went:

- **delivered**, with the customer's delivery code, when the settings ask for codes, and with the cash
  collected, only when **Riders Collect Cash** is ticked, and never above the most one rider may hold. The cash becomes a **draft** Payment Entry into the Account for Riders' Cash, for a person to
  check against what the rider hands in (``cash.py``);
- **not delivered**, with why. The order then waits on the Dispatch Board again, for another run or a
  courier. Until 27 Dec 2026 the page knew "Delivered" only, so nobody at the shop heard of it.

Marking a drop delivered ticks its Delivery Trip stop Visited, ERPNext's own record, which also
tells a Medusa store the order arrived when its connection asks (``medusa/shipping_news.py``).

The shop writes the same down for a rider who rings instead (``board.say``), through the same two
functions, ``write_delivered`` and ``write_failed``.
"""

import hmac
import math
import re
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, flt, now_datetime, nowdate

from cetech_commerce_bridge import address_changes
from cetech_commerce_bridge.dispatch import RUN, money, settings
from cetech_commerce_bridge.dispatch.board import (
	amount,
	in_one_line,
	orders_of,
	phones_of,
	secret_hash,
	still_to_collect,
)
from cetech_commerce_bridge.dispatch.cash import held_by, of_run

NOT_FOUND = "This link does not work. Ask the shop for a new one."
MOST_WORDS = 300
# Wrong delivery codes one drop may take before only a new link from the shop lets it be marked
# delivered: with 4-digit codes, 5 tries guess right 1 time in 2,000.
MOST_WRONG_CODES = 5
PLAIN_FIGURES = re.compile(r"[0-9]{1,12}(\.[0-9]+)?")


def read_cash(typed):
	"""The cash a rider typed. Empty is none. A comma is asked about and never guessed at: "12,50" is
	12.50 to one person and 1250 to another."""
	text = str(typed if typed is not None else "").strip()
	if not text:
		return 0
	if not PLAIN_FIGURES.fullmatch(text):
		frappe.throw(
			_("Write the cash you collected in figures with a point and no comma, such as 1250.50."),
			frappe.ValidationError,
		)
	return flt(text)


def cash_allowed(held, cash, limit):
	"""None when this cash may be taken, else why not. No database."""
	cash = flt(cash)
	if not 0 <= cash < math.inf:
		return _("Cash collected is 0 or more.")
	if flt(limit) > 0 and flt(held) + cash > flt(limit) + 0.005:
		return _(
			"With this you would hold more than {0}. Hand in the cash you hold at the shop first."
		).format(f"{flt(limit):,.2f}")
	return None


def _run(secret):
	config = settings()
	if not cint(config.enabled) or not secret:
		frappe.throw(_(NOT_FOUND), frappe.PermissionError)
	name = frappe.db.get_value(RUN, {"token_hash": secret_hash(secret)}, "name")
	if not name:
		frappe.throw(_(NOT_FOUND), frappe.PermissionError)
	run = frappe.get_doc(RUN, name)
	if not run.link_expires_on or now_datetime() > run.link_expires_on:
		frappe.throw(_(NOT_FOUND), frappe.PermissionError)
	trip = frappe.get_doc("Delivery Trip", run.delivery_trip)
	if trip.docstatus != 1:
		frappe.throw(
			_("This run is not ready yet. Ask the shop to submit its Delivery Trip."), frappe.PermissionError
		)
	return config, run, trip


def _has_ended(run, trip):
	"""Every drop is delivered, or could not be: the link then shows no customer any more."""
	failed = {row.delivery_note for row in run.stops if row.failed_on}
	return bool(trip.delivery_stops) and all(
		cint(stop.visited) or stop.delivery_note in failed for stop in trip.delivery_stops
	)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=60, seconds=60)
def view(run):
	return _shown(*_run(run))


def _shown(config, record, trip):
	"""What the page shows: the drops, or, once the run has ended, only what the rider brings back."""
	who = frappe.db.get_value("Driver", record.driver, "full_name") or ""
	if _has_ended(record, trip):
		return {"rider": who, "finished": True, "drops": [], **_brings_back(record, trip)}
	stops = {stop.delivery_note: stop for stop in trip.delivery_stops}
	left, phones, orders = money.left_of(list(stops)), phones_of(list(stops)), orders_of(list(stops))
	moved = address_changes.for_riders(list(stops))
	drops = []
	for row in record.stops:
		stop = stops.get(row.delivery_note)
		if not stop:
			continue
		note = (
			frappe.db.get_value(
				"Delivery Note",
				row.delivery_note,
				["customer_name", "currency"],
				as_dict=True,
			)
			or frappe._dict()
		)
		done = bool(cint(stop.visited))
		failed = bool(row.failed_on) and not done
		over = done or failed
		owed = 0 if over else still_to_collect(row, left)
		# A drop that is over keeps only the customer's name: no address, phone or money.
		drops.append(
			{
				"delivery_note": row.delivery_note,
				"customer": note.customer_name or row.customer,
				"title": (orders.get(row.delivery_note) or {}).get("title") or row.delivery_note,
				"address": "" if over else in_one_line(stop.customer_address),
				"new_address": bool(row.delivery_note in moved and not over),
				"for_whom": "" if over else (orders.get(row.delivery_note) or {}).get("for_whom") or "",
				"phone": "" if over else phones.get(row.delivery_note, ""),
				"to_collect": owed if cint(config.riders_collect_cash) else 0,
				"to_collect_words": amount(owed, note.currency) if owed else "",
				"delivered": done,
				"failed": failed,
			}
		)
	return {
		"rider": who,
		"finished": False,
		"asks_code": bool(cint(config.require_delivery_code)),
		"takes_cash": bool(cint(config.riders_collect_cash)),
		"drops": drops,
	}


def _brings_back(record, trip):
	"""What the rider still does after the last door: parcels to take back to the shop, cash to hand in."""
	visited = {stop.delivery_note for stop in trip.delivery_stops if cint(stop.visited)}
	back = [row.delivery_note for row in record.stops if row.failed_on and row.delivery_note not in visited]
	names = dict(
		frappe.get_all(
			"Delivery Note",
			filters={"name": ("in", back or [""])},
			fields=["name", "customer_name"],
			as_list=True,
		)
	)
	found = of_run(record)
	return {
		"bring_back": [names.get(name) or name for name in back],
		"hand_in": found["words"] if found and not found["taken_in"] else "",
	}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=30, seconds=60)
def delivered(run, delivery_note, code=None, cash=None):
	"""The customer has the goods. Answers with the page as it stands after it."""
	config, record, trip = _run(run)
	row, stop = _drop(record, trip, delivery_note)
	if cint(stop.visited):
		return _answer(config, record, trip, _("Already marked delivered."))
	if cint(config.require_delivery_code):
		if cint(row.wrong_codes) >= MOST_WRONG_CODES:
			return {"delivered": False, "message": _("Too many wrong codes. Call the shop.")}
		if not row.delivery_code or not hmac.compare_digest(
			str(code or "").strip().encode(), str(row.delivery_code).encode()
		):
			# Kept, not thrown: a thrown error would undo the count.
			row.wrong_codes = cint(row.wrong_codes) + 1
			record.flags.ignore_permissions = True
			record.save()
			return {
				"delivered": False,
				"message": _("That is not this order's delivery code. Ask the customer again."),
			}
	write_delivered(config, record, trip, delivery_note, cash)
	return _answer(config, record, trip, _("Marked delivered. Thank you."))


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=30, seconds=60)
def not_delivered(run, delivery_note, why):
	"""The goods stay with the rider, who says why. Answers with the page as it stands after it."""
	config, record, trip = _run(run)
	_row, stop = _drop(record, trip, delivery_note)
	if cint(stop.visited):
		return _answer(config, record, trip, _("Already marked delivered. Call the shop if that is wrong."))
	write_failed(record, trip, delivery_note, why)
	return _answer(config, record, trip, _("The shop knows. Bring the parcel back."), is_delivered=False)


def _answer(config, record, trip, message, is_delivered=True):
	return {"delivered": is_delivered, "message": message, "run": _shown(config, record, trip)}


def _drop(record, trip, delivery_note):
	row = next((r for r in record.stops if r.delivery_note == delivery_note), None)
	stop = next((s for s in trip.delivery_stops if s.delivery_note == delivery_note), None)
	if not row or not stop:
		frappe.throw(_("That order is not on this run."))
	return row, stop


def write_delivered(config, record, trip, delivery_note, cash=None, by=None):
	"""One drop is delivered: ERPNext's Visited on its stop, and the cash that was collected as a draft
	Payment Entry. ``by``: the person at the shop who writes it down for the rider."""
	row, stop = _drop(record, trip, delivery_note)
	if cint(stop.visited):
		return
	again = bool(row.failed_on)
	if again and _is_elsewhere(delivery_note, trip.name):
		frappe.throw(_("This order is on another run or with a courier by now. Call the shop."))
	left = still_to_collect(row, money.left_of([delivery_note]))
	if cint(config.riders_collect_cash) and left and not str(cash if cash is not None else "").strip():
		# An empty box is not "nothing": the money would be asked of nobody any more.
		frappe.throw(_("Write how much cash the customer gave. Write 0 if it was nothing."))
	cash = read_cash(cash) if cint(config.riders_collect_cash) else 0
	if cash > left + 0.005:
		frappe.throw(_("This order has {0} left to pay.").format(f"{left:,.2f}"))
	if cash:
		problem = cash_allowed(held_by(record.driver), cash, config.rider_cash_limit)
		if problem:
			frappe.throw(problem)
		row.payment_entry = _draft_payment(config, trip, delivery_note, cash, record.driver)
		row.cash_collected = cash
	stop.visited = 1
	trip.flags.ignore_permissions = True
	trip.save()
	if again:
		# It was given up and delivered after all: it is this run's again.
		trip.update_delivery_notes(delivery_notes={delivery_note})
		row.failed_on = row.failed_why = None
	row.delivered_on = now_datetime()
	row.said_by = by
	record.flags.ignore_permissions = True
	record.save()


def write_failed(record, trip, delivery_note, why, by=None):
	"""One drop could not be delivered. Its Delivery Note is taken off the trip as ERPNext itself does it for
	a stop that is removed, so that it can go on another run; the stop stays on the trip, not visited."""
	row, stop = _drop(record, trip, delivery_note)
	if cint(stop.visited):
		frappe.throw(_("This order is marked delivered already."))
	why = " ".join(str(why or "").split())[:MOST_WORDS]
	if not why:
		frappe.throw(_("Say why it could not be delivered."))
	if not row.failed_on:
		trip.update_delivery_notes(delete=True, delivery_notes={delivery_note})
		row.failed_on = now_datetime()
	row.failed_why = why
	row.said_by = by
	record.flags.ignore_permissions = True
	record.save()


def _is_elsewhere(delivery_note, trip):
	"""Whether goods that this rider gave up have gone another way since."""
	from cetech_commerce_bridge.dispatch.board import _with_a_courier

	on = frappe.db.get_value("Delivery Note", delivery_note, "delivery_trip")
	return bool(on and on != trip) or bool(_with_a_courier([delivery_note]))


@contextmanager
def _as_the_system():
	"""A rider has no login, and stock staff may not read accounts: ERPNext refuses both while it fills in a
	Payment Entry, whatever the record's own flags say. It is written the way ERPNext writes the payment a
	payment service tells it about (``payment_request.run_as_administrator``). It stays a draft: accounts
	submit it as themselves once they have counted the cash."""
	before = frappe._dict(frappe.session)
	form = frappe.local.form_dict
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser -- one draft, restored in finally
	frappe.set_user("Administrator")
	try:
		yield
	finally:
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser -- restored
		frappe.set_user(before.user)
		frappe.local.session.update(before)
		frappe.local.form_dict = form


def _draft_payment(config, trip, delivery_note, cash, driver):
	from erpnext.accounts.party import get_party_account

	note = frappe.get_doc("Delivery Note", delivery_note)
	orders = sorted({row.against_sales_order for row in note.items if row.against_sales_order})
	references = []
	left = cash
	for order in orders:
		so = frappe.db.get_value("Sales Order", order, ["grand_total", "advance_paid"], as_dict=True)
		owed = max(flt(so.grand_total) - flt(so.advance_paid), 0)
		take = min(owed, left)
		if take > 0:
			references.append(
				{"reference_doctype": "Sales Order", "reference_name": order, "allocated_amount": take}
			)
			left -= take
	with _as_the_system():
		account = get_party_account("Customer", note.customer, trip.company)
	payment = frappe.get_doc(
		{
			"doctype": "Payment Entry",
			"payment_type": "Receive",
			"company": trip.company,
			"posting_date": nowdate(),
			"party_type": "Customer",
			"party": note.customer,
			"paid_from": account,
			"paid_to": config.rider_cash_account,
			"paid_amount": cash,
			"received_amount": cash,
			"reference_no": f"{trip.name} {delivery_note}"[:140],
			"reference_date": nowdate(),
			"remarks": _(
				"Cash collected by rider {0} on delivery of {1}. Check it against what the rider hands in."
			).format(driver, delivery_note),
			"references": references,
		}
	)
	payment.flags.ignore_permissions = True
	with _as_the_system():
		payment.insert()
	return payment.name
