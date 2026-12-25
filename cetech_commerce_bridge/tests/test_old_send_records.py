# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Old records of sent stock figures and prices are removed, and nothing that reads the send list
answers differently (old_send_records.py)."""

import json
import random

import frappe
from frappe.utils import add_days, now_datetime

import cetech_commerce_bridge.hooks as hooks
from cetech_commerce_bridge import old_send_records
from cetech_commerce_bridge.medusa import stock as medusa_stock
from cetech_commerce_bridge.old_send_records import OPERATIONS, remove_old
from cetech_commerce_bridge.receiving import inbox
from cetech_commerce_bridge.sending import ATTEMPT, CHANGE, outbox
from cetech_commerce_bridge.tests.test_send_list import SendListCase
from cetech_commerce_bridge.woocommerce import b2bking, prices, stock

STOCK, PRICE, SALE, GROUP = OPERATIONS
PRODUCT = "catalogue.product.save"
ORDER_STATUS = "order.status.save"
STATUSES = ("Sent",) * 6 + (
	"Replaced",
	"Cancelled",
	"Waiting",
	"Will Retry",
	"Sending",
	"Needs Attention",
	"Not Confirmed",
)


class OldRecordsCase(SendListCase):
	def setUp(self):
		super().setUp()
		self.name_of_store = self.store.name
		self.connection = frappe.get_doc(
			{
				"doctype": old_send_records.CONNECTION,
				"external_instance": self.name_of_store,
				"store_address": "https://shop.example.com",
				"remove_old_records": 1,
			}
		)
		self.connection.flags.ignore_mandatory = True
		self.connection.db_insert()

	def change(self, operation, key, revision, days_ago, status="Sent", store=None, **values):
		when = add_days(now_datetime(), -days_ago)
		payload = {
			"stock_quantity": revision,
			"stocked_quantity": revision,
			"regular_price": f"{revision}.00",
			"sale_price": f"{revision}.00" if revision % 2 else "",
			"price": f"{revision}.50",
		}
		doc = frappe.get_doc(
			{
				"doctype": CHANGE,
				"title": key,
				"status": status,
				"external_instance": store or self.name_of_store,
				"operation": operation,
				"business_key": key,
				"revision": revision,
				"replaces_older": 1,
				"idempotency_key": frappe.generate_hash(length=32),
				"payload_hash": str(revision),
				"payload": json.dumps(payload),
				"creation": when,
				"modified": when,
				"sent_on": when if status == "Sent" else None,
				**values,
			}
		)
		doc.set_new_name()
		doc.db_insert()
		frappe.get_doc(
			{"doctype": ATTEMPT, "outgoing_change": doc.name, "attempt_number": 1, "outcome": "Sent"}
		).db_insert()
		return doc.name

	def left(self, *names):
		return [name for name in names if frappe.db.exists(CHANGE, name)]


class TestWhatIsRemoved(OldRecordsCase):
	def test_only_old_finished_figures_with_a_newer_sent_one_go(self):
		old = [self.change(STOCK, "stock:1", number, 400 - number) for number in range(1, 6)]
		newest = self.change(STOCK, "stock:1", 6, 300)
		recent = [self.change(PRICE, "price:1", number, 20 - number) for number in range(1, 4)]
		alone = self.change(PRICE, "price:2", 1, 900)
		waiting = self.change(STOCK, "stock:2", 1, 400, "Needs Attention")
		after_waiting = self.change(STOCK, "stock:2", 2, 300)
		replaced = self.change(STOCK, "stock:3", 1, 400, "Replaced")
		next_one = self.change(STOCK, "stock:3", 2, 399, "Cancelled")
		self.assertEqual(remove_old(self.name_of_store, commit=False, batch=2), 6)
		self.assertEqual(self.left(*old, replaced), [])
		kept = [newest, *recent, alone, waiting, after_waiting, next_one]
		self.assertEqual(self.left(*kept), kept)
		self.assertEqual(frappe.db.count(ATTEMPT, {"outgoing_change": ("in", old)}), 0)
		self.assertEqual(frappe.db.count(ATTEMPT, {"outgoing_change": ("in", kept)}), len(kept))
		note = frappe.db.get_value(old_send_records.CONNECTION, self.connection.name, "last_removed_note")
		self.assertEqual(note, "6 records older than 180 days were removed.")
		self.assertEqual(remove_old(self.name_of_store, commit=False), 0)

	def test_products_orders_other_stores_and_messages_stay(self):
		other = self.other_store()
		kept = []
		for number in (1, 2, 3):
			kept.append(self.change(PRODUCT, "product:1", number, 900 - number))
			kept.append(self.change(ORDER_STATUS, "order-status:1", number, 900 - number))
			kept.append(self.change(STOCK, "stock:1", number, 900 - number, store=other))
		message = inbox.record_message(
			external_instance=self.name_of_store, topic="order.created", payload={"id": 1}, event_id="1"
		)["name"]
		frappe.db.set_value(
			"Bridge Incoming Message",
			message,
			{"status": "Handled", "creation": add_days(now_datetime(), -900)},
			update_modified=False,
		)
		self.assertEqual(remove_old(self.name_of_store, commit=False), 0)
		self.assertEqual(self.left(*kept), kept)
		self.assertTrue(frappe.db.exists("Bridge Incoming Message", message))

	def other_store(self):
		from cetech_pim.tests.factories import make_instance

		return make_instance("old_records_other", "Other", self.store.external_system).name

	def test_what_a_person_decided_and_a_reference_problem_stay(self):
		decided = self.change(STOCK, "stock:1", 1, 900, decided_by="Administrator")
		problem = self.change(STOCK, "stock:1", 2, 899, id_problem="Two numbers")
		self.change(STOCK, "stock:1", 3, 898)
		self.assertEqual(remove_old(self.name_of_store, commit=False), 0)
		self.assertEqual(self.left(decided, problem), [decided, problem])

	def test_off_to_start_with_and_never_fewer_than_ninety_days(self):
		meta = frappe.get_meta(old_send_records.CONNECTION)
		self.assertEqual(meta.get_field("remove_old_records").default, "0")
		old = self.change(STOCK, "stock:1", 1, 100)
		recent = self.change(STOCK, "stock:1", 2, 80)
		self.change(STOCK, "stock:1", 3, 1)
		self.assertEqual(remove_old(self.name_of_store, commit=False), 0)
		frappe.db.set_value(old_send_records.CONNECTION, self.connection.name, "old_records_days", 5)
		frappe.db.set_value(old_send_records.CONNECTION, self.connection.name, "remove_old_records", 0)
		self.assertEqual(remove_old(self.name_of_store, commit=False), 0)
		frappe.db.set_value(old_send_records.CONNECTION, self.connection.name, "remove_old_records", 1)
		self.assertEqual(remove_old(self.name_of_store, commit=False), 1)
		self.assertEqual(self.left(old, recent), [recent])

	def test_it_is_a_daily_round_over_stock_and_prices_only(self):
		self.assertIn(
			"cetech_commerce_bridge.old_send_records.queue_due_stores", hooks.scheduler_events["daily"]
		)
		for operation in OPERATIONS:
			self.assertRegex(operation, r"^(stock|price)\.")


class TestNothingReadsDifferently(OldRecordsCase):
	def test_every_reader_answers_the_same_before_and_after(self):
		"""Many made-up histories, also with numbers and dates that do not run together."""
		rolls = random.Random(20261225)
		keys = [f"thing:{number}" for number in range(40)]
		for key in keys:
			for operation in OPERATIONS:
				count = rolls.randint(0, 9)
				ages = sorted((rolls.randint(100, 900) for _ in range(count)), reverse=True)
				if rolls.random() < 0.3:
					rolls.shuffle(ages)
				for revision, age in enumerate(ages, start=1):
					self.change(
						operation,
						key,
						max(revision - rolls.choice((0, 0, 0, 1)), 0),
						age + rolls.random(),
						rolls.choice(STATUSES),
					)
		before = self.answers(keys)
		total = frappe.db.count(CHANGE)
		removed = remove_old(self.name_of_store, commit=False, batch=7)
		self.assertGreater(removed, 200)
		self.assertEqual(frappe.db.count(CHANGE), total - removed)
		self.assertEqual(self.answers(keys), before)

	def answers(self, keys):
		store = self.name_of_store
		found = {}
		for key in keys:
			found[key] = [
				stock.last_figure(store, key),
				stock._next_revision(store, key),
				medusa_stock.last_figure(store, key),
				medusa_stock._next_revision(store, key),
				medusa_stock._on_its_way(store, key),
				prices.last_price(store, key),
				prices.last_sale(store, key),
				prices._sale_went(store, key),
				b2bking.last_group_price(store, key),
				b2bking._next_revision(store, key),
			]
			for operation in OPERATIONS:
				scope = {"external_instance": store, "operation": operation, "business_key": key}
				latest = {"filters": {**scope, "status": ("not in", ("Replaced", "Cancelled"))}, "limit": 1}
				found[key] += [
					prices._next_revision(store, key, operation),
					outbox._newest_standing_revision(scope),
					# What the PIM's product page shows of each shop (simple._at_shop).
					frappe.get_all(CHANGE, fields=["name"], order_by="creation desc", **latest),
					frappe.get_all(
						CHANGE,
						filters={**scope, "status": ("not in", ("Sent", "Replaced", "Cancelled"))},
						pluck="name",
						order_by="name",
					),
				]
		return found
