# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The addresses below ``/signin/accesslobby`` and the button on the sign-in page.

===================== ====================================================================
``/``                 for a signed-in person: connect or disconnect, and sign out
``/start``            off to AccessLobby
``/callback``         back from AccessLobby (registered there)
``/connect``          POST: connect the signed-in user
``/disconnect``       POST: take the connection away
``/sign-out``         POST: sign out here and at AccessLobby
``/signed-out``       where AccessLobby sends the browser after that (registered there)
``/backchannel-logout`` POST from AccessLobby itself: a session has ended (registered there)
===================== ====================================================================

While AccessLobby sign-in is off, all of them answer "not found".
"""

import json
import time
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.sessions import get_csrf_token
from frappe.utils import escape_html
from werkzeug.wrappers import Response

from cetech_commerce_bridge.signin import (
	BASE,
	LINK,
	SignInError,
	address,
	client,
	flow,
	is_on,
	sessions,
	settings,
	tokens,
)

STARTS_PER_MINUTE = 60

STATUS = {"refused": 403, "ended": 401, "limit": 429, "invalid": 400, "setup": 500, "unavailable": 503}


def _texts():
	"""What a person reads: by the exact reason where they can do something about it, else by kind."""
	return {
		"not_connected": (
			_("Connect Your Account First"),
			_(
				"Your AccessLobby account is not connected to a user here yet. Sign in with your password once, and connect it on the page that opens. No new user is made."
			),
		),
		"application_entry_denied": (
			_("You Have Not Been Given Access Yet"),
			_("Ask the person who looks after AccessLobby to let you into this application."),
		),
		"user_not_allowed": (
			_("This User Signs In with a Password"),
			_("The user here is switched off, is not a member of staff, or is the Administrator."),
		),
		"user_already_connected": (
			_("Already Connected"),
			_("Your user is already connected to an AccessLobby account. Disconnect that one first."),
		),
		"person_already_connected": (
			_("That Account Belongs to Another User"),
			_("This AccessLobby account is already connected to another user here. Ask a System Manager."),
		),
		"email_not_verified": (
			_("Confirm Your Email First"),
			_("AccessLobby has not confirmed your email address yet. Open its message, then sign in again."),
		),
		"refused": (
			_("You Cannot Sign In This Way"),
			_("AccessLobby did not let you into this application."),
		),
		"ended": (_("Please Sign In Again"), _("The sign-in was stopped, or it took too long.")),
		"limit": (_("Too Many Sign-Ins"), _("Wait a few minutes, then try again.")),
		"invalid": (
			_("The Sign-In Could Not Be Finished"),
			_("The answer was old or had been used already. Start again from the sign-in page."),
		),
		"setup": (
			_("AccessLobby Sign-In Needs Attention"),
			_(
				"Something in its settings is not right. Sign in with your password and tell a System Manager."
			),
		),
		"unavailable": (
			_("AccessLobby Does Not Answer"),
			_("Try again in a minute, or sign in with your password."),
		),
	}


class SignInPage:
	"""Frappe's page renderer (hook ``page_renderer``)."""

	def __init__(self, path=None, http_status_code=None):
		self.path = (path or "").strip("/ ")

	def can_render(self):
		return (self.path == BASE or self.path.startswith(BASE + "/")) and is_on()

	def render(self):
		page = self.path[len(BASE) :].strip("/")
		method, answer = {
			"": ("GET", _home),
			"start": ("GET", _start),
			"callback": ("GET", _callback),
			"connect": ("POST", _connect),
			"disconnect": ("POST", _disconnect),
			"sign-out": ("POST", _sign_out),
			"signed-out": ("GET", _signed_out),
			"backchannel-logout": ("POST", _backchannel_logout),
		}.get(page, (None, None))
		if not answer:
			return _plain(404, {"error": "not_found"})
		if frappe.request.method != method:
			return _plain(405, {"error": "method_not_allowed"})
		reference = frappe.generate_hash(length=12)
		try:
			response = answer(reference)
		except SignInError as trouble:
			response = _trouble(trouble, reference)
		except frappe.AuthenticationError:
			# Frappe's own rules for this user: allowed hours, allowed addresses.
			response = _trouble(SignInError("refused", "user_rules"), reference)
		response.headers["Cache-Control"] = "no-store"
		response.headers["Referrer-Policy"] = "no-referrer"
		response.headers["X-Robots-Tag"] = "noindex, nofollow"
		return response


def login_button(context):
	"""Hook ``update_website_context``: one more button on Frappe's own sign-in page."""
	if context.get("path") != "login" or "provider_logins" not in context or not is_on():
		return None
	wanted = flow.safe_path(frappe.request.args.get("redirect-to")) if frappe.request else None
	return {
		"social_login": True,
		"provider_logins": [
			*context["provider_logins"],
			{
				"name": "accesslobby",
				"provider_name": "AccessLobby",
				"auth_url": f"/{BASE}/start" + (f"?{urlencode({'redirect-to': wanted})}" if wanted else ""),
				"icon": None,
			},
		],
	}


def _start(_reference):
	_not_too_many()
	return _go(flow.begin("sign_in", frappe.form_dict.get("redirect-to")))


def _callback(reference):
	purpose, redirect_to = flow.finish(frappe.request.args, reference)
	if purpose == "connect":
		return _go(f"/{BASE}")
	return _go(redirect_to or "/desk")


def _connect(_reference):
	_signed_in()
	_not_too_many()
	return _go(flow.begin("connect"))


def _disconnect(_reference):
	_signed_in()
	opened_with_it = sessions.KEY in frappe.session.data
	flow.disconnect()
	if opened_with_it:
		frappe.local.login_manager.logout()
	frappe.db.commit()
	return _go("/login" if opened_with_it else f"/{BASE}")


def _sign_out(_reference):
	"""Here first, whatever AccessLobby answers; then AccessLobby's own sign-out page."""
	there = f"/{BASE}/signed-out"
	try:
		there = "{0}?{1}".format(
			client.metadata()["end_session_endpoint"],
			urlencode({"client_id": settings().client_id, "post_logout_redirect_uri": address("signed-out")}),
		)
	except SignInError:
		pass
	if frappe.session.user != "Guest":
		sessions.end_everywhere()
		frappe.local.login_manager.logout()
		frappe.db.commit()
	return _go(there)


def _signed_out(_reference):
	return _page(
		_("You Are Signed Out"),
		escape_html(
			_(
				"This browser is signed out here. If AccessLobby asked you to confirm and you did, it is signed out there too."
			)
		),
		_("Sign In"),
		"/login",
	)


def _backchannel_logout(_reference):
	try:
		sid, subject = tokens.read_logout_token(frappe.form_dict.get("logout_token"))
	except SignInError as trouble:
		status = 503 if trouble.kind == "unavailable" else 400
		return _plain(status, {"error": "invalid_request"})
	sessions.signed_out_there(sid, subject)
	frappe.db.commit()
	return _plain(200, {})


def _home(_reference):
	"""The one page a member of staff sees: is my account connected, and how do I sign out."""
	if frappe.session.user == "Guest":
		return _page(
			_("AccessLobby"),
			"<p>{0}</p>{1}".format(
				escape_html(
					_(
						"Sign in, or sign out of AccessLobby on this browser, for example before someone else uses it."
					)
				),
				_button("sign-out", _("Sign out of AccessLobby")),
			),
			_("Sign In"),
			"/login",
		)
	link = frappe.db.get_value(LINK, {"user": frappe.session.user}, ["connected_on"], as_dict=True)
	if link:
		text = _("Your AccessLobby account is connected. You can sign in with it or with your password.")
		buttons = _button("disconnect", _("Disconnect"))
	else:
		text = _(
			"Connect your AccessLobby account to sign in with it from now on. AccessLobby will ask for its password. Your password here goes on working."
		)
		buttons = _button("connect", _("Connect my AccessLobby account"), main=True)
	who = _("You are signed in as {0}.").format(frappe.utils.get_fullname(frappe.session.user))
	return _page(
		_("AccessLobby"),
		f"<p>{escape_html(who)}</p><p>{escape_html(text)}</p>{buttons}"
		+ _button("sign-out", _("Sign out here and of AccessLobby")),
		_("Back to work"),
		"/desk",
	)


def _button(page, label, main=False):
	look = "btn-primary" if main else "btn-default"
	return (
		f'<form method="post" action="/{BASE}/{page}" style="margin-bottom: 12px">'
		f'<input type="hidden" name="csrf_token" value="{escape_html(get_csrf_token() if frappe.session.user != "Guest" else "")}">'
		f'<button type="submit" class="btn {look} btn-sm btn-block">{escape_html(label)}</button></form>'
	)


def _signed_in():
	if frappe.session.user == "Guest":
		raise SignInError("ended", "not_signed_in")


def _not_too_many():
	key = f"accesslobby_starts:{frappe.local.request_ip}:{int(time.time() // 60)}"
	count = frappe.cache.incrby(key, 1)
	if count == 1:
		frappe.cache.expire(key, 120)
	if count > STARTS_PER_MINUTE:
		raise SignInError("limit", "too_many_starts")


def _trouble(trouble, reference):
	frappe.db.rollback()
	frappe.logger("accesslobby").info(f"{reference} {trouble.kind} {trouble.reason}")
	if trouble.kind in ("setup", "unavailable"):
		frappe.log_error(
			title=f"AccessLobby sign-in: {trouble.reason}",
			message=f"Reference {reference}. Kind: {trouble.kind}.",
		)
		frappe.db.commit()
	texts = _texts()
	title, text = texts.get(trouble.reason) or texts[trouble.kind]
	mark = _("Reference: {0}").format(f"{reference} ({trouble.reason})")
	signed_in = frappe.session.user != "Guest"
	# After the password, someone who is not connected yet lands on the page that connects them.
	sign_in = f"/login?redirect-to=/{BASE}" if trouble.reason == "not_connected" else "/login"
	return _page(
		title,
		f"<p>{escape_html(text)}</p><p class='text-muted small'>{escape_html(mark)}</p>",
		_("Back") if signed_in else _("Sign In"),
		f"/{BASE}" if signed_in else sign_in,
		STATUS[trouble.kind],
	)


def wait_page(title, text):
	"""Instead of any page, while a session cannot be confirmed (``sessions.check``)."""
	response = _page(title, f"<p>{escape_html(text)}</p>", _("Sign out"), f"/{BASE}", 503)
	response.headers["Cache-Control"] = "no-store"
	response.headers["Retry-After"] = "30"
	return response


def _page(title, html, label, action, status=200):
	from frappe.website.serve import get_response

	frappe.respond_as_web_page(
		title, html, primary_label=label, primary_action=action, context={"no_cache": 1}
	)
	return get_response("message", status)


def _go(where):
	response = Response("", status=303)
	response.headers["Location"] = where
	return response


def _plain(status, answer):
	return Response(json.dumps(answer), status=status, mimetype="application/json")
