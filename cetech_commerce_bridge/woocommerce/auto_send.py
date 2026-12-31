# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An approved product goes to a WooCommerce shop by itself (the owner's word of 31 Dec 2026).

A person used to make the store plan of each product and press Send to the store after its approval. While
Send Approved Products by Themselves is ticked on the store's connection, the store app does both: every
minute it looks for approvals it has not followed yet, makes the store plan where there is none, and puts
the product on the send list, exactly as the press does. Off until ticked.

- **Nothing else changes.** The same checks as at the press decide whether a product can go, and the send
  list still asks whether this store may be written to at all. A new product arrives where no customer
  sees it (`woocommerce/sender.py`); `woocommerce/arrivals.py` may put it on sale, by a tick of its own.
- **From the tick on.** Follow Approvals From keeps the moment of the tick, so ticking it never sends the
  whole catalogue. A System Manager may set it earlier.
- **What cannot go says why.** Each product keeps one record, Bridge Approved Product, with what it waits
  for in words. What waits is tried again every hour, because a missing category or picture is put right
  without a new approval.
- **Words approved for the shop follow by themselves too**, where it is sent words for places and for itself
  (`woocommerce/local_words.py`). A shop's own words and search phrases have a check of their own, mostly
  after the product's, so a product that has gone this way is looked at again after each.
- **A person's word stands.** A change that somebody cancelled is not listed again until the product is
  approved again. A plan that a person made is used as it is.
- **What needs a choice waits for a person**: several places or languages with no plan yet, and versions
  that are not approved yet. Categories are never made at a shop by themselves.
"""

import html

import frappe
from cetech_pim.api import latest_snapshot, primary_locale, sale_bar, snapshot_is_current
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, now_datetime

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.sending import CANCELLED, CHANGE
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of, stores
from cetech_commerce_bridge.woocommerce import local_words
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.publishing import LISTING, MODEL, PROFILE, put_on_list
from cetech_commerce_bridge.woocommerce.sender import PRODUCT
from cetech_commerce_bridge.woocommerce.stops import _owners
from cetech_commerce_bridge.wording import in_words

SWITCH = "send_approved"
SINCE = "send_approved_from"
RECORD = "Bridge Approved Product"
WORDS = "PIM Local Text"
LISTED = "On the Send List"
WAITS = "Waits"
LEFT = "Left to a Person"
AT_ONCE = 200
AGAIN_AFTER_MINUTES = 60
POINT = "approved_product"


class LeftToAPerson(Exception):
	"""Somebody decided about this product; it is left until it is approved again."""


class CannotGoYet(Exception):
	"""What the product waits for, in words."""


def check_connection(connection):
	"""Store Connection, on save: the tick keeps the moment it was set, and loses it when unticked."""
	if not cint(connection.get(SWITCH)):
		connection.set(SINCE, None)
	elif not connection.get(SINCE):
		connection.set(SINCE, now_datetime())


def is_on(store):
	return bool(store and cint(frappe.db.get_value(CONNECTION, store, SWITCH)) and kind_of(store) != MEDUSA)


def queue_due_stores():
	"""Scheduler, every minute: a job for each shop that is ticked and has an approval to follow."""
	for store in stores({SWITCH: 1}):
		if due(store, limit=1):
			frappe.enqueue(
				"cetech_commerce_bridge.woocommerce.auto_send.follow_approvals",
				queue="long",
				store=store,
				job_id=f"bridge-approved-products-{store}",
				deduplicate=True,
			)


def due(store, limit=AT_ONCE):
	"""Products with an approval nobody followed yet, and those whose turn it is to be tried again:
	``[(product, the moment its newest approval was sealed)]``, the longest wait first."""
	since = frappe.db.get_value(CONNECTION, store, SINCE)
	if not since or not is_on(store):
		return []
	found = frappe.db.sql(
		f"""select s.product_model, max(s.generated_on) as approved
		from `tabPIM Publication Snapshot` s
		join `tabPIM Sales Surface` f on f.name = s.sales_surface and f.enabled = 1
		left join `tab{RECORD}` r on r.external_instance = s.external_instance and r.product_model = s.product_model
		where s.external_instance = %(store)s and s.generated_on >= %(since)s and ifnull(s.product_model, '') != ''
		group by s.product_model, r.approved_on, r.state, r.looked_on
		having r.approved_on is null or max(s.generated_on) > r.approved_on
			or (r.state = %(waits)s and r.looked_on < %(again)s)
		order by approved, s.product_model
		limit %(limit)s""",
		{
			"store": store,
			"since": since,
			"waits": WAITS,
			"again": add_to_date(now_datetime(), minutes=-AGAIN_AFTER_MINUTES),
			"limit": cint(limit),
		},
	)
	if len(found) < limit and local_words.is_on(store):
		known = {row[0] for row in found}
		found += tuple(row for row in _with_new_words(store, limit) if row[0] not in known)
	return found[:limit]


def _with_new_words(store, limit):
	"""The same for products that went this way already, and for which words were approved since: for this
	shop, or for a place at every shop. A product that is open for changes takes them with its next approval."""
	return frappe.db.sql(
		f"""select w.product_model, max(w.approved_on) as approved
		from `tab{RECORD}` r
		join `tab{WORDS}` w on w.product_model = r.product_model and w.enabled = 1 and w.approved_on > r.approved_on
		join `tab{MODEL}` m on m.name = r.product_model and m.editorial_state = 'Approved'
		left join `tabPIM Sales Surface` f on f.name = w.sales_surface
		where r.external_instance = %(store)s and r.state = %(listed)s
			and (ifnull(w.sales_surface, '') = '' or f.external_instance = %(store)s)
		group by w.product_model
		order by approved, w.product_model
		limit %(limit)s""",
		{"store": store, "listed": LISTED, "limit": cint(limit)},
	)


def follow_approvals(store, commit=True):
	"""Look at every approval that is due at this shop, each product on its own. Returns counts."""
	counts = {LISTED: 0, WAITS: 0, LEFT: 0}
	for product, approved in due(store):
		counts[follow(store, product, approved)] += 1
		if commit:
			frappe.db.commit()
	if any(counts.values()):
		_note(store, commit)
	return counts


def follow(store, product, approved):
	"""One product: put it on the send list, or keep what it waits for. Returns its state."""
	why = None
	frappe.db.savepoint(POINT)
	messages = len(frappe.local.message_log or [])
	try:
		notes = list_product(store, product, approved)
		state, why = LISTED, notes
	except LeftToAPerson as exc:
		state, why = LEFT, str(exc)
	except (CannotGoYet, frappe.ValidationError, frappe.PermissionError) as exc:
		frappe.db.rollback(save_point=POINT)
		state, why = WAITS, _in_words(exc)
	except round_notes.CLASHES:
		raise
	except Exception:
		frappe.db.rollback(save_point=POINT)
		frappe.log_error(title=f"Bridge: approved product {product} for {store}")
		state, why = (
			WAITS,
			_(
				"Something went wrong here. A System Manager finds it in the Error Log. It is tried again within the hour."
			),
		)
	# What a check said to nobody's screen is kept on the record instead.
	frappe.local.message_log = (frappe.local.message_log or [])[:messages]
	_keep(store, product, approved, state, why)
	return state


def list_product(store, product, approved):
	"""Make or complete the store plan, and put the product on the send list. Returns a note or None."""
	surfaces = _surfaces(store)
	bars = [
		bar for bar in (sale_bar(product, surface, owners=_owners(product)) for surface in surfaces) if bar
	]
	if surfaces and len(bars) == len(surfaces):
		raise CannotGoYet(bars[0])
	if _cancelled_since(store, product, approved):
		raise LeftToAPerson(
			_(
				"Somebody cancelled its last change on the send list. It goes by itself again after its next approval, or when a PIM Manager presses Send to the store on its store plan."
			)
		)
	profile, note = store_plan(store, product, surfaces)
	# The plan stays when the product cannot go yet: Send missing categories is pressed on it.
	frappe.db.savepoint(POINT)
	put_on_list(profile)
	return note


def store_plan(store, product, surfaces):
	"""The product's store plan at this shop (its WooCommerce profile), made or completed where it is clear
	how. Returns ``(name, note)``."""
	plans = frappe.get_all(
		PROFILE, filters={"external_instance": store, "product_model": product}, pluck="name", order_by="name"
	)
	if len(plans) > 1:
		raise CannotGoYet(
			_(
				"It has {0} store plans at this shop. A PIM Manager opens the right one and presses Send to the store."
			).format(len(plans))
		)
	if plans:
		return _completed(plans[0])
	places = {}
	for row in _listings(product, surfaces):
		places.setdefault((row.sales_surface, row.locale), []).append(row.name)
	if len(places) > 1:
		main = [place for place in places if place[1] == primary_locale()]
		places = {main[0]: places[main[0]]} if len(main) == 1 else places
	if not places:
		raise CannotGoYet(_("No listing of it for this shop is switched on."))
	if len(places) > 1:
		raise CannotGoYet(
			_(
				"It is approved for {0} places or languages of this shop, and the shop has one page for it. A PIM Manager makes its store plan once and chooses."
			).format(len(places))
		)
	((surface, locale), listings) = next(iter(places.items()))
	ready = [name for name in listings if _is_approved(name)]
	if len(ready) < len(listings):
		raise CannotGoYet(
			in_words(
				len(listings) - len(ready),
				_("1 of its listings for this shop is not approved yet."),
				_("{0} of its listings for this shop are not approved yet."),
			)
		)
	doc = frappe.get_doc(
		{
			"doctype": PROFILE,
			"external_instance": store,
			"sales_surface": surface,
			"product_model": product,
			"locale": locale,
			"topology": "Simple" if len(ready) == 1 else "Variable",
			"participating_listings": [{"listing": name} for name in ready],
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name, None


def _completed(name):
	"""A plan that is there: versions approved since are added to a product with choices."""
	plan = frappe.get_doc(PROFILE, name)
	on_it = {row.listing for row in plan.participating_listings or []}
	more = [
		row.name
		for row in _listings(plan.product_model, [plan.sales_surface], plan.locale)
		if row.name not in on_it and _is_approved(row.name)
	]
	if not more:
		return name, None
	if plan.topology == "Variable":
		for listing in more:
			plan.append("participating_listings", {"listing": listing})
		plan.save(ignore_permissions=True)
		return name, None
	if plan.topology == "Simple":
		return name, _(
			"Its store plan is for a product without choices, and more versions are approved now. A PIM Manager opens the plan to add them."
		)
	raise CannotGoYet(
		_(
			"Its store plan does not say yet whether it is Simple or Variable. A PIM Manager opens it and chooses."
		)
	)


def _surfaces(store):
	return frappe.get_all(
		"PIM Sales Surface", filters={"external_instance": store, "enabled": 1}, order_by="name", pluck="name"
	)


def _listings(product, surfaces, locale=None):
	filters = {"product_model": product, "enabled": 1, "sales_surface": ("in", surfaces or [""])}
	if locale:
		filters["locale"] = locale
	return frappe.get_all(
		LISTING, filters=filters, fields=["name", "sales_surface", "locale"], order_by="name"
	)


def _is_approved(listing):
	latest = latest_snapshot(listing)
	return bool(latest and snapshot_is_current(latest))


def _cancelled_since(store, product, approved):
	"""True when the newest change of this product, listed after the approval, was cancelled by a person."""
	listings = frappe.get_all(LISTING, filters={"product_model": product}, pluck="name")
	newest = frappe.get_all(
		CHANGE,
		filters={
			"external_instance": store,
			"operation": PRODUCT,
			"subject_doctype": ("in", (MODEL, LISTING)),
			"subject_name": ("in", [product, *listings]),
		},
		fields=["status", "creation"],
		order_by="creation desc, revision desc",
		limit=1,
	)
	return bool(
		newest
		and newest[0].status == CANCELLED
		and get_datetime(newest[0].creation) >= get_datetime(approved)
	)


def _in_words(exc):
	"""A refusal as one line of plain words: `publishing._why_not` gives a line for each reason."""
	lines = [html.unescape(frappe.utils.strip_html(line)).strip() for line in str(exc).split("<br>")]
	lines = [line for line in lines if line]
	return " ".join(lines[1:] if len(lines) > 1 else lines)


def _keep(store, product, approved, state, why):
	"""The one record of this product at this shop."""
	values = {
		"state": state,
		"why": why or "",
		"approved_on": approved,
		"looked_on": now_datetime(),
		"title": (frappe.db.get_value(MODEL, product, "product_name") or product)[:140],
	}
	name = frappe.db.get_value(RECORD, {"external_instance": store, "product_model": product}, "name")
	if name:
		frappe.db.set_value(RECORD, name, values)
		return name
	doc = frappe.get_doc({"doctype": RECORD, "external_instance": store, "product_model": product, **values})
	doc.flags.from_store_app = True
	doc.insert(ignore_permissions=True)
	return doc.name


def _note(store, commit):
	waiting = frappe.db.count(RECORD, {"external_instance": store, "state": WAITS})
	left = frappe.db.count(RECORD, {"external_instance": store, "state": LEFT})
	words = [_("Every approval up to now was followed.")]
	if waiting:
		words.append(
			in_words(
				waiting,
				_("1 approved product waits, with what for."),
				_("{0} approved products wait, each with what for."),
			)
		)
	if left:
		words.append(in_words(left, _("1 is left to a person."), _("{0} are left to a person.")))
	round_notes.write(
		store, {"last_approved_on": now_datetime(), "last_approved_note": " ".join(words)}, commit
	)


def words_for(store, product):
	"""For the product's page (`simple._at_shop`): why an approved product is not on its way, or that it
	goes by itself. None where the shop is not ticked."""
	if not is_on(store):
		return None
	row = frappe.db.get_value(
		RECORD, {"external_instance": store, "product_model": product}, ["state", "why"], as_dict=True
	)
	if row and row.state != LISTED:
		return row.why
	return _("It goes by itself, usually within a few minutes of its approval.")


def forget(doc, method=None):
	"""A PIM product is being deleted: its record here never stops that."""
	frappe.db.delete(RECORD, {"product_model": doc.name})
