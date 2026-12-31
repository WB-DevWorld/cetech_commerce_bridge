# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Staff sign-in with AccessLobby (docs/SIGN_IN.md). No service is reached: AccessLobby is played
here, with a signing key made for the run."""

import base64
import hashlib
import time
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import frappe
import jwt
import requests
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_user
from cryptography.hazmat.primitives.asymmetric import rsa
from frappe.utils import set_request
from werkzeug.exceptions import HTTPException, ServiceUnavailable

from cetech_commerce_bridge.signin import (
	BASE,
	LINK,
	SESSION,
	SETTINGS,
	SignInError,
	client,
	flow,
	only,
	pages,
	sessions,
	tokens,
)

ISSUER = "https://sign-in.example.com/realms/test"
API = "https://api.example.com"
CLIENT = "erp-test"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PERSON = "11111111-2222-4333-8444-555555555555"
RECEIPT = "receipt-of-a-made-up-session"


def signed(claims, key=KEY, kid="k1", **header):
	return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid, **header})


class AccessLobby:
	"""What AccessLobby answers. A test changes the parts it is about."""

	def __init__(self):
		self.asked = []
		self.person = PERSON
		self.status = "active"
		self.entry = (200, None)
		self.active = True
		self.down = False
		self.versions = [client.RECEIPT_V1, client.RECEIPT_V2]
		self.id_claims = {}
		self.access_claims = {}
		self.nonce = None
		self.challenge = None

	def call(self, method, url, timeout=None, **kwargs):
		path = urlsplit(url).path
		self.asked.append((method, path))
		if self.down:
			raise SignInError("unavailable", "no_answer")
		headers = kwargs.get("headers") or {}
		if path.endswith("/openid-configuration"):
			base = f"{ISSUER}/protocol/openid-connect"
			return 200, {
				"issuer": ISSUER,
				"authorization_endpoint": f"{base}/auth",
				"token_endpoint": f"{base}/token",
				"jwks_uri": f"{base}/certs",
				"end_session_endpoint": f"{base}/logout",
			}
		if path.endswith("/certs"):
			key = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)
			return 200, {"keys": [{**key, "kid": "k1", "use": "sig", "alg": "RS256"}]}
		if path.endswith("/token"):
			proof = hashlib.sha256(kwargs["data"]["code_verifier"].encode()).digest()
			if base64.urlsafe_b64encode(proof).rstrip(b"=").decode() != self.challenge:
				return 400, {"error": "invalid_grant"}
			return 200, {"id_token": self.id_token(), "access_token": self.access_token()}
		if path == "/v1/application-entry":
			status, answer = self.entry
			if status != 200:
				return status, answer
			return 200, {"contract": "accesslobby.app-entry.v0.1", "clientId": CLIENT, "admitted": True}
		if path == "/v1/consumer-capabilities":
			return 200, {"peerSessionVersions": self.versions}
		if path == "/v1/me":
			return 200, {
				"contract": "accesslobby.identity.v0.1",
				"person": {"id": self.person, "status": self.status},
				"peerSession": {
					"contract": client.RECEIPT_V2,
					"receipt": RECEIPT,
					"expiresAt": int(time.time()) + 43200,
					"checkAfterSeconds": 30,
					"offlineGraceSeconds": 90,
				},
			}
		if path.startswith("/v1/peer-sessions/"):
			assert headers["authorization"] == f"PeerSession {RECEIPT}"
			assert headers["x-accesslobby-client-id"] == CLIENT
			return 200, {"contract": client.RECEIPT_V2, "active": self.active}
		raise AssertionError(url)

	def id_token(self, **claims):
		now = int(time.time())
		return signed(
			{
				"iss": ISSUER,
				"aud": CLIENT,
				"azp": CLIENT,
				"sub": "subject-1",
				"sid": "sid-1",
				"nonce": self.nonce,
				"iat": now,
				"exp": now + 300,
				"auth_time": now,
				"email_verified": True,
				**self.id_claims,
				**claims,
			}
		)

	def access_token(self, **claims):
		now = int(time.time())
		return signed(
			{
				"iss": ISSUER,
				"aud": ["accesslobby-api"],
				"azp": CLIENT,
				"sub": "subject-1",
				"sid": "sid-1",
				"iat": now,
				"exp": now + 900,
				**self.access_claims,
				**claims,
			}
		)


class SignInCase(PIMTestCase):
	def setUp(self):
		super().setUp()
		# Sign-ins write at once on a site; here everything is taken back after each test.
		self.kept_back = [patch.object(frappe.local.db, target) for target in ("commit", "rollback")]
		for keep in self.kept_back:
			keep.start()
		self.there = AccessLobby()
		playing = patch.object(client, "_call", self.there.call)
		playing.start()
		self.addCleanup(playing.stop)
		self.forget()
		self.addCleanup(self.forget)
		self.staff = make_user("sign-in-staff@example.com", "PIM Manager").name
		conf = frappe.get_doc(SETTINGS)
		conf.update(
			{"enabled": 1, "issuer": ISSUER, "api_url": API, "client_id": CLIENT, "client_secret": ""}
		)
		conf.save()
		self.site = urlsplit(frappe.utils.get_url("/", allow_header_override=False))
		self.request("GET", f"/{BASE}")

	def tearDown(self):
		for keep in self.kept_back:
			keep.stop()
		super().tearDown()
		frappe.clear_document_cache(SETTINGS, SETTINGS)

	def forget(self):
		frappe.cache.delete_keys("accesslobby_")

	def request(self, method, path, cookie=None, query=None, form=None):
		headers = [("Cookie", f"{flow.COOKIE}={cookie}")] if cookie else []
		set_request(method=method, path=path, query_string=query or {}, headers=headers)
		frappe.local.form_dict = frappe._dict(form or query or {})
		frappe.local.request_ip = "127.0.0.1"
		frappe.local.cache = {}
		frappe.local.cookie_manager = MagicMock()

	def as_user(self, user):
		frappe.set_user(user)
		frappe.local.session.data = frappe._dict()

	def go(self, purpose="sign_in", redirect_to=None):
		"""Leave for AccessLobby. Returns the browser's cookie and the state that comes back."""
		self.request("GET", f"/{BASE}/start")
		asked = parse_qs(urlsplit(flow.begin(purpose, redirect_to)).query)
		self.there.nonce = asked["nonce"][0]
		self.there.challenge = asked["code_challenge"][0]
		cookie = frappe.local.cookie_manager.set_cookie.call_args.args[1]
		return cookie, asked["state"][0]

	def come_back(self, cookie, state, **query):
		answer = {"state": state, "code": "a-code", **query}
		self.request("GET", f"/{BASE}/callback", cookie=cookie, query=answer)
		return flow.finish(answer, "reference")

	def connected(self, user=None, person=PERSON, subject="subject-1"):
		return frappe.get_doc(
			{
				"doctype": LINK,
				"user": user or self.staff,
				"person_id": person,
				"issuer": ISSUER,
				"subject": subject,
				"connected_on": frappe.utils.now(),
			}
		).insert()

	def assertStops(self, reason, act, *args, **kwargs):
		with self.assertRaises(SignInError) as stopped:
			act(*args, **kwargs)
		self.assertEqual(stopped.exception.reason, reason)


class TestTheWayIn(SignInCase):
	def sign_in(self, **query):
		with patch.object(sessions, "open_session") as opened:
			cookie, state = self.go(redirect_to=query.pop("redirect_to", None))
			answer = self.come_back(cookie, state, **query)
		return answer, opened

	def test_a_connected_person_opens_their_own_user(self):
		self.connected()
		answer, opened = self.sign_in(redirect_to="/desk/item")
		self.assertEqual(answer, ("sign_in", "/desk/item"))
		user, identity, receipt, _ends = opened.call_args.args
		self.assertEqual(
			(user, identity["sid"], receipt["receipt"]),
			(self.staff, "sid-1", RECEIPT),
		)
		self.assertTrue(frappe.db.get_value(LINK, {"user": self.staff}, "last_sign_in"))

	def test_what_is_sent_to_accesslobby(self):
		self.request("GET", f"/{BASE}/start")
		there = urlsplit(flow.begin("sign_in"))
		asked = parse_qs(there.query)
		self.assertEqual(asked["code_challenge_method"], ["S256"])
		self.assertEqual(asked["response_type"], ["code"])
		self.assertTrue(asked["redirect_uri"][0].endswith(f"/{BASE}/callback"))
		self.assertNotIn("prompt", asked)
		cookie = frappe.local.cookie_manager.set_cookie.call_args
		self.assertTrue(cookie.kwargs["httponly"])

	def test_an_email_address_never_finds_a_user(self):
		self.there.id_claims = {"email": self.staff}
		users = frappe.db.count("User")
		cookie, state = self.go()
		self.assertStops("not_connected", self.come_back, cookie, state)
		self.assertEqual(frappe.db.count("User"), users)
		self.assertFalse(frappe.db.exists(LINK, {"user": self.staff}))

	def test_an_answer_works_once_and_only_in_the_browser_that_left(self):
		self.connected()
		cookie, state = self.go()
		self.assertStops("state_unknown", self.come_back, "x" * 43, state)
		self.assertStops("state_unknown", self.come_back, None, state)
		with patch.object(sessions, "open_session"):
			self.come_back(cookie, state)
			self.assertStops("state_unknown", self.come_back, cookie, state)
		self.assertStops("state_unknown", self.come_back, cookie, "made-up")

	def test_who_may_not_enter(self):
		self.connected()
		for change, reason in (
			({"entry": (403, {"error": "application_entry_denied"})}, "application_entry_denied"),
			({"entry": (403, {"error": "identity_suspended"})}, "identity_suspended"),
			({"entry": (418, {"error": "<b>odd</b>"})}, "api_418"),
			({"status": "suspended"}, "identity_not_understood"),
			({"id_claims": {"email_verified": False}}, "email_not_verified"),
			({"id_claims": {"sub": "subject-2"}, "access_claims": {"sub": "subject-2"}}, "sign_in_changed"),
		):
			with self.subTest(reason=reason):
				before = vars(self.there).copy()
				vars(self.there).update(change)
				cookie, state = self.go()
				self.assertStops(reason, self.come_back, cookie, state)
				vars(self.there).update(before)

	def test_a_cancelled_or_changed_answer(self):
		cookie, state = self.go()
		self.assertStops("cancelled", self.come_back, cookie, state, error="access_denied")
		cookie, state = self.go()
		self.assertStops("answer_incomplete", self.come_back, cookie, state, iss="https://other.example.com")

	def test_a_user_who_is_switched_off_or_no_staff_does_not_enter(self):
		self.connected()
		for change in ({"enabled": 0}, {"user_type": "Website User"}):
			with self.subTest(change=change):
				before = frappe.db.get_value("User", self.staff, ["enabled", "user_type"], as_dict=True)
				frappe.db.set_value("User", self.staff, change)
				self.assertStops("user_not_allowed", flow.connected_user, {"sub": "subject-1"}, PERSON)
				frappe.db.set_value("User", self.staff, before)

	def test_only_a_path_on_this_site_is_opened_afterwards(self):
		here = f"{self.site.scheme}://{self.site.netloc}"
		for value, wanted in (
			("/desk/item?x=1#y", "/desk/item?x=1#y"),
			(f"{here}/desk", "/desk"),
			("https://other.example.com/desk", None),
			("//other.example.com", None),
			("/\\other.example.com", None),
			("/desk\n", None),
			("javascript:alert(1)", None),
			(f"{here}//other.example.com", None),
			("/login", None),
			("desk", None),
			(None, None),
			(["/desk"], None),
			("/desk/item/Two Words é", "/desk/item/Two%20Words%20%C3%A9"),
			("/desk/item/Two%20Words?x=%26", "/desk/item/Two%20Words?x=%26"),
			(" /desk", None),
		):
			with self.subTest(value=value):
				self.assertEqual(flow.safe_path(value), wanted)

	def test_there_are_thirty_minutes_to_come_back(self):
		self.connected()
		for minutes, reason in ((29, None), (31, "too_slow")):
			cookie, state = self.go(redirect_to="/desk/item")
			with (
				self.subTest(minutes=minutes),
				patch.object(sessions, "open_session"),
				patch.object(flow.time, "time", return_value=time.time() + minutes * 60),
				patch.object(tokens, "read_id_token", return_value={"sub": "subject-1", "sid": "sid-1"}),
				patch.object(tokens, "check_access_token", return_value=0),
			):
				if reason:
					self.assertStops(reason, self.come_back, cookie, state)
				else:
					self.come_back(cookie, state)

	def test_the_wanted_page_outlives_the_sign_in_and_is_shown_to_its_browser_only(self):
		cookie, state = self.go(redirect_to="/desk/item?x=1&y=2")
		# After half an hour the sign-in itself is no longer kept.
		frappe.cache.delete_value(flow._flow_key(state))
		self.assertStops("state_unknown", self.come_back, cookie, state)
		self.assertEqual(flow.wanted_page(state), "/desk/item?x=1&y=2")
		with patch.object(flow, "MINUTES", -1):
			self.assertStops("too_slow", self.come_back, cookie, state)
		self.request("GET", f"/{BASE}/callback", cookie="x" * 43)
		self.assertIsNone(flow.wanted_page(state))
		for state in (None, "made-up", "x" * 101):
			self.assertIsNone(flow.wanted_page(state))


class TestConnecting(SignInCase):
	def test_a_signed_in_member_of_staff_connects_their_account(self):
		self.as_user(self.staff)
		cookie, state = self.go("connect")
		self.assertEqual(self.come_back(cookie, state)[0], "connect")
		link = frappe.get_doc(LINK, {"user": self.staff})
		self.assertEqual((link.person_id, link.subject, link.issuer), (PERSON, "subject-1", ISSUER))

	def test_connecting_remembers_where_the_person_was_going(self):
		self.as_user(self.staff)
		cookie, state = self.go("connect", redirect_to="/desk/item?x=1&y=2")
		self.assertEqual(
			self.come_back(cookie, state),
			("connect", f"/{BASE}?redirect-to=%2Fdesk%2Fitem%3Fx%3D1%26y%3D2"),
		)
		self.assertEqual(flow.home_path("/desk/" + "&" * 990), f"/{BASE}")

	def test_the_password_is_asked_again(self):
		self.as_user(self.staff)
		asked = parse_qs(urlsplit(flow.begin("connect")).query)
		self.assertEqual((asked["prompt"], asked["max_age"]), (["login"], ["0"]))
		cookie, state = self.go("connect")
		self.there.id_claims = {"auth_time": int(time.time()) - 600}
		self.assertStops("not_signed_in_afresh", self.come_back, cookie, state)

	def test_the_administrator_and_a_visitor_cannot_connect(self):
		for user in ("Administrator", "Guest"):
			self.as_user(user)
			self.assertStops("user_not_allowed", flow.begin, "connect")

	def test_neither_side_is_connected_twice(self):
		other = make_user("sign-in-other@example.com", "PIM Manager").name
		self.connected(user=other)
		self.as_user(self.staff)
		cookie, state = self.go("connect")
		self.assertStops("person_already_connected", self.come_back, cookie, state)
		self.there.person = "99999999-2222-4333-8444-555555555555"
		self.as_user(other)
		cookie, state = self.go("connect")
		self.assertStops("user_already_connected", self.come_back, cookie, state)

	def test_another_user_cannot_finish_what_one_began(self):
		other = make_user("sign-in-other@example.com", "PIM Manager").name
		self.as_user(self.staff)
		cookie, state = self.go("connect")
		self.as_user(other)
		self.assertStops("other_session", self.come_back, cookie, state)
		self.assertFalse(frappe.db.exists(LINK, {"person_id": PERSON}))


class TestTokens(SignInCase):
	def test_an_id_token_that_is_not_ours_is_refused(self):
		self.there.nonce = "n"
		tokens.read_id_token(self.there.id_token(), "n")
		for claims in (
			{"iss": "https://other.example.com"},
			{"aud": "someone-else"},
			{"aud": [CLIENT, "someone-else"]},
			{"azp": "someone-else"},
			{"nonce": "other"},
			{"exp": int(time.time()) - 60},
			{"sid": None},
			{"sub": ""},
		):
			with self.subTest(claims=claims), self.assertRaises(SignInError):
				tokens.read_id_token(self.there.id_token(**claims), "n")

	def test_a_token_signed_by_another_or_not_at_all_is_refused(self):
		claims = jwt.decode(self.there.access_token(), options={"verify_signature": False})
		for token in (
			signed(claims, OTHER_KEY),
			signed(claims, OTHER_KEY, kid="k2"),
			jwt.encode(claims, None, algorithm="none", headers={"kid": "k1"}),
			jwt.encode(claims, "a" * 64, algorithm="HS256", headers={"kid": "k1"}),
			"a.b.c",
			"",
			None,
			"x" * 20000,
		):
			with self.subTest(token=str(token)[:20]), self.assertRaises(SignInError):
				tokens.check_access_token(token, {"sub": "subject-1", "sid": "sid-1"})

	def test_the_access_token_is_the_same_persons_and_ours(self):
		identity = {"sub": "subject-1", "sid": "sid-1"}
		tokens.check_access_token(self.there.access_token(), identity)
		for claims in ({"sub": "x"}, {"sid": "x"}, {"azp": "x"}, {"aud": CLIENT}):
			with self.subTest(claims=claims), self.assertRaises(SignInError):
				tokens.check_access_token(self.there.access_token(**claims), identity)

	def logout_token(self, **claims):
		body = {
			"iss": ISSUER,
			"aud": CLIENT,
			"iat": int(time.time()),
			"exp": int(time.time()) + 60,
			"jti": "one",
			"sid": "sid-1",
			"events": {tokens.LOGOUT_EVENT: {}},
			**claims,
		}
		return signed({name: value for name, value in body.items() if value is not None})

	def test_a_logout_token(self):
		self.assertEqual(tokens.read_logout_token(self.logout_token()), ("sid-1", None))
		for claims in (
			{"nonce": "n"},
			{"events": {}},
			{"events": {tokens.LOGOUT_EVENT: {}, "more": {}}},
			{"sid": None},
			{"jti": None},
			{"aud": "someone-else"},
			{"iat": int(time.time()) - 900},
		):
			with self.subTest(claims=claims), self.assertRaises(SignInError):
				tokens.read_logout_token(self.logout_token(**claims))
		# An ID token is no logout token.
		self.there.nonce = "n"
		with self.assertRaises(SignInError):
			tokens.read_logout_token(self.there.id_token())


class TestSessions(SignInCase):
	def open(self, receipt=True):
		self.as_user("Guest")
		frappe.local.login_manager = MagicMock()
		frappe.local.session_obj = MagicMock()
		kept = (
			{"receipt": RECEIPT, "expires_at": int(time.time()) + 43200, "check_after": 30, "grace": 90}
			if receipt
			else None
		)
		return sessions.open_session(
			self.staff, {"sub": "subject-1", "sid": "sid-1"}, kept, int(time.time()) + 900
		)

	def status_questions(self):
		return self.there.asked.count(("POST", "/v1/peer-sessions/status"))

	def test_a_session_is_tied_to_accesslobbys(self):
		name = self.open()
		self.assertEqual(frappe.local.login_manager.login_as.call_args.args, (self.staff,))
		self.assertEqual(frappe.session.data[sessions.KEY], name)
		row = frappe.get_doc(SESSION, name)
		self.assertEqual((row.user, row.status), (self.staff, "Open"))
		# The receipt is a key: it is not readable in the database.
		self.assertNotIn(RECEIPT, row.receipt)

	def test_it_is_asked_about_every_thirty_seconds_and_not_more(self):
		name, now = self.open(), time.time()
		self.assertEqual(sessions._state(name, now + 20), "open")
		self.assertEqual(self.status_questions(), 0)
		self.assertEqual(sessions._state(name, now + 31), "open")
		self.assertEqual(sessions._state(name, now + 50), "open")
		self.assertEqual(self.status_questions(), 1)
		self.assertEqual(sessions._state(name, now + 62), "open")
		self.assertEqual(self.status_questions(), 2)

	def test_it_ends_when_accesslobby_says_so(self):
		name, now = self.open(), time.time()
		self.there.active = False
		self.assertEqual(sessions._state(name, now + 31), "ended")
		self.there.active = True
		self.assertEqual(sessions._state(name, now + 32), "ended")
		row = frappe.db.get_value(SESSION, name, ["status", "end_reason", "receipt"])
		self.assertEqual(row, ("Ended", "Ended at AccessLobby", None))
		# Leaving here afterwards does not change why it ended.
		sessions.on_logout()
		self.assertEqual(frappe.db.get_value(SESSION, name, "end_reason"), "Ended at AccessLobby")

	def test_an_accesslobby_that_does_not_answer(self):
		name, now = self.open(), time.time()
		self.there.down = True
		self.assertEqual(sessions._state(name, now + 40), "open")
		self.assertEqual(sessions._state(name, now + 45), "open")
		self.assertEqual(self.status_questions(), 1)
		self.assertEqual(sessions._state(name, now + 95), "unknown")
		self.there.down = False
		self.assertEqual(sessions._state(name, now + 111), "open")

	def test_while_it_cannot_be_confirmed_only_the_ways_out_are_open(self):
		self.open()
		with patch.object(sessions, "_state", return_value="unknown"):
			for path in ("/api/resource/Item", "/api/method/frappe.client.get"):
				self.request("GET", path)
				with self.assertRaises(sessions.SignInNotConfirmed):
					sessions.check()
			self.request("GET", "/desk")
			with self.assertRaises(ServiceUnavailable) as stopped:
				sessions.check()
			self.assertEqual(stopped.exception.response.status_code, 503)
			self.assertIn("Cannot Be Confirmed", stopped.exception.response.get_data(as_text=True))
			# "Try again" asks for the same page.
			self.request("GET", "/desk/item/Two Words", query={"x": "1", "y": "'<b>"})
			with self.assertRaises(ServiceUnavailable) as stopped:
				sessions.check()
			page = stopped.exception.response.get_data(as_text=True)
			self.assertIn('href="/desk/item/Two%20Words?x=1&amp;y=', page)
			self.assertNotIn("'<b>", page)
			self.assertIn("Try again", page)
			for path in ("/login", "/api/method/logout", f"/{BASE}", f"/{BASE}/sign-out"):
				self.request("GET", path)
				sessions.check()

	def test_an_ended_session_is_left(self):
		self.open()
		with patch.object(sessions, "_state", return_value="ended"):
			sessions.check()
		frappe.local.login_manager.logout.assert_called_once()

	def test_a_password_session_is_never_asked_about(self):
		self.as_user(self.staff)
		self.there.down = True
		self.there.asked.clear()
		sessions.check()
		self.assertEqual(self.there.asked, [])

	def test_without_a_receipt_it_lasts_as_long_as_the_token(self):
		name, now = self.open(receipt=False), time.time()
		self.assertEqual(sessions._state(name, now + 600), "open")
		self.assertEqual(sessions._state(name, now + 901), "ended")

	def test_a_signed_message_from_accesslobby_ends_it(self):
		name = self.open()
		self.assertEqual(sessions.signed_out_there("another", None), 0)
		self.assertEqual(sessions._state(name), "open")
		self.assertEqual(sessions.signed_out_there("sid-1", None), 1)
		self.assertEqual(sessions._state(name), "ended")

	def test_a_sign_out_that_overtakes_the_sign_in(self):
		sessions.signed_out_there("sid-1", None)
		with patch("frappe.sessions.delete_session") as gone:
			self.assertStops("signed_out_meanwhile", self.open)
		gone.assert_called_once()

	def test_turning_it_off_or_disconnecting_ends_them(self):
		link = self.connected()
		name = self.open()
		frappe.delete_doc(LINK, link.name, ignore_permissions=True)
		self.assertEqual(sessions._state(name), "ended")
		name = self.open()
		self.assertEqual(sessions._state(name), "open")
		frappe.db.set_single_value(SETTINGS, "enabled", 0)
		self.assertEqual(sessions._state(name), "ended")


class TestPages(SignInCase):
	def answer(self, method, page, form=None, query=None, cookie=None):
		path = f"{BASE}/{page}".strip("/")
		self.request(method, f"/{path}", form=form, query=query, cookie=cookie)
		renderer = pages.SignInPage(path)
		self.assertTrue(renderer.can_render())
		return renderer.render()

	def test_while_it_is_off_nothing_is_there(self):
		context = {"path": "login", "provider_logins": []}
		self.request("GET", "/login")
		self.assertTrue(pages.login_button(context))
		frappe.db.set_single_value(SETTINGS, "enabled", 0)
		self.assertIsNone(pages.login_button(context))
		for page in ("", "/start", "/callback", "/backchannel-logout"):
			self.assertFalse(pages.SignInPage(BASE + page).can_render())

	def test_the_button_keeps_where_the_person_was_going(self):
		context = {"path": "login", "provider_logins": [{"name": "other"}]}
		self.request("GET", "/login", query={"redirect-to": "/desk/item"})
		buttons = pages.login_button(context)["provider_logins"]
		self.assertEqual([button["name"] for button in buttons], ["other", "accesslobby"])
		self.assertEqual(buttons[1]["auth_url"], f"/{BASE}/start?redirect-to=%2Fdesk%2Fitem")
		self.assertIsNone(pages.login_button({"path": "about"}))

	WANTED = "/desk/pim-home/product/A-1/step-3?shop=one&place=two"
	KEPT = "%2Fdesk%2Fpim-home%2Fproduct%2FA-1%2Fstep-3%3Fshop%3Done%26place%3Dtwo"

	def failed(self, purpose="sign_in", **query):
		"""The page a person reads after leaving for the wanted page and coming back like this."""
		cookie, state = self.go(purpose, redirect_to=self.WANTED)
		answer = {"state": state, "code": "a-code", **query}
		return self.answer("GET", "callback", query=answer, cookie=cookie).get_data(as_text=True)

	def test_try_again_leads_to_the_wanted_page(self):
		self.connected()
		self.as_user("Guest")
		again = f'href="/{BASE}/start?redirect-to={self.KEPT}"'
		password = f'href="/login?redirect-to={self.KEPT}"'
		for change, query in (
			({"entry": (403, {"error": "application_entry_denied"})}, {}),
			({"down": True}, {}),
			({}, {"error": "access_denied"}),
			({}, {"error": "server_error"}),
			({}, {"code": ""}),
		):
			with self.subTest(change=change, query=query):
				before = vars(self.there).copy()
				client.metadata()
				with patch.object(flow, "finish", side_effect=self.finish_with(change)):
					page = self.failed(**query)
				vars(self.there).update({name: before[name] for name in change})
				self.assertIn(again, page)
				self.assertIn(password, page)

	def finish_with(self, change):
		finish = flow.finish

		def finishing(*args):
			vars(self.there).update(change)
			return finish(*args)

		return finishing

	def test_a_page_that_was_not_asked_for_is_not_made_up(self):
		self.as_user("Guest")
		page = self.answer("GET", "callback", query={"state": "made-up", "code": "x"})
		self.assertIn(f'href="/{BASE}/start"', page.get_data(as_text=True))

	def test_an_outage_at_the_start_keeps_the_page_too(self):
		self.as_user("Guest")
		self.there.down = True
		page = self.answer("GET", "start", query={"redirect-to": self.WANTED}).get_data(as_text=True)
		self.assertIn(f'href="/{BASE}/start?redirect-to={self.KEPT}"', page)

	def test_who_is_not_connected_yet_connects_and_goes_on(self):
		self.as_user("Guest")
		page = self.failed()
		home = flow.home_path(self.WANTED)
		self.assertIn(f'href="{flow.with_wanted("/login", home)}"', page)
		self.assertNotIn("Try again", page)
		self.as_user(self.staff)
		page = self.answer("GET", "", query={"redirect-to": self.WANTED}).get_data(as_text=True)
		self.assertIn(f'name="redirect-to" value="{frappe.utils.escape_html(self.WANTED)}"', page)
		self.assertIn(f'href="{frappe.utils.escape_html(self.WANTED)}"', page)

	def test_who_was_not_let_in_can_ask(self):
		self.connected()
		self.as_user("Guest")
		self.there.entry = (403, {"error": "application_entry_denied"})
		self.assertNotIn("Ask to be let in", self.failed())
		frappe.db.set_single_value(SETTINGS, "ask_url", "https://staff.example.com/apps/enter/erp-test")
		page = self.failed()
		self.assertIn('href="https://staff.example.com/apps/enter/erp-test"', page)
		self.assertIn("Try again", page)
		self.there.entry = (403, {"error": "identity_suspended"})
		self.assertNotIn("Ask to be let in", self.failed())

	def test_without_a_wanted_page_a_person_lands_where_their_password_leads(self):
		for home, page in (
			("/desk/pim-home", "/desk/pim-home"),
			("helpdesk", "/helpdesk"),
			(None, "/desk"),
			("//other.example.com", "/other.example.com"),
		):
			with self.subTest(home=home), patch.object(flow, "finish", return_value=("sign_in", None)):
				frappe.local.response["home_page"] = home
				self.assertEqual(self.answer("GET", "callback").headers["Location"], page)
		frappe.local.response.pop("home_page")

	def test_a_visitors_address_keeps_its_query_on_the_way_to_the_sign_in_page(self):
		self.as_user("Guest")
		self.request("GET", "/desk/item/Two Words", query={"x": "1", "y": "2"})
		with self.assertRaises(HTTPException) as sent:
			pages.keep_the_whole_address()
		self.assertEqual(
			sent.exception.response.headers["Location"],
			"/login?redirect-to=%2Fdesk%2Fitem%2FTwo%2520Words%3Fx%3D1%26y%3D2",
		)

		def goes_on(method="GET", path="/desk/item", query=(("x", "1"),)):
			self.request(method, path, query=dict(query or {}))
			pages.keep_the_whole_address()

		goes_on(query=None)
		goes_on(method="POST")
		goes_on(path="/deskless")
		goes_on(path="/api/method/ping")
		self.as_user(self.staff)
		goes_on()
		self.as_user("Guest")
		frappe.db.set_single_value(SETTINGS, "enabled", 0)
		goes_on()

	def test_changes_are_made_by_post_only(self):
		for page in ("connect", "disconnect", "sign-out", "backchannel-logout"):
			self.assertEqual(self.answer("GET", page).status_code, 405)
		self.assertEqual(self.answer("POST", "start").status_code, 405)
		self.assertEqual(self.answer("GET", "elsewhere").status_code, 404)

	def test_a_visitor_can_neither_connect_nor_disconnect(self):
		self.as_user("Guest")
		for page in ("connect", "disconnect"):
			self.assertEqual(self.answer("POST", page).status_code, 401)

	def test_a_forged_logout_message_changes_nothing(self):
		with patch.object(sessions, "signed_out_there") as ended:
			answer = self.answer("POST", "backchannel-logout", form={"logout_token": "a.b.c"})
		self.assertEqual(answer.status_code, 400)
		ended.assert_not_called()

	def test_too_many_starts_are_stopped(self):
		self.as_user("Guest")
		with patch.object(pages, "STARTS_PER_MINUTE", 0):
			self.assertEqual(self.answer("GET", "start").status_code, 429)

	def test_an_outage_is_said_and_no_answer_is_kept(self):
		self.as_user("Guest")
		self.there.down = True
		answer = self.answer("GET", "start")
		self.assertEqual(answer.status_code, 503)
		self.assertEqual(answer.headers["Cache-Control"], "no-store")
		self.assertIn("sign in with your password", answer.get_data(as_text=True))


class TestOnlyAccessLobby(SignInCase):
	"""Staff Sign In Only with AccessLobby: passwords closed for staff, and the joining link."""

	SETTINGS_CODE = "cetech_commerce_bridge.commerce_bridge.doctype.accesslobby_settings.accesslobby_settings"

	def close(self, *named):
		conf = frappe.get_doc(SETTINGS)
		conf.only_accesslobby = 1
		conf.set("password_users", [{"user": user} for user in named])
		conf.save()

	def close_as_connected(self, *named):
		self.manager = make_user("sign-in-manager@example.com", "System Manager").name
		self.connected(user=self.manager, person="22222222-2222-4333-8444-555555555555", subject="subject-9")
		frappe.set_user(self.manager)
		self.close(*named)
		self.as_user("Guest")

	def comes_in(self, user):
		try:
			only.on_login(MagicMock(user=user))
		except frappe.AuthenticationError:
			return False
		return True

	def page(self, method, page="", login=False, **request):
		path = "login" if login else f"{BASE}/{page}".strip("/")
		self.request(method, f"/{path}", **request)
		renderer = pages.SignInPage(path)
		return renderer.render().get_data(as_text=True) if renderer.can_render() else None

	def test_a_password_no_longer_opens_staff(self):
		named = make_user("sign-in-named@example.com", "PIM Manager").name
		customer = make_user("sign-in-customer@example.com", "PIM Manager").name
		frappe.db.set_value("User", customer, "user_type", "Website User")
		self.assertTrue(self.comes_in(self.staff))
		self.close_as_connected(named)
		self.assertFalse(self.comes_in(self.staff))
		for user in ("Administrator", "Guest", named, customer):
			self.assertTrue(self.comes_in(user), user)
		# Without AccessLobby sign-in there is nothing else to come in with.
		frappe.db.set_single_value(SETTINGS, "enabled", 0)
		self.assertTrue(self.comes_in(self.staff))

	def test_impersonating_stays_with_whoever_may(self):
		self.close_as_connected()
		self.as_user("Administrator")
		self.assertTrue(self.comes_in(self.staff))
		self.as_user(make_user("sign-in-other@example.com", "PIM Manager").name)
		self.assertFalse(self.comes_in(self.staff))
		# Somebody who changes their own password does not get a session that nobody watches.
		self.as_user(self.staff)
		self.assertFalse(self.comes_in(self.staff))

	def test_accesslobby_itself_is_let_through(self):
		self.connected()
		self.close_as_connected()
		self.addCleanup(frappe.flags.pop, "opened_with_accesslobby", None)
		frappe.local.login_manager = MagicMock()
		frappe.local.login_manager.login_as.side_effect = lambda user, **_: only.on_login(
			MagicMock(user=user)
		)
		frappe.local.session_obj = MagicMock()
		cookie, state = self.go()
		self.come_back(cookie, state)
		frappe.local.login_manager.login_as.assert_called_once()
		self.assertFalse(self.comes_in(make_user("sign-in-other@example.com", "PIM Manager").name))

	def test_it_is_ticked_only_by_who_came_in_that_way_and_while_it_works(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Connect your own"):
			self.close()
		self.connected()
		self.assertTrue(frappe.db.exists(LINK, {"user": self.staff}))
		self.connected(user="Administrator", person="33333333-2222-4333-8444-555555555555")
		self.there.down = True
		with self.assertRaisesRegex(frappe.ValidationError, "does not answer"):
			self.close()
		self.there.down = False
		conf = frappe.get_doc(SETTINGS)
		conf.update({"only_accesslobby": 1, "client_id": "another"})
		with self.assertRaisesRegex(frappe.ValidationError, "take that tick away"):
			conf.save()
		self.close()
		self.assertTrue(only.is_only())
		# Both go together, and the way back needs AccessLobby for nothing.
		self.there.down = True
		conf = frappe.get_doc(SETTINGS)
		conf.enabled = 0
		conf.save()
		self.assertFalse(frappe.db.get_single_value(SETTINGS, "only_accesslobby"))

	def test_the_sign_in_page_says_it(self):
		self.assertIsNone(self.page("GET", login=True))
		self.close_as_connected()
		page = self.page("GET", login=True, query={"redirect-to": "/desk/item?x=1&y=2"})
		wanted = "%2Fdesk%2Fitem%3Fx%3D1%26y%3D2"
		self.assertIn("Staff sign in with AccessLobby here", page)
		self.assertIn(f'href="/{BASE}/start?redirect-to={wanted}"', page)
		self.assertIn(f'href="/login?redirect-to={wanted}&amp;password=1"', page)
		self.assertIsNone(self.page("GET", login=True, query={"password": "1"}))
		self.assertIsNone(self.page("POST", login=True))
		self.as_user(self.staff)
		self.assertIsNone(self.page("GET", login=True))

	def test_no_page_sends_staff_to_a_password_that_does_not_work(self):
		self.close_as_connected()
		cookie, state = self.go()
		page = self.page("GET", "callback", query={"state": state, "code": "a-code"}, cookie=cookie)
		self.assertIn("Ask a System Manager here for a joining link", page)
		cookie, state = self.go()
		self.there.down = True
		page = self.page("GET", "callback", query={"state": state, "code": "a-code"}, cookie=cookie)
		self.assertIn("the Administrator can still sign in", page)
		self.assertNotIn("your password", page)

	def test_nobody_cuts_off_their_only_way_in(self):
		self.connected()
		self.close_as_connected()
		self.as_user(self.staff)
		self.assertNotIn("Disconnect", self.page("GET"))
		self.assertIn("only_way_in", self.page("POST", "disconnect"))
		self.assertTrue(frappe.db.exists(LINK, {"user": self.staff}))

	def join(self, code):
		self.request("GET", f"/{BASE}/join")
		asked = parse_qs(urlsplit(flow.begin("join", code=code)).query)
		self.there.nonce, self.there.challenge = asked["nonce"][0], asked["code_challenge"][0]
		self.assertEqual((asked["prompt"], asked["max_age"]), (["login"], ["0"]))
		cookie = frappe.local.cookie_manager.set_cookie.call_args.args[1]
		return cookie, asked["state"][0]

	def link(self, user=None):
		return parse_qs(urlsplit(only.make_joining_link(user or self.staff)).query)["code"][0]

	def test_a_joining_link_ties_one_login_to_whoever_opens_it_and_works_once(self):
		code = self.link()
		self.as_user("Guest")
		page = self.page("GET", "join", query={"code": code})
		self.assertIn(frappe.utils.escape_html(frappe.utils.get_fullname(self.staff)), page)
		self.assertIn(f'name="code" value="{code}"', page)
		cookie, state = self.join(code)
		with patch.object(sessions, "open_session") as opened:
			self.assertEqual(self.come_back(cookie, state), ("join", None))
		self.assertEqual(opened.call_args.args[0], self.staff)
		self.assertEqual(frappe.db.get_value(LINK, {"user": self.staff}, "person_id"), PERSON)
		self.assertStops("joining_link_unknown", flow.begin, "join", code=code)
		self.assertIn("no longer works", self.page("GET", "join", query={"code": code}).lower())

	def test_a_joining_link_waits_while_the_person_is_not_let_in_yet(self):
		code = self.link()
		self.as_user("Guest")
		self.there.entry = (403, {"error": "application_entry_denied"})
		cookie, state = self.join(code)
		page = self.page("GET", "callback", query={"state": state, "code": "a-code"}, cookie=cookie)
		self.assertIn(f'href="/{BASE}/join?code={code}"', page)
		self.assertFalse(frappe.db.exists(LINK, {"user": self.staff}))
		self.assertEqual(only.user_of(code), self.staff)

	def test_a_joining_link_opens_no_other_login(self):
		other = make_user("sign-in-other@example.com", "PIM Manager").name
		self.connected(user=other)
		cookie, state = self.join(self.link())
		self.assertStops("person_already_connected", self.come_back, cookie, state)
		self.assertStops("user_already_connected", self.link, other)
		for user in ("Administrator", "Guest"):
			self.assertStops("user_not_allowed", self.link, user)
		first, second = self.link(), self.link()
		self.assertStops("joining_link_unknown", only.user_of, first)
		self.assertEqual(only.user_of(second), self.staff)
		for wrong in (None, "", "made-up", ["x"]):
			self.assertStops("joining_link_unknown", only.user_of, wrong)
		# Switched off between the making and the opening.
		frappe.db.set_value("User", self.staff, "enabled", 0)
		self.there.person = "99999999-2222-4333-8444-555555555555"
		cookie, state = self.join(second)
		self.assertStops("user_not_allowed", self.come_back, cookie, state)

	def test_joining_links_are_made_by_system_managers(self):
		make = frappe.get_attr(f"{self.SETTINGS_CODE}.make_joining_link")
		waiting = frappe.get_attr(f"{self.SETTINGS_CODE}.staff_not_connected")
		self.assertIn(self.staff, [row.name for row in waiting()])
		self.assertIn(f"/{BASE}/join?code=", make(self.staff)["link"])
		self.connected()
		self.assertNotIn(self.staff, [row.name for row in waiting()])
		for user in (self.staff, "Administrator"):
			with self.assertRaises(frappe.ValidationError):
				make(user)
		frappe.set_user(self.staff)
		for call in (waiting, lambda: make(self.staff)):
			with self.assertRaises(frappe.PermissionError):
				call()


class TestTheSettings(SignInCase):
	def test_addresses_are_https(self):
		conf = frappe.get_doc(SETTINGS)
		wrongs = ("http://api.example.com", "https://a:b@api.example.com", "https://api.example.com?x=1")
		for field in ("api_url", "ask_url"):
			for wrong in (*wrongs, "javascript:alert(1)"):
				conf.set(field, wrong)
				with self.subTest(field=field, wrong=wrong), self.assertRaises(frappe.ValidationError):
					conf.save()
			conf.reload()

	def test_it_is_not_turned_on_half_filled(self):
		conf = frappe.get_doc(SETTINGS)
		conf.client_id = ""
		with self.assertRaises(frappe.ValidationError):
			conf.save()

	def test_the_connection_test_is_for_system_managers(self):
		from cetech_commerce_bridge.commerce_bridge.doctype.accesslobby_settings import accesslobby_settings

		self.assertEqual([row["ok"] for row in accesslobby_settings.test_connection()], [True, True])
		self.there.down = True
		self.assertEqual([row["ok"] for row in accesslobby_settings.test_connection()], [False, False])
		frappe.set_user(self.staff)
		for call in (accesslobby_settings.test_connection, accesslobby_settings.addresses):
			with self.assertRaises(frappe.PermissionError):
				call()


class TestTheClient(PIMTestCase):
	def test_a_redirect_or_a_long_answer_is_no_answer(self):
		for status, body in ((302, b""), (500, b"{}"), (200, b"x" * (client.LONGEST_ANSWER + 1))):
			answer = MagicMock(status_code=status)
			answer.__enter__.return_value = answer
			answer.iter_content.return_value = [body]
			with self.subTest(status=status), patch.object(requests, "request", return_value=answer) as asked:
				with self.assertRaises(SignInError) as stopped:
					client._call("GET", "https://api.example.com/v1/me")
				self.assertEqual(stopped.exception.kind, "unavailable")
				self.assertIs(asked.call_args.kwargs["allow_redirects"], False)
