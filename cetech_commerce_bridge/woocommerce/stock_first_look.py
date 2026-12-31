# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Before a stock figure goes to a WooCommerce shop: what the shop sold since the last one.

WooCommerce takes a sold piece off its own count at once, and ERPNext hears of the order with the next
reading, minutes or an hour later. A figure worked out in between still holds that piece: sent as it
was, it put a piece back on sale that a customer had just bought (gap G-16 of the project's audit,
31 December 2026). So the worker asks here first (``sending/worker.py``, ``look_first``):

1. **Read the shop's own number.** Does it show what ERPNext last told it, nothing was sold there since,
   and the figure goes.
2. **Another number?** Something happened there: the shop's orders are read now. Then the figure is worked
   out again from what ERPNext knows by then, and a newer one takes this one's place on the send list.
3. **Does the shop show the figure already**, as after an ordinary sale, there is nothing to send.
4. **Still fewer, and no order says why**: a sale at the shop's own till that is left out of ERPNext, or a
   number that somebody typed there. A higher figure would put those pieces back on sale, so it waits for a
   person, with what to do. A lower one goes: it never does that. Once a person looked and pressed Try
   again now, it goes.

The first figure a product ever gets has nothing to be held against: the shop's orders are read before it,
unless that was done a moment ago.

What is left is the moment between looking and writing. A sale in it is put right with the next reading
of the orders, because the figure is then another one.
"""

import json
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime

from cetech_commerce_bridge.sending import CHANGE, OUTCOME_FAILED, OUTCOME_REFUSED, OUTCOME_SENT, SENT
from cetech_commerce_bridge.sending.senders import SendResult
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
)
from cetech_commerce_bridge.woocommerce.stock import (
	OPEN_AT_THE_SHOP,
	SETTLED,
	STOCK,
	STORE_ORDER,
	_store_lines,
	queue_stock,
)

# What a figure waits for a person with. Only a person's Try again now brings such a change back.
FEWER = "fewer_at_store"
NOT_READ = "orders_not_read"
FIELDS = {"_fields": "id,manage_stock,stock_quantity,stock_status"}
# For the first figure of a product: a reading of the orders this young is new enough.
JUST_NOW_SECONDS = 15
# The two clocks may differ by as much.
CLOCKS_SECONDS = 5


def look_first(change, commit=True):
	"""None when the figure may go, or the ``SendResult`` that says why it does not. The figure on the
	list may be another one afterwards: this change then no longer waits, and is not sent."""
	try:
		payload = json.loads(change.payload or "{}")
	except ValueError:
		return None
	path, figure, item = (payload.get(field) for field in ("path", "stock_quantity", "item"))
	if not isinstance(figure, int) or not str(path or "").startswith("products/"):
		return None  # the sender says that it is not complete
	if figure <= 0:
		return None  # sold out never waits, and puts nothing back on sale
	store = change.external_instance
	last = last_told(store, change.business_key)
	try:
		client = ReadOnlyClient(store)
	except StoreRefused:
		return None
	asked_at = now_datetime()
	try:
		there = client.get(path, FIELDS).data if last else None
	except (StoreUnreachable, StoreRefused):
		return None  # the sending meets the same, and says what it is
	shown = the_shops_number(there)
	if shown is None:
		# Never told a number, or the shop counts it no more: nothing to hold the figure against.
		if not _read_since(store, now_datetime() - timedelta(seconds=JUST_NOW_SECONDS)):
			_read_orders(store, client, commit)
		work_out_again(store, item, commit)
		return None
	if shown == last.quantity:
		return None
	missing = last.quantity - shown
	number = str(path).rsplit("/", 1)[-1]
	sold = what_the_orders_explain(store, client, number, item, last, asked_at, commit)
	if sold is None:
		return SendResult(
			OUTCOME_FAILED,
			error_code=NOT_READ,
			message=_(
				"The shop shows {0} and was last told {1}, and its orders could not be read just now. The figure waits, so that nothing sold there comes back on sale."
			).format(shown, last.quantity),
		)
	if work_out_again(store, item, commit):
		return None
	if figure == shown and _shows_it_rightly(there, figure):
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message=_("The shop shows {0} already.").format(shown),
			nothing_told=True,
		)
	if figure <= shown or missing <= 0 or change.last_error_code == FEWER:
		return None
	if missing <= sold.units:
		return None
	return SendResult(OUTCOME_REFUSED, error_code=FEWER, message=_why_it_waits(shown, last, sold, figure))


def what_the_orders_explain(store, client, number, item, last, asked_at, commit=True):
	"""What the shop's orders say was sold of this product since it was last told (``sold_since``). They are
	read once more, unless that was done since the shop was asked for its number. None when they could not be
	read."""
	if _reads_orders(store) and not _read_since(store, asked_at):
		if not _read_orders(store, client, commit):
			return None
	return sold_since(store, number, last.sent_on, item)


def the_shops_number(record):
	"""How many the shop says it has of a product or choice it counts by itself, or None."""
	if not isinstance(record, dict) or record.get("manage_stock") is not True:
		return None
	return cint(record.get("stock_quantity"))


def _shows_it_rightly(record, figure):
	return (record.get("stock_status") == "instock") == (figure > 0)


def last_told(store, key):
	"""``{"quantity", "sent_on"}`` of the last figure the shop took for this product, or None."""
	row = frappe.get_all(
		CHANGE,
		filters={"external_instance": store, "operation": STOCK, "business_key": key, "status": SENT},
		fields=["payload", "sent_on"],
		order_by="revision desc",
		limit=1,
	)
	quantity = json.loads(row[0].payload or "{}").get("stock_quantity") if row else None
	if not isinstance(quantity, int) or not row[0].sent_on:
		return None
	return frappe._dict(quantity=quantity, sent_on=row[0].sent_on)


def sold_since(store, number, since, item=None):
	"""What the orders say was taken of the product with this number at the shop since that moment.

	``units``: the pieces of orders placed or paid since then that ERPNext counts for this Item. ``not_matched``:
	the numbers of orders that hold the product too, and that ERPNext does not count for it: a line without an
	Item, or with another one.
	"""
	from cetech_commerce_bridge.woocommerce.orders import NOT_FOR_ERPNEXT, in_gmt

	found = frappe._dict(units=0, not_matched=[])
	moment = in_gmt(since) - timedelta(seconds=CLOCKS_SECONDS)
	for order in frappe.db.sql(
		f"""select name, order_number, external_instance, intake_state, store_status, sales_order,
			store_record, date_created, date_paid, creation
		from `tab{STORE_ORDER}`
		where external_instance = %(store)s and store_status not in ('pending', 'cancelled', 'failed', 'trash')
			and (date_created >= %(since)s or date_paid >= %(since)s or store_status = 'on-hold')""",
		{"store": store, "since": moment},
		as_dict=True,
	):
		record = json.loads(order.store_record or "{}")
		moments = [order.date_created, order.date_paid]
		if order.store_status == "on-hold":
			# Until its money is seen: its pieces went off the shop's count when it came to that.
			moments.append(record.get("date_modified_gmt"))
		# One that was kept here before that moment was part of the figure then: no allowance for the clocks.
		earliest = moment if order.creation >= get_datetime(since) else in_gmt(since)
		if not any(taken and get_datetime(taken) >= earliest for taken in moments):
			continue
		pieces = sum(
			flt(line.get("quantity"))
			for line in record.get("line_items") or []
			if str(line.get("variation_id") or line.get("product_id") or "") == number
		)
		if not pieces or (order.intake_state == NOT_FOR_ERPNEXT and order.store_status != "refunded"):
			continue
		if _counts_for(order, item):
			found.units += pieces
		else:
			found.not_matched.append(order.order_number or order.name)
	return found


def _counts_for(order, item):
	"""Whether ERPNext takes this order's pieces off this Item, now or once it is booked."""
	if order.store_status == "refunded" or not item:
		return True
	if order.sales_order:
		return bool(frappe.db.exists("Sales Order Item", {"parent": order.sales_order, "item_code": item}))
	if order.intake_state in SETTLED:
		return True  # a person dealt with it by hand
	return order.store_status in OPEN_AT_THE_SHOP and any(
		name == item for name, _units in _store_lines(order)
	)


def _reads_orders(store):
	connection = frappe.db.get_value(CONNECTION, store, ["read_orders_hourly", "drafts_from"], as_dict=True)
	return bool(connection and cint(connection.read_orders_hourly) and connection.drafts_from)


def _read_since(store, moment):
	until = frappe.db.get_value(CONNECTION, store, "orders_read_until")
	return bool(until and get_datetime(until) >= moment)


def _read_orders(store, client, commit):
	"""Read the shop's new and changed orders now. True when the reading came to its end."""
	if not _reads_orders(store):
		return False
	from cetech_commerce_bridge.woocommerce.orders import read_orders

	started = now_datetime()
	read_orders(store, client=client, commit=commit)
	return _read_since(store, started)


def work_out_again(store, item, commit):
	"""The figures of this item once more. True when another one is on the list now."""
	return bool(item and queue_stock(store, commit=commit, only_items={item})["listed"])


def _why_it_waits(shown, last, sold, figure):
	"""In 240 characters at most: that much of it is kept. The page of the change says what to do."""
	words = [_("The shop shows {0} and was last told {1}.").format(shown, last.quantity)]
	if sold.not_matched:
		words.append(
			_("Its order {0} holds this product, and ERPNext does not count it for this Item.").format(
				", ".join(sold.not_matched[:3])
			)
		)
	elif sold.units:
		words.append(_("Its orders explain only {0} of the difference.").format(f"{sold.units:g}"))
	else:
		words.append(_("None of its orders explains the difference."))
	words.append(_("So {0} was not sent.").format(figure))
	return " ".join(words)
