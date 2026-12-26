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
- A row whose words were approved with search phrases (PIM D74) carries them as ``search_words``, a
  list, beside its ``text``: they are for the shop's search and its tags, no longer for staff only.
  The helper file does not use them yet; whoever looks after the shop reads them from the same
  field. A row without phrases is as it was before.
- With **Send Only the Words for This Shop's Country** ticked as well (off), the words for places
  of other countries than the connection's market stay behind (``shop_words.py``).
"""

import json

import frappe

from cetech_commerce_bridge import shop_words
from cetech_commerce_bridge.woocommerce.client import CONNECTION

SWITCH = "send_local_words"
PLAN_KEY = "pim_local_words"
META = "_cetech_local_words"
FIELDS = ("place", "place_name", "kind", "inside", "country", "only_here", "locale", "text")
# What a customer or a search engine sees, in a row's ``text``.
SHOWN = ("title", "short_description", "long_description", "seo_title", "meta_description")
# A row's approved search phrases, a list beside its ``text``; left out of a row that has none.
PHRASES = shop_words.PHRASES


def is_on(external_instance):
	return bool(frappe.db.get_value(CONNECTION, {"external_instance": external_instance}, SWITCH))


def words_of(product_model, listing):
	"""The approved words of a product for the shop its listing is on, as the shop gets them."""
	surface = frappe.db.get_value("PIM Listing", listing, "sales_surface")
	# A connection is named after its store.
	store = frappe.db.get_value("PIM Sales Surface", surface, "external_instance")
	country = shop_words.setting_of(store).country if store else None
	rows = []
	for row in shop_words.approved(product_model, surface, country):
		text = {box: row["text"][box] for box in SHOWN if row["text"].get(box)}
		phrases = shop_words.phrases_of(row)
		if text or phrases:
			rows.append(
				{
					**{field: row[field] for field in FIELDS},
					"text": text,
					**({PHRASES: phrases} if phrases else {}),
				}
			)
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
