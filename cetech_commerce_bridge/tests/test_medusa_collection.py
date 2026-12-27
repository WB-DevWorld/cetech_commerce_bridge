# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A pick-up order at a Medusa store: ready to collect at the press, collected at the Delivery Note
(medusa/collection.py, D79).

No store is reached. The stand-in of the Medusa tests answers, and here it also does what Medusa does
with stock when an order is fulfilled: the quantity comes off the location's stock and off its hold
in the same step (Medusa's documentation, read 26 Dec 2026). It can refuse to mark a fulfilment
delivered, as CETECH_Medusa's own guard does today. Sales Orders, Delivery Notes and stock movements
are ERPNext's own.
"""

import json

import frappe
from cetech_pim.api import safe_error_message
from cetech_pim.tests.factories import make_user
from frappe.utils import add_days, getdate, nowdate

from cetech_commerce_bridge import collection
from cetech_commerce_bridge.delivery_setup import DELIVERY, PICK_UP, SETUP, confirm
from cetech_commerce_bridge.medusa import collection as medusa_collection
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa.client import MedusaWriter, StoreRefused
from cetech_commerce_bridge.medusa.collection import COLLECTED, READY
from cetech_commerce_bridge.medusa.sender import FULFIL
from cetech_commerce_bridge.medusa.stock import STOCK, queue_stock
from cetech_commerce_bridge.sending import CANCELLED, CHANGE, NEEDS_ATTENTION, SENT, WAITING
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import (
	CONNECTION,
	FRONT,
	KEY,
	ORDER,
	Answer,
	OrderCase,
	StandInMedusa,
)

READY_KEY = "cetech_ready_to_collect"
LAST_DAY = "cetech_collect_by"


class MedusaThatMovesStock(StandInMedusa):
	"""The stand-in, with Medusa's own stock rule for a fulfilment, and a guard that may refuse delivered."""

	refuses_delivered = False

	def _fulfil(self, path, body):
		answer = super()._fulfil(path, body)
		if answer.status_code != 200:
			return answer
		for row in body["items"]:
			for hold in self.reservations:
				if hold["line_item_id"] != row["id"] or not hold.get("inventory_item_id"):
					continue
				for item in self.items:
					for level in item["location_levels"] if item["id"] == hold["inventory_item_id"] else []:
						if level["location_id"] == body["location_id"]:
							level["stocked_quantity"] -= row["quantity"]
							level["reserved_quantity"] -= row["quantity"]
		return answer

	def _shipping_news(self, path, body):
		if self.refuses_delivered and path.endswith("/mark-as-delivered"):
			return Answer(403, {"type": "not_allowed", "message": "This key may not do that " + KEY})
		return super()._shipping_news(path, body)


def as_user(user, work, *args, **kwargs):
	frappe.set_user(user.name)
	try:
		return work(*args, **kwargs)
	finally:
		frappe.set_user("Administrator")


class CollectCase(OrderCase):
	def setUp(self):
		super().setUp()
		self.medusa.__class__ = MedusaThatMovesStock
		frappe.db.set_value("Item", self.drill, "is_stock_item", 0)
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{
				"key_access": "Read and Write",
				"sending_allowed": 1,
				"tell_store_completed": 1,
				"tell_store_ready_to_collect": 1,
			},
		)
		self.sales = make_user("collect.medusa.sales@example.test", "Sales User")
		self.manager = make_user("collect.medusa.pim@example.test", "PIM Manager")
		self.setup = self.set_up([("Collect at the front shop", PICK_UP, "so_PICKUP")])

	def set_up(self, choices, check=True):
		"""A delivery set-up of the shop, made and, unless told otherwise, checked by a PIM Manager."""

		def make():
			doc = frappe.get_doc(
				{
					"doctype": SETUP,
					"external_instance": self.store.name,
					"country": "Ghana",
					"choices": [
						{"title": title, "kind": kind, "shop_reference": reference}
						for title, kind, reference in choices
					],
				}
			).insert()
			if check:
				confirm(doc.name)
			return doc.name

		return as_user(self.manager, make)

	def submitted(self, number="order_ONE"):
		"""A pick-up order read from the store, with its Sales Order submitted. Returns (store order, Sales Order)."""
		self.order(number, paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts(number)
		medusa_orders.make_sales_order(part.name)
		sales_order = frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, part.name, "sales_order"))
		sales_order.submit()
		return part.name, sales_order

	def press(self, name, user=None):
		return as_user(user or self.sales, collection.ready_to_collect, name)

	def deliver(self, sales_order, quantity=None):
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

		note = make_delivery_note(sales_order.name)
		if quantity is not None:
			note.items[0].qty = quantity
		note.insert()
		note.submit()
		return note

	def listed(self, operation):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": operation},
			fields=["name", "status", "payload", "last_error"],
			order_by="creation asc",
		)

	def send(self, change):
		process_change(change.name, commit=False)
		return frappe.db.get_value(CHANGE, change.name, "status")

	def fulfilments(self):
		return self.medusa.orders[0].get("fulfillments") or []

	def comments(self, name):
		return frappe.get_all(
			"Comment", filters={"reference_doctype": ORDER, "reference_name": name}, pluck="content"
		)


class TestWhatTheShopSays(CollectCase):
	def kept(self, number="order_ONE"):
		self.order(number, paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		return frappe.get_doc(ORDER, self.parts(number)[0].name)

	def test_a_pick_up_choice_of_a_checked_set_up_says_so(self):
		self.assertTrue(collection.is_pick_up(self.kept()))

	def test_a_set_up_nobody_checked_does_not_count(self):
		frappe.delete_doc(SETUP, self.setup, force=True)
		self.set_up([("Collect at the front shop", PICK_UP, "so_PICKUP")], check=False)
		self.assertFalse(collection.is_pick_up(self.kept()))

	def test_without_a_set_up_or_with_a_delivery_choice_nothing_is_guessed(self):
		frappe.delete_doc(SETUP, self.setup, force=True)
		order = self.kept()
		self.assertFalse(collection.is_pick_up(order))
		self.set_up([("Brought to the door", DELIVERY, "so_PICKUP")])
		self.assertFalse(collection.is_pick_up(order))

	def test_without_a_set_up_the_shops_own_word_says_that_the_customer_collects(self):
		frappe.delete_doc(SETUP, self.setup, force=True)
		self.medusa.collected = {"so_PICKUP"}
		self.assertTrue(collection.is_pick_up(self.kept()))

	def test_an_order_read_before_the_shop_was_asked_says_so_after_the_next_reading(self):
		frappe.delete_doc(SETUP, self.setup, force=True)
		order = self.kept()
		self.assertFalse(collection.is_pick_up(order))
		self.medusa.collected = {"so_PICKUP"}
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertTrue(collection.is_pick_up(frappe.get_doc(ORDER, order.name)))

	def test_what_a_person_checked_stands_before_the_shops_word(self):
		frappe.delete_doc(SETUP, self.setup, force=True)
		self.set_up([("Brought to the door", DELIVERY, "so_PICKUP")])
		self.medusa.collected = {"so_PICKUP"}
		self.assertFalse(collection.is_pick_up(self.kept()))

	def test_a_choice_the_set_up_does_not_name_is_not_a_pick_up(self):
		frappe.delete_doc(SETUP, self.setup, force=True)
		self.set_up([("Collect elsewhere", PICK_UP, "so_ELSEWHERE")])
		self.assertFalse(collection.is_pick_up(self.kept()))

	def test_an_order_that_is_not_a_pick_up_is_refused_at_the_press(self):
		frappe.delete_doc(SETUP, self.setup, force=True)
		name, _sales_order = self.submitted()
		self.assertRaises(frappe.ValidationError, self.press, name)
		self.assertEqual(self.listed(READY), [])


class TestReadyAtTheStore(CollectCase):
	def test_the_press_lists_one_fulfilment_and_it_carries_the_last_day(self):
		frappe.db.set_value(CONNECTION, self.connection, "days_kept_for_collection", 3)
		name, _sales_order = self.submitted()
		self.press(name)
		[ready] = self.listed(READY)
		payload = json.loads(ready.payload)
		last_day = str(add_days(getdate(nowdate()), 3))
		self.assertEqual(
			(payload["order_id"], payload["location_id"], payload["lines"], payload["collect_by"]),
			("order_ONE", FRONT, {"ordli_ONED": 2}, last_day),
		)
		self.assertEqual(payload["units"], {self.drill: 2})
		# Nothing about the customer travels on the send list.
		self.assertEqual(
			sorted(payload),
			[
				"collect_by",
				"earlier_notes",
				"lines",
				"location_id",
				"order_id",
				"ready_key",
				"store_order",
				"units",
			],
		)
		self.assertEqual(self.medusa.writes(), [])
		self.assertEqual(self.send(ready), SENT)
		[(method, path, _params, body, _auth)] = self.medusa.writes()
		self.assertEqual((method, path), ("POST", "orders/order_ONE/fulfillments"))
		self.assertEqual(body["items"], [{"id": "ordli_ONED", "quantity": 2}])
		self.assertEqual(body["location_id"], FRONT)
		self.assertEqual(body["metadata"], {READY_KEY: payload["ready_key"], LAST_DAY: last_day})

	def test_a_shop_that_keeps_no_last_day_sends_none(self):
		name, _sales_order = self.submitted()
		self.press(name)
		[ready] = self.listed(READY)
		self.assertNotIn("collect_by", json.loads(ready.payload))
		self.send(ready)
		[(_method, _path, _params, body, _auth)] = self.medusa.writes()
		self.assertEqual(list(body["metadata"]), [READY_KEY])

	def test_a_second_try_sees_the_fulfilment_and_sends_nothing_again(self):
		name, _sales_order = self.submitted()
		self.press(name)
		[ready] = self.listed(READY)
		self.send(ready)
		result = medusa_collection.send(MedusaWriter(self.connection), READY, json.loads(ready.payload))
		self.assertEqual(result.outcome, "Sent")
		self.assertIn("already holds", result.message)
		self.assertEqual(len(self.medusa.writes()), 1)

	def test_with_the_tick_off_everything_is_as_before(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_store_ready_to_collect", 0)
		name, sales_order = self.submitted()
		self.press(name)
		self.assertEqual(self.listed(READY), [])
		note = self.deliver(sales_order)
		self.assertEqual(self.listed(COLLECTED), [])
		# The Delivery Note is told as it always was: one fulfilment that names it.
		[usual] = self.listed(FULFIL)
		self.assertEqual(self.send(usual), SENT)
		[(_method, _path, _params, body, _auth)] = self.medusa.writes()
		self.assertEqual(body["metadata"], {"erpnext_delivery_note": note.name})

	def test_an_order_cancelled_at_the_store_is_not_fulfilled(self):
		name, _sales_order = self.submitted()
		self.press(name)
		self.medusa.orders[0]["status"] = "canceled"
		[ready] = self.listed(READY)
		self.assertEqual(self.send(ready), NEEDS_ATTENTION)
		self.assertEqual(self.medusa.writes(), [])


class TestCollectedAtTheStore(CollectCase):
	def test_the_delivery_note_makes_no_second_fulfilment_and_marks_the_first_delivered(self):
		name, sales_order = self.submitted()
		self.press(name)
		[ready] = self.listed(READY)
		self.send(ready)
		self.deliver(sales_order)
		self.assertEqual(self.listed(FULFIL), [])
		[collected] = self.listed(COLLECTED)
		self.assertEqual(self.send(collected), SENT)
		writes = [(method, path) for method, path, _params, _body, _auth in self.medusa.writes()]
		self.assertEqual(
			writes,
			[
				("POST", "orders/order_ONE/fulfillments"),
				("POST", "orders/order_ONE/fulfillments/ful_1/mark-as-delivered"),
			],
		)
		[fulfilment] = self.fulfilments()
		self.assertTrue(fulfilment["delivered_at"])
		# No comment says that the Delivery Note's goods were not accounted for.
		self.assertFalse(any("do not account for" in text for text in self.comments(name)))
		# Told once: a second try sends nothing again.
		result = medusa_collection.send(
			MedusaWriter(self.connection), COLLECTED, json.loads(collected.payload)
		)
		self.assertIn("already shows", result.message)
		self.assertEqual(len(self.medusa.writes()), 2)

	def test_a_refusal_to_mark_it_delivered_leaves_a_plain_note_and_never_stops_the_delivery_note(self):
		self.medusa.refuses_delivered = True
		name, sales_order = self.submitted()
		self.press(name)
		self.send(self.listed(READY)[0])
		note = self.deliver(sales_order)
		self.assertEqual(note.docstatus, 1)
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order.name, "per_delivered"), 100)
		[collected] = self.listed(COLLECTED)
		self.assertEqual(self.send(collected), NEEDS_ATTENTION)
		said = frappe.db.get_value(CHANGE, collected.name, "last_error")
		self.assertIn("Mark as picked up", said)
		self.assertIn("Nothing changed in ERPNext", said)
		self.assertNotIn(KEY, said)
		self.assertFalse(self.fulfilments()[0].get("delivered_at"))
		# It names a step the page offers for a change that stopped, and the line is kept whole.
		self.assertIn("Try again now", said)
		self.assertNotIn("It arrived", said)
		self.assertTrue(said.endswith("nothing is sent twice."), said)

	def test_every_refusal_fits_the_send_list_and_names_a_step_that_is_offered(self):
		"""The send list keeps 240 characters of a refusal (``cetech_pim.api.safe_error_message``)."""

		def refuses(status):
			def action(writer, payload):
				raise StoreRefused(status, f"HTTP {status}: not_allowed")

			return action

		for word in ("ready to collect", "collected"):
			for status in (401, 403, 400, 404, 409, 422):
				said = medusa_collection._guarded(refuses(status), None, {}, word).message
				self.assertLessEqual(len(said), 240, said)
				self.assertEqual(safe_error_message(said), said)
				self.assertIn("Try again now", said)
				self.assertNotIn("It arrived", said)

	def test_collected_waits_while_the_fulfilment_has_not_gone(self):
		name, sales_order = self.submitted()
		self.press(name)
		[ready] = self.listed(READY)
		self.deliver(sales_order)
		[collected] = self.listed(COLLECTED)
		self.assertNotEqual(self.send(collected), SENT)
		self.assertEqual(self.medusa.writes(), [])
		self.assertEqual(self.send(ready), SENT)
		frappe.db.set_value(CHANGE, collected.name, {"status": WAITING, "next_attempt_after": None})
		self.assertEqual(self.send(collected), SENT)
		self.assertTrue(self.fulfilments()[0]["delivered_at"])

	def test_what_was_handed_over_before_the_press_is_told_as_before_and_the_rest_at_the_press(self):
		name, sales_order = self.submitted()
		first = self.deliver(sales_order, quantity=1)
		[usual] = self.listed(FULFIL)
		self.assertEqual(json.loads(usual.payload)["lines"], {"ordli_ONED": 1})
		self.send(usual)
		# The store order is read again once the store has fulfilled a part, as its webhook asks.
		medusa_orders.read_orders(self.store.name, commit=False)
		self.press(name)
		[ready] = self.listed(READY)
		payload = json.loads(ready.payload)
		self.assertEqual((payload["lines"], payload["earlier_notes"]), ({"ordli_ONED": 1}, [first.name]))
		self.send(ready)
		self.deliver(sales_order)
		self.assertEqual(len(self.listed(FULFIL)), 1)
		self.assertEqual(len(self.listed(COLLECTED)), 1)
		self.assertEqual(len(self.fulfilments()), 2)

	def test_part_handed_over_after_the_press_tells_nothing_until_the_last_of_it(self):
		name, sales_order = self.submitted()
		self.press(name)
		self.send(self.listed(READY)[0])
		self.deliver(sales_order, quantity=1)
		self.assertEqual(self.listed(FULFIL), [])
		self.assertEqual(self.listed(COLLECTED), [])
		self.deliver(sales_order)
		self.assertEqual(self.listed(FULFIL), [])
		self.assertEqual(len(self.listed(COLLECTED)), 1)
		self.assertEqual(len(self.fulfilments()), 1)

	def test_what_the_ready_fulfilment_did_not_cover_is_still_told(self):
		name, sales_order = self.submitted()
		self.press(name)
		order = frappe.get_doc(ORDER, name)
		# Three units on a Delivery Note where the press covered two.
		self.assertEqual(medusa_collection.left_to_tell(order, "DN-NEW", {self.drill: 3}), {self.drill: 1})
		self.assertEqual(medusa_collection.left_to_tell(order, "DN-NEW", {self.drill: 2}), {})
		self.assertEqual(medusa_collection.left_to_tell(order, "DN-NEW", {self.paint: 1}), {self.paint: 1})
		self.assertEqual(sales_order.docstatus, 1)


class TestAnOrderNoLongerCollected(CollectCase):
	def test_a_cancelled_sales_order_takes_back_a_fulfilment_that_has_not_gone(self):
		name, sales_order = self.submitted()
		self.press(name)
		sales_order.reload()
		sales_order.cancel()
		[ready] = self.listed(READY)
		self.assertEqual(ready.status, CANCELLED)
		self.assertEqual(self.medusa.writes(), [])
		self.assertTrue(any("has now been cancelled" in text for text in self.comments(name)))

	def test_once_the_store_was_told_nothing_is_cancelled_there_and_a_person_is_told(self):
		name, sales_order = self.submitted()
		self.press(name)
		self.send(self.listed(READY)[0])
		sales_order.reload()
		sales_order.cancel()
		self.assertEqual(len(self.medusa.writes()), 1)
		self.assertFalse(self.fulfilments()[0].get("canceled_at"))
		self.assertTrue(
			any("cancel that fulfilment of the order first" in text for text in self.comments(name))
		)

	def test_not_ready_after_all_takes_back_a_fulfilment_that_has_not_gone(self):
		name, _sales_order = self.submitted()
		self.press(name)
		answer = as_user(self.sales, collection.not_ready_after_all, name)
		self.assertIn("had not been told", answer["message"])
		[ready] = self.listed(READY)
		self.assertEqual(ready.status, CANCELLED)
		self.assertIsNone(frappe.db.get_value(ORDER, name, "ready_to_collect_on"))
		self.assertEqual(self.medusa.writes(), [])
		# Pressed again once it really is ready: a change of its own makes the fulfilment.
		self.press(name)
		[first, second] = self.listed(READY)
		self.assertEqual((first.status, second.status), (CANCELLED, WAITING))
		self.assertEqual(self.send(second), SENT)
		self.assertEqual(len(self.fulfilments()), 1)

	def test_not_ready_after_all_once_the_store_was_told_says_so_and_changes_nothing(self):
		name, sales_order = self.submitted()
		self.press(name)
		self.send(self.listed(READY)[0])
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.sales, collection.not_ready_after_all, name)
		self.assertIn("was already told", str(refused.exception))
		self.assertIn("Nothing was changed at the shop", str(refused.exception))
		self.assertTrue(frappe.db.get_value(ORDER, name, "ready_to_collect_on"))
		self.assertEqual(len(self.medusa.writes()), 1)
		self.assertFalse(self.fulfilments()[0].get("canceled_at"))
		# The hand-over then goes as for every order made ready: no second fulfilment.
		self.deliver(sales_order)
		self.assertEqual(len(self.listed(COLLECTED)), 1)

	def test_a_delivery_note_cancelled_after_collected_tells_a_person(self):
		name, sales_order = self.submitted()
		self.press(name)
		self.send(self.listed(READY)[0])
		note = self.deliver(sales_order)
		self.send(self.listed(COLLECTED)[0])
		note.reload()
		note.cancel()
		self.assertTrue(any("Medusa cannot take that back" in text for text in self.comments(name)))
		self.assertEqual(len(self.medusa.writes()), 2)

	def test_a_delivery_note_cancelled_before_collected_went_takes_it_back(self):
		name, sales_order = self.submitted()
		self.press(name)
		self.send(self.listed(READY)[0])
		note = self.deliver(sales_order)
		note.reload()
		note.cancel()
		[collected] = self.listed(COLLECTED)
		self.assertEqual(collected.status, CANCELLED)
		# Handed over again later: told again, for the new Delivery Note.
		self.deliver(sales_order)
		self.assertEqual(len(self.listed(COLLECTED)), 2)
		self.assertEqual(self.listed(FULFIL), [])


class TestTheStockFigure(CollectCase):
	"""What a customer can buy at Medusa stays what ERPNext has free less the buffer of 2, whichever
	comes first: the fulfilment reaching Medusa, the stock round, or the Delivery Note."""

	def setUp(self):
		super().setUp()
		frappe.db.set_value("Item", self.drill, "is_stock_item", 1)
		frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"company": erp.COMPANY,
				"stock_entry_type": "Material Receipt",
				"purpose": "Material Receipt",
				"items": [{"item_code": self.drill, "qty": 10, "t_warehouse": self.front, "basic_rate": 10}],
			}
		).insert(ignore_permissions=True).submit()
		self.medusa.items = [
			{
				"id": "iitem_DRILL",
				"sku": self.drill,
				"location_levels": [{"location_id": FRONT, "stocked_quantity": 0, "reserved_quantity": 2}],
			}
		]

	def ordered(self):
		name, sales_order = self.submitted()
		# Medusa holds the two drills of the order at the front location.
		self.medusa.reservations[-1].update(inventory_item_id="iitem_DRILL", quantity=2)
		return name, sales_order

	def round(self):
		"""One stock round, sent. Returns what Medusa then holds: (stock, its hold, what can be bought)."""
		queue_stock(self.store.name, commit=False)
		for change in self.listed(STOCK):
			if change.status == WAITING:
				process_change(change.name, commit=False)
		return self.at_medusa()

	def at_medusa(self):
		level = self.medusa.items[0]["location_levels"][0]
		return (
			level["stocked_quantity"],
			level["reserved_quantity"],
			level["stocked_quantity"] - level["reserved_quantity"],
		)

	def free_in_erpnext(self):
		row = frappe.db.get_value(
			"Bin", {"item_code": self.drill, "warehouse": self.front}, ["actual_qty", "reserved_qty"]
		)
		return row[0] - row[1]

	def test_the_fulfilment_reaches_medusa_before_the_round_and_before_the_delivery_note(self):
		name, sales_order = self.ordered()
		self.assertEqual(self.free_in_erpnext(), 8)
		self.assertEqual(self.round(), (8, 2, 6))
		self.press(name)
		self.send(self.listed(READY)[0])
		# Medusa took the two off its stock and off its hold at once.
		self.assertEqual(self.at_medusa(), (6, 0, 6))
		self.assertEqual(self.round(), (6, 0, 6))
		self.deliver(sales_order)
		# The goods left the shelf and the Sales Order let go of them in the same step.
		self.assertEqual(self.free_in_erpnext(), 8)
		self.assertEqual(self.round(), (6, 0, 6))
		self.send(self.listed(COLLECTED)[0])
		self.assertEqual(self.round(), (6, 0, 6))
		self.assertEqual(self.listed(FULFIL), [])

	def test_the_round_and_the_delivery_note_come_before_the_fulfilment_reaches_medusa(self):
		name, sales_order = self.ordered()
		self.assertEqual(self.round(), (8, 2, 6))
		self.press(name)
		[ready] = self.listed(READY)
		# The press is on the send list and has not gone: Medusa still holds the two.
		self.assertEqual(self.round(), (8, 2, 6))
		self.deliver(sales_order)
		self.assertEqual(self.free_in_erpnext(), 8)
		self.assertEqual(self.round(), (8, 2, 6))
		self.send(ready)
		self.assertEqual(self.at_medusa(), (6, 0, 6))
		self.assertEqual(self.round(), (6, 0, 6))
		self.assertEqual(self.listed(FULFIL), [])
