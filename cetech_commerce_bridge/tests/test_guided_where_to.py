# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Whoever packs and sends an order reads where it goes (guided/where_to.py).

No shop is reached: the stand-ins of the order tests answer. Sales Orders and Delivery Notes are ERPNext's own.
"""

import frappe

from cetech_commerce_bridge import ghana_regions, simple
from cetech_commerce_bridge.guided import where_to
from cetech_commerce_bridge.tests.test_collection import LOCAL_PICKUP, as_user
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase, submit

BUS = "To a bus station outside Example City"
NOTE = "Old Market station, please.\nThe blue bus."


class TestWhereAnOrderGoes(GuidedCase):
	def bus_order(self, number, **more):
		more.setdefault("customer_note", NOTE)
		return self.kept_order(
			number,
			shipping_lines=[{"method_id": "flat_rate", "method_title": BUS, "total": "0.00"}],
			**more,
		)

	def row(self, user, key, name):
		groups = as_user(user, simple.home)["groups"]
		rows = next((group["rows"] for group in groups if group["key"] == key), [])
		return next((row for row in rows if row["name"] == name), None)

	def test_the_storekeeper_reads_it_from_the_list_to_after_the_goods_left(self):
		"""The delivery the customer chose and the station they wrote stood in a comment at the foot of the Sales
		Order, and nowhere on the Delivery Note."""
		draft = self.bus_order(9701)
		rows = as_user(self.sales, simple.orders, "submit")["rows"]
		self.assertEqual(next(row["way"] for row in rows if row["number"] == "9701"), BUS)
		draft.submit()
		self.assertIn(BUS, self.row(self.keeper, "pack", draft.name)["line"])
		wanted = {"way": BUS, "phone": "0200000000", "note": " ".join(NOTE.split())}

		def says(found):
			self.assertEqual({key: found["where_to"][key] for key in wanted}, wanted)

		self.assertFalse(as_user(self.keeper, lambda: frappe.has_permission("Bridge Store Order", "read")))
		# This order's address names no place, so ERPNext keeps none, and no phone number with it.
		self.assertFalse(draft.shipping_address_name or draft.customer_address)
		says(self.on_form(self.keeper, "Sales Order", draft.name))
		says(self.on_form(self.keeper, "Delivery Note", None, sales_order=draft.name))
		note = self.draft_note(draft)
		says(self.on_form(self.keeper, "Delivery Note", note.name))
		self.assertIn(BUS, self.row(self.keeper, "hand", note.name)["line"])
		# After the goods left: now the customer is told which bus it is.
		as_user(self.keeper, submit, "Delivery Note", note.name)
		says(self.on_form(self.keeper, "Delivery Note", note.name))

	def test_a_region_of_ghana_is_named_and_not_its_code(self):
		"""A parcel for Kumasi went to "AH", on the page and on ERPNext's own address."""
		street = {
			"first_name": "Ama",
			"address_1": "House 12",
			"city": "Kumasi",
			"state": "AH",
			"country": "GH",
		}
		draft = self.bus_order(9707, shipping=street)
		self.assertEqual(frappe.db.get_value("Address", draft.shipping_address_name, "state"), "Ashanti")
		draft.submit()
		place = self.on_form(self.keeper, "Sales Order", draft.name)["where_to"]["place"]
		self.assertTrue(place.startswith("House 12, Kumasi, Ashanti"), place)
		for address, name in (
			({"country_code": "gh", "province": "gh-tv"}, "Volta"),
			({"country": "GH", "state": "Greater Accra"}, "Greater Accra"),
			({"country": "US", "state": "AA"}, "AA"),
			({}, ""),
		):
			self.assertEqual(ghana_regions.name_of(address), name)

	def test_a_parcel_for_somebody_else_names_them_and_whose_number_it_gives(self):
		"""The form is headed with the name of whoever ordered; the parcel goes to another person."""
		esi = {
			"first_name": "Esi",
			"last_name": "Owusu",
			"address_1": "Adum 7",
			"city": "Kumasi",
			"country": "GH",
		}
		draft = self.bus_order(9708, shipping=esi)
		draft.submit()
		buyer = self.kept(9708).customer_name
		found = self.on_form(self.keeper, "Sales Order", draft.name)["where_to"]
		self.assertEqual(
			(found["who"], found["phone"], found["phone_of"]), ("Esi Owusu", "0200000000", buyer)
		)
		page = as_user(self.sales, simple.order, self.name(9708))["delivery"]
		self.assertEqual((page["who"], page["phone_of"]), ("Esi Owusu", buyer))
		# With a number of her own that one is given, and nobody else is named.
		other = self.bus_order(9709, shipping={**esi, "phone": "0200000077"})
		other.submit()
		found = self.on_form(self.keeper, "Sales Order", other.name)["where_to"]
		self.assertEqual((found["phone"], found["phone_of"]), ("0200000077", None))
		# Whoever orders for themselves is named once, as the one who gets it.
		own = self.bus_order(9710)
		own.submit()
		found = self.on_form(self.keeper, "Sales Order", own.name)["where_to"]
		self.assertEqual((found["who"], found["phone_of"]), (self.kept(9710).customer_name, None))
		self.assertIsNone(as_user(self.sales, simple.order, self.name(9710))["delivery"]["who"])

	def test_the_parcels_paper_is_printed_in_one_press_where_the_site_has_it(self):
		draft = self.bus_order(9711)
		draft.submit()

		def paper(doctype, name):
			return self.on_form(self.keeper, doctype, name)["where_to"]["paper"]

		note = self.draft_note(draft)
		self.assertIsNone(paper("Delivery Note", note.name), "a site without the design offers nothing")
		design = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": where_to.PAPER,
				"doc_type": "Delivery Note",
				"module": "Stock",
				"standard": "No",
				"custom_format": 1,
				"print_format_type": "Jinja",
				"html": "<p>{{ doc.name }}</p>",
			}
		).insert(ignore_permissions=True)
		address = paper("Delivery Note", note.name)
		self.assertIn(f"name={note.name}&format=Parcel+paper", address)
		self.assertEqual(paper("Sales Order", draft.name), address, "the only parcel of this order")
		# It is still to be had after the goods left; switched off, nobody is led to it.
		as_user(self.keeper, submit, "Delivery Note", note.name)
		self.assertEqual(paper("Delivery Note", note.name), address)
		design.db_set("disabled", 1)
		self.assertIsNone(paper("Delivery Note", note.name))

	def test_a_form_about_money_says_nothing_of_it(self):
		self.payments_on()
		draft = self.bus_order(9703)
		draft.submit()
		payment = self.kept(9703).payment_entry
		self.assertTrue(payment)
		self.assertIsNone(self.on_form(self.accounts, "Payment Entry", payment)["where_to"])
		self.assertIsNone(self.path(9703)["where_to"], "the order's own page shows it already")

	def test_an_order_that_is_collected_keeps_its_words_in_the_list(self):
		draft = self.pick_up(9704, shipping_lines=LOCAL_PICKUP)
		self.assertIn("the customer collects it", self.row(self.keeper, "pack", draft.name)["line"])

	def test_goods_that_left_before_erpnext_knew_the_order_are_not_packed_again(self):
		draft = self.bus_order(9705, status="completed")
		draft.submit()
		words = "do not pack them again"
		card = self.on_form(self.keeper, "Sales Order", draft.name)["next"]
		self.assertIn(words, card["tip"])
		self.assertEqual(len(card["buttons"]), 1, "its Delivery Note is made all the same")
		note = self.draft_note(draft)
		self.assertIn(words, self.on_form(self.keeper, "Delivery Note", note.name)["next"]["tip"])
		as_user(self.keeper, submit, "Delivery Note", note.name)
		after = self.on_form(self.keeper, "Delivery Note", note.name)["next"]
		self.assertNotIn(words, after.get("tip") or "")
		# An order that the shop still handles says nothing of the kind.
		other = self.bus_order(9706)
		other.submit()
		self.assertNotIn(words, self.on_form(self.keeper, "Sales Order", other.name)["next"].get("tip") or "")

	def test_a_long_choice_is_cut_in_a_list_only(self):
		long = "Sameday" * 20
		self.assertEqual(len(where_to.for_a_row({"delivery_method": long})), where_to.SHORT)
		self.assertIsNone(where_to.for_a_row({"delivery_method": " "}))
