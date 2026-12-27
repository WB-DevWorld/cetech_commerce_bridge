# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Trade prices for business customers, from ERPNext to a Medusa store (docs/TRADE_PRICES.md): off
until ticked, never above the price everyone pays, and the store's list made to match. No store is
reached: a stand-in answers as Medusa's admin API does for customer groups and price lists."""

from unittest.mock import patch

import frappe

from cetech_commerce_bridge import trade_requests
from cetech_commerce_bridge.medusa import trade_customers, trade_prices
from cetech_commerce_bridge.medusa.client import MedusaClient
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
			# As Medusa 2.24.0 answers (tried 24 Dec 2026): no variant unless it is asked for.
			shown = price_list["prices"]
			if "prices.price_set.variant.id" not in (params or {}).get("fields", ""):
				shown = [{key: value for key, value in row.items() if key != "variant_id"} for row in shown]
			return Answer(200, {"price_list": {**price_list, "prices": shown}})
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


class TradeCase(MedusaCase):
	"""The store, its trade group and two items; no tests of its own."""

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


class TestTradePrices(TradeCase):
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

	def test_a_list_before_vat_waits_until_the_company_is_known(self):
		"""Without a company nobody knows the VAT: 9.00 before VAT went out as the price a customer pays."""
		connection = self.connect_trade()
		frappe.db.set_value(CONNECTION, connection, "order_company", None)
		counts = trade_prices.queue_trade_prices(connection, commit=False)
		self.assertEqual((counts.listed, counts.prices, counts.left_out_groups), (0, 0, 1))
		self.assertIn("no Company for Orders", self.row(connection).last_note)
		self.assertEqual(self.changes(), [])
		with self.assertRaisesRegex(frappe.ValidationError, "no Company for Orders"):
			trade_prices.preview_trade_prices(connection)
		frappe.db.set_value(trade_prices.TRADE_GROUP, self.row(connection).name, "prices_include_vat", 1)
		self.assertEqual(trade_prices.queue_trade_prices(connection, commit=False).prices, 2)

	def test_a_refused_key_stops_for_a_person(self):
		connection = self.connect_trade()
		self.queue(connection)
		self.medusa.trouble = 403
		self.send_all()
		[change] = self.changes()
		self.assertNotEqual(change.status, SENT)
		self.assertFalse(self.row(connection).medusa_price_list_id)

	def test_a_price_s_variant_is_read_flat_or_inside_its_price_set(self):
		self.medusa.price_lists["plist_READ"] = {
			"prices": [
				{"id": "price_1", "variant_id": "v1"},
				{"id": "price_2", "price_set": {"variant": {"id": "v2"}}},
			]
		}
		client = MedusaClient(self.connect_trade())
		self.assertEqual([row["variant_id"] for row in client.price_list_prices("plist_READ")], ["v1", "v2"])

	def test_the_preview_works_it_out_and_sends_and_writes_nothing(self):
		connection = self.connect_trade(send=0)
		before = frappe.db.get_value(CONNECTION, connection, "modified")
		with patch.object(trade_prices, "vat_percent", return_value=20):
			found = trade_prices.preview_trade_prices(connection)
		self.assertEqual((found["vat_percent"], found["variants"]), (20, 2))
		[group] = found["groups"]
		self.assertEqual(
			sorted((line["sku"], line["amount"]) for line in group["lines"]),
			[("TP_NAIL", 12.0), ("TP_ROPE", 108.0)],
		)
		self.assertEqual(self.changes(), [])
		self.assertEqual(self.medusa.writes(), [])
		self.assertEqual(frappe.db.get_value(CONNECTION, connection, "modified"), before)
		self.assertIsNone(frappe.db.get_value(CONNECTION, connection, "last_trade_prices_note"))
		self.assertIsNone(self.row(connection).last_note)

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


class StandInWithMembers(StandInWithPriceLists):
	def __init__(self):
		super().__init__()
		self.members = {}

	def request(self, method, url, params=None, json=None, auth=None, **kwargs):
		path = url.split("/admin/", 1)[1]
		if not (path.startswith("customer-groups/") and path.endswith("/customers")) or self.trouble:
			return super().request(method, url, params=params, json=json, auth=auth, **kwargs)
		self.calls.append((method, path, dict(params or {}), json, auth))
		group = path.split("/")[1]
		if group not in self.groups:
			return Answer(404, {"type": "not_found"})
		members = self.members.setdefault(group, set())
		members |= set(json["add"])
		members -= set(json["remove"])
		return Answer(200, {"customer_group": {"id": group}})


def customer(name, group, lead=None):
	doc = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": name,
			"customer_group": group,
			"customer_type": "Company",
			**({"lead_name": lead} if lead else {}),
		}
	).insert(ignore_permissions=True)
	return doc


class TestTradeCustomers(TradeCase):
	"""T4 and T9: a trade request comes in as a Lead; the Customer made from it goes in its group at the store."""

	def setUp(self):
		super().setUp()
		catalogue, locations = self.medusa.catalogue, self.medusa.locations
		self.medusa = StandInWithMembers()
		self.medusa.catalogue, self.medusa.locations = catalogue, locations
		patcher = patch(REQUEST, side_effect=self.medusa.request)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.sender = frappe.get_doc(
			{
				"doctype": "User",
				"email": "trade-shop@example.com",
				"first_name": "Shop",
				"send_welcome_email": 0,
			}
		)
		if not frappe.db.exists("User", self.sender.email):
			self.sender.insert(ignore_permissions=True)
		trade_requests.ensure_role()
		user = frappe.get_doc("User", self.sender.email)
		user.add_roles(trade_requests.ROLE)
		frappe.db.delete("Lead", {"email_id": "buyer@example.com"})

	def ask(self, **extra):
		body = {
			"business_name": "Asante Builders",
			"contact_name": "Ama Asante",
			"phone": "0240000000",
			"email": "buyer@example.com",
			"town": "Kumasi",
			"region": "Ashanti",
			"tin": "C0000000000",
			"what_the_business_does": "Builds houses",
			"what_and_how_much": "Cement and rods, every month",
			"medusa_customer_id": "cus_TRADE1",
			"request_id": "req_1",
			**extra,
		}
		frappe.set_user(self.sender.email)
		try:
			return trade_requests.receive(**body)
		finally:
			frappe.set_user("Administrator")

	def test_unticked_a_request_is_refused_and_a_customer_s_group_sends_nothing(self):
		connection = self.connect_trade(send=0)
		with self.assertRaises(frappe.PermissionError):
			self.ask()
		self.assertFalse(frappe.db.exists("Lead", {"email_id": "buyer@example.com"}))
		frappe.get_doc(
			{
				"doctype": trade_customers.LINK,
				"external_instance": self.store.name,
				"medusa_customer_id": "cus_X1",
				"customer": customer("Off Ltd", GROUP).name,
			}
		).insert(ignore_permissions=True)
		trade_customers.queue_due_stores()
		self.assertEqual(
			frappe.get_all(
				CHANGE, filters={"operation": trade_customers.MEMBERSHIP, "external_instance": connection}
			),
			[],
		)
		self.assertEqual(self.medusa.calls, [])

	def test_a_request_comes_in_once_and_the_customer_made_from_it_joins_the_group(self):
		connection = self.connect_trade(
			set_trade_customer_groups=1, receive_trade_requests=1, trade_requests_from=self.sender.email
		)
		answer = self.ask()
		self.assertTrue(answer["received"])
		lead = answer["reference"]
		self.assertEqual(frappe.db.get_value("Lead", lead, "company_name"), "Asante Builders")
		self.assertEqual(self.ask(), answer)
		self.assertEqual(frappe.db.count(trade_requests.REQUEST, {"lead": lead}), 1)
		# The group's prices go first: the store makes the group.
		self.queue(connection)
		self.send_all()
		[group] = self.medusa.groups
		made = customer("Asante Builders", GROUP, lead=lead)
		[link] = frappe.get_all(trade_customers.LINK, filters={"customer": made.name}, fields=["*"])
		self.assertEqual((link.medusa_customer_id, link.came_from), ("cus_TRADE1", "A trade account request"))
		self.send_members()
		self.assertEqual(self.medusa.members[group], {"cus_TRADE1"})
		# Out of the trade group in ERPNext: out of it at the store.
		made.customer_group = "_Bridge Customers"
		made.save(ignore_permissions=True)
		self.send_members()
		self.assertEqual(self.medusa.members[group], set())
		self.assertEqual(frappe.db.get_value(trade_customers.LINK, link.name, "medusa_groups"), "[]")

	def test_a_request_with_something_missing_is_refused(self):
		self.connect_trade(receive_trade_requests=1, trade_requests_from=self.sender.email)
		with self.assertRaises(frappe.ValidationError):
			self.ask(tin="")
		self.assertTrue(self.ask(registration_number="")["received"])

	def test_a_customer_found_by_email_alone_is_never_put_in_a_group(self):
		self.connect_trade(set_trade_customer_groups=1)
		customer("Email Only Ltd", GROUP)
		self.assertEqual(frappe.get_all(CHANGE, filters={"operation": trade_customers.MEMBERSHIP}), [])

	def test_a_known_email_from_another_store_customer_links_nothing_by_itself(self):
		self.connect_trade(
			set_trade_customer_groups=1, receive_trade_requests=1, trade_requests_from=self.sender.email
		)
		lead = frappe.get_doc(
			{
				"doctype": "Lead",
				"first_name": "Real",
				"company_name": "Asante Builders",
				"email_id": "buyer@example.com",
			}
		).insert(ignore_permissions=True)
		self.assertEqual(self.ask(medusa_customer_id="cus_STRANGER")["reference"], lead.name)
		request = frappe.get_all(
			trade_requests.REQUEST, filters={"lead": lead.name}, fields=["needs_checking", "why_check"]
		)[0]
		self.assertTrue(request.needs_checking, request)
		made = customer("Asante Builders Real", GROUP, lead=lead.name)
		self.assertEqual(frappe.get_all(trade_customers.LINK, filters={"customer": made.name}), [])

	def test_two_store_customers_on_one_lead_link_nothing_by_themselves(self):
		self.connect_trade(
			set_trade_customer_groups=1, receive_trade_requests=1, trade_requests_from=self.sender.email
		)
		lead = self.ask()["reference"]
		self.ask(medusa_customer_id="cus_OTHER", request_id="req_2")
		marked = frappe.get_all(
			trade_requests.REQUEST, filters={"lead": lead}, pluck="needs_checking", order_by="request_id"
		)
		self.assertEqual(marked, [0, 1])
		made = customer("Asante Builders Two", GROUP, lead=lead)
		self.assertEqual(frappe.get_all(trade_customers.LINK, filters={"customer": made.name}), [])

	def send_members(self):
		for change in frappe.get_all(
			CHANGE,
			filters={
				"external_instance": self.store.name,
				"operation": trade_customers.MEMBERSHIP,
				"status": ("not in", (SENT, REPLACED)),
			},
			pluck="name",
			order_by="revision asc",
		):
			self.assertEqual(process_change(change, commit=False), "sent")
