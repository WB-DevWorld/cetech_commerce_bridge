# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Work through the incoming list: hand each message that is due to its handler.

Runs in the background from the scheduler, every minute; Frappe starts no second round while one is
running. For each message:

1. See whether it may be dealt with now (`inbox.held_reason`). If not, write down why.
2. Take it, so that no second worker can: one statement moves it to Being Handled, saved at once.
3. Hand it to the handler for its kind, inside a savepoint.
4. Write down what came of it, as one Bridge Handling Attempt, and save the handler's work and
   the message's new status together.

A worker that stops part way saves neither the handler's work nor the outcome. The message
stays Being Handled, and `recover_stuck` gives it another round.
"""

import json
import time
import uuid
from datetime import timedelta

import frappe
from cetech_pim.api import safe_error_message
from frappe.utils import cint, get_datetime, now_datetime

from cetech_commerce_bridge.receiving import (
	DUE_STATUSES,
	HANDLED,
	HANDLING,
	HELD_STORE_OFF,
	IN_HAND,
	MESSAGE,
	NEEDS_ATTENTION,
	OUTCOME_FAILED,
	OUTCOME_HANDLED,
	OUTCOME_REFUSED,
	RETRY_WAIT_MINUTES,
	STUCK_AFTER_MINUTES,
	WILL_RETRY,
	handlers,
)
from cetech_commerce_bridge.receiving.handlers import HandleResult
from cetech_commerce_bridge.receiving.inbox import held_reason, store_is_on

# How many messages are read from the list at a time.
PAGE = 50
TIME_BUDGET_SECONDS = 120
SAVEPOINT = "bridge_handle"


def process_due(limit=None, commit=True):
	"""Scheduler entry, every minute. Returns how many messages ended in each way.

	``limit``: at most this many messages, those that wait not counted. Without it, until nothing is
	due or the time is used up."""
	counts = {"recovered": recover_stuck(commit=commit)}
	started = time.monotonic()
	topics = set(handlers.registered_handlers())
	if not topics:
		# Nothing can be dealt with. Write down why, store by store, and stop.
		counts["held"] = _hold_all(commit)
		return counts
	closed = _set_aside_closed_stores(commit)
	limit = cint(limit)
	looked_at, after = 0, None
	# As in the send list: a message that waits is looked at in every round, and does not use up a
	# limit, which would keep every newer order from being dealt with.
	while not limit or looked_at < limit:
		page = _due_page(closed, after, PAGE)
		if not page:
			break
		for row in page:
			after = row
			if (limit and looked_at >= limit) or time.monotonic() - started > TIME_BUDGET_SECONDS:
				return counts
			try:
				result = process_message(row.name, commit=commit)
			except frappe.QueryDeadlockError:
				if not commit:
					raise
				frappe.db.rollback()
				result = "skipped"
			counts[result] = counts.get(result, 0) + 1
			if result != "held":
				looked_at += 1
	return counts


def _due_page(closed, after, limit):
	"""The next due messages, oldest first, after the one looked at last."""
	return frappe.db.sql(
		f"""
		select name, creation
		from `tab{MESSAGE}`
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
	"""Write down why the messages of each store that is switched off wait. Returns those stores."""
	stores = frappe.get_all(
		MESSAGE, filters={"status": ("in", DUE_STATUSES)}, pluck="external_instance", distinct=True
	)
	closed = [store for store in stores if not store_is_on(store)]
	if not closed:
		return closed
	try:
		frappe.db.sql(
			f"""
			update `tab{MESSAGE}`
			set held_for = %(held)s
			where external_instance in %(closed)s and status in %(due)s
				and (held_for is null or held_for != %(held)s)
			""",
			{"held": HELD_STORE_OFF, "closed": closed, "due": DUE_STATUSES},
		)
		_save(commit)
	except frappe.QueryDeadlockError:
		# Another round is writing the same reason. The stores are set aside either way.
		if not commit:
			raise
		frappe.db.rollback()
	return closed


def process_message(name, commit=True):
	"""Try one message. Returns held, skipped, or the outcome of the attempt in lower case."""
	message = frappe.db.get_value(
		MESSAGE,
		name,
		[
			"name",
			"status",
			"held_for",
			"next_attempt_after",
			"external_instance",
			"topic",
			"business_key",
			"event_id",
			"occurred_on",
			"attempts",
			"max_attempts",
			"payload",
			"payload_hash",
			"correlation_id",
			"genuine",
			"how",
		],
		as_dict=True,
	)
	if not message or message.status not in DUE_STATUSES:
		return "skipped"
	if message.next_attempt_after and get_datetime(message.next_attempt_after) > now_datetime():
		return "skipped"
	held = held_reason(name)
	if held:
		if held != message.held_for:
			frappe.db.set_value(MESSAGE, name, "held_for", held, update_modified=False)
			_save(commit)
		return "held"
	handler = handlers.get_handler(message.topic)
	if handler is None:
		return "held"
	if not _take(name, commit):
		return "skipped"

	attempt_number = cint(message.attempts) + 1
	started_on = now_datetime()
	clock = time.monotonic()
	frappe.db.savepoint(SAVEPOINT)
	try:
		result = handler(_for_handler(message, attempt_number))
		if not isinstance(result, HandleResult):
			raise TypeError("a handler has to return a HandleResult")
	except Exception as exc:
		# Undo whatever the handler wrote. Its work is all or nothing.
		frappe.db.rollback(save_point=SAVEPOINT)
		result = HandleResult(
			OUTCOME_FAILED, error_code="handler_stopped", message=f"{type(exc).__name__}: {exc}"
		)
	if result.outcome != OUTCOME_HANDLED:
		frappe.db.rollback(save_point=SAVEPOINT)
	duration_ms = int((time.monotonic() - clock) * 1000)
	_record(message, attempt_number, started_on, duration_ms, result)
	_save(commit)
	return result.outcome.lower().replace(" ", "_")


def recover_stuck(commit=True, minutes=STUCK_AFTER_MINUTES):
	"""A message left Being Handled lost its worker, and its work was not saved. Try it again."""
	cutoff = now_datetime() - timedelta(minutes=minutes)
	stuck = frappe.get_all(
		MESSAGE,
		filters={"status": IN_HAND, "claimed_on": ("<", cutoff)},
		fields=["name", "attempts", "claimed_on", "payload_hash"],
	)
	for message in stuck:
		result = HandleResult(
			OUTCOME_FAILED,
			error_code="worker_stopped",
			message="The handling stopped part way and nothing of it was kept. It will be tried again.",
		)
		_record(message, cint(message.attempts) + 1, message.claimed_on, None, result)
	if stuck:
		_save(commit)
	return len(stuck)


def retry_wait_minutes(attempts_made):
	index = min(max(cint(attempts_made), 1), len(RETRY_WAIT_MINUTES)) - 1
	return RETRY_WAIT_MINUTES[index]


# Inside
# ------


def _hold_all(commit):
	"""With no handler at all, every due message waits for the same reason (or its store is off)."""
	names = frappe.get_all(MESSAGE, filters={"status": ("in", DUE_STATUSES)}, pluck="name", limit=500)
	changed = 0
	for name in names:
		held = held_reason(name)
		if held and frappe.db.get_value(MESSAGE, name, "held_for") != held:
			frappe.db.set_value(MESSAGE, name, "held_for", held, update_modified=False)
			changed += 1
	if changed:
		_save(commit)
	return len(names)


def _take(name, commit):
	token = uuid.uuid4().hex
	now = now_datetime()
	try:
		frappe.db.sql(
			f"""
			update `tab{MESSAGE}`
			set status = %(in_hand)s, claim_token = %(token)s, claimed_on = %(now)s,
				held_for = '', modified = %(now)s
			where name = %(name)s and status in %(due)s
			""",
			{"in_hand": IN_HAND, "token": token, "now": now, "name": name, "due": DUE_STATUSES},
		)
	except frappe.QueryDeadlockError:
		if not commit:
			raise
		frappe.db.rollback()
		return False
	taken = frappe.db.get_value(MESSAGE, name, "claim_token") == token
	_save(commit)
	return taken


def _for_handler(message, attempt_number):
	return {
		"name": message.name,
		"store": message.external_instance,
		"topic": message.topic,
		"business_key": message.business_key,
		"event_id": message.event_id,
		"occurred_on": message.occurred_on,
		"attempt": attempt_number,
		"correlation_id": message.correlation_id,
		"payload_hash": message.payload_hash,
		"genuine": bool(cint(message.genuine)),
		"how": message.how,
		"payload": json.loads(message.payload or "{}"),
	}


def _record(message, attempt_number, started_on, duration_ms, result):
	now = now_datetime()
	text = safe_error_message(result.message)
	error_code = (result.error_code or "")[:64] or None
	values = {"attempts": attempt_number, "claim_token": None, "held_for": ""}
	if result.outcome == OUTCOME_HANDLED:
		values.update(
			status=HANDLED,
			handled_on=now,
			next_attempt_after=None,
			result_note=text,
			last_error_code=None,
			last_error=None,
		)
	elif result.outcome == OUTCOME_FAILED:
		allowed = cint(frappe.db.get_value(MESSAGE, message.name, "max_attempts"))
		if attempt_number >= allowed:
			values.update(status=NEEDS_ATTENTION, next_attempt_after=None)
		else:
			wait = timedelta(minutes=retry_wait_minutes(attempt_number))
			asked = timedelta(seconds=max(cint(result.retry_after_seconds), 0))
			values.update(status=WILL_RETRY, next_attempt_after=now + max(wait, asked))
		values.update(last_error_code=error_code, last_error=text)
	else:
		values.update(
			status=NEEDS_ATTENTION, next_attempt_after=None, last_error_code=error_code, last_error=text
		)
	frappe.db.set_value(MESSAGE, message.name, values)
	attempt = frappe.get_doc(
		{
			"doctype": HANDLING,
			"incoming_message": message.name,
			"attempt_number": attempt_number,
			"outcome": result.outcome,
			"started_on": started_on,
			"finished_on": now,
			"duration_ms": duration_ms,
			"error_code": error_code,
			"error_message": text,
			"payload_hash": message.payload_hash,
		}
	)
	attempt.flags.from_incoming_list = True
	attempt.insert(ignore_permissions=True)


def _save(commit):
	if commit:
		frappe.db.commit()
