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
  CETECH_Medusa issue 52, 25 Dec 2026, told to Frank). "By 5 pm" is the whole minute, as the shops
  count it and as a receipt shows it: 5:00:59 pm is in time, 5:01:00 pm is late.
- Any other choice (by bus, pick up, the plain Delivery) promises no day: the order's own day, as before.

"Paid" is when the store captured the payment: for manual Mobile Money, when staff confirmed it. The
choice is known by its name at Medusa, "Same-day ..." or "Next-day ...". Times are this site's.

Medusa holds the holidays of its shops and whether deliveries run on each (Delivery Engine issue 285,
all teams, 25 Dec 2026): each Same-day and Next-day choice on the order carries
``metadata.cetech_delivery.closed``, the days without delivery from the order's day on, as they stood
when the order was made: each as ``{"date": "YYYY-MM-DD", "name": ...}`` or as the plain date, the
two forms the shops read (CETECH storefront team, 26 Dec 2026). An empty list means none. Those days
are closed, and so are the days of the company's Default Holiday List in ERPNext: for a shop that is
connected to ERPNext the ERPNext admins have the final say (the owner, 26 Dec 2026), so the shop's
list adds days and never opens one that ERPNext closes. Until that day the shop's list stood in for
ERPNext's. A day is kept open against either list on the page Company Settings.

The three times and the days with delivery are the company's settings (`company_settings/`, the
owner, 26 Dec 2026): 3 pm, 1 pm, 5 pm, and Monday to Saturday without the days in the company's
Default Holiday List, until a person chooses otherwise for the whole company or for the order's
storefront, the location its goods leave from, its market or the customer's country.
"""

import re
from datetime import date, timedelta

from frappe.utils import convert_utc_to_system_timezone, flt, get_datetime, getdate

from cetech_commerce_bridge import company_settings

# A run of closed days longer than this is a mistake, not a holiday.
MOST_DAYS_AWAY = 30
# A closed day as the plain date.
PLAIN_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def promised_day(company, methods, paid_at, storefront=None, location=None, market=None, country=None):
	"""The promised day, or None when the delivery choice promises none. ``paid_at`` is in UTC, as a
	Store Order keeps its times; ``methods`` are the order's shipping methods at Medusa. The order's
	storefront (its Sales Channel), location (its warehouse), market and the customer's country choose
	which of the company's settings hold for it; each may be left out."""
	if not paid_at:
		return None
	paid = convert_utc_to_system_timezone(get_datetime(paid_at)).replace(tzinfo=None)
	rules = company_settings.rules(
		company, storefront=storefront, location=location, market=market, country=country
	)
	days = [day for day in (_day_of(rules, method, paid) for method in methods or []) if day]
	return max(days) if days else None


def told_day(methods, paid_at):
	"""The day the shop's own words gave the customer, or None when the delivery choice promises none:
	the usual times and days of the week, which the shops show as fixed words, and the shop's own
	closed days where the order carries them. Where `promised_day` is later than this, a setting, a
	closed day or the holiday list in ERPNext moved it, and the customer has not read that anywhere
	(asked for by the Medusa team, Delivery Engine issue 285, 26 Dec 2026)."""
	if not paid_at:
		return None
	paid = convert_utc_to_system_timezone(get_datetime(paid_at)).replace(tzinfo=None)
	usual = company_settings.usual()
	days = [
		day
		for day in (_day_of(usual, method, paid, closed_days(method) or set()) for method in methods or [])
		if day
	]
	return max(days) if days else None


def _day_of(rules, method, paid, closed=None):
	"""``closed``: the shop's own closed days; left out, they are read from the choice itself."""
	name = str(method.get("name") or "").strip().lower()
	day = getdate(paid)
	if closed is None:
		closed = closed_days(method)
	if re.match(r"same[ -]day\b", name):
		before = rules.value("same_day_until" if flt(method.get("total")) else "free_same_day_until")
		if paid.time() < before and rules.works(day, closed):
			return day
		return company_settings.next_day_with_delivery(rules, day, MOST_DAYS_AWAY, closed)
	if re.match(r"next[ -]day\b", name):
		# By the whole minute: seconds into the minute named are still in time.
		minute = paid.time().replace(second=0, microsecond=0)
		due = day + timedelta(days=1 if minute <= rules.value("next_day_until") else 2)
		if rules.works(due, closed):
			return due
		return company_settings.next_day_with_delivery(rules, due, MOST_DAYS_AWAY, closed)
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
		if isinstance(entry, dict):
			try:
				days.add(getdate(entry.get("date")) if entry.get("date") else None)
			except Exception:
				continue
		elif isinstance(entry, str) and PLAIN_DAY.fullmatch(entry.strip()):
			# Read strictly: a word such as "sunday" is no date, though a looser reader makes one of it.
			try:
				days.add(date.fromisoformat(entry.strip()))
			except ValueError:
				continue
	days.discard(None)
	# A list with entries but no day in them is not Medusa's holiday list (its staging once sent
	# the weekly day off as closed: ["sunday"]), so it counts as missing.
	return days if days or not closed else None
