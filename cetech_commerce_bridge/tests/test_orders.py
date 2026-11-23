# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Orders from the store: read into a holding list, made into draft Sales Orders.

No store is reached and no real order is read: the orders here are made up for the test.
"""

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import (
	make_attribute,
	make_family,
	make_group,
	make_instance,
	make_item,
	make_mapping,
	make_model,
	make_sku,
	make_system,
	make_user,
)

from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.woocommerce.client import Answer
from cetech_commerce_bridge.woocommerce.orders import (
	MADE,
	NEEDS_A_PERSON,
	NOT_FOR_ERPNEXT,
	ORDER,
	WAITING,
	accept_payment,
	make_sales_order,
	make_sales_orders,
	read_orders,
)

CONNECTION = "Bridge Store Connection"


def order(number, status="processing", lines=None, **extra):
	return {
		"id": number,
		"number": str(number),
		"status": status,
		"currency": erp.currency(),
		"date_created_gmt": "2026-11-20T08:00:00",
		"date_paid_gmt": "2026-11-20T08:01:00",
		"total": extra.pop("total", "250.00"),
		"shipping_total": extra.pop("shipping_total", "0.00"),
		"total_tax": extra.pop("total_tax", "0.00"),
		"discount_total": "0.00",
		"payment_method_title": "Paystack",
		"transaction_id": f"T{number}",
		"customer_ip_address": "203.0.113.9",
		"billing": {
			"first_name": "Ama",
			"last_name": "Mensah",
			"email": extra.pop("email", "ama@example.com"),
			"phone": "0200000000",
			"company": "",
		},
		"line_items": lines
		if lines is not None
		else [
			{
				"name": "Drill",
				"product_id": 901,
				"variation_id": 0,
				"quantity": 2,
				"total": "250.00",
				"sku": "ORD-DRILL",
			}
		],
		"_links": {"self": [{"href": "x"}]},
		**extra,
	}


class Shop:
	def __init__(self, orders):
		self.orders = orders
		self.asked = []

	def get(self, path, params=None):
		self.asked.append((path, dict(params or {})))
		return Answer(data=self.orders, total=len(self.orders), pages=1)


class OrdersCase(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		erp.test_company()
		erp.selling_setup()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		system = make_system("orders_shop", "Orders Shop")
		self.store = make_instance(
			"orders_store", "Orders Store", system.name, base_url="https://shop.example.com"
		).name
		self.warehouse = erp.warehouse("Bridge Orders")
		self.connection = (
			frappe.get_doc(
				{
					"doctype": CONNECTION,
					"external_instance": self.store,
					"order_company": erp.COMPANY,
					"order_warehouse": self.warehouse,
					"order_price_list": erp.PRICE_LIST,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		group = make_group("orders_group", "Orders")
		size = make_attribute("orders_size", "Size", group.name, "Text")
		family = make_family("orders_tools", "Order Tools", [{"attribute": size.name}]).name
		model = make_model("orders_drill", "Order Drill", family, no_manufacturer_model=1).name
		self.item = make_item("ORD-DRILL", item_name="Order Drill").name
		make_sku(model, self.item)
		make_mapping(self.store, "PIM Product Model", model, "901", entity_type="product")

	def read(self, *orders):
		return read_orders(self.store, client=Shop(list(orders)), commit=False)

	def state(self, number):
		return frappe.db.get_value(
			ORDER,
			f"{self.store}-o-{number}",
			["intake_state", "problem", "sales_order", "customer"],
			as_dict=True,
		)


class TestReadingOrders(OrdersCase):
	def test_orders_are_kept_as_the_store_has_them_without_what_is_not_needed(self):
		counts = self.read(order(1001), order(1002, status="cancelled"))
		self.assertEqual((counts["read"], counts["new"]), (2, 2))
		kept = frappe.get_doc(ORDER, f"{self.store}-o-1001")
		self.assertEqual((kept.intake_state, kept.store_status, kept.total), (WAITING, "processing", 250))
		self.assertEqual((kept.customer_name, kept.customer_email), ("Ama Mensah", "ama@example.com"))
		self.assertNotIn("customer_ip_address", kept.store_record)
		self.assertNotIn("_links", kept.store_record)
		self.assertEqual(self.state(1002).intake_state, NOT_FOR_ERPNEXT)
		self.assertEqual(
			frappe.db.get_value(CONNECTION, self.connection, "last_orders_note"),
			"2 orders read: 2 new, 0 changed.",
		)

	def test_the_next_reading_asks_only_for_what_changed(self):
		self.read(order(1003))
		shop = Shop([order(1003, status="completed")])
		read_orders(self.store, client=shop, commit=False)
		self.assertIn("modified_after", shop.asked[0][1])
		self.assertEqual(shop.asked[0][1]["dates_are_gmt"], "true")
		self.assertEqual(frappe.db.get_value(ORDER, f"{self.store}-o-1003", "store_status"), "completed")

	def test_an_order_cancelled_after_its_sales_order_was_made_needs_a_person(self):
		self.read(order(1004))
		make_sales_order(f"{self.store}-o-1004")
		self.read(order(1004, status="cancelled"))
		state = self.state(1004)
		self.assertEqual(state.intake_state, NEEDS_A_PERSON)
		self.assertIn("cancelled", state.problem)

	def test_a_store_order_cannot_be_changed_or_deleted_by_hand(self):
		self.read(order(1005))
		doc = frappe.get_doc(ORDER, f"{self.store}-o-1005")
		doc.total = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(ORDER, doc.name, ignore_permissions=True)


class TestDraftSalesOrders(OrdersCase):
	def test_a_paid_order_becomes_a_draft_sales_order_at_the_stores_prices(self):
		self.read(order(2001))
		self.assertEqual(make_sales_order(f"{self.store}-o-2001"), MADE)
		state = self.state(2001)
		sales_order = frappe.get_doc("Sales Order", state.sales_order)
		self.assertEqual(sales_order.docstatus, 0)
		self.assertEqual(sales_order.company, erp.COMPANY)
		self.assertEqual(
			[(row.item_code, row.qty, row.rate) for row in sales_order.items], [(self.item, 2, 125)]
		)
		self.assertEqual(sales_order.grand_total, 250)
		self.assertIn("2001", sales_order.po_no)
		contact = frappe.db.get_value("Contact Email", {"email_id": "ama@example.com"}, "parent")
		self.assertTrue(contact)
		# Made once only, and the same customer for the next order with the same email.
		self.assertEqual(make_sales_order(f"{self.store}-o-2001"), "skipped")
		self.read(order(2002))
		make_sales_order(f"{self.store}-o-2002")
		self.assertEqual(self.state(2002).customer, state.customer)

	def test_delivery_and_tax_go_to_the_chosen_accounts(self):
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{
				"delivery_account": erp.account("Bridge Delivery", "Chargeable"),
				"tax_account": erp.account("Bridge VAT", "Tax"),
			},
		)
		self.read(order(2003, total="280.00", shipping_total="20.00", total_tax="10.00"))
		self.assertEqual(make_sales_order(f"{self.store}-o-2003"), MADE)
		sales_order = frappe.get_doc("Sales Order", self.state(2003).sales_order)
		self.assertEqual(sorted(row.tax_amount for row in sales_order.taxes), [10, 20])
		self.assertEqual(sales_order.grand_total, 280)

	def test_delivery_with_no_account_chosen_waits_for_a_person(self):
		self.read(order(2004, total="270.00", shipping_total="20.00"))
		self.assertEqual(make_sales_order(f"{self.store}-o-2004"), NEEDS_A_PERSON)
		self.assertIn("Delivery", self.state(2004).problem)
		self.assertIsNone(self.state(2004).sales_order)

	def test_a_line_with_no_erpnext_item_waits_for_a_person(self):
		lines = [
			{
				"name": "Mystery",
				"product_id": 999,
				"variation_id": 0,
				"quantity": 1,
				"total": "250.00",
				"sku": "NOPE",
			}
		]
		self.read(order(2005, lines=lines))
		self.assertEqual(make_sales_order(f"{self.store}-o-2005"), NEEDS_A_PERSON)
		self.assertIn("Mystery", self.state(2005).problem)

	def test_a_total_that_comes_out_different_is_never_changed_but_flagged(self):
		self.read(order(2006, total="999.00"))
		self.assertEqual(make_sales_order(f"{self.store}-o-2006"), NEEDS_A_PERSON)
		state = self.state(2006)
		self.assertTrue(state.sales_order)
		self.assertIn("999", state.problem)
		self.assertEqual(frappe.db.get_value(ORDER, f"{self.store}-o-2006", "total"), 999)

	def test_an_order_not_paid_yet_waits(self):
		self.read(order(2007, status="pending"))
		self.assertEqual(make_sales_orders(store=self.store)[WAITING], 1)
		self.assertIn("not been paid", self.state(2007).problem)

	def test_only_a_sales_manager_may_make_them(self):
		self.read(order(2008))
		user = make_user("orders.editor@example.com", "PIM Manager")
		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			make_sales_orders(store=self.store)


class TestPayments(OrdersCase):
	def test_a_payment_reference_on_two_orders_waits_for_a_person_until_checked(self):
		self.read(order(3001))
		self.assertEqual(make_sales_order(f"{self.store}-o-3001"), MADE)
		self.read(order(3002, transaction_id="T3001"))
		self.assertEqual(make_sales_order(f"{self.store}-o-3002"), NEEDS_A_PERSON)
		state = self.state(3002)
		self.assertIn("T3001", state.problem)
		self.assertIsNone(state.sales_order)
		self.assertEqual(frappe.db.get_value(ORDER, f"{self.store}-o-3002", "payment_problem"), 1)
		with self.assertRaises(frappe.ValidationError):
			accept_payment(f"{self.store}-o-3002", "  ")
		self.assertEqual(accept_payment(f"{self.store}-o-3002", "Two payments in Paystack"), WAITING)
		self.assertEqual(make_sales_order(f"{self.store}-o-3002"), MADE)
		kept = frappe.get_doc(ORDER, f"{self.store}-o-3002")
		self.assertEqual(
			(kept.payment_check_note, kept.payment_checked_by), ("Two payments in Paystack", "Administrator")
		)

	def test_paystack_with_no_reference_waits_but_cash_on_delivery_does_not(self):
		self.read(
			order(3003, transaction_id=""),
			order(3004, transaction_id="", payment_method="cod", payment_method_title="Cash on delivery"),
		)
		self.assertEqual(make_sales_order(f"{self.store}-o-3003"), NEEDS_A_PERSON)
		self.assertIn("no payment reference", self.state(3003).problem)
		self.assertEqual(make_sales_order(f"{self.store}-o-3004"), MADE)

	def test_a_refund_before_the_draft_waits_for_a_person(self):
		self.read(order(3005, refunds=[{"id": 1, "reason": "", "total": "-50.00"}]))
		self.assertEqual(frappe.db.get_value(ORDER, f"{self.store}-o-3005", "refunded_total"), 50)
		self.assertEqual(make_sales_order(f"{self.store}-o-3005"), NEEDS_A_PERSON)
		self.assertIn("50", self.state(3005).problem)

	def test_a_refund_after_the_draft_waits_for_a_person_and_nothing_is_changed(self):
		self.read(order(3006))
		make_sales_order(f"{self.store}-o-3006")
		sales_order = self.state(3006).sales_order
		self.read(order(3006, refunds=[{"id": 2, "reason": "", "total": "-125.00"}]))
		state = self.state(3006)
		self.assertEqual(state.intake_state, NEEDS_A_PERSON)
		self.assertIn(sales_order, state.problem)
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "grand_total"), 250)
		self.assertEqual(accept_payment(f"{self.store}-o-3006", "Sales Order changed to one drill"), MADE)

	def test_only_a_sales_manager_may_say_the_payment_is_right(self):
		self.read(order(3007), order(3008, transaction_id="T3007"))
		# Read together, both wait: neither is taken for the true one.
		self.assertEqual(make_sales_order(f"{self.store}-o-3007"), NEEDS_A_PERSON)
		self.assertEqual(make_sales_order(f"{self.store}-o-3008"), NEEDS_A_PERSON)
		user = make_user("orders.payments@example.com", "PIM Manager")
		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			accept_payment(f"{self.store}-o-3008", "checked")

	def test_nothing_is_recorded_as_paid(self):
		before = frappe.db.count("Payment Entry")
		self.read(order(3009))
		make_sales_order(f"{self.store}-o-3009")
		self.assertEqual(frappe.db.count("Payment Entry"), before)
		self.assertEqual(frappe.db.count("GL Entry", {"voucher_no": self.state(3009).sales_order}), 0)


ACCRA = {
	"first_name": "Ama",
	"last_name": "Mensah",
	"company": "",
	"address_1": "12 Ring Road",
	"address_2": "",
	"city": "Accra",
	"state": "",
	"postcode": "GA-100",
	"country": "GH",
	"email": "ama@example.com",
	"phone": "0200000000",
}


class TestAddresses(OrdersCase):
	def test_the_billing_address_becomes_the_customers_and_is_used_again(self):
		self.read(order(4001, billing=dict(ACCRA)), order(4002, billing=dict(ACCRA)))
		self.assertEqual(make_sales_order(f"{self.store}-o-4001"), MADE)
		self.assertEqual(make_sales_order(f"{self.store}-o-4002"), MADE)
		first = frappe.get_doc("Sales Order", self.state(4001).sales_order)
		second = frappe.get_doc("Sales Order", self.state(4002).sales_order)
		self.assertTrue(first.customer_address)
		self.assertEqual(first.customer_address, second.customer_address)
		self.assertEqual(first.shipping_address_name, first.customer_address)
		address = frappe.get_doc("Address", first.customer_address)
		self.assertEqual(
			(address.address_line1, address.city, address.address_type), ("12 Ring Road", "Accra", "Billing")
		)
		self.assertEqual(frappe.db.get_value("Country", address.country, "code"), "gh")
		self.assertEqual(address.links[0].link_name, first.customer)

	def test_a_different_delivery_address_is_its_own(self):
		shipping = dict(ACCRA, address_1="Plot 4, Spintex Road", phone="")
		self.read(order(4003, billing=dict(ACCRA), shipping=shipping))
		make_sales_order(f"{self.store}-o-4003")
		sales_order = frappe.get_doc("Sales Order", self.state(4003).sales_order)
		self.assertNotEqual(sales_order.shipping_address_name, sales_order.customer_address)
		self.assertEqual(
			frappe.db.get_value("Address", sales_order.shipping_address_name, "address_type"), "Shipping"
		)

	def test_an_address_with_no_country_is_left_out_and_the_order_goes_on(self):
		self.read(order(4004, billing=dict(ACCRA, country="")))
		self.assertEqual(make_sales_order(f"{self.store}-o-4004"), MADE)
		self.assertFalse(frappe.db.get_value("Sales Order", self.state(4004).sales_order, "customer_address"))


class TestReadingEveryHour(OrdersCase):
	def tick(self, when="2026-11-19 00:00:00"):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.read_orders_hourly = 1
		doc.save(ignore_permissions=True)
		frappe.db.set_value(CONNECTION, self.connection, "hourly_orders_from", when)

	def run_hour(self, *orders):
		from cetech_commerce_bridge.woocommerce.orders import read_and_make

		return read_and_make(self.store, client=Shop(list(orders)), commit=False)

	def test_untouched_nothing_is_read_by_itself(self):
		from cetech_commerce_bridge.woocommerce.orders import read_due_stores

		queued = []
		self.patch_enqueue(queued)
		read_due_stores()
		self.assertEqual([q for q in queued if q.get("store") == self.store], [])
		self.assertEqual(self.run_hour(order(1501)), {})
		self.assertIsNone(self.state(1501))

	def test_ticked_the_hourly_round_reads_and_makes_drafts_of_new_orders(self):
		from cetech_commerce_bridge.woocommerce.orders import read_due_stores

		self.tick()
		queued = []
		self.patch_enqueue(queued)
		read_due_stores()
		mine = [q for q in queued if q.get("store") == self.store]
		self.assertEqual(len(mine), 1)
		self.assertTrue(mine[0]["deduplicate"])
		counts = self.run_hour(order(1502))
		self.assertEqual((counts["new"], counts["made"]), (1, 1))
		state = self.state(1502)
		self.assertEqual(state.intake_state, MADE)
		self.assertEqual(frappe.db.get_value("Sales Order", state.sales_order, "docstatus"), 0)
		self.assertIn(
			"1 draft Sales Orders made", frappe.db.get_value(CONNECTION, self.connection, "last_orders_note")
		)

	def test_orders_placed_before_the_tick_are_kept_and_left_to_a_person(self):
		self.tick(when="2026-11-21 12:00:00")
		counts = self.run_hour(order(1503))
		self.assertEqual((counts["new"], counts["made"]), (1, 0))
		self.assertEqual(self.state(1503).intake_state, WAITING)
		self.assertIsNone(self.state(1503).sales_order)

	def test_an_order_waiting_for_a_person_is_not_tried_again_by_the_round(self):
		self.tick()
		self.run_hour(
			order(
				1504, lines=[{"name": "Unknown", "product_id": 7, "quantity": 1, "total": "5.00", "sku": ""}]
			)
		)
		self.assertEqual(self.state(1504).intake_state, NEEDS_A_PERSON)
		problem = self.state(1504).problem
		counts = self.run_hour()
		self.assertEqual(counts["made"] + counts["needs_a_person"], 0)
		self.assertEqual(self.state(1504).problem, problem)

	def test_the_tick_needs_the_company_and_warehouse_and_remembers_when_it_was_set(self):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.order_warehouse = None
		doc.read_orders_hourly = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.read_orders_hourly = 1
		doc.save(ignore_permissions=True)
		first = doc.hourly_orders_from
		self.assertTrue(first)
		doc.order_price_list = erp.PRICE_LIST
		doc.save(ignore_permissions=True)
		self.assertEqual(doc.hourly_orders_from, first)

	def patch_enqueue(self, queued):
		from unittest import mock

		patcher = mock.patch(
			"cetech_commerce_bridge.woocommerce.orders.frappe.enqueue",
			side_effect=lambda method, **kw: queued.append(kw),
		)
		patcher.start()
		self.addCleanup(patcher.stop)


class TestTimes(OrdersCase):
	def test_a_site_time_is_turned_into_gmt_for_the_store(self):
		from cetech_commerce_bridge.woocommerce.orders import in_gmt

		with __import__("unittest").mock.patch(
			"cetech_commerce_bridge.woocommerce.orders.get_system_timezone", return_value="Africa/Lagos"
		):
			self.assertEqual(str(in_gmt("2026-11-20 09:00:00")), "2026-11-20 08:00:00")
		with __import__("unittest").mock.patch(
			"cetech_commerce_bridge.woocommerce.orders.get_system_timezone", return_value="Africa/Accra"
		):
			self.assertEqual(str(in_gmt("2026-11-20 09:00:00")), "2026-11-20 09:00:00")
