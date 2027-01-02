# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from cetech_commerce_bridge.sending.outbox import store_held_reason

MEDUSA = "medusa"

TEST_FIELDS = (
	"last_test_result",
	"last_tested_on",
	"last_tested_by",
	"last_test_note",
	"store_version",
	"store_currency",
	"products_at_store",
	"store_main_currency",
)


class BridgeStoreConnection(Document):
	"""How the store app reaches one store. The key is kept in Frappe's encrypted password store."""

	@property
	def webhook_address(self):
		"""The address the store's webhooks deliver to (receiving/door.py)."""
		from urllib.parse import quote

		if not self.external_instance:
			return None
		return (
			f"{frappe.utils.get_url()}/api/method/cetech_commerce_bridge.receiving.door.receive"
			f"?store={quote(self.external_instance)}"
		)

	def onload(self):
		# Whether a key is held, so that the page does not speak of "the key it holds" when there is
		# none (the re-run of 4 Dec 2026). Both halves, as the client needs them; nothing is decrypted.
		self.set_onload("key_held", key_held(self.name))
		# Why nothing goes to this store now, or None, for What Is On (store_connection_set_ups.js).
		self.set_onload("sending_held", store_held_reason(self.external_instance))
		# The shop's delivery set-ups, and how many new products wait for one (delivery_setup.py).
		from cetech_commerce_bridge import delivery_setup

		self.set_onload("delivery", delivery_setup.shop_words(self.external_instance))
		if self.store_kind != MEDUSA:
			# Whose SKUs the shop is given, and how many are missing (woocommerce/shop_skus.py).
			from cetech_commerce_bridge.woocommerce import shop_skus

			self.set_onload("company_skus", shop_skus.for_the_connection(self.name))

	def validate(self):
		if not self.store_kind and self.external_instance:
			self.store_kind = frappe.db.get_value(
				"PIM External Instance", self.external_instance, "external_system"
			)
		address = (self.store_address or "").strip().lower()
		if self.store_kind == MEDUSA:
			# A Medusa on this same machine may be reached by http: the key never leaves it (medusa/client.py).
			from cetech_commerce_bridge.medusa.client import address_allowed

			allowed = address_allowed(address)
		else:
			allowed = address.startswith("https://")
		if not allowed:
			frappe.throw(
				_(
					"The store's address has to start with https://, so that the key never travels unprotected. "
					"Correct the Base URL on the store's External Instance."
				),
				frappe.ValidationError,
			)
		if not self.flags.from_connection_test:
			# A changed key has not been tried yet.
			before = self.get_doc_before_save()
			if (
				before is None
				or self.has_value_changed("consumer_key")
				or self.has_value_changed("consumer_secret")
				or self.has_value_changed("medusa_secret_key")
			):
				for field in TEST_FIELDS:
					self.set(field, None)
				self.last_test_result = "Not Tested"
		self._check_key_shape()
		if self.sending_allowed and self.key_access != "Read and Write":
			frappe.throw(
				_(
					"Sending needs a key made for Read and Write. Make one in the store, enter it here and set "
					"What the Key May Do to Read and Write, or untick Sending to This Store Is Allowed."
				),
				frappe.ValidationError,
			)

		if self.send_prices and not self.market:
			self._check_price_list()
		self._check_prices_beyond_the_pim()
		if self.sale_price_list:
			self._check_sale_price_list()
		self._check_hourly_orders()
		self._check_orders_money()
		self._check_shop_numbers()
		# Wholesale groups (B2BKing): their checks live with the rest of that work.
		from cetech_commerce_bridge.woocommerce.b2bking import check_groups

		check_groups(self)
		# Quantity prices only where a person said that the shop takes them as prices.
		from cetech_commerce_bridge.woocommerce import currency_prices, quantity_tiers, shop_skus

		quantity_tiers.check_connection(self)
		# One price for each currency, for a shop with WPML (woocommerce/currency_prices.py).
		currency_prices.check_connection(self)
		# Whose SKUs a WooCommerce shop is given (woocommerce/shop_skus.py).
		shop_skus.check_connection(self)
		self._check_market()
		self._check_medusa_surfaces()
		# Who sells the same product in which shop (medusa/sellers.py).
		from cetech_commerce_bridge.medusa.sellers import check_sellers

		check_sellers(self)
		# Whose account takes one payment for several of them (medusa/shared_payments.py).
		from cetech_commerce_bridge.medusa.shared_payments import check_shared_payments

		check_shared_payments(self)
		self._check_paystack()
		# The login a shop sends its customers' requests with (customer_requests.py).
		from cetech_commerce_bridge.customer_requests import check_connection

		check_connection(self)
		# The login a shop reads the company's delivery days and times with (company_settings/for_shops.py).
		from cetech_commerce_bridge.company_settings import for_shops

		for_shops.check_connection(self)
		# A Medusa store is sent them, once the store app may write to that address (medusa/delivery_settings.py).
		from cetech_commerce_bridge.medusa import delivery_settings

		delivery_settings.check_connection(self)
		# A newly chosen warehouse for goods that were turned down or are on the road (shop_shelves.py).
		from cetech_commerce_bridge import shop_shelves

		shop_shelves.check_connection(self)
		# The moment from which a paid order may submit itself, kept with its tick (paid_orders.py, D79).
		from cetech_commerce_bridge.paid_orders import check_connection as check_paid_orders

		check_paid_orders(self)
		# Each shop's own words, each company's SKU and where wholesale begins (shop_words.py).
		from cetech_commerce_bridge.shop_words import check_connection as check_shop_words

		check_shop_words(self)
		# The moment from which approvals are followed by themselves (woocommerce/auto_send.py).
		from cetech_commerce_bridge.woocommerce import auto_send

		auto_send.check_connection(self)

	def on_update(self):
		# Group prices still waiting to go are taken back when Send Group Prices is unticked,
		# and prices and sale prices when Send Prices is.
		from cetech_commerce_bridge.woocommerce import b2bking, currency_prices, prices, quantity_tiers

		b2bking.take_back_when_unticked(self)
		quantity_tiers.take_back_when_unticked(self)
		currency_prices.take_back_when_unticked(self)
		prices.take_back_when_unticked(self)
		# And what was about to go on sale when Put New Products on Sale by Themselves is.
		from cetech_commerce_bridge.woocommerce import arrivals

		arrivals.take_back_when_unticked(self)
		if self.store_kind == MEDUSA:
			from cetech_commerce_bridge.medusa import products

			products.take_back_when_unticked(self)
		if self.has_value_changed("hold_until_delivery") or self.has_value_changed("market"):
			# What waited for a delivery set-up is looked at again in the next round (delivery_setup.py).
			from cetech_commerce_bridge import delivery_setup

			delivery_setup.release(self.external_instance)

	def _check_sale_price_list(self):
		if not frappe.db.get_value("Price List", self.sale_price_list, "selling"):
			frappe.throw(
				_("{0} is not a selling price list. Choose one used for selling.").format(
					self.sale_price_list
				),
				frappe.ValidationError,
			)
		if self.store_price_list and self.sale_price_list == self.store_price_list:
			frappe.throw(
				_(
					"The Price List for Sale Prices is the same as the one for the store's prices. Choose a second list, or leave it empty."
				),
				frappe.ValidationError,
			)
		normal = self.store_price_list and frappe.db.get_value(
			"Price List", self.store_price_list, "currency"
		)
		sale = frappe.db.get_value("Price List", self.sale_price_list, "currency")
		if normal and sale != normal:
			frappe.throw(
				_(
					"The Price List for Sale Prices is in {0}, the one for the store's prices in {1}. Choose a sale list in {1}."
				).format(sale, normal),
				frappe.ValidationError,
			)

	def _check_hold_back(self):
		seen = set()
		for row in self.get("stock_hold_back") or []:
			if row.product_family in seen:
				frappe.throw(
					_("{0} is in Units Kept Back by Family twice. Remove one of the two rows.").format(
						row.product_family
					),
					frappe.ValidationError,
				)
			seen.add(row.product_family)
			if (row.units or 0) < 0:
				frappe.throw(
					_("Units Kept Back for {0} cannot be below nought.").format(row.product_family),
					frappe.ValidationError,
				)

	def _check_orders_money(self):
		"""The cost centre for orders and the accounts payments are paid into (payments.py)."""
		from cetech_commerce_bridge.markets import cost_center_problem, fee_item_problem
		from cetech_commerce_bridge.payments import check_payment_accounts

		if problem := cost_center_problem(self.order_cost_center, self.order_company):
			frappe.throw(problem, frappe.ValidationError)
		if problem := fee_item_problem(self.fee_item):
			frappe.throw(problem, frappe.ValidationError)
		check_payment_accounts(self)

	def _check_prices_beyond_the_pim(self):
		"""Its products are found in the list brought in from the shop: without one nothing would go."""
		if self.store_kind == MEDUSA or not self.send_prices:
			self.prices_beyond_the_pim = 0
		if not self.prices_beyond_the_pim or not self.has_value_changed("prices_beyond_the_pim"):
			return
		if not frappe.db.exists(
			"Bridge Store Product", {"external_instance": self.external_instance, "gone_from_store": 0}
		):
			frappe.throw(
				_(
					"Press Bring in products first, and look at the report Shop Prices Beside ERPNext Prices. Then tick Send Prices Also to Products That Are Not in the PIM."
				),
				frappe.ValidationError,
			)

	def _check_shop_numbers(self):
		"""Shop Products under Another Item Code: each number once, an Item that can be sold, and a unit that
		the Item has."""
		from cetech_commerce_bridge.woocommerce.orders import pieces_in, units_of

		seen = set()
		for row in self.get("shop_numbers") or []:
			number = cint(row.shop_number)
			if number <= 0 or number in seen:
				frappe.throw(
					_(
						"Shop Products under Another Item Code, row {0}: write the product's number at the shop, each number once."
					).format(row.idx),
					frappe.ValidationError,
				)
			seen.add(number)
			if frappe.db.get_value("Item", row.item, "has_variants"):
				frappe.throw(
					_(
						"Shop Products under Another Item Code, row {0}: {1} is a template. Choose the Item of the choice that is sold."
					).format(row.idx, row.item),
					frappe.ValidationError,
				)
			if row.unit and not pieces_in(row.item, row.unit):
				frappe.throw(
					_(
						"Shop Products under Another Item Code, row {0}: {1} has no unit {2}, so nobody knows how many are in one. Its units: {3}. Choose one of these, or add {2} on the Item first, under Units of Measure."
					).format(row.idx, row.item, row.unit, ", ".join(units_of(row.item))),
					frappe.ValidationError,
				)

	def _check_hourly_orders(self):
		self._check_hold_back()
		if not self.read_orders_hourly:
			# Every five minutes is a faster hourly reading: off with it.
			self.read_orders_every_five_minutes = 0
			return
		# A Medusa store's orders take their company and warehouse from its stock locations (docs/MEDUSA.md).
		if (
			not self.market
			and self.store_kind != MEDUSA
			and (not self.order_company or not self.order_warehouse)
		):
			frappe.throw(
				_(
					"Choose the Company for Orders and the Warehouse for Order Lines first, or untick Read Orders Every Hour."
				),
				frappe.ValidationError,
			)
		if not self.drafts_from and not (self.flags.from_connection_test or self.flags.from_b2bking):
			# Without the day the hourly reading reads nothing (woocommerce/orders.py, read_orders).
			# Not on the store app's own saves (a connection test's result, the B2BKing groups read):
			# a connection ticked without a day before 0.13.3 would lose what the store answered, and
			# the hourly reading already says why it read nothing (the upgrade rehearsal, 5 Dec 2026).
			frappe.throw(
				_(
					"Choose a day in Only Orders Placed From first, or untick Read Orders Every Hour. No orders are read without that day."
				),
				frappe.ValidationError,
			)
		before = self.get_doc_before_save()
		if before is None or not before.read_orders_hourly or not self.hourly_orders_from:
			self.hourly_orders_from = frappe.utils.now_datetime()

	def _check_price_list(self):
		if not self.store_price_list:
			frappe.throw(
				_("Choose the Price List for the Store's Prices, or untick Send Prices to This Store."),
				frappe.ValidationError,
			)
		if not frappe.db.get_value("Price List", self.store_price_list, "selling"):
			frappe.throw(
				_("{0} is not a selling price list. Choose one used for selling.").format(
					self.store_price_list
				),
				frappe.ValidationError,
			)

	def _check_key_shape(self):
		"""WooCommerce keys start ck_ and cs_. Catch a key pasted into the wrong box, without showing it."""
		pairs = (("consumer_key", "ck_", _("Consumer Key")), ("consumer_secret", "cs_", _("Consumer Secret")))
		value = self.get("medusa_secret_key")
		if value and set(str(value)) != {"*"} and not str(value).startswith("sk_"):
			frappe.throw(
				_(
					"A Medusa secret API key starts with sk_. A key that starts with pk_ is a publishable key, which is for the shop's own pages: make a secret one in the Medusa admin."
				),
				frappe.ValidationError,
			)
		for field, prefix, label in pairs:
			value = self.get(field)
			if not value or set(str(value)) == {"*"}:
				continue
			if not str(value).startswith(prefix):
				frappe.throw(
					_(
						"A WooCommerce {0} starts with {1}. Check that it was pasted into the right box."
					).format(label, prefix),
					frappe.ValidationError,
				)

	def _check_paystack(self):
		value = str(self.get("paystack_secret_key") or "")
		if value and set(value) != {"*"} and not value.startswith("sk_"):
			frappe.throw(
				_(
					"A Paystack secret key starts with sk_. One that starts with pk_ is the public key, which is for the shop's own pages."
				),
				frappe.ValidationError,
			)
		if not self.check_paystack:
			self.paystack_since = None
			return
		if not value:
			frappe.throw(
				_("Type the Paystack Secret Key, or untick Check Payments with Paystack."),
				frappe.ValidationError,
			)
		if not self.paystack_since:
			self.paystack_since = frappe.utils.now_datetime()

	def _check_market(self):
		"""A store in a market sells in the market's currency (docs/MARKETS.md). One that is only read may
		keep its prices in another: its orders say in which currency they were paid."""
		if not self.market:
			return
		market = frappe.db.get_value(
			"Bridge Market", self.market, ["currency", "store_price_list"], as_dict=True
		)
		if not market:
			return
		main = self.store_main_currency
		if main and main != market.currency and not self.flags.from_connection_test:
			if cint(self.sending_allowed):
				frappe.throw(
					_(
						"This store's main currency is {0}, but the market {1} is in {2}. Choose a market in {0}, or leave Market empty. To only read the store's orders that were paid in {2}, untick Sending to This Store Is Allowed."
					).format(main, self.market, market.currency),
					frappe.ValidationError,
				)
			if self.has_value_changed("market"):
				frappe.msgprint(
					_(
						"This store keeps its prices in {0} and the market {1} is in {2}. Its orders paid in {2} become draft Sales Orders; an order paid in any other currency waits for a person. Nothing can be sent to this store while it has this market."
					).format(main, self.market, market.currency),
					alert=True,
				)
		if self.send_prices and not market.store_price_list:
			frappe.throw(
				_(
					"Choose the Price List for the Store's Prices on the market {0}, or untick Send Prices to This Store."
				).format(self.market),
				frappe.ValidationError,
			)

	def _check_medusa_surfaces(self):
		"""Each sales surface named for a Medusa store is one of this store's, and named once."""
		rows = self.get("medusa_surfaces") or []
		if rows and self.store_kind != MEDUSA:
			frappe.throw(
				_("Which Company Each Sales Surface Sells For is for a Medusa store only. Empty it."),
				frappe.ValidationError,
			)
		seen = set()
		for row in rows:
			if row.sales_surface in seen:
				frappe.throw(
					_("The sales surface {0} is named twice. Keep one line for it.").format(
						row.sales_surface
					),
					frappe.ValidationError,
				)
			seen.add(row.sales_surface)
			store = frappe.db.get_value("PIM Sales Surface", row.sales_surface, "external_instance")
			if store != self.external_instance:
				frappe.throw(
					_(
						"The sales surface {0} belongs to another store ({1}). Name only this store's sales surfaces, or make one for it in the PIM."
					).format(row.sales_surface, store or "-"),
					frappe.ValidationError,
				)
		if self.send_products and not rows:
			frappe.throw(
				_(
					"Name at least one sales surface under Which Company Each Sales Surface Sells For, or untick Send Products to This Store."
				),
				frappe.ValidationError,
			)


def key_held(name):
	"""Whether the connection holds both halves of a store's key, in Frappe's password store.

	A Medusa store has one key, its secret API key.
	"""
	if not name:
		return False
	if frappe.db.get_value("Bridge Store Connection", name, "store_kind") == MEDUSA:
		return bool(
			frappe.db.sql(
				"""select 1 from `__Auth` where doctype = %s and name = %s and fieldname = 'medusa_secret_key'""",
				("Bridge Store Connection", name),
			)
		)
	held = frappe.db.sql(
		"""select count(distinct fieldname) from `__Auth`
		where doctype = %s and name = %s and fieldname in ('consumer_key', 'consumer_secret')""",
		("Bridge Store Connection", name),
	)[0][0]
	return held == 2
