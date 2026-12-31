# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Once a day: does a WooCommerce shop still show the stock and the prices it was told?

No store is reached: the stand-in store of the other tests answers.
"""

from datetime import timedelta
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_user
from frappe.utils import now_datetime

from cetech_commerce_bridge.sending import CHANGE, NEEDS_ATTENTION, SENT, WAITING
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_sender import page_sent
from cetech_commerce_bridge.tests.test_stock_first_look import LooksFirstCase
from cetech_commerce_bridge.woocommerce import numbers_compared
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.comparison import DIFFERENCE, mark
from cetech_commerce_bridge.woocommerce.numbers_compared import (
	OWN_SALE,
	PRICE_DIFFERS,
	STOCK_DIFFERS,
	compare_numbers,
	send_price_again,
)
from cetech_commerce_bridge.woocommerce.prices import PRICE, SALE


class TestTheShopsNumbersAreCompared(LooksFirstCase):
	def setUp(self):
		super().setUp()
		frappe.cache.hdel(numbers_compared.PLACE_KEY, self.store)

	def with_prices(self, price=125):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.update({"send_prices": 1, "store_price_list": erp.PRICE_LIST})
		doc.save(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": self.item,
				"price_list": erp.PRICE_LIST,
				"price_list_rate": price,
			}
		).insert(ignore_permissions=True)
		page_sent(self.store, 901)

	def compared(self):
		counts = compare_numbers(self.store, commit=False)
		frappe.db.set_value(CHANGE, {"status": SENT}, "sent_on", now_datetime() - timedelta(minutes=5))
		return counts

	def lines(self):
		return frappe.get_all(
			DIFFERENCE,
			filters={"external_instance": self.store},
			fields=["name", "kind", "state", "detail", "pim_record", "decision_note"],
			order_by="creation asc",
		)

	def send_all(self, operation):
		for name in frappe.get_all(
			CHANGE, filters={"operation": operation, "status": WAITING}, pluck="name", order_by="creation asc"
		):
			process_change(name, commit=False)

	def test_a_shop_that_shows_what_it_was_told_has_no_line(self):
		self.told_ten()
		counts = self.compared()
		self.assertEqual((counts.compared, counts.stock, counts.prices, self.lines()), (1, 0, 0, []))
		self.assertEqual(self.shop.writes, [])
		self.assertIn("compared: 1.", frappe.db.get_value(CONNECTION, self.connection, "last_compared_note"))

	def test_a_higher_number_typed_at_the_shop_is_found_and_put_right(self):
		self.told_ten()
		self.shop.products[901]["stock_quantity"] = 50
		self.assertEqual(self.compared().stock, 1)
		[line] = self.lines()
		self.assertEqual((line.kind, line.state, line.pim_record), (STOCK_DIFFERS, "Open", self.item))
		self.assertIn("The shop shows 50 of ORD-DRILL (number 901 there), and was told 10.", line.detail)
		self.assertEqual(self.figures()[-1], (10, WAITING))
		self.assertEqual(process_change(self.changes()[-1].name, commit=False), "sent")
		self.assertEqual(self.shop.products[901]["stock_quantity"], 10)
		# Right again the next day.
		self.assertEqual(self.compared().stock, 0)
		self.assertEqual(self.lines()[0].state, "No Longer True")

	def test_a_product_the_shop_no_longer_counts_is_found(self):
		self.told_ten()
		self.shop.products[901]["manage_stock"] = False
		self.assertEqual(self.compared().stock, 1)
		self.assertIn("does not count ORD-DRILL", self.lines()[0].detail)
		self.assertEqual(process_change(self.changes()[-1].name, commit=False), "sent")
		self.assertIs(self.shop.products[901]["manage_stock"], True)

	def test_fewer_than_the_orders_explain_waits_for_a_person_and_is_no_second_task(self):
		self.told_ten()
		self.shop.products[901]["stock_quantity"] = 7
		self.assertEqual(self.compared().stock, 1)
		self.assertEqual(self.lines(), [])
		self.assertEqual(process_change(self.changes()[-1].name, commit=False), "refused")
		self.assertEqual(self.changes()[-1].status, NEEDS_ATTENTION)
		# While it waits, the next day asks nothing more of anybody.
		count = len(self.changes())
		self.compared()
		self.assertEqual(len(self.changes()), count)

	def test_an_ordinary_sale_is_no_difference(self):
		self.told_ten()
		self.shop.sells(6001, 2)
		counts = self.compared()
		self.assertEqual((counts.stock, self.lines()), (0, []))
		self.assertEqual(self.figures()[-1], (8, WAITING))
		self.assertEqual(process_change(self.changes()[-1].name, commit=False), "sent")
		self.assertEqual(self.changes()[-1].nothing_told, "The shop shows 8 already.")

	def test_goods_sold_and_come_again_in_one_minute_are_put_right(self):
		self.told_ten()
		self.shop.sells(6002, 2)
		self.read(*self.shop.orders)
		self.received(12)
		# Ten may be sold as before, so no new figure was listed; the shop took two off by itself.
		self.assertEqual(self.compared().stock, 1)
		self.assertEqual(process_change(self.changes()[-1].name, commit=False), "sent")
		self.assertEqual(self.shop.products[901]["stock_quantity"], 10)
		self.assertEqual(self.lines(), [])

	def test_a_price_typed_at_the_shop_waits_for_a_person_who_sends_erpnexts_again(self):
		self.told_ten()
		self.with_prices()
		self.compared()
		self.send_all(PRICE)
		self.assertEqual(self.shop.products[901]["regular_price"], "125.00")
		self.assertEqual(self.compared().prices, 0)
		self.shop.products[901]["regular_price"] = "99"
		self.shop.writes.clear()
		self.assertEqual(self.compared().prices, 1)
		[line] = self.lines()
		self.assertEqual((line.kind, line.state), (PRICE_DIFFERS, "Open"))
		self.assertIn("is 99 at the shop; ERPNext's is 125.00", line.detail)
		self.assertEqual(self.shop.writes, [])
		self.send_all(PRICE)
		self.assertEqual(self.shop.products[901]["regular_price"], "99")  # nothing goes by itself
		send_price_again(line.name)
		self.assertEqual(self.lines()[0].state, "Seen")
		self.send_all(PRICE)
		self.assertEqual(self.shop.products[901]["regular_price"], "125.00")
		self.compared()
		self.assertEqual(self.lines()[0].state, "No Longer True")

	def test_a_price_marked_resolved_and_found_again_is_open_again(self):
		self.told_ten()
		self.with_prices()
		self.compared()
		self.send_all(PRICE)
		self.shop.products[901]["regular_price"] = "99"
		self.compared()
		mark([self.lines()[0].name], "Resolved", "Looked at")
		self.compared()
		self.assertEqual([line.state for line in self.lines()], ["Open"])

	def test_a_sale_the_shop_made_itself_is_named_and_stays_as_it_is(self):
		self.told_ten()
		self.with_prices()
		self.compared()
		self.send_all(PRICE)
		self.send_all(SALE)
		self.shop.products[901]["sale_price"] = "80"
		counts = self.compared()
		self.assertEqual((counts.prices, counts.own_sales), (0, 1))
		self.assertEqual([line.kind for line in self.lines()], [OWN_SALE])
		self.assertEqual(self.shop.products[901]["sale_price"], "80")

	def test_an_editor_may_not_send_a_price_again(self):
		editor = make_user("numbers.editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			send_price_again("whatever")

	def test_a_shop_that_takes_nothing_now_is_asked_nothing(self):
		self.told_ten()
		frappe.db.set_value(CONNECTION, self.connection, "sending_allowed", 0)
		self.shop.products[901]["stock_quantity"] = 50
		self.assertEqual(self.compared().compared, 0)
		self.assertEqual(self.shop.reads, [])

	def test_a_shop_without_an_answer_is_said_and_nothing_is_decided(self):
		self.told_ten()
		with patch.object(numbers_compared, "_read", return_value=None):
			counts = self.compared()
		self.assertEqual((counts.unread, counts.compared, self.lines()), (1, 0, []))

	def test_what_is_asked_of_the_shop_and_where_the_next_day_goes_on(self):
		def record(path):
			return {"key": f"stock:x:{path.rsplit('/', 1)[-1]}", "path": path, "item": "X"}

		records = [record(f"products/{number}") for number in range(1, 151)]
		records += [record("products/900/variations/901"), record("products/900/variations/902")]
		groups = numbers_compared._in_groups(records)
		self.assertEqual([len(group) for _asked, _params, group in groups], [100, 50, 2])
		self.assertEqual(groups[2][:2], ("products/900/variations", {}))
		asked, _params, group = groups[0]
		frappe.cache.hset(numbers_compared.PLACE_KEY, self.store, numbers_compared._name_of(asked, group))
		self.assertEqual(numbers_compared._from_the_last_place(self.store, groups), groups[1:] + groups[:1])
