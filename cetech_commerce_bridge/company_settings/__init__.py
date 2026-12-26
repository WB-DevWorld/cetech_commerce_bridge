# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Company settings with local exceptions: one list for each company, and only what differs below it.

The owner, 26 Dec 2026: each company has its own configuration; it is the default across all its
storefronts and markets; a storefront, a location, a market or a country may keep its own setting
where it has to differ; and nothing is copied: a lower level inherits everything it does not
change.

**The levels.** A company's settings are kept in `Bridge Company Settings` records: one for the
**whole company**, and one for each place that differs, which holds only the lines that differ:

| Level | What it is in our records |
| --- | --- |
| Storefront | A Sales Channel: CETECH web store, Matlao app, the shop till, the desk (`channels.py`) |
| Location | A Warehouse of the company. An exception for a group warehouse holds for the warehouses under it |
| Market | A Bridge Market (`markets.py`) |
| Country | The country the customer is in |

**Which value holds.** For one case (an order from one storefront, leaving from one location, of one
market, to one country) the places that say something are asked from the most particular to the
most general, and the first that names the setting wins: the storefront, then the location, then
the market, then the country, then the whole company, then the store app's built-in value
(`catalogue.py`). That order is the usual one; a company changes it on its whole-company record
(When Two Exceptions Disagree). Every answer says where it comes from, and which other places said
something else and were passed over, so that a person can always see why.

**Closed days** work the same way, day by day. For one day, the first place that names the day
decides, as closed or as open. A day nobody names is closed when it stands in the company's
Default Holiday List in ERPNext, and has no delivery when its day of the week is left out of Days
of the Week with Delivery. So a storefront can stay open on one of the company's holidays, and a
location can close for a stock count, without copying any list. Where a shop keeps a holiday list
of its own and puts it on each order, as a Medusa shop does (all teams, 25 Dec 2026, Delivery
Engine issue 285), the two lists are joined for that order: a day is closed when either closes it.

**For a shop that is connected to ERPNext, the ERPNext admins have the final say** (the owner, 26
Dec 2026; a shop that is not connected is changed by its own admins). So a shop's own list can add
a closed day where ERPNext says nothing, and it can neither open a day that ERPNext closes nor
close a day that this page marks Open. Until that day the shop's list stood in for ERPNext's, and
a day only ERPNext closed counted as a delivery day.

**What a location cannot do always counts** (from the POII team's review of 26 Dec 2026). Goods do
not leave a warehouse that is closed, whatever the shop says. So a day written as Closed for the
location the goods leave from, or for a group of warehouses over it, is closed for every order that
leaves from there, and the Days of the Week with Delivery written for it count as well as the
winner's: a day needs both. No storefront, market or country opens them, and neither does the
order of the levels; only the location itself opens a day of its own. Everything a place merely
chooses, such as a cut-off time, follows the order of the levels as before.

**A closed day or a cut-off never stops a sale** (the owner, 26 Dec 2026). An online shop takes
orders and payments at every hour of every day. These settings change the delivery and collection
that is promised and nothing else, so only the code that works out a promised day may ask for
them (`tests/test_company_settings.py` holds that).

Nothing here writes, and a company with no record gets exactly what the store app did before.
"""

from dataclasses import asdict, dataclass, field
from datetime import timedelta

import frappe
from frappe.utils import getdate

from cetech_commerce_bridge.company_settings import catalogue

RECORD = "Bridge Company Settings"
VALUE_ROW = "Bridge Setting Value"
DAY_ROW = "Bridge Closed Day"
ORDER_ROW = "Bridge Settings Level"

WHOLE = "Whole Company"
STOREFRONT = "Storefront"
LOCATION = "Location"
MARKET = "Market"
COUNTRY = "Country"
# The usual order when two exceptions disagree: the first wins.
LEVELS = (STOREFRONT, LOCATION, MARKET, COUNTRY)
# The box of a Bridge Company Settings record that names the place, and the record type it names.
FIELD = {STOREFRONT: "storefront", LOCATION: "location", MARKET: "market", COUNTRY: "country"}
RECORD_TYPE = {
	STOREFRONT: "Sales Channel",
	LOCATION: "Warehouse",
	MARKET: "Bridge Market",
	COUNTRY: "Country",
}

CLOSED = "Closed"
OPEN = "Open"

# Why a day is as it is: a place names the day itself, or else the company's holiday list in
# ERPNext, the shop's own list that came with the order, or the day of the week.
BY_A_PLACE = "place"
BY_HOLIDAY_LIST = "holiday_list"
BY_SHOP_LIST = "shop_list"
BY_WEEKDAY = "weekday"


@dataclass
class Found:
	"""One setting's value for one case, and where it comes from. ``level`` is None for the store
	app's built-in value, else Whole Company or one of the four levels; ``target`` names the place."""

	key: str
	kept: str
	level: str | None = None
	target: str | None = None
	record: str | None = None
	# The other places that name the setting and did not win, the nearest first.
	passed_over: list = field(default_factory=list)
	# The location the goods leave from, where it names the setting, another place won, and the
	# setting is one of those a location always has a say in (`catalogue.Setting.location_counts`).
	also_counts: list = field(default_factory=list)

	@property
	def setting(self):
		return catalogue.BY_KEY[self.key]

	@property
	def value(self):
		return catalogue.value_of(self.setting, self.kept)

	@property
	def words(self):
		return catalogue.in_words(self.setting, self.kept)

	def as_dict(self):
		return {**asdict(self), "words": self.words, "label": self.setting.label}


@dataclass
class Day:
	"""One day for one case. ``why`` is None for an ordinary open day, else what decided: a place
	that names the day, the company's holiday list, the shop's own list, or the day of the week.
	``passed_over``: what else names the day and did not decide, each with its own ``why``.
	``location_decides``: the location the goods leave from keeps the day closed although a place
	before it in the company's order says open, or has delivery on that day of the week."""

	day: object
	open: bool
	why: str | None = None
	level: str | None = None
	target: str | None = None
	record: str | None = None
	description: str | None = None
	passed_over: list = field(default_factory=list)
	location_decides: bool = False

	def as_dict(self):
		return {**asdict(self), "day": str(self.day)}


class Rules:
	"""A company's settings for one case. Read once, then asked as often as needed.

	``storefront``: a Sales Channel; ``location``: a Warehouse; ``market``: a Bridge Market;
	``country``: a Country. Each may be left out: then no exception of that level is looked at."""

	def __init__(self, company, storefront=None, location=None, market=None, country=None):
		self.company = company
		self.where = {STOREFRONT: storefront, LOCATION: location, MARKET: market, COUNTRY: country}
		self.layers = _layers(company, self.where)
		self._holidays = None

	def found(self, key):
		"""The setting ``key`` for this case, with where it comes from."""
		setting = catalogue.BY_KEY[key]
		said = [
			(layer, layer["values"][setting.label])
			for layer in self.layers
			if setting.label in layer["values"]
		]
		if not said:
			return Found(key, setting.built_in)
		layer, kept = said[0]
		others = said[1:]
		# What the location cannot do counts beside the winner: it is not passed over.
		also = None
		if setting.location_counts and layer["level"] != LOCATION:
			also = next((entry for entry in others if entry[0]["level"] == LOCATION), None)
		return Found(
			key,
			kept,
			layer["level"],
			layer["target"],
			layer["record"],
			[_said(setting, *entry) for entry in others if entry is not also],
			[_said(setting, *also)] if also else [],
		)

	def value(self, key):
		"""The setting's value as the code uses it (`catalogue.value_of`)."""
		return self.found(key).value

	def everything(self):
		"""Every setting of the list for this case, in the list's order."""
		return [self.found(setting.key) for setting in catalogue.SETTINGS]

	def day(self, day, shop_closed=None):
		"""Whether there is delivery on ``day`` for this case, and what decided it.

		``shop_closed``: the days without delivery that the shop itself put on the order (a Medusa
		shop's own holiday list, `medusa/promise.closed_days`). They close a day as the company's
		Default Holiday List in ERPNext does; neither list opens what the other closes. What a
		place or the company names here still comes first, and what the location the goods leave
		from cannot do comes before everything."""
		day = getdate(day)
		listed = self._listed(day, shop_closed)
		said = [(layer, layer["days"][day]) for layer in self.layers if day in layer["days"]]
		# The location's own word on the day: the nearest warehouse of its chain that names it.
		location = next((entry for entry in said if entry[0]["level"] == LOCATION), None)
		if said:
			decides, location_decides = said[0], False
			if location and location[1][0] == CLOSED and decides[1][0] == OPEN:
				decides, location_decides = location, True
			layer, (what, description) = decides
			passed_over = [_said_of_day(*other) for other in said if other is not decides]
			if listed:
				passed_over.append(
					{
						"level": listed.level,
						"target": listed.target,
						"record": None,
						"open": False,
						"description": listed.description,
						"why": listed.why,
					}
				)
			if what == OPEN and not location:
				# Open by somebody else's word. The days of the week written for the location
				# still count: only the location itself opens a day of its own.
				closed = self._closed_by_location_weekday(day)
				if closed:
					closed.passed_over = [_said_of_day(*decides), *passed_over]
					return closed
			return Day(
				day,
				what == OPEN,
				BY_A_PLACE,
				layer["level"],
				layer["target"],
				layer["record"],
				description,
				passed_over,
				location_decides,
			)
		if listed:
			return listed
		days = self.found("delivery_days")
		if day.weekday() not in days.value:
			return Day(day, False, BY_WEEKDAY, days.level, days.target, days.record)
		return self._closed_by_location_weekday(day) or Day(day, True)

	def weekdays_without_delivery(self):
		"""The days of the week without delivery for this case, Monday 0: those the winner of Days of
		the Week with Delivery leaves out, and those the location the goods leave from leaves out
		where it writes them itself (`_closed_by_location_weekday`)."""
		setting = catalogue.BY_KEY["delivery_days"]
		with_delivery = set(self.found("delivery_days").value)
		for layer in self.layers:
			if layer["level"] == LOCATION and setting.label in layer["values"]:
				with_delivery &= set(catalogue.value_of(setting, layer["values"][setting.label]))
				break
		return [number for number in range(7) if number not in with_delivery]

	def _closed_by_location_weekday(self, day):
		"""``day`` as closed by the Days of the Week with Delivery written for the location the goods
		leave from (the nearest warehouse of its chain that writes them); None when the location
		writes none, or has delivery on that day of the week."""
		setting = catalogue.BY_KEY["delivery_days"]
		for layer in self.layers:
			if layer["level"] != LOCATION or setting.label not in layer["values"]:
				continue
			if day.weekday() in catalogue.value_of(setting, layer["values"][setting.label]):
				return None
			return Day(
				day,
				False,
				BY_WEEKDAY,
				layer["level"],
				layer["target"],
				layer["record"],
				location_decides=True,
			)
		return None

	def _listed(self, day, shop_closed):
		"""The day as a holiday list closes it: the shop's own, where the order brought one, or the
		company's in ERPNext. Either closes the day. Where both do, the shop's is named, because
		that is the one the customer read. None when neither names the day."""
		if shop_closed is not None and day in shop_closed:
			return Day(day, False, BY_SHOP_LIST)
		holidays = self.holidays()
		if day in holidays:
			return Day(day, False, BY_HOLIDAY_LIST, WHOLE, self.holiday_list, None, holidays[day])
		return None

	def works(self, day, shop_closed=None):
		"""True when there is delivery on ``day`` for this case."""
		return self.day(day, shop_closed).open

	def named_days(self, first, last):
		"""Every day from ``first`` to ``last`` that a place or the company's holiday list names, as
		`day` gives it, the earliest first. Days that are only passed over for their day of the week
		are left out."""
		first, last = getdate(first), getdate(last)
		named = {day for layer in self.layers for day in layer["days"]} | set(self.holidays())
		return [self.day(day) for day in sorted(named) if first <= day <= last]

	@property
	def holiday_list(self):
		if not self.company:
			return None
		return frappe.get_cached_value("Company", self.company, "default_holiday_list") or None

	def holidays(self):
		"""``{day: description}`` of the company's Default Holiday List in ERPNext, without its weekly
		days off: the days of the week are a setting of their own."""
		if self._holidays is None:
			self._holidays = {}
			if self.holiday_list:
				for row in frappe.get_all(
					"Holiday",
					filters={"parent": self.holiday_list, "parenttype": "Holiday List", "weekly_off": 0},
					fields=["holiday_date", "description"],
				):
					self._holidays[getdate(row.holiday_date)] = (
						frappe.utils.strip_html(row.description or "").strip() or None
					)
		return self._holidays


def _said(setting, layer, kept):
	"""A place that names a setting and did not win, as `Found` lists it."""
	return {
		"level": layer["level"],
		"target": layer["target"],
		"record": layer["record"],
		"kept": kept,
		"words": catalogue.in_words(setting, kept),
	}


def _said_of_day(layer, named):
	"""A place that names a day and did not decide it, as `Day` lists it."""
	what, description = named
	return {
		"level": layer["level"],
		"target": layer["target"],
		"record": layer["record"],
		"open": what == OPEN,
		"description": description,
		"why": BY_A_PLACE,
	}


def rules(company, storefront=None, location=None, market=None, country=None):
	"""The company's settings for one case (`Rules`)."""
	return Rules(company, storefront=storefront, location=location, market=market, country=country)


def usual():
	"""The settings as they are before anybody chooses anything, with no company and so no holiday
	list: what the shops show their customers in fixed words of their own."""
	return Rules(None)


def value(key, company, **where):
	"""One setting's value for one case, as the code uses it."""
	return rules(company, **where).value(key)


def next_day_with_delivery(found_rules, day, most=30, shop_closed=None):
	"""The first day after ``day`` with delivery. A run of closed days longer than ``most`` is a
	mistake, not a holiday: the day after it is given."""
	for _count in range(most):
		day += timedelta(days=1)
		if found_rules.works(day, shop_closed):
			break
	return day


def order_of(company):
	"""The company's order of the four levels, the winner first: as written on its whole-company
	record, with any level it leaves out after them in the usual order."""
	whole = frappe.db.get_value(RECORD, {"company": company, "level": WHOLE, "enabled": 1}, "name")
	chosen = []
	if whole:
		for level in frappe.get_all(
			ORDER_ROW, filters={"parent": whole, "parenttype": RECORD}, order_by="idx asc", pluck="level"
		):
			if level in LEVELS and level not in chosen:
				chosen.append(level)
	return tuple(chosen) + tuple(level for level in LEVELS if level not in chosen)


def country_called(code):
	"""ERPNext's Country for a two-letter code, as a shop's address carries it; None when unknown."""
	code = str(code or "").strip().lower()
	return frappe.db.get_value("Country", {"code": code}, "name") if code else None


def _layers(company, where):
	"""The enabled records of the company that hold for the case, the winner first, each as
	``{level, target, record, values: {label: kept}, days: {day: (what, description)}}``."""
	if not company or not frappe.db.table_exists(RECORD):
		return []
	rows = frappe.get_all(
		RECORD,
		filters={"company": company, "enabled": 1},
		fields=["name", "level", *FIELD.values()],
	)
	if not rows:
		return []
	# A location stands for itself and for the group warehouses over it, the nearest first.
	chain = _warehouses_over(where.get(LOCATION))
	order = order_of(company)
	matched = []
	for row in rows:
		if row.level == WHOLE:
			matched.append(((len(order), 0), row, None))
			continue
		if row.level not in FIELD:
			continue
		target = row.get(FIELD[row.level])
		if not target:
			continue
		if row.level == LOCATION:
			if target in chain:
				matched.append(((order.index(row.level), chain.index(target)), row, target))
		elif target == where.get(row.level):
			matched.append(((order.index(row.level), 0), row, target))
	matched.sort(key=lambda found: found[0])
	names = [row.name for _rank, row, _target in matched]
	values, days = {name: {} for name in names}, {name: {} for name in names}
	if names:
		for line in frappe.get_all(
			VALUE_ROW,
			filters={"parent": ("in", names), "parenttype": RECORD},
			fields=["parent", "setting", "value"],
			order_by="idx asc",
		):
			setting = catalogue.BY_LABEL.get(line.setting)
			if not setting:
				continue
			try:
				values[line.parent][setting.label] = catalogue.kept(setting, line.value)
			except ValueError:
				# A line that was kept before its setting changed: it says nothing until a person corrects it.
				continue
		for line in frappe.get_all(
			DAY_ROW,
			filters={"parent": ("in", names), "parenttype": RECORD},
			fields=["parent", "day", "what", "description"],
			order_by="idx asc",
		):
			if line.day:
				days[line.parent][getdate(line.day)] = (
					OPEN if line.what == OPEN else CLOSED,
					(line.description or "").strip() or None,
				)
	return [
		{
			"level": row.level,
			"target": target,
			"record": row.name,
			"values": values[row.name],
			"days": days[row.name],
		}
		for _rank, row, target in matched
	]


def _warehouses_over(location):
	"""``location`` and the group warehouses it stands under, the nearest first."""
	if not location:
		return []
	edges = frappe.db.get_value("Warehouse", location, ["lft", "rgt"], as_dict=True)
	if not edges or not edges.lft:
		return [location]
	return frappe.get_all(
		"Warehouse",
		filters={"lft": ("<=", edges.lft), "rgt": (">=", edges.rgt)},
		order_by="lft desc",
		pluck="name",
	)
