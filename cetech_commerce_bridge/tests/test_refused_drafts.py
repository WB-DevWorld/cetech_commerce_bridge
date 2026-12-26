# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A draft Sales Order that ERPNext refuses (24 Dec 2026): that order waits for a person with ERPNext's
reason, nothing half-made is kept, and the orders after it still get their drafts. No store is reached."""

from unittest.mock import patch

import frappe
from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa.order_messages import order_changed
from cetech_commerce_bridge.receiving import OUTCOME_HANDLED
from cetech_commerce_bridge.tests.test_medusa import CONNECTION, OrderCase
from cetech_commerce_bridge.tests.test_medusa_webhooks import WebhookCase
from cetech_commerce_bridge.tests.test_orders import OrdersCase, Shop, order
from cetech_commerce_bridge.woocommerce import orders as woo_orders
from cetech_commerce_bridge.woocommerce.order_messages import order_changed as woo_order_changed

REASON = "Row 1: the rate is below the lowest price for <b>Drill</b>."
ERROR_LOG = "Store app: draft Sales Order not made"


def refusing(number, when="insert", error=None):
	"""ERPNext refuses the Sales Order of this store order: as it is made, or at the save after it."""
	validate = SalesOrder.validate

	def check(doc, *args, **kwargs):
		if str(number) in str(doc.po_no) and (when == "insert") == bool(doc.is_new()):
			if error:
				raise error
			frappe.throw(REASON)
		return validate(doc, *args, **kwargs)

	return patch.object(SalesOrder, "validate", check)


def left_behind():
	return {kind: frappe.db.count(kind) for kind in ("Sales Order", "Customer", "Contact", "Address")}


class TestMedusaRefused(OrderCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"read_orders_hourly": 1, "hourly_orders_from": "2026-12-01 00:00:00"},
		)
		self.order("order_BAD", paint=False)
		self.order("order_GOOD", paint=False)["created_at"] = "2026-12-14T10:00:00.000Z"

	def run_hour(self):
		return medusa_orders.read_and_make(self.store.name, commit=False)

	def test_a_refused_order_waits_for_a_person_and_the_next_one_gets_its_draft(self):
		with refusing("order 7"):
			counts = self.run_hour()
		self.assertEqual((counts["made"], counts["needs_a_person"]), (1, 1))
		[bad], [good] = self.parts("order_BAD"), self.parts("order_GOOD")
		self.assertEqual((bad.intake_state, bad.sales_order), (medusa_orders.NEEDS_A_PERSON, None))
		self.assertIn("Row 1: the rate is below the lowest price for Drill.", bad.problem)
		self.assertEqual(good.intake_state, medusa_orders.MADE)
		self.assertTrue(good.sales_order)
		self.assertTrue(frappe.db.exists("Error Log", {"method": ("like", f"%{ERROR_LOG}%")}))

	def test_an_order_changed_by_another_at_the_same_moment_does_not_stop_the_reading(self):
		"""Two readings, or a reading and a person, at one order: MariaDB refuses the later one."""
		busy = frappe.QueryDeadlockError(1020, "Record has changed since last read")
		keep, make = medusa_orders.keep_part, medusa_orders.make_sales_order
		tries = {"kept": 0, "made": 0}

		def keep_part(store, record, part):
			tries["kept"] += 1
			if tries["kept"] == 1:
				raise busy
			return keep(store, record, part)

		def make_sales_order(name):
			tries["made"] += 1
			if tries["made"] == 1:
				raise busy
			return make(name)

		with (
			patch.object(medusa_orders, "keep_part", side_effect=keep_part),
			patch.object(medusa_orders, "make_sales_order", side_effect=make_sales_order),
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback") as undone,
		):
			counts = medusa_orders.read_and_make(self.store.name)
		self.assertEqual((counts["read"], counts["new"], counts["made"]), (2, 2, 1))
		self.assertEqual(undone.call_count, 2)
		# The one passed over waits, and the next reading makes its draft.
		self.assertEqual(self.run_hour()["made"], 1)

	def other_goods(self):
		"""The second order sells the paint, so what is wrong with the drill is not wrong with it."""
		self.medusa.orders[1]["items"][0]["variant_sku"] = self.paint

	def assert_only_the_first_waits(self, *words):
		counts = self.run_hour()
		self.assertEqual((counts["made"], counts["needs_a_person"]), (1, 1))
		[bad], [good] = self.parts("order_BAD"), self.parts("order_GOOD")
		self.assertEqual((bad.intake_state, bad.sales_order), (medusa_orders.NEEDS_A_PERSON, None))
		for word in words:
			self.assertIn(word, bad.problem)
		self.assertEqual(good.intake_state, medusa_orders.MADE)

	def test_a_disabled_item_as_erpnext_refuses_it(self):
		self.other_goods()
		frappe.db.set_value("Item", self.drill, "disabled", 1)
		frappe.clear_document_cache("Item", self.drill)
		self.assert_only_the_first_waits(self.drill, "disabled")

	def test_a_price_below_its_floor_as_the_pim_refuses_it(self):
		self.other_goods()
		settings = "ItemProduct Pricing Settings"
		frappe.db.set_single_value(settings, "enforcement", "Refuse")
		frappe.clear_document_cache(settings, settings)
		self.addCleanup(frappe.clear_document_cache, settings, settings)
		floor = frappe.new_doc("Price Floor")
		floor.update({"item_code": self.drill, "floor_price": 400, "floor_before_vat": 400})
		floor.db_insert()
		self.assert_only_the_first_waits("below its floor", "Use a price at or above the floor")

	def test_a_second_round_makes_nothing_twice(self):
		with refusing("order 7"):
			self.run_hour()
			before = left_behind(), self.parts("order_BAD"), self.parts("order_GOOD")
			counts = self.run_hour()
		self.assertEqual((counts["made"], counts["needs_a_person"], counts["new"]), (0, 0, 0))
		self.assertEqual((left_behind(), self.parts("order_BAD"), self.parts("order_GOOD")), before)

	def test_nothing_half_made_is_kept(self):
		medusa_orders.read_orders(self.store.name, commit=False)
		[bad] = self.parts("order_BAD")
		for when in ("insert", "save"):
			before = left_behind()
			messages = len(frappe.local.message_log)
			with self.subTest(when), refusing("order 7", when):
				self.assertEqual(medusa_orders.make_sales_order(bad.name), medusa_orders.NEEDS_A_PERSON)
			self.assertEqual(left_behind(), before)
			self.assertEqual(len(frappe.local.message_log), messages)

	def test_once_put_right_a_person_makes_the_draft(self):
		with refusing("order 7"):
			self.run_hour()
		[bad] = self.parts("order_BAD")
		# The next reading leaves it to the person.
		self.assertEqual(self.run_hour()["made"], 0)
		self.assertEqual(medusa_orders.make_sales_order(bad.name), medusa_orders.MADE)
		[bad] = self.parts("order_BAD")
		self.assertFalse(bad.problem)

	def test_a_passing_trouble_of_the_database_is_not_put_on_a_person(self):
		medusa_orders.read_orders(self.store.name, commit=False)
		[bad] = self.parts("order_BAD")
		for trouble in (frappe.QueryDeadlockError("deadlock"), frappe.QueryTimeoutError("lock wait")):
			with refusing("order 7", error=trouble), self.assertRaises(type(trouble)):
				medusa_orders.make_sales_order(bad.name)


class TestMedusaMessageRefused(WebhookCase):
	def test_an_order_that_came_by_message_is_kept_though_its_draft_was_refused(self):
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"read_orders_hourly": 1, "hourly_orders_from": "2026-12-01 00:00:00"},
		)
		self.order(paint=False)
		message = self.message()
		with refusing("order 7"):
			result = order_changed(message)
		self.assertEqual(result.outcome, OUTCOME_HANDLED)
		[part] = self.parts()
		self.assertEqual(part.intake_state, medusa_orders.NEEDS_A_PERSON)


class TestWooCommerceMessageRefused(OrdersCase):
	def test_an_order_that_came_by_message_is_kept_though_its_draft_was_refused(self):
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"read_orders_hourly": 1, "hourly_orders_from": "2026-11-19 00:00:00"},
		)
		message = {"store": self.store, "topic": "order.created", "payload": order(7703)}
		with refusing(7703):
			result = woo_order_changed(message)
		self.assertEqual(result.outcome, OUTCOME_HANDLED)
		self.assertEqual(self.state(7703).intake_state, woo_orders.NEEDS_A_PERSON)


class TestWooCommerceRefused(OrdersCase):
	def test_a_refused_order_waits_for_a_person_and_the_next_one_gets_its_draft(self):
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"read_orders_hourly": 1, "hourly_orders_from": "2026-11-19 00:00:00"},
		)
		bad = order(7701, email="new@example.com")
		good = order(7702, date_created_gmt="2026-11-20T09:00:00")
		with refusing(7701):
			counts = woo_orders.read_and_make(self.store, client=Shop([bad, good]), commit=False)
		self.assertEqual((counts["made"], counts["needs_a_person"]), (1, 1))
		state = self.state(7701)
		self.assertEqual((state.intake_state, state.sales_order), (woo_orders.NEEDS_A_PERSON, None))
		self.assertIn("Row 1: the rate is below the lowest price for Drill.", state.problem)
		self.assertFalse(frappe.db.exists("Contact Email", {"email_id": "new@example.com"}))
		self.assertEqual(self.state(7702).intake_state, woo_orders.MADE)
