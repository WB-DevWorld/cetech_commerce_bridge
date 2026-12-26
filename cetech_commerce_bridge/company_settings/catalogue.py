# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The list of settings a company keeps, and each kind of value.

One line here is one setting. Whatever is on this list can be chosen for a whole company and kept
differently for one storefront, location, market or country (`company_settings/__init__.py`), and
is shown on the page Company Settings, with no other code to write for it. So a new setting is one
`Setting(...)` below, its label in the Select of `Bridge Setting Value`, and the place in the store
app that asks for its value.

Every setting has a **built-in** value: what the store app did before anybody chose. A company that
has written nothing gets that, so adding a setting here changes nothing anywhere.

Closed days are not on this list. They are kept day by day (`Bridge Closed Day`), so that a lower
level adds one day or opens one without copying the company's days.
"""

from dataclasses import dataclass
from datetime import time

from frappe import _

TIME = "time"
WEEKDAYS = "weekdays"
NUMBER = "number"
YES_NO = "yes_no"

# As kept, in the order of a week. Python's ``date.weekday()`` counts from Monday as 0.
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
YES, NO = "Yes", "No"

DELIVERY = "Delivery Days and Times"
# One sentence under a group's heading on the page.
GROUP_ABOUT = {
	DELIVERY: (
		"ERPNext works out the day promised to a customer with these. They never stop a customer ordering "
		'or paying. The shops still show these rules in fixed words of their own, such as "paid before '
		"3:00 pm\". So agree a change with the shop's team before you make it here: until the shop's words "
		"follow, the customer reads one day and ERPNext counts another, and the draft order says so."
	),
}


@dataclass(frozen=True)
class Setting:
	key: str
	# As on screen, and as the Select of Bridge Setting Value keeps it.
	label: str
	kind: str
	# What the store app did before anybody chose, as it would be kept.
	built_in: str
	group: str
	about: str
	# True for what a place can or cannot do, as against what it chooses: the value written for the
	# location the goods leave from then counts as well as the winner's (`company_settings.Rules`).
	location_counts: bool = False


SETTINGS = (
	Setting(
		"delivery_days",
		"Days of the Week with Delivery",
		WEEKDAYS,
		"Mon, Tue, Wed, Thu, Fri, Sat",
		DELIVERY,
		"A day of the week that is left out is passed over when the day promised to a customer is worked out.",
		location_counts=True,
	),
	Setting(
		"same_day_until",
		"Same-day Delivery: Paid Before",
		TIME,
		"15:00",
		DELIVERY,
		"An order with a Same-day delivery choice that is paid before this time is promised for the same day. Paid later, it is promised for the next day with delivery.",
	),
	Setting(
		"free_same_day_until",
		"Same-day Delivery That Was Free: Paid Before",
		TIME,
		"13:00",
		DELIVERY,
		"The same, for an order whose Same-day delivery cost the customer nothing.",
	),
	Setting(
		"next_day_until",
		"Next-day Delivery: Paid By",
		TIME,
		"17:00",
		DELIVERY,
		"An order with a Next-day delivery choice that is paid by this time is promised for the day after. Paid later, it is promised for the day after that.",
	),
)

BY_KEY = {setting.key: setting for setting in SETTINGS}
BY_LABEL = {setting.label: setting for setting in SETTINGS}


def setting(key_or_label):
	"""The setting with this key or this label, or None."""
	return BY_KEY.get(key_or_label) or BY_LABEL.get(key_or_label)


def kept(setting, raw):
	"""``raw`` as this setting is kept, or a ``ValueError`` that says what to type instead."""
	text = str(raw if raw is not None else "").strip()
	if not text:
		raise ValueError(_("{0} has no value. Type one, or remove the line.").format(_(setting.label)))
	if setting.kind == TIME:
		return _kept_time(setting, text)
	if setting.kind == WEEKDAYS:
		return _kept_weekdays(setting, text)
	if setting.kind == NUMBER:
		if not text.isdigit():
			raise ValueError(
				_("{0} needs a whole number, such as 7. It has: {1}").format(_(setting.label), text)
			)
		return str(int(text))
	if setting.kind == YES_NO:
		for word in (YES, NO):
			if text.lower() in (word.lower(), "1" if word == YES else "0"):
				return word
		raise ValueError(_("{0} needs Yes or No. It has: {1}").format(_(setting.label), text))
	return text


def _kept_time(setting, text):
	parts = text.split(":")
	if len(parts) in (2, 3) and all(part.isdigit() for part in parts):
		hour, minute = int(parts[0]), int(parts[1])
		if hour < 24 and minute < 60:
			return f"{hour:02d}:{minute:02d}"
	raise ValueError(
		_("{0} needs a time of day by the 24-hour clock, such as 15:00 for 3 pm. It has: {1}").format(
			_(setting.label), text
		)
	)


def _kept_weekdays(setting, text):
	wanted = {part.strip().lower()[:3] for part in text.replace(";", ",").split(",") if part.strip()}
	unknown = wanted - {day.lower() for day in DAYS}
	if unknown or not wanted:
		raise ValueError(
			_("{0} needs days of the week, such as Mon, Tue, Wed. It has: {1}").format(_(setting.label), text)
		)
	return ", ".join(day for day in DAYS if day.lower() in wanted)


def value_of(setting, kept_value):
	"""A kept value as the code uses it: a time of day, the numbers of the weekdays (Monday is 0), a
	whole number, or true or false."""
	if setting.kind == TIME:
		hour, minute = (int(part) for part in kept_value.split(":")[:2])
		return time(hour, minute)
	if setting.kind == WEEKDAYS:
		return tuple(index for index, day in enumerate(DAYS) if day in _days_in(kept_value))
	if setting.kind == NUMBER:
		return int(kept_value)
	if setting.kind == YES_NO:
		return kept_value == YES
	return kept_value


def in_words(setting, kept_value):
	"""A kept value as a person reads it: "3:00 pm", "Monday to Saturday", "7", "Yes"."""
	if setting.kind == TIME:
		return clock(value_of(setting, kept_value))
	if setting.kind == WEEKDAYS:
		return days_in_words(value_of(setting, kept_value))
	if setting.kind == YES_NO:
		return _(kept_value)
	return kept_value


def clock(moment):
	"""A time of day by the 12-hour clock: 3:00 pm, 12:00 noon, 12:00 midnight."""
	if (moment.hour, moment.minute) == (12, 0):
		return _("12:00 noon")
	if (moment.hour, moment.minute) == (0, 0):
		return _("12:00 midnight")
	hour = moment.hour % 12 or 12
	return _("{0}:{1} {2}").format(hour, f"{moment.minute:02d}", _("am") if moment.hour < 12 else _("pm"))


def days_in_words(numbers):
	"""Weekdays in words: "Every day", "Monday to Saturday", "Monday, Wednesday and Friday"."""
	numbers = sorted(set(numbers))
	names = [_(DAY_NAMES[number]) for number in numbers]
	if len(numbers) == 7:
		return _("Every day")
	if len(numbers) > 2 and numbers == list(range(numbers[0], numbers[-1] + 1)):
		return _("{0} to {1}").format(names[0], names[-1])
	if len(names) == 1:
		return names[0]
	return _("{0} and {1}").format(", ".join(names[:-1]), names[-1])


def _days_in(kept_value):
	return {part.strip() for part in kept_value.split(",")}
