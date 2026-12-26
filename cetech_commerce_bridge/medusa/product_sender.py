# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Sends one product's change (``catalogue.product.save``) to a Medusa store. Writes nothing to the database.

The change comes from ``medusa/products.py``. What happens at the store:

- **Which product.** The one whose number the PIM holds for this product at this store. Without
  one, the store is asked for a product whose ``external_id`` is the PIM product's code: one the
  store app made, whose answer was lost; it is taken, and nothing is made twice. Without that
  either, the store is asked for any product holding one of the variants' SKUs: if it has one, the
  store app did not make it, so nothing is made and a person decides (the change says which).
- **A new product** is made with its choices, its variants and their prices, as a draft (or
  published, when the connection says so), in its company's sales channels.
- **A product the store has** gets its words, pictures, channels and metadata changed. Its status
  is never sent: a published product stays published, a draft stays a draft. A value of a choice it
  lacks is added to that choice. A variant it has (by SKU) gets its title, choices and price
  changed; a variant it lacks is made. A variant at the store that the PIM no longer lists is left
  as it is, and counted in the message: the store app never deletes.
- **Stock levels.** Each variant the change carries gets a stock level of nought at its company's
  stock location when it has none there; ``medusa/stock.py`` then sends its figure.

- **Categories**, when the change names them (``medusa/categories.py``): those the store lacks are
  made first, and the product is put in its own.

The store's numbers are kept in the PIM when the change is Sent: the product's against the PIM
product, each variant's against its PIM SKU.
"""

from cetech_commerce_bridge.medusa.categories import at_the_store
from cetech_commerce_bridge.medusa.client import AnswerLost, StoreRefused, StoreUnreachable
from cetech_commerce_bridge.medusa.packs import PACK_CHOICE
from cetech_commerce_bridge.medusa.quantity_prices import WHOLESALE_FROM
from cetech_commerce_bridge.medusa.sale_prices import SALE_ENDS
from cetech_commerce_bridge.medusa.sellers import SELLERS
from cetech_commerce_bridge.sending import (
	OUTCOME_FAILED,
	OUTCOME_NOT_CONFIRMED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
)
from cetech_commerce_bridge.sending.senders import SendResult

# A variant's metadata: the addresses of the pictures that show it, in their order (docs/MEDUSA.md).
VERSION_PICTURES = "cetech_variant_pictures"

# A variant's metadata: its packed size and weight, each named with its unit, because Medusa's own
# weight, length, width and height have none. Those hold the same figures.
PACKAGE = "cetech_package"
MEASURES = {"weight": "weight_g", "length": "length_mm", "width": "width_mm", "height": "height_mm"}

# A variant's metadata: the unit it is sold in, as ERPNext names it (medusa/product_facts.py).
UNIT = "cetech_unit"

BUSY = (429, 503)
UNSURE = (500, 502, 504)


class Stop(Exception):
	"""The change cannot go as it is: the store holds something a person has to look at."""


def send_product(writer, change):
	payload = change.get("payload") or {}
	known = (change.get("store") or {}).get("known_reference")
	body = {key: value for key, value in (payload.get("product") or {}).items() if value is not None}
	variants = payload.get("variants") or []
	code = body.get("external_id")
	if not code or not variants or not payload.get("location_id"):
		return SendResult(
			OUTCOME_REFUSED, error_code="bad_product", message="The product's change is not complete."
		)
	made, left_out, categories, taken = False, 0, [], []
	try:
		product = _find(writer, known, code, variants)
		if product is not None:
			options, variants, left_out = _without_packs(product, payload.get("options") or [], variants)
			payload = {**payload, "options": options}
		variants, taken = _free_barcodes(writer, variants)
		if payload.get("categories") is not None:
			categories = at_the_store(writer, payload["categories"])
			if categories is not None:
				body["categories"] = categories
		if product is None:
			product = writer.create_product(
				{
					**body,
					"status": payload.get("status_if_new") or "draft",
					"options": payload.get("options") or [],
					"variants": [
						_variant_body(variant, new=True) for variant in variants if not variant.get("pack")
					],
				}
			)
			# A pack is counted from its single unit's stock, which is there only now.
			for variant in variants:
				if variant.get("pack"):
					product = writer.save_variant(product["id"], None, _pack_body(product, variant))
			_show_versions(writer, product, variants)
			made = True
		else:
			product = _change(writer, product, body, payload.get("options") or [], variants)
		product = writer.product(product.get("id"))
		levels = _levels(writer, product, variants, payload["location_id"])
	except Stop as exc:
		return SendResult(OUTCOME_REFUSED, error_code="needs_a_person", message=str(exc))
	except ValueError as exc:
		return SendResult(
			OUTCOME_REFUSED,
			error_code="bad_product",
			message=f"The product's change is not complete ({exc}).",
		)
	except StoreUnreachable as exc:
		return SendResult(
			OUTCOME_FAILED,
			error_code="unreachable",
			message=f"The store could not be reached ({exc}). Nothing more was sent.",
		)
	except AnswerLost as exc:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="answer_lost",
			message=(
				f"The product went out and no answer came back ({exc}). Try again now: the store app first looks for "
				"the product by its PIM code and makes nothing twice."
			),
		)
	except StoreRefused as exc:
		return _refused(exc)
	return _sent(product, variants, made, levels, left_out, categories is None, taken)


def _find(writer, known, code, variants):
	"""The store's product for this PIM product, or None when the store has none and none is in the way."""
	if known:
		try:
			product = writer.product(known)
		except StoreRefused as exc:
			if exc.status == 404:
				raise Stop(
					f"The store no longer has the product {known} that the PIM holds for {code}. Nothing was made in its "
					"place. A PIM Manager looks at the product's store number in the PIM, then Try again now."
				) from None
			raise
		if product.get("external_id") not in (None, "", code):
			raise Stop(
				f"The store's product {known} belongs to {product.get('external_id')}, not to {code}. Nothing was sent. "
				"A PIM Manager puts the store number right in the PIM."
			)
		return product
	found = writer.products_by(external_id=code)
	if found:
		return writer.product(found[0].get("id"))
	skus = sorted({variant.get("sku") for variant in variants if variant.get("sku")})
	clash = writer.products_by(sku=skus) if skus else []
	if clash:
		names = ", ".join(sorted(f"{row.get('id')} ({row.get('title') or '-'})" for row in clash))
		raise Stop(
			f"The store already has {names}, holding one of the SKUs {', '.join(skus)}, and the store app did not make "
			"it. Nothing was made. The shop's administrator removes it at Medusa, or a PIM Manager records its number "
			"for this product in the PIM, then Try again now."
		)
	return None


def _change(writer, product, body, options, variants):
	product_id = product.get("id")
	product = writer.update_product(product_id, body)
	held = {option.get("title"): option for option in product.get("options") or []}
	for wanted in options:
		option = held.get(wanted.get("title"))
		if not option:
			raise Stop(
				f"The product {product_id} at the store has no choice called {wanted.get('title')}, and the store app "
				"does not add a new kind of choice to a product the store has. The shop's administrator adds it at Medusa, "
				"then Try again now."
			)
		have = [value.get("value") for value in option.get("values") or []]
		missing = [value for value in wanted.get("values") or [] if value not in have]
		if missing:
			product = writer.save_option_values(
				product_id, option.get("id"), option.get("title"), have + missing
			)
	by_sku = {variant.get("sku"): variant for variant in product.get("variants") or [] if variant.get("sku")}
	added = []
	# The single units first: a new pack is counted from its unit's stock.
	for variant in sorted(variants, key=lambda row: bool(row.get("pack"))):
		there = by_sku.get(variant.get("sku"))
		if there and variant.get("pack"):
			_check_kit(product, there, variant)
		if there:
			writer.save_variant(product_id, there.get("id"), _variant_body(variant, new=False))
		else:
			body = _pack_body(product, variant) if variant.get("pack") else _variant_body(variant, new=True)
			product = writer.save_variant(product_id, None, body)
			added.append(variant)
	if added:
		_show_versions(writer, product, added)
	return {"id": product_id}


def _without_packs(product, options, variants):
	"""A product the store has without the choice Pack size cannot take a pack: the store app adds no new
	kind of choice. Everything else goes as it would without packs; how many were left out is said."""
	if any(option.get("title") == PACK_CHOICE for option in product.get("options") or []):
		return options, variants, 0
	kept = [variant for variant in variants if not variant.get("pack")]
	if len(kept) == len(variants):
		return options, variants, 0
	options = [option for option in options if option.get("title") != PACK_CHOICE]
	kept = [
		{**variant, "options": {k: v for k, v in variant["options"].items() if k != PACK_CHOICE}}
		for variant in kept
	]
	if not options:
		# It was made with the one choice of a product that has none: name it as the store does.
		names = [option.get("title") for option in product.get("options") or []]
		if len(names) == 1 and len(kept) == 1:
			value = ((product["options"][0].get("values") or [{}])[0]).get("value")
			kept = [{**kept[0], "options": {names[0]: value}}]
	return options, kept, len(variants) - len(kept)


def _free_barcodes(writer, variants):
	"""The variants without the barcodes the store has on another variant: it would refuse the whole change.
	Returns them, and those barcodes in words."""
	kept, taken = [], []
	for variant in variants:
		barcode = variant.get("barcode")
		held_by = [
			row.get("sku") or row.get("id")
			for product in (writer.products_by(barcode=barcode) if barcode else [])
			for row in product.get("variants") or []
			if row.get("barcode") == barcode and row.get("sku") != variant.get("sku")
		]
		if held_by:
			taken.append(f"{barcode} of {variant.get('sku')} (on {held_by[0]})")
			variant = {**variant, "barcode": None}
		kept.append(variant)
	return kept, taken


def _unit_item(product, variant):
	"""The inventory item of the single unit a pack is counted from."""
	for row in product.get("variants") or []:
		if row.get("sku") == variant["pack"]["counted_from"]:
			for link in row.get("inventory_items") or []:
				if found := link.get("inventory_item_id") or (link.get("inventory") or {}).get("id"):
					return found
	raise Stop(
		f"The pack {variant.get('sku')} is counted from the stock of {variant['pack']['counted_from']}, which has no "
		"stock item at the store. The shop's administrator turns on Manage inventory for it at Medusa, then Try again now."
	)


def _pack_body(product, variant):
	return {
		**_variant_body(variant, new=True),
		"inventory_items": [
			{
				"inventory_item_id": _unit_item(product, variant),
				"required_quantity": variant["pack"]["units"],
			}
		],
	}


def _check_kit(product, there, variant):
	"""Stop when the store counts a pack from anything but its units: it would sell what is not there."""
	links = [
		(link.get("inventory_item_id"), link.get("required_quantity"))
		for link in there.get("inventory_items") or []
	]
	if links != [(_unit_item(product, variant), variant["pack"]["units"])]:
		raise Stop(
			f"The store does not count the pack {variant.get('sku')} as {variant['pack']['units']} of "
			f"{variant['pack']['counted_from']}. The shop's administrator puts its inventory kit right at Medusa, then "
			"Try again now."
		)


def _show_versions(writer, product, variants):
	"""Give new variants the picture of their own version: Medusa refuses it while it makes them."""
	numbers = {row.get("sku"): row.get("id") for row in product.get("variants") or []}
	for variant in variants:
		if variant.get("pictures") and numbers.get(variant.get("sku")):
			writer.save_variant(product["id"], numbers[variant["sku"]], {"thumbnail": variant["pictures"][0]})


def _variant_body(variant, new):
	body = {
		"title": variant.get("title"),
		"options": variant.get("options") or {},
		"prices": variant.get("prices") or [],
		"metadata": {
			"cetech_listing": variant.get("listing"),
			"erpnext_item": variant.get("item"),
			# Whose goods it is (medusa/owners.py); a change put on the list before 21 Dec 2026 has none.
			**{key: variant[key] for key in ("owner", "owner_name") if variant.get(key)},
			**({VERSION_PICTURES: variant["pictures"]} if "pictures" in variant else {}),
			# Who sells it in each shop and currency (medusa/sellers.py), only with several sellers on.
			**({SELLERS: variant[SELLERS]} if SELLERS in variant else {}),
			**({"cetech_units_in_pack": variant["pack"]["units"]} if variant.get("pack") else {}),
			**({PACKAGE: variant["package"]} if variant.get("package") else {}),
			**({SALE_ENDS: variant[SALE_ENDS]} if SALE_ENDS in variant else {}),
			# From how many pieces wholesale prices begin, or null (medusa/quantity_prices.py).
			**({WHOLESALE_FROM: variant[WHOLESALE_FROM]} if WHOLESALE_FROM in variant else {}),
		},
	}
	for field, measure in MEASURES.items():
		if value := (variant.get("package") or {}).get(measure):
			body[field] = value
	if "barcode" in variant:
		body["barcode"] = variant["barcode"]
		body["metadata"][UNIT] = variant.get("unit")
	if "pictures" in variant and not new:
		# Medusa takes a variant's thumbnail on a change only, never when it is made.
		body["thumbnail"] = variant["pictures"][0] if variant["pictures"] else None
	if new:
		body.update({"sku": variant.get("sku"), "manage_inventory": True, "allow_backorder": False})
	return body


def _levels(writer, product, variants, location_id):
	"""Give each variant of the change a stock level at its company's location. Returns how many were made."""
	wanted = {variant.get("sku") for variant in variants}
	made = 0
	for variant in product.get("variants") or []:
		if variant.get("sku") not in wanted:
			continue
		for link in variant.get("inventory_items") or []:
			item_id = link.get("inventory_item_id") or (link.get("inventory") or {}).get("id")
			if not item_id:
				continue
			item = writer.inventory_item(item_id)
			if any(level.get("location_id") == location_id for level in item.get("location_levels") or []):
				continue
			writer.create_stock_level(item_id, location_id)
			made += 1
	return made


def _sent(product, variants, made, levels, left_out=0, no_categories=False, taken=()):
	by_sku = {variant.get("sku"): variant.get("id") for variant in product.get("variants") or []}
	references = tuple(
		{
			"doctype": "PIM SKU",
			"name": variant["pim_sku"],
			"entity_type": "variation",
			"reference": by_sku[variant["sku"]],
		}
		for variant in variants
		if variant.get("pim_sku") and by_sku.get(variant.get("sku"))
	)
	ours = {variant.get("sku") for variant in variants}
	others = len([sku for sku in by_sku if sku not in ours])
	words = (
		"Made as a " + (product.get("status") or "draft")
		if made
		else "Changed; it stays " + (product.get("status") or "-")
	)
	message = f"{words}, with {len(ours)} variant(s) from the PIM."
	if levels:
		message += f" {levels} stock level(s) of nought made at its company's location."
	if others:
		message += f" {others} variant(s) at the store that the PIM does not list were left as they are."
	if left_out:
		message += (
			f" {left_out} pack(s) left out: the product has no choice called {PACK_CHOICE} at the store. The shop's "
			"administrator adds it there, then the product is sent again with Send Even If Nothing Changed."
		)
	if no_categories:
		message += (
			" Its categories were not sent: the store's key may not reach them. The people who look after the Medusa "
			"server open them, then the product is sent again with Send Even If Nothing Changed."
		)
	if taken:
		message += (
			f" Sent without a barcode, because the store has it on another choice: {'; '.join(taken)}. Medusa takes a "
			"barcode once. Put it right in ERPNext or at Medusa, then send the product again with Send Even If Nothing "
			"Changed."
		)
	return SendResult(
		OUTCOME_SENT, external_reference=product.get("id"), message=message, more_references=references
	)


def _refused(exc):
	status = exc.status or 0
	if status in BUSY:
		return SendResult(
			OUTCOME_FAILED,
			error_code=f"http_{status}",
			message=f"The store was busy: {exc}. Tried again later.",
			retry_after_seconds=120,
		)
	if status in UNSURE:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code=f"http_{status}",
			message=f"The store broke while handling the product ({exc}). Try again now: nothing is made twice.",
		)
	if status in (401, 403):
		return SendResult(
			OUTCOME_REFUSED,
			error_code=f"http_{status}",
			message=f"The store did not accept the key for this ({exc}). A System Manager checks the secret API key on the Store Connection.",
		)
	return SendResult(
		OUTCOME_REFUSED,
		error_code=f"http_{status}",
		message=(
			f"The store did not take the product ({exc}). A web path (handle) another product already has, or a "
			"choice that does not fit, is the usual reason. Put it right in the PIM, prepare the listing again, then Try again now."
		),
	)
