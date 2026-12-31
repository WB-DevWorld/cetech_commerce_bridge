# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order the customer collects: Ready to Collect, its last day and the hand-over (collection.py, D79).

No shop is reached: the stand-ins of the order and Delivery Engine tests answer, and the engine's
stand-in is given the steps of a pick-up as the engine team wrote them (awaiting_fulfilment,
processing, ready_for_collection, collected; CETECH-ERPNext issue 205) and names the last day to
collect in ``collect_by``. Sales Orders and Delivery Notes are ERPNext's own.
"""

import json
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_user
from frappe.utils import add_days, getdate, nowdate

from cetech_commerce_bridge import collection, simple
from cetech_commerce_bridge.sending import CANCELLED, CHANGE, NEEDS_ATTENTION, SENT, WAITING
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import test_engine_progress
from cetech_commerce_bridge.tests.test_engine_progress import EngineCase
from cetech_commerce_bridge.tests.test_orders import CONNECTION, order
from cetech_commerce_bridge.woocommerce import engine_progress
from cetech_commerce_bridge.woocommerce.orders import MADE, ORDER, make_sales_order

LOCAL_PICKUP = [{"method_id": "local_pickup", "method_title": "Collect at the shop", "total": "0.00"}]
FLAT_RATE = [{"method_id": "flat_rate", "method_title": "Delivery", "total": "0.00"}]
PICK_UP_STEPS = {
	"processing": ("dispatched", "ready_for_collection"),
	"ready_for_collection": ("collected",),
}


def engine_says(*choices):
	"""An order's meta data as the Delivery Engine writes it: one group for each choice."""
	groups = [{"group_id": f"g{index}", "fulfilment_choice": choice} for index, choice in enumerate(choices)]
	return [{"id": 10, "key": "_cetech_de_delivery_quote_snapshot", "value": json.dumps({"groups": groups})}]


def as_user(user, work, *args, **kwargs):
	frappe.set_user(user.name)
	try:
		return work(*args, **kwargs)
	finally:
		frappe.set_user("Administrator")


class CollectCase(EngineCase):
	def setUp(self):
		super().setUp()
		# The Delivery Engine's switch is off unless a test turns it on: the press works without it.
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 0)
		steps = patch.dict(test_engine_progress.NEXT, PICK_UP_STEPS)
		steps.start()
		self.addCleanup(steps.stop)
		self.sales = make_user("collect.sales@example.test", "Sales User")
		self.manager = make_user("collect.pim@example.test", "PIM Manager")
		self.stock = make_user("collect.stock@example.test", "Stock User")
		self.accounts = make_user("collect.accounts@example.test", "Accounts User")

	def name(self, number):
		return f"{self.store}-o-{number}"

	def kept_order(self, number, quantity=4, price=10, fee=0, **extra):
		"""A paid order read from the shop, with its draft Sales Order. Returns the draft. ``fee``: what the
		shop took for the delivery, on top of the goods."""
		extra.setdefault("shipping_lines", LOCAL_PICKUP)
		self.read(
			order(
				number,
				total=f"{quantity * price + fee}.00",
				shipping_total=f"{fee}.00",
				lines=[
					{
						"name": "Progress Rope",
						"product_id": 950,
						"variation_id": 0,
						"quantity": quantity,
						"total": f"{quantity * price}.00",
						"sku": "PROG-ROPE",
					}
				],
				**extra,
			)
		)
		self.assertEqual(make_sales_order(self.name(number)), MADE)
		return frappe.get_doc("Sales Order", self.kept(number).sales_order)

	def pick_up(self, number, quantity=4, **extra):
		"""The same with its Sales Order submitted: goods held for the customer."""
		sales_order = self.kept_order(number, quantity, **extra)
		sales_order.submit()
		return sales_order

	def press(self, number, user=None):
		return as_user(user or self.sales, collection.ready_to_collect, self.name(number))

	def every_change(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store},
			fields=["name", "status", "operation", "payload", "business_key", "last_error"],
			order_by="creation asc",
		)

	def collect_changes(self):
		return [
			change
			for change in self.engine_changes()
			if json.loads(change.payload)["target"] in engine_progress.PICKUP_TARGETS
		]


class TestWhatTheShopSays(CollectCase):
	def says(self, number, **extra):
		self.read(order(number, **extra))
		return collection.is_pick_up(self.kept(number))

	def test_an_order_is_a_pick_up_only_when_the_shops_record_says_so_for_all_of_it(self):
		self.assertTrue(self.says(5001, shipping_lines=LOCAL_PICKUP))
		self.assertTrue(self.says(5002, shipping_lines=[{"method_id": "pickup_location:0"}]))
		self.assertTrue(self.says(5003, meta_data=engine_says("store_pickup")))
		self.assertTrue(self.says(5004, meta_data=engine_says("store_pickup", "store_pickup")))

	def test_an_order_that_does_not_say_or_goes_in_part_each_way_is_never_guessed_at(self):
		self.assertFalse(self.says(5011))
		self.assertFalse(self.says(5012, shipping_lines=FLAT_RATE))
		self.assertFalse(self.says(5013, shipping_lines=[*LOCAL_PICKUP, *FLAT_RATE]))
		self.assertFalse(self.says(5014, meta_data=engine_says("delivery")))
		self.assertFalse(self.says(5015, meta_data=engine_says("delivery", "store_pickup")))
		# The Delivery Engine's word counts before the shipping line's.
		self.assertFalse(self.says(5016, meta_data=engine_says("delivery"), shipping_lines=LOCAL_PICKUP))


class TestThePress(CollectCase):
	def test_it_writes_who_and_when_and_no_last_day_while_the_shop_keeps_none(self):
		sales_order = self.pick_up(5101)
		answer = self.press(5101)
		kept = self.kept(5101)
		self.assertEqual(kept.ready_to_collect_by, self.sales.name)
		self.assertEqual(getdate(kept.ready_to_collect_on), getdate(nowdate()))
		self.assertIsNone(kept.collect_by)
		self.assertIsNone(answer["collect_by"])
		self.assertIn("keeps no last day", answer["message"])
		# Nothing about the Sales Order changed, and nothing was listed for any shop.
		sales_order.reload()
		self.assertEqual((sales_order.docstatus, sales_order.per_delivered), (1, 0))
		self.assertEqual(self.every_change(), [])

	def test_the_last_day_is_the_ready_day_plus_the_shops_days(self):
		frappe.db.set_value(CONNECTION, self.connection, "days_kept_for_collection", 5)
		self.pick_up(5102)
		answer = self.press(5102)
		last_day = add_days(getdate(nowdate()), 5)
		self.assertEqual(self.kept(5102).collect_by, last_day)
		self.assertEqual(answer["collect_by"], str(last_day))
		# Changing the shop's days later does not move a day already said.
		frappe.db.set_value(CONNECTION, self.connection, "days_kept_for_collection", 9)
		self.assertEqual(self.kept(5102).collect_by, last_day)

	def test_the_days_cannot_be_below_nought_and_start_empty(self):
		connection = frappe.get_doc(CONNECTION, self.connection)
		self.assertFalse(connection.days_kept_for_collection)
		connection.days_kept_for_collection = -1
		self.assertRaises(frappe.ValidationError, connection.save, ignore_permissions=True)

	def test_an_order_that_is_delivered_is_refused_and_nothing_is_written(self):
		self.pick_up(5103, shipping_lines=FLAT_RATE)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.press(5103)
		self.assertIn("does not say that the customer collects", str(refused.exception))
		self.assertIsNone(self.kept(5103).ready_to_collect_on)
		self.assertIsNone(collection.standing(self.kept(5103)))

	def test_an_order_cancelled_at_the_shop_is_not_said_to_be_made_ready_later(self):
		self.read(order(5114, status="cancelled", date_paid_gmt=None, shipping_lines=LOCAL_PICKUP))
		kept = self.kept(5114)
		self.assertEqual(kept.intake_state, "Not for ERPNext")
		standing = collection.standing(kept)
		self.assertEqual((standing["words"], standing["open"], standing["offer"]), (None, False, False))

	def test_a_draft_sales_order_holds_no_goods_so_the_press_waits_for_the_submit(self):
		sales_order = self.kept_order(5104)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.press(5104)
		self.assertIn("still a draft", str(refused.exception))
		self.assertIsNone(self.kept(5104).ready_to_collect_on)
		sales_order.submit()
		self.press(5104)
		self.assertTrue(self.kept(5104).ready_to_collect_on)

	def test_a_cancelled_or_closed_or_delivered_sales_order_is_refused(self):
		closed = self.pick_up(5105)
		closed.update_status("Closed")
		with self.assertRaises(frappe.ValidationError) as refused:
			self.press(5105)
		self.assertIn("on hold or closed", str(refused.exception))
		cancelled = self.pick_up(5106)
		cancelled.cancel()
		with self.assertRaises(frappe.ValidationError) as refused:
			self.press(5106)
		self.assertIn("was cancelled", str(refused.exception))
		self.deliver(self.pick_up(5107))
		with self.assertRaises(frappe.ValidationError) as refused:
			self.press(5107)
		self.assertIn("already been handed over", str(refused.exception))

	def test_a_second_press_is_refused(self):
		self.pick_up(5108)
		self.press(5108)
		first = self.kept(5108).ready_to_collect_on
		with self.assertRaises(frappe.ValidationError) as refused:
			self.press(5108)
		self.assertIn("already marked ready", str(refused.exception))
		self.assertEqual(self.kept(5108).ready_to_collect_on, first)

	def test_who_may_press(self):
		self.pick_up(5109)
		# Reads the store order, but may neither write a Sales Order nor make a Delivery Note.
		with self.assertRaises(frappe.PermissionError) as refused:
			self.press(5109, self.manager)
		self.assertIn("Ask someone with the Sales User or the Stock User role", str(refused.exception))
		# May not read a store order at all, and does not pack either.
		self.assertRaises(frappe.PermissionError, self.press, 5109, self.accounts)
		self.assertIsNone(self.kept(5109).ready_to_collect_on)
		self.assertFalse(as_user(self.manager, collection.standing, self.kept(5109))["offer"])
		self.assertFalse(as_user(self.accounts, collection.may_press, self.kept(5109)))
		self.assertTrue(as_user(self.sales, collection.standing, self.kept(5109))["offer"])
		self.press(5109, self.sales)
		self.assertEqual(self.kept(5109).ready_to_collect_by, self.sales.name)

	def test_whoever_packs_the_order_may_press_by_its_sales_order(self):
		"""The owner, 26 Dec 2026: "any of them should be able to do it" (D79 point 7)."""
		sales_order = self.pick_up(5112)
		# A storekeeper may not read the store order, and reads its Sales Order.
		self.assertFalse(as_user(self.stock, frappe.has_permission, ORDER, "read", self.name(5112)))
		self.assertTrue(as_user(self.stock, collection.packs, self.kept(5112)))
		self.assertTrue(as_user(self.stock, collection.may_press, self.kept(5112)))
		self.assertTrue(as_user(self.stock, collection.standing, self.kept(5112))["offer"])
		answer = as_user(self.stock, collection.ready_to_collect, sales_order=sales_order.name)
		self.assertIn("Ready to collect.", answer["message"])
		kept = self.kept(5112)
		self.assertEqual(kept.ready_to_collect_by, self.stock.name)
		self.assertTrue(kept.ready_to_collect_on)
		# No stock moved and the Sales Order is as it was.
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order.name, "per_delivered"), 0)
		# And it may take it back the same way.
		self.assertTrue(as_user(self.stock, collection.standing, self.kept(5112))["take_back"])
		as_user(self.stock, collection.not_ready_after_all, sales_order=sales_order.name)
		self.assertIsNone(self.kept(5112).ready_to_collect_on)

	def test_a_press_names_an_order_of_a_shop_that_the_login_may_reach(self):
		sales_order = self.pick_up(5113)
		# Nothing named.
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.stock, collection.ready_to_collect)
		self.assertIn("Say which order this is for", str(refused.exception))
		# A Sales Order that no order of a shop stands behind.
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.stock, collection.ready_to_collect, sales_order="SAL-ORD-NOT-THERE")
		self.assertIn("No order of a shop was found for this Sales Order", str(refused.exception))
		# A login that reads the Sales Order, neither packs nor reads the store order: Frappe's own refusal.
		self.assertRaises(
			frappe.PermissionError,
			as_user,
			self.accounts,
			collection.ready_to_collect,
			sales_order=sales_order.name,
		)
		self.assertIsNone(self.kept(5113).ready_to_collect_on)

	def test_the_hand_over_is_the_delivery_note_with_or_without_a_press(self):
		pressed = self.pick_up(5110)
		self.press(5110)
		self.deliver(pressed)
		self.assertEqual(frappe.db.get_value("Sales Order", pressed.name, "per_delivered"), 100)
		standing = collection.standing(self.kept(5110))
		self.assertFalse(standing["waits"])
		self.assertIn("has been handed over", standing["words"])
		# An order nobody made ready is handed over just the same.
		plain = self.pick_up(5111)
		self.deliver(plain)
		self.assertEqual(frappe.db.get_value("Sales Order", plain.name, "per_delivered"), 100)
		self.assertIsNone(self.kept(5111).ready_to_collect_on)


class TestTellingTheDeliveryEngine(CollectCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 1)

	def test_ready_at_the_press_and_collected_at_the_delivery_note(self):
		self.engine.add(5201, 61, choice="store_pickup")
		sales_order = self.pick_up(5201, meta_data=engine_says("store_pickup"))
		self.press(5201)
		[ready] = self.collect_changes()
		payload = json.loads(ready.payload)
		self.assertEqual((payload["target"], payload["order_id"]), ("ready_for_collection", 5201))
		self.assertNotIn("collect_by", payload)
		self.assertEqual(self.engine.writes, [])
		self.assertEqual(process_change(ready.name, commit=False), "sent")
		self.assertEqual(self.engine.shipments[61]["status"], "ready_for_collection")
		self.deliver(sales_order)
		[_ready, collected] = self.collect_changes()
		self.assertEqual(json.loads(collected.payload)["target"], "collected")
		self.send_all()
		self.assertEqual(self.engine.shipments[61]["status"], "collected")
		sent = [(path, body["status"], body["expected_status"]) for path, body, _key in self.engine.writes]
		self.assertEqual(
			sent,
			[
				("shipments/61/status", "processing", "awaiting_fulfilment"),
				("shipments/61/status", "ready_for_collection", "processing"),
				("shipments/61/status", "collected", "ready_for_collection"),
			],
		)
		# Each step had a key of its own, and a second try does nothing twice.
		self.assertEqual(len({key for _path, _body, key in self.engine.writes}), 3)

	def test_with_the_switch_off_the_press_lists_nothing_and_the_delivery_note_tells_nothing(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 0)
		self.engine.add(5202, 62, choice="store_pickup")
		sales_order = self.pick_up(5202, meta_data=engine_says("store_pickup"))
		self.press(5202)
		self.deliver(sales_order)
		self.assertEqual(self.every_change(), [])
		self.assertEqual(self.engine.writes, [])

	def test_a_pick_up_nobody_made_ready_stays_with_the_shop_as_before(self):
		self.engine.add(5203, 63, choice="store_pickup")
		self.deliver(self.pick_up(5203, meta_data=engine_says("store_pickup")))
		self.assertEqual(self.collect_changes(), [])
		self.send_all()
		self.assertEqual(self.engine.writes, [])
		self.assertEqual(self.engine.shipments[63]["status"], "awaiting_fulfilment")

	def test_a_delivery_is_never_moved_to_a_pick_ups_step(self):
		self.assertIsNone(engine_progress.steps("dispatched", "ready_for_collection"))
		self.assertIsNone(engine_progress.steps("out_for_delivery", "collected"))
		self.assertIsNone(engine_progress.steps("ready_for_collection", "delivered"))
		self.assertEqual(
			engine_progress.steps("awaiting_fulfilment", "ready_for_collection"),
			["processing", "ready_for_collection"],
		)
		self.assertEqual(engine_progress.steps("collected", "ready_for_collection"), [])
		# The engine holds a delivery for this order: the change says so and writes nothing.
		self.engine.add(5204, 64, choice="delivery")
		self.pick_up(5204)
		self.press(5204)
		[ready] = self.collect_changes()
		self.assertEqual(process_change(ready.name, commit=False), "sent")
		self.assertEqual(self.engine.writes, [])
		self.assertEqual(self.engine.shipments[64]["status"], "awaiting_fulfilment")

	def test_part_of_it_handed_over_tells_nothing_until_the_last_of_it(self):
		self.engine.add(5205, 65, choice="store_pickup")
		sales_order = self.pick_up(5205, meta_data=engine_says("store_pickup"))
		self.press(5205)
		self.deliver(sales_order, quantity=1)
		self.assertEqual(len(self.collect_changes()), 1)
		self.assertTrue(collection.standing(self.kept(5205))["waits"])
		self.deliver(sales_order)
		self.assertEqual([json.loads(c.payload)["target"] for c in self.collect_changes()][-1], "collected")

	def test_a_step_the_engine_refuses_stays_on_the_list_in_words(self):
		# An engine that does not know the steps of a pick-up.
		with patch.dict(test_engine_progress.NEXT, {"processing": ("dispatched",)}):
			self.engine.add(5206, 66, choice="store_pickup")
			self.pick_up(5206, meta_data=engine_says("store_pickup"))
			self.press(5206)
			[ready] = self.collect_changes()
			process_change(ready.name, commit=False)
		self.assertNotEqual(frappe.db.get_value(CHANGE, ready.name, "status"), SENT)
		self.assertTrue(self.kept(5206).ready_to_collect_on)

	def test_a_cancelled_delivery_note_takes_collected_back_or_tells_a_person(self):
		self.engine.add(5207, 67, choice="store_pickup")
		sales_order = self.pick_up(5207, meta_data=engine_says("store_pickup"))
		self.press(5207)
		note = self.deliver(sales_order)
		note.reload()
		note.cancel()
		collected = self.collect_changes()[-1]
		self.assertEqual(collected.status, CANCELLED)
		# Once it has gone, nothing is undone at the shop: a comment says what to do.
		again = self.deliver(sales_order)
		self.send_all()
		again.reload()
		again.cancel()
		comments = frappe.get_all(
			"Comment",
			filters={"reference_doctype": ORDER, "reference_name": self.name(5207)},
			pluck="content",
		)
		self.assertTrue(any("Put its shipment right in WordPress by hand" in text for text in comments))
		self.assertEqual(self.engine.shipments[67]["status"], "collected")

	def test_a_fault_in_telling_never_stops_the_press_or_the_delivery_note(self):
		sales_order = self.pick_up(5208)
		with (
			patch.object(engine_progress, "enqueue_change", side_effect=RuntimeError("broken")),
			patch.object(frappe, "log_error") as logged,
		):
			self.press(5208)
			note = self.deliver(sales_order)
		self.assertEqual(note.docstatus, 1)
		self.assertTrue(self.kept(5208).ready_to_collect_on)
		logged.assert_called()


class TestWhatTheDeliveryEngineAnswered(CollectCase):
	"""CETECH-ERPNext issue 205, the engine team's answer of 26 Dec 2026: the word, the steps, a shop
	that does not record pick-ups, and the last day, which is the engine's to say."""

	def setUp(self):
		super().setUp()
		frappe.db.set_value(
			CONNECTION, self.connection, {"tell_engine_progress": 1, "days_kept_for_collection": 5}
		)
		self.day = add_days(getdate(nowdate()), 7)
		self.engine.collect_by = str(self.day)

	def comments(self, number):
		return frappe.get_all(
			"Comment",
			filters={"reference_doctype": ORDER, "reference_name": self.name(number)},
			pluck="content",
		)

	def test_the_last_day_is_read_from_the_engines_answer_and_none_of_our_own_is_counted(self):
		self.engine.add(5501, 81, choice="store_pickup")
		self.pick_up(5501, meta_data=engine_says("store_pickup"))
		answer = self.press(5501)
		# The shop's connection says 5 days: they are not counted for an order the engine handles.
		self.assertIsNone(answer["collect_by"])
		self.assertIsNone(self.kept(5501).collect_by)
		self.assertIn("once the shop has answered", answer["message"])
		self.assertIn("once the shop has answered", collection.standing(self.kept(5501))["words"])
		[ready] = self.collect_changes()
		self.assertNotIn("collect_by", json.loads(ready.payload))
		self.assertEqual(process_change(ready.name, commit=False), "sent")
		self.assertEqual(self.kept(5501).collect_by, self.day)
		self.assertEqual(sum("says the last day to collect is" in text for text in self.comments(5501)), 1)
		standing = collection.standing(self.kept(5501))
		self.assertIn("The last day to collect is", standing["words"])
		self.assertFalse(standing["late"])
		[row] = collection.waiting()
		self.assertEqual(getdate(row.collect_by), self.day)

	def test_late_by_the_engines_day_says_ask_the_shop_before_putting_the_goods_back(self):
		# The day is read once. Staff at the shop can move it later afterwards, so the day kept here
		# may be the earlier one (the engine team's answer of 26 Dec 2026, 07:30 UTC).
		self.engine.add(5520, 95, choice="store_pickup")
		self.pick_up(5520, meta_data=engine_says("store_pickup"))
		self.press(5520)
		self.send_all()
		frappe.db.set_value(ORDER, self.name(5520), "collect_by", add_days(nowdate(), -2))
		standing = collection.standing(self.kept(5520))
		self.assertTrue(standing["late"])
		self.assertIn("as the shop's delivery system first said", standing["words"])
		self.assertIn("ask the shop before putting the goods back", standing["words"])
		self.assertIn("Nothing happens by itself", standing["words"])
		[row] = collection.waiting()
		self.assertTrue(row.ask_the_shop)
		[listed] = as_user(self.sales, simple.orders, group="collect")["rows"]
		self.assertTrue(
			listed["why"].endswith("Ask the shop before putting the goods back: it may keep them longer.")
		)

	def test_an_order_not_yet_late_is_not_told_to_ask_the_shop(self):
		self.engine.add(5521, 96, choice="store_pickup")
		self.pick_up(5521, meta_data=engine_says("store_pickup"))
		self.press(5521)
		self.send_all()
		self.assertNotIn("ask the shop", collection.standing(self.kept(5521))["words"])
		[row] = collection.waiting()
		self.assertFalse(row.ask_the_shop)

	def test_processing_goes_first_only_where_the_shipment_has_not_had_it(self):
		self.engine.add(5502, 82, choice="store_pickup")
		self.engine.add(5503, 83, status="processing", choice="store_pickup")
		for number in (5502, 5503):
			self.pick_up(number, meta_data=engine_says("store_pickup"))
			self.press(number)
		self.send_all()
		sent = [(path, body["status"], body["expected_status"]) for path, body, _key in self.engine.writes]
		self.assertEqual(
			sent,
			[
				("shipments/82/status", "processing", "awaiting_fulfilment"),
				("shipments/82/status", "ready_for_collection", "processing"),
				("shipments/83/status", "ready_for_collection", "processing"),
			],
		)
		self.assertEqual(self.kept(5503).collect_by, self.day)

	def test_a_shipment_that_is_ready_already_gives_its_day_and_is_not_written(self):
		# Made ready in WordPress, or told at a try whose answer was lost.
		self.engine.add(5504, 84, status="ready_for_collection", choice="store_pickup")
		self.engine.shipments[84]["collect_by"] = str(self.day)
		self.pick_up(5504, meta_data=engine_says("store_pickup"))
		self.press(5504)
		self.send_all()
		self.assertEqual(self.engine.writes, [])
		self.assertEqual(self.kept(5504).collect_by, self.day)

	def test_an_engine_that_names_no_day_or_no_readable_one_leaves_none(self):
		for number, shipment, said in ((5505, 85, None), (5506, 86, "in a week"), (5507, 87, "2027-02-31")):
			self.engine.collect_by = said
			self.engine.add(number, shipment, choice="store_pickup")
			self.pick_up(number, meta_data=engine_says("store_pickup"))
			self.press(number)
			[ready] = [c for c in self.collect_changes() if json.loads(c.payload)["order_id"] == number]
			self.assertEqual(process_change(ready.name, commit=False), "sent")
			self.assertEqual(self.engine.shipments[shipment]["status"], "ready_for_collection")
			self.assertIsNone(self.kept(number).collect_by, said)
			self.assertFalse(collection.standing(self.kept(number))["late"])

	def test_of_several_pick_up_shipments_the_earliest_day_is_kept(self):
		later = add_days(self.day, 2)
		self.engine.collect_by = {88: str(later), 89: str(self.day)}
		self.engine.add(5508, 88, choice="store_pickup")
		self.engine.add(5508, 89, choice="store_pickup")
		self.pick_up(5508, meta_data=engine_says("store_pickup", "store_pickup"))
		self.press(5508)
		self.send_all()
		self.assertEqual(self.kept(5508).collect_by, self.day)

	def test_with_the_engine_not_told_no_day_is_counted_either(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 0)
		self.engine.add(5509, 90, choice="store_pickup")
		self.pick_up(5509, meta_data=engine_says("store_pickup"))
		answer = self.press(5509)
		self.assertIsNone(self.kept(5509).collect_by)
		self.assertIn("not known here", answer["message"])
		self.assertIn("not known here", collection.standing(self.kept(5509))["words"])
		self.assertEqual(self.every_change(), [])

	def test_a_shop_without_the_engine_keeps_its_own_days(self):
		self.pick_up(5510)
		answer = self.press(5510)
		last = add_days(getdate(nowdate()), 5)
		self.assertEqual(self.kept(5510).collect_by, last)
		# Written as every guided page writes a day, whatever form the site gives its dates.
		said = frappe.utils.format_date(last, "d MMM yyyy")
		self.assertIn(f"The last day to collect is {said}.", answer["message"])

	def test_a_shop_that_does_not_record_pick_ups_is_said_plainly_and_nothing_is_sent(self):
		# The engine holds the order as a pick-up and has made no shipment for it.
		self.engine.orders[5511] = [(None, "store_pickup")]
		sales_order = self.pick_up(5511, meta_data=engine_says("store_pickup"))
		self.press(5511)
		[ready] = self.collect_changes()
		process_change(ready.name, commit=False)
		ready = frappe.db.get_value(
			CHANGE, ready.name, ["status", "last_error", "next_attempt_after"], as_dict=1
		)
		# It stops for a person at once: it is not tried again by itself.
		self.assertEqual((ready.status, ready.next_attempt_after), (NEEDS_ATTENTION, None))
		self.assertIn("does not record pick-ups", ready.last_error)
		# Kept whole on the send list, with the step that settles it.
		self.assertTrue(ready.last_error.endswith("then Cancel this change."), ready.last_error)
		self.assertIn("Nothing was sent", ready.last_error)
		self.assertEqual(self.engine.writes, [])
		self.assertEqual(sum("does not record pick-ups" in text for text in self.comments(5511)), 1)
		# The order stays ready here, and its page says what to do.
		kept = self.kept(5511)
		self.assertTrue(kept.ready_to_collect_on)
		self.assertIsNone(kept.collect_by)
		words = as_user(self.sales, simple.order, self.name(5511))["next"]["why"]
		self.assertIn("does not record pick-ups", words)
		self.assertIn("Tell the customer yourself", words)
		# The hand-over has nothing to tell either, and asks nothing more of anyone.
		self.deliver(sales_order)
		collected = self.collect_changes()[-1]
		self.assertEqual(process_change(collected.name, commit=False), "sent")
		self.assertEqual(self.engine.writes, [])
		self.assertEqual(sum("does not record pick-ups" in text for text in self.comments(5511)), 1)

	def test_a_delivery_with_no_shipment_yet_is_still_tried_again(self):
		self.engine.orders[5512] = [(None, "delivery")]
		self.deliver(self.pick_up(5512, shipping_lines=FLAT_RATE))
		self.send_all()
		[change] = self.engine_changes()
		self.assertNotIn(change.status, (SENT, NEEDS_ATTENTION))

	def test_a_day_that_comes_for_an_order_no_longer_marked_ready_is_not_kept(self):
		self.engine.add(5513, 91, choice="store_pickup")
		self.pick_up(5513, meta_data=engine_says("store_pickup"))
		self.assertIsNone(collection.keep_last_day(self.name(5513), [str(self.day)]))
		self.assertIsNone(self.kept(5513).collect_by)
		self.press(5513)
		self.assertEqual(collection.keep_last_day(self.name(5513), [None, "soon", str(self.day)]), self.day)
		self.assertEqual(self.kept(5513).collect_by, self.day)
		# The same day once more says nothing twice.
		collection.keep_last_day(self.name(5513), [str(self.day)])
		self.assertEqual(sum("says the last day to collect is" in text for text in self.comments(5513)), 1)


class TestNotReadyAfterAll(CollectCase):
	"""Whoever may press Ready to Collect can take it back, while the goods are not handed over and no
	shop was told."""

	def take_back(self, number, user=None):
		return as_user(user or self.sales, collection.not_ready_after_all, self.name(number))

	def comments(self, number):
		return frappe.get_all(
			"Comment",
			filters={"reference_doctype": ORDER, "reference_name": self.name(number)},
			pluck="content",
		)

	def test_it_is_taken_back_and_the_order_can_be_made_ready_again(self):
		frappe.db.set_value(CONNECTION, self.connection, "days_kept_for_collection", 5)
		sales_order = self.pick_up(5601)
		self.press(5601)
		self.assertTrue(collection.standing(self.kept(5601))["waits"])
		answer = self.take_back(5601)
		self.assertIn("no longer marked ready to collect", answer["message"])
		kept = self.kept(5601)
		self.assertEqual(
			(kept.ready_to_collect_on, kept.ready_to_collect_by, kept.collect_by), (None, None, None)
		)
		self.assertTrue(any("no longer marked ready to collect" in text for text in self.comments(5601)))
		self.assertEqual(collection.waiting(), [])
		# Nothing else moved: the Sales Order still holds the goods, and no shop was told anything.
		sales_order.reload()
		self.assertEqual((sales_order.docstatus, sales_order.per_delivered), (1, 0))
		self.assertEqual(self.every_change(), [])
		standing = as_user(self.sales, collection.standing, self.kept(5601))
		self.assertTrue(standing["offer"])
		self.assertFalse(standing["take_back"])
		self.press(5601)
		self.assertEqual(self.kept(5601).collect_by, add_days(getdate(nowdate()), 5))

	def test_who_may_take_it_back(self):
		self.pick_up(5602)
		self.press(5602)
		# Reads the store order, but may neither write a Sales Order nor make a Delivery Note.
		with self.assertRaises(frappe.PermissionError) as refused:
			self.take_back(5602, self.manager)
		self.assertIn("Ask someone with the Sales User or the Stock User role", str(refused.exception))
		# May not read a store order at all, and does not pack either.
		self.assertRaises(frappe.PermissionError, self.take_back, 5602, self.accounts)
		self.assertTrue(self.kept(5602).ready_to_collect_on)
		# Whoever packs may take it back, as they may press it (D79 point 7).
		self.assertTrue(as_user(self.stock, collection.standing, self.kept(5602))["take_back"])
		self.assertFalse(as_user(self.manager, collection.standing, self.kept(5602))["take_back"])
		self.assertTrue(as_user(self.sales, collection.standing, self.kept(5602))["take_back"])
		self.take_back(5602, self.sales)
		self.assertIsNone(self.kept(5602).ready_to_collect_on)

	def test_an_order_not_made_ready_or_handed_over_is_refused(self):
		sales_order = self.pick_up(5603)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.take_back(5603)
		self.assertIn("is not marked ready to collect", str(refused.exception))
		self.press(5603)
		# Part of it handed over: the rest still waits, and can be taken back.
		self.deliver(sales_order, quantity=1)
		self.assertTrue(as_user(self.sales, collection.standing, self.kept(5603))["take_back"])
		self.deliver(sales_order)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.take_back(5603)
		self.assertIn("already been handed over", str(refused.exception))
		self.assertTrue(self.kept(5603).ready_to_collect_on)
		self.assertFalse(as_user(self.sales, collection.standing, self.kept(5603))["take_back"])

	def test_a_change_that_has_not_gone_is_taken_back_with_it_and_a_new_press_tells_the_shop(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 1)
		self.engine.add(5604, 92, choice="store_pickup")
		self.pick_up(5604, meta_data=engine_says("store_pickup"))
		self.press(5604)
		answer = self.take_back(5604)
		self.assertIn("had not been told", answer["message"])
		[first] = self.collect_changes()
		self.assertEqual(first.status, CANCELLED)
		self.send_all()
		self.assertEqual(self.engine.writes, [])
		self.assertEqual(self.engine.shipments[92]["status"], "awaiting_fulfilment")
		# Pressed again once it really is ready: a change of its own, and the shop is told.
		self.press(5604)
		[first, second] = self.collect_changes()
		self.assertEqual((first.status, second.status), (CANCELLED, WAITING))
		self.send_all()
		self.assertEqual(self.engine.shipments[92]["status"], "ready_for_collection")
		self.assertTrue(self.kept(5604).collect_by)

	def test_once_the_shop_was_told_it_says_so_and_nothing_changes_anywhere(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 1)
		self.engine.add(5605, 93, choice="store_pickup")
		sales_order = self.pick_up(5605, meta_data=engine_says("store_pickup"))
		self.press(5605)
		self.send_all()
		before = (len(self.engine.writes), self.kept(5605).ready_to_collect_on, self.kept(5605).collect_by)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.take_back(5605)
		words = str(refused.exception)
		self.assertIn("was already told", words)
		self.assertIn("Nothing was changed at the shop", words)
		self.assertIn("Tell the customer", words)
		kept = self.kept(5605)
		self.assertEqual((len(self.engine.writes), kept.ready_to_collect_on, kept.collect_by), before)
		self.assertEqual(self.engine.shipments[93]["status"], "ready_for_collection")
		self.assertEqual([change.status for change in self.collect_changes()], [SENT])
		# It stays an order that waits to be collected, and the hand-over is told as usual.
		self.assertEqual(len(collection.waiting()), 1)
		self.deliver(sales_order)
		self.send_all()
		self.assertEqual(self.engine.shipments[93]["status"], "collected")

	def test_a_shop_that_holds_no_shipment_was_told_nothing_so_it_is_taken_back(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 1)
		self.engine.orders[5606] = [(None, "store_pickup")]
		self.pick_up(5606, meta_data=engine_says("store_pickup"))
		self.press(5606)
		self.send_all()
		self.assertEqual(self.collect_changes()[0].status, NEEDS_ATTENTION)
		answer = self.take_back(5606)
		self.assertNotIn("part of the way", answer["message"])
		self.assertEqual(self.collect_changes()[0].status, CANCELLED)
		self.assertIsNone(self.kept(5606).ready_to_collect_on)

	def test_a_try_that_failed_half_way_is_said(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 1)
		# An engine that takes processing and then refuses the next step.
		with patch.dict(test_engine_progress.NEXT, {"processing": ("dispatched",)}):
			self.engine.add(5607, 94, choice="store_pickup")
			self.pick_up(5607, meta_data=engine_says("store_pickup"))
			self.press(5607)
			self.send_all()
		self.assertEqual(self.engine.shipments[94]["status"], "processing")
		answer = self.take_back(5607)
		self.assertIn("part of the way", answer["message"])
		self.assertIn("WordPress", answer["message"])
		self.assertEqual(self.collect_changes()[0].status, CANCELLED)
		self.assertIsNone(self.kept(5607).ready_to_collect_on)

	def test_orders_and_shops_offers_it_while_the_order_waits(self):
		self.pick_up(5608)
		self.press(5608)
		step = as_user(self.sales, simple.order, self.name(5608))["next"]
		[button] = [button for button in step["buttons"] if button["action"] == "not_ready_after_all"]
		self.assertEqual(button["label"], "Not Ready After All")
		self.assertTrue(button["confirm"])
		reader = as_user(self.manager, simple.order, self.name(5608))["next"]
		self.assertNotIn("not_ready_after_all", [button["action"] for button in reader["buttons"]])
		self.take_back(5608)
		step = as_user(self.sales, simple.order, self.name(5608))["next"]
		self.assertEqual(step["title"], "Get it ready to collect")
		self.assertNotIn("not_ready_after_all", [button["action"] for button in step["buttons"]])
		# The full page is sent the same.
		self.press(5608)
		frappe.set_user(self.sales.name)
		try:
			doc = frappe.get_doc(ORDER, self.name(5608))
			doc.run_method("onload")
			sent = doc.get_onload().get("collection")
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(sent["take_back"])
		self.assertFalse(sent["offer"])


class TestAnOrderNoLongerCollected(CollectCase):
	def test_a_cancelled_sales_order_tells_a_person_and_changes_nothing_at_the_shop(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 1)
		self.engine.add(5301, 71, choice="store_pickup")
		sales_order = self.pick_up(5301, meta_data=engine_says("store_pickup"))
		self.press(5301)
		self.send_all()
		sales_order.reload()
		sales_order.cancel()
		self.assertEqual(sales_order.docstatus, 2)
		comments = frappe.get_all(
			"Comment",
			filters={"reference_doctype": ORDER, "reference_name": self.name(5301)},
			pluck="content",
		)
		self.assertTrue(any("has now been cancelled" in text and "by hand" in text for text in comments))
		self.assertEqual(self.engine.shipments[71]["status"], "ready_for_collection")
		self.assertIn("cancelled or closed", collection.standing(self.kept(5301))["words"])
		self.assertEqual(collection.waiting(), [])

	def test_a_closed_sales_order_no_longer_waits_and_says_what_to_do(self):
		sales_order = self.pick_up(5303)
		self.press(5303)
		self.assertEqual(len(collection.waiting()), 1)
		sales_order.reload()
		sales_order.update_status("Closed")
		self.assertEqual(collection.waiting(), [])
		standing = collection.standing(self.kept(5303))
		self.assertFalse(standing["waits"])
		self.assertIn("cancel the order at the shop by hand", standing["words"])

	def test_cancelled_before_the_shop_was_told_takes_the_change_back(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 1)
		self.engine.add(5302, 72, choice="store_pickup")
		sales_order = self.pick_up(5302, meta_data=engine_says("store_pickup"))
		self.press(5302)
		sales_order.reload()
		sales_order.cancel()
		[ready] = self.collect_changes()
		self.assertEqual(ready.status, CANCELLED)
		self.assertEqual(self.engine.writes, [])


class TestOrdersAndShops(CollectCase):
	def group(self, user=None):
		groups = as_user(user or self.sales, simple.home)["groups"]
		return next((group for group in groups if group["key"] == "collect"), None)

	def test_with_nothing_made_ready_the_first_page_has_no_such_line(self):
		self.pick_up(5401)
		self.assertIsNone(self.group())

	def test_waiting_orders_are_counted_and_the_late_ones_come_first_and_are_named(self):
		frappe.db.set_value(CONNECTION, self.connection, "days_kept_for_collection", 3)
		for number in (5402, 5403, 5404):
			self.pick_up(number)
			self.press(number)
		# 5403 was made ready ten days ago: its last day has passed.
		frappe.db.set_value(
			ORDER,
			self.name(5403),
			{"ready_to_collect_on": add_days(nowdate(), -10), "collect_by": add_days(nowdate(), -7)},
		)
		group = self.group()
		self.assertEqual(
			(group["title"], group["count"], group["mine"]), ("Waiting to be collected", 3, True)
		)
		self.assertEqual(group["note"], "1 is past its last day to collect")
		self.assertEqual(group["rows"][0]["number"], "5403")
		self.assertIn("Past its last day to collect", group["rows"][0]["why"])
		# This shop counts its own days, so the day kept here is the only one there is.
		self.assertNotIn("Ask the shop", group["rows"][0]["why"])
		self.assertNotIn("ask the shop", collection.standing(self.kept(5403))["words"])
		self.assertIsNone(group["rows"][1]["why"])
		listed = as_user(self.sales, simple.orders, group="collect")["rows"]
		self.assertEqual(listed[0]["number"], "5403")
		self.assertEqual(listed[0]["state"]["label"], "Past its last day")
		self.assertIn("Collect by", listed[1]["state"]["label"])
		self.assertEqual(len(as_user(self.sales, simple.orders, group="collect", search="5404")["rows"]), 1)

	def test_a_clock_cancels_nothing_and_puts_nothing_back(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 1)
		frappe.db.set_value(CONNECTION, self.connection, "days_kept_for_collection", 1)
		sales_order = self.pick_up(5405)
		self.press(5405)
		before = len(self.every_change())
		frappe.db.set_value(ORDER, self.name(5405), "collect_by", add_days(nowdate(), -30))
		# Every job the store app runs by the clock, as far as it touches orders made ready.
		self.group()
		collection.waiting()
		sales_order.reload()
		self.assertEqual((sales_order.docstatus, sales_order.status), (1, "To Deliver and Bill"))
		self.assertEqual(len(self.every_change()), before)
		self.assertTrue(self.kept(5405).ready_to_collect_on)
		step = as_user(self.sales, simple.order, self.name(5405))["next"]
		self.assertEqual(step["title"], "Past its last day to collect")
		self.assertIn("Nothing happens by itself", step["why"])

	def test_no_scheduled_job_belongs_to_collection(self):
		from cetech_commerce_bridge import hooks

		jobs = json.dumps(hooks.scheduler_events)
		self.assertNotIn("cetech_commerce_bridge.collection", jobs)

	def test_the_orders_page_offers_the_press_then_says_it_waits(self):
		self.pick_up(5406)
		step = as_user(self.sales, simple.order, self.name(5406))["next"]
		self.assertEqual(step["title"], "Get it ready to collect")
		self.assertEqual(step["buttons"][0]["action"], "ready_to_collect")
		self.assertTrue(step["buttons"][0]["confirm"])
		# A PIM Manager reads the order, and is told who presses.
		reader = as_user(self.manager, simple.order, self.name(5406))["next"]
		self.assertNotIn("ready_to_collect", [button["action"] for button in reader["buttons"]])
		self.assertIn("someone with the Sales User or the Stock User role", reader["why"])
		self.press(5406)
		step = as_user(self.sales, simple.order, self.name(5406))["next"]
		self.assertEqual(step["title"], "Waiting to be collected")
		self.assertIn("submit its Delivery Note", step["why"])
		self.assertNotIn("ready_to_collect", [button["action"] for button in step["buttons"]])

	def test_an_order_that_is_delivered_keeps_the_step_it_had(self):
		self.pick_up(5407, shipping_lines=FLAT_RATE)
		step = as_user(self.sales, simple.order, self.name(5407))["next"]
		self.assertEqual(step["title"], "Deliver it")
		self.assertNotIn("ready_to_collect", [button["action"] for button in step["buttons"]])

	def test_the_full_page_is_sent_the_same(self):
		self.pick_up(5408)
		frappe.set_user(self.sales.name)
		try:
			doc = frappe.get_doc(ORDER, self.name(5408))
			doc.run_method("onload")
			sent = doc.get_onload().get("collection")
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(sent["offer"])
		self.assertIn("press Ready to Collect", sent["words"])
		self.assertEqual(self.kept(5408).intake_state, MADE)

	def test_the_press_waits_for_the_round_like_every_change(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 1)
		self.engine.add(5409, 79, choice="store_pickup")
		self.pick_up(5409, meta_data=engine_says("store_pickup"))
		self.press(5409)
		[ready] = self.collect_changes()
		self.assertEqual(ready.status, WAITING)
		self.assertEqual(self.engine.writes, [])
