# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The way in: off to AccessLobby, and back with an answer that is checked before anything opens.

Two purposes. ``sign_in`` opens the ERPNext user that is connected to the AccessLobby person.
``connect`` makes that connection, for someone already signed in here with their password; for it
AccessLobby asks for the password again, however short ago it was typed.
"""

import base64
import hashlib
import hmac
import re
import secrets
import time
from urllib.parse import urlencode, urlsplit

import frappe
from frappe.sessions import hash_sid

from cetech_commerce_bridge.signin import (
	LINK,
	PASSWORD_ONLY,
	SignInError,
	address,
	client,
	sessions,
	settings,
	tokens,
)

COOKIE = "accesslobby_way_in"
MINUTES = 10


def _random():
	return secrets.token_urlsafe(32)


def _digest(value):
	return hashlib.sha256(value.encode()).hexdigest()


def _flow_key(state):
	return f"accesslobby_flow:{_digest(state)}"


def begin(purpose, redirect_to=None):
	"""The address at AccessLobby to send this browser to."""
	conf = settings()
	endpoint = client.metadata()["authorization_endpoint"]
	state, nonce, verifier = _random(), _random(), _random()
	browser = frappe.request.cookies.get(COOKIE)
	if not browser or not re.fullmatch(r"[A-Za-z0-9_-]{43}", browser):
		browser = _random()
	flow = {
		"purpose": purpose,
		"nonce": nonce,
		"verifier": verifier,
		"browser": _digest(browser),
		"began": int(time.time()),
		"redirect_to": safe_path(redirect_to),
	}
	ask = {
		"client_id": conf.client_id,
		"redirect_uri": address("callback"),
		"response_type": "code",
		"scope": "openid email",
		"state": state,
		"nonce": nonce,
		"code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
		.rstrip(b"=")
		.decode(),
		"code_challenge_method": "S256",
	}
	if purpose == "connect":
		flow.update(user=may_connect(frappe.session.user), session=hash_sid(frappe.session.sid))
		ask.update(prompt="login", max_age="0")
	frappe.cache.set_value(_flow_key(state), flow, expires_in_sec=MINUTES * 60)
	frappe.local.cookie_manager.set_cookie(COOKIE, browser, httponly=True, max_age=MINUTES * 60)
	return f"{endpoint}?{urlencode(ask)}"


def finish(answer, reference):
	"""AccessLobby sent the browser back. Returns ``(purpose, where to go next)``."""
	flow = _take_flow(answer.get("state"))
	if answer.get("error"):
		cancelled = answer["error"] in ("access_denied", "login_required", "interaction_required")
		raise SignInError("ended" if cancelled else "setup", "cancelled" if cancelled else "not_accepted")
	issuer = answer.get("iss")
	code = answer.get("code")
	if not isinstance(code, str) or not code or (issuer and issuer != settings().issuer):
		raise SignInError("invalid", "answer_incomplete")

	connecting = flow["purpose"] == "connect"
	id_token, access_token = client.exchange_code(code, flow["verifier"], address("callback"))
	identity = tokens.read_id_token(id_token, flow["nonce"], flow["began"] if connecting else None)
	access_ends = tokens.check_access_token(access_token, identity)
	client.check_entry(access_token, reference)
	person, receipt = client.who_is_it(access_token, reference)

	if connecting:
		connect(flow, identity, person)
	else:
		user = connected_user(identity, person)
		sessions.open_session(user, identity, receipt, access_ends)
	return flow["purpose"], flow["redirect_to"]


def _take_flow(state):
	"""What we kept when this browser left. It can be used once, and only by the same browser."""
	browser = frappe.request.cookies.get(COOKIE) or ""
	if not isinstance(state, str) or not 0 < len(state) <= 100:
		raise SignInError("invalid", "state_unknown")
	key = _flow_key(state)
	flow = frappe.cache.get_value(key, expires=True)
	if not flow or not hmac.compare_digest(flow["browser"], _digest(browser)):
		raise SignInError("invalid", "state_unknown")
	# Of two requests with the same answer, only the one that removes it goes on.
	if not frappe.cache.delete(frappe.cache.make_key(key)):
		raise SignInError("invalid", "state_used")
	if flow["began"] < time.time() - MINUTES * 60:
		raise SignInError("ended", "too_slow")
	return flow


def may_connect(user):
	"""The user, if AccessLobby may open it: an enabled member of staff, never the Administrator."""
	row = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True)
	if user in PASSWORD_ONLY or not row or not row.enabled or row.user_type != "System User":
		raise SignInError("refused", "user_not_allowed")
	return user


def connect(flow, identity, person):
	"""Tie the AccessLobby person to the user who is signed in here. Neither may be tied already."""
	if (
		frappe.session.user != flow["user"]
		or hash_sid(frappe.session.sid) != flow["session"]
		or sessions.KEY in frappe.session.data
	):
		raise SignInError("ended", "other_session")
	user = may_connect(flow["user"])
	if frappe.db.exists(LINK, {"user": user}):
		raise SignInError("refused", "user_already_connected")
	if frappe.db.exists(LINK, {"person_id": person}):
		raise SignInError("refused", "person_already_connected")
	try:
		frappe.get_doc(
			{
				"doctype": LINK,
				"user": user,
				"person_id": person,
				"issuer": settings().issuer,
				"subject": identity["sub"],
				"connected_on": frappe.utils.now(),
			}
		).insert(ignore_permissions=True)
	except (frappe.UniqueValidationError, frappe.DuplicateEntryError):
		raise SignInError("refused", "user_already_connected") from None
	frappe.db.commit()


def connected_user(identity, person):
	"""The ERPNext user this person connected. Found by the person number alone, never by email."""
	link = frappe.db.get_value(
		LINK, {"person_id": person, "issuer": settings().issuer}, ["name", "user", "subject"], as_dict=True
	)
	if not link:
		raise SignInError("refused", "not_connected")
	if link.subject != identity["sub"]:
		raise SignInError("refused", "sign_in_changed")
	user = may_connect(link.user)
	frappe.db.set_value(LINK, link.name, "last_sign_in", frappe.utils.now(), update_modified=False)
	return user


def disconnect():
	"""The signed-in user takes their own link away. Sessions opened with it end."""
	link = frappe.db.get_value(LINK, {"user": frappe.session.user})
	if link:
		frappe.delete_doc(LINK, link, ignore_permissions=True)


def safe_path(value):
	"""A path on this site, or None. Never another site's address."""
	if not isinstance(value, str) or not value or len(value) > 1000:
		return None
	if re.search(r"[\x00-\x20\x7f\\]", value):
		return None
	parts = urlsplit(value)
	if parts.scheme or parts.netloc:
		if f"{parts.scheme}://{parts.netloc}" != client.origin(address()):
			return None
		value = parts._replace(scheme="", netloc="").geturl()
	if not value.startswith("/") or value.startswith("//") or value.startswith("/login"):
		return None
	return value
