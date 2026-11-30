"""The lines of the sending test sheet, as the runner does them. Read with `docs/test_sheets/SENDING_TEST_SHEET.md`.

Each line is one method, `line_<number>`. It does what the sheet says through the store app's own
functions (the buttons a person presses, the send list's worker for one change), then reads the
shop back through the store app's reading client, and checks what the sheet says must be seen at
the shop, in the PIM and in the store app. A check that fails fails the line; the run goes on to
the next line unless a request was stopped by a rule, which ends the run.
"""

import copy
import datetime
import json
import re
import time
from unittest.mock import patch

import frappe
import requests
from frappe.utils import add_days, nowdate
from proof_catalogue import Catalogue
from proof_recorder import Recorder, RuleStop
from proof_stand_in import StandInShop
from run_sending_sheet import GONE_NUMBER, MARKER, NAMED, SHOP, WRONG_SECRET

from cetech_commerce_bridge.sending import (
	ATTEMPT,
	CHANGE,
	HELD_EARLIER_CHANGE,
	HELD_NO_CONNECTION,
	HELD_SENDING_NOT_ALLOWED,
	HELD_STORE_NOT_LIVE,
	HELD_STORE_OFF,
	HELD_WAITS_FOR,
)
from cetech_commerce_bridge.sending.outbox import (
	cancel_change,
	confirm_arrival,
	enqueue_change,
	held_reason,
	try_again,
)
from cetech_commerce_bridge.sending.store_ids import reference_of
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.woocommerce.client import CONNECTION, ReadOnlyClient
from cetech_commerce_bridge.woocommerce.connection import test_connection
from cetech_commerce_bridge.woocommerce.picture_links import LIFETIME_SECONDS, make_link, read_picture
from cetech_commerce_bridge.woocommerce.prices import send_prices_now
from cetech_commerce_bridge.woocommerce.publishing import send_missing_categories, send_to_store
from cetech_commerce_bridge.woocommerce.sender import CATEGORY, PRODUCT
from cetech_commerce_bridge.woocommerce.stock import send_stock_now

MODEL = "PIM Product Model"
SKU = "PIM SKU"
MAPPING = "PIM External Entity Mapping"
CLIENT = "cetech_commerce_bridge.woocommerce.client.requests"
TITLES = {
	1: "No connection: the change waits and nothing leaves",
	2: "A key marked Read Only: sending is not allowed, and the form refuses to allow it",
	3: "Test the connection (read only)",
	4: "The named products and this run's names, read before anything is written (read only)",
	5: "Sending to This Store Is Allowed not ticked: nothing leaves",
	6: "The store not Live (Dry Run): nothing leaves",
	7: "The store switched off: nothing leaves",
	8: "Not ready: Send to the store refuses while a category has no number at the shop",
	9: "Send missing categories: the parent first, the child under it, numbers kept",
	10: "A category of the same name under the same parent is never made twice",
	11: "A simple product: created as a hidden draft, its picture fetched, numbers kept",
	12: "Send to the store again with nothing changed: nothing is added",
	13: "A product with choices: the main product, then its choices under it",
	14: "A change to a product already sent: words changed, status and visibility not sent, picture by its number",
	15: "The shop already has the SKU: refused, matched, then changed, never made twice",
	16: "The shop already has the web address: refused, nothing created",
	17: "The shop no longer has the number the PIM holds: refused, nothing changed",
	18: "A picture by the short-lived link of 0.7.0 (only from a site the shop can reach)",
	19: "A picture the shop cannot fetch: refused, nothing created; the link's own checks",
	20: "The shop cannot be reached: tried again later, created once",
	21: "The answer is lost: Not Confirmed, never sent again on a guess, a person settles it",
	22: "Stock: what may be sold, for a simple product and for choices",
	23: "Normal prices from the price list; a product with no price keeps the shop's",
	24: "A sale price with its dates",
	25: "The sale ended",
	26: "The shop busy (503, answered on the laptop): tried again later",
	27: "The shop broke while handling it (500, answered on the laptop): a person settles it",
	28: "A live product's choice: its price changed and put back",
	29: "A live product's words: only the words go; it stays live with its picture and category; put back",
	30: "A key the shop does not accept (401): stops for a person; with the right key it goes",
	31: "The rules held over the whole run",
	32: "What the shop holds at the end",
}


def shop_address_of(src):
	"""A picture's address on the shop itself. Jetpack's picture service (switched on at staging by
	30 Nov 2026) hands out https://i0.wp.com/<shop host>/<path>?<sizes> for a picture the shop keeps at
	https://<shop host>/<path>; the shop fetches its own address, never the service's."""
	src = str(src or "")
	match = re.match(r"^https://i[0-3]\.wp\.com/(staging\.cetechbpa\.com/[^?#]+)", src)
	return f"https://{match.group(1)}" if match else src


class Line:
	def __init__(self, number):
		self.number = number
		self.title = TITLES[number]
		self.checks = []
		self.notes = []
		self.changes = []
		self.numbers = []
		self.read = []
		self.verdict = None

	def check(self, what, ok, seen=None):
		self.checks.append({"what": what, "ok": bool(ok), "seen": seen})
		return bool(ok)

	def note(self, text):
		self.notes.append(text)


class SheetRun:
	def __init__(self, mode, key, out, tag, selected, keep_going=False):
		self.keep_going = keep_going
		self.mode = mode
		self.key = key
		self.out = out
		self.tag = tag
		self.selected = selected
		self.lines = []
		self.state = {}
		if mode == "stand-in":
			self.shop = StandInShop()
			self.shop.key = key
			self.recorder = Recorder(SHOP, self.shop.get, self.shop.request)
		else:
			self.shop = None
			self.recorder = Recorder(SHOP, requests.get, requests.request)
		self.catalogue = Catalogue(tag, f"proof_{mode.replace('-', '')}_{tag}", SHOP)
		self.connection = None

	# The run
	# -------

	def go(self):
		patches = [
			patch(f"{CLIENT}.get", side_effect=self.recorder.get),
			patch(f"{CLIENT}.request", side_effect=self.recorder.request),
		]
		for one in patches:
			one.start()
		try:
			self.catalogue.basics()
			self.state["instance"] = self.catalogue.instance
			for number in sorted(TITLES):
				if self.selected and number not in self.selected:
					continue
				line = Line(number)
				self.lines.append(line)
				self.recorder.line = number
				self.recorder.by = "store app"
				started = time.monotonic()
				try:
					getattr(self, f"line_{number}")(line)
				except RuleStop as exc:
					line.check("No request broke a rule of the sheet", False, str(exc))
					line.verdict = "FAIL"
					self._keep(line, time.monotonic() - started)
					return 3
				except Exception as exc:
					frappe.db.rollback()
					line.check("The line ran to its end", False, f"{type(exc).__name__}: {exc}")
					line.note(traceback_text())
				if line.verdict is None:
					line.verdict = "PASS" if line.checks and all(row["ok"] for row in line.checks) else "FAIL"
				frappe.db.commit()
				self._keep(line, time.monotonic() - started)
				if self.recorder.stopped:
					return 3
				if line.verdict == "FAIL" and (number in (3, 4) or not self.keep_going):
					line.note(
						"The run stopped after this line, so that a person can look before anything more is sent."
					)
					self._keep(line, time.monotonic() - started)
					return 1
		finally:
			for one in patches:
				one.stop()
		return 0 if all(line.verdict in ("PASS", "NOT RUN") for line in self.lines) else 1

	# Helpers
	# -------

	@property
	def instance(self):
		return self.catalogue.instance

	def reader(self):
		return ReadOnlyClient(self.connection)

	def read(self, line, path, params=None):
		"""Read the shop back, as the runner (not as the store app)."""
		self.recorder.by = "runner, reading back"
		try:
			answer = self.reader().get(path, params or {})
		finally:
			self.recorder.by = "store app"
		line.read.append({"path": path, "query": params or {}})
		return answer.data

	def read_or_none(self, line, path, params=None):
		from cetech_commerce_bridge.woocommerce.client import StoreRefused

		try:
			return self.read(line, path, params)
		except StoreRefused as exc:
			return {"refused": exc.status}

	def send(self, line, names, passes=4):
		"""Hand each change to the send list's worker, in order, until none moves on."""
		names = list(names)
		for name in names:
			if name not in line.changes:
				line.changes.append(name)
		for _ in range(passes):
			moved = False
			for name in names:
				before = frappe.db.get_value(CHANGE, name, ["status", "attempts"])
				process_change(name, commit=True)
				after = frappe.db.get_value(CHANGE, name, ["status", "attempts"])
				moved = moved or before != after
			if not moved:
				break

	def change(self, name):
		return frappe.db.get_value(
			CHANGE,
			name,
			[
				"name",
				"title",
				"operation",
				"status",
				"held_for",
				"attempts",
				"external_reference",
				"last_error_code",
				"last_error",
				"reference_recorded",
				"id_problem",
				"decided_by",
				"next_attempt_after",
				"subject_doctype",
				"subject_name",
			],
			as_dict=True,
		)

	def attempts(self, name):
		return frappe.get_all(
			ATTEMPT,
			filters={"outgoing_change": name},
			fields=["attempt_number", "outcome", "error_code", "error_message", "external_reference"],
			order_by="attempt_number asc",
		)

	def number(self, doctype, name, entity):
		return reference_of(self.instance, doctype, name, entity)

	def no_requests(self, line, what="Nothing left the laptop for the shop"):
		left = [row for row in self.recorder.left_the_laptop(line.number) if row["by"] == "store app"]
		return line.check(what, not left, f"{len(left)} request(s)")

	def store_writes(self, line):
		return [
			row
			for row in self.recorder.writes(line.number)
			if row["by"] == "store app" and "on the laptop" not in str(row.get("note") or "")
		]

	def products_with_sku(self, line, sku):
		return self.read(line, "products", {"sku": sku, "status": "any", "per_page": 5}) or []

	def set_connection(self, **values):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.update(values)
		doc.save(ignore_permissions=True)
		frappe.db.commit()

	def set_instance(self, **values):
		frappe.db.set_value("PIM External Instance", self.instance, values)
		frappe.db.commit()

	def listed(self, answer):
		return list(answer.get("changes") or [])

	def forget_key(self):
		"""Empty the connection's two key boxes, so that the laptop site keeps no key after the run."""
		if not self.connection or not frappe.db.exists(CONNECTION, self.connection):
			return
		try:
			frappe.db.rollback()
			from frappe.utils.password import remove_encrypted_password

			for field in ("consumer_key", "consumer_secret"):
				remove_encrypted_password(CONNECTION, self.connection, field)
			frappe.db.set_value(CONNECTION, self.connection, "sending_allowed", 0, update_modified=False)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
		self.key = None

	# Lines 1 to 8: the locks, and what may be read
	# ---------------------------------------------

	def line_1(self, line):
		carrier = self.catalogue.product("carrier", "Category Carrier", picture_file=True)
		self.state["carrier"] = carrier
		answer = send_missing_categories(carrier["profile"])
		frappe.db.commit()
		names = self.listed(answer)
		self.state["categories"] = names
		line.check("Send missing categories lists two categories, the top one first", len(names) == 2, answer)
		self.send(line, names)
		for name in names:
			row = self.change(name)
			line.check(
				f"{row.title}: Waiting, Held Because No Connection to This Store",
				(row.status, row.held_for) == ("Waiting", HELD_NO_CONNECTION),
				[row.status, row.held_for],
			)
		self.no_requests(line)

	def line_2(self, line):
		doc = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": self.instance,
				"consumer_key": self.key[0],
				"consumer_secret": self.key[1],
				"key_access": "Read Only",
				"sending_allowed": 0,
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()
		self.connection = doc.name
		line.check(
			"The connection keeps the shop's address",
			frappe.db.get_value(CONNECTION, doc.name, "store_address") == SHOP,
			frappe.db.get_value(CONNECTION, doc.name, "store_address"),
		)
		try:
			self.set_connection(sending_allowed=1)
			refused = False
		except frappe.ValidationError as exc:
			frappe.db.rollback()
			refused = "Read and Write" in str(exc)
		line.check(
			"Ticking Sending to This Store Is Allowed with a Read Only key is refused, saying a Read and Write key is needed",
			refused,
		)
		self.send(line, self.state["categories"])
		for name in self.state["categories"]:
			row = self.change(name)
			line.check(
				f"{row.title}: Held Because Sending Not Allowed for This Store",
				row.held_for == HELD_SENDING_NOT_ALLOWED,
				row.held_for,
			)
		self.no_requests(line)

	def line_3(self, line):
		result = test_connection(self.connection)
		frappe.db.commit()
		row = frappe.db.get_value(
			CONNECTION,
			self.connection,
			["last_test_result", "store_version", "store_currency", "products_at_store"],
			as_dict=True,
		)
		line.check("Test the connection says Works", result == "Works", result)
		line.check("WooCommerce 11.3.1", row.store_version == "11.3.1", row.store_version)
		line.check("The store sells in USD", row.store_currency == "USD", row.store_currency)
		line.check(
			"The shop's product count is read", (row.products_at_store or 0) > 0, row.products_at_store
		)
		self.state["products_at_start"] = row.products_at_store
		line.check("Only reading: no write left the laptop", not self.store_writes(line))

	def line_4(self, line):
		named = {}
		e1 = self.read(line, f"products/{NAMED['E1']}", {"context": "edit"})
		e2 = self.read(line, f"products/{NAMED['E2']}", {"context": "edit"})
		choices = self.read(line, f"products/{NAMED['E2']}/variations", {"context": "edit", "per_page": 20})
		e3 = self.read(line, f"products/{NAMED['E3']}", {"context": "edit"})
		named.update(E1=e1, E2=e2, E2_choices=choices, E3=e3)
		self.state["named_before"] = copy.deepcopy(named)
		line.check(
			"E1 is a live simple product, visible",
			(e1.get("type"), e1.get("status"), e1.get("catalog_visibility"))
			== ("simple", "publish", "visible"),
			[e1.get("type"), e1.get("status"), e1.get("catalog_visibility")],
		)
		line.check(
			"E1 has one category and one picture, and is not on sale",
			len(e1.get("categories") or []) == 1
			and len(e1.get("images") or []) == 1
			and not e1.get("on_sale"),
			[len(e1.get("categories") or []), len(e1.get("images") or []), e1.get("on_sale")],
		)
		line.check("E1's SKU is wofeng-wood-chisel", e1.get("sku") == "wofeng-wood-chisel", e1.get("sku"))
		choice = next((row for row in choices or [] if row.get("id") == NAMED["E2_CHOICE"]), {})
		line.check(
			"E2 is a live product with choices",
			(e2.get("type"), e2.get("status")) == ("variable", "publish"),
			[e2.get("type"), e2.get("status")],
		)
		# WooCommerce answers manage_stock "parent" for a choice whose stock is counted on its main
		# product (E2's is, since 2025); the choice itself then holds no stock figure to change.
		line.check(
			"E2's choice 20581 has a normal price, no sale price, and no stock count of its own",
			bool(choice.get("regular_price"))
			and not choice.get("sale_price")
			and choice.get("manage_stock") in (False, None, "", "parent"),
			{key: choice.get(key) for key in ("regular_price", "sale_price", "manage_stock")},
		)
		line.check(
			"E3 is a live simple product with a web address",
			e3.get("status") == "publish" and bool(e3.get("slug")),
			[e3.get("status"), e3.get("slug")],
		)
		picture = shop_address_of(((e1.get("images") or [{}])[0]).get("src"))
		line.check(
			"E1's picture is on the shop's own address, so the shop can fetch a copy for the test products",
			str(picture or "").startswith(SHOP + "/"),
			picture,
		)
		self.state["picture_address"] = picture
		mine = (
			self.read(line, "products", {"search": f"CETECH TEST {self.tag}", "status": "any", "per_page": 5})
			or []
		)
		# The shop's search matches words anywhere in a product, so only the names are compared.
		mine = [row for row in mine if str(row.get("name") or "").startswith(f"CETECH TEST {self.tag}")]
		line.check(f"No product named CETECH TEST {self.tag} at the shop yet", not mine, len(mine))
		cats = (
			self.read(line, "products/categories", {"search": f"CETECH TEST {self.tag}", "per_page": 5}) or []
		)
		cats = [row for row in cats if str(row.get("name") or "").startswith(f"CETECH TEST {self.tag}")]
		line.check(f"No category named CETECH TEST {self.tag} at the shop yet", not cats, len(cats))
		line.check("Only reading: no write left the laptop", not self.store_writes(line))

	def line_5(self, line):
		self.set_connection(key_access="Read and Write", sending_allowed=0)
		self.send(line, self.state["categories"])
		for name in self.state["categories"]:
			line.check(
				"Held Because Sending Not Allowed for This Store",
				self.change(name).held_for == HELD_SENDING_NOT_ALLOWED,
				self.change(name).held_for,
			)
		self.no_requests(line)

	def line_6(self, line):
		self.set_connection(sending_allowed=1)
		self.set_instance(outbound_mode="Dry Run")
		self.send(line, self.state["categories"])
		for name in self.state["categories"]:
			line.check(
				"Held Because Store Not Live",
				self.change(name).held_for == HELD_STORE_NOT_LIVE,
				self.change(name).held_for,
			)
		self.no_requests(line)

	def line_7(self, line):
		self.set_instance(outbound_mode="Live", enabled=0)
		self.send(line, self.state["categories"])
		for name in self.state["categories"]:
			line.check(
				"Held Because Store Switched Off",
				self.change(name).held_for == HELD_STORE_OFF,
				self.change(name).held_for,
			)
		self.no_requests(line)
		self.set_instance(enabled=1)
		top, child = self.state["categories"]
		line.check(
			"With every lock open, the top category may go", held_reason(top) is None, held_reason(top)
		)
		line.check(
			"The child category still waits: Its Main Record Is Not at the Store Yet",
			held_reason(child) == HELD_WAITS_FOR,
			held_reason(child),
		)

	def line_8(self, line):
		p1 = self.catalogue.product("hammer", "Simple Hammer", picture_address=self.state["picture_address"])
		self.state["p1"] = p1
		before = frappe.db.count(CHANGE, {"external_instance": self.instance, "operation": PRODUCT})
		try:
			send_to_store(p1["profile"])
			refused = None
		except frappe.ValidationError as exc:
			frappe.db.rollback()
			refused = str(exc)
		line.check(
			"Send to the store is refused and says to use Send missing categories first",
			bool(refused) and "Send missing categories first" in refused,
			refused,
		)
		after = frappe.db.count(CHANGE, {"external_instance": self.instance, "operation": PRODUCT})
		line.check("Nothing was put on the send list", before == after, after - before)
		self.no_requests(line)

	# Lines 9 and 10: categories
	# --------------------------

	def line_9(self, line):
		top, child = self.state["categories"]
		self.send(line, [top, child])
		rows = [self.change(top), self.change(child)]
		line.check(
			"Both category changes are Sent",
			[row.status for row in rows] == ["Sent", "Sent"],
			[row.status for row in rows],
		)
		writes = self.store_writes(line)
		line.check(
			"Two categories were created, the top one first",
			[row["path"] for row in writes] == ["products/categories", "products/categories"],
			[row["path"] for row in writes],
		)
		top_category = frappe.db.get_value(CHANGE, top, "subject_name")
		child_category = frappe.db.get_value(CHANGE, child, "subject_name")
		top_number = self.number("PIM Category", top_category, "category")
		child_number = self.number("PIM Category", child_category, "category")
		line.numbers += [
			("PIM Category", top_category, top_number),
			("PIM Category", child_category, child_number),
		]
		line.check(
			"The PIM keeps the shop's number for both",
			bool(top_number and child_number),
			[top_number, child_number],
		)
		up = self.read(line, f"products/categories/{top_number}") if top_number else {}
		down = self.read(line, f"products/categories/{child_number}") if child_number else {}
		line.check(
			"Read back: the top category is at the top, with its name",
			up.get("parent") == 0 and up.get("name") == self.catalogue.title("Tools"),
			[up.get("name"), up.get("parent")],
		)
		line.check(
			"Read back: the child is under the top one",
			down.get("parent") == int(top_number or 0) and down.get("name") == self.catalogue.title("Drills"),
			[down.get("name"), down.get("parent")],
		)
		self.state["category_numbers"] = (top_number, child_number)
		self.recorder.created.update(int(n) for n in (top_number, child_number) if n)

	def line_10(self, line):
		from cetech_pim.tests.factories import make_category

		again = make_category(
			self.catalogue.code("tools_again"), self.catalogue.title("Tools"), is_group=1
		).name
		frappe.db.commit()
		# Listed as Send missing categories lists one.
		name = enqueue_change(
			external_instance=self.instance,
			operation=CATEGORY,
			business_key=f"category:PIM Category:{again}",
			payload={
				"profile": self.state["carrier"]["profile"],
				"document": {"name": self.catalogue.title("Tools")},
			},
			title=self.catalogue.title("Tools"),
			subject_doctype="PIM Category",
			subject_name=again,
			store_entity_type="category",
		)["name"]
		frappe.db.commit()
		self.send(line, [name])
		row = self.change(name)
		line.check(
			"Needs Attention: the shop already has it (already_at_store)",
			(row.status, row.last_error_code) == ("Needs Attention", "already_at_store"),
			[row.status, row.last_error_code],
		)
		line.check(
			"The message says to map it on The Map", "The Map" in (row.last_error or ""), row.last_error
		)
		line.check("Nothing was created: no write left the laptop", not self.store_writes(line))
		cancel_change(name, note=f"Sending sheet {self.tag}, line 10: refused as it should be.")
		frappe.db.commit()

	# Lines 11 to 21: products
	# ------------------------

	def line_11(self, line):
		p1 = self.state["p1"]
		answer = send_to_store(p1["profile"])
		frappe.db.commit()
		names = self.listed(answer)
		line.check(
			"Send to the store lists one change", answer.get("listed") == 1 and len(names) == 1, answer
		)
		self.send(line, names)
		row = self.change(names[0])
		line.check("The change is Sent", row.status == "Sent", [row.status, row.last_error])
		writes = self.store_writes(line)
		line.check(
			"One product was created, and only one request wrote",
			[(w["method"], w["path"]) for w in writes] == [("POST", "products")],
			[(w["method"], w["path"]) for w in writes],
		)
		sent = (writes[0]["sent"] if writes else {}) or {}
		line.check(
			"It was sent as a hidden draft",
			(sent.get("status"), sent.get("catalog_visibility")) == ("draft", "hidden"),
			[sent.get("status"), sent.get("catalog_visibility")],
		)
		line.check(
			"It carried no price and no stock",
			not {"regular_price", "sale_price", "stock_quantity", "manage_stock"} & set(sent),
		)
		line.check(
			"Its picture went as the picture's address",
			[image.get("src") for image in sent.get("images") or []] == [self.state["picture_address"]],
			sent.get("images"),
		)
		number = self.number(MODEL, p1["model"], "product")
		line.numbers.append((MODEL, p1["model"], number))
		line.check(
			"The PIM keeps the shop's number against the PIM product",
			bool(number) and number == row.external_reference,
			[number, row.external_reference],
		)
		back = self.read(line, f"products/{number}", {"context": "edit"}) if number else {}
		line.check(
			"Read back: a hidden draft, simple",
			(back.get("status"), back.get("catalog_visibility"), back.get("type"))
			== ("draft", "hidden", "simple"),
			[back.get("status"), back.get("catalog_visibility"), back.get("type")],
		)
		line.check(
			"Read back: its name and its SKU",
			(back.get("name"), back.get("sku")) == (p1["title"], p1["sku_codes"][0]),
			[back.get("name"), back.get("sku")],
		)
		line.check(
			"Read back: in the child category and the one above it (the plan sends the product's whole path)",
			sorted(c.get("id") for c in back.get("categories") or [])
			== sorted(int(n) for n in self.state["category_numbers"]),
			back.get("categories"),
		)
		line.check(
			"Read back: no price, the shop does not count its stock",
			not back.get("regular_price") and not back.get("manage_stock"),
			[back.get("regular_price"), back.get("manage_stock")],
		)
		images = back.get("images") or []
		picture = self.number("PIM Media Asset", p1["asset"], "media")
		line.numbers.append(("PIM Media Asset", p1["asset"], picture))
		line.check(
			"Read back: one picture, whose number the PIM keeps",
			len(images) == 1 and str(images[0].get("id")) == str(picture),
			[[image.get("id") for image in images], picture],
		)
		message = self.attempts(names[0])[-1].error_message or ""
		line.check(
			"The attempt says it was read back as sent, and that the picture was fetched",
			"Read back: as sent" in message and "fetched 1 picture" in message,
			message,
		)
		self.state["p1_number"] = number
		self.state["p1_picture"] = picture

	def line_12(self, line):
		first = send_to_store(self.state["p1"]["profile"])
		frappe.db.commit()
		# Right after the first sending the plan gives the picture by the number the shop gave it,
		# so one more change is listed. It goes as a change to the same product and makes nothing.
		names = self.listed(first)
		line.check(
			"Pressed right after the first sending: one change, because the picture now goes by its number",
			(first.get("listed"), first.get("already")) == (1, 0),
			first,
		)
		self.send(line, names)
		writes = self.store_writes(line)
		line.check(
			"It went as a change to the same product, the picture by its number; nothing was created",
			[(w["method"], w["path"]) for w in writes] == [("PUT", f"products/{self.state['p1_number']}")]
			and [i.get("id") for i in (writes[0]["sent"] or {}).get("images") or []]
			== [int(self.state["p1_picture"])],
			[(w["method"], w["path"], (w["sent"] or {}).get("images")) for w in writes],
		)
		again = send_to_store(self.state["p1"]["profile"])
		frappe.db.commit()
		line.check(
			"Pressed again with nothing changed: nothing new is listed; the change already there is named",
			(again.get("listed"), again.get("already")) == (0, 1),
			again,
		)
		line.check("That press sent nothing", len(self.store_writes(line)) == 1, len(self.store_writes(line)))
		back = self.read(line, f"products/{self.state['p1_number']}", {"context": "edit"})
		line.check(
			"Read back: still a hidden draft, with the same one picture",
			(
				back.get("status"),
				back.get("catalog_visibility"),
				[str(i.get("id")) for i in back.get("images") or []],
			)
			== ("draft", "hidden", [str(self.state["p1_picture"])]),
			[back.get("status"), back.get("catalog_visibility"), back.get("images")],
		)

	def line_13(self, line):
		p3 = self.catalogue.product(
			"pump",
			"Pump With Choices",
			choices=("4.5 L", "20 L"),
			picture_address=self.state["picture_address"],
		)
		self.state["p3"] = p3
		answer = send_to_store(p3["profile"])
		frappe.db.commit()
		names = self.listed(answer)
		line.check("Three changes: the main product and two choices", len(names) == 3, answer)
		_main, *choices = names
		line.check(
			"Each choice waits: Its Main Record Is Not at the Store Yet",
			all(held_reason(name) == HELD_WAITS_FOR for name in choices),
			[held_reason(name) for name in choices],
		)
		self.send(line, names)
		line.check(
			"All three are Sent",
			[self.change(name).status for name in names] == ["Sent"] * 3,
			[self.change(name).status for name in names],
		)
		writes = self.store_writes(line)
		main_number = self.number(MODEL, p3["model"], "product")
		paths = [(w["method"], w["path"]) for w in writes]
		line.check(
			"The main product first, then each choice under it",
			paths
			== [
				("POST", "products"),
				("POST", f"products/{main_number}/variations"),
				("POST", f"products/{main_number}/variations"),
			],
			paths,
		)
		line.check(
			"Every new choice was sent as a draft, with no price or stock",
			all(
				(w["sent"] or {}).get("status") == "draft"
				and not {"regular_price", "stock_quantity"} & set(w["sent"] or {})
				for w in writes[1:]
			),
		)
		back = self.read(line, f"products/{main_number}", {"context": "edit"}) if main_number else {}
		line.check(
			"Read back: a hidden draft with choices",
			(back.get("type"), back.get("status"), back.get("catalog_visibility"))
			== ("variable", "draft", "hidden"),
			[back.get("type"), back.get("status"), back.get("catalog_visibility")],
		)
		selector = [row for row in back.get("attributes") or [] if row.get("variation")]
		line.check(
			"Read back: the customer chooses the Volume, 20 L or 4.5 L",
			[(row.get("name"), sorted(row.get("options") or [])) for row in selector]
			== [("Volume", ["20 L", "4.5 L"])],
			selector,
		)
		shown = (
			self.read(line, f"products/{main_number}/variations", {"context": "edit", "per_page": 20})
			if main_number
			else []
		)
		line.check(
			"Read back: two choices with the PIM's SKUs",
			sorted(row.get("sku") for row in shown) == sorted(p3["sku_codes"]),
			[row.get("sku") for row in shown],
		)
		numbers = [self.number(SKU, sku, "variation") for sku in p3["skus"]]
		line.numbers += [(MODEL, p3["model"], main_number)] + [
			(SKU, sku, n) for sku, n in zip(p3["skus"], numbers, strict=True)
		]
		line.check(
			"The PIM keeps the main product's number and each choice's",
			bool(main_number)
			and all(numbers)
			and sorted(int(n) for n in numbers) == sorted(row.get("id") for row in shown),
			numbers,
		)
		self.state["p3_main"] = main_number
		self.state["p3_choices"] = numbers

	def line_14(self, line):
		p1 = self.state["p1"]
		new_title = p1["title"] + " Changed"
		self.catalogue.change_words(
			p1, title=new_title, short_description="Changed words, sending sheet line 14."
		)
		answer = send_to_store(p1["profile"])
		frappe.db.commit()
		names = self.listed(answer)
		line.check("One new change is listed", answer.get("listed") == 1, answer)
		self.send(line, names)
		line.check("It is Sent", self.change(names[0]).status == "Sent", self.change(names[0]).status)
		writes = self.store_writes(line)
		line.check(
			"One change went to the product the shop has, and nothing was created",
			[(w["method"], w["path"]) for w in writes] == [("PUT", f"products/{self.state['p1_number']}")],
			[(w["method"], w["path"]) for w in writes],
		)
		sent = (writes[0]["sent"] if writes else {}) or {}
		line.check(
			"Neither status nor visibility was sent",
			not {"status", "catalog_visibility"} & set(sent),
			sorted(sent),
		)
		line.check(
			"The picture went by its number, not to be fetched again",
			[image.get("id") for image in sent.get("images") or []] == [int(self.state["p1_picture"])]
			and not any(image.get("src") for image in sent.get("images") or []),
			sent.get("images"),
		)
		back = self.read(line, f"products/{self.state['p1_number']}", {"context": "edit"})
		line.check(
			"Read back: the new name, still a hidden draft",
			(back.get("name"), back.get("status"), back.get("catalog_visibility"))
			== (new_title, "draft", "hidden"),
			[back.get("name"), back.get("status"), back.get("catalog_visibility")],
		)
		line.check(
			"Read back: the same picture",
			[str(image.get("id")) for image in back.get("images") or []] == [str(self.state["p1_picture"])],
			back.get("images"),
		)
		line.check(
			"The shop has one product with this SKU",
			len(self.products_with_sku(line, p1["sku_codes"][0])) == 1,
		)
		self.state["p1"]["title"] = new_title

	def line_15(self, line):
		p1 = self.state["p1"]
		mapping = frappe.db.get_value(
			MAPPING,
			{
				"external_instance": self.instance,
				"internal_doctype": MODEL,
				"internal_name": p1["model"],
				"external_entity_type": "product",
			},
			"name",
		)
		frappe.delete_doc(MAPPING, mapping, ignore_permissions=True, force=True)
		frappe.db.commit()
		line.note(
			"On the laptop, the PIM's number for the simple product was taken away, as if it had been lost."
		)
		self.catalogue.change_words(p1, short_description="Changed again, sending sheet line 15.")
		names = self.listed(send_to_store(p1["profile"]))
		frappe.db.commit()
		self.send(line, names)
		row = self.change(names[0])
		line.check(
			"Needs Attention: the shop already has a product with this SKU",
			(row.status, row.last_error_code) == ("Needs Attention", "already_at_store"),
			[row.status, row.last_error_code],
		)
		line.check(
			"The message says to match it in Store Products",
			"Store Products" in (row.last_error or ""),
			row.last_error,
		)
		line.check("Nothing was created or changed", not self.store_writes(line))
		# The match, as Store Products makes it: the PIM keeps the shop's number again.
		from cetech_pim.publication.identity import record_external_identity

		record_external_identity(
			self.instance, MODEL, p1["model"], str(self.state["p1_number"]), external_entity_type="product"
		)
		try_again(names[0], note=f"Sending sheet {self.tag}, line 15: matched to the shop's product.")
		frappe.db.commit()
		self.send(line, names)
		line.check(
			"After the match and Try again now, it is Sent",
			self.change(names[0]).status == "Sent",
			self.change(names[0]).status,
		)
		writes = self.store_writes(line)
		line.check(
			"The shop's product was changed, not made twice",
			[(w["method"], w["path"]) for w in writes] == [("PUT", f"products/{self.state['p1_number']}")],
			[(w["method"], w["path"]) for w in writes],
		)
		line.check(
			"The shop has one product with this SKU",
			len(self.products_with_sku(line, p1["sku_codes"][0])) == 1,
		)

	def line_16(self, line):
		slug = self.state["named_before"]["E3"].get("slug")
		# The PIM gives a web address to one product only. An earlier run's Door on this laptop
		# site holds it; that laptop record gives it up first.
		for earlier in frappe.get_all(
			"PIM Localized Content", filters={"slug_key": f"en-GH|{slug}"}, pluck="name"
		):
			content = frappe.get_doc("PIM Localized Content", earlier)
			content.slug = f"{slug}-earlier-run-{frappe.generate_hash(length=8).lower()}"
			content.save(ignore_permissions=True)
			line.note(f"On the laptop, an earlier run's PIM product gave up the web address {slug}.")
		frappe.db.commit()
		door = self.catalogue.product(
			"door",
			"Door With Choices",
			choices=("Left", "Right"),
			picture_address=self.state["picture_address"],
			slug=slug,
		)
		names = self.listed(send_to_store(door["profile"]))
		frappe.db.commit()
		self.send(line, names)
		main = self.change(names[0])
		line.check(
			"The main product needs attention: the shop already has its web address",
			(main.status, main.last_error_code) == ("Needs Attention", "already_at_store")
			and "web address" in (main.last_error or ""),
			[main.status, main.last_error_code, main.last_error],
		)
		line.check(
			"Its choices still wait for it",
			all(self.change(name).held_for == HELD_WAITS_FOR for name in names[1:]),
			[self.change(name).held_for for name in names[1:]],
		)
		line.check("Nothing was created", not self.store_writes(line))
		for name in names:
			cancel_change(name, note=f"Sending sheet {self.tag}, line 16: refused as it should be.")
		frappe.db.commit()

	def line_17(self, line):
		p1 = self.state["p1"]
		gone = self.read_or_none(line, f"products/{GONE_NUMBER}")
		line.check(f"The shop has no product number {GONE_NUMBER}", gone == {"refused": 404}, gone)
		mapping = frappe.db.get_value(
			MAPPING,
			{
				"external_instance": self.instance,
				"internal_doctype": MODEL,
				"internal_name": p1["model"],
				"external_entity_type": "product",
			},
			"name",
		)
		frappe.db.set_value(MAPPING, mapping, "external_id", str(GONE_NUMBER))
		frappe.db.commit()
		self.recorder.may_change[17] = {GONE_NUMBER}
		last = frappe.get_all(
			CHANGE,
			filters={
				"external_instance": self.instance,
				"operation": PRODUCT,
				"subject_name": p1["model"],
				"status": "Sent",
			},
			fields=["name", "business_key", "payload", "revision"],
			order_by="creation desc",
			limit=1,
		)[0]
		# Listed as Send to the store lists a change, with the newest words.
		payload = json.loads(last.payload)
		payload["document"]["short_description"] = "Line 17."
		name = enqueue_change(
			external_instance=self.instance,
			operation=PRODUCT,
			business_key=last.business_key,
			payload=payload,
			title=p1["title"],
			revision=int(last.revision or 0) + 1,
			subject_doctype=MODEL,
			subject_name=p1["model"],
			store_entity_type="product",
		)["name"]
		frappe.db.commit()
		self.send(line, [name])
		row = self.change(name)
		line.check(
			"Needs Attention: the shop has no such number any more (not_at_store)",
			(row.status, row.last_error_code) == ("Needs Attention", "not_at_store"),
			[row.status, row.last_error_code],
		)
		writes = self.store_writes(line)
		line.check(
			"One change was tried at that number and the shop refused it (400 invalid ID, as WooCommerce 11.3.1 answers)",
			[(w["path"], w.get("status")) for w in writes]
			in (
				[(f"products/{GONE_NUMBER}", 400)],
				[(f"products/{GONE_NUMBER}", 404)],
			),
			[(w["path"], w.get("status")) for w in writes],
		)
		frappe.db.set_value(MAPPING, mapping, "external_id", str(self.state["p1_number"]))
		cancel_change(name, note=f"Sending sheet {self.tag}, line 17: refused as it should be.")
		frappe.db.commit()
		line.note("The PIM's number was put back afterwards.")

	def line_18(self, line):
		address = frappe.utils.get_url()
		if not address.startswith("https://") or "localhost" in address:
			line.verdict = "NOT RUN"
			line.note(
				f"This site's address is {address}. The shop fetches a picture's link from the site that sends, so this line runs only from a site the shop can reach over https (the new site, or pim.cetechbpa.com). From a laptop site line 19 shows what the shop does instead."
			)
			return
		pic = self.catalogue.product("linked", "Linked Picture", picture_file=True)
		names = self.listed(send_to_store(pic["profile"]))
		frappe.db.commit()
		self.send(line, names)
		row = self.change(names[0])
		line.check("Sent", row.status == "Sent", [row.status, row.last_error])
		sent = (self.store_writes(line) or [{}])[0].get("sent") or {}
		line.check(
			"The picture went as a link to this site's /bridge-picture/",
			"/bridge-picture/" in json.dumps(sent.get("images")),
			sent.get("images"),
		)
		picture = self.number("PIM Media Asset", pic["asset"], "media")
		line.check("The PIM keeps the picture's number at the shop", bool(picture), picture)

	def line_19(self, line):
		address = frappe.utils.get_url()
		if address.startswith("https://") and "localhost" not in address:
			line.verdict = "NOT RUN"
			line.note("From a site the shop can reach, the shop fetches the picture (line 18).")
			return
		drill = self.catalogue.product("picdrill", "Picture Drill", picture_file=True)
		names = self.listed(send_to_store(drill["profile"]))
		frappe.db.commit()
		self.send(line, names)
		row = self.change(names[0])
		line.check(
			"Needs Attention: the shop could not fetch the picture (picture_not_fetched)",
			(row.status, row.last_error_code) == ("Needs Attention", "picture_not_fetched"),
			[row.status, row.last_error_code, row.last_error],
		)
		line.check(
			"The message says to check that the shop can reach this site",
			"can reach this site" in (row.last_error or ""),
			row.last_error,
		)
		writes = self.store_writes(line)
		line.check(
			"The one product request was refused by the shop (400)",
			[(w["method"], w.get("status")) for w in writes] == [("POST", 400)],
			[(w["method"], w.get("status")) for w in writes],
		)
		line.check("Nothing was created at the shop", not self.products_with_sku(line, drill["sku_codes"][0]))
		link = make_link(drill["asset"])
		path = link.split("/", 3)[3]
		content, kind, _name = read_picture(path)
		line.check(
			"The link opens the picture on this site", content is not None and kind == "image/png", kind
		)
		parts = path.split("/")
		altered = "/".join([*parts[:3], ("0" if parts[3][0] != "0" else "1") + parts[3][1:], parts[4]])
		line.check("A link with its seal changed answers not found", read_picture(altered)[0] is None)
		line.check(
			"A link after its 30 minutes answers not found",
			read_picture(path, now=time.time() + LIFETIME_SECONDS + 5)[0] is None,
		)
		cancel_change(
			names[0], note=f"Sending sheet {self.tag}, line 19: refused as it should be from a laptop site."
		)
		frappe.db.commit()

	def line_20(self, line):
		saw = self.catalogue.product("saw", "Saw", picture_address=self.state["picture_address"])
		self.state["saw"] = saw
		names = self.listed(send_to_store(saw["profile"]))
		frappe.db.commit()
		self.recorder.cut = 1
		self.send(line, names, passes=1)
		row = self.change(names[0])
		line.check(
			"Will Retry: the shop could not be reached (unreachable)",
			(row.status, row.last_error_code) == ("Will Retry", "unreachable"),
			[row.status, row.last_error_code],
		)
		line.check(
			"The message says nothing was sent", "Nothing was sent" in (row.last_error or ""), row.last_error
		)
		line.check(
			"The next try is set for a minute later", bool(row.next_attempt_after), row.next_attempt_after
		)
		line.check("Nothing left the laptop on that attempt", not self.store_writes(line))
		try_again(names[0], note=f"Sending sheet {self.tag}, line 20: the line is back.")
		frappe.db.commit()
		self.send(line, names)
		line.check(
			"Tried again, it is Sent", self.change(names[0]).status == "Sent", self.change(names[0]).status
		)
		line.check(
			"One product was created",
			[(w["method"], w["path"]) for w in self.store_writes(line)] == [("POST", "products")],
		)
		line.check(
			"The shop has one product with this SKU",
			len(self.products_with_sku(line, saw["sku_codes"][0])) == 1,
		)

	def line_21(self, line):
		clamp = self.catalogue.product("clamp", "Clamp", picture_address=self.state["picture_address"])
		self.state["clamp"] = clamp
		first = self.listed(send_to_store(clamp["profile"]))[0]
		frappe.db.commit()
		self.recorder.lose_next_answer = True
		self.send(line, [first], passes=1)
		row = self.change(first)
		line.check(
			"Not Confirmed: the change went out and no answer came back (answer_lost)",
			(row.status, row.last_error_code) == ("Not Confirmed", "answer_lost"),
			[row.status, row.last_error_code],
		)
		self.catalogue.change_words(
			clamp, short_description="Changed while the first sending was not confirmed, line 21."
		)
		second = self.listed(send_to_store(clamp["profile"]))
		frappe.db.commit()
		second = next(name for name in second if name != first)
		self.send(line, [first, second], passes=2)
		line.check(
			"The first is still Not Confirmed: it was not sent again",
			self.change(first).status == "Not Confirmed" and int(self.change(first).attempts) == 1,
			[self.change(first).status, self.change(first).attempts],
		)
		line.check(
			"The newer change waits: An Earlier Change Is Not Finished",
			self.change(second).held_for == HELD_EARLIER_CHANGE,
			self.change(second).held_for,
		)
		posts = [w for w in self.store_writes(line) if w["method"] == "POST"]
		line.check("Only one request to create it went", len(posts) == 1, len(posts))
		found = []
		for _ in range(12):
			found = self.products_with_sku(line, clamp["sku_codes"][0])
			if found:
				break
			time.sleep(5)
		if found:
			number = found[0].get("id")
			line.note(f"A person looks at the shop: the product is there as number {number}. It arrived.")
			confirm_arrival(
				first,
				1,
				note=f"Sending sheet {self.tag}, line 21: seen at the shop.",
				external_reference=str(number),
			)
			self.recorder.created.add(int(number))
		else:
			line.note("A person looks at the shop: the product is not there. It did not arrive.")
			confirm_arrival(first, 0, note=f"Sending sheet {self.tag}, line 21: not at the shop.")
		frappe.db.commit()
		self.send(line, [first, second])
		line.check(
			"Both changes end Sent",
			[self.change(first).status, self.change(second).status] == ["Sent", "Sent"],
			[self.change(first).status, self.change(second).status],
		)
		line.check("The PIM keeps the shop's number", bool(self.number(MODEL, clamp["model"], "product")))
		line.check(
			"The shop has one product with this SKU",
			len(self.products_with_sku(line, clamp["sku_codes"][0])) == 1,
		)
		line.changes += [first, second]

	# Lines 22 to 27: stock and prices
	# --------------------------------

	def products_sent(self):
		"""(label, shop path, ERPNext Item) for each product and choice this run has at the shop."""
		rows = [("simple product", f"products/{self.state['p1_number']}", self.state["p1"]["items"][0])]
		for index, number in enumerate(self.state["p3_choices"]):
			rows.append(
				(
					f"choice {index + 1}",
					f"products/{self.state['p3_main']}/variations/{number}",
					self.state["p3"]["items"][index],
				)
			)
		for key in ("saw", "clamp"):
			number = self.number(MODEL, self.state[key]["model"], "product")
			rows.append((key, f"products/{number}", self.state[key]["items"][0]))
		return rows

	def line_22(self, line):
		from cetech_commerce_bridge.tests import erp

		warehouse = erp.warehouse(f"CETECH TEST {self.tag} Stores")
		figures = {}
		for index, (_label, path, item) in enumerate(self.products_sent()):
			on_hand = 12 + index
			erp.stock(item, warehouse, on_hand, 2)
			figures[path] = on_hand - 2
		frappe.db.commit()
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.set("stock_warehouses", [{"warehouse": warehouse}])
		doc.send_stock = 1
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		counts = send_stock_now(self.instance)
		frappe.db.commit()
		line.check(
			"A figure for each of the five, all over 5",
			counts.get("listed") == 5 and min(figures.values()) > 5,
			counts,
		)
		names = frappe.get_all(
			CHANGE,
			filters={
				"external_instance": self.instance,
				"operation": "stock.level.save",
				"status": "Waiting",
			},
			pluck="name",
			order_by="creation asc",
		)
		self.send(line, names)
		line.check(
			"All five are Sent",
			all(self.change(name).status == "Sent" for name in names),
			[self.change(name).status for name in names],
		)
		for write in self.store_writes(line):
			line.check(
				f"{write['path']}: only manage_stock and stock_quantity were sent",
				set(write["sent"] or {}) == {"manage_stock", "stock_quantity"},
				write["sent"],
			)
		for path, figure in figures.items():
			back = self.read(line, path, {"context": "edit"})
			line.check(
				f"Read back {path}: the shop counts it, {figure} can be sold, in stock",
				(back.get("manage_stock"), back.get("stock_quantity"), back.get("stock_status"))
				== (True, figure, "instock"),
				[back.get("manage_stock"), back.get("stock_quantity"), back.get("stock_status")],
			)
		again = send_stock_now(self.instance)
		frappe.db.commit()
		line.check(
			"Worked out again with nothing changed, nothing is listed",
			(again.get("listed"), again.get("unchanged")) == (0, 5),
			again,
		)
		self.state["warehouse"] = warehouse

	def price_list(self, name):
		frappe.db.set_value("Currency", "USD", "enabled", 1)
		if not frappe.db.exists("Price List", name):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": name,
					"selling": 1,
					"currency": "USD",
					"enabled": 1,
				}
			).insert(ignore_permissions=True)
		return name

	def item_price(self, price_list, item, rate, **dates):
		found = frappe.db.get_value(
			"Item Price",
			{"price_list": price_list, "item_code": item, "valid_from": dates.get("valid_from")}
			if dates
			else {"price_list": price_list, "item_code": item},
			"name",
		)
		if found:
			frappe.db.set_value("Item Price", found, {"price_list_rate": rate, **dates})
			return found
		return (
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"price_list": price_list,
					"item_code": item,
					"price_list_rate": rate,
					**dates,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def queue_and_send_prices(self, line):
		counts = send_prices_now(self.instance)
		frappe.db.commit()
		names = frappe.get_all(
			CHANGE,
			filters={
				"external_instance": self.instance,
				"operation": ("in", ("price.regular.save", "price.sale.save")),
				"status": "Waiting",
			},
			pluck="name",
			order_by="creation asc",
		)
		self.send(line, names)
		return counts, names

	def line_23(self, line):
		normal = self.price_list(f"CETECH TEST {self.tag} Store USD")
		rows = self.products_sent()
		wanted = {}
		for (_label, path, item), rate in zip(rows, (25, 40, None, 18, 12), strict=True):
			if rate is not None:
				self.item_price(normal, item, rate)
				wanted[path] = f"{rate:.2f}"
		frappe.db.commit()
		self.set_connection(store_price_list=normal, send_prices=1)
		counts, names = self.queue_and_send_prices(line)
		line.check(
			"Four prices listed; one product has no price in the list",
			(counts.get("listed"), counts.get("no_price")) == (4, 1),
			counts,
		)
		line.check(
			"All four are Sent",
			[self.change(name).status for name in names] == ["Sent"] * 4,
			[self.change(name).status for name in names],
		)
		for write in self.store_writes(line):
			line.check(
				f"{write['path']}: only regular_price was sent",
				set(write["sent"] or {}) == {"regular_price"},
				write["sent"],
			)
		for path, price in wanted.items():
			back = self.read(line, path, {"context": "edit"})
			line.check(
				f"Read back {path}: price {price}",
				same_money(back.get("regular_price"), price),
				back.get("regular_price"),
			)
		no_price = rows[2][1]
		back = self.read(line, no_price, {"context": "edit"})
		line.check(
			f"Read back {no_price}: the choice with no price in the list keeps the shop's (none), nothing was sent to it",
			not back.get("regular_price") and no_price not in [w["path"] for w in self.store_writes(line)],
			back.get("regular_price"),
		)
		self.state["normal_list"] = normal

	def line_24(self, line):
		sale = self.price_list(f"CETECH TEST {self.tag} Sale USD")
		start, end = nowdate(), add_days(nowdate(), 7)
		self.state["sale_price_doc"] = self.item_price(
			sale, self.state["p1"]["items"][0], 20, valid_from=start, valid_upto=end
		)
		frappe.db.commit()
		self.set_connection(sale_price_list=sale)
		counts, names = self.queue_and_send_prices(line)
		line.check("One sale price listed", counts.get("sales_listed") == 1 and len(names) == 1, counts)
		line.check(
			"It is Sent",
			[self.change(name).status for name in names] == ["Sent"],
			[self.change(name).status for name in names],
		)
		writes = self.store_writes(line)
		sent = (writes[0]["sent"] if writes else {}) or {}
		line.check(
			"Only the sale price and its two dates were sent",
			sent
			== {
				"sale_price": "20.00",
				"date_on_sale_from": f"{start}T00:00:00",
				"date_on_sale_to": f"{end}T23:59:59",
			},
			sent,
		)
		back = self.read(line, f"products/{self.state['p1_number']}", {"context": "edit"})
		line.check(
			"Read back: sale price 20.00, on sale, the dates of the sale",
			same_money(back.get("sale_price"), "20.00")
			and back.get("on_sale") is True
			and str(back.get("date_on_sale_from") or "").startswith(str(start))
			and str(back.get("date_on_sale_to") or "").startswith(str(end)),
			[
				back.get("sale_price"),
				back.get("on_sale"),
				back.get("date_on_sale_from"),
				back.get("date_on_sale_to"),
			],
		)

	def line_25(self, line):
		frappe.delete_doc("Item Price", self.state["sale_price_doc"], ignore_permissions=True, force=True)
		frappe.db.commit()
		line.note(
			"On the laptop, the sale's Item Price was deleted, as the price list's way of ending a sale early."
		)
		counts, _names = self.queue_and_send_prices(line)
		line.check("One sale end listed", counts.get("sales_ended") == 1, counts)
		writes = self.store_writes(line)
		sent = (writes[0]["sent"] if writes else {}) or {}
		line.check(
			"An empty sale price and no dates were sent, nothing else",
			sent == {"sale_price": "", "date_on_sale_from": "", "date_on_sale_to": ""},
			sent,
		)
		back = self.read(line, f"products/{self.state['p1_number']}", {"context": "edit"})
		line.check(
			"Read back: no sale price, not on sale, the normal price kept",
			not back.get("sale_price")
			and back.get("on_sale") is False
			and same_money(back.get("regular_price"), "25.00"),
			[back.get("sale_price"), back.get("on_sale"), back.get("regular_price")],
		)

	def line_26(self, line):
		self.item_price(self.state["normal_list"], self.state["p1"]["items"][0], 26)
		frappe.db.commit()
		send_prices_now(self.instance)
		frappe.db.commit()
		names = frappe.get_all(
			CHANGE,
			filters={
				"external_instance": self.instance,
				"operation": "price.regular.save",
				"status": "Waiting",
			},
			pluck="name",
		)
		self.recorder.answer_instead = [503]
		self.send(line, names, passes=1)
		row = self.change(names[0])
		line.check(
			"Will Retry: the shop was busy (http_503)",
			(row.status, row.last_error_code) == ("Will Retry", "http_503"),
			[row.status, row.last_error_code],
		)
		line.check("Nothing left the laptop on that attempt", not self.store_writes(line))
		try_again(names[0], note=f"Sending sheet {self.tag}, line 26.")
		frappe.db.commit()
		self.send(line, names)
		line.check("Tried again, it is Sent", self.change(names[0]).status == "Sent")
		back = self.read(line, f"products/{self.state['p1_number']}", {"context": "edit"})
		line.check(
			"Read back: price 26.00",
			same_money(back.get("regular_price"), "26.00"),
			back.get("regular_price"),
		)

	def line_27(self, line):
		self.item_price(self.state["normal_list"], self.state["p1"]["items"][0], 27)
		frappe.db.commit()
		send_prices_now(self.instance)
		frappe.db.commit()
		names = frappe.get_all(
			CHANGE,
			filters={
				"external_instance": self.instance,
				"operation": "price.regular.save",
				"status": "Waiting",
			},
			pluck="name",
		)
		self.recorder.answer_instead = [500]
		self.send(line, names, passes=2)
		row = self.change(names[0])
		line.check(
			"Not Confirmed: the shop broke while handling it (http_500)",
			(row.status, row.last_error_code) == ("Not Confirmed", "http_500"),
			[row.status, row.last_error_code],
		)
		line.check("It was not sent again on a guess", int(row.attempts) == 1, row.attempts)
		back = self.read(line, f"products/{self.state['p1_number']}", {"context": "edit"})
		line.note(
			f"A person looks at the shop: the price shows {back.get('regular_price')}, not 27.00. It did not arrive."
		)
		confirm_arrival(names[0], 0, note=f"Sending sheet {self.tag}, line 27: not at the shop.")
		frappe.db.commit()
		self.send(line, names)
		line.check("Sent once a person said it did not arrive", self.change(names[0]).status == "Sent")
		line.check(
			"One request reached the shop for it",
			len(self.store_writes(line)) == 1,
			len(self.store_writes(line)),
		)
		back = self.read(line, f"products/{self.state['p1_number']}", {"context": "edit"})
		line.check(
			"Read back: price 27.00",
			same_money(back.get("regular_price"), "27.00"),
			back.get("regular_price"),
		)

	# Lines 28 and 29: named live products
	# ------------------------------------

	def line_28(self, line):
		self.set_connection(send_stock=0)
		line.check(
			"Send Stock Figures is off, so no stock figure can go to a named product",
			not frappe.db.get_value(CONNECTION, self.connection, "send_stock"),
		)
		holder = self.catalogue.holder("e2", "holder of E2", choices=2)
		from cetech_pim.publication.identity import record_external_identity

		record_external_identity(
			self.instance, MODEL, holder["model"], str(NAMED["E2"]), external_entity_type="product"
		)
		record_external_identity(
			self.instance, SKU, holder["skus"][0], str(NAMED["E2_CHOICE"]), external_entity_type="variation"
		)
		frappe.db.commit()
		self.recorder.may_change[28] = {NAMED["E2_CHOICE"]}
		choices_before = {row["id"]: row for row in self.state["named_before"]["E2_choices"]}
		original = choices_before[NAMED["E2_CHOICE"]]["regular_price"]
		raised = f"{float(original) + 0.01:.2f}"
		path = f"products/{NAMED['E2']}/variations/{NAMED['E2_CHOICE']}"
		try:
			self.item_price(self.state["normal_list"], holder["items"][0], float(raised))
			frappe.db.commit()
			counts, names = self.queue_and_send_prices(line)
			line.check(
				"One price listed, for that one choice", counts.get("listed") == 1 and len(names) == 1, counts
			)
			writes = self.store_writes(line)
			line.check(
				"It went to that choice only, with only its price",
				[(w["path"], w["sent"]) for w in writes] == [(path, {"regular_price": raised})],
				[(w["path"], w["sent"]) for w in writes],
			)
			back = self.read(line, path, {"context": "edit"})
			line.check(
				f"Read back: the choice's price is {raised}",
				same_money(back.get("regular_price"), raised),
				back.get("regular_price"),
			)
			self.item_price(self.state["normal_list"], holder["items"][0], float(original))
			frappe.db.commit()
			counts, names = self.queue_and_send_prices(line)
			back = self.read(line, path, {"context": "edit"})
			line.check(
				f"Put back: the choice's price is {original} again",
				same_money(back.get("regular_price"), original),
				back.get("regular_price"),
			)
		finally:
			for doctype, name in ((MODEL, holder["model"]), (SKU, holder["skus"][0])):
				for mapping in frappe.get_all(
					MAPPING,
					filters={
						"external_instance": self.instance,
						"internal_doctype": doctype,
						"internal_name": name,
					},
					pluck="name",
				):
					frappe.delete_doc(MAPPING, mapping, ignore_permissions=True, force=True)
			frappe.db.commit()
		after = self.read(line, f"products/{NAMED['E2']}", {"context": "edit"})
		before = self.state["named_before"]["E2"]
		line.check(
			"The product itself is as it was: live, its attributes and pictures",
			(after.get("status"), after.get("attributes"), [i.get("id") for i in after.get("images") or []])
			== (
				before.get("status"),
				before.get("attributes"),
				[i.get("id") for i in before.get("images") or []],
			),
		)
		others = self.read(line, f"products/{NAMED['E2']}/variations", {"context": "edit", "per_page": 20})
		line.check(
			"Its other choices' prices are as they were",
			all(
				row.get("regular_price") == choices_before[row["id"]].get("regular_price")
				for row in others
				if row["id"] != NAMED["E2_CHOICE"]
			),
		)
		line.note("On the laptop, the PIM's numbers for E2 were taken away again after this line.")

	def line_29(self, line):
		line.check(
			"Send Stock Figures is off", not frappe.db.get_value(CONNECTION, self.connection, "send_stock")
		)
		holder = self.catalogue.holder("e1", "holder of E1", choices=1)
		from cetech_pim.publication.identity import record_external_identity

		record_external_identity(
			self.instance, MODEL, holder["model"], str(NAMED["E1"]), external_entity_type="product"
		)
		frappe.db.commit()
		self.recorder.may_change[29] = {NAMED["E1"]}
		before = self.state["named_before"]["E1"]
		original = before.get("short_description") or ""
		key = f"product:{MODEL}:{holder['model']}"
		try:
			# A change that holds a status, a visibility and empty lists, as a plan of a draft product would.
			first = enqueue_change(
				external_instance=self.instance,
				operation=PRODUCT,
				business_key=key,
				payload={
					"document": {
						"short_description": original + MARKER,
						"status": "draft",
						"catalog_visibility": "hidden",
						"images": [],
						"categories": [],
					}
				},
				title="E1 words",
				revision=1,
				subject_doctype=MODEL,
				subject_name=holder["model"],
				store_entity_type="product",
			)["name"]
			frappe.db.commit()
			self.send(line, [first])
			line.check(
				"Sent",
				self.change(first).status == "Sent",
				[self.change(first).status, self.change(first).last_error],
			)
			writes = self.store_writes(line)
			line.check(
				"Only the words were sent: no status, no visibility, no empty picture or category list",
				[(w["path"], sorted(w["sent"] or {})) for w in writes]
				== [(f"products/{NAMED['E1']}", ["short_description"])],
				[(w["path"], sorted(w["sent"] or {})) for w in writes],
			)
			back = self.read(line, f"products/{NAMED['E1']}", {"context": "edit"})
			line.check(
				"Read back: still live and visible",
				(back.get("status"), back.get("catalog_visibility")) == ("publish", "visible"),
				[back.get("status"), back.get("catalog_visibility")],
			)
			line.check(
				"Read back: its picture, its category and its SKU are as they were",
				(
					[i.get("id") for i in back.get("images") or []],
					[c.get("id") for c in back.get("categories") or []],
					back.get("sku"),
				)
				== (
					[i.get("id") for i in before.get("images") or []],
					[c.get("id") for c in before.get("categories") or []],
					before.get("sku"),
				),
			)
			line.check("Read back: the words changed", back.get("short_description") == original + MARKER)
			second = enqueue_change(
				external_instance=self.instance,
				operation=PRODUCT,
				business_key=key,
				payload={"document": {"short_description": original}},
				title="E1 words put back",
				revision=2,
				subject_doctype=MODEL,
				subject_name=holder["model"],
				store_entity_type="product",
			)["name"]
			frappe.db.commit()
			self.send(line, [second])
			back = self.read(line, f"products/{NAMED['E1']}", {"context": "edit"})
			line.check(
				"Put back: the words are as they were",
				back.get("short_description") == original and self.change(second).status == "Sent",
			)
		finally:
			for mapping in frappe.get_all(
				MAPPING,
				filters={
					"external_instance": self.instance,
					"internal_doctype": MODEL,
					"internal_name": holder["model"],
				},
				pluck="name",
			):
				frappe.delete_doc(MAPPING, mapping, ignore_permissions=True, force=True)
			frappe.db.commit()
		line.note("On the laptop, the PIM's number for E1 was taken away again after this line.")

	# Line 30: a key the shop does not accept
	# ---------------------------------------

	def line_30(self, line):
		self.item_price(self.state["normal_list"], self.state["p1"]["items"][0], 28)
		frappe.db.commit()
		self.set_connection(consumer_secret=WRONG_SECRET)
		line.note("On the laptop, the connection's secret was replaced by a made-up one.")
		send_prices_now(self.instance)
		frappe.db.commit()
		names = frappe.get_all(
			CHANGE,
			filters={
				"external_instance": self.instance,
				"operation": "price.regular.save",
				"status": "Waiting",
			},
			pluck="name",
		)
		self.send(line, names, passes=1)
		row = self.change(names[0])
		line.check(
			"Needs Attention: the shop did not accept the key (http_401)",
			(row.status, row.last_error_code) == ("Needs Attention", "http_401"),
			[row.status, row.last_error_code],
		)
		line.check(
			"The message says to check that the key is made for Read and Write",
			"Read and Write" in (row.last_error or ""),
			row.last_error,
		)
		writes = self.store_writes(line)
		line.check(
			"The shop refused it with 401; nothing was changed",
			[(w["method"], w.get("status")) for w in writes] == [("PUT", 401)],
			[(w["method"], w.get("status")) for w in writes],
		)
		self.set_connection(consumer_secret=self.key[1])
		test_connection(self.connection)
		try_again(names[0], note=f"Sending sheet {self.tag}, line 30: the right key is back.")
		frappe.db.commit()
		self.send(line, names)
		line.check("With the right key and Try again now, it is Sent", self.change(names[0]).status == "Sent")
		back = self.read(line, f"products/{self.state['p1_number']}", {"context": "edit"})
		line.check(
			"Read back: price 28.00",
			same_money(back.get("regular_price"), "28.00"),
			back.get("regular_price"),
		)

	# Lines 31 and 32: the whole run
	# ------------------------------

	def line_31(self, line):
		rows = [row for row in self.recorder.rows if row["by"] == "store app"]
		line.check("No request was stopped by a rule", not self.recorder.stopped, self.recorder.stopped)
		line.check(
			"No DELETE, ever", not [row for row in rows if row["method"] not in ("GET", "POST", "PUT")]
		)
		new_products = [row for row in rows if row["method"] == "POST" and row["path"] == "products"]
		line.check(
			"Every new product was sent as a hidden draft",
			all(
				(row["sent"] or {}).get("status") == "draft"
				and (row["sent"] or {}).get("catalog_visibility") == "hidden"
				for row in new_products
			),
			len(new_products),
		)
		line.check(
			"No change carried a status or a visibility",
			not [
				row
				for row in rows
				if row["method"] == "PUT" and {"status", "catalog_visibility"} & set(row["sent"] or {})
			],
		)
		mine = frappe.get_all(
			CHANGE, filters={"external_instance": self.instance}, fields=["name", "status", "decided_by"]
		)
		twice = []
		for change in mine:
			attempts = self.attempts(change.name)
			sent = [a for a in attempts if a.outcome == "Sent"]
			unsure = [a for a in attempts if a.outcome == "Not Confirmed"]
			if len(sent) > 1 or (
				unsure and attempts[-1].attempt_number > unsure[0].attempt_number and not change.decided_by
			):
				twice.append(change.name)
		line.check(
			"No change was sent twice, and none was tried again after Not Confirmed without a person's word",
			not twice,
			twice,
		)
		line.check("No change is left Sending", not [c for c in mine if c.status == "Sending"])
		left = [
			c.name for c in mine if c.status in ("Waiting", "Will Retry", "Needs Attention", "Not Confirmed")
		]
		line.check("Nothing is left waiting, to retry, needing attention or not confirmed", not left, left)
		line.note(
			f"{len(rows)} requests by the store app; {len(self.recorder.rows) - len(rows)} by the runner reading back."
		)

	def line_32(self, line):
		categories = {int(n) for n in self.state.get("category_numbers", ()) if n}
		made = sorted(n for n in self.recorder.created if n not in categories)
		for number in made:
			row = self.read_or_none(line, f"products/{number}", {"context": "edit"})
			if row.get("refused") == 404:
				continue  # a choice: read with its main product
			line.check(
				f"Product {number} is a hidden draft named CETECH TEST",
				(row.get("status"), row.get("catalog_visibility")) == ("draft", "hidden")
				and str(row.get("name")).startswith("CETECH TEST"),
				[row.get("status"), row.get("catalog_visibility"), row.get("name")],
			)
		before = self.state["named_before"]
		for key in ("E1", "E2", "E3"):
			after = self.read(line, f"products/{NAMED[key]}", {"context": "edit"})
			fields = (
				"name",
				"sku",
				"slug",
				"status",
				"catalog_visibility",
				"short_description",
				"description",
				"regular_price",
				"sale_price",
				"manage_stock",
				"stock_quantity",
			)
			differ = [field for field in fields if after.get(field) != before[key].get(field)]
			pictures = [i.get("id") for i in after.get("images") or []] == [
				i.get("id") for i in before[key].get("images") or []
			]
			cats = [c.get("id") for c in after.get("categories") or []] == [
				c.get("id") for c in before[key].get("categories") or []
			]
			line.check(
				f"{key} ({NAMED[key]}) is as it was at line 4", not differ and pictures and cats, differ
			)
		choices = self.read(line, f"products/{NAMED['E2']}/variations", {"context": "edit", "per_page": 20})
		was = {row["id"]: row for row in before["E2_choices"]}
		line.check(
			"E2's choices are as they were at line 4 (price, sale, stock)",
			all(
				(row.get("regular_price"), row.get("sale_price"), row.get("manage_stock"))
				== (
					was[row["id"]].get("regular_price"),
					was[row["id"]].get("sale_price"),
					was[row["id"]].get("manage_stock"),
				)
				for row in choices
			),
		)
		line.note(
			f"At the shop from this run: products and choices {made}; categories {list(self.state.get('category_numbers', ()))}. They stay there as hidden drafts: the store app deletes nothing."
		)
		self.state["left_at_the_shop"] = {
			"products_and_choices": made,
			"categories": list(self.state.get("category_numbers", ())),
		}

	# Evidence
	# --------

	def _keep(self, line, seconds):
		send_list = []
		for name in dict.fromkeys(line.changes):
			row = self.change(name)
			if row:
				send_list.append(
					{
						**{k: str(v) if v is not None else None for k, v in row.items()},
						"attempts": [dict(a) for a in self.attempts(name)],
					}
				)
		evidence = {
			"line": line.number,
			"title": line.title,
			"verdict": line.verdict,
			"mode": self.mode,
			"run": self.tag,
			"seconds": round(seconds, 1),
			"checks": line.checks,
			"notes": line.notes,
			"requests": self.recorder.for_line(line.number),
			"send_list": send_list,
			"pim_numbers": [{"record": f"{d} {n}", "number_at_the_shop": v} for d, n, v in line.numbers],
		}
		(self.out / f"line_{line.number:02d}.json").write_text(json.dumps(evidence, indent=1, default=str))

	def write_summary(self):
		lines = [
			f"# Sending sheet run {self.tag} ({self.mode})",
			"",
			f"Shop: {SHOP}{' (stand-in, nothing left the laptop)' if self.mode == 'stand-in' else ''}. Written {datetime.datetime.now(datetime.UTC):%Y-%m-%d %H:%M} UTC.",
			"",
			"| Line | What | Result | Checks | Requests that wrote |",
			"| --- | --- | --- | --- | --- |",
		]
		for line in self.lines:
			failed = [row["what"] for row in line.checks if not row["ok"]]
			writes = len([row for row in self.recorder.writes(line.number) if row["by"] == "store app"])
			result = line.verdict + (": " + "; ".join(failed) if failed else "")
			lines.append(
				f"| {line.number} | {line.title} | {result} | {sum(r['ok'] for r in line.checks)}/{len(line.checks)} | {writes} |"
			)
		if self.recorder.stopped:
			lines += ["", "Stopped by a rule: " + "; ".join(self.recorder.stopped)]
		lines += ["", f"Left at the shop: {json.dumps(self.state.get('left_at_the_shop'))}"]
		(self.out / "summary.md").write_text("\n".join(lines) + "\n")
		with open(self.out / "requests_all.jsonl", "w") as handle:
			for row in self.recorder.rows:
				handle.write(json.dumps(row, default=str) + "\n")


def same_money(shown, wanted):
	try:
		return abs(float(shown) - float(wanted)) < 0.005
	except (TypeError, ValueError):
		return False


def traceback_text():
	import traceback

	return traceback.format_exc()[-3000:]
