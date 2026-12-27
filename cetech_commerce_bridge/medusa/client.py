# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The one place where the store app talks to a Medusa store, through its admin API.

Medusa v2's admin API takes a secret API key (``sk_...``) by HTTP Basic: the key as the user
name and an empty password (Medusa's own documentation, read 14 Dec 2026, and tried against a
Medusa 2.24 the same day: the key raw and the key as Basic user name both answered 200). Sent as a
Bearer token it is refused.

Reading goes through ``MedusaClient.get``. Writing goes through ``MedusaWriter``, each way checked
against one address shape before it leaves (``WRITE_PATHS``):

- the stock at one location of one inventory item (`POST /admin/inventory-items/<item>/location-levels/
  <location>`, body ``{"stocked_quantity": n}``);
- what ERPNext delivered of an order, as a fulfilment (17 Dec 2026);
- a product from the PIM's approved listings: made, or its words, pictures, channels and company
  changed; its variants made or changed one at a time, with their prices; a new value of one of
  its choices; and the stock level of a variant it made, at its company's location (18 Dec 2026);
- one company's tax lines (18 Dec 2026), the day's exchange rate (24 Dec 2026) and one company's
  delivery days and times (26 Dec 2026), each at an address CETECH_Medusa made for the Bridge.

A writer is refused for a store whose connection does not allow sending. Nothing here can delete
anything, cancel or refund an order, change a product's status after it is made, or replace a
product's variants all at once: the guard in ``tests/test_bridge_app.py`` fails if a way appears.

The key is read from the store's ``Bridge Store Connection``, from Frappe's encrypted password
store, at the moment of the request. It is never written to a log, an error or a record.

The address has to start with https://. A store on this same machine (``http://localhost``,
``http://127.0.0.1``) is the one exception, for a Medusa run by a developer on a laptop: the key
never leaves the machine.
"""

import re
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

import frappe
import requests
from frappe import _
from frappe.utils import cint
from frappe.utils.password import get_decrypted_password

CONNECTION = "Bridge Store Connection"
KEY_FIELD = "medusa_secret_key"
API_ROOT = "/admin/"
TIMEOUT = (5, 60)  # seconds to connect, seconds to wait for an answer
USER_AGENT = "CETECH-Store-App"
READ_AND_WRITE = "Read and Write"
PAGE_SIZE = 50
# The only ways the store app talks to a Medusa store: read (GET), and two writes (POST).
METHODS = ("GET", "POST")
# The addresses the store app ever writes to at a Medusa store: a stock level, and (from 17 Dec
# 2026, off until the connection asks for it) what ERPNext delivered of an order, as a fulfilment.
STOCK_LEVEL_PATH = re.compile(
	r"^inventory-items/iitem_[A-Za-z0-9]{1,60}/location-levels/sloc_[A-Za-z0-9]{1,60}$"
)
FULFILMENT_PATH = re.compile(r"^orders/order_[A-Za-z0-9]{1,60}/fulfillments$")
# From 18 Dec 2026 (Frank's "yes" to products, prices and channels, off until the connection asks
# for it): a product the store app makes or changes, its variants, a new value of one of its
# choices, and the stock level of a variant it made, at its company's location. Never a delete,
# never a product's variants all at once (Medusa deletes those left out), never a status change.
PRODUCT_PATH = re.compile(r"^products(/prod_[A-Za-z0-9]{1,60})?$")
VARIANT_PATH = re.compile(r"^products/prod_[A-Za-z0-9]{1,60}/variants(/variant_[A-Za-z0-9]{1,60})?$")
OPTION_PATH = re.compile(r"^products/prod_[A-Za-z0-9]{1,60}/options/opt_[A-Za-z0-9]{1,60}$")
NEW_LEVEL_PATH = re.compile(r"^inventory-items/iitem_[A-Za-z0-9]{1,60}/location-levels$")
# From 18 Dec 2026 (Frank's "yes": ERPNext is the one source of tax, off until the connection asks
# for it): one company's tax lines, as its ERPNext template has them, and whether it charges tax.
# CETECH_Medusa's own address for the Bridge (docs/handover/GHANA-TAX.md); Medusa's tax regions and
# rates stay closed to the Bridge's key.
TAX_LINES_PATH = re.compile(r"^bridge/tax-lines$")
# From 24 Dec 2026 (Frank's word to sell in dollars; off until the connection asks for it): the day's
# exchange rate, at CETECH_Medusa's own address for the Bridge. Regions stay closed to the Bridge's key.
RATE_PATH = re.compile(r"^bridge/exchange-rate$")
# Fulfilment blueprint (20 Dec 2026, off until the connection asks for it): a fulfilment the store
# app made is marked shipped, with the courier's tracking, and then delivered.
SHIPMENT_PATH = re.compile(r"^orders/order_[A-Za-z0-9]{1,60}/fulfillments/ful_[A-Za-z0-9]{1,60}/shipments$")
DELIVERED_PATH = re.compile(
	r"^orders/order_[A-Za-z0-9]{1,60}/fulfillments/ful_[A-Za-z0-9]{1,60}/mark-as-delivered$"
)
# Trade prices for business customers (24 Dec 2026, off until the connection asks for it,
# docs/TRADE_PRICES.md): a customer group the store app makes for an ERPNext Customer Group, the
# price list it makes for that group only, and that list's prices, changed in one batch.
CUSTOMER_GROUP_PATH = re.compile(r"^customer-groups$")
PRICE_LIST_PATH = re.compile(r"^price-lists$")
PRICE_LIST_PRICES_PATH = re.compile(r"^price-lists/plist_[A-Za-z0-9]{1,60}/prices/batch$")
# And a trade customer put in, or taken out of, a group the store app made (never a customer's own record).
GROUP_CUSTOMERS_PATH = re.compile(r"^customer-groups/cusgroup_[A-Za-z0-9]{1,60}/customers$")
# From 24 Dec 2026 (off until the connection asks for it): a product category made or changed from
# the PIM's. Never deleted.
CATEGORY_PATH = re.compile(r"^product-categories(/pcat_[A-Za-z0-9]{1,60})?$")
# From 26 Dec 2026 (the owner: for a shop connected to ERPNext, the ERPNext admins have the final
# say): one company's delivery days and times, worked out for each shop of the store, at
# CETECH_Medusa's own address for the Bridge (docs/COMPANY_SETTINGS_FOR_SHOPS.md). Among WRITE_PATHS
# by the owner's word, as every address the store app writes to: tests/test_bridge_app.py holds the
# list. Off until the connection asks for it; the box on the connection is refused wherever the
# address is not on the list (`may_send_delivery_settings`).
DELIVERY_SETTINGS = "bridge/delivery-settings"
DELIVERY_SETTINGS_PATH = re.compile(r"^bridge/delivery-settings$")
WRITE_PATHS = (
	STOCK_LEVEL_PATH,
	FULFILMENT_PATH,
	SHIPMENT_PATH,
	DELIVERED_PATH,
	PRODUCT_PATH,
	VARIANT_PATH,
	OPTION_PATH,
	NEW_LEVEL_PATH,
	TAX_LINES_PATH,
	CATEGORY_PATH,
	RATE_PATH,
	CUSTOMER_GROUP_PATH,
	PRICE_LIST_PATH,
	PRICE_LIST_PRICES_PATH,
	GROUP_CUSTOMERS_PATH,
	DELIVERY_SETTINGS_PATH,
)
TAX_LINES_FIELDS = frozenset({"company", "enabled", "included_in_price", "lines", "source"})
TAX_LINE_FIELDS = frozenset({"code", "name", "rate"})
TAX_CODE = re.compile(r"^[A-Z0-9_-]{1,32}$")
COMPANY_WORD = re.compile(r"^[a-z0-9_-]{1,40}$")
MOST_TAX_LINES = 10
PRICE_FIELDS = frozenset({"id", "variant_id", "currency_code", "amount", "min_quantity", "max_quantity"})
RATE_FIELDS = frozenset({"from", "to", "rate", "date", "valid_until", "source"})
RATE_NUMBER = re.compile(r"^[0-9]{1,6}(\.[0-9]{1,9})?$")
# A company's delivery days and times, as docs/COMPANY_SETTINGS_FOR_SHOPS.md writes them. Nothing
# else may be in the document: what is not named here never leaves.
DAYS_AND_TIMES_FIELDS = frozenset({"version", "company", "as_of", "channels"})
SHOP_SET_FIELDS = frozenset(
	{"timezone", "closed_weekdays", "closed", "open", "same_day", "next_day", "countries"}
)
SAME_DAY_FIELDS = frozenset({"order_by", "free_before", "counted_from", "included"})
NEXT_DAY_FIELDS = frozenset({"order_by", "counted_from", "included"})
NAMED_DAY_FIELDS = frozenset({"date", "name"})
WEEKDAY_NAMES = frozenset({"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"})
EVERY_CHANNEL = "*"
SALES_CHANNEL = re.compile(r"^sc_[A-Za-z0-9]{1,60}$")
COUNTRY_CODE = re.compile(r"^[A-Z]{2}$")
PLAIN_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
HOUR = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
MOMENT = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
# What a product's change may carry. `variants` is left out on purpose: Medusa replaces a
# product's whole list of variants with it, and deletes the ones left out. `status` goes only
# when a product is made.
PRODUCT_FIELDS = frozenset(
	{
		"title",
		"subtitle",
		"description",
		"handle",
		"thumbnail",
		"images",
		"metadata",
		"external_id",
		"sales_channels",
		"shipping_profile_id",
		"discountable",
		"categories",
	}
)
# What a category's change may carry. Whether customers see it goes only when it is made, as its web path.
CATEGORY_FIELDS = frozenset({"name", "description", "external_id", "parent_category_id"})
NEW_CATEGORY_FIELDS = CATEGORY_FIELDS | {"handle", "is_active", "is_internal"}
NEW_PRODUCT_FIELDS = PRODUCT_FIELDS | {"status", "options", "variants"}
VARIANT_FIELDS = frozenset(
	{
		"title",
		"sku",
		"barcode",
		"options",
		"prices",
		"manage_inventory",
		"allow_backorder",
		"metadata",
		"thumbnail",
		# How many of which inventory item a pack is counted from; only when it is made.
		"inventory_items",
		# One pack as it leaves the shop: grams and millimetres.
		"weight",
		"length",
		"width",
		"height",
	}
)
NEW_STATUSES = ("draft", "published")
LINE_ID = re.compile(r"^ordli_[A-Za-z0-9]{1,60}$")
# What a fulfilment made when a pick-up order is ready carries in its metadata (medusa/collection.py):
# the store app's own mark, and the last day to collect when the shop keeps one (CETECH-ERPNext issue 204).
READY_TO_COLLECT = "cetech_ready_to_collect"
COLLECT_BY = "cetech_collect_by"
A_DAY = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
# Medusa's own record numbers, as the store app passes them back into an address.
MEDUSA_ID = re.compile(r"^[a-z]{2,10}_[A-Za-z0-9]{1,60}$")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


class StoreUnreachable(Exception):
	"""The store did not answer: the address is wrong, the server is down, or the line dropped."""


class AnswerLost(Exception):
	"""The request went out, and no answer came back. The store may have acted on it."""


class SendingNotAllowed(Exception):
	"""This store's connection does not allow sending: not Read and Write, or not switched on."""


class StoreRefused(Exception):
	"""The store answered no. ``status`` is the HTTP status; the text never holds the key."""

	def __init__(self, status, text):
		super().__init__(text)
		self.status = status


class NoKey(StoreRefused):
	"""No key has been entered on the store's connection, so nothing was asked of the store."""

	def __init__(self):
		super().__init__(0, "No key has been entered for this store.")


def no_key_words():
	return _(
		"No key has been entered on this store's connection yet, so nothing was asked of the store. A System Manager enters the Medusa secret API key under The Store's Key on the Store Connection and saves, then presses Test the connection."
	)


def why_unreachable(exc):
	"""Why a store could not be reached, in words; the web library's own name for it stays off screen."""
	code = str(exc)
	if "Timeout" in code:
		return _("it did not answer in time")
	if "SSL" in code:
		return _("its security certificate was not accepted")
	if code in ("InvalidURL", "MissingSchema", "InvalidSchema", "InvalidHeader"):
		return _("its address cannot be used")
	return _("no connection could be made to it")


def address_allowed(address):
	"""True for an https address, or an http address on this same machine."""
	parts = urlsplit(str(address or "").strip())
	scheme = parts.scheme.lower()
	if scheme == "https" and parts.hostname:
		return True
	return scheme == "http" and (parts.hostname or "").lower() in LOCAL_HOSTS


@dataclass(frozen=True)
class Answer:
	data: object
	count: int | None


def _variant_of(price_set):
	return ((price_set or {}).get("variant") or {}).get("id")


class MedusaClient:
	"""Reads from one Medusa store's admin API."""

	def __init__(self, connection):
		doc = frappe.db.get_value(CONNECTION, connection, ["name", "store_address"], as_dict=True)
		if not doc:
			frappe.throw(
				_("There is no connection for store {0}.").format(connection), frappe.DoesNotExistError
			)
		self.connection = doc.name
		self.base = (doc.store_address or "").rstrip("/")
		if not address_allowed(self.base):
			raise StoreRefused(0, "The store's address does not start with https://.")
		self._options = {}

	# Reading
	# -------

	def get(self, path, params=None):
		"""Read one answer from the store. Raises StoreUnreachable or StoreRefused."""
		return self._call("GET", path, params=params)

	def all_pages(self, path, key, params=None, limit=None):
		"""Every row of a list, read a page at a time. ``key`` names the list in Medusa's answer."""
		rows, offset = [], 0
		while True:
			answer = self.get(path, {**(params or {}), "limit": PAGE_SIZE, "offset": offset})
			data = answer.data if isinstance(answer.data, dict) else {}
			page = data.get(key) or []
			rows.extend(page)
			offset += len(page)
			if not page or answer.count is None or offset >= answer.count:
				break
			if limit and len(rows) >= limit:
				break
		return rows

	def stock_locations(self):
		return self.all_pages("stock-locations", "stock_locations", {"fields": "id,name,metadata"})

	def location_channels(self):
		"""``{stock location id: the ids of the sales channels it is linked to}``: a shop sells only stock
		of the locations linked to it."""
		rows = self.all_pages("stock-locations", "stock_locations", {"fields": "id,*sales_channels"})
		return {
			row.get("id"): {channel.get("id") for channel in row.get("sales_channels") or []} for row in rows
		}

	def delivery_sets(self):
		"""Every stock location with its fulfilment sets (delivery or pick-up), their service zones, each
		zone's areas and its shipping options: what the shop offers its customers, and where. As Medusa's
		own Locations page asks for them. No price is asked for."""
		return self.all_pages("stock-locations", "stock_locations", {"fields": DELIVERY_SET_FIELDS})

	def inventory_items(self):
		"""Every inventory item, each with its stock at every location."""
		return self.all_pages(
			"inventory-items", "inventory_items", {"fields": "id,sku,title,*location_levels"}
		)

	def inventory_item(self, item_id):
		_check_id(item_id)
		answer = self.get(f"inventory-items/{item_id}", {"fields": "id,sku,*location_levels"})
		data = answer.data if isinstance(answer.data, dict) else {}
		return data.get("inventory_item") or {}

	def orders(self, created_from):
		"""Every order placed from this moment (an ISO date and time, UTC), oldest first."""
		return self.all_pages(
			"orders",
			"orders",
			{
				"created_at[$gte]": created_from,
				"order": "created_at",
				"fields": ORDER_FIELDS,
			},
		)

	def order(self, order_id):
		"""One order, with its lines and its fulfilments."""
		_check_id(order_id)
		answer = self.get(f"orders/{order_id}", {"fields": FULFILMENT_FIELDS})
		data = answer.data if isinstance(answer.data, dict) else {}
		return data.get("order") or {}

	def reservations(self, line_item_ids):
		"""Where Medusa holds each order line: its reservations, with their stock locations."""
		ids = [line for line in line_item_ids if line]
		for line in ids:
			_check_id(line)
		if not ids:
			return []
		return self.all_pages(
			"reservations",
			"reservations",
			{"line_item_id[]": ids, "fields": "id,line_item_id,inventory_item_id,location_id,quantity"},
		)

	def store(self):
		"""The store's own record: its name and its metadata (``channel_companies``)."""
		stores = self.all_pages("stores", "stores", {"fields": "id,name,metadata"})
		return stores[0] if stores else {}

	def sales_channels(self):
		return self.all_pages("sales-channels", "sales_channels", {"fields": "id,name,is_disabled"})

	def regions(self):
		return self.all_pages("regions", "regions", {"fields": "id,name,currency_code"})

	def shipping_profiles(self):
		return self.all_pages("shipping-profiles", "shipping_profiles", {"fields": "id,name,type"})

	def tax_lines(self, company=None):
		"""Each company's tax lines as Medusa holds them: ``[{company, set_by_bridge, enabled, lines, ...}]``."""
		params = None
		if company is not None:
			if not COMPANY_WORD.match(str(company)):
				raise ValueError("a company's short word at Medusa is expected")
			params = {"company": company}
		answer = self.get("bridge/tax-lines", params)
		data = answer.data if isinstance(answer.data, dict) else {}
		return data.get("tax_lines") or []

	def products_by(self, external_id=None, sku=None, barcode=None):
		"""Products with this ``external_id``, or holding one of these SKUs or barcodes, with their variants.

		Medusa 2 takes a product's SKU filter as ``variants[sku]`` and ignores a bare ``sku``
		(it then answers with every product: found on staging, 18 Dec 2026). So each SKU is asked
		for on its own, and every answer is checked here as well: only products that really
		have the external_id or one of the SKUs or barcodes are returned.
		"""
		if [external_id, sku, barcode].count(None) != 2:
			raise ValueError("products are looked up by external_id, sku or barcode, one at a time")
		if external_id is not None:
			rows = self.all_pages(
				"products", "products", {"fields": PRODUCT_READ_FIELDS, "external_id": external_id}
			)
			return [row for row in rows if row.get("external_id") == external_id]
		field, wanted = ("sku", sku) if sku is not None else ("barcode", barcode)
		wanted = [wanted] if isinstance(wanted, str) else list(wanted)
		found = {}
		for one in wanted:
			rows = self.all_pages(
				"products", "products", {"fields": PRODUCT_READ_FIELDS, f"variants[{field}]": one}
			)
			for row in rows:
				if any(variant.get(field) == one for variant in row.get("variants") or []):
					found.setdefault(row.get("id"), row)
		return list(found.values())

	def price_list_prices(self, price_list_id):
		"""The prices a price list holds: ``[{id, variant_id, currency_code, amount, min_quantity, max_quantity}]``."""
		_check_id(price_list_id)
		# Medusa names a price's variant only when it is asked for it by this longer way.
		answer = self.get(
			f"price-lists/{price_list_id}", {"fields": "id,*prices,prices.price_set.variant.id"}
		)
		data = answer.data if isinstance(answer.data, dict) else {}
		prices = (data.get("price_list") or {}).get("prices") or []
		return [
			{**price, "variant_id": price.get("variant_id") or _variant_of(price.get("price_set"))}
			for price in prices
		]

	def all_products(self):
		"""Every product at the store, as customers would see it: for the comparison (medusa/comparison.py)."""
		return self.all_pages("products", "products", {"fields": COMPARED_FIELDS})

	def product(self, product_id):
		"""One product, with its choices, its variants and their inventory items."""
		_check_id(product_id)
		answer = self.get(f"products/{product_id}", {"fields": PRODUCT_READ_FIELDS})
		data = answer.data if isinstance(answer.data, dict) else {}
		return data.get("product") or {}

	def category_by(self, external_id=None, handle=None):
		"""The product category with this ``external_id`` (the PIM's code), or this web path; else None."""
		if (external_id is None) == (handle is None):
			raise ValueError("a category is looked up by external_id or handle, one at a time")
		field, value = ("external_id", external_id) if external_id is not None else ("handle", handle)
		rows = self.all_pages(
			"product-categories", "product_categories", {"fields": CATEGORY_READ_FIELDS, field: value}
		)
		return next((row for row in rows if row.get(field) == value), None)

	def shipping_option_location(self, option_id):
		"""The stock location a shipping option sends from, or None. Asked once for each option."""
		return self._option(option_id)["location"]

	def customer_collects(self, option_id):
		"""True when the shop itself keeps this shipping option as a pick-up (``medusa/delivery_choices.py``
		says where). Asked together with its stock location, so it costs no reading of its own."""
		return self._option(option_id)["set"] == PICKUP_SET

	# Inside
	# ------

	def _option(self, option_id):
		if option_id not in self._options:
			self._options[option_id] = self._read_option(option_id)
		return self._options[option_id]

	def _read_option(self, option_id):
		_check_id(option_id)
		try:
			answer = self.get(f"shipping-options/{option_id}", {"fields": OPTION_FIELDS})
		except StoreRefused:
			return {"location": None, "set": None}
		option = (answer.data or {}).get("shipping_option") or {}
		found = (option.get("service_zone") or {}).get("fulfillment_set") or {}
		return {
			"location": (found.get("location") or {}).get("id"),
			"set": str(found.get("type") or "").strip().lower(),
		}

	def _call(self, method, path, params=None, body=None):
		if method not in METHODS or (
			method == "POST" and not any(shape.match(str(path)) for shape in WRITE_PATHS)
		):
			raise ValueError(
				"the store app only reads, sets stock levels, fulfils orders, marks them shipped and delivered, sends products, tax lines, the exchange rate and delivery days and times to a Medusa store"
			)
		url = self._url(path)
		auth = self._auth()
		try:
			response = requests.request(
				method,
				url,
				params=params,
				json=body,
				auth=auth,
				timeout=TIMEOUT,
				headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
				allow_redirects=False,
			)
		except requests.RequestException as exc:
			if method == "GET" or _never_left(exc):
				raise StoreUnreachable(type(exc).__name__) from None
			raise AnswerLost(type(exc).__name__) from None
		if response.status_code != 200:
			raise StoreRefused(response.status_code, _store_says(response))
		try:
			data = response.json()
		except ValueError:
			if method == "GET":
				raise StoreRefused(response.status_code, "The store's answer was not readable.") from None
			raise AnswerLost("The store's answer was not readable.") from None
		count = data.get("count") if isinstance(data, dict) else None
		return Answer(data=data, count=count if isinstance(count, int) else None)

	def _url(self, path):
		path = str(path).lstrip("/")
		if ".." in path or "://" in path or "?" in path:
			raise ValueError("a path inside the store's admin API is expected")
		return self.base + API_ROOT + path

	def _auth(self):
		key = get_decrypted_password(CONNECTION, self.connection, KEY_FIELD, raise_exception=False)
		if not key:
			raise NoKey()
		# Medusa's secret key by HTTP Basic: the key as the user name, no password.
		return (key, "")


class MedusaWriter(MedusaClient):
	"""Sets stock levels, fulfils orders and sends products to one Medusa store, and reads as the client does.

	Refuses to be made for a store whose connection does not allow sending.
	"""

	def __init__(self, connection):
		super().__init__(connection)
		allowed = frappe.db.get_value(
			CONNECTION, self.connection, ["key_access", "sending_allowed"], as_dict=True
		)
		if allowed.key_access != READ_AND_WRITE or not cint(allowed.sending_allowed):
			raise SendingNotAllowed(
				"Sending to this store is not allowed: its connection needs What the Key May Do set to Read and Write, "
				"and Sending to This Store Is Allowed ticked."
			)

	def set_stocked_quantity(self, item_id, location_id, quantity):
		"""Set how many of one inventory item a location holds. Returns that location's level as Medusa shows it."""
		path = f"inventory-items/{quote(str(item_id))}/location-levels/{quote(str(location_id))}"
		if not STOCK_LEVEL_PATH.match(path):
			raise ValueError("an inventory item and a stock location of Medusa are expected")
		if not isinstance(quantity, int) or quantity < 0:
			raise ValueError("a whole number, nought or more, is expected")
		answer = self._call(
			"POST",
			path,
			params={"fields": "id,sku,*location_levels"},
			body={"stocked_quantity": quantity},
		)
		item = (answer.data or {}).get("inventory_item") or {}
		for level in item.get("location_levels") or []:
			if level.get("location_id") == location_id:
				return level
		return {}

	def create_fulfilment(self, order_id, location_id, lines, delivery_note):
		"""Mark these lines of an order as sent from a location. Returns the order as Medusa shows it.

		`lines`: {Medusa line id: whole quantity}. The Delivery Note's name goes in the fulfilment's
		metadata, so that a second try can see it is already there.
		"""
		_check_id(order_id)
		_check_id(location_id)
		path = f"orders/{order_id}/fulfillments"
		if not FULFILMENT_PATH.match(path):
			raise ValueError("an order of Medusa is expected")
		items = []
		for line, quantity in (lines or {}).items():
			if not LINE_ID.match(str(line)) or not isinstance(quantity, int) or quantity <= 0:
				raise ValueError("order lines of Medusa with whole quantities above nought are expected")
			items.append({"id": line, "quantity": quantity})
		if not items or not str(delivery_note or "").strip():
			raise ValueError("lines and a Delivery Note are expected")
		answer = self._call(
			"POST",
			path,
			params={"fields": FULFILMENT_FIELDS},
			body={
				"items": items,
				"location_id": location_id,
				"metadata": {"erpnext_delivery_note": str(delivery_note)},
			},
		)
		return (answer.data or {}).get("order") or {}

	def create_collection_fulfilment(self, order_id, location_id, lines, ready_key, collect_by=None):
		"""Mark these lines of a pick-up order as ready to collect at a location: a fulfilment, at the
		same address as ``create_fulfilment``. Returns the order as Medusa shows it.

		`ready_key` goes in the fulfilment's metadata (``cetech_ready_to_collect``), so that a second try
		can see it is already there. `collect_by`: the last day to collect as YYYY-MM-DD, sent as
		``cetech_collect_by`` only when there is one.
		"""
		_check_id(order_id)
		_check_id(location_id)
		path = f"orders/{order_id}/fulfillments"
		if not FULFILMENT_PATH.match(path):
			raise ValueError("an order of Medusa is expected")
		items = []
		for line, quantity in (lines or {}).items():
			if not LINE_ID.match(str(line)) or not isinstance(quantity, int) or quantity <= 0:
				raise ValueError("order lines of Medusa with whole quantities above nought are expected")
			items.append({"id": line, "quantity": quantity})
		if not items or not str(ready_key or "").strip():
			raise ValueError("lines and a key are expected")
		metadata = {READY_TO_COLLECT: str(ready_key)}
		if collect_by:
			if not A_DAY.match(str(collect_by)):
				raise ValueError("the last day to collect is expected as YYYY-MM-DD")
			metadata[COLLECT_BY] = str(collect_by)
		answer = self._call(
			"POST",
			path,
			params={"fields": FULFILMENT_FIELDS},
			body={"items": items, "location_id": location_id, "metadata": metadata},
		)
		return (answer.data or {}).get("order") or {}

	def ship_fulfilment(self, order_id, fulfilment_id, lines, labels=None, metadata=None):
		"""Mark a fulfilment of an order as shipped. Returns the order as Medusa shows it.

		`lines`: {Medusa line id: whole quantity}, as the fulfilment holds them. `labels`: the
		courier's tracking, [{tracking_number, tracking_url, label_url}], web addresses only.
		"""
		_check_id(order_id)
		_check_id(fulfilment_id)
		path = f"orders/{order_id}/fulfillments/{fulfilment_id}/shipments"
		if not SHIPMENT_PATH.match(path):
			raise ValueError("a fulfilment of an order of Medusa is expected")
		items = []
		for line, quantity in (lines or {}).items():
			if not LINE_ID.match(str(line)) or not isinstance(quantity, int) or quantity <= 0:
				raise ValueError("order lines of Medusa with whole quantities above nought are expected")
			items.append({"id": line, "quantity": quantity})
		if not items:
			raise ValueError("lines are expected")
		body = {"items": items, "metadata": dict(metadata or {})}
		checked = []
		for label in labels or []:
			number = str(label.get("tracking_number") or "").strip()
			url = str(label.get("tracking_url") or "").strip()
			if not number or not WEB_ADDRESS.match(url):
				raise ValueError("a label needs a tracking number and a web address")
			checked.append({"tracking_number": number, "tracking_url": url, "label_url": url})
		if checked:
			body["labels"] = checked
		answer = self._call("POST", path, params={"fields": FULFILMENT_FIELDS}, body=body)
		return (answer.data or {}).get("order") or {}

	def mark_delivered(self, order_id, fulfilment_id):
		"""Mark a fulfilment of an order as delivered. Returns the order as Medusa shows it."""
		_check_id(order_id)
		_check_id(fulfilment_id)
		path = f"orders/{order_id}/fulfillments/{fulfilment_id}/mark-as-delivered"
		if not DELIVERED_PATH.match(path):
			raise ValueError("a fulfilment of an order of Medusa is expected")
		answer = self._call("POST", path, params={"fields": FULFILMENT_FIELDS}, body={})
		return (answer.data or {}).get("order") or {}

	def create_product(self, body):
		"""Make one product, with its choices and variants. Returns the product as Medusa shows it."""
		_check_body(body, NEW_PRODUCT_FIELDS, "a new product")
		if body.get("status") not in NEW_STATUSES:
			raise ValueError("a new product is made as a draft or published")
		for variant in body.get("variants") or []:
			_check_body(variant, VARIANT_FIELDS, "a variant")
		answer = self._call("POST", "products", params={"fields": PRODUCT_READ_FIELDS}, body=body)
		return (answer.data or {}).get("product") or {}

	def update_product(self, product_id, body):
		"""Change a product's words, pictures, channels and metadata. Never its variants or status."""
		_check_id(product_id)
		_check_body(body, PRODUCT_FIELDS, "a product's change")
		path = f"products/{product_id}"
		if not PRODUCT_PATH.match(path):
			raise ValueError("a product of Medusa is expected")
		answer = self._call("POST", path, params={"fields": PRODUCT_READ_FIELDS}, body=body)
		return (answer.data or {}).get("product") or {}

	def save_variant(self, product_id, variant_id, body):
		"""Make a variant of a product (no ``variant_id``), or change one. Returns the product."""
		_check_id(product_id)
		if variant_id:
			_check_id(variant_id)
		_check_body(body, VARIANT_FIELDS, "a variant")
		path = f"products/{product_id}/variants" + (f"/{variant_id}" if variant_id else "")
		if not VARIANT_PATH.match(path):
			raise ValueError("a variant of a Medusa product is expected")
		answer = self._call("POST", path, params={"fields": PRODUCT_READ_FIELDS}, body=body)
		return (answer.data or {}).get("product") or {}

	def save_option_values(self, product_id, option_id, title, values):
		"""Give one choice of a product these values (its own and new ones). Returns the product."""
		_check_id(product_id)
		_check_id(option_id)
		path = f"products/{product_id}/options/{option_id}"
		if not OPTION_PATH.match(path):
			raise ValueError("a choice of a Medusa product is expected")
		values = [str(value) for value in values or [] if str(value or "").strip()]
		if not values or not str(title or "").strip():
			raise ValueError("a choice's name and values are expected")
		answer = self._call(
			"POST", path, params={"fields": PRODUCT_READ_FIELDS}, body={"title": title, "values": values}
		)
		return (answer.data or {}).get("product") or {}

	def create_customer_group(self, name, metadata):
		"""Make a customer group. Returns its id."""
		body = {"name": str(name)[:140], "metadata": dict(metadata or {})}
		answer = self._call("POST", "customer-groups", body=body)
		return ((answer.data or {}).get("customer_group") or {}).get("id")

	def create_price_list(self, title, description, group_id, metadata):
		"""Make a price list that replaces the price everyone pays, for one customer group only. Returns its id."""
		_check_id(group_id)
		body = {
			"title": str(title)[:140],
			"description": str(description)[:500],
			"type": "override",
			"status": "active",
			"rules": {"customer.groups.id": [group_id]},
			"metadata": dict(metadata or {}),
		}
		answer = self._call("POST", "price-lists", body=body)
		return ((answer.data or {}).get("price_list") or {}).get("id")

	def create_sale_list(self, title, description, starts_at, ends_at, channel, metadata):
		"""Make a price list of type sale for one sales channel, between two moments. Returns its id."""
		_check_id(channel)
		body = {
			"title": str(title)[:140],
			"description": str(description)[:500],
			"type": "sale",
			"status": "active",
			"starts_at": starts_at,
			"ends_at": ends_at,
			"rules": {"sales_channel_id": [channel]},
			"metadata": dict(metadata or {}),
		}
		answer = self._call("POST", "price-lists", body=body)
		return ((answer.data or {}).get("price_list") or {}).get("id")

	def change_price_list_prices(self, price_list_id, create=(), update=(), delete=()):
		"""Add, change and take off prices of one price list in one request. Returns Medusa's answer."""
		_check_id(price_list_id)
		path = f"price-lists/{price_list_id}/prices/batch"
		if not PRICE_LIST_PRICES_PATH.match(path):
			raise ValueError("a Medusa price list is expected")
		for row in [*create, *update]:
			if set(row) - PRICE_FIELDS or not row.get("variant_id"):
				raise ValueError(
					"a price list price has a variant, a currency, an amount and quantities only"
				)
		for price_id in delete:
			_check_id(price_id)
		body = {"create": list(create), "update": list(update), "delete": list(delete)}
		answer = self._call("POST", path, body=body)
		return answer.data or {}

	def change_group_customers(self, group_id, add=(), remove=()):
		"""Put customers in a customer group and take others out. Returns Medusa's answer."""
		_check_id(group_id)
		path = f"customer-groups/{group_id}/customers"
		if not GROUP_CUSTOMERS_PATH.match(path):
			raise ValueError("a Medusa customer group is expected")
		for customer in [*add, *remove]:
			_check_id(customer)
		answer = self._call("POST", path, body={"add": list(add), "remove": list(remove)})
		return answer.data or {}

	def save_category(self, category_id, body):
		"""Make a product category (no ``category_id``), or change one. Returns it as Medusa shows it."""
		if category_id:
			_check_id(category_id)
		_check_body(body, CATEGORY_FIELDS if category_id else NEW_CATEGORY_FIELDS, "a category")
		if ("name" in body or not category_id) and not str(body.get("name") or "").strip():
			raise ValueError("a category's name is expected")
		path = "product-categories" + (f"/{category_id}" if category_id else "")
		if not CATEGORY_PATH.match(path):
			raise ValueError("a category of Medusa is expected")
		answer = self._call("POST", path, params={"fields": CATEGORY_READ_FIELDS}, body=body)
		return (answer.data or {}).get("product_category") or {}

	def set_tax_lines(self, body):
		"""Give one company these tax lines, or none (``enabled`` false). Returns them as Medusa shows them."""
		_check_tax_lines(body)
		answer = self._call("POST", "bridge/tax-lines", body=body)
		return (answer.data or {}).get("tax_lines") or {}, bool((answer.data or {}).get("changed"))

	def set_rate(self, rate):
		"""Give Medusa the day's exchange rate. Returns it as Medusa holds it, and whether that is new."""
		_check_rate(rate)
		answer = self._call("POST", "bridge/exchange-rate", body=rate)
		return (answer.data or {}).get("exchange_rate"), bool((answer.data or {}).get("changed"))

	def set_delivery_settings(self, body):
		"""Give Medusa one company's delivery days and times. Returns Medusa's answer: ``kept`` is
		false when Medusa already holds a newer document for that company."""
		_check_delivery_settings(body)
		answer = self._call("POST", DELIVERY_SETTINGS, body=body)
		return answer.data if isinstance(answer.data, dict) else {}

	def create_stock_level(self, item_id, location_id):
		"""Give an inventory item a stock level of nought at a location. Returns the item's levels."""
		_check_id(item_id)
		_check_id(location_id)
		path = f"inventory-items/{item_id}/location-levels"
		if not NEW_LEVEL_PATH.match(path):
			raise ValueError("an inventory item of Medusa is expected")
		answer = self._call(
			"POST",
			path,
			params={"fields": "id,sku,*location_levels"},
			body={"location_id": location_id, "stocked_quantity": 0},
		)
		item = (answer.data or {}).get("inventory_item") or {}
		return item.get("location_levels") or []


def may_send_delivery_settings():
	"""Whether the store app may write to Medusa's address for a company's delivery days and times."""
	return any(shape.match(DELIVERY_SETTINGS) for shape in WRITE_PATHS)


def _check_delivery_settings(body):
	"""The form of docs/COMPANY_SETTINGS_FOR_SHOPS.md, and nothing beside it."""
	_check_body(body, DAYS_AND_TIMES_FIELDS, "a company's delivery days and times")
	if set(body) != DAYS_AND_TIMES_FIELDS or body["version"] != 1:
		raise ValueError("delivery days and times say version 1, company, as_of and channels")
	if not COMPANY_WORD.match(str(body["company"] or "")):
		raise ValueError("a company's short word at Medusa is expected")
	if not isinstance(body["as_of"], str) or not MOMENT.match(body["as_of"]):
		raise ValueError("as_of is a moment in UTC, such as 2026-12-26T18:40:00Z")
	channels = body["channels"]
	if not isinstance(channels, dict) or EVERY_CHANNEL not in channels:
		raise ValueError('channels holds "*" for every shop, and one entry for each sales channel')
	for key, found in channels.items():
		if key != EVERY_CHANNEL and not SALES_CHANNEL.match(str(key)):
			raise ValueError(
				f"a sales channel of Medusa is written sc_ and then letters and digits, and {str(key)[:80]} is not"
			)
		_check_delivery_set(found, countries=True)


def _check_delivery_set(found, countries=False):
	if not isinstance(found, dict) or not set(found) <= SHOP_SET_FIELDS:
		raise ValueError("a shop's delivery days and times carry only what the contract names")
	if set(found) | {"countries"} != SHOP_SET_FIELDS or ("countries" in found and not countries):
		raise ValueError("a shop's delivery days and times are always whole")
	if not isinstance(found["timezone"], str) or not found["timezone"]:
		raise ValueError("a time zone is expected")
	weekdays = found["closed_weekdays"]
	if not isinstance(weekdays, list) or not set(weekdays) <= WEEKDAY_NAMES:
		raise ValueError("days of the week are written in English small letters")
	for days in (found["closed"], found["open"]):
		if not isinstance(days, list):
			raise ValueError("closed and open are lists of days")
		for day in days:
			if (
				not isinstance(day, dict)
				or set(day) != NAMED_DAY_FIELDS
				or not PLAIN_DATE.match(str(day["date"]))
				or not isinstance(day["name"], str)
			):
				raise ValueError("a day says its date and its name")
	for key, fields, hours in (
		("same_day", SAME_DAY_FIELDS, ("order_by", "free_before")),
		("next_day", NEXT_DAY_FIELDS, ("order_by",)),
	):
		times = found[key]
		if not isinstance(times, dict) or set(times) != fields:
			raise ValueError("cut-off times carry only what the contract names")
		if not all(HOUR.match(str(times[hour])) for hour in hours):
			raise ValueError("a cut-off time is written as 15:00")
		if times["counted_from"] != "payment" or times["included"] not in (True, False):
			raise ValueError("a cut-off time is counted from payment, and says whether its minute counts")
	for code, there in (found.get("countries") or {}).items():
		if not COUNTRY_CODE.match(str(code)):
			raise ValueError("a country is written by its two capital letters")
		_check_delivery_set(there)


def _check_rate(rate):
	_check_body(rate, RATE_FIELDS, "an exchange rate")
	if set(rate) != RATE_FIELDS or not all(isinstance(value, str) and value for value in rate.values()):
		raise ValueError("an exchange rate says from, to, rate, date, valid_until and source, each as text")
	if not RATE_NUMBER.match(rate["rate"]) or float(rate["rate"]) <= 0:
		raise ValueError("an exchange rate is a number above nought")


def _check_tax_lines(body):
	"""Medusa's own rules for a company's tax lines (CETECH_Medusa docs/handover/GHANA-TAX.md)."""
	_check_body(body, TAX_LINES_FIELDS, "a company's tax lines")
	if not COMPANY_WORD.match(str(body.get("company") or "")):
		raise ValueError("a company's short word at Medusa is expected")
	if body.get("enabled") not in (True, False) or body.get("included_in_price") is not True:
		raise ValueError("tax lines say whether the company charges tax, and are always inside the price")
	lines = body.get("lines")
	if not isinstance(lines, list) or len(lines) > MOST_TAX_LINES or (body["enabled"] and not lines):
		raise ValueError(f"a company that charges tax has 1 to {MOST_TAX_LINES} tax lines")
	codes = set()
	for line in lines:
		_check_body(line, TAX_LINE_FIELDS, "a tax line")
		code, name, rate = line.get("code"), str(line.get("name") or "").strip(), line.get("rate")
		if not TAX_CODE.match(str(code or "")) or code in codes:
			raise ValueError("each tax line has its own code: 1 to 32 capitals, digits, - or _")
		if not name or len(name) > 60:
			raise ValueError("a tax line's name is 1 to 60 characters")
		if isinstance(rate, bool) or not isinstance(rate, int | float) or not 0 < rate <= 100:
			raise ValueError("a tax line's rate is a percentage above 0, at most 100")
		codes.add(code)
	source = body.get("source")
	if source is not None and not (
		isinstance(source, dict)
		and all(
			isinstance(key, str) and len(key) <= 40 and isinstance(value, str) and len(value) <= 140
			for key, value in source.items()
		)
	):
		raise ValueError("a tax lines' source is short texts")


def _check_body(body, allowed, what):
	if not isinstance(body, dict) or not body:
		raise ValueError(f"{what} is expected")
	extra = sorted(set(body) - allowed)
	if extra:
		raise ValueError(f"{what} may not carry {', '.join(extra)}")


PRODUCT_READ_FIELDS = ",".join(
	(
		"id",
		"title",
		"handle",
		"status",
		"external_id",
		"metadata",
		"*options",
		"*options.values",
		"*variants",
		"*variants.options",
		"*variants.prices",
		"*variants.inventory_items",
		"*sales_channels",
	)
)

# What the comparison holds against what was sent.
COMPARED_FIELDS = ",".join(
	(
		"id",
		"title",
		"description",
		"thumbnail",
		"status",
		"external_id",
		"metadata",
		"*variants",
		"*variants.prices",
		"*sales_channels",
	)
)

CATEGORY_READ_FIELDS = "id,name,description,handle,external_id,parent_category_id"

# Medusa's word for a fulfilment set that customers collect from. Any other set delivers.
PICKUP_SET = "pickup"

# What one shipping option is asked for: the kind of its fulfilment set and where that set sends from.
OPTION_FIELDS = "id,service_zone.fulfillment_set.type,*service_zone.fulfillment_set.location"

# A location's delivery and pick-up sets, with each zone's areas and options (medusa/delivery_choices.py).
DELIVERY_SET_FIELDS = (
	"id,name,*fulfillment_sets,*fulfillment_sets.service_zones,"
	"*fulfillment_sets.service_zones.geo_zones,*fulfillment_sets.service_zones.shipping_options"
)

FULFILMENT_FIELDS = "id,display_id,status,fulfillment_status,*items,*items.detail,*fulfillments"
# A web address a tracking label may carry.
WEB_ADDRESS = re.compile(r"^https?://[^\s<>\"']{3,500}$")

ORDER_FIELDS = ",".join(
	(
		"id",
		"display_id",
		"status",
		"payment_status",
		"fulfillment_status",
		"email",
		"currency_code",
		"created_at",
		"updated_at",
		"canceled_at",
		"customer_id",
		"sales_channel_id",
		"total",
		"subtotal",
		"tax_total",
		"shipping_total",
		"discount_total",
		"*items",
		# Each tax of each line and delivery, by its code (VAT, NHIL, GETFUND): booked one by one.
		"*items.tax_lines",
		"*shipping_methods",
		"*shipping_methods.tax_lines",
		"*shipping_address",
		"*billing_address",
		"*customer",
		# What was paid, and when: Medusa's order has no date paid of its own (docs/MEDUSA.md, Payments).
		"*payment_collections",
		"*payment_collections.payments",
		"*payment_collections.payments.refunds",
	)
)


def _check_id(value):
	if not MEDUSA_ID.match(str(value or "")):
		raise ValueError("a Medusa record number is expected")


def _never_left(exc):
	"""True when the request certainly did not reach the store: no connection was ever made."""
	if isinstance(
		exc, requests.ConnectTimeout | requests.exceptions.SSLError | requests.exceptions.InvalidURL
	):
		return True
	if isinstance(exc, requests.ConnectionError):
		text = repr(exc)
		return any(
			sign in text for sign in ("NewConnectionError", "NameResolutionError", "Connection refused")
		)
	return False


def _store_says(response):
	"""Medusa's own short reason (its ``type``), or the status alone. Never the whole message."""
	try:
		body = response.json()
	except ValueError:
		return f"HTTP {response.status_code}"
	if isinstance(body, dict) and body.get("type"):
		return f"HTTP {response.status_code}: {str(body['type'])[:80]}"
	return f"HTTP {response.status_code}"
