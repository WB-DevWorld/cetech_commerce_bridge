# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Orders whose money nobody at the shop has confirmed yet.

Mobile Money and a transfer are confirmed by a person, in the shop's own admin. Until then the order
waits in ERPNext without a draft Sales Order (medusa/orders.py, woocommerce/orders.py). This says which
orders those are, so that the first page counts them and each order's page says what it waits for.
Reading only: confirming or refusing a payment stays at the shop.
"""

import frappe

from cetech_commerce_bridge.woocommerce.orders import HELD_FOR_MONEY, ORDER, WAITING, waits_for_its_money

# How Medusa ends the state of an order whose payment was promised and not seen.
PROMISED = "/ authorized"
# The card's case: what is to be done is done at the shop, so a row of a list says that the order waits.
CASE = "waits_for_its_money"


def waits(order):
	"""Whether this order waits for a person to confirm its money at the shop.

	A Medusa store's own manual payment stays "authorized" for good and counts as paid, so an order in
	that state waits for its money only once the store app has said so on it (``problem``)."""
	if order.get("intake_state") != WAITING:
		return False
	status = str(order.get("store_status") or "")
	if waits_for_its_money(status, order.get("date_paid")):
		return True
	return status.endswith(PROMISED) and bool(order.get("problem"))


def names(limit):
	"""The orders that wait so and that this person may open, the newest first, at most ``limit`` looked at."""
	rows = frappe.get_list(
		ORDER,
		filters={"intake_state": WAITING},
		or_filters=[["store_status", "=", HELD_FOR_MONEY], ["store_status", "like", f"% {PROMISED}"]],
		fields=["name", "intake_state", "store_status", "date_paid", "problem"],
		order_by="date_created desc",
		limit=limit,
	)
	return [row.name for row in rows if waits(row)]
