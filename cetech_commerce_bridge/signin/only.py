# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Staff sign in only with AccessLobby (Frank, 31 Dec 2026). Off until **Staff Sign In Only with
AccessLobby** is ticked.

What is refused is the opening of a session, not the typing of a password: a password, a link by
email, a password that was just reset and every other sign-in service all end in Frappe's
``on_login``, so none of them is a way round. Keys of programs open no session and go on working.

A password still opens the Administrator, the logins named in the settings, and customers, who are
not staff. That is the way back when AccessLobby does not answer.

Whoever has no connection yet and no password that works gets a **joining link** from a System
Manager. It works once, for one login and one day, and the person who opens it signs in at
AccessLobby with a password typed at that moment. Only a digest of it is kept, in the cache: a link
that is lost with the cache is made again.
"""

import hashlib
import secrets

import frappe
from frappe import _

from cetech_commerce_bridge.signin import LINK, PASSWORD_ONLY, SignInError, address, is_on, settings

LINK_HOURS = 24


def is_only():
	return is_on() and bool(frappe.utils.cint(settings().get("only_accesslobby")))


def password_closed_for(user):
	"""May this user only come in with AccessLobby?"""
	if not user or user in PASSWORD_ONLY or not is_only():
		return False
	if user in _named():
		return False
	return frappe.db.get_value("User", user, "user_type") == "System User"


def _named():
	return {row.user for row in settings().get("password_users") or []}


def on_login(login_manager):
	"""Hook ``on_login``: before any session is opened, whichever way the person came."""
	user = login_manager.user
	if frappe.flags.opened_with_accesslobby == user or not password_closed_for(user):
		return
	who = frappe.session.user if frappe.session else None
	if who and who not in ("Guest", user) and frappe.has_permission("User", "impersonate", doc=user):
		return  # Frappe's own Impersonate, by somebody who is signed in and may do it.
	frappe.throw(
		_(
			"Staff sign in with AccessLobby here, not with a password. Go back to the sign-in page and press Sign in with AccessLobby."
		),
		frappe.AuthenticationError,
		title=_("Sign In with AccessLobby"),
	)


def not_connected():
	"""Staff who could not come in at all: no connection, and no password that works."""
	connected = set(frappe.get_all(LINK, pluck="user", limit=0))
	skip = connected | _named() | set(PASSWORD_ONLY)
	staff = frappe.get_all(
		"User",
		filters={"enabled": 1, "user_type": "System User"},
		fields=["name", "full_name"],
		order_by="full_name",
		limit=0,
	)
	return [row for row in staff if row.name not in skip]


def make_joining_link(user):
	"""An address that joins ``user`` to the AccessLobby account of whoever opens it. A new one takes
	the place of the one before."""
	from cetech_commerce_bridge.signin import flow

	flow.may_connect(user)
	if frappe.db.exists(LINK, {"user": user}):
		raise SignInError("refused", "user_already_connected")
	code = secrets.token_urlsafe(32)
	forget_joining_link(user)
	frappe.cache.set_value(_code_key(_digest(code)), user, expires_in_sec=LINK_HOURS * 3600)
	frappe.cache.set_value(_user_key(user), _digest(code), expires_in_sec=LINK_HOURS * 3600)
	frappe.get_doc("User", user).add_comment(
		"Info", _("made a link that joins this login to an AccessLobby account")
	)
	return f"{address('join')}?code={code}"


def user_of(code):
	"""The user a joining link is for."""
	user = frappe.cache.get_value(_code_key(_digest(code)), expires=True) if isinstance(code, str) else None
	if not user:
		raise SignInError("invalid", "joining_link_unknown")
	return user


def forget_joining_link(user):
	digest = frappe.cache.get_value(_user_key(user), expires=True)
	if digest:
		frappe.cache.delete_value([_code_key(digest), _user_key(user)])


def _digest(code):
	return hashlib.sha256(code.encode()).hexdigest()


def _code_key(digest):
	return f"accesslobby_join:{digest}"


def _user_key(user):
	return f"accesslobby_join_user:{user}"
