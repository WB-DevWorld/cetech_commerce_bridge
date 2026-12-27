# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""ERPNext's quantity prices to a WooCommerce shop with B2BKing (`woocommerce/quantity_tiers.py`).

No store is reached: the stand-in of the wholesale tests keeps a product's extra fields as WooCommerce does.
"""

import json
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge import bulk_prices
from cetech_commerce_bridge.sending import CANCELLED, CHANGE, REPLACED, SENT, WAITING
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_quantity_prices import pricing_rule
from cetech_commerce_bridge.tests.test_wholesale import (
	CONNECTION,
	WHOLESALE_GROUP,
	WHOLESALE_LIST,
	WholesaleCase,
)
from cetech_commerce_bridge.woocommerce import b2bking, quantity_tiers
from cetech_commerce_bridge.woocommerce.quantity_tiers import (
	as_b2bking_writes,
	queue_quantity_prices,
	send_quantity_prices_now,
)
from cetech_commerce_bridge.woocommerce.sender import QUANTITY_PRICE

EVERYONE = "b2bking_product_pricetiers_group_b2c"
WHOLESALER = "b2bking_product_pricetiers_group_49242"


class QuantityTiersCase(WholesaleCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value(CONNECTION, self.connection, "store_currency", erp.currency())
		self.tick()

	def tick(self, **values):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.update({"send_quantity_prices": 1, "quantity_prices_are_prices": 1, "order_company": erp.COMPANY})
		doc.update(values)
		doc.save(ignore_permissions=True)

	def product(self, code, number, price=350):
		item = self.simple(code, number)
		if price:
			self.price(item, price, erp.PRICE_LIST)
		self.shop.add(id=number, name=code, sku=item, regular_price=f"{price:.2f}")
		return item

	def rule(self, item, first, last, rate, kind="Rate", **extra):
		return pricing_rule(item, first, last, kind, rate, **{"for_price_list": erp.PRICE_LIST, **extra})

	def round(self):
		return queue_quantity_prices(self.store.name, commit=False)

	def changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": QUANTITY_PRICE},
			fields=["name", "status", "business_key", "payload"],
			order_by="revision asc, creation asc",
		)

	def sent(self):
		"""The newest change goes to the stand-in shop. Returns the change's end and what was said of it."""
		name = self.changes()[-1].name
		return process_change(name, commit=False), self.attempt(name).error_message

	def tiers_at_the_shop(self, number, field=EVERYONE):
		return b2bking.field_value(self.shop.products[number], field)


class TestQuantityPricesReachTheShop(QuantityTiersCase):
	def test_the_rules_for_everyone_go_as_b2bking_writes_them_and_only_when_they_change(self):
		item = self.product("qty-a", 2101)
		self.rule(item, 5, 20, 320)
		last = self.rule(item, 21, 30, 310)
		counts = self.round()
		self.assertEqual((counts["products"], counts["listed"]), (1, 1))
		change = self.changes()[0]
		payload = json.loads(change.payload)
		self.assertEqual(change.business_key, "quantity-price:b2c:product:2101")
		# Above 30 the last bulk price goes on: the owner's rule (PIM D80), and all B2BKing can say.
		self.assertEqual((payload["field"], payload["tiers"]), (EVERYONE, "5:320.00;21:310.00;"))
		self.assertEqual(self.sent(), ("sent", "The store shows the quantity prices 5:320.00;21:310.00;"))
		self.assertEqual(
			self.shop.writes,
			[("PUT", "products/2101", {"meta_data": [{"key": EVERYONE, "value": "5:320.00;21:310.00;"}]})],
		)
		self.assertEqual(self.shop.products[2101]["regular_price"], "350.00")
		self.assertEqual((self.round()["unchanged"], len(self.changes())), (1, 1))
		last.rate = 300
		last.save(ignore_permissions=True)
		self.round()
		self.assertEqual([row.status for row in self.changes()], [SENT, WAITING])
		self.sent()
		self.assertEqual(self.tiers_at_the_shop(2101), "5:320.00;21:300.00;")

	def test_a_product_without_a_rule_is_never_touched(self):
		self.product("qty-b", 2102)
		self.shop.products[2102]["meta_data"] = [{"id": 1, "key": EVERYONE, "value": "10:300;"}]
		counts = self.round()
		self.assertEqual((counts["listed"], counts["ended"], self.changes()), (0, 0, []))

	def test_each_paired_group_gets_its_own_rules_from_its_own_price_list(self):
		self.pair()
		self.tick()
		item = self.product("qty-c", 2103)
		self.price(item, 300, WHOLESALE_LIST)
		self.rule(item, 10, 0, 330)
		group = {"applicable_for": "Customer Group", "customer_group": WHOLESALE_GROUP}
		self.rule(item, 50, 0, 10, "Discount Percentage", for_price_list=WHOLESALE_LIST, **group)
		self.round()
		self.assertEqual(
			{json.loads(row.payload)["field"]: json.loads(row.payload)["tiers"] for row in self.changes()},
			{EVERYONE: "10:330.00;", WHOLESALER: "50:270.00;"},
		)

	def test_what_was_sent_agrees_when_the_shops_prices_are_read_again(self):
		item = self.product("qty-k", 2111)
		self.rule(item, 5, 20, 320)
		last = self.rule(item, 21, 30, 310)
		self.round()
		self.sent()
		held = {**self.shop.products[2111], "type": "simple"}
		record = frappe.get_doc(
			{
				"doctype": "Bridge Store Product",
				"title": "Store product 2111",
				"external_instance": self.store.name,
				"store_id": "2111",
				"kind": "Simple",
				"match_status": "Matched",
				"regular_price": "350.00",
				"store_record": json.dumps(held),
			}
		)
		record.flags.from_import = True
		record.insert(ignore_permissions=True)

		def compared():
			lines, _note = b2bking.holding_list_lines(self.store.name)
			return [(line["from_quantity"], line["agreement"]) for line in lines]

		# B2BKing's last price goes on, ERPNext's own ends at 30 and says so, until a person lets it go on.
		self.assertEqual(compared(), [(5.0, "Agrees"), (21.0, "Differs")])
		bulk_prices.go_on(last.name)
		self.assertEqual(self.round()["unchanged"], 1)
		self.assertEqual(compared(), [(5.0, "Agrees"), (21.0, "Agrees")])

	def test_nothing_goes_while_it_is_off_or_sending_is_not_allowed(self):
		item = self.product("qty-d", 2104)
		self.rule(item, 5, 0, 320)
		self.round()
		frappe.db.set_value(CONNECTION, self.connection, "sending_allowed", 0)
		self.assertEqual(process_change(self.changes()[0].name, commit=False), "held")
		self.assertEqual(self.shop.writes, [])
		self.tick(send_quantity_prices=0)
		self.assertEqual([row.status for row in self.changes()], [CANCELLED])
		with self.assertRaisesRegex(frappe.ValidationError, "Tick Send Quantity Prices"):
			send_quantity_prices_now(self.store.name)


class TestWhatIsLeftOut(QuantityTiersCase):
	def test_a_rule_a_price_step_cannot_say_is_left_out_and_counted(self):
		item = self.product("qty-e", 2105)
		self.rule(item, 5, 0, 320, for_price_list=None)
		self.rule(item, 10, 0, 360)
		counts = self.round()
		self.assertEqual((counts["listed"], counts["rules_left_out"]), (0, 2))
		note = frappe.db.get_value(CONNECTION, self.connection, "last_quantity_prices_note")
		self.assertIn("so they were left out: 2 (one without the store's price list", note)

	def test_a_product_without_a_price_of_one_or_sold_as_a_pack_gets_none(self):
		item = self.product("qty-f", 2106, price=0)
		self.rule(item, 5, 0, 320)
		counts = self.round()
		self.assertEqual((counts["no_price"], counts["listed"]), (1, 0))
		self.price(item, 350, erp.PRICE_LIST)
		pack = {"key": "stock:product:2106", "path": "products/2106", "item": item, "pack": 12}
		with patch.object(quantity_tiers, "store_records", return_value=[pack]):
			counts = self.round()
		self.assertEqual((counts["packs"], counts["listed"]), (1, 0))
		self.assertEqual(self.round()["listed"], 1)

	def test_an_earlier_rule_that_holds_again_goes_as_erpnext_uses_it_and_is_counted(self):
		item = self.product("qty-g", 2107)
		self.rule(item, 6, 0, 340)
		self.rule(item, 13, 30, 310)
		counts = self.round()
		self.assertEqual(counts["dearer_for_more"], 1)
		self.assertEqual(json.loads(self.changes()[0].payload)["tiers"], "6:340.00;13:310.00;31:340.00;")

	def test_a_gap_between_two_rules_goes_at_the_price_of_one(self):
		steps = [
			{"min_quantity": 5, "max_quantity": 9, "amount": 9},
			{"min_quantity": 20, "max_quantity": 30, "amount": 8},
		]
		self.assertEqual(as_b2bking_writes(steps, 10), "5:9.00;10:10.00;20:8.00;")
		self.assertEqual(as_b2bking_writes(steps, 10, 20), "5:10.80;10:12.00;20:9.60;")


class TestQuantityPricesEnd(QuantityTiersCase):
	def setUp(self):
		super().setUp()
		self.item = self.product("qty-h", 2110)
		self.only = self.rule(self.item, 5, 0, 320)
		self.round()

	def test_what_erpnext_no_longer_has_is_taken_away_at_the_shop(self):
		self.sent()
		self.only.db_set("disable", 1)
		self.assertEqual(self.round()["ended"], 1)
		self.assertEqual(self.sent(), ("sent", "The store shows no quantity prices any more."))
		self.assertEqual(self.tiers_at_the_shop(2110), "")
		self.assertEqual((self.round()["ended"], len(self.changes())), (0, 2))
		self.only.db_set("disable", 0)
		self.assertEqual(self.round()["listed"], 1)

	def test_what_a_person_typed_in_the_shop_meanwhile_is_left_as_it_is(self):
		self.sent()
		self.shop.products[2110]["meta_data"] = [{"id": 1, "key": EVERYONE, "value": "3:300;"}]
		self.only.db_set("disable", 1)
		self.round()
		end, said = self.sent()
		self.assertEqual(end, "sent")
		self.assertIn("Nothing was changed: the store shows 3:300;", said)
		self.assertEqual(self.tiers_at_the_shop(2110), "3:300;")

	def test_what_never_went_is_taken_back(self):
		self.only.db_set("disable", 1)
		counts = self.round()
		self.assertEqual((counts["ended"], counts["taken_back"]), (0, 1))
		self.assertEqual([row.status for row in self.changes()], [CANCELLED])

	def test_a_change_that_waits_over_one_that_went_becomes_the_end_of_it(self):
		self.sent()
		self.only.db_set("rate", 315)
		self.round()
		self.only.db_set("disable", 1)
		self.round()
		self.assertEqual([row.status for row in self.changes()], [SENT, REPLACED, WAITING])
		self.assertEqual(json.loads(self.changes()[-1].payload)["ends"], "5:320.00;")


class TestTheConnection(QuantityTiersCase):
	def test_it_is_refused_until_a_person_said_that_the_shop_takes_prices(self):
		with self.assertRaisesRegex(frappe.ValidationError, "320% off"):
			self.tick(quantity_prices_are_prices=0)

	def test_another_currency_takes_back_what_waits(self):
		item = self.product("qty-i", 2120)
		self.rule(item, 5, 0, 320)
		self.round()
		other = "USD" if erp.currency() != "USD" else "GHS"
		frappe.db.set_value(CONNECTION, self.connection, "store_currency", other)
		self.assertEqual(self.round()["taken_back"], 1)
		self.assertEqual([row.status for row in self.changes()], [CANCELLED])

	def test_sending_now_is_for_managers(self):
		frappe.set_user(make_user("quantity-editor@example.com", "PIM Editor").name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			send_quantity_prices_now(self.store.name)


class TestTheSender(QuantityTiersCase):
	def test_what_b2bking_would_misread_is_refused_before_anything_goes(self):
		self.shop.add(id=2130, name="Quantity", sku="QTY")
		path = "products/2130"
		for index, values in enumerate(
			(
				{"path": path, "field": EVERYONE, "tiers": ""},
				{"path": path, "field": EVERYONE, "tiers": "5:0.00;"},
				{"path": path, "field": EVERYONE, "tiers": "5:320;"},
				{"path": path, "field": EVERYONE, "tiers": "5:320.00"},
				{"path": path, "field": EVERYONE, "tiers": "0:320.00;"},
				{"path": path, "field": EVERYONE, "tiers": "21:310.00;5:320.00;"},
				{"path": path, "field": EVERYONE, "tiers": "5:310.00;5:320.00;"},
				{"path": path, "field": "regular_price", "tiers": "5:320.00;"},
				{"path": path, "field": "b2bking_product_pricetiers_group_0", "tiers": "5:320.00;"},
				{"path": "orders/5", "field": EVERYONE, "tiers": "5:320.00;"},
			)
		):
			name = enqueue_change(
				external_instance=self.store.name,
				operation=QUANTITY_PRICE,
				business_key=f"quantity-price:bad:{index}",
				payload=values,
				title="Bad quantity prices",
			)["name"]
			self.assertEqual(process_change(name, commit=False), "refused", values)
			self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "bad_quantity_prices")
		self.assertEqual(self.shop.writes, [])
