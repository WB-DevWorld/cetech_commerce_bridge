# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Work through the send list: hand each change that is due to its sender, once.

Runs in the background from the scheduler, every minute. Frappe does not start a round while the
last one is still running. A round goes on until nothing is due or its time is used up, so each new
round starts again from what matters most. In a round:

- the stores take turns, a few seconds each; the one that has had the least time comes next, and a
  store that fails again and again is left alone until the next round;
- at one store, stops go first, then sold-out figures, then stock, then the rest in the order it was
  listed (`TURN_STOP` and on);
- a change that is held comes after those that can go. It is still looked at in every round.

For each change:

1. See whether it may go at all (`outbox.held_reason`). If not, write down why and leave it.
   A sender may look first (``look_first``): a stock figure is held against what the shop sold since the
   last one (`woocommerce/stock_first_look.py`), and may be replaced by a newer one here.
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
	HELD_ABOUT_ONE_CHANGE,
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
	TURN_REST,
	WILL_RETRY,
	senders,
	store_ids,
	sync_log_line,
)
from cetech_commerce_bridge.sending.outbox import (
	held_reason,
	release_next,
	still_held,
	store_held_reason,
	system_code_of,
	waits_for,
)
from cetech_commerce_bridge.sending.senders import SendResult

# How many changes are read from the list at a time.
PAGE = 50
# A round stops here, and the next one starts from the top. Longer than this and a new round, with a
# fresh look at which stores are open, would come late.
TIME_BUDGET_SECONDS = 50
# How long one store is served before the others get their turn.
STORE_TURN_SECONDS = 5
# A store where this many attempts in a row came to nothing is left alone until the next round: it is
# down, or refuses the key, and every further attempt would only use up a change's attempts.
MOST_WITHOUT_LUCK = 10
# How much of a slow store's time counts against it in the next round, at most.
MOST_CARRIED_SECONDS = TIME_BUDGET_SECONDS / 2
CARRIED_KEY = "bridge_send_time_used"
SAVEPOINT = "bridge_send"


def process_due(limit=None, commit=True):
	"""Scheduler entry, every minute. Returns how many changes ended in each way.

	``limit``: at most this many changes, held ones not counted. Without it, until nothing is due or
	the time is used up.
	"""
	counts = {"recovered": recover_stuck(commit=commit)}
	started = time.monotonic()
	# A store that takes nothing now is set aside whole, so that its waiting changes do not
	# fill the round and keep another store's changes from their turn.
	closed = _set_aside_closed_stores(commit)
	limit = cint(limit)
	rounds, held, looked_at = {}, set(), 0
	carried = frappe.cache.get_value(CARRIED_KEY) or {}
	while store := _next_store(closed, rounds, carried):
		turn_started = time.monotonic()
		if store_held_reason(store.name):
			# Closed since the round began. The next round writes down why.
			store.over = True
			continue
		page = _next_page(store)
		waiting = still_held(store.name, tuple(change.name for change in page)) if store.reading_held else ()
		for change in page:
			now = time.monotonic()
			if (limit and looked_at >= limit) or now - started > TIME_BUDGET_SECONDS:
				store.used += now - turn_started
				_carry(rounds)
				if held:
					counts["held"] = len(held)
				return counts
			if now - turn_started > STORE_TURN_SECONDS:
				break
			store.looked_at(change)
			if change.name in waiting:
				held.add(change.name)
				continue
			try:
				result = process_change(change.name, commit=commit)
			except frappe.QueryDeadlockError:
				# Someone else wrote to this change at the same moment. Leave it for the next round.
				if not commit:
					raise
				frappe.db.rollback()
				result = "skipped"
			if result == "held":
				held.add(change.name)
				continue
			held.discard(change.name)
			counts[result] = counts.get(result, 0) + 1
			looked_at += 1
			if store.had(result):
				break
		store.used += time.monotonic() - turn_started
		# Even when nothing was written: what others listed since is seen from the next page on.
		_save(commit)
	_carry(rounds)
	if held:
		counts["held"] = len(held)
	return counts


class _StoreRound:
	"""What one round knows of one store."""

	def __init__(self, name, used):
		self.name = name
		# Seconds it has had, with what is carried over from the last round.
		self.used = used
		self.over = False
		self.no_luck = 0
		# Changes that can go and were looked at, and those of them that still stand on the list.
		self.seen, self.passed_over = set(), set()
		# Held changes: the last one looked at, and whether those with a turn before the rest, and
		# then all of them, were looked at.
		self.after = None
		self.urgent_held_done = self.held_done = False
		self.reading_held = False

	def looked_at(self, change):
		if self.reading_held:
			self.after = change
		else:
			self.seen.add(change.name)

	def had(self, result):
		"""Count what came of an attempt. True when the store is to be left alone for this round."""
		if result != "skipped":
			self.no_luck = 0 if result == "sent" else self.no_luck + 1
		self.over = self.no_luck >= MOST_WITHOUT_LUCK
		return self.over


def _next_store(closed, rounds, carried):
	"""The store with something to look at that has had the least time, or None."""
	open_now = []
	for row in frappe.db.sql(
		f"""
		select external_instance as name, max(ifnull(held_for, '') = '') as can_go
		from `tab{CHANGE}`
		where status in %(due)s and (next_attempt_after is null or next_attempt_after <= %(now)s)
			{"and external_instance not in %(closed)s" if closed else ""}
		group by external_instance
		order by external_instance
		""",
		{"due": DUE_STATUSES, "now": now_datetime(), "closed": closed},
		as_dict=True,
	):
		store = rounds.get(row.name)
		if store is None:
			store = rounds[row.name] = _StoreRound(row.name, carried.get(row.name, 0))
		if not store.over and (cint(row.can_go) or not store.held_done):
			open_now.append(store)
	return min(open_now, key=lambda store: store.used, default=None)


def _carry(rounds):
	"""Keep for the next round which stores had more time than the others, so that they go last."""
	least = min((store.used for store in rounds.values()), default=0)
	carried = {
		name: min(store.used - least, MOST_CARRIED_SECONDS)
		for name, store in rounds.items()
		if store.used > least
	}
	frappe.cache.set_value(CARRIED_KEY, carried, expires_in_sec=600)


def _next_page(store):
	"""The next changes of one store to look at, the most urgent first.

	Read again from the top each time, so that a stop or a sold-out figure that comes in during the
	round goes next. Then the held ones, each once in a round: first one page of held stops and stock
	figures, and all others only when nothing else can go.
	"""
	store.reading_held = False
	page = _read_page(store, "ifnull(held_for, '') = '' and turn < %(rest)s")
	if page:
		return page
	if not store.urgent_held_done:
		store.urgent_held_done = store.reading_held = True
		if page := _read_page(store, "held_for != '' and turn < %(rest)s"):
			return page
		store.reading_held = False
	if page := _read_page(store, "ifnull(held_for, '') = ''"):
		return page
	store.reading_held = True
	page = _read_page(store, "held_for != ''")
	if not page:
		# Asked a second time, only changes that were passed over are left.
		store.over = store.held_done
		store.held_done = True
	return page


def _read_page(store, which):
	"""Up to a page of due changes of one store, in the order they go."""
	while True:
		after = store.after if store.reading_held else None
		page = frappe.db.sql(
			f"""
			select name, turn, ifnull(waiting_since, creation) as since
			from `tab{CHANGE}`
			where external_instance = %(store)s and status in %(due)s and {which}
				and (next_attempt_after is null or next_attempt_after <= %(now)s)
				{"and name not in %(passed_over)s" if store.passed_over else ""}
				{
				"and (turn, ifnull(waiting_since, creation), name) > (%(turn)s, %(since)s, %(name)s)"
				if after
				else ""
			}
			order by turn asc, since asc, name asc
			limit {PAGE}
			""",
			{
				"store": store.name,
				"due": DUE_STATUSES,
				"rest": TURN_REST,
				"now": now_datetime(),
				"passed_over": tuple(store.passed_over),
				**(after or {}),
			},
			as_dict=True,
		)
		if store.reading_held:
			return page
		again = {change.name for change in page} & store.seen
		if not again:
			return page
		# Looked at in this round and still there, as when another login holds the record: not twice.
		store.passed_over |= again


def _set_aside_closed_stores(commit):
	"""Write down, for each store that takes nothing now, why its changes wait. Returns those stores.

	A store that is open again: the reason it was closed for is taken off its changes, so that they
	stand in line by their turn once more."""
	stores = frappe.get_all(
		CHANGE, filters={"status": ("in", DUE_STATUSES)}, pluck="external_instance", distinct=True
	)
	closed = []
	for store in stores:
		held = store_held_reason(store)
		if held:
			closed.append(store)
		try:
			frappe.db.sql(
				f"""
				update `tab{CHANGE}`
				set held_for = %(held)s
				where external_instance = %(store)s and status in %(due)s
					and {"(held_for is null or held_for != %(held)s)" if held else "held_for not in %(others)s"}
				""",
				{
					"held": held or "",
					"store": store,
					"due": DUE_STATUSES,
					"others": ("", *HELD_ABOUT_ONE_CHANGE),
				},
			)
			_save(commit)
		except frappe.QueryDeadlockError:
			# Another round is writing the same. A closed store is set aside either way.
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
			"last_error_code",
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

	started_on = now_datetime()
	clock = time.monotonic()
	settled = _look_first(sender, change, commit)
	if not _take(name, commit):
		return "skipped"

	attempt_number = cint(change.attempts) + 1
	frappe.db.savepoint(SAVEPOINT)
	try:
		result = settled or sender.send(_for_sender(change, attempt_number))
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


def _look_first(sender, change, commit):
	"""What the sender finds before the change is taken: None when it may go, or the result to write down
	in its place. Nothing has been sent by then, so whatever goes wrong here is tried again."""
	look = getattr(sender, "look_first", None)
	if not look:
		return None
	try:
		return look(change, commit)
	except frappe.QueryDeadlockError:
		raise
	except Exception as exc:
		if not commit:
			raise
		frappe.db.rollback()
		return SendResult(OUTCOME_FAILED, error_code="look_stopped", message=f"{type(exc).__name__}: {exc}")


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
			nothing_told=message if result.nothing_told else None,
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
		if result.created:
			# A shop that puts new products on sale by itself keeps an eye on it from here.
			from cetech_commerce_bridge.woocommerce import arrivals

			arrivals.note_arrival(change, reference)
		release_next(change)


def _save(commit):
	if commit:
		frappe.db.commit()
