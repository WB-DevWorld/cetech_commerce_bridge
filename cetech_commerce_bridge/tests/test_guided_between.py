# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order whose goods stand with another of our own companies: they are passed on by ERPNext's own
documents, and nobody counts them a second time (guided/between.py)."""

import frappe
from cetech_pim.tests.factories import make_user
from frappe.utils import add_days, flt, nowdate

from cetech_commerce_bridge import supply_orders
from cetech_commerce_bridge.guided import between, bills, counting, shelf
from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.guided import requests as buying_side
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import as_user
from cetech_commerce_bridge.tests.test_guided_for_orders import ASK, COUNT, GONE, ROPE, ForOrders, rope

OWNER, ABBR = "_Bridge Goods Owner", "_BGO"
PASS = f"Have them passed on from {OWNER}"
PASSING = f"{OWNER} passes the goods on"
SO, PO, SI, PI = "Sales Order", "Purchase Order", "Sales Invoice", "Purchase Invoice"


def owner_company():
	"""A company beside the tests' own, that trades with it as ERPNext's internal customer and supplier."""
	shop = erp.test_company()
	if not frappe.db.exists("Company", OWNER):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": OWNER,
				"abbr": ABBR,
				"default_currency": erp.currency(),
				"country": frappe.db.get_value("Company", shop, "country"),
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)
	return OWNER


def trading_partners():
	erp.selling_setup()
	listed = supply_orders.TRANSFER_LIST
	if not frappe.db.exists("Price List", listed):
		values = {"price_list_name": listed, "selling": 1, "buying": 1, "currency": erp.currency()}
		frappe.get_doc({"doctype": "Price List", **values}).insert(ignore_permissions=True)
	groups = {"customer_group": "_Bridge Customers", "territory": "_Bridge Territory"}
	for doctype, name, stands_for, trades_with, more in (
		("Customer", "_Bridge Shop Inside", erp.COMPANY, OWNER, groups),
		("Supplier", "_Bridge Owner Inside", OWNER, erp.COMPANY, {}),
	):
		kind = frappe.scrub(doctype)
		for other in frappe.get_all(doctype, filters={"represents_company": stands_for}, pluck="name"):
			frappe.db.set_value(doctype, other, {f"is_internal_{kind}": 0, "represents_company": None})
		if kind == "supplier" and not frappe.db.exists("Supplier Group", {"is_group": 0}):
			group = {"doctype": "Supplier Group", "supplier_group_name": "_Bridge Suppliers"}
			frappe.get_doc(group).insert(ignore_permissions=True)
		if kind == "supplier":
			more = {"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")}
		frappe.get_doc(
			{
				"doctype": doctype,
				f"{kind}_name": name,
				f"is_internal_{kind}": 1,
				"represents_company": stands_for,
				"companies": [{"company": trades_with}],
				**more,
			}
		).insert(ignore_permissions=True)


class Between(ForOrders):
	def setUp(self):
		super().setUp()
		owner_company()
		trading_partners()
		self.there = f"Shared Store - {ABBR}"
		if not frappe.db.exists("Warehouse", self.there):
			values = {"warehouse_name": "Shared Store", "company": OWNER}
			frappe.get_doc({"doctype": "Warehouse", **values}).insert(ignore_permissions=True)
		self.book_in(9)
		self.price(5)
		# One person of the shop who sells, buys and keeps the store, as its real staff do.
		self.both = make_user("guided.both@example.test", "Sales User")
		self.both.add_roles("Purchase Manager", "Purchase User", "Stock User", "Stock Manager")
		# Another one who buys and keeps the store, and has no right to write a Sales Order.
		self.buying_keeper = make_user("guided.store@example.test", "Stock User")
		self.buying_keeper.add_roles("Purchase Manager", "Stock Manager")

	def book_in(self, pieces):
		row = {"item_code": ROPE, "qty": pieces, "t_warehouse": self.there, "basic_rate": 4}
		entry = {"stock_entry_type": "Material Receipt", "company": OWNER, "items": [row]}
		entry = frappe.get_doc({"doctype": "Stock Entry", **entry}).insert(ignore_permissions=True)
		entry.submit()

	def price(self, rate):
		frappe.db.delete("Item Price", {"item_code": ROPE, "price_list": supply_orders.TRANSFER_LIST})
		values = {"item_code": ROPE, "price_list": supply_orders.TRANSFER_LIST, "price_list_rate": rate}
		if rate:
			frappe.get_doc({"doctype": "Item Price", **values}).insert(ignore_permissions=True)

	def rows(self, user):
		groups = {group["key"]: group for group in as_user(user, guided.home_groups, True)}
		return [row["title"] for row in groups.get("between", {}).get("rows", [])]

	def kept_to_the_shop(self):
		user = make_user("guided.shopaccounts@example.test", "Accounts User")
		limit = {"user": user.name, "allow": "Company", "for_value": erp.COMPANY, "apply_to_all_doctypes": 1}
		frappe.get_doc({"doctype": "User Permission", **limit}).insert(ignore_permissions=True)
		self.addCleanup(frappe.cache.hdel, "user_permissions", user.name)
		return user

	def on_the_shelf(self, warehouse):
		return flt(frappe.db.get_value("Bin", {"item_code": ROPE, "warehouse": warehouse}, "actual_qty"))

	def pass_on(self, user=None):
		return as_user(user or self.both, between.order, sales_order=self.order.name, company=OWNER)["made"]


class TestGoodsOfAnotherCompany(Between):
	def test_from_the_order_to_the_other_company_and_back_to_the_shelf(self):
		card = self.card(user=self.both)
		self.assertEqual((card["title"], self.labels(card)), (GONE, [PASS]))
		self.assertIn(
			f"{OWNER} has 9 of Progress Rope in {self.there}. They are in that company's books: do not count them here.",
			card["why"],
		)
		self.assertIn(f"Count only what belongs to {erp.COMPANY}.", card["why"])
		self.assertNotIn("Are they there? Count them", card["why"])
		self.assertIn(f"Order {rope(4)} from {OWNER} for this order?", card["buttons"][0]["confirm"])
		# To count comes last.
		light = [button["label"] for button in card["buttons"] if button["label"] in (ASK, COUNT)]
		self.assertEqual(light, [ASK, COUNT])

		order = frappe.get_doc(PO, self.pass_on())
		line = order.items[0]
		self.assertEqual(
			(order.docstatus, order.company, flt(line.qty), flt(line.rate), line.warehouse, line.sales_order),
			(1, erp.COMPANY, 4, 5, self.place, self.order.name),
		)
		theirs = frappe.get_doc(SO, {"inter_company_order_reference": order.name})
		self.assertEqual(
			(theirs.docstatus, theirs.company, theirs.items[0].warehouse), (1, OWNER, self.there)
		)
		# The order waits for the invoice of the other company, and nobody buys or counts the goods.
		card = self.card(user=self.both)
		self.assertEqual((card["title"], self.labels(card)), (PASSING, []))
		self.assertEqual(card["who"], f"Accounts make {OWNER}'s invoice.")
		self.assertNotIn(COUNT, [button["label"] for button in card["buttons"]])
		with self.assertRaisesRegex(frappe.ValidationError, "there or asked for already"):
			self.pass_on()

		# Accounts read it over that company's Sales Order, and make the invoice there.
		found = self.on_form(self.accounts, SO, theirs.name)
		self.assertEqual(found["next"]["title"], PASSING)
		self.assertEqual(found["back"]["label"], "Back to order 7961")
		self.assertEqual([step["key"] for step in found["steps"] if step["shown"]], [guided.READY])
		self.assertEqual(self.rows(self.accounts), [f"Order 7961: make {OWNER}'s invoice"])
		# A login kept to the shop's company may not open that Sales Order: no press that is only refused.
		kept = self.kept_to_the_shop()
		self.assertEqual(self.rows(kept), [])
		self.assertEqual(self.first(found)["label"], f"Make {OWNER}'s invoice")
		invoice = as_user(self.accounts, between.invoice, theirs.name)
		self.assertEqual((invoice.update_stock, invoice.items[0].warehouse), (1, self.there))
		found = self.on_form(self.accounts, SI, "new-sales-invoice-1", sales_order=theirs.name)
		self.assertEqual(self.first(found)["action"], "save_here")
		as_user(self.accounts, invoice.insert)
		self.assertEqual(self.first(self.on_form(self.accounts, SI, invoice.name))["action"], "submit_here")
		self.assertEqual(as_user(self.accounts, between.invoice, theirs.name).name, invoice.name)
		self.assertEqual(self.rows(self.accounts), [f"Order 7961: check and book {OWNER}'s invoice"])
		as_user(self.accounts, invoice.submit)
		self.assertEqual((self.on_the_shelf(self.there), self.on_the_shelf(self.place)), (5, 0))

		# Accounts kept to the shop's company read which login can take them in, not that they are to do it.
		told = as_user(kept, between.next_of, between.standing([self.order.name])[self.order.name])
		self.assertFalse(told.may)
		self.assertIn(f"a login that covers {OWNER} too", told.who)
		# From the invoice the goods are taken in.
		found = self.on_form(self.accounts, SI, invoice.name)
		self.assertEqual(self.first(found)["label"], f"Take the goods in for {erp.COMPANY}")
		self.assertEqual(self.rows(self.accounts), [f"Order 7961: take the goods in from {OWNER}"])
		bill = as_user(self.accounts, between.take_in, invoice.name)
		self.assertEqual((bill.update_stock, bill.items[0].warehouse), (1, self.place))
		rows = [row.as_dict() for row in bill.items]
		task = as_user(
			self.accounts, buying_side.banner, PI, None, erp.COMPANY, rows, None, "_Bridge Owner Inside"
		)["task"]
		self.assertEqual((task["title"], task["action"]["kind"]), ("Save it, then take the goods in", "save"))
		as_user(self.accounts, bill.insert)
		task = self.banner(self.accounts, PI, bill.name)["task"]
		self.assertEqual((task["title"], task["action"]["label"]), ("Take the goods in", "Take the goods in"))
		as_user(self.accounts, bill.submit)
		self.assertEqual((self.on_the_shelf(self.there), self.on_the_shelf(self.place)), (5, 4))
		task = self.banner(self.accounts, PI, bill.name)["task"]
		self.assertEqual(task["title"], "The goods are on the shelf")
		self.assertEqual(task["action"]["name"], self.order.name)
		found = self.on_form(self.accounts, SI, invoice.name)
		self.assertEqual(found["next"]["title"], f"The goods have passed to {erp.COMPANY}")

		self.assertEqual(self.rows(self.accounts), [])

		# And the order can be packed.
		self.assertFalse(shelf.short([self.order.name]))
		self.assertEqual(between.standing([self.order.name]), {})
		self.assertNotIn(self.card(user=self.both)["title"], (GONE, PASSING))
		self.assertEqual(flt(frappe.db.get_value(PO, order.name, "per_received")), 100)

	def test_whoever_buys_without_the_right_to_sell_leaves_a_draft_for_the_other_company(self):
		order = self.pass_on(self.buying_keeper)
		theirs = frappe.db.get_value(SO, {"inter_company_order_reference": order}, ["name", "docstatus"])
		self.assertEqual(theirs[1], 0)
		card = self.card(user=self.both)
		self.assertEqual(self.labels(card), [f"Check {OWNER}'s Sales Order"])
		self.assertIn(f"Sales Order {theirs[0]} for these goods is a draft", card["why"])
		found = self.on_form(self.both, SO, theirs[0])
		self.assertEqual(self.first(found)["label"], f"Submit {OWNER}'s Sales Order")
		self.assertEqual(
			self.on_form(self.buying_keeper, SO, theirs[0])["next"]["who"],
			f"Whoever checks the Sales Orders of {OWNER} does this.",
		)

	def test_an_order_that_is_taken_back_stops_the_passing(self):
		theirs = frappe.db.get_value(SO, {"inter_company_order_reference": self.pass_on()}, "name")
		frappe.db.set_value(SO, self.order.name, "status", "Closed")
		self.assertEqual(self.rows(self.accounts), [])
		found = self.on_form(self.accounts, SO, theirs)
		self.assertEqual(
			(found["next"]["title"], found["next"]["buttons"]), ("Order 7961 was taken back", [])
		)

	def test_who_may_not_order_reads_who_does(self):
		card = self.card()
		self.assertEqual((card["title"], self.labels(card)), (GONE, []))
		self.assertIn(
			f"{OWNER} can pass them on. Tell whoever buys for {erp.COMPANY}: it is one press on this order.",
			card["why"],
		)
		with self.assertRaises(frappe.PermissionError):
			self.pass_on(self.sales)

	def test_what_is_not_set_up_is_said_and_nothing_is_made(self):
		self.price(None)
		card = self.card(user=self.both)
		self.assertEqual(self.labels(card), [])
		self.assertIn(
			f"{OWNER} can pass them on once Progress Rope has a price on the list {supply_orders.TRANSFER_LIST}",
			card["why"],
		)
		with self.assertRaisesRegex(frappe.ValidationError, "has a price on the list"):
			self.pass_on()
		self.price(5)
		frappe.db.set_value("Supplier", {"represents_company": OWNER}, "disabled", 1)
		card = self.card(user=self.both)
		self.assertIn(f"{OWNER} cannot pass them on to {erp.COMPANY} yet", card["why"])
		self.assertFalse(frappe.db.exists(PO + " Item", {"sales_order": self.order.name}))

	def test_a_price_that_does_not_hold_yet_orders_nothing_for_nothing(self):
		price = {"item_code": ROPE, "price_list": supply_orders.TRANSFER_LIST}
		frappe.db.set_value("Item Price", price, "valid_from", add_days(nowdate(), 1))
		self.assertIn("once Progress Rope has a price", self.card(user=self.both)["why"])
		# Nor where the store app orders by itself, with the day of the customer's order.
		row = frappe._dict(self.order.items[0].as_dict(), uom="Nos", conversion_factor=1)
		with self.assertRaisesRegex(frappe.ValidationError, "has no price for Progress Rope"):
			supply_orders.order_from(self.order, OWNER, [row])
		self.assertFalse(frappe.db.exists(PO, {"company": erp.COMPANY, "docstatus": 1}))

	def test_the_window_for_counting_says_whose_they_are(self):
		line = as_user(self.both, counting.to_count, self.order.name)["lines"][0]
		self.assertIn(f"{OWNER} has 9 of Progress Rope in {self.there}.", line["after"])

	def test_a_part_that_the_other_company_has_leaves_the_rest_to_be_bought(self):
		frappe.db.set_value("Bin", {"item_code": ROPE, "warehouse": self.there}, "reserved_qty", 6)
		self.assertIn(rope(3), self.card(user=self.both)["buttons"][0]["confirm"])
		order = frappe.get_doc(PO, self.pass_on())
		self.assertEqual(flt(order.items[0].qty), 3)
		card = self.card(user=self.both)
		self.assertEqual(card["title"], PASSING)
		self.assertIn(rope(1), next(b["confirm"] for b in card["buttons"] if b["label"] == ASK))

	def test_other_bills_between_our_companies_stay_as_erpnext_has_them(self):
		line = {"item_code": ROPE, "purchase_order": None, "purchase_receipt": None}
		self.assertIsNone(as_user(self.accounts, buying_side.banner, bills.BILL, None, erp.COMPANY, [line]))
		self.assertIsNone(between.behind(SO, self.order.name))
