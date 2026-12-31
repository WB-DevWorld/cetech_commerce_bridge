# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Before a normal price goes to a WooCommerce shop: what the shop shows now.

1. **The same already**: nothing is written, so the shop keeps the copies of its pages. For the very first
   price of a product the last Bring in products answers that where it is of today: a shop of thousands of
   sizes would otherwise be asked for hours, one size after the other.
2. **Another price, and ERPNext never sent this product one**: it waits for a person. Until now the shop's
   price was somebody's own; ERPNext's may be a stand-in that was typed where no price was known, or belong to
   another size. The person looks at the two and presses Try again now, for one or for many ticked at once.
   What the shop showed stays readable in Send Attempts. The same after another price list was chosen for
   the shop: every price of the shop may change at once then, and nobody has looked at one from that list
   yet, such as its stand-ins (31 Dec 2026, a way back to the old prices and forward again).
3. Otherwise it goes: ERPNext is the one place where a price is made, and a price it sent before may be
   followed by the next one without anybody looking.

A product without a price at the shop cannot be bought there, and its first price would put it on sale. It
waits for a person too, unless its page was sent from here: then the price is what that page still lacks.
"""

import json

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, format_datetime, get_datetime, now_datetime

from cetech_commerce_bridge.sending import CHANGE, OUTCOME_REFUSED, OUTCOME_SENT, SENT
from cetech_commerce_bridge.sending.senders import SendResult
from cetech_commerce_bridge.woocommerce.client import ReadOnlyClient, StoreRefused, StoreUnreachable
from cetech_commerce_bridge.woocommerce.sender import PRICE, PRICE_SHAPE, PRODUCT, VARIATION, _same_price
from cetech_commerce_bridge.woocommerce.stock import NEVER

STORE_PRODUCT = "Bridge Store Product"
FRESH_HOURS = 24
# What a first price waits for a person with. Only a person's Try again now brings such a change back.
FIRST = "first_price_differs"


def look_first(change):
	"""None when the price may go, or the ``SendResult`` that says why it does not."""
	try:
		payload = json.loads(change.payload or "{}")
	except ValueError:
		return None
	path, price = str(payload.get("path") or ""), str(payload.get("regular_price") or "")
	if not path.startswith("products/") or ".." in path or not PRICE_SHAPE.match(price) or float(price) <= 0:
		return None  # the sender says that it is not complete
	if as_read := _same_when_it_was_read(change, path, price):
		return as_read
	try:
		there = ReadOnlyClient(change.external_instance).get(path, {"_fields": "id,regular_price"}).data
	except (StoreUnreachable, StoreRefused):
		return None  # the sending meets the same, and says what it is
	shown = str((there.get("regular_price") if isinstance(there, dict) else "") or "")
	if _same_price(shown, price):
		return _already(path, _("The shop shows the price {0} already.").format(price))
	price_list = payload.get("price_list")
	if change.last_error_code == FIRST or _was_sent_one(change, price_list):
		return None
	if not shown and _page_was_sent(change.external_instance, path.rsplit("/", 1)[-1]):
		return None
	if not shown or float(shown) <= 0:
		return SendResult(
			OUTCOME_REFUSED,
			error_code=FIRST,
			message=_(
				"The shop shows {0} for it, and ERPNext would send {1}, its first price for this product. With a price customers can buy it as soon as the shop has stock of it. Should they, press Try again now. Otherwise leave it here: it is not sent."
			).format(shown or _("no price"), price),
		)
	return SendResult(
		OUTCOME_REFUSED,
		error_code=FIRST,
		message=_(
			"The shop shows {0}, and ERPNext would send {1}, the first price for this product from {2}. Is ERPNext's right, press Try again now. Is the shop's right, enter it there: it is worked out again within the hour."
		).format(shown, price, price_list or _("the price list")),
	)


def _already(path, words):
	return SendResult(
		OUTCOME_SENT, external_reference=path.rsplit("/", 1)[-1], message=words, nothing_told=True
	)


def _same_when_it_was_read(change, path, price):
	"""The answer from the last Bring in products, or None where the shop itself has to be asked.

	Only for the first price ever listed for this product, before its first try: once anything went from here,
	the shop may show something else than when it was read. A price that somebody changes at the shop after
	the reading is found by the daily comparison."""
	if cint(change.revision) > NEVER.revision + 1 or cint(change.attempts):
		return None
	read = frappe.db.get_value(
		STORE_PRODUCT,
		f"{change.external_instance}-{path.rsplit('/', 1)[-1]}",
		["regular_price", "last_seen_on", "gone_from_store"],
		as_dict=True,
	)
	if not read or read.gone_from_store or not read.last_seen_on:
		return None
	if get_datetime(read.last_seen_on) < add_to_date(now_datetime(), hours=-FRESH_HOURS):
		return None
	if not _same_price(read.regular_price or "", price):
		return None
	return _already(
		path,
		_("The shop showed the price {0} already when its products were read on {1}.").format(
			price, format_datetime(read.last_seen_on)
		),
	)


def _page_was_sent(store, number):
	"""Whether the product's or the choice's own page went to the shop from here."""
	return bool(
		frappe.db.exists(
			CHANGE,
			{
				"external_instance": store,
				"operation": ("in", (PRODUCT, VARIATION)),
				"external_reference": number,
				"status": SENT,
			},
		)
	)


def _was_sent_one(change, price_list):
	"""Whether a price of the same price list went for this product before, or was the shop's already."""
	went = frappe.get_all(
		CHANGE,
		filters={
			"external_instance": change.external_instance,
			"operation": PRICE,
			"business_key": change.business_key,
			"status": SENT,
		},
		pluck="payload",
	)
	return any((frappe.parse_json(payload or "{}") or {}).get("price_list") == price_list for payload in went)
