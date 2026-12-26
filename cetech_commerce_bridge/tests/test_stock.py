# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Stock to the store: what may be sold, worked out from ERPNext, and sent like a product.

No store is reached: the stand-in store of the sender tests answers.
"""

import json
from unittest.mock import patch

import frappe
import requests
from cetech_pim.tests.factories import (
	make_attribute,
	make_family,
	make_group,
	make_item,
	make_mapping,
	make_offer,
	make_sku,
	make_user,
)

from cetech_commerce_bridge.sending import (
	CHANGE,
	DEFAULT_MAX_ATTEMPTS,
	NEEDS_ATTENTION,
	REPLACED,
	WAITING,
	WILL_RETRY,
)
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests import test_sender as base
from cetech_commerce_bridge.tests.test_orders import OrdersCase, order
from cetech_commerce_bridge.till_warning import on_till_sale
from cetech_commerce_bridge.woocommerce.orders import (
	MADE,
	NOT_FOR_ERPNEXT,
	ORDER,
	make_sales_order,
	make_sales_orders,
)
from cetech_commerce_bridge.woocommerce.stock import (
	CHANGED_ITEMS,
	RECORDS_KEY,
	STOCK,
	may_be_sold,
	not_yet_booked,
	note_changed_items,
	queue_changed_items,
	queue_stock,
	send_stock_now,
)

CONNECTION = "Bridge Store Connection"
MODEL = "PIM Product Model"


class StockCase(base.SenderCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# The company and its chart of accounts take seconds to make: made once, and kept.
		erp.test_company()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		self.main = erp.warehouse("Bridge Main")
		self.shop_floor = erp.warehouse("Bridge Shop Floor")
		self.elsewhere = erp.warehouse("Bridge Elsewhere")
		self.connection = self.connect()
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.send_stock = 1
		doc.set("stock_warehouses", [{"warehouse": self.main}, {"warehouse": self.shop_floor}])
		doc.save(ignore_permissions=True)

	def simple(self, code, number):
		"""A PIM product with one SKU, which the store has as product `number`."""
		model = self.model(f"Stock {code}")
		item = make_item(code.upper(), item_name=code).name
		make_sku(model.name, item)
		make_mapping(self.store.name, MODEL, model.name, str(number), entity_type="product")
		return model.name, item

	def stock_changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": STOCK},
			fields=["name", "status", "business_key", "payload"],
			order_by="creation asc",
		)


class TestWhatMayBeSold(StockCase):
	def test_on_hand_less_reserved_in_the_chosen_warehouses_in_whole_packs(self):
		_model, item = self.simple("stk-a", 701)
		erp.stock(item, self.main, 100, reserved=20)
		erp.stock(item, self.shop_floor, 45)
		erp.stock(item, self.elsewhere, 1000)
		self.assertEqual(may_be_sold(item, [self.main, self.shop_floor]), 125)
		self.assertEqual(may_be_sold(item, [self.main, self.shop_floor], pack=50), 2)
		erp.stock(item, self.main, 10, reserved=80)
		self.assertEqual(may_be_sold(item, [self.main]), 0)


class TestUnitsKeptBack(StockCase):
	def keep_back(self, rows):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.set("stock_hold_back", rows)
		doc.save(ignore_permissions=True)

	def test_none_by_default_and_a_familys_units_are_left_out_before_whole_packs(self):
		model, item = self.simple("stk-hold", 711)
		erp.stock(item, self.main, 10)
		queue_stock(self.store.name, commit=False)
		self.assertEqual(json.loads(self.stock_changes()[-1].payload)["stock_quantity"], 10)
		family = frappe.db.get_value(MODEL, model, "product_family")
		self.keep_back([{"product_family": family, "units": 3}])
		queue_stock(self.store.name, commit=False)
		self.assertEqual(json.loads(self.stock_changes()[-1].payload)["stock_quantity"], 7)
		self.assertEqual(may_be_sold(item, [self.main], pack=4, kept_back=3), 1)
		self.assertEqual(may_be_sold(item, [self.main], kept_back=50), 0)

	def test_another_familys_units_change_nothing(self):
		_model, item = self.simple("stk-hold-b", 712)
		erp.stock(item, self.main, 10)
		group = make_group("stk_hold_other_group", "Stock hold other")
		note = make_attribute("stk_hold_other_note", "Note", group.name, "Text")
		other = make_family("stk_hold_other", "Stock Hold Other", [{"attribute": note.name}]).name
		self.keep_back([{"product_family": other, "units": 5}])
		queue_stock(self.store.name, commit=False)
		self.assertEqual(json.loads(self.stock_changes()[-1].payload)["stock_quantity"], 10)

	def test_a_family_twice_is_refused(self):
		model, _item = self.simple("stk-hold-d", 714)
		family = frappe.db.get_value(MODEL, model, "product_family")
		with self.assertRaises(frappe.ValidationError):
			self.keep_back([{"product_family": family, "units": 1}, {"product_family": family, "units": 2}])


class TestStockFigures(StockCase):
	def test_a_figure_goes_on_the_list_once_and_again_only_when_it_changes(self):
		_model, item = self.simple("stk-b", 702)
		erp.stock(item, self.main, 7)
		counts = queue_stock(self.store.name, commit=False)
		self.assertEqual((counts["products"], counts["listed"]), (1, 1))
		first = self.stock_changes()
		self.assertEqual(json.loads(first[0].payload)["stock_quantity"], 7)
		self.assertEqual(json.loads(first[0].payload)["path"], "products/702")
		self.assertEqual(queue_stock(self.store.name, commit=False)["unchanged"], 1)
		erp.stock(item, self.main, 4)
		queue_stock(self.store.name, commit=False)
		rows = self.stock_changes()
		self.assertEqual([row.status for row in rows], [REPLACED, WAITING])
		erp.stock(item, self.main, 7)
		queue_stock(self.store.name, commit=False)
		self.assertEqual(json.loads(self.stock_changes()[-1].payload)["stock_quantity"], 7)
		self.assertIn(
			"1 product the store has", frappe.db.get_value(CONNECTION, self.connection, "last_stock_note")
		)

	def test_a_choice_goes_under_its_main_product_and_a_product_with_choices_gets_none(self):
		model = self.model("Stock Paint")
		red = make_item("STK-RED", item_name="Red").name
		blue = make_item("STK-BLUE", item_name="Blue").name
		red_sku = make_sku(model.name, red, variant_label="Red").name
		make_sku(model.name, blue, variant_label="Blue")
		make_mapping(self.store.name, MODEL, model.name, "800", entity_type="product")
		make_mapping(self.store.name, "PIM SKU", red_sku, "801", entity_type="variation")
		erp.stock(red, self.main, 3)
		queue_stock(self.store.name, commit=False)
		rows = self.stock_changes()
		self.assertEqual(len(rows), 1)
		self.assertEqual(json.loads(rows[0].payload)["path"], "products/800/variations/801")

	def test_a_product_with_only_one_choice_at_the_store_gets_no_figure_of_its_own(self):
		model = self.model("Stock Lone Paint")
		red = make_item("STK-LONE-RED", item_name="Lone Red").name
		red_sku = make_sku(model.name, red, variant_label="Red").name
		make_mapping(self.store.name, MODEL, model.name, "810", entity_type="product")
		make_mapping(self.store.name, "PIM SKU", red_sku, "811", entity_type="variation")
		erp.stock(red, self.main, 6)
		counts = queue_stock(self.store.name, commit=False)
		rows = self.stock_changes()
		self.assertEqual([json.loads(row.payload)["path"] for row in rows], ["products/810/variations/811"])
		self.assertEqual(counts["products"], 1)

	def test_a_box_offer_counts_whole_boxes(self):
		model = self.model("Stock Screws")
		item = make_item("STK-SCREW", item_name="Screw").name
		sku = make_sku(model.name, item).name
		make_offer("stk-screw-box", sku, "Box of 50", quantity=50)
		self.assertEqual(may_be_sold(item, [self.main], pack=50), 0)
		erp.stock(item, self.main, 120)
		self.assertEqual(may_be_sold(item, [self.main], pack=50), 2)

	def test_without_warehouses_nothing_is_worked_out(self):
		self.simple("stk-c", 703)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.set("stock_warehouses", [])
		doc.save(ignore_permissions=True)
		self.assertEqual(queue_stock(self.store.name, commit=False)["products"], 0)
		self.assertEqual(self.stock_changes(), [])
		self.assertIn("No warehouse", frappe.db.get_value(CONNECTION, self.connection, "last_stock_note"))


class TestSendingStock(StockCase):
	def test_the_store_is_told_the_figure_and_nothing_else(self):
		_model, item = self.simple("stk-d", 704)
		self.shop.add(id=704, name="Stock D", sku="STK-D")
		erp.stock(item, self.main, 9)
		queue_stock(self.store.name, commit=False)
		name = self.stock_changes()[0].name
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(
			self.shop.writes, [("PUT", "products/704", {"manage_stock": True, "stock_quantity": 9})]
		)
		self.assertEqual(self.shop.products[704]["status"], "publish")
		self.assertIn("shows 9", self.attempt(name).error_message)

	def test_a_lost_answer_never_holds_back_the_next_figure(self):
		_model, item = self.simple("stk-l", 712)
		self.shop.add(id=712, name="Stock L", sku="STK-L")
		erp.stock(item, self.main, 9)
		queue_stock(self.store.name, commit=False)
		first = self.stock_changes()[0].name
		for trouble in (requests.ReadTimeout("slow"), 500):
			self.shop.write_trouble = trouble
			frappe.db.set_value(CHANGE, first, "next_attempt_after", None)
			self.assertEqual(process_change(first, commit=False), "failed")
			self.assertEqual(frappe.db.get_value(CHANGE, first, "status"), WILL_RETRY)
		self.shop.write_trouble = None
		# The old figure is never sent once there is a newer one.
		erp.stock(item, self.main, 4)
		queue_stock(self.store.name, commit=False)
		rows = self.stock_changes()
		self.assertEqual([row.status for row in rows], [REPLACED, WAITING])
		self.assertEqual(process_change(rows[-1].name, commit=False), "sent")
		self.assertEqual(self.shop.products[712]["stock_quantity"], 4)

	def test_a_figure_that_never_gets_an_answer_stops_for_a_person(self):
		_model, item = self.simple("stk-m", 713)
		self.shop.add(id=713, name="Stock M", sku="STK-M")
		erp.stock(item, self.main, 9)
		queue_stock(self.store.name, commit=False)
		name = self.stock_changes()[0].name
		self.shop.write_trouble = requests.ReadTimeout("slow")
		for _number in range(DEFAULT_MAX_ATTEMPTS):
			frappe.db.set_value(CHANGE, name, "next_attempt_after", None)
			process_change(name, commit=False)
		row = frappe.db.get_value(CHANGE, name, ["status", "last_error_code"], as_dict=True)
		self.assertEqual((row.status, row.last_error_code), (NEEDS_ATTENTION, "answer_lost"))

	def test_a_product_gone_from_the_store_stops_for_a_person(self):
		_model, item = self.simple("stk-e", 705)
		erp.stock(item, self.main, 2)
		queue_stock(self.store.name, commit=False)
		name = self.stock_changes()[0].name
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "not_at_store")

	def test_stock_is_held_like_a_product_when_sending_is_not_allowed(self):
		_model, item = self.simple("stk-f", 706)
		frappe.db.set_value(CONNECTION, self.connection, "sending_allowed", 0)
		erp.stock(item, self.main, 2)
		queue_stock(self.store.name, commit=False)
		name = self.stock_changes()[0].name
		self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual(self.shop.writes, [])

	def test_only_a_manager_may_ask_for_the_figures_now(self):
		editor = make_user("stock.editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			send_stock_now(self.store.name)


# Sold but not yet booked in ERPNext (0.14.1): open web orders and till sales.
# --------------------------------------------------------------------------


class NotYetBookedCase(OrdersCase):
	"""The store of the order tests, which sells the drill as product 901, with stock sending on."""

	def setUp(self):
		super().setUp()
		frappe.cache.delete_value(f"{RECORDS_KEY}:{self.store}")
		self.other = erp.warehouse("Bridge Not For The Shop")
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.send_stock = 1
		doc.set("stock_warehouses", [{"warehouse": self.warehouse}])
		doc.save(ignore_permissions=True)
		erp.stock(self.item, self.warehouse, 10)

	def figure(self):
		return may_be_sold(self.item, [self.warehouse])

	def till_sale(self, name, quantity, warehouse=None, consolidated=None, docstatus=1):
		"""A till sale as ERPNext keeps it, written straight to its tables (no POS Profile needed)."""
		invoice = frappe.new_doc("POS Invoice")
		invoice.name = name
		invoice.docstatus = docstatus
		invoice.consolidated_invoice = consolidated
		invoice.db_insert()
		row = invoice.append(
			"items",
			{
				"item_code": self.item,
				"warehouse": warehouse or self.warehouse,
				"stock_qty": quantity,
				"qty": quantity,
			},
		)
		row.docstatus = docstatus
		row.db_insert()


class TestOpenWebOrders(NotYetBookedCase):
	def test_an_order_with_no_sales_order_yet_is_left_out_of_the_figure(self):
		self.read(order(9101))
		self.assertEqual(self.figure(), 8)
		counts = queue_stock(self.store, commit=False)
		self.assertEqual(counts["listed"], 1)
		payload = json.loads(
			frappe.get_all(
				CHANGE,
				filters={"external_instance": self.store, "operation": STOCK},
				pluck="payload",
			)[0]
		)
		self.assertEqual((payload["stock_quantity"], payload["not_yet_booked"]), (8, 2))

	def test_a_draft_sales_order_holds_its_own_lines_and_a_submitted_one_is_left_to_erpnext(self):
		self.read(order(9102))
		self.assertEqual(make_sales_order(f"{self.store}-o-9102"), MADE)
		sales_order = frappe.db.get_value(ORDER, f"{self.store}-o-9102", "sales_order")
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "docstatus"), 0)
		self.assertEqual(self.figure(), 8)
		# A person changed the draft to 3 drills: the draft's lines count, not the store's.
		frappe.db.set_value("Sales Order Item", {"parent": sales_order}, {"qty": 3, "stock_qty": 3})
		self.assertEqual(self.figure(), 7)
		# Submitted, ERPNext reserves it in the Bin; the store app no longer counts it.
		frappe.db.set_value("Sales Order", sales_order, "docstatus", 1)
		frappe.db.set_value("Sales Order Item", {"parent": sales_order}, "docstatus", 1)
		self.assertEqual(self.figure(), 10)
		frappe.db.set_value("Sales Order", sales_order, "docstatus", 2)
		self.assertEqual(self.figure(), 10)

	def test_pending_on_hold_and_completed_orders_count_and_withdrawn_ones_do_not(self):
		self.read(
			order(9103, status="pending"),
			order(9104, status="on-hold"),
			order(9105, status="completed"),
			order(9106, status="cancelled"),
			order(9107, status="failed"),
			order(9108, status="refunded"),
		)
		self.assertEqual(self.figure(), 4)

	def test_an_order_the_shop_holds_for_its_money_counts_though_it_has_no_draft(self):
		self.read(order(9111, status="on-hold", date_paid_gmt=None, transaction_id="", payment_method="bacs"))
		self.assertEqual(make_sales_orders(store=self.store)[MADE], 0)
		self.assertIsNone(frappe.db.get_value(ORDER, f"{self.store}-o-9111", "sales_order"))
		self.assertEqual(self.figure(), 8)
		# Cancelled at the shop because the money never came: its pieces are free again.
		self.read(
			order(9111, status="cancelled", date_paid_gmt=None, transaction_id="", payment_method="bacs")
		)
		self.assertEqual(self.figure(), 10)

	def test_orders_a_person_settled_do_not_count(self):
		self.read(order(9109), order(9110))
		frappe.db.set_value(ORDER, f"{self.store}-o-9109", "intake_state", "Dealt With by Hand")
		frappe.db.set_value(ORDER, f"{self.store}-o-9110", "intake_state", NOT_FOR_ERPNEXT)
		self.assertEqual(self.figure(), 10)

	def test_an_order_for_another_warehouse_does_not_count(self):
		self.read(order(9111))
		frappe.db.set_value(CONNECTION, self.connection, "order_warehouse", self.other)
		self.assertEqual(self.figure(), 10)

	def test_a_line_with_no_known_product_is_not_counted_and_nothing_fails(self):
		self.read(order(9112, lines=[{"name": "Unknown", "product_id": 999, "quantity": 4, "total": "1"}]))
		self.assertEqual(self.figure(), 10)

	def test_never_below_nought_and_in_whole_packs(self):
		self.read(order(9113, lines=[{"name": "Drill", "product_id": 901, "quantity": 12, "total": "1"}]))
		self.assertEqual(self.figure(), 0)
		erp.stock(self.item, self.warehouse, 120)
		self.assertEqual(may_be_sold(self.item, [self.warehouse], pack=50), 2)


class TestTheTillSaysWhatOrdersWaitFor(NotYetBookedCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("Bridge Dispatch Settings", "warn_at_till", 1)
		frappe.clear_messages()

	def said(self, quantity, **values):
		doc = frappe.new_doc("Sales Invoice")
		doc.update({"is_pos": 1, **values})
		doc.append(
			"items",
			{"item_code": self.item, "warehouse": self.warehouse, "qty": quantity, "stock_qty": quantity},
		)
		frappe.clear_messages()
		on_till_sale(doc)
		return " ".join(message["message"] for message in frappe.get_message_log())

	def test_it_names_the_goods_an_order_not_yet_accepted_waits_for(self):
		self.read(order(9130))
		self.assertEqual(self.said(8), "")
		words = self.said(9)
		self.assertIn(f"10 on the shelf in {self.warehouse}, and orders wait for 2", words)
		self.assertIn("The sale can go on", words)

	def test_an_accepted_order_counts_and_a_till_sale_not_yet_closed_is_off_the_shelf(self):
		erp.stock(self.item, self.warehouse, 10, reserved=4)
		self.till_sale("BRIDGE-POS-WARN", 3)
		self.assertEqual(self.said(3), "")
		self.assertIn("7 on the shelf", self.said(4))

	def test_with_no_order_waiting_the_till_is_left_alone(self):
		self.assertEqual(self.said(50), "")

	def test_off_a_return_and_a_desk_invoice_say_nothing(self):
		self.read(order(9131))
		self.assertEqual(self.said(9, is_pos=0), "")
		self.assertEqual(self.said(9, is_return=1), "")
		frappe.db.set_single_value("Bridge Dispatch Settings", "warn_at_till", 0)
		self.assertEqual(self.said(9), "")

	def test_a_fault_here_never_stops_a_sale(self):
		with patch("cetech_commerce_bridge.till_warning.open_web_orders", side_effect=RuntimeError("no")):
			self.assertEqual(self.said(9), "")


class TestOpenTillSales(NotYetBookedCase):
	def test_a_till_sale_not_yet_closed_is_left_out_until_the_pos_closing(self):
		self.till_sale("BRIDGE-POS-1", 3)
		self.assertEqual(self.figure(), 7)
		# At the POS closing ERPNext consolidates it and moves the stock itself.
		frappe.db.set_value("POS Invoice", "BRIDGE-POS-1", "consolidated_invoice", "SINV-CLOSED")
		self.assertEqual(self.figure(), 10)

	def test_drafts_cancelled_sales_and_other_warehouses_do_not_count(self):
		self.till_sale("BRIDGE-POS-2", 2, docstatus=0)
		self.till_sale("BRIDGE-POS-3", 2, docstatus=2)
		self.till_sale("BRIDGE-POS-4", 2, warehouse=self.other)
		self.assertEqual(self.figure(), 10)

	def test_web_orders_and_till_sales_add_up(self):
		self.read(order(9114))
		self.till_sale("BRIDGE-POS-5", 3)
		self.assertEqual(self.figure(), 5)
		self.assertEqual(not_yet_booked([self.warehouse], {self.item})[self.item], 5)


class TestWithinAMinute(NotYetBookedCase):
	def test_a_new_store_order_notes_its_items_and_the_minute_round_sends_only_those(self):
		frappe.cache.delete_value(CHANGED_ITEMS)
		self.read(order(9115))
		self.assertIn(self.item.encode(), frappe.cache.smembers(CHANGED_ITEMS))
		queue_changed_items(commit=False)
		changes = frappe.get_all(
			CHANGE, filters={"external_instance": self.store, "operation": STOCK}, pluck="payload"
		)
		self.assertEqual([json.loads(payload)["stock_quantity"] for payload in changes], [8])
		# The note is used up: the next minute has nothing to do.
		self.assertFalse(frappe.cache.smembers(CHANGED_ITEMS))

	def test_an_item_the_store_does_not_sell_puts_nothing_on_the_list(self):
		note_changed_items(["NOT-A-SHOP-ITEM"])
		queue_changed_items(commit=False)
		self.assertFalse(
			frappe.get_all(CHANGE, filters={"external_instance": self.store, "operation": STOCK})
		)

	def test_the_rounds_are_timed_every_minute_and_every_five_minutes(self):
		from cetech_commerce_bridge import hooks

		cron = hooks.scheduler_events["cron"]
		self.assertIn("cetech_commerce_bridge.woocommerce.stock.queue_changed_items", cron["* * * * *"])
		self.assertIn("cetech_commerce_bridge.woocommerce.stock.queue_due_stores", cron["*/5 * * * *"])
		self.assertIn(
			"cetech_commerce_bridge.woocommerce.stock.refresh_due_stores", hooks.scheduler_events["hourly"]
		)
		# Beside it stands the note for customers who asked for the goods (customer_requests.py).
		self.assertIn(
			"cetech_commerce_bridge.woocommerce.stock.on_stock_ledger_entry",
			hooks.doc_events["Stock Ledger Entry"]["on_submit"],
		)

	def test_a_note_never_stops_a_stock_movement(self):
		from unittest.mock import patch

		with patch.object(frappe.cache, "sadd", side_effect=ConnectionError("no cache")):
			note_changed_items([self.item])


class TestExpiredBatches(StockCase):
	"""ERPNext keeps goods past their expiry date in its stock figure, and refuses to sell them."""

	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("Stock Settings", "enable_serial_and_batch_no_for_item", 1)

	def batched(self, code, number):
		_model, item = self.simple(code, number)
		frappe.db.set_value("Item", item, {"has_batch_no": 1, "has_expiry_date": 1, "is_stock_item": 1})
		frappe.clear_document_cache("Item", item)
		return item

	def batch(self, item, name, days):
		return (
			frappe.get_doc(
				{
					"doctype": "Batch",
					"batch_id": name,
					"item": item,
					"manufacturing_date": frappe.utils.add_days(frappe.utils.nowdate(), -400),
					"expiry_date": frappe.utils.add_days(frappe.utils.nowdate(), days),
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def move(self, item, batch, quantity, into=None, out_of=None):
		"""A real stock entry, as ERPNext books it, with its batch."""
		entry = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"company": erp.COMPANY,
				"stock_entry_type": "Material Receipt" if into else "Material Issue",
				"purpose": "Material Receipt" if into else "Material Issue",
				"items": [
					{
						"item_code": item,
						"qty": quantity,
						"t_warehouse": into,
						"s_warehouse": out_of,
						"batch_no": batch,
						"use_serial_batch_fields": 1,
						"basic_rate": 10,
						"allow_zero_valuation_rate": 1,
					}
				],
			}
		)
		entry.insert(ignore_permissions=True)
		entry.submit()

	def expire(self, batch, days):
		frappe.db.set_value(
			"Batch", batch, "expiry_date", frappe.utils.add_days(frappe.utils.nowdate(), days)
		)

	def test_goods_past_their_expiry_date_are_left_out(self):
		item = self.batched("stk-exp", 751)
		good, old = self.batch(item, "BTC-GOOD", 90), self.batch(item, "BTC-OLD", 90)
		self.move(item, good, 30, into=self.main)
		self.move(item, old, 12, into=self.main)
		self.move(item, old, 5, into=self.shop_floor)
		self.move(item, old, 2, out_of=self.main)
		both = [self.main, self.shop_floor]
		self.assertEqual(may_be_sold(item, both), 45)
		self.expire(old, 0)
		self.assertEqual(may_be_sold(item, both), 45, "On its last day ERPNext still sells it.")
		self.expire(old, -1)
		on_hand = frappe.get_all("Bin", filters={"item_code": item}, pluck="actual_qty")
		self.assertEqual(sum(on_hand), 45, "ERPNext's own figure still counts them.")
		self.assertEqual(may_be_sold(item, both), 30)
		self.assertEqual(may_be_sold(item, [self.shop_floor]), 0)
		self.assertEqual(may_be_sold(item, [self.main], pack=20), 1)
		queue_stock(self.store.name, commit=False)
		payload = json.loads(self.stock_changes()[0].payload)
		self.assertEqual(payload["stock_quantity"], 30)
		# Thrown away: nothing is left out twice.
		self.expire(old, 1)
		self.move(item, old, 10, out_of=self.main)
		self.move(item, old, 5, out_of=self.shop_floor)
		self.expire(old, -1)
		self.assertEqual(may_be_sold(item, both), 30)

	def test_orders_wait_for_the_goods_that_are_still_good(self):
		item = self.batched("stk-exp-b", 752)
		good, old = self.batch(item, "BTC-GOOD-B", 90), self.batch(item, "BTC-OLD-B", 90)
		self.move(item, good, 10, into=self.main)
		self.move(item, old, 10, into=self.main)
		self.expire(old, -5)
		frappe.db.set_value("Bin", {"item_code": item, "warehouse": self.main}, "reserved_qty", 4)
		self.assertEqual(may_be_sold(item, [self.main]), 6)

	def test_a_line_from_before_batch_bundles_counts_too(self):
		"""Stock booked by an older ERPNext names its batch on the stock ledger line itself."""
		item = self.batched("stk-exp-c", 753)
		old = self.batch(item, "BTC-OLD-C", 90)
		self.move(item, old, 8, into=self.main)
		frappe.db.set_value(
			"Stock Ledger Entry", {"item_code": item}, {"serial_and_batch_bundle": None, "batch_no": old}
		)
		self.expire(old, -1)
		self.assertEqual(may_be_sold(item, [self.main]), 0)

	def test_an_item_without_batches_is_counted_as_before(self):
		_model, item = self.simple("stk-exp-d", 754)
		erp.stock(item, self.main, 7)
		self.assertEqual(may_be_sold(item, [self.main]), 7)
