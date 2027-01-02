# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Remove old records of the stock figures and prices that were sent.

Every figure sent leaves a Bridge Outgoing Change and its attempts for good, thousands a day for a
busy store. Where a store's connection has **Remove Old Stock and Price Records** ticked (off to
start with), a daily round removes the old ones, a few hundred at a time.

Later work reads the send list to know what a store was told last (``last_figure``, ``last_price``,
``last_sale``, ``last_group_price``) and which number the next change gets (``last_changes``, ``_next_revision``). So a
change goes only when a newer one about the same thing at the same store has a higher number, was made
later, and was itself sent (or, for a change that was replaced or cancelled, exists at all). By that
rule the newest sent change and the highest number of every product always stay.

Also kept: whatever is not finished, whatever has a reference problem, and whatever a person decided.

**Only stock figures and prices** (``OPERATIONS``), which hold nothing about a customer: customers'
details are never cleared by a clock (docs/PERSONAL_DATA.md). Product changes stay too, because the
picture store's clean-up reads all of them to know which pictures a shop still shows.
"""

import time

import frappe
from frappe import _
from frappe.utils import add_days, cint, now_datetime

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.sending import ATTEMPT, CANCELLED, CHANGE, REPLACED, SENT
from cetech_commerce_bridge.wording import in_words

CONNECTION = "Bridge Store Connection"
SWITCH = "remove_old_records"
OPERATIONS = (
	"stock.level.save",
	"price.regular.save",
	"price.sale.save",
	"price.group.save",
	"price.tiers.save",
	"price.currencies.save",
)
DAYS = 180
# The report How Fast Changes Reach the Shops looks back this far.
FEWEST_DAYS = 90
BATCH = 500
ROUND_SECONDS = 20 * 60


def queue_due_stores():
	"""Scheduler, daily."""
	for store in frappe.get_all(CONNECTION, filters={SWITCH: 1}, pluck="external_instance"):
		frappe.enqueue(
			"cetech_commerce_bridge.old_send_records.remove_old",
			queue="long",
			timeout=ROUND_SECONDS + 600,
			job_id=f"bridge_old_send_records::{store}",
			deduplicate=True,
			store=store,
		)


def remove_old(store, commit=True, batch=BATCH):
	"""One round for one store. Returns how many changes were removed."""
	row = frappe.db.get_value(CONNECTION, {"external_instance": store}, ["name", SWITCH, "old_records_days"])
	if not row or not cint(row[1]):
		return 0
	days = max(cint(row[2]) or DAYS, FEWEST_DAYS)
	before = add_days(now_datetime(), -days)
	started, after, removed = time.monotonic(), "", 0
	while time.monotonic() - started < ROUND_SECONDS:
		names = _old(store, before, after, batch)
		if not names:
			break
		after = names[-1]
		# As records they refuse to be deleted by hand; this is the one place that removes them.
		frappe.db.delete(ATTEMPT, {"outgoing_change": ("in", names)})
		frappe.db.delete(CHANGE, {"name": ("in", names)})
		removed += len(names)
		if commit:
			frappe.db.commit()
	round_notes.write(
		row[0],
		{
			"last_removed_on": now_datetime(),
			"last_removed_note": in_words(
				removed,
				_("1 record older than {0} days was removed.").format(days),
				_("{0} records older than {1} days were removed.").format("{0}", days),
			),
		},
		commit,
	)
	return removed


def _old(store, before, after, batch):
	"""The next finished changes, by name, that nothing reads any more."""
	return frappe.db.sql_list(
		f"""select old.name
		from `tab{CHANGE}` old
		where old.external_instance = %(store)s and old.operation in %(operations)s
			and old.status in %(finished)s and old.modified < %(before)s and old.name > %(after)s
			and ifnull(old.id_problem, '') = '' and ifnull(old.decided_by, '') = ''
			and exists (
				select 1 from `tab{CHANGE}` newer
				where newer.external_instance = old.external_instance
					and newer.operation = old.operation
					and newer.business_key = old.business_key
					and newer.creation > old.creation
					and newer.revision > old.revision
					and (newer.status = %(sent)s or old.status != %(sent)s)
			)
		order by old.name
		limit %(batch)s""",
		{
			"store": store,
			"operations": OPERATIONS,
			"finished": (SENT, REPLACED, CANCELLED),
			"sent": SENT,
			"before": before,
			"after": after,
			"batch": batch,
		},
	)
