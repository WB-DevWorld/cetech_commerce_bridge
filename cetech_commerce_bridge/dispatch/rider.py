# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What the rider page (``/rider?run=<link>``) reads and writes (ADR-0013). Riders need no login.

Everything here works only by a run's link, only while it has not expired, only for that run's
submitted Delivery Trip, and only while **Use the Dispatch Board and the Rider Page** is ticked.
A rider sees each drop's customer, address, phone and what is left to pay, and marks a drop
delivered:

- with the customer's delivery code, when the settings ask for codes;
- with the cash collected, only when **Riders Collect Cash** is ticked, and never above the most
  one rider may hold in a day. The cash becomes a **draft** Payment Entry into the Account for
  Riders' Cash, for a person to check against what the rider hands in.

Marking a drop delivered ticks its Delivery Trip stop Visited, ERPNext's own record, which also
tells a Medusa store the order arrived when its connection asks (``medusa/shipping_news.py``).
"""

import hmac
import math
import re

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, flt, getdate, now_datetime, nowdate

from cetech_commerce_bridge.dispatch import RUN, settings
from cetech_commerce_bridge.dispatch.board import secret_hash

NOT_FOUND = "This link does not work. Ask the shop for a new one."
FINISHED = "This run is finished. Thank you."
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


def cash_allowed(already_today, cash, limit):
	"""None when this cash may be taken, else why not. No database."""
	cash = flt(cash)
	if not 0 <= cash < math.inf:
		return _("Cash collected is 0 or more.")
	if flt(limit) > 0 and flt(already_today) + cash > flt(limit) + 0.005:
		return _("This would take you above {0} held today. Hand in the cash you hold first.").format(
			f"{flt(limit):,.2f}"
		)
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
	# The link ends with the run: once every drop is delivered it shows nothing more.
	if trip.delivery_stops and all(cint(stop.visited) for stop in trip.delivery_stops):
		frappe.throw(_(FINISHED), frappe.PermissionError)
	return config, run, trip


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=60, seconds=60)
def view(run):
	config, record, trip = _run(run)
	stops = {stop.delivery_note: stop for stop in trip.delivery_stops}
	drops = []
	for row in record.stops:
		stop = stops.get(row.delivery_note)
		if not stop:
			continue
		note = (
			frappe.db.get_value(
				"Delivery Note", row.delivery_note, ["customer_name", "contact_mobile"], as_dict=True
			)
			or frappe._dict()
		)
		done = bool(cint(stop.visited))
		# A delivered drop keeps only the customer's name: no address, phone or money.
		drops.append(
			{
				"delivery_note": row.delivery_note,
				"customer": note.customer_name or row.customer,
				"address": "" if done else (stop.customer_address or "").replace("<br>", ", "),
				"phone": "" if done else note.contact_mobile or "",
				"to_collect": flt(row.to_collect) if cint(config.riders_collect_cash) and not done else 0,
				"delivered": done,
			}
		)
	return {
		"rider": frappe.db.get_value("Driver", record.driver, "full_name") or "",
		"asks_code": bool(cint(config.require_delivery_code)),
		"takes_cash": bool(cint(config.riders_collect_cash)),
		"drops": drops,
	}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=30, seconds=60)
def delivered(run, delivery_note, code=None, cash=None):
	config, record, trip = _run(run)
	row = next((r for r in record.stops if r.delivery_note == delivery_note), None)
	stop = next((s for s in trip.delivery_stops if s.delivery_note == delivery_note), None)
	if not row or not stop:
		frappe.throw(_("That order is not on this run."))
	if cint(stop.visited):
		return {"delivered": True, "message": _("Already marked delivered.")}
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
	cash = read_cash(cash) if cint(config.riders_collect_cash) else 0
	if cash > flt(row.to_collect) + 0.005:
		frappe.throw(_("This order has {0} left to pay.").format(f"{flt(row.to_collect):,.2f}"))
	if cash:
		problem = cash_allowed(_held_today(record.driver), cash, config.rider_cash_limit)
		if problem:
			frappe.throw(problem)
		row.payment_entry = _draft_payment(config, trip, delivery_note, cash, record.driver)
		row.cash_collected = cash
	stop.visited = 1
	trip.flags.ignore_permissions = True
	trip.save()
	row.delivered_on = now_datetime()
	record.flags.ignore_permissions = True
	record.save()
	return {"delivered": True, "message": _("Marked delivered. Thank you.")}


def _held_today(driver):
	runs = frappe.get_all(RUN, filters={"driver": driver}, pluck="name")
	total = 0
	for stop in frappe.get_all(
		"Bridge Dispatch Run Stop",
		filters={"parenttype": RUN, "parent": ["in", runs or [""]], "delivered_on": [">=", nowdate()]},
		fields=["cash_collected", "delivered_on"],
	):
		if getdate(stop.delivered_on) == getdate(nowdate()):
			total += flt(stop.cash_collected)
	return total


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
	payment = frappe.get_doc(
		{
			"doctype": "Payment Entry",
			"payment_type": "Receive",
			"company": trip.company,
			"posting_date": nowdate(),
			"party_type": "Customer",
			"party": note.customer,
			"paid_from": get_party_account("Customer", note.customer, trip.company),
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
	payment.insert()
	return payment.name
