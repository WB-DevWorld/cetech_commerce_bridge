# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Puts files in the public picture store, signed the S3 way (AWS Signature Version 4).

Only two requests exist: put one file at an address this app made up, and read one file back from
the public address, for the test button. Nothing is listed, changed in place or deleted. The
secret is read from the settings' encrypted field at the moment of use and never put in an error.
"""

import datetime
import hashlib
import hmac
import re
from urllib.parse import urlsplit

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
KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*(/[a-z0-9][a-z0-9-]*)*\.(jpg|webp|txt)$")


class StoreProblem(Exception):
	"""The object store did not take the file. The text says why, for a person, without the key."""


class FileRefused(Exception):
	"""The store works, and would not take this one file."""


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
		path = f"/{self.bucket}/{key}"
		headers = {
			"cache-control": cache,
			"content-type": content_type,
			"host": urlsplit(self.endpoint).netloc,
		}
		now = datetime.datetime.now(datetime.UTC)
		headers = signed_headers(
			"PUT",
			path,
			headers,
			content,
			self.key_id,
			self._secret,
			self.region,
			now.strftime("%Y%m%dT%H%M%SZ"),
		)
		try:
			answer = requests.put(
				f"{self.endpoint}{path}",
				data=content,
				headers=headers,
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
		if answer.status_code == 404:
			raise StoreProblem(_("The picture store has no bucket with this name."))
		if answer.status_code == 429 or answer.status_code >= 500:
			raise StoreProblem(
				_("The picture store is busy or in trouble (answer {0}).").format(answer.status_code)
			)
		if answer.status_code != 200:
			raise FileRefused(
				_("The picture store refused the file (answer {0}).").format(answer.status_code)
			)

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


def signed_headers(method, path, headers, content, key_id, secret, region, stamp):
	"""``headers`` with the date, the content's digest and the signature added.

	``headers`` has small-letter names and holds ``host``. ``stamp`` is the time as 20261222T220000Z.
	"""
	digest = hashlib.sha256(content).hexdigest()
	headers = {**headers, "x-amz-content-sha256": digest, "x-amz-date": stamp}
	names = ";".join(sorted(headers))
	request = "\n".join(
		(method, path, "", *(f"{name}:{headers[name]}" for name in sorted(headers)), "", names, digest)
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
