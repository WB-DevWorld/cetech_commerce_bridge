# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The simple pages (`store-home`): what needs each person, an order's next step, and where a product
stands at each shop. The orders are made up; no store is reached.
"""

import json
from pathlib import Path
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.sending import CHANGE, NEEDS_ATTENTION, NOT_CONFIRMED, SENT
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.tests.test_orders import OrdersCase, order
from cetech_commerce_bridge.woocommerce import admin_pages
from cetech_commerce_bridge.woocommerce.orders import ORDER, accept_payment, deal_with, make_sales_orders

PAGE = Path(simple.__file__).parent / "commerce_bridge" / "page" / "store_home" / "store_home.json"
UNKNOWN = [
	{
		"name": "Paint Roller 9in",
		"product_id": 555,
		"variation_id": 0,
		"quantity": 1,
		"total": "250.00",
		"sku": "NOPE",
	}
]


def as_user(user, work, *args, **kwargs):
	frappe.set_user(user.name)
	try:
		return work(*args, **kwargs)
	finally:
		frappe.set_user("Administrator")


class SimpleCase(OrdersCase):
	def setUp(self):
		super().setUp()
		self.sales_manager = make_user("simple.salesmgr@example.com", "Sales Manager")
		self.sales_manager.add_roles("Sales User")
		self.sales = make_user("simple.sales@example.com", "Sales User")
		self.manager = make_user("simple.manager@example.com", "PIM Manager")
		self.editor = make_user("simple.editor@example.com", "PIM Editor")

	def name(self, number):
		return f"{self.store}-o-{number}"

	def step(self, number, user=None):
		return as_user(user or self.sales_manager, simple.order, self.name(number))["next"]

	def actions(self, number, user=None):
		return [button["action"] for button in self.step(number, user)["buttons"]]


class TestWhatNeedsThisPerson(SimpleCase):
	def groups(self, user):
		return {group["key"]: group for group in as_user(user, simple.home)["groups"]}

	def rows(self, group):
		return [row["name"] for row in group["rows"]]

	def test_each_order_is_in_the_group_of_what_it_waits_for(self):
		self.read(
			order(9101),
			order(9102, lines=UNKNOWN),
			order(9103, transaction_id="P1"),
			order(9104, transaction_id="P1"),
			order(9105, status="pending", date_paid_gmt=None),
		)
		for number in (9102, 9103):
			make_sales_orders(names=json.dumps([self.name(number)]))
		groups = self.groups(self.sales_manager)
		self.assertIn(self.name(9101), self.rows(groups["paid"]))
		self.assertIn(self.name(9102), self.rows(groups["stopped"]))
		self.assertIn(self.name(9103), self.rows(groups["payments"]))
		everywhere = [name for group in groups.values() for name in self.rows(group)]
		self.assertNotIn(self.name(9105), everywhere)
		self.assertEqual(len(everywhere), len(set(everywhere)))

	def test_an_order_the_shop_holds_for_its_money_is_not_a_paid_order_to_start(self):
		momo = {"payment_method": "cetech_momo", "payment_method_title": "Mobile Money (manual)"}
		self.read(
			order(9106, status="on-hold", date_paid_gmt=None, transaction_id="", **momo),
			# A paid order that a person put on hold is one to start, as before.
			order(9107, status="on-hold"),
		)
		groups = self.groups(self.sales_manager)
		self.assertEqual(self.rows(groups["paid"]), [self.name(9107)])
		make_sales_orders(names=json.dumps([self.name(9106)]))
		groups = self.groups(self.sales_manager)
		everywhere = [name for group in groups.values() for name in self.rows(group)]
		self.assertNotIn(self.name(9106), everywhere)
		# It is counted on a line of its own, for whoever sees orders, and its list holds it.
		money = groups["money"]
		self.assertEqual((money["kind"], money["mine"], money["rows"]), ("line", True, []))
		self.assertEqual(self.groups(self.sales)["money"]["count"], money["count"])
		listed = as_user(self.sales, simple.orders, "money")["rows"]
		self.assertIn(self.name(9106), [row["name"] for row in listed])
		self.assertNotIn(self.name(9107), [row["name"] for row in listed])
		step = self.step(9106)
		self.assertEqual(step["title"], "Waits for its money")
		self.assertIn("Pack nothing for it yet", step["why"])
		self.assertEqual(self.actions(9106), ["shop"])
		way = as_user(self.sales, simple.order, self.name(9106))["path"]["queue"]
		happened = as_user(self.sales, simple.order, self.name(9106))["path"]["did"]
		self.assertIn("Its money was not confirmed at the shop yet.", happened)
		self.assertEqual((way["label"], way["route"]), ("Orders that wait for their money", "orders/money"))
		[row] = [
			row
			for row in as_user(self.sales_manager, simple.orders)["rows"]
			if row["name"] == self.name(9106)
		]
		self.assertEqual(row["state"]["label"], "Waits for its money")
		# The order's form offers no press that would only be answered with that.
		doc = frappe.get_doc(ORDER, self.name(9106))
		doc.run_method("onload")
		self.assertTrue(doc.get_onload("waits_for_its_money"))
		# The shop's staff saw the money: now it is one to start.
		self.read(order(9106, transaction_id="", **momo))
		listed = as_user(self.sales, simple.orders, "money")["rows"]
		self.assertNotIn(self.name(9106), [row["name"] for row in listed])
		self.assertIn(self.name(9106), self.rows(self.groups(self.sales_manager)["paid"]))
		self.assertEqual(self.step(9106)["title"], "Ready to start")

	def test_what_a_sales_manager_does_is_not_a_sales_users_to_do(self):
		self.read(order(9111))
		self.assertTrue(self.groups(self.sales_manager)["paid"]["mine"])
		self.assertFalse(self.groups(self.sales)["paid"]["mine"])

	def test_an_order_number_typed_is_that_order_first_and_each_order_once(self):
		self.read(*(order(number) for number in range(9131, 9136)))
		# The number as part of a newer customer's phone, as every 020 number holds "20".
		frappe.db.set_value(
			ORDER, {"order_number": ("in", ["9132", "9133", "9134", "9135"])}, "customer_phone", "0209131000"
		)

		def found(words, start=0, group=None):
			answer = as_user(self.sales_manager, simple.orders, group=group, search=words, start=start)
			return [row["number"] for row in answer["rows"]], answer["more"]

		numbers, more = found("9131")
		self.assertEqual((numbers[0], sorted(numbers), more), ("9131", sorted(set(numbers)), False))
		self.assertEqual(len(numbers), 5)
		self.assertEqual(found("#9131")[0], ["9131"])
		self.assertEqual(found("9131", group="paid")[0], numbers)
		with patch.object(simple, "ROWS_ON_LIST", 2):
			pages = [found("9131", start) for start in (0, 2, 4)]
		self.assertEqual([number for page, _more in pages for number in page], numbers)
		self.assertEqual([more for _page, more in pages], [True, True, False])

	def test_whoever_waited_longest_stands_first_and_the_next_one_is_named(self):
		days = {9141: "2026-11-22", 9142: "2026-11-20", 9143: "2026-11-21"}
		self.read(*(order(number, date_created_gmt=f"{day}T08:00:00") for number, day in days.items()))
		names = [self.name(number) for number in (9142, 9143, 9141)]

		def listed(group=None):
			rows = as_user(self.sales_manager, simple.orders, group)["rows"]
			return [row["name"] for row in rows if row["name"] in names]

		self.assertEqual(listed("paid"), names)
		self.assertEqual(self.rows(self.groups(self.sales_manager)["paid"])[:3], names)
		# All orders show the newest first: there somebody looks an order up.
		self.assertEqual(listed(), names[::-1])
		following = json.dumps(names[1:])
		waits = as_user(self.sales_manager, simple.next_in, "orders/paid", names[0], following)
		self.assertIsNone(waits)
		make_sales_orders(names=json.dumps(names[:1]))
		found = as_user(self.sales_manager, simple.next_in, "orders/paid", names[0], following)
		self.assertEqual(
			found, {"left": 2, "next": {"title": "Order 9143", "doctype": ORDER, "name": names[1]}}
		)
		# From the middle of the list it goes on downwards, and at its end back to the one that waits longest.
		found = as_user(self.sales_manager, simple.next_in, "orders/paid", names[0], json.dumps(names[2:]))
		self.assertEqual(found["next"]["name"], names[2])
		found = as_user(self.sales_manager, simple.next_in, "orders/paid", names[0], "[]")
		self.assertEqual(found["next"]["name"], names[1])
		# Only a list of work has a next one, and only for whoever may read orders.
		for user, group in (
			(self.sales_manager, "orders/money"),
			(self.sales_manager, "orders/collect"),
			(self.sales_manager, "orders/"),
			(self.editor, "orders/paid"),
		):
			self.assertIsNone(as_user(user, simple.next_in, group, names[0]))

	def test_an_editor_sees_no_order_and_no_shop(self):
		self.read(order(9121))
		page = as_user(self.editor, simple.home)
		self.assertFalse(page["sees_orders"])
		self.assertNotIn("paid", [group["key"] for group in page["groups"]])
		for work in (simple.orders, simple.order):
			with self.assertRaises(frappe.PermissionError):
				as_user(self.editor, work, self.name(9121))

	def test_someone_without_the_store_app_is_turned_away(self):
		projects = make_user("simple.projects@example.com", "Projects User")
		with self.assertRaises(frappe.PermissionError):
			as_user(projects, simple.home)

	def test_accounts_are_let_in_for_suppliers_bills_and_see_no_order(self):
		# 27 Dec 2026: they write down the bills of what was delivered, and pay them (guided/bills.py).
		self.read(order(9122))
		accounts = make_user("simple.accounts@example.com", "Accounts User")
		page = as_user(accounts, simple.home)
		self.assertFalse(page["sees_orders"] or page["sees_products"] or page["takes_requests"])
		self.assertNotIn("paid", [group["key"] for group in page["groups"]])
		with self.assertRaises(frappe.PermissionError):
			as_user(accounts, simple.order, self.name(9122))

	def test_stock_and_buying_staff_are_let_in_for_customer_requests_and_see_no_order(self):
		# 26 Dec 2026: they write down what customers ask for and buy for it (customer_requests.py).
		for role in ("Stock User", "Purchase User"):
			user = make_user(f"simple.{role.lower().replace(' ', '.')}@example.com", role)
			page = as_user(user, simple.home)
			self.assertTrue(page["takes_requests"], role)
			self.assertFalse(page["sees_orders"] or page["sees_products"] or page["shops"], role)
			self.assertEqual([group["key"] for group in page["groups"] if group["key"] != "tell"], [], role)
			for work in (simple.orders, simple.products):
				with self.assertRaises(frappe.PermissionError):
					as_user(user, work)

	def test_the_page_is_for_the_roles_the_menu_is_for(self):
		roles = {row["role"] for row in json.loads(PAGE.read_text(encoding="utf-8"))["roles"]}
		self.assertEqual(
			roles,
			{
				"PIM Viewer",
				"PIM Editor",
				"PIM Reviewer",
				"PIM Manager",
				"System Manager",
				"Sales Manager",
				"Sales User",
				"Stock Manager",
				"Stock User",
				"Purchase Manager",
				"Purchase User",
				# Accounts, for the payments of shops' orders that they check and book
				# (guided/orders.py). `simple.home` lets them in only where a shop makes them.
				"Accounts Manager",
				"Accounts User",
			},
		)

	def test_a_shop_that_is_not_switched_on_says_so_in_words(self):
		shop = next(row for row in as_user(self.manager, simple.home)["shops"] if row["name"] == self.store)
		self.assertNotEqual(shop["tone"], "green")
		self.assertIn("wait", shop["line"])


class TestAnOrdersNextStep(SimpleCase):
	def test_a_paid_order_is_ready_and_then_its_draft_is_checked(self):
		self.read(order(9201))
		self.assertEqual(self.actions(9201), ["make"])
		make_sales_orders(names=json.dumps([self.name(9201)]))
		step = self.step(9201)
		self.assertEqual(step["title"], "Check the Sales Order")
		self.assertEqual([button["action"] for button in step["buttons"]], ["open"])

	def test_whoever_may_not_open_an_orders_page_is_led_to_its_sales_order(self):
		self.read(order(9205))
		stock = make_user("simple.stock@example.com", "Stock User")
		args = json.dumps({"name": self.name(9205)})
		refused = {"refused": True, "instead": None}
		with self.assertRaises(frappe.PermissionError):
			as_user(stock, simple.order, self.name(9205))
		# Nothing is made from it yet, so there is nothing to lead to.
		self.assertEqual(as_user(stock, simple.opened, "order", args), refused)
		make_sales_orders(names=json.dumps([self.name(9205)]))
		sales_order = frappe.db.get_value(ORDER, self.name(9205), "sales_order")
		self.assertEqual(
			as_user(stock, simple.opened, "order", args),
			{"refused": True, "instead": {"number": "9205", "sales_order": sales_order}},
		)
		# Frappe opens a box for every message that an answer brings along.
		self.assertFalse(frappe.local.message_log)
		# Not a word of it for a login that may read neither.
		self.assertEqual(as_user(self.editor, simple.opened, "order", args), refused)
		for what in ("orders", "queue"):
			self.assertEqual(as_user(self.editor, simple.opened, what), refused)
		page = as_user(self.sales, simple.opened, "order", args)["answer"]
		self.assertEqual(page["number"], "9205")
		gone = as_user(self.sales, simple.opened, "order", json.dumps({"name": "no-such-order"}))
		self.assertEqual(gone, {"gone": True})
		with self.assertRaises(frappe.DoesNotExistError):
			as_user(self.sales, simple.opened, "deal_with", args)

	def test_a_product_erpnext_does_not_know_is_named_with_what_to_do(self):
		self.read(order(9211, lines=UNKNOWN))
		make_sales_orders(names=json.dumps([self.name(9211)]))
		page = as_user(self.sales_manager, simple.order, self.name(9211))
		self.assertFalse(page["lines"][0]["known"])
		self.assertIn("Paint Roller 9in", page["next"]["why"])
		self.assertTrue(page["next"]["tip"])
		self.assertEqual([button["action"] for button in page["next"]["buttons"]], ["make", "deal_with"])

	def test_a_payment_is_never_started_before_a_person_checked_it(self):
		self.read(order(9221, transaction_id="P2"), order(9222, transaction_id="P2"))
		make_sales_orders(store=self.store)
		self.assertEqual(self.actions(9221)[0], "accept_payment")
		self.assertNotIn("make", self.actions(9221))
		accept_payment(self.name(9221), "Seen in the bank")
		self.assertNotIn("accept_payment", self.actions(9221))

	def test_a_sales_user_is_told_who_does_it_and_gets_no_button(self):
		self.read(order(9231))
		step = self.step(9231, self.sales)
		self.assertEqual(step["buttons"], [])
		self.assertEqual(step["who"], "A Sales Manager does this.")

	def test_nothing_to_do_says_so(self):
		self.read(order(9241, status="pending", date_paid_gmt=None), order(9242, status="cancelled"))
		make_sales_orders(store=self.store)
		for number in (9241, 9242):
			self.assertEqual(self.actions(9241 if number == 9241 else number), [])
			self.assertTrue(self.step(number)["why"])

	def test_an_order_that_waits_for_its_money_opens_at_the_shop_in_one_press(self):
		momo = {"payment_method": "cetech_momo", "payment_method_title": "Mobile Money (manual)"}
		self.read(order(9271, status="on-hold", date_paid_gmt=None, transaction_id="", **momo))
		make_sales_orders(names=json.dumps([self.name(9271)]))
		address = {"store_address": "https://shop.example.com/gh/"}
		frappe.db.set_value("Bridge Store Connection", self.store, address)
		page = as_user(self.sales_manager, simple.order, self.name(9271))
		press = page["path"]["next"]["buttons"][0]
		self.assertEqual(
			(press["action"], press["label"], press["url"]),
			(
				"shop",
				"Open this order in the shop",
				"https://shop.example.com/gh/wp-admin/post.php?post=9271&action=edit",
			),
		)
		self.assertIn("your own login at the shop", press["does"])
		self.assertIn("confirm the payment in that list", press["does"])
		# The row of a list says that it waits, and not that something is to be opened.
		row = as_user(self.sales_manager, lambda: guided.todo(frappe.get_doc(ORDER, self.name(9271))))
		self.assertEqual(row, {"words": "Waits for its money", "mine": True})
		# Sales staff do not confirm money: they read that it waits, and find the order among its records.
		self.assertEqual(self.actions(9271, self.sales), [])
		seen = as_user(self.sales, simple.order, self.name(9271))
		self.assertEqual(seen["at_the_shop"], press["url"])

	def test_only_a_woocommerce_shop_with_a_proper_address_is_opened(self):
		self.read(order(9272))
		doc = frappe.get_doc(ORDER, self.name(9272))
		for address, opens in (
			("https://shop.example.com", True),
			("http://localhost:8080", True),
			("javascript:alert(1)", False),
			("shop.example.com", False),
			("", False),
		):
			frappe.db.set_value("Bridge Store Connection", self.store, "store_address", address)
			self.assertEqual(bool(admin_pages.order_page(doc)), opens, address)
		frappe.db.set_value(
			"Bridge Store Connection", self.store, "store_address", "https://shop.example.com"
		)
		doc.store_order_id = "12&action=trash"
		self.assertIsNone(admin_pages.order_page(doc))
		doc.store_order_id = "9272"
		with patch.object(admin_pages, "kind_of", return_value="medusa"):
			self.assertIsNone(admin_pages.order_page(doc))

	def test_an_order_dealt_with_by_hand_shows_what_was_done(self):
		self.read(order(9251, lines=UNKNOWN))
		make_sales_orders(store=self.store)
		deal_with(self.name(9251), "Sold at the till.")
		self.assertEqual(self.step(9251)["why"], "Sold at the till.")

	def test_every_state_an_order_can_be_in_has_a_step(self):
		self.read(order(9261))
		states = frappe.get_meta(ORDER).get_field("intake_state").options.split("\n")
		for state in filter(None, states):
			frappe.db.set_value(ORDER, self.name(9261), "intake_state", state)
			step = self.step(9261)
			self.assertTrue(step["title"], state)
			self.assertTrue(step["why"] or step["buttons"], state)


class TestIsItInTheShops(SimpleCase):
	def standing(self):
		return next(row for row in simple.product_in_shops(self.model) if row["shop"] == self.store)

	def setUp(self):
		super().setUp()
		self.model = frappe.db.get_value("PIM Product Model", {"product_name": "Order Drill"})

	def send(self, status, key="p"):
		name = enqueue_change(
			external_instance=self.store,
			operation="product.update",
			business_key=f"simple:{key}",
			payload={"id": 1},
			subject_doctype="PIM Product Model",
			subject_name=self.model,
		)
		name = name["name"]
		frappe.db.set_value(CHANGE, name, "status", status)
		return name

	def test_it_says_what_became_of_the_last_update_and_never_more(self):
		with patch.object(simple, "_listed_at", return_value=True):
			change = self.send(SENT)
			self.assertEqual(self.standing()["key"], "sent")
			for status, key in (
				(NEEDS_ATTENTION, "stopped"),
				(NOT_CONFIRMED, "unsure"),
				("Waiting", "waiting"),
			):
				frappe.db.set_value(CHANGE, change, "status", status)
				self.assertEqual(self.standing()["key"], key, status)

	def test_what_waits_does_not_hide_that_the_shop_has_it(self):
		with patch.object(simple, "_listed_at", return_value=True):
			self.send(SENT, "old")
			self.assertEqual(self.standing()["label"], "The shop has it")
			waits = self.send("Waiting", "new")
			line = self.standing()
			self.assertEqual((line["key"], line["label"]), ("waiting", "The shop has it"))
			self.assertIn("price or stock waits", line["note"])
			frappe.db.set_value(CHANGE, waits, "operation", "catalogue.product.save")
			self.assertIn("A newer version waits to be sent.", self.standing()["note"])

	def test_a_product_taken_off_the_list_is_not_said_to_be_there(self):
		self.send(SENT)
		with patch.object(simple, "_listed_at", return_value=False):
			self.assertEqual(self.standing()["key"], "off")

	def test_the_pim_may_ask_and_gets_an_answer_only_for_a_product_the_person_may_read(self):
		self.assertIn(
			"cetech_commerce_bridge.simple.product_in_shops", frappe.get_hooks("pim_product_in_shops")
		)
		answer = as_user(self.editor, simple.product_in_shops, self.model)
		# The six words the PIM has always read, and beside them how far the product has come at the
		# shop (guided/product_shops.py; `test_guided_product_shops` holds those).
		self.assertLessEqual({"shop", "title", "key", "label", "tone", "note"}, set(answer[0]))
		self.assertEqual(
			set(answer[0]) - {"shop", "title", "key", "label", "tone", "note"},
			{"surfaces", "sellers", "stage", "stages", "last", "who", "retry", "newer", "go"},
		)
		self.assertEqual(as_user(self.sales, simple.product_in_shops, self.model), [])
