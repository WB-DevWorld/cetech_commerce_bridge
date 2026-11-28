# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The one place where the store app talks to a WooCommerce store.

Reading goes through `ReadOnlyClient.get`, and a product's pictures through
`ReadOnlyClient.read_picture`, from the store's own address and without the key. Creating and
changing go through `StoreWriter`, and only for a store whose connection has a key made for Read
and Write and has "Sending to This Store Is Allowed" ticked by a System Manager. Nothing here can delete anything at a store: the
guard in `tests/test_bridge_app.py` fails if a way appears.

The key is read from the store's `Bridge Store Connection`, from Frappe's encrypted password
store, at the moment of the request. It is never written to a log, an error or a record.
"""

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

import frappe
import requests
from frappe import _
from frappe.utils import cint
from frappe.utils.password import get_decrypted_password

CONNECTION = "Bridge Store Connection"
API_ROOT = "/wp-json/wc/v3/"
TIMEOUT = (5, 60)  # seconds to connect, seconds to wait for an answer
USER_AGENT = "CETECH-Store-App"
READ_AND_WRITE = "Read and Write"
# WordPress's picture service, which hands out a store's own pictures under the store's host.
PICTURE_SERVICE = re.compile(r"^i[0-3]\.wp\.com$")
# The largest picture of a product the store app reads from a store.
MAX_PICTURE_BYTES = 15 * 1024 * 1024
# The only ways the store app changes a store: create (POST) and change (PUT). Never delete.
WRITE_METHODS = ("POST", "PUT")


class StoreUnreachable(Exception):
	"""The store did not answer: the address is wrong, the server is down, or the line dropped."""


class AnswerLost(Exception):
	"""The request went out, and no answer came back. The store may have acted on it."""


class SendingNotAllowed(Exception):
	"""This store's connection does not allow sending: no Read and Write key, or not switched on."""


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


@dataclass(frozen=True)
class Picture:
	content: bytes
	kind: str
	file_name: str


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
		url = self._url(path)
		auth = self._auth()
		response = self._fetch(url, params or {}, auth, "application/json")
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

	def read_picture(self, address):
		"""Read one picture of a product from the store's own address. Returns a Picture.

		Only an https address on the store's own host is read, and no key is sent with it: a
		product's pictures are public. Only a picture file of at most MAX_PICTURE_BYTES is kept.
		Raises StoreUnreachable, or StoreRefused with the reason in words.
		"""
		url = self._picture_url(address)
		response = self._fetch(url, None, None, "image/*", stream=True)
		try:
			if response.status_code != 200:
				raise StoreRefused(response.status_code, f"HTTP {response.status_code}")
			kind = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
			if not kind.startswith("image/"):
				raise StoreRefused(response.status_code, "the address does not give a picture")
			content = bytearray()
			for chunk in response.iter_content(64 * 1024):
				content.extend(chunk)
				if len(content) > MAX_PICTURE_BYTES:
					raise StoreRefused(
						response.status_code, "the picture is larger than the store app takes (15 MB)"
					)
		except requests.RequestException as exc:
			raise StoreUnreachable(type(exc).__name__) from None
		finally:
			response.close()
		name = unquote(urlsplit(url).path.rsplit("/", 1)[-1]) or "picture"
		return Picture(content=bytes(content), kind=kind, file_name=name)

	def _picture_url(self, address):
		"""The address, when it is one of the store's own pictures. Raises StoreRefused otherwise.

		A store's own picture is on the store's own host, or on WordPress's picture service
		(Jetpack's `i0.wp.com` to `i3.wp.com`) under the store's own host:
		`https://i0.wp.com/staging.cetechbpa.com/wp-content/uploads/...`. Seen on the staging
		shop on 28 Nov 2026: every one of its 10,701 picture addresses is of that second kind.
		"""
		address = str(address or "").strip()
		parts = urlsplit(address)
		store = urlsplit(self.base)
		store_host = (store.hostname or "").lower()
		host = (parts.hostname or "").lower()
		own = host == store_host and parts.port in (None, store.port)
		served = (
			bool(PICTURE_SERVICE.match(host))
			and parts.port is None
			and parts.path.lower().startswith(f"/{store_host}/")
		)
		if (
			parts.scheme.lower() != "https"
			or not store_host
			or parts.username
			or parts.password
			or not (own or served)
		):
			raise StoreRefused(0, "it is not one of the store's own pictures")
		return address

	def _fetch(self, url, params, auth, accept, stream=False):
		"""The one request that reads from a store."""
		try:
			return requests.get(
				url,
				params=params,
				auth=auth,
				timeout=TIMEOUT,
				headers={"User-Agent": USER_AGENT, "Accept": accept},
				allow_redirects=False,
				stream=stream,
			)
		except requests.RequestException as exc:
			raise StoreUnreachable(type(exc).__name__) from None

	def _url(self, path):
		path = str(path).lstrip("/")
		if ".." in path or "://" in path:
			raise ValueError("a path inside the store's API is expected")
		return self.base + API_ROOT + path

	def _auth(self):
		key = get_decrypted_password(CONNECTION, self.connection, "consumer_key", raise_exception=False)
		secret = get_decrypted_password(CONNECTION, self.connection, "consumer_secret", raise_exception=False)
		if not key or not secret:
			raise StoreRefused(0, "No key has been entered for this store.")
		return (key, secret)


class StoreWriter(ReadOnlyClient):
	"""Creates and changes records at one store. Reads as well, as the reading client does.

	Refuses to be made for a store whose connection does not allow sending. Raises
	StoreUnreachable when the request certainly did not reach the store, AnswerLost when it may
	have, and StoreRefused when the store answered no.
	"""

	def __init__(self, connection):
		super().__init__(connection)
		allowed = frappe.db.get_value(
			CONNECTION, self.connection, ["key_access", "sending_allowed"], as_dict=True
		)
		if allowed.key_access != READ_AND_WRITE or not cint(allowed.sending_allowed):
			raise SendingNotAllowed(
				"Sending to this store is not allowed: its connection needs a key made for Read and Write, "
				"and Sending to This Store Is Allowed ticked."
			)

	def create(self, path, body):
		return self._write("POST", path, body)

	def change(self, path, body):
		return self._write("PUT", path, body)

	def _write(self, method, path, body):
		if method not in WRITE_METHODS:
			raise ValueError("the store app only creates and changes at a store")
		url = self._url(path)
		auth = self._auth()
		try:
			response = requests.request(
				method,
				url,
				json=body,
				auth=auth,
				timeout=TIMEOUT,
				headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
				allow_redirects=False,
			)
		except requests.RequestException as exc:
			if _never_left(exc):
				raise StoreUnreachable(type(exc).__name__) from None
			raise AnswerLost(type(exc).__name__) from None
		if response.status_code not in (200, 201):
			raise StoreRefused(response.status_code, _store_says(response))
		try:
			data = response.json()
		except ValueError:
			raise AnswerLost("The store's answer was not readable.") from None
		return Answer(data=data, total=None, pages=None)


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
