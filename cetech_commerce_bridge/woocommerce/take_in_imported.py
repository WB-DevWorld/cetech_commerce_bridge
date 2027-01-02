# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Take in as imported: every product of a store's holding list made a draft PIM product, in bulk.

For moving the existing catalogue into the PIM as it is at the store, to be refined there. Each
main product of the holding list becomes one draft PIM product, marked by the PIM as "Imported,
not yet refined" (`cetech_pim.services.imported`), with:

- its name, and its text in the PIM's main language (the store's whole name as the title, its
  short and long descriptions, its web path);
- its family and category from the store's categories, and its brand, through lines of The Map
  that a person has confirmed (Mapped). A suggestion alone is never used;
- its pictures, read from the store's own picture addresses through the one store client
  (`ReadOnlyClient.read_picture`), and placed with the PIM's own step (`add_product_picture`);
- one item for a simple product, one for each variation of a variable product, with the values
  of the family's variant dimensions read from the store's choices. Each item is linked to the
  ERPNext Item that already has its code at the store (its SKU, then its number at the store);
  only where none exists does the PIM make one (`cetech_pim.services.imported.take_in_item`,
  the PIM's decision D14). This app writes no ERPNext record itself.

Nothing is dropped unseen. What cannot be read into the PIM's types (a value without a unit the
attribute allows, a brand or category that is not mapped, a picture that could not be read) is
kept as the store wrote it and listed in Intake Exceptions with the reason. A product whose
categories have no confirmed map line with a PIM family is not taken in: it is held back on the
same list, and a later run takes it in once a person has confirmed the line.

The run works through the holding list in batches in the background; each batch is an intake
batch that can be undone on its own. It can be stopped and taken further, and run again after the
store has changed: products already taken in are found by the store's number, kept in the PIM,
and nothing is made twice. One taken in earlier and changed at the store since is listed, never
overwritten. Nothing is read from the store but pictures, and nothing is written there.
"""

import hashlib
import io
import json
import re
from functools import partial
from urllib.parse import unquote

import frappe
from cetech_pim.api import record_external_identity
from frappe import _
from frappe.utils import cint, now_datetime

from cetech_commerce_bridge.woocommerce.catalogue_import import (
	MATCHED,
	MORE_THAN_ONE,
	PRODUCT,
	match_variations_again,
	own_sku,
	plain_words,
)
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
)
from cetech_commerce_bridge.woocommerce.intake import (
	BATCH,
	LEFT_FOR_LATER,
	LINE,
	MAPPING,
	MODEL,
	POSSIBLY,
	SAME,
	WAITING,
	_check_manager,
	_check_not_decided_again,
	_clean,
	_names,
	_tokens,
	made_in_words,
)
from cetech_commerce_bridge.woocommerce.take_in import (
	CannotTakeIn,
	_shop_value,
	pim_makes_items,
	read_value,
	why_undo_refused,
)

RUN = "Bridge Take-In Run"
EXCEPTION = "Bridge Intake Exception"
ACTION = "Take In As Imported"
TAKEN_IN_AS_IMPORTED = "Taken In as Imported"
SKU = "PIM SKU"
OFFER = "PIM Sellable Offer"
CONTENT = "PIM Localized Content"
# The PIM's evidence for write-ups (cetech_pim 0.20); the take-in keeps the store's text there.
EVIDENCE = "PIM Product Evidence"
SHOP_TEXT = "Shop text"
BATCH_SIZE = 50
MOST_PICTURES = 12
NAME_LENGTH = 140
# The picture files the PIM takes, by the type the store gives them.
PICTURE_TYPES = {
	"image/jpeg": "jpg",
	"image/jpg": "jpg",
	"image/png": "png",
	"image/webp": "webp",
	"image/gif": "gif",
}

# The store's own product fields (Advanced Custom Fields, field group "CETECH Product Decision
# Support", made on the staging shop on 30 Nov 2026). Facts about a product the PIM has no place
# for yet: kept as the store wrote them, listed, and passed on as the store's text.
STORE_FACT_FIELDS = {
	"short_value_proposition": "Short value proposition",
	"key_benefits": "Key benefits",
	"ideal_for": "Ideal for",
	"not_ideal_for": "Not ideal for",
	"whats_included": "What's included",
	"compatibility_notes": "Compatibility notes",
	"warranty_period": "Warranty period",
	"warranty_provider": "Warranty provider",
	"authenticity_status": "Authenticity / condition",
	"installation_available": "Installation available",
	"delivery_guidance": "Delivery guidance",
	"manual_url": "Manual",
	"datasheet_url": "Datasheet",
	"certificate_url": "Certificate",
}
# WordPress's block markers in a long description, alone or each in an empty paragraph. One marker
# ends at its own "-->", never at a later one: else a paragraph opened by a marker and closed by
# another took the shop's words between them with it (a "Read more" button, 3 products, 5 Dec 2026).
MARKER = r"<!--\s*/?wp:(?:(?!-->).)*-->"
BLOCK_MARKER = re.compile(MARKER, re.S)
WRAPPED_BLOCK_MARKERS = re.compile(rf"<p>\s*(?:{MARKER}\s*)+</p>[ \t]*\n?", re.S | re.I)
# A marker right after the opening tag of a list, a list item, a block or a rule, with a closing
# paragraph tag after it that closes nothing: `<ul class="wp-block-list"><!-- wp:list-item --></p>`.
# And its mirror, a paragraph opened for markers only and never closed before the end of a list
# or a block: `<p><!-- /wp:list-item --></ul>`. The PIM would read either as an empty paragraph.
MARKER_AND_STRAY_P = re.compile(rf"(<(?:ul|ol|li|div|hr)\b[^>]*>)\s*(?:{MARKER}\s*)+</p>", re.S | re.I)
UNCLOSED_P_OF_MARKERS = re.compile(rf"<p>\s*(?:{MARKER}\s*)+(?=</(?!p\s*>)[a-z0-9]+\s*>)", re.S | re.I)
# What the take-in reads from a store's record. A change to anything else (a view counter, a
# theme's setting, a till's stock) is not a change of the product, and is not listed.
TAKEN_IN_KEYS = ("name", "slug", "sku", "type", "description", "short_description", "attributes")

# What is listed, as Intake Exceptions has it.
CATEGORY_NOT_MAPPED = "Category Not Mapped"
NO_CATEGORY = "No Category at the Store"
NOT_SINGLE = "Not a Single Product"
COULD_NOT = "Could Not Be Taken In"
POSSIBLY_IN_PIM = "Possibly Already in the PIM"
BRAND_NOT_MAPPED = "Brand Not Mapped"
CATEGORY_KEPT = "Category Kept as Written"
CHOICE_NOT_READ = "Choice Not Read"
ITEM_NOT_TAKEN_IN = "Item Not Taken In"
CHECK_LINKED_ITEM = "Check the Linked Item"
PICTURE_NOT_TAKEN_IN = "Picture Not Taken In"
PICTURES_NOT_FETCHED = "Pictures Not Fetched Yet"
TEXT_KEPT = "Text Kept as Written"
NAME_CHANGED = "Name Changed"
CHANGED_AT_STORE = "Changed at the Store"
NOT_PUBLISHED = "Not Published at the Store"
HELD_BACK_KINDS = (CATEGORY_NOT_MAPPED, NO_CATEGORY, NOT_SINGLE, NOT_PUBLISHED, COULD_NOT, POSSIBLY_IN_PIM)
# The only status at the store whose products are taken in (Frank, 5 Dec 2026): not a product
# pending review, a draft, a private or a scheduled one.
PUBLISHED = "publish"

COUNTS = (
	"looked_at",
	"taken_in",
	"already_taken_in",
	"changed_at_store",
	"already_in_pim",
	"left_for_later",
	"held_back",
	"items_linked",
	"items_made",
	"items_not_taken_in",
	"pictures_taken",
	"pictures_not_taken",
	"exceptions_listed",
	"batches_made",
)
OUTCOMES = (
	"taken_in",
	"already_taken_in",
	"changed_at_store",
	"already_in_pim",
	"left_for_later",
	"held_back",
)


# Starting, stopping, going on
# ----------------------------


@frappe.whitelist(methods=["POST"])
def start_take_in(store, with_pictures=1):
	"""Start taking every product of a store's holding list in as imported. Returns the run's name."""
	_check_manager()
	if not frappe.db.exists("PIM External Instance", store):
		frappe.throw(
			_("Store {0} does not exist. Start the take-in from the store's own Store Connection.").format(
				store
			),
			frappe.DoesNotExistError,
		)
	if not frappe.db.exists(PRODUCT, {"external_instance": store}):
		frappe.throw(
			_(
				"The holding list of this store is empty. Bring in the store's products first, on its Store Connection."
			),
			frappe.ValidationError,
		)
	if not _pim_takes_imports():
		frappe.throw(
			_(
				"The PIM on this site cannot take products in as imported yet: it needs the PIM release that marks imported products. Ask whoever looks after the site to update it."
			),
			frappe.ValidationError,
		)
	if not pim_makes_items():
		# Review of 4 Dec 2026, finding 5: with the switch off, every product whose codes match no
		# ERPNext Item came in without its items, and no later run adds them.
		frappe.throw(
			_(
				"The PIM does not make ERPNext Items on this site yet, so products whose codes match no ERPNext Item would come in without their items, and a later run would not add them. A PIM Manager ticks The PIM Makes ERPNext Items in PIM Settings, under ERPNext Items; then start the take-in."
			),
			frappe.ValidationError,
		)
	with_pictures = cint(with_pictures)
	if with_pictures and not frappe.db.exists(CONNECTION, store):
		frappe.throw(
			_(
				"Pictures are read from the store, and this store has no Store Connection. Start it without pictures, or ask a System Manager to add the connection."
			),
			frappe.ValidationError,
		)
	_refuse_a_second_run(store)
	run = frappe.get_doc(
		{
			"doctype": RUN,
			"external_instance": store,
			"status": "Waiting",
			"with_pictures": with_pictures,
			"batch_size": BATCH_SIZE,
			"started_by": frappe.session.user,
			"started_on": now_datetime(),
			"shop_products": _shop_product_count(store),
		}
	)
	run.flags.from_take_in = True
	run.insert(ignore_permissions=True)
	_enqueue(run.name)
	return run.name


@frappe.whitelist(methods=["POST"])
def stop_take_in(run):
	"""Ask a run to stop after the batch it is on. What it has taken in stays, and Go on takes it further."""
	_check_manager()
	# The run writes its record with each product, holding it meanwhile (`_hold_run`). This reads it
	# under the same lock, first in a transaction of its own: a read before would make the write
	# below fail as "record has changed since last read" once the product is kept.
	frappe.db.commit()
	status = frappe.db.get_value(RUN, run, "status", for_update=True)
	if status not in ("Waiting", "Running"):
		frappe.throw(
			_("This run is {0}, so there is nothing to stop.").format(_(status or "?")),
			frappe.ValidationError,
		)
	if not _job_is_there(run):
		# Nothing is working on it any more (the site was restarted, say): it stops at once.
		_update(run, status="Stopped", stop_requested=0, finished_on=now_datetime())
		return "Stopped"
	_update(run, stop_requested=1)
	return "Stop asked for"


@frappe.whitelist(methods=["POST"])
def go_on(run):
	"""Take a stopped or failed run further, from the product after the last one it looked at."""
	_check_manager()
	doc = frappe.db.get_value(RUN, run, ["status", "external_instance"], as_dict=True)
	if not doc or doc.status not in ("Stopped", "Failed"):
		frappe.throw(
			_("Only a stopped or failed run can be taken further. This one is {0}.").format(
				_((doc or {}).get("status") or "?")
			),
			frappe.ValidationError,
		)
	_refuse_a_second_run(doc.external_instance, but=run)
	_update(run, status="Waiting", stop_requested=0, error=None, finished_on=None)
	_enqueue(run)
	return "Started"


def _pim_takes_imports():
	"""True when this site's PIM marks imported products and links their items (cetech_pim, lane 3)."""
	try:
		from cetech_pim.api import imported
	except ImportError:
		return False
	return hasattr(imported, "take_in_item") and frappe.get_meta(MODEL).has_field("imported_state")


def _enqueue(run):
	frappe.enqueue(
		"cetech_commerce_bridge.woocommerce.take_in_imported.run_take_in",
		queue="long",
		timeout=8 * 3600,
		job_id=_job_id(run),
		enqueue_after_commit=True,
		run=run,
	)


def _job_id(run):
	return f"bridge_take_in::{run}"


def _job_is_there(run):
	try:
		from frappe.utils.background_jobs import is_job_enqueued

		return bool(is_job_enqueued(_job_id(run)))
	except Exception:
		return True


def _refuse_a_second_run(store, but=None):
	for other in frappe.get_all(
		RUN, filters={"external_instance": store, "status": ("in", ("Waiting", "Running"))}, pluck="name"
	):
		if other != but and _job_is_there(other):
			frappe.throw(
				_(
					"A take-in of this store is already under way ({0}). Wait for it to finish, or stop it. If the server was started again a moment ago, press once more in two minutes: until then the take-in that it ended still counts as under way."
				).format(other),
				frappe.ValidationError,
			)


# The run
# -------


def run_take_in(run, client=None, commit=True, batch_size=None):
	"""Take the holding list in, a batch at a time, from where the run stands. Returns its status."""
	doc = frappe.db.get_value(
		RUN,
		run,
		["external_instance", "with_pictures", "batch_size", "last_store_product", *COUNTS],
		as_dict=True,
	)
	store = doc.external_instance
	counts = {key: cint(doc.get(key)) for key in COUNTS}
	size = cint(batch_size or doc.batch_size or BATCH_SIZE)
	cursor = doc.last_store_product or ""
	_update(run, status="Running", shop_products=_shop_product_count(store))
	_save(commit)
	context = frappe._dict(
		store=store, run=run, counts=counts, client=None, with_pictures=cint(doc.with_pictures)
	)
	finished = False
	try:
		if context.with_pictures:
			context.client = client or ReadOnlyClient(store)
		while True:
			# Read the stop flag, then end that transaction at once (as the import does): a
			# transaction that has read the run may not write it after a Manager asked to stop.
			stop = cint(frappe.db.get_value(RUN, run, "stop_requested"))
			_save(commit)
			if stop:
				break
			rows = _next_rows(store, cursor, size)
			if not rows:
				finished = True
				break
			context.lines = _map_lines(store)
			context.batch = None
			for row in rows:
				# First the product's pictures, while nothing is written: a picture can take a
				# minute to come, and nothing of the PIM may wait on it (its code counters above all).
				context.pictures = _read_pictures(_pictures_wanted(row, context), context)
				_save(commit)
				# Then the product in a transaction of its own, with the run's numbers and the last
				# product looked at, so that Go on starts after the last product kept.
				_hold_run(run)
				_one_product(row, context)
				cursor = row.name
				if context.batch and context.batch.item_count != len(context.batch.items):
					_finish_batch(context.batch)
				_update(run, last_store_product=cursor, **counts)
				_save(commit)
	except Exception as exc:
		if not commit:
			raise
		frappe.db.rollback()
		# After the rollback, so that it stays: the Error Log is written in the same transaction.
		frappe.log_error(title=f"Take-in {run} stopped", reference_doctype=RUN, reference_name=run)
		_update(run, status="Failed", error=f"{type(exc).__name__}: {exc}"[:500])
		_save(commit)
		return "Failed"
	_update(
		run,
		status="Finished" if finished else "Stopped",
		stop_requested=0,
		finished_on=now_datetime(),
		last_store_product=cursor,
		**counts,
	)
	_save(commit)
	return "Finished" if finished else "Stopped"


def _hold_run(run):
	"""Lock the run's record first in a product's transaction, so that its numbers can be written last.

	The database refuses a write to a record that another person changed after the transaction
	first read something ("record has changed since last read"). Locked first, the run's record
	cannot change meanwhile: a Manager's Stop waits for the product (a second or two).
	"""
	frappe.db.sql(f"select name from `tab{RUN}` where name = %s for update", run)


def _next_rows(store, cursor, size):
	return frappe.db.sql(
		f"""select name, title, kind, store_id, sku, external_instance, intake_state, match_status,
			matched_doctype, matched_record, matched_by, possible_matches, suggestion, suggested_model,
			content_hash, taken_in_hash, permalink, store_status
		from `tab{PRODUCT}`
		where external_instance = %(store)s and kind != 'Variation' and gone_from_store = 0
			and name > %(cursor)s
		order by name asc
		limit %(size)s""",
		{"store": store, "cursor": cursor, "size": size},
		as_dict=True,
	)


def _shop_product_count(store):
	return frappe.db.count(
		PRODUCT, {"external_instance": store, "kind": ("!=", "Variation"), "gone_from_store": 0}
	)


def _one_product(row, context):
	"""Decide one main product, write what it needs, and count it once."""
	context.counts["looked_at"] += 1
	counted = dict(context.counts)
	had_batch = bool(context.batch)
	savepoint = f"bridge_take_in_{hashlib.sha1(row.name.encode()).hexdigest()[:12]}"
	frappe.db.savepoint(savepoint)
	try:
		outcome = _decide(row, context)
	except Exception as exc:
		frappe.db.rollback(save_point=savepoint)
		# Nothing of this product is left: not its counts, not its line in the batch, not the
		# batch itself when it was made for this product.
		context.counts.update(counted)
		if not had_batch:
			context.batch = None
		elif context.batch:
			context.batch.items = [i for i in context.batch.items if i.store_product != row.name]
		if isinstance(exc, frappe.ValidationError | frappe.PermissionError | CannotTakeIn):
			said = _plain(exc)
		else:
			said = _(
				"something unexpected went wrong, which is kept in the Error Log for whoever looks after the site."
			)
			frappe.log_error(
				title=f"Take-in of {row.name}", reference_doctype=PRODUCT, reference_name=row.name
			)
		_held_back(
			context,
			row,
			COULD_NOT,
			row.title,
			_("It could not be taken in: {0} Put it right, and the next run takes it in.").format(said),
		)
		outcome = "held_back"
	context.counts[outcome] += 1
	return outcome


def _model_of(row, context):
	"""The PIM product that carries this store product's number, if any."""
	return frappe.db.get_value(
		MAPPING,
		{
			"external_instance": context.store,
			"external_entity_type": "product",
			"external_id": row.store_id,
			"internal_doctype": MODEL,
		},
		"internal_name",
	)


def _decide(row, context):
	model = _model_of(row, context)
	state = row.intake_state or WAITING
	if model:
		if state == TAKEN_IN_AS_IMPORTED:
			_fetch_later(row, model, context)
			return _compare_with_store(row, model, context)
		_close_possibly_in_pim(row, state, context)
		return "already_in_pim"
	if state == LEFT_FOR_LATER:
		return "left_for_later"
	if state != WAITING:
		_close_possibly_in_pim(row, state, context)
		return "already_in_pim"
	if row.kind in ("Grouped", "External"):
		_held_back(
			context,
			row,
			NOT_SINGLE,
			row.kind,
			_(
				"At the store this is a {0} product, which sells other products or a product elsewhere, not one of its own, so it was not taken in. Decide whether it is a product in the PIM; if it is, a PIM Editor adds it."
			).format(_(row.kind).lower()),
		)
		return "held_back"
	status = store_status(row)
	if status != PUBLISHED:
		_held_back(context, row, NOT_PUBLISHED, status_in_words(status), not_published_reason(status))
		return "held_back"
	possibly = possibly_in_pim(row)
	if possibly:
		models, written, reason = possibly
		_held_back(context, row, POSSIBLY_IN_PIM, written, reason, pim_product=models[0])
		return "held_back"
	record = json.loads(frappe.db.get_value(PRODUCT, row.name, "store_record") or "{}")
	plan = _plan(row, record, context)
	if not plan:
		return "held_back"
	_make(row, record, plan, context)
	_close_held_back(row, context)
	return "taken_in"


def store_status(row):
	"""The product's status at the store ("publish", "pending", "draft", "private", "future").

	From the holding list; for a line kept before it had the status, from the store's record.
	"""
	status = row.get("store_status")
	if not status:
		record = json.loads(frappe.db.get_value(PRODUCT, row.name, "store_record") or "{}")
		status = str(record.get("status") or "")
	return (status or "").strip().lower()


def status_in_words(status):
	"""A store's status as WooCommerce shows it in its own screens."""
	words = {
		"pending": _("Pending review"),
		"draft": _("Draft"),
		"auto-draft": _("Draft"),
		"private": _("Private"),
		"future": _("Scheduled"),
		"trash": _("In the bin"),
	}
	return words.get(status) or status or _("No status")


def not_published_reason(status):
	"""Why a product the shop has not published was not taken in, and what to do."""
	if status:
		why = _(
			"At the store this product is marked {0}, not published, so it was not taken in: Take in as imported takes in only products the shop has published."
		).format(status_in_words(status))
	else:
		# Not "marked no status" (review of 0.13.3, finding 9).
		why = _(
			"At the store this product has no status, so it was not taken in: Take in as imported takes in only products the shop has published."
		)
	return " ".join(
		(
			why,
			_(
				"If it is to be sold, whoever looks after the shop publishes it there; then a PIM Manager or System Manager presses Bring in products on the Store Connection, and the next run of Take in as imported takes it in. If it is not to be sold, nothing needs doing."
			),
		)
	)


def possibly_in_pim(row):
	"""What says the PIM may already have this store product: (its PIM products, what the store has, why), or None.

	The holding list's own match, by SKU or by the store's number, of the product or of one of its
	choices, and the suggestion of Suggest matches. Taking such a product in would make it a second
	time (review of 4 Dec 2026, finding 4), so it is held back until a person decides.
	`row` needs the store product's name, title, SKU, match and suggestion.
	"""
	models, written, found = [], [], []
	for one in [row, *_matched_choices(row)]:
		if one.match_status == MATCHED and one.matched_record:
			these = _models_of([(one.matched_doctype, one.matched_record)])
		elif one.match_status == MORE_THAN_ONE:
			these = _models_of(_pairs(one.possible_matches))
		else:
			continue
		if not these:
			continue  # it pointed at something no longer in the PIM
		models.extend(model for model in these if model not in models)
		named = _models_in_words(these)
		if one.sku:
			written.append(one.sku)
		if not one.sku:
			found.append(_("its number at the store is kept in the PIM, on {0}").format(named))
		elif one.name != row.name:
			found.append(
				_("the SKU of one of its choices at the store, {0}, is in the PIM, on {1}").format(
					one.sku, named
				)
			)
		elif one.match_status == MORE_THAN_ONE and len(_pairs(one.possible_matches)) == 1:
			# One record and still no match: the SKU is another company's (woocommerce/shop_skus.py).
			found.append(
				_("its SKU at the store, {0}, is another company's own SKU for {1}").format(one.sku, named)
			)
		elif one.match_status == MORE_THAN_ONE:
			found.append(
				_("its SKU at the store, {0}, is in the PIM more than once, on {1}").format(one.sku, named)
			)
		else:
			found.append(_("its SKU at the store, {0}, is in the PIM, on {1}").format(one.sku, named))
	suggested = row.suggestion in (SAME, POSSIBLY) and _models_of([(MODEL, row.suggested_model)])
	if suggested:
		if suggested[0] not in models:
			models.append(suggested[0])
		named = _models_in_words(suggested)
		if row.suggestion == SAME:
			found.append(_("Suggest matches found it to be {0}").format(named))
		else:
			found.append(_("Suggest matches found it may be {0}").format(named))
	if not found:
		return None
	button = (
		_("Confirm the suggested PIM product")
		if suggested and models == suggested
		else _("Match to another PIM product")
	)
	reason = _(
		"The PIM may already have this product: {0}. It was not taken in, so that the PIM does not have it twice. If it is the same product, a PIM Manager matches it in Store Products: open it and choose Intake > {1}. If it is a different product, take it in there with Intake > Take in as new."
	).format("; ".join(found), button)
	return models, "; ".join(dict.fromkeys(written)) or row.title, reason


def _matched_choices(row):
	"""The choices (variations) of a store product that the holding list matched to something in the PIM."""
	return frappe.get_all(
		PRODUCT,
		filters={
			"parent_product": row.name,
			"gone_from_store": 0,
			"match_status": ("in", (MATCHED, MORE_THAN_ONE)),
		},
		fields=["name", "sku", "match_status", "matched_doctype", "matched_record", "possible_matches"],
		order_by="name asc",
	)


def _pairs(text):
	"""The records of "More Than One Possible", as the holding list writes them ("PIM SKU: PIM-SKU-00001")."""
	pairs = []
	for line in (text or "").splitlines():
		doctype, _colon, name = line.partition(": ")
		if name.strip():
			pairs.append((doctype.strip(), name.strip()))
	return pairs


def _models_of(pairs):
	"""The PIM products these records belong to: a PIM product, an item (SKU) or a listing (offer)."""
	models = []
	for doctype, name in pairs:
		model = None
		if not name:
			continue
		if doctype == MODEL:
			model = name if frappe.db.exists(MODEL, name) else None
		elif doctype == SKU:
			model = frappe.db.get_value(SKU, name, "product_model")
		elif doctype == OFFER:
			sku = frappe.db.get_value(OFFER, name, "sku")
			model = frappe.db.get_value(SKU, sku, "product_model") if sku else None
		if model and model not in models:
			models.append(model)
	return models


def _models_in_words(models):
	"""PIM products by name and code: "Garden Rake (PIM-PM-00012)", at most five, then how many more."""
	names = [
		f"{frappe.db.get_value(MODEL, model, 'product_name') or model} ({model})" for model in models[:5]
	]
	if len(models) > 5:
		names.append(_("and {0} more").format(len(models) - 5))
	return ", ".join(names)


def _close_possibly_in_pim(row, state, context):
	"""A person has decided about a product held back as possibly in the PIM: its line is closed."""
	_close(
		{"store_product": row.name, "what_kind": POSSIBLY_IN_PIM, "state": "Open"},
		_("A person has decided since: the store product is now {0}. Closed by take-in run {1}.").format(
			_(state), context.run
		),
	)


# Planning one product
# --------------------


def _map_lines(store):
	"""Every line of The Map for a store, by kind and store key, read once for a batch."""
	lines = {"Category": {}, "Attribute": {}, "Brand": {}}
	for line in frappe.get_all(
		LINE,
		filters={"external_instance": store},
		fields=[
			"name",
			"kind",
			"shop_key",
			"shop_name",
			"state",
			"pim_family",
			"pim_category",
			"pim_attribute",
			"brand",
		],
	):
		lines.setdefault(line.kind, {})[line.shop_key] = line
	return lines


def _plan(row, record, context):
	"""What the product becomes. None when it is held back, which `_held_back` has listed."""
	lines = context.lines
	notes = []
	family, category, family_line, extra, kept = _categories(record, lines["Category"])
	if not family:
		kind, written, reason, map_line = category_hold(record, lines["Category"])
		_held_back(context, row, kind, written, reason, map_line=map_line)
		return None
	category = category or (extra.pop(0) if extra else None)
	extra = [name for name in dict.fromkeys(extra) if name != category]
	if kept:
		notes.append(
			(
				CATEGORY_KEPT,
				", ".join(_clean(entry.get("name")) for entry, _line in kept),
				_(
					"The store also puts it in these categories, which are not mapped in The Map, so the product is not in them in the PIM. Map them, and add the product to their PIM categories by hand."
				),
				next((line.name for _entry, line in kept if line), None),
			)
		)

	brand = None
	store_brands = record.get("brands") or []
	for entry in store_brands:
		line = lines["Brand"].get(str(entry.get("id")))
		if line and line.state == "Mapped" and line.brand:
			brand = line.brand
			break
	if store_brands and not brand:
		line = lines["Brand"].get(str(store_brands[0].get("id")))
		notes.append(
			(
				BRAND_NOT_MAPPED,
				", ".join(_clean(entry.get("name")) for entry in store_brands),
				brand_reason(line.brand if line and line.state == "Suggested" else None),
				line.name if line else None,
			)
		)

	# The store's name, whole: what is in brackets or after a dash is often the size or colour
	# ("Wall Plug (M12) - 1pcs"). Staff refine names in the PIM (Frank, 5 Dec 2026).
	whole_name = _clean(record.get("name") or row.title)
	name = cut_at_a_word(whole_name, NAME_LENGTH)
	if not name:
		_held_back(
			context,
			row,
			COULD_NOT,
			row.store_id,
			_("It has no name at the store. Give it a name there, then run the take-in again."),
		)
		return None
	if len(whole_name) > NAME_LENGTH:
		notes.append(
			(
				TEXT_KEPT,
				whole_name,
				_(
					"The store's name is longer than the PIM takes for a product's name and title ({0} letters), so both were cut, between two words. The whole name is here: read the name in the PIM, and change it there if it reads badly."
				).format(NAME_LENGTH),
				None,
			)
		)
	if frappe.db.exists(MODEL, {"product_name": name, "product_family": family}):
		# Two store products of one name in one family (the PIM takes one): the second keeps the
		# whole name and carries its number at the store in brackets after it.
		number = f" ({row.store_id})"
		named = cut_at_a_word(name, NAME_LENGTH - len(number)) + number
		notes.append(
			(
				NAME_CHANGED,
				name,
				_(
					"Another product of the family is already called {0}, and a family has one product of a name, so this one was named {1}, with its number at the store. Give it a name of its own, or, if the two are one product, keep one."
				).format(name, named),
				family_line.name,
			)
		)
		name = named
	return frappe._dict(
		name=name,
		title=cut_at_a_word(whole_name, NAME_LENGTH),
		family=family,
		category=category,
		extra_categories=extra,
		brand=brand,
		notes=notes,
		sold=_plan_items(row, record, family, context),
	)


def cut_at_a_word(text, length):
	"""The text, or as much of it as fits in `length` letters, cut between two words where it can be."""
	text = (text or "").strip()
	if len(text) <= length:
		return text
	head = text[: length + 1]
	# No space to cut at: the first `length` letters (review of 0.13.3: it gave one letter more).
	cut = head.rsplit(" ", 1)[0].rstrip(" ,;:-") if " " in head else ""
	return cut if len(cut) >= length // 2 else text[:length].strip()


def _categories(record, category_lines):
	"""The product's family, category and further categories from its categories' Mapped lines.

	Returns (family, category, the line that gave the family, further PIM categories, the
	store's categories not used, each with its line or None).
	"""
	family = category = family_line = None
	extra, kept = [], []
	for entry in record.get("categories") or []:
		line = category_lines.get(str(entry.get("id")))
		mapped = line if line and line.state == "Mapped" else None
		if mapped and mapped.pim_family and not family:
			family, family_line = mapped.pim_family, mapped
			category = mapped.pim_category
		elif mapped and mapped.pim_category:
			extra.append(mapped.pim_category)
		else:
			kept.append((entry, line))
	return family, category, family_line, extra, kept


def category_hold(record, category_lines):
	"""Why a product whose categories give it no PIM family is held back.

	Returns (what kind, as written at the store, the reason, the map line). The map line is the
	line of its categories that a PIM Manager puts right, so that the line's page finds the
	product (Products held back for this line); a line left out comes last.
	"""
	entries = record.get("categories") or []
	if not entries:
		return (
			NO_CATEGORY,
			_("none"),
			_(
				"The store puts this product in no category, so the PIM cannot tell its family. Whoever looks after the shop puts it in a category there; once the store has been read again, the next run takes it in. Or a PIM Editor adds it to the PIM by hand."
			),
			None,
		)
	lines = [category_lines.get(str(entry.get("id"))) for entry in entries]
	lines = [line for line in lines if line]
	map_line = next((line.name for line in lines if line.state != "Leave Out"), None)
	if not map_line and lines:
		map_line = lines[0].name
	return CATEGORY_NOT_MAPPED, _category_names(record), _category_reason(record, category_lines), map_line


def brand_reason(suggested=None):
	"""Why a product came in without a brand, who puts it right, and how."""
	if suggested:
		return _(
			"The store's brand is not mapped to an ERPNext Brand in The Map, so the product has no brand in the PIM yet. The Map suggests the brand {0}: a PIM Manager confirms it there. Then a PIM Editor chooses the brand on the product."
		).format(suggested)
	return _(
		"The store's brand is not mapped to an ERPNext Brand in The Map, so the product has no brand in the PIM yet. A PIM Manager maps it there (where ERPNext has no such brand yet, whoever looks after ERPNext adds it first). Then a PIM Editor chooses the brand on the product."
	)


def _category_names(record):
	return ", ".join(_clean(entry.get("name")) for entry in record.get("categories") or [])


def _category_reason(record, lines):
	said = []
	for entry in record.get("categories") or []:
		line = lines.get(str(entry.get("id")))
		name = _clean(entry.get("name"))
		if not line:
			said.append(_("{0} is not in The Map yet (Update the map, on the Store Connection)").format(name))
		elif line.state == "Suggested":
			suggestion = (
				frappe.db.get_value("PIM Product Family", line.pim_family, "family_name")
				if line.pim_family
				else None
			)
			said.append(
				_("{0} is suggested as the family {1}, which a PIM Manager has not confirmed yet").format(
					name, suggestion
				)
				if suggestion
				else _("{0} is suggested, with no family, and not confirmed yet").format(name)
			)
		elif line.state == "Leave Out":
			said.append(_("{0} is left out of The Map").format(name))
		elif line.state == "Mapped":
			said.append(_("{0} is in The Map with a PIM category but no PIM family").format(name))
		else:
			said.append(_("{0} is not mapped yet").format(name))
	return _(
		"Not taken in: a product needs a PIM family, and none of its categories gives it one. {0}. A PIM Manager chooses the PIM family on one of these lines in The Map, or confirms its suggestion; the next run of Take in as imported then takes the product in."
	).format("; ".join(said))


def _plan_items(row, record, family, context):
	"""One planned item for each item the store sells, with its values and the codes to try."""
	from cetech_pim.api import family_variant_dimensions

	dimensions = family_variant_dimensions(family)
	attributes = {
		key: line.pim_attribute
		for key, line in context.lines["Attribute"].items()
		if line.state == "Mapped" and line.pim_attribute
	}
	variable = row.kind == "Variable"
	if variable:
		variations = frappe.get_all(
			PRODUCT,
			filters={"parent_product": row.name, "gone_from_store": 0},
			fields=["name", "store_id", "store_record", "title"],
		)
		variations.sort(key=lambda v: cint(v.store_id) or 0)
		items = [(v.name, v.store_id, json.loads(v.store_record or "{}")) for v in variations]
	else:
		items = [(None, row.store_id, record)]
	planned, missing = [], {}
	for line_name, store_id, item in items:
		values, unread = {}, []
		for dimension in dimensions:
			text = _shop_value(item, attributes, dimension.attribute, single=not variable)
			if text is None:
				missing[dimension.attribute] = dimension.attribute_name
				continue
			try:
				values[dimension.attribute] = read_value(dimension, text)
			except CannotTakeIn as reason:
				unread.append((f"{dimension.attribute_name}: {_clean(text)}", str(reason)))
		written = _choices_as_written(item) if variable else ""
		sku, _inherited = own_sku(item, record if variable else None)
		name = _clean(item.get("name")) or _clean(row.title)
		planned.append(
			frappe._dict(
				store_product=line_name,
				store_id=store_id,
				typed=values,
				label=(written or str(store_id))[:NAME_LENGTH] if variable and not values else None,
				written=written,
				codes=[code for code in (sku, store_id) if code],
				unread=unread,
				name=name,
				# A store names a variation by its choices alone ("Gold": every one of the staging
				# shop's 4,802), so it is compared with an Item by its product's name and its own.
				whole_name=_clean(f"{record.get('name') or row.title} {name}") if variable else name,
			)
		)
	return frappe._dict(entries=planned, missing=missing, dimensions=dimensions, variable=variable)


def _choices_as_written(item):
	return ", ".join(
		f"{_clean(a.get('name'))}: {_clean(a.get('option'))}"
		for a in item.get("attributes") or []
		if a.get("option")
	)


# Making one product
# ------------------


def taken_in_fingerprint(record):
	"""A fingerprint of what the take-in reads from a store's record, and nothing else."""
	from cetech_pim.api import canonical_json

	part = {key: record.get(key) for key in TAKEN_IN_KEYS}
	part["categories"] = sorted(str(entry.get("id")) for entry in record.get("categories") or [])
	part["brands"] = sorted(str(entry.get("id")) for entry in record.get("brands") or [])
	pictures = [image.get("src") for image in record.get("images") or [] if image]
	if record.get("image"):
		pictures.append((record.get("image") or {}).get("src"))
	part["pictures"] = pictures
	part["facts"] = store_facts(record)
	return hashlib.sha256(canonical_json(part).encode("utf-8")).hexdigest()


def store_facts(record):
	"""The store's own product fields that hold a value, as (label, value) in a fixed order."""
	meta = {
		str(row.get("key")): row.get("value")
		for row in record.get("meta_data") or []
		if isinstance(row, dict)
	}
	facts = []
	for key, label in STORE_FACT_FIELDS.items():
		value = meta.get(key)
		if value not in (None, "", [], {}, False):
			facts.append((label, _clean(value if isinstance(value, str) else json.dumps(value))))
	return facts


def _fingerprints_of_variations(parent):
	return {
		row.name: taken_in_fingerprint(json.loads(row.store_record or "{}"))
		for row in frappe.get_all(
			PRODUCT,
			filters={"parent_product": parent},
			fields=["name", "store_record"],
		)
	}


def _make(row, record, plan, context):
	from cetech_pim.api import mark_imported

	made = []
	model = frappe.get_doc(
		{
			"doctype": MODEL,
			"product_name": plan.name,
			"product_family": plan.family,
			"primary_category": plan.category,
			"additional_categories": [{"category": name} for name in plan.extra_categories],
			"brand": plan.brand,
			"lifecycle_status": "Draft",
		}
	).insert()
	made.append(f"{MODEL}: {model.name}")
	mark_imported(model.name, context.store)
	mapping = record_external_identity(context.store, MODEL, model.name, row.store_id, "product")
	made.append(f"{MAPPING}: {mapping.name}")
	batch = _batch(context)
	notes = list(plan.notes)
	_text(model.name, record, plan, made, notes)
	# With pictures they are read now; without, their addresses are kept for a later run.
	_pictures(model.name, row, record, made, notes, context)
	_items(row, model.name, plan, made, notes, context)
	for kind, written, reason, map_line in notes:
		_note(
			context, row, kind, written, reason, pim_product=model.name, map_line=map_line, batch=batch.name
		)
	_remember(batch, row, model.name, mapping.name, made)
	values = {
		"match_status": MATCHED,
		"matched_doctype": MODEL,
		"matched_record": model.name,
		"matched_by": _("Taken in as imported by {0} in intake batch {1}").format(
			frappe.session.user, batch.name
		),
		"possible_matches": None,
		"intake_state": TAKEN_IN_AS_IMPORTED,
		"intake_batch": batch.name,
		"taken_in_hash": taken_in_fingerprint(record),
	}
	frappe.db.set_value(PRODUCT, row.name, values)
	# Every variation the store has now is taken in with its product, whether or not it got an item.
	gone = set(
		frappe.get_all(PRODUCT, filters={"parent_product": row.name, "gone_from_store": 1}, pluck="name")
	)
	for name, fingerprint in _fingerprints_of_variations(row.name).items():
		if name in gone:
			continue
		frappe.db.set_value(
			PRODUCT,
			name,
			{"intake_state": TAKEN_IN_AS_IMPORTED, "intake_batch": batch.name, "taken_in_hash": fingerprint},
			update_modified=False,
		)


def _text(model, record, plan, made, notes):
	from cetech_pim.api import add_store_text_as_evidence, plain_text

	facts = store_facts(record)
	if facts:
		said = "\n".join(f"{label}: {value}" for label, value in facts)
		notes.append(
			(
				TEXT_KEPT,
				said[:2000],
				_(
					"The store keeps these facts about the product in fields of its own, which the PIM has no place for yet. They are kept here as the store wrote them; an Editor puts each where it belongs (a benefit, a document, the description)."
				),
				None,
			)
		)
	locale = frappe.db.get_single_value("PIM Settings", "primary_locale")
	if not locale:
		return
	# Plain text without the store's HTML codes ("&#8217;", "&amp;"); the long description as the
	# store wrote it, without WordPress's block markers.
	short = plain_words(plain_text(record.get("short_description")))
	long = without_block_markers(record.get("description"))
	slug = ""
	written_slug = unquote(str(record.get("slug") or ""))
	if written_slug:
		slug, cut = web_path(written_slug)
		if cut:
			# The PIM keeps a web path of at most 140 letters: cut at a hyphen, and say so.
			notes.append((TEXT_KEPT, written_slug, cut_web_path_reason(slug), None))
		if slug and frappe.db.exists(CONTENT, {"slug_key": f"{locale}|{slug}"}):
			notes.append((TEXT_KEPT, written_slug, web_path_reason(slug), None))
			slug = ""
		elif not slug:
			notes.append((TEXT_KEPT, written_slug, web_path_reason(None), None))
	frappe.db.savepoint("bridge_take_in_text")
	try:
		content = frappe.get_doc(
			{
				"doctype": CONTENT,
				"product_model": model,
				"locale": locale,
				"title": plan.title,
				"short_description": short or None,
				"long_description": long or None,
				"slug": slug or None,
			}
		).insert()
	except frappe.ValidationError as exc:
		frappe.db.rollback(save_point="bridge_take_in_text")
		notes.append(
			(
				TEXT_KEPT,
				plan.title,
				_(
					"The store's text could not be put on the product ({0}). It is kept with the store product; add the text by hand."
				).format(_plain(exc)),
				None,
			)
		)
		return
	made.append(f"{CONTENT}: {content.name}")
	store_text = "\n\n".join(
		part
		for part in (
			plan.title,
			short,
			plain_words(plain_text(long)),
			*(f"{label}: {value}" for label, value in facts),
		)
		if part
	)
	try:
		if add_store_text_as_evidence(model, store_text, source=record.get("permalink")):
			# The batch names it, so that its undo removes it before the product (PIM 0.20).
			evidence = frappe.db.get_value(
				EVIDENCE, {"product_model": model}, "name", order_by="creation desc"
			)
			if evidence:
				made.append(f"{EVIDENCE}: {evidence}")
	except Exception as exc:
		notes.append(
			(
				TEXT_KEPT,
				plan.title,
				_("The store's text could not be kept as evidence for write-ups: {0}").format(_plain(exc)),
				None,
			)
		)


def without_block_markers(text):
	"""A long description without WordPress's block markers, its content kept as written.

	WordPress's block editor writes how it lays the text out into the text itself, as comments
	(`<!-- wp:heading {"level":3} -->`, `<!-- /wp:heading -->`), and the shop's formatting wraps
	each in a paragraph of its own (`<p><!-- wp:heading --></p>`). Seen in 1,698 of the staging
	shop's products, 5 Dec 2026. The markers and those empty paragraphs go; nothing else. At the
	ends of a list the formatting leaves half a paragraph round a marker: a closing tag that
	closes nothing (`<ul><!-- wp:list-item --></p>`) or an opening one never closed
	(`<p><!-- /wp:list-item --></ul>`). That half goes with its marker; left in, the PIM kept it
	as an empty paragraph, at the top or the bottom of each list (1,077 of the 1,698).
	"""
	text = WRAPPED_BLOCK_MARKERS.sub("", str(text or ""))
	text = MARKER_AND_STRAY_P.sub(r"\1", text)
	text = UNCLOSED_P_OF_MARKERS.sub("", text)
	text = BLOCK_MARKER.sub("", text)
	return re.sub(r"\n{3,}", "\n\n", text).strip()


def web_path(written):
	"""The store's web path for a product as the PIM's web path (`slug`): (web path, was it cut).

	"" when the PIM cannot make one of it (no letter or digit it takes).
	"""
	from cetech_pim.api import normalize_slug

	try:
		slug = normalize_slug(written)
	except frappe.ValidationError:
		return "", False
	if len(slug) <= NAME_LENGTH:
		return slug, False
	# Cut at a hyphen, as a name is cut at a space; with none in the first half, at the limit.
	head = slug[: NAME_LENGTH + 1]
	cut = head.rsplit("-", 1)[0].strip("-") if "-" in head else ""
	return (cut if len(cut) >= NAME_LENGTH // 2 else slug[:NAME_LENGTH].strip("-")), True


def cut_web_path_reason(slug):
	return _(
		"The store's web path for it is longer than the PIM takes in a web path ({0} letters), so it was cut to {1}."
	).format(NAME_LENGTH, slug)


def web_path_reason(taken):
	"""Why the text has no web path (`slug`): another product's text has it, or the PIM cannot use it."""
	if taken:
		return _(
			"Another product's text already has the web path {0}, and no two products can have the same one. Give this product's text a web path of its own by hand."
		).format(taken)
	return _(
		"The store's web path for it has no letter or digit the PIM can use in a web path, which takes small letters and digits joined by hyphens. Give the text a web path by hand."
	)


def _picture_addresses(row, record):
	"""The store's picture addresses for a product: its own, then its variations'. Each once."""
	addresses = []
	for image in record.get("images") or []:
		if image.get("src") and image["src"] not in addresses:
			addresses.append(image["src"])
	variation_pictures = frappe.db.sql(
		f"select store_record from `tab{PRODUCT}` where parent_product = %s and gone_from_store = 0 order by name",
		row.name,
	)
	for (text,) in variation_pictures:
		image = (json.loads(text or "{}").get("image")) or {}
		if image.get("src") and image["src"] not in addresses:
			addresses.append(image["src"])
	return addresses


def _pictures(model, row, record, made, notes, context):
	"""The product's pictures, or their addresses kept for a later run when they cannot be read now."""
	addresses = _picture_addresses(row, record)
	if len(addresses) > MOST_PICTURES:
		notes.append(
			(
				PICTURE_NOT_TAKEN_IN,
				"\n".join(addresses[MOST_PICTURES:])[:2000],
				_(
					"The store has more pictures of it than the take-in brings in ({0}); these were left at the store."
				).format(MOST_PICTURES),
				None,
			)
		)
		addresses = addresses[:MOST_PICTURES]
	if not addresses:
		return
	if not context.client:
		notes.append(
			(
				PICTURES_NOT_FETCHED,
				"\n".join(addresses),
				_(
					"This run was started without pictures. The store's picture addresses are kept here, and the next run with pictures fetches them."
				),
				None,
			)
		)
		return
	later = _fetch_pictures(model, addresses, made, notes, context)
	if later:
		notes.append((PICTURES_NOT_FETCHED, "\n".join(later), _later_reason(later), None))


def _fetch_pictures(model, addresses, made, notes, context):
	"""Read and place each picture. Returns the addresses to try again later, each with why."""
	from cetech_pim.api import OTHER_PICTURE_ROLE, PRIMARY_IMAGE_ROLE, add_product_picture, has_main_picture

	main = has_main_picture(model)
	later = {}
	for number, address in enumerate(addresses, start=1):
		savepoint = f"bridge_picture_{hashlib.sha1(f'{model}|{address}'.encode()).hexdigest()[:12]}"
		frappe.db.savepoint(savepoint)
		before = len(made)
		try:
			picture = _picture_read(context, address)
			ending = PICTURE_TYPES[picture.kind]
			saved = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": _picture_file_name(picture.file_name, ending, model, number),
					"attached_to_doctype": MODEL,
					"attached_to_name": model,
					"content": picture.content,
					"is_private": 1,
					"decode": False,
				}
			).insert(ignore_permissions=True)
			made.append(f"File: {saved.name}")
			placed = add_product_picture(
				model, saved.name, OTHER_PICTURE_ROLE if main else PRIMARY_IMAGE_ROLE
			)
			made.append(f"PIM Media Asset: {placed['media_asset']}")
			made.append(f"PIM Product Media: {placed['product_media']}")
			main = True
			context.counts["pictures_taken"] += 1
		except (StoreUnreachable, StoreRefused, frappe.ValidationError) as exc:
			frappe.db.rollback(save_point=savepoint)
			del made[before:]
			context.counts["pictures_not_taken"] += 1
			if _worth_trying_again(exc):
				later[address] = _picture_problem(exc)
				continue
			notes.append(
				(
					PICTURE_NOT_TAKEN_IN,
					address,
					_(
						"This picture could not be taken in from the store ({0}). Add it by hand if it is wanted."
					).format(_picture_problem(exc)),
					None,
				)
			)
	return later


def _later_reason(later):
	"""`later` is address to why, as `_fetch_pictures` gives it."""
	said = sorted(set(later.values()) - {""})
	return _(
		"These pictures could not be read from the store now ({0}). Their addresses are kept here, and the next run with pictures fetches them; nothing is made twice."
	).format("; ".join(said)[:300] or _("no answer"))


def _picture_problem(exc):
	"""Why a picture could not be read, in words rather than the name of an error."""
	if isinstance(exc, NotReadInThisRun):
		return _("not read before the product was written")
	if isinstance(exc, StoreUnreachable):
		if "SSL" in str(exc):
			return _("the address could not be checked as safe: its certificate was not accepted")
		return _("the store did not answer")
	if isinstance(exc, StoreRefused) and exc.status in (429, 500, 502, 503, 504):
		return _("the store was busy")
	if isinstance(exc, StoreRefused) and 400 <= exc.status < 500:
		return _("the store has no picture at that address")
	if isinstance(exc, StoreRefused) and 300 <= exc.status < 400:
		return _("the store answered with another address instead of the picture")
	return _plain(exc)


def _worth_trying_again(exc):
	"""A store that did not answer, or was busy, may answer later. A refusal of the picture itself will not change."""
	if isinstance(exc, StoreUnreachable):
		return True
	return isinstance(exc, StoreRefused) and exc.status in (429, 500, 502, 503, 504)


def _fetch_later(row, model, context):
	"""For a product taken in before: fetch the pictures kept for later, and keep them with its batch."""
	if not context.client:
		return
	for note, addresses in _kept_for_later(row, model):
		made, found = [], []
		later = _fetch_pictures(model, addresses, made, found, context)
		if not made and not found:
			continue  # nothing could be read again: nothing is written
		_add_to_batch(row, made)
		for kind, written, reason, map_line in found:
			_note(
				context,
				row,
				kind,
				written,
				reason,
				pim_product=model,
				map_line=map_line,
				batch=note.intake_batch,
			)
		_close({"name": note.name}, _("Fetched by take-in run {0}.").format(context.run))
		if later:
			_note(
				context,
				row,
				PICTURES_NOT_FETCHED,
				"\n".join(later),
				_later_reason(later),
				pim_product=model,
				batch=note.intake_batch,
			)


def _kept_for_later(row, model):
	"""The picture addresses kept for a later run on a product taken in before: [(its line, addresses)]."""
	notes = frappe.get_all(
		EXCEPTION,
		filters={"store_product": row.name, "what_kind": PICTURES_NOT_FETCHED, "state": "Open"},
		fields=["name", "written_at_store", "intake_batch"],
		order_by="creation asc",
	)
	# Pictures are added to a product only while it is a draft or being enriched (cetech_pim 0.19).
	if not notes or frappe.db.get_value(MODEL, model, "editorial_state") not in ("Draft", "Enrichment"):
		return []
	return [
		(note, [line.strip() for line in (note.written_at_store or "").split("\n") if line.strip()])
		for note in notes
	]


def _pictures_wanted(row, context):
	"""The picture addresses the writing of this product will need, worked out without writing anything.

	The same decision as `_decide`, in short: a product taken in before wants the pictures kept
	for later; a product about to be taken in wants its own, once a mapped category gives it a family.
	"""
	if not context.client:
		return []
	model = _model_of(row, context)
	if model:
		if (row.intake_state or WAITING) != TAKEN_IN_AS_IMPORTED:
			return []
		return list(dict.fromkeys(address for _note, kept in _kept_for_later(row, model) for address in kept))
	if (row.intake_state or WAITING) != WAITING or row.kind in ("Grouped", "External"):
		return []
	if store_status(row) != PUBLISHED:
		return []
	if possibly_in_pim(row):
		return []
	record = json.loads(frappe.db.get_value(PRODUCT, row.name, "store_record") or "{}")
	if not _categories(record, context.lines["Category"])[0]:
		return []
	return _picture_addresses(row, record)[:MOST_PICTURES]


def _read_pictures(addresses, context):
	"""Read each picture from the store before anything of its product is written: {address: Picture or why not}."""
	read = {}
	for address in addresses:
		try:
			picture = context.client.read_picture(address)
			if picture.kind not in PICTURE_TYPES:
				raise StoreRefused(200, _("it is not a JPG, PNG, WebP or GIF file"))
			_check_readable(picture)
			read[address] = picture
		except (StoreUnreachable, StoreRefused) as exc:
			read[address] = exc
	return read


def _check_readable(picture):
	"""Refuse a picture the site cannot open (Pillow), as Frappe opens a JPG to take off its metadata.

	Without this the File refused it part-way, with an error that held the whole product back on
	every run (review of 4 Dec 2026, finding 9).
	"""
	from frappe.utils.image import strip_exif_data
	from PIL import Image

	try:
		with Image.open(io.BytesIO(picture.content)) as image:
			image.verify()
		if PICTURE_TYPES[picture.kind] == "jpg":
			strip_exif_data(picture.content, "image/jpeg")
	except Exception:
		raise StoreRefused(200, _("the file could not be opened as a picture")) from None


class NotReadInThisRun(StoreUnreachable):
	"""A picture the product wanted that was not read before it was written (its store record changed meanwhile)."""


def _picture_read(context, address):
	"""The picture read for this address before the product was written. Raises why it was not."""
	read = (context.pictures or {}).get(address)
	if read is None:
		raise NotReadInThisRun("NotRead")
	if isinstance(read, Exception):
		raise read
	return read


def _add_to_batch(row, made):
	"""What a later run made for a product goes on the line of the batch that made the product, so its undo removes it."""
	if not made:
		return
	batch = frappe.db.get_value(PRODUCT, row.name, "intake_batch")
	line = frappe.db.get_value(
		"Bridge Intake Batch Item",
		{"parent": batch, "store_product": row.name},
		["name", "created"],
		as_dict=True,
	)
	if line:
		created = "\n".join([line.created or "", *made]).strip()
		frappe.db.set_value(
			"Bridge Intake Batch Item",
			line.name,
			{"created": created, "made_in_words": made_in_words(created)},
		)


def _picture_file_name(written, ending, model, number):
	stem = re.sub(r"[^A-Za-z0-9._-]+", "-", written or "").strip("-.")
	stem = re.sub(r"\.(jpe?g|png|webp|gif)$", "", stem, flags=re.IGNORECASE) or f"{model}-{number}"
	return f"{stem[:100]}.{ending}"


def _items(row, model, plan, made, notes, context):
	items = plan.sold
	for attribute, label in items.missing.items():
		notes.append(
			(
				CHOICE_NOT_READ,
				_choices_as_written_of(row) or _("none"),
				_(
					"The family needs {0} for each item, and no store attribute mapped to {0} in The Map gives it, so the items have no {0} yet. Map the store's attribute for it in The Map, or fill it in on each item."
				).format(label),
				_attribute_line(context, attribute),
			)
		)
	if items.variable and not items.dimensions and items.entries:
		notes.append(
			(
				CHOICE_NOT_READ,
				_choices_as_written_of(row) or _("none"),
				_(
					"The family has no variant dimensions, so what tells the store's choices apart was kept as written, in each item's name. Add the dimensions to the family, or check each item."
				),
				None,
			)
		)
	if items.variable and not items.entries:
		notes.append(
			(
				CHOICE_NOT_READ,
				row.title,
				_(
					"The store gives no choices for this product, so it has no items in the PIM yet. Add them by hand."
				),
				None,
			)
		)
	for item in items.entries:
		for written, reason in item.unread:
			notes.append(
				(
					CHOICE_NOT_READ,
					f"{item.name}: {written}",
					_("{0} It was left empty on the item.").format(reason),
					None,
				)
			)
		result = _one_item(model, item, notes)
		if not result:
			context.counts["items_not_taken_in"] += 1
			continue
		context.counts["items_linked" if result["how"] == "linked" else "items_made"] += 1
		made.append(f"{SKU}: {result['sku']}")
		if result["how"] == "linked":
			_check_item_name(result, item, notes)
		if item.store_product:
			kept = record_external_identity(context.store, SKU, result["sku"], item.store_id, "variation")
			made.append(f"{MAPPING}: {kept.name}")
			frappe.db.set_value(
				PRODUCT,
				item.store_product,
				{
					"match_status": MATCHED,
					"matched_doctype": SKU,
					"matched_record": result["sku"],
					"matched_by": _("Taken in as imported with its product"),
					"possible_matches": None,
				},
			)


def _one_item(model, item, notes):
	"""Add one item; on a refusal of its values, once more without them. None when it cannot be added.

	The PIM's refusals are not told apart by kind, so a refusal counts as one of the values only
	when the item then comes in without them: only then is Choice Not Read listed. A refusal that
	stays without the values (no item group, no stock unit, the PIM not making Items) is listed
	once, as Item Not Taken In (review of 4 Dec 2026, finding 5).
	"""
	from cetech_pim.api import ItemNotTakenIn, take_in_item

	tries = [(item.typed, item.label)]
	if item.typed:
		tries.append(({}, (item.written or str(item.store_id))[:NAME_LENGTH]))
	values_refused = None
	for number, (values, label) in enumerate(tries):
		savepoint = (
			f"bridge_item_{hashlib.sha1(f'{model}|{item.store_id}|{number}'.encode()).hexdigest()[:12]}"
		)
		frappe.db.savepoint(savepoint)
		try:
			result = take_in_item(model, item.codes, variant_values=values or None, variant_label=label)
		except ItemNotTakenIn as exc:
			frappe.db.rollback(save_point=savepoint)
			notes.append((ITEM_NOT_TAKEN_IN, f"{item.name}: {', '.join(item.codes)}", _plain(exc), None))
			return None
		except frappe.ValidationError as exc:
			frappe.db.rollback(save_point=savepoint)
			if number + 1 < len(tries):
				values_refused = exc
				continue
			notes.append(
				(
					ITEM_NOT_TAKEN_IN,
					f"{item.name}: {', '.join(item.codes) or item.store_id}",
					_plain(exc),
					None,
				)
			)
			return None
		if values_refused is not None:
			notes.append(
				(
					CHOICE_NOT_READ,
					f"{item.name}: {item.written}",
					_(
						"Its values could not be kept on the item ({0}), so the item was added with the store's choices as its name. Check it."
					).format(_plain(values_refused)),
					None,
				)
			)
		if result.get("item_disabled"):
			notes.append(
				(
					CHECK_LINKED_ITEM,
					f"{item.name}: {result['erp_item']}",
					_(
						"The item was linked to ERPNext Item {0}, which is disabled in ERPNext. Check whether it is still sold."
					).format(result["erp_item"]),
					None,
				)
			)
		return result
	return None


def _check_item_name(result, item, notes):
	"""A number can be shared by chance: say so when the linked Item's name and the store's have little in common."""
	item_name = frappe.db.get_value("Item", result["erp_item"], "item_name") or ""
	shop, erp = _tokens(item.whole_name), _tokens(item_name)
	if not shop or not erp:
		return
	if 2 * len(shop & erp) / (len(shop) + len(erp)) >= 0.3:
		return
	notes.append(
		(
			CHECK_LINKED_ITEM,
			f"{item.whole_name} / {item_name}",
			_(
				"The item was linked to ERPNext Item {0} because its code is the store's code ({1}), but the two names have little in common. Check that they are the same thing."
			).format(result["erp_item"], result["code"]),
			None,
		)
	)


def _choices_as_written_of(row):
	return frappe.db.get_value(PRODUCT, row.name, "attributes_text") or ""


def _attribute_line(context, attribute):
	return next(
		(line.name for line in context.lines["Attribute"].values() if line.pim_attribute == attribute),
		None,
	)


# Products taken in before
# ------------------------


def _compare_with_store(row, model, context):
	"""A product taken in earlier: unchanged, or listed as changed. The PIM is never changed here."""
	changes, hashes = changes_since_taken_in(row)
	if not changes:
		return "already_taken_in"
	_note(
		context,
		row,
		CHANGED_AT_STORE,
		"; ".join(changes),
		changed_reason("; ".join(changes), model),
		pim_product=model,
		key_extra="|".join(hashes),
		supersede=True,
	)
	return "changed_at_store"


def changes_since_taken_in(row):
	"""What the store changed in a product since it was taken in, in words, and its fingerprints now.

	`row` needs the store product's name and its `taken_in_hash`.
	"""
	record = json.loads(frappe.db.get_value(PRODUCT, row.name, "store_record") or "{}")
	now = taken_in_fingerprint(record)
	changes, hashes = [], [now]
	if now != (row.taken_in_hash or ""):
		changes.append(_("the product itself"))
	for variation in frappe.get_all(
		PRODUCT,
		filters={"parent_product": row.name},
		fields=["title", "store_id", "store_record", "taken_in_hash", "gone_from_store"],
		order_by="name asc",
	):
		fingerprint = taken_in_fingerprint(json.loads(variation.store_record or "{}"))
		hashes.append(f"{variation.store_id}:{fingerprint}:{variation.gone_from_store}")
		if variation.gone_from_store:
			if variation.taken_in_hash:
				changes.append(_("the choice {0}, gone from the store").format(variation.title))
		elif not variation.taken_in_hash:
			changes.append(_("the choice {0}, new at the store").format(variation.title))
		elif fingerprint != variation.taken_in_hash:
			changes.append(_("the choice {0}").format(variation.title))
	return changes, hashes


def changed_reason(changes, model):
	"""Why a product taken in earlier is listed as changed at the store, and what to do."""
	from cetech_pim.api import is_not_yet_refined

	if is_not_yet_refined(model):
		return _(
			"The store has changed it since it was taken in: {0}. Nobody has refined it in the PIM yet. The change was not copied: compare the two and change the PIM product by hand. Or, if nobody has worked on the products of its intake batch yet, a PIM Manager can undo that batch (it removes all its products, up to 50) and the next run of Take in as imported takes them in again, as the store has them now."
		).format(changes)
	return _(
		"The store has changed it since it was taken in: {0}. It has been refined in the PIM since, so the change was not copied: compare the two and change the PIM product by hand where the store is right."
	).format(changes)


# The list of exceptions
# ----------------------


def _note(
	context,
	row,
	kind,
	written,
	reason,
	held_back=0,
	pim_product=None,
	map_line=None,
	batch=None,
	key_extra="",
	supersede=False,
):
	"""List one thing for a person, once. The same thing found again by a later run is not listed twice.

	Found again, it gets the map line that decides it if it had none (exceptions listed before
	30 Nov 2026 did not keep it for a held-back product).
	"""
	written = str(written or "")[:2000]
	reason = str(reason or "")[:2000]
	key = note_key(row.name, kind, written, reason, key_extra)
	listed = frappe.db.get_value(
		EXCEPTION, {"note_key": key, "state": "Open"}, ["name", "map_line"], as_dict=True
	)
	if listed:
		if map_line and not listed.map_line:
			frappe.db.set_value(EXCEPTION, listed.name, "map_line", map_line, update_modified=False)
		return None
	if supersede:
		# The same change as the one listed last for this product, which is no longer open: a person
		# marked it Dealt with (the take-in closes a line only when it lists a newer one). It is not
		# listed again on every run (review of 4 Dec 2026, finding 6). A change after it is.
		latest = frappe.get_all(
			EXCEPTION,
			filters={"store_product": row.name, "what_kind": kind},
			fields=["note_key"],
			order_by="creation desc, name desc",
			limit=1,
		)
		if latest and latest[0].note_key == key:
			return None
		_close(
			{"store_product": row.name, "what_kind": kind, "state": "Open", "note_key": ("!=", key)},
			_("Listed again, as the store has it now, by take-in run {0}.").format(context.run),
		)
	doc = frappe.get_doc(
		{
			"doctype": EXCEPTION,
			"what_kind": kind,
			"store_product": row.name,
			"product_name": product_name(row.title, row.name),
			"external_instance": context.store,
			"state": "Open",
			"held_back": cint(held_back),
			"pim_product": pim_product,
			"map_line": map_line,
			"written_at_store": written,
			"reason": reason,
			"take_in_run": context.run,
			"intake_batch": batch,
			"note_key": key,
		}
	)
	doc.flags.from_take_in = True
	doc.insert(ignore_permissions=True)
	context.counts["exceptions_listed"] += 1
	return doc.name


def note_key(store_product, kind, written, reason, key_extra=""):
	"""The fingerprint that keeps one thing from being listed twice."""
	return hashlib.sha1(f"{store_product}|{kind}|{written}|{reason}|{key_extra}".encode()).hexdigest()


def product_name(title, store_product):
	"""The product's name as the store has it, as an exception keeps it: an Editor, who may not open
	the holding list, reads the exception by it."""
	return (_clean(title) or store_product or "")[:NAME_LENGTH]


def _held_back(context, row, kind, written, reason, map_line=None, pim_product=None):
	"""List why a product was not taken in. An older reason for it that no longer holds is closed."""
	name = _note(context, row, kind, written, reason, held_back=1, map_line=map_line, pim_product=pim_product)
	key = frappe.db.get_value(EXCEPTION, name, "note_key") if name else None
	if name:
		_close(
			{
				"store_product": row.name,
				"held_back": 1,
				"state": "Open",
				"name": ("!=", name),
				"note_key": ("!=", key),
			},
			_("The reason changed; see the newer exception from take-in run {0}.").format(context.run),
		)


def _close_held_back(row, context):
	_close(
		{"store_product": row.name, "held_back": 1, "state": "Open"},
		_("Taken in by take-in run {0}.").format(context.run),
	)


def _close(filters, note):
	for name in frappe.get_all(EXCEPTION, filters=filters, pluck="name"):
		frappe.db.set_value(
			EXCEPTION,
			name,
			{
				"state": "Dealt With",
				"dealt_with_by": frappe.session.user,
				"dealt_with_on": now_datetime(),
				"dealt_with_note": note,
			},
		)


@frappe.whitelist(methods=["POST"])
def mark_dealt_with(names, note=None):
	"""A PIM Manager has dealt with these exceptions. Who, when and what are kept on each."""
	_check_manager()
	names = _names(names)
	if not names:
		frappe.throw(_("Choose at least one exception."), frappe.ValidationError)
	done = 0
	for name in names:
		if frappe.db.get_value(EXCEPTION, name, "state") != "Open":
			continue
		frappe.db.set_value(
			EXCEPTION,
			name,
			{
				"state": "Dealt With",
				"dealt_with_by": frappe.session.user,
				"dealt_with_on": now_datetime(),
				"dealt_with_note": (note or "").strip()[:1000] or None,
			},
		)
		done += 1
	return done


# Batches and their undo
# ----------------------


def _batch(context):
	if not context.batch:
		batch = frappe.get_doc(
			{
				"doctype": BATCH,
				"external_instance": context.store,
				"action": ACTION,
				"status": "Done",
				"approved_by": frappe.session.user,
				"approved_on": now_datetime(),
				"item_count": 0,
				"take_in_run": context.run,
			}
		)
		batch.flags.from_intake = True
		batch.insert(ignore_permissions=True)
		context.batch = batch
		# Counted with the product that made it: a product held back takes it back with its own counts.
		context.counts["batches_made"] += 1
	return context.batch


def _remember(batch, row, model, mapping, made):
	batch.append(
		"items",
		{
			"store_product": row.name,
			"pim_record": model,
			"mapping": mapping,
			"before_match_status": row.match_status,
			"before_matched_doctype": row.matched_doctype,
			"before_matched_record": row.matched_record,
			"before_matched_by": row.matched_by,
			"before_intake_state": row.intake_state,
			"created": "\n".join(made),
			"made_in_words": made_in_words("\n".join(made)),
		},
	)


def _finish_batch(batch):
	batch.item_count = len(batch.items)
	batch.flags.from_intake = True
	batch.save(ignore_permissions=True)


def start_undo_imported(batch):
	"""Undo a batch of Take in as imported in the background. Its checks are made now, so a refusal is said at once.

	Undoing 50 products took 8 minutes on the laptop (28 Nov 2026), mostly ERPNext's own checks
	before each Item the PIM made is removed: longer than a page waits for an answer.
	"""
	_check_undo(batch)
	frappe.db.set_value(
		BATCH,
		batch,
		"undo_note",
		_(
			"Being undone in the background since {0}, as asked by {1}. Load the page again in a few minutes."
		).format(frappe.utils.format_datetime(now_datetime()), frappe.session.user),
	)
	frappe.enqueue(
		"cetech_commerce_bridge.woocommerce.take_in_imported.undo_in_the_background",
		queue="long",
		timeout=2 * 3600,
		job_id=f"bridge_undo_take_in::{batch}",
		deduplicate=True,
		enqueue_after_commit=True,
		batch=batch,
	)
	return "Started"


def undo_in_the_background(batch):
	"""What `start_undo_imported` runs. A refusal is written on the batch, for the person who asked."""
	try:
		undo_imported_batch(batch)  # it writes on the batch what it removed and what it kept
		frappe.db.commit()
	except Exception as exc:
		frappe.db.rollback()
		frappe.db.set_value(
			BATCH,
			batch,
			"undo_note",
			_("The undo did not go through, and nothing was removed: {0}").format(_plain(exc))[:1000],
		)
		frappe.db.commit()
		if not isinstance(exc, frappe.ValidationError | frappe.PermissionError):
			frappe.log_error(title=f"Undo of {batch}", reference_doctype=BATCH, reference_name=batch)


def _check_undo(batch):
	"""Everything that refuses an undo, checked before anything is removed. Returns the batch and its plan.

	The undo removes only what the batch made. A product sent for review since, or one a person
	has added to (a picture, an item, evidence for write-ups, a write-up proposal, a file, a store
	product matched to it), refuses the whole batch here, with the product and what was added.
	"""
	from cetech_pim.api import IMPORTED

	_check_manager()
	doc = frappe.get_doc(BATCH, batch)
	if doc.action != ACTION or doc.status != "Done":
		frappe.throw(_("This is not a Take In As Imported batch that can be undone."), frappe.ValidationError)
	_check_not_decided_again(doc)
	models = [item.pim_record for item in doc.items if item.pim_record]
	refined = [
		frappe.db.get_value(MODEL, name, "product_name") or name
		for name in models
		if frappe.db.exists(MODEL, name) and frappe.db.get_value(MODEL, name, "imported_state") != IMPORTED
	]
	if refined:
		frappe.throw(
			_(
				"This batch cannot be undone: some of its products have been sent for review since, and undoing would lose that work: {0}. Nothing was removed."
			).format(", ".join(refined[:10])),
			frappe.ValidationError,
		)
	plan = _undo_plan(doc)
	worked_on = _worked_on(doc, plan)
	if worked_on:
		said = [
			f"{frappe.db.get_value(MODEL, model, 'product_name') or model}: {', '.join(words)}"
			for model, words in worked_on.items()
		]
		if len(said) > 10:
			said = [*said[:10], _("and {0} more").format(len(said) - 10)]
		frappe.throw(
			_(
				"This batch cannot be undone: some of its products have been worked on since they were taken in, and undoing would lose that work. {0}. Nothing was removed. Change these products by hand instead, or take off what was added to them and undo the batch again."
			).format("; ".join(said)),
			frappe.ValidationError,
		)
	return doc, plan


def _undo_plan(doc):
	"""What undoing the batch removes: for each of its lines, the records it made, newest first.

	From the line's written list, with the store's text the take-in kept as evidence. A line
	written before the list named that evidence (before 0.13.0's fixes) is given the product's
	shop text added by the person who ran the take-in.
	"""
	plan = frappe._dict(lines={}, removed=set(), store_products=set(), exceptions=set(), models=[])
	evidence_here = frappe.db.table_exists(EVIDENCE)
	for item in doc.items:
		records = []
		for line in (item.created or "").split("\n"):
			if ": " not in line:
				continue
			doctype, name = (part.strip() for part in line.split(": ", 1))
			if frappe.db.exists(doctype, name):
				records.append((doctype, name))
		model = item.pim_record
		extra = []
		if model and evidence_here and not any(doctype == EVIDENCE for doctype, _name in records):
			extra = [
				(EVIDENCE, name)
				for name in frappe.get_all(
					EVIDENCE,
					filters={"product_model": model, "kind": SHOP_TEXT, "owner": doc.approved_by},
					pluck="name",
				)
			]
		newest_first = list(reversed(records))
		plan.lines[item.name] = [
			*(record for record in newest_first if record[0] != MODEL),
			*extra,
			*(record for record in newest_first if record[0] == MODEL),
		]
		plan.removed.update(plan.lines[item.name])
		if model:
			plan.models.append(model)
		plan.store_products.add(item.store_product)
		plan.store_products.update(
			frappe.get_all(PRODUCT, filters={"parent_product": item.store_product}, pluck="name")
		)
	skus = [name for doctype, name in plan.removed if doctype == SKU]
	for filters in ({"pim_product": ("in", plan.models or [""])}, {"pim_item": ("in", skus or [""])}):
		plan.exceptions.update(frappe.get_all(EXCEPTION, filters=filters, pluck="name"))
	return plan


def _worked_on(doc, plan):
	"""What has been added to the batch's products since, by product: {product: [in words]}.

	Read with Frappe's own link checks (`frappe.model.delete_doc`), the ones a delete makes, so
	that what would stop the undo part-way stops it here, before anything is removed.
	"""
	from frappe.model.delete_doc import get_dynamic_linked_docs, get_linked_docs

	found = {}

	def add(model, words):
		if words not in found.setdefault(model, []):
			found[model].append(words)

	for item in doc.items:
		model = item.pim_record
		if not model:
			continue
		records = plan.lines.get(item.name) or []
		for doctype, name in records:
			probe = frappe._dict(doctype=doctype, name=name)
			for link in get_linked_docs(probe):
				source = (link["reference_doctype"], link["reference_docname"])
				# A store product's suggestion is forgotten with the product (intake.forget_suggestions_of).
				if source[0] == PRODUCT or _undo_removes(source, doc, plan):
					continue
				add(model, _added_in_words(source, model))
			for link in get_dynamic_linked_docs(probe):
				source = (link["reference_doctype"], link["reference_docname"])
				# Cleared by the delete itself before it checks: the product's findings (its own
				# on_trash) and Frappe's workflow actions (its on_trash for every record).
				if source[0] == "Workflow Action" or (source[0] == "PIM Quality Issue" and doctype == MODEL):
					continue
				if _undo_removes(source, doc, plan):
					continue
				add(model, _added_in_words(source, model))
			if doctype == EVIDENCE and _named_by_a_proposal(name):
				add(model, _("a write-up proposal names its evidence"))
		# Frappe removes a record's attached files with it, without asking: one a person attached would be lost.
		holders = [model, *(name for doctype, name in records if doctype == "PIM Media Asset")]
		for name in frappe.get_all(
			"File",
			filters={
				"attached_to_doctype": ("in", (MODEL, "PIM Media Asset")),
				"attached_to_name": ("in", holders),
			},
			pluck="name",
		):
			# The file of a picture a person placed is said as that picture.
			if ("File", name) not in plan.removed and not frappe.db.exists("PIM Media Asset", {"file": name}):
				add(model, _("a file was attached to it"))
	return found


def _undo_removes(source, doc, plan):
	"""True when the undo itself removes or puts back the record that links: it does that first."""
	doctype, name = source
	return (
		source in plan.removed
		or (doctype == BATCH and name == doc.name)
		or (doctype == PRODUCT and name in plan.store_products)
		or (doctype == EXCEPTION and name in plan.exceptions)
	)


def _added_in_words(source, model):
	"""What a record that links to one of the batch's products is, in staff words."""
	doctype, name = source
	if doctype == "PIM Product Media":
		other = frappe.db.get_value(doctype, name, "product_model")
		if other and other != model:
			return _("its picture is also on the product {0}").format(
				frappe.db.get_value(MODEL, other, "product_name") or other
			)
		return _("a picture or document was added to it")
	words = {
		EVIDENCE: _("evidence for write-ups was added to it"),
		"PIM AI Proposal": _("a write-up proposal was made for it"),
		"PIM AI Run": _("a write-up was asked for it"),
		SKU: _("an item was added to it"),
		CONTENT: _("text was added to it"),
		MAPPING: _("a store product was matched to it"),
		PRODUCT: _("a store product was matched to it"),
		BATCH: _("a store product was matched to it"),
		"PIM Sellable Offer": _("an offer was made for one of its items"),
		"PIM WooCommerce Publication Profile": _("a store profile was made for it"),
	}
	return words.get(doctype) or _("{0} {1} uses it").format(_(doctype), name)


def _named_by_a_proposal(evidence):
	"""True when a write-up proposal names this evidence: the PIM keeps it then (services/evidence.py)."""
	if not frappe.db.table_exists("PIM AI Proposed Value"):
		return False
	return bool(
		frappe.db.sql(
			"""select name from `tabPIM AI Proposed Value`
			where parenttype = 'PIM AI Proposal' and concat(',', evidence, ',') like %s limit 1""",
			(f"%,{evidence},%",),
		)
	)


def undo_imported_batch(batch):
	"""Remove what one batch of Take in as imported made, newest first, and put its store products back.

	Everything that would refuse it is checked first (`_check_undo`), so nothing is removed when
	it is refused. An ERPNext Item the PIM linked to is never touched. One the PIM made goes last,
	through the PIM's own step, and is kept, with why, while it has a price, a stock record,
	variants or anything else in ERPNext that uses it; the undo goes through. The pictures' files
	leave the disk only once the undo is committed.
	"""
	from cetech_commerce_bridge.woocommerce.take_in import _remove_item

	doc, plan = _check_undo(batch)
	items_removed = items_kept = 0
	kept, made_by_pim, files = [], [], []
	frappe.db.savepoint("bridge_undo_imported")
	try:
		for name in sorted(plan.exceptions):
			exception = frappe.get_doc(EXCEPTION, name)
			exception.flags.from_take_in = True
			exception.delete(ignore_permissions=True)
		for item in doc.items:
			frappe.db.set_value(
				PRODUCT,
				item.store_product,
				{
					"match_status": item.before_match_status or "Not Matched Yet",
					"matched_doctype": item.before_matched_doctype or None,
					"matched_record": item.before_matched_record or None,
					"matched_by": item.before_matched_by or None,
					"intake_state": item.before_intake_state or WAITING,
					"intake_batch": None,
					"taken_in_hash": None,
				},
			)
			# Its variations let go of what the batch made, so that it can be removed; their
			# matches are worked out again at the end, once it is gone.
			frappe.db.sql(
				f"""update `tab{PRODUCT}` set intake_state = %s, intake_batch = null, taken_in_hash = null,
				match_status = 'Not Matched Yet', matched_doctype = null, matched_record = null,
				matched_by = null where parent_product = %s""",
				(WAITING, item.store_product),
			)
			# The batch keeps what it made in words, not as links that would stop the removal.
			frappe.db.set_value(item.doctype, item.name, {"pim_record": None, "mapping": None})
			for doctype, name in plan.lines.get(item.name) or []:
				if not frappe.db.exists(doctype, name):
					continue
				if doctype == SKU:
					row = frappe.db.get_value(SKU, name, ["erp_item", "item_made_by_pim"], as_dict=True)
					frappe.delete_doc(SKU, name, ignore_permissions=True)
					if row.erp_item and frappe.db.exists("Item", row.erp_item):
						if cint(row.item_made_by_pim):
							made_by_pim.append(row.erp_item)
						else:
							items_kept += 1
				elif doctype == "File":
					files.append(_remove_file_record(name))
				else:
					frappe.delete_doc(doctype, name, ignore_permissions=True, force=doctype == MAPPING)
		# Last, each ERPNext Item the PIM made, through the PIM's own step. One still in use in
		# ERPNext is kept, and the batch says which and why, as the undo of Take in as new does.
		for code in made_by_pim:
			why = _remove_item(code)
			if why:
				kept.append(why)
			else:
				items_removed += 1
		# Each variation back to its match before the take-in, not "Not Matched Yet" (rehearsal of
		# 5 Dec 2026): worked out again, as Check the products again would, now that what the
		# batch made is gone.
		match_variations_again([item.store_product for item in doc.items])
	except (frappe.LinkExistsError, frappe.ValidationError, frappe.PermissionError) as exc:
		frappe.db.rollback(save_point="bridge_undo_imported")
		refused = why_undo_refused(exc, batch)
		if refused:
			frappe.throw(refused, frappe.ValidationError)
		why = frappe.utils.escape_html(_plain(exc))[:300]
		frappe.throw(
			_(
				"This batch cannot be undone: something it made is now in use ({0}). Nothing was removed."
			).format(why),
			frappe.ValidationError,
		)
	frappe.db.set_value(
		BATCH,
		doc.name,
		{
			"status": "Undone",
			"undone_by": frappe.session.user,
			"undone_on": now_datetime(),
			"undo_note": undo_summary(len(doc.items), items_removed, items_kept, kept),
		},
	)
	# Frappe takes a file off the disk the moment its record goes, and a rollback does not bring it
	# back. So the records went above, and the files go only after the undo is committed.
	if files:
		frappe.db.after_commit.add(partial(remove_file_contents, files))
	return "Undone"


def _remove_file_record(name):
	"""Remove a picture's File record, and keep the record in hand: its file is removed after the commit."""
	file = frappe.get_doc("File", name)
	frappe.delete_doc("File", name, ignore_permissions=True, ignore_on_trash=True)
	return file


def remove_file_contents(files):
	"""Take the files of removed File records off the disk, as Frappe would have, once the undo is committed.

	Frappe's own step (`File._delete_file_on_disk`) leaves a file that another File record still
	uses: a picture two products share stays for the other.
	"""
	for file in files:
		try:
			file._delete_file_on_disk()
		except Exception:
			frappe.log_error(title=f"Undo: the file of {file.name} stayed on disk", reference_doctype="File")


def undo_summary(products, items_removed, items_kept, kept=()):
	"""What an undo removed and what it kept, in words, for the batch's page. `kept` says why, Item by Item."""
	said = [
		_("1 product removed, with its text, pictures and items")
		if products == 1
		else _("{0} products removed, with their text, pictures and items").format(products)
	]
	if items_removed:
		said.append(
			_("1 ERPNext Item the PIM had made removed")
			if items_removed == 1
			else _("{0} ERPNext Items the PIM had made removed").format(items_removed)
		)
	if items_kept:
		said.append(
			_("1 ERPNext Item that was there before kept")
			if items_kept == 1
			else _("{0} ERPNext Items that were there before kept").format(items_kept)
		)
	text = "; ".join(said) + "."
	if kept:
		text += " " + _("Kept: {0}").format(" ".join(kept))
	return text[:2000]


# Inside
# ------


def _plain(exc):
	from cetech_pim.api import plain_text

	return plain_text(str(exc))[:500]


def _update(run, **values):
	frappe.db.set_value(RUN, run, values)


def _save(commit):
	if commit:
		frappe.db.commit()
