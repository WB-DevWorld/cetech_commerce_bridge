# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""One line in the PIM's Sync Log when a store has confirmed a product or a choice.

No store is reached: the stand-in store of the sender's tests answers as WooCommerce does.
"""

import json
import unittest
from unittest.mock import patch

import frappe
import requests
from cetech_pim.publication import sync_log as pim_sync_log
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import (
	make_item,
	make_listing,
	make_mapping,
	make_offer,
	make_sku,
	make_surface,
)

from cetech_commerce_bridge.sending import (
	ATTEMPT,
	CHANGE,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	OUTCOME_SENT,
	SENT,
	WILL_RETRY,
	worker,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.store_ids import reference_of
from cetech_commerce_bridge.sending.sync_log_line import pim_writer, write_sent_line
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import test_sender, test_woocommerce
from cetech_commerce_bridge.tests.test_sender import (
	CONNECTION,
	GET,
	KEY,
	MODEL,
	REAL_SENDER,
	SECRET,
	SENDERS,
	SKU,
	WRITE,
	SenderCase,
	StandInStore,
)
from cetech_commerce_bridge.woocommerce.publishing import send_to_store
from cetech_commerce_bridge.woocommerce.sender import VARIATION

LOG = "PIM Sync Log"
LINE = "Sent to Store"
LOG_ERROR = "cetech_commerce_bridge.sending.sync_log_line.frappe.log_error"
PLAN = "cetech_commerce_bridge.woocommerce.publishing.preflight_woocommerce_plan"
NEEDS_THE_NEW_PIM = unittest.skipUnless(
	pim_writer() is not None, "the installed PIM has no Sent to Store line (0.20.1 or before)"
)


def lines(store):
	return frappe.get_all(
		LOG,
		filters={"external_instance": store, "event_type": LINE},
		fields=[
			"name",
			"status",
			"listing",
			"sales_surface",
			"external_entity_type",
			"external_id",
			"correlation_id",
			"payload_hash",
		],
		order_by="creation asc",
	)


class LineCase(SenderCase):
	def setUp(self):
		super().setUp()
		self.connect()
		self.surface = make_surface("synclog_retail", "Sync Log Retail", self.store.name).name

	def listing_of(self, model, code):
		item = make_item(code.upper(), item_name=code)
		sku = make_sku(model.name, item.name)
		offer = make_offer(f"{code}-each", sku.name, "Each", quantity=1)
		return sku.name, make_listing(offer.name, self.surface, audiences=["retail"]).name


@NEEDS_THE_NEW_PIM
class TestALineForWhatTheStoreConfirmed(LineCase):
	def test_a_new_product_gets_one_line_with_the_store_the_listing_and_its_number(self):
		model = self.model()
		_sku, listing = self.listing_of(model, "synclog_new")
		name = self.product_change(model.name, extra={"listing": listing})
		self.assertEqual(lines(self.store.name), [])
		self.assertEqual(process_change(name, commit=False), "sent")
		change = frappe.db.get_value(
			CHANGE, name, ["external_reference", "correlation_id", "payload_hash"], as_dict=True
		)
		(line,) = lines(self.store.name)
		self.assertEqual(line.status, "Succeeded")
		self.assertEqual(
			(line.external_entity_type, line.external_id), ("product", change.external_reference)
		)
		self.assertEqual((line.listing, line.sales_surface), (listing, self.surface))
		self.assertEqual(line.correlation_id, change.correlation_id)
		self.assertEqual(line.payload_hash, change.payload_hash)
		# The store's number is kept in the PIM as before.
		self.assertEqual(
			reference_of(self.store.name, MODEL, model.name, "product"), change.external_reference
		)

	def test_a_product_the_store_has_gets_one_line_when_it_is_changed(self):
		model = self.model()
		number = self.shop.add(name="Old name", sku="CT-900001")
		make_mapping(self.store.name, MODEL, model.name, str(number), entity_type="product")
		name = self.product_change(model.name)
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.shop.writes[0][:2], ("PUT", f"products/{number}"))
		(line,) = lines(self.store.name)
		self.assertEqual((line.external_entity_type, line.external_id), ("product", str(number)))
		# A change that names no listing gets a line without one.
		self.assertIsNone(line.listing)

	def test_a_choice_gets_its_own_line_with_its_listing(self):
		model = self.model()
		sku, listing = self.listing_of(model, "synclog_red")
		parent = self.shop.add(name="Main", type="variable")
		make_mapping(self.store.name, MODEL, model.name, str(parent), entity_type="product")
		name = self.product_change(
			sku,
			document={"sku": "CT-900002", "description": "Red", "attributes": []},
			operation=VARIATION,
			business_key=f"variation:{SKU}:{sku}",
			subject_doctype=SKU,
			entity_type="variation",
			extra={
				"waits_for": {"doctype": MODEL, "name": model.name, "entity_type": "product"},
				"listing": listing,
			},
		)
		self.assertEqual(process_change(name, commit=False), "sent")
		(line,) = lines(self.store.name)
		self.assertEqual(line.external_entity_type, "variation")
		self.assertEqual(line.external_id, frappe.db.get_value(CHANGE, name, "external_reference"))
		self.assertEqual(line.listing, listing)

	def test_a_change_about_a_listing_names_that_listing(self):
		model = self.model()
		_sku, listing = self.listing_of(model, "synclog_listed")
		number = self.shop.add(name="Listed", sku="CT-900003")
		make_mapping(self.store.name, "PIM Listing", listing, str(number), entity_type="product")
		name = self.product_change(
			listing, subject_doctype="PIM Listing", business_key=f"product:PIM Listing:{listing}"
		)
		self.assertEqual(process_change(name, commit=False), "sent")
		(line,) = lines(self.store.name)
		self.assertEqual((line.listing, line.external_id), (listing, str(number)))

	def test_a_change_that_is_not_sent_gets_no_line_even_when_asked(self):
		name = self.product_change(self.model().name)
		self.assertIsNone(write_sent_line(name))
		self.assertEqual(lines(self.store.name), [])


@NEEDS_THE_NEW_PIM
class TestNoLineWhenNothingWasConfirmed(LineCase):
	def test_a_change_that_is_held_writes_nothing(self):
		frappe.db.set_value(CONNECTION, {"external_instance": self.store.name}, "sending_allowed", 0)
		name = self.product_change(self.model().name)
		self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual(lines(self.store.name), [])

	def test_a_refused_change_writes_nothing(self):
		self.shop.add(name="Hammer at the store", sku="CT-900001")
		name = self.product_change(self.model().name)
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), NEEDS_ATTENTION)
		self.assertEqual(lines(self.store.name), [])

	def test_a_failed_or_unconfirmed_change_writes_nothing(self):
		for number, (trouble, status) in enumerate(
			(
				(requests.ConnectTimeout("no line"), WILL_RETRY),
				(requests.ReadTimeout("slow"), NOT_CONFIRMED),
				(500, NOT_CONFIRMED),
				(401, NEEDS_ATTENTION),
			)
		):
			self.shop.write_trouble = trouble
			name = self.product_change(self.model(f"Sync Log Hammer {number}").name)
			process_change(name, commit=False)
			self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), status, trouble)
		self.assertEqual(lines(self.store.name), [])

	def test_a_category_or_a_stock_figure_writes_nothing(self):
		category = enqueue_change(
			external_instance=self.store.name,
			operation="catalogue.category.create",
			business_key="category:synclog",
			payload={"document": {"name": "Sync Log Pumps"}},
		)["name"]
		self.assertEqual(process_change(category, commit=False), "sent")
		number = self.shop.add(name="Counted", sku="CT-900004")
		stock = enqueue_change(
			external_instance=self.store.name,
			operation="stock.level.save",
			business_key=f"stock:{number}",
			payload={"path": f"products/{number}", "stock_quantity": 3},
		)["name"]
		self.assertEqual(process_change(stock, commit=False), "sent")
		self.assertEqual(lines(self.store.name), [])

	def test_a_change_a_person_said_arrived_writes_nothing(self):
		from cetech_commerce_bridge.sending.outbox import confirm_arrival

		self.shop.write_trouble = requests.ReadTimeout("slow")
		name = self.product_change(self.model().name)
		process_change(name, commit=False)
		self.assertEqual(confirm_arrival(name, 1, note="Seen at the store", external_reference="777"), SENT)
		self.assertEqual(lines(self.store.name), [])


class TestTheSendingNeverDependsOnTheLine(LineCase):
	def test_with_an_older_pim_nothing_is_written_and_the_product_is_sent(self):
		with patch.object(pim_sync_log, "append_store_app_line", None, create=True):
			self.assertIsNone(pim_writer())
			before = frappe.db.count(LOG)
			model = self.model()
			name = self.product_change(model.name)
			self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), SENT)
		number = frappe.db.get_value(CHANGE, name, "external_reference")
		self.assertEqual(reference_of(self.store.name, MODEL, model.name, "product"), number)
		self.assertEqual(lines(self.store.name), [])
		# The PIM's own Identity Recorded line for the store's number is the only one written.
		self.assertEqual(frappe.db.count(LOG) - before, 1)

	def test_a_line_the_pim_refuses_is_logged_and_the_change_stays_sent(self):
		def refused(**values):
			frappe.throw("refused for the test", frappe.ValidationError)

		with (
			patch.object(pim_sync_log, "append_store_app_line", refused, create=True),
			patch(LOG_ERROR) as logged,
		):
			model = self.model()
			name = self.product_change(model.name)
			self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(logged.call_count, 1)
		self.assertIn("Sync Log", logged.call_args.kwargs["title"])
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), SENT)
		self.assertTrue(frappe.db.get_value(CHANGE, name, "reference_recorded"))
		self.assertEqual(
			reference_of(self.store.name, MODEL, model.name, "product"),
			frappe.db.get_value(CHANGE, name, "external_reference"),
		)
		self.assertEqual(lines(self.store.name), [])
		# Nothing of the refusal is left on screen for whoever pressed a button.
		self.assertNotIn("refused for the test", json.dumps(frappe.message_log, default=str))

	def test_a_deadlock_in_the_line_leaves_the_change_sent(self):
		"""The review of 0.13.1: a deadlock in the PIM's insert makes MariaDB throw the whole
		transaction away, savepoints and all; the undo to the line's savepoint then raised, and the
		Sent record, written in the same transaction, was lost. Here each save of the worker stands in
		for a commit (a savepoint), and the stand-in writer throws away everything since the last one,
		the line's own savepoint with it, as MariaDB does."""
		committed = "bridge_test_committed"

		def deadlock(**values):
			frappe.db.rollback(save_point=committed)
			raise frappe.QueryDeadlockError(
				"Deadlock found when trying to get lock; try restarting transaction"
			)

		model = self.model()
		name = self.product_change(model.name)
		with (
			patch.object(worker, "_save", side_effect=lambda commit: frappe.db.savepoint(committed)),
			patch.object(pim_sync_log, "append_store_app_line", deadlock, create=True),
			patch(LOG_ERROR) as logged,
		):
			self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(logged.call_count, 1)
		change = frappe.db.get_value(CHANGE, name, ["status", "external_reference"], as_dict=True)
		self.assertEqual(change.status, SENT)
		self.assertTrue(change.external_reference)
		self.assertEqual(frappe.db.count(ATTEMPT, {"outgoing_change": name, "outcome": OUTCOME_SENT}), 1)
		self.assertEqual(
			reference_of(self.store.name, MODEL, model.name, "product"), change.external_reference
		)
		self.assertEqual(lines(self.store.name), [])

	def test_an_undo_that_fails_does_not_escape(self):
		def refused(**values):
			raise frappe.QueryDeadlockError("Deadlock found when trying to get lock")

		name = self.product_change(self.model().name)
		self.assertEqual(process_change(name, commit=False), "sent")
		real_rollback = frappe.db.rollback

		def rollback(*args, **kwargs):
			if kwargs.get("save_point") == "bridge_sync_log_line":
				raise frappe.db.OperationalError(1305, "SAVEPOINT bridge_sync_log_line does not exist")
			return real_rollback(*args, **kwargs)

		with (
			patch.object(pim_sync_log, "append_store_app_line", refused, create=True),
			patch.object(frappe.db, "rollback", side_effect=rollback),
			patch(LOG_ERROR, side_effect=RuntimeError("the Error Log is not there either")) as logged,
		):
			self.assertIsNone(write_sent_line(name))
		self.assertEqual(logged.call_count, 1)
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), SENT)

	def test_the_line_is_written_only_after_the_sent_record_is_saved(self):
		steps = []
		name = self.product_change(self.model().name)

		def saved(commit):
			steps.append(("saved", frappe.db.get_value(CHANGE, name, "status")))

		with (
			patch.object(worker, "_save", side_effect=saved),
			patch.object(
				worker.sync_log_line,
				"write_sent_line",
				side_effect=lambda change: steps.append(("line", change)),
			),
		):
			self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(steps[-3:], [("saved", SENT), ("line", name), ("saved", SENT)])

	@NEEDS_THE_NEW_PIM
	def test_a_listing_gone_from_the_pim_leaves_the_line_without_it(self):
		name = self.product_change(self.model().name, extra={"listing": "PIM-LIST-NOT-THERE"})
		self.assertEqual(process_change(name, commit=False), "sent")
		(line,) = lines(self.store.name)
		self.assertIsNone(line.listing)


class TestSendToTheStoreNamesTheListing(PIMTestCase):
	_catalogue = test_woocommerce.TestWooCommerceProvider._catalogue
	_approved = test_woocommerce.TestWooCommerceProvider._approved
	_approve = test_woocommerce.TestWooCommerceProvider._approve
	_act = test_woocommerce.TestWooCommerceProvider._act
	_profile = test_woocommerce.TestWooCommerceProvider._profile
	ready = test_sender.TestSendToTheStore.ready

	def test_a_simple_product_names_its_listing_and_the_store_is_sent_nothing_more(self):
		built, profile = self.ready("synclogpump")
		change = frappe.get_doc(CHANGE, send_to_store(profile.name)["changes"][0])
		self.assertEqual(json.loads(change.payload)["listing"], built["listing"].name)

	def test_each_choice_names_its_listing_and_the_main_product_none(self):
		built, profile = self.ready("synclogvar")
		listing = built["listing"].name
		plan = {
			"transportable": True,
			"variable_parent": {"document": {"name": "Sync Log Pump", "type": "variable"}},
			"variations": [{"listing": listing, "document": {"sku": "CT-900005", "description": "Red"}}],
		}
		with patch(PLAN, return_value=plan):
			names = send_to_store(profile.name)["changes"]
		main, choice = (json.loads(frappe.db.get_value(CHANGE, name, "payload")) for name in names)
		self.assertNotIn("listing", main)
		self.assertEqual(choice["listing"], listing)
		self.assertEqual(frappe.db.get_value(CHANGE, names[1], "operation"), VARIATION)

	@NEEDS_THE_NEW_PIM
	def test_end_to_end_the_line_names_the_listing_and_its_sales_surface(self):
		built, profile = self.ready("synclogend")
		instance = built["instance"].name
		frappe.db.set_value(
			"PIM External Instance",
			instance,
			{"outbound_mode": "Live", "base_url": "https://shop.example.com/"},
		)
		frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": instance,
				"consumer_key": KEY,
				"consumer_secret": SECRET,
				"key_access": "Read and Write",
				"sending_allowed": 1,
			}
		).insert(ignore_permissions=True)
		shop = StandInStore()
		code = frappe.db.get_value(
			"PIM External System",
			frappe.db.get_value("PIM External Instance", instance, "external_system"),
			"system_code",
		)
		for patcher in (
			patch(GET, side_effect=shop.get),
			patch(WRITE, side_effect=shop.request),
			patch(SENDERS, return_value={code: REAL_SENDER}),
		):
			patcher.start()
			self.addCleanup(patcher.stop)
		name = send_to_store(profile.name)["changes"][0]
		self.assertEqual(process_change(name, commit=False), "sent")
		(line,) = lines(instance)
		self.assertEqual(line.listing, built["listing"].name)
		self.assertEqual(line.sales_surface, built["surface"].name)
		self.assertEqual(line.external_id, frappe.db.get_value(CHANGE, name, "external_reference"))
		# What the store was sent carries no listing.
		((_method, _path, body),) = shop.writes
		self.assertNotIn("listing", body)
