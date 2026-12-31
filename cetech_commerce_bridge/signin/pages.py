# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The addresses below ``/signin/accesslobby`` and the button on the sign-in page.

===================== ====================================================================
``/``                 for a signed-in person: connect or disconnect, and sign out
``/start``            off to AccessLobby
``/callback``         back from AccessLobby (registered there)
``/connect``          POST: connect the signed-in user
``/join``             a joining link: says whose login it is; POST goes on to AccessLobby (``only.py``)
``/disconnect``       POST: take the connection away
``/sign-out``         POST: sign out here and at AccessLobby
``/signed-out``       where AccessLobby sends the browser after that (registered there)
``/backchannel-logout`` POST from AccessLobby itself: a session has ended (registered there)
===================== ====================================================================

While AccessLobby sign-in is off, all of them answer "not found". While staff may sign in only with
AccessLobby, ``/login`` is ours too: it says so and leads on, and to the password for who needs it.
"""

import json
import time
from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.sessions import get_csrf_token
from frappe.utils import escape_html
from werkzeug.exceptions import HTTPException
from werkzeug.wrappers import Response

from cetech_commerce_bridge.signin import (
	BASE,
	LINK,
	SignInError,
	address,
	client,
	flow,
	is_on,
	only,
	sessions,
	settings,
	tokens,
)

STARTS_PER_MINUTE = 60

STATUS = {"refused": 403, "ended": 401, "limit": 429, "invalid": 400, "setup": 500, "unavailable": 503}

# Where the same account may well get in at the next try. Elsewhere only the password helps.
AGAIN = ("ended", "invalid", "limit", "unavailable", "setup")
AGAIN_THOUGH_REFUSED = ("application_entry_denied", "email_not_verified")


def _texts():
	"""What a person reads: by the exact reason where they can do something about it, else by kind."""
	texts = {
		"joining_link_unknown": (
			_("This Link No Longer Works"),
			_("It works once, for one day. Ask a System Manager here for a new one."),
		),
		"not_connected": (
			_("Connect Your Account First"),
			_(
				"Your AccessLobby account is not connected to a user here yet. Sign in with your password once, and connect it on the page that opens. No new user is made."
			),
		),
		"application_entry_denied": (
			_("You Have Not Been Given Access Yet"),
			_("Ask to be let in. Once somebody has said yes, try again: you come to the page you wanted.")
			if settings().get("ask_url")
			else _("Ask the person who looks after AccessLobby to let you into this application."),
		),
		"user_not_allowed": (
			_("This User Signs In with a Password"),
			_("The user here is switched off, is not a member of staff, or is the Administrator."),
		),
		"user_already_connected": (
			_("Already Connected"),
			_("Your user is already connected to an AccessLobby account. Disconnect that one first."),
		),
		"only_way_in": (
			_("AccessLobby Is Your Only Way In"),
			_("Staff sign in only with AccessLobby here, so this connection stays. Ask a System Manager."),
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
			_("The answer was old or had been used already. Start again."),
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
	if only.is_only():
		texts |= {
			"not_connected": (
				_("Your Account Is Not Joined to a Login Yet"),
				_(
					"AccessLobby knows you, but no login here is joined to your account. Ask a System Manager here for a joining link."
				),
			),
			"setup": (
				_("AccessLobby Sign-In Needs Attention"),
				_("Something in its settings is not right. Tell a System Manager."),
			),
			"unavailable": (
				_("AccessLobby Does Not Answer"),
				_(
					"Try again in a minute. If it goes on, tell a System Manager: the Administrator can still sign in."
				),
			),
		}
	return texts


class SignInPage:
	"""Frappe's page renderer (hook ``page_renderer``)."""

	def __init__(self, path=None, http_status_code=None):
		self.path = (path or "").strip("/ ")

	def can_render(self):
		if self.path == "login":
			return _is_our_sign_in_page()
		return (self.path == BASE or self.path.startswith(BASE + "/")) and is_on()

	def render(self):
		if self.path == "login":
			return _sign_in_page()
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
		if page == "join" and frappe.request.method in ("GET", "POST"):
			method, answer = frappe.request.method, _join_page if frappe.request.method == "GET" else _join
		if not answer:
			return _plain(404, {"error": "not_found"})
		if frappe.request.method != method:
			return _plain(405, {"error": "method_not_allowed"})
		reference = frappe.generate_hash(length=12)
		try:
			response = answer(reference)
		except SignInError as trouble:
			response = _trouble(trouble, reference, _wanted(page))
		except frappe.AuthenticationError:
			# Frappe's own rules for this user: allowed hours, allowed addresses.
			response = _trouble(SignInError("refused", "user_rules"), reference, _wanted(page))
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
				"auth_url": flow.with_wanted(f"/{BASE}/start", wanted),
				"icon": None,
			},
		],
	}


def keep_the_whole_address():
	"""Hook ``before_request``: a visitor who opens a page of the desk is sent to the sign-in page.

	Frappe does that by itself, but hands on the path alone: what stands behind the question mark is
	lost, and with it the filter of a list or the shop on a product's page. Only for such an address,
	and only while AccessLobby sign-in is on.
	"""
	request = frappe.request
	if request.method != "GET" or not request.path.startswith("/desk") or not request.query_string:
		return
	if (request.path == "/desk" or request.path.startswith("/desk/")) and frappe.session.user == "Guest":
		wanted = flow.safe_path(_this_address()) if is_on() else None
		if wanted:
			raise HTTPException(response=_go(flow.with_wanted("/login", wanted)))


def _this_address():
	"""The page that is being asked for, with its query, as it stood in the address line."""
	query = frappe.request.query_string.decode("latin-1")
	return quote(frappe.request.path) + (f"?{query}" if query else "")


def _wanted(page):
	"""Where the person was going when something went wrong on ``page``."""
	if page == "callback":
		return flow.wanted_page(frappe.request.args.get("state"))
	if page == "join":
		code = frappe.form_dict.get("code")
		return flow.safe_path(flow.join_path(code)) if isinstance(code, str) else None
	asked = flow.safe_path(frappe.form_dict.get("redirect-to"))
	return flow.home_path(asked) if page == "connect" else asked


def _start(_reference):
	_not_too_many()
	return _go(flow.begin("sign_in", frappe.form_dict.get("redirect-to")))


def _callback(reference):
	_purpose, redirect_to = flow.finish(frappe.request.args, reference)
	return _go(redirect_to or _first_page())


def _first_page():
	"""Where Frappe sends this person after their password: the PIM, for one, for its own staff."""
	home = frappe.local.response.get("home_page") or "/desk"
	return flow.safe_path("/" + home.lstrip("/")) or "/desk"


def _connect(_reference):
	_signed_in()
	_not_too_many()
	return _go(flow.begin("connect", frappe.form_dict.get("redirect-to")))


def _join_page(_reference):
	"""Opening the link spends nothing: a program that looks at addresses in messages opens it too."""
	code = frappe.form_dict.get("code")
	name = frappe.utils.get_fullname(only.user_of(code))
	text = _(
		"This link joins the login of {0} to your AccessLobby account. Is that you? Then go on and sign in at AccessLobby. From then on it opens this login."
	).format(name)
	return _page(
		_("Join Your AccessLobby Account"),
		f"<p>{escape_html(text)}</p>",
		_button("join", _("Go on to AccessLobby"), main=True, keep={"code": code}),
	)


def _join(_reference):
	_not_too_many()
	return _go(flow.begin("join", code=frappe.form_dict.get("code")))


def _is_our_sign_in_page():
	return (
		frappe.request.method == "GET"
		and "password" not in frappe.request.args
		and frappe.session.user == "Guest"
		and only.is_only()
	)


def _sign_in_page():
	wanted = flow.safe_path(frappe.request.args.get("redirect-to"))
	response = _page(
		_("Sign In"),
		"<p>{0}</p>".format(escape_html(_("Staff sign in with AccessLobby here."))),
		_links(
			[
				(_("Sign in with AccessLobby"), flow.with_wanted(f"/{BASE}/start", wanted)),
				_with_password(wanted),
			]
		)
		+ "<p class='text-muted small'>{0}</p>".format(
			escape_html(
				_(
					"A password works only for customers, the Administrator and the few logins a System Manager has named. Is it your first time with AccessLobby here? Ask a System Manager for a joining link."
				)
			)
		),
	)
	response.headers["Cache-Control"] = "no-store"
	return response


def _with_password(wanted):
	"""The way to Frappe's own sign-in page, where the password is typed."""
	if not only.is_only():
		return _("Sign in with your password"), flow.with_wanted("/login", wanted)
	address = flow.with_wanted("/login", wanted)
	return _("Use a password instead"), f"{address}{'&' if wanted else '?'}password=1"


def _disconnect(_reference):
	_signed_in()
	if only.password_closed_for(frappe.session.user):
		raise SignInError("refused", "only_way_in")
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
		_link(_("Sign In"), "/login", main=True),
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
			_link(_("Sign In"), "/login", main=True),
		)
	wanted = flow.safe_path(frappe.form_dict.get("redirect-to"))
	link = frappe.db.get_value(LINK, {"user": frappe.session.user}, ["connected_on"], as_dict=True)
	if link:
		text = _("Your AccessLobby account is connected. You can sign in with it or with your password.")
		buttons = _button("disconnect", _("Disconnect"))
		if only.password_closed_for(frappe.session.user):
			text, buttons = _("Your AccessLobby account is connected. You sign in with it here."), ""
	else:
		text = _(
			"Connect your AccessLobby account to sign in with it from now on. AccessLobby will ask for its password. Your password here goes on working."
		)
		buttons = _button(
			"connect", _("Connect my AccessLobby account"), main=True, keep={"redirect-to": wanted}
		)
	who = _("You are signed in as {0}.").format(frappe.utils.get_fullname(frappe.session.user))
	return _page(
		_("AccessLobby"),
		f"<p>{escape_html(who)}</p><p>{escape_html(text)}</p>{buttons}"
		+ _button("sign-out", _("Sign out here and of AccessLobby")),
		_link(_("Back to work"), wanted or "/desk", main=True),
	)


def _button(page, label, main=False, keep=None):
	look = "btn-primary" if main else "btn-default"
	kept = "".join(
		f'<input type="hidden" name="{name}" value="{escape_html(value)}">'
		for name, value in (keep or {}).items()
		if value
	)
	return (
		f'<form method="post" action="/{BASE}/{page}" style="margin-bottom: 12px">'
		f'<input type="hidden" name="csrf_token" value="{escape_html(get_csrf_token() if frappe.session.user != "Guest" else "")}">{kept}'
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


def _link(label, address, beside=False, main=False):
	"""A button that leads somewhere. ``beside``: in another tab, so that this page stays."""
	look = "btn-primary" if main else "btn-default"
	tab = ' target="_blank" rel="noopener"' if beside else ""
	return (
		f'<a href="{escape_html(address)}" class="btn {look} btn-sm btn-block" '
		f'style="margin-bottom: 12px"{tab}>{escape_html(label)}</a>'
	)


def _trouble(trouble, reference, wanted=None):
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
	html = f"<p>{escape_html(text)}</p><p class='text-muted small'>{escape_html(mark)}</p>"
	return _page(title, html, _ways_on(trouble, wanted), STATUS[trouble.kind])


def _ways_on(trouble, wanted):
	"""The buttons below a refusal, the main one first. Each leads on to the wanted page."""
	ask = settings().get("ask_url") if trouble.reason == "application_entry_denied" else None
	ways = [(_("Ask to be let in"), ask, True)] if ask else []
	signed_in = frappe.session.user != "Guest"
	if trouble.reason == "joining_link_unknown":
		return _links([(_("Back"), f"/{BASE}") if signed_in else (_("Sign In"), "/login")])
	if signed_in:
		ways.append((_("Back"), wanted or f"/{BASE}"))
		return _links(ways)
	if wanted and wanted.startswith(f"/{BASE}/join"):
		return _links([*ways, (_("Try again"), wanted)])
	password = _with_password(wanted)
	again = (_("Try again"), flow.with_wanted(f"/{BASE}/start", wanted))
	if only.is_only():
		return _links([*ways, again, password])
	to_connect = bool(wanted) and wanted.startswith(f"/{BASE}")
	if trouble.reason == "not_connected" and not to_connect:
		# After the password, someone who is not connected yet lands on the page that connects them.
		password, to_connect = _with_password(flow.home_path(wanted)), True
	if to_connect or not (trouble.kind in AGAIN or trouble.reason in AGAIN_THOUGH_REFUSED):
		ways.append(password)
	elif trouble.kind == "setup":
		ways += [password, again]
	else:
		ways += [again, password]
	return _links(ways)


def _links(ways):
	return "".join(_link(*way, main=not place) for place, way in enumerate(ways))


def wait_page(title, text):
	"""Instead of any page, while a session cannot be confirmed (``sessions.check``)."""
	here = flow.safe_path(_this_address()) if frappe.request.method == "GET" else None
	response = _page(
		title,
		f"<p>{escape_html(text)}</p>",
		_links([(_("Try again"), here or "/desk"), (_("Sign out"), f"/{BASE}")]),
		503,
	)
	response.headers["Cache-Control"] = "no-store"
	response.headers["Retry-After"] = "30"
	return response


def _page(title, html, buttons, status=200):
	from frappe.website.serve import get_response

	# Frappe's own button puts its address on the page as it is; one of ours may come from an
	# address that somebody typed.
	frappe.respond_as_web_page(title, html + buttons, primary_action="", context={"no_cache": 1})
	return get_response("message", status)


def _go(where):
	response = Response("", status=303)
	response.headers["Location"] = where
	return response


def _plain(status, answer):
	return Response(json.dumps(answer), status=status, mimetype="application/json")
