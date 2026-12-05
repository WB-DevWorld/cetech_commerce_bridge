# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""From the holding list towards the PIM: the map, suggestions, and approved batches.

1. **The map** (`Bridge Map Line`): each category, attribute and brand the store uses, and the
   PIM record it becomes. Filled from the products brought in; a line whose name is the same as
   a PIM record's is Suggested; a PIM Manager confirms, corrects, or leaves it out.
2. **Suggestions**: for each main product in the holding list, the PIM product it most likely
   is, with how close it is and why, or "New to the PIM". Compares names, brands and families.
3. **Intake batches** (`Bridge Intake Batch`): a PIM Manager confirms many suggested matches, or
   leaves many for later, in one step. Confirming keeps the store's number for the PIM product
   in the PIM's own table, through the PIM's own route. A batch can be undone.

Nothing here creates a PIM product, an ERPNext Item, or anything at the store. Taking store
products in as new PIM products is in `take_in.py` (a person's batch) and `take_in_imported.py`
(the whole holding list, as the store has it).
"""

import difflib
import html
import json
import re

import frappe
from cetech_pim.publication.identity import record_external_identity
from frappe import _
from frappe.utils import cint, now_datetime

from cetech_commerce_bridge.sending import MANAGER_ROLES
from cetech_commerce_bridge.woocommerce.catalogue_import import MATCHED, PRODUCT

LINE = "Bridge Map Line"
BATCH = "Bridge Intake Batch"
MODEL = "PIM Product Model"
EXAMPLE_RECORD = "PIM Example Record"
MAPPING = "PIM External Entity Mapping"
BATCH_LIMIT = 200

SAME = "Same Product"
POSSIBLY = "Possibly the Same"
NEW = "New to the PIM"
# How close a store product's name, brand and family must be to a PIM product's.
SAME_AT = 0.75
SAME_MARGIN = 0.10
POSSIBLY_AT = 0.50

WAITING = "Waiting"
MATCHED_BY_A_PERSON = "Matched by a Person"
LEFT_FOR_LATER = "Left for Later"

# Words that say nothing about which product it is.
STOPWORDS = frozenset(
	"a an and the with for of in on to by from per pcs pc piece pieces set durable quality strong "
	"reliable heavy duty premium high best new original genuine all sizes colours colors".split()
)
SYNONYMS = {"color": "colour", "colors": "colours", "gray": "grey", "aluminum": "aluminium"}
# A spaced en dash, em dash or hyphen: what a store puts between a product's name and its selling line.
MARKETING_DASH = re.compile(r"\s+[" + chr(0x2013) + chr(0x2014) + r"-]\s+")


# The map
# -------


@frappe.whitelist(methods=["POST"])
def update_map(store):
	"""Fill the map from the products brought in. Never changes a line a person decided."""
	_check_manager()
	return build_map(store)


def build_map(store):
	seen = {}  # (kind, key) -> {"name", "count", "samples"}

	def note(kind, key, name, sample):
		entry = seen.setdefault((kind, key), {"name": name, "count": 0, "samples": []})
		entry["count"] += 1
		if sample and sample not in entry["samples"] and len(entry["samples"]) < 8:
			entry["samples"].append(sample)

	rows = frappe.db.sql(
		f"""select title, store_record from `tab{PRODUCT}`
		where external_instance = %s and kind != 'Variation' and gone_from_store = 0""",
		store,
	)
	for title, text in rows:
		record = json.loads(text or "{}")
		for category in record.get("categories") or []:
			note("Category", str(category.get("id")), _clean(category.get("name")), title)
		for brand in record.get("brands") or []:
			note("Brand", str(brand.get("id")), _clean(brand.get("name")), title)
		for attribute in record.get("attributes") or []:
			key = attribute.get("slug") or f"local:{_normal(attribute.get('name'))}"
			name = _clean(attribute.get("name")) or key
			for option in (attribute.get("options") or [])[:3]:
				note("Attribute", key, name, _clean(option))
			if not attribute.get("options"):
				note("Attribute", key, name, None)

	counts = {"new": 0, "updated": 0, "suggested": 0}
	choices = pim_choices()
	for (kind, key), entry in seen.items():
		name = f"{store}-{kind[0].lower()}-{key}"[:140]
		values = {
			"shop_name": entry["name"][:140] or key,
			"product_count": entry["count"],
			"sample_values": "\n".join(entry["samples"])[:1000],
		}
		state = frappe.db.get_value(LINE, name, "state")
		if state is None:
			doc = frappe.get_doc(
				{"doctype": LINE, "external_instance": store, "kind": kind, "shop_key": key, **values}
			)
			doc.name = name
			doc.flags.from_intake = True
			doc.insert(ignore_permissions=True, set_name=name)
			counts["new"] += 1
			state = "To Map"
		else:
			frappe.db.set_value(LINE, name, values, update_modified=False)
			counts["updated"] += 1
		if state in ("To Map", "Suggested"):
			suggestion = suggest_line(kind, entry["name"], choices)
			if suggestion:
				frappe.db.set_value(LINE, name, {**suggestion, "state": "Suggested"}, update_modified=False)
				counts["suggested"] += 1
	return counts


def pim_choices():
	"""What a map line can be suggested to, read once for a whole run."""
	return {
		"Brand": {name: name for name in frappe.get_all("Brand", pluck="name")},
		"Attribute": {
			row.attribute_name: row.name
			for row in frappe.get_all(
				"PIM Attribute", filters={"enabled": 1}, fields=["name", "attribute_name"]
			)
		},
		"Family": {
			row.family_name: row.name
			for row in frappe.get_all(
				"PIM Product Family", filters={"enabled": 1}, fields=["name", "family_name"]
			)
		},
		"Category": {
			row.category_name: row.name
			for row in frappe.get_all(
				"PIM Category", filters={"enabled": 1, "is_group": 0}, fields=["name", "category_name"]
			)
		},
	}


def suggest_line(kind, shop_name, choices=None):
	"""The PIM record with the same name, as far as names can tell. None when nothing is close."""
	choices = choices or pim_choices()
	wanted = _normal(_base_attribute(shop_name) if kind == "Attribute" else shop_name)
	if not wanted:
		return None
	if kind == "Brand":
		brand, how = _closest(wanted, choices["Brand"], 0.9)
		return {"brand": brand, "suggestion_note": how} if brand else None
	if kind == "Attribute":
		found, how = _closest(wanted, choices["Attribute"], 0.85)
		return {"pim_attribute": found, "suggestion_note": how} if found else None
	family, family_how = _closest(wanted, choices["Family"], 0.85)
	category, category_how = _closest(wanted, choices["Category"], 0.85)
	if not (family or category):
		return None
	notes = [how for how in (family_how, category_how) if how]
	return {"pim_family": family, "pim_category": category, "suggestion_note": "\n".join(notes)}


@frappe.whitelist(methods=["POST"])
def confirm_map_lines(names):
	"""Confirm the suggestions on these map lines as they stand."""
	_check_manager()
	names = _names(names)
	done = 0
	for name in names:
		line = frappe.get_doc(LINE, name)
		if line.state != "Suggested":
			continue
		line.state = "Mapped"
		line.flags.from_intake = True
		line.save(ignore_permissions=True)
		done += 1
	return done


# Suggestions
# -----------


@frappe.whitelist(methods=["POST"])
def suggest_matches(store):
	"""Suggest a PIM product for every main product waiting in the holding list. In the background."""
	_check_manager()
	frappe.enqueue(
		"cetech_commerce_bridge.woocommerce.intake.suggest",
		queue="long",
		timeout=2 * 3600,
		job_id=f"bridge_suggest::{store}",
		enqueue_after_commit=True,
		store=store,
	)
	return "Started"


def suggest(store, commit=True):
	"""What `suggest_matches` runs. Returns how many of each suggestion it made."""
	models = _models()
	index = {}
	for model in models.values():
		for token in model["tokens"]:
			index.setdefault(token, set()).add(model["name"])
	brands = _mapped(store, "Brand", "brand")
	families = _mapped(store, "Category", "pim_family")
	rows = frappe.db.sql(
		f"""select name, title, store_record from `tab{PRODUCT}`
		where external_instance = %s and kind != 'Variation' and gone_from_store = 0
			and ifnull(intake_state, %s) = %s and match_status != %s""",
		(store, WAITING, WAITING, MATCHED),
		as_dict=True,
	)
	counts = {SAME: 0, POSSIBLY: 0, NEW: 0}
	for number, row in enumerate(rows, start=1):
		record = json.loads(row.store_record or "{}")
		shop = {
			"tokens": _tokens(_core_name(record.get("name") or row.title)),
			"brands": {
				brands[str(b.get("id"))] for b in record.get("brands") or [] if str(b.get("id")) in brands
			},
			"families": {
				families[str(c.get("id"))]
				for c in record.get("categories") or []
				if str(c.get("id")) in families
			},
		}
		candidates = (
			set().union(*(index.get(token, set()) for token in shop["tokens"])) if shop["tokens"] else set()
		)
		scored = sorted(((closeness(shop, models[name]), name) for name in candidates), reverse=True)
		values = _suggestion(scored, models, shop)
		counts[values["suggestion"]] += 1
		frappe.db.set_value(PRODUCT, row.name, values, update_modified=False)
		# Variations go with their main product.
		frappe.db.sql(
			f"""update `tab{PRODUCT}` set suggestion = %(s)s, suggested_model = %(m)s,
			suggestion_score = %(score)s, suggestion_reason = %(why)s where parent_product = %(name)s""",
			{
				"s": values["suggestion"],
				"m": values["suggested_model"],
				"score": values["suggestion_score"],
				"why": _("As its main product."),
				"name": row.name,
			},
		)
		if commit and number % 200 == 0:
			frappe.db.commit()
	counts[POSSIBLY] += _not_clear_when_shared(store)
	counts[SAME] = frappe.db.count(
		PRODUCT, {"external_instance": store, "kind": ("!=", "Variation"), "suggestion": SAME}
	)
	if commit:
		frappe.db.commit()
	return counts


def _not_clear_when_shared(store):
	"""A PIM product is one store product. When several are "Same Product" for it, or it already
	belongs to another store product, none of them is clearly it: they become "Possibly the Same"."""
	rows = frappe.db.sql(
		f"""select name, suggested_model, store_id from `tab{PRODUCT}`
		where external_instance = %s and kind != 'Variation' and suggestion = %s""",
		(store, SAME),
		as_dict=True,
	)
	by_model = {}
	for row in rows:
		by_model.setdefault(row.suggested_model, []).append(row)
	changed = 0
	for model, shared in by_model.items():
		taken = frappe.db.get_value(
			MAPPING,
			{
				"external_instance": store,
				"internal_doctype": MODEL,
				"internal_name": model,
				"external_entity_type": "product",
			},
			"external_id",
		)
		if len(shared) < 2 and not (taken and taken != shared[0].store_id):
			continue
		if len(shared) > 1:
			why = _(
				"{0} store products are close to this PIM product, and it can be only one of them."
			).format(len(shared))
		else:
			why = _("This PIM product already belongs to store product {0}.").format(taken)
		for row in shared:
			frappe.db.sql(
				f"""update `tab{PRODUCT}` set suggestion = %(possibly)s,
				suggestion_reason = concat(ifnull(suggestion_reason, ''), ' ', %(why)s)
				where name = %(name)s or parent_product = %(name)s""",
				{"possibly": POSSIBLY, "why": why, "name": row.name},
			)
			changed += 1
	return changed


def forget_suggestions_of(doc, method=None):
	"""A PIM product is being deleted: clear every suggestion that points at it.

	Frappe runs this before it checks what links to the product, so a suggestion, which is only
	the store app's guess, never stops a deletion (the PIM's Remove example products among
	them). A match a person confirmed is kept, and still stops it.
	"""
	frappe.db.sql(
		f"""update `tab{PRODUCT}`
		set suggestion = '', suggested_model = null, suggestion_score = 0, suggestion_reason = %(why)s
		where suggested_model = %(name)s""",
		{"name": doc.name, "why": _("The suggested PIM product was deleted. Suggest matches again.")},
	)


def closeness(shop, model):
	"""How close a store product is to a PIM product, from 0 to 1: the name most, then brand and family."""
	a, b = shop["tokens"], model["tokens"]
	if not a or not b:
		return 0.0
	shared = len(a & b)
	dice = 2 * shared / (len(a) + len(b))
	covered = shared / len(b)  # how much of the PIM name the store's name has
	name = (dice + covered) / 2
	brand = (
		0.5
		if not shop["brands"] or not model["brand"]
		else (1.0 if model["brand"] in shop["brands"] else 0.0)
	)
	if not shop["brands"] and model["brand_token"] and model["brand_token"] in a:
		brand = 1.0  # the brand is in the store's title, if not in its brand list
	family = 0.5 if not shop["families"] else (1.0 if model["family"] in shop["families"] else 0.0)
	return round(0.7 * name + 0.2 * brand + 0.1 * family, 4)


def _suggestion(scored, models, shop):
	if not scored or scored[0][0] < POSSIBLY_AT:
		return {
			"suggestion": NEW,
			"suggested_model": None,
			"suggestion_score": round((scored[0][0] if scored else 0) * 100, 1),
			"suggestion_reason": _("Nothing in the PIM is close to it."),
		}
	best, name = scored[0]
	runner_up = scored[1][0] if len(scored) > 1 else 0
	model = models[name]
	shared = sorted(shop["tokens"] & model["tokens"])
	reason = [_("Words in common: {0}.").format(", ".join(shared))]
	if model["brand"] and model["brand"] in shop["brands"]:
		reason.append(_("Same brand: {0}.").format(model["brand"]))
	if model["family"] in shop["families"]:
		reason.append(_("Its category is mapped to the same family."))
	if runner_up:
		reason.append(_("The next closest PIM product scores {0}%.").format(round(runner_up * 100)))
	# "Same Product" only when every word of the PIM product's name is in the store's name too:
	# "TOTAL Cordless Rotary Hammer" is not the same as "1500W TOTAL Rotary Hammer".
	missing = sorted(model["tokens"] - shop["tokens"])
	if missing:
		reason.append(_("Not in the store's name: {0}.").format(", ".join(missing)))
	clear = best >= SAME_AT and best - runner_up >= SAME_MARGIN and not missing
	return {
		"suggestion": SAME if clear else POSSIBLY,
		"suggested_model": name,
		"suggestion_score": round(best * 100, 1),
		"suggestion_reason": " ".join(reason)[:1000],
	}


# Intake batches
# --------------


@frappe.whitelist(methods=["POST"])
def confirm_matches(names, pim_product=None):
	"""Confirm the suggested PIM product for each of these store products, as one batch.

	With `pim_product`, one store product is matched to the PIM product a person chose instead.
	"""
	_check_manager()
	names = _names(names)
	if pim_product and len(names) != 1:
		frappe.throw(
			_("A PIM product can be chosen by hand for one store product at a time."), frappe.ValidationError
		)
	rows = _rows_for_batch(names)
	refused = [row.title for row in rows if not (pim_product or row.suggested_model)]
	if refused:
		frappe.throw(
			_("These have no suggested PIM product, so there is nothing to confirm: {0}.").format(
				", ".join(refused[:10])
			),
			frappe.ValidationError,
		)
	if pim_product and not frappe.db.exists(MODEL, pim_product):
		frappe.throw(_("PIM product {0} does not exist.").format(pim_product), frappe.DoesNotExistError)
	_check_one_store_product_each(rows, pim_product)
	batch = _new_batch(rows, "Confirm Matches")
	for row in rows:
		model = pim_product or row.suggested_model
		mapping = record_external_identity(row.external_instance, MODEL, model, row.store_id, "product")
		_remember(batch, row, model, mapping.name)
		values = {
			"match_status": MATCHED,
			"matched_doctype": MODEL,
			"matched_record": model,
			"matched_by": _("Confirmed by {0} in intake batch {1}").format(frappe.session.user, batch.name),
			"possible_matches": None,
			"intake_state": MATCHED_BY_A_PERSON,
			"intake_batch": batch.name,
		}
		frappe.db.set_value(PRODUCT, row.name, values)
		frappe.db.sql(
			f"update `tab{PRODUCT}` set intake_state = %s, intake_batch = %s where parent_product = %s",
			(MATCHED_BY_A_PERSON, batch.name, row.name),
		)
	_finish_batch(batch)
	return batch.name


@frappe.whitelist(methods=["POST"])
def leave_for_later(names):
	"""Set these store products aside, as one batch. Nothing in the PIM changes."""
	_check_manager()
	rows = _rows_for_batch(_names(names))
	batch = _new_batch(rows, "Leave For Later")
	for row in rows:
		_remember(batch, row, None, None)
		frappe.db.set_value(PRODUCT, row.name, {"intake_state": LEFT_FOR_LATER, "intake_batch": batch.name})
		frappe.db.sql(
			f"update `tab{PRODUCT}` set intake_state = %s, intake_batch = %s where parent_product = %s",
			(LEFT_FOR_LATER, batch.name, row.name),
		)
	_finish_batch(batch)
	return batch.name


@frappe.whitelist(methods=["POST"])
def undo_batch(batch):
	"""Put every store product of the batch back as it was, and remove the store numbers it kept."""
	_check_manager()
	doc = frappe.get_doc(BATCH, batch)
	if doc.status != "Done":
		frappe.throw(_("This batch has already been undone."), frappe.ValidationError)
	if doc.action == "Take In As Imported":
		from cetech_commerce_bridge.woocommerce.take_in_imported import start_undo_imported

		return start_undo_imported(batch)
	if doc.action == "Take In As New":
		from cetech_commerce_bridge.woocommerce.take_in import undo_take_in

		_check_not_decided_again(doc)
		return undo_take_in(batch)
	_check_not_decided_again(doc)
	for item in doc.items:
		if item.mapping and frappe.db.exists(MAPPING, item.mapping):
			frappe.delete_doc(MAPPING, item.mapping, ignore_permissions=True, force=True)
		values = {
			"match_status": item.before_match_status or "Not Matched Yet",
			"matched_doctype": item.before_matched_doctype or None,
			"matched_record": item.before_matched_record or None,
			"matched_by": item.before_matched_by or None,
			"intake_state": item.before_intake_state or WAITING,
			"intake_batch": None,
		}
		frappe.db.set_value(PRODUCT, item.store_product, values)
		frappe.db.sql(
			f"update `tab{PRODUCT}` set intake_state = %s, intake_batch = null where parent_product = %s",
			(item.before_intake_state or WAITING, item.store_product),
		)
	frappe.db.set_value(
		BATCH, doc.name, {"status": "Undone", "undone_by": frappe.session.user, "undone_on": now_datetime()}
	)
	return "Undone"


def _check_not_decided_again(doc):
	for item in doc.items:
		current = frappe.db.get_value(PRODUCT, item.store_product, "intake_batch")
		if current != doc.name:
			frappe.throw(
				_("Store product {0} was decided again in a later batch ({1}). Undo that one first.").format(
					item.store_product, current
				),
				frappe.ValidationError,
			)


def _rows_for_batch(names):
	if not names:
		frappe.throw(_("Choose at least one store product."), frappe.ValidationError)
	if len(names) > BATCH_LIMIT:
		frappe.throw(
			_(
				"At most {0} store products in one batch, so that a mistake stays small. {1} were chosen."
			).format(BATCH_LIMIT, len(names)),
			frappe.ValidationError,
		)
	rows = frappe.get_all(
		PRODUCT,
		filters={"name": ("in", names)},
		fields=[
			"name",
			"title",
			"kind",
			"external_instance",
			"store_id",
			"suggested_model",
			"match_status",
			"matched_doctype",
			"matched_record",
			"matched_by",
			"intake_state",
		],
	)
	if len(rows) != len(set(names)):
		frappe.throw(
			_("Some of the chosen store products do not exist. Load the list again."),
			frappe.DoesNotExistError,
		)
	if len({row.external_instance for row in rows}) > 1:
		frappe.throw(_("One batch is for one store. Choose products of one store."), frappe.ValidationError)
	variations = [row.title for row in rows if row.kind == "Variation"]
	if variations:
		frappe.throw(
			_("Variations go with their main product; choose the main product instead: {0}.").format(
				", ".join(variations[:10])
			),
			frappe.ValidationError,
		)
	decided = [row.title for row in rows if (row.intake_state or WAITING) != WAITING]
	if decided:
		frappe.throw(
			_("These were already decided in an earlier batch; undo that batch first: {0}.").format(
				", ".join(decided[:10])
			),
			frappe.ValidationError,
		)
	return rows


def _check_one_store_product_each(rows, pim_product):
	"""A PIM product is one store product. Say which clash before anything is written."""
	chosen = {}
	for row in rows:
		chosen.setdefault(pim_product or row.suggested_model, []).append(row)
	problems = []
	for model, picked in chosen.items():
		label = frappe.db.get_value(MODEL, model, "product_name") or model
		if len(picked) > 1:
			problems.append(
				_("{0} is suggested for {1} of the ticked store products ({2}); keep one ticked.").format(
					label, len(picked), "; ".join(row.title for row in picked[:5])
				)
			)
			continue
		taken = frappe.db.get_value(
			MAPPING,
			{
				"external_instance": picked[0].external_instance,
				"internal_doctype": MODEL,
				"internal_name": model,
				"external_entity_type": "product",
			},
			"external_id",
		)
		if taken and taken != picked[0].store_id:
			problems.append(
				_("{0} already belongs to store product {1}; untick {2}.").format(
					label, taken, picked[0].title
				)
			)
	if problems:
		frappe.throw(
			_("A PIM product can be one store product only. Nothing was confirmed.")
			+ "<br><br>"
			+ "<br>".join(frappe.utils.escape_html(problem) for problem in problems[:20]),
			frappe.ValidationError,
		)


def _new_batch(rows, action):
	batch = frappe.get_doc(
		{
			"doctype": BATCH,
			"external_instance": rows[0].external_instance,
			"action": action,
			"status": "Done",
			"approved_by": frappe.session.user,
			"approved_on": now_datetime(),
			"item_count": len(rows),
		}
	)
	batch.flags.from_intake = True
	batch.insert(ignore_permissions=True)
	return batch


def _remember(batch, row, model, mapping):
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
		},
	)


def _finish_batch(batch):
	batch.flags.from_intake = True
	batch.save(ignore_permissions=True)


def made_in_words(created, undone=False):
	"""What a take-in made for one store product, in staff words, for the batch's page.

	`created` is the batch row's written list ("PIM SKU: PIM-SKU-00012", one record a line), kept
	for the undo. This says the same with names: the product, its text's language, each item by
	its PIM code and whether its ERPNext Item was made by the PIM or was there before, the
	pictures, the store's numbers. Written when the row is written, so it stays after an undo.

	`undone`: the batch was undone, so what it made was removed. Nothing is then looked up by its
	number, which Frappe may have given to a later record of the same kind (it takes a series back
	when its newest record is deleted; the upgrade rehearsal of 4 Dec 2026 met PIM-MAP-00013 so):
	each record reads as removed since.
	"""
	words, pictures, numbers = [], [0, 0], [0, 0]  # [kept, removed since]
	gone = _("(removed since)")

	def value(doctype, name, fields, as_dict=False):
		return None if undone else frappe.db.get_value(doctype, name, fields, as_dict=as_dict)

	def exists(doctype, name):
		return False if undone else bool(frappe.db.exists(doctype, name))

	for line in (created or "").split("\n"):
		if ": " not in line:
			continue
		doctype, name = (part.strip() for part in line.split(": ", 1))
		if doctype == MODEL:
			product = value(MODEL, name, "product_name")
			words.append(_("Product: {0}").format(product) if product else _("A product {0}").format(gone))
		elif doctype == "PIM Localized Content":
			locale = value(doctype, name, "locale")
			language = locale and (frappe.db.get_value("Language", locale, "language_name") or locale)
			words.append(
				_("Its text in {0}").format(language) if language else _("Its text {0}").format(gone)
			)
		elif doctype == "PIM SKU":
			sku = value(doctype, name, ["sku_code", "erp_item", "item_made_by_pim"], as_dict=True)
			if not sku:
				words.append(_("An item {0}").format(gone))
			elif cint(sku.item_made_by_pim):
				words.append(_("Item {0}, with the ERPNext Item the PIM made for it").format(sku.sku_code))
			elif sku.erp_item:
				words.append(
					_("Item {0}, linked to ERPNext Item {1}, which was there before").format(
						sku.sku_code, sku.erp_item
					)
				)
			else:
				words.append(_("Item {0}").format(sku.sku_code))
		elif doctype == "File":
			pictures[0 if exists(doctype, name) else 1] += 1
		elif doctype == MAPPING:
			numbers[0 if exists(doctype, name) else 1] += 1
	for count, still in ((pictures[0], True), (pictures[1], False)):
		if count:
			said = _("1 picture") if count == 1 else _("{0} pictures").format(count)
			words.append(said if still else f"{said} {gone}")
	for count, still in ((numbers[0], True), (numbers[1], False)):
		if count:
			said = (
				_("The store's number for the product")
				if count == 1
				else _("The store's numbers for the product and {0} of its items").format(count - 1)
			)
			words.append(_("{0}, kept in the PIM").format(said) if still else f"{said} {gone}")
	return "\n".join(words)


# Inside
# ------


def _models():
	"""The PIM products a store product can be suggested to. Not the PIM's example products: they
	only show staff how the PIM works, and a store product is never one of them."""
	models = {}
	examples = _example_products()
	for row in frappe.get_all(MODEL, fields=["name", "product_name", "brand", "product_family"]):
		if row.name in examples:
			continue
		brand_token = _normal(row.brand) if row.brand else ""
		models[row.name] = {
			"name": row.name,
			"tokens": _tokens(_core_name(row.product_name))
			| ({brand_token} if brand_token and " " not in brand_token else set()),
			"brand": row.brand,
			"brand_token": brand_token if " " not in brand_token else "",
			"family": row.product_family,
		}
	return models


def _example_products():
	"""The products the PIM's Load example products made, as its PIM Example Record lists them."""
	if not frappe.db.exists("DocType", EXAMPLE_RECORD):
		return set()
	return set(frappe.get_all(EXAMPLE_RECORD, filters={"reference_doctype": MODEL}, pluck="reference_name"))


def _mapped(store, kind, field):
	"""Store key to PIM record, for the map lines a person mapped or the store app suggested."""
	return {
		row.shop_key: row.get(field)
		for row in frappe.get_all(
			LINE,
			filters={"external_instance": store, "kind": kind, "state": ("in", ("Mapped", "Suggested"))},
			fields=["shop_key", field],
		)
		if row.get(field)
	}


def _core_name(title):
	"""The name without what the store adds after a dash to sell it, or in brackets."""
	text = re.sub(r"\([^)]*\)", " ", _clean(title))
	return MARKETING_DASH.split(text, maxsplit=1)[0]


def _tokens(text):
	text = _normal(text)
	text = re.sub(r"(\d)([a-z])", r"\1 \2", text)  # 66nm -> 66 nm, 4x200mm -> 4 x200 mm
	text = re.sub(r"([a-z])(\d)", r"\1 \2", text)  # x200 -> x 200
	words = {SYNONYMS.get(word, word) for word in text.split()}
	return {word for word in words if word.isdigit() or (len(word) > 1 and word not in STOPWORDS)}


def _normal(text):
	text = html.unescape(str(text or "")).lower().strip()
	text = re.sub(r"^pa_", "", text)
	return re.sub(r"[^a-z0-9.]+", " ", text).strip()


def _clean(text):
	return " ".join(html.unescape(str(text or "")).split())


def _base_attribute(name):
	"""`Size 4` and `size-4` are numbered copies of `Size`."""
	return re.sub(r"[\s_-]+\d+$", "", _clean(name))


def _closest(wanted, choices, cutoff):
	"""The choice whose name is closest to `wanted`, if close enough, and a line saying so."""
	if isinstance(choices, list):
		choices = {name: name for name in choices}
	best, best_ratio = None, 0.0
	for label, name in choices.items():
		ratio = difflib.SequenceMatcher(None, wanted, _normal(label)).ratio()
		if ratio > best_ratio:
			best, best_ratio = (label, name), ratio
	if not best or best_ratio < cutoff:
		return None, None
	label, name = best
	how = _("Same name as {0}.") if best_ratio >= 0.999 else _("Name close to {0}.")
	return name, how.format(label)


def _names(names):
	if isinstance(names, str):
		names = frappe.parse_json(names) if names.strip().startswith("[") else [names]
	return [str(name) for name in names or []]


def _check_manager():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
