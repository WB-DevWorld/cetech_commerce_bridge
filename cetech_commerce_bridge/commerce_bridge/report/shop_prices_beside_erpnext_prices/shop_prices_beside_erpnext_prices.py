# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Every product on sale at a WooCommerce shop: the price it shows, the price ERPNext would send, and what
sending would change. To be read before Send Prices to This Store is ticked, and whenever somebody asks why a
price at the shop is not ERPNext's.

Reads ERPNext and the list of the shop's products that was brought in; the shop itself is asked nothing.
"""

import frappe
from frappe import _
from frappe.utils import flt, format_datetime

from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.sending import CHANGE, SENT
from cetech_commerce_bridge.woocommerce.price_records import ON_SALE, PRODUCT, others
from cetech_commerce_bridge.woocommerce.prices import (
	PRICE,
	_key,
	no_price_for_the_unit,
	price_of_record,
	rates_in_units,
	rates_of,
)
from cetech_commerce_bridge.woocommerce.stock import last_changes, store_records

CHANGES = "Would change"
EXACTLY_ONE = "ERPNext's price is 1.00"
NOT_PRICED = "No price at the shop"
NO_ITEM = "No ERPNext Item for it"
NO_PRICE = "No price in ERPNext"
SHOPS_OWN_SALE = "A sale price made at the shop"
SAME = "Same price"
NEEDS_A_LOOK = (CHANGES, EXACTLY_ONE, NOT_PRICED, NO_ITEM, NO_PRICE, SHOPS_OWN_SALE)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.store:
		return columns(), [], _("Choose a shop.")
	price_list = filters.price_list or store_values(filters.store, "store_price_list")
	if not price_list:
		return columns(), [], _("Choose a price list: none is chosen for this shop's prices yet.")
	every = rows(filters.store, price_list)
	shown = [row for row in every if _wanted(row, filters.show)]
	return columns(), shown, message(filters.store, price_list, every)


def _wanted(row, show):
	if show == "Everything":
		return True
	return row["code"] == show if show else row["code"] in NEEDS_A_LOOK


def rows(store, price_list):
	"""One row for each product and choice on sale at the shop, with what sending this list would change."""
	records = _in_the_pim(store) + others(store)
	rates = rates_of({record["item"] for record in records if record["item"]}, price_list)
	in_units = rates_in_units(records, price_list)
	sent = last_changes(store, {_key(record, "price") for record in records}, PRICE)
	_sent_since_the_reading(store, records, sent)
	names = dict(
		frappe.get_all(
			"Item",
			filters={"name": ("in", list({record["item"] for record in records if record["item"]}) or [""])},
			fields=["name", "item_name"],
			as_list=True,
		)
	)
	found = []
	for record in records:
		price = price_of_record(record, rates, in_units) if record["item"] else None
		code, words = _what_happens(record, price, price_list, sent.get(_key(record, "price")))
		at_the_shop = flt(record["regular_price"]) if record["regular_price"] else None
		found.append(
			{
				"number": record["path"].rsplit("/", 1)[-1],
				"title": record["title"],
				"sku": record["sku"],
				"item": record["item"],
				"item_name": names.get(record["item"]),
				"unit": record.get("unit"),
				"shop_price": at_the_shop,
				"shop_sale_price": flt(record["sale_price"]) if record["sale_price"] else None,
				"price": flt(price) if price else None,
				"difference": flt(price) - at_the_shop if price and at_the_shop is not None else None,
				"code": code,
				"result": _(code),
				"words": words,
				"in_the_pim": record["in_the_pim"],
				"read_on": record["read_on"],
			}
		)
	return sorted(found, key=lambda row: (*NEEDS_A_LOOK, SAME).index(row["code"]))


def _in_the_pim(store):
	"""The products whose number the PIM keeps, with what the shop shows."""
	shown = {
		row.store_id: row
		for row in frappe.get_all(
			PRODUCT,
			filters={
				"external_instance": store,
				"gone_from_store": 0,
				"store_status": ON_SALE,
				"kind": ("in", ("Simple", "Variation")),
			},
			fields=["store_id", "title", "sku", "regular_price", "sale_price", "last_seen_on"],
		)
	}
	records = []
	for record in store_records(store):
		row = shown.get(record["path"].rsplit("/", 1)[-1])
		if not row:
			continue
		records.append(
			{
				**record,
				"title": row.title,
				"sku": row.sku,
				"regular_price": row.regular_price,
				"sale_price": row.sale_price,
				"read_on": row.last_seen_on,
				"in_the_pim": 1,
				"why": None if record["item"] else _("Its PIM product has no ERPNext Item, or several."),
			}
		)
	return records


def _sent_since_the_reading(store, records, sent):
	"""A price the shop took after its products were read is what it shows now."""
	took = dict(
		frappe.db.sql(
			f"""select business_key, max(sent_on) from `tab{CHANGE}`
			where external_instance = %s and operation = %s and status = %s group by business_key""",
			(store, PRICE, SENT),
		)
	)
	for record in records:
		key = _key(record, "price")
		last, taken = sent.get(key), took.get(key)
		if last and taken and not last.on_its_way and record["read_on"] and taken > record["read_on"]:
			record["regular_price"], record["read_on"] = last.payload.get("regular_price"), taken


def _what_happens(record, price, price_list, last):
	"""``(the kind of row, what it means)``. ``last``: the last price put on the send list for it, if any."""
	if not record["item"]:
		return NO_ITEM, record["why"]
	if not price and record.get("unit"):
		return NO_PRICE, _("The shop keeps its own price.") + " " + no_price_for_the_unit(record, price_list)
	if not price:
		return NO_PRICE, _("The shop keeps its own price. Enter one in {0}.").format(price_list)
	now = record["regular_price"]
	if now and abs(flt(now) - flt(price)) < 0.005 and not record["sale_price"]:
		return SAME, ""
	if flt(price) == 1:
		return EXACTLY_ONE, _(
			"Often typed where no price was known. The shop shows {0}. Is it wrong, enter the right one in {1}."
		).format(now or _("no price"), price_list)
	if flt(now) <= 0:
		return NOT_PRICED, _(
			"Nobody can buy it there now. ERPNext's {0} waits in Outgoing Changes for a person, unless the product's page was sent from here."
		).format(price)
	waits = (
		_("ERPNext's {0} is in Outgoing Changes: it goes from there, or waits for a person.").format(price)
		if last and last.on_its_way
		else ""
	)
	if record["sale_price"]:
		# Said also while a price waits: whoever releases that price reads this first.
		words = _(
			"Customers pay the sale price {0}, whatever normal price is sent, unless ERPNext sent it. Take it out at the shop, or enter it in the Price List for Sale Prices."
		).format(record["sale_price"])
		return SHOPS_OWN_SALE, f"{words} {waits}".strip()
	if waits:
		return CHANGES, waits
	if last and last.payload.get("regular_price") == price:
		return CHANGES, _(
			"ERPNext sent {0} before, and the shop shows {1} now. The daily comparison lists it under Differences; there you send it again."
		).format(price, now)
	return CHANGES, _("From {0} to {1}. The first time, it waits in Outgoing Changes for a person.").format(
		now, price
	)


def message(store, price_list, every):
	counts = {code: sum(row["code"] == code for row in every) for code in (SAME, *NEEDS_A_LOOK)}
	if not every:
		return _(
			"The shop's products are not known yet. Press Bring in products on its Store Connection, then open this page again."
		)
	oldest = min((row["read_on"] for row in every if row["read_on"]), default=None)
	words = [
		_("{0} products and choices are on sale at the shop, held against the price list {1}.").format(
			len(every), price_list
		),
		"; ".join(f"{_(code)}: {count}" for code, count in counts.items()) + ".",
	]
	if oldest:
		words.append(
			_("The shop's prices are as they were read, the oldest on {0}. Nothing here changes one.").format(
				format_datetime(oldest)
			)
		)
	outside = sum(not row["in_the_pim"] and bool(row["item"]) for row in every)
	if outside and not frappe.db.get_value("Bridge Store Connection", store, "prices_beyond_the_pim"):
		words.append(
			_(
				"{0} of them are not in the PIM: they get a price only once Send Prices Also to Products That Are Not in the PIM is ticked on the Store Connection."
			).format(outside)
		)
	return "<br>".join(frappe.utils.escape_html(line) for line in words)


def columns():
	money = {"fieldtype": "Float", "precision": 2, "width": 105}
	return [
		{"fieldname": "result", "label": _("What Sending Would Do"), "fieldtype": "Data", "width": 185},
		{"fieldname": "title", "label": _("Product at the Shop"), "fieldtype": "Data", "width": 230},
		{"fieldname": "shop_price", "label": _("Shop's Price"), **money},
		{"fieldname": "price", "label": _("ERPNext's Price"), **money},
		{"fieldname": "difference", "label": _("Difference"), **money},
		{"fieldname": "words", "label": _("What It Means"), "fieldtype": "Data", "width": 420},
		{"fieldname": "shop_sale_price", "label": _("Shop's Sale Price"), **money},
		{"fieldname": "number", "label": _("Number at the Shop"), "fieldtype": "Data", "width": 110},
		{"fieldname": "sku", "label": _("SKU at the Shop"), "fieldtype": "Data", "width": 130},
		{
			"fieldname": "item",
			"label": _("ERPNext Item"),
			"fieldtype": "Link",
			"options": "Item",
			"width": 130,
		},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 240},
		{"fieldname": "unit", "label": _("Sold By"), "fieldtype": "Data", "width": 90},
		{"fieldname": "in_the_pim", "label": _("In the PIM"), "fieldtype": "Check", "width": 80},
		{"fieldname": "read_on", "label": _("Read at the Shop"), "fieldtype": "Datetime", "width": 150},
	]
