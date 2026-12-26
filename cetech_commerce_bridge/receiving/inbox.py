# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Put a message from a store on the incoming list, and what a PIM Manager may do with one.

Putting a message on the list acts on nothing. The same message twice is kept once: a repeat
only counts up how often it came.
"""

import hashlib
import re
import uuid

import frappe
from cetech_pim.api import FORBIDDEN_SECRET_KEYS, canonical_json, payload_hash
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime

from cetech_commerce_bridge.receiving import (
	DEFAULT_MAX_ATTEMPTS,
	HELD_EARLIER_MESSAGE,
	HELD_NO_HANDLER,
	HELD_STORE_OFF,
	HOW_FETCHED,
	HOW_PUSHED,
	IN_HAND,
	MANAGER_ROLES,
	MAX_PAYLOAD_BYTES,
	MESSAGE,
	NEEDS_ATTENTION,
	RECEIVED,
	SET_ASIDE,
	UNFINISHED_STATUSES,
	WILL_RETRY,
	handlers,
)

TOPIC_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
INSTANCE = "PIM External Instance"
SYSTEM = "PIM External System"
NOT_KEPT = "(not kept)"


def record_message(
	*,
	external_instance,
	topic,
	payload,
	event_id=None,
	business_key=None,
	occurred_on=None,
	how=HOW_FETCHED,
	genuine=False,
	correlation_id=None,
	max_attempts=None,
):
	"""Keep one message from one store. Returns ``{"name", "status", "created"}``.

	- ``topic``: the kind of message, dotted and lower-case, such as ``order.created``.
	- ``event_id``: the store's own number for this message. The same number from the same
	  store is the same message. Without one, the same content about the same thing is.
	- ``business_key``: the one thing the message is about, such as ``order:1042``. Messages
	  about the same thing are dealt with in the order they happened.
	- ``occurred_on``: when the store says it happened.
	- ``genuine``: true when a receiver checked the store's signature.
	"""
	topic = (topic or "").strip()
	event_id = (str(event_id).strip() if event_id is not None else "")[:140] or None
	business_key = (business_key or "").strip()[:140] or None
	if not frappe.db.exists(INSTANCE, external_instance):
		frappe.throw(_("Store {0} does not exist.").format(external_instance), frappe.DoesNotExistError)
	if not TOPIC_PATTERN.match(topic) or len(topic) > 80:
		frappe.throw(
			_(
				"The kind of message is not written as the incoming list expects: lower-case words joined by "
				"dots, such as order.created."
			),
			frappe.ValidationError,
		)
	if not isinstance(payload, dict):
		frappe.throw(_("The content of a message has to be a set of named values."), frappe.ValidationError)
	if how not in (HOW_PUSHED, HOW_FETCHED):
		frappe.throw(_("Unknown way for a message to arrive: {0}.").format(how), frappe.ValidationError)

	clean = without_secrets(payload)
	text = canonical_json(clean)
	if len(text.encode("utf-8")) > MAX_PAYLOAD_BYTES:
		frappe.throw(
			_("This message is larger than the incoming list keeps ({0} KB at most).").format(
				MAX_PAYLOAD_BYTES // 1024
			),
			frappe.ValidationError,
		)
	digest = payload_hash(text)
	key = repeat_guard(external_instance, topic, event_id, business_key, digest)
	existing = _by_key(key)
	if existing:
		_count_repeat(existing.name)
		return {"name": existing.name, "status": existing.status, "created": False}

	now = now_datetime()
	doc = frappe.get_doc(
		{
			"doctype": MESSAGE,
			"title": _title(topic, business_key, event_id),
			"status": RECEIVED,
			"external_instance": external_instance,
			"topic": topic,
			"business_key": business_key,
			"event_id": event_id,
			"occurred_on": get_datetime(occurred_on) if occurred_on else None,
			"received_on": now,
			"last_received_on": now,
			"times_received": 1,
			"how": how,
			"genuine": 1 if genuine else 0,
			"max_attempts": cint(max_attempts) or DEFAULT_MAX_ATTEMPTS,
			"idempotency_key": key,
			"payload_hash": digest,
			"payload": text,
			"correlation_id": correlation_id or uuid.uuid4().hex,
		}
	)
	doc.flags.from_incoming_list = True
	try:
		doc.insert(ignore_permissions=True)
	except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
		# The same message at the same moment, twice: the other one kept it.
		existing = _by_key(key)
		if existing:
			_count_repeat(existing.name)
			return {"name": existing.name, "status": existing.status, "created": False}
		raise
	held = held_reason(doc.name)
	if held:
		frappe.db.set_value(MESSAGE, doc.name, "held_for", held, update_modified=False)
	return {"name": doc.name, "status": RECEIVED, "created": True}


def repeat_guard(external_instance, topic, event_id, business_key, digest):
	"""What makes two messages the same message."""
	if event_id:
		raw = "|".join(("event", external_instance, topic, event_id))
	else:
		raw = "|".join(("content", external_instance, topic, business_key or "", digest))
	return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def without_secrets(value):
	"""The content with the value of every key-or-password-shaped field replaced."""
	if isinstance(value, dict):
		return {
			key: NOT_KEPT if str(key).lower() in FORBIDDEN_SECRET_KEYS else without_secrets(child)
			for key, child in value.items()
		}
	if isinstance(value, list):
		return [without_secrets(child) for child in value]
	return value


def held_reason(name):
	"""Why this message may not be dealt with now, in the words of the Held Because box, or None."""
	message = frappe.db.get_value(
		MESSAGE,
		name,
		["external_instance", "topic", "business_key", "occurred_on", "creation"],
		as_dict=True,
	)
	if not message:
		return None
	if not store_is_on(message.external_instance):
		return HELD_STORE_OFF
	if message.topic not in handlers.registered_handlers():
		return HELD_NO_HANDLER
	if message.business_key and _earlier_unfinished(name, message):
		return HELD_EARLIER_MESSAGE
	return None


def store_is_on(external_instance):
	instance = frappe.db.get_value(INSTANCE, external_instance, ["enabled", "external_system"], as_dict=True)
	if not instance or not cint(instance.enabled):
		return False
	return bool(cint(frappe.db.get_value(SYSTEM, instance.external_system, "enabled")))


# What a PIM Manager may do
# -------------------------


@frappe.whitelist(methods=["POST"])
def try_again(name, note=None):
	"""Give a message that stopped another round of attempts, starting now."""
	message = _for_decision(name, (NEEDS_ATTENTION, WILL_RETRY))
	_decide(
		name,
		note,
		status=RECEIVED,
		next_attempt_after=None,
		max_attempts=cint(message.attempts) + DEFAULT_MAX_ATTEMPTS,
	)
	_refresh_held(name)
	return RECEIVED


@frappe.whitelist(methods=["POST"])
def set_aside(name, note):
	"""Leave a message alone for good, with the reason. It stays on the list as Set Aside."""
	if not " ".join(str(note or "").split()):
		frappe.throw(
			_("Say in the note why this message is set aside, so that the next person knows."),
			frappe.ValidationError,
		)
	_for_decision(name, (RECEIVED, WILL_RETRY, NEEDS_ATTENTION))
	_decide(name, note, status=SET_ASIDE, next_attempt_after=None, held_for="")
	return SET_ASIDE


# Inside
# ------


def _title(topic, business_key, event_id):
	about = business_key or (f"#{event_id}" if event_id else "")
	return f"{topic} {about}".strip()[:140]


def hold_the_same(*, external_instance, topic, payload, event_id=None, business_key=None):
	"""Wait until nobody else is at this same message, and keep it for this transaction.

	It has to be the first thing a transaction reads, so that what it reads next is not older."""
	digest = payload_hash(canonical_json(without_secrets(payload)))
	_by_key(repeat_guard(external_instance, topic, event_id, business_key, digest), for_update=True)


def _by_key(key, for_update=False):
	return frappe.db.get_value(
		MESSAGE, {"idempotency_key": key}, ["name", "status"], as_dict=True, for_update=for_update
	)


def _count_repeat(name):
	frappe.db.sql(
		f"""
		update `tab{MESSAGE}`
		set times_received = times_received + 1, last_received_on = %(now)s
		where name = %(name)s
		""",
		{"now": now_datetime(), "name": name},
	)


def _earlier_unfinished(name, message):
	"""True when an earlier message about the same thing at the same store is not finished.

	Earlier means: happened earlier by the store's clock when both say when; otherwise kept earlier.
	"""
	return bool(
		frappe.db.sql(
			f"""
			select 1
			from `tab{MESSAGE}`
			where external_instance = %(external_instance)s
				and business_key = %(business_key)s
				and name != %(name)s
				and status in %(unfinished)s
				and (
					(%(occurred_on)s is not null and occurred_on is not null and occurred_on < %(occurred_on)s)
					or (
						(%(occurred_on)s is null or occurred_on is null or occurred_on = %(occurred_on)s)
						and (creation < %(creation)s or (creation = %(creation)s and name < %(name)s))
					)
				)
			limit 1
			""",
			{
				"external_instance": message.external_instance,
				"business_key": message.business_key,
				"name": name,
				"occurred_on": message.occurred_on,
				"creation": message.creation,
				"unfinished": UNFINISHED_STATUSES,
			},
		)
	)


def _refresh_held(name):
	frappe.db.set_value(MESSAGE, name, "held_for", held_reason(name) or "", update_modified=False)


def _for_decision(name, allowed_statuses):
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(
			_("Your login may not decide about an incoming message. Ask a PIM Manager."),
			frappe.PermissionError,
		)
	if not frappe.db.exists(MESSAGE, name):
		frappe.throw(
			_("This incoming message does not exist. Load the list again."), frappe.DoesNotExistError
		)
	if not frappe.has_permission(MESSAGE, "read", doc=name):
		frappe.throw(
			_("Your login may not open this incoming message. Ask a PIM Manager."), frappe.PermissionError
		)
	message = frappe.db.get_value(
		MESSAGE, name, ["name", "status", "attempts"], as_dict=True, for_update=True
	)
	if message.status == IN_HAND:
		frappe.throw(
			_("This message is being dealt with at this moment. Load the page again in a minute."),
			frappe.ValidationError,
		)
	if message.status not in allowed_statuses:
		frappe.throw(
			_("This message is {0}, so that step does not apply to it. Load the page again.").format(
				_(message.status)
			),
			frappe.ValidationError,
		)
	return message


def _decide(name, note, **values):
	values.update(
		{
			"decided_by": frappe.session.user,
			"decided_on": now_datetime(),
			"decision_note": " ".join(str(note or "").split())[:500] or None,
			"claim_token": None,
		}
	)
	frappe.db.set_value(MESSAGE, name, values)
