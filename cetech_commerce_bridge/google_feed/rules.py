# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The check of a product file against Google's published format rules. Reads nothing.

Run on every file made, before it is saved. A file that fails is still saved; its problems are
listed with each item. A *problem* is something Google's pages say leads to the item being
refused, cut or ignored; a *warning* is something Google may hold against an item depending on
the product, which the check cannot know (a brand, for one). The rules, from the pages listed
in `google_feed/__init__.py`, read on 28 November 2026:

- required: id, title, description, link, image_link, availability, price (condition is
  required for used goods only; the file always says new);
- lengths: id 50, title 150, description 5000, link and image links 2000, brand 70, mpn 70,
  product_type 750, item_group_id 50, color 100 (40 a colour), size 100, material 200,
  pattern 100; at most 10 additional_image_link;
- formats: a link starts with http or https, is ASCII only, no spaces (RFC 3986); a picture is
  JPEG, WebP, PNG, GIF, BMP or TIFF; availability one of in_stock, out_of_stock, preorder,
  backorder (the last two need availability_date); price "123.45 GHS", a period for decimals,
  at most two, an ISO 4217 code, not nought; sale_price written the same way, with a price,
  and lower than it (sale_price page, read 30 Nov 2026); sale_price_effective_date "start/end",
  each YYYY-MM-DDThh:mm with a zone (+hhmm or Z), at most 51 characters, the start first
  (sale_price_effective_date page, read 30 Nov 2026); condition new, refurbished or used;
  identifier_exists yes, no, true or false, and not no when a GTIN is given; a GTIN of 8, 12,
  13 or 14 digits with its check digit, outside restricted and coupon ranges; google_product_category
  one number or one path; no HTML and no capitals for emphasis in a title or description;
  no numbers, "multicolor" or single letters in a colour; multipack a whole number of two or more;
- the file: each id once (Google warns that ids differing only in capitals may be taken for
  one); an item group shared by two items or more, its items told apart by colour, size,
  material or pattern; at least one product, since an empty file given to Google would remove
  every product it holds from that source.

What it does not check is listed in docs/GOOGLE_FEED.md (Google's own fetch of the pages and
pictures, picture sizes, the policies on what may be sold, and more).
"""

import re
from dataclasses import dataclass
from datetime import datetime

from cetech_commerce_bridge.google_feed.gtin import gtin_problem

PROBLEM = "problem"
WARNING = "warning"
# Said after a problem the feed should never write itself, so that a person knows whom to tell.
FAULT = "This is a fault of the store app: tell whoever looks after it."

AVAILABILITY = ("in_stock", "out_of_stock", "preorder", "backorder")
CONDITIONS = ("new", "refurbished", "used")
IDENTIFIER_EXISTS = ("yes", "no", "true", "false")
PICTURE_ENDINGS = (".jpg", ".jpeg", ".webp", ".png", ".gif", ".bmp", ".tif", ".tiff")
NOT_A_BRAND = ("n/a", "na", "generic", "no brand", "none", "unbranded", "-")
NOT_A_COLOUR = ("multicolor", "multicolour", "multi color", "multi colour", "n/a", "various", "assorted")
PRICE = re.compile(r"^(\d+)(?:\.(\d{1,2}))? ([A-Z]{3})$")
DATE_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?:Z|[+-]\d{4})")
TAG = re.compile(r"<\s*/?\s*[a-zA-Z][^>]*>")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
LIMITS = {
	"id": 50,
	"title": 150,
	"description": 5000,
	"brand": 70,
	"mpn": 70,
	"product_type": 750,
	"item_group_id": 50,
	"color": 100,
	"size": 100,
	"material": 200,
	"pattern": 100,
}
# The words staff read for each of Google's attribute names.
WORDS = {
	"id": "Store SKU",
	"title": "title",
	"description": "description",
	"brand": "brand",
	"mpn": "manufacturer model",
	"product_type": "category path",
	"item_group_id": "item group",
	"color": "colour",
	"size": "size",
	"material": "material",
	"pattern": "pattern",
}
FIX = {
	"id": "The Store SKU is given by the PIM; ask whoever looks after the PIM.",
	"title": "Shorten the product's title in the PIM, have it approved and prepare the listing again.",
	"description": "Shorten the product's long description in the PIM, have it approved and prepare the listing again.",
	"brand": "Correct the brand on the product.",
	"mpn": "Correct the manufacturer model on the product.",
	"product_type": "Use shorter category names in the PIM.",
	"item_group_id": "The item group is the product's code; ask whoever looks after the PIM.",
	"color": "Correct the item's colour in the PIM.",
	"size": "Correct the item's size in the PIM.",
	"material": "Correct the material in the PIM.",
	"pattern": "Correct the pattern in the PIM.",
}


@dataclass(frozen=True)
class Finding:
	level: str
	attribute: str
	text: str


def check_feed(entries, currency):
	"""Check every item and the file as a whole. ``entries`` are attribute dicts, Google's names.

	Returns (one list of findings for each entry, in the same order; findings for the whole file).
	"""
	per_item = [check_item(attributes, currency) for attributes in entries]
	file_findings = []
	if not entries:
		file_findings.append(
			Finding(
				PROBLEM,
				"",
				"The file holds no product. Given to Google, it would remove every product Google has from this file. The listings below say why each was left out.",
			)
		)
	_each_id_once(entries, per_item)
	_groups(entries, per_item)
	return per_item, file_findings


def check_item(attributes, currency):
	"""The findings of one item."""
	found = []

	def problem(attribute, text):
		found.append(Finding(PROBLEM, attribute, text))

	def warning(attribute, text):
		found.append(Finding(WARNING, attribute, text))

	value = {name: _text(attributes.get(name)) for name in attributes}
	for name, words in (
		("id", "a Store SKU"),
		("title", "a title"),
		("description", "a description"),
		("link", "a link to the shop's page"),
		("image_link", "a main picture"),
		("availability", "an availability"),
		("price", "a price"),
	):
		if not value.get(name):
			problem(name, f"It has no {words}, which Google needs for every product. {FAULT}")
	for name, limit in LIMITS.items():
		length = len(value.get(name) or "")
		if length > limit:
			problem(
				name,
				f"The {WORDS[name]} is {length} characters long; Google takes at most {limit}. {FIX[name]}",
			)
	if value.get("id") and (CONTROL.search(value["id"]) or value["id"] != value["id"].strip()):
		problem(
			"id",
			"The Store SKU has spaces at its ends or characters Google does not take. Ask whoever looks after the PIM.",
		)
	elif value.get("id") and not re.fullmatch(r"[A-Za-z0-9_-]+", value["id"]):
		warning(
			"id",
			"The Store SKU has characters other than letters, numbers, dashes and underscores, which Google advises against.",
		)
	for name in ("title", "description"):
		text = value.get(name) or ""
		if TAG.search(text):
			problem(
				name,
				f"The {name} holds HTML, which Google does not take. Remove it from the product's text in the PIM.",
			)
		if _shouts(text):
			problem(
				name,
				f"The {name} is all in capitals, which Google refuses. Write it in normal capitals in the PIM.",
			)
	for name in ("link", "image_link"):
		if value.get(name):
			_address(name, value[name], problem)
	more = attributes.get("additional_image_link") or []
	more = more if isinstance(more, list) else [more]
	if len(more) > 10:
		problem(
			"additional_image_link",
			f"It has {len(more)} more pictures; Google takes at most 10. {FAULT}",
		)
	for address in more:
		_address("additional_image_link", _text(address), problem)
	if value.get("availability") and value["availability"] not in AVAILABILITY:
		problem("availability", f"The availability {value['availability']} is not one Google knows. {FAULT}")
	if value.get("availability") in ("preorder", "backorder") and not value.get("availability_date"):
		problem(
			"availability",
			f"An item to be ordered ahead needs the date it can be had, which the file does not give. {FAULT}",
		)
	if value.get("price"):
		_price(value["price"], currency, problem)
	_sale(value, currency, problem)
	brand = value.get("brand") or ""
	if not brand:
		warning(
			"brand",
			"No brand is given. If the product has a brand, Google refuses it without one: fill in Brand on the product.",
		)
	elif brand.lower() in NOT_A_BRAND:
		problem(
			"brand",
			f"The brand {brand} is a word Google does not take as a brand. Leave Brand empty on a product that has none.",
		)
	if value.get("gtin"):
		why = gtin_problem(value["gtin"])
		if why:
			problem("gtin", GTIN_WORDS[why].format(value["gtin"]))
	exists = (value.get("identifier_exists") or "").lower()
	if exists and exists not in IDENTIFIER_EXISTS:
		problem(
			"identifier_exists",
			f"The value {exists} is not one Google takes for whether the product has a code. {FAULT}",
		)
	if exists in ("no", "false") and value.get("gtin"):
		problem(
			"identifier_exists",
			f"The file says the product has no code, yet it gives a GTIN. Google refuses that. {FAULT}",
		)
	if value.get("condition") and value["condition"] not in CONDITIONS:
		problem("condition", f"The condition {value['condition']} is not one Google knows. {FAULT}")
	category = value.get("google_product_category") or ""
	if category and not (re.fullmatch(r"[1-9]\d*", category) or re.search(r"[A-Za-z]", category)):
		problem(
			"google_product_category",
			f"The Google category {category} is neither a category number nor a category's name. Correct the product's Google category in the PIM.",
		)
	_colour(value.get("color") or "", problem)
	if value.get("multipack") and not (value["multipack"].isdigit() and int(value["multipack"]) >= 2):
		problem("multipack", f"The number in a pack has to be a whole number of 2 or more. {FAULT}")
	return found


GTIN_WORDS = {
	"length": "The GTIN {0} is not 8, 12, 13 or 14 digits long. Correct the barcode on the ERPNext Item.",
	"check": "The GTIN {0} has a wrong last digit, so it is not a real GTIN. Correct the barcode on the ERPNext Item.",
	"restricted": "The GTIN {0} is from a range shops give themselves, which Google does not take. Give the real one on the ERPNext Item.",
	"coupon": "The GTIN {0} is a coupon's number, which Google does not take. Correct the barcode on the ERPNext Item.",
}


def _text(value):
	if value is None:
		return ""
	if isinstance(value, list):
		return ",".join(str(one) for one in value)
	return str(value)


def _shouts(text):
	letters = [ch for ch in text if ch.isalpha()]
	return len(letters) >= 8 and all(ch.isupper() for ch in letters)


def _address(name, address, problem):
	what = "link to the shop's page" if name == "link" else "picture's address"
	fix = (
		"Check the Shop Address on this feed and the Web Path on the product's text in the PIM."
		if name == "link"
		else "Give the picture a short file name of plain letters, numbers and dashes, and add it again."
	)
	if not address.lower().startswith(("http://", "https://")):
		problem(name, f"The {what} {address} does not start with http:// or https://. {fix}")
		return
	if not address.isascii() or re.search(r"\s", address):
		problem(
			name, f"The {what} {address} has spaces, or letters with accents or other signs, in it. {fix}"
		)
	if len(address) > 2000:
		problem(name, f"The {what} is {len(address)} characters long; Google takes at most 2000. {fix}")
	if name != "link":
		path = address.split("?", 1)[0].split("#", 1)[0].lower()
		ending = path.rsplit("/", 1)[-1]
		if "." in ending and not ending.endswith(PICTURE_ENDINGS):
			problem(
				name,
				f"The picture {ending} is not a JPEG, WebP, PNG, GIF, BMP or TIFF file, which is what Google takes. Replace it on the product with a JPEG or PNG picture.",
			)


def _price(price, currency, problem, name="price"):
	"""Check one price as Google writes it. Returns its amount, or None when it cannot be read."""
	words = "price" if name == "price" else "sale price"
	match = PRICE.match(price)
	if not match:
		problem(
			name,
			f"The {words} {price} is not written as Google asks, a number and the currency, such as 120.50 GHS. {FAULT}",
		)
		return None
	units, cents, code = match.groups()
	if int(units) == 0 and int(cents or 0) == 0:
		problem(
			name,
			f"The {words} is nought, which Google does not take for a product. Give the item its {words} in the price list.",
		)
	if currency and code != currency:
		problem(name, f"The {words} is in {code}, but this file is in {currency}. {FAULT}")
	return float(f"{units}.{cents or 0}")


def _sale(value, currency, problem):
	"""A sale price goes with the normal price, is lower, and its dates are Google's "start/end"."""
	sale, dates = value.get("sale_price") or "", value.get("sale_price_effective_date") or ""
	if sale:
		amount = _price(sale, currency, problem, "sale_price")
		if not value.get("price"):
			problem("sale_price", f"It has a sale price but no normal price, and Google needs both. {FAULT}")
		elif amount is not None:
			match = PRICE.match(value["price"])
			normal = float(f"{match.group(1)}.{match.group(2) or 0}") if match else None
			if normal is not None and amount >= normal:
				problem(
					"sale_price",
					f"The sale price {sale} is not lower than the price {value['price']}, which Google refuses. Lower the sale price in the price list, or end the sale.",
				)
	if not dates:
		return
	if not sale:
		problem("sale_price_effective_date", f"It gives the dates of a sale but no sale price. {FAULT}")
		return
	parts = dates.split("/")
	moments = [_moment(part) for part in parts] if len(parts) == 2 and len(dates) <= 51 else [None]
	if None in moments:
		problem(
			"sale_price_effective_date",
			f"The dates of the sale, {dates}, are not written as Google asks: start/end, such as 2026-12-01T00:00+0000/2026-12-31T23:59+0000. {FAULT}",
		)
	elif moments[0] >= moments[1]:
		problem(
			"sale_price_effective_date",
			f"The sale ends before it starts ({dates}). Correct the Valid From and Valid Upto dates of the sale in the price list.",
		)


def _moment(text):
	"""A date and time as Google writes it (2026-12-01T00:00+0000, or ...Z), or None."""
	if not DATE_TIME.fullmatch(text):
		return None
	try:
		return datetime.strptime(text.replace("Z", "+0000"), "%Y-%m-%dT%H:%M%z")
	except ValueError:
		return None


def _colour(colour, problem):
	if not colour:
		return
	parts = [part.strip() for part in colour.split("/")]
	for part in parts:
		if len(part) > 40:
			problem(
				"color",
				f"The colour {part} is {len(part)} characters long; Google takes at most 40 for one colour.",
			)
	wrong = colour.strip().lower() in NOT_A_COLOUR or any(
		re.search(r"\d", part) or part.lower() in NOT_A_COLOUR or (len(part) == 1 and part.isascii())
		for part in parts
	)
	if wrong:
		problem(
			"color",
			f"The colour {colour} is not a colour's name as Google wants it: no numbers, no codes, no single letters, no word such as multicolour. Correct the item's colour in the PIM.",
		)


def _each_id_once(entries, per_item):
	seen = {}
	for index, attributes in enumerate(entries):
		key = _text(attributes.get("id")).strip().lower()
		if key:
			seen.setdefault(key, []).append(index)
	for indexes in seen.values():
		if len(indexes) < 2:
			continue
		for index in indexes:
			others = ", ".join(_text(entries[other].get("id")) for other in indexes if other != index)
			per_item[index].append(
				Finding(
					PROBLEM,
					"id",
					f"Its Store SKU is in the file more than once (also as {others}). Each item in the file needs its own: look for two listings of one offer on this sales surface and switch one off.",
				)
			)


def _groups(entries, per_item):
	groups = {}
	for index, attributes in enumerate(entries):
		group = _text(attributes.get("item_group_id")).strip().lower()
		if group:
			groups.setdefault(group, []).append(index)
	for indexes in groups.values():
		if len(indexes) == 1:
			per_item[indexes[0]].append(
				Finding(
					PROBLEM,
					"item_group_id",
					f"It has an item group that no other item in the file shares. Google takes an item group only for items of one product that differ. {FAULT}",
				)
			)
			continue
		told_apart = {}
		for index in indexes:
			key = tuple(
				_text(entries[index].get(name)).strip().lower()
				for name in ("color", "size", "material", "pattern")
			)
			told_apart.setdefault(key, []).append(index)
		for same in told_apart.values():
			if len(same) < 2:
				continue
			for index in same:
				others = ", ".join(_text(entries[other].get("id")) for other in same if other != index)
				per_item[index].append(
					Finding(
						PROBLEM,
						"item_group_id",
						f"It and {others} are items of one product with the same colour, size, material and pattern in the file, so Google cannot tell them apart. Give the items a Colour or Size that differs in the PIM.",
					)
				)
