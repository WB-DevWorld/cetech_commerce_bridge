# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The CETECH Delivery Engine's record on a web order: kept, carried to the draft Sales Order, and
the draft Delivery Note made from the submitted Sales Order.

No store is reached and no real order is read. The orders are made up in the shapes the plugin's
code writes (1.0.0-m2.6 and 1.0.0-m3.0-dev.2, read on the staging shop on 28 Nov 2026;
docs/DELIVERY_ENGINE_FIELDS.md), as WooCommerce's REST answer carries them.
"""

import json

import frappe
from cetech_pim.tests.factories import (
	make_attribute,
	make_family,
	make_group,
	make_item,
	make_mapping,
	make_model,
	make_sku,
	make_user,
)

from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_orders import CONNECTION, OrdersCase, order
from cetech_commerce_bridge.woocommerce import delivery
from cetech_commerce_bridge.woocommerce.orders import MADE, ORDER, make_sales_order

GROUP = "v2:3:standard:accra"


def package(version="2", groups=None, **extra):
	"""The order's delivery record, as the plugin keeps it in `_cetech_de_delivery_quote_snapshot`."""
	return {
		"snapshot_version": version,
		"shipping_method_id": "delivery_engine_selected_offer",
		"shipping_method_label": "Standard Delivery",
		"package_total_delivery_amount": "25.0000",
		"currency_code": erp.currency(),
		"destination_zone_id": 3,
		"quote_status": "success",
		"snapshotted_at": "2026-11-20T08:00:00+00:00",
		"groups": groups
		if groups is not None
		else [
			{
				"group_id": GROUP,
				"shipping_method_id": "delivery_engine_selected_offer",
				"shipping_method_label": "Standard Delivery",
				"package_total_delivery_amount": "25.0000",
				"fulfilment_choice": "delivery",
				"is_pickup": False,
				"display_index": 1,
			}
		],
		**extra,
	}


def line_record(choice="delivery", **extra):
	"""One line's delivery record, as the plugin keeps it in `_cetech_de_delivery_snapshot` (version 2)."""
	record = {
		"contract_version": "1",
		"snapshot_version": "2",
		"product_id": 901,
		"variation_id": None,
		"fulfilment_availability": "in_store",
		"fulfilment_choice": choice,
		"delivery_offer_id": 7 if choice == "delivery" else None,
		"delivery_offer_public_label": "Standard Delivery" if choice == "delivery" else "Shop pickup",
		"delivery_offer_public_description": "To your door",
		"estimate_text": "1 to 2 working days",
		"rule_id": 4,
		"destination_zone_id": 3,
		"quantity": 2,
		"currency_code": erp.currency(),
		"quoted_amount": "25.0000" if choice == "delivery" else None,
		"quote_status": "quoted" if choice == "delivery" else "selection_only",
		"rate_card_id": 11,
		"rate_card_code": "ACC-STD",
		"snapshotted_at": "2026-11-20T08:00:00+00:00",
		"delivery_group_id": GROUP,
		"customer_context_version": 1,
		"matching_location": {
			"country": "GH",
			"state": "Greater Accra",
			"city": "Accra",
			"postcode": "",
			"country_identity": "geo:GH",
			"state_identity": "geo:GH-AA",
			"city_identity": "geo:accra",
			"postcode_identity": None,
			"canonical_location_key": "gh/aa/accra",
		},
		"delivery_address": {
			"country": "GH",
			"state": "Greater Accra",
			"city": "Accra",
			"postcode": "",
			"address_1": "1 Made-up Street",
			"address_2": "",
			"recipient": {"first_name": "Kofi", "last_name": "Boateng", "company": "", "phone": "0244000000"},
		},
		"matching_identity": "m1",
		"delivery_location_identity": "d1",
		"pickup_location_id": None,
	}
	if choice == "store_pickup":
		record.update(
			pickup_location_label="Ring Road Shop",
			pickup_address="Ring Road Central, Accra",
			pickup_instructions="Bring the order number",
			pickup_location_id=2,
		)
	record.update(extra)
	return record


def engine_order(number, payment_method="paystack", lines=None, meta=None, **extra):
	"""A store order placed through the Delivery Engine, as WooCommerce's REST answer gives it."""
	snapshot = package()
	record = order(
		number,
		total="275.00",
		shipping_total="25.00",
		payment_method=payment_method,
		shipping_lines=[
			{
				"id": 77,
				"method_title": "Standard Delivery",
				"method_id": "delivery_engine_selected_offer",
				"instance_id": "4",
				"total": "25.00",
				"total_tax": "0.00",
				"meta_data": [{"id": 1, "key": "cetech_de_group_id", "value": GROUP}],
			}
		],
		meta_data=meta
		if meta is not None
		else [
			{"id": 10, "key": "_cetech_de_delivery_quote_snapshot", "value": json.dumps(snapshot)},
			{"id": 11, "key": "_cetech_de_order_delivery_snapshot_version", "value": "2"},
			{"id": 12, "key": "_cetech_de_shipment_creation_state", "value": "succeeded"},
			{
				"id": 13,
				"key": "_cetech_de_shipment_creation_attempted_at",
				"value": "2026-11-20T08:02:00+00:00",
			},
		],
		**extra,
	)
	for line in record["line_items"]:
		line["meta_data"] = [
			{"id": 20, "key": "_reduced_stock", "value": "2"},
			{"id": 21, "key": "_cetech_de_delivery_snapshot", "value": json.dumps(lines or line_record())},
			{"id": 22, "key": "_cetech_de_delivery_snapshot_version", "value": "2"},
		]
	return record


class DeliveryCase(OrdersCase):
	def setUp(self):
		super().setUp()
		self.delivery_account = erp.account("Bridge Delivery Charges", "Chargeable")
		frappe.db.set_value(CONNECTION, self.connection, "delivery_account", self.delivery_account)

	def keep_details(self, on=1):
		frappe.db.set_value(CONNECTION, self.connection, "keep_delivery_details", on)

	def kept(self, number):
		return frappe.get_doc(ORDER, f"{self.store}-o-{number}")


class TestTheRecordRead(DeliveryCase):
	"""What is taken from one order, without the database."""

	def test_a_delivery_is_read_from_the_order_and_its_lines(self):
		found = delivery.details(engine_order(1, payment_method="cod"))
		self.assertEqual(found["de_record"], "Read, version 2")
		self.assertEqual(found["de_fulfilment"], "Delivery")
		self.assertEqual(found["de_delivery_option"], "Standard Delivery")
		self.assertEqual(found["de_estimate"], "1 to 2 working days")
		self.assertEqual(found["de_area"], "Accra, Greater Accra")
		self.assertEqual(found["de_zone"], "3")
		self.assertEqual(found["de_charge"], 25)
		self.assertEqual(found["de_cash_on_delivery"], 1)
		self.assertEqual(found["de_shipment"], "Made")
		self.assertIsNone(found["de_pickup_location"])

	def test_the_area_of_a_town_stands_before_it_and_nothing_is_said_twice(self):
		def area(**place):
			said = {"country": "GH", "state": "Greater Accra", "city": "Accra", **place}
			record = engine_order(4099, lines=line_record(matching_location=said))
			return delivery.details(record)["de_area"]

		self.assertEqual(area(area=" East  Legon "), "East Legon, Accra, Greater Accra")
		self.assertEqual(area(area="Accra"), "Accra, Greater Accra")
		self.assertEqual(area(area=None), "Accra, Greater Accra")

	def test_the_recipients_name_phone_and_street_are_copied_nowhere(self):
		found = delivery.details(engine_order(2))
		text = json.dumps(found)
		for personal in ("Kofi", "Boateng", "0244000000", "Made-up Street"):
			self.assertNotIn(personal, text)
		# The plugin's private price card is not shown either.
		self.assertNotIn("ACC-STD", text)

	def test_a_pickup_names_the_shop_and_says_pickup(self):
		pickup = engine_order(
			3,
			lines=line_record("store_pickup"),
			meta=[
				{
					"key": "_cetech_de_delivery_quote_snapshot",
					"value": json.dumps(
						package(
							groups=[
								{
									"group_id": "v2:pickup:2",
									"shipping_method_label": "Shop pickup",
									"package_total_delivery_amount": "0.0000",
									"fulfilment_choice": "store_pickup",
									"is_pickup": True,
									"display_index": 1,
								}
							],
							package_total_delivery_amount="0.0000",
						)
					),
				}
			],
		)
		found = delivery.details(pickup)
		self.assertEqual(found["de_fulfilment"], "Pickup")
		self.assertEqual(found["de_pickup_location"], "Ring Road Shop (Ring Road Central, Accra)")
		self.assertEqual(found["de_delivery_option"], "Pickup at Ring Road Shop")
		self.assertEqual(found["de_charge"], 0)

	def test_an_order_without_the_engine_says_so_and_still_knows_cash_on_delivery(self):
		plain = order(4, payment_method="cod")
		found = delivery.details(plain)
		self.assertEqual(found["de_record"], "None for this order")
		self.assertEqual(found["de_cash_on_delivery"], 1)
		for field in (
			"de_fulfilment",
			"de_delivery_option",
			"de_area",
			"de_zone",
			"de_charge",
			"de_shipment",
		):
			self.assertIsNone(found[field], field)

	def test_the_shipment_the_engine_could_not_make_or_waits_to_be_made_by_hand(self):
		failed = engine_order(
			5,
			meta=[
				{"key": "_cetech_de_delivery_quote_snapshot", "value": json.dumps(package())},
				{"key": "_cetech_de_shipment_creation_state", "value": "failed"},
				{"key": "_cetech_de_shipment_creation_error_code", "value": "shipping_amount_mismatch"},
			],
		)
		self.assertEqual(
			delivery.details(failed)["de_shipment"],
			"Not made: the delivery charge does not match what it quoted. Look at the order in the Delivery Engine.",
		)
		waiting = engine_order(
			6,
			payment_method="cod",
			meta=[
				{"key": "_cetech_de_delivery_quote_snapshot", "value": json.dumps(package())},
				{"key": "_cetech_de_cod_awaiting_shipment", "value": "awaiting"},
			],
		)
		self.assertEqual(
			delivery.details(waiting)["de_shipment"],
			"To be made by hand in the Delivery Engine: cash on delivery, not paid yet.",
		)

	def test_the_later_shape_with_its_price_quote_reads_the_same(self):
		"""1.0.0-m3.0-dev.2 (staging from 28 Nov 15:31 UTC) adds a price quote inside the same record."""
		quote = {"format": 2, "quote_id": "q-1", "money_receipt": {"format": 1, "groups": []}}
		later = engine_order(
			7,
			lines=line_record(
				snapshot_version="3", rate_card_id=None, rate_card_code=None, delivery_quote=quote
			),
			meta=[
				{
					"key": "_cetech_de_delivery_quote_snapshot",
					"value": json.dumps(package(version="3", delivery_quote=quote)),
				},
				{"key": "_cetech_de_order_delivery_snapshot_version", "value": "3"},
				{"key": "_cetech_de_delivery_quote_format", "value": "2"},
			],
		)
		found = delivery.details(later)
		self.assertEqual(found["de_record"], "Read, version 3")
		self.assertEqual(
			(found["de_fulfilment"], found["de_delivery_option"], found["de_zone"], found["de_charge"]),
			("Delivery", "Standard Delivery", "3", 25),
		)

	def test_a_record_that_cannot_be_read_is_left_out_not_guessed(self):
		broken = engine_order(
			8, meta=[{"key": "_cetech_de_delivery_quote_snapshot", "value": "{not json"}], lines={}
		)
		for line in broken["line_items"]:
			line["meta_data"] = [{"key": "_cetech_de_delivery_snapshot", "value": "[1, 2]"}]
		found = delivery.details(broken)
		# The delivery line is the plugin's, so it is an order of the Delivery Engine, read as far as it goes.
		self.assertEqual(found["de_record"], "Read")
		self.assertEqual(found["de_fulfilment"], "Delivery")
		self.assertEqual(found["de_delivery_option"], "Standard Delivery")
		self.assertIsNone(found["de_zone"])


class TestKeptOnTheStoreOrder(DeliveryCase):
	def test_nothing_is_kept_until_the_connection_asks_for_it(self):
		self.read(engine_order(1101, payment_method="cod"))
		kept = self.kept(1101)
		for field in delivery.FIELDS:
			self.assertFalse(kept.get(field), field)
		# The whole record is kept as before.
		self.assertIn("_cetech_de_delivery_quote_snapshot", kept.store_record)

	def test_with_the_tick_the_order_keeps_the_engines_details(self):
		self.keep_details()
		self.read(engine_order(1102, payment_method="cod"))
		kept = self.kept(1102)
		self.assertEqual(
			(kept.de_record, kept.de_fulfilment, kept.de_delivery_option, kept.de_area, kept.de_zone),
			("Read, version 2", "Delivery", "Standard Delivery", "Accra, Greater Accra", "3"),
		)
		self.assertEqual((kept.de_charge, kept.de_cash_on_delivery, kept.de_shipment), (25, 1, "Made"))

	def test_a_reading_that_brings_nothing_new_leaves_the_orders_time_alone(self):
		"""Also where the engine names no charge: that is empty in the record and 0 in the database."""
		self.keep_details()
		record = engine_order(1103)
		for meta in record["meta_data"]:
			if meta["key"] == "_cetech_de_delivery_quote_snapshot":
				meta["value"] = package(package_total_delivery_amount=None)
		self.assertIsNone(delivery.details(record)["de_charge"])
		self.read(record)
		name = self.kept(1103).name
		frappe.db.set_value(ORDER, name, "modified", "2026-01-01 08:00:00", update_modified=False)
		self.read(record)
		self.assertEqual(str(frappe.db.get_value(ORDER, name, "modified")), "2026-01-01 08:00:00")


class TestTheDraftSalesOrder(DeliveryCase):
	def comments(self, sales_order):
		return frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Sales Order",
				"reference_name": sales_order,
				"comment_type": "Comment",
			},
			pluck="content",
			order_by="creation asc",
		)

	def test_the_draft_says_the_engines_details_in_a_comment_and_its_totals_are_the_stores(self):
		self.keep_details()
		self.read(engine_order(1201, payment_method="cod"))
		self.assertEqual(make_sales_order(f"{self.store}-o-1201"), MADE)
		sales_order = frappe.get_doc("Sales Order", self.kept(1201).sales_order)
		self.assertEqual(sales_order.grand_total, 275)
		comments = self.comments(sales_order.name)
		self.assertEqual(
			comments[0],
			"From the store: delivery method Standard Delivery; payment method Paystack, payment reference T1201.",
		)
		currency = erp.currency()
		self.assertEqual(
			comments[1],
			"From the Delivery Engine: Delivery, Standard Delivery; to Accra, Greater Accra; zone 3 in the "
			f"Delivery Engine; delivery charge quoted 25.00 {currency}; estimate 1 to 2 working days; cash on "
			f"delivery: collect 275.00 {currency}.",
		)
		# No new ERPNext field: the Sales Order's own fields only.
		self.assertFalse(
			[field for field in frappe.get_meta("Sales Order").fields if field.fieldname.startswith("de_")]
		)

	def test_an_order_the_engine_did_not_handle_says_only_how_it_is_paid(self):
		self.keep_details()
		self.read(
			order(1204, payment_method="cod", payment_method_title="Cash on delivery", transaction_id="")
		)
		make_sales_order(f"{self.store}-o-1204")
		comments = self.comments(self.kept(1204).sales_order)
		self.assertEqual(
			comments,
			[
				"From the store: payment method Cash on delivery, no payment reference.",
				f"From the store: cash on delivery: collect 250.00 {erp.currency()}.",
			],
		)

	def test_without_the_tick_the_draft_is_as_before(self):
		self.read(engine_order(1202))
		make_sales_order(f"{self.store}-o-1202")
		comments = self.comments(self.kept(1202).sales_order)
		self.assertEqual(
			comments,
			[
				"From the store: delivery method Standard Delivery; payment method Paystack, payment reference T1202."
			],
		)

	def test_an_order_read_before_the_tick_takes_them_from_the_record_it_keeps(self):
		self.read(engine_order(1203))
		self.keep_details()
		make_sales_order(f"{self.store}-o-1203")
		kept = self.kept(1203)
		self.assertEqual(kept.de_delivery_option, "Standard Delivery")
		self.assertIn(
			"From the Delivery Engine: Delivery, Standard Delivery", self.comments(kept.sales_order)[1]
		)


class TestTheDraftDeliveryNote(DeliveryCase):
	def setUp(self):
		super().setUp()
		# An item that keeps no stock, so that the tests need no stock movement of their own.
		self.rope = make_item("DEL-ROPE", item_name="Delivery Rope", is_stock_item=0).name
		group = make_group("delivery_group", "Delivery")
		length = make_attribute("delivery_length", "Length", group.name, "Text")
		family = make_family("delivery_ropes", "Delivery Ropes", [{"attribute": length.name}]).name
		model = make_model("delivery_rope", "Delivery Rope", family, no_manufacturer_model=1).name
		make_sku(model, self.rope)
		make_mapping(self.store, "PIM Product Model", model, "900", entity_type="product")
		self.keep_details()

	def rope_order(self, number, **extra):
		record = engine_order(number, **extra)
		for line in record["line_items"]:
			line.update(product_id=900, variation_id=0, sku="DEL-ROPE")
		return record

	def submitted(self, number):
		self.read(self.rope_order(number, payment_method="cod", customer_note="Call before you come"))
		self.assertEqual(make_sales_order(f"{self.store}-o-{number}"), MADE)
		sales_order = frappe.get_doc("Sales Order", self.kept(number).sales_order)
		sales_order.submit()
		return sales_order

	def test_a_submitted_sales_order_gets_a_draft_delivery_note_with_the_details(self):
		sales_order = self.submitted(1301)
		made = delivery.make_delivery_note(f"{self.store}-o-1301")
		self.assertTrue(made["made"])
		note = frappe.get_doc("Delivery Note", made["name"])
		self.assertEqual(note.docstatus, 0)
		self.assertEqual(note.customer, sales_order.customer)
		self.assertEqual(note.shipping_address_name, sales_order.shipping_address_name)
		self.assertEqual(
			[(row.item_code, row.qty, row.against_sales_order) for row in note.items],
			[(self.rope, 2, sales_order.name)],
		)
		self.assertEqual(note.grand_total, sales_order.grand_total)
		self.assertIn("Store order 1301.", note.instructions)
		self.assertIn("Delivery method at the store: Standard Delivery.", note.instructions)
		self.assertIn(
			"From the Delivery Engine: Delivery, Standard Delivery; to Accra, Greater Accra",
			note.instructions,
		)
		self.assertIn(f"Cash on delivery: collect 275.00 {erp.currency()}.", note.instructions)
		self.assertIn('The customer\'s note: "Call before you come"', note.instructions)
		self.assertEqual(self.kept(1301).delivery_note, note.name)
		# Pressed again, the same draft is given back; no second one is made.
		self.assertEqual(
			delivery.make_delivery_note(f"{self.store}-o-1301"), {"name": note.name, "made": False}
		)

	def test_no_delivery_note_from_a_draft_sales_order_or_without_the_tick(self):
		self.read(self.rope_order(1302))
		make_sales_order(f"{self.store}-o-1302")
		with self.assertRaisesRegex(frappe.ValidationError, "is not submitted"):
			delivery.make_delivery_note(f"{self.store}-o-1302")
		self.submitted(1303)
		self.keep_details(0)
		with self.assertRaisesRegex(frappe.ValidationError, "Tick Keep the Delivery Engine's Details"):
			delivery.make_delivery_note(f"{self.store}-o-1303")

	def test_a_cancelled_sales_order_gets_no_delivery_note_said_plainly(self):
		# The check of 0.13.1 on screen, order 8105: the store cancelled it after its Sales Order was
		# made; a person cancelled the Sales Order and marked the order Dealt With by Hand. The button
		# was still there, and said to submit the cancelled Sales Order.
		from cetech_commerce_bridge.woocommerce.orders import NEEDS_A_PERSON, deal_with

		said_for = {}
		for number, dealt in ((1305, False), (1306, True)):
			cancelled = self.submitted(number)
			cancelled.cancel()
			if dealt:
				frappe.db.set_value(ORDER, f"{self.store}-o-{number}", "intake_state", NEEDS_A_PERSON)
				deal_with(
					f"{self.store}-o-{number}", "Cancelled at the store; the Sales Order is cancelled too."
				)
			with self.assertRaises(frappe.ValidationError) as caught:
				delivery.make_delivery_note(f"{self.store}-o-{number}")
			said_for[dealt] = (cancelled.name, str(caught.exception))
		for dealt, (sales_order, said) in said_for.items():
			self.assertEqual(
				said,
				f"The Sales Order {sales_order} was cancelled in ERPNext, so no Delivery Note can be made "
				"from it. If the order is still a sale, make its Sales Order by hand, and its Delivery Note from that.",
				dealt,
			)
			self.assertNotIn("submit", said)

	def test_an_order_dealt_with_by_hand_still_gets_its_delivery_note_with_the_details(self):
		# Staff mark an order Dealt With by Hand after putting its Sales Order right and submitting it
		# themselves; only this step brings the Delivery Engine's details into the Delivery Note.
		from cetech_commerce_bridge.woocommerce.orders import NEEDS_A_PERSON, deal_with

		sales_order = self.submitted(1307)
		frappe.db.set_value(ORDER, f"{self.store}-o-1307", "intake_state", NEEDS_A_PERSON)
		deal_with(f"{self.store}-o-1307", "Checked the total with the customer, then submitted it.")
		self.assertEqual(self.kept(1307).intake_state, "Dealt With by Hand")
		made = delivery.make_delivery_note(f"{self.store}-o-1307")
		self.assertTrue(made["made"])
		note = frappe.get_doc("Delivery Note", made["name"])
		self.assertEqual(note.docstatus, 0)
		self.assertEqual([row.against_sales_order for row in note.items], [sales_order.name])
		self.assertIn("Store order 1307.", note.instructions)
		self.assertIn("From the Delivery Engine: Delivery, Standard Delivery", note.instructions)
		self.assertEqual(self.kept(1307).delivery_note, note.name)

	def test_no_delivery_note_for_an_order_delivered_in_full(self):
		self.submitted(1304)
		first = delivery.make_delivery_note(f"{self.store}-o-1304")["name"]
		frappe.get_doc("Delivery Note", first).submit()
		# Said plainly, with what to do; no ERPNext status or percentage (check of 30 Nov 2026, wording 5).
		with self.assertRaises(frappe.ValidationError) as caught:
			delivery.make_delivery_note(f"{self.store}-o-1304")
		said = str(caught.exception)
		self.assertIn("has all been delivered, so there is nothing left for a Delivery Note", said)
		self.assertNotIn("%", said)
		self.assertNotIn("To Bill", said)

	def test_a_sales_order_on_hold_or_closed_says_how_to_go_on(self):
		sales_order = self.submitted(1308)
		sales_order.update_status("On Hold")
		with self.assertRaises(frappe.ValidationError) as caught:
			delivery.make_delivery_note(f"{self.store}-o-1308")
		said = str(caught.exception)
		self.assertIn(f"The Sales Order {sales_order.name} is on hold", said)
		self.assertIn("Status, Resume", said)
		self.assertNotIn("%", said)
		sales_order.reload()
		sales_order.update_status("Closed")
		with self.assertRaises(frappe.ValidationError) as caught:
			delivery.make_delivery_note(f"{self.store}-o-1308")
		self.assertIn("is closed", str(caught.exception))
		self.assertIn("open it and choose Status, Re-open", str(caught.exception))

	def loaded(self, number):
		doc = frappe.get_doc(ORDER, f"{self.store}-o-{number}")
		doc.run_method("onload")
		return doc.get_onload()

	def test_the_page_is_told_where_its_sales_order_and_delivery_note_stand(self):
		# So that its line says what comes next and who does it (the re-run of 4 Dec 2026, D.17, D.25).
		sales_order = self.submitted(1310)
		loaded = self.loaded(1310)
		self.assertEqual(
			(loaded.sales_order_docstatus, loaded.sales_order_status, loaded.sales_order_delivered),
			(1, sales_order.status, 0),
		)
		self.assertTrue(loaded.may_change_sales_order_status)
		self.assertTrue(loaded.may_submit_delivery_note)
		self.assertNotIn("delivery_note_docstatus", loaded)
		note = delivery.make_delivery_note(f"{self.store}-o-1310")["name"]
		self.assertEqual(self.loaded(1310).delivery_note_docstatus, 0)
		frappe.get_doc("Delivery Note", note).submit()
		loaded = self.loaded(1310)
		self.assertEqual((loaded.delivery_note_docstatus, loaded.sales_order_delivered), (1, 100))
		# A PIM Manager may read the order, but may neither re-open a Sales Order nor submit a Delivery Note.
		reader = make_user("delivery.reader@example.com", "PIM Manager")
		frappe.set_user(reader.name)
		try:
			loaded = self.loaded(1310)
		finally:
			frappe.set_user("Administrator")
		self.assertFalse(loaded.may_change_sales_order_status)
		self.assertFalse(loaded.may_submit_delivery_note)

	def test_the_page_is_given_the_full_name_of_whoever_dealt_with_it(self):
		# The re-run of 4 Dec 2026 (M.17) read the login's email in Dealt With By.
		self.submitted(1311)
		self.assertEqual(self.loaded(1311).full_names, {})
		name = f"{self.store}-o-1311"
		frappe.db.set_value(ORDER, name, "dealt_with_by", "Administrator", update_modified=False)
		full_name = frappe.db.get_value("User", "Administrator", "full_name")
		self.assertEqual(self.loaded(1311).full_names, {"dealt_with_by": full_name})

	def test_who_may_resume_or_re_open_is_told_how_and_anyone_else_whom_to_ask(self):
		# The re-run of 4 Dec 2026, D.20: the message sent its reader to Status, Re-open whether or not
		# their login has it. ERPNext offers Resume and Re-open only with the right to submit Sales Orders.
		sales_order = self.submitted(1309)
		seller = make_user("delivery.seller@example.com", "Sales Manager")
		seller.add_roles("Sales User")
		system = make_user("delivery.system@example.com", "System Manager")
		self.assertTrue(delivery.may_change_status(sales_order.name))
		for status, choice in (("On Hold", "Resume"), ("Closed", "Re-open")):
			sales_order.reload()
			sales_order.update_status(status)
			for user, own in ((seller.name, True), (system.name, False)):
				frappe.set_user(user)
				try:
					self.assertEqual(delivery.may_change_status(sales_order.name), own)
					with self.assertRaises(frappe.ValidationError) as caught:
						delivery.make_delivery_note(f"{self.store}-o-1309")
				finally:
					frappe.set_user("Administrator")
				said = str(caught.exception)
				self.assertIn(f"The Sales Order {sales_order.name} is", said)
				if own:
					self.assertIn(f"open it and choose Status, {choice}, then press this button again", said)
					self.assertNotIn("ask someone", said)
				else:
					self.assertIn("Your login may not", said)
					self.assertIn(
						f"ask someone with the Sales User or Sales Manager role to open it and choose Status, {choice}",
						said,
					)
			sales_order.reload()
			sales_order.update_status("Draft")

	def test_a_login_that_may_not_make_delivery_notes_is_not_told_to_press_for_one(self):
		"""The review of 0.13.1: a Sales Manager alone, or a System Manager without the Sales User or
		Stock User role, was told to press Make its draft Delivery Note again, and ERPNext then refused
		it. Each login is told only what it can do; the page is told whether it may make one."""
		sales_order = self.submitted(1312)
		alone = make_user("delivery.alone@example.com", "Sales Manager")
		system = make_user("delivery.system.only@example.com", "System Manager")
		both = make_user("delivery.both@example.com", "Sales Manager")
		both.add_roles("Sales User")
		stock = make_user("delivery.stock@example.com", "System Manager")
		stock.add_roles("Stock User")
		ask = "Then ask someone with the Sales User or Stock User role to make its Delivery Note: your login may not make Delivery Notes in ERPNext."
		# login: (may make Delivery Notes, may resume or re-open the Sales Order)
		logins = {
			alone.name: (False, True),
			system.name: (False, False),
			both.name: (True, True),
			stock.name: (True, False),
		}
		for user, (may_make, _own) in logins.items():
			frappe.set_user(user)
			try:
				self.assertEqual(delivery.may_make_delivery_note(), may_make, user)
				self.assertEqual(self.loaded(1312).may_make_delivery_note, may_make, user)
			finally:
				frappe.set_user("Administrator")
		self.assertTrue(self.loaded(1312).may_make_delivery_note)
		for status, choice in (("On Hold", "Resume"), ("Closed", "Re-open")):
			sales_order.reload()
			sales_order.update_status(status)
			for user, (may_make, own) in logins.items():
				frappe.set_user(user)
				try:
					with self.assertRaises(frappe.ValidationError) as caught:
						delivery.make_delivery_note(f"{self.store}-o-1312")
				finally:
					frappe.set_user("Administrator")
				said = str(caught.exception)
				self.assertIn(f"The Sales Order {sales_order.name} is", said)
				if may_make:
					self.assertIn("press this button again", said, user)
					self.assertNotIn("Stock User", said, user)
				else:
					self.assertNotIn("press", said, user)
					self.assertTrue(said.endswith(ask), said)
				if own:
					self.assertIn(f"open it and choose Status, {choice}", said)
					self.assertNotIn("Your login may not re", said)
				else:
					self.assertIn(
						f"ask someone with the Sales User or Sales Manager role to open it and choose Status, {choice}.",
						said,
					)
			sales_order.reload()
			sales_order.update_status("Draft")
		self.assertFalse(frappe.db.exists("Delivery Note Item", {"against_sales_order": sales_order.name}))

	def test_only_a_sales_manager_or_system_manager_and_erpnexts_own_permissions(self):
		self.submitted(1305)
		clerk = make_user("delivery.clerk@example.com", "Sales User")
		frappe.set_user(clerk.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				delivery.make_delivery_note(f"{self.store}-o-1305")
		finally:
			frappe.set_user("Administrator")
		# A Sales Manager who may not make Delivery Notes in ERPNext is told so, and none is made.
		manager = make_user("delivery.manager@example.com", "Sales Manager")
		frappe.set_user(manager.name)
		frappe.flags.error_message = None
		try:
			with self.assertRaisesRegex(frappe.PermissionError, "may not make Delivery Notes"):
				delivery.make_delivery_note(f"{self.store}-o-1305")
			# One message only, and no ERPNext "No permission" of its own: that one ran into the app's
			# sentence and sent the page back to the desk's home (check of 30 Nov 2026, wording 3).
			self.assertFalse(frappe.flags.error_message)
			self.assertEqual(len(frappe.local.message_log), 1)
			self.assertIn("Ask for the Sales User or Stock User role", str(frappe.local.message_log[0]))
		finally:
			frappe.flags.error_message = None
			frappe.set_user("Administrator")
		self.assertFalse(
			frappe.db.exists("Delivery Note Item", {"against_sales_order": self.kept(1305).sales_order})
		)

	def test_the_store_order_page_is_told_whether_its_sales_order_is_submitted(self):
		"""So that it no longer calls a submitted Sales Order a draft (check of 30 Nov 2026, wording 10)."""
		self.read(self.rope_order(1309))
		make_sales_order(f"{self.store}-o-1309")
		kept = self.kept(1309)
		kept.run_method("onload")
		self.assertEqual(kept.get_onload().get("sales_order_docstatus"), 0)
		frappe.get_doc("Sales Order", kept.sales_order).submit()
		kept = self.kept(1309)
		kept.run_method("onload")
		self.assertEqual(kept.get_onload().get("sales_order_docstatus"), 1)

	def test_a_draft_it_made_can_be_deleted_and_made_again(self):
		self.submitted(1307)
		first = delivery.make_delivery_note(f"{self.store}-o-1307")["name"]
		frappe.delete_doc("Delivery Note", first)
		self.assertIsNone(self.kept(1307).delivery_note)
		self.assertFalse(frappe.db.exists("Delivery Note", first))
		again = delivery.make_delivery_note(f"{self.store}-o-1307")
		self.assertTrue(again["made"])
		self.assertEqual(self.kept(1307).delivery_note, again["name"])

	def test_the_store_app_never_submits_the_delivery_note(self):
		self.submitted(1306)
		name = delivery.make_delivery_note(f"{self.store}-o-1306")["name"]
		self.assertEqual(frappe.db.get_value("Delivery Note", name, "docstatus"), 0)
