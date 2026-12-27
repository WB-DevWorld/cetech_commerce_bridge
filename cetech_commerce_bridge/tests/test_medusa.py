# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A Medusa store: its client, its connection test, stock figures through the send list, and orders
read into draft Sales Orders, one for each company.

No store is reached: a stand-in answers as Medusa 2.24's admin API does (read against a real one
on 14 Dec 2026), and remembers what it was asked.
"""

import json
from unittest.mock import patch

import frappe
import requests
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import (
	make_family,
	make_instance,
	make_item,
	make_model,
	make_sku,
	make_system,
)

from cetech_commerce_bridge.medusa import client as medusa_client
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa import sender as medusa_sender
from cetech_commerce_bridge.medusa import stock as medusa_stock
from cetech_commerce_bridge.medusa.client import MedusaClient, MedusaWriter, SendingNotAllowed, StoreRefused
from cetech_commerce_bridge.medusa.connection import test_connection
from cetech_commerce_bridge.medusa.fulfilment import lines_sent
from cetech_commerce_bridge.medusa.sender import FULFIL
from cetech_commerce_bridge.medusa.stock import ITEMS_KEY, STOCK, erpnext_item, queue_stock
from cetech_commerce_bridge.sending import (
	CANCELLED,
	CHANGE,
	HELD_SENDING_NOT_ALLOWED,
	HELD_STORE_NOT_LIVE,
	SENT,
)
from cetech_commerce_bridge.sending.outbox import held_reason
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of, stores
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.woocommerce.stock import CHANGED_ITEMS, note_changed_items, queue_changed_items

CONNECTION = "Bridge Store Connection"
ORDER = "Bridge Store Order"
KEY = "sk_" + "5" * 40
REQUEST = "cetech_commerce_bridge.medusa.client.requests.request"
SECOND = "_Bridge Second Company"
SECOND_ABBR = "BT2"
FRONT = "sloc_FRONT1"
OTHER = "sloc_OTHER2"
LOOSE = "sloc_LOOSE3"


class Answer:
	def __init__(self, status=200, body=None):
		self.status_code = status
		self._body = body if body is not None else {}

	def json(self):
		return self._body


class StandInMedusa:
	"""Answers as a Medusa store's admin API, from what it holds. Deletes nothing, ever."""

	def __init__(self):
		self.calls = []
		self.locations = []
		self.items = []
		self.orders = []
		self.reservations = []
		self.shipping = {}
		# Which of those options the shop keeps in a set for pick-up.
		self.collected = set()
		self.products = {}
		self.trouble = None

	def request(self, method, url, params=None, json=None, auth=None, **kwargs):
		path = url.split("/admin/", 1)[1]
		self.calls.append((method, path, dict(params or {}), json, auth))
		if auth != (KEY, ""):
			return Answer(401, {"type": "unauthorized", "message": "Unauthorized"})
		if self.trouble:
			trouble = self.trouble
			if isinstance(trouble, Exception):
				raise trouble
			return Answer(trouble, {"type": "trouble", "message": "secret details " + KEY})
		if method == "POST" and path.endswith("/fulfillments"):
			return self._fulfil(path, json)
		if method == "POST" and (path.endswith("/shipments") or path.endswith("/mark-as-delivered")):
			return self._shipping_news(path, json)
		if method == "POST":
			return self._set_level(path, json)
		if path.startswith("inventory-items/") and path.count("/") == 1:
			found = [row for row in self.items if row["id"] == path.split("/", 1)[1]]
			return Answer(200, {"inventory_item": found[0]}) if found else Answer(404, {"type": "not_found"})
		if path.startswith("orders/") and path.count("/") == 1:
			found = [row for row in self.orders if row["id"] == path.split("/", 1)[1]]
			return Answer(200, {"order": found[0]}) if found else Answer(404, {"type": "not_found"})
		lists = {
			"stock-locations": ("stock_locations", self.locations),
			"inventory-items": ("inventory_items", self.items),
			"orders": ("orders", self.orders),
			"regions": ("regions", [{"id": "reg_GH", "currency_code": erp.currency().lower()}]),
			"products": ("products", [{"id": key} for key in self.products]),
		}
		if path in lists:
			key, rows = lists[path]
			return self._page(key, rows, params)
		if path == "reservations":
			wanted = set((params or {}).get("line_item_id[]") or [])
			rows = [row for row in self.reservations if row["line_item_id"] in wanted]
			return self._page("reservations", rows, params)
		if path.startswith("shipping-options/"):
			option = path.split("/", 1)[1]
			if option not in self.shipping:
				return Answer(404, {"type": "not_found"})
			kept_in = {"location": {"id": self.shipping[option]}}
			if "service_zone.fulfillment_set.type" in str((params or {}).get("fields") or "").split(","):
				kept_in["type"] = "pickup" if option in self.collected else "shipping"
			return Answer(
				200,
				{
					"shipping_option": {
						"id": option,
						"service_zone": {"fulfillment_set": kept_in},
					}
				},
			)
		if path.startswith("products/"):
			product = path.split("/", 1)[1]
			return Answer(200, {"product": {"id": product, "metadata": self.products.get(product) or {}}})
		return Answer(404, {"type": "not_found"})

	def _page(self, key, rows, params):
		offset = int((params or {}).get("offset") or 0)
		limit = int((params or {}).get("limit") or 50)
		return Answer(200, {key: rows[offset : offset + limit], "count": len(rows), "offset": offset})

	def _fulfil(self, path, body):
		order_id = path.split("/")[1]
		for order in self.orders:
			if order["id"] != order_id:
				continue
			fulfilments = order.setdefault("fulfillments", [])
			fulfilments.append(
				{
					"id": f"ful_{len(fulfilments) + 1}",
					"location_id": body["location_id"],
					"metadata": body.get("metadata") or {},
				}
			)
			for row in body["items"]:
				for line in order["items"]:
					if line["id"] == row["id"]:
						detail = line.setdefault("detail", {})
						detail["fulfilled_quantity"] = detail.get("fulfilled_quantity", 0) + row["quantity"]
			done = all(
				line.get("detail", {}).get("fulfilled_quantity", 0) >= line["quantity"]
				for line in order["items"]
			)
			order["fulfillment_status"] = "fulfilled" if done else "partially_fulfilled"
			return Answer(200, {"order": order})
		return Answer(404, {"type": "not_found"})

	def _shipping_news(self, path, body):
		_orders, order_id, _fulfilments, fulfilment_id, what = path.split("/")
		for order in self.orders:
			for fulfilment in order.get("fulfillments") or [] if order["id"] == order_id else []:
				if fulfilment["id"] != fulfilment_id:
					continue
				if what == "shipments":
					fulfilment["shipped_at"] = "2026-12-24T10:00:00Z"
					fulfilment["labels"] = body.get("labels") or []
				else:
					fulfilment["delivered_at"] = "2026-12-24T12:00:00Z"
				return Answer(200, {"order": order})
		return Answer(404, {"type": "not_found"})

	def _set_level(self, path, body):
		_items, item_id, _levels, location_id = path.split("/")
		for item in self.items:
			if item["id"] != item_id:
				continue
			for level in item["location_levels"]:
				if level["location_id"] == location_id:
					level["stocked_quantity"] = body["stocked_quantity"]
					level["available_quantity"] = body["stocked_quantity"] - level.get("reserved_quantity", 0)
					return Answer(200, {"inventory_item": item})
		return Answer(404, {"type": "not_found", "message": "Item is not stocked at location"})

	def writes(self):
		return [call for call in self.calls if call[0] != "GET"]


def second_company():
	"""A second company of the tests, for an order that two companies share."""
	erp.test_company()
	if not frappe.db.exists("Company", SECOND):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": SECOND,
				"abbr": SECOND_ABBR,
				"default_currency": erp.currency(),
				"country": frappe.db.get_value("Company", erp.COMPANY, "country"),
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)
	full = f"Medusa Other - {SECOND_ABBR}"
	if not frappe.db.exists("Warehouse", full):
		frappe.get_doc({"doctype": "Warehouse", "warehouse_name": "Medusa Other", "company": SECOND}).insert(
			ignore_permissions=True
		)
	return SECOND


class MedusaCase(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# Two companies and their charts of accounts take seconds to make: made once, and kept.
		erp.test_company()
		second_company()
		erp.selling_setup()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		system = frappe.db.get_value("PIM External System", {"system_code": MEDUSA}, "name")
		self.system = system or make_system(MEDUSA, "Medusa").name
		self.store = make_instance(
			"medusa_test_store",
			"Medusa Test Store",
			self.system,
			outbound_mode="Live",
			base_url="http://localhost:9000",
		)
		self.medusa = StandInMedusa()
		patcher = patch(REQUEST, side_effect=self.medusa.request)
		patcher.start()
		self.addCleanup(patcher.stop)
		medusa_orders._product_companies.clear()
		self.front = erp.warehouse("Medusa Front")
		self.tax = erp.account("Medusa Tax", "Tax")
		self.delivery = erp.account("Medusa Delivery", "Chargeable")
		self.medusa.locations = [
			{
				"id": FRONT,
				"name": "Front store",
				"metadata": {
					"company": "first",
					"erpnext_company": erp.COMPANY,
					"erpnext_warehouse": self.front,
					"erpnext_cost_center": f"Main - {erp.ABBR}",
					"erpnext_tax_account": self.tax,
					"erpnext_delivery_account": self.delivery,
				},
			},
			{
				"id": OTHER,
				"name": "Other store",
				"metadata": {
					"company": "second",
					"erpnext_company": SECOND,
					"erpnext_warehouse": f"Medusa Other - {SECOND_ABBR}",
					"erpnext_cost_center": f"Main - {SECOND_ABBR}",
				},
			},
			{"id": LOOSE, "name": "Loose store", "metadata": {}},
		]

	def connect(self, access="Read and Write", allowed=1, **values):
		doc = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": self.store.name,
				"medusa_secret_key": KEY,
				"key_access": access,
				"sending_allowed": allowed,
				**values,
			}
		).insert(ignore_permissions=True)
		return doc.name


class TestTheClient(MedusaCase):
	def test_the_connection_knows_it_is_a_medusa_store_and_takes_a_local_address(self):
		name = self.connect()
		self.assertEqual(frappe.db.get_value(CONNECTION, name, "store_kind"), MEDUSA)
		self.assertEqual(kind_of(self.store.name), MEDUSA)

	def test_a_publishable_key_is_refused_in_the_secret_key_box(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": CONNECTION,
					"external_instance": self.store.name,
					"medusa_secret_key": "pk_" + "1" * 40,
				}
			).insert(ignore_permissions=True)

	def test_an_http_address_elsewhere_is_refused(self):
		frappe.db.set_value("PIM External Instance", self.store.name, "base_url", "http://shop.example.com")
		with self.assertRaises(frappe.ValidationError):
			self.connect()
		self.assertTrue(medusa_client.address_allowed("https://shop.example.com"))
		self.assertTrue(medusa_client.address_allowed("http://127.0.0.1:9000"))
		self.assertFalse(medusa_client.address_allowed("http://shop.example.com"))

	def test_it_reads_with_the_secret_key_as_the_basic_user_name(self):
		client = MedusaClient(self.connect())
		self.assertEqual([row["id"] for row in client.stock_locations()], [FRONT, OTHER, LOOSE])
		method, path, params, body, auth = self.medusa.calls[0]
		self.assertEqual((method, path, body, auth), ("GET", "stock-locations", None, (KEY, "")))
		self.assertEqual(params["fields"], "id,name,metadata")

	def test_it_reads_every_page(self):
		self.medusa.items = [{"id": f"iitem_{n}", "sku": f"S{n}", "location_levels": []} for n in range(120)]
		rows = MedusaClient(self.connect()).inventory_items()
		self.assertEqual(len(rows), 120)
		self.assertEqual(len([call for call in self.medusa.calls if call[1] == "inventory-items"]), 3)

	def test_a_refusal_says_the_store_s_short_reason_and_never_the_key(self):
		self.medusa.trouble = 400
		with self.assertRaises(StoreRefused) as caught:
			MedusaClient(self.connect()).get("regions")
		self.assertEqual(caught.exception.status, 400)
		self.assertNotIn(KEY, str(caught.exception))
		self.assertNotIn("secret details", str(caught.exception))

	def test_the_only_write_is_a_stock_level_and_it_needs_sending_allowed(self):
		connection = self.connect(allowed=0)
		with self.assertRaises(SendingNotAllowed):
			MedusaWriter(connection)
		frappe.db.set_value(CONNECTION, connection, "sending_allowed", 1)
		writer = MedusaWriter(connection)
		with self.assertRaises(ValueError):
			writer._call("POST", "products/prod_1/delete", body={"title": "x"})
		with self.assertRaises(ValueError):
			writer._call("DELETE", "inventory-items/iitem_1/location-levels/sloc_1")
		with self.assertRaises(ValueError):
			writer.set_stocked_quantity("iitem_1/../x", FRONT, 1)
		with self.assertRaises(ValueError):
			writer.set_stocked_quantity("iitem_1", FRONT, -1)
		self.assertEqual(self.medusa.writes(), [])

	def test_a_line_that_drops_after_a_write_left_is_not_taken_as_nothing_sent(self):
		self.medusa.items = [
			{"id": "iitem_A", "sku": "S", "location_levels": [{"location_id": FRONT, "stocked_quantity": 1}]}
		]
		writer = MedusaWriter(self.connect())
		self.medusa.trouble = requests.ReadTimeout("ReadTimeout")
		with self.assertRaises(medusa_client.AnswerLost):
			writer.set_stocked_quantity("iitem_A", FRONT, 3)
		self.medusa.trouble = requests.ConnectionError("NewConnectionError: Connection refused")
		with self.assertRaises(medusa_client.StoreUnreachable):
			writer.set_stocked_quantity("iitem_A", FRONT, 3)


class TestTheConnectionTest(MedusaCase):
	def test_it_reads_and_says_which_locations_can_be_used(self):
		name = self.connect()
		self.medusa.products = {"prod_1": {}, "prod_2": {}}
		self.assertEqual(test_connection(name), "Works")
		doc = frappe.get_doc(CONNECTION, name)
		self.assertEqual(doc.store_main_currency, erp.currency())
		self.assertEqual(doc.products_at_store, 2)
		self.assertIn("3 stock locations; 2 name an ERPNext company and warehouse", doc.last_test_note)
		self.assertIn("Loose store", doc.last_test_note)
		self.assertEqual(self.medusa.writes(), [])
		self.assertEqual({call[0] for call in self.medusa.calls}, {"GET"})

	def test_a_wrong_key_is_refused_and_said_so(self):
		name = self.connect()
		with patch("cetech_commerce_bridge.medusa.client.get_decrypted_password", return_value="sk_wrong"):
			self.assertEqual(test_connection(name), "Refused")
		self.assertIn("did not accept the key", frappe.db.get_value(CONNECTION, name, "last_test_note"))

	def test_without_a_key_nothing_is_asked(self):
		name = (
			frappe.get_doc({"doctype": CONNECTION, "external_instance": self.store.name})
			.insert(ignore_permissions=True)
			.name
		)
		self.assertEqual(test_connection(name), "No Key")
		self.assertEqual(self.medusa.calls, [])

	def test_a_location_naming_another_company_s_warehouse_is_set_aside(self):
		self.medusa.locations[0]["metadata"]["erpnext_warehouse"] = f"Medusa Other - {SECOND_ABBR}"
		self.assertEqual(test_connection(self.connect()), "Works")
		note = frappe.db.get_value(CONNECTION, self.store.name, "last_test_note")
		self.assertIn("1 names an ERPNext company and warehouse", note)
		self.assertIn("is not a warehouse of", note)


class StockCase(MedusaCase):
	def setUp(self):
		super().setUp()
		self.item = make_item("MEDUSA-DRILL", item_name="Medusa drill").name
		self.medusa.items = [
			{
				"id": "iitem_DRILL",
				"sku": self.item,
				"location_levels": [
					{
						"location_id": FRONT,
						"stocked_quantity": 25,
						"reserved_quantity": 4,
						"available_quantity": 21,
					},
					{
						"location_id": LOOSE,
						"stocked_quantity": 5,
						"reserved_quantity": 0,
						"available_quantity": 5,
					},
				],
			},
			{
				"id": "iitem_NOITEM",
				"sku": "NOT-IN-ERPNEXT",
				"location_levels": [{"location_id": FRONT, "stocked_quantity": 2}],
			},
		]
		erp.stock(self.item, self.front, 40, reserved=7)

	def changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": STOCK},
			fields=["name", "status", "business_key", "payload"],
			order_by="creation asc",
		)


class TestStockFigures(StockCase):
	def test_a_figure_goes_on_the_list_for_each_usable_location_and_again_only_when_it_changes(self):
		self.connect(send_stock=1)
		counts = queue_stock(self.store.name, commit=False)
		self.assertEqual(
			(counts["levels"], counts["listed"], counts["no_item"], counts["no_location"]), (3, 1, 1, 1)
		)
		[change] = self.changes()
		payload = json.loads(change.payload)
		self.assertEqual(change.business_key, f"stock:iitem_DRILL:{FRONT}")
		self.assertEqual(
			(payload["inventory_item_id"], payload["location_id"], payload["stocked_quantity"]),
			# 40 on hand, 7 reserved by Sales Orders, Medusa's own 4 added back, 2 kept back.
			("iitem_DRILL", FRONT, 35),
		)
		self.assertEqual(payload["warehouse"], self.front)
		self.assertEqual(queue_stock(self.store.name, commit=False)["unchanged"], 1)
		erp.stock(self.item, self.front, 40, reserved=0)
		self.assertEqual(queue_stock(self.store.name, commit=False)["listed"], 1)
		self.assertEqual(self.medusa.writes(), [])

	def test_a_lost_answer_never_holds_back_the_next_figure(self):
		self.connect(send_stock=1)
		queue_stock(self.store.name, commit=False)
		[change] = self.changes()
		for trouble in (requests.ReadTimeout("slow"), 500):
			self.medusa.trouble = trouble
			frappe.db.set_value(CHANGE, change.name, "next_attempt_after", None)
			self.assertEqual(process_change(change.name, commit=False), "failed")
		self.medusa.trouble = None
		erp.stock(self.item, self.front, 40, reserved=0)
		queue_stock(self.store.name, commit=False)
		old, new = self.changes()
		self.assertEqual((old.status, new.status), ("Replaced", "Waiting"))
		self.assertEqual(process_change(new.name, commit=False), "sent")

	def test_a_figure_changed_at_the_store_is_put_right(self):
		"""ERPNext is where stock is kept: a level someone edited in Medusa gets its figure again."""
		self.connect(send_stock=1)
		queue_stock(self.store.name, commit=False)
		# Still on its way: not listed twice.
		self.assertEqual(queue_stock(self.store.name, commit=False)["listed"], 0)
		[change] = self.changes()
		process_change(change.name, commit=False)
		self.assertEqual(queue_stock(self.store.name, commit=False)["listed"], 0)
		level = next(
			row
			for item in self.medusa.items
			if item["id"] == "iitem_DRILL"
			for row in item["location_levels"]
			if row["location_id"] == FRONT
		)
		level["stocked_quantity"] = 500
		self.assertEqual(queue_stock(self.store.name, commit=False)["listed"], 1)
		process_change(self.changes()[-1].name, commit=False)
		self.assertEqual(level["stocked_quantity"], 35)

	def test_a_family_s_units_kept_back_take_the_place_of_the_two(self):
		family = make_family("medusa_buffer_family", "Medusa Buffer Family", []).name
		model = make_model("medusa_buffer_model", "Medusa buffer model", family, no_manufacturer_model=1)
		make_sku(model.name, self.item)
		connection = frappe.get_doc(CONNECTION, self.connect(send_stock=1))
		connection.append("stock_hold_back", {"product_family": family, "units": 10})
		connection.save(ignore_permissions=True)
		queue_stock(self.store.name, commit=False)
		[change] = self.changes()
		self.assertEqual(json.loads(change.payload)["stocked_quantity"], 40 - 7 + 4 - 10)

	def test_a_family_with_nought_kept_back_keeps_none(self):
		family = make_family("medusa_none_family", "Medusa None Family", []).name
		model = make_model("medusa_none_model", "Medusa none model", family, no_manufacturer_model=1)
		make_sku(model.name, self.item)
		connection = frappe.get_doc(CONNECTION, self.connect(send_stock=1))
		connection.append("stock_hold_back", {"product_family": family, "units": 0})
		connection.save(ignore_permissions=True)
		queue_stock(self.store.name, commit=False)
		[change] = self.changes()
		self.assertEqual(json.loads(change.payload)["stocked_quantity"], 40 - 7 + 4)

	def test_never_below_nought(self):
		self.connect(send_stock=1)
		erp.stock(self.item, self.front, 1, reserved=0)
		self.medusa.items[0]["location_levels"][0]["reserved_quantity"] = 0
		queue_stock(self.store.name, commit=False)
		[change] = self.changes()
		self.assertEqual(json.loads(change.payload)["stocked_quantity"], 0)

	def test_a_pim_code_at_the_store_finds_its_erpnext_item(self):
		family = make_family("medusa_stock_family", "Medusa Stock Family", []).name
		model = make_model("medusa_stock_model", "Medusa stock model", family, no_manufacturer_model=1)
		item = make_item("MEDUSA-SKU-ITEM").name
		sku = make_sku(model.name, item)
		self.assertEqual(erpnext_item(sku.sku_code), item)
		self.assertEqual(erpnext_item(item), item)
		# Written with other capitals at the store: the Item under its own code.
		self.assertEqual(erpnext_item(item.lower()), item)
		self.assertIsNone(erpnext_item("NOWHERE-0001"))

	def test_the_sender_sets_the_level_and_reads_it_back(self):
		self.connect(send_stock=1)
		queue_stock(self.store.name, commit=False)
		[change] = self.changes()
		self.assertEqual(process_change(change.name, commit=False), "sent")
		self.assertEqual(frappe.db.get_value(CHANGE, change.name, "status"), SENT)
		[(method, path, _params, body, auth)] = self.medusa.writes()
		self.assertEqual(
			(method, path, body, auth),
			(
				"POST",
				f"inventory-items/iitem_DRILL/location-levels/{FRONT}",
				{"stocked_quantity": 35},
				(KEY, ""),
			),
		)
		self.assertEqual(self.medusa.items[0]["location_levels"][0]["stocked_quantity"], 35)
		attempt = frappe.get_all(
			"Bridge Send Attempt",
			filters={"outgoing_change": change.name},
			fields=["outcome", "external_reference", "error_message"],
		)[0]
		self.assertEqual(attempt.external_reference, f"iitem_DRILL@{FRONT}")
		self.assertIn("31 can be bought online", attempt.error_message or "")

	def test_nothing_goes_unless_the_store_is_live_and_sending_is_allowed(self):
		connection = self.connect(allowed=0, send_stock=1)
		queue_stock(self.store.name, commit=False)
		[change] = self.changes()
		self.assertEqual(held_reason(change.name), HELD_SENDING_NOT_ALLOWED)
		self.assertEqual(process_change(change.name, commit=False), "held")
		frappe.db.set_value(CONNECTION, connection, "sending_allowed", 1)
		frappe.db.set_value("PIM External Instance", self.store.name, "outbound_mode", "Dry Run")
		self.assertEqual(held_reason(change.name), HELD_STORE_NOT_LIVE)
		self.assertEqual(process_change(change.name, commit=False), "held")
		self.assertEqual(self.medusa.writes(), [])

	def test_a_level_the_store_does_not_have_is_refused_and_never_made(self):
		self.connect(send_stock=1)
		queue_stock(self.store.name, commit=False)
		[change] = self.changes()
		self.medusa.items[0]["location_levels"] = []
		process_change(change.name, commit=False)
		attempt = frappe.get_all(
			"Bridge Send Attempt",
			filters={"outgoing_change": change.name},
			fields=["outcome", "error_code"],
		)[0]
		self.assertEqual((attempt.outcome, attempt.error_code), ("Refused", "not_at_store"))
		self.assertEqual(len(self.medusa.writes()), 1)

	def test_each_kind_s_hourly_work_takes_only_its_own_stores(self):
		self.connect(send_stock=1)
		self.assertIn(self.store.name, stores({"send_stock": 1}, kind=MEDUSA))
		self.assertNotIn(self.store.name, stores({"send_stock": 1}))


class TestWithinAMinute(StockCase):
	def setUp(self):
		super().setUp()
		frappe.cache.delete_value(f"{ITEMS_KEY}:{self.store.name}")
		frappe.cache.delete_value(CHANGED_ITEMS)

	def item_reads(self):
		return [
			call for call in self.medusa.calls if call[0] == "GET" and call[1].startswith("inventory-items")
		]

	def test_the_minute_round_reads_only_the_changed_item_and_lists_its_new_figure(self):
		self.connect(send_stock=1)
		queue_stock(self.store.name, commit=False)
		self.assertEqual(len(self.changes()), 1)
		erp.stock(self.item, self.front, 40, reserved=0)
		self.medusa.calls.clear()
		note_changed_items([self.item])
		queue_changed_items(commit=False)
		self.assertEqual([call[1] for call in self.item_reads()], ["inventory-items/iitem_DRILL"])
		newest = json.loads(self.changes()[-1].payload)
		# 40 on hand, nothing reserved now, Medusa's own 4 added back, 2 kept back.
		self.assertEqual(newest["stocked_quantity"], 42)
		self.assertFalse(frappe.cache.smembers(CHANGED_ITEMS))

	def test_without_a_kept_read_the_minute_round_reads_the_whole_store_once(self):
		self.connect(send_stock=1)
		note_changed_items([self.item])
		queue_changed_items(commit=False)
		self.assertEqual([call[1] for call in self.item_reads()], ["inventory-items"])
		self.assertEqual(len(self.changes()), 1)
		self.assertEqual(
			frappe.cache.get_value(f"{ITEMS_KEY}:{self.store.name}"),
			{"iitem_DRILL": self.item, "iitem_NOITEM": None},
		)

	def test_an_item_the_store_does_not_have_reads_nothing(self):
		self.connect(send_stock=1)
		queue_stock(self.store.name, commit=False)
		self.medusa.calls.clear()
		note_changed_items(["NOT-A-MEDUSA-ITEM"])
		queue_changed_items(commit=False)
		self.assertEqual(self.medusa.calls, [])

	def test_past_the_minute_s_limit_the_rest_wait_for_the_next_minute(self):
		self.connect(send_stock=1)
		queue_stock(self.store.name, commit=False)
		frappe.cache.set_value(
			f"{ITEMS_KEY}:{self.store.name}", {"iitem_DRILL": self.item, "iitem_ZLATER": "MEDUSA-LATER"}
		)
		with patch.object(medusa_stock, "MINUTE_LIMIT", 1):
			queue_stock(self.store.name, commit=False, only_items={self.item, "MEDUSA-LATER"})
		self.assertIn(b"MEDUSA-LATER", frappe.cache.smembers(CHANGED_ITEMS))

	def test_a_store_that_is_not_sending_stock_is_left_alone(self):
		self.connect(send_stock=0)
		self.medusa.calls.clear()
		note_changed_items([self.item])
		queue_changed_items(commit=False)
		self.assertEqual(self.medusa.calls, [])


class OrderCase(MedusaCase):
	def setUp(self):
		super().setUp()
		self.drill = make_item("MEDUSA-ORDER-DRILL", item_name="Medusa order drill").name
		self.paint = make_item("MEDUSA-ORDER-PAINT", item_name="Medusa order paint").name
		self.connection = self.connect(
			drafts_from="2026-12-01", order_price_list=erp.PRICE_LIST, access="Read Only", allowed=0
		)
		self.medusa.shipping = {"so_PICKUP": FRONT}
		self.medusa.products = {"prod_PAINT": {"company": "second"}}

	def order(self, number="order_ONE", payment="authorized", status="pending", paint=True):
		currency = erp.currency().lower()
		line = number.split("_", 1)[1]
		items = [
			{
				"id": f"ordli_{line}D",
				"title": "Drill",
				"variant_sku": self.drill,
				"product_id": "prod_DRILL",
				"quantity": 2,
				"total": 900,
				"tax_total": 150,
				"discount_total": 0,
			}
		]
		if paint:
			items.append(
				{
					"id": f"ordli_{line}P",
					"title": "Paint",
					"variant_sku": self.paint,
					"product_id": "prod_PAINT",
					"quantity": 1,
					"total": 120,
					"tax_total": 0,
					"discount_total": 0,
				}
			)
		self.medusa.reservations.append({"line_item_id": f"ordli_{line}D", "location_id": FRONT})
		record = {
			"id": number,
			"display_id": 7 + len(self.medusa.orders),
			"status": status,
			"payment_status": payment,
			"email": "Buyer@Example.com",
			"currency_code": currency,
			"created_at": "2026-12-14T09:00:00.000Z",
			"items": items,
			"shipping_methods": [
				{
					"id": "osm_1",
					"name": "Pick up",
					"shipping_option_id": "so_PICKUP",
					"total": 30,
					"tax_total": 5,
				}
			],
			"shipping_address": {"first_name": "Ama", "last_name": "Mensah", "phone": "0200000000"},
			"customer_ip_address": "10.0.0.1",
		}
		self.medusa.orders.append(record)
		return record

	def parts(self, number="order_ONE"):
		return frappe.get_all(
			ORDER,
			filters={"store_order_id": number},
			fields=[
				"name",
				"order_company",
				"order_warehouse",
				"order_cost_center",
				"intake_state",
				"total",
				"total_tax",
				"shipping_total",
				"sales_order",
				"problem",
			],
			order_by="name asc",
		)


class TestReadingOrders(OrderCase):
	def test_an_order_of_two_companies_becomes_two_store_orders_and_reading_again_changes_nothing(self):
		self.order()
		counts = medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual((counts["read"], counts["parts"], counts["new"]), (1, 2, 2))
		first, second = sorted(self.parts(), key=lambda row: row.order_company != erp.COMPANY)
		self.assertEqual(first.name, f"{self.store.name}-o-order_ONE-{erp.ABBR}")
		self.assertEqual(
			(first.order_company, first.order_warehouse, first.order_cost_center),
			(erp.COMPANY, self.front, f"Main - {erp.ABBR}"),
		)
		# The drill and the pick-up (sent from the front store) are the first company's.
		self.assertEqual((first.total, first.total_tax, first.shipping_total), (930, 155, 25))
		self.assertEqual(
			(second.order_company, second.order_warehouse, second.total),
			(SECOND, f"Medusa Other - {SECOND_ABBR}", 120),
		)
		record = json.loads(frappe.db.get_value(ORDER, first.name, "store_record"))
		self.assertNotIn("customer_ip_address", record)
		self.assertEqual([line["title"] for line in record["items"]], ["Drill"])
		again = medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual((again["new"], again["unchanged"]), (0, 2))
		self.assertEqual({call[0] for call in self.medusa.calls}, {"GET"})

	def test_many_orders_do_not_need_more_questions_than_one(self):
		self.order("order_ONE")
		medusa_orders.read_orders(self.store.name, commit=False)
		for_one = len(self.medusa.calls)
		for number in range(20):
			self.order(f"order_MORE{number}")
		self.medusa.calls.clear()
		counts = medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual((counts["read"], counts["parts"], counts["new"]), (21, 42, 40))
		self.assertLessEqual(len(self.medusa.calls), for_one)

	def test_more_lines_than_fit_in_one_question_are_asked_for_in_several(self):
		for number in range(3):
			self.order(f"order_MORE{number}")
		with patch.object(medusa_orders, "LINES_IN_ONE_QUESTION", 4):
			medusa_orders.read_orders(self.store.name, commit=False)
		asked = [call[2]["line_item_id[]"] for call in self.medusa.calls if call[1] == "reservations"]
		self.assertEqual([len(lines) for lines in asked], [4, 2])
		self.assertEqual({len(self.parts(f"order_MORE{number}")) for number in range(3)}, {2})

	def test_the_day_is_this_site_s_day_and_medusa_is_asked_from_its_first_moment_in_utc(self):
		with patch("cetech_commerce_bridge.medusa.orders.get_system_timezone", return_value="Asia/Kolkata"):
			medusa_orders.read_orders(self.store.name, commit=False)
		[asked] = [call[2] for call in self.medusa.calls if call[1] == "orders"]
		self.assertEqual(asked["created_at[$gte]"], "2026-11-30T18:30:00.000Z")

	def test_without_a_day_nothing_is_read(self):
		frappe.db.set_value(CONNECTION, self.connection, "drafts_from", None)
		self.order()
		self.assertEqual(medusa_orders.read_orders(self.store.name, commit=False)["read"], 0)
		self.assertEqual(self.medusa.calls, [])

	def test_a_line_no_company_can_be_told_for_waits_for_a_person(self):
		self.medusa.products = {}
		self.order()
		medusa_orders.read_orders(self.store.name, commit=False)
		for part in self.parts():
			self.assertIn(
				"held at no stock location",
				json.loads(frappe.db.get_value(ORDER, part.name, "store_record"))["cetech_part"]["problem"],
			)
		name = self.parts()[0].name
		self.assertEqual(medusa_orders.make_sales_order(name), medusa_orders.NEEDS_A_PERSON)


class TestOpenMedusaOrders(OrderCase):
	"""A Medusa order is sold before ERPNext's Bin knows it: every store's figure counts it."""

	def test_an_open_order_counts_in_its_part_s_warehouse_until_its_sales_order_is_submitted(self):
		from cetech_commerce_bridge.woocommerce.stock import not_yet_booked

		self.order(paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual(medusa_orders.open_orders([self.front], {self.drill}), {self.drill: 2})
		self.assertEqual(not_yet_booked([self.front], {self.drill}).get(self.drill), 2)
		self.assertEqual(medusa_orders.open_orders([f"Medusa Other - {SECOND_ABBR}"], {self.drill}), {})
		[part] = self.parts()
		medusa_orders.make_sales_order(part.name)
		self.assertEqual(medusa_orders.open_orders([self.front], {self.drill}), {self.drill: 2})
		frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, part.name, "sales_order")).submit()
		self.assertEqual(medusa_orders.open_orders([self.front], {self.drill}), {})

	def test_a_cancelled_or_sent_order_does_not_count(self):
		self.order("order_TWO", paint=False, status="canceled")
		record = self.order("order_THREE", paint=False)
		record["fulfillment_status"] = "fulfilled"
		medusa_orders.read_orders(self.store.name, commit=False)
		self.assertEqual(medusa_orders.open_orders([self.front], {self.drill}), {})


class TestFulfilmentBack(OrderCase):
	"""What ERPNext delivered goes back to Medusa as a fulfilment, so that it lets go of its reservation."""

	def setUp(self):
		super().setUp()
		frappe.db.set_value("Item", self.drill, "is_stock_item", 0)
		frappe.db.set_value(
			CONNECTION,
			self.connection,
			{"key_access": "Read and Write", "sending_allowed": 1, "tell_store_completed": 1},
		)

	def delivered(self, quantity=None):
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

		self.order(paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		medusa_orders.make_sales_order(part.name)
		sales_order = frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, part.name, "sales_order"))
		sales_order.submit()
		note = make_delivery_note(sales_order.name)
		if quantity is not None:
			note.items[0].qty = quantity
		note.insert()
		note.submit()
		return note

	def fulfilments(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": FULFIL},
			fields=["name", "status", "payload"],
			order_by="creation asc",
		)

	def test_a_delivery_note_becomes_one_fulfilment_at_the_location_sold_from(self):
		note = self.delivered()
		[change] = self.fulfilments()
		payload = json.loads(change.payload)
		self.assertEqual(
			(payload["order_id"], payload["location_id"], payload["lines"], payload["delivery_note"]),
			("order_ONE", FRONT, {"ordli_ONED": 2}, note.name),
		)
		self.assertEqual(process_change(change.name, commit=False), "sent")
		[(method, path, _params, body, _auth)] = self.medusa.writes()
		self.assertEqual((method, path), ("POST", "orders/order_ONE/fulfillments"))
		self.assertEqual(body["items"], [{"id": "ordli_ONED", "quantity": 2}])
		self.assertEqual(body["metadata"], {"erpnext_delivery_note": note.name})
		self.assertEqual(self.medusa.orders[0]["fulfillment_status"], "fulfilled")

	def test_a_second_try_sees_the_fulfilment_and_sends_nothing_again(self):
		self.delivered()
		[change] = self.fulfilments()
		process_change(change.name, commit=False)
		writer = MedusaWriter(self.connection)
		result = medusa_sender._fulfil(writer, json.loads(change.payload))
		self.assertIn("already holds", result.message)
		self.assertEqual(len(self.medusa.writes()), 1)

	def test_off_until_the_connection_asks(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_store_completed", 0)
		self.delivered()
		self.assertEqual(self.fulfilments(), [])

	def test_a_part_delivery_tells_only_what_was_sent(self):
		self.delivered(quantity=1)
		[change] = self.fulfilments()
		self.assertEqual(json.loads(change.payload)["lines"], {"ordli_ONED": 1})

	def test_a_cancelled_delivery_note_takes_back_what_has_not_gone(self):
		note = self.delivered()
		note.reload()
		note.cancel()
		[change] = self.fulfilments()
		self.assertEqual(change.status, CANCELLED)
		self.assertEqual(self.medusa.writes(), [])

	def test_lines_are_filled_in_turn_and_what_is_left_over_is_said(self):
		record = {
			"items": [
				{
					"id": "ordli_A",
					"variant_sku": self.drill,
					"quantity": 2,
					"detail": {"fulfilled_quantity": 1},
				},
				{"id": "ordli_B", "variant_sku": self.drill, "quantity": 3},
				{"id": "ordli_C", "variant_sku": self.paint, "quantity": 1},
			]
		}
		lines, left = lines_sent(record, {self.drill: 5, "OTHER-ITEM": 1})
		self.assertEqual(lines, {"ordli_A": 1, "ordli_B": 3})
		self.assertEqual(left, {self.drill: 1, "OTHER-ITEM": 1})


class TestDraftSalesOrders(OrderCase):
	def test_each_part_becomes_a_draft_of_its_company_with_its_warehouse_and_cost_centre(self):
		self.order(paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
		order = frappe.get_doc(ORDER, part.name)
		sales_order = frappe.get_doc("Sales Order", order.sales_order)
		self.assertEqual(sales_order.docstatus, 0)
		self.assertEqual(sales_order.company, erp.COMPANY)
		self.assertEqual(sales_order.set_warehouse, self.front)
		[line] = sales_order.items
		self.assertEqual((line.item_code, line.qty, line.rate), (self.drill, 2, 375))
		self.assertEqual((line.warehouse, line.cost_center), (self.front, f"Main - {erp.ABBR}"))
		self.assertEqual(
			sorted((row.account_head, row.tax_amount) for row in sales_order.taxes),
			sorted([(self.delivery, 25), (self.tax, 155)]),
		)
		self.assertEqual(sales_order.grand_total, 930)
		self.assertEqual(sales_order.po_no, f"Medusa order 7, {erp.ABBR}")
		self.assertTrue(frappe.db.exists("Contact Email", {"email_id": "buyer@example.com"}))
		# Made once: a second try leaves it.
		self.assertEqual(medusa_orders.make_sales_order(part.name), "skipped")
		self.assertEqual(self.medusa.writes(), [])

	def test_an_order_with_no_tax_is_not_given_the_company_s_default_tax_template(self):
		# 18 Dec 2026: staging gives each company a default (tax added on top) template. The store's
		# price already holds its tax, so a draft takes only the store's own charges.
		template = frappe.get_doc(
			{
				"doctype": "Sales Taxes and Charges Template",
				"title": "Medusa Test Default",
				"company": erp.COMPANY,
				"is_default": 1,
				"taxes": [
					{
						"charge_type": "On Net Total",
						"account_head": self.tax,
						"description": "VAT",
						"rate": 15,
					}
				],
			}
		).insert(ignore_permissions=True)
		record = self.order(paint=False)
		record["items"][0]["tax_total"] = 0
		record["shipping_methods"] = []
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
		sales_order = frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, part.name, "sales_order"))
		self.assertEqual(list(sales_order.taxes), [])
		self.assertEqual(sales_order.grand_total, 900)
		frappe.delete_doc("Sales Taxes and Charges Template", template.name, force=True)

	def test_both_companies_parts_of_one_order_become_drafts_for_the_same_customer(self):
		self.order()
		medusa_orders.read_orders(self.store.name, commit=False)
		parts = self.parts()
		self.assertEqual([medusa_orders.make_sales_order(part.name) for part in parts], ["Made", "Made"])
		made = [
			frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, part.name, "sales_order"))
			for part in parts
		]
		self.assertEqual({row.company for row in made}, {erp.COMPANY, SECOND})
		self.assertEqual(len({row.customer for row in made}), 1)
		self.assertEqual(sum(row.grand_total for row in made), 1050)
		self.assertTrue(all(row.docstatus == 0 for row in made))

	def test_a_part_whose_company_has_no_tax_account_waits_for_a_person(self):
		self.order()
		medusa_orders.read_orders(self.store.name, commit=False)
		second = next(part for part in self.parts() if part.order_company == SECOND)
		# The second company's part has no tax and no delivery, so no account is wanted.
		self.assertEqual(medusa_orders.make_sales_order(second.name), medusa_orders.MADE)
		del self.medusa.locations[0]["metadata"]["erpnext_tax_account"]
		self.medusa.orders = []
		self.order("order_TWO", paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts("order_TWO")
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.NEEDS_A_PERSON)
		self.assertIn("has no account of", frappe.db.get_value(ORDER, part.name, "problem"))
		# The Store Connection's own account is used when it is the company's.
		frappe.db.set_value(CONNECTION, self.connection, "tax_account", self.tax)
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)

	def test_an_unpaid_order_waits_and_a_cancelled_one_is_not_for_erpnext(self):
		self.order("order_UNPAID", payment="not_paid", paint=False)
		self.order("order_GONE", status="canceled", paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		[unpaid] = self.parts("order_UNPAID")
		self.assertEqual(medusa_orders.make_sales_order(unpaid.name), medusa_orders.WAITING)
		[gone] = self.parts("order_GONE")
		self.assertEqual(gone.intake_state, medusa_orders.NOT_FOR_ERPNEXT)
		self.assertEqual(medusa_orders.make_sales_order(gone.name), "skipped")
		self.assertFalse(frappe.db.get_value(ORDER, unpaid.name, "sales_order"))

	def test_a_cancellation_after_the_draft_was_made_waits_for_a_person(self):
		record = self.order(paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		medusa_orders.make_sales_order(part.name)
		record["status"] = "canceled"
		medusa_orders.read_orders(self.store.name, commit=False)
		order = frappe.get_doc(ORDER, part.name)
		self.assertEqual(order.intake_state, medusa_orders.NEEDS_A_PERSON)
		self.assertIn(order.sales_order, order.problem)

	def test_a_cancellation_after_a_person_cancelled_the_sales_order_does_not_ask_for_that_again(self):
		# An order nobody collected: staff cancel its Sales Order first and the order at the shop
		# afterwards, as the store order tells them. The next reading finds it cancelled there.
		record = self.order(paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		medusa_orders.make_sales_order(part.name)
		sales_order = frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, part.name, "sales_order"))
		sales_order.submit()
		sales_order.cancel()
		record["status"] = "canceled"
		medusa_orders.read_orders(self.store.name, commit=False)
		order = frappe.get_doc(ORDER, part.name)
		self.assertEqual(order.intake_state, medusa_orders.NEEDS_A_PERSON)
		self.assertIn(f"Its Sales Order {order.sales_order} is already cancelled", order.problem)
		self.assertNotIn("Cancel or change the Sales Order", order.problem)
		self.assertTrue(order.problem.endswith("Then press Dealt With by Hand."))

	def test_the_woocommerce_buttons_hand_a_medusa_order_to_its_own_folder(self):
		from cetech_commerce_bridge.woocommerce import orders as woo_orders

		self.order(paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		self.assertEqual(woo_orders.make_sales_order(part.name), medusa_orders.MADE)


class TestThePatch(MedusaCase):
	def test_older_connections_are_given_their_kind(self):
		from cetech_commerce_bridge.patches.v0_15.fill_store_kind import execute

		name = self.connect()
		frappe.db.set_value(CONNECTION, name, "store_kind", None, update_modified=False)
		execute()
		self.assertEqual(frappe.db.get_value(CONNECTION, name, "store_kind"), MEDUSA)
