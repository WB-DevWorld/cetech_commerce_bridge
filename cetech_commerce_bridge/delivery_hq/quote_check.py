# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Does what the store charged for delivery match what Delivery HQ quoted and froze?

The Bridge never prices a delivery. It only compares two amounts that others decided: the
delivery charge on the store's order, and the total in HQ's frozen record. The mismatch words are
the contract's (``ConfirmAnswer.mismatches``). Amounts are compared as decimals in the currency's
minor digits, never as floats.
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

AMOUNT_DIFFERS = "amount_differs"
CURRENCY_DIFFERS = "currency_differs"
NOT_FULLY_PRICED = "not_fully_priced"
# Not one of the contract's mismatch words (in contract 0.2 an unknown quote or record is a 404):
# the Bridge's own word for an order that has no record at HQ.
RECORD_MISSING = "record_missing"
# HQ's quote_status for a fully priced cart; "success" is the shop plugin's own word for the same.
FULLY_PRICED = ("priced", "success")
# Minor digits of the currencies the business sells in; every other currency is taken as 2.
MINOR_DIGITS = {"GHS": 2, "NGN": 2, "USD": 2, "EUR": 2, "GBP": 2, "XOF": 0, "XTS": 2}


def to_amount(value, currency):
	"""``value`` as a Decimal rounded to ``currency``'s minor digits, or None when it is no number."""
	if value is None or value == "":
		return None
	try:
		number = Decimal(str(value))
	except InvalidOperation, ValueError:
		return None
	digits = MINOR_DIGITS.get((currency or "").upper(), 2)
	return number.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def amount_text(value, currency):
	"""The contract's money text: ``"30.00"``. Empty text when ``value`` is no number."""
	amount = to_amount(value, currency)
	return "" if amount is None else format(amount, "f")


def compare(charged, charged_currency, record):
	"""The list of mismatches between a charged amount and HQ's frozen ``record``; empty = they match.

	``record`` is the contract's ``Record`` (or the engine's order snapshot inside it):
	its total is ``package_total_delivery_amount`` and its currency ``currency_code``.
	"""
	if not record:
		return [RECORD_MISSING]
	snapshot = record.get("snapshot") if isinstance(record.get("snapshot"), dict) else record
	quoted_currency = (snapshot.get("currency_code") or "").upper()
	charged_currency = (charged_currency or "").upper()
	mismatches = []
	status = snapshot.get("quote_status")
	if status and status not in FULLY_PRICED:
		mismatches.append(NOT_FULLY_PRICED)
	if quoted_currency and charged_currency and quoted_currency != charged_currency:
		mismatches.append(CURRENCY_DIFFERS)
		return mismatches
	currency = quoted_currency or charged_currency
	quoted = to_amount(snapshot.get("package_total_delivery_amount"), currency)
	paid = to_amount(charged, currency)
	if quoted is None or paid is None or quoted != paid:
		mismatches.append(AMOUNT_DIFFERS)
	return mismatches
