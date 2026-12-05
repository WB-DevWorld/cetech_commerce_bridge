# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Take the store's HTML codes out of the names a holding list kept before 0.13.3.

WooCommerce hands out the names of products, categories, brands and choices with their HTML
codes ("XH&amp;ZPI", "Business &amp; Industrial"); the rehearsal against the staging shop's real
catalogue (5 Dec 2026) read them so on the batch's Products table and among The Map's examples.
The names are read again from the store's record the line keeps; nothing is asked of the store,
and ``modified`` is not changed.
"""

import json

import frappe

from cetech_commerce_bridge.woocommerce.catalogue_import import PRODUCT, plain_fields, plain_words

CODED = "%&%;%"


def execute():
	if not frappe.db.table_exists(PRODUCT):
		return
	rows = frappe.db.sql(
		f"""select name, parent_product, title, categories, brands, attributes_text
		from `tab{PRODUCT}`
		where concat_ws(' ', title, categories, brands, attributes_text) like %s""",
		(CODED,),
		as_dict=True,
	)
	# Each store record read is kept until the patch ends, a line's and its main product's. On
	# the staging shop's copy that was 1,962 lines, within the laptop's migrate of 1 min 33 s;
	# the live site holds no holding list today, so there it reads nothing (review of 0.13.3,
	# finding 7: left so).
	records = {}

	def record_of(name):
		if name not in records:
			records[name] = json.loads(frappe.db.get_value(PRODUCT, name, "store_record") or "{}")
		return records[name]

	for row in rows:
		record = record_of(row.name)
		if not record:
			continue
		parent = record_of(row.parent_product) if row.parent_product else None
		changed = {
			field: value
			for field, value in plain_fields(record, parent).items()
			if (row.get(field) or None) != value
		}
		if changed:
			frappe.db.set_value(PRODUCT, row.name, changed, update_modified=False)
	# The map's examples are names of products and choices too.
	if frappe.db.table_exists("Bridge Map Line"):
		for name, samples in frappe.db.sql(
			"select name, sample_values from `tabBridge Map Line` where sample_values like %s", (CODED,)
		):
			plain = "\n".join(plain_words(line) for line in (samples or "").split("\n"))
			if plain != samples:
				frappe.db.set_value("Bridge Map Line", name, "sample_values", plain, update_modified=False)
