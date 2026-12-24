# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""ERPNext's quantity prices as price steps of a Medusa variant (24 Dec 2026): off until ticked, and
only where Medusa would charge what the Pricing Rule means. No store is reached."""

import frappe

from cetech_commerce_bridge.medusa import comparison
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.medusa.quantity_prices import quantity_steps
from cetech_commerce_bridge.sending import SENT
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa_products import ProductCase
from cetech_commerce_bridge.tests.test_quantity_prices import pricing_rule


def rate(item, minimum, maximum, value, **extra):
	return pricing_rule(item, minimum, maximum, "Rate", value, **{"for_price_list": erp.PRICE_LIST, **extra})


class TestQuantityPricesToMedusa(ProductCase):
	def step(self, amount, minimum, maximum):
		return {
			"currency_code": erp.currency().lower(),
			"amount": amount,
			"min_quantity": minimum,
			"max_quantity": maximum,
		}

	def steps(self, item, price="25.00"):
		return quantity_steps(item, price, erp.PRICE_LIST, erp.currency(), erp.COMPANY)

	def sent_prices(self):
		return frappe.parse_json(self.changes()[-1].payload)["variants"][0]["prices"]

	def test_with_the_box_off_nothing_sent_is_any_different(self):
		self.product("mq_off", "Rope")
		connection = self.connect_products()
		queue_products(connection, commit=False)
		before = self.changes()[0].payload
		self.send_all()
		rate("MQ_OFF", 10, 0, 20)
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.listed, counts.unchanged, counts.quantity_prices), (0, 1, 0))
		self.assertEqual([change.payload for change in self.changes()], [before])
		self.assertEqual(self.sent_prices(), [{"currency_code": erp.currency().lower(), "amount": 25.0}])

	def test_ticked_the_steps_follow_the_price_of_one_and_go_when_it_is_unticked(self):
		self.product("mq_on", "Cable")
		rate("MQ_ON", 10, 49, 22)
		rate("MQ_ON", 50, 0, 20)
		connection = self.connect_products(send_quantity_prices=1)
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.quantity_prices, counts.quantity_rules_left_out), (1, 0))
		one = {"currency_code": erp.currency().lower(), "amount": 25.0}
		wanted = [one, self.step(22.0, 10, 49), self.step(20.0, 50, None)]
		self.assertEqual(self.sent_prices(), wanted)
		self.send_all()
		self.assertEqual(self.changes()[-1].status, SENT, self.said())
		self.assertEqual(self.medusa.catalogue[0]["variants"][0]["prices"], wanted)
		frappe.db.set_value("Bridge Store Connection", connection, "send_quantity_prices", 0)
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		self.send_all()
		self.assertEqual(self.medusa.catalogue[0]["variants"][0]["prices"], [one])

	def test_open_rules_end_where_the_next_begins(self):
		self.product("mq_open", "Nails")
		rate("MQ_OPEN", 10, 0, 22)
		pricing_rule("MQ_OPEN", 50, 0, "Discount Percentage", 20)
		self.assertEqual(self.steps("MQ_OPEN"), ([self.step(22.0, 10, 49), self.step(20.0, 50, None)], 0))

	def test_a_rule_inside_another_gives_way_again_after_it(self):
		self.product("mq_inside", "Screws")
		rate("MQ_INSIDE", 10, 100, 22)
		rate("MQ_INSIDE", 20, 30, 18)
		self.assertEqual(
			self.steps("MQ_INSIDE")[0],
			[self.step(22.0, 10, 19), self.step(18.0, 20, 30), self.step(22.0, 31, 100)],
		)

	def test_a_rule_medusa_cannot_charge_the_same_way_is_left_out_and_counted(self):
		self.product("mq_left", "Paint")
		# No price list named: nothing says whether the tax is inside.
		pricing_rule("MQ_LEFT", 5, 9, "Rate", 24)
		pricing_rule("MQ_LEFT", 5, 9, "Discount Amount", 1)
		# Not below the price of one.
		rate("MQ_LEFT", 10, 19, 26)
		# It counts quantities over several orders.
		rate("MQ_LEFT", 20, 29, 23, is_cumulative=1, valid_from="2026-01-01", valid_upto="2099-01-01")
		rate("MQ_LEFT", 30, 0, 21)
		self.assertEqual(self.steps("MQ_LEFT"), ([self.step(21.0, 30, None)], 4))
		connection = self.connect_products(send_quantity_prices=1)
		queue_products(connection, commit=False)
		note = frappe.db.get_value("Bridge Store Connection", connection, "last_products_note")
		self.assertIn("4 Pricing Rules were left out", note)

	def test_two_prices_from_the_same_quantity_leave_out_all_the_steps(self):
		self.product("mq_two", "Tape")
		rate("MQ_TWO", 10, 0, 22)
		rate("MQ_TWO", 10, 0, 21)
		rate("MQ_TWO", 50, 0, 20)
		self.assertEqual(self.steps("MQ_TWO"), ([], 3))

	def test_a_step_changed_at_the_store_is_listed_as_a_difference(self):
		self.product("mq_compare", "Glue")
		rate("MQ_COMPARE", 10, 0, 22)
		connection = self.connect_products(send_quantity_prices=1, publish_new_products=1)
		queue_products(connection, commit=False)
		self.send_all()
		self.assertEqual(comparison.compare(connection, commit=False).get(comparison.PRICE, 0), 0)
		self.medusa.catalogue[0]["variants"][0]["prices"][1]["amount"] = 5
		self.assertEqual(comparison.compare(connection, commit=False)[comparison.PRICE], 1)
