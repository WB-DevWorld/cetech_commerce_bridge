# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The app itself: what it depends on, what it owns, and what it must not do yet."""

from pathlib import Path

import cetech_pim
import frappe
from cetech_pim.tests.base import PIMTestCase

import cetech_commerce_bridge.hooks as hooks
from cetech_commerce_bridge.install import BRIDGE_INDEXES

OWNED = (
	"PIM WooCommerce Publication Profile",
	"PIM WooCommerce Profile Listing",
	"PIM WooCommerce Plan Snapshot",
	"PIM WooCommerce Plan Snapshot Source",
	"Bridge Outgoing Change",
	"Bridge Send Attempt",
	"Bridge Incoming Message",
	"Bridge Handling Attempt",
	"Bridge Store Connection",
	"Bridge Store Product",
	"Bridge Import Run",
	"Bridge Map Line",
	"Bridge Intake Batch",
	"Bridge Intake Batch Item",
	"Bridge Difference",
	"Bridge Approved Product",
	"Bridge New Arrival",
	"Bridge Alerts",
	"Bridge Stock Warehouse",
	"Bridge Store Order",
	"Bridge Store Customer",
	"Bridge Market",
	"Bridge B2BKing Group",
	"Bridge Store Price Line",
	"Bridge Product Feed",
	"Bridge Product Feed Line",
	"Bridge Take-In Run",
	"Bridge Intake Exception",
	"Bridge Picture Store",
	"Bridge Picture Copy",
	"Sales Region",
	"AccessLobby Settings",
	"AccessLobby Link",
	"AccessLobby Session",
)


class TestBridgeApp(PIMTestCase):
	def test_it_depends_on_the_pim_and_nothing_else(self):
		self.assertEqual(list(hooks.required_apps), ["cetech_pim"])

	def test_the_pim_does_not_know_this_app(self):
		"""The dependency runs one way. The PIM names no store and never imports the bridge."""
		root = Path(cetech_pim.__file__).resolve().parent
		for path in root.rglob("*.py"):
			text = path.read_text(encoding="utf-8")
			# A comment may say where the store half lives. Code may not reach for it.
			self.assertNotRegex(text, r"(?m)^\s*(import|from)\s+cetech_commerce_bridge\b", path.name)
			# Nor by a dotted path in a string, which is how a hook or get_attr would name it.
			self.assertNotIn('"cetech_commerce_bridge.', text, path.name)
		self.assertFalse((root / "publication" / "woocommerce").exists())

	def test_the_store_record_types_belong_to_this_app(self):
		for doctype in OWNED:
			self.assertEqual(frappe.db.get_value("DocType", doctype, "module"), "Commerce Bridge", doctype)
		self.assertEqual(
			frappe.db.get_value("Module Def", "Commerce Bridge", "app_name"), "cetech_commerce_bridge"
		)

	def test_the_indexes_exist(self):
		for spec in BRIDGE_INDEXES:
			doctype, _columns, index_name = spec[0], spec[1], spec[2]
			found = frappe.db.sql(
				"""
				SELECT 1
				FROM information_schema.statistics
				WHERE table_schema = DATABASE()
					AND table_name = %s
					AND index_name = %s
				LIMIT 1
				""",
				(f"tab{doctype}", index_name),
			)
			self.assertTrue(found, index_name)

	def test_the_pim_finds_the_adapter_through_the_hook(self):
		from cetech_pim.publication.adapter import get_adapter, registered_adapters

		from cetech_commerce_bridge.woocommerce.transform import WooCommerceAdapter

		self.assertEqual(
			registered_adapters().get("woocommerce"),
			"cetech_commerce_bridge.woocommerce.transform.WooCommerceAdapter",
		)
		self.assertIsInstance(get_adapter("woocommerce"), WooCommerceAdapter)

	def test_the_manager_can_choose_woocommerce_as_the_kind_of_store(self):
		"""The PIM's decision D28: a new store system is a choice, and this app offers its kind."""
		from cetech_pim.services.external import read_store_system_choices, store_system_choices

		self.assertEqual(store_system_choices().get("woocommerce"), "WooCommerce")
		self.assertEqual(store_system_choices().get("medusa"), "Medusa")
		self.assertIn({"value": "woocommerce", "label": "WooCommerce"}, read_store_system_choices())

	def test_only_the_store_client_reaches_a_store(self):
		"""Since the owner named the staging shop (18 Nov 2026): one client reaches a store.

		It reads, and since 0.6.0 (the owner's "Build the sender", 19 Nov 2026) it creates and
		changes, never deletes, and only where a store's connection allows sending. The key is
		kept only on a Bridge Store Connection, in a Password field.
		"""
		root = Path(__file__).resolve().parents[1]
		client = root / "woocommerce" / "client.py"
		# A Medusa store has a client of its own, in its own folder (14 Dec 2026, a draft for the
		# owner's word): it reads, and its one write sets a stock level at a location.
		medusa_client = root / "medusa" / "client.py"
		# The public picture store (Frank, 22 Dec 2026: "Cloudflare R2, start building") is no shop: its
		# client puts copies of approved pictures there, and reads one test file back.
		picture_client = root / "picture_store" / "client.py"
		# AccessLobby, where staff sign in (Frank, 24 Dec 2026), is no shop either: its client asks who a
		# person is and whether a session still stands, and changes nothing but the end of a session.
		sign_in_client = root / "signin" / "client.py"
		# Paystack is no shop either: its client asks what became of one payment, and can do nothing else.
		paystack_client = root / "paystack" / "client.py"
		clients = (client, medusa_client, picture_client, sign_in_client, paystack_client)
		connection = (
			root / "commerce_bridge" / "doctype" / "bridge_store_connection" / "bridge_store_connection.py"
		)
		for path in root.rglob("*.py"):
			if "tests" in path.parts:
				continue
			text = path.read_text(encoding="utf-8").lower()
			if path not in clients:
				self.assertNotRegex(text, r"(?m)^\s*(import requests|from requests)\b", path.name)
			if path != client:
				self.assertNotIn("wp-json", text, path.name)
			self.assertNotRegex(text, r"(?m)^\s*(import httpx|from httpx)\b", path.name)
			self.assertNotRegex(text, r"(?m)^\s*(import urllib\.request|from urllib\.request)\b", path.name)
			self.assertNotRegex(text, r"(?m)^\s*(import aiohttp|from aiohttp)\b", path.name)
			if path not in (client, connection):
				self.assertNotIn("consumer_key", text, path.name)
				self.assertNotIn("consumer_secret", text, path.name)
			if path not in (medusa_client, connection):
				self.assertNotIn("medusa_secret_key", text, path.name)
			if path not in (paystack_client, connection):
				self.assertNotIn("paystack_secret_key", text, path.name)
				self.assertNotIn("api.paystack.co", text, path.name)
		text = client.read_text(encoding="utf-8")
		for writing in (
			"requests.post",
			"requests.put",
			"requests.patch",
			"requests.delete",
			'"DELETE"',
			'"PATCH"',
		):
			self.assertNotIn(writing, text)
		# One way to read, one way to write; the writing way creates and changes, never deletes.
		self.assertEqual(text.count("requests.get("), 1)
		self.assertEqual(text.count("requests.request("), 1)
		from cetech_commerce_bridge.woocommerce import client as store_client

		self.assertEqual(store_client.WRITE_METHODS, ("POST", "PUT"))
		for doctype in OWNED:
			for field in frappe.get_meta(doctype).fields:
				if doctype == "Bridge Store Connection" and field.fieldname in (
					"consumer_key",
					"consumer_secret",
					"medusa_secret_key",
					"webhook_secret",
					"paystack_secret_key",
				):
					self.assertEqual(field.fieldtype, "Password")
					continue
				if doctype == "Bridge Picture Store" and field.fieldname == "secret_access_key":
					self.assertEqual(field.fieldtype, "Password")
					continue
				if doctype == "AccessLobby Settings" and field.fieldname == "client_secret":
					self.assertEqual(field.fieldtype, "Password")
					continue
				self.assertNotEqual(field.fieldtype, "Password", f"{doctype}.{field.fieldname}")
		# The picture store's client: one signed way to call the store, a plain reading of the public
		# address and one of a picture on a named website. It never follows a redirect. It deletes, since
		# Frank asked for a clean-up on 23 Dec 2026, and only files of its own making.
		text = picture_client.read_text(encoding="utf-8")
		self.assertEqual(text.count("requests.request("), 1)
		self.assertEqual(text.count("requests.get("), 2)
		self.assertEqual(text.count("allow_redirects=False"), 3)
		self.assertEqual(text.count('"DELETE"'), 2)
		for writing in ("requests.post", "requests.patch", "requests.delete", "requests.put"):
			self.assertNotIn(writing, text)
		from cetech_commerce_bridge.picture_store import client as picture_store

		self.assertEqual(picture_store.METHODS, ("PUT", "GET", "DELETE"))
		self.assertRegex("p1/0123456789abcdef0123/pump-400.webp", picture_store.OUR_FOLDER)
		for other in (
			"owner.txt",
			"backups/site.sql",
			"p1/test/store-test.txt",
			"p1/0123456789abcdef0123/a/b",
		):
			self.assertNotRegex(other, picture_store.OUR_FOLDER)
		# The sign-in client: one way to call, which never follows a redirect, so that a token goes
		# only to the addresses in the settings. The client secret is a Password field.
		text = sign_in_client.read_text(encoding="utf-8")
		self.assertEqual(text.count("requests.request("), 1)
		self.assertEqual(text.count("allow_redirects=False"), 1)
		for writing in (
			"requests.get(",
			"requests.post",
			"requests.put",
			"requests.patch",
			"requests.delete",
		):
			self.assertNotIn(writing, text)
		# The Paystack client: its key could do anything there, so the file has one call, always a GET, to one
		# address that only looks, and never follows a redirect.
		text = paystack_client.read_text(encoding="utf-8")
		self.assertEqual(text.count("requests.request("), 1)
		self.assertEqual(text.count("allow_redirects=False"), 1)
		self.assertEqual(text.count('"GET"'), 1)
		self.assertEqual(text.count("https://api."), 1)
		for writing in (
			"requests.get(",
			"requests.post",
			"requests.put",
			"requests.patch",
			"requests.delete",
			'"POST"',
			'"PUT"',
			'"PATCH"',
			'"DELETE"',
		):
			self.assertNotIn(writing, text)
		# The Medusa client: one way to call, GET and POST only, never a delete; its two writes are
		# a stock level and an order's fulfilment (17 Dec 2026), each checked against one address
		# shape before it leaves.
		text = medusa_client.read_text(encoding="utf-8")
		for writing in (
			"requests.get(",
			"requests.post",
			"requests.put",
			"requests.patch",
			"requests.delete",
			'"DELETE"',
			'"PATCH"',
			'"PUT"',
		):
			self.assertNotIn(writing, text)
		self.assertEqual(text.count("requests.request("), 1)
		from cetech_commerce_bridge.medusa import client as medusa

		self.assertEqual(medusa.METHODS, ("GET", "POST"))
		self.assertRegex("inventory-items/iitem_A1/location-levels/sloc_B2", medusa.STOCK_LEVEL_PATH)
		self.assertNotRegex("products/prod_A1", medusa.STOCK_LEVEL_PATH)
		# From 18 Dec 2026: products from the PIM's approved listings, their variants, a new value of
		# one of their choices and a variant's first stock level. Never a delete, never a cancel.
		self.assertEqual(
			medusa.WRITE_PATHS,
			(
				medusa.STOCK_LEVEL_PATH,
				medusa.FULFILMENT_PATH,
				# From the fulfilment blueprint (20 Dec 2026): a fulfilment the store app made is
				# marked shipped and delivered. Never cancelled.
				medusa.SHIPMENT_PATH,
				medusa.DELIVERED_PATH,
				medusa.PRODUCT_PATH,
				medusa.VARIANT_PATH,
				medusa.OPTION_PATH,
				medusa.NEW_LEVEL_PATH,
				medusa.TAX_LINES_PATH,
				medusa.CATEGORY_PATH,
				medusa.RATE_PATH,
				# From 24 Dec 2026 (trade prices, docs/TRADE_PRICES.md): a customer group and a price
				# list for it, which the store app makes, and that list's prices. The batch takes off
				# only prices of a list the Bridge made: it is sent only to the number kept on its row.
				medusa.CUSTOMER_GROUP_PATH,
				medusa.PRICE_LIST_PATH,
				medusa.PRICE_LIST_PRICES_PATH,
				# A trade customer in or out of such a group (T4). A customer's own record stays closed.
				medusa.GROUP_CUSTOMERS_PATH,
				# From 26 Dec 2026 (the owner: for a shop connected to ERPNext, the ERPNext admins have
				# the final say): one company's delivery days and times, at CETECH_Medusa's own address
				# for the Bridge. It tells when goods are delivered, and stops no order or payment.
				medusa.DELIVERY_SETTINGS_PATH,
			),
		)
		for allowed in (
			"products",
			"products/prod_A1",
			"products/prod_A1/variants",
			"products/prod_A1/variants/variant_B2",
			"products/prod_A1/options/opt_C3",
			"inventory-items/iitem_A1/location-levels",
			# From 18 Dec 2026: a company's tax lines, at CETECH_Medusa's own address for the Bridge.
			"bridge/tax-lines",
			# From 24 Dec 2026: the day's exchange rate, at CETECH_Medusa's own address for the Bridge.
			"bridge/exchange-rate",
			# From 26 Dec 2026: a company's delivery days and times, at its own address there.
			"bridge/delivery-settings",
			"orders/order_A1/fulfillments/ful_B2/shipments",
			"orders/order_A1/fulfillments/ful_B2/mark-as-delivered",
			"customer-groups",
			"price-lists",
			"price-lists/plist_A1/prices/batch",
			"customer-groups/cusgroup_A1/customers",
			# From 24 Dec 2026: the PIM's categories, made or changed, never deleted.
			"product-categories",
			"product-categories/pcat_A1",
		):
			self.assertTrue(any(shape.match(allowed) for shape in medusa.WRITE_PATHS), allowed)
		for refused in (
			"products/prod_A1/delete",
			"products/prod_A1/variants/batch",
			"products/prod_A1/variants/variant_B2/delete",
			"products/prod_A1/options",
			"products/batch",
			"products/import",
			"inventory-items/iitem_A1/location-levels/batch",
			"inventory-items/location-levels/batch",
			"stores/store_A1",
			"regions",
			"regions/reg_A1",
			"regions/reg_A1/countries",
			"sales-channels/sc_A1/products",
			"orders/order_A1/cancel",
			"orders/order_A1/refunds",
			"orders/order_A1/fulfillments/ful_B2/cancel",
			"orders/order_A1/fulfillments/ful_B2/shipments/batch",
			"payments/pay_A1/refund",
			# Medusa's own tax regions and rates stay closed: only the Bridge's tax-line address.
			"tax-regions",
			"tax-rates",
			"tax-rates/txr_A1",
			"bridge/tax-lines/delete",
			"product-categories/pcat_A1/products",
			"product-categories/batch",
			"bridge/exchange-rate/delete",
			"bridge/delivery-settings/delete",
			"bridge/delivery-settings/cb",
			# A price list and a group are never changed or deleted whole, and no customer is touched here.
			"price-lists/plist_A1",
			"price-lists/plist_A1/delete",
			"price-lists/plist_A1/products",
			"customer-groups/cusgroup_A1",
			"customers",
			"customers/cus_A1",
		):
			self.assertFalse(any(shape.match(refused) for shape in medusa.WRITE_PATHS), refused)
		# A product's change never carries its variants (Medusa would delete those left out) or a status.
		self.assertNotIn("variants", medusa.PRODUCT_FIELDS)
		self.assertNotIn("status", medusa.PRODUCT_FIELDS)
		self.assertRegex("orders/order_A1/fulfillments", medusa.FULFILMENT_PATH)
		for elsewhere in (
			"orders/order_A1",
			"orders/order_A1/fulfillments/ful_B2/cancel",
			"orders/order_A1/cancel",
			"orders/order_A1/refunds",
		):
			self.assertNotRegex(elsewhere, medusa.FULFILMENT_PATH)
		# The send list has one sender for each kind of store: WooCommerce on the owner's word
		# (19 Nov 2026), Medusa's (stock, fulfilments, products) on his word of 17 and 18 Dec. Each sends
		# only where a store's connection allows it (tests/test_sender.py, tests/test_medusa.py).
		self.assertEqual(
			hooks.commerce_bridge_senders,
			{
				"woocommerce": "cetech_commerce_bridge.woocommerce.sender.Sender",
				"medusa": "cetech_commerce_bridge.medusa.sender.Sender",
			},
		)
		# Signed webhooks (the API rules of 14 Dec 2026, Frank's "Yes let's get this done" of 16 Dec):
		# one receiver, for WooCommerce stores, which turns every message away until a secret is
		# typed on the store's connection; one handler, for orders, which keeps them as Bring in
		# orders does. Nothing else may check a store's message or act on one.
		# Since 18 Dec 2026 (Frank's "Complete the rest of the steps"), a second receiver, for Medusa
		# stores, which also turns every message away until a secret is typed, and one handler for
		# Medusa's order events, which reads the order afresh from the store and keeps it as Bring in
		# orders does.
		self.assertEqual(
			hooks.commerce_bridge_receivers,
			{
				"woocommerce": "cetech_commerce_bridge.woocommerce.receiver.Receiver",
				"medusa": "cetech_commerce_bridge.medusa.receiver.Receiver",
			},
		)
		self.assertEqual(
			hooks.commerce_bridge_handlers,
			{
				**{
					topic: "cetech_commerce_bridge.woocommerce.order_messages.order_changed"
					for topic in ("order.created", "order.updated", "order.restored")
				},
				**{
					f"medusa.{event}": "cetech_commerce_bridge.medusa.order_messages.order_changed"
					for event in (
						"order.placed",
						"order.canceled",
						"order.completed",
						"order.archived",
						"order.fulfillment_created",
						"order.fulfillment_canceled",
						"payment.captured",
						"payment.refunded",
					)
				},
			},
		)
		for kind in ("woocommerce", "medusa"):
			receiver = (root / kind / "receiver.py").read_text(encoding="utf-8")
			self.assertNotIn("requests", receiver)
			self.assertIn("hmac.compare_digest", receiver)

	def test_the_tile_is_shown_to_people_who_may_read_store_plans(self):
		from cetech_pim.tests.factories import make_user

		from cetech_commerce_bridge.permissions import has_app_permission

		manager = make_user("bridge.manager@example.com", "PIM Manager")
		frappe.set_user(manager.name)
		try:
			self.assertTrue(has_app_permission())
		finally:
			frappe.set_user("Administrator")
		frappe.set_user("Guest")
		try:
			self.assertFalse(has_app_permission())
		finally:
			frappe.set_user("Administrator")
