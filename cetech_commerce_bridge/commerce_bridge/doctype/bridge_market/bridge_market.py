# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from cetech_commerce_bridge.markets import (
	CONNECTION,
	cost_center_problem,
	currency_problem,
	fee_item_problem,
	inside_price_templates,
	store_name,
)

OF_THE_COMPANY = (
	("order_warehouse", "Warehouse", "Warehouse for Order Lines"),
	("delivery_account", "Account", "Account for Delivery Charges"),
	("fee_account", "Account", "Account for Other Charges"),
	("tax_account", "Account", "Account for Tax"),
	("sales_tax_template", "Sales Taxes and Charges Template", "Sales Tax Template"),
)


class BridgeMarket(Document):
	"""The country and currency stores sell in, and what they use there (docs/MARKETS.md)."""

	def before_insert(self):
		self.market_name = " ".join((self.market_name or "").split())

	def validate(self):
		self._check_the_company()
		problem = currency_problem(self)
		if problem:
			frappe.throw(problem, frappe.ValidationError)
		self._check_price_lists()
		self._check_the_stores()
		self._say_when_orders_get_no_tax()

	def _say_when_orders_get_no_tax(self):
		"""An empty Sales Tax Template books every order without tax, and no order says so afterwards."""
		if self.sales_tax_template or not (
			self.is_new()
			or self.has_value_changed("order_company")
			or self.has_value_changed("sales_tax_template")
		):
			return
		enabled, _switched_off = inside_price_templates(self.order_company)
		if enabled:
			frappe.msgprint(
				_(
					"Sales Tax Template is empty, so orders of this market are booked without sales tax. When the prices at its shops hold the tax already, choose {0}."
				).format(frappe.bold(", ".join(enabled))),
				title=_("No sales tax on these orders"),
				indicator="orange",
			)

	def _check_the_company(self):
		if problem := cost_center_problem(self.order_cost_center, self.order_company):
			frappe.throw(problem, frappe.ValidationError)
		if problem := fee_item_problem(self.fee_item):
			frappe.throw(problem, frappe.ValidationError)
		for field, doctype, label in OF_THE_COMPANY:
			value = self.get(field)
			if value and frappe.db.get_value(doctype, value, "company") != self.order_company:
				frappe.throw(
					_("The {0} {1} belongs to another company than {2}. Choose one of {2}'s.").format(
						_(label), value, self.order_company
					),
					frappe.ValidationError,
				)
		for row in self.stock_warehouses or []:
			if frappe.db.get_value("Warehouse", row.warehouse, "company") != self.order_company:
				frappe.throw(
					_(
						"The warehouse {0} belongs to another company than {1}. Choose warehouses of {1} for the stock the stores show."
					).format(row.warehouse, self.order_company),
					frappe.ValidationError,
				)

	def _check_price_lists(self):
		for field in ("store_price_list", "sale_price_list"):
			price_list = self.get(field)
			if price_list and not frappe.db.get_value("Price List", price_list, "selling"):
				frappe.throw(
					_("{0} is not a selling price list. Choose one used for selling.").format(price_list),
					frappe.ValidationError,
				)
		if self.sale_price_list and self.sale_price_list == self.store_price_list:
			frappe.throw(
				_(
					"The Price List for Sale Prices is the same as the one for the store's prices. Choose a second list, or leave it empty."
				),
				frappe.ValidationError,
			)

	def _check_the_stores(self):
		"""A market's stores sell in its currency: a change of currency may not leave one behind.

		A store whose main currency was found to be another one after it was given this market (a
		connection test reads it) stops the market from being saved too, with a message that says so,
		unless the store is only read (`markets.market_problem`).
		"""
		if self.is_new():
			return
		before = self.get_doc_before_save()
		changed = before is not None and before.currency != self.currency
		for store, main, sending in frappe.get_all(
			CONNECTION,
			filters={"market": self.name, "store_main_currency": ("is", "set")},
			fields=["name", "store_main_currency", "sending_allowed"],
			as_list=True,
		):
			if main == self.currency or not (changed or sending):
				continue
			if changed:
				frappe.throw(
					_(
						"The store {0} of this market sells in {1}. To change the market's currency, a System Manager first chooses another market for that store on its Store Connection. Or keep the market's currency, {2}."
					).format(store_name(store), main, before.currency),
					frappe.ValidationError,
				)
			frappe.throw(
				_(
					"The store {0} of this market sells in {1}, not in the market's {2}, so its orders and prices wait. Before this market can be saved, a System Manager chooses a market in {1} for that store on its Store Connection, or empties its Market box there."
				).format(store_name(store), main, self.currency),
				frappe.ValidationError,
			)
