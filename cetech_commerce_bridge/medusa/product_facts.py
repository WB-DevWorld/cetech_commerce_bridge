# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a Medusa storefront shows and filters beside a product's words: its specifications, its words for
search engines, and what a carrier must know (asked for by the CETECH shop's team, 24 Dec 2026).

Off until a System Manager ticks Send Specifications, Search Words and Handling on the connection. All of
it comes from the PIM's approved copy, and goes in the product's metadata:

- ``cetech_specifications``: ``[{"code", "name", "value", "unit"}]`` in the PIM's order. Names, choices and
  units are in the language of the product's first listing. A yes-or-no value is true or false, for the
  storefront to word. The values a customer chooses between (colour, size) are the variants' options, not
  here. The PIM's approved copy names no group, so none is sent.
- ``cetech_search``: ``{"en-GH": {"title", "description"}}``, one entry for each language that has them.
- ``cetech_handling``: ``{"fragile", "contains_battery", "flammable"}``, each true when it is ticked in the
  PIM on the family or on any pack listed. It says what the goods are. Which countries take them is for
  the shop and its carrier.

With the box ticked all three are always there, empty when the PIM has nothing, so that a value taken away
in the PIM goes away at the store.
"""

SWITCH = "send_product_facts"
SPECIFICATIONS = "cetech_specifications"
SEARCH = "cetech_search"
HANDLING = "cetech_handling"
FLAGS = ("fragile", "contains_battery", "flammable")


def product_facts(payloads):
	"""The three metadata entries of one product, from the approved copies of its listings, the leading one first."""
	return {
		SPECIFICATIONS: specifications(payloads[0]),
		SEARCH: search_words(payloads),
		HANDLING: handling(payloads),
	}


def specifications(payload):
	rows = []
	for entry in payload.get("attributes") or []:
		value = _text(entry.get("option_label"))
		unit = None
		if value is None:
			value, unit = _value(entry.get("value")), _unit(entry)
		name = _text(entry.get("attribute_name"))
		if value is None or not name:
			continue
		rows.append({"code": entry.get("attribute_code"), "name": name, "value": value, "unit": unit})
	return rows


def search_words(payloads):
	found = {}
	for payload in payloads:
		locale = (payload.get("listing") or {}).get("locale")
		content = payload.get("content") or {}
		words = {
			"title": _text(content.get("seo_title")),
			"description": _text(content.get("meta_description")),
		}
		if locale and any(words.values()):
			found.setdefault(locale, words)
	return found


def handling(payloads):
	said = [(payload.get("logistics") or {}).get("handling") or {} for payload in payloads]
	return {flag: any(bool(one.get(flag)) for one in said) for flag in FLAGS}


def _value(value):
	if value is None or isinstance(value, dict | list):
		return None
	if isinstance(value, bool):
		return value
	if isinstance(value, float):
		return str(int(value)) if value.is_integer() else format(value, "f").rstrip("0").rstrip(".")
	return _text(str(value))


def _unit(entry):
	return next(
		(text for key in ("unit_symbol", "unit_name", "unit") if (text := _text(entry.get(key)))), None
	)


def _text(value):
	return value.strip() or None if isinstance(value, str) else None
