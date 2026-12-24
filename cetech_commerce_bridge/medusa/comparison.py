# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What customers can see at a Medusa store, compared with what the store app sent. Reads only.

A change that is Sent says the store accepted it on that day. It does not say what the store shows
now: someone may have changed a price in Medusa's admin, or a product may still be a draft there.
Once a day for each Medusa store with Compare Every Day ticked, and with **Compare with the store
now**, every product at the store is read and held against the last change sent for it. What
differs is listed for a person (``Bridge Difference``, as for WooCommerce):

- Price Differs at the Store;
- Not Published at the Store: a draft there, so no customer sees it;
- Sales Channels Differ at the Store;
- Words or Pictures Differ at the Store;
- Choice Missing at the Store: a variant that was sent and is not there;
- Choice Not Listed in the PIM: a variant customers can order that the last change did not hold (the
  store app never deletes one);
- Sells Without Stock at the Store: Medusa does not count its stock, or lets it be ordered at nought;
- Still on Sale, Not Listed in the PIM: published in a sales channel, while the PIM no longer lists it
  for this store (with Send Products ticked, the hourly round takes it out of its channels);
- Gone from the Store;
- New at the Store: published there with a SKU ERPNext does not know, so its orders would stop.

A product with a change still on the send list is left for the next comparison: it is about to be
changed. Stock figures are not compared here: the hourly round reads what the store holds and sends
the right figure again (``medusa/stock.py``).

A difference not found again becomes No Longer True. One marked Resolved that is found again is Open
again. Nothing is changed at the store, in the PIM or in ERPNext: a person puts it right, mostly with
**Send products now** and Send Even If Nothing Changed.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from cetech_commerce_bridge.medusa.client import (
	CONNECTION,
	MedusaClient,
	NoKey,
	StoreRefused,
	StoreUnreachable,
	no_key_words,
	why_unreachable,
)
from cetech_commerce_bridge.medusa.products import PRODUCT, SURFACE_ROW
from cetech_commerce_bridge.medusa.stock import erpnext_item
from cetech_commerce_bridge.sending import CHANGE, SENT, WITHDRAWN_STATUSES
from cetech_commerce_bridge.store_kinds import MEDUSA, stores
from cetech_commerce_bridge.woocommerce.comparison import (
	DIFFERENCE,
	GONE,
	NEW,
	_check_manager,
	_key,
	_record,
)
from cetech_commerce_bridge.wording import in_words

MODEL = "PIM Product Model"
PRICE = "Price Differs at the Store"
UNPUBLISHED = "Not Published at the Store"
CHANNELS = "Sales Channels Differ at the Store"
WORDS = "Words or Pictures Differ at the Store"
CHOICE = "Choice Missing at the Store"
UNCOUNTED = "Sells Without Stock at the Store"
EXTRA = "Choice Not Listed in the PIM"
UNLISTED = "Still on Sale, Not Listed in the PIM"
KINDS = (PRICE, UNPUBLISHED, CHANNELS, WORDS, CHOICE, EXTRA, UNCOUNTED, UNLISTED, GONE, NEW)


def compare_due_stores():
	"""Scheduler, daily: start the comparison of every Medusa store that asks for it."""
	for store in stores({"compare_daily": 1, "last_test_result": "Works"}, kind=MEDUSA):
		_start(store)


@frappe.whitelist(methods=["POST"])
def compare_now(store):
	"""Start the comparison of one Medusa store in the background."""
	_check_manager()
	if not frappe.db.exists(CONNECTION, store):
		frappe.throw(_("There is no connection for store {0}.").format(store), frappe.DoesNotExistError)
	_start(store)
	return "Started"


def _start(store):
	frappe.enqueue(
		"cetech_commerce_bridge.medusa.comparison.compare",
		queue="long",
		timeout=3600,
		job_id=f"bridge_medusa_compare::{store}",
		deduplicate=True,
		enqueue_after_commit=True,
		store=store,
	)


def compare(store, client=None, commit=True):
	"""Read the store's products and list what differs. Returns how many of each kind were found, or
	None when the store could not be read (then nothing on the list changes)."""
	try:
		client = client or MedusaClient(store)
		at_store = client.all_products()
		names = {row.get("id"): row.get("name") or row.get("id") for row in client.sales_channels()}
	except NoKey:
		return _note(store, no_key_words(), commit)
	except StoreUnreachable as exc:
		return _note(
			store,
			_("The store could not be reached: {0}. Nothing was compared.").format(why_unreachable(exc)),
			commit,
		)
	except StoreRefused as exc:
		return _note(
			store, _("The store refused the reading ({0}). Nothing was compared.").format(exc), commit
		)
	by_code = {str(row.get("external_id")): row for row in at_store if row.get("external_id")}
	found = dict.fromkeys(KINDS, 0)
	seen, on_the_way, compared = set(), set(), 0

	def differs(kind, subject, title, detail, model=None):
		row = frappe._dict(matched_doctype=MODEL, matched_record=model) if model else None
		_record(store, kind, subject, None, title, detail, seen, row)
		_open_again(store, kind, subject)
		found[kind] += 1

	last = _last_changes(store)
	listed = _listed_codes(store)
	for code, change in last.items():
		if change.status != SENT:
			on_the_way.add(code)
			continue
		sent = frappe.parse_json(change.payload)
		title = (sent.get("product") or {}).get("title") or code
		model = change.subject_name if frappe.db.exists(MODEL, change.subject_name or "") else None
		product = by_code.get(code)
		if not product:
			differs(
				GONE,
				code,
				title,
				_(
					"The store no longer has {0} ({1}), which was sent to it. If it should be sold, a PIM Manager removes its store number in the PIM, then sends it again."
				).format(title, code),
				model,
			)
			continue
		compared += 1
		if code not in listed:
			if _on_sale(product):
				differs(
					UNLISTED,
					code,
					title,
					_(
						"Customers can still buy {0} at the store, but the PIM no longer lists it there. Send products now takes it out of its sales channels. If that does not help, the shop's administrator makes it a draft in Medusa."
					).format(title),
					model,
				)
			# What was sent for it is no longer what it should be: nothing more to hold it against.
			continue
		for kind, subject, detail in _differences(code, title, sent, product, names):
			differs(kind, subject, title, detail, model)
	for product in at_store:
		code = str(product.get("external_id") or "")
		if code in last or not _on_sale(product) or (product.get("metadata") or {}).get("matlao_plan"):
			continue
		unknown = [
			str(variant.get("sku") or "-")
			for variant in product.get("variants") or []
			if not erpnext_item(str(variant.get("sku") or "").strip())
		]
		if unknown:
			title = product.get("title") or product.get("id")
			differs(
				NEW,
				str(product.get("id")),
				title,
				_(
					"Customers can buy {0} at the store, but it was not sent from the PIM and ERPNext has no Item for {1}. An order holding it would wait for a person."
				).format(title, ", ".join(unknown[:5])),
			)
	_no_longer_found(store, seen, on_the_way)
	total = sum(found.values())
	text = _("{0} compared; {1} found.").format(
		in_words(compared, _("1 product"), _("{0} products")),
		in_words(total, _("1 difference"), _("{0} differences")),
	)
	if on_the_way:
		text += " " + in_words(
			len(on_the_way),
			_("1 product has a change on the send list that is not finished, so it was left for next time."),
			_(
				"{0} products have a change on the send list that is not finished, so they were left for next time."
			),
		)
	text += "".join(f"\n{_(kind)}: {count}" for kind, count in found.items() if count)
	_note(store, text, commit, compared=True)
	return found


def _differences(code, title, sent, product, names):
	"""``(kind, subject, words)`` for each way the store's product is not what was sent."""
	body = sent.get("product") or {}
	channels = {row.get("id") for row in body.get("sales_channels") or []}
	there = {row.get("id") for row in product.get("sales_channels") or []}
	if channels and product.get("status") != "published":
		yield (
			UNPUBLISHED,
			code,
			_(
				"{0} is {1} at the store, so no customer sees it. When it is ready to be sold, the shop's administrator publishes it in Medusa."
			).format(title, product.get("status") or "-"),
		)
	if channels != there:
		yield (
			CHANNELS,
			code,
			_("{0} is sold in these sales channels at the store: {1}. It was sent for: {2}.").format(
				title, _called(there, names), _called(channels, names)
			),
		)
	changed = [
		label
		for label, field in (
			(_("title"), "title"),
			(_("description"), "description"),
			(_("main picture"), "thumbnail"),
		)
		# A box with nothing in it is not sent, so what the store holds there is its own.
		if body.get(field) and _plain(body.get(field)) != _plain(product.get(field))
	]
	if changed:
		yield (
			WORDS,
			code,
			_("At the store, {0} has another {1} than the one sent from the PIM.").format(
				title, ", ".join(changed)
			),
		)
	held = {str(variant.get("sku") or ""): variant for variant in product.get("variants") or []}
	ours = {str(variant.get("sku") or "") for variant in sent.get("variants") or []}
	for sku in sorted(set(held) - ours):
		if _on_sale(product):
			yield (
				EXTRA,
				f"{code}|{sku}",
				_(
					"Customers can order the choice {0} of {1} (SKU {2}) at the store, but the PIM no longer sends it. The shop's administrator removes that choice in Medusa, or a person lists it again in the PIM."
				).format(held[sku].get("title") or "-", title, sku or "-"),
			)
	for variant in sent.get("variants") or []:
		sku = str(variant.get("sku") or "")
		found = held.get(sku)
		if not found:
			yield (
				CHOICE,
				f"{code}|{sku}",
				_("{0} has no choice with the SKU {1} at the store, though it was sent.").format(title, sku),
			)
			continue
		for price in variant.get("prices") or []:
			currency = str(price.get("currency_code") or "").lower()
			if price.get("min_quantity"):
				# Quantity prices are compared together, below.
				continue
			shown = _base_prices(found, currency)
			if not any(abs(flt(amount) - flt(price.get("amount"))) < 0.005 for amount in shown):
				yield (
					PRICE,
					f"{code}|{sku}|{currency}",
					_("{0} (SKU {1}) costs {2} at the store; the price sent is {3}.").format(
						title,
						sku,
						", ".join(f"{flt(amount):.2f}" for amount in shown) or _("nothing it can show"),
						f"{flt(price.get('amount')):.2f} {currency.upper()}",
					),
				)
		steps = _steps(variant.get("prices"))
		if steps and _steps(found.get("prices")) != steps:
			yield (
				PRICE,
				f"{code}|{sku}|quantity",
				_(
					"The quantity prices of {0} (SKU {1}) at the store are not the ones sent. Send the product again, with Send Even If Nothing Changed ticked, to put them back."
				).format(title, sku),
			)
		if found.get("manage_inventory") is False or found.get("allow_backorder") is True:
			yield (
				UNCOUNTED,
				f"{code}|{sku}",
				_(
					"{0} (SKU {1}) can be ordered at the store when there is none left. In Medusa, the shop's administrator turns on Manage inventory and turns off Allow backorders for it."
				).format(title, sku),
			)


def _called(channels, names):
	return ", ".join(sorted(names.get(channel) or channel for channel in channels)) or _("none")


def _base_prices(variant, currency):
	"""The variant's own prices in this currency: not one of a promotion's price list, nor one that
	only holds for some customers or for a larger quantity."""
	return [
		price.get("amount")
		for price in variant.get("prices") or []
		if str(price.get("currency_code") or "").lower() == currency
		and not price.get("price_list_id")
		and not cint(price.get("rules_count"))
		and not price.get("min_quantity")
	]


def _steps(prices):
	"""The quantity prices in a variant's price lines, for everyone and in no promotion, in one shape."""
	return sorted(
		(
			str(price.get("currency_code") or "").lower(),
			flt(price.get("min_quantity")),
			flt(price.get("max_quantity")),
			flt(price.get("amount"), 2),
		)
		for price in prices or []
		if price.get("min_quantity") and not price.get("price_list_id") and not cint(price.get("rules_count"))
	)


def _plain(value):
	return " ".join(str(value or "").split())


def _on_sale(product):
	return product.get("status") == "published" and bool(product.get("sales_channels"))


def _last_changes(store):
	"""``{PIM product code: its newest change that still counts}`` for this store."""
	last = {}
	for row in frappe.get_all(
		CHANGE,
		filters={"external_instance": store, "operation": PRODUCT, "status": ("not in", WITHDRAWN_STATUSES)},
		fields=["business_key", "status", "payload", "subject_name"],
		order_by="revision asc, creation asc",
		limit=0,
	):
		last[row.business_key.removeprefix("product:")] = row
	return last


def _listed_codes(store):
	"""The codes of the products the PIM lists on a surface this connection sells for."""
	return set(
		frappe.db.sql_list(
			f"""select distinct model.product_model_code
			from `tabPIM Listing` listing
			join `tab{MODEL}` model on model.name = listing.product_model
			join `tab{SURFACE_ROW}` surface on surface.sales_surface = listing.sales_surface
			where surface.parent = %s and surface.parenttype = %s and listing.enabled = 1""",
			(store, CONNECTION),
		)
	)


def _open_again(store, kind, subject):
	name = frappe.db.get_value(
		DIFFERENCE, {"difference_key": _key(store, kind, subject), "state": "Resolved"}, "name"
	)
	if name:
		frappe.db.set_value(DIFFERENCE, name, "state", "Open")


def _no_longer_found(store, seen, on_the_way):
	"""Open and seen lines the comparison did not find again are No Longer True. Those of a product
	that was left for next time stay as they are."""
	models = set(
		frappe.get_all(MODEL, filters={"product_model_code": ("in", on_the_way or [""])}, pluck="name")
	)
	for row in frappe.get_all(
		DIFFERENCE,
		filters={"external_instance": store, "kind": ("in", KINDS), "state": ("in", ("Open", "Seen"))},
		fields=["name", "difference_key", "pim_record"],
		limit=0,
	):
		if row.difference_key in seen or row.pim_record in models:
			continue
		frappe.db.set_value(DIFFERENCE, row.name, "state", "No Longer True")


def _note(store, text, commit, compared=False):
	values = {"last_compared_note": text[:2000]}
	if compared:
		values["last_compared_on"] = now_datetime()
	frappe.db.set_value(CONNECTION, store, values, update_modified=False)
	if commit:
		frappe.db.commit()
	return None
