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
- ``cetech_handling``: ``{"fragile", "contains_battery", "flammable", "sent_abroad"}``. The first three are
  true when ticked in the PIM on the family or on any pack listed, and null when not: an empty box may
  mean that nobody looked, so false is never sent. ``sent_abroad`` is "yes", "ask_first",
  "no" or null, the strictest answer of the packs listed (PIM D49); null is not decided, and means not
  sold abroad, as with a PIM that does not know the question.

**Key features** have a box of their own, Send Key Features (asked for with the new CETECH shop design,
24 Dec 2026), and go as ``cetech_key_features``: ``{"en-GH": ["...", "..."]}``, the PIM's key features in
its order, as plain text, one entry for each language that has them.

**Product page details**, also with a box of their own, Send Product Page Details (the same design):

- Medusa's own ``subtitle``: the short description, in the leading language; empty when it is the description already.
- ``cetech_model``: the manufacturer's model number, or null.
- ``cetech_applications``: ``["..."]``, what it is used for, in the leading language.
- ``cetech_picture_words``: ``{picture address: words}``, what each picture shows, only for pictures without the
  public picture store: with it, ``cetech_pictures`` already carries them as ``alt``.
- the variant's own ``barcode`` at Medusa: ERPNext's, when it is a GTIN. A pack only has one of its own unit,
  because Medusa takes a barcode once. One the store has on another variant is left out and named.
- ``cetech_related``: ``{"needs": ["PRODUCT-CODE"]}``, the products a person said go with it, in their order, by
  the ``external_id`` they have at the store. A shop leaves out what it does not have.
- the variant's ``cetech_unit``: the unit it is sold in, as ERPNext names it ("Yard").

With its box ticked each entry is always there, empty when the PIM has nothing, so that a value taken away
in the PIM goes away at the store.
"""

try:
	from cetech_pim.api import sent_abroad
except ImportError:  # a PIM before the question (D49): nobody has answered it
	sent_abroad = None
try:
	from cetech_pim.api import goes_with
except ImportError:  # a PIM before the list (D51): nothing is said to go with a product
	goes_with = None
try:
	from cetech_pim.api import specification_groups
except ImportError:  # a PIM before the groups could be asked for (D50): no entry names one
	specification_groups = None

SWITCH = "send_product_facts"
KEY_FEATURES_SWITCH = "send_key_features"
KEY_FEATURES = "cetech_key_features"
PAGE_DETAILS_SWITCH = "send_page_details"
MODEL_NUMBER = "cetech_model"
APPLICATIONS = "cetech_applications"
RELATED = "cetech_related"
PICTURE_WORDS = "cetech_picture_words"
SPECIFICATIONS = "cetech_specifications"
SEARCH = "cetech_search"
HANDLING = "cetech_handling"
FLAGS = ("fragile", "contains_battery", "flammable")


def product_facts(payloads, listings=()):
	"""The three metadata entries of one product, from the approved copies of its listings, the leading one first.
	``listings``: the PIM Listings they are of."""
	return {
		SPECIFICATIONS: specifications(payloads[0]),
		SEARCH: search_words(payloads),
		HANDLING: {**handling(payloads), "sent_abroad": abroad(listings)},
	}


def specifications(payload):
	rows = []
	chosen = {}  # code: its line, for a detail picked from a list
	for entry in payload.get("attributes") or []:
		value = _text(entry.get("option_label"))
		unit = None
		if value is None:
			value, unit = _value(entry.get("value")), _unit(entry)
		name = _text(entry.get("attribute_name"))
		if value is None or not name:
			continue
		code = entry.get("attribute_code")
		# A detail with several choices has one entry for each: one line for the customer.
		if entry.get("option_code") and code in chosen:
			chosen[code]["value"] += f", {value}"
			continue
		rows.append({"code": code, "name": name, "value": value, "unit": unit})
		if entry.get("option_code"):
			chosen[code] = rows[-1]
	if specification_groups:
		language = (payload.get("listing") or {}).get("locale")
		groups = specification_groups([row["code"] for row in rows], language)
		for row in rows:
			group = groups.get(row["code"]) or {}
			row.update(group=group.get("name"), group_order=group.get("order"))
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


def key_features(payloads):
	"""``{language: [feature]}`` from the approved copies of a product's listings, the leading one first."""
	found = {}
	for payload in payloads:
		locale = (payload.get("listing") or {}).get("locale")
		lines = [
			text for line in (payload.get("content") or {}).get("benefits") or [] if (text := _text(line))
		]
		if locale and lines:
			found.setdefault(locale, lines)
	return found


def page_details(payload):
	"""The metadata of Send Product Page Details that is in the leading approved copy."""
	uses = (payload.get("taxonomy") or {}).get("applications") or []
	return {
		MODEL_NUMBER: _text((payload.get("product") or {}).get("manufacturer_model")),
		APPLICATIONS: [name for row in uses if (name := _text(row.get("application_name")))],
	}


def related(model):
	"""The metadata of the products that go with this PIM product; empty when nobody has picked any."""
	picked = goes_with([model]).get(model) if goes_with and model else None
	return {RELATED: {"needs": picked or []}}


def handling(payloads):
	said = [(payload.get("logistics") or {}).get("handling") or {} for payload in payloads]
	return {flag: any(bool(one.get(flag)) for one in said) or None for flag in FLAGS}


def abroad(listings):
	"""The strictest answer of these listings' packs; None while one of them is not decided."""
	if not sent_abroad or not listings:
		return None
	said = set(sent_abroad(listings).values())
	return next((answer for answer in (None, "no", "ask_first", "yes") if answer in said), None)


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
