# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Before a stock figure goes to a WooCommerce shop: what the shop sold since the last one.

No store is reached: the stand-in store of the sender tests answers for its products and its orders.
"""

import json
import re
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from cetech_commerce_bridge.sending import (
	CHANGE,
	NEEDS_ATTENTION,
	REPLACED,
	SENT,
	WAITING,
	WILL_RETRY,
)
from cetech_commerce_bridge.sending.outbox import try_again
from cetech_commerce_bridge.sending.worker import process_change, process_due
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_orders import ORDER, order
from cetech_commerce_bridge.tests.test_sender import GET, KEY, SECRET, WRITE, Answer, StandInStore
from cetech_commerce_bridge.tests.test_stock import NotYetBookedCase
from cetech_commerce_bridge.woocommerce.orders import in_gmt
from cetech_commerce_bridge.woocommerce.stock import STOCK, queue_stock

CONNECTION = "Bridge Store Connection"


class ShopWithOrders(StandInStore):
	"""The stand-in store, which also has orders and takes what it sells off its own count."""

	def __init__(self):
		super().__init__()
		self.orders = []
		self.orders_trouble = None

	def get(self, url, params=None, **kwargs):
		if re.search(r"/orders$", url):
			self.reads.append(("orders", dict(params or {})))
			if self.orders_trouble:
				return Answer(self.orders_trouble, {"code": "trouble"})
			answer = Answer(200, self.orders)
			answer.headers = {"X-WP-Total": str(len(self.orders)), "X-WP-TotalPages": "1"}
			return answer
		return super().get(url, params, **kwargs)

	def sells(self, number, quantity=1, product=901, **extra):
		"""A customer buys: the shop's own count falls at once, whatever ERPNext knows."""
		moment = in_gmt(now_datetime()).strftime("%Y-%m-%dT%H:%M:%S")
		line = {
			"name": "Drill",
			"product_id": product,
			"variation_id": 0,
			"quantity": quantity,
			"total": "250.00",
		}
		self.orders.append(
			order(number, lines=[line], **{"date_created_gmt": moment, "date_paid_gmt": moment, **extra})
		)
		self.products[product]["stock_quantity"] -= quantity


class LooksFirstCase(NotYetBookedCase):
	"""A store with orders, whose figures go one by one."""

	def setUp(self):
		super().setUp()
		self.shop = ShopWithOrders()
		for patcher in (
			patch(GET, side_effect=self.shop.get),
			patch(WRITE, side_effect=self.shop.request),
			patch("cetech_commerce_bridge.sending.worker.system_code_of", return_value="woocommerce"),
			patch("cetech_commerce_bridge.sending.outbox.system_code_of", return_value="woocommerce"),
		):
			patcher.start()
			self.addCleanup(patcher.stop)
		frappe.db.set_value("PIM External Instance", self.store, "outbound_mode", "Live")
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.update(
			{
				"consumer_key": KEY,
				"consumer_secret": SECRET,
				"key_access": "Read and Write",
				"sending_allowed": 1,
				"read_orders_hourly": 1,
			}
		)
		doc.save(ignore_permissions=True)
		self.shop.add(id=901, name="Order Drill", sku="ORD-DRILL", manage_stock=True, stock_quantity=99)
		self.shop.products[901]["stock_status"] = "instock"

	def changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store, "operation": STOCK},
			fields=["name", "status", "payload", "last_error_code", "last_error", "nothing_told"],
			order_by="revision asc",
		)

	def figures(self):
		return [(json.loads(row.payload)["stock_quantity"], row.status) for row in self.changes()]

	def goes(self):
		"""The figure on the list goes, as with the worker's round."""
		queue_stock(self.store, commit=False)
		return process_change(self.changes()[-1].name, commit=False)

	def told_ten(self):
		self.assertEqual(self.goes(), "sent")
		self.assertEqual(self.shop.products[901]["stock_quantity"], 10)
		# A while ago, so that what is sold now was sold after it.
		frappe.db.set_value(
			CHANGE, self.changes()[-1].name, "sent_on", now_datetime() - timedelta(minutes=10)
		)
		self.shop.writes.clear()
		self.shop.reads.clear()

	def received(self, there):
		"""Goods came: ERPNext holds this many on the shelf now."""
		erp.stock(self.item, self.warehouse, there)

	def orders_read(self):
		return [path for path, _params in self.shop.reads].count("orders")


class TestAStockFigureLooksFirst(LooksFirstCase):
	def test_a_piece_sold_a_moment_ago_does_not_come_back_on_sale(self):
		self.told_ten()
		self.shop.sells(5001, 2)
		self.received(15)
		# Worked out before the order was read: 15. The order is read first, and 13 goes in its place.
		self.assertEqual(self.goes(), "skipped")
		self.assertEqual(self.figures(), [(10, SENT), (15, REPLACED), (13, WAITING)])
		self.assertTrue(frappe.db.exists(ORDER, f"{self.store}-o-5001"))
		self.assertEqual(self.shop.writes, [])
		self.assertEqual(process_change(self.changes()[-1].name, commit=False), "sent")
		self.assertEqual(self.shop.products[901]["stock_quantity"], 13)
		self.assertEqual(self.orders_read(), 2)  # for each of the two figures that were to go

	def test_after_an_ordinary_sale_the_shop_has_the_right_number_and_is_told_nothing(self):
		self.told_ten()
		self.shop.sells(5002)
		self.read(*self.shop.orders)
		self.assertEqual(self.goes(), "sent")
		last = self.changes()[-1]
		self.assertEqual((json.loads(last.payload)["stock_quantity"], last.status), (9, SENT))
		self.assertEqual(last.nothing_told, "The shop shows 9 already.")
		self.assertEqual(self.shop.writes, [])

	def test_an_order_paid_back_before_does_not_hide_one_that_was_not_read_yet(self):
		self.told_ten()
		# Sold and paid back, and the shop counted the pieces in again.
		self.shop.sells(5010, 2, status="refunded")
		self.shop.products[901]["stock_quantity"] = 10
		self.read(*self.shop.orders)
		self.shop.sells(5011, 2)
		self.received(15)
		self.assertEqual(self.goes(), "skipped")
		self.assertEqual(self.figures()[-1], (13, WAITING))

	def test_with_nothing_sold_the_figure_goes_after_one_look(self):
		self.told_ten()
		self.received(15)
		self.assertEqual(self.goes(), "sent")
		self.assertEqual(self.shop.products[901]["stock_quantity"], 15)
		self.assertEqual([path for path, _params in self.shop.reads], ["products/901"])

	def test_the_first_figure_of_a_product_waits_for_the_orders_to_be_read(self):
		self.shop.sells(5003, 3)
		self.assertEqual(self.goes(), "skipped")
		self.assertEqual(self.figures(), [(10, REPLACED), (7, WAITING)])
		self.assertEqual(process_change(self.changes()[-1].name, commit=False), "sent")
		# Read a moment ago: not once more for the next product.
		self.assertEqual(self.orders_read(), 1)

	def test_fewer_than_any_order_explains_waits_for_a_person_and_goes_on_their_word(self):
		self.told_ten()
		self.shop.products[901]["stock_quantity"] = 8  # two sold at the shop's own till
		self.received(15)
		self.assertEqual(self.goes(), "refused")
		last = self.changes()[-1]
		self.assertEqual((last.status, last.last_error_code), (NEEDS_ATTENTION, "fewer_at_store"))
		self.assertIn(
			"The shop shows 8 and was last told 10. None of its orders explains the difference.",
			last.last_error,
		)
		self.assertTrue(last.last_error.endswith("So 15 was not sent."), last.last_error)
		self.assertEqual(self.shop.writes, [])
		# A person counted: ERPNext is right.
		try_again(last.name)
		self.assertEqual(process_change(last.name, commit=False), "sent")
		self.assertEqual(self.shop.products[901]["stock_quantity"], 15)

	def test_an_order_the_last_figure_held_already_hides_nothing(self):
		self.told_ten()
		self.shop.sells(5012, 2)
		self.received(15)
		self.goes()
		self.assertEqual(process_change(self.changes()[-1].name, commit=False), "sent")
		self.assertEqual(self.shop.products[901]["stock_quantity"], 13)
		# Seconds later two are sold at the shop's own till, and more goods come.
		self.shop.products[901]["stock_quantity"] = 11
		self.received(20)
		self.assertEqual(self.goes(), "refused")

	def test_put_right_in_erpnext_the_right_number_goes_by_itself(self):
		self.told_ten()
		self.shop.products[901]["stock_quantity"] = 8
		self.received(15)
		self.assertEqual(self.goes(), "refused")
		self.received(8)
		self.assertEqual(self.goes(), "sent")
		self.assertEqual(self.changes()[-1].nothing_told, "The shop shows 8 already.")
		# From here that number is what the shop was last known to have.
		frappe.db.set_value(CHANGE, self.changes()[-1].name, "sent_on", now_datetime() - timedelta(minutes=5))
		self.received(12)
		self.assertEqual(self.goes(), "sent")
		self.assertEqual(self.shop.products[901]["stock_quantity"], 12)

	def test_a_lower_figure_never_waits(self):
		self.told_ten()
		self.shop.products[901]["stock_quantity"] = 8
		self.received(4)
		self.assertEqual(self.goes(), "sent")
		self.assertEqual(self.shop.products[901]["stock_quantity"], 4)
		self.shop.reads.clear()
		self.received(0)
		self.assertEqual(self.goes(), "sent")
		self.assertEqual((self.shop.products[901]["stock_quantity"], self.shop.reads), (0, []))

	def test_an_order_that_erpnext_does_not_count_for_this_item_is_named(self):
		self.told_ten()
		self.shop.sells(5004)
		self.received(15)
		with patch("cetech_commerce_bridge.woocommerce.stock_first_look._store_lines", return_value=[]):
			with patch("cetech_commerce_bridge.woocommerce.stock._store_lines", return_value=[]):
				self.assertEqual(self.goes(), "refused")
		self.assertIn("Its order 5004 holds this product", self.changes()[-1].last_error)

	def test_when_the_orders_cannot_be_read_the_figure_is_tried_again(self):
		self.told_ten()
		self.shop.sells(5005)
		self.received(15)
		self.shop.orders_trouble = 500
		self.assertEqual(self.goes(), "failed")
		last = self.changes()[-1]
		self.assertEqual((last.status, last.last_error_code), (WILL_RETRY, "orders_not_read"))
		self.assertEqual(self.shop.writes, [])

	def test_pieces_sent_back_to_the_shelf_by_a_refund_do_not_stop_the_next_figure(self):
		self.told_ten()
		self.shop.sells(5006, 2, status="refunded")
		self.received(15)
		self.read(*self.shop.orders)
		self.assertEqual(self.goes(), "sent")
		self.assertEqual(self.shop.products[901]["stock_quantity"], 15)

	def test_an_order_confirmed_by_hand_counts_from_the_day_it_came_on_hold(self):
		self.told_ten()
		old = "2026-12-01T08:00:00"
		now = in_gmt(now_datetime()).strftime("%Y-%m-%dT%H:%M:%S")
		self.shop.sells(
			5007, status="on-hold", date_created_gmt=old, date_paid_gmt=None, date_modified_gmt=now
		)
		self.received(15)
		self.assertEqual(self.goes(), "skipped")
		self.assertEqual(process_change(self.changes()[-1].name, commit=False), "sent")
		self.assertEqual(self.shop.products[901]["stock_quantity"], 14)

	def test_a_shop_whose_orders_are_not_read_says_why_a_figure_waits(self):
		self.told_ten()
		frappe.db.set_value(CONNECTION, self.connection, "read_orders_hourly", 0)
		self.shop.sells(5008)
		self.received(15)
		self.assertEqual(self.goes(), "refused")
		self.assertEqual(self.orders_read(), 0)

	def test_a_round_of_the_worker_sends_the_newer_figure_at_once(self):
		self.told_ten()
		self.shop.sells(5009)
		self.received(15)
		queue_stock(self.store, commit=False)
		counts = process_due(commit=False)
		self.assertEqual((counts.get("sent"), counts.get("skipped")), (1, 1))
		self.assertEqual(self.shop.products[901]["stock_quantity"], 14)
