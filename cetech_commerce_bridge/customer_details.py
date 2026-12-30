# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a customer typed about themselves at a shop's checkout, in the form that ERPNext takes.

A shop's checkout takes more than ERPNext does. Two phone numbers in one box ("0244123456/0200123456"), an
email address with a full stop at the wrong place, a name with "<3" in it: ERPNext refuses to save each of
them, and the order it stands on has done nothing wrong. So ERPNext's records get what they can hold, and the
Store Order keeps the phone number and the name as they were typed.

An email address that ERPNext refuses is left out, not mended: nobody knows what the customer meant, and a
wrong guess would send their order's messages to a stranger. The draft Sales Order says how it was typed.
"""

import re

from frappe import _
from frappe.utils import validate_email_address, validate_phone_number

# ERPNext holds 140 characters in a name, and names a Contact after the person and the Customer together.
CUSTOMER_NAME = 90
PERSON_NAME = 45
# Frappe takes a phone number of up to 20 characters; the longest number in the world has 15 figures.
FIGURES = range(5, 16)
_BETWEEN = re.compile(r"[/,;|&\r\n]+")
_NOT_IN_A_NUMBER = re.compile(r"[^0-9 +\-.*#()]+")


def email(value):
	"""The email address, or None where ERPNext would refuse it."""
	address = str(value or "").strip().lower()
	return address if address and validate_email_address(address) else None


def email_as_typed(value):
	"""An email address that ERPNext refuses, as the customer typed it, or None where there is none."""
	typed = str(value or "").strip()
	return typed[:140] if typed and not email(typed) else None


def mistyped_words(record):
	"""For the draft Sales Order: the email address on a shop's order as it was typed, where ERPNext refuses it,
	or None. Plain text."""
	typed = email_as_typed(typed_email(record))
	return typed and _(
		'the email address as the customer typed it, "{0}", which ERPNext does not take: ask the customer for the right one'
	).format(typed)


def typed_email(record):
	"""The email address on a shop's order as it was typed: Medusa has it on the order, WooCommerce beside the
	billing address."""
	return record.get("email") or (record.get("billing") or {}).get("email")


def phones(value):
	"""The phone numbers in what a customer typed, each as ERPNext takes it, in their order."""
	typed = str(value or "")
	# Somebody may write one number with commas in it (024,412,3456): then no part of it is a number.
	found = [_a_number(part) for part in _BETWEEN.split(typed)]
	return list(dict.fromkeys(filter(None, found))) or list(filter(None, [_a_number(typed)]))


def _a_number(text):
	number = " ".join(re.sub(r"\(\s*\)", " ", _NOT_IN_A_NUMBER.sub(" ", text)).split())
	if len(re.sub(r"\D", "", number)) not in FIGURES:
		return None
	return number if validate_phone_number(number) else re.sub(r"[^0-9+]", "", number)


def phone(value):
	"""The first phone number in what a customer typed, or None."""
	return next(iter(phones(value)), None)


def name(value, most=140):
	"""A name that ERPNext can call a record by: without angle brackets, on one line, not too long."""
	return " ".join(re.sub(r"[<>]+", " ", str(value or "")).split())[:most].strip() or None


def contact(customer, person, email_address, typed_phone):
	"""The values of a new Contact of a Customer: ``person`` is the first name, or first and last name."""
	first, last = (*person, None)[:2] if isinstance(person, tuple) else (person, None)
	first, last = name(first), name(last)
	if len(f"{first or ''} {last or ''}") > PERSON_NAME:
		first, last = name(f"{first or ''} {last or ''}", PERSON_NAME), None
	values = {
		"doctype": "Contact",
		"first_name": first or last or name(email_address, PERSON_NAME) or customer[:PERSON_NAME],
		"last_name": last if first else None,
		"links": [{"link_doctype": "Customer", "link_name": customer}],
	}
	if email_address:
		values["email_ids"] = [{"email_id": email_address, "is_primary": 1}]
	if numbers := phones(typed_phone):
		values["phone_nos"] = [
			{"phone": number, "is_primary_phone": int(place == 0)} for place, number in enumerate(numbers)
		]
	return values
