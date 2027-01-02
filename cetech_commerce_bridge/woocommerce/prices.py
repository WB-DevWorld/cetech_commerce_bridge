# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Prices to the store: each product's normal price, from one ERPNext price list. Reads ERPNext only.

Frank's choice (20 Nov 2026), "one price list": the price list chosen on the store's connection
gives each product the store has its normal price (WooCommerce's `regular_price`). A pack offer
costs its quantity times the item's price. Wholesale prices stay at the store.

Every hour, for each store with Send Prices ticked, a price that differs from the last one put on
the send list goes on it (``price.regular.save``), and is sent like a product, behind the same
three locks. A product with no price in the list, or a price of nought, gets nothing: a store's
price is never emptied or set to nought by the store app. Nothing is changed in ERPNext.

Sale prices (Frank's choice of 23 Nov 2026, "a second price list"): when a Price List for Sale
Prices is chosen too, the item's price there that runs today, or else the next one to start,
becomes the store's sale price with its dates (Valid From and Valid Upto), as ``price.sale.save``.
Only a sale price lower than the normal one goes. When the list no longer holds a sale for a
product (it was taken out, or it ended) and the last sale the store app sent went to the store,
the store is told to end it: an empty sale price and empty sale dates. An ended sale is cleared
too, because WooCommerce 10.5 and later puts the normal price back at a sale's end but keeps the
sale price and its dates on the product (`wc_apply_sale_state_for_product`, read in WooCommerce
11.3.1 on the staging shop, 6 Dec 2026). The end carries the sale it ends, and the sender clears
only that sale (`woocommerce/sender.py`). A sale price someone set at the store, and the store app
never sent, is left as it is.

Taken back (30 Nov 2026, as for group prices): a price or sale price still waiting to go, for which
the next working-out finds no valid one, is cancelled with a note saying why; so is a waiting end
of a sale when no sale the store app sent is left to end. Unticking Send Prices takes back every
price and sale change still waiting. A change that has gone, or is going, is never touched.
"""

import frappe
from frappe import _
from frappe.utils import cint, create_batch, flt, getdate, now_datetime, nowdate

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.markets import market_problem, store_values
from cetech_commerce_bridge.sending import (
	CANCELLED,
	CHANGE,
	MANAGER_ROLES,
	NOT_CONFIRMED,
	REPLACEABLE_STATUSES,
	SENDING,
	SENT,
	WITHDRAWN_STATUSES,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.store_kinds import stores
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.price_records import price_records
from cetech_commerce_bridge.woocommerce.stock import AT_ONCE, NEVER, last_changes, rows_of

PRICE = "price.regular.save"
SALE = "price.sale.save"
NO_SALE = {"sale_price": "", "date_on_sale_from": None, "date_on_sale_to": None}
# Not gone to the store and not going: a change the working-out may take back.
UNSENT = REPLACEABLE_STATUSES
# Gone to the store, going, or perhaps arrived.
GONE = (SENDING, SENT, NOT_CONFIRMED)


def queue_due_stores():
	"""Scheduler, hourly: put changed prices on the send list for every store that asks."""
	for store in stores({"send_prices": 1}):
		try:
			round_notes.afresh_after_a_clash(queue_prices, store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: prices for {store}")


@frappe.whitelist(methods=["POST"])
def send_prices_now(store):
	"""Work out the prices of one store now. Returns what was found."""
	_check_manager()
	if not frappe.db.get_value(CONNECTION, store, "send_prices"):
		frappe.throw(_("Tick Send Prices to This Store on the connection first."), frappe.ValidationError)
	return queue_prices(store)


def queue_prices(store, commit=True):
	"""Put each price that changed on the send list. Returns counts of what was found.

	A price or sale price still waiting to go, for which this working-out finds no valid one (none
	above nought in the list, a sale no longer lower than the normal price, no list to work from, a
	product the store no longer has), is taken back: cancelled, with a note saying why. It would
	otherwise go once sending is allowed. A sale the store app sent is still ended.
	"""
	price_list, sale_list, store_currency = store_values(
		store, ["store_price_list", "sale_price_list", "store_currency"]
	)
	counts = {
		"products": 0,
		"listed": 0,
		"unchanged": 0,
		"no_item": 0,
		"no_price": 0,
		"sales_listed": 0,
		"sales_ended": 0,
		"sales_not_lower": 0,
		"taken_back": 0,
		"sales_taken_back": 0,
	}
	if problem := no_prices_now(store):
		_take_back_all(
			store, counts, _("Taken back, as nothing is worked out for this store now. {0}").format(problem)
		)
		_note(store, problem + _taken_back_words(counts), commit)
		return counts
	if not price_list:
		_take_back_all(
			store,
			counts,
			_(
				"Taken back: no price list is chosen for the store's prices any more, so this change is not sent. Once a System Manager chooses one on the Store Connection, the prices are worked out again."
			),
		)
		_note(
			store,
			_("No price list is chosen, so no price was worked out.") + _taken_back_words(counts),
			commit,
		)
		return counts
	currency = frappe.db.get_value("Price List", price_list, "currency")
	if store_currency and currency and store_currency != currency:
		_take_back_all(
			store,
			counts,
			_(
				"Taken back: the price list {0} is in {1}, but the store sells in {2}, so this change is not sent. Once a System Manager chooses a price list in {2} on the Store Connection, the prices are worked out again."
			).format(price_list, currency, store_currency),
		)
		_note(
			store,
			_(
				"The price list {0} is in {1}, but the store sells in {2}. No price was worked out. Choose a price list in {2}."
			).format(price_list, currency, store_currency)
			+ _taken_back_words(counts),
			commit,
		)
		return counts
	no_sale_note = None
	if not sale_list:
		no_sale_note = _(
			"Taken back: no Price List for Sale Prices is chosen any more, so this sale price is not sent. The store keeps its own sale prices."
		)
	elif frappe.db.get_value("Price List", sale_list, "currency") != currency:
		# The connection refuses this when it is saved; a price list's currency can change later.
		no_sale_note = _(
			"Taken back: the Price List for Sale Prices, {0}, is no longer in {1}, the currency of the store's prices, so this sale price is not sent. A System Manager chooses a sale list in {1} on the Store Connection, or empties it."
		).format(sale_list, currency)
		sale_list = None
	valid_prices, price_reasons, seen_sales, sale_reasons = set(), {}, set(), {}
	waiting_sales = set(
		frappe.get_all(
			CHANGE,
			filters={"external_instance": store, "operation": SALE, "status": ("in", UNSENT)},
			pluck="business_key",
		)
	)
	records = price_records(store)
	items = {record["item"] for record in records if record["item"]}
	rates = rates_of(items, price_list)
	in_units = rates_in_units(records, price_list)
	names = names_of(items)
	sales = sales_of(items, sale_list) if sale_list else {}
	unit_sales = rates_in_units(records, sale_list, sales_of) if sale_list else {}
	last_prices = last_changes(store, {_key(record, "price") for record in records if record["item"]}, PRICE)
	last_sales = (
		last_changes(store, {_key(record, "sale") for record in records if record["item"]}, SALE)
		if sale_list
		else {}
	)
	for record in records:
		counts["products"] += 1
		if not record["item"]:
			counts["no_item"] += 1
			continue
		key = _key(record, "price")
		price = price_of_record(record, rates, in_units)
		if price is None:
			counts["no_price"] += 1
			price_reasons[key] = (
				_("Taken back: {0} So this price is not sent.").format(
					no_price_for_the_unit(record, price_list)
				)
				if record.get("unit")
				else _(
					"Taken back: {0} has no price above nought in {1} any more, so this price is not sent. If it should have one, enter it there: it goes on the send list within the hour."
				).format(record["item"], price_list)
			)
			sale_reasons[_key(record, "sale")] = _(
				"Taken back: {0} has no price above nought in {1} any more, and a sale price goes only with one, so this sale price is not sent."
			).format(record["item"], price_list)
			continue
		valid_prices.add(key)
		if sale_list:
			seen_sales.add(
				_queue_sale(
					store,
					record,
					price,
					sale_list,
					price_list,
					counts,
					waiting_sales,
					_sale_of_record(record, sales, unit_sales),
					last_sales,
					names,
				)
			)
		before = last_prices.get(key, NEVER)
		if before.payload.get("regular_price") == price:
			counts["unchanged"] += 1
			continue
		payload = {
			"path": record["path"],
			"regular_price": price,
			"item": record["item"],
			"price_list": price_list,
		}
		enqueue_change(
			external_instance=store,
			operation=PRICE,
			business_key=key,
			payload=payload,
			title=_("Price {0}: {1}").format(called(record, names), price),
			revision=before.revision + 1,
		)
		# One number at the store may be kept for two languages: the second then finds this one.
		last_prices[key] = frappe._dict(revision=before.revision + 1, payload=payload)
		counts["listed"] += 1
	counts["taken_back"] += take_back(store, PRICE, keep=valid_prices, reasons=price_reasons)
	counts["sales_taken_back"] += take_back(
		store, SALE, keep=seen_sales, reasons=sale_reasons if sale_list else {}, note=no_sale_note
	) + _take_back_ends(store)
	_note(
		store,
		_(
			"Products the store has: {0}. Prices put on the send list: {1}. Unchanged: {2}. With no ERPNext Item: {3}. With no price in {5}: {4}."
		).format(
			counts["products"],
			counts["listed"],
			counts["unchanged"],
			counts["no_item"],
			counts["no_price"],
			price_list,
		)
		+ (
			" "
			+ _(
				"Sale prices from {0}: put on the send list: {1}; ended: {2}; left out, as not lower than the normal price: {3}."
			).format(sale_list, counts["sales_listed"], counts["sales_ended"], counts["sales_not_lower"])
			if sale_list
			else ""
		)
		+ _taken_back_words(counts),
		commit,
	)
	return counts


def no_prices_now(store):
	"""Why no price can go to this store now, or None: its market does not fit it, or it adds tax on top.

	The price in ERPNext's list is what the customer pays, tax inside. A store that adds tax to it would ask
	for more, whatever is sent (gap G-20 of the project's audit, 31 December 2026)."""
	if problem := market_problem(store):
		return problem
	if cint(frappe.db.get_value(CONNECTION, store, "adds_tax_on_top")):
		return _(
			"The store adds tax on top of its prices, and ERPNext's prices have it inside: customers would pay it twice. No price was worked out. At the store, under WooCommerce, Settings, Tax, set Prices Entered With Tax to Yes, or switch taxes off under General. Then press Test the connection."
		)
	return None


def _key(record, kind):
	"""The business key of a product's price or sale: that of its stock figure, with its own first word."""
	return record["key"].replace("stock:", f"{kind}:", 1)


def _queue_sale(
	store, record, price, sale_list, price_list, counts, waiting_sales, wanted, last_sales, names
):
	"""Put the product's sale on the send list when it changed, or a sale to end. Returns its key.

	When the list gives no sale, a sale still waiting to go is taken back first, so that only a sale
	the store app sent is ended. `waiting_sales`: the products with a sale change waiting. `wanted` and
	`last_sales`: its sale in the list, and each product's last sale change, read before. `names`: the
	names of the Items.
	"""
	key = _key(record, "sale")
	reason = None
	if wanted is None:
		reason = _(
			"Taken back: {0} has no sale price above nought in {1} that runs today or starts later, so this sale price is not sent."
		).format(record["item"], sale_list)
	elif float(wanted["sale_price"]) >= float(price):
		counts["sales_not_lower"] += 1
		reason = _(
			"Taken back: the sale price of {0} in {1} is not lower than its normal price in {2} any more, so this sale price is not sent."
		).format(record["item"], sale_list, price_list)
		wanted = None
	before = last_sales.get(key, NEVER)
	if wanted is None and key in waiting_sales:
		counts["sales_taken_back"] += take_back(store, SALE, reasons={key: reason}, business_key=key)
		# What was the last sale may just have been taken back.
		before = last_changes(store, [key], SALE).get(key, NEVER)
	last = _sale_in(before.payload)
	if wanted is None:
		# No sale in the list for it any more: taken out, or ended. Only a sale the store app sent,
		# and that went to the store, is ended; the end says which sale it ends, so that the sender
		# clears only that one. Once an end is listed, the last sale has no price: nothing more goes.
		if not last or not last.get("sale_price") or not _sale_went(store, key):
			return key
		wanted = {**NO_SALE, "ends": last}
	if last == wanted:
		return key
	payload = {"path": record["path"], **wanted, "item": record["item"], "price_list": sale_list}
	enqueue_change(
		external_instance=store,
		operation=SALE,
		business_key=key,
		payload=payload,
		title=(
			_("Sale price {0}: {1}").format(called(record, names), wanted["sale_price"])
			if wanted["sale_price"]
			else _("Sale ended: {0}").format(called(record, names))
		),
		revision=before.revision + 1,
	)
	last_sales[key] = frappe._dict(revision=before.revision + 1, payload=payload)
	counts["sales_listed" if wanted["sale_price"] else "sales_ended"] += 1
	return key


def store_sale(item, sale_list, pack=1):
	"""The item's sale in the list (times the pack's quantity), as WooCommerce writes it, or None.

	The price for no customer, no supplier and no batch, in the item's own unit or with no unit
	given, that runs today; else the next one to start. One that has ended is no sale.
	"""
	return _sale_of(sales_of([item], sale_list).get(item), pack)


def _sale_of(row, pack):
	if not row:
		return None
	amount = flt(row.price_list_rate) * (flt(pack) or 1)
	if amount <= 0:
		return None
	start, end = row.valid_from, row.valid_upto
	return {
		"sale_price": f"{amount:.2f}",
		"date_on_sale_from": f"{getdate(start).isoformat()}T00:00:00" if start else None,
		"date_on_sale_to": f"{getdate(end).isoformat()}T23:59:59" if end else None,
	}


def last_sale(store, key):
	"""The last sale put on the send list for this product (its price and dates), or None."""
	return _sale_in(last_changes(store, [key], SALE).get(key, NEVER).payload)


def _sale_in(payload):
	"""The sale price and its dates in a change's payload, or None when there is no change."""
	return {field: payload.get(field) for field in NO_SALE} if payload else None


def store_price(item, price_list, pack=1, unit=None):
	"""The store's price for an item (times the pack's quantity), as WooCommerce writes it, or None.

	The item's price in the list for no customer, no supplier and no batch, valid today, in the
	item's own unit or with no unit given. None when there is none, or it is nought or less. With a
	``unit`` the price that names it, and no other (``price_of_record``).
	"""
	if unit:
		return _price_of(rates_of([item], price_list, unit).get(item), 1)
	return _price_of(rates_of([item], price_list).get(item), pack)


def price_of_record(record, rates, in_units):
	"""The store's price for a row of ``price_records``, from what ``rates_of`` and ``rates_in_units`` read.

	Where a person wrote that the shop sells it by the box, only an Item Price that names the box counts.
	The price of one piece times 400 is no price of a box: a box is cheaper, and on a live shop no price is
	better than a wrong one (31 Dec 2026)."""
	if record.get("unit"):
		return _price_of(in_units.get((record["item"], record["unit"])), 1)
	return _price_of(rates.get(record["item"]), record["pack"])


def _sale_of_record(record, sales, unit_sales):
	if record.get("unit"):
		return _sale_of(unit_sales.get((record["item"], record["unit"])), 1)
	return _sale_of(sales.get(record["item"]), record["pack"])


def rates_in_units(records, price_list, read=None):
	"""``{(Item, unit): what ``read`` finds}`` for the rows of ``price_records`` that are sold in a unit of their
	own: ``rates_of``, or ``sales_of`` for a list of sale prices."""
	items = {}
	for record in records:
		if record["item"] and record.get("unit"):
			items.setdefault(record["unit"], set()).add(record["item"])
	return {
		(item, unit): found
		for unit, some in items.items()
		for item, found in (read or rates_of)(some, price_list, unit).items()
	}


def no_price_for_the_unit(record, price_list):
	return _(
		"The shop sells {0} by the {1}, and {2} has no price above nought for one {1}. Enter an Item Price with the unit {1} there."
	).format(record["item"], record["unit"], price_list)


def names_of(items):
	"""``{Item: its name}``, asked in one question for a whole round."""
	return {item: row.item_name for item, row in rows_of("Item", items, ["item_name"]).items()}


def called(record, names):
	"""What a price is called in Outgoing Changes: the Item's code, its name, and the unit it is sold by.

	Where a code is a number, a person who decides over a waiting price knows the product by its name only."""
	item, unit = record["item"], record.get("unit")
	name = (names.get(item) or "").strip()
	words = item if name in ("", item) else f"{item} {name[:60].strip()}"
	return f"{words} ({unit})" if unit else words


def _price_of(rate, pack):
	amount = flt(rate) * (flt(pack) or 1)
	return f"{amount:.2f}" if amount > 0 else None


def rates_of(items, price_list, unit=None):
	"""``{Item: its rate in this list today}``, for those that have one (see ``store_price``)."""
	rows = _first_of_each(
		items,
		price_list,
		"(price.valid_from is null or price.valid_from <= %(today)s)",
		"price.valid_from desc, price.modified desc",
		unit,
	)
	return {item: row.price_list_rate for item, row in rows.items()}


def sales_of(items, sale_list, unit=None):
	"""``{Item: its row in the sale list}``: the one that runs today, else the next one to start."""
	running = _first_of_each(
		items,
		sale_list,
		"(price.valid_from is null or price.valid_from <= %(today)s)",
		"price.valid_from desc, price.modified desc",
		unit,
	)
	coming = _first_of_each(
		{item for item in items if item not in running},
		sale_list,
		"price.valid_from > %(today)s",
		"price.valid_from asc, price.modified desc",
		unit,
	)
	return running | coming


def _first_of_each(items, price_list, when, order, unit=None):
	"""``{Item: the first of its prices in this list, in this order}``: for no customer, no supplier
	and no batch, in the item's own unit or with no unit given (or in ``unit``), and not ended."""
	found = {}
	names = {item for item in items if item}
	for some in create_batch(sorted(names), AT_ONCE):
		for row in _price_rows(some, price_list, when, order, unit):
			found.setdefault(row.item_code, row)
	if any(item not in names for item in found):
		# The database reads two spellings of a code as one (capitals, accents): so does this.
		for name in names - found.keys():
			if rows := _price_rows([name], price_list, when, order, unit):
				found[name] = rows[0]
	return found


def _price_rows(items, price_list, when, order, unit=None):
	in_unit = (
		"price.uom = %(unit)s"
		if unit
		else "(ifnull(price.uom, '') = '' or price.uom = ifnull(item.stock_uom, ''))"
	)
	return frappe.db.sql(
		f"""select price.item_code, price.price_list_rate, price.valid_from, price.valid_upto
		from `tabItem Price` price
		left join `tabItem` item on item.name = price.item_code
		where price.item_code in %(items)s and price.price_list = %(price_list)s
			and ifnull(price.customer, '') = '' and ifnull(price.supplier, '') = ''
			and ifnull(price.batch_no, '') = ''
			and {in_unit}
			and (price.valid_upto is null or price.valid_upto >= %(today)s) and {when}
		order by {order}""",
		{"items": tuple(items), "price_list": price_list, "today": getdate(nowdate()), "unit": unit},
		as_dict=True,
	)


def last_price(store, key):
	"""The last price put on the send list for this product, or None."""
	return last_changes(store, [key], PRICE).get(key, NEVER).payload.get("regular_price")


# Taken back
# ----------


def take_back(store, operation, keep=(), reasons=None, note=None, ends_too=False, business_key=None):
	"""Cancel each change of this kind (prices or sale prices) of the store still waiting to go,
	whose product is not in `keep`. Returns how many were cancelled.

	Only a change that would set a price, unless `ends_too`: a waiting end of a sale is left here
	(`_take_back_ends` looks at those). `reasons` gives the note for a change by its business key;
	`note`, or a general one, the rest. A change that has gone, or is going, is never touched.
	"""
	general = note or (
		_(
			"Taken back: when the prices were worked out again, there was no price to send for this product: the store no longer has it, its choices carry the prices now, or it has no ERPNext Item. So this price is not sent. If the store should still have it, check the store number the PIM keeps for it."
		)
		if operation == PRICE
		else _(
			"Taken back: when the prices were worked out again, there was no sale price to send for this product: the store no longer has it, its choices carry the prices now, or it has no ERPNext Item. So this sale price is not sent."
		)
	)
	filters = {"external_instance": store, "operation": operation, "status": ("in", UNSENT)}
	if business_key:
		filters["business_key"] = business_key
	taken = 0
	for change in frappe.get_all(CHANGE, filters=filters, fields=["name", "business_key", "payload"]):
		if change.business_key in keep or not (ends_too or _sets_a_price(change.payload)):
			continue
		taken += _cancel(change.name, (reasons or {}).get(change.business_key) or general)
	return taken


def _take_back_ends(store):
	"""Cancel each waiting end of a sale for a product with no sale the store app sent left to end.

	Such an end would empty a sale price someone set at the store. Up to 0.12.0 a waiting sale taken
	out of the list was replaced by one.
	"""
	taken = 0
	for change in frappe.get_all(
		CHANGE,
		filters={"external_instance": store, "operation": SALE, "status": ("in", UNSENT)},
		fields=["name", "business_key", "payload"],
	):
		if _sets_a_price(change.payload) or _sale_went(store, change.business_key):
			continue
		taken += _cancel(
			change.name,
			_(
				"Taken back: no sale price the store app sent for this product is left to end, so this change is not sent. A sale price someone set at the store is left as it is."
			),
		)
	return taken


def _sale_went(store, key):
	"""Whether the last sale change for this product that went to the store, or is going, set a price."""
	payload = frappe.db.get_value(
		CHANGE,
		{"external_instance": store, "operation": SALE, "business_key": key, "status": ("in", GONE)},
		"payload",
		order_by="revision desc, creation desc",
	)
	return bool(payload) and bool(frappe.parse_json(payload).get("sale_price"))


def _take_back_all(store, counts, note):
	"""Nothing could be worked out: take back every waiting price and sale price, with this note."""
	counts["taken_back"] += take_back(store, PRICE, note=note)
	counts["sales_taken_back"] += take_back(store, SALE, note=note) + _take_back_ends(store)


def take_back_when_unticked(connection):
	"""Store Connection, on save: unticking Send Prices takes back every price and sale change still waiting."""
	if connection.get("send_prices") or not connection.has_value_changed("send_prices"):
		return 0
	if connection.get_doc_before_save() is None:
		return 0
	note = _(
		"Taken back: Send Prices to This Store was unticked on the Store Connection before this change went to the store."
	)
	store = connection.external_instance
	return take_back(store, PRICE, note=note, ends_too=True) + take_back(
		store, SALE, note=note, ends_too=True
	)


def _sets_a_price(payload):
	payload = frappe.parse_json(payload or "{}") or {}
	return bool(payload.get("regular_price") or payload.get("sale_price"))


def _cancel(name, note):
	"""Cancel one waiting change with a note, unless a worker has just taken it. Returns 1 or 0."""
	if frappe.db.get_value(CHANGE, name, "status", for_update=True) not in UNSENT:
		return 0
	frappe.db.set_value(
		CHANGE,
		name,
		{
			"status": CANCELLED,
			"held_for": "",
			"next_attempt_after": None,
			# Taken back by the store app, not decided by a person: no one is named.
			"decided_by": None,
			"decided_on": now_datetime(),
			"decision_note": note[:500],
		},
	)
	return 1


def _taken_back_words(counts):
	words = ""
	if counts.get("taken_back"):
		words += " " + _("Waiting prices taken back: {0} (each says why on the send list).").format(
			counts["taken_back"]
		)
	if counts.get("sales_taken_back"):
		words += " " + _(
			"Waiting sale price changes taken back: {0} (each says why on the send list)."
		).format(counts["sales_taken_back"])
	return words


def _note(store, text, commit):
	round_notes.write(store, {"last_prices_on": now_datetime(), "last_prices_note": text}, commit)


def _check_manager():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
