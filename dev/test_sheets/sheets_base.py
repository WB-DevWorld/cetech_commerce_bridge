# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What the four test sheets share: a made-up company, four stand-in stores, products, logins.

Laptop sites only (a name ending in .localhost); `sheet_data.py` refuses any other. Nothing here
reaches a shop: every stand-in store has the address https://127.0.0.1:9, where nothing answers,
and no key. Where a sheet needs a store's answer, a stand-in gives it inside this script, in the
shape the store app reads (`StandInShop`). Only made-up customers, with addresses ending in
@sheets.test. See docs/test_sheets/README.md.
"""

import json
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import (
	make_family,
	make_instance,
	make_item,
	make_mapping,
	make_model,
	make_sku,
)
from frappe.utils import add_days, flt, getdate, nowdate

from cetech_commerce_bridge.woocommerce.client import Answer, ReadOnlyClient, StoreRefused
from cetech_commerce_bridge.woocommerce.orders import make_sales_order, read_orders

CONNECTION = "Bridge Store Connection"
ORDER = "Bridge Store Order"
CHANGE = "Bridge Outgoing Change"

HOME, AWAY = "GHS", "USD"
COMPANY, ABBR = "Sheets Company", "SHC"
MARKET_COMPANY, MARKET_ABBR = "Sheets Market Company", "SHM"
ORDERS_WAREHOUSE = f"Sheets Orders - {ABBR}"
MARKET_WAREHOUSE = f"Sheets Market Orders - {MARKET_ABBR}"
DELIVERY_ACCOUNT = f"Sheets Delivery Charges - {ABBR}"
TAX_ACCOUNT = f"Sheets Tax - {ABBR}"
MARKET_DELIVERY_ACCOUNT = f"Sheets Market Delivery - {MARKET_ABBR}"
MARKET_TAX_ACCOUNT = f"Sheets Market Tax - {MARKET_ABBR}"
TAX_INCLUDED = f"Sheets VAT Included - {MARKET_ABBR}"
TAX_ON_TOP = f"Sheets VAT On Top - {MARKET_ABBR}"

SELLING, SALE, WHOLESALE = "Sheets Selling", "Sheets Sale", "Sheets Wholesale"
WHOLESALE_USD, SELLING_USD, BUYING = "Sheets Wholesale USD", "Sheets Selling USD", "Sheets Buying"
# name: (currency, selling, buying)
PRICE_LISTS = {
	SELLING: (HOME, 1, 0),
	SALE: (HOME, 1, 0),
	WHOLESALE: (HOME, 1, 0),
	WHOLESALE_USD: (AWAY, 1, 0),
	SELLING_USD: (AWAY, 1, 0),
	BUYING: (HOME, 0, 1),
}
RETAIL_GROUP, WHOLESALE_GROUP, GOVERNMENT_GROUP = "Sheets Retail", "Sheets Wholesale", "Sheets Government"
TERRITORY = "Sheets Territory"

# code: (name, store number, {price list: price})
PRODUCTS = {
	"SHEET-DRILL": ("Sheets Drill", 7001, {SELLING: 10.00, WHOLESALE: 8.50, SELLING_USD: 10.00}),
	"SHEET-SAW": ("Sheets Saw", 7002, {SELLING: 400.00, WHOLESALE: 350.00}),
	"SHEET-ROPE": ("Sheets Rope", 7003, {SELLING: 15.00, WHOLESALE: 12.00}),
	"SHEET-LADDER": ("Sheets Ladder", 7004, {SELLING: 125.00}),
}
# Pricing Rules a person keeps in ERPNext, by title.
DRILL_RULE = "Sheets Drill from 10"
ROPE_RULE = "Sheets Rope wholesale from 5"

# Dates and times are shown in Ghana's time, as on the shop.
TIME_ZONE = "Africa/Accra"

# The four stand-in stores: code: (name, the products the PIM knows it has)
DELIVERY_STORE, WHOLESALE_STORE = "sheets_delivery", "sheets_wholesale"
QUANTITY_STORE, MARKET_STORE = "sheets_quantity", "sheets_market"
STORES = {
	DELIVERY_STORE: ("Sheets Delivery Shop", ("SHEET-LADDER",)),
	WHOLESALE_STORE: ("Sheets Wholesale Shop", ("SHEET-DRILL", "SHEET-SAW", "SHEET-ROPE")),
	QUANTITY_STORE: ("Sheets Quantity Shop", ("SHEET-DRILL", "SHEET-SAW", "SHEET-ROPE")),
	MARKET_STORE: ("Sheets Market Shop", ("SHEET-DRILL",)),
}
NOWHERE = "https://127.0.0.1:9"

# The throwaway logins: who: (email, name, roles, suggested address on port 8267)
LOGINS = {
	"system": (
		"sheets.system@sheets.test",
		"Sheets System",
		["System Manager", "Sales User", "Accounts User"],
		"http://127.0.0.1:8267",
	),
	"sales": (
		"sheets.sales@sheets.test",
		"Sheets Sales",
		["Sales Manager", "Sales User"],
		"http://localhost:8267",
	),
	"pim": ("sheets.pim@sheets.test", "Sheets PIM", ["PIM Manager"], "http://sheets-pim.localhost:8267"),
	"narrow": (
		"sheets.narrow@sheets.test",
		"Sheets Narrow",
		["Sales User"],
		"http://sheets-narrow.localhost:8267",
	),
}
NARROW_ROLES = {"sales-user": ["Sales User"], "sales-manager": ["Sales Manager"]}


class Refused(Exception):
	"""A step that may not run now, with what to do."""


def say(text=""):
	print(text, flush=True)


# The stand-in shop
# -----------------


class StandInShop:
	"""Answers in place of a shop, from what a sheet gives it, in the shape the store app reads.

	`answers` and `public` map a path to what the shop gives (data) or to an error it raises. A path
	not given answers as a shop without that route: "not found". Nothing is sent anywhere.
	"""

	def __init__(self, answers=None, public=None):
		self.answers = answers or {}
		self.public = public or {}
		self.asked = []

	def get(self, path, params=None):
		return self._answer(self.answers, path)

	def get_public(self, path, params=None):
		return self._answer(self.public, path)

	def _answer(self, answers, path):
		self.asked.append(path)
		found = answers.get(path)
		if found is None:
			raise StoreRefused(404, "No route was found matching the URL and request method.")
		if isinstance(found, Exception):
			raise found
		return Answer(data=found, total=len(found) if isinstance(found, list) else None, pages=1)


@contextmanager
def shop_in_place(shop):
	"""Every reading of a store in this script asks the stand-in, for buttons that make their own client."""
	with (
		patch.object(ReadOnlyClient, "get", lambda self, path, params=None: shop.get(path, params)),
		patch.object(
			ReadOnlyClient, "get_public", lambda self, path, params=None: shop.get_public(path, params)
		),
	):
		yield shop


# Made-up orders
# --------------


def line(code, quantity, unit_price, number):
	"""One order line for one of the made-up products, as WooCommerce's REST answer gives it."""
	name, store_number, _prices = PRODUCTS[code]
	total = f"{quantity * unit_price:.2f}"
	return {
		"id": number,
		"name": name,
		"product_id": store_number,
		"variation_id": 0,
		"quantity": quantity,
		"subtotal": total,
		"total": total,
		"price": unit_price,
		"sku": code,
		"meta_data": [],
	}


def order(number, lines, total, paid_by="paystack", currency=HOME, status="processing", **extra):
	"""A made-up store order, as WooCommerce's REST answer gives it. Its customer is made up too."""
	cash = paid_by == "cod"
	record = {
		"id": number,
		"number": str(number),
		"status": status,
		"currency": currency,
		"date_created_gmt": "2026-12-01T08:00:00",
		"date_modified_gmt": "2026-12-01T08:05:00",
		"date_paid_gmt": None if cash else "2026-12-01T08:01:00",
		"total": total,
		"shipping_total": extra.pop("shipping_total", "0.00"),
		"total_tax": extra.pop("total_tax", "0.00"),
		"discount_total": "0.00",
		"payment_method": "cod" if cash else "paystack",
		"payment_method_title": "Cash on delivery" if cash else "Paystack",
		# A made-up payment reference, never one of a real payment.
		"transaction_id": "" if cash else f"SHEETS-{number}",
		"customer_id": extra.pop("customer_id", 0),
		"customer_note": extra.pop("customer_note", ""),
		"billing": {
			"first_name": "Sheets",
			"last_name": f"Buyer {number}",
			"company": "",
			"email": extra.pop("email", f"buyer{number}@sheets.test"),
			"phone": "",
			"address_1": "",
			"city": "Accra",
			"state": "",
			"country": "GH",
		},
		"shipping": {},
		"line_items": lines,
		"shipping_lines": extra.pop("shipping_lines", []),
		"fee_lines": [],
		"refunds": [],
		"meta_data": extra.pop("meta_data", []),
	}
	record.update(extra)
	return record


def read_into(store, records):
	"""Read made-up orders into a store, as Bring in orders does with what a shop answers."""
	counts = read_orders(store, client=StandInShop({"orders": records}), commit=False)
	frappe.db.commit()
	read = counts["read"]
	say(
		f"Read {read} made-up {'order' if read == 1 else 'orders'} into {store_name(store)}, "
		f"as Bring in orders would: {counts['new']} new, {counts['changed']} changed."
	)
	return counts


def order_name(store, number):
	return f"{store}-o-{number}"


def make_and_submit(store, numbers):
	"""Make the draft Sales Order of each order, as a Sales Manager's press would, and submit it."""
	for number in numbers:
		name = order_name(store, number)
		if not frappe.db.get_value(ORDER, name, "sales_order"):
			make_sales_order(name)
		sales_order = frappe.db.get_value(ORDER, name, "sales_order")
		if not sales_order:
			raise Refused(f"Order {number} got no Sales Order: {frappe.db.get_value(ORDER, name, 'problem')}")
		doc = frappe.get_doc("Sales Order", sales_order)
		if doc.docstatus == 0:
			doc.submit()
		frappe.db.commit()


def show_orders(store, numbers):
	say("Order  State                Sales Order")
	for number in numbers:
		values = frappe.db.get_value(
			ORDER, order_name(store, number), ["intake_state", "sales_order"], as_dict=True
		)
		if values:
			say(f"{number}   {values.intake_state:<20} {values.sales_order or '-'}")
		else:
			say(f"{number}   (not read)")


def store_name(store):
	return STORES.get(store, (store,))[0]


# ERPNext records a person sets up
# --------------------------------


def ghana_time():
	"""Dates and times in Ghana's time, as on the shop, before anything is dated.

	A laptop site starts in Asia/Kolkata (the re-run of 4 Dec 2026 read "Asia/Kolkata" under every
	date and time), 5.5 hours ahead of Accra. Set later, as it was up to 0.13.1, a site prepared in
	the evening had its stock received tomorrow and its Item Prices valid from tomorrow, so a
	Delivery Note found no stock and Send group prices now found no price (the upgrade rehearsal of
	4 Dec 2026). Frappe keeps the setting in two caches; both are cleared, so that this step's own
	dates are Accra's too.
	"""
	from frappe.core.doctype.system_settings.system_settings import clear_system_settings_cache

	if frappe.db.get_single_value("System Settings", "time_zone") != TIME_ZONE:
		frappe.db.set_single_value("System Settings", "time_zone", TIME_ZONE)
		frappe.db.commit()
	clear_system_settings_cache()
	frappe.local.system_settings = None


def erpnext_setup():
	"""Basic records ERPNext's setup wizard makes, on a site where it was never run."""
	if not frappe.db.exists("Warehouse Type", "Transit"):
		from erpnext.setup.setup_wizard.operations.install_fixtures import install

		install("Ghana")
	# The desk then opens on its pages, not on the setup wizard.
	frappe.db.sql(
		"update `tabInstalled Application` set is_setup_complete=1 where app_name in ('frappe', 'erpnext')"
	)
	# And its home page is the workspace, as the wizard leaves it when it finishes (Frappe's
	# `disable_future_access`). Left at the setup wizard, the desk and the wizard sent each other
	# back once a migrate marked the setup complete in System Settings (the upgrade rehearsal of
	# 4 Dec 2026).
	frappe.db.set_default("desktop:home_page", "workspace")
	for currency in (HOME, AWAY):
		frappe.db.set_value("Currency", currency, "enabled", 1)


def company(name, abbr, currency):
	if not frappe.db.exists("Company", name):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": name,
				"abbr": abbr,
				"default_currency": currency,
				"country": "Ghana",
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)
	return name


def fiscal_year():
	today = getdate(nowdate())
	if frappe.db.sql(
		"select name from `tabFiscal Year` where year_start_date <= %s and year_end_date >= %s",
		(today, today),
	):
		return
	frappe.get_doc(
		{
			"doctype": "Fiscal Year",
			"year": f"Sheets {today.year}",
			"year_start_date": getdate(f"{today.year}-01-01"),
			"year_end_date": add_days(getdate(f"{today.year + 1}-01-01"), -1),
		}
	).insert(ignore_permissions=True)


def warehouse(full, owner):
	if not frappe.db.exists("Warehouse", full):
		frappe.get_doc(
			{"doctype": "Warehouse", "warehouse_name": full.rsplit(" - ", 1)[0], "company": owner}
		).insert(ignore_permissions=True)
	return full


def account(full, owner, account_type):
	"""A ledger account for a charge: Chargeable (income) or Tax (liability)."""
	if not frappe.db.exists("Account", full):
		root_type = "Liability" if account_type == "Tax" else "Income"
		parent = frappe.db.get_value(
			"Account", {"company": owner, "is_group": 1, "root_type": root_type}, "name", order_by="lft desc"
		)
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": full.rsplit(" - ", 1)[0],
				"company": owner,
				"parent_account": parent,
				"account_type": account_type,
				"is_group": 0,
			}
		).insert(ignore_permissions=True)
	return full


def tax_template(title, rate, included):
	"""A sales tax template of the market company: one tax on the net total."""
	name = f"{title} - {MARKET_ABBR}"
	if not frappe.db.exists("Sales Taxes and Charges Template", name):
		frappe.get_doc(
			{
				"doctype": "Sales Taxes and Charges Template",
				"title": title,
				"company": MARKET_COMPANY,
				"taxes": [
					{
						"charge_type": "On Net Total",
						"account_head": MARKET_TAX_ACCOUNT,
						"description": "Sales tax (made up)",
						"rate": rate,
						"included_in_print_rate": 1 if included else 0,
					}
				],
			}
		).insert(ignore_permissions=True)
	return name


def tree_leaf(doctype, name, root):
	name_field = frappe.scrub(doctype) + "_name"
	parent_field = "parent_" + frappe.scrub(doctype)
	if not frappe.db.exists(doctype, root):
		frappe.get_doc({"doctype": doctype, name_field: root, "is_group": 1}).insert(ignore_permissions=True)
	if not frappe.db.exists(doctype, name):
		frappe.get_doc({"doctype": doctype, name_field: name, "is_group": 0, parent_field: root}).insert(
			ignore_permissions=True
		)
	return name


def price_list(name):
	currency, selling, buying = PRICE_LISTS[name]
	if not frappe.db.exists("Price List", name):
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": name,
				"currency": currency,
				"selling": selling,
				"buying": buying,
			}
		).insert(ignore_permissions=True)
	return name


def set_price(item, list_name, rate):
	"""An item's price in a list, as a person keeps it. None removes it."""
	found = frappe.db.get_value("Item Price", {"item_code": item, "price_list": list_name})
	if rate is None:
		if found:
			frappe.delete_doc("Item Price", found, ignore_permissions=True)
		return
	if found:
		frappe.db.set_value("Item Price", found, "price_list_rate", rate)
	else:
		frappe.get_doc(
			{"doctype": "Item Price", "item_code": item, "price_list": list_name, "price_list_rate": rate}
		).insert(ignore_permissions=True)


def pricing_rule(title, item, min_qty, rate, customer_group=None):
	"""A selling Pricing Rule on one item, as a person makes it: a price from a quantity on."""
	name = frappe.db.get_value("Pricing Rule", {"title": title})
	doc = frappe.get_doc("Pricing Rule", name) if name else frappe.new_doc("Pricing Rule")
	doc.update(
		{
			"title": title,
			"apply_on": "Item Code",
			"price_or_product_discount": "Price",
			"selling": 1,
			"buying": 0,
			"company": COMPANY,
			"currency": HOME,
			"min_qty": min_qty,
			"rate_or_discount": "Rate",
			"rate": rate,
			"applicable_for": "Customer Group" if customer_group else "",
			"customer_group": customer_group,
		}
	)
	doc.set("items", [{"item_code": item}])
	doc.save(ignore_permissions=True)
	return doc.name


def receive_stock(item, quantity=100):
	"""Stock in the orders' warehouse, as a person's Material Receipt would bring it in."""
	held = flt(frappe.db.get_value("Bin", {"item_code": item, "warehouse": ORDERS_WAREHOUSE}, "actual_qty"))
	if held >= quantity:
		return
	entry = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Receipt",
			"company": COMPANY,
			"items": [
				{
					"item_code": item,
					"qty": quantity - held,
					"t_warehouse": ORDERS_WAREHOUSE,
					"basic_rate": 5,
					"set_basic_rate_manually": 1,
				}
			],
		}
	)
	entry.insert(ignore_permissions=True)
	entry.submit()


# The PIM's side: products and stores
# -----------------------------------


def woocommerce_system():
	from cetech_pim.tests.factories import make_system

	return (
		frappe.db.get_value("PIM External System", {"system_code": "woocommerce"}, "name")
		or make_system("woocommerce", "WooCommerce").name
	)


def pim_products():
	"""One PIM product for each made-up item, with one SKU. Returns {item: PIM product}."""
	family = frappe.db.get_value("PIM Product Family", {"family_code": "sheets_tools"}) or (
		make_family("sheets_tools", "Sheets Tools", []).name
	)
	models = {}
	for code, (name, _number, _prices) in PRODUCTS.items():
		model_code = code.lower().replace("-", "_")
		model = frappe.db.get_value("PIM Product Model", {"product_model_code": model_code})
		if not model:
			model = make_model(model_code, name, family, no_manufacturer_model=1).name
		if not frappe.db.exists("PIM SKU", {"product_model": model}):
			make_sku(model, code)
		models[code] = model
	return models


def stores(models):
	"""The four stand-in stores, their connections and the store numbers the PIM keeps."""
	system = woocommerce_system()
	for code, (name, products) in STORES.items():
		if not frappe.db.exists("PIM External Instance", code):
			make_instance(code, name, system, environment="Development", base_url=NOWHERE)
		if not frappe.db.exists(CONNECTION, code):
			frappe.get_doc(
				{
					"doctype": CONNECTION,
					"external_instance": code,
					"order_company": COMPANY,
					"order_warehouse": ORDERS_WAREHOUSE,
					"order_price_list": SELLING,
					"drafts_from": "2026-01-01",
					"delivery_account": DELIVERY_ACCOUNT,
					"tax_account": TAX_ACCOUNT,
				}
			).insert(ignore_permissions=True)
			# As Test the connection leaves it: the store's currency known, here without asking a shop.
			frappe.db.set_value(CONNECTION, code, {"store_currency": HOME, "store_main_currency": HOME})
		for item in products:
			number = str(PRODUCTS[item][1])
			if not frappe.db.exists(
				"PIM External Entity Mapping",
				{"external_instance": code, "external_entity_type": "product", "external_id": number},
			):
				make_mapping(code, "PIM Product Model", models[item], number, entity_type="product")


def store_product(store, item, number, regular, meta=(), terms=()):
	"""A store product as Bring in products keeps it (the holding list), with the store's own fields."""
	name = PRODUCTS[item][0] if item else f"Product {number}"
	record = {
		"id": number,
		"name": name,
		"sku": item or "",
		"type": "simple",
		"status": "publish",
		"regular_price": regular,
		"sale_price": "",
		"price": regular,
		"categories": [{"id": term, "name": f"Category {term}"} for term in terms],
		"tags": [],
		"brands": [],
		"shipping_class_id": 0,
		"meta_data": [
			{"id": index + 1, "key": key, "value": value} for index, (key, value) in enumerate(meta)
		],
	}
	values = {
		"title": name,
		"kind": "Simple",
		"sku": item or "",
		"store_status": "publish",
		"regular_price": regular,
		"match_status": "Matched" if item else "No Match",
		"store_record": json.dumps(record, sort_keys=True),
		"gone_from_store": 0,
	}
	full = f"{store}-{number}"
	if frappe.db.exists("Bridge Store Product", full):
		frappe.db.set_value("Bridge Store Product", full, values, update_modified=False)
		return full
	doc = frappe.get_doc(
		{"doctype": "Bridge Store Product", "external_instance": store, "store_id": str(number), **values}
	)
	# Only an import writes a store product; this stands in for one.
	doc.flags.from_import = True
	doc.insert(ignore_permissions=True)
	return doc.name


# The logins
# ----------


def login_link(who, address=None):
	"""Switch one throwaway login on and print a link that signs it in once (30 minutes)."""
	from frappe.www.login import _generate_temporary_login_link

	if who not in LOGINS:
		raise Refused(f"Choose one of: {', '.join(LOGINS)}.")
	email, name, roles, suggested = LOGINS[who]
	address = (address or suggested).rstrip("/")
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": name,
				"send_welcome_email": 0,
				"user_type": "System User",
			}
		).insert(ignore_permissions=True)
	user = frappe.get_doc("User", email)
	user.enabled = 1
	if who != "narrow" or not user.roles:
		user.set("roles", [])
		user.add_roles(*roles)
	user.save(ignore_permissions=True)
	frappe.db.commit()
	frappe.clear_cache(user=email)
	link = _generate_temporary_login_link(email, 30)
	frappe.db.commit()
	say(f"{name} ({', '.join(row.role for row in user.roles)}):")
	say(address + link[link.index("/api/") :])
	say("Open it once in a private window; it lasts 30 minutes. Keep it out of the results.")


def narrow(roles):
	"""Give the narrow login other roles, between two lines of a sheet."""
	if roles not in NARROW_ROLES:
		raise Refused(f"Choose one of: {', '.join(NARROW_ROLES)}.")
	email = LOGINS["narrow"][0]
	if not frappe.db.exists("User", email):
		raise Refused("Make the narrow login first: step login narrow.")
	user = frappe.get_doc("User", email)
	user.set("roles", [])
	user.add_roles(*NARROW_ROLES[roles])
	user.save(ignore_permissions=True)
	frappe.db.commit()
	frappe.clear_cache(user=email)
	say(f"The narrow login now has only: {', '.join(NARROW_ROLES[roles])}. Reload its page.")


def logins_off():
	for email, _name, _roles, _address in LOGINS.values():
		if frappe.db.exists("User", email):
			frappe.db.set_value("User", email, "enabled", 0)
			frappe.clear_cache(user=email)
	frappe.db.commit()
	say("The four sheet logins are switched off.")


# Steps
# -----


def prepare():
	"""Everything the four sheets start from. Safe to run again: what is there is left as it is."""
	from frappe.installer import update_site_config

	ghana_time()  # first: the fiscal year, the stock and the prices below are dated
	erpnext_setup()
	company(COMPANY, ABBR, HOME)
	company(MARKET_COMPANY, MARKET_ABBR, AWAY)
	fiscal_year()
	frappe.db.set_single_value("Global Defaults", "default_company", COMPANY)
	frappe.db.set_single_value("Global Defaults", "default_currency", HOME)
	frappe.db.set_default("company", COMPANY)
	frappe.db.set_default("currency", HOME)
	warehouse(ORDERS_WAREHOUSE, COMPANY)
	warehouse(MARKET_WAREHOUSE, MARKET_COMPANY)
	account(DELIVERY_ACCOUNT, COMPANY, "Chargeable")
	account(TAX_ACCOUNT, COMPANY, "Tax")
	account(MARKET_DELIVERY_ACCOUNT, MARKET_COMPANY, "Chargeable")
	account(MARKET_TAX_ACCOUNT, MARKET_COMPANY, "Tax")
	tax_template("Sheets VAT Included", 10, True)
	tax_template("Sheets VAT On Top", 10, False)
	for name in PRICE_LISTS:
		price_list(name)
	for name in (RETAIL_GROUP, WHOLESALE_GROUP, GOVERNMENT_GROUP):
		tree_leaf("Customer Group", name, "All Customer Groups")
	tree_leaf("Territory", TERRITORY, "All Territories")
	# A Customer the store app makes is given this group and territory.
	frappe.db.set_single_value("Selling Settings", "customer_group", RETAIL_GROUP)
	frappe.db.set_single_value("Selling Settings", "territory", TERRITORY)
	for code, (name, _number, prices) in PRODUCTS.items():
		if not frappe.db.exists("Item", code):
			make_item(code, item_name=name)
		for list_name, rate in prices.items():
			if not frappe.db.exists("Item Price", {"item_code": code, "price_list": list_name}):
				set_price(code, list_name, rate)
		receive_stock(code)
	if not frappe.db.exists("Pricing Rule", {"title": DRILL_RULE}):
		pricing_rule(DRILL_RULE, "SHEET-DRILL", 10, 9.70)
	if not frappe.db.exists("Pricing Rule", {"title": ROPE_RULE}):
		pricing_rule(ROPE_RULE, "SHEET-ROPE", 5, 11.00, customer_group=WHOLESALE_GROUP)
	stores(pim_products())
	# Signing in: each address keeps its own sign-in, and a link sends back to the address it was
	# opened at (not to the one site address the bench set). More than five links an hour is allowed.
	update_site_config("host_name", "None")
	frappe.db.set_single_value("System Settings", "rate_limit_email_link_login", 30)
	frappe.db.commit()
	for who in LOGINS:
		email, name, roles, _address = LOGINS[who]
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": name,
					"send_welcome_email": 0,
					"user_type": "System User",
					"enabled": 0,
					"time_zone": TIME_ZONE,
				}
			).insert(ignore_permissions=True)
			user = frappe.get_doc("User", email)
			user.add_roles(*roles)
		# A login keeps its own time zone, made from the site's when the login was made: a login
		# made by an earlier prepare still reads Asia/Kolkata until it is set here.
		user = frappe.get_doc("User", email)
		if user.time_zone != TIME_ZONE:
			user.time_zone = TIME_ZONE
			user.save(ignore_permissions=True)
	frappe.db.commit()
	say("Ready for the four sheets on this site:")
	say(f"  Companies: {COMPANY} ({HOME}), {MARKET_COMPANY} ({AWAY})")
	say(f"  Stores: {', '.join(f'{name} ({code})' for code, (name, _p) in STORES.items())}")
	say(f"  Items: {', '.join(PRODUCTS)}; 100 of each in {ORDERS_WAREHOUSE}")
	say(f"  Price lists: {', '.join(PRICE_LISTS)}")
	say(f"  Customer Groups: {RETAIL_GROUP} (new customers), {WHOLESALE_GROUP}, {GOVERNMENT_GROUP}")
	say(f"  Pricing Rules: {DRILL_RULE}, {ROPE_RULE}")
	say(f"  Logins (switched off until step login): {', '.join(LOGINS)}")


def count():
	"""What the sheets look at for safety: the made-up items' price records and each store's send list.

	The steps work as Administrator; a person on screen changes only the one Pricing Rule a line
	names. An Item Price made or changed by anyone else would have been written by the store app.
	"""
	items = list(PRODUCTS)
	prices = frappe.get_all(
		"Item Price", filters={"item_code": ("in", items)}, fields=["owner", "modified_by"]
	)
	others = [row for row in prices if row.owner != "Administrator" or row.modified_by != "Administrator"]
	say(
		f"Item Prices of the made-up items: {len(prices)}; made or changed by a login other than the steps: {len(others)}"
	)
	rules = frappe.db.sql_list(
		"select distinct parent from `tabPricing Rule Item Code` where item_code in %(items)s",
		{"items": items},
	)
	say(f"Pricing Rules on the made-up items: {len(rules)}")
	for name in sorted(rules):
		values = frappe.db.get_value(
			"Pricing Rule", name, ["title", "rate", "owner", "modified_by"], as_dict=True
		)
		say(
			f"  {values.title} ({name}): rate {flt(values.rate):.2f}, made by {values.owner}, "
			f"last changed by {values.modified_by}"
		)
	for code, (name, _products) in STORES.items():
		rows = frappe.db.sql(
			f"select operation, status, count(*) from `tab{CHANGE}` where external_instance=%s "
			"group by operation, status order by operation, status",
			code,
		)
		listed = (
			"; ".join(f"{operation} {status}: {number}" for operation, status, number in rows) or "nothing"
		)
		say(f"Send list, {name}: {listed}")
	attempts = frappe.db.sql(
		f"""select count(*) from `tabBridge Send Attempt` attempt
		join `tab{CHANGE}` outgoing on outgoing.name = attempt.outgoing_change
		where outgoing.external_instance in %(stores)s""",
		{"stores": list(STORES)},
	)[0][0]
	say(f"Send attempts for the four stores (anything that went to a shop): {attempts}")


STEPS = {
	"prepare": prepare,
	"login": login_link,
	"narrow": narrow,
	"logins-off": logins_off,
	"count": count,
}
