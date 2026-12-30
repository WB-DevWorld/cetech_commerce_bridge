# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A draft Sales Order that ERPNext refuses (24 Dec 2026): that order waits for a person with ERPNext's
reason, nothing half-made is kept, and the orders after it still get their drafts. No store is reached."""

from unittest.mock import patch

import frappe
from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.commerce_bridge.doctype.bridge_store_order.bridge_store_order import (
	BridgeStoreOrder,
)
from cetech_commerce_bridge.guided import orders as guided_orders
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
ORDER = "Bridge Store Order"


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


class TestAnOrderThatCannotBeKept(OrdersCase):
	"""ERPNext refuses to keep one order when it is read (28 Dec 2026): that order says so by itself, and the
	orders after it are read."""

	def refusing_to_keep(self, *numbers):
		insert, save = BridgeStoreOrder.insert, BridgeStoreOrder.save

		def check(doc):
			# The bare record of an order set aside has no currency, and is kept.
			if doc.currency and doc.store_order_id in [str(number) for number in numbers]:
				frappe.throw("The field Payment Method is too long.")

		def refuse_insert(doc, *args, **kwargs):
			check(doc)
			return insert(doc, *args, **kwargs)

		def refuse_save(doc, *args, **kwargs):
			check(doc)
			return save(doc, *args, **kwargs)

		return patch.multiple(BridgeStoreOrder, insert=refuse_insert, save=refuse_save)

	def test_the_orders_after_it_are_read_and_it_waits_with_the_reason(self):
		with self.refusing_to_keep(7801):
			counts = self.read(order(7801), order(7802))
		self.assertEqual((counts["read"], counts["new"], counts["aside"]), (2, 1, 1))
		aside = frappe.get_doc(ORDER, f"{self.store}-o-7801")
		self.assertEqual((aside.intake_state, aside.order_number), (woo_orders.NEEDS_A_PERSON, "7801"))
		self.assertIn("The field Payment Method is too long.", aside.problem)
		# Nothing about the customer stands on it: it only says that the order is there.
		self.assertFalse(aside.customer_name or aside.customer_email or aside.store_record)
		self.assertEqual(self.state(7802).intake_state, woo_orders.WAITING)
		note = frappe.db.get_value(CONNECTION, self.connection, "last_orders_note")
		self.assertIn(
			"ERPNext could not take over 1 of them as the shop has it (Store Orders, State Needs a Person).",
			note,
		)
		self.assertTrue(frappe.db.get_value(CONNECTION, self.connection, "orders_read_until"))
		# Pressing for its draft before it is corrected makes nothing of the bare record.
		self.assertEqual(woo_orders.make_sales_order(aside.name), woo_orders.NEEDS_A_PERSON)
		self.assertFalse(self.state(7801).sales_order)

	def test_its_page_leads_to_the_order_in_the_shop(self):
		with self.refusing_to_keep(7808):
			self.read(order(7808))
		aside = frappe.get_doc(ORDER, f"{self.store}-o-7808")
		card = simple.next_step(aside, [])
		self.assertEqual(card["title"], "The shop's order could not be taken over")
		self.assertIn("The field Payment Method is too long.", card["why"])
		self.assertEqual(
			[button["label"] for button in card["buttons"]],
			["Open this order in the shop", "Read the order from the shop again", "Dealt With by Hand"],
		)
		self.assertEqual(guided_orders.todo(aside)["words"], card["title"])
		# The page opens although nothing of the order is known yet.
		page = simple.order(aside.name)
		self.assertEqual((page["lines"], page["total"], page["path"]["total"]), ([], None, None))
		self.assertNotIn("None", str(page["path"]["did"]))

	def test_once_corrected_it_gets_its_draft_like_any_other(self):
		with self.refusing_to_keep(7803):
			self.read(order(7803))
			self.read(order(7803))
		self.assertEqual(frappe.db.count(ORDER, {"store_order_id": "7803"}), 1)
		self.read(order(7803))
		state = self.state(7803)
		self.assertEqual((state.intake_state, state.problem), (woo_orders.WAITING, None))
		self.assertEqual(woo_orders.make_sales_order(f"{self.store}-o-7803"), woo_orders.MADE)

	def test_dealt_with_by_hand_stays_so(self):
		with self.refusing_to_keep(7804):
			self.read(order(7804))
		frappe.db.set_value(ORDER, f"{self.store}-o-7804", "intake_state", woo_orders.DEALT_WITH)
		self.read(order(7804))
		self.assertEqual(self.state(7804).intake_state, woo_orders.DEALT_WITH)

	def test_a_change_that_cannot_be_kept_leaves_what_was_kept(self):
		self.read(order(7805))
		with self.refusing_to_keep(7805):
			self.read(order(7805, status="completed"))
		kept = frappe.get_doc(ORDER, f"{self.store}-o-7805")
		self.assertEqual((kept.store_status, kept.total), ("processing", 250))
		self.assertEqual(kept.intake_state, woo_orders.NEEDS_A_PERSON)

	def test_a_message_about_it_is_taken_too(self):
		with self.refusing_to_keep(7806):
			result = woo_order_changed(
				{"store": self.store, "topic": "order.created", "payload": order(7806)}
			)
		self.assertEqual(result.outcome, OUTCOME_HANDLED)
		self.assertIn("could not take over", result.message)
		self.assertEqual(self.state(7806).intake_state, woo_orders.NEEDS_A_PERSON)

	def test_another_at_the_same_moment_is_no_refusal(self):
		busy = frappe.QueryDeadlockError(1020, "Record has changed since last read")
		with patch.object(woo_orders, "keep_order", side_effect=busy):
			with self.assertRaises(frappe.QueryDeadlockError):
				self.read(order(7807))


class TestAMedusaOrderThatCannotBeKept(OrderCase):
	def test_the_orders_after_it_are_read_and_it_gets_its_draft_once_it_can_be_kept(self):
		self.order("order_BAD", paint=False)
		self.order("order_GOOD", paint=False)
		insert = BridgeStoreOrder.insert

		def refuse(doc, *args, **kwargs):
			if doc.currency and doc.store_order_id == "order_BAD":
				frappe.throw("The field Payment Method is too long.")
			return insert(doc, *args, **kwargs)

		with patch.object(BridgeStoreOrder, "insert", refuse):
			counts = medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual((counts["new"], counts["aside"]), (1, 1))
		[aside] = self.parts("order_BAD")
		self.assertEqual(aside.intake_state, medusa_orders.NEEDS_A_PERSON)
		self.assertIn("The field Payment Method is too long.", aside.problem)
		self.assertEqual(medusa_orders.make_sales_order(aside.name), medusa_orders.NEEDS_A_PERSON)
		medusa_orders.read_orders(self.store.name, commit=False)
		[kept] = self.parts("order_BAD")
		self.assertEqual((kept.intake_state, kept.problem), (medusa_orders.WAITING, None))
		self.assertEqual(medusa_orders.make_sales_order(kept.name), medusa_orders.MADE)
