# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order that goes to another country says so, before it is packed.

A shop may sell to several countries. The page of its order gave the street, the town and a state as the shop
writes it ("Oakland, CA"), without the postcode or the country, and called every order "delivered to the
customer". Whoever packs or checks an order for another country has other work with it, so the order's page,
the line over ERPNext's forms and the list of orders to pack name the country.

"Another country" is one that is not the country of the company whose Sales Order it is (ERPNext's Company).
Reading only, from the shop's own record of the order; nothing is said where either of the two is not known.
"""

import frappe

from cetech_commerce_bridge import collection
from cetech_commerce_bridge.one_page import once_a_page


def address_of(record):
	"""Where the shop's record of an order says that it goes: the delivery address, else the customer's own."""
	address = record.get("shipping_address") or record.get("shipping") or {}
	if any(address.get(key) for key in ("address_1", "city")):
		return address
	return record.get("billing_address") or record.get("billing") or {}


def country_of(address):
	"""The name of an address's country in ERPNext, or None. A shop writes its code of two letters."""
	code = str(address.get("country") or address.get("country_code") or "").strip().lower()
	return _named(code) if code else None


@once_a_page
def _named(code):
	return frappe.db.get_value("Country", {"code": code}, "name") or None


def country(order, company):
	"""The country that an order is sent to, where it is not the company's own, or None."""
	if not company:
		return None
	there = country_of(address_of(collection._record(order)))
	here = frappe.get_cached_value("Company", company, "country")
	return there if there and here and there != here else None
