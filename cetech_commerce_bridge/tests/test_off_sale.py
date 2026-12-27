# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A stop in the PIM is followed at once, and each shop's line says what became of it (PIM D64)."""

from unittest.mock import patch

import frappe
from cetech_pim.publication.snapshots import prepare_publication_snapshot
from cetech_pim.services.stop_selling import sell_again, stop_selling
from cetech_pim.tests.factories import make_surface
from frappe.model.workflow import apply_workflow
from frappe.utils import add_to_date, now_datetime

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.medusa import client as medusa_client
from cetech_commerce_bridge.medusa import stops as medusa_stops
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.sending import CHANGE, NEEDS_ATTENTION, NOT_CONFIRMED
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import test_medusa_products, test_sender, test_stops
from cetech_commerce_bridge.tests.test_medusa import CONNECTION
from cetech_commerce_bridge.woocommerce import stops

MODEL = "PIM Product Model"


def line(product, store):
	return next(row for row in simple.product_in_shops(product) if row["shop"] == store)


class TestStopAtMedusa(test_medusa_products.ProductCase):
	def setUp(self):
		super().setUp()
		self.model, self.listings = self.product("os_hammer", "Off Sale Hammer")
		self.connection = self.connect_products()

	def at_shop(self):
		queue_products(self.connection, commit=False)
		self.send_all()
		self.assertEqual(self.line()["key"], "sent")

	def line(self):
		return line(self.model.name, self.store.name)

	def follow(self):
		return medusa_stops.follow(self.store.name, self.model.name, commit=False)

	def shown(self):
		return self.medusa.catalogue[0]["sales_channels"]

	def test_saving_a_stop_asks_for_it_at_once_and_other_savings_do_not(self):
		doc = frappe.get_doc(MODEL, self.model.name)
		path = "cetech_commerce_bridge.medusa.stops.frappe.enqueue"
		with patch(path) as asked:
			doc.save()
			self.assertEqual(self.asked(asked), [])
			stop_selling(self.model.name, "Recall")
			self.assertEqual(self.asked(asked), [self.model.name])
			sell_again(self.model.name, "Mended")
			self.assertEqual(len(self.asked(asked)), 2)
			doc.reload()
			surface = make_surface("os_other", "Other", self.store.name)
			doc.append("not_sold_on", {"sales_surface": surface.name, "reason": "Brand rule"})
			doc.save()
			self.assertEqual(len(self.asked(asked)), 3)
			frappe.db.set_value(CONNECTION, self.connection, "send_products", 0)
			stop_selling(self.model.name, "Recall")
			self.assertEqual(len(self.asked(asked)), 3)

	def asked(self, enqueue):
		return [
			call.kwargs["product"]
			for call in enqueue.call_args_list
			if call.args
			and call.args[0].endswith("medusa.stops.follow")
			and call.kwargs["enqueue_after_commit"]
		]

	def test_stop_and_sell_again_each_reach_the_shop_and_the_line_says_so(self):
		self.at_shop()
		channels = self.shown()
		self.assertTrue(channels)
		stop_selling(self.model.name, "Recall")
		self.assertEqual(self.line()["label"], "Waiting to be sent")
		# The shop does not answer now: the stop goes on the list all the same.
		with patch.object(medusa_client, "MedusaClient", side_effect=AssertionError("asked the shop")):
			self.assertEqual(self.follow(), 1)
		self.assertEqual(self.line()["label"], "Waiting to be sent")
		self.send_all()
		self.assertEqual(self.shown(), [])
		stop = self.changes()[-1].name
		sent_on = frappe.db.get_value(CHANGE, stop, "sent_on")
		self.assertEqual(self.line()["label"], f"Off sale since {simple._day(sent_on)}")
		sell_again(self.model.name, "Mended")
		self.assertIn("goes back on sale by itself", self.line()["note"])
		self.follow()
		self.assertEqual(self.line()["key"], "waiting")
		self.send_all()
		self.assertEqual(self.shown(), channels)
		self.assertEqual(self.line()["key"], "sent")

	def test_a_discontinued_product_leaves_the_shop_while_it_is_open_for_changes(self):
		self.at_shop()
		frappe.set_user(self.manager.name)
		apply_workflow(frappe.get_doc(MODEL, self.model.name), "Reopen")
		frappe.set_user("Administrator")
		doc = frappe.get_doc(MODEL, self.model.name)
		doc.lifecycle_status = "Discontinued"
		doc.save()
		self.assertEqual(self.follow(), 1)
		self.send_all()
		self.assertEqual(self.shown(), [])
		self.assertEqual(self.line()["key"], "off_sale")

	def test_the_round_of_every_hour_finds_one_discontinued_long_ago(self):
		self.at_shop()
		frappe.db.set_value(MODEL, self.model.name, "lifecycle_status", "Archived")
		queue_products(self.connection, commit=False)
		self.send_all()
		self.assertEqual(self.shown(), [])

	def test_a_stop_goes_with_the_copy_the_shop_took_not_with_one_it_refused(self):
		self.at_shop()
		content = frappe.get_doc("PIM Localized Content", {"product_model": self.model.name})
		good = self.changes()[-1]
		body = frappe.parse_json(good.payload)
		body["product"]["title"] = "Refused words"
		from cetech_commerce_bridge.medusa.products import _send_again

		_send_again(self.store.name, f"product:{self.model.product_model_code}", self.model.name, body, "x")
		refused = self.changes()[-1].name
		frappe.db.set_value(CHANGE, refused, "status", NEEDS_ATTENTION)
		stop_selling(self.model.name, "Recall")
		self.assertEqual(self.follow(), 1)
		sent = frappe.parse_json(self.changes()[-1].payload)
		self.assertEqual((sent["product"]["title"], sent["product"]["sales_channels"]), (content.title, []))

	def test_a_stop_that_went_wrong_is_not_said_to_have_worked(self):
		self.at_shop()
		stop_selling(self.model.name, "Recall")
		self.follow()
		stop = self.changes()[-1].name
		for status, key in ((NEEDS_ATTENTION, "stop_refused"), (NOT_CONFIRMED, "unsure")):
			frappe.db.set_value(CHANGE, stop, "status", status)
			self.assertEqual((self.line()["key"], self.line()["tone"]), (key, "orange"))

	def test_a_shop_that_is_sent_no_products_is_named_for_a_person(self):
		self.at_shop()
		frappe.db.set_value(CONNECTION, self.connection, "send_products", 0)
		stop_selling(self.model.name, "Recall")
		self.assertEqual(self.line()["key"], "by_hand")
		self.assertIn("by hand", self.line()["note"])

	def test_a_product_the_shop_never_had_is_only_said_not_to_be_sold_there(self):
		stop_selling(self.model.name, "Recall")
		self.assertEqual(self.line()["label"], "Not sold here")

	def test_a_newer_approved_version_is_said_to_wait_until_the_round_has_seen_it(self):
		self.at_shop()
		found = self.line()
		self.assertNotIn("newer", found["note"])
		self.assertFalse(found["newer"])
		self.assertEqual(found["stage"], "accepted")
		listing = self.listings[0].name
		for doctype, name in ((MODEL, self.model.name), ("PIM Listing", listing)):
			frappe.db.set_value(
				doctype,
				name,
				{
					"editorial_revision": 90,
					"reviewed_revision": 90,
					"approved_revision": 90,
				},
			)
		self.assertIn("until it is made ready", self.line()["note"])
		prepare_publication_snapshot(listing)
		snapshot = frappe.db.get_value(
			"PIM Publication Snapshot", {"listing": listing}, "name", order_by="generated_on desc"
		)
		frappe.db.set_value(
			"PIM Publication Snapshot", snapshot, "generated_on", add_to_date(now_datetime(), minutes=1)
		)
		found = self.line()
		self.assertEqual((found["label"], found["tone"]), ("The shop has it", "blue"))
		self.assertIn("A newer approved version waits to be sent.", found["note"])
		# Not taken by the shop yet, so its line stands before the send list, with the older one named.
		self.assertTrue(found["newer"])
		self.assertEqual(found["stage"], "prepared")
		steps = {step["key"]: step for step in found["stages"]}
		self.assertEqual(steps["accepted"]["state"], "todo")
		self.assertIn("It has the version of", steps["accepted"]["note"])
		frappe.db.set_value(
			CONNECTION, self.connection, "last_products_on", add_to_date(now_datetime(), minutes=2)
		)
		self.assertNotIn("newer", self.line()["note"])


class TestStopAtWooCommerce(test_sender.SenderCase):
	def setUp(self):
		super().setUp()
		self.surface = make_surface("off_retail", "Off sale retail", self.store.name)
		self.connection = self.connect()
		frappe.db.set_value(CONNECTION, self.connection, "take_off_stopped", 1)

	product = test_stops.TestStops.product
	changes = test_stops.TestStops.changes
	queue = test_stops.TestStops.queue

	def test_the_line_follows_the_stop(self):
		model, _number = self.product(stopped=False)
		self.assertEqual(line(model, self.store.name)["label"], "The shop has it")
		stop_selling(model, "Recall")
		self.assertEqual(line(model, self.store.name)["label"], "The shop is being asked")
		self.queue(product=model)
		self.assertEqual(line(model, self.store.name)["label"], "Waiting to be sent")
		self.assertEqual(process_change(self.changes()[0].name, commit=False), "sent")
		self.assertTrue(line(model, self.store.name)["label"].startswith("Off sale since "))
		sell_again(model, "Mended")
		found = line(model, self.store.name)
		self.assertEqual(found["label"], "The shop has it")
		self.assertIn("publish it at the shop", found["note"])
		frappe.db.set_value(CHANGE, self.changes()[0].name, "sent_on", add_to_date(now_datetime(), days=-1))
		stop_selling(model, "Again")
		self.assertEqual(line(model, self.store.name)["label"], "The shop is being asked")

	def test_a_shop_that_does_not_take_stops_is_named_for_a_person(self):
		model, _number = self.product()
		frappe.db.set_value(CONNECTION, self.connection, "take_off_stopped", 0)
		found = line(model, self.store.name)
		self.assertEqual((found["key"], found["label"]), ("by_hand", "May still be on sale"))
		self.assertIn("does not take stops", found["note"])

	def test_one_the_shop_already_hides_and_many_at_once(self):
		model, _number = self.product("Hidden Hammer", status="draft")
		self.queue()
		self.assertEqual(line(model, self.store.name)["label"], "Not shown by the shop")
		self.product("One")
		self.product("Two")
		with patch.object(stops, "MOST_BY_ITSELF", 1):
			self.queue()
		self.assertEqual(line(model, self.store.name)["label"], "Waits for a PIM Manager")
		self.queue(however_many=True)
		self.assertEqual(line(model, self.store.name)["label"], "Not shown by the shop")

	def test_a_discontinued_product_is_taken_off_too(self):
		model, _number = self.product(stopped=False)
		frappe.db.set_value(MODEL, model, "lifecycle_status", "Discontinued")
		self.assertEqual(self.queue().listed, 1)
