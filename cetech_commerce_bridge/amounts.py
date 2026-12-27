# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""How many decimals an amount has in its currency (ISO 4217).

A shop cannot charge half a CFA franc. An amount worked out here (a percentage off, a tax added) is
rounded to what the currency has, so that the figure sent is the figure the shop charges.
"""

from frappe.utils import flt

USUAL_DIGITS = 2
# Every other currency in the ISO 4217 list that is money in a pocket has two.
DIGITS = {
	**dict.fromkeys(
		(
			*("BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG"),
			*("RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"),
		),
		0,
	),
	**dict.fromkeys(("BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"), 3),
}


def digits_of(currency):
	return DIGITS.get((currency or "").upper(), USUAL_DIGITS)


def in_currency(amount, currency):
	"""``amount`` rounded to the decimals of its currency."""
	return flt(amount, digits_of(currency))


def amount_said(amount, currency):
	"""An amount as every page of ours writes it: "GHS 1,250.00". The currency's name and not its sign, because
	one shop sells in cedis and another in dollars, and "$" is the sign of twenty currencies."""
	return f"{currency or ''} {flt(amount):,.{digits_of(currency)}f}".strip()
