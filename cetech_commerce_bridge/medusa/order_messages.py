# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The handler for an order a Medusa store named in a signed webhook (medusa/receiver.py).

A message says only which order changed. The handler reads that one order from the store, as it
is now, and keeps it exactly as Bring in orders keeps it (``orders.order_parts`` and
``orders.keep_part``), under the same rules, so a message and the hourly reading of the same
order make the same Store Orders and never a second Sales Order:

- nothing is kept for a store with no day in Only Orders Placed From, nor for an order placed
  before that day;
- when Read Orders Every Hour is ticked, a part placed since it was ticked becomes a draft Sales
  Order at once, as the hourly reading would make it; otherwise it waits for a person;
- an order cancelled at the store after its draft was made waits for a person, as when read.

Because the order is always read afresh, the same message handled twice, two messages about one
order, or messages in the wrong order all end the same way. Only reads from the store.
"""

import frappe
from frappe import _
from frappe.utils import get_datetime

from cetech_commerce_bridge.medusa.client import (
	CONNECTION,
	ORDER_FIELDS,
	MedusaClient,
	NoKey,
	StoreRefused,
	StoreUnreachable,
	no_key_words,
	why_unreachable,
)
from cetech_commerce_bridge.medusa.locations import location_map
from cetech_commerce_bridge.medusa.orders import (
	MADE,
	ORDER,
	WAITING,
	_when,
	day_start_utc,
	keep_or_say_why,
	make_sales_order,
	order_parts,
)
from cetech_commerce_bridge.medusa.receiver import ORDER_ID
from cetech_commerce_bridge.receiving import OUTCOME_FAILED, OUTCOME_HANDLED, OUTCOME_REFUSED
from cetech_commerce_bridge.receiving.handlers import HandleResult
from cetech_commerce_bridge.wording import in_words


def order_changed(message, client=None):
	"""Any Medusa order event: read the order, keep its parts, and make their drafts when due."""
	store = message["store"]
	order_id = str((message.get("payload") or {}).get("order_id") or "")
	if not ORDER_ID.match(order_id):
		return HandleResult(OUTCOME_REFUSED, message=_("The message names no Medusa order."))
	connection = frappe.db.get_value(
		CONNECTION, store, ["drafts_from", "read_orders_hourly", "hourly_orders_from"], as_dict=True
	)
	if not connection or not connection.drafts_from:
		return HandleResult(
			OUTCOME_HANDLED,
			message=_("Not kept: no day is chosen in Only Orders Placed From on the Store Connection."),
		)
	try:
		client = client or MedusaClient(store)
		answer = client.get(f"orders/{order_id}", {"fields": ORDER_FIELDS})
		record = (answer.data or {}).get("order") if isinstance(answer.data, dict) else None
		if not isinstance(record, dict) or record.get("id") != order_id:
			return HandleResult(OUTCOME_FAILED, message=_("The store's answer held no order."))
		placed = _when(record.get("created_at"))
		day = day_start_utc(connection.drafts_from).replace(tzinfo=None)
		if not placed or get_datetime(placed) < day:
			return HandleResult(
				OUTCOME_HANDLED,
				message=_("Not kept: the order was placed before the day in Only Orders Placed From."),
			)
		parts = order_parts(client, store, record, location_map(client))
	except NoKey:
		return HandleResult(OUTCOME_REFUSED, message=no_key_words())
	except StoreUnreachable as exc:
		return HandleResult(
			OUTCOME_FAILED,
			message=_("The store could not be reached: {0}.").format(why_unreachable(exc)),
		)
	except StoreRefused as exc:
		if exc.status == 404:
			return HandleResult(OUTCOME_HANDLED, message=_("Not kept: the store has no such order."))
		return HandleResult(OUTCOME_FAILED, message=_("The store refused the reading ({0}).").format(exc))
	kept = [keep_or_say_why(store, record, part) for part in parts]
	text = _("Order kept, in {0} ({1}).").format(
		in_words(len(kept), _("1 Store Order"), _("{0} Store Orders")), ", ".join(kept)
	)
	if connection.read_orders_hourly and connection.hourly_orders_from:
		since = max(day, day_start_utc(connection.hourly_orders_from).replace(tzinfo=None))
		made = []
		for name in frappe.get_all(
			ORDER,
			filters={
				"external_instance": store,
				"store_order_id": order_id,
				"intake_state": WAITING,
				"date_created": (">=", since),
			},
			pluck="name",
			order_by="name asc",
		):
			made.append(make_sales_order(name))
		if made:
			text += " " + _("Draft Sales Orders: {0} made of {1}.").format(made.count(MADE), len(made))
	return HandleResult(OUTCOME_HANDLED, message=text)
