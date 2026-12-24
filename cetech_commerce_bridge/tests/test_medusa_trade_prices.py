# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Trade prices for business customers, from ERPNext to a Medusa store (docs/TRADE_PRICES.md): off
until ticked, never above the price everyone pays, and the store's list made to match. No store is
reached: a stand-in answers as Medusa's admin API does for customer groups and price lists."""

from unittest.mock import patch

import frappe

from cetech_commerce_bridge.medusa import trade_prices
from cetech_commerce_bridge.sending import CHANGE, REPLACED, SENT
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import CONNECTION, REQUEST, Answer, MedusaCase, StandInMedusa
from cetech_commerce_bridge.tests.test_quantity_prices import pricing_rule

GROUP = "_Bridge Trade Customers"
GROUP_LIST = "_Bridge Trade (before VAT)"


class StandInWithPriceLists(StandInMedusa):
	"""Products with variants, customer groups and price lists, kept as Medusa keeps them."""

	def __init__(self):
		super().__init__()
		self.catalogue = []
		self.groups = {}
		self.price_lists = {}
		self.number = 0

	def next_id(self, prefix):
		self.number += 1
		return f"{prefix}_{self.number:04d}"

	def request(self, method, url, params=None, json=None, auth=None, **kwargs):
		path = url.split("/admin/", 1)[1]
		ours = path in ("products", "customer-groups", "price-lists") or path.startswith("price-lists/")
		if not ours or self.trouble:
			return super().request(method, url, params=params, json=json, auth=auth, **kwargs)
		self.calls.append((method, path, dict(params or {}), json, auth))
		if method == "GET" and path == "products":
			return self._page("products", self.catalogue, params)
		if method == "POST" and path == "customer-groups":
			group = {"id": self.next_id("cusgroup"), **json}
			self.groups[group["id"]] = group
			return Answer(200, {"customer_group": group})
		if method == "POST" and path == "price-lists":
			price_list = {"id": self.next_id("plist"), **json, "prices": []}
			self.price_lists[price_list["id"]] = price_list
			return Answer(200, {"price_list": price_list})
		number = path.split("/")[1]
		if number not in self.price_lists:
			return Answer(404, {"type": "not_found"})
		price_list = self.price_lists[number]
		if method == "GET":
			return Answer(200, {"price_list": price_list})
		gone = set(json["delete"])
		kept = [price for price in price_list["prices"] if price["id"] not in gone]
		changes = {row["id"]: row for row in json["update"]}
		kept = [{**price, **changes.get(price["id"], {})} for price in kept]
		kept += [{"id": self.next_id("price"), **row} for row in json["create"]]
		price_list["prices"] = kept
		return Answer(
			200, {"created": json["create"], "updated": json["update"], "deleted": {"ids": list(gone)}}
		)


def item(code):
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups",
				"stock_uom": "Nos",
				"is_stock_item": 1,
			}
		).insert(ignore_permissions=True)
	return code


def price(code, price_list, rate):
	frappe.get_doc(
		{"doctype": "Item Price", "item_code": code, "price_list": price_list, "price_list_rate": rate}
	).insert(ignore_permissions=True)


class TestTradePrices(MedusaCase):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Customer Group", GROUP):
			frappe.get_doc(
				{
					"doctype": "Customer Group",
					"customer_group_name": GROUP,
					"parent_customer_group": "All Customer Groups",
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Price List", GROUP_LIST):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": GROUP_LIST,
					"selling": 1,
					"currency": erp.currency(),
				}
			).insert(ignore_permissions=True)
		locations = self.medusa.locations
		self.medusa = StandInWithPriceLists()
		self.medusa.locations = locations
		patcher = patch(REQUEST, side_effect=self.medusa.request)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.medusa.catalogue = [
			{
				"id": "prod_T1",
				"variants": [
					{
						"id": "variant_ROPE",
						"sku": item("TP_ROPE"),
						"inventory_items": [{"required_quantity": 1}],
					},
					{
						"id": "variant_ROPE6",
						"sku": "TP_ROPE-6",
						"inventory_items": [{"required_quantity": 6}],
					},
					{"id": "variant_NAIL", "sku": item("TP_NAIL"), "inventory_items": []},
				],
			}
		]
		price("TP_ROPE", erp.PRICE_LIST, 120)
		price("TP_NAIL", erp.PRICE_LIST, 12)
		price("TP_ROPE", GROUP_LIST, 90)
		price("TP_NAIL", GROUP_LIST, 10)

	def connect_trade(self, send=1, include_vat=0, **values):
		return self.connect(
			store_price_list=erp.PRICE_LIST,
			store_currency=erp.currency(),
			order_company=erp.COMPANY,
			send_trade_prices=send,
			trade_groups=[
				{"customer_group": GROUP, "price_list": GROUP_LIST, "prices_include_vat": include_vat}
			],
			**values,
		)

	def changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": trade_prices.TRADE_PRICES},
			fields=["name", "status", "payload", "last_error"],
			order_by="revision asc",
		)

	def row(self, connection):
		return frappe.get_all(
			trade_prices.TRADE_GROUP, filters={"parent": connection}, fields=["*"], limit=1
		)[0]

	def queue(self, connection, vat=20):
		with patch.object(trade_prices, "vat_percent", return_value=vat):
			return trade_prices.queue_trade_prices(connection, commit=False)

	def send_all(self):
		for change in self.changes():
			if change.status not in (SENT, REPLACED):
				process_change(change.name, commit=False)

	def held(self):
		[price_list] = self.medusa.price_lists.values()
		return sorted(
			(row["variant_id"], row["amount"], row.get("min_quantity"), row.get("max_quantity"))
			for row in price_list["prices"]
		)

	def test_unticked_nothing_is_read_listed_or_sent(self):
		connection = self.connect_trade(send=0)
		before = frappe.db.get_value(CONNECTION, connection, "modified")
		self.assertEqual(self.queue(connection).listed, 0)
		with patch.object(
			trade_prices, "queue_trade_prices", wraps=trade_prices.queue_trade_prices
		) as called:
			trade_prices.queue_due_stores()
		called.assert_not_called()
		self.assertEqual(self.changes(), [])
		self.assertEqual(self.medusa.calls, [])
		self.assertEqual(frappe.db.get_value(CONNECTION, connection, "modified"), before)
		self.assertIsNone(frappe.db.get_value(CONNECTION, connection, "last_trade_prices_note"))

	def test_the_group_gets_its_prices_with_vat_and_the_store_list_is_made_for_it(self):
		connection = self.connect_trade()
		counts = self.queue(connection)
		self.assertEqual((counts.listed, counts.prices, counts.held_back), (1, 2, 0))
		self.send_all()
		[change] = self.changes()
		self.assertEqual(change.status, SENT, change.last_error)
		[group] = self.medusa.groups.values()
		self.assertEqual(group["name"], GROUP)
		[price_list] = self.medusa.price_lists.values()
		self.assertEqual(
			(price_list["type"], price_list["rules"]), ("override", {"customer.groups.id": [group["id"]]})
		)
		# 90 and 10 before VAT, with 20 percent: the pack of six gets none.
		self.assertEqual(
			self.held(), [("variant_NAIL", 12.0, None, None), ("variant_ROPE", 108.0, None, None)]
		)
		row = self.row(connection)
		self.assertEqual(
			(row.medusa_customer_group_id, row.medusa_price_list_id), (group["id"], price_list["id"])
		)
		# Again, unchanged: nothing more is listed.
		self.assertEqual(self.queue(connection).unchanged, 1)

	def test_a_group_price_above_everyone_s_is_held_back_and_named(self):
		frappe.db.set_value(
			"Item Price", {"item_code": "TP_NAIL", "price_list": GROUP_LIST}, "price_list_rate", 11
		)
		connection = self.connect_trade()
		counts = self.queue(connection)
		self.assertEqual((counts.prices, counts.held_back), (1, 1))
		self.assertIn("TP_NAIL at 1: 13.2 against 12.0", self.row(connection).last_note)
		self.send_all()
		self.assertEqual(self.held(), [("variant_ROPE", 108.0, None, None)])

	def test_a_quantity_price_for_everyone_below_the_group_s_holds_the_item_back(self):
		pricing_rule("TP_ROPE", 10, 0, "Rate", 100, for_price_list=erp.PRICE_LIST)
		connection = self.connect_trade()
		counts = self.queue(connection)
		self.assertEqual(counts.held_back, 1)
		self.assertIn("TP_ROPE at 10: 108.0 against 100.0", self.row(connection).last_note)

	def test_the_group_s_own_quantity_prices_go_with_vat(self):
		pricing_rule(
			"TP_ROPE",
			10,
			0,
			"Rate",
			80,
			for_price_list=GROUP_LIST,
			applicable_for="Customer Group",
			customer_group=GROUP,
		)
		connection = self.connect_trade()
		self.queue(connection)
		self.send_all()
		self.assertIn(("variant_ROPE", 96.0, 10, None), self.held())

	def test_a_price_removed_in_erpnext_is_taken_off_and_the_box_empties_the_list(self):
		connection = self.connect_trade()
		self.queue(connection)
		self.send_all()
		frappe.db.delete("Item Price", {"item_code": "TP_NAIL", "price_list": GROUP_LIST})
		self.assertEqual(self.queue(connection).listed, 1)
		self.send_all()
		self.assertEqual(self.held(), [("variant_ROPE", 108.0, None, None)])
		frappe.db.set_value(trade_prices.TRADE_GROUP, self.row(connection).name, "take_off_store", 1)
		self.queue(connection)
		self.send_all()
		self.assertEqual(self.held(), [])
		self.assertEqual(len(self.medusa.price_lists), 1)

	def test_a_list_that_includes_vat_goes_as_it_is(self):
		connection = self.connect_trade(include_vat=1)
		self.queue(connection)
		self.send_all()
		self.assertEqual(
			self.held(), [("variant_NAIL", 10.0, None, None), ("variant_ROPE", 90.0, None, None)]
		)

	def test_a_refused_key_stops_for_a_person(self):
		connection = self.connect_trade()
		self.queue(connection)
		self.medusa.trouble = 403
		self.send_all()
		[change] = self.changes()
		self.assertNotEqual(change.status, SENT)
		self.assertFalse(self.row(connection).medusa_price_list_id)

	def test_price_changes_add_change_and_take_off(self):
		there = [
			{
				"id": "price_1",
				"variant_id": "v1",
				"currency_code": "ghs",
				"amount": 10,
				"min_quantity": None,
				"max_quantity": None,
			},
			{
				"id": "price_2",
				"variant_id": "v2",
				"currency_code": "ghs",
				"amount": 20,
				"min_quantity": None,
				"max_quantity": None,
			},
			{
				"id": "price_3",
				"variant_id": "v3",
				"currency_code": "ghs",
				"amount": 30,
				"min_quantity": None,
				"max_quantity": None,
			},
		]
		wanted = [
			{
				"variant_id": "v1",
				"currency_code": "ghs",
				"amount": 10.0,
				"min_quantity": None,
				"max_quantity": None,
			},
			{
				"variant_id": "v2",
				"currency_code": "ghs",
				"amount": 18.0,
				"min_quantity": None,
				"max_quantity": None,
			},
			{
				"variant_id": "v4",
				"currency_code": "ghs",
				"amount": 40.0,
				"min_quantity": 5,
				"max_quantity": None,
			},
		]
		create, update, delete = trade_prices.price_changes(there, wanted)
		self.assertEqual([row["variant_id"] for row in create], ["v4"])
		self.assertEqual([(row["id"], row["amount"]) for row in update], [("price_2", 18.0)])
		self.assertEqual(delete, ["price_3"])
