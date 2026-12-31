# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Sessions opened with AccessLobby: each ends here when it has ended there.

At a sign-in AccessLobby gives a receipt for that one browser session. It is kept encrypted on an
**AccessLobby Session**, whose name is written in Frappe's own session. While the person works,
the receipt is asked about at most every 30 seconds. If AccessLobby cannot be reached, the person
works on for at most 90 seconds after the last good answer, then waits; nothing they saved is lost
and the password sign-in is still there. AccessLobby also tells us of a sign-out at once
(``pages.py``, the logout address).

A session opened with a password has no such name in it and is never looked at here.
"""

import time
from datetime import UTC, datetime

import frappe
from frappe import _
from frappe.utils.password import decrypt, encrypt
from werkzeug.exceptions import ServiceUnavailable

from cetech_commerce_bridge.signin import BASE, SESSION, SignInError, client, is_on, only

# In Frappe's session data.
KEY = "accesslobby_session"
RETRY_SECONDS = 15
KEEP_ENDED_SECONDS = 24 * 60 * 60

# What a person may still open while AccessLobby cannot confirm the session: the ways out.
ALWAYS_OPEN = ("/login", "/api/method/logout", "/api/method/login")


class SignInNotConfirmed(frappe.ValidationError):
	http_status_code = 503
	skip_error_log = True


def open_session(user, identity, receipt, access_ends):
	"""Sign ``user`` in, tied to AccessLobby's session. Without a receipt (an older AccessLobby) the
	session lasts as long as the access token."""
	from frappe.sessions import delete_session

	now = int(time.time())
	ends = receipt["expires_at"] if receipt else access_ends
	if ends <= now:
		raise SignInError("ended", "already_ended")
	earlier = frappe.session.sid if frappe.session.user != "Guest" else None
	row = frappe.get_doc(
		{
			"doctype": SESSION,
			"user": user,
			"subject": identity["sub"],
			"accesslobby_sid": identity["sid"],
			"receipt": encrypt(receipt["receipt"]) if receipt else None,
			"check_after": receipt["check_after"] if receipt else 0,
			"grace": receipt["grace"] if receipt else 0,
			"checked_at": now,
			"expires_at": ends,
			"status": "Open",
		}
	).insert(ignore_permissions=True)
	frappe.flags.opened_with_accesslobby = user  # only.on_login lets this one through.
	frappe.local.login_manager.login_as(user, session_end=datetime.fromtimestamp(ends, UTC).isoformat())
	try:
		frappe.session.data[KEY] = row.name
		frappe.local.session_obj.update(force=True)
	except Exception:
		delete_session(frappe.session.sid, user=user, reason="AccessLobby sign-in not finished")
		raise
	frappe.db.commit()
	# A sign-out that arrived while this sign-in was being finished.
	if frappe.cache.get_value(_signed_out_key(identity["sid"]), expires=True):
		delete_session(frappe.session.sid, user=user, reason="Signed out at AccessLobby")
		_mark_ended([row.name], "Signed out at AccessLobby")
		frappe.db.commit()
		raise SignInError("ended", "signed_out_meanwhile")
	if earlier:
		delete_session(earlier, reason="Signed in again with AccessLobby")
	return row.name


def check():
	"""Hook ``before_request``: does this session still stand at AccessLobby?"""
	session = getattr(frappe.local, "session", None)
	name = session.data.get(KEY) if session and session.get("data") else None
	if not name:
		return
	state = _state(name)
	if state == "open":
		return
	if state == "ended":
		_leave()
		return
	path = frappe.local.request.path
	if path in ALWAYS_OPEN or path == f"/{BASE}" or path.startswith((f"/{BASE}/", "/assets/")):
		return
	title = _("Your Sign-In Cannot Be Confirmed")
	text = (
		_("AccessLobby does not answer at the moment. Wait a minute and try again. Your work is kept.")
		if only.is_only()
		else _(
			"AccessLobby does not answer at the moment. Wait a minute and try again, or sign out and sign in with your password."
		)
	)
	if path.startswith("/api/"):
		frappe.throw(text, SignInNotConfirmed, title=title)
	from cetech_commerce_bridge.signin.pages import wait_page

	raise ServiceUnavailable(response=wait_page(title, text))


def _state(name, now=None):
	"""``open``, ``ended`` or ``unknown``."""
	if not is_on() or frappe.cache.get_value(_ended_key(name), expires=True):
		return "ended"
	key = f"accesslobby_session:{name}"
	row = frappe.cache.get_value(key, expires=True)
	if not row:
		row = frappe.db.get_value(
			SESSION,
			name,
			["status", "receipt", "expires_at", "check_after", "grace", "checked_at"],
			as_dict=True,
		)
		if not row or row.status != "Open":
			return "ended"
		row.tried_at = 0
	started = now if now is not None else time.time()
	if started >= row.expires_at:
		return "ended"
	if not row.receipt or 0 <= started - row.checked_at < row.check_after:
		return "open"

	def within_grace():
		return "open" if 0 <= started - row.checked_at < row.grace else "unknown"

	if 0 <= started - row.tried_at < RETRY_SECONDS:
		return within_grace()
	keep = max(int(row.expires_at - started), 1)
	row.tried_at = started
	frappe.cache.set_value(key, row, expires_in_sec=keep)
	try:
		active = client.session_is_active(decrypt(row.receipt))
	except SignInError:
		return within_grace()
	if not active:
		_mark_ended([name], "Ended at AccessLobby")
		frappe.db.commit()
		return "ended"
	# Counted from before the question: waiting for the answer never adds time.
	row.checked_at = started
	frappe.cache.set_value(key, row, expires_in_sec=keep)
	return "open"


def _leave():
	"""Out of the ended session, as Frappe does with one of its own that has expired."""
	frappe.local.login_manager.logout()
	frappe.db.commit()
	frappe.response["session_expired"] = 1


def on_logout(login_manager=None):
	"""Hook ``on_logout``: the person signed out here."""
	session = getattr(frappe.local, "session", None)
	name = session.data.get(KEY) if session and session.get("data") else None
	if name:
		_mark_ended([name], "Signed out here")


def end_everywhere():
	"""Before a sign-out of AccessLobby too: tell it that this browser's sign-in has ended."""
	name = frappe.session.data.get(KEY)
	receipt = frappe.db.get_value(SESSION, name, "receipt") if name else None
	if receipt:
		try:
			client.end_session(decrypt(receipt))
		except SignInError:
			pass  # AccessLobby's own sign-out page follows and ends it.


def signed_out_there(sid, subject):
	"""AccessLobby said that a session, or every session of a person, has ended. How many ended here."""
	filters = {"status": "Open"}
	if sid:
		filters["accesslobby_sid"] = sid
		frappe.cache.set_value(_signed_out_key(sid), 1, expires_in_sec=15 * 60)
	if subject:
		filters["subject"] = subject
	names = frappe.get_all(SESSION, filters=filters, pluck="name", limit=0)
	_mark_ended(names, "Signed out at AccessLobby")
	return len(names)


def end_for_user(user, reason):
	names = frappe.get_all(SESSION, filters={"status": "Open", "user": user}, pluck="name", limit=0)
	_mark_ended(names, reason)


def _mark_ended(names, reason):
	for name in names:
		# The first reason stays: signing out here follows a sign-out there.
		frappe.db.set_value(
			SESSION,
			{"name": name, "status": "Open"},
			{"status": "Ended", "end_reason": reason, "receipt": None},
		)
		frappe.cache.set_value(_ended_key(name), 1, expires_in_sec=KEEP_ENDED_SECONDS)


def _ended_key(name):
	return f"accesslobby_ended:{name}"


def _signed_out_key(sid):
	return f"accesslobby_signed_out:{sid}"
