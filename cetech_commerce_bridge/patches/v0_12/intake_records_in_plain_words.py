# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The records of Take in as imported made before 30 Nov 2026, as the take-in writes them now.

Found by the checker's look of 30 Nov 2026 (`lane3.localhost`):
- each intake exception keeps the store product's name, so that a PIM Editor, who may not open
  the holding list, can tell which product a line is about;
- a product held back because its categories give it no PIM family keeps the map line that
  decides it, so that the line's Products held back for this line finds it; one the store puts in
  no category is of the kind No Category at the Store;
- the open exceptions whose reason is now worded otherwise (brand not mapped, the web path, a
  product changed at the store, held back for its categories) get the new words, with the
  fingerprint the take-in now gives them, so that a later run does not list them a second time;
- each row of a take-in batch says in words what it made; a row of an undone batch says each
  record was removed since, without looking up its number, which may name a later record now.

Only records the take-in made; on a site without any it does nothing. Running it again changes
nothing. Display only: `modified` is not changed.
"""

import json

import frappe

EXCEPTION = "Bridge Intake Exception"
PRODUCT = "Bridge Store Product"
ROW = "Bridge Intake Batch Item"
BATCH = "Bridge Intake Batch"

# The words of 28 Nov 2026 that changed.
OLD_BRAND_END = " Then choose the brand on the product."
OLD_SUGGESTS = " The Map suggests the brand "
OLD_SUGGESTS_END = "; a person confirms it there."
OLD_WEB_PATH = (
	"The store's address name for it could not be used in the PIM (it is not small letters and "
	"hyphens, or another product's text has it). Give the text an address name by hand."
)
OLD_CUT = "The store's address name for it is longer than the PIM takes ("
OLD_CUT_TO = "so it was cut to "
OLD_CHANGED_END = (
	"The change was not copied: compare the two and change the PIM product by hand, or undo its "
	"intake batch and take it in again."
)


def execute():
	if not frappe.db.table_exists(EXCEPTION) or not frappe.db.has_column(EXCEPTION, "product_name"):
		return
	name_the_products()
	held_back_for_their_categories()
	reword_open_exceptions()
	batch_rows_in_words()


def name_the_products():
	from cetech_commerce_bridge.woocommerce.take_in_imported import product_name

	for store_product, title in frappe.db.sql(
		f"""select e.store_product, p.title from `tab{EXCEPTION}` e
		left join `tab{PRODUCT}` p on p.name = e.store_product
		where coalesce(e.product_name, '') = '' group by e.store_product, p.title"""
	):
		frappe.db.sql(
			f"""update `tab{EXCEPTION}` set product_name = %s
			where store_product = %s and coalesce(product_name, '') = ''""",
			(product_name(title, store_product), store_product),
		)


def held_back_for_their_categories():
	from cetech_commerce_bridge.woocommerce.take_in_imported import (
		CATEGORY_NOT_MAPPED,
		NO_CATEGORY,
		_categories,
		_map_lines,
		category_hold,
		note_key,
	)

	lines = {}
	for row in frappe.get_all(
		EXCEPTION,
		filters={"held_back": 1, "state": "Open", "what_kind": ("in", (CATEGORY_NOT_MAPPED, NO_CATEGORY))},
		fields=["name", "store_product", "external_instance", "map_line"],
	):
		record = json.loads(frappe.db.get_value(PRODUCT, row.store_product, "store_record") or "{}")
		if row.external_instance not in lines:
			lines[row.external_instance] = _map_lines(row.external_instance)["Category"]
		if _categories(record, lines[row.external_instance])[0]:
			continue  # it has a family now: the next run takes it in and closes the line
		kind, written, reason, map_line = category_hold(record, lines[row.external_instance])
		written, reason = str(written)[:2000], str(reason)[:2000]
		frappe.db.set_value(
			EXCEPTION,
			row.name,
			{
				"what_kind": kind,
				"written_at_store": written,
				"reason": reason,
				"map_line": map_line or row.map_line,
				"note_key": note_key(row.store_product, kind, written, reason),
			},
			update_modified=False,
		)


def reword_open_exceptions():
	from cetech_commerce_bridge.woocommerce.take_in_imported import (
		BRAND_NOT_MAPPED,
		CHANGED_AT_STORE,
		TEXT_KEPT,
		brand_reason,
		changed_reason,
		changes_since_taken_in,
		cut_web_path_reason,
		note_key,
		web_path,
		web_path_reason,
	)

	for row in frappe.get_all(
		EXCEPTION,
		filters={"state": "Open", "what_kind": ("in", (BRAND_NOT_MAPPED, TEXT_KEPT, CHANGED_AT_STORE))},
		fields=[
			"name",
			"what_kind",
			"store_product",
			"pim_product",
			"written_at_store",
			"reason",
			"note_key",
		],
	):
		reason, extra, key = row.reason or "", "", None
		written = row.written_at_store or ""
		if row.what_kind == BRAND_NOT_MAPPED and reason.endswith(OLD_BRAND_END):
			suggested = None
			if OLD_SUGGESTS in reason:
				suggested = reason.split(OLD_SUGGESTS, 1)[1].split(OLD_SUGGESTS_END, 1)[0]
			reason = brand_reason(suggested)
		elif row.what_kind == TEXT_KEPT and reason == OLD_WEB_PATH:
			reason = web_path_reason(web_path(written)[0] or None)
		elif row.what_kind == TEXT_KEPT and reason.startswith(OLD_CUT) and OLD_CUT_TO in reason:
			reason = cut_web_path_reason(reason.rsplit(OLD_CUT_TO, 1)[1].rstrip("."))
		elif row.what_kind == CHANGED_AT_STORE and OLD_CHANGED_END in reason and row.pim_product:
			if not frappe.db.exists("PIM Product Model", row.pim_product):
				continue
			reason = changed_reason(written, row.pim_product)
			product = frappe.db.get_value(PRODUCT, row.store_product, ["name", "taken_in_hash"], as_dict=True)
			changes, hashes = changes_since_taken_in(product) if product else ([], [])
			if "; ".join(changes) == written:
				extra = "|".join(hashes)
			else:
				key = row.note_key  # the store changed it again: the next run lists it afresh
		else:
			continue
		reason = str(reason)[:2000]
		frappe.db.set_value(
			EXCEPTION,
			row.name,
			{
				"reason": reason,
				"note_key": key or note_key(row.store_product, row.what_kind, written, reason, extra),
			},
			update_modified=False,
		)


def batch_rows_in_words():
	from cetech_commerce_bridge.woocommerce.intake import made_in_words

	if not frappe.db.has_column(ROW, "made_in_words"):
		return
	# An undone batch's records are gone, and their numbers may name later records now (the upgrade
	# rehearsal of 4 Dec 2026): its rows say only what it made, each removed since.
	for name, created, status in frappe.db.sql(
		f"""select i.name, i.created, b.status from `tab{ROW}` i
		left join `tab{BATCH}` b on b.name = i.parent
		where coalesce(i.created, '') != '' and coalesce(i.made_in_words, '') = ''"""
	):
		words = made_in_words(created, undone=status == "Undone")
		frappe.db.set_value(ROW, name, "made_in_words", words, update_modified=False)
