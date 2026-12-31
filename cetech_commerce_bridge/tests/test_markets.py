# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Markets: each store takes its company, currency, price lists, warehouses and tax from its market.

Two markets on one site prove it: one in the tests' own company and currency, one in a second test
company with another currency, each with a store of its own. Orders, stock and prices of each store
take their own. A store whose currencies do not agree stops for a person; nothing is converted.

No store is reached and no real order is read: the stores and orders here are stand-ins. The only
ERPNext accounts and tax records made are the tests' own, in the tests' own two companies.
"""

import json
from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import (
	make_attribute,
	make_family,
	make_group,
	make_instance,
	make_item,
	make_mapping,
	make_model,
	make_sku,
	make_system,
)

from cetech_commerce_bridge.markets import (
	market_problem,
	market_tax,
	order_problem,
	store_values,
	tax_template_of,
)
from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_store_connection import GET, KEY, SECRET, Answer, shop
from cetech_commerce_bridge.woocommerce.client import Answer as StoreAnswer
from cetech_commerce_bridge.woocommerce.connection import test_connection as try_connection
from cetech_commerce_bridge.woocommerce.orders import (
	MADE,
	NEEDS_A_PERSON,
	ORDER,
	make_sales_order,
	read_orders,
)
from cetech_commerce_bridge.woocommerce.prices import PRICE, SALE, queue_prices
from cetech_commerce_bridge.woocommerce.stock import STOCK, queue_stock

CONNECTION = "Bridge Store Connection"
MARKET = "Bridge Market"
MODEL = "PIM Product Model"
SECOND = "_Bridge Market Test Company"
SECOND_ABBR = "BMT"


def second_currency():
	"""The second test company's currency: never the first's, so that a mix-up shows."""
	return "USD" if erp.currency() != "USD" else "EUR"


def second_company():
	"""A second company of the tests' own, keeping its accounts in another currency than the first."""
	erp.test_company()
	if not frappe.db.exists("Company", SECOND):
		currency = second_currency()
		frappe.db.set_value("Currency", currency, "enabled", 1)
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": SECOND,
				"abbr": SECOND_ABBR,
				"default_currency": currency,
				"country": "Ghana" if frappe.db.exists("Country", "Ghana") else None,
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)
	return SECOND


def warehouse_of(company, abbr, name):
	full = f"{name} - {abbr}"
	if not frappe.db.exists("Warehouse", full):
		frappe.get_doc({"doctype": "Warehouse", "warehouse_name": name, "company": company}).insert(
			ignore_permissions=True
		)
	return full


def account_of(company, abbr, name, account_type):
	full = f"{name} - {abbr}"
	if not frappe.db.exists("Account", full):
		root_type = "Liability" if account_type == "Tax" else "Income"
		parent = frappe.db.get_value(
			"Account",
			{"company": company, "is_group": 1, "root_type": root_type},
			"name",
			order_by="lft desc",
		)
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": name,
				"company": company,
				"parent_account": parent,
				"account_type": account_type,
				"is_group": 0,
			}
		).insert(ignore_permissions=True)
	return full


def price_list(name, currency):
	if not frappe.db.exists("Price List", name):
		frappe.get_doc(
			{"doctype": "Price List", "price_list_name": name, "selling": 1, "currency": currency}
		).insert(ignore_permissions=True)
	return name


def tax_template(title, rate, inclusive):
	"""A sales tax template of the tests' own company: one tax on the net total."""
	doc = frappe.get_doc(
		{
			"doctype": "Sales Taxes and Charges Template",
			"title": title,
			"company": erp.COMPANY,
			"taxes": [
				{
					"charge_type": "On Net Total",
					"account_head": erp.account("Bridge Market Sales Tax", "Tax"),
					"description": "Sales tax (test)",
					"rate": rate,
					"included_in_print_rate": 1 if inclusive else 0,
				}
			],
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def store_order(number, currency, product_id, email, line="228.75", **amounts):
	"""A paid store order as WooCommerce answers for it: one line, the amounts in the order's currency.

	With `paid_on` another currency than the order's, it is shaped as on the staging shop when its
	currency switcher (WOOCS 1.5.7.1, read in its code there) let the customer pay in a second
	currency: the order's currency is the one paid in, every amount is in it, and the plugin's three
	fields are in meta_data, with the store's main currency as the base.
	"""
	base = amounts.pop("base", None)
	record = {
		"id": number,
		"number": str(number),
		"status": "processing",
		"currency": currency,
		"date_created_gmt": "2026-11-28T08:00:00",
		"date_paid_gmt": "2026-11-28T08:01:00",
		"total": amounts.pop("total", line),
		"shipping_total": amounts.pop("shipping_total", "0.00"),
		"total_tax": amounts.pop("total_tax", "0.00"),
		"discount_total": "0.00",
		"payment_method": "cod",
		"payment_method_title": "Cash on delivery",
		"transaction_id": "",
		"billing": {"first_name": "Kofi", "last_name": "Test", "email": email, "phone": ""},
		"line_items": [
			{
				"name": "Market Drill",
				"product_id": product_id,
				"variation_id": 0,
				"quantity": 1,
				"subtotal": line,
				"total": line,
				"price": float(line),
				"sku": "",
			}
		],
	}
	if base and base != currency:
		record["meta_data"] = [
			{"id": 1, "key": "_woocs_order_rate", "value": "11.4376850128174"},
			{"id": 2, "key": "_woocs_order_base_currency", "value": base},
			{"id": 3, "key": "_woocs_order_currency_changed_mannualy", "value": "0"},
		]
	return record


class Shop:
	def __init__(self, orders):
		self.orders = orders

	def get(self, path, params=None):
		return StoreAnswer(data=self.orders, total=len(self.orders), pages=1)


class MarketCase(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		erp.test_company()
		erp.selling_setup()
		second_company()
		frappe.db.commit()
		erp.leave_no_tax_behind(cls)

	def setUp(self):
		super().setUp()
		self.home, self.away = erp.currency(), second_currency()
		system = make_system("market_shop", "Market Shop")
		self.ghana_store = make_instance(
			"market_ghana", "Market Ghana Store", system.name, base_url="https://ghana.example.com"
		).name
		self.training_store = make_instance(
			"market_training", "Market Training Store", system.name, base_url="https://training.example.com"
		).name
		self.ghana_orders = erp.warehouse("Market Ghana Orders")
		self.ghana_stock = erp.warehouse("Market Ghana Stock")
		self.training_orders = warehouse_of(SECOND, SECOND_ABBR, "Market Training Orders")
		self.training_stock = warehouse_of(SECOND, SECOND_ABBR, "Market Training Stock")
		self.ghana = self.market(
			"Ghana (test)",
			currency=self.home,
			order_company=erp.COMPANY,
			order_warehouse=self.ghana_orders,
			stock_warehouses=[{"warehouse": self.ghana_stock}],
			store_price_list=price_list("_Bridge Market Ghana", self.home),
			sale_price_list=price_list("_Bridge Market Ghana Sale", self.home),
			delivery_account=erp.account("Bridge Market Ghana Delivery", "Chargeable"),
			tax_account=erp.account("Bridge Market Ghana Tax", "Tax"),
		)
		self.training = self.market(
			"Training (test)",
			currency=self.away,
			language="fr",
			order_company=SECOND,
			order_warehouse=self.training_orders,
			stock_warehouses=[{"warehouse": self.training_stock}],
			store_price_list=price_list("_Bridge Market Training", self.away),
			delivery_account=account_of(SECOND, SECOND_ABBR, "Bridge Market Training Delivery", "Chargeable"),
			tax_account=account_of(SECOND, SECOND_ABBR, "Bridge Market Training Tax", "Tax"),
		)
		self.ghana_connection = self.connect(self.ghana_store, self.home, self.ghana)
		self.training_connection = self.connect(self.training_store, self.away, self.training)
		group = make_group("market_group", "Market")
		size = make_attribute("market_size", "Size", group.name, "Text")
		family = make_family("market_tools", "Market Tools", [{"attribute": size.name}]).name
		model = make_model("market_drill", "Market Drill", family, no_manufacturer_model=1).name
		self.item = make_item("MKT-DRILL", item_name="Market Drill").name
		make_sku(model, self.item)
		make_mapping(self.ghana_store, MODEL, model, "701", entity_type="product")
		make_mapping(self.training_store, MODEL, model, "801", entity_type="product")

	def market(self, name, **values):
		doc = frappe.get_doc({"doctype": MARKET, "market_name": name, "country": "Ghana", **values})
		doc.insert(ignore_permissions=True)
		return doc.name

	def connect(self, store, main_currency, market=None, **values):
		"""A store's connection as a connection test leaves it: the store's main currency known.
		Its orders are read from 1 Jan 2026 (no orders are read without that day)."""
		doc = frappe.get_doc(
			{"doctype": CONNECTION, "external_instance": store, "drafts_from": "2026-01-01", **values}
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			CONNECTION,
			doc.name,
			{
				"store_currency": main_currency,
				"store_main_currency": main_currency,
				"last_test_result": "Works",
			},
		)
		if market:
			doc.reload()
			doc.market = market
			doc.save(ignore_permissions=True)
		return doc.name

	def order(self, store, number, currency, product, email, **amounts):
		read_orders(
			store, client=Shop([store_order(number, currency, product, email, **amounts)]), commit=False
		)
		return f"{store}-o-{number}"

	def state(self, name):
		return frappe.db.get_value(ORDER, name, ["intake_state", "problem", "sales_order"], as_dict=True)


class TestWhatAStoreUses(MarketCase):
	def test_a_store_with_no_market_uses_its_own_connection_as_before(self):
		system = frappe.db.get_value("PIM External Instance", self.ghana_store, "external_system")
		store = make_instance(
			"market_none", "Market None Store", system, base_url="https://none.example.com"
		).name
		own = erp.warehouse("Market Own Stock")
		self.connect(
			store,
			self.away,
			order_company=erp.COMPANY,
			order_warehouse=own,
			order_price_list=erp.PRICE_LIST,
			store_price_list=erp.PRICE_LIST,
			stock_warehouses=[{"warehouse": own}],
		)
		values = store_values(store)
		self.assertEqual(
			(values.order_company, values.order_warehouse, values.order_price_list, values.store_price_list),
			(erp.COMPANY, own, erp.PRICE_LIST, erp.PRICE_LIST),
		)
		self.assertEqual(values.stock_warehouses, [own])
		self.assertEqual(values.store_currency, self.away)
		self.assertIsNone(values.market)
		self.assertIsNone(values.sales_tax_template)
		self.assertNotIn("consumer_key", values)
		self.assertIsNone(market_problem(store))
		self.assertEqual(store_values(store, "stock_warehouses"), [own])
		self.assertEqual(store_values(store, ["store_price_list", "sale_price_list"]), (erp.PRICE_LIST, None))

	def test_each_store_takes_its_own_markets_settings_and_none_of_its_connections(self):
		doc = frappe.get_doc(CONNECTION, self.ghana_connection)
		doc.order_company = SECOND
		doc.order_warehouse = self.training_orders
		doc.store_price_list = erp.PRICE_LIST
		doc.set("stock_warehouses", [{"warehouse": self.training_stock}])
		doc.save(ignore_permissions=True)
		ghana = store_values(self.ghana_store)
		training = store_values(self.training_store)
		self.assertEqual(
			(ghana.order_company, ghana.order_warehouse, ghana.currency, ghana.language),
			(erp.COMPANY, self.ghana_orders, self.home, "en"),
		)
		self.assertEqual(ghana.stock_warehouses, [self.ghana_stock])
		self.assertEqual(
			(ghana.store_price_list, ghana.order_price_list, ghana.sale_price_list),
			("_Bridge Market Ghana", "_Bridge Market Ghana", "_Bridge Market Ghana Sale"),
		)
		self.assertEqual(
			(training.order_company, training.order_warehouse, training.currency, training.language),
			(SECOND, self.training_orders, self.away, "fr"),
		)
		self.assertEqual(training.stock_warehouses, [self.training_stock])
		self.assertIsNone(training.sale_price_list)
		self.assertIsNone(market_problem(self.ghana_store))
		self.assertIsNone(market_problem(self.training_store))

	def test_nobody_reads_the_stores_key_through_it(self):
		self.assertNotIn("consumer_secret", store_values(self.training_store))
		self.assertIsNone(store_values("no such store"))
		self.assertEqual(store_values("no such store", ["order_company", "currency"]), (None, None))


class TestOrdersOfTwoMarkets(MarketCase):
	def test_each_stores_orders_go_to_its_own_company_warehouse_and_price_list(self):
		ghana = self.order(self.ghana_store, 5001, self.home, 701, "ghana.buyer@example.com", line="250.00")
		training = self.order(
			self.training_store, 6001, self.away, 801, "training.buyer@example.com", line="20.00"
		)
		self.assertEqual(make_sales_order(ghana), MADE, self.state(ghana).problem)
		self.assertEqual(make_sales_order(training), MADE, self.state(training).problem)
		for name, company, warehouse, prices, currency, total in (
			(ghana, erp.COMPANY, self.ghana_orders, "_Bridge Market Ghana", self.home, 250),
			(training, SECOND, self.training_orders, "_Bridge Market Training", self.away, 20),
		):
			sales_order = frappe.get_doc("Sales Order", self.state(name).sales_order)
			self.assertEqual(sales_order.docstatus, 0)
			self.assertEqual(
				(sales_order.company, sales_order.set_warehouse, sales_order.selling_price_list),
				(company, warehouse, prices),
			)
			self.assertEqual((sales_order.currency, sales_order.conversion_rate), (currency, 1))
			self.assertEqual({row.warehouse for row in sales_order.items}, {warehouse})
			self.assertEqual((sales_order.items[0].item_code, sales_order.grand_total), (self.item, total))

	def test_delivery_and_tax_go_to_the_markets_own_accounts(self):
		name = self.order(
			self.training_store,
			6002,
			self.away,
			801,
			"training.charges@example.com",
			line="20.00",
			total="35.00",
			shipping_total="10.00",
			total_tax="5.00",
		)
		self.assertEqual(make_sales_order(name), MADE, self.state(name).problem)
		sales_order = frappe.get_doc("Sales Order", self.state(name).sales_order)
		self.assertEqual(
			[(row.account_head, row.tax_amount) for row in sales_order.taxes],
			[
				(f"Bridge Market Training Delivery - {SECOND_ABBR}", 10),
				(f"Bridge Market Training Tax - {SECOND_ABBR}", 5),
			],
		)
		self.assertFalse(sales_order.taxes_and_charges)
		self.assertEqual(sales_order.grand_total, 35)

	def test_the_markets_tax_template_works_out_tax_inside_the_stores_price(self):
		template = tax_template("_Bridge Market VAT inclusive", 15, inclusive=True)
		frappe.db.set_value(MARKET, self.ghana, "sales_tax_template", template)
		name = self.order(self.ghana_store, 5002, self.home, 701, "ghana.vat@example.com", line="230.00")
		self.assertEqual(make_sales_order(name), MADE, self.state(name).problem)
		sales_order = frappe.get_doc("Sales Order", self.state(name).sales_order)
		self.assertEqual(sales_order.taxes_and_charges, template)
		self.assertEqual(
			[row.account_head for row in sales_order.taxes], [f"Bridge Market Sales Tax - {erp.ABBR}"]
		)
		self.assertAlmostEqual(sales_order.taxes[0].tax_amount, 30, places=2)
		self.assertEqual(sales_order.grand_total, 230)

	def test_a_store_without_a_market_takes_its_companys_tax_inside_the_price(self):
		"""Until 31 Dec 2026 such an order was booked without its tax, and nothing said so."""
		erp.no_tax_inside_the_price()
		self.assertIsNone(tax_template_of(frappe._dict(order_company=erp.COMPANY)))
		inside = tax_template("_Bridge Market VAT of the company", 20, inclusive=True)
		tax_template("_Bridge Market VAT of the desk", 20, inclusive=False)
		settings = frappe._dict(order_company=erp.COMPANY, sales_tax_template=None, market=None)
		self.assertEqual(tax_template_of(settings), inside)
		# A market with an empty box was left empty by somebody: sales abroad, for instance.
		self.assertIsNone(tax_template_of(frappe._dict(settings, market=self.ghana)))
		self.assertEqual(market_tax(settings, frappe._dict(total_tax=15), []), {})
		put_on = market_tax(settings, frappe._dict(total_tax=0), [{"tax_amount": 15}])
		self.assertEqual(put_on["taxes_and_charges"], inside)
		self.assertEqual([row.get("rate") for row in put_on["taxes"]], [None, 20])
		# Two of them: nobody can say which, so none is guessed.
		tax_template("_Bridge Market VAT of the company, second", 5, inclusive=True)
		self.assertIsNone(tax_template_of(settings))

	def test_a_company_whose_tax_is_switched_off_still_gets_its_orders(self):
		template = tax_template("_Bridge Market VAT switched off", 15, inclusive=True)
		frappe.db.set_value(MARKET, self.ghana, "sales_tax_template", template)
		frappe.db.set_value("Sales Taxes and Charges Template", template, "disabled", 1)
		name = self.order(self.ghana_store, 5012, self.home, 701, "ghana.off@example.com", line="230.00")
		self.assertEqual(make_sales_order(name), MADE, self.state(name).problem)
		sales_order = frappe.get_doc("Sales Order", self.state(name).sales_order)
		self.assertEqual((sales_order.grand_total, sales_order.net_total, sales_order.taxes), (230, 230, []))

	def test_a_market_without_a_tax_template_says_that_its_orders_get_no_tax(self):
		template = tax_template("_Bridge Market VAT to choose", 15, inclusive=True)
		market = frappe.get_doc(MARKET, self.ghana)
		frappe.clear_messages()
		market.sales_tax_template = template
		market.save()
		self.assertFalse(frappe.get_message_log())
		market.sales_tax_template = None
		market.save()
		said = " ".join(str(row.get("message")) for row in frappe.get_message_log())
		self.assertIn("booked without sales tax", said)
		self.assertIn(template, said)

	def test_a_tax_that_would_change_the_stores_total_makes_the_order_wait(self):
		template = tax_template("_Bridge Market VAT on top", 15, inclusive=False)
		frappe.db.set_value(MARKET, self.ghana, "sales_tax_template", template)
		name = self.order(self.ghana_store, 5003, self.home, 701, "ghana.ontop@example.com", line="200.00")
		self.assertEqual(make_sales_order(name), NEEDS_A_PERSON)
		state = self.state(name)
		# Money with two figures after the point and its currency (check of 30 Nov 2026, wording 11).
		self.assertIn(f"The Sales Order's total is 230.00 {self.home}", state.problem)
		self.assertIn(f"the store accepted 200.00 {self.home}.", state.problem)
		self.assertEqual(frappe.db.get_value(ORDER, name, "total"), 200)

	def test_a_template_is_not_used_when_the_store_charged_tax_itself(self):
		template = tax_template("_Bridge Market VAT unused", 15, inclusive=False)
		frappe.db.set_value(MARKET, self.ghana, "sales_tax_template", template)
		name = self.order(
			self.ghana_store,
			5004,
			self.home,
			701,
			"ghana.taxed@example.com",
			line="200.00",
			total="215.00",
			total_tax="15.00",
		)
		self.assertEqual(make_sales_order(name), MADE, self.state(name).problem)
		sales_order = frappe.get_doc("Sales Order", self.state(name).sales_order)
		self.assertEqual(
			[(row.charge_type, row.account_head) for row in sales_order.taxes],
			[("Actual", f"Bridge Market Ghana Tax - {erp.ABBR}")],
		)
		self.assertFalse(sales_order.taxes_and_charges)


class TestStockAndPricesOfTwoMarkets(MarketCase):
	def test_each_store_shows_the_stock_of_its_own_markets_warehouses(self):
		erp.stock(self.item, self.ghana_stock, 30)
		erp.stock(self.item, self.training_stock, 7)
		erp.stock(self.item, self.ghana_orders, 1000)
		for store, number, figure in ((self.ghana_store, 701, 30), (self.training_store, 801, 7)):
			counts = queue_stock(store, commit=False)
			self.assertEqual(counts["listed"], 1, store)
			payload = json.loads(self.changes(store, STOCK)[0].payload)
			self.assertEqual((payload["path"], payload["stock_quantity"]), (f"products/{number}", figure))

	def test_each_store_gets_the_prices_of_its_own_markets_lists(self):
		self.price(self.item, "_Bridge Market Ghana", 120)
		self.price(self.item, "_Bridge Market Ghana Sale", 99)
		self.price(self.item, "_Bridge Market Training", 10.5)
		self.price(self.item, erp.PRICE_LIST, 999)
		frappe.db.set_value(CONNECTION, self.training_connection, "store_price_list", erp.PRICE_LIST)
		for store, number, price in ((self.ghana_store, 701, "120.00"), (self.training_store, 801, "10.50")):
			queue_prices(store, commit=False)
			payload = json.loads(self.changes(store, PRICE)[0].payload)
			self.assertEqual((payload["path"], payload["regular_price"]), (f"products/{number}", price))
		self.assertEqual(json.loads(self.changes(self.ghana_store, SALE)[0].payload)["sale_price"], "99.00")
		self.assertEqual(self.changes(self.training_store, SALE), [])

	def price(self, item, price_list_name, rate):
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item,
				"price_list": price_list_name,
				"price_list_rate": rate,
			}
		).insert(ignore_permissions=True)

	def changes(self, store, operation):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": store, "operation": operation},
			fields=["name", "payload"],
			order_by="creation asc",
		)


class TestCurrenciesThatDoNotAgree(MarketCase):
	def test_a_store_whose_main_currency_is_not_its_markets_stops_everything(self):
		frappe.db.set_value(
			CONNECTION, self.training_connection, {"store_main_currency": self.home, "sending_allowed": 1}
		)
		problem = market_problem(self.training_store)
		self.assertIn(f"main currency is {self.home}", problem)
		self.assertIn(f"Training (test) is in {self.away}", problem)
		name = self.order(self.training_store, 6101, self.home, 801, "mismatch@example.com")
		self.assertEqual(make_sales_order(name), NEEDS_A_PERSON)
		self.assertEqual(self.state(name).problem, problem)
		self.assertIsNone(self.state(name).sales_order)
		erp.stock(self.item, self.training_stock, 7)
		frappe.db.set_value(CONNECTION, self.training_connection, {"send_stock": 1, "send_prices": 1})
		self.assertEqual(queue_stock(self.training_store, commit=False)["listed"], 0)
		self.assertEqual(
			frappe.db.get_value(CONNECTION, self.training_connection, "last_stock_note"), problem
		)
		self.assertEqual(queue_prices(self.training_store, commit=False)["listed"], 0)
		self.assertEqual(
			frappe.db.get_value(CONNECTION, self.training_connection, "last_prices_note"), problem
		)
		self.assertFalse(frappe.db.exists(CHANGE, {"external_instance": self.training_store}))

	def test_a_store_that_is_only_read_goes_by_the_currency_of_each_order(self):
		"""One shop keeps its prices in one currency and lets some customers pay in the market's (27 Dec 2026)."""
		frappe.db.set_value(CONNECTION, self.training_connection, "store_main_currency", self.home)
		paid_here = self.order(
			self.training_store, 6111, self.away, 801, "reads.a@example.com", base=self.home
		)
		self.assertEqual(make_sales_order(paid_here), MADE, self.state(paid_here).problem)
		draft = frappe.get_doc("Sales Order", self.state(paid_here).sales_order)
		self.assertEqual((draft.company, draft.currency, draft.conversion_rate), (SECOND, self.away, 1))
		elsewhere = self.order(self.training_store, 6112, self.home, 801, "reads.b@example.com")
		self.assertEqual(make_sales_order(elsewhere), NEEDS_A_PERSON)
		self.assertIn(
			f"paid in {self.home}, but this store's market, Training (test), is in {self.away}",
			self.state(elsewhere).problem,
		)
		self.assertIsNone(self.state(elsewhere).sales_order)
		# A price does not say its currency, so nothing is worked out for the store.
		self.assertIn(f"main currency is {self.home}", market_problem(self.training_store))
		frappe.db.set_value(CONNECTION, self.training_connection, "send_prices", 1)
		self.assertEqual(queue_prices(self.training_store, commit=False)["listed"], 0)

	def test_such_a_store_can_be_saved_and_its_market_too_until_sending_is_allowed(self):
		doc = frappe.get_doc(CONNECTION, self.ghana_connection)
		doc.market = self.training
		doc.save(ignore_permissions=True)
		market = frappe.get_doc(MARKET, self.training)
		market.tax_account = None
		market.save(ignore_permissions=True)
		doc.reload()
		doc.update({"key_access": "Read and Write", "sending_allowed": 1})
		with self.assertRaisesRegex(frappe.ValidationError, "untick Sending to This Store Is Allowed"):
			doc.save(ignore_permissions=True)

	def test_an_order_paid_in_the_second_currency_waits_and_nothing_is_converted(self):
		name = self.order(self.training_store, 6201, self.home, 801, "switcher@example.com", base=self.away)
		record = json.loads(frappe.db.get_value(ORDER, name, "store_record"))
		self.assertIn("_woocs_order_rate", {field["key"] for field in record["meta_data"]})
		self.assertEqual(frappe.db.get_value(ORDER, name, "currency"), self.home)
		self.assertEqual(make_sales_order(name), NEEDS_A_PERSON)
		state = self.state(name)
		self.assertIn(f"paid in {self.home}", state.problem)
		self.assertIn(f"main currency is {self.away}", state.problem)
		self.assertIn("converts nothing", state.problem)
		self.assertIsNone(state.sales_order)
		self.assertEqual(frappe.db.get_value(ORDER, name, "total"), 228.75)
		self.assertFalse(frappe.db.exists("Sales Order", {"po_no": "Store order 6201"}))

	def test_the_same_order_in_the_markets_currency_goes(self):
		name = self.order(self.training_store, 6202, self.away, 801, "paid.main@example.com", base=self.away)
		self.assertIsNone(order_problem(frappe.get_doc(ORDER, name)))
		self.assertEqual(make_sales_order(name), MADE, self.state(name).problem)

	def test_a_store_with_no_market_stops_an_order_in_another_currency_than_its_companys(self):
		# Without this, ERPNext would make the draft at a rate it fetches from the internet.
		frappe.db.set_value(
			CONNECTION,
			self.ghana_connection,
			{"market": None, "order_company": erp.COMPANY, "order_warehouse": self.ghana_orders},
		)
		name = self.order(self.ghana_store, 6301, self.away, 701, "no.market@example.com")
		self.assertEqual(make_sales_order(name), NEEDS_A_PERSON)
		state = self.state(name)
		self.assertIn(f"paid in {self.away}", state.problem)
		self.assertIn(f"kept in {self.home}", state.problem)
		self.assertIn("converts nothing", state.problem)
		self.assertIsNone(state.sales_order)
		same = self.order(self.ghana_store, 6302, self.home, 701, "no.market.home@example.com")
		self.assertIsNone(order_problem(frappe.get_doc(ORDER, same)))

	def test_a_store_whose_main_currency_is_not_known_waits_for_a_test(self):
		frappe.db.set_value(CONNECTION, self.ghana_connection, "store_main_currency", None)
		self.assertIn(
			"A System Manager or PIM Manager presses Test the connection", market_problem(self.ghana_store)
		)

	def test_a_price_list_that_changed_currency_stops_the_markets_stores(self):
		frappe.db.set_value("Price List", "_Bridge Market Ghana", "currency", self.away)
		problem = market_problem(self.ghana_store)
		self.assertIn("_Bridge Market Ghana", problem)
		self.assertIn(f"is in {self.away}", problem)
		frappe.db.set_value(CONNECTION, self.ghana_connection, "send_prices", 1)
		self.price_and_queue()
		self.assertEqual(frappe.db.get_value(CONNECTION, self.ghana_connection, "last_prices_note"), problem)

	def price_and_queue(self):
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": self.item,
				"price_list": "_Bridge Market Ghana",
				"price_list_rate": 5,
			}
		).insert(ignore_permissions=True)
		self.assertEqual(queue_prices(self.ghana_store, commit=False)["listed"], 0)

	def test_a_connection_may_not_name_a_market_in_another_currency(self):
		frappe.db.set_value(
			CONNECTION, self.ghana_connection, {"key_access": "Read and Write", "sending_allowed": 1}
		)
		doc = frappe.get_doc(CONNECTION, self.ghana_connection)
		doc.market = self.training
		with self.assertRaises(frappe.ValidationError) as caught:
			doc.save(ignore_permissions=True)
		self.assertIn(f"main currency is {self.home}", str(caught.exception))
		self.assertIn("leave Market empty", str(caught.exception))


class TestTheMarketsOwnChecks(MarketCase):
	def test_a_market_in_another_currency_than_its_companys_is_refused(self):
		with self.assertRaises(frappe.ValidationError) as caught:
			self.market(
				"Mixed (test)",
				currency=self.away,
				order_company=erp.COMPANY,
				order_warehouse=self.ghana_orders,
			)
		self.assertIn("converts nothing", str(caught.exception))

	def test_a_price_list_in_another_currency_is_refused(self):
		with self.assertRaises(frappe.ValidationError) as caught:
			self.market(
				"Wrong list (test)",
				currency=self.home,
				order_company=erp.COMPANY,
				order_warehouse=self.ghana_orders,
				store_price_list="_Bridge Market Training",
			)
		self.assertIn("A System Manager chooses a price list in", str(caught.exception))

	def test_records_of_another_company_are_refused(self):
		for field, value in (
			("order_warehouse", self.training_orders),
			("stock_warehouses", [{"warehouse": self.training_stock}]),
			("tax_account", f"Bridge Market Training Tax - {SECOND_ABBR}"),
		):
			values = {"order_warehouse": self.ghana_orders, field: value}
			with self.subTest(field=field), self.assertRaises(frappe.ValidationError) as caught:
				self.market(f"Other company {field}", currency=self.home, order_company=erp.COMPANY, **values)
			self.assertIn(f"belongs to another company than {erp.COMPANY}", str(caught.exception))

	def test_the_sale_list_is_a_second_list(self):
		doc = frappe.get_doc(MARKET, self.ghana)
		doc.sale_price_list = doc.store_price_list
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_a_markets_currency_cannot_leave_its_stores_behind(self):
		doc = frappe.get_doc(MARKET, self.training)
		doc.order_company = erp.COMPANY
		doc.currency = self.home
		doc.order_warehouse = self.ghana_orders
		doc.set("stock_warehouses", [])
		doc.store_price_list = None
		doc.delivery_account = doc.tax_account = None
		with self.assertRaises(frappe.ValidationError) as caught:
			doc.save(ignore_permissions=True)
		# The store by its name, not its code (check of 30 Nov 2026, wording 8).
		self.assertIn("Market Training Store", str(caught.exception))
		self.assertNotIn(f"store {self.training_store} ", str(caught.exception))
		self.assertIn(f"keep the market's currency, {self.away}", str(caught.exception))

	def test_a_market_saved_for_another_reason_says_which_store_is_in_another_currency(self):
		"""Removing its tax template, say, while a store of it has another main currency (check, 5.x)."""
		frappe.db.set_value(
			CONNECTION, self.training_connection, {"store_main_currency": self.home, "sending_allowed": 1}
		)
		doc = frappe.get_doc(MARKET, self.training)
		doc.tax_account = None
		with self.assertRaises(frappe.ValidationError) as caught:
			doc.save(ignore_permissions=True)
		said = str(caught.exception)
		self.assertIn(
			f"The store Market Training Store of this market sells in {self.home}, not in the market's {self.away}",
			said,
		)
		self.assertIn("a System Manager chooses a market in", said)
		self.assertNotIn("keep the market's currency", said)

	def test_a_group_list_in_another_currency_than_the_markets_is_refused(self):
		"""With a market, the market's currency is the store's (check of 30 Nov 2026, 3.8)."""
		frappe.db.set_value(CONNECTION, self.ghana_connection, "store_main_currency", None)
		doc = frappe.get_doc(CONNECTION, self.ghana_connection)
		doc.append(
			"b2bking_groups",
			{"group_number": 49242, "group_name": "Wholesaler", "price_list": "_Bridge Market Training"},
		)
		with self.assertRaises(frappe.ValidationError) as caught:
			doc.save(ignore_permissions=True)
		self.assertIn(f"is in {self.away}, but the store sells in {self.home}", str(caught.exception))
		# The market's list for the store's normal prices is the store's normal list.
		doc = frappe.get_doc(CONNECTION, self.ghana_connection)
		doc.append(
			"b2bking_groups",
			{"group_number": 49242, "group_name": "Wholesaler", "price_list": "_Bridge Market Ghana"},
		)
		with self.assertRaises(frappe.ValidationError) as caught:
			doc.save(ignore_permissions=True)
		self.assertIn("same price list as the store's normal prices", str(caught.exception))

	def test_with_a_market_the_connection_needs_no_company_or_price_list_of_its_own(self):
		doc = frappe.get_doc(CONNECTION, self.ghana_connection)
		doc.read_orders_hourly = 1
		doc.send_prices = 1
		doc.save(ignore_permissions=True)
		frappe.db.set_value(MARKET, self.training, "store_price_list", None)
		doc = frappe.get_doc(CONNECTION, self.training_connection)
		doc.send_prices = 1
		with self.assertRaises(frappe.ValidationError) as caught:
			doc.save(ignore_permissions=True)
		self.assertIn("on the market Training (test)", str(caught.exception))

	def test_a_payment_account_is_asked_for_the_market_s_company_from_the_first_save_on(self):
		# The company was read from the stored record, which names no market at the first save: an account of
		# another company went in then, and the connection could never be saved again (the walk of 26 Dec 2026).
		def cash(company):
			return frappe.db.get_value("Account", {"company": company, "account_type": "Cash", "is_group": 0})

		def with_market(market, company, **more):
			doc = frappe.get_doc(CONNECTION, self.ghana_connection)
			doc.update({"market": market, "make_payment_entries": 1, **more})
			doc.set("payment_accounts", [{"payment_method": "paystack", "account": cash(company)}])
			return doc

		frappe.db.set_value(CONNECTION, self.ghana_connection, "market", None)
		with self.assertRaises(frappe.ValidationError) as caught:
			with_market(self.ghana, SECOND).save(ignore_permissions=True)
		self.assertIn(f"belongs to another company than {erp.COMPANY}", str(caught.exception))
		doc = with_market(self.ghana, erp.COMPANY).save(ignore_permissions=True)
		doc.reload()
		doc.save(ignore_permissions=True)
		# A market of another company chosen later: its accounts are asked for at that very save.
		with self.assertRaises(frappe.ValidationError) as caught:
			with_market(self.training, erp.COMPANY, store_main_currency=self.away).save(
				ignore_permissions=True
			)
		self.assertIn(f"belongs to another company than {SECOND}", str(caught.exception))

	def test_who_may_change_a_market(self):
		meta = frappe.get_meta(MARKET)
		writers = {row.role for row in meta.permissions if row.write or row.create}
		readers = {row.role for row in meta.permissions if row.read}
		self.assertEqual(writers, {"System Manager"})
		self.assertEqual(readers, {"System Manager", "PIM Manager", "Sales Manager"})
		self.assertEqual(
			[(link.link_doctype, link.link_fieldname) for link in meta.links], [(CONNECTION, "market")]
		)


class TestTheStoresMainCurrency(PIMTestCase):
	def setUp(self):
		super().setUp()
		system = make_system("market_test_shop", "Market Test Shop")
		store = make_instance("market_test_store", "Market Test Store", system.name).name
		frappe.db.set_value("PIM External Instance", store, "base_url", "https://shop.example.com/")
		self.connection = (
			frappe.get_doc(
				{
					"doctype": CONNECTION,
					"external_instance": store,
					"consumer_key": KEY,
					"consumer_secret": SECRET,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def answers(self, main):
		answers = {
			"system_status": Answer(
				200, {"environment": {"version": "11.3.1"}, "settings": {"currency": "GHS"}}
			),
			"products": Answer(200, [{"id": 1}], {"X-WP-Total": "4635", "X-WP-TotalPages": "4635"}),
		}
		if main:
			answers["settings/general/woocommerce_currency"] = Answer(
				200, {"id": "woocommerce_currency", "label": "Currency", "value": main}
			)
		return answers

	def test_the_test_reads_the_main_currency_from_the_stores_own_settings(self):
		"""A currency switcher makes the status say the visitor's currency (GHS on staging);
		the store's own setting says the one its prices are kept in (USD)."""
		get = shop(self.answers("USD"))
		with patch(GET, get):
			self.assertEqual(try_connection(self.connection), "Works")
		row = frappe.db.get_value(
			CONNECTION, self.connection, ["store_currency", "store_main_currency"], as_dict=True
		)
		self.assertEqual((row.store_currency, row.store_main_currency), ("GHS", "USD"))
		asked = [
			call
			for call in get.calls
			if call["url"].endswith("/wp-json/wc/v3/settings/general/woocommerce_currency")
		]
		self.assertEqual([call["auth"] for call in asked], [(KEY, SECRET)])

	def test_a_store_that_will_not_say_leaves_it_unknown(self):
		with patch(GET, shop(self.answers(None))):
			self.assertEqual(try_connection(self.connection), "Works")
		self.assertIsNone(frappe.db.get_value(CONNECTION, self.connection, "store_main_currency"))

	def test_a_new_key_forgets_it(self):
		with patch(GET, shop(self.answers("USD"))):
			try_connection(self.connection)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.consumer_key = "ck_" + "4" * 40
		doc.save(ignore_permissions=True)
		self.assertIsNone(frappe.db.get_value(CONNECTION, self.connection, "store_main_currency"))
