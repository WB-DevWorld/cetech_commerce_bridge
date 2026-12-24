# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A Medusa store is told when an order ships and when it arrives (medusa/shipping_news.py)."""

import json

import frappe

from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa import shipping_news
from cetech_commerce_bridge.medusa.client import MedusaWriter
from cetech_commerce_bridge.medusa.sender import DELIVER, FULFIL, SHIP
from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests.test_medusa import CONNECTION, ORDER, OrderCase

TRACKING = "https://track.example.com/AWB123"


class ShippingCase(OrderCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("Item", self.drill, "is_stock_item", 0)
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{
				"key_access": "Read and Write",
				"sending_allowed": 1,
				"tell_store_completed": 1,
				"tell_store_shipped": 1,
			},
		)

	def delivered(self):
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

		self.order(paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		medusa_orders.make_sales_order(part.name)
		sales_order = frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, part.name, "sales_order"))
		sales_order.submit()
		note = make_delivery_note(sales_order.name)
		note.insert()
		note.submit()
		return note

	def changes(self, operation):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": operation},
			fields=["name", "status", "payload"],
			order_by="creation asc",
		)

	def shipment(self, note, status="In Progress", number="AWB123", url=TRACKING):
		return frappe._dict(
			name="SHIPMENT-TEST-1",
			docstatus=1,
			awb_number=number,
			tracking_url=url,
			tracking_status=status,
			shipment_delivery_note=[frappe._dict(delivery_note=note)],
		)

	def send_fulfilment(self):
		[change] = self.changes(FULFIL)
		self.assertEqual(process_change(change.name, commit=False), "sent")


class TestShipped(ShippingCase):
	def test_a_submitted_shipment_marks_the_fulfilment_shipped_with_its_tracking(self):
		note = self.delivered()
		self.send_fulfilment()
		shipping_news.on_shipment_submit(self.shipment(note.name))
		[change] = self.changes(SHIP)
		payload = json.loads(change.payload)
		self.assertEqual((payload["delivery_note"], payload["lines"]), (note.name, {"ordli_ONED": 2}))
		self.assertEqual(process_change(change.name, commit=False), "sent")
		method, path, _params, body, _auth = self.medusa.writes()[-1]
		self.assertEqual((method, path), ("POST", "orders/order_ONE/fulfillments/ful_1/shipments"))
		self.assertEqual(body["items"], [{"id": "ordli_ONED", "quantity": 2}])
		self.assertEqual(
			body["labels"], [{"tracking_number": "AWB123", "tracking_url": TRACKING, "label_url": TRACKING}]
		)
		self.assertEqual(body["metadata"], {"erpnext_shipment": "SHIPMENT-TEST-1"})

	def test_without_a_web_address_no_label_goes(self):
		note = self.delivered()
		self.send_fulfilment()
		shipping_news.on_shipment_submit(self.shipment(note.name, url="call the rider"))
		[change] = self.changes(SHIP)
		process_change(change.name, commit=False)
		self.assertNotIn("labels", self.medusa.writes()[-1][3])

	def test_a_second_try_sends_nothing_again(self):
		note = self.delivered()
		self.send_fulfilment()
		shipping_news.on_shipment_submit(self.shipment(note.name))
		[change] = self.changes(SHIP)
		process_change(change.name, commit=False)
		from cetech_commerce_bridge.medusa import sender

		result = sender._shipping_news(MedusaWriter(self.connection), SHIP, json.loads(change.payload))
		self.assertIn("already shows", result.message)
		self.assertEqual(len(self.medusa.writes()), 2)

	def test_before_the_fulfilment_has_gone_it_waits_and_is_tried_again(self):
		note = self.delivered()
		shipping_news.on_shipment_submit(self.shipment(note.name))
		[change] = self.changes(SHIP)
		process_change(change.name, commit=False)
		self.assertEqual(frappe.db.get_value(CHANGE, change.name, "status"), "Will Retry")
		self.assertEqual(self.medusa.writes(), [])

	def test_off_until_the_connection_asks(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_store_shipped", 0)
		note = self.delivered()
		shipping_news.on_shipment_submit(self.shipment(note.name, status="Delivered"))
		self.assertEqual((self.changes(SHIP), self.changes(DELIVER)), ([], []))

	def test_nothing_without_the_fulfilment_switch(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_store_completed", 0)
		note = self.delivered()
		shipping_news.on_shipment_submit(self.shipment(note.name))
		self.assertEqual(self.changes(SHIP), [])


class TestDelivered(ShippingCase):
	def test_tracking_status_delivered_marks_it_delivered(self):
		note = self.delivered()
		self.send_fulfilment()
		shipping_news.on_shipment_update(self.shipment(note.name, status="In Progress"))
		self.assertEqual(self.changes(DELIVER), [])
		shipping_news.on_shipment_update(self.shipment(note.name, status="Delivered"))
		[change] = self.changes(DELIVER)
		self.assertEqual(process_change(change.name, commit=False), "sent")
		method, path, _params, _body, _auth = self.medusa.writes()[-1]
		self.assertEqual((method, path), ("POST", "orders/order_ONE/fulfillments/ful_1/mark-as-delivered"))
		self.assertTrue(self.medusa.orders[0]["fulfillments"][0]["delivered_at"])

	def test_a_visited_trip_stop_marks_it_delivered_once(self):
		note = self.delivered()
		self.send_fulfilment()
		trip = frappe._dict(
			name="TRIP-1",
			docstatus=1,
			delivery_stops=[frappe._dict(delivery_note=note.name, visited=0)],
		)
		shipping_news.on_delivery_trip_update(trip)
		self.assertEqual(self.changes(DELIVER), [])
		trip.delivery_stops[0].visited = 1
		shipping_news.on_delivery_trip_update(trip)
		shipping_news.on_delivery_trip_update(trip)
		[change] = self.changes(DELIVER)
		self.assertEqual(process_change(change.name, commit=False), "sent")

	def test_a_fault_never_stops_the_shipment(self):
		shipping_news.on_shipment_submit(self.shipment("NO-SUCH-NOTE"))
		self.assertEqual(self.changes(SHIP), [])


class TestTheRecords(ShippingCase):
	def test_what_the_records_say(self):
		shipment = frappe._dict(
			shipment_delivery_note=[
				frappe._dict(delivery_note="DN-1"),
				frappe._dict(delivery_note="DN-1"),
				{},
			]
		)
		self.assertEqual(shipping_news.delivery_notes_of(shipment), ["DN-1"])
		self.assertEqual(shipping_news.shipment_labels(frappe._dict(awb_number="A", tracking_url="")), [])
		self.assertEqual(
			shipping_news.shipment_labels(frappe._dict(awb_number="A", tracking_url="https://x.example/1")),
			[{"tracking_number": "A", "tracking_url": "https://x.example/1"}],
		)
		trip = frappe._dict(
			delivery_stops=[
				frappe._dict(delivery_note="DN-1", visited=1),
				frappe._dict(delivery_note="DN-2", visited=0),
				frappe._dict(delivery_note="", visited=1),
			]
		)
		self.assertEqual(shipping_news.visited_notes(trip), ["DN-1"])


class TestDeliveryCostCentre(OrderCase):
	"""The delivery charge may go to a cost centre of its own, chosen on the connection (empty: as before)."""

	def draft(self):
		self.order(paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		medusa_orders.make_sales_order(part.name)
		order = frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, part.name, "sales_order"))
		return {row.account_head: row.cost_center for row in order.taxes}

	def centre(self, name, company=None):
		from cetech_commerce_bridge.tests import erp

		company = company or erp.COMPANY
		abbr = frappe.get_cached_value("Company", company, "abbr")
		full = f"{name} - {abbr}"
		if not frappe.db.exists("Cost Center", full):
			root = frappe.db.get_value(
				"Cost Center", {"company": company, "is_group": 1}, "name", order_by="lft asc"
			)
			frappe.get_doc(
				{
					"doctype": "Cost Center",
					"cost_center_name": name,
					"company": company,
					"parent_cost_center": root,
				}
			).insert(ignore_permissions=True)
		return full

	def test_empty_books_delivery_as_before(self):
		from cetech_commerce_bridge.tests import erp

		rows = self.draft()
		self.assertEqual(rows[self.delivery], f"Main - {erp.ABBR}")

	def test_a_chosen_cost_centre_of_the_company_takes_the_delivery_charge_only(self):
		from cetech_commerce_bridge.tests import erp

		centre = self.centre("Fulfilment and delivery")
		frappe.db.set_value(CONNECTION, self.connection, "delivery_cost_center", centre)
		rows = self.draft()
		self.assertEqual((rows[self.delivery], rows[self.tax]), (centre, f"Main - {erp.ABBR}"))

	def test_another_company_s_cost_centre_is_not_used(self):
		from cetech_commerce_bridge.tests import erp
		from cetech_commerce_bridge.tests.test_medusa import SECOND

		frappe.db.set_value(
			CONNECTION, self.connection, "delivery_cost_center", self.centre("Delivery elsewhere", SECOND)
		)
		self.assertEqual(self.draft()[self.delivery], f"Main - {erp.ABBR}")
