# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods bought at the market with cash (guided/market.py), from the Material Request to the shelf.

The buyer writes what was paid, the storekeeper counts, accounts write the cash bill: each does their own
part once, and the Material Request stops asking for the goods. The records are ERPNext's own, made by
the functions that the presses call, as the people who have those roles.
"""

import frappe
from frappe.utils import flt, getdate, nowdate

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.guided import bills, late, market
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_customer_requests import as_user
from cetech_commerce_bridge.tests.test_guided_buying import MR, PO, PR, BuyingCase, X
from cetech_commerce_bridge.tests.test_guided_requests import buying_prices, supplier

MARKET, OTHER = "_Bridge Market", "_Bridge Second Market"
PRESS = "Bought at the market with cash"


def market_supplier(name=MARKET):
	"""A supplier whose two ticks let ERPNext take a bill without an order and without a delivery."""
	supplier()  # its supplier group
	if not frappe.db.exists("Supplier", name):
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": name,
				"supplier_group": "_Bridge Suppliers",
				"default_currency": erp.currency(),
				"default_price_list": buying_prices(),
			}
		).insert(ignore_permissions=True)
	frappe.db.set_value("Supplier", name, {"disabled": 0, **dict.fromkeys(market.TICKS, 1)})
	return name


class MarketCase(BuyingCase):
	def setUp(self):
		super().setUp()
		# The market is the only supplier with both ticks. What the site has is put aside for one test.
		for tick in market.TICKS:
			frappe.db.sql(f"update `tabSupplier` set {tick} = 0")
		frappe.db.set_single_value("Buying Settings", "buying_price_list", buying_prices())
		self.market = market_supplier()

	def purchase(self, request):
		"""What the press opens. A site that was never set up keeps another currency as its own: the order
		is started in the company's currency, as on a site set up for it."""
		money = {
			"currency": erp.currency(),
			"conversion_rate": 1,
			"buying_price_list": buying_prices(),
			"price_list_currency": erp.currency(),
			"plc_conversion_rate": 1,
		}
		started = frappe.get_doc({"doctype": PO, "company": erp.COMPANY, "supplier": self.market, **money})
		order = as_user(self.buyer, market.order_from, request, started)
		order.update(money)
		return order

	def bought(self, request, rate=12, quantity=None, submit=True):
		"""The buyer presses the button, writes the price that was paid, saves, and passes it on."""
		order = self.purchase(request)
		for row in order.items:
			row.rate = rate
			row.qty = quantity or row.qty
		as_user(self.buyer, order.insert)
		if submit:
			as_user(self.buyer, order.submit)
		return order.name

	def came(self, order):
		"""The storekeeper counts what came, and puts it into stock."""
		receipt = as_user(self.keeper, market.receipt_from, order)
		as_user(self.keeper, receipt.insert)
		as_user(self.keeper, receipt.submit)
		return receipt.name

	def also(self, request):
		return [way["label"] for way in self.banner(self.buyer, MR, request)["task"]["also"]]


class TestTheMarket(MarketCase):
	def test_it_is_the_one_supplier_with_both_ticks(self):
		request = self.plain_request()
		self.assertEqual(market.supplier(), MARKET)
		self.assertEqual(self.also(request), ["Ask suppliers for prices first", PRESS])
		# Two of them: nobody can say which is the market, so nothing is offered.
		market_supplier(OTHER)
		self.assertIsNone(market.supplier())
		self.assertEqual(self.also(request), ["Ask suppliers for prices first"])
		with self.assertRaisesRegex(frappe.ValidationError, "No supplier stands for the market"):
			as_user(self.buyer, market.order_from, request)
		frappe.db.set_value("Supplier", OTHER, "disabled", 1)
		self.assertEqual(market.supplier(), MARKET)
		# One tick alone is a supplier that was trusted with something else.
		frappe.db.set_value("Supplier", MARKET, market.TICKS[1], 0)
		self.assertIsNone(market.supplier())
		self.assertFalse(market.is_market(MARKET))
		self.assertFalse(market.is_market(None))

	def test_the_purchase_is_filled_in_without_a_price_and_without_tax(self):
		request = self.plain_request(4)
		order = self.purchase(request)
		self.assertEqual((order.supplier, getdate(order.schedule_date)), (MARKET, getdate(nowdate())))
		[row] = order.items
		self.assertEqual((row.item_code, flt(row.qty), flt(row.rate)), (self.item, 4, 0))
		self.assertEqual(row.material_request, request)
		self.assertEqual((order.taxes, order.taxes_and_charges), ([], None))
		# The form reads the mark, and leaves off the company's usual purchase tax.
		self.assertTrue(order.get_onload("cetech_without_tax"))
		self.assertFalse(order.name)

	def test_goods_that_nobody_had_asked_for_start_from_the_first_page(self):
		for user, method in ((self.buyer, market.NEW_PURCHASE), (self.keeper, None), (self.seller, None)):
			self.assertEqual(as_user(user, simple.home)["market"], method)
		frappe.defaults.set_user_default("company", erp.COMPANY, self.buyer.name)
		order = as_user(self.buyer, market.new_purchase)
		self.assertEqual((order.company, order.supplier), (erp.COMPANY, MARKET))
		self.assertEqual((order.items, order.taxes, order.name), ([], [], None))
		self.assertTrue(order.get_onload("cetech_without_tax"))
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, market.new_purchase)
		banner = as_user(self.buyer, guided.banner, PO, None, erp.COMPANY, [], None, MARKET)
		self.assertEqual(banner["task"]["title"], "Write down what you bought and what you paid, then save")
		self.assertTrue(any("asked for on a Material Request?" in words for words in banner["task"]["help"]))
		self.assertIsNone(banner["back"])
		market_supplier(OTHER)
		self.assertIsNone(as_user(self.buyer, simple.home)["market"])
		with self.assertRaisesRegex(frappe.ValidationError, "No supplier stands for the market"):
			as_user(self.buyer, market.new_purchase)

	def test_only_who_may_read_the_material_request_starts_from_it(self):
		request = self.plain_request()
		for user in (self.seller, self.accounts):
			with self.assertRaises(frappe.PermissionError):
				as_user(user, market.order_from, request)


class TestTheBuyerAndTheStorekeeper(MarketCase):
	def test_the_buyer_writes_what_was_paid_and_passes_the_goods_on(self):
		request = self.plain_request()
		line = {"item_code": self.item, "material_request": request, "warehouse": self.shop}
		banner = as_user(self.buyer, guided.banner, PO, None, erp.COMPANY, [line], None, MARKET)
		task = banner["task"]
		self.assertEqual(task["title"], "Write what you paid for each line, then save")
		self.assertEqual((task["action"]["kind"], task["action"]["label"]), ("save", "Save the purchase"))
		self.assertIn("Keep the cash bill for accounts.", task["help"][0])
		self.assertEqual(task["also"], [])
		self.assertEqual(banner["back"]["name"], request)

		order = self.bought(request, submit=False)
		task = self.banner(self.buyer, PO, order)["task"]
		self.assertEqual(task["title"], "Compare it with the cash bill, then pass the goods on")
		self.assertEqual(
			(task["action"]["kind"], task["action"]["label"]), ("submit", "Pass the goods to the storekeeper")
		)
		self.assertNotIn("No price stands", task["why"])
		frappe.db.set_value("Purchase Order Item", {"parent": order}, "base_rate", 0)
		self.assertIn(
			"No price stands on the line of Claw Hammer: write it under Rate first.",
			self.banner(self.buyer, PO, order)["task"]["why"],
		)

	def test_the_storekeeper_counts_them_and_nobody_waits_for_a_supplier(self):
		order = self.bought(self.plain_request())
		[row] = self.groups(self.keeper)["receive"]["rows"]
		self.assertEqual((row["action"]["method"], row["action"]["name"]), (market.MAKE_RECEIPT, order))
		task = self.banner(self.keeper, PO, order)["task"]
		self.assertEqual(task["title"], "Count what came from the market")
		self.assertEqual(task["action"]["method"], market.MAKE_RECEIPT)
		self.assertTrue(task["mine"])
		# Nobody rings the market: a day that passed is no late supplier.
		day = frappe.utils.add_days(nowdate(), -3)
		frappe.db.set_value(PO, order, "schedule_date", day)
		frappe.db.set_value("Purchase Order Item", {"parent": order}, "schedule_date", day)
		self.assertNotIn("late", self.groups(self.buyer))
		self.assertEqual(late.standing(), [])

	def test_the_material_request_stops_asking_and_the_goods_are_in_stock(self):
		request = self.plain_request(4)
		before = flt(
			frappe.db.get_value("Bin", {"item_code": self.item, "warehouse": self.shop}, "actual_qty")
		)
		receipt = self.came(self.bought(request))
		self.assertEqual(frappe.db.get_value(MR, request, "status"), "Received")
		self.assertNotIn("order", self.groups(self.buyer))
		found = frappe.db.get_value(
			"Bin",
			{"item_code": self.item, "warehouse": self.shop},
			["actual_qty", "ordered_qty", "indented_qty"],
			as_dict=True,
		)
		self.assertEqual(flt(found.actual_qty) - before, 4)
		self.assertEqual((flt(found.ordered_qty), flt(found.indented_qty)), (0, 0))
		self.assertEqual(frappe.get_all("Purchase Taxes and Charges", filters={"parent": receipt}), [])

	def test_what_was_not_found_stays_to_be_bought(self):
		request = self.plain_request(4)
		self.came(self.bought(request, quantity=3))
		self.assertEqual(self.groups(self.buyer)["order"]["count"], 1)
		again = self.purchase(request)
		self.assertEqual([flt(row.qty) for row in again.items], [1])

	def test_more_than_was_asked_for_is_said_before_erpnext_refuses_it(self):
		frappe.db.set_single_value("Buying Settings", "over_order_allowance", 0)
		request = self.plain_request(4)
		line = {"item_code": self.item, "material_request": request, "warehouse": self.shop}

		def told():
			return as_user(self.buyer, guided.banner, PO, None, erp.COMPANY, [line], None, MARKET)["task"][
				"help"
			]

		self.assertTrue(any("add a new row with the same goods for the rest" in words for words in told()))
		# The way that is named works: the asked four on their line, six more on a line of their own.
		order = self.purchase(request)
		order.items[0].rate = 12
		order.append(
			"items",
			{
				"item_code": self.item,
				"qty": 6,
				"rate": 12,
				"warehouse": self.shop,
				"schedule_date": nowdate(),
			},
		)
		as_user(self.buyer, order.insert)
		as_user(self.buyer, order.submit)
		self.assertEqual(flt(frappe.db.get_value(MR, request, "per_ordered")), 100)
		frappe.db.set_single_value("Buying Settings", "over_order_allowance", 10)
		self.assertFalse(any("add a new row" in words for words in told()))


class TestTheCashBill(MarketCase):
	def test_accounts_write_it_paid_from_the_cash_box(self):
		receipt = self.came(self.bought(self.plain_request(4)))
		[row] = self.groups(self.accounts)["bills"]["rows"]
		self.assertEqual(row["title"], f"Write down the bill of {MARKET}")
		self.assertEqual((row["action"]["method"], row["action"]["name"]), (bills.MAKE_BILL, receipt))
		self.assertIn(f"4 {X} Claw Hammer", row["line"])

		cash = bills.cash_account(erp.COMPANY)
		if not cash:
			cash = frappe.db.get_value(
				"Account", {"company": erp.COMPANY, "account_type": "Cash", "is_group": 0}
			)
			frappe.db.set_value("Company", erp.COMPANY, "default_cash_account", cash)
			frappe.clear_document_cache("Company", erp.COMPANY)
		bill = as_user(self.accounts, bills.bill_for, receipt)
		self.assertEqual((bill.is_paid, bill.cash_bank_account, bill.taxes), (1, cash, []))
		self.assertEqual(flt(bill.paid_amount), 48)
		line = {"item_code": self.item, "purchase_receipt": receipt}
		task = as_user(self.accounts, guided.banner, bills.BILL, None, erp.COMPANY, [line], None, MARKET)[
			"task"
		]
		self.assertEqual(task["title"], "Check the prices against the cash bill, then save")
		as_user(self.accounts, bill.insert)
		task = self.banner(self.accounts, bills.BILL, bill.name)["task"]
		self.assertEqual((task["action"]["kind"], task["action"]["label"]), ("submit", "Book the bill"))
		self.assertIn(cash, task["action"]["does"])
		# A cash bill has no number of a supplier's, and none is asked for.
		self.assertNotIn("Supplier Invoice No", task["why"])
		as_user(self.accounts, bill.submit)

		groups = self.groups(self.accounts)
		self.assertNotIn("bills", groups)
		self.assertNotIn("pay", groups)
		self.assertEqual(flt(frappe.db.get_value(bills.BILL, bill.name, "outstanding_amount")), 0)
		task = self.banner(self.accounts, bills.BILL, bill.name)["task"]
		self.assertEqual(task["title"], "This bill is paid")
		left = frappe.db.get_value(
			"GL Entry", {"voucher_no": bill.name, "account": cash, "is_cancelled": 0}, "credit"
		)
		self.assertEqual(flt(left), 48)

	def test_a_company_without_a_cash_box_gets_a_bill_to_pay(self):
		receipt = self.came(self.bought(self.plain_request(4)))
		frappe.db.set_value("Company", erp.COMPANY, "default_cash_account", None)
		frappe.db.delete("Mode of Payment Account", {"parent": "Cash", "company": erp.COMPANY})
		frappe.clear_document_cache("Company", erp.COMPANY)
		bill = as_user(self.accounts, bills.bill_for, receipt)
		self.assertFalse(bill.is_paid)
		self.assertEqual(bill.taxes, [])

	def test_tax_lines_on_a_cash_bill_are_said(self):
		form = frappe._dict(taxed=True, supplier=MARKET)
		self.assertIn("A cash bill that is no VAT invoice has none", market.taxed_words(form))
		self.assertIsNone(market.taxed_words(frappe._dict(taxed=False, supplier=MARKET)))
		self.assertIsNone(market.taxed_words(frappe._dict(taxed=True, supplier=supplier())))

	def test_the_receipt_has_no_tax_either(self):
		order = self.bought(self.plain_request(2))
		receipt = as_user(self.keeper, market.receipt_from, order)
		self.assertEqual((receipt.doctype, receipt.taxes), (PR, []))
		self.assertTrue(receipt.get_onload("cetech_without_tax"))
