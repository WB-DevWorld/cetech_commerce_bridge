# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The one place that calls AccessLobby: its sign-in service (OpenID Connect) and its API.

It reads, exchanges a sign-in code, and asks about or ends a session. It never follows a redirect,
so a token is only ever sent to the addresses in the settings, and never reads a long answer.
Tokens and receipts are never logged.
"""

import json
from urllib.parse import urlsplit

import frappe
import requests

from cetech_commerce_bridge.signin import SignInError, settings

TIMEOUT = 5
STATUS_TIMEOUT = 3
LONGEST_ANSWER = 256 * 1024
KEEP_METADATA_SECONDS = 300
KEEP_KEYS_SECONDS = 3600

RECEIPT_V1 = "accesslobby.peer-session.v0.1"
RECEIPT_V2 = "accesslobby.peer-session.v0.2"


def _call(method, url, timeout=TIMEOUT, **kwargs):
	"""(status, answer as a dict or None). Raises ``unavailable`` when there is no usable answer."""
	try:
		with requests.request(
			method, url, timeout=timeout, allow_redirects=False, stream=True, **kwargs
		) as response:
			body = b""
			for chunk in response.iter_content(16 * 1024):
				body += chunk
				if len(body) > LONGEST_ANSWER:
					raise SignInError("unavailable", "answer_too_long")
			status = response.status_code
	except requests.RequestException:
		raise SignInError("unavailable", "no_answer") from None
	if status >= 500 or 300 <= status < 400:
		raise SignInError("unavailable", f"answer_{status}")
	try:
		answer = json.loads(body) if body else None
	except ValueError:
		answer = None
	return status, answer if isinstance(answer, dict) else None


def origin(url):
	parts = urlsplit(url or "")
	return f"{parts.scheme}://{parts.netloc}"


def metadata(fresh=False):
	"""The sign-in service's own description of its addresses, checked and kept for five minutes."""
	issuer = settings().issuer
	key = f"accesslobby_metadata:{issuer}"
	if not fresh and (kept := frappe.cache.get_value(key, expires=True)):
		return kept
	status, answer = _call("GET", f"{issuer}/.well-known/openid-configuration")
	if status != 200 or not answer:
		raise SignInError("setup", "issuer_not_found")
	if answer.get("issuer") != issuer:
		raise SignInError("setup", "issuer_mismatch")
	kept = {}
	for name in ("authorization_endpoint", "token_endpoint", "jwks_uri", "end_session_endpoint"):
		if origin(answer.get(name)) != origin(issuer):
			raise SignInError("setup", "issuer_mismatch")
		kept[name] = answer[name]
	frappe.cache.set_value(key, kept, expires_in_sec=KEEP_METADATA_SECONDS)
	return kept


def signing_keys(fresh=False):
	"""The keys AccessLobby signs with. Asked again when a new key turns up, at most twice a minute."""
	issuer = settings().issuer
	key = f"accesslobby_keys:{issuer}"
	kept = frappe.cache.get_value(key, expires=True)
	if kept and not fresh:
		return kept
	asked = f"accesslobby_keys_asked:{issuer}"
	if kept and frappe.cache.get_value(asked, expires=True):
		return kept
	frappe.cache.set_value(asked, 1, expires_in_sec=30)
	status, answer = _call("GET", metadata()["jwks_uri"])
	if status != 200 or not answer or not isinstance(answer.get("keys"), list):
		raise SignInError("unavailable", "no_signing_keys")
	frappe.cache.set_value(key, answer["keys"], expires_in_sec=KEEP_KEYS_SECONDS)
	return answer["keys"]


def exchange_code(code, verifier, redirect_uri):
	"""The two tokens for a sign-in code. No refresh token is kept: the session follows a receipt."""
	conf = settings()
	form = {
		"grant_type": "authorization_code",
		"code": code,
		"code_verifier": verifier,
		"redirect_uri": redirect_uri,
		"client_id": conf.client_id,
	}
	secret = conf.get_password("client_secret", raise_exception=False)
	extra = {"auth": (conf.client_id, secret)} if secret else {}
	status, answer = _call("POST", metadata()["token_endpoint"], data=form, **extra)
	if status != 200:
		error = (answer or {}).get("error")
		if error in ("invalid_client", "unauthorized_client"):
			raise SignInError("setup", error)
		raise SignInError("invalid", "code_refused")
	if not answer or not answer.get("id_token") or not answer.get("access_token"):
		raise SignInError("setup", "tokens_missing")
	return answer["id_token"], answer["access_token"]


def _api(method, path, timeout=TIMEOUT, **headers):
	return _call(
		method,
		f"{settings().api_url}{path}",
		timeout=timeout,
		headers={name.replace("_", "-"): value for name, value in headers.items()},
	)


REFUSALS = {
	(403, "application_entry_denied"): "refused",
	(403, "application_signup_closed"): "refused",
	(403, "application_unavailable"): "refused",
	(403, "identity_suspended"): "refused",
	(401, "invalid_peer_session"): "refused",
	(401, "unauthorized"): "refused",
	(401, "session_ended"): "ended",
	(401, "missing_session"): "ended",
	(429, "session_receipt_limit"): "limit",
	(429, "request_budget_exceeded"): "limit",
}


def _refusal(status, answer):
	error = (answer or {}).get("error")
	known = error if isinstance(error, str) and (status, error) in REFUSALS else f"api_{status}"
	return SignInError(REFUSALS.get((status, error), "refused" if status == 403 else "setup"), known)


def check_entry(access_token, reference):
	"""Raises unless AccessLobby lets this person into this application."""
	status, answer = _api(
		"GET", "/v1/application-entry", authorization=f"Bearer {access_token}", x_request_id=reference
	)
	if status != 200:
		raise _refusal(status, answer)
	if (
		not answer
		or answer.get("contract") != "accesslobby.app-entry.v0.1"
		or answer.get("clientId") != settings().client_id
		or answer.get("admitted") is not True
	):
		raise SignInError("unavailable", "entry_not_understood")


def receipts_key():
	return f"accesslobby_receipts:{settings().api_url}"


def receipt_version():
	"""The newest session receipt this AccessLobby gives: "2" follows the sign-in for up to 12 hours,
	"1" lasts only as long as the access token (about 15 minutes)."""
	key = receipts_key()
	kept = frappe.cache.get_value(key, expires=True)
	if kept:
		return kept
	status, answer = _api("GET", "/v1/consumer-capabilities")
	versions = (answer or {}).get("peerSessionVersions") if status == 200 else None
	kept = "2" if isinstance(versions, list) and RECEIPT_V2 in versions else "1"
	frappe.cache.set_value(key, kept, expires_in_sec=600)
	return kept


def who_is_it(access_token, reference):
	"""(the lasting person number, the session receipt as AccessLobby gave it or None)."""
	status, answer = _api(
		"GET",
		"/v1/me",
		authorization=f"Bearer {access_token}",
		x_request_id=reference,
		x_accesslobby_session_receipt=receipt_version(),
	)
	if status != 200:
		raise _refusal(status, answer)
	person = (answer or {}).get("person")
	if (
		(answer or {}).get("contract") != "accesslobby.identity.v0.1"
		or not isinstance(person, dict)
		or not isinstance(person.get("id"), str)
		or not person["id"]
		or person.get("status") != "active"
	):
		raise SignInError("unavailable", "identity_not_understood")
	if "peerSession" not in answer:
		return person["id"], None
	return person["id"], _checked_receipt(answer["peerSession"])


def _whole(value):
	return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _checked_receipt(receipt):
	if (
		not isinstance(receipt, dict)
		or receipt.get("contract") not in (RECEIPT_V1, RECEIPT_V2)
		or not isinstance(receipt.get("receipt"), str)
		or not 20 <= len(receipt["receipt"]) <= 200
		or not _whole(receipt.get("expiresAt"))
		or not _whole(receipt.get("checkAfterSeconds"))
		or not _whole(receipt.get("offlineGraceSeconds"))
	):
		raise SignInError("unavailable", "receipt_not_understood")
	return {
		"receipt": receipt["receipt"],
		"expires_at": receipt["expiresAt"],
		"check_after": min(receipt["checkAfterSeconds"], 30),
		"grace": min(receipt["offlineGraceSeconds"], 90),
	}


def session_is_active(receipt):
	"""True or False from AccessLobby; raises ``unavailable`` when it gives no clear answer."""
	status, answer = _api(
		"POST",
		"/v1/peer-sessions/status",
		timeout=STATUS_TIMEOUT,
		authorization=f"PeerSession {receipt}",
		x_accesslobby_client_id=settings().client_id,
	)
	if status == 401 and (answer or {}).get("error") == "invalid_peer_session":
		return False
	if (
		status != 200
		or not answer
		or answer.get("contract") not in (RECEIPT_V1, RECEIPT_V2)
		or not isinstance(answer.get("active"), bool)
	):
		raise SignInError("unavailable", "status_not_understood")
	return answer["active"]


def end_session(receipt):
	"""Tell AccessLobby that this browser's sign-in has ended, for every connected application."""
	status, _answer = _api(
		"POST",
		"/v1/peer-sessions/end",
		authorization=f"PeerSession {receipt}",
		x_accesslobby_client_id=settings().client_id,
	)
	return status == 200
