# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The way in: off to AccessLobby, and back with an answer that is checked before anything opens.

Two purposes. ``sign_in`` opens the ERPNext user that is connected to the AccessLobby person.
``connect`` makes that connection, for someone already signed in here with their password, and
``join`` makes it for whoever holds a joining link (``only.py``). For both AccessLobby asks for its
password again, however short ago it was typed.
"""

import base64
import hashlib
import hmac
import re
import secrets
import time
from urllib.parse import quote, urlencode, urlsplit

import frappe
from frappe.sessions import hash_sid
from werkzeug.urls import iri_to_uri

from cetech_commerce_bridge.signin import (
	BASE,
	LINK,
	PASSWORD_ONLY,
	SignInError,
	address,
	client,
	only,
	sessions,
	settings,
	tokens,
)

COOKIE = "accesslobby_way_in"
# As long as the link in AccessLobby's own email works: somebody may have to confirm theirs first.
MINUTES = 30
# For how long a sign-in that came to nothing still knows the page the person wanted: a working day.
WANTED_HOURS = 8
LONGEST_PATH = 1000


def _random():
	return secrets.token_urlsafe(32)


def _digest(value):
	return hashlib.sha256(value.encode()).hexdigest()


def _flow_key(state):
	return f"accesslobby_flow:{_digest(state)}"


def _wanted_key(state):
	return f"accesslobby_wanted:{_digest(state)}"


def begin(purpose, redirect_to=None, code=None):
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
	if purpose == "connect":
		flow["redirect_to"] = home_path(flow["redirect_to"])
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
	elif purpose == "join":
		only.user_of(code)
		flow.update(code=code, redirect_to=join_path(code))
		ask.update(prompt="login", max_age="0")
	frappe.cache.set_value(_flow_key(state), flow, expires_in_sec=MINUTES * 60)
	# Apart from the flow, which is gone once it has been used or is too old.
	frappe.cache.set_value(
		_wanted_key(state),
		{name: flow[name] for name in ("browser", "began", "redirect_to")},
		expires_in_sec=WANTED_HOURS * 3600,
	)
	frappe.local.cookie_manager.set_cookie(COOKIE, browser, httponly=True, max_age=WANTED_HOURS * 3600)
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

	purpose = flow["purpose"]
	afresh = purpose in ("connect", "join")
	id_token, access_token = client.exchange_code(code, flow["verifier"], address("callback"))
	identity = tokens.read_id_token(id_token, flow["nonce"], flow["began"] if afresh else None)
	access_ends = tokens.check_access_token(access_token, identity)
	client.check_entry(access_token, reference)
	person, receipt = client.who_is_it(access_token, reference)

	if purpose == "connect":
		connect(flow, identity, person)
		return purpose, flow["redirect_to"]
	if purpose == "join":
		join(flow["code"], identity, person)
	user = connected_user(identity, person)
	sessions.open_session(user, identity, receipt, access_ends)
	return purpose, None if purpose == "join" else flow["redirect_to"]


def _take_flow(state):
	"""What we kept when this browser left. It can be used once, and only by the same browser."""
	key = _flow_key(state) if _may_be_a_state(state) else None
	flow = _of_this_browser(key)
	if not flow:
		left = _of_this_browser(_wanted_key(state)) if key else None
		if left and _too_old(left):
			raise SignInError("ended", "too_slow")
		raise SignInError("invalid", "state_unknown")
	# Of two requests with the same answer, only the one that removes it goes on.
	if not frappe.cache.delete(frappe.cache.make_key(key)):
		raise SignInError("invalid", "state_used")
	if _too_old(flow):
		raise SignInError("ended", "too_slow")
	return flow


def wanted_page(state):
	"""The page this browser was on its way to when it left with this state, or None. It lets nobody
	in: it is only where "Try again" leads after a sign-in that was late, refused or failed."""
	left = _of_this_browser(_wanted_key(state)) if _may_be_a_state(state) else None
	return left["redirect_to"] if left else None


def _may_be_a_state(state):
	return isinstance(state, str) and 0 < len(state) <= 100


def _of_this_browser(key):
	kept = frappe.cache.get_value(key, expires=True) if key else None
	browser = frappe.request.cookies.get(COOKIE) or ""
	return kept if kept and hmac.compare_digest(kept["browser"], _digest(browser)) else None


def _too_old(kept):
	return kept["began"] < time.time() - MINUTES * 60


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
	_tie(flow["user"], identity, person)


def join(code, identity, person):
	"""The same for somebody who holds a joining link. It is spent once the two are tied."""
	user = only.user_of(code)
	_tie(user, identity, person)
	only.forget_joining_link(user)


def _tie(user, identity, person):
	user = may_connect(user)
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
	if not isinstance(value, str) or not value or len(value) > LONGEST_PATH:
		return None
	if re.search(r"[\x00-\x1f\x7f\\]", value) or value != value.strip():
		return None
	parts = urlsplit(value)
	if parts.scheme or parts.netloc:
		if f"{parts.scheme}://{parts.netloc}" != client.origin(address()):
			return None
		value = parts._replace(scheme="", netloc="").geturl()
	if not value.startswith("/") or value.startswith("//") or value.startswith("/login"):
		return None
	# Frappe hands on the name of a record as it reads, with its spaces and accents.
	return iri_to_uri(value)


def with_wanted(path, wanted):
	"""``path`` with the wanted page as its ``redirect-to``: the whole address as one value, or the
	part of its own query behind the first & is lost."""
	return f"{path}?redirect-to={quote(wanted, safe='')}" if wanted else path


def join_path(code):
	return f"/{BASE}/join?code={quote(code, safe='')}"


def home_path(wanted=None):
	"""The page where a person connects their account, which remembers where they were going."""
	path = with_wanted(f"/{BASE}", wanted)
	return path if len(path) <= LONGEST_PATH else f"/{BASE}"
