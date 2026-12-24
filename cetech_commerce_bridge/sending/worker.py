# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Work through the send list: hand each change that is due to its sender, once.

Runs in the background from the scheduler. For each change:

1. See whether it may go at all (`outbox.held_reason`). If not, write down why and leave it.
2. Take it, so that no second worker can: one statement moves it from Waiting to Sending, and
   that is saved before anything is sent.
3. Hand it to the sender for that kind of store.
4. Write down what came of it, as one Bridge Send Attempt, and move the change on. A product or a
   choice the store confirmed also gets one line in the PIM's Sync Log (`sync_log_line`).

A change is never sent twice on a guess. If the worker cannot tell whether the store received
it, the change becomes Not Confirmed and waits for a person.
"""

import json
import time
import uuid
from datetime import timedelta

import frappe
from cetech_pim.api import safe_error_message
from frappe.utils import cint, get_datetime, now_datetime

from cetech_commerce_bridge.sending import (
	ATTEMPT,
	CHANGE,
	DUE_STATUSES,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	OUTCOME_FAILED,
	OUTCOME_NOT_CONFIRMED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
	RETRY_WAIT_MINUTES,
	SENDING,
	SENT,
	STUCK_AFTER_MINUTES,
	WILL_RETRY,
	senders,
	store_ids,
	sync_log_line,
)
from cetech_commerce_bridge.sending.outbox import (
	held_reason,
	store_held_reason,
	system_code_of,
	waits_for,
)
from cetech_commerce_bridge.sending.senders import SendResult

BATCH = 50
TIME_BUDGET_SECONDS = 150
SAVEPOINT = "bridge_send"


def process_due(limit=BATCH, commit=True):
	"""Scheduler entry. Returns how many changes ended in each way."""
	counts = {"recovered": recover_stuck(commit=commit)}
	started = time.monotonic()
	# A store that takes nothing now is set aside whole, so that its waiting changes do not
	# fill the round and keep another store's changes from their turn.
	closed = _set_aside_closed_stores(commit)
	limit = cint(limit) or BATCH
	looked_at, after = 0, None
	# A change that waits for something stays among the oldest. It is looked at in every round, so
	# that it goes once its reason is gone, but it does not use up the round: fifty of them would
	# keep every store's changes from their turn.
	while looked_at < limit:
		page = _due_page(closed, after, limit)
		if not page:
			break
		for row in page:
			after = row
			if looked_at >= limit or time.monotonic() - started > TIME_BUDGET_SECONDS:
				return counts
			try:
				result = process_change(row.name, commit=commit)
			except frappe.QueryDeadlockError:
				# Someone else wrote to this change at the same moment. Leave it for the next round.
				if not commit:
					raise
				frappe.db.rollback()
				result = "skipped"
			counts[result] = counts.get(result, 0) + 1
			if result != "held":
				looked_at += 1
	return counts


def _due_page(closed, after, limit):
	"""The next due changes, oldest first, after the one looked at last."""
	return frappe.db.sql(
		f"""
		select name, creation
		from `tab{CHANGE}`
		where status in %(due)s
			and (next_attempt_after is null or next_attempt_after <= %(now)s)
			{"and external_instance not in %(closed)s" if closed else ""}
			{"and (creation, name) > (%(creation)s, %(name)s)" if after else ""}
		order by creation asc, name asc
		limit %(limit)s
		""",
		{"due": DUE_STATUSES, "now": now_datetime(), "closed": closed, "limit": limit, **(after or {})},
		as_dict=True,
	)


def _set_aside_closed_stores(commit):
	"""Write down, for each store that takes nothing now, why its changes wait. Returns those stores."""
	stores = frappe.get_all(
		CHANGE, filters={"status": ("in", DUE_STATUSES)}, pluck="external_instance", distinct=True
	)
	closed = []
	for store in stores:
		held = store_held_reason(store)
		if not held:
			continue
		closed.append(store)
		try:
			frappe.db.sql(
				f"""
				update `tab{CHANGE}`
				set held_for = %(held)s
				where external_instance = %(store)s and status in %(due)s
					and (held_for is null or held_for != %(held)s)
				""",
				{"held": held, "store": store, "due": DUE_STATUSES},
			)
			_save(commit)
		except frappe.QueryDeadlockError:
			# Another round is writing the same reason. The store is set aside either way.
			if not commit:
				raise
			frappe.db.rollback()
	return closed


def process_change(name, commit=True):
	"""Try one change. Returns held, skipped, or the outcome of the attempt in lower case."""
	change = frappe.db.get_value(
		CHANGE,
		name,
		[
			"name",
			"status",
			"held_for",
			"next_attempt_after",
			"external_instance",
			"operation",
			"business_key",
			"revision",
			"attempts",
			"max_attempts",
			"payload",
			"payload_hash",
			"idempotency_key",
			"correlation_id",
			"subject_doctype",
			"subject_name",
			"store_entity_type",
			"locale",
		],
		as_dict=True,
	)
	if not change or change.status not in DUE_STATUSES:
		return "skipped"
	if change.next_attempt_after and get_datetime(change.next_attempt_after) > now_datetime():
		return "skipped"

	held = held_reason(name)
	if held:
		if held != change.held_for:
			frappe.db.set_value(CHANGE, name, "held_for", held, update_modified=False)
			_save(commit)
		return "held"
	sender = senders.get_sender(system_code_of(change.external_instance))
	if sender is None:
		return "held"

	if not _take(name, commit):
		return "skipped"

	attempt_number = cint(change.attempts) + 1
	started_on = now_datetime()
	clock = time.monotonic()
	frappe.db.savepoint(SAVEPOINT)
	try:
		result = sender.send(_for_sender(change, attempt_number))
		if not isinstance(result, SendResult):
			raise TypeError("a sender has to return a SendResult")
	except Exception as exc:
		# The sender broke off. Whether the store received the change is not known.
		frappe.db.rollback(save_point=SAVEPOINT)
		result = SendResult(
			OUTCOME_NOT_CONFIRMED, error_code="sender_stopped", message=f"{type(exc).__name__}: {exc}"
		)
	duration_ms = int((time.monotonic() - clock) * 1000)

	_record(change, attempt_number, started_on, duration_ms, result)
	_save(commit)
	if result.outcome == OUTCOME_SENT:
		# A product or a choice the store confirmed: one line in the PIM's Sync Log. Written only once
		# the Sent record is saved, so that a database error in it (a deadlock throws the whole
		# transaction away) can never undo the Sent record (the review of 0.13.1). Never raises.
		sync_log_line.write_sent_line(name)
		_save(commit)
	return result.outcome.lower().replace(" ", "_")


def recover_stuck(commit=True, minutes=STUCK_AFTER_MINUTES):
	"""A change left in Sending lost its worker. It becomes Not Confirmed, for a person to settle."""
	cutoff = now_datetime() - timedelta(minutes=minutes)
	stuck = frappe.get_all(
		CHANGE,
		filters={"status": SENDING, "claimed_on": ("<", cutoff)},
		fields=["name", "attempts", "claimed_on", "payload_hash"],
	)
	for change in stuck:
		result = SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="worker_stopped",
			message="The sending stopped part way. It is not known whether the store received the change.",
		)
		_record(change, cint(change.attempts) + 1, change.claimed_on, None, result)
	if stuck:
		_save(commit)
	return len(stuck)


def retry_wait_minutes(attempts_made):
	"""How long to wait after this many failed attempts."""
	index = min(max(cint(attempts_made), 1), len(RETRY_WAIT_MINUTES)) - 1
	return RETRY_WAIT_MINUTES[index]


# Inside
# ------


def _take(name, commit):
	"""Move the change from due to Sending in one statement. False if someone else has it."""
	token = uuid.uuid4().hex
	now = now_datetime()
	try:
		frappe.db.sql(
			f"""
			update `tab{CHANGE}`
			set status = %(sending)s, claim_token = %(token)s, claimed_on = %(now)s,
				held_for = '', modified = %(now)s
			where name = %(name)s and status in %(due)s
			""",
			{"sending": SENDING, "token": token, "now": now, "name": name, "due": DUE_STATUSES},
		)
	except frappe.QueryDeadlockError:
		# Another worker changed the row first. With a transaction of our own, let go of it.
		if not commit:
			raise
		frappe.db.rollback()
		return False
	taken = frappe.db.get_value(CHANGE, name, "claim_token") == token
	# Saved before anything is sent: a worker that dies now leaves the change in Sending,
	# and `recover_stuck` turns that into Not Confirmed.
	_save(commit)
	return taken


def _for_sender(change, attempt_number):
	instance = frappe.db.get_value(
		"PIM External Instance",
		change.external_instance,
		["instance_code", "environment", "base_url", "external_system"],
		as_dict=True,
	)
	return {
		"name": change.name,
		"operation": change.operation,
		"business_key": change.business_key,
		"revision": cint(change.revision),
		"attempt": attempt_number,
		"idempotency_key": change.idempotency_key,
		"correlation_id": change.correlation_id,
		"payload_hash": change.payload_hash,
		"payload": json.loads(change.payload or "{}"),
		"store": {
			"instance": instance.instance_code,
			"environment": instance.environment,
			"base_url": instance.base_url,
			"system_code": system_code_of(change.external_instance),
			# What the PIM already holds as the store's reference for this record, or None.
			# With one, change the record the store has. Without one, the store has none yet.
			"known_reference": store_ids.known_reference(change),
			"external_instance": change.external_instance,
			# For a change that waits for another record (a variation for its main product):
			# that record's reference at the store.
			"waits_for_reference": _waits_for_reference(change),
		},
	}


def _waits_for_reference(change):
	waits = waits_for(change.name)
	return store_ids.reference_of(change.external_instance, **waits) if waits else None


def _record(change, attempt_number, started_on, duration_ms, result):
	"""Write the attempt, and move the change to where the outcome puts it."""
	now = now_datetime()
	message = safe_error_message(result.message)
	error_code = (result.error_code or "")[:64] or None
	reference = (result.external_reference or "")[:140] or None
	values = {"attempts": attempt_number, "claim_token": None, "held_for": ""}

	if result.outcome == OUTCOME_SENT:
		values.update(
			status=SENT,
			sent_on=now,
			external_reference=reference,
			next_attempt_after=None,
			last_error_code=None,
			last_error=None,
		)
	elif result.outcome == OUTCOME_FAILED:
		allowed = cint(frappe.db.get_value(CHANGE, change.name, "max_attempts"))
		if attempt_number >= allowed:
			values.update(status=NEEDS_ATTENTION, next_attempt_after=None)
		else:
			wait = timedelta(minutes=retry_wait_minutes(attempt_number))
			asked = timedelta(seconds=max(cint(result.retry_after_seconds), 0))
			values.update(status=WILL_RETRY, next_attempt_after=now + max(wait, asked))
		values.update(last_error_code=error_code, last_error=message)
	elif result.outcome == OUTCOME_REFUSED:
		values.update(
			status=NEEDS_ATTENTION, next_attempt_after=None, last_error_code=error_code, last_error=message
		)
	else:
		values.update(
			status=NOT_CONFIRMED, next_attempt_after=None, last_error_code=error_code, last_error=message
		)
	if result.files_shown:
		values["files_shown"] = "\n".join(result.files_shown)
	frappe.db.set_value(CHANGE, change.name, values)

	attempt = frappe.get_doc(
		{
			"doctype": ATTEMPT,
			"outgoing_change": change.name,
			"attempt_number": attempt_number,
			"outcome": result.outcome,
			"started_on": started_on,
			"finished_on": now,
			"duration_ms": duration_ms,
			"external_reference": reference,
			"error_code": error_code,
			"error_message": message,
			"payload_hash": change.payload_hash,
		}
	)
	attempt.flags.from_send_list = True
	attempt.insert(ignore_permissions=True)
	if result.outcome == OUTCOME_SENT:
		store_ids.keep_reference(change.name)
		store_ids.keep_more_references(change.name, result.more_references)


def _save(commit):
	if commit:
		frappe.db.commit()
