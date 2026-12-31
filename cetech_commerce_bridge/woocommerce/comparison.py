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
3. for each product with choices that a person matched or took in (or one of whose choices they
   did), ask the store for its choices' numbers and dates: a choice deleted at the store is Gone
   from the Store; a choice changed since it was read is read again, and is Changed at the Store
   after It Was Matched; a new choice is New at the Store. WooCommerce does not always count a
   change to a choice as a change to its main product, so the reading of changes alone misses
   these.

A difference found again stays one line; one not found again by the next comparison becomes No
Longer True. Nothing is changed at the store or in the PIM.
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import now_datetime

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.sending import MANAGER_ROLES
from cetech_commerce_bridge.store_kinds import stores
from cetech_commerce_bridge.woocommerce.catalogue_import import PRODUCT, RUN, keep, run_import
from cetech_commerce_bridge.woocommerce.catalogue_import import _when as when
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
)
from cetech_commerce_bridge.wording import in_words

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
	for store in stores({"compare_daily": 1, "last_test_result": "Works"}):
		start_comparison(store)


@frappe.whitelist(methods=["POST"])
def compare_now(store):
	"""Start the comparison of one store now. Returns the run's name, or None when only its numbers are
	compared: its products were not brought in yet, or are being read."""
	_check_manager()
	# The stock and prices it was told are compared beside it (numbers_compared.py).
	from cetech_commerce_bridge.woocommerce import numbers_compared

	numbers = numbers_compared.start(store)
	run = start_comparison(store)
	if not run and not numbers:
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
	round_notes.write(store, {"last_compared_on": now_datetime()}, commit)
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
					"The store says it has {0}; the holding list has {1}. A full reading (Bring in products) settles which are new or gone."
				).format(in_words(at_store, _("1 product"), _("{0} products")), kept),
				seen_now,
			)
			found[COUNT] += 1

	if client:
		found[GONE] = _find_gone(store, run, client, seen_now)
		for kind, count in _check_choices(store, run, client, seen_now).items():
			found[kind] += count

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


def _check_choices(store, run, client, seen_now):
	"""The choices of matched products with choices: deleted, changed or new at the store. Reads only."""
	found = {NEW: 0, CHANGED: 0, GONE: 0}
	for parent in frappe.db.sql(
		f"""select name, store_id, title, store_record, intake_state, matched_doctype, matched_record
		from `tab{PRODUCT}` main
		where external_instance = %(store)s and kind = 'Variable' and gone_from_store = 0
			and (intake_state in %(decided)s or exists (
				select 1 from `tab{PRODUCT}` choice
				where choice.parent_product = main.name and choice.intake_state in %(decided)s))
		order by name""",
		{"store": store, "decided": DECIDED_INTAKE},
		as_dict=True,
	):
		at_store = _choice_dates(client, parent.store_id)
		if not at_store:
			# No complete answer for this product, or an empty one: nothing about its choices is
			# decided today. A product whose every choice was deleted is caught by a full reading.
			continue
		kept = {
			str(row.store_id): row
			for row in frappe.get_all(
				PRODUCT,
				filters={"parent_product": parent.name, "gone_from_store": 0},
				fields=[
					"name",
					"store_id",
					"title",
					"modified_at_store",
					"changed_in_run",
					"intake_state",
					"matched_doctype",
					"matched_record",
				],
			)
		}
		decided = parent.intake_state in DECIDED_INTAKE
		for number, row in kept.items():
			if number in at_store:
				continue
			frappe.db.set_value(PRODUCT, row.name, "gone_from_store", 1, update_modified=False)
			_record(
				store,
				GONE,
				row.name,
				run,
				row.title,
				_("The store no longer has the choice {0} of {1} (store number {2}).").format(
					row.title, parent.title, number
				)
				+ _matched_note(row),
				seen_now,
				row,
			)
			found[GONE] += 1
		record = None
		for number, modified in at_store.items():
			row = kept.get(number)
			read_now = row and row.changed_in_run == run
			if (
				row
				and not read_now
				and (not modified or not row.modified_at_store or modified <= row.modified_at_store)
			):
				continue
			if not read_now:
				record = record or json.loads(parent.store_record or "{}")
				try:
					choice = client.get(f"products/{int(parent.store_id)}/variations/{int(number)}").data
				except (StoreUnreachable, StoreRefused):
					continue
				if not isinstance(choice, dict) or not choice.get("id"):
					continue
				outcome = keep(store, choice, run, parent={**record, "id": parent.store_id})
			else:
				outcome = "changed"
			if not row:
				title = frappe.db.get_value(PRODUCT, f"{store}-{number}", "title") or number
				_record(
					store,
					NEW,
					f"{store}-{number}",
					run,
					title,
					_("A new choice at the store: {0}, of {1}.").format(title, parent.title),
					seen_now,
					frappe._dict(name=f"{store}-{number}"),
				)
				found[NEW] += 1
			elif outcome == "changed" and (decided or row.intake_state in DECIDED_INTAKE):
				_record(
					store,
					CHANGED,
					f"{row.name}|{run}",
					run,
					row.title,
					_(
						"The store changed the choice {0} of {1} after it was matched. Look whether the PIM needs the change too."
					).format(row.title, parent.title),
					seen_now,
					frappe._dict(
						name=row.name,
						matched_doctype=row.matched_doctype or parent.matched_doctype,
						matched_record=row.matched_record or parent.matched_record,
					),
				)
				found[CHANGED] += 1
	return found


def _choice_dates(client, product_number):
	"""{choice's number: when it was last changed} for one product, or None when not complete."""
	params = {"per_page": SWEEP_PAGE, "_fields": "id,date_modified_gmt", "orderby": "id", "order": "asc"}
	path = f"products/{int(product_number)}/variations"
	try:
		first = client.get(path, {**params, "page": 1})
		rows = list(first.data or [])
		for page in range(2, (first.pages or 1) + 1):
			rows += list(client.get(path, {**params, "page": page}).data or [])
	except (StoreUnreachable, StoreRefused):
		return None
	dates = {str(row.get("id")): when(row.get("date_modified_gmt")) for row in rows if isinstance(row, dict)}
	if first.total is not None and len(dates) != first.total:
		return None
	return dates


def _matched_note(row):
	if not row.matched_record:
		return ""
	return _(" It was matched to {0} {1}; that PIM record is left as it is.").format(
		row.matched_doctype, row.matched_record
	)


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
