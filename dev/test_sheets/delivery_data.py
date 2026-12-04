# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Stand-in data for the delivery sheet (docs/test_sheets/DELIVERY_TEST_SHEET.md).

Made-up orders of Sheets Delivery Shop, placed through the CETECH Delivery Engine, read as Bring in
orders reads a shop's answer. The Delivery Engine's record is in the shape its plugin keeps on an
order (docs/DELIVERY_ENGINE_FIELDS.md); the person and the street in it are made up.
"""

import json

import frappe
from frappe.utils import cint
from sheets_base import (
	CONNECTION,
	DELIVERY_STORE,
	HOME,
	Refused,
	line,
	make_and_submit,
	order,
	read_into,
	say,
	show_orders,
)

METHOD_ID = "delivery_engine_selected_offer"
GROUP = "v2:3:standard:accra"
ORDERS = (8101, 8102, 8103, 8104, 8105, 8106, 8107, 8108)
# Their draft Sales Orders are made and submitted by the step, as a Sales Manager would.
SUBMITTED = (8102, 8105, 8106, 8107, 8108)


def package(pickup=False, amount="25.0000"):
	"""The order's record, as the plugin keeps it in `_cetech_de_delivery_quote_snapshot` (version 2)."""
	label = "Shop pickup" if pickup else "Standard Delivery"
	return {
		"snapshot_version": "2",
		"shipping_method_id": METHOD_ID,
		"shipping_method_label": label,
		"package_total_delivery_amount": amount,
		"currency_code": HOME,
		"destination_zone_id": None if pickup else 3,
		"quote_status": "success",
		"snapshotted_at": "2026-12-01T08:00:00+00:00",
		"groups": [
			{
				"group_id": GROUP,
				"shipping_method_id": METHOD_ID,
				"shipping_method_label": label,
				"package_total_delivery_amount": amount,
				"fulfilment_choice": "store_pickup" if pickup else "delivery",
				"is_pickup": pickup,
				"display_index": 1,
			}
		],
	}


def line_record(pickup=False):
	"""One line's record, as the plugin keeps it in `_cetech_de_delivery_snapshot` (version 2)."""
	record = {
		"contract_version": "1",
		"snapshot_version": "2",
		"product_id": 7004,
		"variation_id": None,
		"fulfilment_availability": "in_store",
		"fulfilment_choice": "store_pickup" if pickup else "delivery",
		"delivery_offer_id": None if pickup else 7,
		"delivery_offer_public_label": "Shop pickup" if pickup else "Standard Delivery",
		"delivery_offer_public_description": "Collect at the shop" if pickup else "To your door",
		"estimate_text": "Ready the same day" if pickup else "1 to 2 working days",
		"rule_id": 4,
		"destination_zone_id": None if pickup else 3,
		"currency_code": HOME,
		"quoted_amount": None if pickup else "25.0000",
		"quote_status": "selection_only" if pickup else "quoted",
		# The price card the plugin used: kept in the store's record only, never shown in a field.
		"rate_card_id": 11,
		"rate_card_code": "ACC-STD",
		"snapshotted_at": "2026-12-01T08:00:00+00:00",
		"delivery_group_id": GROUP,
		"matching_location": None
		if pickup
		else {"country": "GH", "state": "Greater Accra", "city": "Accra", "postcode": ""},
		# Made up: no real person, street or telephone.
		"delivery_address": None
		if pickup
		else {
			"country": "GH",
			"state": "Greater Accra",
			"city": "Accra",
			"address_1": "1 Made-up Street",
			"recipient": {"first_name": "Sheets", "last_name": "Receiver", "phone": "0000000000"},
		},
		"pickup_location_id": 2 if pickup else None,
	}
	if pickup:
		record.update(pickup_location_label="Ring Road Shop", pickup_address="Ring Road Central, Accra")
	return record


def engine_order(number, quantity, paid_by="paystack", pickup=False, shipment="succeeded", error=None):
	"""A made-up order of ladders placed through the Delivery Engine."""
	delivery = "0.00" if pickup else "25.00"
	lines = [line("SHEET-LADDER", quantity, 125.00, number * 10 + 1)]
	for row in lines:
		row["meta_data"] = [
			{"id": 21, "key": "_cetech_de_delivery_snapshot", "value": json.dumps(line_record(pickup))},
			{"id": 22, "key": "_cetech_de_delivery_snapshot_version", "value": "2"},
		]
	meta = [
		{
			"id": 10,
			"key": "_cetech_de_delivery_quote_snapshot",
			"value": json.dumps(package(pickup, "0.0000" if pickup else "25.0000")),
		},
		{"id": 11, "key": "_cetech_de_order_delivery_snapshot_version", "value": "2"},
		{"id": 12, "key": "_cetech_de_shipment_creation_state", "value": shipment},
	]
	if error:
		meta.append({"id": 13, "key": "_cetech_de_shipment_creation_error_code", "value": error})
	return order(
		number,
		lines,
		f"{quantity * 125 + (0 if pickup else 25):.2f}",
		paid_by=paid_by,
		shipping_total=delivery,
		shipping_lines=[
			{
				"id": number * 10 + 9,
				"method_title": "Shop pickup" if pickup else "Standard Delivery",
				"method_id": METHOD_ID,
				"total": delivery,
				"total_tax": "0.00",
				"meta_data": [{"id": 1, "key": "cetech_de_group_id", "value": GROUP}],
			}
		],
		meta_data=meta,
	)


def records(cancelled=False):
	plain = order(8103, [line("SHEET-LADDER", 1, 125.00, 81031)], "125.00", paid_by="cod")
	plain["shipping_lines"] = [
		{"id": 81039, "method_title": "Collect at the shop", "method_id": "local_pickup", "total": "0.00"}
	]
	found = {
		8101: engine_order(8101, 2, paid_by="cod"),
		8102: engine_order(8102, 2, pickup=True),
		8103: plain,
		8104: engine_order(8104, 2, shipment="failed", error="shipping_amount_mismatch"),
		8105: engine_order(8105, 2),
		8106: engine_order(8106, 2),
		8107: engine_order(8107, 10),
		8108: engine_order(8108, 2),
	}
	if cancelled:
		found[8105]["status"] = "cancelled"
	return found


def orders_step():
	"""Read the eight made-up orders; make and submit the draft Sales Orders of five of them."""
	if not cint(frappe.db.get_value(CONNECTION, DELIVERY_STORE, "keep_delivery_details")):
		raise Refused(
			"Keep the Delivery Engine's Details is not ticked on the Store Connection of Sheets Delivery Shop. "
			"Tick it there as the sheet says, then run this step again."
		)
	read_into(DELIVERY_STORE, list(records().values()))
	make_and_submit(DELIVERY_STORE, SUBMITTED)
	say(f"Draft Sales Orders made and submitted, as a Sales Manager would: {', '.join(map(str, SUBMITTED))}.")
	show_orders(DELIVERY_STORE, ORDERS)


def cancelled_step():
	"""A later reading finds order 8105 cancelled at the store, after its Sales Order was made."""
	read_into(DELIVERY_STORE, [records(cancelled=True)[8105]])
	show_orders(DELIVERY_STORE, (8105,))


STEPS = {
	"delivery-orders": orders_step,
	"delivery-cancelled": cancelled_step,
}
