# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The one place where the store app talks to a Medusa store, through its admin API.

Medusa v2's admin API takes a secret API key (``sk_...``) by HTTP Basic: the key as the user
name and an empty password (Medusa's own documentation, read 14 Dec 2026, and tried against a
Medusa 2.24 the same day: the key raw and the key as Basic user name both answered 200). Sent as a
Bearer token it is refused.

Reading goes through ``MedusaClient.get``. The only writing is ``MedusaWriter.set_stocked_quantity``:
the stock at one location of one inventory item (`POST /admin/inventory-items/<item>/location-levels/
<location>`, body ``{"stocked_quantity": n}``). A writer is refused for a store whose connection
does not allow sending. Nothing here can create a product, change an order or delete anything at
the store: the guard in ``tests/test_bridge_app.py`` fails if a way appears.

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
WRITE_PATHS = (STOCK_LEVEL_PATH, FULFILMENT_PATH)
LINE_ID = re.compile(r"^ordli_[A-Za-z0-9]{1,60}$")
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
			{"line_item_id[]": ids, "fields": "id,line_item_id,location_id,quantity"},
		)

	def shipping_option_location(self, option_id):
		"""The stock location a shipping option sends from, or None."""
		_check_id(option_id)
		try:
			answer = self.get(
				f"shipping-options/{option_id}", {"fields": "id,*service_zone.fulfillment_set.location"}
			)
		except StoreRefused:
			return None
		option = (answer.data or {}).get("shipping_option") or {}
		zone = option.get("service_zone") or {}
		location = (zone.get("fulfillment_set") or {}).get("location") or {}
		return location.get("id")

	# Inside
	# ------

	def _call(self, method, path, params=None, body=None):
		if method not in METHODS or (
			method == "POST" and not any(shape.match(str(path)) for shape in WRITE_PATHS)
		):
			raise ValueError(
				"the store app only reads, sets stock levels and fulfils orders at a Medusa store"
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
	"""Sets stock levels and fulfils orders at one Medusa store, and reads as the client does. Nothing else.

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


FULFILMENT_FIELDS = "id,display_id,status,fulfillment_status,*items,*items.detail,*fulfillments"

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
		"*shipping_methods",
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
