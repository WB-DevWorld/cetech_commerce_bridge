# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Stand-in data for the markets sheet (docs/test_sheets/MARKETS_TEST_SHEET.md).

The store's main currency is what Test the connection reads from the shop's own settings; here it
is set by the step `market-currency` in its place, and no shop is asked. An order paid in a second
currency is shaped as on the staging shop with its currency switcher (WOOCS): every amount in the
currency paid, and the switcher's three fields naming the store's main currency.
"""

import frappe
from sheets_base import (
	AWAY,
	CONNECTION,
	HOME,
	MARKET_COMPANY,
	MARKET_DELIVERY_ACCOUNT,
	MARKET_STORE,
	MARKET_TAX_ACCOUNT,
	MARKET_WAREHOUSE,
	SELLING_USD,
	Refused,
	line,
	order,
	read_into,
	say,
	show_orders,
)

USD_MARKET = "Sheets USD"
ORDERS = (8401, 8402, 8403, 8404, 8405, 8406, 8407)


def main_currency(currency):
	"""The store's main currency, as Test the connection would read it: USD, GHS or none (not read yet)."""
	value = {"USD": AWAY, "GHS": HOME, "none": None}.get(currency, "?")
	if value == "?":
		raise Refused("Give USD, GHS or none.")
	frappe.db.set_value(CONNECTION, MARKET_STORE, "store_main_currency", value)
	frappe.db.commit()
	say(f"The Store's Main Currency of Sheets Market Shop is now {value or 'not known'}.")


def drill_order(number, currency, total="10.00", paid_in_second_currency=False):
	record = order(number, [line("SHEET-DRILL", 1, float(total), number * 10 + 1)], total, currency=currency)
	if paid_in_second_currency:
		record["meta_data"] = [
			{"id": 1, "key": "_woocs_order_rate", "value": "11.4376850128174"},
			{"id": 2, "key": "_woocs_order_base_currency", "value": AWAY},
			{"id": 3, "key": "_woocs_order_currency_changed_mannualy", "value": "0"},
		]
	return record


def orders_step():
	read_into(
		MARKET_STORE,
		[
			drill_order(8401, HOME),
			drill_order(8402, AWAY),
			drill_order(8403, HOME, total="114.38", paid_in_second_currency=True),
			drill_order(8404, AWAY),
			drill_order(8405, AWAY),
			drill_order(8406, AWAY),
			drill_order(8407, HOME),
		],
	)
	show_orders(MARKET_STORE, ORDERS)


def usd_market():
	"""A second market, in USD, made as a System Manager would; the store moved to it, its main currency USD."""
	if not frappe.db.exists("Bridge Market", USD_MARKET):
		frappe.get_doc(
			{
				"doctype": "Bridge Market",
				"market_name": USD_MARKET,
				"country": "Ghana",
				"currency": AWAY,
				"language": "en",
				"order_company": MARKET_COMPANY,
				"order_warehouse": MARKET_WAREHOUSE,
				"delivery_account": MARKET_DELIVERY_ACCOUNT,
				"tax_account": MARKET_TAX_ACCOUNT,
				"stock_warehouses": [{"warehouse": MARKET_WAREHOUSE}],
				"store_price_list": SELLING_USD,
			}
		).insert(ignore_permissions=True)
	main_currency("USD")
	connection = frappe.get_doc(CONNECTION, MARKET_STORE)
	connection.market = USD_MARKET
	connection.save(ignore_permissions=True)
	frappe.db.commit()
	say(f"Market {USD_MARKET} made ({MARKET_COMPANY}, {AWAY}, {MARKET_WAREHOUSE}, {SELLING_USD}).")
	say(f"Sheets Market Shop's Market is now {USD_MARKET}.")


def list_currency(currency):
	"""A person changes the currency of the price list Sheets Selling USD (and puts it back)."""
	if currency not in (HOME, AWAY):
		raise Refused(f"Give {HOME} or {AWAY}.")
	frappe.db.set_value("Price List", SELLING_USD, "currency", currency)
	frappe.db.commit()
	say(f"The price list {SELLING_USD} is now in {currency}.")


STEPS = {
	"market-currency": main_currency,
	"market-orders": orders_step,
	"market-usd": usd_market,
	"market-list-currency": list_currency,
}
