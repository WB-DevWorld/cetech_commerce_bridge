"""A stand-in for the staging shop, for proving the sending sheet's runner on a laptop site.

It answers the WooCommerce REST requests the store app makes, from what it holds, as WooCommerce
11.3.1 does (read on the staging server on 28 Nov 2026): products and choices, categories, a SKU
or web address looked up across products and choices, pictures fetched from an address (one on
the laptop is refused, as WordPress refuses it), prices, sale prices and stock. It deletes
nothing, ever. Nothing in it reaches a network.

The three named products of the sheet are held with made-up words, in the shape the staging shop
gives them.
"""

import copy
import re
from urllib.parse import urlparse

API = "/wp-json/wc/v3/"


class Answer:
	"""What `requests` would give back: a status, a body, the WordPress paging headers."""

	def __init__(self, status=200, body=None, total=None):
		self.status_code = status
		self._body = body if body is not None else {}
		self.headers = {}
		if total is not None:
			self.headers = {"X-WP-Total": str(total), "X-WP-TotalPages": "1"}

	def json(self):
		return copy.deepcopy(self._body)


def refused(status, code):
	return Answer(status, {"code": code, "message": code, "data": {"status": status}})


class StandInShop:
	"""Holds products, choices, categories and pictures; answers GET, POST and PUT."""

	def __init__(self):
		self.products = {}
		self.categories = {812: {"id": 812, "name": "Chisels", "parent": 0, "slug": "chisels"}}
		self.media = {}
		self.next_id = 90000
		self.version = "11.3.1"
		self.currency = "USD"
		self.key = None  # (consumer key, consumer secret) the stand-in accepts; None takes any
		self._named()

	# The named products, as the staging shop shapes them (words made up)
	# ------------------------------------------------------------------

	def _named(self):
		self.media[21083] = {
			"id": 21083,
			"name": "wofeng wood chisel",
			"src": "https://staging.cetechbpa.com/wp-content/uploads/2025/01/wofeng-wood-chisel.jpg",
		}
		self.products[21082] = self._product(
			id=21082,
			name="Wofeng Wood Chisel",
			slug="wofeng-wood-chisel",
			sku="wofeng-wood-chisel",
			type="simple",
			status="publish",
			catalog_visibility="visible",
			short_description="<p>A sharp wood chisel.</p>",
			description="<p>Made of steel.</p>",
			regular_price="4.50",
			categories=[{"id": 812, "name": "Chisels", "slug": "chisels"}],
			images=[dict(self.media[21083])],
		)
		self.media[19981] = {
			"id": 19981,
			"name": "security door g896",
			"src": "https://staging.cetechbpa.com/wp-content/uploads/2025/08/g896.jpg",
		}
		self.products[19980] = self._product(
			id=19980,
			name="Security Door G896",
			slug="security-door-g896-multiple-sizes-available-for-homes-and-offices",
			sku="security-door-g896-multiple-sizes-available-for-homes-and-offices",
			type="variable",
			status="publish",
			catalog_visibility="visible",
			attributes=[
				{
					"id": 3,
					"name": "Size",
					"slug": "pa_size",
					"position": 0,
					"visible": True,
					"variation": True,
					"options": ["90 x 210", "100 x 210", "120 x 210"],
				}
			],
			images=[dict(self.media[19981])],
			variations=[20581, 20582, 20583],
		)
		for number, size, price in (
			(20581, "90 x 210", "450.00"),
			(20582, "100 x 210", "480.00"),
			(20583, "120 x 210", "520.00"),
		):
			self.products[number] = self._product(
				id=number,
				parent_id=19980,
				type="variation",
				sku=str(number),
				status="publish",
				regular_price=price,
				attributes=[{"id": 3, "name": "Size", "option": size}],
			)
		self.media[23694] = {
			"id": 23694,
			"name": "9 epica pincers",
			"src": "https://staging.cetechbpa.com/wp-content/uploads/2025/01/9-epica-pincers.jpg",
		}
		self.products[23693] = self._product(
			id=23693,
			name='9" Epica Pincers',
			slug="9-epica-pincers",
			sku="9-epica-pincers",
			type="simple",
			status="publish",
			catalog_visibility="visible",
			regular_price="6.00",
			images=[dict(self.media[23694])],
		)

	def _product(self, **fields):
		product = {
			"id": None,
			"name": "",
			"slug": "",
			"sku": "",
			"type": "simple",
			"status": "publish",
			"catalog_visibility": "visible",
			"description": "",
			"short_description": "",
			"regular_price": "",
			"sale_price": "",
			"date_on_sale_from": None,
			"date_on_sale_to": None,
			"on_sale": False,
			"manage_stock": False,
			"stock_quantity": None,
			"stock_status": "instock",
			"categories": [],
			"images": [],
			"attributes": [],
			"default_attributes": [],
			"variations": [],
			"parent_id": 0,
			"date_modified": "2026-01-23T10:00:00",
		}
		product.update(fields)
		return product

	def _number(self):
		self.next_id += 1
		return self.next_id

	# GET
	# ---

	def get(self, url, params=None, **kwargs):
		params = dict(params or {})
		path = url.split(API, 1)[1]
		if self.key and kwargs.get("auth") != self.key:
			return refused(401, "woocommerce_rest_authentication_error")
		if path == "system_status":
			return Answer(
				200, {"environment": {"version": self.version}, "settings": {"currency": self.currency}}
			)
		if path == "products":
			rows = [row for row in self.products.values() if row["type"] != "variation" or params.get("sku")]
			if params.get("sku"):
				wanted = set(str(params["sku"]).split(","))
				rows = [row for row in rows if row.get("sku") in wanted]
			if params.get("slug"):
				rows = [
					row for row in rows if row["type"] != "variation" and row.get("slug") == params["slug"]
				]
			if params.get("search"):
				rows = [row for row in rows if str(params["search"]).lower() in row.get("name", "").lower()]
			if params.get("search_sku"):
				rows = [
					row
					for row in self.products.values()
					if str(params["search_sku"]).lower() in str(row.get("sku")).lower()
				]
			total = len(rows)
			rows = rows[: int(params.get("per_page") or 10)]
			return Answer(200, [self._shown(row) for row in rows], total=total)
		one = re.fullmatch(r"products/(\d+)", path)
		if one:
			row = self.products.get(int(one.group(1)))
			if not row or row["type"] == "variation":
				return refused(404, "woocommerce_rest_product_invalid_id")
			return Answer(200, self._shown(row))
		choice = re.fullmatch(r"products/(\d+)/variations/(\d+)", path)
		if choice:
			row = self.products.get(int(choice.group(2)))
			if not row or row.get("parent_id") != int(choice.group(1)):
				return refused(404, "woocommerce_rest_product_variation_invalid_id")
			return Answer(200, self._shown(row))
		choices = re.fullmatch(r"products/(\d+)/variations", path)
		if choices:
			rows = [row for row in self.products.values() if row.get("parent_id") == int(choices.group(1))]
			return Answer(200, [self._shown(row) for row in rows], total=len(rows))
		if path == "products/categories":
			rows = [
				row
				for row in self.categories.values()
				if str(params.get("search", "")).lower() in row["name"].lower()
				and ("parent" not in params or int(row["parent"]) == int(params["parent"]))
			]
			return Answer(200, copy.deepcopy(rows), total=len(rows))
		category = re.fullmatch(r"products/categories/(\d+)", path)
		if category:
			row = self.categories.get(int(category.group(1)))
			return Answer(200, copy.deepcopy(row)) if row else refused(404, "woocommerce_rest_term_invalid")
		return refused(404, "rest_no_route")

	# POST and PUT
	# ------------

	def request(self, method, url, json=None, **kwargs):
		path = url.split(API, 1)[1]
		if self.key and kwargs.get("auth") != self.key:
			return refused(401, "woocommerce_rest_authentication_error")
		body = copy.deepcopy(json or {})
		if method == "POST" and path == "products/categories":
			name, parent = body.get("name", ""), int(body.get("parent") or 0)
			if any(row["name"] == name and row["parent"] == parent for row in self.categories.values()):
				return refused(400, "term_exists")
			number = self._number()
			self.categories[number] = {
				"id": number,
				"name": name,
				"parent": parent,
				"slug": name.lower().replace(" ", "-"),
			}
			return Answer(201, copy.deepcopy(self.categories[number]))
		if method == "POST" and path == "products":
			return self._save(None, body, parent=None)
		new_choice = re.fullmatch(r"products/(\d+)/variations", path)
		if method == "POST" and new_choice:
			parent = self.products.get(int(new_choice.group(1)))
			if not parent or parent["type"] != "variable":
				return refused(404, "woocommerce_rest_product_invalid_id")
			return self._save(None, body, parent=parent)
		one = re.fullmatch(r"products/(\d+)", path)
		if method == "PUT" and one:
			row = self.products.get(int(one.group(1)))
			if not row or row["type"] == "variation":
				# WooCommerce 11.3.1 answers a change at a number it lacks with 400, not 404.
				return refused(400, "woocommerce_rest_product_invalid_id")
			return self._save(row, body, parent=None)
		choice = re.fullmatch(r"products/(\d+)/variations/(\d+)", path)
		if method == "PUT" and choice:
			row = self.products.get(int(choice.group(2)))
			if not row or row.get("parent_id") != int(choice.group(1)):
				return refused(400, "woocommerce_rest_product_variation_invalid_id")
			return self._save(row, body, parent=self.products.get(int(choice.group(1))))
		return refused(404, "rest_no_route")

	def _save(self, row, body, parent):
		sku = body.get("sku")
		if sku and any(other.get("sku") == sku and other is not row for other in self.products.values()):
			return refused(400, "product_invalid_sku")
		images = None
		if "images" in body:
			# As WooCommerce 11.3.1 does (met on staging, 30 Nov 2026): a picture's fields are checked
			# against the REST schema, and a null name or address refuses the whole product.
			for image in body.get("images") or []:
				if any(image.get(key, "") is None for key in ("name", "src", "alt")):
					return refused(400, "rest_invalid_param")
			images = []
			for image in body.pop("images") or []:
				if image.get("id"):
					found = self.media.get(int(image["id"]))
					if not found:
						return refused(400, "woocommerce_product_invalid_image_id")
					if image.get("name"):
						found["name"] = image["name"]
					images.append(dict(found))
					continue
				address = urlparse(str(image.get("src") or ""))
				if address.hostname in (None, "", "localhost", "127.0.0.1") or address.scheme not in (
					"http",
					"https",
				):
					# WordPress refuses an address on the sending laptop ("A valid URL was not provided").
					return refused(400, "woocommerce_product_image_upload_error")
				number = self._number()
				self.media[number] = {
					"id": number,
					"name": image.get("name") or address.path.rsplit("/", 1)[-1],
					"src": f"https://staging.cetechbpa.com/wp-content/uploads/2026/11/{number}.jpg",
				}
				images.append(dict(self.media[number]))
		if row is None:
			row = self._product(id=self._number())
			if parent is not None:
				row.update(type="variation", parent_id=parent["id"], status="publish")
				parent["variations"].append(row["id"])
			self.products[row["id"]] = row
			created = True
		else:
			created = False
		for key, value in body.items():
			if key in ("categories",):
				row[key] = [dict(self.categories.get(int(item["id"]), {"id": item["id"]})) for item in value]
			elif key in row:
				row[key] = value
			# A field WooCommerce does not know (such as catalogue_seo) is left aside, as WordPress does.
		if images is not None:
			row["images"] = images
		if "stock_quantity" in body or "manage_stock" in body:
			if row["manage_stock"] and row["stock_quantity"] is not None:
				row["stock_status"] = "instock" if int(row["stock_quantity"]) > 0 else "outofstock"
		row["on_sale"] = bool(row.get("sale_price")) and (
			not row.get("regular_price") or float(row["sale_price"]) < float(row["regular_price"])
		)
		row["date_modified"] = "2026-11-28T16:00:00"
		return Answer(201 if created else 200, self._shown(row))

	def _shown(self, row):
		return copy.deepcopy(row)
