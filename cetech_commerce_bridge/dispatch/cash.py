# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A rider hands in the cash of a run, and accounts count it (ADR-0013).

Only while **Riders Collect Cash** is ticked on Bridge Dispatch Settings, with the Account for Riders' Cash
and the Account Riders Hand Cash In To chosen. Each cash drop on the rider page made a draft Payment Entry
into the Account for Riders' Cash (``rider.py``). Whoever takes the cash in types what they counted on the
run's page (``take_in``). Where it is what the rider wrote down, that press books it, with that person's own
rights: each draft Payment Entry is submitted, and one Journal Entry moves their total from the Account for
Riders' Cash to the account it is handed in to. Where it is not, nothing is booked and the difference is
said, order by order. A rider may hand in more than once on a run, such as when they reach the most they may
hold: each count books what was not booked before (``held``).

Until 27 Dec 2026 a run of ten orders asked for eleven documents, each opened and submitted by hand, and the
Journal Entry took its sum from the run, also after somebody had corrected a payment.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, get_link_to_form, nowdate

from cetech_commerce_bridge.dispatch import RUN, settings

ROLES = ("System Manager", "Accounts Manager", "Accounts User")
PAYMENT, JOURNAL = "Payment Entry", "Journal Entry"


def may_take_in():
	return bool(set(ROLES) & set(frappe.get_roles()))


def what_is_held(entries, handed_in):
	"""What a rider still holds, and the Payment Entries that are still drafts. No database.

	``entries``: ``(name, docstatus, amount)`` of each Payment Entry; a cancelled one counts for nothing.
	``handed_in``: what was booked as handed in before."""
	counted = [(name, docstatus, flt(paid)) for name, docstatus, paid in entries if docstatus < 2]
	total = sum(paid for _name, _docstatus, paid in counted)
	return round(total - flt(handed_in), 2), [name for name, docstatus, _paid in counted if docstatus == 0]


def _entries(names):
	names = [name for name in names if name]
	if not names:
		return []
	return frappe.get_all(
		PAYMENT,
		filters={"name": ("in", names)},
		fields=["name", "docstatus", "paid_amount"],
		order_by="creation asc",
		as_list=True,
	)


def _handed_in(trips):
	"""What the Journal Entries of these runs moved out of the Account for Riders' Cash. Each carries the
	name of its run as its reference number."""
	if not trips:
		return 0
	return flt(
		frappe.db.sql(
			"""select sum(total_debit) from `tabJournal Entry`
			where docstatus = 1 and voucher_type = 'Cash Entry' and cheque_no in %s""",
			(tuple(trips),),
		)[0][0]
	)


def _held_on(run):
	return what_is_held(_entries([stop.payment_entry for stop in run.stops]), _handed_in([run.delivery_trip]))


def held_by(driver):
	"""The cash this rider holds now, of every run: collected, and not counted by accounts yet."""
	runs = frappe.get_all(RUN, filters={"driver": driver}, pluck="name")
	if not runs:
		return 0
	entries = frappe.get_all(
		"Bridge Dispatch Run Stop",
		filters={"parenttype": RUN, "parent": ("in", runs), "payment_entry": ("is", "set")},
		pluck="payment_entry",
	)
	return max(what_is_held(_entries(entries), _handed_in(runs))[0], 0)


def of_run(run):
	"""The cash of a run: ``amount``, ``words`` and whether accounts have it. None where there was none."""
	from cetech_commerce_bridge.dispatch.board import amount

	if not any(stop.payment_entry for stop in run.stops):
		return None
	held, _drafts = _held_on(run)
	return {"amount": held, "words": amount(held, _currency()), "taken_in": held <= 0}


def _currency():
	return frappe.get_cached_value("Company", settings().company, "default_currency")


def _allowed():
	config = settings()
	if not may_take_in():
		frappe.throw(
			_("Only accounts staff and System Managers take in riders' cash."), frappe.PermissionError
		)
	if not cint(config.enabled) or not cint(config.riders_collect_cash):
		frappe.throw(
			_("Riders do not collect cash: Riders Collect Cash is not ticked on Bridge Dispatch Settings.")
		)
	if not config.rider_cash_account or not config.cash_handed_in_to:
		frappe.throw(
			_(
				"Choose the Account for Riders' Cash and the Account Riders Hand Cash In To on Bridge Dispatch Settings first."
			)
		)
	return config


@frappe.whitelist(methods=["POST"])
def take_in(delivery_trip, counted):
	"""Book the cash of a run, where what was counted is what the rider wrote down. Returns the run's page."""
	from cetech_commerce_bridge.dispatch import board
	from cetech_commerce_bridge.dispatch.rider import read_cash

	config = _allowed()
	run = frappe.get_doc(RUN, delivery_trip, for_update=True)
	total, drafts = _held_on(run)
	if total <= 0:
		frappe.throw(
			_("Nothing is left to count: the cash of this run is booked, or none was collected."),
			title=_("Done already"),
		)
	counted = read_cash(counted)
	if abs(counted - total) > 0.005:
		frappe.throw(_differs(run, counted, total), title=_("Not booked: the amounts differ"))
	for name in drafts:
		frappe.get_doc(PAYMENT, name).submit()
	run.hand_in_entry = _journal_entry(config, run, total)
	run.save(ignore_permissions=True)
	return board.run(run.delivery_trip)


def _differs(run, counted, total):
	"""What to do about cash that is not what the rider wrote down: at which order it can be, and where."""
	from cetech_commerce_bridge.dispatch.board import amount

	money = _currency()
	lines = [
		_("{0}: {1} (draft Payment Entry {2})").format(
			frappe.utils.escape_html(frappe.db.get_value(PAYMENT, name, "party_name") or name),
			amount(paid, money),
			get_link_to_form(PAYMENT, name),
		)
		for name, docstatus, paid in _entries([stop.payment_entry for stop in run.stops])
		if docstatus == 0
	]
	return "<br>".join(
		[
			_("You counted {0}. The rider wrote down {1}. Nothing was booked.").format(
				amount(counted, money), amount(total, money)
			),
			_(
				"Ask the rider at which order the difference is, correct that Payment Entry, then count again:"
			),
			*lines,
		]
	)


def _journal_entry(config, run, total):
	entry = frappe.get_doc(
		{
			"doctype": JOURNAL,
			"voucher_type": "Cash Entry",
			"company": frappe.db.get_value("Delivery Trip", run.delivery_trip, "company"),
			"posting_date": nowdate(),
			"cheque_no": run.delivery_trip,
			"cheque_date": nowdate(),
			"user_remark": _("Cash handed in by rider {0} for run {1}, counted by {2}.").format(
				frappe.db.get_value("Driver", run.driver, "full_name") or run.driver,
				run.delivery_trip,
				frappe.utils.get_fullname(),
			),
			"accounts": [
				{"account": config.cash_handed_in_to, "debit_in_account_currency": total},
				{"account": config.rider_cash_account, "credit_in_account_currency": total},
			],
		}
	)
	entry.insert()
	entry.submit()
	return entry.name


def home_group():
	"""Riders' cash on the first page of accounts: one row for each run whose cash is not counted yet, the
	runs that have ended first."""
	config = settings()
	if not may_take_in() or not cint(config.enabled) or not cint(config.riders_collect_cash):
		return None
	from cetech_commerce_bridge.dispatch.board import _day, _line, _rider_names, amount

	rows = frappe.db.sql(
		"""select run.name, run.driver, run.left_on, sum(payment.paid_amount) as cash,
			ifnull((select sum(journal.total_debit) from `tabJournal Entry` journal where journal.docstatus = 1
				and journal.voucher_type = 'Cash Entry' and journal.cheque_no = run.name), 0) as counted,
			exists(select 1 from `tabBridge Dispatch Run Stop` other
				join `tabDelivery Stop` way on way.parent = run.name and way.delivery_note = other.delivery_note
				where other.parent = run.name and way.visited = 0 and other.failed_on is null) as on_the_way
		from `tabBridge Dispatch Run` run
		join `tabDelivery Trip` trip on trip.name = run.delivery_trip
		join `tabBridge Dispatch Run Stop` stop on stop.parent = run.name and stop.parenttype = %s
		join `tabPayment Entry` payment on payment.name = stop.payment_entry
		where trip.docstatus = 1 and trip.company = %s and payment.docstatus < 2
		group by run.name, run.driver, run.left_on having cash > counted + 0.005
		order by on_the_way, run.creation limit 50""",
		(RUN, config.company),
		as_dict=True,
	)
	names, money = _rider_names([row.driver for row in rows]), _currency()
	return {
		"key": "rider_cash",
		"title": _("Riders' cash to count"),
		"note": None,
		"count": len(rows),
		"rows": [
			{
				**_line(
					_("Count the cash of {0}").format(names.get(row.driver) or row.driver),
					_("still on the way, left on {0}").format(_day(row.left_on))
					if cint(row.on_the_way)
					else _("back from the run of {0}").format(_day(row.left_on)),
					f"run/{row.name}",
				),
				"end": amount(flt(row.cash) - flt(row.counted), money),
			}
			for row in rows
		],
		"mine": True,
		"kind": "tasks",
	}
