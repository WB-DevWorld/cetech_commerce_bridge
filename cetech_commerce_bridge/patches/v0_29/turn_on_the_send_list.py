# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Give each unfinished change on the send list its turn.

Only the new field is written, and only on changes that have not reached their end. A change that takes a product out of a Medusa sales channel is a stop: it is found from what was sent before.
"""

import frappe

from cetech_commerce_bridge.medusa.products import PRODUCT, _takes_off_sale
from cetech_commerce_bridge.sending import CHANGE, STOCK_OPERATION, STOP_OPERATION, UNFINISHED_STATUSES
from cetech_commerce_bridge.sending.outbox import turn_of
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of


def execute():
	kinds = {}
	for name in frappe.get_all(
		CHANGE,
		filters={
			"status": ("in", UNFINISHED_STATUSES),
			"operation": ("in", (STOCK_OPERATION, STOP_OPERATION, PRODUCT)),
		},
		pluck="name",
		limit=0,
	):
		change = frappe.db.get_value(
			CHANGE, name, ["external_instance", "operation", "business_key", "payload", "turn"], as_dict=True
		)
		store = change.external_instance
		if store not in kinds:
			kinds[store] = kind_of(store)
		if change.operation == PRODUCT and kinds[store] != MEDUSA:
			continue
		body = frappe.parse_json(change.payload or "{}")
		stop = change.operation == PRODUCT and _takes_off_sale(store, change.business_key, body)
		turn = turn_of(change.operation, body, stop)
		if turn != change.turn:
			frappe.db.set_value(CHANGE, name, "turn", turn, update_modified=False)
