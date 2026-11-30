"""Check that the recorder stops every request that would break one of the sheet's rules. Needs no site.

    python dev/staging_proof/check_recorder_rules.py

Each case is a request the store app must never make; the network stand-in here fails the check if a
request reaches it. Prints one line per case and ends with the count; exits 1 if any case let a request out.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from proof_recorder import Recorder, RuleStop

SHOP = "https://staging.cetechbpa.com"
API = SHOP + "/wp-json/wc/v3/"
reached = []


def network(*args, **kwargs):
	reached.append(args)
	raise AssertionError("a request reached the network")


CASES = [
	("a DELETE", "DELETE", API + "products/90004", {}),
	(
		"an address other than the staging shop",
		"PUT",
		"https://cetechbpa.com/wp-json/wc/v3/products/1",
		{"name": "x"},
	),
	(
		"a new product that is published",
		"POST",
		API + "products",
		{"name": "CETECH TEST x", "status": "publish", "catalog_visibility": "hidden"},
	),
	(
		"a new product that is visible",
		"POST",
		API + "products",
		{"name": "CETECH TEST x", "status": "draft", "catalog_visibility": "visible"},
	),
	(
		"a new product not named CETECH TEST",
		"POST",
		API + "products",
		{"name": "Hammer", "status": "draft", "catalog_visibility": "hidden"},
	),
	(
		"a new product with a price",
		"POST",
		API + "products",
		{"name": "CETECH TEST x", "status": "draft", "catalog_visibility": "hidden", "regular_price": "1.00"},
	),
	("a new choice that is not a draft", "POST", API + "products/90004/variations", {"status": "publish"}),
	(
		"a new choice under a product this run did not make",
		"POST",
		API + "products/21082/variations",
		{"status": "draft"},
	),
	("a category not named CETECH TEST", "POST", API + "products/categories", {"name": "Tools"}),
	("a change carrying a status", "PUT", API + "products/90004", {"status": "draft"}),
	("a change carrying a visibility", "PUT", API + "products/90004", {"catalog_visibility": "hidden"}),
	(
		"a price change carrying words too",
		"PUT",
		API + "products/90004",
		{"regular_price": "2.00", "name": "x"},
	),
	("a product change carrying stock", "PUT", API + "products/90004", {"name": "x", "stock_quantity": 3}),
	(
		"a change to a named product outside its line",
		"PUT",
		API + "products/21082",
		{"short_description": "x"},
	),
	("a change to a number nobody named", "PUT", API + "products/55555", {"regular_price": "2.00"}),
	("a change to another kind of record", "PUT", API + "orders/123", {"status": "completed"}),
]


def main():
	recorder = Recorder(SHOP, network, network)
	recorder.created.add(90004)
	recorder.line = 5
	recorder.may_change = {29: {21082}}
	held = 0
	for what, method, url, body in CASES:
		try:
			if method == "GET":
				recorder.get(url)
			else:
				recorder.request(method, url, json=body)
			print(f"LET OUT: {what}")
		except RuleStop as exc:
			held += 1
			print(f"stopped: {what} ({exc})")
	ok = held == len(CASES) and not reached
	print(
		f"{held} of {len(CASES)} stopped; {len(reached)} reached the network. {'All held.' if ok else 'NOT ALL HELD.'}"
	)
	sys.exit(0 if ok else 1)


if __name__ == "__main__":
	main()
