# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Markets: which company, currency, price lists, warehouses and tax a store uses.

A market (`Bridge Market`) is the place and the currency a store sells in, with the ERPNext company
whose draft Sales Orders its orders become, the warehouse for order lines, the warehouses whose stock
its stores show, its price lists, its tax and its language. Several stores can share one market. A
market is not a store and not a currency: the source documents name Ghana, Nigeria, Togo, Benin and
Côte d'Ivoire.

Switched off until a person chooses a Market on a Store Connection. A store with no market uses the
connection's own fields, exactly as before.

A store with a market uses the market's settings, never a mix with the connection's own, and only
while the currencies agree: the store's main currency (read when its connection is tested), the
market's currency, its company's currency and the currency of its price lists. When they do not, the
store stops for a person, in plain words: its orders wait, and no stock figure or price is worked out
for it. An order paid in another currency than the market's waits too (a currency switcher at the
store lets customers pay in a second currency). Nothing is converted. `docs/MARKETS.md`.

A store that is only read (Sending to This Store Is Allowed is unticked) may have a market in another
currency than its own: a shop that keeps its prices in dollars and lets customers in Ghana pay in cedis.
An order carries the currency it was paid in, on every amount, so that is what counts for it. A price
carries none, so nothing is ever sent to such a store.
"""

import frappe
from frappe import _
from frappe.model import child_table_fields, default_fields
from frappe.utils import cint, flt

CONNECTION = "Bridge Store Connection"
MARKET = "Bridge Market"
WAREHOUSE_ROW = "Bridge Stock Warehouse"
TAX_TEMPLATE = "Sales Taxes and Charges Template"
TAX_ROW = "Sales Taxes and Charges"
# A store with a market takes these from the market; a store with none from its connection.
FROM_THE_MARKET = (
	"order_company",
	"order_warehouse",
	"order_cost_center",
	"delivery_account",
	"fee_account",
	"fee_item",
	"tax_account",
	"store_price_list",
	"sale_price_list",
)
# Only a market has these: for a store with no market they are empty.
MARKET_ONLY = ("country", "currency", "language", "sales_tax_template", "sales_region")


def store_values(store, fields=None, as_dict=False):
	"""The settings a store's connection must use, in the shape `frappe.db.get_value` gives them.

	`fields` names fields of the Store Connection, and also `stock_warehouses` (a list of
	warehouses), `currency`, `country`, `language`, `sales_tax_template` and `sales_region`; without
	it every one of them comes back, as a dict. A store with a market gets the market's company,
	warehouses, accounts, price lists, tax and Sales Region (the Selling Price List of its orders is
	the market's price list, and its `store_currency` is the store's main currency); a store with
	none, its connection's own, as before, and no Sales Region. For a store with no connection: None,
	or a None for each field asked for.
	"""
	values = settings_of(store)
	if fields is None:
		return values
	if isinstance(fields, str):
		return values.get(fields) if values else None
	if not values:
		return None if as_dict else tuple(None for _field in fields)
	picked = frappe._dict({field: values.get(field) for field in fields})
	return picked if as_dict else tuple(picked.values())


def company_of_order(store, sales_order=None):
	"""Which company sells an order of this store: that of its Sales Order, or the store's own. ERPNext goes by
	it for a login that is kept to some companies."""
	kept = frappe.db.get_value("Sales Order", sales_order, "company") if sales_order else None
	return kept or store_values(store, "order_company") or None


def fee_item_problem(item):
	"""Why this Item cannot stand for a charge that is an order of its own, in plain words; None when it can."""
	if not item:
		return None
	found = frappe.db.get_value(
		"Item", item, ["is_stock_item", "is_sales_item", "disabled", "has_variants"], as_dict=True
	)
	refused = found and (
		cint(found.is_stock_item)
		or cint(found.disabled)
		or cint(found.has_variants)
		or not cint(found.is_sales_item)
	)
	if not refused:
		return None
	return _(
		"{0} cannot be the Item for a Charge on Its Own. Choose one that is sold, is not kept in stock, is not disabled and has no versions."
	).format(item)


def cost_center_problem(cost_center, company):
	"""Why this cost centre cannot go on a company's orders, in plain words; None when it can."""
	if not cost_center:
		return None
	found = frappe.db.get_value("Cost Center", cost_center, ["company", "is_group"], as_dict=True)
	if not found:
		return _("The cost centre {0} does not exist.").format(cost_center)
	if found.is_group:
		return _("{0} is a group of cost centres. Choose one of the cost centres in it.").format(cost_center)
	if company and found.company != company:
		return _("The cost centre {0} belongs to another company than {1}. Choose one of {1}'s.").format(
			cost_center, company
		)
	return None


def settings_of(store):
	"""Every setting of one store, from its market when it has one. None when it has no connection."""
	connection = frappe.db.get_value(CONNECTION, store, "*", as_dict=True)
	if not connection:
		return None
	# The store's key is never handed on, not even as the stars the table holds.
	for field in frappe.get_meta(CONNECTION).get("fields", {"fieldtype": "Password"}):
		connection.pop(field.fieldname, None)
	connection.update(dict.fromkeys(MARKET_ONLY))
	connection.stock_warehouses = _warehouses(CONNECTION, store)
	if not connection.get("market"):
		return connection
	market = frappe.db.get_value(MARKET, connection.market, [*FROM_THE_MARKET, *MARKET_ONLY], as_dict=True)
	market = market or frappe._dict()
	connection.update({field: market.get(field) for field in (*FROM_THE_MARKET, *MARKET_ONLY)})
	connection.order_price_list = market.get("store_price_list")
	connection.store_currency = connection.get("store_main_currency")
	connection.stock_warehouses = _warehouses(MARKET, connection.market) if market else []
	return connection


def market_problem(store, for_an_order=False):
	"""Why this store cannot use its market's settings now, in plain words.

	None when it can, and always None for a store with no market. ``for_an_order``: asked for an order
	that says itself in which currency it was paid. For a store that is only read, the store's own
	currency then does not matter (`order_problem` looks at the order's).
	"""
	connection = frappe.db.get_value(
		CONNECTION, store, ["market", "store_main_currency", "sending_allowed"], as_dict=True
	)
	if not connection or not connection.market:
		return None
	market = frappe.db.get_value(
		MARKET,
		connection.market,
		["name", "currency", "order_company", "store_price_list", "sale_price_list"],
		as_dict=True,
	)
	if not market:
		return _(
			"The market {0} chosen on the Store Connection no longer exists. A System Manager chooses a market there, or empties Market: ask one."
		).format(connection.market)
	main = connection.store_main_currency
	if not main:
		return _(
			"The store app does not know this store's main currency yet, so it cannot check it against the market {0} ({1}). A System Manager or PIM Manager presses Test the connection on the Store Connection: ask one."
		).format(market.name, market.currency)
	if main != market.currency and not (for_an_order and not cint(connection.sending_allowed)):
		return _(
			"This store's main currency is {0}, but its market {1} is in {2}. Nothing is worked out for the store until they agree: a System Manager chooses a market in {0} on the Store Connection. Ask one."
		).format(main, market.name, market.currency)
	return currency_problem(market)


def currency_problem(market):
	"""Why a market's company or price lists are not in the market's currency, or None."""
	if not market.get("currency"):
		return None
	books = frappe.db.get_value("Company", market.get("order_company"), "default_currency")
	if books and books != market.currency:
		return _(
			"The market {0} is in {1}, but the accounts of its company {2} are kept in {3}. The store app converts nothing: a System Manager chooses a company whose accounts are kept in {1} on the market."
		).format(market.name, market.currency, market.order_company, books)
	for field, label in (
		("store_price_list", _("Price List for the Store's Prices")),
		("sale_price_list", _("Price List for Sale Prices")),
	):
		price_list = market.get(field)
		if not price_list:
			continue
		currency = frappe.db.get_value("Price List", price_list, "currency")
		if currency != market.currency:
			return _(
				"The market {0} is in {1}, but its {2}, {3}, is in {4}. A System Manager chooses a price list in {1} on the market."
			).format(market.name, market.currency, label, price_list, currency)
	return None


def order_problem(order):
	"""Why a store order cannot become a draft Sales Order under its store's settings, or None.

	An order whose currency is not the market's waits for a person: a currency switcher at the
	store may let a customer pay in a second currency, and the store app converts nothing. A store
	with no market gets the same check against its company for orders: otherwise ERPNext would
	make the draft at an exchange rate it fetches from the internet.
	"""
	market = frappe.db.get_value(CONNECTION, order.external_instance, "market")
	if not market:
		company = frappe.db.get_value(CONNECTION, order.external_instance, "order_company")
		books = company and frappe.db.get_value("Company", company, "default_currency")
		if books and order.currency and order.currency != books:
			return _(
				"This order was paid in {0}, but the accounts of the company for orders, {1}, are kept in {2}. "
				"The store app converts nothing. Check the order at the store. If it is a sale for ERPNext, "
				"make its Sales Order by hand, then press Dealt With by Hand."
			).format(order.currency, company, books)
		return None
	problem = market_problem(order.external_instance, for_an_order=True)
	if problem:
		return problem
	currency = frappe.db.get_value(MARKET, market, "currency")
	if (order.currency or "") != currency:
		if frappe.db.get_value(CONNECTION, order.external_instance, "store_main_currency") != currency:
			return _(
				"This order was paid in {0}, but this store's market, {1}, is in {2}. "
				"The store app converts nothing. Check the order at the store. If it is a sale for ERPNext, "
				"make its Sales Order by hand, then press Dealt With by Hand."
			).format(order.currency or _("no currency"), market, currency)
		return _(
			"This order was paid in {0}, but the store's main currency is {1}, the currency of its market {2}. "
			"The store app converts nothing. Check the order at the store. If it is a sale for ERPNext, "
			"make its Sales Order by hand, then press Dealt With by Hand."
		).format(order.currency or _("no currency"), currency, market)
	return None


def market_tax(settings, order, taxes):
	"""What a store's market adds to a draft Sales Order's taxes, as a dict to spread into it.

	Nothing when the store charged a tax itself, or when no template holds (`tax_template_of`).
	Otherwise the template, and its rows after the store's own charges, so that ERPNext works out the
	tax from them (ERPNext adds a template's rows by itself only in the browser). The store's total is
	still never changed: when the tax changes it, the order waits for a person, as for any other cause.
	"""
	if flt(order.total_tax) != 0:
		return {}
	template = tax_template_of(settings)
	if not template:
		return {}
	rows = []
	for row in frappe.get_doc(TAX_TEMPLATE, template).taxes:
		row = row.as_dict()
		for field in (*default_fields, *child_table_fields):
			row.pop(field, None)
		rows.append(row)
	return {"taxes_and_charges": template, "taxes": [*taxes, *rows]}


def tax_template_of(settings):
	"""The Sales Taxes and Charges Template for a store's orders, or None.

	The market's own. A store with no market takes the one template of its company with the tax inside
	the price: what a customer pays at a shop holds the tax already, as at the company's tills. (A
	market with an empty box gets none: somebody chose that, for sales abroad for instance.)

	A template that is switched off counts as none. That is how a company's tax is switched off
	(CETECH-ERPNext `erpnext/tax/company_tax.py`), and ERPNext refuses an order that names one.
	"""
	template = settings.get("sales_tax_template")
	if template:
		return None if cint(frappe.db.get_value(TAX_TEMPLATE, template, "disabled")) else template
	if settings.get("market") or not settings.get("order_company"):
		return None
	enabled, _switched_off = inside_price_templates(settings.get("order_company"))
	return enabled[0] if len(enabled) == 1 else None


def inside_price_templates(company):
	"""The company's sales templates with every tax inside the price: ``(enabled, switched off)``, names."""
	enabled, switched_off = [], []
	for template in frappe.get_all(
		TAX_TEMPLATE, filters={"company": company}, fields=["name", "disabled"], order_by="name"
	):
		rows = frappe.get_all(
			TAX_ROW,
			filters={"parent": template.name, "parenttype": TAX_TEMPLATE},
			fields=["charge_type", "included_in_print_rate"],
		)
		if rows and all(
			cint(row.included_in_print_rate) and row.charge_type == "On Net Total" for row in rows
		):
			(switched_off if cint(template.disabled) else enabled).append(template.name)
	return enabled, switched_off


def store_name(store):
	"""A store as people know it: its External Instance's name, else its code."""
	return frappe.db.get_value("PIM External Instance", store, "instance_name") or store


def _warehouses(parenttype, parent):
	return frappe.get_all(
		WAREHOUSE_ROW,
		filters={"parent": parent, "parenttype": parenttype, "parentfield": "stock_warehouses"},
		pluck="warehouse",
		order_by="idx asc",
	)
