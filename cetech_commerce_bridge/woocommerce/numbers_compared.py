# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Once a day: does a WooCommerce shop still show the stock and the prices it was told?

The send list says what a shop took on a day, not what it shows now. A number typed at the shop by hand, or
changed there by a plugin, stood there until the figure changed in ERPNext too (gap G-17 of the project's
audit, 31 December 2026). A Medusa shop's stock and prices are compared already (``medusa/stock.py``,
``medusa/comparison.py``).

For each shop that is sent stock or prices and takes them now, every product and choice whose last figure or
price arrived, and that has nothing on its way, is held against the shop's own answer:

- **Stock**: ERPNext's figure is the right one. It goes on the send list again, and the look before it goes
  (``stock_first_look.py``) lets it through, or keeps it for a person where the shop has fewer than its orders
  explain. A shop that shows more than it was told, or counts the product no more, gets a line under
  Differences too, because somebody or something changes numbers there.
- **Prices**: a line under Differences, for a person to decide. **Send ERPNext's price again** on it does
  that. A sale price is compared where the store app sent one.
- **A sale price the shop made itself** gets a line too, because customers pay it and not ERPNext's price
  (gap G-20). It stays as it is: whoever looks after the shop takes it out there, or it goes into the sale
  price list here.
- **Tax on top of its prices**: asked once a day, and no price goes while the shop adds any
  (``prices.no_prices_now``).

A shop with many products is not read in one night: after ``MINUTES`` the reading stops, and the next one
goes on with the product after. Nothing is changed at the shop by the comparison itself.
"""

import time

import frappe
from frappe import _
from frappe.utils import cint, create_batch, get_datetime, now_datetime

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.sending.outbox import enqueue_change, store_held_reason
from cetech_commerce_bridge.store_kinds import stores
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
)
from cetech_commerce_bridge.woocommerce.comparison import DIFFERENCE, _check_manager, _key, _record
from cetech_commerce_bridge.woocommerce.connection import adds_tax_on_top
from cetech_commerce_bridge.woocommerce.price_records import price_records
from cetech_commerce_bridge.woocommerce.prices import PRICE, SALE, called, names_of, queue_prices
from cetech_commerce_bridge.woocommerce.stock import STOCK, last_changes, queue_stock
from cetech_commerce_bridge.woocommerce.stock_first_look import (
	last_told,
	the_shops_number,
	what_the_orders_explain,
	work_out_again,
)

STOCK_DIFFERS = "Stock Differs at the Store"
PRICE_DIFFERS = "Price Differs at the Store"
OWN_SALE = "Sale Price Made at the Store"
FIELDS = "id,manage_stock,stock_quantity,stock_status,regular_price,sale_price,date_on_sale_to"
PAGE = 100
MINUTES = 45
# Where the last reading of a shop stopped, so that the next one goes on there.
PLACE_KEY = "bridge_numbers_compared_up_to"


# Starting it
# -----------


def compare_due_stores():
	"""Scheduler, daily: every WooCommerce shop that is sent stock or prices."""
	for store in sorted({*stores({"send_stock": 1}), *stores({"send_prices": 1})}):
		start(store)


def start(store):
	"""Compare one shop's numbers in the background. False when it is sent none, or takes nothing now."""
	sends = frappe.db.get_value(CONNECTION, store, ["send_stock", "send_prices"], as_dict=True)
	if not sends or not (cint(sends.send_stock) or cint(sends.send_prices)) or store_held_reason(store):
		return False
	frappe.enqueue(
		"cetech_commerce_bridge.woocommerce.numbers_compared.compare_numbers",
		queue="long",
		timeout=(MINUTES + 15) * 60,
		job_id=f"bridge_compare_numbers::{store}",
		deduplicate=True,
		enqueue_after_commit=True,
		store=store,
	)
	return True


# Comparing
# ---------


def compare_numbers(store, client=None, commit=True, minutes=MINUTES):
	"""Hold the shop's numbers against what it was told. Returns counts of what was found."""
	counts = frappe._dict(compared=0, stock=0, prices=0, own_sales=0, unread=0, left=0)
	sends = frappe.db.get_value(CONNECTION, store, ["send_stock", "send_prices"], as_dict=True)
	if not sends or store_held_reason(store):
		return counts
	client = client or ReadOnlyClient(store)
	# What changed in ERPNext goes on the send list first, and is then on its way: not looked at today.
	if cint(sends.send_stock):
		queue_stock(store, commit=commit)
	if cint(sends.send_prices):
		_look_at_its_tax(store, client, commit)
		queue_prices(store, commit=commit)
	records = price_records(store)
	told = {
		STOCK: _arrived(store, records, STOCK, "stock") if cint(sends.send_stock) else {},
		PRICE: _arrived(store, records, PRICE, "price") if cint(sends.send_prices) else {},
		SALE: _arrived(store, records, SALE, "sale") if cint(sends.send_prices) else {},
	}
	groups = _in_groups(
		[record for record in records if any(record["key"] in rows for rows in told.values())]
	)
	seen, looked_at = set(), set()
	until = time.monotonic() + minutes * 60
	for place, (asked, params, group) in enumerate(_from_the_last_place(store, groups)):
		if place and time.monotonic() > until:
			counts.left = len(groups) - place
			break
		asked_at = now_datetime()
		there = _read(client, asked, params)
		frappe.cache.hset(PLACE_KEY, store, _name_of(asked, group))
		if there is None:
			counts.unread += len(group)
			continue
		for record in group:
			row = there.get(record["path"].rsplit("/", 1)[-1])
			if not row:
				continue  # gone, or in the bin there: the daily comparison of products says so
			counts.compared += 1
			looked_at.add(record["key"])
			if last := told[STOCK].get(record["key"]):
				counts.stock += _stock(store, client, record, last, row, asked_at, seen, commit)
			if last := told[PRICE].get(record["key"]):
				counts.prices += _price(store, record, last, row, "regular_price", seen)
			if last := told[SALE].get(record["key"]):
				counts.prices += _price(store, record, last, row, "sale_price", seen)
			if record["key"] in told[PRICE]:
				counts.own_sales += _own_sale(store, record, row, seen)
		if commit:
			frappe.db.commit()
	if not counts.left:
		frappe.cache.hdel(PLACE_KEY, store)
	_no_longer_true(store, seen, looked_at)
	round_notes.write(
		store, {"last_compared_on": now_datetime(), "last_compared_note": _words(counts)}, commit
	)
	return counts


def _arrived(store, records, operation, word):
	"""``{the record's own key: its last change}`` of this kind that arrived, with nothing on its way."""
	keys = {
		record["key"].replace("stock:", f"{word}:", 1): record["key"] for record in records if record["item"]
	}
	return {
		keys[key]: last
		for key, last in last_changes(store, set(keys), operation).items()
		if last.payload and not last.on_its_way
	}


def _in_groups(records):
	"""What to ask the shop, and for which products: a hundred plain products at once, and the choices of
	each product with choices together."""
	plain, choices = {}, {}
	for record in records:
		steps = record["path"].split("/")
		(choices.setdefault(steps[1], []) if len(steps) == 4 else plain.setdefault(steps[1], [])).append(
			record
		)
	groups = []
	for numbers in create_batch(sorted(plain, key=cint), PAGE):
		groups.append(
			(
				"products",
				{"include": ",".join(numbers)},
				[record for number in numbers for record in plain[number]],
			)
		)
	for main in sorted(choices, key=cint):
		groups.append((f"products/{main}/variations", {}, choices[main]))
	return groups


def _name_of(asked, group):
	return f"{asked}|{group[0]['path']}"


def _from_the_last_place(store, groups):
	last = frappe.cache.hget(PLACE_KEY, store)
	names = [_name_of(asked, group) for asked, _params, group in groups]
	start_at = names.index(last) + 1 if last in names else 0
	return groups[start_at:] + groups[:start_at]


def _read(client, path, params):
	"""``{number: what the shop shows}``, or None when the answer was not complete."""
	asked = {**params, "per_page": PAGE, "_fields": FIELDS, "orderby": "id", "order": "asc"}
	try:
		first = client.get(path, {**asked, "page": 1})
		rows = list(first.data or [])
		for page in range(2, (first.pages or 1) + 1):
			rows += list(client.get(path, {**asked, "page": page}).data or [])
	except (StoreUnreachable, StoreRefused):
		return None
	return {str(row.get("id")): row for row in rows if isinstance(row, dict)}


def _stock(store, client, record, last, row, asked_at, seen, commit):
	"""1 when the shop shows another number than it was told, and ERPNext's goes again."""
	told, shown = last.payload.get("stock_quantity"), the_shops_number(row)
	if not isinstance(told, int) or shown == told:
		return 0
	number = record["path"].rsplit("/", 1)[-1]
	arrived = last_told(store, record["key"])
	if arrived and shown is not None and shown < told:
		# Fewer: an ordinary sale since, more often than not. Those orders are read first.
		if what_the_orders_explain(store, client, number, record["item"], arrived, asked_at, commit) is None:
			return 0  # the orders could not be read: looked at again tomorrow
	if work_out_again(store, record["item"], commit):
		return 0
	enqueue_change(
		external_instance=store,
		operation=STOCK,
		business_key=record["key"],
		payload=last.payload,
		title=_("Stock {0}: {1}").format(record["item"], told),
		revision=last.revision + 1,
	)
	if shown is not None and shown < told:
		return 1  # the look before it goes sends it, or keeps it for a person with the reason
	key = _key(store, STOCK_DIFFERS, record["key"])
	_open_again(key)
	words = (
		_("The shop does not count {0} (number {1} there) any more, so it can be sold without end.").format(
			record["item"], number
		)
		if shown is None
		else _("The shop shows {0} of {1} (number {2} there), and was told {3}.").format(
			shown, record["item"], number, told
		)
	)
	_record(
		store,
		STOCK_DIFFERS,
		record["key"],
		None,
		record["item"],
		words
		+ " "
		+ _(
			"ERPNext's {0} goes to the shop again by itself. If this comes back, find out who changes the number at the shop."
		).format(told),
		seen,
		frappe._dict(matched_doctype="Item", matched_record=record["item"]),
	)
	return 1


def _price(store, record, last, row, field, seen):
	"""1 when the shop shows another price than it was told."""
	told, shown = str(last.payload.get(field) or ""), str(row.get(field) or "")
	if not told or _same(told, shown):
		return 0
	if field == "sale_price" and _is_over(last.payload.get("date_on_sale_to")):
		return 0  # its end goes to the shop with the next round of prices
	subject = f"{record['key']}|{field}"
	_open_again(_key(store, PRICE_DIFFERS, subject))
	words = _("The normal price of {0} (number {1} there) is {2} at the shop; ERPNext's is {3}, from {4}.")
	if field == "sale_price":
		words = _("The sale price of {0} (number {1} there) is {2} at the shop; ERPNext's is {3}, from {4}.")
	_record(
		store,
		PRICE_DIFFERS,
		subject,
		None,
		record["item"],
		words.format(
			record["item"],
			record["path"].rsplit("/", 1)[-1],
			shown or _("empty"),
			told,
			last.payload.get("price_list") or "-",
		)
		+ " "
		+ _(
			"If ERPNext is right, press Send ERPNext's price again. If the shop is right, change the price in that list; it then goes to the shop by itself."
		),
		seen,
		frappe._dict(matched_doctype="Item", matched_record=record["item"]),
	)
	return 1


def _own_sale(store, record, row, seen):
	"""1 when the shop shows a sale price that ERPNext did not send."""
	shown = str(row.get("sale_price") or "")
	if not shown or _is_over(row.get("date_on_sale_to")):
		return 0
	key = record["key"].replace("stock:", "sale:", 1)
	last = last_changes(store, {key}, SALE).get(key)
	if last and (last.on_its_way or last.payload.get("sale_price")):
		return 0  # ERPNext's own, or on its way
	_open_again(_key(store, OWN_SALE, record["key"]))
	_record(
		store,
		OWN_SALE,
		record["key"],
		None,
		record["item"],
		_(
			"{0} (number {1} there) has a sale price of {2} at the shop, beside the normal price {3}. ERPNext did not send it, and customers pay it."
		).format(
			record["item"],
			record["path"].rsplit("/", 1)[-1],
			shown,
			row.get("regular_price") or _("empty"),
		)
		+ " "
		+ _(
			"Take it out at the shop. If it is meant, enter it in ERPNext in the Price List for Sale Prices; it then goes to the shop by itself."
		),
		seen,
		frappe._dict(matched_doctype="Item", matched_record=record["item"]),
	)
	return 1


def _look_at_its_tax(store, client, commit):
	"""Whether the shop adds tax on top of its prices, asked again: somebody there may have changed it."""
	try:
		on_top = adds_tax_on_top(client)
	except StoreUnreachable:
		return
	if on_top is not None and on_top != bool(cint(frappe.db.get_value(CONNECTION, store, "adds_tax_on_top"))):
		round_notes.write(store, {"adds_tax_on_top": int(on_top)}, commit)


def _same(told, shown):
	try:
		return abs(float(told) - float(shown)) < 0.005
	except ValueError:
		return False


def _is_over(day):
	return bool(day and get_datetime(day) < now_datetime())


def _open_again(key):
	"""A line a person marked Resolved, found again: open once more."""
	if name := frappe.db.get_value(DIFFERENCE, {"difference_key": key, "state": "Resolved"}, "name"):
		frappe.db.set_value(DIFFERENCE, name, "state", "Open")


def _no_longer_true(store, seen, looked_at):
	"""Open and seen lines of the products looked at, not found again."""
	subjects = {_key(store, kind, key) for key in looked_at for kind in (STOCK_DIFFERS, OWN_SALE)} | {
		_key(store, PRICE_DIFFERS, f"{key}|{field}")
		for key in looked_at
		for field in ("regular_price", "sale_price")
	}
	for row in frappe.get_all(
		DIFFERENCE,
		filters={
			"external_instance": store,
			"kind": ("in", (STOCK_DIFFERS, PRICE_DIFFERS, OWN_SALE)),
			"state": ("in", ("Open", "Seen")),
		},
		fields=["name", "difference_key"],
		limit=0,
	):
		if row.difference_key in subjects and row.difference_key not in seen:
			frappe.db.set_value(DIFFERENCE, row.name, "state", "No Longer True")


def _words(counts):
	words = _(
		"Products and choices whose stock and prices were compared: {0}. Stock figures sent again: {1}. Prices that differ: {2}."
	).format(counts.compared, counts.stock, counts.prices)
	if counts.own_sales:
		words += " " + _("Sale prices made at the shop: {0}.").format(counts.own_sales)
	if counts.unread:
		words += " " + _("The shop gave no answer for {0}; they are asked for again tomorrow.").format(
			counts.unread
		)
	if counts.left:
		words += " " + _("The rest is compared tomorrow.")
	return words


# What a PIM Manager does with a price that differs
# -------------------------------------------------


@frappe.whitelist(methods=["POST"])
def send_price_again(difference):
	"""Put ERPNext's price of this line on the send list once more. The line is then Seen."""
	_check_manager()
	line = frappe.db.get_value(
		DIFFERENCE, difference, ["external_instance", "kind", "difference_key", "pim_record"], as_dict=True
	)
	if not line or line.kind != PRICE_DIFFERS:
		frappe.throw(_("Only a price can be sent again from here."), frappe.ValidationError)
	store = line.external_instance
	if not cint(frappe.db.get_value(CONNECTION, store, "send_prices")):
		frappe.throw(_("Tick Send Prices to This Store on the connection first."), frappe.ValidationError)
	for record in price_records(store):
		if record["item"] != line.pim_record:
			continue
		for operation, word, field in ((PRICE, "price", "regular_price"), (SALE, "sale", "sale_price")):
			if _key(store, PRICE_DIFFERS, f"{record['key']}|{field}") != line.difference_key:
				continue
			key = record["key"].replace("stock:", f"{word}:", 1)
			last = last_changes(store, {key}, operation).get(key)
			if last and last.payload and not last.on_its_way:
				enqueue_change(
					external_instance=store,
					operation=operation,
					business_key=key,
					payload=last.payload,
					title=_("Price {0}: {1}").format(
						called(record, names_of([record["item"]])), last.payload.get(field)
					),
					revision=last.revision + 1,
				)
			frappe.db.set_value(
				DIFFERENCE,
				difference,
				{
					"state": "Seen",
					"decided_by": frappe.session.user,
					"decided_on": now_datetime(),
					"decision_note": _("ERPNext's price goes to the shop again."),
				},
			)
			return True
	frappe.throw(_("This shop does not have the product any more, or no price was ever sent for it."))
