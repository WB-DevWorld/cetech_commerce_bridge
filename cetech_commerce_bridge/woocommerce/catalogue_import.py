# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Bring a WooCommerce store's products into a holding list, and match each to the PIM. Reads only.

The first step of moving the existing catalogue into the PIM (job 3 in this app's CLAUDE.md).
Each product and each variation becomes one `Bridge Store Product`, as the store has it, with:

- the PIM record it matches, found in this order: the store's number already kept in the PIM
  (`PIM External Entity Mapping`), then its SKU as a listing's store SKU, as a CETECH SKU, as an
  ERPNext item code held on a CETECH SKU, or as the own SKU of the company that sells in this shop
  (PIM D73). When several PIM records fit, or the SKU is another company's, none is chosen;
- what has to be tidied before it can be taken into the PIM (no SKU, a numbered copy of an
  attribute, no picture...).

Nothing is created or changed in the PIM, in ERPNext or at the store. Cost and stock figures are
not kept: the PIM never holds cost (decision D5), and ERPNext is the authority for stock.
"""

import hashlib
import html
import json
import re
import time
from datetime import UTC, timedelta
from zoneinfo import ZoneInfo

import frappe
from cetech_pim.api import canonical_json
from frappe import _
from frappe.utils import cint, get_datetime, get_system_timezone, now_datetime
from frappe.utils.background_jobs import get_jobs

from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.receiving.inbox import without_secrets
from cetech_commerce_bridge.sending import MANAGER_ROLES
from cetech_commerce_bridge.woocommerce import shop_skus
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
)

PRODUCT = "Bridge Store Product"
RUN = "Bridge Import Run"
MAPPING = "PIM External Entity Mapping"
# A store builds each product of a page in full before it answers: on the staging shop about half
# a second each (18 Nov 2026), so 100 at once can outlast the client's wait. Variations are quick.
PAGE_SIZE = 25
VARIATION_PAGE_SIZE = 100
RETRY_WAITS = (2, 5, 15)  # seconds between tries of one request
PAUSE = 0.05  # seconds between requests: kind to a small server
# A shop of 3,900 products takes about 26 minutes (staging, 2 Jan 2027), and the line for long jobs has
# one worker. So a reading gives way after this many seconds, at the end of a page, and goes on
# behind whatever has come into the line meanwhile.
TURN_SECONDS = 120
GOES_ON = "Goes On"

MATCHED = "Matched"
MORE_THAN_ONE = "More Than One Possible"
NO_MATCH = "No Match"
NO_SKU = "No SKU"
# What a run counts as it reads, page after page.
COUNTS = (
	"products_read",
	"variations_read",
	"requests_made",
	"new_records",
	"changed_records",
	"unchanged_records",
)
# What says a store product's match in the PIM.
MATCH_FIELDS = ("match_status", "matched_doctype", "matched_record", "matched_by", "possible_matches")

KINDS = {"simple": "Simple", "variable": "Variable", "grouped": "Grouped", "external": "External"}
# Never kept: what a product cost, and stock figures. Matched on the field's name.
COST_KEY = re.compile(
	r"cost|cogs|(^|_)cog(_|$)|profit|purchase[ _-]?price|buying[ _-]?price|margin|supplier[ _-]?price", re.I
)
# Stock figures and sales counts, by WooCommerce's names and by any plugin's (WoodMart keeps
# `woodmart_total_stock_quantity` among a product's extra fields).
# A till's stock per outlet (VitePOS `_vt_stocks`, seen on the staging shop on 30 Nov 2026) too.
STOCK_KEY = re.compile(r"stock_quantity|stock_qty|low_stock_amount|total_sales|(^|_)stocks$", re.I)
# Who visited a product's page, with their internet address (WoodMart's `woodmart_history_of_visits`,
# seen on the staging shop on 30 Nov 2026): a visitor's personal data, never kept.
VISITOR_KEY = re.compile(r"history_of_visits|(^|_)ip(_address)?$|visitor", re.I)
DROPPED_FIELDS = ("_links",)
NUMBERED_COPY = re.compile(r"^(pa_)?(?P<base>[a-z0-9-]+?)-(?P<n>\d+)$")


# Starting and stopping
# ---------------------


@frappe.whitelist(methods=["POST"])
def start_import(store):
	"""Start reading one store's products in the background. Returns the run's name."""
	_check_manager()
	if not frappe.db.exists(CONNECTION, store):
		frappe.throw(
			_("Store {0} has no connection. A System Manager adds one under Store Connections.").format(
				store
			),
			frappe.ValidationError,
		)
	if running := under_way(store):
		frappe.throw(
			_(
				"An import of this store is already under way ({0}). Wait for it to finish, or stop it. If the server was started again a moment ago, press once more in two minutes: until then the import that it ended still counts as under way."
			).format(running),
			frappe.ValidationError,
		)
	run = frappe.get_doc(
		{
			"doctype": RUN,
			"external_instance": store,
			"status": "Waiting",
			"started_by": frappe.session.user,
			"started_on": now_datetime(),
		}
	)
	run.flags.from_import = True
	run.insert(ignore_permissions=True)
	_enqueue(run.name)
	return run.name


def _enqueue(run, page=1):
	"""Put a run's next turn at the end of the line. Each turn is a job of its own."""
	frappe.enqueue(
		"cetech_commerce_bridge.woocommerce.catalogue_import.run_a_turn",
		queue="long",
		timeout=4 * 3600,
		job_id=f"bridge_import::{run}::{page}",
		enqueue_after_commit=True,
		run=run,
		page=page,
	)


def under_way(store):
	"""The run that reads this store now, or None.

	One whose job is gone is closed first. That happens when the server was started again meanwhile:
	the run said Running for ever, nobody could start another, and the daily comparison never came."""
	for run in frappe.get_all(
		RUN, filters={"external_instance": store, "status": ("in", ("Waiting", "Running"))}, pluck="name"
	):
		if _is_in_line(run):
			return run
		_update_run(
			run,
			status="Failed",
			finished_on=now_datetime(),
			error=_(
				"This reading ended before it was done, most likely because the server was started again. What was read is kept. Bring the products in again."
			),
		)
	return None


def _is_in_line(run):
	"""Whether a job of this run waits or works. When that can't be told, it counts as there."""
	try:
		site = frappe.local.site
		return run in get_jobs(site=site, queue="long", key="run").get(site, [])
	except Exception:
		return True


@frappe.whitelist(methods=["POST"])
def stop_import(run):
	"""Ask a running import to stop after the page it is on. What it has read is kept."""
	_check_manager()
	status = frappe.db.get_value(RUN, run, "status")
	if status not in ("Waiting", "Running"):
		frappe.throw(
			_("This import is {0}, so it cannot be stopped.").format(_(status or "?")), frappe.ValidationError
		)
	if not _is_in_line(run):
		# No job is left that could read the wish: the server was started again meanwhile.
		_update_run(run, stop_requested=1, status="Stopped", finished_on=now_datetime())
		return "Stopped"
	_update_run(run, stop_requested=1)
	return "Stop asked for"


# The run
# -------


def run_a_turn(run, page=1):
	"""What `start_import` runs: read on from this page for a while, then give way to other jobs."""
	return run_import(run, page=page, seconds=TURN_SECONDS)


def run_import(run, client=None, commit=True, page=1, seconds=None):
	"""Read every product and variation of the run's store. Writes only to the holding list.

	With `seconds` it reads for that long, puts the rest at the end of the line, and returns Goes On."""
	store, scope, since = frappe.db.get_value(RUN, run, ["external_instance", "scope", "changes_since"])
	changes_only = scope == "Changes Only" and since
	counts = dict.fromkeys(COUNTS, 0)
	if page > 1:
		counts = {field: cint(n) for field, n in frappe.db.get_value(RUN, run, COUNTS, as_dict=True).items()}
	else:
		_update_run(run, status="Running", started_on=now_datetime())
	_save(commit)
	began = time.monotonic()
	try:
		client = client or ReadOnlyClient(store)
		finished = False
		while True:
			# Read the stop flag, then end that transaction at once. A transaction that has read the
			# run may not later write to it if a PIM Manager asked to stop in between: the database
			# refuses ("record has changed since last read").
			stop = cint(frappe.db.get_value(RUN, run, "stop_requested"))
			_save(commit)
			if stop:
				break
			answer = _read(
				client,
				"products",
				{
					"per_page": PAGE_SIZE,
					"page": page,
					"status": "any",
					"orderby": "id",
					"order": "asc",
					**(_changed_after(since) if changes_only else {}),
				},
				counts,
			)
			products = answer.data or []
			for product in products:
				outcome = keep(store, product, run)
				counts["products_read"] += 1
				counts[f"{outcome}_records"] += 1
				if product.get("type") == "variable":
					for variation in _variations(client, product["id"], counts):
						outcome = keep(store, variation, run, parent=product)
						counts["variations_read"] += 1
						counts[f"{outcome}_records"] += 1
			_save(commit)  # the page's products first, then the run's numbers on their own
			_update_run(run, **counts)
			_save(commit)
			if (
				not products
				or (answer.pages is not None and page >= answer.pages)
				or len(products) < PAGE_SIZE
			):
				finished = True
				break
			page += 1
			if seconds is not None and time.monotonic() - began >= seconds:
				_enqueue(run, page)
				_save(commit)
				return GOES_ON
	except (StoreUnreachable, StoreRefused) as exc:
		return _failed(run, exc, counts, commit)
	except Exception as exc:
		# Anything else: the run must not stay Running for ever. Kept in the error log too.
		frappe.log_error(title=f"Store import {run} stopped", reference_doctype=RUN, reference_name=run)
		if not commit:
			raise
		return _failed(run, exc, counts, commit)
	# A reading of changes only cannot tell what the store no longer has.
	gone = _mark_gone(store, run) if finished and not changes_only else 0
	_update_run(
		run,
		status="Finished" if finished else "Stopped",
		finished_on=now_datetime(),
		gone_records=gone,
		**counts,
		**_match_counts(store),
	)
	_save(commit)
	return "Finished" if finished else "Stopped"


def _changed_after(since):
	"""WooCommerce's filter for what changed after a moment, in GMT, with a margin.

	A product read twice is no harm: it counts as unchanged the second time.
	"""
	moment = get_datetime(since) - timedelta(minutes=15)
	utc = moment.replace(tzinfo=ZoneInfo(get_system_timezone())).astimezone(UTC)
	return {"modified_after": utc.strftime("%Y-%m-%dT%H:%M:%S"), "dates_are_gmt": "true"}


def _variations(client, product_id, counts):
	page = 1
	while True:
		answer = _read(
			client,
			f"products/{cint(product_id)}/variations",
			{"per_page": VARIATION_PAGE_SIZE, "page": page},
			counts,
		)
		rows = answer.data or []
		yield from rows
		if not rows or (answer.pages is not None and page >= answer.pages) or len(rows) < VARIATION_PAGE_SIZE:
			return
		page += 1


def _read(client, path, params, counts):
	"""One request, tried again after a short wait when the store does not answer or is busy."""
	for attempt, wait in enumerate((0, *RETRY_WAITS)):
		if wait:
			time.sleep(wait)
		try:
			counts["requests_made"] += 1
			answer = client.get(path, params)
			time.sleep(PAUSE)
			return answer
		except StoreUnreachable:
			if attempt == len(RETRY_WAITS):
				raise
		except StoreRefused as exc:
			if exc.status not in (429, 500, 502, 503, 504) or attempt == len(RETRY_WAITS):
				raise


# One product
# -----------


def keep(store, record, run, parent=None):
	"""Put one product or variation in the holding list. Returns new, changed or unchanged."""
	kept, cost_dropped = clean(record)
	store_id = str(record.get("id"))
	digest = hashlib.sha256(canonical_json(kept).encode("utf-8")).hexdigest()
	name = f"{store}-{store_id}"
	now = now_datetime()
	kind = "Variation" if parent else KINDS.get(str(record.get("type") or ""), "Simple")
	values = {
		**plain_fields(record, parent),
		"kind": kind,
		"parent_product": f"{store}-{parent['id']}" if parent else None,
		"store_status": str(record.get("status") or "")[:20] or None,
		"slug": str(record.get("slug") or "")[:140] or None,
		"permalink": str(record.get("permalink") or "")[:500] or None,
		"regular_price": str(record.get("regular_price") or "")[:20] or None,
		"sale_price": str(record.get("sale_price") or "")[:20] or None,
		"image_count": len(record.get("images") or ([record["image"]] if record.get("image") else [])),
		"modified_at_store": _when(record.get("date_modified_gmt")),
		"gone_from_store": 0,
		"last_seen_on": now,
		"last_run": run,
		**assess(store, record, parent, name, kind, cost_dropped),
	}
	existing = frappe.db.get_value(PRODUCT, name, "content_hash")
	if existing is None:
		doc = frappe.get_doc(
			{
				"doctype": PRODUCT,
				"external_instance": store,
				"store_id": store_id,
				"changed_in_run": run,
				"content_hash": digest,
				"store_record": canonical_json(kept),
				"first_seen_on": now,
				**values,
			}
		)
		doc.flags.from_import = True
		doc.insert(ignore_permissions=True)
		return "new"
	if existing == digest:
		frappe.db.set_value(PRODUCT, name, values, update_modified=False)
		return "unchanged"
	frappe.db.set_value(
		PRODUCT,
		name,
		{**values, "content_hash": digest, "store_record": canonical_json(kept), "changed_in_run": run},
	)
	return "changed"


def assess(store, record, parent, name, kind, cost_found):
	"""Its own SKU, its match in the PIM, and what to tidy. Asks nothing of the store."""
	sku, inherited = own_sku(record, parent)
	store_id = str(record.get("id"))
	found = problems(record, kind, sku, cost_found, store, name, inherited=inherited)
	return {
		"sku": sku or None,
		"cost_at_store": 1 if cost_found else 0,
		"problems": "\n".join(found) or None,
		"problem_count": len(found),
		**match_record(store, kind, store_id, sku),
	}


def own_sku(record, parent):
	"""The SKU that is really this one's, and the main product's SKU when that was shown instead.

	WooCommerce hands out a variation that has no SKU of its own with its main product's SKU.
	"""
	sku = str(record.get("sku") or "").strip()[:140]
	parent_sku = str((parent or {}).get("sku") or "").strip()[:140]
	if parent and sku and sku == parent_sku:
		return "", parent_sku
	return sku, None


@frappe.whitelist(methods=["POST"])
def check_again(store):
	"""Match every kept product of a store again, and list again what to tidy. Reads nothing from the store."""
	_check_manager()
	frappe.enqueue(
		"cetech_commerce_bridge.woocommerce.catalogue_import.recheck",
		queue="long",
		timeout=2 * 3600,
		job_id=f"bridge_recheck::{store}",
		enqueue_after_commit=True,
		store=store,
	)
	return "Started"


def recheck(store, commit=True):
	"""What `check_again` runs. Main products first, so a variation can be compared with its own."""
	rows = frappe.db.sql(
		f"""
		select name, kind, parent_product, cost_at_store, problems
		from `tab{PRODUCT}`
		where external_instance = %s
		order by (kind = 'Variation') asc, name asc
		""",
		store,
		as_dict=True,
	)
	records = {}

	def record_of(name):
		if name not in records:
			records[name] = json.loads(frappe.db.get_value(PRODUCT, name, "store_record") or "{}")
		return records[name]

	# First every line's own SKU, so that "the same SKU on another product" compares real SKUs
	# only, and not a main product's SKU that its variations were shown with.
	for row in rows:
		parent = record_of(row.parent_product) if row.parent_product else None
		sku, _inherited = own_sku(record_of(row.name), parent)
		frappe.db.set_value(PRODUCT, row.name, "sku", sku or None, update_modified=False)
	for number, row in enumerate(rows, start=1):
		parent = record_of(row.parent_product) if row.parent_product else None
		# Records kept before 18 Nov 2026 said so only in the tidy list.
		cost = bool(row.cost_at_store) or "keeps a cost" in (row.problems or "")
		frappe.db.set_value(
			PRODUCT,
			row.name,
			{
				**assess(store, record_of(row.name), parent, row.name, row.kind, cost),
				# Kept before 0.13.3 with the store's HTML codes in them ("XH&amp;ZPI").
				**plain_fields(record_of(row.name), parent),
			},
			update_modified=False,
		)
		if commit and number % 200 == 0:
			frappe.db.commit()
	# The latest finished run shows the matches as they stand now, not as they were.
	latest = frappe.db.get_value(
		RUN, {"external_instance": store, "status": "Finished"}, "name", order_by="creation desc"
	)
	if latest:
		_update_run(latest, **_match_counts(store))
	_save(commit)
	return len(rows)


def clean(record):
	"""The record without links, stock figures, cost or key-shaped fields.

	Returns it, and whether a cost with a value was left out. WooCommerce 11 carries its own
	`cost_of_goods_sold` on every product, empty or not: it is always left out, and counted as a
	cost kept at the store only when it holds a value.
	"""
	kept = {}
	cost_found = False
	for key, value in record.items():
		if key in DROPPED_FIELDS or STOCK_KEY.search(key):
			continue
		if COST_KEY.search(key):
			cost_found = cost_found or _has_value(value)
			continue
		kept[key] = value
	if isinstance(kept.get("meta_data"), list):
		meta = []
		for row in kept["meta_data"]:
			key = str((row or {}).get("key") or "")
			value = (row or {}).get("value")
			if STOCK_KEY.search(key) or VISITOR_KEY.search(key):
				continue
			if COST_KEY.search(key):
				cost_found = cost_found or _has_value(value)
				continue
			meta.append({"key": key, "value": value})
		kept["meta_data"] = meta
	return without_secrets(kept), cost_found


def _has_value(value):
	"""True when there is a figure in it that is not empty and not nought."""
	if isinstance(value, dict):
		return any(_has_value(child) for child in value.values())
	if isinstance(value, list):
		return any(_has_value(child) for child in value)
	if isinstance(value, bool) or value is None:
		return False
	if isinstance(value, int | float):
		return value != 0
	text = str(value).strip()
	if not text:
		return False
	try:
		return float(text) != 0
	except ValueError:
		return True


def match_record(store, kind, store_id, sku):
	"""The PIM record this store product is, as far as can be told without a person."""
	entity_types = ("variation",) if kind == "Variation" else ("product",)
	mapped = frappe.get_all(
		MAPPING,
		filters={
			"external_instance": store,
			"external_id": store_id,
			"external_entity_type": ("in", entity_types),
		},
		fields=["internal_doctype", "internal_name"],
		distinct=True,
	)
	if len(mapped) == 1:
		return _matched(
			mapped[0].internal_doctype, mapped[0].internal_name, "The store's number, kept in the PIM"
		)
	if len(mapped) > 1:
		return _several([(row.internal_doctype, row.internal_name) for row in mapped])
	erpnext_item = frappe.db.get_value("Item", sku, "name") if sku else None
	if not sku:
		return {**_unmatched(NO_SKU), "erpnext_item": None}
	# A listing's store SKU is what the store sells, and it starts as the CETECH SKU's code: so a
	# listing wins over its own SKU, and CETECH SKUs are looked at only when no listing fits.
	offers = frappe.get_all("PIM Sellable Offer", filters={"store_sku": sku}, pluck="name")
	if len(offers) == 1:
		return {
			**_matched("PIM Sellable Offer", offers[0], "SKU, as a listing's store SKU"),
			"erpnext_item": erpnext_item,
		}
	if len(offers) > 1:
		return {**_several([("PIM Sellable Offer", name) for name in offers]), "erpnext_item": erpnext_item}
	by_code = frappe.get_all("PIM SKU", filters={"sku_code": sku}, pluck="name")
	by_item = frappe.get_all("PIM SKU", filters={"item_code": sku}, pluck="name")
	skus = sorted(set(by_code) | set(by_item))
	if len(skus) == 1:
		how = (
			"SKU, as a CETECH SKU" if skus[0] in by_code else "SKU, as the ERPNext item code of a CETECH SKU"
		)
		return {**_matched("PIM SKU", skus[0], how), "erpnext_item": erpnext_item}
	if len(skus) > 1:
		return {**_several([("PIM SKU", name) for name in skus]), "erpnext_item": erpnext_item}
	# Last, a company's own SKU (PIM D73): of the company that sells in this shop it is the same goods,
	# of another company a person decides (woocommerce/shop_skus.py).
	offer, company = shop_skus.sold_under(sku)
	if offer and company == store_values(store, "order_company"):
		return {
			**_matched(shop_skus.OFFER, offer, f"SKU, as {company}'s own SKU"),
			"erpnext_item": erpnext_item,
		}
	if offer:
		return {**_several([(shop_skus.OFFER, offer)]), "erpnext_item": erpnext_item}
	return {**_unmatched(NO_MATCH), "erpnext_item": erpnext_item}


def match_variations_again(parents):
	"""Match the variations of these store products again, as Check the products again would.

	An undo runs it once what the take-in made is gone, so that each variation is back to what it
	was before the take-in ("No SKU", "No Match", its CETECH SKU), not "Not Matched Yet". Only the
	match is set; nothing is asked of the store.
	"""
	if not parents:
		return
	for row in frappe.get_all(
		PRODUCT,
		filters={"parent_product": ("in", list(parents)), "kind": "Variation"},
		fields=["name", "external_instance", "store_id", "sku"],
	):
		found = match_record(row.external_instance, "Variation", row.store_id, row.sku)
		frappe.db.set_value(
			PRODUCT,
			row.name,
			{field: found.get(field) for field in MATCH_FIELDS},
			update_modified=False,
		)


def problems(record, kind, sku, cost_dropped, store, name, inherited=None):
	"""What has to be put right before this product can be taken into the PIM, in plain words."""
	found = []
	if inherited:
		found.append(
			_("No SKU of its own: the store shows the main product's SKU ({0}) for it.").format(inherited)
		)
	elif not sku and kind != "Variable":
		found.append(_("No SKU at the store."))
	elif not sku:
		found.append(_("No SKU on the main product at the store."))
	elif frappe.db.exists(
		PRODUCT, {"external_instance": store, "sku": sku, "name": ("!=", name), "gone_from_store": 0}
	):
		found.append(_("The same SKU is on another product at the store: {0}.").format(sku))
	if sku and sku == str(record.get("id")):
		found.append(_("The SKU is only the store's own number for it, not a real SKU."))
	if kind in ("Simple", "Variation") and not str(record.get("regular_price") or "").strip():
		found.append(_("No regular price at the store."))
	if kind != "Variation" and not record.get("images"):
		found.append(_("No picture."))
	for attribute in record.get("attributes") or []:
		slug = str(attribute.get("slug") or "").strip().lower()
		numbered = NUMBERED_COPY.match(slug)
		if numbered and slug.startswith("pa_"):
			found.append(
				_("Attribute {0} is a numbered copy of {1}; it should be one attribute.").format(
					attribute.get("name") or slug, numbered["base"]
				)
			)
	if cost_dropped:
		found.append(_("The store keeps a cost for it. Cost was left out: the PIM does not hold cost."))
	return found


# Inside
# ------


def _matched(doctype, name, how):
	return {
		"match_status": MATCHED,
		"matched_doctype": doctype,
		"matched_record": name,
		"matched_by": how,
		"possible_matches": None,
	}


def _several(pairs):
	return {
		"match_status": MORE_THAN_ONE,
		"matched_doctype": None,
		"matched_record": None,
		"matched_by": None,
		"possible_matches": "\n".join(f"{doctype}: {name}" for doctype, name in sorted(set(pairs)))[:2000],
	}


def _unmatched(status):
	return {
		"match_status": status,
		"matched_doctype": None,
		"matched_record": None,
		"matched_by": None,
		"possible_matches": None,
	}


def plain_words(text):
	"""A store's plain text as a person reads it: HTML character codes decoded ("XH&amp;ZPI" is
	"XH&ZPI", "&#8217;" an apostrophe), and spaces and line breaks as single spaces.

	WooCommerce hands out the names of products, categories, brands and choices with their codes,
	as WordPress keeps them (the staging shop, 5 Dec 2026: 152 product names, 1,850 categories).
	Only "<" and ">" keep their codes: the desk shows what the holding list keeps as it is, and a
	bracket decoded there could be read as the start of a tag.
	"""
	words = " ".join(html.unescape(str(text or "")).split())
	return words.replace("<", "&lt;").replace(">", "&gt;")


def _title(record, parent):
	name = plain_words(record.get("name"))
	if parent:
		options = ", ".join(
			plain_words(a.get("option")) for a in record.get("attributes") or [] if a.get("option")
		)
		name = (
			f"{plain_words(parent.get('name'))} ({options})"
			if options
			else (name or plain_words(parent.get("name")))
		)
	return (name or f"#{record.get('id')}")[:140]


def _names(rows):
	names = [plain_words(row.get("name")) for row in rows or [] if isinstance(row, dict) and row.get("name")]
	return "\n".join(names)[:2000] or None


def _attributes_text(record):
	lines = []
	for attribute in record.get("attributes") or []:
		name = plain_words(attribute.get("name"))
		if attribute.get("option") is not None:
			lines.append(f"{name}: {plain_words(attribute.get('option'))}")
		else:
			lines.append(f"{name}: {', '.join(plain_words(o) for o in attribute.get('options') or [])}")
	return "\n".join(lines)[:2000] or None


def plain_fields(record, parent):
	"""The holding list's fields a person reads, from the store's record, without HTML codes."""
	return {
		"title": _title(record, parent),
		"categories": _names(record.get("categories")),
		"brands": _names(record.get("brands")),
		"attributes_text": _attributes_text(record),
	}


def _when(text):
	try:
		return get_datetime(text) if text else None
	except Exception:
		return None


def _mark_gone(store, run):
	"""Products the store no longer has: kept, and marked."""
	names = frappe.get_all(
		PRODUCT,
		filters={"external_instance": store, "last_run": ("!=", run), "gone_from_store": 0},
		pluck="name",
	)
	for name in names:
		frappe.db.set_value(PRODUCT, name, "gone_from_store", 1, update_modified=False)
	return len(names)


def _match_counts(store):
	rows = dict(
		frappe.db.sql(
			f"select match_status, count(*) from `tab{PRODUCT}` where external_instance = %s and gone_from_store = 0 group by match_status",
			store,
		)
	)
	tidy = frappe.db.count(
		PRODUCT, {"external_instance": store, "gone_from_store": 0, "problem_count": (">", 0)}
	)
	return {
		"matched": cint(rows.get(MATCHED)),
		"more_than_one": cint(rows.get(MORE_THAN_ONE)),
		"no_match": cint(rows.get(NO_MATCH)),
		"no_sku": cint(rows.get(NO_SKU)),
		"needs_tidying": tidy,
	}


def _failed(run, exc, counts, commit):
	if commit:
		frappe.db.rollback()
	_update_run(run, status="Failed", finished_on=now_datetime(), error=_said(exc), **counts)
	_save(commit)
	return "Failed"


def _update_run(run, **values):
	frappe.db.set_value(RUN, run, values)


def _said(exc):
	return (f"{type(exc).__name__}: {exc}")[:500]


def _check_manager():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(
			_("Your login may not import a store's products. Ask a PIM Manager."), frappe.PermissionError
		)


def _save(commit):
	if commit:
		frappe.db.commit()
