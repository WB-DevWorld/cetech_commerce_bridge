# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What customers see at a Medusa store, compared with what was sent (medusa/comparison.py).

No store is reached: the stand-in of ``test_medusa_products`` answers, and is edited as a person in
Medusa's admin would edit it.
"""

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge.medusa import comparison
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests.test_medusa_products import CONNECTION, MATLAO, NEXTJS, ProductCase
from cetech_commerce_bridge.woocommerce.comparison import DIFFERENCE, GONE, NEW, mark


class TestComparison(ProductCase):
	def setUp(self):
		super().setUp()
		self.connect_products(publish_new_products=1)
		self.model, self.listings = self.product("cmpdrill", "Compared drill", rate=25)
		self.send()
		[self.there] = self.medusa.catalogue

	def send(self):
		queue_products(self.store.name, commit=False)
		for change in self.changes():
			if change.status == "Waiting":
				process_change(change.name, commit=False)

	def put_on_the_list(self, **which):
		return queue_products(self.store.name, commit=False, **which)["listed"]

	def compare(self):
		found = comparison.compare(self.store.name, commit=False)
		return {kind: count for kind, count in found.items() if count}

	def lines(self, kind):
		return frappe.get_all(
			DIFFERENCE,
			filters={"external_instance": self.store.name, "kind": kind},
			fields=["name", "state", "detail", "pim_record"],
		)

	def said(self):
		return frappe.db.get_value(CONNECTION, self.store.name, "last_compared_note")

	def test_what_was_sent_and_is_there_is_no_difference(self):
		self.medusa.calls.clear()
		self.assertEqual(self.compare(), {})
		self.assertEqual(self.medusa.writes(), [])
		self.assertIn("1 product compared; 0 differences found.", self.said())
		self.assertTrue(frappe.db.get_value(CONNECTION, self.store.name, "last_compared_on"))

	def test_a_price_changed_at_the_store_is_listed_and_put_back_when_sent_again(self):
		[variant] = self.there["variants"]
		variant["prices"] = [{**variant["prices"][0], "amount": 2.5}]
		self.assertEqual(self.compare(), {comparison.PRICE: 1})
		[line] = self.lines(comparison.PRICE)
		self.assertIn("costs 2.50 at the store; the price sent is 25.00", line.detail)
		self.assertEqual(line.pim_record, self.model.name)
		# Nothing changed in the PIM or ERPNext, so the usual round sends nothing.
		self.assertEqual(self.put_on_the_list(), 0)
		self.assertEqual(self.put_on_the_list(product=self.model.name, again=True), 1)
		# Waiting to go: left for next time, and its line stays open.
		self.assertEqual(self.compare(), {})
		self.assertEqual(self.lines(comparison.PRICE)[0].state, "Open")
		self.assertIn("left for next time", self.said())
		self.assertEqual(self.put_on_the_list(again=True), 0)
		process_change(self.changes()[-1].name, commit=False)
		self.assertEqual(self.compare(), {})
		self.assertEqual(self.lines(comparison.PRICE)[0].state, "No Longer True")

	def test_a_promotion_s_price_is_not_the_product_s_price(self):
		[variant] = self.there["variants"]
		variant["prices"].append({**variant["prices"][0], "amount": 20, "price_list_id": "plist_1"})
		self.assertEqual(self.compare(), {})
		variant["prices"].pop(0)
		self.assertEqual(self.compare(), {comparison.PRICE: 1})

	def test_a_draft_other_channels_words_and_an_uncounted_stock_are_each_listed(self):
		self.there.update(status="draft", sales_channels=[{"id": MATLAO}], title="Cheap drill")
		self.there["variants"][0]["manage_inventory"] = False
		self.assertEqual(
			self.compare(),
			{
				comparison.UNPUBLISHED: 1,
				comparison.CHANNELS: 1,
				comparison.WORDS: 1,
				comparison.UNCOUNTED: 1,
			},
		)
		self.assertIn("another title than", self.lines(comparison.WORDS)[0].detail)
		self.assertIn(NEXTJS, self.lines(comparison.CHANNELS)[0].detail)

	def test_a_missing_choice_and_a_product_that_is_gone(self):
		self.there["variants"] = []
		self.assertEqual(self.compare(), {comparison.CHOICE: 1})
		self.medusa.catalogue.clear()
		self.assertEqual(self.compare(), {GONE: 1})
		self.assertEqual(self.lines(comparison.CHOICE)[0].state, "No Longer True")

	def test_one_the_pim_no_longer_lists_is_said_only_while_customers_can_buy_it(self):
		frappe.db.set_value("PIM Listing", self.listings[0].name, "enabled", 0)
		self.assertEqual(self.compare(), {comparison.UNLISTED: 1})
		self.there["status"] = "draft"
		self.assertEqual(self.compare(), {})

	def test_a_choice_added_by_hand_or_no_longer_sent_is_listed(self):
		self.there["variants"].append({"id": "variant_X", "sku": "OLD-SIZE", "title": "Old", "prices": []})
		self.assertEqual(self.compare(), {comparison.EXTRA: 1})
		self.assertIn("OLD-SIZE", self.lines(comparison.EXTRA)[0].detail)
		self.there["status"] = "draft"
		self.assertNotIn(comparison.EXTRA, self.compare())

	def test_one_made_at_the_store_with_an_unknown_sku_is_listed_and_a_plan_is_not(self):
		made = {
			"id": "prod_HAND",
			"title": "Made by hand",
			"status": "published",
			"sales_channels": [{"id": MATLAO}],
			"variants": [{"id": "variant_H", "sku": "NO-SUCH-ITEM", "prices": []}],
		}
		self.medusa.catalogue.append(made)
		self.assertEqual(self.compare(), {NEW: 1})
		self.assertIn("NO-SUCH-ITEM", self.lines(NEW)[0].detail)
		made["metadata"] = {"matlao_plan": True}
		self.assertEqual(self.compare(), {})

	def test_one_marked_resolved_that_is_still_so_is_open_again(self):
		self.there["status"] = "draft"
		self.compare()
		[line] = self.lines(comparison.UNPUBLISHED)
		mark([line.name], "Seen")
		self.compare()
		self.assertEqual(self.lines(comparison.UNPUBLISHED)[0].state, "Seen")
		mark([line.name], "Resolved", "Published")
		self.compare()
		self.assertEqual(self.lines(comparison.UNPUBLISHED)[0].state, "Open")

	def test_a_store_that_does_not_answer_changes_nothing_on_the_list(self):
		self.there["status"] = "draft"
		self.compare()
		self.medusa.trouble = 500
		self.assertIsNone(comparison.compare(self.store.name, commit=False))
		self.assertEqual(self.lines(comparison.UNPUBLISHED)[0].state, "Open")
		self.assertIn("Nothing was compared", self.said())

	def test_only_a_manager_starts_it_and_the_daily_round_takes_the_ticked_stores(self):
		import cetech_commerce_bridge.hooks as hooks

		self.assertIn(
			"cetech_commerce_bridge.medusa.comparison.compare_due_stores", hooks.scheduler_events["daily"]
		)
		started = []
		original = comparison._start
		comparison._start = started.append
		self.addCleanup(setattr, comparison, "_start", original)
		comparison.compare_due_stores()
		self.assertEqual(started, [])
		values = {"compare_daily": 1, "last_test_result": "Works"}
		frappe.db.set_value(CONNECTION, self.store.name, values)
		comparison.compare_due_stores()
		self.assertEqual(started, [self.store.name])
		sales = make_user("medusacmp.sales@example.com", "Sales Manager")
		frappe.set_user(sales.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			comparison.compare_now(self.store.name)
