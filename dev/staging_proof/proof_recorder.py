"""Every request the store app makes during a run of the sending sheet: checked before it leaves, then kept.

The recorder stands between the store app's one client (`woocommerce/client.py`) and the network.
Before a request leaves it checks the sheet's rules, and stops the request (and the run) when one
would be broken:

- the address is the staging shop's REST API, and nothing else;
- only GET, POST and PUT; never DELETE;
- a new product is a hidden draft, a new choice a draft, a new category's name starts CETECH TEST;
- a change to a product the store has never carries its status or its visibility;
- a product or choice carries no price or stock, and a price or stock change carries nothing else;
- a change goes only to a record this run made, or to a named product in the line that may change it.

What is kept for each request: the line, the method, the path, the query, the body sent, the status
and a short form of the answer. Never the key: the client puts it in the request's auth, which is
not kept. A picture link's seal is replaced by "(seal)".

For a few lines the recorder plays the network on purpose, and says so in what it keeps: the line cut
before anything leaves (unreachable), an answer of 503 or 500 in place of the shop's, and an answer
that does not come back after the request has gone (answer lost).
"""

import json
import re
import time

import requests

API = "/wp-json/wc/v3/"
PRICE_KEYS = {"regular_price"}
SALE_KEYS = {"sale_price", "date_on_sale_from", "date_on_sale_to"}
STOCK_KEYS = {"manage_stock", "stock_quantity"}
FORBIDDEN_IN_A_PRODUCT = {
	"regular_price",
	"sale_price",
	"price",
	"stock_quantity",
	"stock_status",
	"manage_stock",
	"backorders",
	"date_on_sale_from",
	"date_on_sale_to",
}
KEPT_FIELDS = (
	"id",
	"parent_id",
	"name",
	"slug",
	"sku",
	"type",
	"status",
	"catalog_visibility",
	"short_description",
	"regular_price",
	"sale_price",
	"date_on_sale_from",
	"date_on_sale_to",
	"on_sale",
	"manage_stock",
	"stock_quantity",
	"stock_status",
	"date_modified",
	"parent",
)


class RuleStop(Exception):
	"""A request would have broken one of the sheet's rules. It did not leave."""


class Recorder:
	def __init__(self, shop_address, network_get, network_request):
		self.shop = shop_address.rstrip("/")
		self.network_get = network_get
		self.network_request = network_request
		self.line = "setup"
		self.by = "store app"  # or "runner, reading back"
		self.rows = []
		self.created = set()  # numbers of products, choices and categories this run made
		self.may_change = {}  # line -> numbers of named products that line may change
		self.cut = 0  # requests still to cut before they leave (unreachable)
		self.answer_instead = []  # statuses to give in place of the shop's, for writes
		self.lose_next_answer = False
		self.answer_lost_wait = 0.3
		self.stopped = []  # rules a request would have broken; any entry fails the run

	# What the client calls
	# ---------------------

	def get(self, url, params=None, **kwargs):
		path = self._path(url, "GET")
		row = self._row("GET", path, params, None)
		if self.cut:
			self.cut -= 1
			row.update(status=None, note="Line cut on purpose on the laptop; nothing left it.")
			raise requests.ConnectionError("NewConnectionError: Connection refused (cut on purpose)")
		answer = self.network_get(url, params=params, **kwargs)
		self._answered(row, answer)
		return answer

	def request(self, method, url, json=None, **kwargs):
		path = self._path(url, method)
		try:
			self._check_write(method, path, json or {})
		except RuleStop as exc:
			row = self._row(method, path, None, json)
			row.update(status=None, note=f"Stopped before it left: {exc}")
			self.stopped.append(str(exc))
			raise
		row = self._row(method, path, None, json)
		if self.cut:
			self.cut -= 1
			row.update(status=None, note="Line cut on purpose on the laptop; nothing left it.")
			raise requests.ConnectionError("NewConnectionError: Connection refused (cut on purpose)")
		if self.answer_instead:
			status = self.answer_instead.pop(0)
			row.update(
				status=status, note=f"Answered {status} on the laptop in place of the shop; nothing left it."
			)
			return _Made(status, {"code": "answered_on_the_laptop"})
		if self.lose_next_answer:
			self.lose_next_answer = False
			kwargs["timeout"] = (10, self.answer_lost_wait)
			try:
				answer = self.network_request(method, url, json=json, **kwargs)
			except requests.RequestException as exc:
				row.update(
					status=None,
					note=f"Sent; the answer was not waited for on purpose ({type(exc).__name__}).",
				)
				raise
			# The shop answered faster than the wait: lose it here, as a dropped line would.
			self._answered(row, answer)
			row["note"] = "Sent; the shop's answer came back and was dropped on purpose."
			raise requests.ReadTimeout("answer dropped on purpose")
		answer = self.network_request(method, url, json=json, **kwargs)
		self._answered(row, answer)
		if method == "POST" and answer.status_code in (200, 201):
			try:
				number = answer.json().get("id")
			except ValueError:
				number = None
			if number:
				self.created.add(int(number))
		return answer

	# Rules
	# -----

	def _path(self, url, method):
		if method not in ("GET", "POST", "PUT"):
			raise RuleStop(f"{method} is never sent to a shop.")
		if not str(url).startswith(self.shop + API):
			raise RuleStop("A request to an address other than the staging shop's REST API was stopped.")
		return str(url)[len(self.shop + API) :]

	def _check_write(self, method, path, body):
		keys = set(body)
		if method == "POST":
			if path == "products":
				if body.get("status") != "draft" or body.get("catalog_visibility") != "hidden":
					raise RuleStop("A new product that is not a hidden draft was stopped.")
				if not str(body.get("name") or "").startswith("CETECH TEST"):
					raise RuleStop("A new product whose name does not start CETECH TEST was stopped.")
				if keys & FORBIDDEN_IN_A_PRODUCT:
					raise RuleStop("A new product carrying a price or stock was stopped.")
				return
			if re.fullmatch(r"products/\d+/variations", path):
				if body.get("status") != "draft":
					raise RuleStop("A new choice that is not a draft was stopped.")
				if keys & FORBIDDEN_IN_A_PRODUCT:
					raise RuleStop("A new choice carrying a price or stock was stopped.")
				self._may_write(int(path.split("/")[1]))
				return
			if path == "products/categories":
				if not str(body.get("name") or "").startswith("CETECH TEST"):
					raise RuleStop("A new category whose name does not start CETECH TEST was stopped.")
				return
			raise RuleStop(f"A POST to {path} was stopped.")
		if method == "PUT":
			if not re.fullmatch(r"products/\d+(/variations/\d+)?", path):
				raise RuleStop(f"A PUT to {path} was stopped.")
			if keys & {"status", "catalog_visibility"}:
				raise RuleStop("A change carrying a status or a visibility was stopped.")
			if keys & (PRICE_KEYS | SALE_KEYS | STOCK_KEYS):
				if not (keys <= PRICE_KEYS or keys <= SALE_KEYS or keys <= STOCK_KEYS):
					raise RuleStop("A price or stock change carrying anything else was stopped.")
			elif keys & FORBIDDEN_IN_A_PRODUCT:
				raise RuleStop("A product change carrying a price or stock was stopped.")
			numbers = [int(part) for part in path.split("/") if part.isdigit()]
			self._may_write(numbers[-1], parent=numbers[0] if len(numbers) == 2 else None)

	def _may_write(self, number, parent=None):
		allowed = self.created | set(self.may_change.get(self.line, ()))
		if number in allowed or (parent is not None and parent in self.created):
			return
		raise RuleStop(
			f"A change to store number {number}, which this run did not make and this line may not change, was stopped."
		)

	# Keeping
	# -------

	def _row(self, method, path, params, body):
		row = {
			"line": self.line,
			"by": self.by,
			"at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()),
			"method": method,
			"path": path,
			"query": dict(params or {}),
			"sent": _without_seals(body) if body is not None else None,
		}
		self.rows.append(row)
		return row

	def _answered(self, row, answer):
		row["status"] = answer.status_code
		try:
			data = answer.json()
		except ValueError:
			data = None
		row["answer"] = short(data, row["path"])
		total = (answer.headers or {}).get("X-WP-Total")
		if total is not None:
			row["total"] = total

	def for_line(self, line):
		return [row for row in self.rows if row["line"] == line]

	def writes(self, line=None):
		return [row for row in self.rows if row["method"] != "GET" and (line is None or row["line"] == line)]

	def left_the_laptop(self, line=None):
		"""Requests that reached the network (or the stand-in), not cut or answered on the laptop."""
		return [
			row
			for row in self.rows
			if (line is None or row["line"] == line) and "on the laptop" not in str(row.get("note") or "")
		]


class _Made:
	"""An answer made on the laptop in place of the shop's."""

	def __init__(self, status, body):
		self.status_code = status
		self._body = body
		self.headers = {}

	def json(self):
		return self._body


def short(data, path=""):
	"""The answer, cut to what the evidence needs. A shop's system status keeps only version and currency."""
	if path == "system_status" and isinstance(data, dict):
		return {
			"version": (data.get("environment") or {}).get("version"),
			"currency": (data.get("settings") or {}).get("currency"),
		}
	if isinstance(data, list):
		return [short(row) for row in data[:20]]
	if not isinstance(data, dict):
		return data
	if "code" in data and "id" not in data:
		return {"code": data.get("code"), "message": str(data.get("message") or "")[:200]}
	kept = {key: data[key] for key in KEPT_FIELDS if key in data}
	if "categories" in data:
		kept["categories"] = [row.get("id") for row in data.get("categories") or []]
	if "images" in data:
		kept["images"] = [{"id": row.get("id"), "name": row.get("name")} for row in data.get("images") or []]
	if "attributes" in data:
		kept["attributes"] = [
			{key: row.get(key) for key in ("id", "name", "option", "options", "variation") if key in row}
			for row in data.get("attributes") or []
		]
	if "variations" in data:
		kept["variations"] = list(data.get("variations") or [])
	return kept


def _without_seals(body):
	text = json.dumps(body, default=str)
	text = re.sub(r"(/bridge-picture/[^/\"]+/\d+/)[0-9a-f]{20,}(/)", r"\1(seal)\2", text)
	return json.loads(text)
