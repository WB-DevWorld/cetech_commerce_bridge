# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import re
from urllib.parse import urlsplit

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from cetech_commerce_bridge.picture_store.client import SITE_NAME


class BridgePictureStore(Document):
	"""Where approved product pictures are copied for shops to load (docs/PICTURE_STORE.md)."""

	def validate(self):
		self.bucket = (self.bucket or "").strip()
		if self.bucket and not re.match(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", self.bucket):
			frappe.throw(
				_("A bucket's name has only small letters, digits, dots and dashes."), frappe.ValidationError
			)
		for field in ("endpoint", "public_address"):
			self.set(field, (self.get(field) or "").strip().rstrip("/"))
			if self.get(field):
				self._check_address(field)
		self.copy_from_sites = "\n".join(
			dict.fromkeys(self._site(line) for line in (self.copy_from_sites or "").split())
		)
		if not cint(self.enabled):
			return
		for field in ("endpoint", "bucket", "public_address", "access_key_id", "secret_access_key"):
			if not self.get(field):
				frappe.throw(
					_("Fill in {0} before switching the picture store on.").format(
						_(self.meta.get_label(field))
					),
					frappe.ValidationError,
				)

	def _site(self, line):
		"""A website's name, also when its whole address was typed."""
		name = line.lower().removeprefix("https://").removeprefix("http://").rstrip("/")
		if not SITE_NAME.match(name):
			frappe.throw(
				_("{0} is not the name of a website, such as shop.example.com.").format(
					frappe.utils.escape_html(line)
				),
				frappe.ValidationError,
			)
		return name

	def _check_address(self, field):
		parts = urlsplit(self.get(field))
		plain = (
			parts.scheme == "https"
			and parts.hostname
			and not (parts.username or parts.query or parts.fragment)
		)
		if not plain or (field == "endpoint" and parts.path):
			frappe.throw(
				_(
					"{0} is a web address that starts with https:// and has nothing after the name, such as https://media.example.com."
				).format(_(self.meta.get_label(field))),
				frappe.ValidationError,
			)
