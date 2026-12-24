# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A rider hands in the cash of a run: one draft Journal Entry (ADR-0013).

Only while **Riders Collect Cash** is ticked on Bridge Dispatch Settings, with the Account for
Riders' Cash and the Account Riders Hand Cash In To chosen. Each cash drop on the rider page made a
draft Payment Entry into the Account for Riders' Cash (``rider.py``); a person checks and submits
those. **Cash Handed In** on the run then makes one **draft** Journal Entry for their total, from
the Account for Riders' Cash to the account it is handed in to, for a person to count against the
notes in hand and submit. Nothing is submitted here, and a run is handed in once: a second press
shows the same entry until it is cancelled.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate

from cetech_commerce_bridge.dispatch import RUN, settings

ROLES = ("System Manager", "Accounts Manager", "Accounts User")


def what_is_handed_in(stops, entries):
	"""The total to hand in and the Payment Entries still to check. No database.

	``entries`` maps each Payment Entry to its docstatus; a cancelled one counts for nothing.
	"""
	total, unchecked = 0, []
	for stop in stops:
		entry = stop.get("payment_entry")
		if not entry or not flt(stop.get("cash_collected")):
			continue
		status = entries.get(entry)
		if status == 0:
			unchecked.append(entry)
		elif status == 1:
			total += flt(stop.get("cash_collected"))
	return round(total, 2), unchecked


@frappe.whitelist(methods=["POST"])
def hand_in(delivery_trip):
	"""Make the run's draft Journal Entry for the cash handed in. Returns its name and amount."""
	config = settings()
	if not cint(config.enabled) or not cint(config.riders_collect_cash):
		frappe.throw(
			_("Riders do not collect cash: Riders Collect Cash is not ticked on Bridge Dispatch Settings.")
		)
	if not set(ROLES) & set(frappe.get_roles()):
		frappe.throw(
			_("Only accounts staff and System Managers take in riders' cash."), frappe.PermissionError
		)
	if not config.rider_cash_account or not config.cash_handed_in_to:
		frappe.throw(
			_(
				"Choose the Account for Riders' Cash and the Account Riders Hand Cash In To on Bridge Dispatch Settings first."
			)
		)
	run = frappe.get_doc(RUN, delivery_trip)
	if run.hand_in_entry and frappe.db.get_value("Journal Entry", run.hand_in_entry, "docstatus") in (0, 1):
		return {"journal_entry": run.hand_in_entry, "made": False}
	names = [stop.payment_entry for stop in run.stops if stop.payment_entry]
	entries = dict(
		frappe.get_all(
			"Payment Entry",
			filters={"name": ["in", names or [""]]},
			fields=["name", "docstatus"],
			as_list=True,
		)
	)
	total, unchecked = what_is_handed_in([stop.as_dict() for stop in run.stops], entries)
	if unchecked:
		frappe.throw(_("Check and submit these Payment Entries first: {0}").format(", ".join(unchecked)))
	if total <= 0:
		frappe.throw(_("This run has no checked cash to hand in."))
	company = frappe.db.get_value("Delivery Trip", run.delivery_trip, "company")
	entry = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": "Cash Entry",
			"company": company,
			"posting_date": nowdate(),
			"user_remark": _(
				"Cash handed in by rider {0} for run {1}. Count it against the notes in hand."
			).format(run.driver, run.delivery_trip),
			"accounts": [
				{"account": config.cash_handed_in_to, "debit_in_account_currency": total},
				{"account": config.rider_cash_account, "credit_in_account_currency": total},
			],
		}
	)
	entry.flags.ignore_permissions = True
	entry.insert()
	run.hand_in_entry = entry.name
	run.flags.ignore_permissions = True
	run.save()
	return {"journal_entry": entry.name, "amount": total, "made": True}
