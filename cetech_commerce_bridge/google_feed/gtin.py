# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Whether a number is a GTIN Google takes, by its page for the gtin attribute (read 28 Nov 2026).

8, 12, 13 or 14 digits (spaces and dashes are ignored), with a correct GS1 check digit, and not
from a restricted range (prefixes 02, 04 or 2, numbers a shop gives itself) or a coupon range
(05, 98, 99). For an 8-digit number the restricted ranges are those starting 0 and 2 (GS1's
restricted circulation numbers for GTIN-8). The prefix is read on the 13-digit form: a 12-digit
UPC with a 0 in front, a 14-digit number without its first (indicator) digit.
"""

import re

LENGTHS = (8, 12, 13, 14)


def digits_of(value):
	"""The number with spaces and dashes taken out."""
	return re.sub(r"[\s-]", "", str(value or ""))


def check_digit_is_right(digits):
	body, check = digits[:-1], digits[-1]
	total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
	return (10 - total % 10) % 10 == int(check)


def gtin_problem(value):
	"""None when the value is a GTIN Google takes; else one of: length, check, restricted, coupon."""
	digits = digits_of(value)
	if not digits.isdigit() or len(digits) not in LENGTHS:
		return "length"
	if not check_digit_is_right(digits):
		return "check"
	if len(digits) == 8:
		return "restricted" if digits[0] in "02" else None
	thirteen = digits[1:] if len(digits) == 14 else digits.zfill(13)
	if thirteen.startswith(("02", "04", "2")):
		return "restricted"
	if thirteen.startswith(("05", "98", "99")):
		return "coupon"
	return None
