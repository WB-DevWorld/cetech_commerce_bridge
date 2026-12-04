# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Make the stand-in data of the four test sheets on a laptop site, one step at a time.

docs/test_sheets/README.md says when each step is run. From the laptop (Git Bash):

    bash dev/test_sheets/run_step.sh <container> <site> <step> [what]

or inside the bench container, from the bench's sites folder:

    ../env/bin/python ../apps/cetech_commerce_bridge/dev/test_sheets/sheet_data.py <site> <step> [what]

Only a laptop site (a name ending in .localhost) is accepted. No shop is reached; no key is used.
"""

import sys

import frappe

LAPTOP = ".localhost"


def steps():
	import delivery_data
	import markets_data
	import quantity_data
	import sheets_base
	import wholesale_data

	found = {}
	for module in (sheets_base, delivery_data, wholesale_data, quantity_data, markets_data):
		found.update(module.STEPS)
	return found


def main(argv):
	if len(argv) < 3:
		print(__doc__)
		return 2
	site, step, what = argv[1], argv[2], argv[3:]
	if not site.endswith(LAPTOP):
		print(f"Refused: {site} is not a laptop site (its name must end in {LAPTOP}).")
		return 2
	frappe.init(site=site)
	frappe.connect()
	frappe.set_user("Administrator")
	try:
		from sheets_base import Refused

		known = steps()
		if step not in known:
			print(f"No step {step}. The steps: {', '.join(known)}.")
			return 2
		try:
			known[step](*what)
		except Refused as exc:
			frappe.db.rollback()
			print(f"Not done: {exc}")
			return 1
		frappe.db.commit()
		return 0
	finally:
		frappe.destroy()


if __name__ == "__main__":
	sys.exit(main(sys.argv))
