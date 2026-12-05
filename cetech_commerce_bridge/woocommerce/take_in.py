# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Take store products into the PIM as new products, in an approved batch that can be undone.

For a store product with nothing like it in the PIM. Uses only map lines a person confirmed:

- the PIM family and category from the product's mapped categories, the brand from its mapped
  brand;
- one PIM item (SKU) for a simple product, one for each variation of a variable product, with
  the values the family's variant dimensions need, read from the store's attributes through the
  mapped attributes ("50mm" as 50 Millimeter, "Cream" as the colour option Cream).

The PIM product is made as a draft. Each item and its ERPNext Item are made by the PIM's own
function (`cetech_pim.services.items.create_sku_with_item`, the PIM's decision D14), so this
app still writes no ERPNext record itself. The store's numbers are kept in the PIM.

Every product of a batch is checked before anything is written. When one cannot be taken in,
nothing is, and each reason is said in words.
"""

import json
import re

import frappe
from cetech_pim.publication.identity import record_external_identity
from frappe import _
from frappe.utils import flt, now_datetime

from cetech_commerce_bridge.woocommerce.catalogue_import import MATCHED, PRODUCT, match_variations_again
from cetech_commerce_bridge.woocommerce.intake import (
	BATCH,
	LINE,
	MAPPING,
	MODEL,
	WAITING,
	_check_manager,
	_clean,
	_finish_batch,
	_names,
	_new_batch,
	_normal,
	_remember,
	_rows_for_batch,
	made_in_words,
)

TAKE_IN = "Take In As New"
TAKEN_IN = "Taken In as New"
SKU = "PIM SKU"
NUMBER = re.compile(r"^\s*([0-9]+(?:[.,][0-9]+)?)\s*(.*?)\s*$")
# Unit words a store writes, and the ERPNext unit they mean, when the unit has no symbol. A plural
# ("Watts", "Liters", "Millimeters") is read as its unit by `_unit`; only plurals that are not the
# word with an "s" are written here.
UNIT_WORDS = {
	"mm": "millimeter",
	"millimetre": "millimeter",
	"cm": "centimeter",
	"centimetre": "centimeter",
	"m": "meter",
	"metre": "meter",
	"metres": "meter",
	"l": "litre",
	"ltr": "litre",
	"liter": "litre",
	"litres": "litre",
	"mililitre": "millilitre",  # written so on the staging shop
	"mililiter": "millilitre",
	"kg": "kg",
	"kgs": "kg",
	"kilogram": "kg",
	"g": "gram",
	"lbs": "pound",
	"w": "watt",
	"v": "volt",
	"in": "inch",
	"inches": "inch",
	'"': "inch",
	"feet": "foot",
	"nm": "newton meter",
	"n.m": "newton meter",
}


class CannotTakeIn(Exception):
	"""Why one store product cannot be taken in, in words."""


@frappe.whitelist(methods=["POST"])
def take_in_as_new(names):
	"""Make each of these store products in the PIM as a new product, as one batch."""
	_check_manager()
	if not pim_makes_items():
		frappe.throw(
			_(
				"The PIM does not make ERPNext Items on this site yet, so new products cannot get their items. A PIM Manager switches it on in PIM Settings, under ERPNext Items."
			),
			frappe.ValidationError,
		)
	rows = _rows_for_batch(_names(names))
	plans, problems = [], []
	for row in rows:
		try:
			plans.append(plan(row))
		except CannotTakeIn as reason:
			problems.append(f"{row.title}: {reason}")
	if problems:
		frappe.throw(
			_("Nothing was taken in. Put these right first, or untick them:")
			+ "<br><br>"
			+ "<br>".join(frappe.utils.escape_html(problem) for problem in problems[:30]),
			frappe.ValidationError,
		)
	batch = _new_batch(rows, TAKE_IN)
	for row, made in zip(rows, plans, strict=True):
		created = _make(row, made, batch.name)
		_remember(batch, row, created["model"], created["mapping"])
		batch.items[-1].created = "\n".join(created["records"])
		batch.items[-1].made_in_words = made_in_words(batch.items[-1].created)
	_finish_batch(batch)
	return batch.name


def pim_makes_items():
	"""True when this site's PIM makes ERPNext Items (its decision D14, from cetech_pim 0.16)."""
	try:
		from cetech_pim.services.items import settings
	except ImportError:
		return False
	return bool(settings().enabled)


def plan(row):
	"""Everything needed to take one store product in, worked out without writing. Raises CannotTakeIn."""
	from cetech_pim.services.variants import family_variant_dimensions

	record = json.loads(frappe.db.get_value(PRODUCT, row.name, "store_record") or "{}")
	store = row.external_instance
	categories = _confirmed(store, "Category")
	family = category = None
	for entry in record.get("categories") or []:
		line = categories.get(str(entry.get("id")))
		if line:
			family = family or line.pim_family
			category = category or line.pim_category
	if not family:
		names = ", ".join(_clean(entry.get("name")) for entry in record.get("categories") or []) or _("none")
		raise CannotTakeIn(
			_("none of its categories ({0}) is mapped to a PIM family yet. Map one in The Map.").format(names)
		)
	brands = _confirmed(store, "Brand")
	brand = next(
		(brands[str(b.get("id"))].brand for b in record.get("brands") or [] if str(b.get("id")) in brands),
		None,
	)
	dimensions = family_variant_dimensions(family)
	attributes = {key: line.pim_attribute for key, line in _confirmed(store, "Attribute").items()}

	if row.kind == "Variable":
		variations = frappe.get_all(
			PRODUCT,
			filters={"parent_product": row.name, "gone_from_store": 0},
			fields=["name", "store_id", "store_record"],
			order_by="store_id asc",
		)
		if not variations:
			raise CannotTakeIn(_("the store gives no variations for it."))
		items = [(v.name, v.store_id, json.loads(v.store_record or "{}")) for v in variations]
	else:
		items = [(None, None, record)]

	planned, seen = [], set()
	for line_name, store_id, item in items:
		values = {}
		for dimension in dimensions:
			text = _shop_value(item, attributes, dimension.attribute, single=row.kind != "Variable")
			if text is None:
				raise CannotTakeIn(
					_(
						"no {0} for {1}: the store's attribute for it is not mapped to {0}, or has no value."
					).format(dimension.attribute_name, _clean(item.get("name")) or _("it"))
				)
			values[dimension.attribute] = read_value(dimension, text)
		combination = json.dumps(values, sort_keys=True, default=str)
		if dimensions and combination in seen:
			raise CannotTakeIn(_("two of its variations have the same values: {0}.").format(combination))
		seen.add(combination)
		label = None
		if not dimensions and row.kind == "Variable":
			label = _clean(
				", ".join(str(a.get("option") or "") for a in item.get("attributes") or [])
			) or str(store_id)
		planned.append({"store_product": line_name, "store_id": store_id, "values": values, "label": label})
	# The store's name, whole, as Take in as imported keeps it (Frank, 5 Dec 2026).
	name = _clean(record.get("name") or row.title)[:140]
	if not name:
		raise CannotTakeIn(_("it has no name at the store."))
	return {"name": name, "family": family, "category": category, "brand": brand, "items": planned}


def read_value(dimension, text):
	"""A store's value as the PIM's attribute takes it. Raises CannotTakeIn when it cannot be read."""
	kind = dimension.data_type
	text = _clean(text)
	if kind == "Select":
		wanted = _normal(text)
		for option in frappe.get_all(
			"PIM Attribute Option",
			filters={"attribute": dimension.attribute, "enabled": 1},
			fields=["name", "option_code", "option_label"],
		):
			if wanted in (_normal(option.option_label), _normal(option.option_code)):
				return option.name
		raise CannotTakeIn(
			_(
				"{0} '{1}' is not one of the PIM's choices for {0}. Add it as a choice, or correct it at the store."
			).format(dimension.attribute_name, text)
		)
	if kind == "Measurement":
		found = NUMBER.match(text)
		if not found:
			raise CannotTakeIn(
				_("{0} '{1}' is not a number with a unit.").format(dimension.attribute_name, text)
			)
		value = flt(found.group(1).replace(",", "."))
		uom = _unit(dimension.attribute, found.group(2))
		if not uom:
			raise CannotTakeIn(
				_("{0} '{1}': the unit '{2}' is not one the PIM allows for {0}.").format(
					dimension.attribute_name, text, found.group(2) or _("none")
				)
			)
		return {"value": value, "uom": uom}
	if kind in ("Integer", "Decimal"):
		found = NUMBER.match(text)
		if not found:
			raise CannotTakeIn(_("{0} '{1}' is not a number.").format(dimension.attribute_name, text))
		return found.group(1).replace(",", ".")
	if kind == "Boolean":
		if _normal(text) in ("yes", "true", "1"):
			return 1
		if _normal(text) in ("no", "false", "0"):
			return 0
		raise CannotTakeIn(_("{0} '{1}' is not yes or no.").format(dimension.attribute_name, text))
	if kind == "Text":
		return text
	raise CannotTakeIn(_("{0} cannot be filled from the store.").format(dimension.attribute_name))


@frappe.whitelist(methods=["POST"])
def undo_take_in(batch):
	"""Remove what a Take In As New batch made, newest first, while none of it is in use.

	Each ERPNext Item goes through the PIM's own removal (`remove_item_made_by_pim`), which removes
	only an Item the PIM made and keeps one with a price, a stock record or variants: deleting it
	here would have had ERPNext drop its prices without a word. An Item kept is said on the batch,
	with why; the rest of the undo goes through.
	"""
	_check_manager()
	doc = frappe.get_doc(BATCH, batch)
	if doc.action != TAKE_IN or doc.status != "Done":
		frappe.throw(_("This is not a Take In As New batch that can be undone."), frappe.ValidationError)
	removed, kept = 0, []
	frappe.db.savepoint("bridge_undo_take_in")
	try:
		for item in doc.items:
			# First the store products, which point at what the batch made; then what it made.
			frappe.db.set_value(
				PRODUCT,
				item.store_product,
				{
					"match_status": item.before_match_status or "Not Matched Yet",
					"matched_doctype": None,
					"matched_record": None,
					"matched_by": None,
					"intake_state": item.before_intake_state or WAITING,
					"intake_batch": None,
				},
			)
			# Its variations let go of what the batch made, so that it can be removed; their
			# matches are worked out again at the end, once it is gone.
			frappe.db.sql(
				f"""update `tab{PRODUCT}` set intake_state = %s, intake_batch = null, match_status = 'Not Matched Yet',
				matched_doctype = null, matched_record = null, matched_by = null where parent_product = %s""",
				(item.before_intake_state or WAITING, item.store_product),
			)
			# The batch keeps what it made in words (Made by This Batch), not as a link that would
			# stop it being removed. Nothing is forced past the PIM's own rules on deleting.
			frappe.db.set_value(item.doctype, item.name, {"pim_record": None, "mapping": None})
			for line in reversed((item.created or "").split("\n")):
				if not line.strip():
					continue
				doctype, name = line.split(": ", 1)
				if not frappe.db.exists(doctype, name):
					continue
				if doctype == "Item":
					# Last, after the item (PIM SKU) that linked it.
					why = _remove_item(name)
					if why:
						kept.append(why)
					else:
						removed += 1
				else:
					frappe.delete_doc(doctype, name, ignore_permissions=True, force=doctype == MAPPING)
		# Each variation back to its match before the take-in (its own SKU matched or not).
		match_variations_again([item.store_product for item in doc.items])
	except (frappe.LinkExistsError, frappe.ValidationError, frappe.PermissionError) as exc:
		frappe.db.rollback(save_point="bridge_undo_take_in")
		refused = why_undo_refused(exc, batch)
		if refused:
			frappe.throw(refused, frappe.ValidationError)
		why = frappe.utils.escape_html(str(exc))[:300]
		frappe.throw(
			_(
				"This batch cannot be undone: something it made is now in use or approved ({0}). Nothing was removed."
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
			"undo_note": _undo_said(len(doc.items), removed, kept),
		},
	)
	return "Undone"


def why_undo_refused(exc, batch):
	"""What the person is told when an undo was stopped by the server, not by something in use; else None.

	Call it while the error is being handled, after the rollback. Two cases (laptop, 5 Dec 2026, and
	the review of 0.13.3):

	- The server's list of waiting background work is full, so Frappe 16 refuses the clean-up job a
	  removal queues: `QueueOverloaded`, or, for a person who is not a System Manager, a bare
	  permission refusal from Frappe's own check of the queue. That passes: try again later.
	- Any other error with no words of its own, such as a permission refusal somewhere in the PIM or
	  ERPNext. It is written to the Error Log, named after the batch, and the person is given its
	  time to pass on, so that the System Manager can find why.

	An error with words of its own returns None: the caller says what it says.
	"""
	if isinstance(exc, frappe.QueueOverloaded):
		return not_undone_just_now()
	if frappe.utils.strip_html(str(exc)).strip():
		return None
	if jobs_queue_full():
		return not_undone_just_now()
	log = frappe.log_error(
		title=f"Undo of intake batch {batch} refused", reference_doctype=BATCH, reference_name=batch
	)
	when = (log and log.get("creation")) or now_datetime()
	return _(
		"The undo of this batch was refused, and nothing was removed. Give the System Manager this time, {0}: the Error Log says why."
	).format(frappe.utils.format_datetime(when))


def not_undone_just_now():
	"""What an undo says when the server's list of waiting background work is full."""
	return _(
		"This batch could not be undone just now, and nothing was removed: the server has too much work waiting. Try again in a few minutes; if it is refused again, tell the System Manager."
	)


def jobs_queue_full():
	"""True when Frappe 16 would refuse a new background job because its list of waiting work is full.

	Frappe's own test (`frappe/utils/background_jobs.py`, `_check_queue_size`), made without raising,
	on the queue a removal's clean-up job goes to. False when the queue cannot be read.
	"""
	from frappe.utils import cint
	from frappe.utils.background_jobs import MAX_QUEUED_JOBS, _site_count, get_queue

	try:
		limit = (cint(frappe.conf.max_queued_jobs) or MAX_QUEUED_JOBS) + _site_count() * 50
		return cint(get_queue("default").count) >= limit
	except Exception:
		return False


def _remove_item(code):
	"""Have the PIM remove an ERPNext Item it made. None when removed; otherwise why it was kept."""
	from cetech_pim.services.items import remove_item_made_by_pim

	savepoint = "bridge_undo_item_" + re.sub(r"[^A-Za-z0-9_]", "_", code)[:40]
	frappe.db.savepoint(savepoint)
	try:
		remove_item_made_by_pim(code)
	except frappe.ValidationError as exc:  # in use in ERPNext (a price, stock, variants, a link)
		frappe.db.rollback(save_point=savepoint)
		frappe.clear_last_message()
		from cetech_pim.services.content import plain_text

		return plain_text(str(exc))[:500]
	return None


def _undo_said(products, removed, kept):
	"""What the undo of a Take In As New batch removed, and each ERPNext Item it kept with why."""
	said = [
		_("1 product removed, with its items")
		if products == 1
		else _("{0} products removed, with their items").format(products)
	]
	if removed:
		said.append(
			_("1 ERPNext Item the PIM had made removed")
			if removed == 1
			else _("{0} ERPNext Items the PIM had made removed").format(removed)
		)
	text = "; ".join(said) + "."
	if kept:
		text += " " + _("Kept: {0}").format(" ".join(kept))
	return text[:2000]


# Inside
# ------


def _make(row, made, batch):
	from cetech_pim.services.items import create_sku_with_item

	records = []
	model = frappe.get_doc(
		{
			"doctype": MODEL,
			"product_name": made["name"],
			"product_family": made["family"],
			"primary_category": made["category"],
			"brand": made["brand"],
			"no_manufacturer_model": 1,
			"lifecycle_status": "Draft",
		}
	).insert()
	records.append(f"{MODEL}: {model.name}")
	mapping = record_external_identity(row.external_instance, MODEL, model.name, row.store_id, "product")
	records.append(f"{MAPPING}: {mapping.name}")
	for item in made["items"]:
		result = create_sku_with_item(
			model.name, variant_values=item["values"] or None, variant_label=item["label"]
		)
		# Undone newest first: the SKU, which links the Item, has to go before the Item.
		records.append(f"Item: {result['erp_item']}")
		records.append(f"{SKU}: {result['sku']}")
		if item["store_product"]:
			kept = record_external_identity(
				row.external_instance, SKU, result["sku"], item["store_id"], "variation"
			)
			records.append(f"{MAPPING}: {kept.name}")
			frappe.db.set_value(
				PRODUCT,
				item["store_product"],
				{
					"match_status": MATCHED,
					"matched_doctype": SKU,
					"matched_record": result["sku"],
					"matched_by": _("Taken in as new by {0} in intake batch {1}").format(
						frappe.session.user, batch
					),
					"intake_state": TAKEN_IN,
					"intake_batch": batch,
				},
			)
	frappe.db.set_value(
		PRODUCT,
		row.name,
		{
			"match_status": MATCHED,
			"matched_doctype": MODEL,
			"matched_record": model.name,
			"matched_by": _("Taken in as new by {0} in intake batch {1}").format(frappe.session.user, batch),
			"intake_state": TAKEN_IN,
			"intake_batch": batch,
		},
	)
	return {"model": model.name, "mapping": mapping.name, "records": records}


def _confirmed(store, kind):
	"""Store key to map line, for lines a person mapped. Suggestions alone are not used."""
	return {
		line.shop_key: line
		for line in frappe.get_all(
			LINE,
			filters={"external_instance": store, "kind": kind, "state": "Mapped"},
			fields=["shop_key", "pim_family", "pim_category", "pim_attribute", "brand"],
		)
	}


def _shop_value(item, attributes, pim_attribute, single):
	"""The store's value for one PIM attribute: a variation's option, or a simple product's one option."""
	for attribute in item.get("attributes") or []:
		key = attribute.get("slug") or f"local:{_normal(attribute.get('name'))}"
		if attributes.get(key) != pim_attribute:
			continue
		if attribute.get("option") not in (None, ""):
			return str(attribute["option"])
		options = attribute.get("options") or []
		if single and len(options) == 1:
			return str(options[0])
	return None


def _unit(attribute, written):
	"""The ERPNext unit a store's unit word means, among those the PIM allows for the attribute.

	As written first ("W", "mm", "Litre"); then a plural as its unit: "Watts" is Watt, "Liters"
	is Litre, "Inches" is Inch (seen on the staging shop, 5 Dec 2026). A plural is read only on
	an attribute that lists its units, and only as one of them; it is compared with unit names
	only, never with symbols, so that "ms" is not read as "m". A word that is not a unit the
	attribute allows ("pcs", "steps") is still refused, and so is every plural on an attribute
	that lists no units: there "4 Boxes", "2 Pairs" or "5 Sets" is a count, not a measurement.
	"""
	written = _normal(written).replace(" ", "")
	if not written:
		return None
	allowed = frappe.get_all("PIM Attribute Unit", filters={"parent": attribute}, pluck="uom")
	units = frappe.get_all(
		"UOM", filters={"name": ("in", allowed)} if allowed else {"enabled": 1}, fields=["name", "symbol"]
	)
	found = _unit_named(units, written, symbols=True)
	if found or not allowed:
		return found
	for ending in ("s", "es"):
		singular = written[: -len(ending)] if written.endswith(ending) else ""
		if len(singular) >= 3:
			found = _unit_named(units, singular, symbols=False)
			if found:
				return found
	return None


def _unit_named(units, word, symbols):
	if symbols:
		for unit in units:
			if word in (_normal(unit.symbol).replace(" ", ""), _normal(unit.name).replace(" ", "")):
				return unit.name
	meant = _spelling(UNIT_WORDS.get(word, word))
	for unit in units:
		name = _spelling(_normal(unit.name))
		if meant in (name, name.rstrip("s")):
			return unit.name
	return None


def _spelling(word):
	"""Litre and liter, metre and meter, as one word: ERPNext writes Litre but Millimeter."""
	return re.sub(r"tre\b", "ter", word)
