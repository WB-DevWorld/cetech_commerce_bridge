# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The day a Medusa order was promised for, from the delivery choice and when it was paid.

Medusa shows the shopper the rule of each delivery choice and does not look at the clock, so staff
had to work the day out for each order (CETECH_Medusa, STAFF-GUIDE-MOMO-AND-DELIVERY.md, section 4).
The draft Sales Order now carries it as its Delivery Date. The rules are Frank's, of 23 Dec 2026:

- **Same-day**: paid before 3 pm, today; later, the next working day. Where the delivery was free,
  it goes today only when paid before 1 pm.
- **Next-day**: due the day after payment, or two days after when paid after 5 pm (every calendar
  day, Sunday too). If that day has no delivery, the next day that has. So Saturday evening gives
  Monday, and the evening before a holiday the day after it (Delivery Engine issue 285 and
  CETECH_Medusa issue 52, 25 Dec 2026, told to Frank).
- Any other choice (by bus, pick up, the plain Delivery) promises no day: the order's own day, as before.

"Paid" is when the store captured the payment: for manual Mobile Money, when staff confirmed it. A
working day is Monday to Saturday, and not a day without delivery. Medusa holds the holidays and
whether deliveries run on each (Delivery Engine issue 285): each Same-day and Next-day choice on the
order carries ``metadata.cetech_delivery.closed``, the days without delivery from the order's day on,
as they stood when the order was made. An empty list means none. Where the field is missing (an older
Medusa, or one that could not read its list), the company's Default Holiday List in ERPNext counts,
as before. The choice is
known by its name at Medusa, "Same-day ..." or "Next-day ...". Times are this site's.
"""

import re
from datetime import time, timedelta

import frappe
from frappe.utils import convert_utc_to_system_timezone, flt, get_datetime, getdate

SAME_DAY_BEFORE = time(15, 0)
FREE_SAME_DAY_BEFORE = time(13, 0)
NEXT_DAY_UNTIL = time(17, 0)
SUNDAY = 6
# A holiday list longer than this in a row is a mistake, not a holiday.
MOST_DAYS_AWAY = 30


def promised_day(company, methods, paid_at):
	"""The promised day, or None when the delivery choice promises none. ``paid_at`` is in UTC, as a
	Store Order keeps its times; ``methods`` are the order's shipping methods at Medusa."""
	if not paid_at:
		return None
	paid = convert_utc_to_system_timezone(get_datetime(paid_at)).replace(tzinfo=None)
	days = [day for day in (_day_of(company, method, paid) for method in methods or []) if day]
	return max(days) if days else None


def _day_of(company, method, paid):
	name = str(method.get("name") or "").strip().lower()
	day = getdate(paid)
	closed = closed_days(method)
	if re.match(r"same[ -]day\b", name):
		before = SAME_DAY_BEFORE if flt(method.get("total")) else FREE_SAME_DAY_BEFORE
		if paid.time() < before and _works(company, day, closed):
			return day
		return _next_working_day(company, day, closed)
	if re.match(r"next[ -]day\b", name):
		due = day + timedelta(days=1 if paid.time() <= NEXT_DAY_UNTIL else 2)
		return due if _works(company, due, closed) else _next_working_day(company, due, closed)
	return None


def closed_days(method):
	"""The days without delivery that Medusa put on the choice, or None when it put none there.
	An empty list is Medusa saying there are none, and is kept apart from a missing field."""
	metadata = method.get("metadata")
	delivery = metadata.get("cetech_delivery") if isinstance(metadata, dict) else None
	closed = delivery.get("closed") if isinstance(delivery, dict) else None
	if not isinstance(closed, list):
		return None
	days = set()
	for entry in closed:
		try:
			days.add(getdate(entry.get("date")) if isinstance(entry, dict) and entry.get("date") else None)
		except Exception:
			continue
	days.discard(None)
	# A list with entries but no day in them is not Medusa's holiday list (its staging once sent
	# the weekly day off as closed: ["sunday"]), so it counts as missing.
	return days if days or not closed else None


def _next_working_day(company, day, closed=None):
	for _count in range(MOST_DAYS_AWAY):
		day += timedelta(days=1)
		if _works(company, day, closed):
			break
	return day


def _works(company, day, closed=None):
	if day.weekday() == SUNDAY:
		return False
	if closed is not None:
		return day not in closed
	holidays = frappe.get_cached_value("Company", company, "default_holiday_list")
	return not (
		holidays and frappe.db.exists("Holiday", {"parent": holidays, "holiday_date": day, "weekly_off": 0})
	)
