# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The addresses on a shop's order as ERPNext Addresses of its customer, for both kinds of shop.

An address that the customer has already is used again, so that the tenth order does not write the tenth copy.
It has to be the same address in everything that a driver reads: the person, the street, the second line, the
town, the region, the country, the postcode and the phone number. In much of Ghana a street is the name of a
quarter ("Adum"), and one customer orders for several people there: until 28 Dec 2026 the second person's
parcel took over the first one's phone number and house. And until 31 Dec 2026 a customer who had chosen the
wrong region once kept it on every later order, however right that one was.

An address needs a street and a town in ERPNext. Where the customer left one of them empty, the address is
kept all the same and says so in its place: without it the Sales Order and the Delivery Note had no town and
no phone number either, and a parcel for somebody else was given the address of whoever paid. With neither of
the two there is nothing to send to, and no address is made.
"""

import frappe
from frappe import _

from cetech_commerce_bridge import customer_details, ghana_regions

# ERPNext names an Address after its title and its kind, in 140 characters.
TITLE = 120


def keep(customer, block, kind, order):
	"""The ERPNext Address of the customer for one address of a shop's order, or None where it names no place.

	``block``: the address as the shop wrote it, WooCommerce's or Medusa's. ``kind``: Billing or Shipping."""
	values = read(customer, block, kind, order)
	return (_the_same(customer, values) or _new(customer, order, values)) if values else None


def find(customer, block, kind, order):
	"""The Address that ``keep`` made or took for this address of a shop's order, or None. Makes none."""
	values = read(customer, block, kind, order)
	return _the_same(customer, values) if values else None


def read(customer, block, kind, order):
	"""What a driver reads of one address of a shop's order, as the fields of an ERPNext Address, or None where
	it names no place."""
	block = block or {}
	street, town = _plain(block.get("address_1"), 240), _plain(block.get("city"))
	if not _country(block) or not (street or town):
		return None
	return {
		"address_type": kind,
		"address_title": customer_details.name(person(block) or order.customer_name, TITLE)
		or customer[:TITLE],
		"address_line1": street or _("No street given"),
		"address_line2": _plain(block.get("address_2"), 240),
		"city": town or _("No town given"),
		"state": _plain(ghana_regions.name_of(block)),
		"country": _country(block),
		"pincode": _plain(block.get("postcode") or block.get("postal_code")),
		# A checkout asks for one phone number, the buyer's. It is the only one there is for a parcel to
		# somebody else, too. Of two numbers in one box ERPNext's address holds the first; the Contact has both.
		"phone": customer_details.phone(block.get("phone")) or customer_details.phone(order.customer_phone),
	}


def person(block):
	"""Who an address of a shop's order is for: the person, else their company, or None."""
	name = " ".join(str(part).strip() for part in (block.get("first_name"), block.get("last_name")) if part)
	return _plain(name or block.get("company"))


def _the_same(customer, values):
	# The region apart: an older Address may have it as a code.
	fields = [field for field in values if field != "state"]
	same = " and ".join(f"ifnull(address.`{field}`, '') = %({field})s" for field in fields)
	found = frappe.db.sql(
		f"""select address.name, address.state, address.country from `tabAddress` address
		join `tabDynamic Link` link on link.parent = address.name and link.parenttype = 'Address'
		where link.link_doctype = 'Customer' and link.link_name = %(customer)s and address.disabled = 0
			and {same}
		order by address.creation""",
		{"customer": customer, **{field: value or "" for field, value in values.items()}},
		as_dict=True,
	)
	region = (values["state"] or "").casefold()
	for address in found:
		if ghana_regions.on_address(address.state, address.country).casefold() == region:
			return address.name
	return None


def _new(customer, order, values):
	address = frappe.get_doc(
		{
			"doctype": "Address",
			**values,
			"email_id": order.customer_email if values["address_type"] == "Billing" else None,
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	)
	address.flags.ignore_permissions = True
	address.insert()
	return address.name


def _country(block):
	code = str(block.get("country") or block.get("country_code") or "").strip().lower()
	return frappe.db.get_value("Country", {"code": code}, "name") if code else None


def _plain(value, most=140):
	return str(value or "").strip()[:most].strip() or None
