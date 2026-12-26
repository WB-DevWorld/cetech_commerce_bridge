# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Put a change on the send list, and what a PIM Manager may do with one.

Putting a change on the list sends nothing. It is safe to ask twice: the same change for the
same store is listed once. A newer change to the same thing takes the place of older ones that
have not gone out, and an older change that turns up late never goes out after a newer one.
"""

import hashlib
import re
import uuid

import frappe
from cetech_pim.api import assert_no_secrets, canonical_json, payload_hash
from frappe import _
from frappe.utils import cint, flt, now_datetime

from cetech_commerce_bridge import delivery_setup
from cetech_commerce_bridge.sending import (
	CANCELLED,
	CHANGE,
	DEFAULT_MAX_ATTEMPTS,
	DUE_STATUSES,
	HELD_EARLIER_CHANGE,
	HELD_FOR_DELIVERY,
	HELD_NO_SENDER,
	HELD_STORE_NOT_LIVE,
	HELD_STORE_OFF,
	HELD_WAITS_FOR,
	MANAGER_ROLES,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	REPLACEABLE_STATUSES,
	REPLACED,
	SENDING,
	SENT,
	STOCK_OPERATION,
	STOP_OPERATION,
	TURN_REST,
	TURN_SOLD_OUT,
	TURN_STOCK,
	TURN_STOP,
	UNFINISHED_STATUSES,
	WAITING,
	WILL_RETRY,
	WITHDRAWN_STATUSES,
	senders,
	store_ids,
)

OPERATION_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
ENTITY_TYPE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
INSTANCE = "PIM External Instance"
SYSTEM = "PIM External System"
# How many ticked changes may be sent again in one go (the list page says the same number).
MOST_AT_ONCE = 500
# What says which thing at the store a change is about, and which PIM record.
SUBJECT_FIELDS = (
	"name",
	"external_instance",
	"operation",
	"business_key",
	"subject_doctype",
	"subject_name",
	"store_entity_type",
	"locale",
)


def enqueue_change(
	*,
	external_instance,
	operation,
	business_key,
	payload,
	title=None,
	revision=0,
	replaces_older=True,
	idempotency_key=None,
	subject_doctype=None,
	subject_name=None,
	store_entity_type=None,
	locale=None,
	correlation_id=None,
	max_attempts=None,
	takes_off_sale=False,
):
	"""List one change for one store. Returns ``{"name", "status", "created"}``.

	- ``operation``: the kind of change, dotted and lower-case, such as ``catalogue.product.save``.
	- ``business_key``: the one thing at the store the change is about. Changes with the same
	  store, operation and business key go out in order.
	- ``payload``: what to send, as a dict. It may not carry a credential.
	- ``revision``: a higher number is newer. Leave at 0 when the caller has none; the later
	  request then counts as the newer.
	- ``replaces_older``: true for a change that says how the thing should now be (a product's
	  content, a stock figure). False for a change that must each arrive (a status message).
	- ``store_entity_type``, with ``subject_doctype`` and ``subject_name``: give these when the
	  store's reference for that PIM record is to be kept once the change has arrived, and handed
	  to the sender before it goes. The kind of record as the store has it: product, variation,
	  category, media. ``locale`` when the store keeps that record once for each language.
	- ``takes_off_sale``: true when the change takes a product off sale, in whole or in part. It then
	  goes before everything else at its store, stock figures included.
	"""
	operation = (operation or "").strip()
	business_key = (business_key or "").strip()
	if not frappe.db.exists(INSTANCE, external_instance):
		frappe.throw(_("Store {0} does not exist.").format(external_instance), frappe.DoesNotExistError)
	if not OPERATION_PATTERN.match(operation) or len(operation) > 80:
		frappe.throw(
			_(
				"The kind of change is not written as the send list expects: lower-case words joined by dots, "
				"such as catalogue.product.save."
			),
			frappe.ValidationError,
		)
	if not business_key or len(business_key) > 140:
		frappe.throw(
			_("A change has to say which one thing at the store it is about, in 140 characters at most."),
			frappe.ValidationError,
		)
	if not isinstance(payload, dict):
		frappe.throw(_("The content of a change has to be a set of named values."), frappe.ValidationError)
	assert_no_secrets(payload)
	store_entity_type = (store_entity_type or "").strip() or None
	if store_entity_type and not ENTITY_TYPE_PATTERN.match(store_entity_type):
		frappe.throw(
			_(
				"The kind of record at the store is not written as the send list expects: one lower-case word, "
				"such as product, variation, category or media."
			),
			frappe.ValidationError,
		)
	store_ids.validate_reference_target(subject_doctype, subject_name, store_entity_type)
	revision = cint(revision)
	if revision < 0:
		frappe.throw(_("A revision cannot be below zero."), frappe.ValidationError)

	text = canonical_json(payload)
	digest = payload_hash(text)
	key = idempotency_key or _default_key(external_instance, operation, business_key, revision, digest)
	existing = _by_key(key)
	if existing:
		return {"name": existing.name, "status": existing.status, "created": False}

	scope = {"external_instance": external_instance, "operation": operation, "business_key": business_key}
	replaces_older = 1 if replaces_older else 0
	status, note = WAITING, None
	if replaces_older:
		newer = _newest_standing_revision(scope)
		if newer is not None and newer > revision:
			status = REPLACED
			note = _("A newer change to the same thing (revision {0}) was already on the list.").format(newer)

	turn = turn_of(operation, payload, takes_off_sale)
	doc = frappe.get_doc(
		{
			"doctype": CHANGE,
			"title": (title or business_key)[:140],
			"status": status,
			"external_instance": external_instance,
			"operation": operation,
			"business_key": business_key,
			"revision": revision,
			"replaces_older": replaces_older,
			"turn": turn,
			"subject_doctype": subject_doctype,
			"subject_name": subject_name,
			"store_entity_type": store_entity_type,
			"locale": locale or None,
			"max_attempts": cint(max_attempts) or DEFAULT_MAX_ATTEMPTS,
			"idempotency_key": key,
			"payload_hash": digest,
			"payload": text,
			"correlation_id": correlation_id or uuid.uuid4().hex,
			"decision_note": note,
		}
	)
	doc.flags.from_send_list = True
	try:
		doc.insert(ignore_permissions=True)
	except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
		# Two requests for the same change at the same moment: the other one listed it.
		existing = _by_key(key)
		if existing:
			return {"name": existing.name, "status": existing.status, "created": False}
		raise

	if status == WAITING:
		if replaces_older:
			_replace_older(doc.name, scope, revision, turn)
		held = held_reason(doc.name)
		if held:
			frappe.db.set_value(CHANGE, doc.name, "held_for", held, update_modified=False)
	return {"name": doc.name, "status": status, "created": True}


def turn_of(operation, payload, takes_off_sale=False):
	"""Which changes of a store go before others: see the TURN values of this package."""
	if takes_off_sale or operation == STOP_OPERATION:
		return TURN_STOP
	if operation != STOCK_OPERATION:
		return TURN_REST
	# WooCommerce's word for the figure, then Medusa's.
	figure = payload.get("stock_quantity", payload.get("stocked_quantity"))
	return TURN_SOLD_OUT if figure is not None and flt(figure) <= 0 else TURN_STOCK


def held_reason(name):
	"""Why this change may not go out now, in the words of the Held Because box, or None."""
	change = frappe.db.get_value(CHANGE, name, ["creation", *SUBJECT_FIELDS], as_dict=True)
	if not change:
		return None
	held = store_held_reason(change.external_instance)
	if held:
		return held
	if _earlier_unfinished(name, change):
		return HELD_EARLIER_CHANGE
	waits = waits_for(name)
	if waits and not store_ids.reference_of(change.external_instance, **waits):
		return HELD_WAITS_FOR
	# A product the store does not have yet, at a store that holds new products until a person has
	# checked its delivery set-up. Never anything else, and nothing at all while that box is unticked.
	return delivery_setup.held_reason(change)


def waits_for(name):
	"""The record whose store reference this change needs first, or None.

	A change names it in its payload as ``waits_for``: ``{"doctype", "name", "entity_type"}``.
	A variation, for one, needs its main product to be at the store.
	"""
	return _waits_in(frappe.db.get_value(CHANGE, name, "payload"))


def _waits_in(payload):
	payload = frappe.parse_json(payload or "{}") or {}
	waits = payload.get("waits_for") if isinstance(payload, dict) else None
	if not isinstance(waits, dict) or not waits.get("doctype") or not waits.get("name"):
		return None
	return {"doctype": waits["doctype"], "name": waits["name"], "entity_type": waits.get("entity_type")}


def still_held(external_instance, names):
	"""Which of these held changes of one open store still wait for what they waited for.

	The same answer as `held_reason`, for a whole page at once: thousands of changes may wait, and
	each round looks at every one of them."""
	if not names:
		return set()
	held = set(
		frappe.db.sql(
			f"""
			select change_.name
			from `tab{CHANGE}` change_
			where change_.name in %(names)s and change_.held_for = %(held)s and exists (
				select 1 from `tab{CHANGE}` earlier
				where earlier.external_instance = change_.external_instance
					and earlier.operation = change_.operation
					and earlier.business_key = change_.business_key
					and earlier.name != change_.name
					and earlier.status in %(unfinished)s
					and (earlier.creation < change_.creation
						or (earlier.creation = change_.creation and earlier.name < change_.name))
			)
			""",
			{"names": names, "held": HELD_EARLIER_CHANGE, "unfinished": UNFINISHED_STATUSES},
			pluck=True,
		)
	)
	at_store = {}
	for row in frappe.get_all(
		CHANGE, filters={"name": ("in", names), "held_for": HELD_WAITS_FOR}, fields=["name", "payload"]
	):
		waits = _waits_in(row.payload)
		if not waits:
			continue
		record = tuple(waits.values())
		if record not in at_store:
			at_store[record] = store_ids.reference_of(external_instance, **waits)
		if not at_store[record]:
			held.add(row.name)
	known = {}
	for row in frappe.get_all(
		CHANGE,
		filters={"name": ("in", names), "held_for": ("in", HELD_FOR_DELIVERY)},
		fields=["held_for", *SUBJECT_FIELDS],
	):
		# Still held for the same reason. Another reason, or none, is written down by the worker.
		if delivery_setup.held_reason(row, known) == row.held_for:
			held.add(row.name)
	return held


def store_held_reason(external_instance):
	"""Why nothing may go to this store now, or None. The same for every change of the store."""
	instance = frappe.db.get_value(
		INSTANCE, external_instance, ["enabled", "outbound_mode", "external_system"], as_dict=True
	)
	if not instance or not cint(instance.enabled):
		return HELD_STORE_OFF
	if not cint(frappe.db.get_value(SYSTEM, instance.external_system, "enabled")):
		return HELD_STORE_OFF
	if instance.outbound_mode != "Live":
		return HELD_STORE_NOT_LIVE
	code = system_code_of(external_instance)
	if code not in senders.registered_senders():
		return HELD_NO_SENDER
	return senders.sender_held_reason(code, external_instance)


def system_code_of(external_instance):
	"""The kind of store an instance is: the System Code of its PIM External System."""
	system = frappe.db.get_value(INSTANCE, external_instance, "external_system")
	return frappe.db.get_value(SYSTEM, system, "system_code") if system else None


# What a PIM Manager may do
# -------------------------


@frappe.whitelist(methods=["POST"])
def try_again(name, note=None):
	"""Give a change that stopped another round of attempts, starting now."""
	change = _for_decision(name, (NEEDS_ATTENTION, WILL_RETRY))
	_decide(
		name,
		note,
		status=WAITING,
		next_attempt_after=None,
		max_attempts=cint(change.attempts) + DEFAULT_MAX_ATTEMPTS,
	)
	_refresh_held(name)
	return WAITING


@frappe.whitelist(methods=["POST"])
def try_again_many(names, note=None):
	"""Try again now for many ticked changes at once, with one note. Returns counts.

	Only a change that stopped or waits for its next attempt is sent again. Any other is left as
	it is and counted: above all one Not Confirmed, which the store may already have.
	"""
	if isinstance(names, str):
		names = frappe.parse_json(names) if names.strip().startswith("[") else [names]
	names = list(dict.fromkeys(str(name) for name in names or [] if name))
	if not names:
		frappe.throw(_("Tick the changes first."), frappe.ValidationError)
	if len(names) > MOST_AT_ONCE:
		frappe.throw(
			_("At most {0} changes can be sent again at once. Tick fewer.").format(MOST_AT_ONCE),
			frappe.ValidationError,
		)
	_check_may_decide()
	counts = {"again": 0, "skipped": 0}
	# Oldest first, so that changes to the same thing keep their order.
	found = frappe.get_all(
		CHANGE,
		filters={"name": ("in", names)},
		fields=["name", "status"],
		order_by="creation asc, name asc",
		limit=0,
	)
	for row in found:
		if row.status not in (NEEDS_ATTENTION, WILL_RETRY):
			continue
		try_again(row.name, note)
		counts["again"] += 1
	counts["skipped"] = len(names) - counts["again"]
	return counts


@frappe.whitelist(methods=["POST"])
def cancel_change(name, note=None):
	"""Stop a change that has not gone out. It stays on the list as Cancelled."""
	change = _for_decision(name, (WAITING, WILL_RETRY, NEEDS_ATTENTION))
	_decide(name, note, status=CANCELLED, next_attempt_after=None, held_for="")
	release_next(change)
	return CANCELLED


@frappe.whitelist(methods=["POST"])
def confirm_arrival(name, arrived, note=None, external_reference=None):
	"""Settle a change nobody is sure about, after a person has looked at the store.

	``arrived`` true: the store has it, so it is Sent. False: the store does not have it, so it
	waits to be sent again.
	"""
	change = _for_decision(name, (NOT_CONFIRMED,))
	if cint(arrived):
		_decide(
			name,
			note,
			status=SENT,
			sent_on=now_datetime(),
			external_reference=(external_reference or change.external_reference or "")[:140] or None,
			held_for="",
		)
		store_ids.keep_reference(name)
		release_next(change)
		return SENT
	_decide(
		name,
		note,
		status=WAITING,
		next_attempt_after=None,
		max_attempts=cint(change.attempts) + DEFAULT_MAX_ATTEMPTS,
	)
	_refresh_held(name)
	return WAITING


# Inside
# ------


def _default_key(external_instance, operation, business_key, revision, digest):
	raw = "|".join((external_instance, operation, business_key, str(revision), digest))
	return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _by_key(key):
	return frappe.db.get_value(CHANGE, {"idempotency_key": key}, ["name", "status"], as_dict=True)


def _newest_standing_revision(scope):
	"""The highest revision among changes to the same thing that were not withdrawn."""
	rows = frappe.get_all(
		CHANGE,
		filters={**scope, "replaces_older": 1, "status": ("not in", WITHDRAWN_STATUSES)},
		fields=["revision"],
		order_by="revision desc",
		limit=1,
	)
	return cint(rows[0].revision) if rows else None


def _replace_older(name, scope, revision, turn=TURN_REST):
	"""Older changes to the same thing that have not gone out give way to this one.

	A stop or a stock figure takes over the place of a waiting one it replaces, and the earlier of
	the two turns: a figure that keeps changing would otherwise go to the back each time."""
	older = frappe.get_all(
		CHANGE,
		filters={
			**scope,
			"replaces_older": 1,
			"status": ("in", REPLACEABLE_STATUSES),
			"revision": ("<=", revision),
			"name": ("!=", name),
		},
		fields=["name", "status", "turn", "waiting_since", "creation"],
	)
	for other in older:
		frappe.db.set_value(
			CHANGE,
			other.name,
			{
				"status": REPLACED,
				"held_for": "",
				"next_attempt_after": None,
				"decision_note": _("Replaced by a newer change to the same thing (reference {0}).").format(
					name
				),
			},
		)
	in_line = [other for other in older if other.status in DUE_STATUSES]
	if turn == TURN_REST or not in_line:
		return
	frappe.db.set_value(
		CHANGE,
		name,
		{
			"turn": min([turn, *(cint(other.turn) for other in in_line)]),
			"waiting_since": min(other.waiting_since or other.creation for other in in_line),
		},
		update_modified=False,
	)


def release_next(change):
	"""One change is finished: later ones to the same thing wait for it no more. They get their place
	in line back at once, and need not wait behind everything that can go."""
	frappe.db.sql(
		f"""
		update `tab{CHANGE}` set held_for = ''
		where external_instance = %(external_instance)s and operation = %(operation)s
			and business_key = %(business_key)s and status in %(due)s and held_for = %(held)s
		""",
		{
			"external_instance": change.external_instance,
			"operation": change.operation,
			"business_key": change.business_key,
			"due": DUE_STATUSES,
			"held": HELD_EARLIER_CHANGE,
		},
	)


def _earlier_unfinished(name, change):
	"""True when an earlier change to the same thing has not reached its end."""
	return bool(
		frappe.db.sql(
			f"""
			select 1
			from `tab{CHANGE}`
			where external_instance = %(external_instance)s
				and operation = %(operation)s
				and business_key = %(business_key)s
				and name != %(name)s
				and status in %(unfinished)s
				and (creation < %(creation)s or (creation = %(creation)s and name < %(name)s))
			limit 1
			""",
			{
				"external_instance": change.external_instance,
				"operation": change.operation,
				"business_key": change.business_key,
				"name": name,
				"creation": change.creation,
				"unfinished": UNFINISHED_STATUSES,
			},
		)
	)


def _refresh_held(name):
	frappe.db.set_value(CHANGE, name, "held_for", held_reason(name) or "", update_modified=False)


def _check_may_decide():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(
			_("Your login may not decide about an outgoing change. Ask a PIM Manager."),
			frappe.PermissionError,
		)


def _for_decision(name, allowed_statuses):
	"""The change, after checking the person may decide and the change is at a stage for it."""
	_check_may_decide()
	if not frappe.db.exists(CHANGE, name):
		frappe.throw(_("This outgoing change does not exist. Load the list again."), frappe.DoesNotExistError)
	if not frappe.has_permission(CHANGE, "read", doc=name):
		frappe.throw(
			_("Your login may not open this outgoing change. Ask a PIM Manager."), frappe.PermissionError
		)
	change = frappe.db.get_value(
		CHANGE,
		name,
		[
			"name",
			"status",
			"attempts",
			"external_reference",
			"external_instance",
			"operation",
			"business_key",
		],
		as_dict=True,
		for_update=True,
	)
	if change.status == SENDING:
		frappe.throw(
			_("This change is being sent at this moment. Load the page again in a minute."),
			frappe.ValidationError,
		)
	if change.status not in allowed_statuses:
		frappe.throw(
			_("This change is {0}, so that step does not apply to it. Load the page again.").format(
				_(change.status)
			),
			frappe.ValidationError,
		)
	return change


def _decide(name, note, **values):
	values.update(
		{
			"decided_by": frappe.session.user,
			"decided_on": now_datetime(),
			"decision_note": " ".join(str(note or "").split())[:500] or None,
			"claim_token": None,
		}
	)
	frappe.db.set_value(CHANGE, name, values)
