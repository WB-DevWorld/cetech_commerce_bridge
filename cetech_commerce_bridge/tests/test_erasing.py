# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Erasing one customer's details from the store app, because the customer asked (erasing.py).

No store is reached: the orders are made up.
"""

import json
from contextlib import contextmanager

import frappe

import cetech_commerce_bridge.hooks as hooks
from cetech_commerce_bridge import erasing
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.receiving import HANDLED, HANDLING, MESSAGE, inbox
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.tests.test_medusa import OrderCase as MedusaOrderCase
from cetech_commerce_bridge.tests.test_orders import OrdersCase, order
from cetech_commerce_bridge.woocommerce.order_messages import order_changed
from cetech_commerce_bridge.woocommerce.orders import (
	DEALT_WITH,
	MADE,
	NEEDS_A_PERSON,
	ORDER,
	STORE_CUSTOMER,
	deal_with,
	make_sales_order,
)

EMAIL = "kwaku_b@example.com"
# What may be left nowhere in the store app's own records.
TRACES = ("kwaku", "boafo", "0244123456", "244 123 456", "ring road", "leave it at the gate")


def person_order(number, **extra):
	block = {
		"first_name": "Kwaku",
		"last_name": "Boafo",
		"email": EMAIL,
		"phone": "0244123456",
		"address_1": "5 Ring Road",
		"city": "Accra",
		"country": "GH",
		"company": "",
	}
	record = order(number, customer_id=77, customer_note="Leave it at the gate", **extra)
	record.update(
		billing=block,
		shipping={**block, "email": None},
		shipping_lines=[{"method_title": "Rider", "total": "0.00", "meta_data": [{"value": "Kwaku"}]}],
		meta_data=[{"key": "_street", "value": "5 Ring Road"}],
	)
	record["line_items"][0]["meta_data"] = [{"key": "_recipient", "value": "Kwaku Boafo, 0244123456"}]
	return record


class ErasingCase:
	"""What both kinds of store share. Not a test case by itself."""

	def person(self, email, *roles):
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": roles[0],
					"send_welcome_email": 0,
					"user_type": "System User",
					"roles": [{"doctype": "Has Role", "role": role} for role in roles],
				}
			).insert(ignore_permissions=True)
		return email

	@contextmanager
	def acting(self, user):
		before = frappe.session.user
		frappe.set_user(user)
		try:
			yield
		finally:
			frappe.set_user(before)

	def erase(self, doctype, name):
		seen = erasing.look(doctype, name)["seen"]
		return erasing.erase(doctype, name, seen, erasing.WORD)

	def everything_kept(self):
		"""Every text the store app holds in the records an erasure looks at."""
		text = []
		for doctype in (*erasing.STARTS, erasing.TRADE_CUSTOMER, MESSAGE, HANDLING, erasing.LOG):
			text += frappe.get_all(doctype, fields=["*"], limit=0)
			text += frappe.get_all("Version", filters={"ref_doctype": doctype}, fields=["data"], limit=0)
			text += frappe.get_all(
				"Comment", filters={"reference_doctype": doctype}, fields=["content"], limit=0
			)
		return json.dumps(text, default=str).lower()


class TestErasing(ErasingCase, OrdersCase):
	def setUp(self):
		super().setUp()
		self.system = self.person("erase.system@example.com", "System Manager")

	def name(self, number):
		return f"{self.store}-o-{number}"

	def message(self, record, status=HANDLED):
		kept = inbox.record_message(
			external_instance=self.store,
			topic="order.created",
			payload=record,
			event_id=f"e{record['id']}",
			business_key=f"order:{record['id']}",
		)
		frappe.db.set_value(MESSAGE, kept["name"], {"status": status, "result_note": "Kept for Kwaku Boafo"})
		return kept["name"]

	def made(self, number, **extra):
		self.read(person_order(number, **extra))
		self.assertEqual(make_sales_order(self.name(number)), MADE)
		return self.name(number)

	def test_the_details_go_and_what_the_books_need_stays(self):
		first, second = self.made(5101), self.made(5102)
		self.read(order(5103))
		message = self.message(person_order(5101))
		frappe.get_doc(
			{
				"doctype": HANDLING,
				"incoming_message": message,
				"attempt_number": 1,
				"outcome": "Failed",
				"error_message": f"No such customer: {EMAIL}",
			}
		).db_insert()
		change = enqueue_change(
			external_instance=self.store,
			operation="order.status.save",
			business_key="order-status:5101",
			payload={"path": "orders/5101", "status": "completed", "store_order": first},
			revision=1,
		)["name"]
		frappe.db.set_value("Bridge Outgoing Change", change, "last_error", f"Not sent to {EMAIL}")
		frappe.db.set_value(
			ORDER, first, {"payment_check_note": "Called Kwaku on +233 244 123 456, payment T5101 is right"}
		)
		doc = frappe.get_doc(ORDER, first)
		doc.add_comment("Comment", "Mr Boafo will collect it")
		doc.flags.from_orders = True
		doc.customer_name = "Kwaku Boafo-Mensah"
		doc.save(ignore_permissions=True, ignore_version=False)
		before = {row: frappe.db.get_value(ORDER, row, "*", as_dict=True) for row in (first, second)}
		sales_order = frappe.get_doc("Sales Order", before[first].sales_order).as_dict()
		other = frappe.db.get_value(ORDER, self.name(5103), "*", as_dict=True)

		with self.acting(self.system):
			shown = erasing.look(ORDER, first)
			self.assertEqual([row["number"] for row in shown["orders"]], ["5101", "5102"])
			self.assertEqual(shown["blocked"], [])
			self.assertEqual(frappe.db.get_value(ORDER, first, "customer_email"), EMAIL)
			done = erasing.erase(ORDER, first, shown["seen"], "ERASE")

		kept = self.everything_kept()
		customer = str(before[first].customer).lower()
		for trace in (*TRACES, EMAIL):
			# The name of ERPNext's own Customer stays as the link to it: a person renames it there.
			self.assertNotIn(trace, kept.replace(customer, ""), trace)
		self.assertNotIn(EMAIL, frappe.db.get_value("Bridge Outgoing Change", change, "last_error"))
		for row in (first, second):
			after = frappe.db.get_value(ORDER, row, "*", as_dict=True)
			for field in (
				"order_number",
				"total",
				"currency",
				"date_paid",
				"transaction_id",
				"payment_method_title",
				"sales_order",
				"customer",
				"intake_state",
				"delivery_method",
			):
				self.assertEqual(after[field], before[row][field], field)
			self.assertEqual(after.details_erased_by, self.system)
			record = json.loads(after.store_record)
			self.assertEqual((record["total"], record["line_items"][0]["sku"]), ("250.00", "ORD-DRILL"))
		self.assertIn("payment T5101 is right", frappe.db.get_value(ORDER, first, "payment_check_note"))
		# Another customer, and ERPNext's own records, are as they were.
		self.assertEqual(frappe.db.get_value(ORDER, self.name(5103), "*", as_dict=True), other)
		self.assertEqual(frappe.get_doc("Sales Order", before[first].sales_order).as_dict(), sales_order)
		left = {row["doctype"]: row for row in done["erpnext"]}
		self.assertIn(before[first].customer, left["Customer"]["names"])
		self.assertEqual(left["Sales Order"]["total"], 2)
		self.assertIn("Contact", left)
		self.assertIn("Address", left)
		log = frappe.get_doc(erasing.LOG, done["log"])
		self.assertEqual((log.erased_by, log.store_orders, log.incoming_messages), (self.system, 2, 1))
		self.assertIn("Sales Orders: 2", log.left_in_erpnext)

	def test_a_mistyped_email_address_and_a_second_phone_number_go_too(self):
		record = person_order(9050, status="completed")
		record["billing"].update(email="kwaku.@example.com", phone="0244123456/0200111222")
		self.read(record)
		doc = frappe.get_doc(ORDER, self.name(9050))
		self.assertFalse(doc.customer_email)
		doc.add_comment("Comment", "Typed as kwaku.@example.com. Rang 0200 111 222, then 0244 123 456.")
		doc.db_set("intake_state", DEALT_WITH)
		with self.acting(self.system):
			self.erase(ORDER, doc.name)
		kept = self.everything_kept()
		for trace in ("kwaku", "0244123456", "244 123 456", "0200111222", "200 111 222"):
			self.assertNotIn(trace, kept)

	def test_reading_the_order_again_does_not_bring_them_back(self):
		name = self.made(5111)
		self.erase(ORDER, name)
		changed = person_order(5111, status="completed", date_modified_gmt="2026-11-22T08:00:00")
		self.read(changed)
		self.assertEqual(frappe.db.get_value(ORDER, name, "store_status"), "completed")
		message = self.message({**changed, "id": 5111}, status="Received")
		order_changed({"name": message, "store": self.store, "topic": "order.updated", "payload": changed})
		frappe.db.set_value(MESSAGE, message, "result_note", None)
		row = frappe.db.get_value(ORDER, name, ["customer_name", "customer_note", "title"], as_dict=True)
		self.assertFalse(row.customer_name or row.customer_note)
		self.assertEqual(row.title, "Order 5111: details erased")
		kept = self.everything_kept().replace(str(frappe.db.get_value(ORDER, name, "customer")).lower(), "")
		for trace in (*TRACES, EMAIL):
			self.assertNotIn(trace, kept, trace)

	def test_no_sales_order_is_made_from_an_order_whose_details_are_erased(self):
		self.read(person_order(5121, status="pending"))
		name = self.name(5121)
		self.erase(ORDER, name)
		self.read(person_order(5121, status="processing"))
		make_sales_order(name)
		row = self.state(5121)
		self.assertEqual((row.intake_state, row.sales_order), (NEEDS_A_PERSON, None))
		self.assertIn("asked for their details to be erased", row.problem)

	def test_an_order_still_in_hand_is_finished_first(self):
		self.read(person_order(5131))
		name = self.name(5131)
		shown = erasing.look(ORDER, name)
		self.assertIn("5131", shown["blocked"][0])
		with self.assertRaises(frappe.ValidationError):
			erasing.erase(ORDER, name, shown["seen"], "ERASE")
		self.assertEqual(frappe.db.get_value(ORDER, name, "customer_email"), EMAIL)
		frappe.db.set_value(ORDER, name, "intake_state", NEEDS_A_PERSON)
		deal_with(name, "Sold at the counter")
		self.assertEqual(frappe.db.get_value(ORDER, name, "intake_state"), DEALT_WITH)
		self.message(person_order(5131), status="Received")
		self.assertIn("incoming message", erasing.look(ORDER, name)["blocked"][0])

	def test_an_order_the_shop_holds_for_its_money_is_not_in_hand(self):
		# On hold with no day paid: nobody has seen the money, and no Sales Order is to be made yet.
		self.read(person_order(5136, status="on-hold", date_paid_gmt=None, transaction_id=""))
		name = self.name(5136)
		make_sales_order(name)
		self.assertIsNone(frappe.db.get_value(ORDER, name, "sales_order"))
		self.assertFalse(erasing.look(ORDER, name)["blocked"])
		# The same order with its day paid is one to finish first.
		self.read(person_order(5136, status="on-hold"))
		self.assertIn("5136", erasing.look(ORDER, name)["blocked"][0])

	def test_the_word_is_typed_and_the_list_is_the_one_that_was_shown(self):
		name = self.made(5141)
		logged = frappe.db.count(erasing.LOG)
		seen = erasing.look(ORDER, name)["seen"]
		for typed in ("", "erase", "yes"):
			with self.assertRaises(frappe.ValidationError):
				erasing.erase(ORDER, name, seen, typed)
		self.made(5142)
		with self.assertRaises(frappe.ValidationError):
			erasing.erase(ORDER, name, seen, "ERASE")
		self.assertEqual(frappe.db.get_value(ORDER, name, "customer_email"), EMAIL)
		self.assertEqual(frappe.db.count(erasing.LOG), logged)

	def test_only_a_system_manager_may_look_or_erase(self):
		name = self.made(5151)
		for email, roles in (
			("erase.sales@example.com", ("Sales Manager", "Sales User")),
			("erase.pim@example.com", ("PIM Manager",)),
		):
			with self.acting(self.person(email, *roles)):
				with self.assertRaises(frappe.PermissionError):
					erasing.look(ORDER, name)
				with self.assertRaises(frappe.PermissionError):
					erasing.erase(ORDER, name, "", "ERASE")

	def test_a_shared_phone_number_is_named_and_not_erased(self):
		name = self.made(5161)
		household = person_order(5162, status="cancelled")
		household["customer_id"] = 78
		household["billing"] = {
			**household["billing"],
			"first_name": "Esi",
			"email": "esi@example.com",
			"phone": "+233 24 412 3456",
		}
		self.read(household)
		shown = erasing.look(ORDER, name)
		self.assertEqual([row["number"] for row in shown["orders"]], ["5161"])
		self.assertEqual([row["number"] for row in shown["maybe"]], ["5162"])
		self.erase(ORDER, name)
		self.assertEqual(frappe.db.get_value(ORDER, self.name(5162), "customer_email"), "esi@example.com")

	def test_a_message_of_an_order_that_was_never_kept_goes_too(self):
		name = self.made(5171)
		mine = self.message(person_order(5172))
		near = self.message(order(5173, email=f"x.{EMAIL}", customer_id=771))
		before = frappe.db.get_value(MESSAGE, near, "payload")
		self.erase(ORDER, name)
		self.assertNotIn(EMAIL, frappe.db.get_value(MESSAGE, mine, "payload"))
		self.assertEqual(json.loads(frappe.db.get_value(MESSAGE, mine, "payload"))["id"], 5172)
		self.assertEqual(frappe.db.get_value(MESSAGE, near, "payload"), before)

	def test_from_a_store_customer(self):
		name = self.made(5181)
		customer = frappe.db.get_value(STORE_CUSTOMER, {"store_customer_id": "77"}, "name")
		linked = frappe.db.get_value(STORE_CUSTOMER, customer, "customer")
		self.erase(STORE_CUSTOMER, customer)
		self.assertFalse(frappe.db.get_value(ORDER, name, "customer_email"))
		# The number stays with its Customer, so that no second Customer is made for it.
		self.assertEqual(frappe.db.get_value(STORE_CUSTOMER, customer, "customer"), linked)

	def test_a_guest_with_no_email_is_one_order(self):
		first, second = person_order(5191), person_order(5192)
		for record in (first, second):
			record["customer_id"] = 0
			record["billing"]["email"] = ""
		self.read(first, second)
		for number in (5191, 5192):
			make_sales_order(self.name(number))
		self.erase(ORDER, self.name(5191))
		self.assertTrue(frappe.db.get_value(ORDER, self.name(5191), "details_erased_on"))
		self.assertEqual(frappe.db.get_value(ORDER, self.name(5192), "customer_name"), "Kwaku Boafo")

	def test_the_record_of_it_cannot_be_written_changed_or_deleted_by_hand(self):
		done = self.erase(ORDER, self.made(5201))
		log = frappe.get_doc(erasing.LOG, done["log"])
		with self.assertRaises(frappe.ValidationError):
			log.save(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			log.delete(ignore_permissions=True)

	def test_no_timer_erases(self):
		self.assertNotIn("erasing", json.dumps(hooks.scheduler_events))


class TestErasingAtMedusa(ErasingCase, MedusaOrderCase):
	def test_a_medusa_order_read_again_stays_as_it_was_left(self):
		record = self.order(payment="captured")
		record.update(
			customer_id="cus_A1",
			customer={"email": "buyer@example.com", "first_name": "Ama"},
			metadata={"note": "Ama is at the gate"},
		)
		record["items"][0]["metadata"] = {"cetech_seller": "cetech", "engraving": "For Ama"}
		medusa_orders.read_orders(self.store.name, commit=False)
		names = [part.name for part in self.parts()]
		for name in names:
			medusa_orders.make_sales_order(name)
		before = self.parts()
		self.assertTrue(all(part.sales_order for part in before))
		self.erase(ORDER, names[0])
		self.assertEqual(self.parts(), before)
		kept = [frappe.db.get_value(ORDER, name, "store_record") for name in names]
		self.assertIn('"cetech_seller": "cetech"', " ".join(kept))
		counts = medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual(counts["unchanged"], 2)
		self.assertEqual([frappe.db.get_value(ORDER, name, "store_record") for name in names], kept)
		for trace in ("ama", "mensah", "buyer@example.com", "0200000000"):
			for row in frappe.get_all(
				ORDER, filters={"name": ("in", names)}, fields=["title", "customer_name", "store_record"]
			):
				self.assertNotIn(trace, json.dumps(row).lower())

	def test_a_trade_request(self):
		request = frappe.get_doc(
			{
				"doctype": erasing.REQUEST,
				"business_name": "Boafo Stores",
				"contact_name": "Kwaku Boafo",
				"phone": "0244123456",
				"email": EMAIL,
				"town": "Accra",
				"tin": "C0001",
				"external_instance": self.store.name,
				"medusa_customer_id": "cus_A1",
				"request_id": "r1",
				"why_check": f"Another request has {EMAIL}",
			}
		).insert(ignore_permissions=True)
		shown = erasing.look(erasing.REQUEST, request.name)
		self.assertEqual(shown["blocked"], [])
		self.erase(erasing.REQUEST, request.name)
		row = frappe.db.get_value(erasing.REQUEST, request.name, "*", as_dict=True)
		self.assertEqual((row.request_id, row.medusa_customer_id), ("r1", "cus_A1"))
		self.assertFalse(row.business_name or row.contact_name or row.phone or row.email or row.tin)
		self.assertEqual(row.why_check, "Another request has (erased)")
