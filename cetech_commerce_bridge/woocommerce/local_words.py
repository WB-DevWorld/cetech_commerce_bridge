# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A product's words for a place, or for one shop alone, sent to a WooCommerce shop. Off by default.

The PIM keeps them (PIM D37): approved words for a country, a region or a city, or for one sales
surface, holding only the boxes that differ from the product's own text. WooCommerce has one text
for a product, so they go beside it, in the product's own data (``META``), and the shop's helper
file ``shop_helpers/cetech-local-words.php`` shows each customer the right ones. A shop without the
helper goes on showing the product's own text: WordPress does not show a field that starts with an
underscore.

- Only while **Send Words for Places and for This Shop** is ticked on the Store Connection. The
  change on the send list carries them as ``pim_local_words``; the sender takes that out in any case
  and reads the tick again at the moment of sending.
- Only on a product (a simple product, or the main product of one with choices).
- With the tick on, a product without any sends an empty list, so that words withdrawn in the PIM
  leave the shop.
"""

import json

import frappe

from cetech_commerce_bridge.woocommerce.client import CONNECTION

SWITCH = "send_local_words"
PLAN_KEY = "pim_local_words"
META = "_cetech_local_words"
FIELDS = ("place", "place_name", "kind", "inside", "country", "only_here", "locale", "text")
# What a customer or a search engine sees. ``search_words`` are for staff and stay here.
SHOWN = ("title", "short_description", "long_description", "seo_title", "meta_description")


def is_on(external_instance):
	return bool(frappe.db.get_value(CONNECTION, {"external_instance": external_instance}, SWITCH))


def words_of(product_model, listing):
	"""The approved words of a product for the shop its listing is on, as the shop gets them."""
	from cetech_pim.api import approved_local_texts

	surface = frappe.db.get_value("PIM Listing", listing, "sales_surface")
	rows = []
	for row in approved_local_texts(product_model, surface):
		text = {box: row["text"][box] for box in SHOWN if row["text"].get(box)}
		if text:
			rows.append({**{field: row[field] for field in FIELDS}, "text": text})
	return rows


def for_store(document, on):
	"""The document as the shop is to get it, and a sentence for the attempt."""
	document = dict(document)
	rows = document.pop(PLAN_KEY, None)
	if not on or rows is None:
		return document, ""
	document["meta_data"] = [
		*(document.get("meta_data") or []),
		{"key": META, "value": json.dumps(rows, ensure_ascii=False)},
	]
	if not rows:
		return document, ""
	return document, f" With it went its words for {_names(rows)}."


def _names(rows):
	names = list(dict.fromkeys(row.get("place_name") or "this shop alone" for row in rows))
	if len(names) > 5:
		return ", ".join(names[:5]) + f" and {len(names) - 5} more"
	return ", ".join(names)
