# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Checks of what AccessLobby signs: the ID token, the access token and the logout token.

Every claim the contract names is checked here, against the keys AccessLobby publishes. A token
that fails any of them is refused with one answer, whatever was wrong with it.
"""

import time

import jwt

from cetech_commerce_bridge.signin import SignInError, client, settings

API_AUDIENCE = "accesslobby-api"
LOGOUT_EVENT = "http://schemas.openid.net/event/backchannel-logout"
LEEWAY = 5
LONGEST_TOKEN = 16 * 1024
OLDEST_LOGOUT = 300


def _key(token):
	try:
		header = jwt.get_unverified_header(token)
	except jwt.PyJWTError:
		raise SignInError("invalid", "token_unreadable") from None
	kid = header.get("kid")
	if header.get("alg") != "RS256" or not kid:
		raise SignInError("invalid", "token_unsigned")
	for fresh in (False, True):
		for entry in client.signing_keys(fresh=fresh):
			if entry.get("kid") == kid and entry.get("kty") == "RSA" and entry.get("use", "sig") == "sig":
				return jwt.PyJWK.from_dict(entry, algorithm="RS256").key
	raise SignInError("invalid", "token_key_unknown")


def _decode(token, audience, required):
	if not isinstance(token, str) or not token or len(token) > LONGEST_TOKEN:
		raise SignInError("invalid", "token_unreadable")
	try:
		return jwt.decode(
			token,
			_key(token),
			algorithms=["RS256"],
			audience=audience,
			issuer=settings().issuer,
			leeway=LEEWAY,
			options={"require": required},
		)
	except jwt.PyJWTError:
		raise SignInError("invalid", "token_refused") from None


def _text(value):
	return isinstance(value, str) and bool(value)


def read_id_token(token, nonce, fresh_since=None):
	"""Who signed in: the claims, after every check. ``fresh_since``: the password was typed after it."""
	claims = _decode(token, settings().client_id, ["iss", "sub", "aud", "exp", "iat", "nonce"])
	audience = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
	if (
		audience != [settings().client_id]
		or claims.get("azp", settings().client_id) != settings().client_id
		or claims["nonce"] != nonce
		or not _text(claims["sub"])
		or not _text(claims.get("sid"))
	):
		raise SignInError("invalid", "id_token_refused")
	if fresh_since is not None:
		signed_in = claims.get("auth_time")
		if not isinstance(signed_in, int) or signed_in < fresh_since - LEEWAY:
			raise SignInError("invalid", "not_signed_in_afresh")
	if claims.get("email_verified") is not True:
		raise SignInError("refused", "email_not_verified")
	return claims


def check_access_token(token, identity):
	"""When the access token ends, after checking that it is this person's, for this application."""
	claims = _decode(token, API_AUDIENCE, ["iss", "sub", "aud", "exp"])
	if (
		claims.get("azp") != settings().client_id
		or claims["sub"] != identity["sub"]
		or claims.get("sid", identity["sid"]) != identity["sid"]
	):
		raise SignInError("invalid", "access_token_refused")
	return int(claims["exp"])


def read_logout_token(token):
	"""(the ended session or None, the person or None) of a genuine logout message, read once only."""
	claims = _decode(token, settings().client_id, ["iss", "aud", "iat", "jti", "events"])
	events = claims["events"]
	sid, sub = claims.get("sid"), claims.get("sub")
	if (
		"nonce" in claims
		or not isinstance(events, dict)
		or list(events) != [LOGOUT_EVENT]
		or events[LOGOUT_EVENT] != {}
		or not _text(claims["jti"])
		or not (sid or sub)
		or not (sid is None or _text(sid))
		or not (sub is None or _text(sub))
		or claims["iat"] < time.time() - OLDEST_LOGOUT - LEEWAY
	):
		raise SignInError("invalid", "logout_token_refused")
	return sid, sub
