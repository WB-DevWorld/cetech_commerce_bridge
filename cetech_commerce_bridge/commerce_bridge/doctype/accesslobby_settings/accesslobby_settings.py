# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

from urllib.parse import urlsplit

import frappe
from frappe import _
from frappe.model.document import Document

from cetech_commerce_bridge.signin import LINK, SignInError, address, client, only


class AccessLobbySettings(Document):
	def validate(self):
		for field in ("issuer", "api_url", "client_id", "ask_url"):
			self.set(field, (self.get(field) or "").strip().rstrip("/"))
		for field in ("issuer", "api_url", "ask_url"):
			if self.get(field):
				_check_address(self.meta.get_label(field), self.get(field))
		if not self.enabled:
			self.only_accesslobby = 0
			return
		for field in ("issuer", "api_url", "client_id"):
			if not self.get(field):
				frappe.throw(
					_("{0} is needed before sign-in can be turned on.").format(self.meta.get_label(field))
				)

		if self.only_accesslobby:
			self._check_that_people_can_come_in()

	def _check_that_people_can_come_in(self):
		"""Before passwords stop working for staff: AccessLobby has to work, and for this very person."""
		before = self.get_doc_before_save()
		changed = not before or any(
			(self.get(field) or "") != (before.get(field) or "")
			for field in ("enabled", "issuer", "api_url", "client_id", "client_secret")
		)
		if changed:
			frappe.throw(
				_(
					"Staff sign in only with AccessLobby. To change how this site reaches it, take that tick away and save, try the change, then tick it again."
				)
			)
		if before.only_accesslobby:
			return
		if not frappe.db.exists(LINK, {"user": frappe.session.user, "issuer": self.issuer}):
			frappe.throw(
				_(
					"Connect your own AccessLobby account first, on /signin/accesslobby. Whoever turns passwords off must have come in without one."
				)
			)
		failed = [row["label"] for row in _ask_both() if not row["ok"]]
		if failed:
			frappe.throw(_("AccessLobby does not answer: {0}. Passwords stay on.").format(", ".join(failed)))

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
	return _ask_both()


def _ask_both():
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


@frappe.whitelist()
def staff_not_connected():
	"""Who could not come in if passwords stopped working for staff."""
	frappe.only_for("System Manager")
	return only.not_connected()


@frappe.whitelist(methods=["POST"])
def make_joining_link(user: str):
	"""One address, shown once, that joins ``user`` to the AccessLobby account of who opens it."""
	frappe.only_for("System Manager")
	if not frappe.db.get_single_value("AccessLobby Settings", "enabled"):
		frappe.throw(_("Turn AccessLobby sign-in on first."))
	try:
		return {"link": only.make_joining_link(user), "hours": only.LINK_HOURS}
	except SignInError as trouble:
		if trouble.reason == "user_already_connected":
			frappe.throw(_("{0} is connected already.").format(user))
		frappe.throw(
			_("{0} cannot sign in with AccessLobby: only staff who are switched on can.").format(user)
		)
