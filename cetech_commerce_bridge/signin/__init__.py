# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Staff sign in to ERPNext with AccessLobby (Frank, 24 Dec 2026). Off until a System Manager turns it on.

AccessLobby is the companies' own sign-in service. It says who a person is; what they may do here
stays with their ERPNext User and its roles. ERPNext's own Social Login Key cannot be used for it:
it sends no PKCE proof, which AccessLobby demands, and it recognises people by their email address,
which AccessLobby forbids.

What holds, always:

- Nobody gets an ERPNext user through AccessLobby. A member of staff signs in with their password
  once and connects their own AccessLobby account (**AccessLobby Link**). From then on it opens
  that one user.
- The link is AccessLobby's lasting person number, never an email address.
- The password sign-in stays, unless a System Manager ticks **Staff Sign In Only with AccessLobby**
  (``only.py``); then a one-time link from them stands in for that first password. The Administrator
  can only sign in with a password.
- A session opened this way ends when AccessLobby says it has ended (``sessions.py``).

``client.py`` is the only file that reaches AccessLobby. ``tokens.py`` checks what it signs,
``flow.py`` is the way in, ``sessions.py`` watches the sessions, ``pages.py`` answers the
addresses below ``/signin/accesslobby``. Those addresses are registered at AccessLobby and cannot
be changed there later: do not rename them.

The contract is AccessLobby's ``docs/integration-contract-v0.1.md``.
"""

SETTINGS = "AccessLobby Settings"
LINK = "AccessLobby Link"
SESSION = "AccessLobby Session"

BASE = "signin/accesslobby"

# Users that AccessLobby never opens, so that there is always a way in without it.
PASSWORD_ONLY = ("Administrator", "Guest")


class SignInError(Exception):
	"""A sign-in that stops. ``kind`` chooses what the person reads, ``reason`` is for the log.

	Kinds: ``refused`` (this person may not enter), ``ended`` (sign in again), ``limit`` (wait),
	``invalid`` (a used, old or changed answer), ``setup`` (our settings or the registration) and
	``unavailable`` (AccessLobby does not answer).
	"""

	def __init__(self, kind, reason):
		super().__init__(f"{kind}: {reason}")
		self.kind = kind
		self.reason = reason


def settings():
	import frappe

	return frappe.get_cached_doc(SETTINGS)


def is_on():
	"""Read straight from the table: the sign-in page asks this, and it must also open in the minutes
	of an update when this code is in place and its settings page is not there yet."""
	import frappe

	row = frappe.db.sql("SELECT value FROM `tabSingles` WHERE doctype = %s AND field = 'enabled'", SETTINGS)
	return bool(row and frappe.utils.cint(row[0][0]))


def address(page=""):
	"""One of the addresses registered at AccessLobby, always on the site's own ``host_name``."""
	from frappe.utils import get_url

	return get_url(f"/{BASE}/{page}" if page else f"/{BASE}", allow_header_override=False)
