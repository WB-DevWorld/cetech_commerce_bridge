# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Short-lived links through which a store fetches a product picture from this site.

WooCommerce's key cannot upload a file, but WooCommerce fetches a picture from a web address it
is given. When a product goes to a store, each picture the store does not have yet is given as
a link that:

- opens one picture, a PIM Media Asset of the kind Image, and nothing else;
- stops working after 30 minutes;
- carries a seal made with this site's own secret, so that it cannot be made up or changed;
- ends in the picture's file name, which WooCommerce needs to accept it.

Nothing is saved for a link. A link that is wrong, too old, or for anything other than an enabled
picture answers "not found", the same in every case. Too many requests from one address in a
minute are turned away.

Address: ``/bridge-picture/<asset>/<until>/<seal>/<file name>``.
"""

import hashlib
import hmac
import mimetypes
import re
import time
from urllib.parse import quote, unquote

import frappe
from frappe.utils import get_url
from frappe.utils.password import get_encryption_key
from werkzeug.wrappers import Response

from cetech_commerce_bridge.picture_store.copies import TAKEN_DOWN, current_copy

PREFIX = "bridge-picture"
ASSET = "PIM Media Asset"
LIFETIME_SECONDS = 30 * 60
REQUESTS_PER_MINUTE = 120


def make_link(asset, now=None):
	"""A link to one picture, good for 30 minutes from now. Raises if it is not a picture that can go."""
	row = linkable_picture(asset)
	if not row:
		frappe.throw(
			frappe._("{0} is not an enabled picture with a file, so it cannot be sent.").format(asset),
			frappe.ValidationError,
		)
	until = int(now if now is not None else time.time()) + LIFETIME_SECONDS
	return "/".join(
		(
			get_url().rstrip("/"),
			PREFIX,
			quote(asset, safe=""),
			str(until),
			_seal(asset, until),
			safe_file_name(row.file_name, asset),
		)
	)


def safe_file_name(file_name, asset):
	"""The file name as it ends the link: plain letters, numbers, dots, dashes; an image ending kept."""
	name = re.sub(r"[^A-Za-z0-9._-]+", "-", file_name or "").strip("-.") or re.sub(
		r"[^A-Za-z0-9]+", "-", asset
	)
	return name[-120:]


def _seal(asset, until):
	key = hashlib.sha256(b"cetech-bridge-picture|" + get_encryption_key().encode()).digest()
	return hmac.new(key, f"{asset}|{until}".encode(), hashlib.sha256).hexdigest()[:40]


def linkable_picture(asset):
	"""The picture's row when it is an enabled image with a file of this site, or None."""
	row = frappe.db.get_value(
		ASSET,
		asset,
		["name", "asset_kind", "enabled", "source_type", "file", "file_name"],
		as_dict=True,
	)
	if (
		not row
		or row.asset_kind != "Image"
		or not row.enabled
		or row.source_type != "Frappe File"
		or not row.file
	):
		return None
	return row


class PictureLink:
	"""Frappe's page renderer for ``/bridge-picture/...`` (hook ``page_renderer``)."""

	def __init__(self, path=None, http_status_code=None):
		self.path = (path or "").strip("/ ")

	def can_render(self):
		return self.path == PREFIX or self.path.startswith(PREFIX + "/")

	def render(self):
		if _too_many():
			return _answer(429, b"Too many requests.")
		content, mimetype, file_name = read_picture(self.path)
		if content is None:
			return _answer(404, b"Not found.")
		response = Response(content, status=200, mimetype=mimetype)
		response.headers["Cache-Control"] = "no-store"
		response.headers["X-Robots-Tag"] = "noindex, nofollow"
		response.headers["Content-Disposition"] = f'inline; filename="{file_name}"'
		return response


def read_picture(path, now=None):
	"""The picture a link opens: (bytes, type, file name), or (None, None, None)."""
	parts = path.strip("/").split("/")
	if len(parts) != 5 or parts[0] != PREFIX:
		return None, None, None
	_prefix, quoted, until, seal, file_name = parts
	asset = unquote(quoted)
	if not until.isdigit() or int(until) < int(now if now is not None else time.time()):
		return None, None, None
	if not hmac.compare_digest(seal, _seal(asset, int(until))):
		return None, None, None
	row = linkable_picture(asset)
	if not row or file_name != safe_file_name(row.file_name, asset):
		return None, None, None
	copy = current_copy(asset)
	if copy and copy.state == TAKEN_DOWN:
		return None, None, None
	mimetype = mimetypes.guess_type(row.file_name or file_name)[0] or ""
	if not mimetype.startswith("image/"):
		return None, None, None
	# The file's own bytes, read from disk: Frappe's get_content would turn them into text.
	with open(frappe.get_doc("File", row.file).get_full_path(), "rb") as handle:
		content = handle.read()
	return content, mimetype, file_name


def _too_many():
	ip = getattr(getattr(frappe.local, "request", None), "remote_addr", None) or "unknown"
	key = f"bridge-picture:{ip}:{int(time.time() // 60)}"
	count = frappe.cache.incrby(key, 1)
	if count == 1:
		frappe.cache.expire(key, 120)
	return count > REQUESTS_PER_MINUTE


def _answer(status, text):
	response = Response(text, status=status, mimetype="text/plain")
	response.headers["Cache-Control"] = "no-store"
	return response
