# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Puts files in the public picture store, signed the S3 way (AWS Signature Version 4).

One signed way to call the store: put a file at an address this app made up, delete one of those
again, list them, and read the mark that says which site they belong to. Two plain readings: a file
back from the public address, for the test button, and a picture from a website a System Manager
named (`read_linked_picture`, no key, no redirect). The secret is read from the settings' encrypted field at the moment of use and never put in an error.
"""

import datetime
import hashlib
import hmac
import re
from urllib.parse import quote, unquote, urlsplit
from xml.etree import ElementTree

import frappe
import requests
from frappe import _

SETTINGS = "Bridge Picture Store"
# R2 has one region, "auto"; another S3 store names its own on the settings.
REGION = "auto"
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 60
# A picture's address never changes what it shows, so browsers and the CDN may keep it for a year.
FOREVER = "public, max-age=31536000, immutable"
KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*(/[a-z0-9][a-z0-9-]*)*\.(jpg|webp|pdf|txt)$")
# What the store app made and may delete: a recipe's folder, then the digest of the original.
OUR_FOLDER = re.compile(r"^[pd]\d+/([0-9a-f]{20})/[^/]+$")
OWNER_FILE = "owner.txt"
METHODS = ("PUT", "GET", "DELETE")
# WordPress's picture service, which hands out a site's pictures under the site's own name.
PICTURE_SERVICE = re.compile(r"^i[0-3]\.wp\.com$")
SITE_NAME = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$")
MOST_BYTES = 25 * 1024 * 1024
# The website is overloaded or its server does not answer; 520 to 524 are Cloudflare's own. Cloudflare's
# check page for visitors (header cf-mitigated) says nothing about the picture either.
SITE_BUSY = frozenset((429, 502, 503, 504, 520, 521, 522, 523, 524))


class StoreProblem(Exception):
	"""The object store did not take the file. The text says why, for a person, without the key."""


class FileRefused(Exception):
	"""The store works, and would not take this one file."""


class SiteDown(Exception):
	"""The website a linked picture is on did not answer, or was busy. It says nothing about the picture."""


class PictureStoreClient:
	def __init__(self, settings=None):
		settings = settings or frappe.get_single(SETTINGS)
		self.endpoint = (settings.endpoint or "").strip().rstrip("/")
		self.bucket = (settings.bucket or "").strip()
		self.public_address = (settings.public_address or "").strip().rstrip("/")
		self.region = (settings.region or "").strip() or REGION
		self.key_id = (settings.access_key_id or "").strip()
		self._secret = settings.get_password("secret_access_key", raise_exception=False) or ""
		if not (self.endpoint and self.bucket and self.public_address and self.key_id and self._secret):
			raise StoreProblem(
				_("The public picture store is not filled in completely. A System Manager fills it in.")
			)

	def url(self, key):
		return f"{self.public_address}/{key}"

	def put(self, key, content, content_type, cache=FOREVER):
		"""Put one file. The same key always holds the same bytes, so putting it again is harmless."""
		if not KEY_PATTERN.match(key):
			raise ValueError("a file name of this app's own making is expected")
		answer = self._call("PUT", key, content, {"cache-control": cache, "content-type": content_type})
		if answer.status_code != 200:
			raise FileRefused(
				_("The picture store refused the file (answer {0}).").format(answer.status_code)
			)

	def delete(self, key):
		"""Take one picture or document out. One that is gone already is fine."""
		if not KEY_PATTERN.match(key) or not OUR_FOLDER.match(key):
			raise ValueError("only a picture or document of this app's own making is deleted")
		answer = self._call("DELETE", key)
		if answer.status_code not in (200, 204, 404):
			raise StoreProblem(
				_("The picture store would not delete a file (answer {0}).").format(answer.status_code)
			)

	def files(self):
		"""Every picture and document in the store: (key, when it was put, bytes)."""
		more = ""
		while True:
			query = {"list-type": "2", "max-keys": "1000", **({"continuation-token": more} if more else {})}
			answer = self._call("GET", "", query=query)
			if answer.status_code != 200:
				raise StoreProblem(
					_("The picture store would not list its files (answer {0}).").format(answer.status_code)
				)
			root = ElementTree.fromstring(answer.content)
			for row in root.iterfind("{*}Contents"):
				key = row.findtext("{*}Key") or ""
				if KEY_PATTERN.match(key) and OUR_FOLDER.match(key):
					put_on = datetime.datetime.fromisoformat(row.findtext("{*}LastModified"))
					yield key, put_on, int(row.findtext("{*}Size") or 0)
			more = root.findtext("{*}NextContinuationToken") or ""
			if not more:
				return

	def owner(self):
		"""The mark of the site this store's files belong to, or None."""
		answer = self._call("GET", OWNER_FILE)
		if answer.status_code not in (200, 404):
			raise StoreProblem(
				_("The picture store would not give a file (answer {0}).").format(answer.status_code)
			)
		return answer.content.decode("ascii", "replace").strip() if answer.status_code == 200 else None

	def _call(self, method, key, content=b"", headers=None, query=None):
		"""The one signed request to the store."""
		if method not in METHODS:
			raise ValueError("the picture store is only written, read and cleaned")
		path = f"/{self.bucket}" + (f"/{key}" if key else "")
		line = "&".join(
			f"{quote(k, safe='')}={quote(v, safe='-_.~')}" for k, v in sorted((query or {}).items())
		)
		signed = signed_headers(
			method,
			path,
			{**(headers or {}), "host": urlsplit(self.endpoint).netloc},
			content,
			self.key_id,
			self._secret,
			self.region,
			datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ"),
			query=line,
		)
		try:
			answer = requests.request(
				method,
				f"{self.endpoint}{path}" + (f"?{line}" if line else ""),
				data=content,
				headers=signed,
				timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
				allow_redirects=False,
			)
		except requests.RequestException:
			raise StoreProblem(_("The picture store could not be reached.")) from None
		if answer.status_code in (401, 403):
			raise StoreProblem(
				_(
					"The picture store did not accept the key. A System Manager checks that it may read and write objects in this bucket, and types it again."
				)
			)
		if answer.status_code == 404 and (method == "PUT" or b"NoSuchBucket" in (answer.content or b"")):
			raise StoreProblem(_("The picture store has no bucket with this name."))
		if answer.status_code == 429 or answer.status_code >= 500:
			raise StoreProblem(
				_("The picture store is busy or in trouble (answer {0}).").format(answer.status_code)
			)
		return answer

	def read_public(self, key):
		"""Read a file back from the public address, as a shopper's browser would."""
		try:
			answer = requests.get(
				self.url(key), timeout=(CONNECT_TIMEOUT, READ_TIMEOUT), allow_redirects=False
			)
		except requests.RequestException:
			raise StoreProblem(
				_(
					"The file was stored, but the public address could not be opened. Check the public address."
				)
			) from None
		if answer.status_code != 200:
			raise StoreProblem(
				_(
					"The file was stored, but the public address answered {0}. Check that the address is connected to this bucket."
				).format(answer.status_code)
			)
		return answer.content


def linked_address(address, sites):
	"""The address to read a linked picture from when it is on one of ``sites``, or None.

	Always https, the usual port and a plain path. A picture shown through WordPress's picture service
	is read from the site itself, without the service's resizing.
	"""
	parts = urlsplit(str(address or "").strip())
	try:
		port = parts.port
	except ValueError:
		return None
	host = (parts.hostname or "").lower()
	path, query = parts.path, parts.query
	if parts.scheme.lower() not in ("http", "https") or port or parts.username or parts.password:
		return None
	if PICTURE_SERVICE.match(host):
		host, _slash, path = path.lstrip("/").partition("/")
		host, path, query = host.lower(), f"/{path}", ""
	seen = unquote(unquote(path))
	if host not in sites or not path.strip("/") or "\\" in seen or {".", ".."} & set(seen.split("/")):
		return None
	return f"https://{host}{path}" + (f"?{query}" if query else "")


def read_linked_picture(address, sites):
	"""The bytes of one picture on one of ``sites``. Raises SiteDown, or FileRefused with the reason."""
	url = linked_address(address, sites)
	if not url:
		raise FileRefused(_("Its web address is not on a site named in Picture Store."))
	try:
		with requests.get(
			url,
			timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
			headers={"User-Agent": "CETECH-Store-App", "Accept": "image/*"},
			allow_redirects=False,
			stream=True,
		) as answer:
			if answer.status_code in SITE_BUSY or answer.headers.get("cf-mitigated"):
				raise SiteDown
			if answer.status_code != 200:
				raise FileRefused(
					_("The website did not give the picture (answer {0}).").format(answer.status_code)
				)
			content = bytearray()
			for chunk in answer.iter_content(64 * 1024):
				content.extend(chunk)
				if len(content) > MOST_BYTES:
					raise FileRefused(_("The picture is larger than 25 MB."))
	except requests.RequestException:
		raise SiteDown from None
	return bytes(content)


def signed_headers(method, path, headers, content, key_id, secret, region, stamp, query=""):
	"""``headers`` with the date, the content's digest and the signature added.

	``headers`` has small-letter names and holds ``host``. ``stamp`` is the time as 20261222T220000Z.
	"""
	digest = hashlib.sha256(content).hexdigest()
	headers = {**headers, "x-amz-content-sha256": digest, "x-amz-date": stamp}
	names = ";".join(sorted(headers))
	request = "\n".join(
		(method, path, query, *(f"{name}:{headers[name]}" for name in sorted(headers)), "", names, digest)
	)
	scope = f"{stamp[:8]}/{region}/s3/aws4_request"
	to_sign = "\n".join(("AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(request.encode()).hexdigest()))
	key = f"AWS4{secret}".encode()
	for part in (stamp[:8], region, "s3", "aws4_request"):
		key = hmac.new(key, part.encode(), hashlib.sha256).digest()
	signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
	headers["authorization"] = (
		f"AWS4-HMAC-SHA256 Credential={key_id}/{scope},SignedHeaders={names},Signature={signature}"
	)
	return headers
