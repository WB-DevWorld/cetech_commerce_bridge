# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The pictures of one version of a product, such as the red ones, as marked in the PIM (PIM D43).

A sealed copy names them under ``variant``: ``pictures`` are the codes of those that show the item's
own version, in the shop's order, and ``pictures_of_others`` those that show only another version.
Neither is there while no picture the shop shows is marked, and then nothing is said to the shop.
"""


def said(payload):
	"""Whether the PIM says which pictures show this item's version (perhaps none of them does)."""
	return "pictures" in ((payload or {}).get("variant") or {})


def of_version(payload):
	return list(((payload or {}).get("variant") or {}).get("pictures") or [])


def for_one_item(payload, images):
	"""The sealed pictures as one item alone shows them, for a place that has no choices to click, such
	as Google: its own version's first, then the general ones, and none of another version."""
	own = of_version(payload)
	if not said(payload):
		return images
	others = set((payload.get("variant") or {}).get("pictures_of_others") or [])
	by_code = {row.get("asset_code"): row for row in images}
	first = [by_code[code] for code in own if code in by_code]
	rest = [row for row in images if row.get("asset_code") not in others and row not in first]
	# A product whose only pictures show other versions still shows its main one.
	return first + rest or images[:1]
