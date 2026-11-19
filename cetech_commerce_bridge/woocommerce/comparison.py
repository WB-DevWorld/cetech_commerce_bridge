# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The regular comparison of a store with what the store app and the PIM hold. Reads only.

Once a day, for each store whose connection works and has Compare Every Day ticked:

1. read what the store changed since the last reading (a "Changes Only" import run), which
   updates the holding list;
2. list for a person what differs (`Bridge Difference`):
   - New at the Store: a product the holding list did not have;
   - Changed at the Store after It Was Matched: a product a person matched or took in, which the
     store has changed since;
   - Product Count Differs: the store says it has more or fewer products than the holding list;
   - Store Number Points at Nothing: a store number the PIM keeps that the store no longer has;
   - Gone from the Store: a product in the holding list the store no longer has. Found by asking
     the store for the numbers of all its products, nothing else; only a complete answer is used.

A difference found again stays one line; one not found again by the next comparison becomes No
Longer True. Nothing is changed at the store or in the PIM.
"""

import hashlib

import frappe
from frappe import _
from frappe.utils import now_datetime

from cetech_commerce_bridge.sending import MANAGER_ROLES
from cetech_commerce_bridge.woocommerce.catalogue_import import PRODUCT, RUN, run_import
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
)

DIFFERENCE = "Bridge Difference"
MAPPING = "PIM External Entity Mapping"
NEW = "New at the Store"
CHANGED = "Changed at the Store after It Was Matched"
COUNT = "Product Count Differs"
NOTHING = "Store Number Points at Nothing"
GONE = "Gone from the Store"
SWEEP_PAGE = 100
# Kinds worked out afresh every time: one not found again is No Longer True.
RECOMPUTED = (COUNT, NOTHING)
DECIDED_INTAKE = ("Matched by a Person", "Taken In as New")


# Starting it
# -----------


def compare_due_stores():
	"""Scheduler, daily: start the comparison of every store that asks for it."""
	for store in frappe.get_all(
		CONNECTION, filters={"compare_daily": 1, "last_test_result": "Works"}, pluck="external_instance"
	):
		start_comparison(store)


@frappe.whitelist(methods=["POST"])
def compare_now(store):
	"""Start the comparison of one store now. Returns the run's name."""
	_check_manager()
	run = start_comparison(store)
	if not run:
		frappe.throw(
			_(
				"This store has no finished reading yet to compare with, or one is under way. Bring its products in first, or wait for the reading to finish."
			),
			frappe.ValidationError,
		)
	return run


def start_comparison(store):
	"""Make a Changes Only run and start it in the background. None when there is nothing to compare with."""
	if frappe.db.exists(RUN, {"external_instance": store, "status": ("in", ("Waiting", "Running"))}):
		return None
	since = frappe.db.get_value(
		RUN, {"external_instance": store, "status": "Finished"}, "started_on", order_by="started_on desc"
	)
	if not since:
		return None
	run = frappe.get_doc(
		{
			"doctype": RUN,
			"external_instance": store,
			"status": "Waiting",
			"scope": "Changes Only",
			"changes_since": since,
			"started_by": frappe.session.user,
			"started_on": now_datetime(),
		}
	)
	run.flags.from_import = True
	run.insert(ignore_permissions=True)
	frappe.enqueue(
		"cetech_commerce_bridge.woocommerce.comparison.run_comparison",
		queue="long",
		timeout=2 * 3600,
		job_id=f"bridge_compare::{run.name}",
		enqueue_after_commit=True,
		run=run.name,
	)
	return run.name


def run_comparison(run, client=None, commit=True):
	"""Read the changes, then list the differences. Returns how many of each kind were found."""
	store = frappe.db.get_value(RUN, run, "external_instance")
	client = client or ReadOnlyClient(store)
	if run_import(run, client=client, commit=commit) != "Finished":
		return None
	found = find_differences(store, run, client)
	frappe.db.set_value(CONNECTION, store, "last_compared_on", now_datetime(), update_modified=False)
	if commit:
		frappe.db.commit()
	return found


# Finding differences
# -------------------


def find_differences(store, run, client=None):
	"""List what differs after a reading. Returns how many of each kind were found."""
	started = frappe.db.get_value(RUN, run, "started_on")
	found = {NEW: 0, CHANGED: 0, COUNT: 0, NOTHING: 0, GONE: 0}
	seen_now = set()

	for row in frappe.get_all(
		PRODUCT,
		filters={"external_instance": store, "changed_in_run": run, "kind": ("!=", "Variation")},
		fields=["name", "title", "first_seen_on", "intake_state", "matched_doctype", "matched_record"],
	):
		if row.first_seen_on and row.first_seen_on >= started:
			_record(
				store,
				NEW,
				row.name,
				run,
				row.title,
				_("New at the store: {0}.").format(row.title),
				seen_now,
				row,
			)
			found[NEW] += 1
		elif row.intake_state in DECIDED_INTAKE:
			_record(
				store,
				CHANGED,
				f"{row.name}|{run}",
				run,
				row.title,
				_(
					"The store changed {0} after it was matched to {1}. Look whether the PIM needs the change too."
				).format(row.title, row.matched_record or _("its PIM product")),
				seen_now,
				row,
			)
			found[CHANGED] += 1

	if client:
		try:
			at_store = client.get("products", {"per_page": 1, "status": "any"}).total
		except (StoreUnreachable, StoreRefused):
			at_store = None
		kept = frappe.db.count(
			PRODUCT, {"external_instance": store, "kind": ("!=", "Variation"), "gone_from_store": 0}
		)
		if at_store is not None and at_store != kept:
			_record(
				store,
				COUNT,
				"count",
				run,
				_("Product count"),
				_(
					"The store says it has {0} products; the holding list has {1}. A full reading (Bring in products) settles which are new or gone."
				).format(at_store, kept),
				seen_now,
			)
			found[COUNT] += 1

	if client:
		found[GONE] = _find_gone(store, run, client, seen_now)

	kept_ids = set(
		frappe.get_all(PRODUCT, filters={"external_instance": store, "gone_from_store": 0}, pluck="store_id")
	)
	for mapping in frappe.get_all(
		MAPPING,
		filters={"external_instance": store, "external_entity_type": ("in", ("product", "variation"))},
		fields=["name", "external_id", "internal_doctype", "internal_name"],
	):
		if mapping.external_id in kept_ids:
			continue
		_record(
			store,
			NOTHING,
			mapping.name,
			run,
			_("Store number {0}").format(mapping.external_id),
			_("The PIM keeps store number {0} for {1} {2}, but the store no longer has it.").format(
				mapping.external_id, mapping.internal_doctype, mapping.internal_name
			),
			seen_now,
			frappe._dict(matched_doctype=mapping.internal_doctype, matched_record=mapping.internal_name),
		)
		found[NOTHING] += 1

	_no_longer_true(store, seen_now)
	return found


def _find_gone(store, run, client, seen_now):
	"""Products in the holding list the store no longer has: marked gone, and listed. Reads only."""
	numbers = _store_numbers(client)
	if not numbers:
		# No complete answer, or an empty one: nothing is taken for gone on that.
		return 0
	gone = 0
	for row in frappe.get_all(
		PRODUCT,
		filters={"external_instance": store, "kind": ("!=", "Variation"), "gone_from_store": 0},
		fields=["name", "title", "store_id", "matched_doctype", "matched_record"],
	):
		if str(row.store_id) in numbers:
			continue
		frappe.db.set_value(PRODUCT, row.name, "gone_from_store", 1, update_modified=False)
		frappe.db.sql(f"update `tab{PRODUCT}` set gone_from_store = 1 where parent_product = %s", row.name)
		matched = (
			_(" It was matched to {0} {1}; that PIM record is left as it is.").format(
				row.matched_doctype, row.matched_record
			)
			if row.matched_record
			else ""
		)
		_record(
			store,
			GONE,
			row.name,
			run,
			row.title,
			_("The store no longer has {0} (store number {1}).").format(row.title, row.store_id) + matched,
			seen_now,
			row,
		)
		gone += 1
	return gone


def _store_numbers(client):
	"""The numbers of every product at the store, or None when the answer was not complete."""
	params = {"per_page": SWEEP_PAGE, "status": "any", "_fields": "id", "orderby": "id", "order": "asc"}
	try:
		first = client.get("products", {**params, "page": 1})
		numbers = {str(row.get("id")) for row in first.data or [] if isinstance(row, dict)}
		for page in range(2, (first.pages or 1) + 1):
			answer = client.get("products", {**params, "page": page})
			numbers |= {str(row.get("id")) for row in answer.data or [] if isinstance(row, dict)}
	except (StoreUnreachable, StoreRefused):
		return None
	if first.total is not None and len(numbers) != first.total:
		# The store changed while it was being asked, or did not give every page.
		return None
	return numbers


def _record(store, kind, subject, run, title, detail, seen_now, row=None):
	key = _key(store, kind, subject)
	seen_now.add(key)
	now = now_datetime()
	existing = frappe.db.get_value(DIFFERENCE, {"difference_key": key}, ["name", "state"], as_dict=True)
	values = {"detail": detail, "last_found_on": now, "found_in_run": run}
	if existing:
		if existing.state == "No Longer True":
			values["state"] = "Open"
		frappe.db.set_value(DIFFERENCE, existing.name, values)
		return
	doc = frappe.get_doc(
		{
			"doctype": DIFFERENCE,
			"title": f"{kind}: {title}"[:140],
			"kind": kind,
			"state": "Open",
			"external_instance": store,
			"store_product": row.name
			if row and row.get("name") and frappe.db.exists(PRODUCT, row.name)
			else None,
			"pim_doctype": (row or {}).get("matched_doctype") or None,
			"pim_record": (row or {}).get("matched_record") or None,
			"difference_key": key,
			"first_found_on": now,
			**values,
		}
	)
	doc.flags.from_comparison = True
	doc.insert(ignore_permissions=True)


def _no_longer_true(store, seen_now):
	for row in frappe.get_all(
		DIFFERENCE,
		filters={"external_instance": store, "kind": ("in", RECOMPUTED), "state": ("in", ("Open", "Seen"))},
		fields=["name", "difference_key"],
	):
		if row.difference_key not in seen_now:
			frappe.db.set_value(DIFFERENCE, row.name, "state", "No Longer True")


def _key(store, kind, subject):
	return hashlib.sha256(f"{store}|{kind}|{subject}".encode()).hexdigest()


# What a PIM Manager does with a difference
# -----------------------------------------


@frappe.whitelist(methods=["POST"])
def mark(names, state, note=None):
	"""Mark differences Seen or Resolved, with a note."""
	_check_manager()
	if state not in ("Seen", "Resolved"):
		frappe.throw(_("A difference can be marked Seen or Resolved."), frappe.ValidationError)
	if isinstance(names, str):
		names = frappe.parse_json(names) if names.strip().startswith("[") else [names]
	for name in names:
		frappe.db.set_value(
			DIFFERENCE,
			name,
			{
				"state": state,
				"decided_by": frappe.session.user,
				"decided_on": now_datetime(),
				"decision_note": " ".join(str(note or "").split())[:500] or None,
			},
		)
	return len(names)


def _check_manager():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
