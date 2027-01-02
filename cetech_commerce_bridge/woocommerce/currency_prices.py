# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""One price for each currency to a WooCommerce shop with WPML's several currencies. Off until ticked.

Some of our companies set a price of their own for each country. ERPNext keeps them as one price list for
each currency, each price entered by a person and held against its own lowest price (PIM D83). The lists are
named on the Store Connection; currency and country stand on the price list, so nothing is written twice.

- The list in the shop's own main currency gives the normal price (``regular_price``). That works also where
  the market's currency, in which the orders are booked, is another one: ``prices.py`` sends nothing there.
- Every other list gives the price of its currency (``custom_prices``, WPML Multilingual & Multicurrency for
  WooCommerce). **One price for one currency**: two countries that pay in the same currency have the same
  price at such a shop, so two lists in one currency are refused.

**All prices of a product go together**, as one change, and nothing is converted here. A currency for which
ERPNext has no price is left as the shop has it, never emptied: without a price of its own, the shop works it
out at its own rate.

**A shop that does not take them says nothing.** Without WPML, with its several currencies switched off, or
for a product in another language than the original, WooCommerce leaves ``custom_prices`` out in silence. So
each price is read back after it was sent, and a change whose prices do not stand there waits for a person.

**The first price waits where it differs**, as a normal price does (``price_first_look.py``). A sale price that
the shop has in a currency is sent back with the new price, because WPML empties it otherwise.

What the customer is charged is the shop's matter (its checkout may charge in another currency than it
shows), and is tried on a practice copy before the box is ticked anywhere. No ERPNext record is written.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.sending import CHANGE, OUTCOME_FAILED, OUTCOME_REFUSED, OUTCOME_SENT, SENT
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.senders import SendResult
from cetech_commerce_bridge.store_kinds import stores
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	AnswerLost,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
)
from cetech_commerce_bridge.woocommerce.price_first_look import FIRST, _page_was_sent
from cetech_commerce_bridge.woocommerce.price_records import price_records
from cetech_commerce_bridge.woocommerce.prices import (
	_check_manager,
	price_of_record,
	rates_in_units,
	rates_of,
	take_back,
)
from cetech_commerce_bridge.woocommerce.sender import (
	CURRENCY_PRICES,
	PRICE_SHAPE,
	_lost,
	_not_at_store,
	_refused,
	_same_price,
	_unreachable,
	choices_would_go_out_of_stock,
)
from cetech_commerce_bridge.woocommerce.stock import NEVER, last_changes

SWITCH = "send_currency_prices"
TABLE = "currency_price_lists"
ROW = "Bridge Currency Price List"
CURRENCY_SHAPE = re.compile(r"^[A-Z]{3}$")
# Where WPML keeps the price of one currency among a product's own fields.
REGULAR, ON_SALE = "_regular_price_{0}", "_sale_price_{0}"
READ = {"_fields": "id,regular_price,meta_data"}


# From ERPNext to the send list
# -----------------------------


def queue_due_stores():
	"""Scheduler, hourly: put changed prices on the send list for every store that asks."""
	for store in stores({SWITCH: 1}):
		try:
			round_notes.afresh_after_a_clash(queue_currency_prices, store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: prices for each currency for {store}")


@frappe.whitelist(methods=["POST"])
def send_currency_prices_now(store):
	"""Work out the prices of one store for each currency now. Returns what was found."""
	_check_manager()
	if not frappe.db.get_value(CONNECTION, store, SWITCH):
		frappe.throw(
			_("Tick Send a Price for Each Currency on the connection first."), frappe.ValidationError
		)
	return queue_currency_prices(store)


def lists_of(store):
	"""``{currency: price list}`` as the connection names them, in its order."""
	rows = frappe.get_all(
		ROW,
		filters={"parent": store, "parenttype": CONNECTION, "parentfield": TABLE},
		pluck="price_list",
		order_by="idx asc",
	)
	return {frappe.db.get_value("Price List", name, "currency"): name for name in rows if name}


def queue_currency_prices(store, commit=True):
	"""Put each product whose prices changed on the send list. Returns counts of what was found."""
	counts = {"products": 0, "listed": 0, "unchanged": 0, "no_item": 0, "no_price": 0, "taken_back": 0}
	lists = lists_of(store)
	main = frappe.db.get_value(CONNECTION, store, "store_main_currency")
	if problem := _problem(store):
		note = _("Taken back, as nothing is worked out for this store now. {0}").format(problem)
		counts["taken_back"] = take_back(store, CURRENCY_PRICES, note=note, ends_too=True)
		_note(store, problem + _taken_back_words(counts), commit)
		return counts

	records = price_records(store)
	items = {record["item"] for record in records if record["item"]}
	rates = {currency: rates_of(items, name) for currency, name in lists.items()}
	in_units = {currency: rates_in_units(records, name) for currency, name in lists.items()}
	last = last_changes(store, {_key(record) for record in records if record["item"]}, CURRENCY_PRICES)
	missing = dict.fromkeys(lists, 0)
	valid = set()
	for record in records:
		counts["products"] += 1
		if not record["item"]:
			counts["no_item"] += 1
			continue
		prices = {}
		for currency in lists:
			if price := price_of_record(record, rates[currency], in_units[currency]):
				prices[currency] = price
			else:
				missing[currency] += 1
		if not prices:
			counts["no_price"] += 1
			continue
		key = _key(record)
		valid.add(key)
		before = last.get(key, NEVER)
		told = before.payload.get("prices") or {}
		if all(told.get(currency) == price for currency, price in prices.items()):
			counts["unchanged"] += 1
			continue
		payload = {
			"path": record["path"],
			"item": record["item"],
			"main": main,
			"prices": prices,
			"lists": {currency: lists[currency] for currency in prices},
		}
		enqueue_change(
			external_instance=store,
			operation=CURRENCY_PRICES,
			business_key=key,
			payload=payload,
			title=_("Prices {0}: {1}").format(record["item"], in_words(prices))[:140],
			revision=before.revision + 1,
		)
		last[key] = frappe._dict(revision=before.revision + 1, payload=payload)
		counts["listed"] += 1
	counts["taken_back"] = take_back(
		store,
		CURRENCY_PRICES,
		keep=valid,
		ends_too=True,
		note=_(
			"Taken back: when the prices were worked out again, ERPNext had none to send for this product, so this change is not sent."
		),
	)
	_note(store, _found_words(counts, missing) + _taken_back_words(counts), commit)
	return counts


def _problem(store):
	"""Why no price can be worked out for this store now, or None."""
	found = frappe.db.get_value(CONNECTION, store, ["store_main_currency", "adds_tax_on_top"], as_dict=True)
	rows = frappe.get_all(ROW, filters={"parent": store, "parenttype": CONNECTION}, pluck="price_list")
	if problem := lists_problem(rows):
		return problem
	if not found.store_main_currency:
		return _(
			"The shop's main currency is not known yet, so no price was worked out. Press Test the connection first."
		)
	if cint(found.adds_tax_on_top):
		return _(
			"The shop adds tax on top of its prices, and ERPNext's prices are what the customer pays. No price was worked out. At the shop, under WooCommerce, Settings, Tax, set Prices Entered With Tax to Yes, or switch taxes off under General. Then press Test the connection."
		)
	return None


def lists_problem(names):
	"""Why these price lists cannot give a shop one price for each currency, in plain words, or None."""
	if not names:
		return _("No price list is named under Price Lists for Each Currency.")
	seen = {}
	for name in names:
		found = frappe.db.get_value("Price List", name, ["currency", "selling", "enabled"], as_dict=True)
		if not found or not cint(found.selling) or not cint(found.enabled):
			return _("{0} is not a price list for selling that is in use. Choose another.").format(name)
		if other := seen.get(found.currency):
			return _(
				"{0} and {1} are both in {2}. The shop keeps one price for each currency, so only one of them can be sent: countries that pay in the same currency have the same price there."
			).format(other, name, found.currency)
		seen[found.currency] = name
	return None


def _key(record):
	return record["key"].replace("stock:", "currency-prices:", 1)


def in_words(prices):
	return ", ".join(f"{currency} {price}" for currency, price in prices.items())


def _found_words(counts, missing):
	text = _("Products the shop has: {0}. Put on the send list: {1}. Unchanged: {2}.").format(
		counts["products"], counts["listed"], counts["unchanged"]
	)
	if counts["no_item"]:
		text += " " + _("With no ERPNext Item: {0}.").format(counts["no_item"])
	if without := {currency: number for currency, number in missing.items() if number}:
		text += " " + _("Without a price of their own, left as the shop has them: {0}.").format(
			", ".join(f"{currency} {number}" for currency, number in without.items())
		)
	return text


def _taken_back_words(counts):
	if not counts["taken_back"]:
		return ""
	return " " + _("Waiting changes taken back: {0}.").format(counts["taken_back"])


def _note(store, text, commit):
	values = {"last_currency_prices_on": now_datetime(), "last_currency_prices_note": text}
	round_notes.write(store, values, commit)


# The Store Connection
# --------------------


def check_connection(connection):
	"""Store Connection, before saving: one list for a currency, and one place that sends a price."""
	if not connection.get(SWITCH):
		return
	names = [row.price_list for row in connection.get(TABLE) or [] if row.price_list]
	if problem := lists_problem(names):
		frappe.throw(problem, frappe.ValidationError)
	main = connection.get("store_main_currency")
	if not connection.get("send_prices"):
		return
	for name in names:
		if frappe.db.get_value("Price List", name, "currency") == main:
			frappe.throw(
				_(
					"{0} is in {1}, the shop's main currency, and Send Prices to This Store sends that price already. Take the row out, or untick Send Prices to This Store."
				).format(name, main),
				frappe.ValidationError,
			)


def take_back_when_unticked(connection):
	"""Store Connection, on save: unticking the box takes back the prices still waiting."""
	if connection.get(SWITCH) or not connection.has_value_changed(SWITCH):
		return 0
	if connection.get_doc_before_save() is None:
		return 0
	return take_back(
		connection.external_instance,
		CURRENCY_PRICES,
		ends_too=True,
		note=_(
			"Taken back: Send a Price for Each Currency was unticked on the Store Connection before this change went to the shop."
		),
	)


# To the store
# ------------


def look_first(change):
	"""None when the prices may go, or the ``SendResult`` that says why they do not (``price_first_look``)."""
	try:
		payload = json.loads(change.payload or "{}")
	except ValueError:
		return None
	if _not_complete(payload):
		return None  # the sender says so
	path, prices, main = payload["path"], payload["prices"], payload.get("main")
	try:
		there = ReadOnlyClient(change.external_instance).get(path, READ).data
	except (StoreUnreachable, StoreRefused):
		return None  # the sending meets the same, and says what it is
	shown = shown_prices(there, prices, main)
	differs = {
		currency: price for currency, price in prices.items() if not _same_price(shown[currency], price)
	}
	if not differs:
		return SendResult(
			OUTCOME_SENT,
			external_reference=path.rsplit("/", 1)[-1],
			message=_("The shop shows these prices already: {0}.").format(in_words(prices)),
			nothing_told=True,
		)
	if change.last_error_code == FIRST:
		return None
	number = path.rsplit("/", 1)[-1]
	went = _lists_that_went(change)
	news = {}
	for currency in differs:
		if (currency, (payload.get("lists") or {}).get(currency)) in went:
			continue
		if shown[currency]:
			news[currency] = shown[currency]
		elif currency == main and not _page_was_sent(change.external_instance, number):
			# With its first price in the shop's own currency a product can be bought.
			news[currency] = _("no price")
	if not news:
		return None
	return SendResult(
		OUTCOME_REFUSED,
		error_code=FIRST,
		message=_(
			"The shop shows {0}, and ERPNext would send {1}, the first prices for this product from these price lists. Are ERPNext's right, press Try again now. Is the shop's right, enter it in ERPNext: it is worked out again within the hour."
		).format(in_words(news), in_words({currency: prices[currency] for currency in news})),
	)


def _lists_that_went(change):
	"""``{(currency, price list)}`` of which a price went for this product before."""
	payloads = frappe.get_all(
		CHANGE,
		filters={
			"external_instance": change.external_instance,
			"operation": CURRENCY_PRICES,
			"business_key": change.business_key,
			"status": SENT,
		},
		pluck="payload",
	)
	return {
		pair
		for payload in payloads
		for pair in ((frappe.parse_json(payload or "{}") or {}).get("lists") or {}).items()
	}


def send(writer, payload):
	"""The sender's part for ``price.currencies.save``: a product's price in each currency, read back after.
	Nothing else. Only for a product the store has."""
	if _not_complete(payload):
		return SendResult(
			OUTCOME_REFUSED,
			error_code="bad_price",
			message="A price is empty, nought, or has more than two figures after the point, so none was sent. Check the item's prices in the price lists.",
		)
	path, prices, main = payload["path"], payload["prices"], payload["main"]
	if held := choices_would_go_out_of_stock(writer, path):
		return held
	number = path.rsplit("/", 1)[-1]
	wrote = False
	try:
		before = writer.get(path, READ).data
		body = {}
		if main in prices:
			body["regular_price"] = prices[main]
		if custom := {
			currency: _with_its_sale(before, currency, price)
			for currency, price in prices.items()
			if currency != main
		}:
			body["custom_prices"] = custom
		writer.change(path, body)
		wrote = True
		shown = shown_prices(writer.get(path, READ).data, prices, main)
	except StoreUnreachable as exc:
		if wrote:
			return SendResult(
				OUTCOME_SENT,
				external_reference=number,
				message=f"Prices {in_words(prices)} sent. The store could not be read afterwards, so what it shows is not known.",
			)
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return _lost(exc)
	except StoreRefused as exc:
		if _not_at_store(exc):
			return SendResult(
				OUTCOME_REFUSED,
				error_code="not_at_store",
				message=f"The store has no product at {path} any more. Check the store number the PIM keeps.",
			)
		return _refused(exc, sent=True)
	left_out = {
		currency: price for currency, price in prices.items() if not _same_price(shown[currency], price)
	}
	if left_out:
		there = ", ".join(f"{currency} {shown[currency] or 'no price of its own'}" for currency in left_out)
		return SendResult(
			OUTCOME_REFUSED,
			error_code="currencies_not_taken",
			message=f"The store took the change and does not show {in_words(left_out)}; it shows {there}. Whoever looks after the shop checks that WPML's several currencies are on, that the currency is one of them, and that this product is the original and not a translation. Then press Try again now.",
		)
	return SendResult(OUTCOME_SENT, external_reference=number, message=f"The store shows {in_words(prices)}.")


def _not_complete(payload):
	path, prices = str(payload.get("path") or ""), payload.get("prices")
	if not path.startswith("products/") or ".." in path or not isinstance(prices, dict) or not prices:
		return True
	return any(
		not CURRENCY_SHAPE.match(str(currency))
		or not PRICE_SHAPE.match(str(price or ""))
		or float(price) <= 0
		for currency, price in {**prices, payload.get("main"): "1"}.items()
	)


def shown_prices(product, currencies, main):
	"""``{currency: the price the shop keeps for it, or ""}`` from a product as the shop's address gives it."""
	product = product if isinstance(product, dict) else {}
	return {
		currency: str(product.get("regular_price") or "")
		if currency == main
		else _field(product, REGULAR.format(currency))
		for currency in currencies
	}


def _with_its_sale(product, currency, price):
	"""The new price, with the sale price the shop has in this currency: left out, WPML would empty it."""
	sale = _field(product, ON_SALE.format(currency))
	if PRICE_SHAPE.match(sale) and 0 < float(sale) < float(price):
		return {"regular_price": price, "sale_price": sale}
	return {"regular_price": price}


def _field(product, key):
	for row in (product if isinstance(product, dict) else {}).get("meta_data") or []:
		if isinstance(row, dict) and row.get("key") == key:
			return str(row.get("value") or "")
	return ""
