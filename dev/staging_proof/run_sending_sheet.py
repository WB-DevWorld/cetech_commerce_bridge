"""Run the sending test sheet (`docs/test_sheets/SENDING_TEST_SHEET.md`) from a laptop site, line by line.

Two ways, and no other:

- ``--stand-in``: against a stand-in shop held in memory (`proof_stand_in.py`). Nothing leaves the
  laptop. Made-up key. This is how the runner itself is proven.
- ``--staging --i-have-franks-word``: against the staging shop, `https://staging.cetechbpa.com`, and
  no other address. Only when Frank has said so for this run. The key comes from the key tool, in
  the environment of this one command: `CETECH_SHOP_URL`, `CETECH_CONSUMER_KEY`,
  `CETECH_CONSUMER_SECRET`. It is put into the run's Store Connection (Frappe's encrypted password
  store), taken out of the environment at once, never printed and never written to a file, and
  the connection's two key boxes are emptied again when the run ends, however it ends.

Run inside the laptop container, from the bench's sites folder (the launchers in this folder do it):

    ../env/bin/python ../apps/cetech_commerce_bridge/dev/staging_proof/run_sending_sheet.py --site cbsend.localhost --stand-in

Every request is checked before it leaves and kept (`proof_recorder.py`); a request that would
break one of the sheet's rules is stopped and the run ends. For each line the evidence folder gets
one file: what was done, each check with what was expected and what was seen, the requests, what
the runner read back, the send list's records and the store numbers the PIM keeps. A summary of all
lines is written last. Only a laptop site (`*.localhost`) is accepted.

Give the sheet a laptop site of its own (on the Commerce Bridge bench: `cbsend.localhost`). Every
run leaves its records there, committed: a `woocommerce` store system, the run's store, products,
categories, and the SKU counter moved to CT-970000. The two apps' test suites are run on another
site (`cbtest.localhost`): the PIM's tests expect a site without those records (seen 28 Nov 2026:
eleven of its tests stopped on the `woocommerce` store system, one on the run's products).
"""

import argparse
import datetime
import json
import os
import sys
import time
import traceback
from pathlib import Path

SHOP = "https://staging.cetechbpa.com"
BENCH = "/home/frappe/frappe-bench"
KEY_VARIABLES = ("CETECH_CONSUMER_KEY", "CETECH_CONSUMER_SECRET", "CETECH_SHOP_URL")
MADE_UP_KEY = ("ck_" + "5" * 40, "cs_" + "6" * 40)
WRONG_SECRET = "cs_" + "0" * 40
NAMED = {"E1": 21082, "E2": 19980, "E2_CHOICE": 20581, "E3": 23693}
GONE_NUMBER = 987654321
MARKER = " CETECH TEST: this sentence is the sending test's and is taken out again."


def parse():
	parser = argparse.ArgumentParser(description="Run the sending test sheet from a laptop site.")
	parser.add_argument("--site", required=True, help="the laptop site, ending .localhost")
	mode = parser.add_mutually_exclusive_group(required=True)
	mode.add_argument(
		"--stand-in", action="store_true", help="against the stand-in shop; nothing leaves the laptop"
	)
	mode.add_argument(
		"--staging", action="store_true", help="against the staging shop; needs --i-have-franks-word"
	)
	parser.add_argument("--i-have-franks-word", action="store_true", help="Frank has said yes to this run")
	parser.add_argument("--lines", default="", help="only these line numbers, such as 1,2,3 (default: all)")
	parser.add_argument(
		"--keep-going",
		action="store_true",
		help="go on after a line fails (lines 3 and 4 always stop the run)",
	)
	return parser.parse_args()


def refuse(text):
	print(f"Refused: {text}")
	sys.exit(2)


def take_key(args):
	"""The key's two halves, taken out of the environment at once. Never printed."""
	if args.stand_in:
		for name in KEY_VARIABLES:
			os.environ.pop(name, None)
		return MADE_UP_KEY
	if not args.i_have_franks_word:
		refuse(
			"a run against the staging shop needs --i-have-franks-word, given only when Frank has said yes to it."
		)
	address = os.environ.get("CETECH_SHOP_URL", "").strip().rstrip("/")
	key = os.environ.get("CETECH_CONSUMER_KEY", "")
	secret = os.environ.get("CETECH_CONSUMER_SECRET", "")
	for name in KEY_VARIABLES:
		os.environ.pop(name, None)
	if address != SHOP:
		refuse(f"the key tool's shop address is not {SHOP}. Only the staging shop may be sent to.")
	if not key.startswith("ck_") or not secret.startswith("cs_"):
		refuse("the key's two halves were not handed over by the key tool (staging-shop-rw).")
	return key, secret


def main():
	args = parse()
	if not args.site.endswith(".localhost"):
		refuse("only a laptop site, whose name ends .localhost, may run the sheet.")
	key = take_key(args)
	selected = {int(part) for part in args.lines.split(",") if part.strip().isdigit()}
	os.chdir(f"{BENCH}/sites")
	sys.path.insert(0, str(Path(__file__).resolve().parent))
	import frappe

	frappe.init(site=args.site, sites_path=".")
	frappe.connect()
	frappe.set_user("Administrator")
	frappe.flags.mute_emails = True
	from sheet_lines import SheetRun

	mode = "stand-in" if args.stand_in else "staging"
	stamp = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d_%H%MUTC")
	out = Path(frappe.get_site_path("private", "staging_proof", f"{stamp}_{mode}"))
	out.mkdir(parents=True, exist_ok=True)
	run = SheetRun(
		mode=mode, key=key, out=out, tag=stamp[11:15], selected=selected, keep_going=args.keep_going
	)
	code = 1
	try:
		code = run.go()
	except Exception:
		traceback.print_exc()
		(out / "run_stopped.txt").write_text(traceback.format_exc())
	finally:
		run.forget_key()
		run.write_summary()
		frappe.db.commit()
		frappe.destroy()
	print(f"Evidence: {out}")
	sys.exit(code)


if __name__ == "__main__":
	main()
