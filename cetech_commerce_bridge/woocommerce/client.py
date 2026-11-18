# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The one place where the store app talks to a WooCommerce store. It only reads.

Every request goes through `ReadOnlyClient.get`. There is no way here to create, change or
delete anything at a store: the guard in `tests/test_bridge_app.py` fails if one appears.
Writing comes with the first sender, on the owner's word.

The key is read from the store's `Bridge Store Connection`, from Frappe's encrypted password
store, at the moment of the request. It is never written to a log, an error or a record.
"""

from dataclasses import dataclass

import frappe
import requests
from frappe import _
from frappe.utils.password import get_decrypted_password

CONNECTION = "Bridge Store Connection"
API_ROOT = "/wp-json/wc/v3/"
TIMEOUT = (5, 25)  # seconds to connect, seconds to wait for an answer
USER_AGENT = "CETECH-Store-App"


class StoreUnreachable(Exception):
	"""The store did not answer: the address is wrong, the server is down, or the line dropped."""


class StoreRefused(Exception):
	"""The store answered no. ``status`` is the HTTP status; the text never holds the key."""

	def __init__(self, status, text):
		super().__init__(text)
		self.status = status


@dataclass(frozen=True)
class Answer:
	data: object
	total: int | None
	pages: int | None


class ReadOnlyClient:
	def __init__(self, connection):
		doc = frappe.db.get_value(CONNECTION, connection, ["name", "store_address"], as_dict=True)
		if not doc:
			frappe.throw(
				_("There is no connection for store {0}.").format(connection), frappe.DoesNotExistError
			)
		self.connection = doc.name
		self.base = (doc.store_address or "").rstrip("/")
		if not self.base.lower().startswith("https://"):
			raise StoreRefused(0, "The store's address does not start with https://.")

	def get(self, path, params=None):
		"""Read one page from the store. Raises StoreUnreachable or StoreRefused."""
		path = str(path).lstrip("/")
		if ".." in path or "://" in path:
			raise ValueError("a path inside the store's API is expected")
		key = get_decrypted_password(CONNECTION, self.connection, "consumer_key", raise_exception=False)
		secret = get_decrypted_password(CONNECTION, self.connection, "consumer_secret", raise_exception=False)
		if not key or not secret:
			raise StoreRefused(0, "No key has been entered for this store.")
		try:
			response = requests.get(
				self.base + API_ROOT + path,
				params=params or {},
				auth=(key, secret),
				timeout=TIMEOUT,
				headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
				allow_redirects=False,
			)
		except requests.RequestException as exc:
			raise StoreUnreachable(type(exc).__name__) from None
		if response.status_code != 200:
			raise StoreRefused(response.status_code, _store_says(response))
		try:
			data = response.json()
		except ValueError:
			raise StoreRefused(response.status_code, "The store's answer was not readable.") from None
		return Answer(
			data=data,
			total=_number(response.headers.get("X-WP-Total")),
			pages=_number(response.headers.get("X-WP-TotalPages")),
		)


def _store_says(response):
	"""The store's own short reason, as WooCommerce gives it, or the status alone."""
	try:
		body = response.json()
	except ValueError:
		return f"HTTP {response.status_code}"
	if isinstance(body, dict) and body.get("code"):
		return f"HTTP {response.status_code}: {str(body['code'])[:80]}"
	return f"HTTP {response.status_code}"


def _number(value):
	try:
		return int(value)
	except (TypeError, ValueError):
		return None
