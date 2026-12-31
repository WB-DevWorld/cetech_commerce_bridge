# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A delivery address that changes at the shop after the Sales Order was made (address_changes.py)."""

import json

import frappe

from cetech_commerce_bridge import address_changes
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.tests.test_collection import LOCAL_PICKUP
from cetech_commerce_bridge.tests.test_dispatch import DispatchCase, desk, manager, phone
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase, submit
from cetech_commerce_bridge.tests.test_medusa import OrderCase

BY_CAR = [{"method_id": "flat_rate", "method_title": "By car", "total": "0.00"}]
OLD = {
	"first_name": "Ama",
	"last_name": "Example",
	"address_1": "12 Old Road",
	"city": "Accra",
	"state": "AA",
	"country": "GH",
	"phone": "0200000001",
}
NEW = {**OLD, "first_name": "Efua", "address_1": "5 New Close", "city": "Adenta", "phone": "0200000131"}


class TestAtTheForms(GuidedCase):
	def ordered(self, number, shipping=None, **more):
		return self.kept_order(
			number, **{"shipping_lines": BY_CAR, "shipping": dict(shipping or OLD), **more}
		)

	def read(self, *records):
		self.records = {**getattr(self, "records", {}), **{str(record["id"]): record for record in records}}
		return super().read(*records)

	def again(self, number, shipping, **more):
		"""The next reading, after somebody at the shop changed the address on the order."""
		return self.read({**self.records[str(number)], "shipping": dict(shipping), **more})

	def draft_note(self, sales_order, user=None):
		# Whether a storekeeper may read a customer's address is the owner's setting (test_guided_addresses).
		return super().draft_note(sales_order, user or frappe._dict(name="Administrator"))

	def where(self, doctype, name):
		"""``(street, phone)`` of the address that ERPNext sends the goods of this document to."""
		address, text = frappe.db.get_value(doctype, name, ["shipping_address_name", "shipping_address"])
		street, number = frappe.db.get_value("Address", address, ["address_line1", "phone"])
		self.assertIn(street, text, "the text on the form is that of its address")
		return street, number

	def told(self, sales_order):
		return frappe.get_all(
			"Comment",
			filters={"reference_name": sales_order, "subject": ("like", f"{address_changes.MARK}%")},
			pluck="content",
		)

	def test_it_reaches_the_sales_order_and_the_draft_delivery_note_and_both_say_so(self):
		sales_order = self.ordered(9801)
		sales_order.submit()
		note = self.draft_note(sales_order)
		self.assertEqual(self.where("Delivery Note", note.name), ("12 Old Road", "0200000001"))
		self.again(9801, NEW)
		for doctype, name in (("Sales Order", sales_order.name), ("Delivery Note", note.name)):
			self.assertEqual(self.where(doctype, name), ("5 New Close", "0200000131"))
			said = self.on_form(self.keeper, doctype, name)["where_to"]["changed"]
			self.assertIn("Before: 12 Old Road, Accra, Greater Accra · Ama Example · 0200000001.", said)
			self.assertIn("Print it again.", said)
			self.assertNotIn("another region", said)
		self.assertIn("The delivery address changed at the shop", self.path(9801)["did"][-1])
		[comment] = self.told(sales_order.name)
		self.assertIn(note.name, comment)
		# The note goes out as it stands, and reading the order again adds nothing.
		submit("Delivery Note", note.name)
		self.again(9801, NEW, customer_note="Ring twice.")
		self.assertEqual(len(self.told(sales_order.name)), 1)
		# They have gone to the new address: nobody is asked to print the paper for the parcel again.
		self.assertIsNone(self.on_form(self.keeper, "Delivery Note", note.name)["where_to"]["changed"])

	def test_a_new_number_or_another_region_is_a_change_and_another_way_of_writing_is_not(self):
		sales_order = self.ordered(9802)
		self.again(9802, {**OLD, "address_1": " 12 Old Road "})
		self.assertFalse(self.told(sales_order.name))
		self.again(9802, {**OLD, "phone": "0200000132"})
		self.assertEqual(self.where("Sales Order", sales_order.name), ("12 Old Road", "0200000132"))
		self.again(9802, {**OLD, "city": "Kumasi", "state": "AH"})
		sales_order.reload()
		sales_order.submit()
		said = self.on_form(self.keeper, "Sales Order", sales_order.name)["where_to"]["changed"]
		self.assertIn("It is in another region: Ashanti, not Greater Accra.", said)

	def region(self, sales_order):
		address = frappe.db.get_value("Sales Order", sales_order.name, "shipping_address_name")
		return address, frappe.db.get_value("Address", address, "state")

	def test_the_same_street_and_town_in_another_region_is_another_address(self):
		"""The customer chose the wrong region the first time and the right one later: the papers must not go
		on with the first."""
		first = self.ordered(9806, shipping={**OLD, "city": "Kumasi"})
		wrong, region = self.region(first)
		self.assertEqual(region, "Greater Accra")
		right = {**OLD, "city": "Kumasi", "state": "AH"}
		# On the next order.
		address, region = self.region(self.ordered(9807, shipping=right))
		self.assertNotEqual(address, wrong)
		self.assertEqual(region, "Ashanti")
		# And on the first one, corrected at the shop: nothing but the region is new.
		self.again(9806, right)
		self.assertEqual(self.region(first), (address, "Ashanti"))
		self.assertEqual(len(self.told(first.name)), 1)

	def test_an_address_that_has_the_code_of_its_region_is_used_again(self):
		"""Until 28 Dec 2026 the shop's code of the region stood on ERPNext's Address."""
		address, _region = self.region(self.ordered(9808))
		for written in ("AA", "GH-AA"):
			frappe.db.set_value("Address", address, "state", written)
			self.assertEqual(self.region(self.ordered(9809 if written == "AA" else 9810))[0], address)

	def test_an_address_that_a_person_put_there_stays(self):
		sales_order = self.ordered(9803)
		by_hand = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "By hand",
				"address_type": "Shipping",
				"address_line1": "3 Phone Street",
				"city": "Tema",
				"country": "Ghana",
				"links": [{"link_doctype": "Customer", "link_name": sales_order.customer}],
			}
		).insert(ignore_permissions=True)
		sales_order.shipping_address_name = by_hand.name
		sales_order.save()
		sales_order.submit()
		self.again(9803, NEW)
		self.assertEqual(
			frappe.db.get_value("Sales Order", sales_order.name, "shipping_address_name"), by_hand.name
		)
		said = self.on_form(self.keeper, "Sales Order", sales_order.name)["where_to"]["changed"]
		self.assertIn("did not come from the shop's order: 3 Phone Street, Tema", said)
		self.assertIn("Ask the customer which is right", said)

	def test_goods_that_left_keep_the_address_they_left_for(self):
		sales_order = self.ordered(9804)
		sales_order.submit()
		note = self.draft_note(sales_order)
		submit("Delivery Note", note.name)
		self.again(9804, NEW)
		self.assertEqual(self.where("Delivery Note", note.name)[0], "12 Old Road")
		self.assertEqual(self.where("Sales Order", sales_order.name)[0], "5 New Close")
		said = self.on_form(self.keeper, "Delivery Note", note.name)["where_to"]["changed"]
		self.assertIn(f"after {note.name} had left for 12 Old Road", said)

	def test_an_order_that_the_customer_collects_has_no_way_to_change(self):
		sales_order = self.ordered(9805, shipping_lines=LOCAL_PICKUP)
		self.again(9805, NEW)
		self.assertFalse(self.told(sales_order.name))

	def test_what_goes_wrong_here_stops_no_reading(self):
		sales_order = self.ordered(9806)
		with self.patched_to_fail():
			self.again(9806, NEW)
		self.assertIn("5 New Close", self.kept(9806).store_record)
		self.assertEqual(self.where("Sales Order", sales_order.name)[0], "12 Old Road")

	def patched_to_fail(self):
		from unittest.mock import patch

		return patch.object(address_changes, "_put", side_effect=frappe.ValidationError("no"))


class TestWithRidersAndCouriers(DispatchCase):
	def of_a_shop(self, sales_order):
		"""The store order behind a Sales Order, whose address came from the shop."""
		doc = frappe.get_doc(
			{
				"doctype": "Bridge Store Order",
				"external_instance": "none",
				"order_number": sales_order.name[-5:],
				"sales_order": sales_order.name,
				"customer_name": "Ama Example",
				"store_record": json.dumps({"shipping": OLD}),
			}
		)
		doc.name = f"address-o-{sales_order.name}"
		doc.flags.name_set = True
		doc.db_insert()
		old = address_changes.order_addresses.keep(sales_order.customer, OLD, "Shipping", doc)
		for doctype, name in (
			("Sales Order", sales_order.name),
			(
				"Delivery Note",
				frappe.db.get_value(
					"Delivery Note Item", {"against_sales_order": sales_order.name}, "parent"
				),
			),
		):
			address_changes._put(doctype, name, old)
		return doc

	def changes(self, store_order):
		was = address_changes.as_it_was(store_order)
		store_order.db_set("store_record", json.dumps({"shipping": NEW}))
		address_changes.follow(store_order, was)

	def test_a_parcel_that_waits_and_one_that_a_rider_has_go_to_the_new_address(self):
		(waits, waiting), (goes, going) = self.packed(), self.packed()
		waits, goes = self.of_a_shop(waits), self.of_a_shop(goes)
		_trip, secret = self.on_a_run([going])
		self.assertIn("12 Old Road", phone.view(secret)["drops"][0]["address"])
		self.changes(waits)
		self.changes(goes)
		where = self.on_the_board(waiting)["where"]
		self.assertIn("5 New Close", where)
		self.assertTrue(where.startswith("For Efua Example: "), "the name to ask for at the door")
		[drop] = phone.view(secret)["drops"]
		self.assertIn("5 New Close", drop["address"])
		self.assertEqual(
			(drop["phone"], drop["new_address"], drop["for_whom"]), ("0200000131", True, "Efua Example")
		)
		[drop] = desk.run(_trip)["drops"]
		self.assertIn("ring them", drop["words"])
		# Who takes it later reads the right one from the start, and nothing about a change.
		_trip, secret = self.on_a_run([waiting])
		[drop] = phone.view(secret)["drops"]
		self.assertIn("5 New Close", drop["address"])
		self.assertFalse(drop["new_address"])

	def test_a_courier_who_has_not_come_yet_is_sent_to_the_new_address(self):
		self.configure(couriers="Yango", pickup_address=self.shop_address())
		order, note = self.packed()
		store_order = self.of_a_shop(order)
		made = manager.send_by_courier(
			[note.name], "Yango", frappe.as_json({note.name: {"weight": 2, "count": 1}})
		)
		shipment = made["shipments"][note.name]
		self.changes(store_order)
		self.assertIn("5 New Close", frappe.db.get_value("Shipment", shipment, "delivery_address"))
		self.assertIn("5 New Close", frappe.db.get_value("Delivery Note", note.name, "shipping_address"))


class TestAtMedusa(OrderCase):
	def test_a_medusa_order_does_the_same(self):
		record = self.order(paint=False)
		there = {"address_1": "12 Old Road", "city": "Accra", "country_code": "gh", "phone": "0200000001"}
		record["shipping_address"] = {**(record.get("shipping_address") or {}), **there}
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts("order_ONE")
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
		[part] = self.parts("order_ONE")
		record["shipping_address"] = {**record["shipping_address"], "address_1": "5 New Close"}
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertIn("5 New Close", frappe.db.get_value("Sales Order", part.sales_order, "shipping_address"))
