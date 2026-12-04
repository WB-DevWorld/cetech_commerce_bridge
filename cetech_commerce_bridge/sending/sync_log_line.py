# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""One line in the PIM's Sync Log when a store has confirmed a product or a choice.

When the worker has sent a change that creates or changes a product or a choice (a change whose
kind of record at the store is ``product`` or ``variation``) and the store has answered that it is
done, the PIM's Sync Log gets one line of the kind Sent to Store. It names the store, what the
store holds and its number there, and the PIM listing when the change was about one listing. It
carries the change's own fingerprints (correlation id, payload hash, idempotency key), so that the
line leads back to the change on the send list.

- Only the worker writes it, once it has marked a change Sent and saved that (committed it, outside
  the tests). Nothing is written for a change that failed, was refused, is not confirmed or is
  held, nor when a person settles a change with It arrived: then no answer of the store's was read.
- A PIM without that kind of line (0.20.1 and before) has no ``append_store_app_line``. Then
  nothing is written, and sending works as before.
- Never raises. A change the store confirmed stays Sent whatever happens here; a line that could
  not be written goes to the Error Log. A deadlock in the PIM's insert makes MariaDB throw the whole
  transaction away, savepoint and all; the Sent record was saved before, so only the line is lost,
  and the undo that then finds no savepoint is let go (the review of 0.13.1).
"""

import frappe
from cetech_pim.publication import sync_log as pim_sync_log

from cetech_commerce_bridge.sending import CHANGE, SENT

# The kinds of record at the store a line is written for: a product, and a choice of one.
ENTITY_TYPES = ("product", "variation")
LISTING = "PIM Listing"
SAVEPOINT = "bridge_sync_log_line"
# The PIM's Sync Log keeps these fingerprints in boxes of 64 characters.
FINGERPRINT_LENGTH = 64
FIELDS = (
	"name",
	"status",
	"external_instance",
	"store_entity_type",
	"external_reference",
	"subject_doctype",
	"subject_name",
	"payload",
	"correlation_id",
	"payload_hash",
	"idempotency_key",
)


def pim_writer():
	"""The PIM's writer for the store app's line, or None when the installed PIM has none."""
	return getattr(pim_sync_log, "append_store_app_line", None)


def write_sent_line(name):
	"""After the worker marked a change Sent: one Sync Log line, when it is a product or a choice.

	Returns the name of the line written, or None. Never raises.
	"""
	writer = pim_writer()
	if writer is None:
		return None
	try:
		frappe.db.savepoint(SAVEPOINT)
		values = line_values(name)
		if not values:
			return None
		return writer(**values).name
	except Exception:
		# The PIM refused the line, the site has not taken the PIM's new kind of line yet, or the
		# database gave up on the transaction.
		_let_go()
		return None


def _let_go():
	"""Undo what the line wrote and note it in the Error Log. Never raises."""
	try:
		frappe.db.rollback(save_point=SAVEPOINT)
	except Exception:
		# The database already threw the transaction away, and the savepoint with it ("SAVEPOINT
		# does not exist"). Nothing of the line is left to undo.
		pass
	try:
		frappe.clear_last_message()
		# After the rollback: the Error Log's row is written in the current transaction.
		frappe.log_error(title="Bridge: the PIM's Sync Log line was not written")
	except Exception:
		pass


def line_values(name):
	"""What the line says about a change the store confirmed, or None when it gets no line."""
	change = frappe.db.get_value(CHANGE, name, FIELDS, as_dict=True)
	if not change or change.status != SENT or change.store_entity_type not in ENTITY_TYPES:
		return None
	number = (change.external_reference or "").strip()
	if not number:
		return None
	listing = _listing_of(change)
	return {
		"external_instance": change.external_instance,
		"external_entity_type": change.store_entity_type,
		"external_id": number,
		"listing": listing,
		"sales_surface": frappe.db.get_value(LISTING, listing, "sales_surface") if listing else None,
		"correlation_id": _fingerprint(change.correlation_id),
		"payload_hash": _fingerprint(change.payload_hash),
		"idempotency_key": _fingerprint(change.idempotency_key),
	}


def _listing_of(change):
	"""The PIM listing the change is about, when it is about one listing.

	The change's own record when that is a listing; otherwise the listing its payload names
	(``listing``), as Send to the store gives it for a simple product and for each choice. The main
	product of a product with choices is about several listings, and names none.
	"""
	if change.subject_doctype == LISTING:
		found = change.subject_name
	else:
		payload = frappe.parse_json(change.payload or "{}")
		found = payload.get("listing") if isinstance(payload, dict) else None
	if isinstance(found, str) and found and frappe.db.exists(LISTING, found):
		return found
	return None


def _fingerprint(value):
	value = (value or "").strip()
	return value if value and len(value) <= FINGERPRINT_LENGTH else None
