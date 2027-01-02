# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The handler for an order a WooCommerce store sent as a signed webhook (woocommerce/receiver.py).

The order is kept exactly as Bring in orders keeps it (`orders.keep_order`), under the same
rules, so a message and a reading of the same order make one Store Order and never a second
Sales Order:

- nothing is kept for a store with no day in Only Orders Placed From, nor for an order placed
  before that day (Frank's B14: such orders are never wanted);
- of such an order the message keeps its number, its state and its day, and nobody's details;
- when Read Orders Every Hour is ticked, an order placed since it was ticked becomes a draft Sales
  Order at once, as the hourly reading would make it; otherwise it waits for a person, as before.

The handler is handed the same message only once, and doing it twice changes nothing more.
"""

import json

import frappe
from frappe import _
from frappe.utils import get_datetime

from cetech_commerce_bridge.erasing import erased_payload, is_erased
from cetech_commerce_bridge.receiving import MESSAGE, OUTCOME_HANDLED
from cetech_commerce_bridge.receiving.handlers import HandleResult
from cetech_commerce_bridge.refused_drafts import ASIDE, not_kept_words
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.orders import (
	ORDER,
	TILL_FIELDS,
	WAITING,
	_when,
	in_gmt,
	keep_or_say_why,
	make_sales_order,
	till_mark,
)

# What a message keeps of an order that the store app does not want.
LEFT_OF_A_MESSAGE = ("id", "number", "status", "created_via", "date_created", "date_created_gmt")


def order_changed(message):
	"""order.created, order.updated or order.restored: keep the order, and make its draft when due."""
	store = message["store"]
	record = message.get("payload") or {}
	connection = frappe.db.get_value(
		CONNECTION, store, ["drafts_from", "read_orders_hourly", "hourly_orders_from"], as_dict=True
	)
	if not connection or not connection.drafts_from:
		_forget_the_customer(message, record)
		return HandleResult(
			OUTCOME_HANDLED,
			message=_("Not kept: no day is chosen in Only Orders Placed From on the Store Connection."),
		)
	placed = _when(record.get("date_created_gmt") or record.get("date_created"))
	if not placed or get_datetime(placed) < in_gmt(get_datetime(connection.drafts_from)):
		_forget_the_customer(message, record)
		return HandleResult(
			OUTCOME_HANDLED,
			message=_("Not kept: the order was placed before the day in Only Orders Placed From."),
		)
	result = keep_or_say_why(store, record)
	if result == "till":
		if message.get("name"):
			# Nothing of a till sale is kept: the message keeps its number, its state and how it was made.
			frappe.db.set_value(MESSAGE, message["name"], "payload", _without_the_sale(record))
		return HandleResult(
			OUTCOME_HANDLED,
			message=_(
				"Not kept: a sale at the shop's till. No Sales Order is made for a till sale (Orders, Make Draft Sales Orders for Till Sales Too)."
			),
		)
	if message.get("name") and is_erased(store, record.get("id")):
		# The customer's details were erased: the message does not keep them either.
		frappe.db.set_value(MESSAGE, message["name"], "payload", erased_payload(record))
	name = f"{store}-o-{record.get('id')}"
	if result == ASIDE:
		return HandleResult(OUTCOME_HANDLED, message=not_kept_words(1))
	text = _("Order kept ({0}).").format(result)
	if (
		connection.read_orders_hourly
		and connection.hourly_orders_from
		and get_datetime(placed) >= in_gmt(get_datetime(connection.hourly_orders_from))
		and frappe.db.get_value(ORDER, name, "intake_state") == WAITING
	):
		state = make_sales_order(name)
		text += " " + _("Draft Sales Order: {0}.").format(state)
	return HandleResult(OUTCOME_HANDLED, message=text)


def _forget_the_customer(message, record):
	"""No Store Order is kept, so nobody could find these details to erase them: the message drops them."""
	if message.get("name"):
		kept = {key: record.get(key) for key in LEFT_OF_A_MESSAGE if key in record}
		text = json.dumps(kept, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
		frappe.db.set_value(MESSAGE, message["name"], "payload", text)


def _without_the_sale(record):
	"""A till sale's message with its number, its state and the till's mark, and nothing else."""
	kept = {key: record.get(key) for key in ("id", "number", "status", "created_via")}
	mark = till_mark(record)
	if mark in TILL_FIELDS:
		kept["meta_data"] = [
			{"key": field.get("key"), "value": field.get("value")}
			for field in record.get("meta_data") or []
			if isinstance(field, dict) and str(field.get("key") or "").strip().lower() == mark
		]
	return json.dumps(kept, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
