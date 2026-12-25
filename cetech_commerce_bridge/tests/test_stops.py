# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A product the PIM keeps back is taken off sale at a WooCommerce shop, and never put back by us."""

from unittest.mock import patch

import frappe
import requests
from cetech_pim.tests.factories import make_mapping, make_surface, make_user

from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.sending.worker import process_change, process_due
from cetech_commerce_bridge.tests.test_sender import CONNECTION, MODEL, SenderCase
from cetech_commerce_bridge.woocommerce import stops
from cetech_commerce_bridge.woocommerce.sender import STOP


class TestStops(SenderCase):
	def setUp(self):
		super().setUp()
		self.surface = make_surface("stops_retail", "Stops retail", self.store.name, audiences=["retail"])
		self.connection = self.connect()
		frappe.db.set_value(CONNECTION, self.connection, "take_off_stopped", 1)

	def product(self, name="Stopped Hammer", stopped=True, **at_shop):
		model = self.model(name)
		number = self.shop.add(name=name, **at_shop)
		make_mapping(self.store.name, MODEL, model.name, str(number), entity_type="product")
		if stopped:
			frappe.db.set_value(MODEL, model.name, "not_sold_online", 1)
		return model.name, number

	def changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": STOP},
			fields=["name", "business_key", "status"],
			order_by="creation asc",
		)

	def queue(self, **kwargs):
		return stops.queue_stops(self.store.name, commit=False, **kwargs)

	def note(self):
		return frappe.db.get_value(CONNECTION, self.connection, "last_stops_note")

	def test_off_nothing_is_asked_listed_or_sent(self):
		self.product()
		frappe.db.set_value(CONNECTION, self.connection, "take_off_stopped", 0)
		self.assertEqual(self.queue().listed, 0)
		self.assertEqual((self.shop.reads, self.changes()), ([], []))

	def test_a_stopped_product_the_shop_shows_becomes_private_and_nothing_else_changes(self):
		_model, number = self.product()
		_other, sold = self.product("Sold Hammer", stopped=False)
		self.product("Hidden Hammer", status="draft")
		self.assertEqual(self.queue().listed, 1)
		[change] = self.changes()
		self.assertEqual(change.business_key, f"stop:product:{number}")
		self.assertEqual(process_change(change.name, commit=False), "sent")
		self.assertEqual(self.shop.writes, [("PUT", f"products/{number}", {"status": "private"})])
		self.assertEqual(self.shop.products[sold]["status"], "publish")
		self.assertIn("1 stopped product", self.note())

	def test_one_change_until_it_has_gone_and_another_if_it_is_shown_again(self):
		_model, number = self.product()
		self.queue()
		self.assertEqual(self.queue().listed, 0)
		process_change(self.changes()[0].name, commit=False)
		self.assertEqual(self.queue().listed, 0)
		self.shop.products[number]["status"] = "publish"
		self.assertEqual(self.queue().listed, 1)
		process_change(self.changes()[1].name, commit=False)
		self.assertEqual(self.shop.products[number]["status"], "private")

	def test_allowed_again_before_it_went_nothing_is_changed_and_it_is_never_put_back(self):
		model, number = self.product()
		self.queue()
		frappe.db.set_value(MODEL, model, "not_sold_online", 0)
		self.assertEqual(process_change(self.changes()[0].name, commit=False), "sent")
		self.assertEqual(self.shop.writes, [])
		self.shop.products[number]["status"] = "private"
		self.assertEqual(self.queue().listed, 0)
		self.assertEqual(self.shop.products[number]["status"], "private")

	def test_stopped_on_one_of_two_surfaces_it_stays_and_is_counted(self):
		trade = make_surface("stops_trade", "Stops trade", self.store.name)
		model, _number = self.product(stopped=False)
		doc = frappe.get_doc(MODEL, model)
		doc.append("not_sold_on", {"sales_surface": self.surface.name, "reason": "Brand rule"})
		doc.save()
		counts = self.queue()
		self.assertEqual((counts.listed, counts.partly), (0, 1))
		self.assertIn("stays on sale", self.note())
		frappe.db.set_value("PIM Sales Surface", trade.name, "enabled", 0)
		self.assertEqual(self.queue().listed, 1)

	def test_many_at_once_wait_for_a_person(self):
		with patch.object(stops, "MOST_BY_ITSELF", 1):
			self.product("One")
			self.product("Two")
			self.assertEqual((self.queue().too_many, self.changes()), (1, []))
			self.assertIn("press Take stopped products off sale now", self.note())
			frappe.set_user(make_user("stops.editor@example.com", "PIM Editor").name)
			with self.assertRaises(frappe.PermissionError):
				stops.stop_now(self.store.name)
			frappe.set_user("Administrator")
			self.assertEqual(self.queue(however_many=True).listed, 2)

	def test_a_stop_just_saved_is_followed_at_once(self):
		model, _number = self.product(stopped=False)
		doc = frappe.get_doc(MODEL, model)
		with patch("cetech_commerce_bridge.woocommerce.stops.frappe.enqueue") as asked:
			doc.not_sold_online = 1
			doc.save()
		calls = [call.kwargs for call in asked.call_args_list if call.kwargs.get("store") == self.store.name]
		self.assertEqual([call["product"] for call in calls], [model])
		self.assertEqual(self.queue(product=model).listed, 1)

	def test_a_stop_goes_first_and_an_older_save_after_it_does_not_undo_it(self):
		model, number = self.product(stopped=False)
		document = {"name": "Stopped Hammer", "type": "simple", "status": "publish", "description": "New"}
		save = self.product_change(model, document)
		frappe.db.set_value(MODEL, model, "not_sold_online", 1)
		self.queue()
		process_due(commit=False)
		self.assertEqual(self.shop.writes[0][2], {"status": "private"})
		self.assertEqual(len(self.shop.writes), 2)
		self.assertEqual(frappe.db.get_value(CHANGE, save, "status"), "Sent")
		self.assertEqual(self.shop.products[number]["description"], "New")
		self.assertEqual(self.shop.products[number]["status"], "private")

	def test_a_lost_answer_is_tried_again_by_itself(self):
		self.product()
		self.queue()
		self.shop.write_trouble = requests.ReadTimeout("no answer")
		self.assertEqual(process_change(self.changes()[0].name, commit=False), "failed")
