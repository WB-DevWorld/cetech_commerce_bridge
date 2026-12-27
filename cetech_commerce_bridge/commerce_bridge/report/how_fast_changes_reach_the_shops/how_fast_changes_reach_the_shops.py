# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""How long a change takes from the moment it is ready here until the shop has accepted it (EA-004).

Counted from when the change was put on the send list to when the shop accepted it, by shop and by what
was sent. What it does not hold: the time before the list, because products and prices are looked at once an
hour (docs/SEND_LIST.md), and what the shop does afterwards, such as its own cache of a page.

A change that a newer one replaced before it went is not counted: the newer one is. Reads only.
"""

import math

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime, time_diff_in_seconds

CHANGE = "Bridge Outgoing Change"
UNSENT = ("Waiting", "Sending", "Will Retry", "Needs Attention", "Not Confirmed")
USUAL_DAYS = 7
LONGEST_DAYS = 90

# What was sent, in words: by the first part of its operation, or the whole of it.
KINDS = {
	"catalogue": "Products",
	"stock": "Stock",
	"price": "Prices",
	"sale": "Prices",
	"trade": "Trade prices and customers",
	"order": "Orders told to the shop",
	"tax": "Tax",
	"exchange": "Exchange rate",
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	days = min(max(cint(filters.get("days")) or USUAL_DAYS, 1), LONGEST_DAYS)
	return columns(), rows(days, filters.get("store")), message(days)


def message(days):
	return _(
		"From when a change was ready here until the shop accepted it, for the last {0} days. Half of the changes went within Usual Time. Products and prices are looked at once an hour, so add up to an hour from the approval. A line with changes still waiting for long needs a look in Outgoing Changes."
	).format(days)


def columns():
	def column(fieldname, label, fieldtype="Data", width=150, **more):
		return {"fieldname": fieldname, "label": label, "fieldtype": fieldtype, "width": width, **more}

	return [
		column("store", _("Shop"), "Link", 200, options="PIM External Instance"),
		column("kind", _("What Was Sent"), width=210),
		column("sent", _("Sent"), "Int", 90),
		column("usual", _("Usual Time")),
		column("nine_in_ten", _("9 of 10 Within")),
		column("longest", _("Longest")),
		column("waiting", _("Still Waiting"), "Int", 120),
		column("oldest", _("Oldest Has Waited")),
	]


def rows(days, store=None):
	now = now_datetime()
	where = "and external_instance = %(store)s" if store else ""
	values = {"since": add_to_date(now, days=-days), "store": store, "unsent": UNSENT}
	lines = {}
	for shop, operation, seconds in frappe.db.sql(
		f"""select external_instance, operation, timestampdiff(second, creation, sent_on)
		from `tab{CHANGE}` where status = 'Sent' and sent_on >= %(since)s
			and coalesce(nothing_told, '') = '' {where}""",
		values,
	):
		_line(lines, shop, operation).seconds.append(max(cint(seconds), 0))
	for shop, operation, count, oldest in frappe.db.sql(
		f"""select external_instance, operation, count(*), min(creation)
		from `tab{CHANGE}` where status in %(unsent)s {where} group by external_instance, operation""",
		values,
	):
		line = _line(lines, shop, operation)
		line.waiting += count
		line.oldest = min(filter(None, (line.oldest, oldest)))
	found = []
	for (shop, kind), line in sorted(lines.items()):
		times = sorted(line.seconds)
		found.append(
			{
				"store": shop,
				"kind": _(kind),
				"sent": len(times),
				"usual": in_words(_within(times, 0.5)),
				"nine_in_ten": in_words(_within(times, 0.9)),
				"longest": in_words(times[-1] if times else None),
				"waiting": line.waiting,
				"oldest": in_words(time_diff_in_seconds(now, line.oldest) if line.oldest else None),
			}
		)
	return found


def _line(lines, shop, operation):
	kind = KINDS.get(str(operation or "").split(".")[0], "Other")
	return lines.setdefault((shop, kind), frappe._dict(seconds=[], waiting=0, oldest=None))


def _within(times, share):
	"""The time within which this share of the changes went, or None when none did. ``times`` is sorted."""
	return times[math.ceil(len(times) * share) - 1] if times else None


def in_words(seconds):
	"""A length of time as a person says it: "40 seconds", "12 minutes", "3.5 hours", "2 days"."""
	if seconds is None:
		return ""
	seconds = max(cint(seconds), 0)
	if seconds < 60:
		return _("1 second") if seconds == 1 else _("{0} seconds").format(seconds)
	for size, below, one, many in (
		(60, 3600, _("1 minute"), _("{0} minutes")),
		(3600, 48 * 3600, _("1 hour"), _("{0} hours")),
		(86400, math.inf, _("1 day"), _("{0} days")),
	):
		if seconds < below:
			value = round(seconds / size, 1 if size == 3600 else 0)
			return one if value == 1 else many.format(f"{value:g}")
