# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What the page Company Settings reads and writes (`commerce_bridge/page/company_settings`).

The page shows one company at a time: its own settings, the places that keep something
differently, and for any case which value holds and where it comes from. Every write goes through
the record's own save, so its checks and the person's rights hold here as on the full form. A
place that is made to follow the company in everything again loses its record: nothing is kept
that says nothing.
"""

import json

import frappe
from frappe import _
from frappe.utils import add_days, format_date, getdate, nowdate

from cetech_commerce_bridge.company_settings import (
	CLOSED,
	COUNTRY,
	DAY_ROW,
	FIELD,
	LEVELS,
	LOCATION,
	MARKET,
	OPEN,
	RECORD,
	STOREFRONT,
	VALUE_ROW,
	WHOLE,
	Rules,
	catalogue,
	for_shops,
	order_of,
)

# How far ahead the page lists days: a little over a year, so that next year's days show in December.
DAYS_AHEAD = 400


@frappe.whitelist()
def overview(company=None):
	"""The first page: the company's own settings and days, and the places that differ."""
	_may_read()
	companies = frappe.get_all("Company", pluck="name", order_by="name asc")
	if company not in companies:
		company = frappe.defaults.get_user_default("Company")
	if company not in companies:
		company = companies[0] if companies else None
	if not company:
		return {"companies": [], "company": None, "can_write": False}
	rules = Rules(company)
	records = _records(company)
	return {
		"companies": companies,
		"company": company,
		"can_write": bool(frappe.has_permission(RECORD, "write")),
		"settings": [_setting(found, records) for found in rules.everything()],
		"about_groups": dict(catalogue.GROUP_ABOUT),
		"days": _days(rules, records),
		"elsewhere": _days_elsewhere(rules, records),
		"holiday_list": rules.holiday_list,
		"order": list(order_of(company)),
		"levels": {level: _places(company, level, records) for level in LEVELS},
		"choices": {level: _choices(company, level) for level in LEVELS},
		"whole": next((row.name for row in records if row.level == WHOLE), None),
	}


@frappe.whitelist()
def place(company, level, target):
	"""One storefront, location, market or country: every setting as it holds there, and its days."""
	_may_read()
	_known(company, level, target)
	rules = Rules(company, **{FIELD[level]: target})
	record = frappe.db.get_value(
		RECORD, {"company": company, "level": level, FIELD[level]: target}, ["name", "enabled"], as_dict=True
	)
	return {
		"company": company,
		"level": level,
		"target": target,
		"record": record.name if record else None,
		"enabled": bool(record.enabled) if record else True,
		"can_write": bool(frappe.has_permission(RECORD, "write")),
		"settings": [
			{**_found(found), "here": found.level == level and found.target == target}
			for found in rules.everything()
		],
		"days": [{**_day(day), "here": day.level == level and day.target == target} for day in _ahead(rules)],
		# The shops that sell as this storefront, and whether each reads its days and times from here.
		"shops": for_shops.shops_of(target) if level == STOREFRONT else [],
	}


@frappe.whitelist()
def check(company, storefront=None, location=None, market=None, country=None):
	"""One case: which value of every setting holds, where it comes from, and what was passed over."""
	_may_read()
	rules = Rules(
		company,
		storefront=storefront or None,
		location=location or None,
		market=market or None,
		country=country or None,
	)
	return {
		"company": company,
		"order": list(order_of(company)),
		"settings": [_found(found) for found in rules.everything()],
		"days": [_day(day) for day in _ahead(rules)],
	}


@frappe.whitelist(methods=["POST"])
def keep(company, level, setting, value, target=None, note=None):
	"""Write one setting for the whole company or for one place."""
	chosen = _setting_called(setting)
	doc = _record(company, level, target, make=True)
	row = next((row for row in doc.values if row.setting == chosen.label), None)
	if not row:
		row = doc.append("values", {"setting": chosen.label})
	row.value = value
	row.note = note
	doc.save()
	return {"record": doc.name}


@frappe.whitelist(methods=["POST"])
def follow(company, level, setting, target=None):
	"""Take one setting's line away: the place follows the company again, and the company the store
	app's usual value."""
	chosen = _setting_called(setting)
	doc = _record(company, level, target)
	if doc:
		doc.set("values", [row for row in doc.values if row.setting != chosen.label])
		_save_or_remove(doc)
	return {"record": doc.name if doc and not doc.flags.removed else None}


@frappe.whitelist(methods=["POST"])
def keep_day(company, level, day, what=CLOSED, target=None, description=None):
	"""Write one day as closed or open, for the whole company or for one place."""
	if what not in (CLOSED, OPEN):
		frappe.throw(_("A day is Closed or Open here. Choose one of the two."), frappe.ValidationError)
	day = getdate(day)
	doc = _record(company, level, target, make=True)
	row = next((row for row in doc.closed_days if getdate(row.day) == day), None)
	if not row:
		row = doc.append("closed_days", {"day": day})
	row.what = what
	row.description = description
	doc.save()
	return {"record": doc.name}


@frappe.whitelist(methods=["POST"])
def follow_day(company, level, day, target=None):
	"""Take one day's line away: the place follows the level above on that day again."""
	day = getdate(day)
	doc = _record(company, level, target)
	if doc:
		doc.set("closed_days", [row for row in doc.closed_days if getdate(row.day) != day])
		_save_or_remove(doc)
	return {"record": doc.name if doc and not doc.flags.removed else None}


@frappe.whitelist(methods=["POST"])
def keep_order(company, order):
	"""Write which level wins when two exceptions disagree: the four levels, the winner first."""
	if isinstance(order, str):
		order = json.loads(order)
	order = [level for level in order or []]
	if sorted(order) != sorted(LEVELS):
		frappe.throw(
			_("Name each of the four levels once: Storefront, Location, Market and Country."),
			frappe.ValidationError,
		)
	doc = _record(company, WHOLE, None, make=True)
	doc.set("level_order", [] if tuple(order) == LEVELS else [{"level": level} for level in order])
	_save_or_remove(doc)
	return {"order": list(order_of(company))}


# Reading
# -------


def _may_read():
	if not frappe.has_permission(RECORD, "read"):
		frappe.throw(
			_("Company settings are for System Managers, PIM Managers and Sales Managers. Ask one of them."),
			frappe.PermissionError,
		)


def _records(company):
	"""The company's records, with how many settings and days each keeps."""
	rows = frappe.get_all(
		RECORD,
		filters={"company": company},
		fields=["name", "level", "enabled", *FIELD.values()],
		order_by="creation asc",
	)
	names = [row.name for row in rows]
	for row in rows:
		row.target = row.get(FIELD[row.level]) if row.level in FIELD else None
		row.settings, row.day_lines = [], []
	by_name = {row.name: row for row in rows}
	if names:
		for line in frappe.get_all(
			VALUE_ROW,
			filters={"parent": ("in", names), "parenttype": RECORD},
			fields=["parent", "setting", "value", "note"],
			order_by="idx asc",
		):
			by_name[line.parent].settings.append(line)
		for line in frappe.get_all(
			DAY_ROW,
			filters={"parent": ("in", names), "parenttype": RECORD},
			fields=["parent", "day", "what", "description"],
			order_by="day asc",
		):
			by_name[line.parent].day_lines.append(line)
	return rows


def _setting(found, records):
	"""One setting on the company's page: its value there, and every place that keeps it differently."""
	setting = found.setting
	differs = []
	for row in records:
		if row.level == WHOLE or not row.enabled:
			continue
		for line in row.settings:
			if line.setting != setting.label:
				continue
			try:
				kept = catalogue.kept(setting, line.value)
			except ValueError:
				continue
			differs.append(
				{
					"level": row.level,
					"target": row.target,
					"record": row.name,
					"kept": kept,
					"words": catalogue.in_words(setting, kept),
					"note": line.note,
				}
			)
	differs.sort(key=lambda entry: (LEVELS.index(entry["level"]), entry["target"] or ""))
	return {**_found(found), "differs": differs}


def _found(found):
	setting = found.setting
	return {
		**found.as_dict(),
		"kind": setting.kind,
		"group": setting.group,
		"about": setting.about,
		"built_in": setting.built_in,
		"built_in_words": catalogue.in_words(setting, setting.built_in),
	}


def _ahead(rules):
	today = getdate(nowdate())
	return rules.named_days(today, add_days(today, DAYS_AHEAD))


def _day(day):
	return {**day.as_dict(), "words": format_date(day.day, "EEEE, d MMMM yyyy")}


def _days(rules, records):
	"""The whole company's named days from today on, each with the places that differ on it."""
	days = []
	for day in _ahead(rules):
		entry = _day(day)
		entry["differs"] = [
			{
				"level": row.level,
				"target": row.target,
				"record": row.name,
				"open": line.what == OPEN,
				"description": line.description,
			}
			for row in records
			if row.level != WHOLE and row.enabled
			for line in row.day_lines
			if getdate(line.day) == day.day
		]
		days.append(entry)
	return days


def _days_elsewhere(rules, records):
	"""Days from today on that only a place names: the whole company says nothing about them."""
	today = getdate(nowdate())
	last = add_days(today, DAYS_AHEAD)
	company_days = {day.day for day in _ahead(rules)}
	found = []
	for row in records:
		if row.level == WHOLE or not row.enabled:
			continue
		for line in row.day_lines:
			day = getdate(line.day)
			if day in company_days or not (today <= day <= last):
				continue
			found.append(
				{
					"day": str(day),
					"words": format_date(day, "EEEE, d MMMM yyyy"),
					"level": row.level,
					"target": row.target,
					"record": row.name,
					"open": line.what == OPEN,
					"description": line.description,
				}
			)
	found.sort(key=lambda entry: (entry["day"], LEVELS.index(entry["level"]), entry["target"] or ""))
	return found


def _places(company, level, records):
	"""The places of one level: every storefront and every market of the company, and for locations
	and countries those that keep something."""
	kept = {row.target: row for row in records if row.level == level and row.target}
	names = list(kept)
	if level in (STOREFRONT, MARKET):
		names = _choices(company, level) + [name for name in names if name not in _choices(company, level)]
	places = []
	for name in sorted(names, key=lambda name: (name not in kept, name.casefold())):
		row = kept.get(name)
		places.append(
			{
				"target": name,
				"record": row.name if row else None,
				"enabled": bool(row.enabled) if row else True,
				"settings": len(row.settings) if row else 0,
				"days": len(row.day_lines) if row else 0,
			}
		)
	return places


def _choices(company, level):
	"""The names a person may choose a place of this level from."""
	if level == STOREFRONT:
		return frappe.get_all("Sales Channel", pluck="name", order_by="name asc")
	if level == MARKET:
		return frappe.get_all(
			"Bridge Market", filters={"order_company": company}, pluck="name", order_by="name asc"
		)
	if level == LOCATION:
		return frappe.get_all(
			"Warehouse", filters={"company": company, "disabled": 0}, pluck="name", order_by="name asc"
		)
	if level == COUNTRY:
		return frappe.get_all("Country", pluck="name", order_by="name asc")
	return []


# Writing
# -------


def _setting_called(setting):
	chosen = catalogue.setting(setting)
	if not chosen:
		frappe.throw(
			_("{0} is not a setting on the list.").format(setting or _("(empty)")), frappe.ValidationError
		)
	return chosen


def _known(company, level, target):
	if not company or not frappe.db.exists("Company", company):
		frappe.throw(_("Choose a company first."), frappe.ValidationError)
	if level == WHOLE:
		return
	if level not in FIELD or not target:
		frappe.throw(
			_("Choose the storefront, location, market or country the setting is for."),
			frappe.ValidationError,
		)


def _record(company, level, target, make=False):
	"""The company's record for the whole company or for one place; a new one, not saved yet, when
	there is none and ``make`` asks for it."""
	_known(company, level, target)
	filters = {"company": company, "level": level}
	if level in FIELD:
		filters[FIELD[level]] = target
	name = frappe.db.get_value(RECORD, filters, "name")
	if name:
		return frappe.get_doc(RECORD, name)
	if not make:
		return None
	return frappe.new_doc(RECORD, **filters)


def _save_or_remove(doc):
	"""Save the record, or delete it when it says nothing any more."""
	if doc.values or doc.closed_days or doc.get("level_order"):
		doc.save()
		return
	if not doc.is_new():
		frappe.delete_doc(RECORD, doc.name)
	doc.flags.removed = True
