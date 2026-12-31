# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""One approved listing's sealed copy into one product of the file. Reads nothing by itself.

`build_entry` takes the sealed copy (the PIM's publication payload, contract 1.3 or 1.4) and
what the feed found out about it elsewhere (`facts`: the price, the stock, the link, the
pictures, a GTIN). It returns the attributes in Google's names and the reasons the listing has
to stay out, if any. Nothing is invented: a value Google needs that is not there is a reason,
never a made-up value.

How each attribute is chosen (Google's names; docs/GOOGLE_FEED.md says the same for people):

- ``id``: the offer's Store SKU (``identity.store_sku``), the PIM's plain code; or the SKU of the company
  that sells in the shop, where the shop is given those (``company_sku`` in the facts, found by the feed).
- ``title``: the product's title in the listing's language; for an item that differs from the
  product's other items, its label after a comma ("4 l / Cream"); for a pack, the offer's name.
- ``description``: the long description as plain text, else the short one.
- ``structured_title``, ``structured_description``: written in the files in place of the two above
  when the PIM says the text was written with AI (``written_with_ai`` in the facts), as Google asks.
- ``brand``: the product's brand. None when the product has none: Google says not to invent one.
- ``sale_price``, ``sale_price_effective_date``: the sale the shop is sent from its Store
  Connection's sale price list, when it is lower than the normal price (found by the feed).
- ``gtin``: an ERPNext barcode of the item that is a valid GTIN (found by the feed). A pack the
  shop made up carries its single item's GTIN, as Google's gtin page asks.
- ``mpn``: the product's manufacturer model, for a product without items that differ.
- ``identifier_exists``: ``no`` when there is no GTIN and not both a brand and an MPN.
- ``google_product_category``: the Google category's number, from a 1.4 sealed copy. None when Google's
  list has more exact ones below it (``broad_google_category`` in the facts); ``product_type`` stays.
- ``product_type``: the PIM's category path, "Tools > Power tools > Drills".
- ``color``, ``size``, ``material``, ``pattern``: from the item's variant values whose attribute
  is called so (Colour or Color, Size, Material, Pattern), else from the product's own values.
  When no variant value is a size and exactly one other variant value is left, it is the size
  (a paint's Volume, "4 Litre"). Units are written in full (decision D23).
  A value whose attribute is called exactly so comes before one that only ends so (Material before
  Sole Material).
- ``condition``: the product's Condition (the PIM's detail ``condition``); without one, ``new``.
  Google counts goods whose pack was opened as used.
- ``gender``, ``age_group``, ``size_system``, ``size_type``: from the PIM's details of those codes,
  when the choice is one Google has a word for.
- ``unit_pricing_measure``: the net volume, else the net weight, times the pack's quantity.
- ``product_highlight``: the product's key features, when there are two or more.
- ``product_detail``: the product's other specifications, name and value.
- ``multipack``: a pack offer's quantity.
- ``item_group_id`` is given afterwards by the feed, to items of one product that differ.
"""

import re
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser

ATTRIBUTE_ORDER = (
	"id",
	"title",
	"description",
	"link",
	"image_link",
	"additional_image_link",
	"availability",
	"price",
	"sale_price",
	"sale_price_effective_date",
	"brand",
	"gtin",
	"mpn",
	"identifier_exists",
	"condition",
	"google_product_category",
	"product_type",
	"item_group_id",
	"color",
	"size",
	"material",
	"pattern",
	"gender",
	"age_group",
	"size_system",
	"size_type",
	"unit_pricing_measure",
	"multipack",
	"product_highlight",
	"product_detail",
)

# Google attribute <- the words a PIM attribute may be called by (its name or its code's last part).
VARIANT_ATTRIBUTES = {
	"color": ("colour", "color", "colours", "colors"),
	"size": ("size", "sizes", "sizelabel"),
	"material": ("material", "materials"),
	"pattern": ("pattern", "patterns"),
}
# Not one of Google's names: which of title and description the files give as written with AI.
WRITTEN_WITH_AI = "written_with_ai"
IN_STOCK = "in_stock"
OUT_OF_STOCK = "out_of_stock"
NEW = "new"

# PIM detail -> {its choice: Google's word}. The codes are those of the PIM's ready-made kinds of
# product; a detail or choice of another code is not guessed at.
CHOICES = {
	"condition": {"new": NEW, "refurbished": "refurbished", "used": "used", "open_box": "used"},
	"gender": {"women": "female", "girls": "female", "men": "male", "boys": "male", "anyone": "unisex"},
	"age_group": {
		"newborn_up_to_3_months": "newborn",
		"infant_3_to_12_months": "infant",
		"toddler_1_to_5_years": "toddler",
		"child_5_to_13_years": "kids",
		"adult": "adult",
	},
	"size_system": {"eu": "EU", "uk": "UK", "us": "US", "china": "CN"},
	"size_type": {
		"regular": "regular",
		"petite": "petite",
		"plus_size": "plus",
		"tall": "tall",
		"big": "big",
		"maternity": "maternity",
	},
}
# What the price is compared by, the first one given; and Google's names for ERPNext's units.
MEASURES = ("net_amount", "net_volume", "net_weight")
MEASURE_UNITS = {
	"Millilitre": "ml",
	"Centilitre": "cl",
	"Litre": "l",
	"Gallon Liquid (US)": "gal",
	"Milligram": "mg",
	"Gram": "g",
	"Kg": "kg",
	"Ounce": "oz",
	"Pound": "lb",
}
# Google takes 2 to 100 highlights and up to 100 details, each of 1 to 150 characters.
HIGHLIGHTS_FEWEST, HIGHLIGHTS_MOST, DETAILS_MOST, LINE_LENGTH = 2, 10, 100, 150


@dataclass
class FeedEntry:
	"""One listing's product in the file, or the reasons it stays out."""

	listing: str
	product_code: str | None = None
	single_unit: bool = True
	differs: bool = False
	attributes: dict = field(default_factory=dict)
	left_out: list = field(default_factory=list)
	findings: list = field(default_factory=list)
	# Things worth knowing found while the entry was made, shown with the check's warnings.
	notes: list = field(default_factory=list)

	@property
	def item_id(self):
		return self.attributes.get("id")


def build_entry(listing, payload, facts, translate=None):
	"""The feed entry for one listing. ``facts`` holds what the feed found outside the sealed copy.

	facts: ``price`` ("12.50" or None), ``currency``, ``price_list``, ``in_stock`` (bool),
	``link`` (or None with ``link_missing``, a sentence), ``main_picture`` (or None with
	``picture_missing``), ``more_pictures`` (list), ``gtin`` (or None), ``item`` (ERPNext Item),
	``sale_price`` ("9.50" or None) with ``sale_dates`` (Google's "start/end", or empty when the
	sale runs from now with no end), ``written_with_ai`` (the names of the sealed copy's texts that
	were written with AI) and ``notes`` (sentences worth knowing).
	"""
	_ = translate or (lambda text: text)
	product = payload.get("product") or {}
	content = payload.get("content") or {}
	identity = payload.get("identity") or {}
	offer = payload.get("offer") or {}
	variant = payload.get("variant") or {}
	values = [row for row in variant.get("values") or [] if isinstance(row, dict)]
	single_unit = identity.get("single_unit")
	single_unit = True if single_unit is None else bool(single_unit)
	entry = FeedEntry(
		listing=listing,
		product_code=product.get("product_model_code"),
		single_unit=single_unit,
		differs=bool(values),
	)
	attributes = {}
	reasons = entry.left_out

	attributes["id"] = (facts.get("company_sku") or identity.get("store_sku") or "").strip()
	if not attributes["id"]:
		reasons.append(
			_(
				"It has no Store SKU. Open its offer and save it, so that the PIM gives it one, then prepare the listing again."
			)
		)

	base = clean_text(content.get("title") or product.get("product_name"))
	parts = [base]
	if values and variant.get("label"):
		parts.append(clean_text(variant["label"]))
	if not single_unit and offer.get("display_label"):
		parts.append(clean_text(offer["display_label"]))
	attributes["title"] = ", ".join(part for part in parts if part)
	if not base:
		reasons.append(
			_(
				"Its product has no title. Add the title on the product's text, have it approved, then prepare the listing again."
			)
		)

	attributes["description"] = plain_text(content.get("long_description")) or plain_text(
		content.get("short_description")
	)
	if not attributes["description"]:
		reasons.append(
			_(
				"Its product has no description. Add a long description on the product's text, have it approved, then prepare the listing again."
			)
		)

	used = {
		"title": "title" if clean_text(content.get("title")) else "",
		"description": "long_description"
		if plain_text(content.get("long_description"))
		else "short_description",
	}
	by_ai = [name for name, text in used.items() if text in (facts.get(WRITTEN_WITH_AI) or [])]

	attributes["link"] = facts.get("link") or ""
	if not attributes["link"]:
		reasons.append(facts.get("link_missing") or _("It has no page on the shop yet."))

	attributes["image_link"] = facts.get("main_picture") or ""
	if not attributes["image_link"]:
		reasons.append(facts.get("picture_missing") or _("It has no main picture that anyone may open."))
	attributes["additional_image_link"] = list(facts.get("more_pictures") or [])[:10]

	if not facts.get("item"):
		reasons.append(
			_(
				"Its item has no ERPNext Item, so it has no price or stock. Link the item to its ERPNext Item, then prepare the listing again."
			)
		)
		attributes["availability"] = ""
		attributes["price"] = ""
	else:
		attributes["availability"] = IN_STOCK if facts.get("in_stock") else OUT_OF_STOCK
		price = facts.get("price")
		attributes["price"] = f"{price} {facts.get('currency')}" if price else ""
		if not price:
			reasons.append(
				_(
					"Its item {0} has no price in the price list {1} for today. Give it a price there, then make the file again."
				).format(facts.get("item"), facts.get("price_list"))
			)
		elif facts.get("sale_price"):
			attributes["sale_price"] = f"{facts['sale_price']} {facts.get('currency')}"
			attributes["sale_price_effective_date"] = facts.get("sale_dates") or ""
	entry.notes.extend(facts.get("notes") or [])

	brand = clean_text(product.get("brand"))
	attributes["brand"] = brand
	attributes["gtin"] = facts.get("gtin") or ""
	mpn = clean_text(product.get("manufacturer_model")) if not values else ""
	attributes["mpn"] = mpn
	if not attributes["gtin"] and not (brand and mpn):
		attributes["identifier_exists"] = "no"
	else:
		attributes["identifier_exists"] = ""
	details = [*values, *(payload.get("attributes") or [])]
	attributes.update(chosen_words(details))
	attributes["condition"] = attributes.get("condition") or (NEW if facts.get("no_condition_is_new") else "")
	if not attributes["condition"]:
		# Google reads a missing condition as new, so leaving the word out would say it too.
		reasons.append(
			_(
				"Nobody has said whether it is new or used. Fill in the product's Condition in the PIM, or tick Products With No Condition Are New on this feed when all of them are new."
			)
		)
	# Google works a category out by itself and is better told nothing than something broad.
	attributes["google_product_category"] = (
		""
		if facts.get("broad_google_category")
		else google_category(product.get("google_product_category"), payload)
	)
	attributes["product_type"] = category_path(payload)
	attributes["item_group_id"] = ""
	attributes.update(variant_attributes(values, payload.get("attributes") or []))
	attributes["multipack"] = multipack(offer) if not single_unit else ""
	attributes["unit_pricing_measure"] = measure(details, 1 if single_unit else offer.get("quantity"))
	attributes["product_highlight"] = highlights(content)
	attributes["product_detail"] = other_details(payload.get("attributes") or [])
	entry.attributes = {name: attributes.get(name, "") for name in ATTRIBUTE_ORDER}
	if by_ai:
		entry.attributes[WRITTEN_WITH_AI] = by_ai
	return entry


def google_category(value, payload):
	"""Google's category from a 1.4 sealed copy: its number, else its path. Empty for a 1.3 copy."""
	if not value:
		return ""
	if isinstance(value, dict):
		number = value.get("id")
		if number not in (None, ""):
			return str(number).strip()
		locale = ((payload.get("listing") or {}).get("locale") or "").lower()
		path = value.get("path_fr") if locale.startswith("fr") else None
		return clean_text(path or value.get("path"))
	return clean_text(value)


def category_path(payload):
	"""The PIM's primary category path as Google's product type: "Tools > Drills"."""
	path = ((payload.get("taxonomy") or {}).get("primary_category_path")) or []
	names = [clean_text(node.get("category_name") or node.get("category_code")) for node in path]
	return " > ".join(name for name in names if name)


OTHER = "other"  # the choice of a list that stands for a word it does not have
WORDS_MOST = 3


def variant_attributes(values, product_values):
	"""color, size, material and pattern from the item's variant values, else the product's."""
	found = {}
	left = []
	values = sorted(values, key=lambda row: not named_exactly(row))
	product_values = sorted(product_values, key=lambda row: not named_exactly(row))
	for row in values:
		kind = google_kind(row)
		text = value_text(row)
		if not text:
			continue
		if kind and kind not in found:
			found[kind] = text
		elif not kind:
			left.append(text)
	if "size" not in found and len(left) == 1:
		found["size"] = left[0]
	for kind in VARIANT_ATTRIBUTES:
		if kind != "size" and kind not in found:
			found[kind] = several([row for row in product_values if google_kind(row) == kind])
	return {kind: found.get(kind, "") for kind in VARIANT_ATTRIBUTES}


def several(rows):
	"""The words of one detail, the first of `rows`: with several choices "Steel/Wood", at most three, as
	Google takes a material or a colour. The choice Other says nothing to a customer and is left out."""
	rows = [row for row in rows if value_text(row) and row.get("option_code") != OTHER]
	if not rows:
		return ""
	if not rows[0].get("option_code"):
		return value_text(rows[0])
	same = [value_text(row) for row in rows if row.get("attribute_code") == rows[0].get("attribute_code")]
	return "/".join(list(dict.fromkeys(same))[:WORDS_MOST])


def google_kind(row):
	"""The Google attribute a PIM attribute stands for, from its name or code, or None."""
	words = {
		_word(row.get("attribute_name")),
		_word(str(row.get("attribute_code") or "").rsplit("_", 1)[-1]),
		_word(row.get("attribute_code")),
	}
	for kind, names in VARIANT_ATTRIBUTES.items():
		if words & set(names):
			return kind
	return None


def named_exactly(row):
	"""Whether an attribute is called exactly as Google's, not only ending so."""
	names = {name for names in VARIANT_ATTRIBUTES.values() for name in names}
	return bool({_word(row.get("attribute_name")), _word(row.get("attribute_code"))} & names)


def chosen_words(rows):
	"""condition, gender, age_group, size_system and size_type in Google's words."""
	found = {}
	for row in rows:
		words = CHOICES.get(row.get("attribute_code"))
		if words and row.get("option_code") in words:
			found.setdefault(row["attribute_code"], words[row["option_code"]])
	return found


def measure(rows, quantity):
	"""What is inside, as Google's unit pricing measure: "4l", or "1980ml" for six of 330 ml."""
	by_code = {row.get("attribute_code"): row for row in rows}
	for code in MEASURES:
		row = by_code.get(code) or {}
		unit = MEASURE_UNITS.get(row.get("unit"))
		try:
			amount = float(row.get("value") or 0) * float(quantity or 0)
		except TypeError, ValueError:
			continue
		if unit and amount > 0:
			return f"{number_text(amount)}{unit}"
	return ""


def highlights(content):
	"""The key features Google takes. None at all when fewer than two are left: it refuses one alone."""
	lines = [plain_text(line).replace("\n", " ") for line in content.get("benefits") or []]
	lines = list(dict.fromkeys(line for line in lines if 0 < len(line) <= LINE_LENGTH))
	return lines[:HIGHLIGHTS_MOST] if len(lines) >= HIGHLIGHTS_FEWEST else []


def other_details(rows):
	"""``[(name, value)]``: the product's specifications that no other attribute of the file gives.
	Several choices of one detail make one line."""
	found = {}
	for row in rows:
		code = row.get("attribute_code")
		if code in CHOICES or code in MEASURES or google_kind(row) or row.get("data_type") == "Long Text":
			continue
		name, value = clean_text(row.get("attribute_name")), value_text(row)
		if not name or not value or row.get("option_code") == OTHER:
			continue
		if row.get("option_code") and code in found:
			value = f"{found[code][1]}, {value}"
		if len(name) + len(value) + 2 <= LINE_LENGTH:
			found[code] = (name, value)
	return list(found.values())[:DETAILS_MOST]


def _word(value):
	return re.sub(r"[^a-z]", "", str(value or "").lower())


def value_text(row):
	"""A value as a customer reads it: a choice's words, a measurement with its unit in full."""
	value = row.get("value")
	if value is None or value == "" or isinstance(value, (dict, list, bool)):
		return ""
	if row.get("option_code"):
		return clean_text(row.get("option_label") or value)
	if row.get("data_type") == "Measurement" or row.get("unit"):
		unit = clean_text(row.get("unit_name") or row.get("unit"))
		return f"{number_text(value)} {unit}".strip()
	if isinstance(value, (int, float)):
		return number_text(value)
	return clean_text(value)


def number_text(value):
	"""4.0 as "4", 2.50 as "2.5"."""
	try:
		number = float(value)
	except TypeError, ValueError:
		return clean_text(value)
	if number == int(number):
		return str(int(number))
	return f"{number:.6f}".rstrip("0").rstrip(".")


def multipack(offer):
	"""A pack's quantity, when it is a whole number of two or more."""
	try:
		quantity = float(offer.get("quantity") or 0)
	except TypeError, ValueError:
		return ""
	if quantity >= 2 and quantity == int(quantity):
		return str(int(quantity))
	return ""


def clean_text(value):
	"""One line of text: spaces run together, no control characters."""
	if value is None:
		return ""
	text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value))
	return re.sub(r"\s+", " ", text).strip()


class _PlainText(HTMLParser):
	BREAKS = frozenset(
		{"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "table"}
	)

	def __init__(self):
		super().__init__(convert_charrefs=True)
		self.parts = []
		self.cells = 0

	def handle_starttag(self, tag, attrs):
		if tag in self.BREAKS:
			self.parts.append("\n")
		if tag == "li":
			self.parts.append("- ")
		if tag == "tr":
			self.cells = 0
		if tag in ("td", "th"):
			# A table's cells stand apart: "Power, 750 W" and not "Power750 W".
			if self.cells:
				self.parts.append(", ")
			self.cells += 1

	def handle_endtag(self, tag):
		if tag in self.BREAKS:
			self.parts.append("\n")

	def handle_data(self, data):
		self.parts.append(data)


def plain_text(value):
	"""The PIM's long description (written in the text editor, so HTML) as plain text.

	Paragraphs and list lines stay on lines of their own; tags go; entities are read.
	"""
	if not value:
		return ""
	parser = _PlainText()
	parser.feed(str(value))
	parser.close()
	text = unescape("".join(parser.parts))
	lines = [clean_text(line) for line in text.splitlines()]
	return "\n".join(line for line in lines if line)
