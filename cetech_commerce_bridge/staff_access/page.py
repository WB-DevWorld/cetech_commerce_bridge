# Copyright (c) 2027, CETECH Ghana
# License: MIT. See license.txt

"""What the page Staff Access reads and writes (`commerce_bridge/page/staff_access`).

The owner, 2 January 2027, on who gets which access and who is an administrator: "should be configurable".
So it is one page: each login with its companies and Role Profiles, changed by picking.

It keeps nothing of its own. The Role Profiles stand on the User, the companies are User Permissions, and
Frappe's Permission Log says who changed what. Everything is saved with the rights of the person who presses,
and only a System Manager may open it: whoever can give rights can give them to themselves.

What it refuses: Administrator, a login that another system signs in with, no profile at all (Frappe takes no
role away with the last profile: the login is switched off instead), a page that somebody else changed since,
and a change after which nobody but Administrator could give rights.
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.core.doctype.user.user import STANDARD_USERS

from cetech_commerce_bridge.staff_access import rules

# Everybody with an employee record holds it: ERPNext adds the role Employee when a login is linked, and
# Frappe takes it away at the next save of a login whose profiles lack it.
EVERYBODY = "Employee Self-Service"
# Whoever works on everybody's employee record is not kept to their own.
HR_ROLES = {"HR User", "HR Manager"}
KEPT = ("Company", "Employee")


@frappe.whitelist()
def overview():
	"""Every login of the desk, with its companies, its profiles and what is risky about it."""
	_only_administrators()
	site = _Site()
	people = [site.person(login) for login in site.logins]
	return {
		"people": people,
		"administrators": [one["login"] for one in people if one["administrator"]],
		"ready_made_missing": [name for name in rules.ABOUT if name not in site.profiles],
	}


@frappe.whitelist()
def person(login):
	"""One login, and what can be chosen for it."""
	_only_administrators()
	site = _Site()
	_usable(site, login)
	return {
		"person": site.person(login),
		"seen": _seen(site.standing(login)),
		"companies": site.companies,
		"profiles": [
			{
				"name": name,
				"about": rules.ABOUT.get(name),
				"lacks": site.lacks(roles),
				"administrator": rules.ADMIN in roles,
			}
			for name, roles in sorted(site.profiles.items())
		],
	}


@frappe.whitelist()
def preview(login, profiles, companies):
	"""What this choice would change for this person. Writes nothing."""
	_only_administrators()
	site = _Site()
	return _change(site, login, _names(profiles), _names(companies))


@frappe.whitelist(methods=["POST"])
def save(login, profiles, companies, seen):
	"""Gives the person these profiles and companies, as it was shown."""
	_only_administrators()
	# Two administrators who press at the same moment: the second one waits here, and then reads what the
	# first one did. So the last administrator cannot be lost between two presses either.
	frappe.db.sql(
		"select name from `tabUser` where enabled = 1 and user_type = 'System User' order by name for update"
	)
	site = _Site()
	change = _change(site, login, _names(profiles), _names(companies))
	if change["refused"]:
		frappe.throw(change["refused"], frappe.ValidationError)
	if seen != _seen(site.standing(login)):
		frappe.throw(
			_(
				"Somebody changed this person's access in the meantime. Open the page again and look before you save."
			),
			frappe.ValidationError,
		)
	# The companies first: an administrator who gives up their own role may write nothing after it.
	_keep_to(login, change["limits"])
	user = frappe.get_doc("User", login)
	user.set("role_profiles", [{"role_profile": name} for name in change["profiles"]])
	user.save()
	frappe.clear_cache(user=login)
	return {"login": login}


# ---------------------------------------------------------------- one choice


def _change(site, login, profiles, companies):
	_usable(site, login)
	now = site.standing(login)
	employee = site.employees.get(login)
	refused = None
	unknown = [name for name in profiles if name not in site.profiles] + [
		name for name in companies if name not in site.companies
	]
	if unknown:
		refused = _("This is not on the site any more: {0}. Open the page again.").format(", ".join(unknown))
		profiles = [name for name in profiles if name in site.profiles]
	elif not profiles:
		refused = _(
			"Choose at least one profile. To take all access away, switch the login off: open the login and untick Enabled."
		)
	if employee and EVERYBODY in site.profiles and profiles and EVERYBODY not in profiles:
		profiles = [EVERYBODY, *profiles]
	roles = {role for name in profiles for role in site.profiles[name]}
	limits = [("Company", name, int(index == 0)) for index, name in enumerate(companies)]
	if employee and not roles & HR_ROLES:
		limits.append(("Employee", employee, 0))
	before, after = rules.able(now["roles"], site.rules_of), rules.able(roles, site.rules_of)
	if (
		not refused
		and not [one for one in site.administrators() if one != login]
		and rules.ADMIN not in roles
		and rules.ADMIN in now["roles"]
	):
		refused = _(
			"This is the last administrator beside the login Administrator. Make somebody else an administrator first."
		)
	limited = any(allow == "Company" for allow, _value, _default in now["limits"])
	if not refused and companies and not limited and _hides_goods():
		refused = _(
			"Nobody can be kept to a company on this site yet: the box Owning business on Item would hide goods from them that their company sells and another one owns. Whoever looks after the system ticks Ignore User Permissions on that box first. Until then, leave all companies unticked."
		)
	risky = rules.clashes(after)
	return {
		"refused": refused,
		"profiles": profiles,
		"limits": limits,
		"gains": [what for what in after if what not in before],
		"loses": [what for what in before if what not in after],
		"roles_gained": sorted(roles - now["roles"]),
		"roles_lost": sorted(now["roles"] - roles),
		"by_hand": not now["profiles"] and bool(now["roles"]),
		"risky": risky,
		"lacks": site.lacks(roles),
		"becomes_administrator": rules.ADMIN in roles and rules.ADMIN not in now["roles"],
		"stops_administrator": rules.ADMIN in now["roles"] and rules.ADMIN not in roles,
		"self": login == frappe.session.user,
		"every_company": not companies,
		"same": set(profiles) == set(now["profiles"])
		and roles == now["roles"]
		and set(limits) == now["limits"],
	}


def _usable(site, login):
	"""Refuses a login that this page never changes."""
	user = (
		frappe.db.get_value("User", login, ["name", "enabled", "api_key", "user_type"], as_dict=True)
		if login
		else None
	)
	if not user or user.name in STANDARD_USERS or user.name not in site.logins:
		frappe.throw(_("This login cannot be changed here."), frappe.DoesNotExistError)
	if user.api_key:
		frappe.throw(
			_(
				"Another system may sign in with this login (it has an API key), so its access is not changed here. Use the full form of the login."
			),
			frappe.ValidationError,
		)


def _hides_goods():
	"""Whether the owner named on an Item counts as a limit. A login kept to one company could then neither
	find nor sell another company's goods. CETECH-ERPNext `receipts/receipt_templates.py` puts it right."""
	owner = frappe.get_meta("Item").get_field("owning_company")
	return bool(owner and owner.fieldtype == "Link" and not owner.ignore_user_permissions)


def _keep_to(login, limits):
	"""The User Permissions for companies and for the person's own employee record: exactly these, for every
	kind of record. One that a person made for a single kind of record is left."""
	rows = frappe.get_all(
		"User Permission",
		filters={"user": login, "allow": ("in", KEPT), "apply_to_all_doctypes": 1},
		fields=["name", "allow", "for_value", "is_default"],
		limit=0,
	)
	wanted = set(limits)
	for row in rows:
		key = (row.allow, row.for_value, int(row.is_default or 0))
		if key in wanted:
			wanted.discard(key)
		else:
			frappe.delete_doc("User Permission", row.name)
	for allow, value, default in sorted(wanted, key=lambda one: limits.index(one)):
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": login,
				"allow": allow,
				"for_value": value,
				"is_default": default,
				"apply_to_all_doctypes": 1,
			}
		).insert()


# ---------------------------------------------------------------- the site, read once for each question


class _Site:
	def __init__(self):
		users = frappe.get_all(
			"User",
			filters={"enabled": 1, "user_type": "System User", "name": ("not in", STANDARD_USERS)},
			fields=["name", "full_name", "last_login", "api_key"],
			order_by="full_name asc",
			limit=0,
		)
		self.users = {user.name: user for user in users}
		self.logins = list(self.users)
		self.companies = frappe.get_all("Company", pluck="name", order_by="name asc", limit=0)
		self.employees = dict(
			frappe.get_all(
				"Employee",
				filters={"status": "Active", "user_id": ("is", "set")},
				fields=["user_id", "name"],
				as_list=True,
				limit=0,
			)
		)
		self.profiles = {name: set() for name in frappe.get_all("Role Profile", pluck="name", limit=0)}
		self.roles = {login: set() for login in self.logins}
		self.chosen = {login: [] for login in self.logins}
		self.limits = {login: set() for login in self.logins}
		for row in frappe.get_all(
			"Has Role",
			filters={"parenttype": ("in", ("User", "Role Profile"))},
			fields=["parent", "parenttype", "role"],
			limit=0,
		):
			into = self.roles if row.parenttype == "User" else self.profiles
			if row.parent in into:
				into[row.parent].add(row.role)
		for row in frappe.get_all(
			"User Role Profile",
			filters={"parenttype": "User"},
			fields=["parent", "role_profile"],
			order_by="idx asc",
			limit=0,
		):
			if row.parent in self.chosen:
				self.chosen[row.parent].append(row.role_profile)
		for row in frappe.get_all(
			"User Permission",
			filters={"allow": ("in", KEPT), "apply_to_all_doctypes": 1},
			fields=["user", "allow", "for_value", "is_default"],
			limit=0,
		):
			if row.user in self.limits:
				self.limits[row.user].add((row.allow, row.for_value, int(row.is_default or 0)))
		self._rules, self._own, self._standard = {}, None, None

	def rules_of(self, kind):
		if kind not in self._rules:
			there = frappe.db.exists("DocType", kind)
			self._rules[kind] = (
				[rule.as_dict() for rule in frappe.get_meta(kind).permissions] if there else []
			)
		return self._rules[kind]

	def lacks(self, roles):
		if self._own is None:
			self._own, self._standard = {}, {}
			fields = ["parent", "role", "permlevel", "if_owner", "read"]
			for rule in frappe.get_all("Custom DocPerm", fields=fields, limit=0):
				self._own.setdefault(rule.parent, []).append(rule)
			for rule in frappe.get_all(
				"DocPerm", filters={"parent": ("in", list(self._own) or [""])}, fields=fields, limit=0
			):
				self._standard.setdefault(rule.parent, []).append(rule)
		return rules.empty_kinds(roles, self._standard, self._own)

	def standing(self, login):
		return {"profiles": self.chosen[login], "roles": self.roles[login], "limits": self.limits[login]}

	def administrators(self):
		return [login for login in self.logins if rules.ADMIN in self.roles[login]]

	def person(self, login):
		user, held = self.users[login], self.roles[login]
		can = rules.able(held, self.rules_of)
		found = rules.clashes(can)
		# The main company first, as it was chosen.
		kept = [
			value
			for allow, value, _default in sorted(self.limits[login], key=lambda one: (-one[2], one[1]))
			if allow == "Company"
		]
		return {
			"login": login,
			"name": user.full_name or login,
			"employee": self.employees.get(login),
			"last_login": str(user.last_login)[:10] if user.last_login else None,
			"other_system": bool(user.api_key),
			"administrator": rules.ADMIN in held,
			"profiles": self.chosen[login],
			"by_hand": not self.chosen[login] and bool(held),
			"roles": len(held),
			"companies": kept,
			"can": can,
			"risky": found,
		}


# ---------------------------------------------------------------- small things


def _only_administrators():
	frappe.only_for(rules.ADMIN)


def _names(value):
	given = json.loads(value) if isinstance(value, str) else value
	if not isinstance(given, list) or any(not isinstance(name, str) for name in given):
		frappe.throw(_("This choice cannot be read. Open the page again."), frappe.ValidationError)
	return list(dict.fromkeys(given))


def _seen(standing):
	"""How the person stood when the page was opened, as one word to compare at the press."""
	return hashlib.sha256(
		json.dumps([standing["profiles"], sorted(standing["roles"]), sorted(standing["limits"])]).encode()
	).hexdigest()[:20]
