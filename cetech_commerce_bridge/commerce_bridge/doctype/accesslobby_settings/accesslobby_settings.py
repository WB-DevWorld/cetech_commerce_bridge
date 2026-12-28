# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

from urllib.parse import urlsplit

import frappe
from frappe import _
from frappe.model.document import Document

from cetech_commerce_bridge.signin import SignInError, address, client


class AccessLobbySettings(Document):
	def validate(self):
		for field in ("issuer", "api_url", "client_id", "ask_url"):
			self.set(field, (self.get(field) or "").strip().rstrip("/"))
		for field in ("issuer", "api_url", "ask_url"):
			if self.get(field):
				_check_address(self.meta.get_label(field), self.get(field))
		if not self.enabled:
			return
		for field in ("issuer", "api_url", "client_id"):
			if not self.get(field):
				frappe.throw(
					_("{0} is needed before sign-in can be turned on.").format(self.meta.get_label(field))
				)

	def on_update(self):
		# The addresses answer "not found" while this is off, and Frappe remembers that.
		frappe.cache.delete_value("website_404")
		frappe.clear_document_cache(self.doctype, self.name)


def _check_address(label, value):
	parts = urlsplit(value)
	here = parts.hostname in ("localhost", "127.0.0.1")
	if (
		(parts.scheme != "https" and not (parts.scheme == "http" and here))
		or not parts.hostname
		or parts.username
		or parts.password
		or parts.query
		or parts.fragment
	):
		frappe.throw(
			_("{0}: give an address that starts with https:// and has no question mark.").format(label)
		)


@frappe.whitelist()
def addresses():
	"""The three addresses AccessLobby is given for this site."""
	frappe.only_for("System Manager")
	return [
		[_("Callback URL"), address("callback")],
		[_("Logout return URL"), address("signed-out")],
		[_("Backchannel logout URL"), address("backchannel-logout")],
	]


@frappe.whitelist(methods=["POST"])
def test_connection():
	"""Do both of AccessLobby's services answer this site? Uses the saved settings; signs nobody in."""
	frappe.only_for("System Manager")
	frappe.cache.delete_value(client.receipts_key())
	said = []
	for label, ask in (
		(_("Sign-in service"), lambda: client.metadata(fresh=True) and client.signing_keys()),
		(_("API"), client.receipt_version),
	):
		try:
			answer = ask()
		except SignInError as trouble:
			said.append({"label": label, "ok": False, "text": trouble.reason})
			continue
		text = _("answers")
		if answer == "1":
			text = _("answers, but sessions will last only about 15 minutes with this version of AccessLobby")
		said.append({"label": label, "ok": True, "text": text})
	return said
