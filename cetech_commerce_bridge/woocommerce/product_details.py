# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A product's details, key features and model, sent to a WooCommerce shop's own fields. Off by default.

A specification already goes as a visible attribute of the product, which is one long list of names and
texts. The shop's plugin ``shop_helpers/cetech-product-details`` has a field for each detail of the PIM's
dictionary, by the same code, and shows them in sections: specifications, compatibility, what is in the
box, use and care, safety and warranty. This gives it those, from the sealed copy of the listing.

- Only while **Send Product Details** is ticked on the Store Connection. The change on the send list
  carries them as ``pim_product_details``; the sender takes that out in any case and reads the tick
  again at the moment of sending, then gives them as ``cetech_details``.
- Only on a product (a simple product, or the main product of one with choices). What a customer
  chooses is not among them: the shop shows every choice itself.
- They are the PIM's whole answer: a detail taken away in the PIM leaves the shop's field. What the PIM
  does not say stays as staff typed it at the shop.
- A shop without the plugin leaves the entry unread and is otherwise sent the same product. The attempt
  then says so.
"""

import frappe

from cetech_commerce_bridge.medusa.product_facts import key_features, specifications
from cetech_commerce_bridge.woocommerce.client import CONNECTION

SWITCH = "send_product_details"
PLAN_KEY = "pim_product_details"
FIELD = "cetech_details"


def is_on(external_instance):
	return bool(frappe.db.get_value(CONNECTION, {"external_instance": external_instance}, SWITCH))


def details_of(payload, chosen=()):
	"""What the shop gets for one product. ``chosen``: the names of what a customer chooses, left out."""
	rows, by_code = {}, {}
	entries = _own_first(payload)
	for entry in entries:
		by_code.setdefault(entry.get("attribute_code"), []).append(entry)
	# One line for each detail, in words and under its group, as the Medusa shops get it.
	for line in specifications({**payload, "attributes": entries}):
		code, name = line["code"], line["name"]
		if not code or name in chosen or code in rows:
			continue
		options = [entry["option_code"] for entry in by_code[code] if entry.get("option_code")]
		value = list(dict.fromkeys(options)) or line["value"]
		unit = None if options else next((entry.get("unit") for entry in by_code[code]), None)
		text = _in_words(line["value"])
		rows[code] = {
			"code": code,
			"name": name,
			"group": line.get("group") or "",
			"value": value,
			"unit": unit or "",
			"text": f"{text} {line['unit']}" if line["unit"] else text,
		}
	language = (payload.get("listing") or {}).get("locale") or ""
	return {
		"source": "pim",
		"language": language,
		"details": list(rows.values()),
		"features": key_features([payload]).get(language, []),
		"model": ((payload.get("product") or {}).get("manufacturer_model") or "").strip(),
	}


def for_store(document, on):
	"""The document as the shop is to get it."""
	document = dict(document)
	details = document.pop(PLAN_KEY, None)
	if on and details is not None:
		document[FIELD] = details
	return document


def read_back(document, back):
	"""A sentence for the attempt, from what the shop shows afterwards."""
	if FIELD not in document:
		return ""
	if not isinstance(back.get(FIELD), dict):
		return (
			" The product details were not taken: the shop does not have the plugin CETECH Product Details."
		)
	count = len(document[FIELD]["details"])
	return f" With it went {count} product detail{'' if count == 1 else 's'}." if count else ""


def _own_first(payload):
	"""The product's own entries, then those of a single item that the product does not say itself."""
	own = payload.get("attributes") or []
	said = {entry.get("attribute_code") for entry in own}
	of_item = (payload.get("variant") or {}).get("values") or []
	return [*own, *(entry for entry in of_item if entry.get("attribute_code") not in said)]


def _in_words(value):
	if isinstance(value, bool):
		return frappe._("Yes") if value else frappe._("No")
	return str(value)
