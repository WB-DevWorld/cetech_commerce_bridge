# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Orders from the store: read into a holding list, made into draft Sales Orders.

No store is reached and no real order is read: the orders here are made up for the test.
"""

import json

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

from cetech_commerce_bridge.erasing import _held
from cetech_commerce_bridge.receiving import MESSAGE, inbox
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.woocommerce.client import Answer
from cetech_commerce_bridge.woocommerce.orders import (
	DEALT_WITH,
	MADE,
	NEEDS_A_PERSON,
	NOT_FOR_ERPNEXT,
	ORDER,
	STORE_CUSTOMER,
	WAITING,
	accept_payment,
	deal_with,
	make_sales_order,
	make_sales_orders,
	read_orders,
	till_mark,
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


class ShopThatFilters(Shop):
	"""Answers as WooCommerce does to after and modified_after: placed, and changed, strictly after
	the moment given in GMT; both when both are given."""

	def get(self, path, params=None):
		self.asked.append((path, dict(params or {})))
		params = params or {}

		def wanted(record):
			placed = record.get("date_created_gmt") or ""
			changed = record.get("date_modified_gmt") or placed
			return placed > params.get("after", "") and changed > params.get("modified_after", "")

		found = [record for record in self.orders if wanted(record)]
		return Answer(data=found, total=len(found), pages=1)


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
					"drafts_from": "2026-01-01",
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
		self.assertTrue(frappe.db.get_value(CONNECTION, self.connection, "last_orders_on"))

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
		self.assertIn(f"after its Sales Order {state.sales_order} was made", state.problem)

	def test_an_order_cancelled_after_a_person_cancelled_its_sales_order_does_not_ask_for_that_again(self):
		self.read(order(1014))
		make_sales_order(f"{self.store}-o-1014")
		sales_order = frappe.get_doc("Sales Order", self.state(1014).sales_order)
		sales_order.submit()
		sales_order.cancel()
		self.read(order(1014, status="cancelled"))
		state = self.state(1014)
		self.assertEqual(state.intake_state, NEEDS_A_PERSON)
		self.assertIn(f"Its Sales Order {state.sales_order} is already cancelled", state.problem)
		self.assertNotIn("Cancel or change the Sales Order", state.problem)
		self.assertTrue(state.problem.endswith("Then press Dealt With by Hand."))

	def test_an_order_the_store_changed_after_its_sales_order_was_made_needs_a_person(self):
		"""A shop's staff may change an order that waits for its payment: a piece more, here."""
		self.read(order(1006))
		make_sales_order(f"{self.store}-o-1006")
		sales_order = self.state(1006).sales_order
		three = [{**order(1006)["line_items"][0], "quantity": 3, "total": "375.00"}]
		self.read(order(1006, lines=three, total="375.00"))
		state = self.state(1006)
		self.assertEqual(state.intake_state, NEEDS_A_PERSON)
		self.assertIn(
			f"after its Sales Order {sales_order} was made: its total was 250.00 {erp.currency()} "
			f"and is now 375.00 {erp.currency()}",
			state.problem,
		)
		# Nothing of the Sales Order is changed by the store app.
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "grand_total"), 250)
		self.assertEqual(accept_payment(f"{self.store}-o-1006", "Sales Order changed to three drills"), MADE)
		# The same reading again does not ask a second time.
		self.read(order(1006, lines=three, total="375.00"))
		self.assertEqual(self.state(1006).intake_state, MADE)

	def test_a_paid_order_whose_second_payment_page_was_refused_waits_for_a_person(self):
		"""As Paystack's plugin leaves it: failed, with the day paid and the reference of the first payment."""
		name = f"{self.store}-o-1016"
		self.read(order(1016, transaction_id="1016_1"))
		make_sales_order(name)
		sales_order = self.state(1016).sales_order
		self.read(order(1016, status="failed", transaction_id="1016_1"))
		state = self.state(1016)
		self.assertEqual((state.intake_state, state.sales_order), (NEEDS_A_PERSON, sales_order))
		for words in (
			"although it was paid before (payment reference 1016_1)",
			sales_order,
			"The payment is right",
		):
			self.assertIn(words, state.problem)
		self.assertEqual(accept_payment(name, "Paystack shows it as successful"), MADE)
		# The same reading again, and the order set right at the shop, ask nothing more.
		self.read(order(1016, status="failed", transaction_id="1016_1"))
		self.read(order(1016, transaction_id="1016_1"))
		state = self.state(1016)
		self.assertEqual((state.intake_state, state.problem), (MADE, None))

	def test_refused_on_the_second_page_before_its_draft_was_made_it_does_not_wait_unseen(self):
		name = f"{self.store}-o-1017"
		self.read(order(1017, status="failed", transaction_id="1017_1"))
		self.assertEqual(make_sales_order(name), NEEDS_A_PERSON)
		self.assertIn("although it was paid before (payment reference 1017_1)", self.state(1017).problem)
		self.read(order(1017, transaction_id="1017_1"))
		self.assertEqual(accept_payment(name, "Paystack shows it as successful"), WAITING)
		self.assertEqual(make_sales_order(name), MADE)
		# One that was never paid waits as before.
		self.read(order(1018, status="failed", date_paid_gmt=None, transaction_id=""))
		self.assertEqual(make_sales_order(f"{self.store}-o-1018"), WAITING)
		self.assertIn("not been paid", self.state(1018).problem)

	def test_other_lines_for_the_same_total_need_a_person_too(self):
		self.read(order(1007))
		make_sales_order(f"{self.store}-o-1007")
		other = [{**order(1007)["line_items"][0], "quantity": 1}]
		self.read(order(1007, lines=other))
		state = self.state(1007)
		self.assertEqual(state.intake_state, NEEDS_A_PERSON)
		self.assertIn("changed the lines of this order", state.problem)
		self.assertIn(state.sales_order, state.problem)

	def test_an_order_that_only_moved_on_at_the_store_asks_nothing(self):
		self.read(order(1008))
		make_sales_order(f"{self.store}-o-1008")
		self.read(order(1008, status="completed", date_modified_gmt="2026-11-21T09:00:00"))
		state = self.state(1008)
		self.assertEqual(state.intake_state, MADE)
		self.assertFalse(state.problem)

	def test_an_order_a_person_dealt_with_is_not_brought_back_by_a_later_change(self):
		self.read(order(1009))
		make_sales_order(f"{self.store}-o-1009")
		self.read(order(1009, total="300.00"))
		self.assertEqual(self.state(1009).intake_state, NEEDS_A_PERSON)
		deal_with(f"{self.store}-o-1009", "Sales Order cancelled and made again by hand")
		self.read(order(1009, total="320.00"))
		self.assertEqual(self.state(1009).intake_state, DEALT_WITH)

	def test_a_store_order_cannot_be_changed_or_deleted_by_hand(self):
		self.read(order(1005))
		doc = frappe.get_doc(ORDER, f"{self.store}-o-1005")
		doc.total = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(ORDER, doc.name, ignore_permissions=True)


class TestTheFirstReading(OrdersCase):
	"""Every reading asks only for the orders placed from the day in Only Orders Placed From, never
	for every order the store ever had with its customers' details (the swap-day run sheet, 5 Dec
	2026), nor for an older order the store changes later (Frank's B14). Without that day nothing is
	asked of the store."""

	def at(self, zone):
		from unittest import mock

		patcher = mock.patch(
			"cetech_commerce_bridge.woocommerce.orders.get_system_timezone", return_value=zone
		)
		patcher.start()
		self.addCleanup(patcher.stop)

	def note(self):
		return frappe.db.get_value(CONNECTION, self.connection, "last_orders_note")

	def read_until(self):
		return frappe.db.get_value(CONNECTION, self.connection, "orders_read_until")

	def assert_refused(self, words):
		self.assertTrue(words.startswith("No orders were read: "), words)
		self.assertIn("no day is chosen in Only Orders Placed From on the Store Connection", words)
		self.assertIn(
			"so that the store's older orders and their customers' details are not brought in", words
		)
		self.assertIn("A System Manager chooses the day", words)

	def test_the_first_reading_asks_only_for_orders_placed_from_the_day(self):
		# An hour ahead of GMT, so that the turn into the store's GMT shows.
		self.at("Africa/Lagos")
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", "2026-12-08")
		self.assertIsNone(self.read_until())
		shop = Shop([order(7001, date_created_gmt="2026-12-08T09:00:00")])
		counts = read_orders(self.store, client=shop, commit=False)
		((path, params),) = shop.asked
		self.assertEqual(path, "orders")
		# Placed after the last second before the day began in Lagos: from midnight there on.
		self.assertEqual(params["after"], "2026-12-07T22:59:59")
		self.assertEqual(params["dates_are_gmt"], "true")
		self.assertNotIn("modified_after", params)
		self.assertEqual((counts["read"], counts["new"]), (1, 1))
		self.assertTrue(self.read_until())
		self.assertEqual(self.note(), "1 order read: 1 new, 0 changed.")

	def test_a_later_reading_asks_for_what_changed_and_was_placed_from_the_day(self):
		self.at("Africa/Accra")
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"drafts_from": "2026-12-08", "orders_read_until": "2026-12-09 10:00:00"},
		)
		shop = Shop([order(7002)])
		read_orders(self.store, client=shop, commit=False)
		((_path, params),) = shop.asked
		self.assertEqual(params["modified_after"], "2026-12-09T09:45:00")
		self.assertEqual(params["after"], "2026-12-07T23:59:59")
		self.assertEqual(params["dates_are_gmt"], "true")

	def test_an_older_order_is_never_read_even_when_the_store_changes_it_later(self):
		self.at("Africa/Accra")
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", "2026-12-08")
		placed_before = {"date_created_gmt": "2026-11-01T08:00:00"}
		at_midnight = {"date_created_gmt": "2026-12-08T00:00:00"}
		read_orders(
			self.store,
			client=ShopThatFilters(
				[
					order(7008, **placed_before, date_modified_gmt="2026-11-02T08:00:00"),
					order(7009, **at_midnight, date_modified_gmt="2026-12-08T00:00:00"),
				]
			),
			commit=False,
		)
		self.assertIsNone(self.state(7008))
		self.assertEqual(self.state(7009).intake_state, WAITING)
		# The store completes both after the first reading.
		frappe.db.set_value(CONNECTION, self.connection, "orders_read_until", "2026-12-09 10:00:00")
		shop = ShopThatFilters(
			[
				order(7008, "completed", **placed_before, date_modified_gmt="2026-12-10T08:00:00"),
				order(7009, "completed", **at_midnight, date_modified_gmt="2026-12-10T08:00:00"),
			]
		)
		counts = read_orders(self.store, client=shop, commit=False)
		self.assertEqual((counts["read"], counts["changed"]), (1, 1))
		self.assertIsNone(self.state(7008))
		self.assertEqual(frappe.db.get_value(ORDER, f"{self.store}-o-7009", "store_status"), "completed")

	def test_without_the_day_nothing_is_asked_of_the_store_and_the_note_says_why(self):
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", None)
		# Neither a first reading nor a later one.
		for until in (None, "2026-12-09 10:00:00"):
			frappe.db.set_value(CONNECTION, self.connection, "orders_read_until", until)
			shop = Shop([order(7003)])
			counts = read_orders(self.store, client=shop, commit=False)
			self.assertEqual(shop.asked, [])
			self.assertEqual(counts["read"], 0)
			self.assertIsNone(self.state(7003))
			self.assert_refused(self.note())
			# Nothing counts as read: the next reading is the same as this one would have been.
			self.assertEqual(str(self.read_until()) if until else self.read_until(), until)

	def test_the_button_refuses_before_anything_is_started(self):
		from unittest import mock

		from cetech_commerce_bridge.woocommerce.orders import bring_in_orders

		queued = []
		patcher = mock.patch(
			"cetech_commerce_bridge.woocommerce.orders.frappe.enqueue",
			side_effect=lambda method, **kw: queued.append(kw),
		)
		patcher.start()
		self.addCleanup(patcher.stop)
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", None)
		with self.assertRaises(frappe.ValidationError) as caught:
			bring_in_orders(self.store)
		self.assertEqual(queued, [])
		self.assert_refused(str(caught.exception))
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", "2026-12-08")
		self.assertEqual(bring_in_orders(self.store), "Started")
		self.assertEqual([q["store"] for q in queued], [self.store])
		# Pressed while the shop is being read already, it does not read the shop twice at once.
		self.assertEqual((queued[0]["queue"], queued[0]["deduplicate"]), ("default", True))

	def test_the_hourly_reading_refuses_the_same_way_and_makes_no_draft(self):
		from cetech_commerce_bridge.woocommerce.orders import read_and_make

		# Read while the day was chosen: it waits.
		self.read(order(7004, date_created_gmt="2026-12-10T08:00:00"))
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.read_orders_hourly = 1
		doc.save(ignore_permissions=True)
		frappe.db.set_value(
			CONNECTION, self.connection, {"hourly_orders_from": "2026-11-19 00:00:00", "drafts_from": None}
		)
		shop = Shop([order(7005)])
		counts = read_and_make(self.store, client=shop, commit=False)
		self.assertEqual(shop.asked, [])
		self.assertEqual((counts["read"], counts["made"]), (0, 0))
		self.assertIsNone(self.state(7005))
		self.assertEqual(self.state(7004).intake_state, WAITING)
		self.assert_refused(self.note())

	def test_a_system_manager_can_choose_the_day_and_its_help_says_why(self):
		field = frappe.get_meta(CONNECTION).get_field("drafts_from")
		self.assertFalse(field.read_only or field.hidden or field.depends_on or field.permlevel)
		writers = {
			row.role for row in frappe.get_meta(CONNECTION).permissions if row.write and not row.permlevel
		}
		self.assertIn("System Manager", writers)
		self.assertIn("Until a day is chosen, no orders are read", field.description)
		self.assertIn("their customers' details are not brought in", field.description)
		# The hourly box by its name, not "every hour" (the wording check of 0.13.3, F12).
		self.assertIn("and Read Orders Every Hour, when ticked, starts no earlier than it", field.description)
		self.assertEqual(field.label, "Only Orders Placed From")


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

	def test_what_a_plugin_of_the_shop_adds_is_booked_under_its_own_name(self):
		fees = [
			{"name": "Handling <b>charge</b>", "total": "5.00"},
			{"name": "Trade discount", "total": "-12.50"},
			{"name": "Nothing", "total": "0.00"},
		]
		self.read(order(2061, total="242.50", fee_lines=fees))
		self.assertEqual(make_sales_order(f"{self.store}-o-2061"), NEEDS_A_PERSON)
		problem = self.state(2061).problem
		self.assertIn(f"Handling charge of 5.00 {erp.currency()} has no account yet", problem)
		self.assertIn("under Account for Other Charges on the Store Connection", problem)
		self.assertNotIn("Nothing", problem)
		account = erp.account("Bridge Other Charges", "Chargeable")
		frappe.db.set_value(CONNECTION, self.connection, "fee_account", account)
		self.assertEqual(make_sales_order(f"{self.store}-o-2061"), MADE)
		sales_order = frappe.get_doc("Sales Order", self.state(2061).sales_order)
		self.assertEqual(
			[(row.description, row.tax_amount, row.account_head) for row in sales_order.taxes],
			[("Handling charge", 5, account), ("Trade discount", -12.5, account)],
		)
		self.assertEqual(sales_order.grand_total, 242.5)

	def test_delivery_with_no_account_chosen_waits_for_a_person(self):
		self.read(order(2004, total="270.00", shipping_total="20.00"))
		self.assertEqual(make_sales_order(f"{self.store}-o-2004"), NEEDS_A_PERSON)
		self.assertIn("Delivery", self.state(2004).problem)
		# Money as money, and who chooses the account (check of 30 Nov 2026, wording 7 and 11).
		self.assertIn(f"of 20.00 {erp.currency()} has no account yet", self.state(2004).problem)
		self.assertIn(
			"A System Manager chooses one under Account for Delivery Charges on the Store Connection: ask one.",
			self.state(2004).problem,
		)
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

	def test_a_discount_shared_over_several_pieces_keeps_the_total_the_customer_paid(self):
		def of(number, *sold):
			lines = [
				{"name": "Drill", "product_id": 901, "quantity": q, "total": t, "sku": "ORD-DRILL"}
				for q, t in sold
			]
			total = sum(float(t) for _q, t in sold)
			self.read(order(number, lines=lines, total=f"{total:.2f}"))
			return make_sales_order(f"{self.store}-o-{number}"), self.state(number)

		round_off = frappe.db.get_value("Company", erp.COMPANY, "round_off_account")
		# Three for 10.00: 3.33 each is 9.99. A gross for 1,000.00: 6.94 each is 999.36.
		for number, sold, gap in ((2031, [(3, "10.00")], 0.01), (2032, [(144, "1000.00")], 0.64)):
			state, kept = of(number, *sold)
			self.assertEqual(state, MADE, kept.problem)
			sales_order = frappe.get_doc("Sales Order", kept.sales_order)
			self.assertEqual(sales_order.grand_total, float(sold[0][1]))
			self.assertEqual(
				[(row.account_head, row.tax_amount) for row in sales_order.taxes], [(round_off, gap)]
			)
		# What rounding does not explain stays for a person, however small it is beside the order.
		self.read(
			order(
				2033,
				lines=[
					{
						"name": "Drill",
						"product_id": 901,
						"quantity": 144,
						"total": "1000.00",
						"sku": "ORD-DRILL",
					}
				],
				total="1001.00",
			)
		)
		self.assertEqual(make_sales_order(f"{self.store}-o-2033"), NEEDS_A_PERSON)
		self.assertFalse(frappe.get_doc("Sales Order", self.state(2033).sales_order).taxes)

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

	def test_a_sales_manager_who_may_not_read_items_is_told_what_to_ask_for(self):
		self.read(order(2009))
		user = make_user("orders.salesmanager@example.com", "Sales Manager")
		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaisesRegex(frappe.PermissionError, "Sales User role"):
			make_sales_orders(store=self.store)
		frappe.set_user("Administrator")
		self.assertFalse(self.state(2009).sales_order)

	def test_a_sales_manager_who_is_also_a_sales_user_makes_them(self):
		self.read(order(2010))
		user = make_user("orders.salesboth@example.com", "Sales Manager")
		user.add_roles("Sales User")
		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")
		make_sales_orders(store=self.store)
		frappe.set_user("Administrator")
		self.assertTrue(self.state(2010).sales_order)


MOMO = {"payment_method": "cetech_momo", "payment_method_title": "Mobile Money (manual)"}


def held(number, **extra):
	"""An order the shop holds until a person has seen its money: on hold, no day paid, no reference."""
	return order(
		number, **{"status": "on-hold", "date_paid_gmt": None, "transaction_id": "", **MOMO, **extra}
	)


class TestOrdersTheShopHoldsForTheirMoney(OrdersCase):
	"""A transfer or Mobile Money that a person confirms by hand: on hold until the money is seen."""

	def comments(self, sales_order):
		return frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Sales Order", "reference_name": sales_order},
			pluck="content",
		)

	def test_it_waits_and_no_draft_is_made_whatever_the_payment_method_is_called(self):
		self.read(held(3301), held(3302, payment_method="bacs", payment_method_title="Direct bank transfer"))
		self.read(held(3303, payment_method=None, payment_method_title=None))
		counts = make_sales_orders(store=self.store)
		self.assertEqual((counts[WAITING], counts[MADE], counts[NEEDS_A_PERSON]), (3, 0, 0))
		for number, words in (
			(3301, "(Mobile Money (manual))"),
			(3302, "(Direct bank transfer)"),
			(3303, ""),
		):
			state = self.state(number)
			self.assertEqual((state.intake_state, state.sales_order), (WAITING, None))
			self.assertIn("waiting for this order's money", state.problem)
			self.assertIn("Pack nothing for it yet", state.problem)
			self.assertIn(words, state.problem)
		self.assertEqual(frappe.db.count("Sales Order", {"po_no": ("like", "Store order 33%")}), 0)
		# Pressed again, and read again unchanged: it still waits.
		self.read(held(3301))
		self.assertEqual(make_sales_order(f"{self.store}-o-3301"), WAITING)
		self.assertIsNone(self.state(3301).sales_order)

	def test_its_draft_is_made_once_the_shop_has_seen_the_money(self):
		self.read(held(3311))
		self.assertEqual(make_sales_order(f"{self.store}-o-3311"), WAITING)
		# The shop's staff saw the money and set the order to processing: the shop gives it a day paid.
		self.read(order(3311, transaction_id="", **MOMO))
		state = self.state(3311)
		self.assertEqual((state.intake_state, state.problem), (WAITING, None))
		self.assertEqual(make_sales_order(f"{self.store}-o-3311"), MADE)
		state = self.state(3311)
		sales_order = frappe.get_doc("Sales Order", state.sales_order)
		self.assertEqual((sales_order.docstatus, sales_order.grand_total), (0, 250))
		self.assertIsNone(state.problem)
		self.assertEqual(frappe.db.get_value(ORDER, f"{self.store}-o-3311", "payment_problem"), 0)
		said = " ".join(self.comments(sales_order.name))
		self.assertIn("payment method Mobile Money (manual), no payment reference", said)

	def test_a_reference_the_shop_keeps_for_the_money_is_named_on_the_draft(self):
		self.read(held(3321))
		make_sales_order(f"{self.store}-o-3321")
		self.read(order(3321, transaction_id="MOMO <b>778</b>", **MOMO))
		self.assertEqual(make_sales_order(f"{self.store}-o-3321"), MADE)
		said = " ".join(self.comments(self.state(3321).sales_order))
		self.assertIn("payment method Mobile Money (manual), payment reference MOMO", said)
		self.assertIn("778", said)
		self.assertNotIn("<b>", said)
		self.assertEqual(
			frappe.db.get_value(ORDER, f"{self.store}-o-3321", "transaction_id"), "MOMO <b>778</b>"
		)

	def test_one_reference_for_the_money_never_counts_for_two_orders(self):
		self.read(order(3331, transaction_id="MOMO-1", **MOMO))
		self.assertEqual(make_sales_order(f"{self.store}-o-3331"), MADE)
		self.read(order(3332, transaction_id="MOMO-1", **MOMO))
		self.assertEqual(make_sales_order(f"{self.store}-o-3332"), NEEDS_A_PERSON)
		problem = self.state(3332).problem
		self.assertIn("MOMO-1", problem)
		self.assertIn("look where the money came in", problem)
		self.assertNotIn("Paystack", problem)

	def test_one_reference_never_counts_at_two_shops_and_the_message_names_the_other_shop(self):
		"""Two shops may take Mobile Money into one wallet, and each shop knows its own orders only."""
		second = make_instance(
			"orders_store_two",
			"Second Orders Store",
			make_system("orders_shop_two", "Second Orders Shop").name,
			base_url="https://second.example.com",
		).name
		self.addCleanup(setattr, self, "store", self.store)
		first = self.store
		self.read(order(3335, transaction_id="MOMO-2", **MOMO))
		self.assertEqual(make_sales_order(f"{first}-o-3335"), MADE)
		connection = frappe.copy_doc(frappe.get_doc(CONNECTION, self.connection))
		connection.external_instance = second
		connection.insert(ignore_permissions=True)
		self.store = second
		self.read(order(3336, transaction_id="MOMO-2", **MOMO))
		self.assertEqual(make_sales_order(f"{second}-o-3336"), NEEDS_A_PERSON)
		self.assertIn("MOMO-2 is also on store order 3335 of the shop Orders Store", self.state(3336).problem)

	def test_cancelled_at_the_shop_while_it_waited_it_is_not_for_erpnext(self):
		self.read(held(3341))
		self.assertEqual(make_sales_order(f"{self.store}-o-3341"), WAITING)
		self.read(held(3341, status="cancelled"))
		state = self.state(3341)
		self.assertEqual(
			(state.intake_state, state.sales_order, state.problem), (NOT_FOR_ERPNEXT, None, None)
		)
		self.assertEqual(make_sales_orders(store=self.store)[MADE], 0)
		self.assertEqual(frappe.db.count("Sales Order", {"po_no": "Store order 3341"}), 0)

	def test_cancelled_for_want_of_its_money_and_paid_after_all_its_draft_is_made(self):
		"""A shop may cancel an order whose Mobile Money did not come in time. The customer sent it all the
		same, staff found it in the wallet and set the order to processing."""
		self.read(held(3345))
		make_sales_order(f"{self.store}-o-3345")
		self.read(held(3345, status="cancelled"))
		self.assertEqual(self.state(3345).intake_state, NOT_FOR_ERPNEXT)
		self.read(order(3345, transaction_id="MOMO-3345", **MOMO))
		state = self.state(3345)
		self.assertEqual((state.intake_state, state.problem), (WAITING, None))
		self.assertEqual(make_sales_orders(store=self.store)[MADE], 1)
		state = self.state(3345)
		self.assertEqual(state.intake_state, MADE)
		self.assertEqual(frappe.db.get_value("Sales Order", state.sales_order, "docstatus"), 0)

	def test_changed_at_the_shop_while_it_waited_the_draft_is_the_order_as_paid(self):
		self.read(held(3351))
		make_sales_order(f"{self.store}-o-3351")
		more = [{"name": "Drill", "product_id": 901, "variation_id": 0, "quantity": 3, "total": "375.00"}]
		self.read(held(3351, lines=more, total="375.00"))
		self.assertEqual(make_sales_order(f"{self.store}-o-3351"), WAITING)
		self.read(order(3351, lines=more, total="375.00", transaction_id="", **MOMO))
		self.assertEqual(make_sales_order(f"{self.store}-o-3351"), MADE)
		state = self.state(3351)
		sales_order = frappe.get_doc("Sales Order", state.sales_order)
		self.assertEqual([(row.qty, row.rate) for row in sales_order.items], [(3, 125)])
		self.assertEqual((state.intake_state, state.problem), (MADE, None))

	def test_a_paid_order_that_a_person_put_on_hold_is_made_as_before(self):
		self.read(order(3361, status="on-hold"))
		self.assertEqual(make_sales_order(f"{self.store}-o-3361"), MADE)
		self.assertTrue(self.state(3361).sales_order)

	def test_an_unpaid_order_that_becomes_held_for_its_money_says_so_afresh(self):
		self.read(order(3371, status="pending", date_paid_gmt=None, transaction_id="", **MOMO))
		self.assertEqual(make_sales_order(f"{self.store}-o-3371"), WAITING)
		self.assertIn("not been paid", self.state(3371).problem)
		self.read(held(3371))
		self.assertIsNone(self.state(3371).problem)
		self.assertEqual(make_sales_order(f"{self.store}-o-3371"), WAITING)
		self.assertIn("waiting for this order's money", self.state(3371).problem)

	def test_a_payment_that_was_too_small_is_checked_by_a_person_before_the_draft(self):
		# As Paystack's plugin leaves it: on hold, no day paid, with the reference of what was paid.
		card = {"payment_method": "paystack", "payment_method_title": "Debit/Credit Cards"}
		name = f"{self.store}-o-3381"
		self.read(held(3381, transaction_id="3381_1798333903", **card))
		self.assertEqual(make_sales_order(name), WAITING)
		problem = self.state(3381).problem
		self.assertIn("too little was paid, or in another currency", problem)
		self.assertIn("3381_1798333903", problem)
		self.assertIn("Pack nothing for it yet", problem)
		# Somebody at the shop sets it to processing: it now looks like any paid order.
		self.read(order(3381, transaction_id="3381_1798333903", **card))
		self.assertEqual(make_sales_order(name), NEEDS_A_PERSON)
		state = self.state(3381)
		self.assertIsNone(state.sales_order)
		self.assertIn("250.00", state.problem)
		self.assertIn("The payment is right", state.problem)
		self.assertEqual(frappe.db.get_value(ORDER, name, "payment_problem"), 1)
		# Read and pressed again it still waits; a person's word lets it go on.
		self.read(order(3381, transaction_id="3381_1798333903", **card))
		self.assertEqual(make_sales_order(name), NEEDS_A_PERSON)
		accept_payment(name, "The customer sent the rest by Mobile Money.")
		self.assertEqual(make_sales_order(name), MADE)
		self.assertTrue(self.state(3381).sales_order)

	def test_a_payment_in_full_after_one_that_was_held_asks_for_nobody(self):
		card = {"payment_method": "paystack", "payment_method_title": "Debit/Credit Cards"}
		self.read(held(3391, transaction_id="3391_1", **card))
		make_sales_order(f"{self.store}-o-3391")
		self.read(order(3391, transaction_id="3391_2", **card))
		self.assertEqual(make_sales_order(f"{self.store}-o-3391"), MADE)
		# A reference typed for Mobile Money before the money was seen is no payment service's word.
		self.read(held(3392, transaction_id="MOMO-3392"))
		self.assertEqual(make_sales_order(f"{self.store}-o-3392"), WAITING)
		self.assertIn("waiting for this order's money", self.state(3392).problem)
		self.read(order(3392, transaction_id="MOMO-3392", **MOMO))
		self.assertEqual(make_sales_order(f"{self.store}-o-3392"), MADE)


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
		# Money as money, and the Sales Order not called a draft: it may be submitted by now
		# (check of 30 Nov 2026, wording 10 and 11).
		self.assertIn(
			f"The store refunded 125.00 {erp.currency()} of this order after its Sales Order", state.problem
		)
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "grand_total"), 250)
		self.assertEqual(accept_payment(f"{self.store}-o-3006", "Sales Order changed to one drill"), MADE)

	def test_a_store_with_no_company_for_orders_says_who_chooses_it(self):
		"""Sales staff may not open the Store Connection: the order says who to ask (wording 7)."""
		frappe.db.set_value(CONNECTION, self.connection, "order_company", None)
		self.read(order(3009))
		self.assertEqual(make_sales_order(f"{self.store}-o-3009"), NEEDS_A_PERSON)
		self.assertIn(
			"A System Manager chooses them on the Store Connection: ask one.", self.state(3009).problem
		)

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

	def test_one_customer_orders_for_several_people_in_the_same_street(self):
		"""The second parcel took over the first one's house and phone number: goods for the wrong person."""
		self.read(order(4005, billing=dict(ACCRA), shipping=dict(ACCRA, address_2="Flat 1")))
		esi = dict(ACCRA, first_name="Esi", address_2="Flat 9", phone="0200000009")
		self.read(
			order(4006, billing=dict(ACCRA), shipping=esi), order(4007, billing=dict(ACCRA), shipping=esi)
		)
		orders = []
		for number in (4005, 4006, 4007):
			self.assertEqual(make_sales_order(f"{self.store}-o-{number}"), MADE)
			orders.append(frappe.get_doc("Sales Order", self.state(number).sales_order))
		first, second, third = orders
		self.assertEqual(first.customer, second.customer)
		self.assertNotEqual(first.shipping_address_name, second.shipping_address_name)
		for words in ("Flat 9", "0200000009"):
			self.assertIn(words, second.shipping_address)
		self.assertTrue(second.shipping_address_name.startswith("Esi Mensah"))
		# The same address in everything is used again: no copy for each order.
		self.assertEqual(second.shipping_address_name, third.shipping_address_name)
		self.assertEqual({first.customer_address}, {row.customer_address for row in orders})

	def test_a_parcel_for_somebody_else_never_gets_the_payers_address(self):
		"""A delivery address without a street was left out, and the address of whoever paid stood in its place."""
		self.read(
			order(
				4008,
				billing=dict(ACCRA),
				shipping={"first_name": "Esi", "city": "Kumasi", "state": "AH", "country": "GH"},
			)
		)
		make_sales_order(f"{self.store}-o-4008")
		address = frappe.get_doc(
			"Address",
			frappe.db.get_value("Sales Order", self.state(4008).sales_order, "shipping_address_name"),
		)
		self.assertEqual(
			(address.address_title, address.address_line1, address.city, address.state),
			("Esi", "No street given", "Kumasi", "Ashanti"),
		)
		# The checkout asked for one phone number: there is no other to ring.
		self.assertEqual(address.phone, "0200000000")

	def test_an_address_with_no_country_is_left_out_and_the_order_goes_on(self):
		self.read(order(4004, billing=dict(ACCRA, country="")))
		self.assertEqual(make_sales_order(f"{self.store}-o-4004"), MADE)
		self.assertFalse(frappe.db.get_value("Sales Order", self.state(4004).sales_order, "customer_address"))


class TestStoreCustomers(OrdersCase):
	"""Which ERPNext Customer each of a store's customer numbers is (jobs 2 and 8)."""

	def made(self, number, **extra):
		self.read(order(number, **extra))
		self.assertEqual(make_sales_order(f"{self.store}-o-{number}"), MADE)
		return self.state(number).customer

	def kept(self, number):
		return frappe.db.get_value(
			STORE_CUSTOMER,
			{"external_instance": self.store, "store_customer_id": str(number)},
			["name", "customer", "first_used_on", "last_used_on", "last_store_order"],
			as_dict=True,
		)

	def test_the_stores_customer_number_is_kept_with_the_customer(self):
		customer = self.made(5001, customer_id=57)
		self.assertEqual(frappe.db.get_value(ORDER, f"{self.store}-o-5001", "store_customer_id"), "57")
		kept = self.kept(57)
		self.assertEqual(kept.customer, customer)
		self.assertEqual(kept.last_store_order, f"{self.store}-o-5001")
		self.assertTrue(kept.first_used_on)
		self.assertEqual(kept.first_used_on, kept.last_used_on)

	def test_a_returning_customer_with_a_new_email_keeps_one_customer(self):
		first = self.made(5002, customer_id=58, email="kofi@example.com")
		kept = self.kept(58)
		again = self.made(5003, customer_id=58, email="kofi.new@example.com")
		self.assertEqual(again, first)
		self.assertEqual(frappe.db.count(STORE_CUSTOMER, {"external_instance": self.store}), 1)
		later = self.kept(58)
		self.assertEqual((later.name, later.first_used_on), (kept.name, kept.first_used_on))
		self.assertEqual(later.last_store_order, f"{self.store}-o-5003")
		# No second Customer was made for the new email.
		self.assertFalse(frappe.db.exists("Contact Email", {"email_id": "kofi.new@example.com"}))

	def test_the_number_wins_when_the_email_belongs_to_another_customer(self):
		mine = self.made(5004, customer_id=60, email="esi@example.com")
		other = self.made(5005, customer_id=0, email="shared@example.com")
		self.assertNotEqual(mine, other)
		self.assertEqual(self.made(5006, customer_id=60, email="shared@example.com"), mine)
		# The order is not held up for it.
		self.assertFalse(self.state(5006).problem)

	def test_a_guest_is_found_by_email_and_nothing_is_kept(self):
		before = frappe.db.count(STORE_CUSTOMER)
		first = self.made(5007, customer_id=0, email="guest@example.com")
		self.assertIsNone(frappe.db.get_value(ORDER, f"{self.store}-o-5007", "store_customer_id"))
		self.assertEqual(self.made(5008, email="guest@example.com"), first)
		self.assertEqual(frappe.db.count(STORE_CUSTOMER), before)

	def test_the_number_stays_when_the_shop_deletes_the_account(self):
		"""WooCommerce puts 0 on every order of an account it deletes, and the order is read again."""
		customer = self.made(5012, customer_id=65, email="abena@example.com")
		before = self.state(5012)
		self.read(order(5012, customer_id=0, email="abena@example.com"))
		name = f"{self.store}-o-5012"
		self.assertEqual(frappe.db.get_value(ORDER, name, "store_customer_id"), "65")
		after = self.state(5012)
		self.assertEqual(
			(after.sales_order, after.intake_state, after.problem),
			(before.sales_order, before.intake_state, before.problem),
		)
		# So whoever is asked to erase this customer still finds the order from the Store Customer.
		self.assertIn(name, [row.name for row in _held(STORE_CUSTOMER, self.kept(65).name).orders])
		# The person comes back with a new account and the same email: the same Customer.
		self.assertEqual(self.made(5013, customer_id=66, email="abena@example.com"), customer)

	def test_a_kept_customer_that_was_deleted_falls_back_to_the_email(self):
		gone = self.made(5009, customer_id=61, email="yaw@example.com")
		found = self.made(5010, customer_id=0, email="yaw.new@example.com")
		frappe.delete_doc("Customer", gone, force=True, ignore_permissions=True)
		self.assertFalse(frappe.db.exists("Customer", gone))
		self.assertEqual(self.made(5011, customer_id=61, email="yaw.new@example.com"), found)
		self.assertEqual(self.kept(61).customer, found)

	def test_the_number_is_kept_per_store(self):
		system = frappe.db.get_value("PIM External Instance", self.store, "external_system")
		second = make_instance(
			"orders_store_two", "Orders Store Two", system, base_url="https://two.example.com"
		).name
		frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": second,
				"order_company": erp.COMPANY,
				"order_warehouse": self.warehouse,
				"order_price_list": erp.PRICE_LIST,
				"drafts_from": "2026-01-01",
			}
		).insert(ignore_permissions=True)
		mine = self.made(5012, customer_id=62, email="abena@example.com")
		# Customer 62 of the second store is someone else.
		elsewhere = order(5012, customer_id=62, email="kwame@example.com", transaction_id="T5012-two")
		read_orders(second, client=Shop([elsewhere]), commit=False)
		self.assertEqual(make_sales_order(f"{second}-o-5012"), MADE)
		theirs = frappe.db.get_value(ORDER, f"{second}-o-5012", "customer")
		self.assertNotEqual(theirs, mine)
		self.assertEqual(self.kept(62).customer, mine)
		self.assertEqual(
			frappe.db.get_value(
				STORE_CUSTOMER, {"external_instance": second, "store_customer_id": "62"}, "customer"
			),
			theirs,
		)

	def test_a_store_customer_cannot_be_made_changed_or_deleted_by_hand(self):
		self.made(5013, customer_id=63)
		doc = frappe.get_doc(STORE_CUSTOMER, self.kept(63).name)
		doc.customer = None
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(STORE_CUSTOMER, doc.name, ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{"doctype": STORE_CUSTOMER, "external_instance": self.store, "store_customer_id": "64"}
			).insert(ignore_permissions=True)
		# Read by those who may read store orders; nobody may make, change or delete one.
		meta = frappe.get_meta(STORE_CUSTOMER)
		order_meta = frappe.get_meta(ORDER)
		self.assertEqual(
			{row.role for row in meta.permissions if row.read},
			{row.role for row in order_meta.permissions if row.read},
		)
		self.assertFalse(
			[
				row.role
				for row in meta.permissions
				if row.create or row.write or row.delete or row.get("import")
			]
		)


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
		# Both workers serve this line, so an order waits behind no long job.
		self.assertEqual(mine[0]["queue"], "default")
		counts = self.run_hour(order(1502))
		self.assertEqual((counts["new"], counts["made"]), (1, 1))
		state = self.state(1502)
		self.assertEqual(state.intake_state, MADE)
		self.assertEqual(frappe.db.get_value("Sales Order", state.sales_order, "docstatus"), 0)
		self.assertIn(
			"1 draft Sales Order made", frappe.db.get_value(CONNECTION, self.connection, "last_orders_note")
		)

	def test_every_five_minutes_when_ticked_and_then_not_hourly_as_well(self):
		from cetech_commerce_bridge import hooks
		from cetech_commerce_bridge.woocommerce.orders import read_due_stores, read_frequent_stores

		self.assertIn(
			"cetech_commerce_bridge.woocommerce.orders.read_frequent_stores",
			hooks.scheduler_events["cron"]["*/5 * * * *"],
		)
		self.tick()
		queued = []
		self.patch_enqueue(queued)
		read_frequent_stores()
		self.assertEqual([q for q in queued if q.get("store") == self.store], [])
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.read_orders_every_five_minutes = 1
		doc.save(ignore_permissions=True)
		read_frequent_stores()
		self.assertEqual(len([q for q in queued if q.get("store") == self.store]), 1)
		read_due_stores()
		self.assertEqual(len([q for q in queued if q.get("store") == self.store]), 1)

	def test_five_minutes_goes_off_with_the_hourly_reading(self):
		self.tick()
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.read_orders_every_five_minutes = 1
		doc.save(ignore_permissions=True)
		doc.read_orders_hourly = 0
		doc.save(ignore_permissions=True)
		self.assertEqual(
			frappe.db.get_value(CONNECTION, self.connection, "read_orders_every_five_minutes"), 0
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

	def test_the_tick_needs_a_day_to_read_from(self):
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", None)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.read_orders_hourly = 1
		with self.assertRaises(frappe.ValidationError) as caught:
			doc.save(ignore_permissions=True)
		self.assertEqual(
			str(caught.exception),
			"Choose a day in Only Orders Placed From first, or untick Read Orders Every Hour. "
			"No orders are read without that day.",
		)
		self.assertFalse(frappe.db.get_value(CONNECTION, self.connection, "read_orders_hourly"))
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.read_orders_hourly = 1
		doc.drafts_from = "2026-12-08"
		doc.save(ignore_permissions=True)
		self.assertTrue(doc.hourly_orders_from)

	def test_a_connection_ticked_without_a_day_before_0_13_3_keeps_the_store_app_s_own_saves(self):
		# Up to 0.13.2 the tick was saved without the day. The connection test and the B2BKing reading
		# save the connection to keep what the store answered; they are not refused for the day, while a
		# person's save still is (the upgrade rehearsal of 5 Dec 2026).
		frappe.db.set_value(CONNECTION, self.connection, {"drafts_from": None, "read_orders_hourly": 1})
		for flag in ("from_connection_test", "from_b2bking"):
			doc = frappe.get_doc(CONNECTION, self.connection)
			doc.last_test_note = flag
			doc.flags[flag] = True
			doc.save(ignore_permissions=True)
			self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, "last_test_note"), flag)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.last_test_note = "a person's save"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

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


PICKUP = [{"id": 1, "method_id": "local_pickup", "method_title": "Local pickup", "total": "0.00"}]


class TestDeliveryMethodAndNote(OrdersCase):
	"""How the order is to reach the customer, and what they wrote at checkout, reach the draft."""

	def comments(self, sales_order):
		return frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Sales Order",
				"reference_name": sales_order,
				"comment_type": "Comment",
			},
			pluck="content",
		)

	def test_both_are_kept_with_the_order(self):
		lines = [*PICKUP, {"id": 2, "method_id": "flat_rate", "method_title": " Flat  rate "}]
		self.read(order(6001, shipping_lines=lines, customer_note="  Please call before you come.\r\n  "))
		kept = frappe.get_doc(ORDER, f"{self.store}-o-6001")
		self.assertEqual(kept.delivery_method, "Local pickup, Flat rate")
		self.assertEqual(kept.customer_note, "Please call before you come.")
		self.read(order(6002, customer_note="x" * 5000))
		kept = frappe.get_doc(ORDER, f"{self.store}-o-6002")
		self.assertIsNone(kept.delivery_method)
		self.assertEqual(len(kept.customer_note), 1000)

	def test_the_draft_gets_a_comment_with_both_and_nothing_else_changes(self):
		self.read(order(6003, shipping_lines=PICKUP, customer_note="Ring <b>twice</b>\nat the gate"))
		self.assertEqual(make_sales_order(f"{self.store}-o-6003"), MADE)
		sales_order = frappe.get_doc("Sales Order", self.state(6003).sales_order)
		comments = self.comments(sales_order.name)
		self.assertEqual(len(comments), 1)
		self.assertIn("From the store: delivery method Local pickup; the customer's note", comments[0])
		self.assertIn("at the gate", comments[0])
		# What the customer wrote is shown as words, never as part of the page.
		self.assertNotIn("<b>", comments[0])
		self.assertEqual(
			[(row.item_code, row.qty, row.rate) for row in sales_order.items], [(self.item, 2, 125)]
		)
		self.assertEqual((sales_order.grand_total, len(sales_order.taxes)), (250, 0))

	def test_only_what_the_store_says_and_only_the_payment_when_it_says_neither(self):
		self.read(order(6004, shipping_lines=PICKUP), order(6005, customer_note="Leave it with the guard"))
		self.read(order(6006, customer_note="   "))
		for number in (6004, 6005, 6006):
			self.assertEqual(make_sales_order(f"{self.store}-o-{number}"), MADE)
		(pickup,) = self.comments(self.state(6004).sales_order)
		self.assertEqual(
			pickup,
			"From the store: delivery method Local pickup; payment method Paystack, payment reference T6004.",
		)
		(note,) = self.comments(self.state(6005).sales_order)
		self.assertIn("From the store: the customer's note", note)
		self.assertNotIn("delivery method", note)
		self.assertEqual(
			self.comments(self.state(6006).sales_order),
			["From the store: payment method Paystack, payment reference T6006."],
		)

	def test_an_order_read_before_they_were_kept_takes_them_from_the_stores_record(self):
		self.read(order(6007, shipping_lines=PICKUP, customer_note="Call first"))
		frappe.db.set_value(
			ORDER,
			f"{self.store}-o-6007",
			{"delivery_method": None, "customer_note": None},
			update_modified=False,
		)
		self.assertEqual(make_sales_order(f"{self.store}-o-6007"), MADE)
		kept = frappe.get_doc(ORDER, f"{self.store}-o-6007")
		self.assertEqual((kept.delivery_method, kept.customer_note), ("Local pickup", "Call first"))
		(comment,) = self.comments(kept.sales_order)
		self.assertIn("Local pickup", comment)
		self.assertIn("Call first", comment)


TILL = {"created_via": "pos-rest-api"}
# A sale as the plugin Vitepos leaves it: nothing in `created_via`, and its own hidden fields.
PLUGIN_TILL = {
	"created_via": "",
	"meta_data": [
		{"id": 901, "key": "_vt_tax_method", "value": "woo"},
		{"id": 902, "key": "_is_vitepos", "value": "Y"},
		{"id": 903, "key": "_vtp_outlet_id", "value": "1"},
	],
}


class TestSalesAtTheShopsTill(OrdersCase):
	"""A sale at the shop's own till is not a web order: the customer has the goods."""

	comments = TestDeliveryMethodAndNote.comments

	def note(self):
		return frappe.db.get_value(CONNECTION, self.connection, "last_orders_note")

	def till_sales_too(self, ticked):
		frappe.db.set_value(CONNECTION, self.connection, "till_sales_too", ticked)

	def test_a_till_sale_is_left_out_and_the_note_says_how_many(self):
		counts = self.read(
			order(8001, created_via="checkout"),
			order(8002, "completed", **TILL),
			order(8003, "completed", **TILL),
			order(8004, created_via="admin"),
		)
		self.assertEqual((counts["read"], counts["new"], counts["till"]), (4, 2, 2))
		# Nothing of a till sale is kept, the customer's name least of all.
		self.assertIsNone(self.state(8002))
		self.assertIsNone(self.state(8003))
		for number in (8001, 8004):
			self.assertEqual(self.state(number).intake_state, WAITING)
		self.assertEqual(
			self.note(),
			"4 orders read: 2 new, 0 changed. 2 of them are sales at the shop's till and were left out: "
			"no Sales Order is made for a till sale (Orders, Make Draft Sales Orders for Till Sales Too).",
		)
		self.read(order(8005, "completed", **TILL))
		self.assertIn("1 of them is a sale at the shop's till and was left out", self.note())
		self.read(order(8006))
		self.assertEqual(self.note(), "1 order read: 1 new, 0 changed.")

	def test_an_order_that_says_nothing_of_how_it_was_made_is_read_as_before(self):
		for number, said in ((8011, {}), (8012, {"created_via": ""}), (8013, {"created_via": "store-api"})):
			self.assertEqual(self.read(order(number, **said))["till"], 0)
			self.assertEqual(self.state(number).intake_state, WAITING)

	def test_a_sale_at_a_till_plugin_is_known_by_its_hidden_field(self):
		counts = self.read(
			order(8051, "completed", **PLUGIN_TILL),
			order(8052, "completed", meta_data=[{"id": 1, "key": "_IS_VITEPOS", "value": " y "}]),
			order(8053, created_via="checkout", meta_data=[{"id": 2, "key": "_is_vitepos", "value": "N"}]),
			order(8054, meta_data=[{"id": 3, "key": "_is_vitepos", "value": ""}, "not a field"]),
			order(8055, meta_data=[{"id": 4, "key": "is_vitepos", "value": "Y"}]),
		)
		self.assertEqual((counts["read"], counts["new"], counts["till"]), (5, 3, 2))
		self.assertIsNone(self.state(8051))
		self.assertIsNone(self.state(8052))
		for number in (8053, 8054, 8055):
			self.assertEqual(self.state(number).intake_state, WAITING)
		self.assertIn("2 of them are sales at the shop's till and were left out", self.note())
		self.assertEqual(till_mark(order(8051, **PLUGIN_TILL)), "_is_vitepos")
		self.assertEqual(till_mark(order(8002, **TILL)), "pos-rest-api")
		self.assertIsNone(till_mark(order(8053)))
		self.till_sales_too(1)
		self.assertEqual(self.read(order(8056, "completed", **PLUGIN_TILL))["till"], 0)
		self.assertEqual(make_sales_order(f"{self.store}-o-8056"), MADE)
		self.assertEqual(
			self.comments(self.state(8056).sales_order),
			[
				"From the store: sold at the shop's till, so the customer already has the goods; "
				"payment method Paystack, payment reference T8056."
			],
		)

	def test_ticked_a_till_sale_becomes_a_draft_that_says_the_customer_has_the_goods(self):
		self.till_sales_too(1)
		counts = self.read(
			order(8021, "completed", **TILL), order(8022, "completed", **TILL, shipping_lines=PICKUP)
		)
		self.assertEqual((counts["new"], counts["till"]), (2, 0))
		self.assertEqual(make_sales_order(f"{self.store}-o-8021"), MADE)
		self.assertEqual(make_sales_order(f"{self.store}-o-8022"), MADE)
		self.assertEqual(frappe.db.get_value("Sales Order", self.state(8021).sales_order, "docstatus"), 0)
		self.assertEqual(
			self.comments(self.state(8021).sales_order),
			[
				"From the store: sold at the shop's till, so the customer already has the goods; "
				"payment method Paystack, payment reference T8021."
			],
		)
		self.assertEqual(
			self.comments(self.state(8022).sales_order),
			[
				"From the store: sold at the shop's till, so the customer already has the goods; "
				"delivery method Local pickup; payment method Paystack, payment reference T8022."
			],
		)
		# A web order's draft says nothing of a till.
		self.read(order(8023))
		self.assertEqual(make_sales_order(f"{self.store}-o-8023"), MADE)
		self.assertEqual(
			self.comments(self.state(8023).sales_order),
			["From the store: payment method Paystack, payment reference T8023."],
		)

	def test_a_till_sale_kept_while_the_box_was_ticked_is_followed_after_it_is_unticked(self):
		self.till_sales_too(1)
		self.read(order(8031, "completed", **TILL))
		self.assertEqual(make_sales_order(f"{self.store}-o-8031"), MADE)
		self.till_sales_too(0)
		counts = self.read(order(8031, "refunded", **TILL), order(8032, "completed", **TILL))
		self.assertEqual((counts["changed"], counts["till"]), (1, 1))
		refunded = self.state(8031)
		self.assertEqual(refunded.intake_state, NEEDS_A_PERSON)
		self.assertIn(refunded.sales_order, refunded.problem)
		self.assertIsNone(self.state(8032))

	def test_a_message_about_an_order_that_is_not_wanted_keeps_nobodys_details(self):
		from cetech_commerce_bridge.woocommerce.order_messages import order_changed

		def told(number, day):
			frappe.db.set_value(CONNECTION, self.connection, "drafts_from", day)
			record = order(number, date_created_gmt="2026-11-01T10:00:00", email="ama@example.com")
			kept = inbox.record_message(
				external_instance=self.store,
				topic="order.updated",
				payload=record,
				event_id=f"old-{number}",
				business_key=f"order:{number}",
			)
			self.assertIn("ama@example.com", frappe.db.get_value(MESSAGE, kept["name"], "payload"))
			said = order_changed(
				{"name": kept["name"], "store": self.store, "topic": "order.updated", "payload": record}
			)
			self.assertIsNone(self.state(number))
			left = json.loads(frappe.db.get_value(MESSAGE, kept["name"], "payload"))
			self.assertEqual((left["id"], left["date_created_gmt"]), (number, "2026-11-01T10:00:00"))
			self.assertLessEqual(
				set(left), {"id", "number", "status", "created_via", "date_created", "date_created_gmt"}
			)
			return said.message

		self.assertIn("placed before the day", told(8051, "2026-12-01 00:00:00"))
		self.assertIn("no day is chosen", told(8052, None))

	def test_a_message_from_the_shop_about_a_till_sale_is_not_kept_either(self):
		from cetech_commerce_bridge.woocommerce.order_messages import order_changed

		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"read_orders_hourly": 1, "hourly_orders_from": "2026-01-01 00:00:00"},
		)
		sale = order(8041, "completed", date_created_gmt="2026-12-20T10:00:00", **TILL)
		kept = inbox.record_message(
			external_instance=self.store,
			topic="order.created",
			payload=sale,
			event_id="till-8041",
			business_key="order:8041",
		)
		said = order_changed(
			{"name": kept["name"], "store": self.store, "topic": "order.created", "payload": sale}
		)
		self.assertIn("Not kept: a sale at the shop's till.", said.message)
		self.assertIsNone(self.state(8041))
		# The message keeps the sale's number, its state and how it was made, and nobody's name.
		self.assertEqual(
			json.loads(frappe.db.get_value(MESSAGE, kept["name"], "payload")),
			{"id": 8041, "number": "8041", "status": "completed", "created_via": "pos-rest-api"},
		)
		# A till plugin's sale keeps its one hidden field that says so, and none of its other fields.
		sale_by_plugin = order(8043, "completed", date_created_gmt="2026-12-20T10:00:00", **PLUGIN_TILL)
		kept = inbox.record_message(
			external_instance=self.store,
			topic="order.created",
			payload=sale_by_plugin,
			event_id="till-8043",
			business_key="order:8043",
		)
		said = order_changed(
			{"name": kept["name"], "store": self.store, "topic": "order.created", "payload": sale_by_plugin}
		)
		self.assertIn("Not kept: a sale at the shop's till.", said.message)
		self.assertIsNone(self.state(8043))
		reduced = json.loads(frappe.db.get_value(MESSAGE, kept["name"], "payload"))
		self.assertEqual(
			reduced,
			{
				"id": 8043,
				"number": "8043",
				"status": "completed",
				"created_via": "",
				"meta_data": [{"key": "_is_vitepos", "value": "Y"}],
			},
		)
		# What is left of the message still says it was a till sale.
		self.assertEqual(till_mark(reduced), "_is_vitepos")
		web = order(8042, date_created_gmt="2026-12-20T10:00:00", created_via="checkout")
		said = order_changed({"store": self.store, "topic": "order.created", "payload": web})
		self.assertIn("Order kept (new).", said.message)
		self.assertEqual(self.state(8042).intake_state, MADE)
		self.till_sales_too(1)
		said = order_changed({"store": self.store, "topic": "order.updated", "payload": sale})
		self.assertIn("Order kept (new).", said.message)
		self.assertEqual(self.state(8041).intake_state, MADE)
