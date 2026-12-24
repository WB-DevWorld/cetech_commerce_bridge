# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The one place that calls Paystack. It asks one question: what became of the payment with this reference?

Paystack has no key that may only read, so this file is kept small: one way to call, always a GET, to one
fixed address. It takes no payment, makes no refund and changes nothing. It never follows a redirect, so
the key goes to Paystack and nowhere else, and it never reads a long answer. Neither the key nor the
answer is logged.

https://paystack.com/docs/api/transaction/#verify
"""

import json
from urllib.parse import quote

import frappe
import requests
from frappe import _

ADDRESS = "https://api.paystack.co/transaction/verify/"
TIMEOUT = 10
LONGEST_ANSWER = 256 * 1024
KEY_FIELD = "paystack_secret_key"


class PaystackUnavailable(Exception):
	"""No usable answer: nothing is known about the payment, and it is asked about again later."""


class PaystackKeyRefused(PaystackUnavailable):
	"""Paystack does not take the key."""


def verify(connection, reference):
	"""What Paystack holds for ``reference``: status, amount, currency, paid on and whether it was a test.

	None when it holds no such payment. Who paid, with which card and from where is dropped here.
	"""
	reference = str(reference or "").strip()
	# A dot or two alone would name another address of Paystack's.
	if not reference.strip("."):
		return None
	key = frappe.get_doc("Bridge Store Connection", connection).get_password(KEY_FIELD, raise_exception=False)
	if not key:
		raise PaystackKeyRefused(_("The Store Connection holds no Paystack key."))
	status, answer = _get(ADDRESS + quote(reference, safe=""), key)
	if status in (401, 403):
		raise PaystackKeyRefused(_("Paystack does not take the key on the Store Connection."))
	if status == 404 or (status == 400 and _not_found(answer)):
		return None
	data = answer.get("data")
	if status != 200 or answer.get("status") is not True or not isinstance(data, dict):
		raise PaystackUnavailable(_("Paystack gave no usable answer ({0}).").format(status))
	if str(data.get("reference") or "") != reference:
		raise PaystackUnavailable(_("Paystack answered about another payment."))
	return {
		"status": str(data.get("status") or "").lower(),
		# Paystack counts in the smallest coin: 100 is one cedi.
		"amount": _whole(data.get("amount")),
		"requested_amount": _whole(data.get("requested_amount")),
		"currency": str(data.get("currency") or "").upper(),
		"test": data.get("domain") != "live",
	}


def _get(url, key):
	try:
		with requests.request(
			"GET",
			url,
			headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
			timeout=TIMEOUT,
			allow_redirects=False,
			stream=True,
		) as response:
			body = b""
			for chunk in response.iter_content(16 * 1024):
				body += chunk
				if len(body) > LONGEST_ANSWER:
					raise PaystackUnavailable(_("Paystack's answer was too long."))
			status = response.status_code
	except requests.RequestException:
		raise PaystackUnavailable(_("Paystack could not be reached.")) from None
	try:
		answer = json.loads(body) if body else {}
	except ValueError:
		answer = {}
	return status, answer if isinstance(answer, dict) else {}


def _not_found(answer):
	return (
		answer.get("code") == "transaction_not_found"
		or "not found" in str(answer.get("message") or "").lower()
	)


def _whole(value):
	return value if isinstance(value, int) and not isinstance(value, bool) else None
