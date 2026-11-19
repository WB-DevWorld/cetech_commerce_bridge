# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The store's own reference for a PIM record: read before a change goes, kept when it arrives.

A store gives each record it holds a reference of its own (a product number, a category
number). The PIM keeps these, one table for all stores: `PIM External Entity Mapping`, one line
for one record, at one store, as one kind of thing, in one language or none. This app keeps no
second table. It reads that one, and writes to it only through the PIM's own function
(`cetech_pim.publication.identity.record_external_identity`), which refuses a second reference
for the same record and the same reference for a second record.

- Before a change goes, the sender is told the reference the PIM already holds, so that it
  changes the record the store has and does not make another.
- When the store confirms a change and names its reference, that reference is kept.
- When the store's answer does not agree with what the PIM holds, nothing is overwritten. The
  change says so (Reference Problem) and waits for a person.
"""

import frappe
from cetech_pim.publication.identity import record_external_identity
from frappe import _
from frappe.utils import now_datetime

from cetech_commerce_bridge.sending import CHANGE, MANAGER_ROLES

MAPPING = "PIM External Entity Mapping"
SAVEPOINT = "bridge_keep_reference"
FIELDS = (
	"name",
	"external_instance",
	"subject_doctype",
	"subject_name",
	"store_entity_type",
	"locale",
	"external_reference",
)


def mappable_doctypes():
	"""The record types the PIM keeps a store's reference for."""
	options = frappe.get_meta(MAPPING).get_field("internal_doctype").options or ""
	return tuple(option for option in options.split("\n") if option)


def reference_of(external_instance, doctype, name, entity_type=None, locale=None):
	"""The reference the PIM holds for one record at one store, or None. Reads only."""
	filters = {"external_instance": external_instance, "internal_doctype": doctype, "internal_name": name}
	if entity_type:
		filters["external_entity_type"] = entity_type
	for language in [locale, None] if locale else [None]:
		found = frappe.db.get_value(
			MAPPING, {**filters, "locale": language or ("is", "not set")}, "external_id"
		)
		if found:
			return found
	return None


def known_reference(change):
	"""The reference the PIM holds for the record this change is about, or None.

	In the change's language first; then one kept without a language, as a store that does not
	keep records by language has it.
	"""
	if not _keeps_a_reference(change):
		return None
	filters = {
		"external_instance": change.external_instance,
		"internal_doctype": change.subject_doctype,
		"internal_name": change.subject_name,
		"external_entity_type": change.store_entity_type,
	}
	locales = [change.locale, None] if change.locale else [None]
	for locale in locales:
		found = frappe.db.get_value(
			MAPPING, {**filters, "locale": locale or ("is", "not set")}, "external_id"
		)
		if found:
			return found
	return None


def keep_reference(name):
	"""After a change was sent: keep the store's reference, or say why it was not kept.

	Never raises. A change that reached the store stays Sent whatever happens here.
	"""
	change = frappe.db.get_value(CHANGE, name, FIELDS, as_dict=True)
	if not change or not _keeps_a_reference(change):
		return
	reference = (change.external_reference or "").strip()
	if not reference:
		return
	problem = _disagreement(change, reference)
	if not problem:
		frappe.db.savepoint(SAVEPOINT)
		try:
			record_external_identity(
				change.external_instance,
				change.subject_doctype,
				change.subject_name,
				reference,
				external_entity_type=change.store_entity_type,
				locale=change.locale or None,
			)
		except Exception:
			# Someone else wrote a reference at the same moment, or this login may not write one.
			frappe.db.rollback(save_point=SAVEPOINT)
			frappe.clear_last_message()
			problem = _disagreement(change, reference)
			if not problem:
				# The cause goes to the Error Log for whoever looks after the site, not on screen.
				frappe.log_error(title="Bridge: a store's reference was not kept")
				problem = _(
					"The store's reference {0} could not be kept in the PIM. Enter it there by hand, as an "
					"External Entity Mapping for this record and this store."
				).format(reference)
	frappe.db.set_value(
		CHANGE,
		name,
		{"reference_recorded": 0 if problem else 1, "id_problem": problem or None},
		update_modified=False,
	)


def keep_more_references(name, references):
	"""After a change was sent: keep the store's numbers for the other records it made there.

	Never raises. One that cannot be kept (the PIM holds another number for the record, or the
	number belongs to another record) is left as it is, and named in Reference Problem.
	"""
	if not references:
		return
	instance = frappe.db.get_value(CHANGE, name, "external_instance")
	problems = []
	for ref in references:
		reference = str(ref.get("reference") or "").strip()
		if not reference or not ref.get("doctype") or not ref.get("name"):
			continue
		held = reference_of(instance, ref["doctype"], ref["name"], ref.get("entity_type"))
		if held == reference:
			continue
		if held:
			problems.append(
				_("{0} {1}: the store gave number {2}, the PIM holds {3}.").format(
					ref["doctype"], ref["name"], reference, held
				)
			)
			continue
		frappe.db.savepoint(SAVEPOINT)
		try:
			record_external_identity(
				instance, ref["doctype"], ref["name"], reference, external_entity_type=ref.get("entity_type")
			)
		except Exception:
			frappe.db.rollback(save_point=SAVEPOINT)
			frappe.clear_last_message()
			problems.append(
				_("{0} {1}: the store's number {2} could not be kept.").format(
					ref["doctype"], ref["name"], reference
				)
			)
	if problems:
		before = frappe.db.get_value(CHANGE, name, "id_problem")
		text = " ".join([before or "", *problems]).strip()
		frappe.db.set_value(CHANGE, name, "id_problem", text[:1000], update_modified=False)


@frappe.whitelist(methods=["POST"])
def settle_reference(name, note=None):
	"""A PIM Manager has looked into a reference that did not agree, and put it right or left it."""
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(
			_("Your login may not decide about an outgoing change. Ask a PIM Manager."),
			frappe.PermissionError,
		)
	if not frappe.db.exists(CHANGE, name):
		frappe.throw(_("This outgoing change does not exist. Load the list again."), frappe.DoesNotExistError)
	if not frappe.has_permission(CHANGE, "read", doc=name):
		frappe.throw(
			_("Your login may not open this outgoing change. Ask a PIM Manager."), frappe.PermissionError
		)
	change = frappe.db.get_value(CHANGE, name, [*FIELDS, "id_problem"], as_dict=True)
	if not change.id_problem:
		frappe.throw(
			_("This change has no reference problem, so there is nothing to settle. Load the page again."),
			frappe.ValidationError,
		)
	reference = (change.external_reference or "").strip()
	agrees = bool(reference) and known_reference(change) == reference
	frappe.db.set_value(
		CHANGE,
		name,
		{
			"id_problem": None,
			"reference_recorded": 1 if agrees else 0,
			"decided_by": user,
			"decided_on": now_datetime(),
			"decision_note": " ".join(str(note or "").split())[:500] or None,
		},
	)
	return "agrees" if agrees else "left"


def _keeps_a_reference(change):
	return bool(change.subject_doctype and change.subject_name and change.store_entity_type)


def _disagreement(change, reference):
	"""In plain words, why this reference cannot be kept as it is, or None."""
	held = frappe.db.get_value(
		MAPPING,
		{
			"external_instance": change.external_instance,
			"internal_doctype": change.subject_doctype,
			"internal_name": change.subject_name,
			"external_entity_type": change.store_entity_type,
			"locale": change.locale or ("is", "not set"),
		},
		"external_id",
	)
	if held and held != reference:
		return _(
			"The store answered with reference {0}, but the PIM holds {1} for this record at this store. "
			"Neither was changed."
		).format(reference, held)
	if held:
		return None
	other = frappe.db.get_value(
		MAPPING,
		{
			"external_instance": change.external_instance,
			"external_entity_type": change.store_entity_type,
			"external_id": reference,
			"locale": change.locale or ("is", "not set"),
		},
		["internal_doctype", "internal_name"],
		as_dict=True,
	)
	if other:
		return _(
			"The store answered with reference {0}, which the PIM already holds for another record at this "
			"store ({1}). It was not kept a second time."
		).format(reference, _record_label(other.internal_doctype, other.internal_name))
	return None


def _record_label(doctype, name):
	"""A record by the name people know it by, with its code after it."""
	title_field = frappe.get_meta(doctype).get_title_field()
	title = frappe.db.get_value(doctype, name, title_field) if title_field and title_field != "name" else None
	return f"{title} ({name})" if title and title != name else str(name)


def validate_reference_target(subject_doctype, subject_name, store_entity_type):
	"""At the door of the send list: a change that is to keep a reference must name a real record."""
	if not store_entity_type:
		return
	if not subject_doctype or not subject_name:
		frappe.throw(
			_("A change that keeps the store's reference has to say which PIM record it is about."),
			frappe.ValidationError,
		)
	allowed = mappable_doctypes()
	if subject_doctype not in allowed:
		frappe.throw(
			_("The PIM keeps a store's reference only for these record types: {0}.").format(
				", ".join(allowed)
			),
			frappe.ValidationError,
		)
	if not frappe.db.exists(subject_doctype, subject_name):
		frappe.throw(
			_("{0} {1} does not exist, so no store reference can be kept for it.").format(
				_(subject_doctype), subject_name
			),
			frappe.DoesNotExistError,
		)
