# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Where wholesale begins, at a Medusa store (PIM D80; `medusa/quantity_prices.py`): with the box
ticked, a last quantity price that ends in ERPNext goes without its end, and the variant says from
how many pieces wholesale begins. No store is reached: the stand-in Medusa answers."""

import frappe

from cetech_commerce_bridge.medusa.packs import PACK_CHOICE
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.medusa.quantity_prices import (
	WHOLESALE_FROM,
	WHOLESALE_SWITCH,
	last_step_runs_on,
)
from cetech_commerce_bridge.sending import SENT
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import CONNECTION
from cetech_commerce_bridge.tests.test_medusa_packs import PackCase
from cetech_commerce_bridge.tests.test_medusa_prices_alone import Waiting
from cetech_commerce_bridge.tests.test_medusa_products import MATLAO, NEXTJS, ProductCase
from cetech_commerce_bridge.tests.test_quantity_prices import pricing_rule
from cetech_commerce_bridge.tests.test_sales_channel import APP, WEB, sales_channel


def rate(item, minimum, maximum, value):
	return pricing_rule(item, minimum, maximum, "Rate", value, for_price_list=erp.PRICE_LIST)


def step(amount, minimum, maximum, currency=None):
	return {
		"currency_code": (currency or erp.currency()).lower(),
		"amount": amount,
		"min_quantity": minimum,
		"max_quantity": maximum,
	}


class Shops:
	def connect_shops(self, *ticked, **values):
		"""The store with a line for each of its two shops, Quantity Prices ticked on these."""
		lines = [
			{
				"medusa_sales_channel": channel,
				"sales_channel": sales_channel(name),
				"quantity_prices": int(channel in ticked),
			}
			for channel, name in ((MATLAO, APP), (NEXTJS, WEB))
		]
		return self.connect_products(medusa_channels=lines, **values)

	def variants(self):
		return frappe.parse_json(self.changes()[-1].payload)["variants"]

	def bulk_prices(self, item):
		"""The owner's example: 10 to 20 pieces at one price, 21 to 30 at a lower one, and no more."""
		rate(item, 10, 20, 22)
		return rate(item, 21, 30, 20)


class TestTheLastStep(ProductCase):
	def test_a_last_step_that_ends_runs_on_and_gives_the_quantity_after_it(self):
		steps = [step(22.0, 10, 20), step(20.0, 21, 30)]
		opened, begins = last_step_runs_on(steps)
		self.assertEqual((opened, begins), ([step(22.0, 10, 20), step(20.0, 21, None)], 31))
		# What was asked about is left as it was: the same steps may go to another seller's variant.
		self.assertEqual(steps, [step(22.0, 10, 20), step(20.0, 21, 30)])
		# A gap before the last step stays a gap.
		gap = [step(22.0, 5, 9), step(20.0, 21, 30)]
		self.assertEqual(last_step_runs_on(gap), ([step(22.0, 5, 9), step(20.0, 21, None)], 31))

	def test_no_end_no_steps_and_ends_that_differ_change_nothing(self):
		self.assertEqual(last_step_runs_on([]), ([], None))
		runs_on = [step(22.0, 10, 49), step(20.0, 50, None)]
		self.assertEqual(last_step_runs_on(runs_on), (runs_on, None))
		# Two currencies: one number has to be true of both.
		same = [step(22.0, 10, 30, "GHS"), step(2.0, 10, 30, "USD")]
		self.assertEqual(
			last_step_runs_on(same), ([step(22.0, 10, None, "GHS"), step(2.0, 10, None, "USD")], 31)
		)
		differ = [step(22.0, 10, 30, "GHS"), step(2.0, 10, 50, "USD")]
		self.assertEqual(last_step_runs_on(differ), (differ, None))
		one_runs_on = [step(22.0, 10, 30, "GHS"), step(2.0, 10, None, "USD")]
		self.assertEqual(last_step_runs_on(one_runs_on), (one_runs_on, None))


class TestWhereWholesaleBegins(Shops, Waiting, ProductCase):
	def test_unticked_a_last_step_that_ends_goes_exactly_as_before(self):
		self.product("wf_off", "Cable")
		self.bulk_prices("WF_OFF")
		connection = self.connect_shops(MATLAO, NEXTJS)
		self.assertEqual(frappe.db.get_value(CONNECTION, connection, WHOLESALE_SWITCH), 0)
		self.assertEqual(queue_products(connection, commit=False).quantity_prices, 1)
		[variant] = self.variants()
		one = {"currency_code": erp.currency().lower(), "amount": 25.0}
		self.assertEqual(variant["prices"], [one, step(22.0, 10, 20), step(20.0, 21, 30)])
		self.assertNotIn(WHOLESALE_FROM, self.changes()[-1].payload)
		self.send_all()
		self.assertNotIn(WHOLESALE_FROM, self.medusa.catalogue[0]["variants"][0]["metadata"])

	def test_ticked_the_last_step_runs_on_and_the_variant_says_where_wholesale_begins(self):
		self.product("wf_on", "Cable")
		self.bulk_prices("WF_ON")
		connection = self.connect_shops(MATLAO, NEXTJS, **{WHOLESALE_SWITCH: 1})
		queue_products(connection, commit=False)
		[variant] = self.variants()
		one = {"currency_code": erp.currency().lower(), "amount": 25.0}
		wanted = [one, step(22.0, 10, 20), step(20.0, 21, None)]
		self.assertEqual(variant["prices"], wanted)
		self.assertEqual(variant[WHOLESALE_FROM], 31)
		self.assertIsInstance(variant[WHOLESALE_FROM], int)
		self.send_all()
		self.assertEqual(self.changes()[-1].status, SENT, self.said())
		[there] = self.medusa.catalogue[0]["variants"]
		self.assertEqual(there["prices"], wanted)
		self.assertEqual(there["metadata"][WHOLESALE_FROM], 31)
		self.assertEqual(queue_products(connection, commit=False).unchanged, 1)

	def test_a_last_step_without_an_end_is_not_sent_again_when_the_box_is_ticked(self):
		self.product("wf_open", "Rope")
		rate("WF_OPEN", 10, 49, 22)
		rate("WF_OPEN", 50, 0, 20)
		connection = self.connect_shops(MATLAO, NEXTJS)
		queue_products(connection, commit=False)
		before = self.changes()[-1].payload
		frappe.db.set_value(CONNECTION, connection, WHOLESALE_SWITCH, 1)
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.listed, counts.unchanged), (0, 1))
		self.assertEqual([change.payload for change in self.changes()], [before])
		self.assertNotIn(WHOLESALE_FROM, before)

	def test_the_number_is_taken_back_when_the_end_goes_and_when_the_box_is_unticked(self):
		self.product("wf_back", "Chain")
		last = self.bulk_prices("WF_BACK")
		connection = self.connect_shops(MATLAO, NEXTJS, **{WHOLESALE_SWITCH: 1})
		queue_products(connection, commit=False)
		self.send_all()
		self.assertEqual(self.medusa.catalogue[0]["variants"][0]["metadata"][WHOLESALE_FROM], 31)
		# The rule now runs on in ERPNext too: the steps are the same, and nothing says wholesale.
		frappe.db.set_value("Pricing Rule", last.name, "max_qty", 0)
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		[variant] = self.variants()
		self.assertEqual(variant["prices"][-1], step(20.0, 21, None))
		self.assertIsNone(variant[WHOLESALE_FROM])
		self.send_all()
		self.assertIsNone(self.medusa.catalogue[0]["variants"][0]["metadata"][WHOLESALE_FROM])
		# It ends at 30 again, and the box is unticked: the step keeps its end, as before the box came.
		frappe.db.set_value("Pricing Rule", last.name, "max_qty", 30)
		queue_products(connection, commit=False)
		self.assertEqual(self.variants()[0][WHOLESALE_FROM], 31)
		frappe.db.set_value(CONNECTION, connection, WHOLESALE_SWITCH, 0)
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		[variant] = self.variants()
		self.assertEqual(variant["prices"][-1], step(20.0, 21, 30))
		self.assertIsNone(variant[WHOLESALE_FROM])

	def test_a_product_also_sold_in_a_shop_without_quantity_prices_gets_neither(self):
		self.product("wf_shop", "Trowel")
		self.bulk_prices("WF_SHOP")
		connection = self.connect_shops(NEXTJS, **{WHOLESALE_SWITCH: 1})
		self.assertEqual(queue_products(connection, commit=False).quantity_prices, 0)
		[variant] = self.variants()
		self.assertEqual(len(variant["prices"]), 1)
		self.assertNotIn(WHOLESALE_FROM, variant)

	def test_a_price_that_goes_alone_says_the_same_as_the_usual_round(self):
		model, _listings = self.product("wf_wait", "Wire")
		self.bulk_prices("WF_WAIT")
		connection = self.connect_shops(MATLAO, NEXTJS, **{WHOLESALE_SWITCH: 1})
		self.round(connection)
		usual = self.as_the_usual_round(connection, model, lambda: self.rate("WF_WAIT", 26))
		self.assertEqual(usual["variants"][0][WHOLESALE_FROM], 31)
		self.assertEqual(usual["variants"][0]["prices"][-1], step(20.0, 21, None))


class TestAPackFollows(Shops, PackCase):
	def test_packs_keep_the_last_price_too_and_carry_the_number_in_pieces(self):
		self.with_pack("wf_pack", units=10, rate=25)
		self.bulk_prices("WF_PACK")
		connection = self.connect_shops(MATLAO, NEXTJS, send_packs=1)
		queue_products(connection, commit=False)
		before = {row["options"][PACK_CHOICE]: row for row in self.variants()}
		# As before: three boxes are 30 pieces at 20 each, and four boxes go back to the price of one.
		money = erp.currency().lower()
		self.assertEqual(
			before["Box of 10"]["prices"],
			[{"currency_code": money, "amount": 250.0}, step(220.0, 1, 2), step(200.0, 3, 3)],
		)
		self.assertNotIn(WHOLESALE_FROM, self.changes()[-1].payload)
		frappe.db.set_value(CONNECTION, connection, WHOLESALE_SWITCH, 1)
		queue_products(connection, commit=False)
		after = {row["options"][PACK_CHOICE]: row for row in self.variants()}
		self.assertEqual(after["1 piece"]["prices"][-1], step(20.0, 21, None))
		# Four boxes cost what forty pieces cost, and no number of boxes costs more than at 22 a piece.
		self.assertEqual(
			after["Box of 10"]["prices"], [{"currency_code": money, "amount": 220.0}, step(200.0, 3, None)]
		)
		self.assertEqual((after["1 piece"][WHOLESALE_FROM], after["Box of 10"][WHOLESALE_FROM]), (31, 31))
		self.send_all()
		there = {row["options"][PACK_CHOICE]: row for row in self.medusa.catalogue[0]["variants"]}
		self.assertEqual(there["Box of 10"]["metadata"][WHOLESALE_FROM], 31)
		self.assertEqual(there["Box of 10"]["metadata"]["cetech_units_in_pack"], 10)
