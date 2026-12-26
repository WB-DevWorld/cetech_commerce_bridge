# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a shop that follows ERPNext is given: the company's delivery days and times, worked out for it.

The owner, 26 Dec 2026: a shop that is not connected to ERPNext is changed by its own admins; for a
shop that is connected, the ERPNext admins have the final say. So a connected shop does not keep
days and times of its own beside ERPNext's. It is given ERPNext's, and it is given the finished
result: the shop never learns the levels or who wins among them, which `company_settings.Rules`
works out here (all teams, Delivery Engine issue 285, 26 Dec 2026).

**None of this ever stops a customer ordering or paying.** It says when goods are delivered, and a
shop uses it for the day it promises and for which delivery choices it shows. The shop's side of
that rule is written in `docs/COMPANY_SETTINGS_FOR_SHOPS.md`, which is the contract.

**The document**, one for each company that sells in a store::

    {
      "version": 1,
      "company": "<the company's name in ERPNext; for a Medusa store its short word there>",
      "as_of": "2026-12-26T18:40:00Z",
      "shop": "<the key of the reader's own entry>",
      "channels": {
        "*": { the whole set for the company, with no exception of any place },
        "<a shop>": { the whole set for that shop }
      }
    }

A whole set::

    "timezone": "Africa/Accra",
    "closed_weekdays": ["sunday"],
    "closed": [{"date": "2027-01-01", "name": "New Year's Day"}],
    "open": [{"date": "2027-03-06", "name": "We deliver"}],
    "same_day": {"order_by": "15:00", "free_before": "13:00", "counted_from": "payment", "included": false},
    "next_day": {"order_by": "17:00", "counted_from": "payment", "included": true},
    "countries": {"TG": { the whole set for an order sent to that country }}

- ``closed``: the days without delivery from today for `DAYS_AHEAD` days, apart from the days of the
  week in ``closed_weekdays``. For a shop that follows ERPNext they are final. A day's ``name`` is
  what staff wrote for it on the page, or the holiday's name in ERPNext's list: a shop may show it.
- ``open``: the days ERPNext itself keeps open, although a holiday list or the day of the week
  would close them. The shop's own admin does not close them.
- ``included``: whether the minute named still counts. Same-day is paid *before* the minute,
  Next-day *by* it, the whole minute.
- ``countries``: left out unless something differs for a country.

A shop's entry is always whole: the company's values are already worked into it, so a reader never
joins it with ``"*"``.

**Who is given what.** A WooCommerce shop reads its document at `read`, with a login of its own
that has one role and may read nothing else; the key says who asks, and nothing in the address
names a shop or a company. Off until the box on its Store Connection is ticked. A Medusa store holds
several shops and is paid for several companies, so it has one document for each company, with one
entry for each Medusa sales channel (`for_store`); those are sent, not read
(`medusa/delivery_settings.py`), under a box of their own on the Store Connection.
"""

from datetime import UTC, datetime, timedelta, timezone

import frappe
from frappe import _
from frappe.utils import cint, get_system_timezone, getdate, nowdate

from cetech_commerce_bridge import company_settings
from cetech_commerce_bridge.company_settings import BY_A_PLACE, BY_WEEKDAY, COUNTRY, RECORD
from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.store_kinds import MEDUSA, WOOCOMMERCE, kind_of

VERSION = 1
# ``closed`` and ``open`` cover today and this many days after it.
DAYS_AHEAD = 60
EVERY_SHOP = "*"
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

CONNECTION = "Bridge Store Connection"
CHANNEL_ROW = "Bridge Medusa Channel"
SELLER_ROW = "Bridge Medusa Seller"
ROLE = "Company Settings Reader"
SWITCH = "give_company_settings"
LOGIN = "company_settings_reader"
# A Medusa store's own box: it is sent its documents (medusa/delivery_settings.py).
SENDING = "send_delivery_settings"


def whole_set(rules, today=None):
	"""Everything a shop is given for one case, without ``countries``."""
	today = getdate(today or nowdate())
	closed, kept_open = [], []
	for count in range(DAYS_AHEAD + 1):
		day = rules.day(today + timedelta(days=count))
		if day.open and day.why == BY_A_PLACE:
			kept_open.append({"date": str(day.day), "name": day.description or "Delivery on this day"})
		elif not day.open and day.why != BY_WEEKDAY:
			closed.append({"date": str(day.day), "name": day.description or "No delivery on this day"})
	return {
		"timezone": get_system_timezone(),
		"closed_weekdays": [WEEKDAYS[number] for number in rules.weekdays_without_delivery()],
		"closed": closed,
		"open": kept_open,
		"same_day": {
			"order_by": _hour(rules.value("same_day_until")),
			"free_before": _hour(rules.value("free_same_day_until")),
			"counted_from": "payment",
			"included": False,
		},
		"next_day": {
			"order_by": _hour(rules.value("next_day_until")),
			"counted_from": "payment",
			"included": True,
		},
	}


def entry(company, today=None, **where):
	"""A shop's whole set, with the countries where something differs from it."""
	found = whole_set(company_settings.rules(company, **where), today)
	countries = {}
	for country in _countries_with_an_exception(company):
		code = (frappe.db.get_value("Country", country, "code") or "").upper()
		there = whole_set(company_settings.rules(company, **{**where, "country": country}), today)
		if code and there != found:
			countries[code] = there
	if countries:
		found["countries"] = countries
	return found


def document(company, shops, today=None, now=None, shop=None):
	"""One company's document. ``shops``: ``{key: {storefront, location, market}}``, each a shop's
	case; ``shop``: the key of the reader's own entry, where one shop reads."""
	found = {
		"version": VERSION,
		"company": company,
		"as_of": _moment(now),
		"channels": {EVERY_SHOP: entry(company, today)},
	}
	if shop:
		found["shop"] = shop
	for key, where in shops.items():
		found["channels"][key] = entry(company, today, **where)
	return found


def for_store(store, today=None, now=None):
	"""The documents of one store, one for each company that sells in it; none when the store has no
	Company for Orders yet. A shop that is one store has one, with one entry under the store's own
	name. A Medusa store has an entry for each of its Medusa sales channels."""
	connection = frappe.db.get_value(
		CONNECTION, store, ["name", "sales_channel", "market", "several_sellers"], as_dict=True
	)
	if not connection:
		return []
	company, warehouse = store_values(store, ["order_company", "order_warehouse"])
	if kind_of(store) != MEDUSA:
		if not company:
			return []
		where = {"storefront": connection.sales_channel, "location": warehouse, "market": connection.market}
		return [document(company, {store: where}, today, now, shop=store)]
	lines = {
		(row.medusa_sales_channel or "").strip(): row.sales_channel
		for row in frappe.get_all(
			CHANNEL_ROW,
			filters={"parent": store, "parenttype": CONNECTION},
			fields=["medusa_sales_channel", "sales_channel"],
			order_by="idx desc",
		)
	}
	lines.pop("", None)
	shops = {}
	if cint(connection.several_sellers):
		# Who sells in which shop, and where its goods leave from (medusa/sellers.py).
		for row in frappe.get_all(
			SELLER_ROW,
			filters={"parent": store, "parenttype": CONNECTION},
			fields=["medusa_sales_channel", "company", "warehouse"],
			order_by="idx asc",
		):
			channel = (row.medusa_sales_channel or "").strip()
			if channel and row.company:
				# A company may have several lines for one shop, one for each price list: the first counts.
				shops.setdefault(row.company, {}).setdefault(
					channel,
					{
						"storefront": lines.get(channel) or connection.sales_channel,
						"location": row.warehouse or warehouse,
						"market": connection.market,
					},
				)
	elif company:
		shops[company] = {
			channel: {"storefront": storefront, "location": warehouse, "market": connection.market}
			for channel, storefront in sorted(lines.items())
		}
	return [document(seller, shops[seller], today, now) for seller in sorted(shops)]


@frappe.whitelist(methods=["GET"])
def read():
	"""The door: the document of the shop whose login asks. Nothing in the request names a shop."""
	[found] = for_store(_store_of_the_login()) or [None]
	if not found:
		frappe.throw(
			_("This shop has no Company for Orders yet, so it has no days and times."), frappe.PermissionError
		)
	return found


def shops_of(storefront):
	"""The stores that sell as this storefront (Sales Channel), for the page Company Settings: each as
	``{store, kind, reads}``, where ``reads`` says that the store is given its days and times: a
	WooCommerce shop reads its document at the door, and a Medusa store is sent its documents."""
	stores = set(frappe.get_all(CONNECTION, filters={"sales_channel": storefront}, pluck="name"))
	stores.update(
		frappe.get_all(
			CHANNEL_ROW, filters={"sales_channel": storefront, "parenttype": CONNECTION}, pluck="parent"
		)
	)
	found = []
	for store in sorted(stores):
		# A store of any other kind is taken as a WooCommerce store (`store_kinds`).
		kind = MEDUSA if kind_of(store) == MEDUSA else WOOCOMMERCE
		box = SENDING if kind == MEDUSA else SWITCH
		found.append(
			{"store": store, "kind": kind, "reads": bool(cint(frappe.db.get_value(CONNECTION, store, box)))}
		)
	return found


def check_connection(connection):
	"""Store Connection, on save: the door needs the login it lets in, and a login is one shop's.
	Only while the box is ticked: a connection that gives nothing is never held up."""
	if not cint(connection.get(SWITCH)):
		return
	if connection.get("store_kind") == MEDUSA:
		frappe.throw(
			_(
				"A Medusa store does not read the company's delivery days and times: it is sent them, under Send the Company's Delivery Days and Times to This Store. Untick Let This Shop Read the Company's Delivery Days and Times."
			),
			frappe.ValidationError,
		)
	login = connection.get(LOGIN)
	if not login:
		frappe.throw(
			_(
				"Choose The Shop's Login for Reading Them, or untick Let This Shop Read the Company's Delivery Days and Times."
			),
			frappe.ValidationError,
		)
	if ROLE not in frappe.get_roles(login):
		frappe.throw(
			_("{0} does not have the role {1}. Give it that role, and no role that opens ERPNext.").format(
				login, ROLE
			),
			frappe.ValidationError,
		)
	if frappe.db.get_value("User", login, "user_type") != "Website User":
		frappe.throw(
			_(
				"{0} can open ERPNext's desk. A shop's login must not: its key leaves this office. Use a login that has only the role {1}."
			).format(login, ROLE),
			frappe.ValidationError,
		)
	other = frappe.db.get_value(
		CONNECTION, {LOGIN: login, SWITCH: 1, "name": ("!=", connection.name)}, "name"
	)
	if other:
		frappe.throw(
			_(
				"{0} already reads the days and times of {1}. Give each shop its own login, so that no shop is given another shop's."
			).format(login, other),
			frappe.ValidationError,
		)


def ensure_role():
	"""The role the shop's login has, and nothing else: it may read its own document here and no record."""
	if not frappe.db.exists("Role", ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 0}).insert(
			ignore_permissions=True
		)


def _store_of_the_login():
	"""The store this login reads for, with its box ticked. Anybody else is turned away."""
	user = frappe.session.user
	if user == "Guest" or ROLE not in frappe.get_roles(user):
		frappe.throw(
			_("This login may not read a company's delivery days and times."), frappe.PermissionError
		)
	store = frappe.db.get_value(CONNECTION, {LOGIN: user, SWITCH: 1}, "name")
	if not store:
		frappe.throw(
			_("Reading the company's delivery days and times is not switched on for this shop."),
			frappe.PermissionError,
		)
	return store


def _countries_with_an_exception(company):
	return sorted(
		country
		for country in frappe.get_all(
			RECORD, filters={"company": company, "level": COUNTRY, "enabled": 1}, pluck="country"
		)
		if country
	)


def _hour(value):
	return value.strftime("%H:%M")


def _moment(now=None):
	now = now or datetime.now(UTC)
	return now.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
