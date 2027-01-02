# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The WooCommerce sender: hands one product or variation from the send list to a store.

It is the send list's sender for stores of the kind ``woocommerce`` (`hooks.py`). Nothing goes
unless all of these hold, and the send list says which one is missing:

- the store's External Instance and its External System are enabled, and the instance is Live;
- the store has a Bridge Store Connection with a key made for Read and Write;
- a System Manager ticked Sending to This Store Is Allowed on that connection.

What it does with a change:

- **A record the store does not have yet** (the PIM holds no store number for it). It first
  looks at the store for the same SKU, or the same web path (`slug`) when there is no SKU. If the store has
  one, it creates nothing and stops for a person: the existing product is matched first, so
  the PIM keeps its number. Otherwise it creates the record as a hidden draft, or as Pending review
  where the connection says so (`New Products Arrive As`), and reads it back.
- **A record the store has** (the PIM holds its number). It changes the copy, never the
  status or the visibility: a product that is live at the store stays live, a draft stays a
  draft. An empty list of pictures, categories or attributes is left out, so that it never
  clears what the store has.
- **A product's search title and description** go only when the connection's Send the Search
  Title and Description To names the store's SEO plugin, in that plugin's own fields, and only
  those the sealed listing has (`woocommerce/search_fields.py`). The choice is read at the
  moment of sending. The plan's ``catalogue_seo`` itself is never sent.
- **A product's words for places, and for this shop alone** go only while the connection's Send Words
  for Places and for This Shop is ticked, in one field of the product's own data
  (`woocommerce/local_words.py`). The tick is read at the moment of sending.
- **A product's details** go only while Send Product Details is ticked, for the shop's own fields
  (`woocommerce/product_details.py`). This tick too is read at the moment of sending.
- **A category the store does not have** (`catalogue.category.create`). It looks for one of the
  same name under the same parent first; if there is one, it creates nothing and a person maps
  it on The Map. Otherwise it creates it. A category the store has is never changed.
- **A stock figure** (`stock.level.save`, from `woocommerce/stock.py`): how many can be sold, for a
  product the store has. It never creates a product.
- **A price** (`price.regular.save`, from `woocommerce/prices.py`): the normal price from the price
  list chosen on the connection, for a product the store has. It never empties a price or sets
  one to nought.
- **A sale price** (`price.sale.save`, from the sale price list chosen on the connection): the sale
  price and its start and end dates, or the end of a sale the store app had sent. Nothing else.
  Before an end it reads the product, and clears the sale price and dates only when the store
  still shows the sale the store app sent; a sale set at the store is left as it is.
- **An order's status** (`order.status.save`, from `woocommerce/order_progress.py`): an order the
  store has becomes completed once ERPNext has delivered it. It reads the order first, and changes
  it only from processing or on hold; any other status stops for a person. Only the status is
  sent, never anything else about the order. WooCommerce emails the customer when it happens.
- **A Delivery Engine shipment** (`delivery_engine.shipment.advance`, from
  `woocommerce/engine_progress.py`): its carrier, tracking number and link, then its status, one
  step at a time up to processing, dispatched, out for delivery or delivered, through the engine's
  own routes. It reads the shipment first and never moves it back. Never the order itself.
- **A B2BKing group's price** (`price.group.save`, from `woocommerce/b2bking.py`): one product's
  price for one wholesale group, in B2BKing's own field for that group. Nothing else.
- **A product's quantity prices** (`price.tiers.save`, from `woocommerce/quantity_tiers.py`): what one
  piece costs from each quantity, for everyone or for one wholesale group, in B2BKing's own field for
  them. They are taken away only while the store still shows what the store app sent.
- **A stop** (`catalogue.product.stop`, from `woocommerce/stops.py`): a product the PIM keeps back becomes
  private at the store. It asks the PIM and reads the product first, and changes only one that is still
  kept back and still shown. The store app never puts it back on sale.
- **A new product put on sale** (`catalogue.product.publish`, from `woocommerce/arrivals.py`): only one the
  store app made there, only while Put New Products on Sale by Themselves is ticked, and only when the
  store shows it complete at that moment and nobody has changed its status.
- It never deletes anything. A product or variation is sent without a price; a price goes only
  as a change of its own.
- **A price, sale price or group price for a choice** (``products/<main>/variations/<choice>``) is
  held back for a person when the store counts the choices' stock on the main product at 0 or
  none and the choice still shows in stock: saving any choice then makes WooCommerce mark them all
  out of stock (`choices_would_go_out_of_stock`). It reads the main product first, and the choice
  only when that count is 0 or none. Always on; it only holds back.

It writes nothing to the database. The send list records what came of each attempt.
"""

import dataclasses
import hashlib
import html
import json
import re

import frappe

from cetech_commerce_bridge.package_sizes import GRAMS, MILLIMETRES, SIZES, in_unit
from cetech_commerce_bridge.picture_store.copies import READY, TAKEN_DOWN, WAITING, current_copy, ready_jpeg
from cetech_commerce_bridge.picture_store.documents import documents_of
from cetech_commerce_bridge.sending import (
	HELD_NO_CONNECTION,
	HELD_SENDING_NOT_ALLOWED,
	OUTCOME_FAILED,
	OUTCOME_NOT_CONFIRMED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
)
from cetech_commerce_bridge.sending.senders import SendResult
from cetech_commerce_bridge.sending.store_ids import reference_of
from cetech_commerce_bridge.woocommerce import local_words, product_details, shop_skus
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	READ_AND_WRITE,
	AnswerLost,
	SendingNotAllowed,
	StoreRefused,
	StoreUnreachable,
	StoreWriter,
)
from cetech_commerce_bridge.woocommerce.picture_links import make_link
from cetech_commerce_bridge.woocommerce.search_fields import for_store
from cetech_commerce_bridge.woocommerce.search_fields import read_back as search_read_back

PRODUCT = "catalogue.product.save"
VARIATION = "catalogue.variation.save"
CATEGORY = "catalogue.category.create"
STOCK = "stock.level.save"
PRICE = "price.regular.save"
SALE = "price.sale.save"
GROUP_PRICE = "price.group.save"
# A product's quantity prices, for B2BKing (woocommerce/quantity_tiers.py).
QUANTITY_PRICE = "price.tiers.save"
# A product's price in each currency, for WPML (woocommerce/currency_prices.py).
CURRENCY_PRICES = "price.currencies.save"
STOP = "catalogue.product.stop"
PUBLISH = "catalogue.product.publish"
ORDER_STATUS = "order.status.save"
# A Delivery Engine shipment's tracking and status (woocommerce/engine_progress.py).
ENGINE_SHIPMENT = "delivery_engine.shipment.advance"
OPERATIONS = (
	PRODUCT,
	VARIATION,
	CATEGORY,
	STOCK,
	PRICE,
	SALE,
	ORDER_STATUS,
	GROUP_PRICE,
	QUANTITY_PRICE,
	CURRENCY_PRICES,
	STOP,
	PUBLISH,
	ENGINE_SHIPMENT,
)
# Changes whose payload is not a document of the store's.
NO_DOCUMENT = (
	STOCK,
	PRICE,
	SALE,
	ORDER_STATUS,
	GROUP_PRICE,
	QUANTITY_PRICE,
	CURRENCY_PRICES,
	STOP,
	PUBLISH,
	ENGINE_SHIPMENT,
)
# The only status the store app gives an order, and the only ones it changes an order from.
ORDER_STATUSES_SET = ("completed",)
ORDER_CHANGED_FROM = ("processing", "on-hold")
ORDER_PATH = re.compile(r"^orders/\d{1,20}$")
# What WooCommerce takes as a price: digits, and at most two after the point. Never empty.
PRICE_SHAPE = re.compile(r"^\d{1,10}(\.\d{1,2})?$")
# A sale's start or end, as the store app writes it: a day and a time, no zone.
DATE_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
DAY_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PRODUCT_PATH = re.compile(r"^products/\d{1,20}$")
# A choice of a product with choices, as its store address names it.
CHOICE_PATH = re.compile(r"^products/(\d{1,20})/variations/(\d{1,20})$")

# Set only when the store does not have the record yet. Never sent to change one it has.
ON_CREATE_ONLY = ("status", "catalog_visibility")
# Left out when empty, so that an empty list never clears what the store holds.
NOT_WHEN_EMPTY = ("images", "categories", "attributes", "default_attributes")
# A store that says it is busy or down for a moment: nothing was done, try later.
BUSY = (429, 503)
# A store that broke while it may have been acting on the request.
UNSURE = (500, 502, 504)
WAIT_FOR_MAIN_PRODUCT_SECONDS = 300
# The address the shop helper `shop_helpers/cetech-shared-pictures.php` adds, and where that file
# looks for a product's documents.
SHARED_PICTURES = "cetech/shared-pictures"
DOCUMENTS_META = "_cetech_documents"
# New Products Arrive As, on the connection, and the mark by which the shop helper
# `shop_helpers/cetech-new-arrivals.php` lists them.
PENDING_REVIEW = "Pending Review"
ARRIVAL_META = "_cetech_new_arrival"


class Sender:
	@staticmethod
	def store_held_reason(external_instance):
		"""Why nothing may go to this store now, or None. Reads only."""
		connection = _connection_of(external_instance)
		if not connection:
			return HELD_NO_CONNECTION
		if connection.key_access != READ_AND_WRITE or not connection.sending_allowed:
			return HELD_SENDING_NOT_ALLOWED
		return None

	@staticmethod
	def look_first(change, commit=True):
		"""What the shop sold since the last stock figure (stock_first_look.py), and what it shows before a
		price goes (price_first_look.py). Nothing for other changes."""
		if change.operation == PRICE:
			from cetech_commerce_bridge.woocommerce import price_first_look

			return price_first_look.look_first(change)
		if change.operation == CURRENCY_PRICES:
			from cetech_commerce_bridge.woocommerce import currency_prices

			return currency_prices.look_first(change)
		if change.operation != STOCK:
			return None
		from cetech_commerce_bridge.woocommerce import stock_first_look

		return stock_first_look.look_first(change, commit)

	def send(self, change):
		operation = change.get("operation")
		if operation not in OPERATIONS:
			return SendResult(
				OUTCOME_REFUSED,
				error_code="unknown_operation",
				message=f"The WooCommerce sender does not know the kind of change {operation}.",
			)
		store = change.get("store") or {}
		connection = _connection_of(store.get("external_instance"))
		if not connection:
			return SendResult(OUTCOME_FAILED, error_code="no_connection", message=HELD_NO_CONNECTION)
		try:
			writer = StoreWriter(connection.name)
		except SendingNotAllowed as exc:
			return SendResult(OUTCOME_FAILED, error_code="sending_not_allowed", message=str(exc))
		except StoreRefused as exc:
			return SendResult(OUTCOME_REFUSED, error_code="store_address", message=str(exc))

		document = dict((change.get("payload") or {}).get("document") or {})
		if not document and operation not in NO_DOCUMENT:
			return SendResult(
				OUTCOME_REFUSED, error_code="empty_change", message="The change holds nothing to send."
			)
		if operation == ORDER_STATUS:
			return _order_status(writer, change.get("payload") or {})
		if operation == STOP:
			return _stop(writer, change.get("payload") or {}, store.get("external_instance"))
		if operation == PUBLISH:
			return _publish(writer, change.get("payload") or {}, store.get("external_instance"))
		if operation == ENGINE_SHIPMENT:
			from cetech_commerce_bridge.woocommerce import engine_progress

			return engine_progress.send(writer, change)
		if operation == STOCK:
			return _stock(writer, change.get("payload") or {})
		if operation == PRICE:
			return _price(writer, change.get("payload") or {})
		if operation == SALE:
			return _sale(writer, change.get("payload") or {})
		if operation == GROUP_PRICE:
			from cetech_commerce_bridge.woocommerce.b2bking import send_group_price

			return send_group_price(writer, change.get("payload") or {})
		if operation == QUANTITY_PRICE:
			from cetech_commerce_bridge.woocommerce import quantity_tiers

			return quantity_tiers.send(writer, change.get("payload") or {})
		if operation == CURRENCY_PRICES:
			from cetech_commerce_bridge.woocommerce import currency_prices

			return currency_prices.send(writer, change.get("payload") or {})
		if operation == CATEGORY:
			return _category(writer, document, store)
		base = "products"
		if operation == VARIATION:
			parent = store.get("waits_for_reference")
			if not parent:
				return SendResult(
					OUTCOME_FAILED,
					error_code="main_product_missing",
					message="Its main product is not at the store yet.",
					retry_after_seconds=WAIT_FOR_MAIN_PRODUCT_SECONDS,
				)
			base = f"products/{_number(parent)}/variations"

			if (codes := document.pop("pim_version_pictures", None)) is not None:
				pictures = _version_pictures(store.get("external_instance"), codes)
				if pictures is None:
					return SendResult(
						OUTCOME_FAILED,
						error_code="pictures_not_there",
						message="The pictures of this choice are not on its main product at the store yet.",
						retry_after_seconds=WAIT_FOR_MAIN_PRODUCT_SECONDS,
					)
				document.update(pictures)

		sizes_note = ""
		if package := document.pop("pim_package", None):
			sizes, sizes_note = _package_fields(writer, package)
			document.update(sizes)

		# A product's search title and description, in the chosen SEO plugin's fields; a choice gets
		# none. Never the plan's own catalogue_seo.
		document, note = for_store(document, connection.seo_fields if operation == PRODUCT else None)
		note = f"{note}{sizes_note}"
		# Its words for places and for this shop alone, while the connection says that they go.
		document, more = local_words.for_store(
			document, connection.send_local_words if operation == PRODUCT else False
		)
		note += more
		document = product_details.for_store(
			document, connection.send_product_details if operation == PRODUCT else False
		)
		other_sku = document.pop(shop_skus.PLAN_KEY, None)
		known = store.get("known_reference")
		try:
			if known:
				return _change(writer, base, _number(known), document, note)
			return _create(
				writer, base, document, operation, note, connection.new_products_arrive_as, other_sku
			)
		except ValueError as exc:
			return SendResult(OUTCOME_REFUSED, error_code="bad_reference", message=str(exc))


def _package_fields(writer, package):
	"""A pack's weight and size as WooCommerce takes them, in the store's own units (its settings), and
	a sentence when they could not go. The product goes either way."""
	try:
		weight_unit, size_unit = (
			(writer.get(f"settings/products/woocommerce_{name}_unit").data or {}).get("value")
			for name in ("weight", "dimension")
		)
	except (StoreRefused, StoreUnreachable) as exc:
		return {}, f" The packed size and weight were left out: the store did not say its units ({exc})."
	fields = {}
	if weight := in_unit(package.get("weight_g"), GRAMS, None, to=weight_unit):
		fields["weight"] = _figure(weight)
	sizes = {
		size: _figure(value)
		for size in SIZES
		if (value := in_unit(package.get(f"{size}_mm"), MILLIMETRES, None, to=size_unit))
	}
	if sizes:
		fields["dimensions"] = sizes
	return fields, ""


def _figure(value):
	"""2.5 as "2.5" and 3.0 as "3": WooCommerce keeps weights and sizes as text."""
	return f"{value:.4f}".rstrip("0").rstrip(".")


def _stock(writer, payload):
	"""Tell the store how many of a product it has can be sold. Only for a product the store has."""
	path = str(payload.get("path") or "")
	quantity = payload.get("stock_quantity")
	if not path.startswith("products/") or ".." in path or not isinstance(quantity, int) or quantity < 0:
		return SendResult(
			OUTCOME_REFUSED, error_code="bad_stock", message="The stock change is not complete."
		)
	try:
		answer = writer.change(path, {"manage_stock": True, "stock_quantity": quantity})
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return _again(_lost(exc))
	except StoreRefused as exc:
		if _not_at_store(exc):
			return SendResult(
				OUTCOME_REFUSED,
				error_code="not_at_store",
				message=f"The store has no product at {path} any more. Check the store number the PIM keeps.",
			)
		return _again(_refused(exc, sent=True))
	shown = (answer.data or {}).get("stock_quantity") if isinstance(answer.data, dict) else None
	number = path.rsplit("/", 1)[-1]
	if shown != quantity:
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message=f"Stock {quantity} sent; the store shows {shown}.",
		)
	return SendResult(
		OUTCOME_SENT, external_reference=number, message=f"The store shows {quantity} that can be sold."
	)


def _stop(writer, payload, external_instance):
	"""Take a product the PIM keeps back off sale: private, so that no customer sees it. Nothing else."""
	from cetech_commerce_bridge.woocommerce.stops import is_stopped

	path = str(payload.get("path") or "")
	if not PRODUCT_PATH.match(path):
		return SendResult(OUTCOME_REFUSED, error_code="bad_stop", message="The stop is not complete.")
	number = path.rsplit("/", 1)[-1]
	if not is_stopped(external_instance, number, payload.get("product")):
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message="The PIM allows this product here again, so nothing was changed at the store.",
			nothing_told=True,
		)
	gone = f"The store has no product number {number} any more, so there is nothing to take off sale. Cancel this change."
	try:
		now = writer.get(path, {"_fields": "id,status"}).data
		if (now or {}).get("status") != "publish":
			return SendResult(
				OUTCOME_SENT,
				external_reference=number,
				message="The store does not show this product to customers. Nothing was changed.",
				nothing_told=True,
			)
		answer = writer.change(path, {"status": "private"})
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return _again(_lost(exc))
	except StoreRefused as exc:
		if _not_at_store(exc):
			return SendResult(OUTCOME_REFUSED, error_code="not_at_store", message=gone)
		return _again(_refused(exc, sent=True))
	shown = (answer.data or {}).get("status") if isinstance(answer.data, dict) else None
	if shown == "publish":
		return SendResult(
			OUTCOME_REFUSED,
			error_code="still_on_sale",
			message="The store took the change and still shows the product. Take it off sale at the store by hand.",
		)
	return SendResult(
		OUTCOME_SENT,
		external_reference=number,
		message=f"Off sale: the store shows the product as {shown}. To sell it again, publish it at the store.",
	)


def _publish(writer, payload, external_instance):
	"""Put a new product, or a new choice of one, on sale: looked at once more, and only as it arrived."""
	from cetech_commerce_bridge.woocommerce import arrivals

	path = str(payload.get("path") or "")
	choice = CHOICE_PATH.match(path)
	if not choice and not PRODUCT_PATH.match(path):
		return SendResult(OUTCOME_REFUSED, error_code="bad_publish", message="The change is not complete.")
	number = path.rsplit("/", 1)[-1]

	def left(why):
		return SendResult(OUTCOME_SENT, external_reference=number, message=why, nothing_told=True)

	if not arrivals.is_on(external_instance):
		return left(
			"Put New Products on Sale by Themselves is no longer ticked, so nothing was changed at the store."
		)
	try:
		now, choices = arrivals.read_one(writer, path)
		if now.get("status") not in arrivals.NOT_YET:
			return left(
				f"The store shows it as {now.get('status') or 'having no status'} already. Nothing was changed."
			)
		if lacks := arrivals.lacks(external_instance, payload.get("product"), now, choices, bool(choice)):
			return left(f"Not put on sale: {' '.join(lacks)}")
		body = {"status": "publish"}
		if not choice:
			body["catalog_visibility"] = "visible"
			if any(row.get("key") == ARRIVAL_META for row in now.get("meta_data") or []):
				body["meta_data"] = [{"key": ARRIVAL_META, "value": ""}]
		answer = writer.change(path, body)
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return _again(_lost(exc))
	except StoreRefused as exc:
		if _not_at_store(exc):
			return SendResult(
				OUTCOME_REFUSED,
				error_code="not_at_store",
				message=f"The store has nothing at {path} any more, so there is nothing to put on sale. Cancel this change.",
			)
		return _again(_refused(exc, sent=True))
	shown = (answer.data or {}).get("status") if isinstance(answer.data, dict) else None
	if shown != "publish":
		return SendResult(
			OUTCOME_REFUSED,
			error_code="not_published",
			message=f"The store took the change and shows it as {shown or 'having no status'}. Publish it at the store by hand.",
		)
	return SendResult(
		OUTCOME_SENT, external_reference=number, message="On sale: the store shows it as published."
	)


def _price(writer, payload):
	"""Tell the store a product's normal price. Only for a product the store has; never empty or nought."""
	path = str(payload.get("path") or "")
	price = str(payload.get("regular_price") or "")
	if not path.startswith("products/") or ".." in path or not PRICE_SHAPE.match(price) or float(price) <= 0:
		return SendResult(
			OUTCOME_REFUSED,
			error_code="bad_price",
			message="The price is empty, nought, or has more than two figures after the point, so it was not sent. Check the item's price in the price list.",
		)
	if held := choices_would_go_out_of_stock(writer, path):
		return held
	try:
		answer = writer.change(path, {"regular_price": price})
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return _lost(exc)
	except StoreRefused as exc:
		if _not_at_store(exc):
			return SendResult(
				OUTCOME_REFUSED,
				error_code="not_at_store",
				message=f"The store has no product at {path} any more. Check the store number the PIM keeps.",
			)
		return _refused(exc, sent=True)
	shown = (answer.data or {}).get("regular_price") if isinstance(answer.data, dict) else None
	number = path.rsplit("/", 1)[-1]
	if shown is None or _same_price(shown, price) is False:
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message=f"Price {price} sent; the store shows {shown}.",
		)
	return SendResult(OUTCOME_SENT, external_reference=number, message=f"The store shows the price {price}.")


def _sale(writer, payload):
	"""Tell the store a product's sale price and its dates, or that the sale ends. Nothing else."""
	path = str(payload.get("path") or "")
	sale = str(payload.get("sale_price") or "")
	dates = [payload.get("date_on_sale_from"), payload.get("date_on_sale_to")]
	if (
		not path.startswith("products/")
		or ".." in path
		or (sale and (not PRICE_SHAPE.match(sale) or float(sale) <= 0))
		or any(date and not DATE_SHAPE.match(str(date)) for date in dates)
		or (not sale and any(dates))
	):
		return SendResult(
			OUTCOME_REFUSED,
			error_code="bad_sale",
			message="The sale price is nought or has more than two figures after the point, or a sale date is not complete, so it was not sent. Check the item's price and its Valid From and Valid Upto in the sale price list.",
		)
	# Empty strings, never null: WooCommerce applies a field only when the request holds it with a
	# value (`isset`), so null would leave an old sale date in place (read in 11.3.1, 6 Dec 2026).
	body = {"sale_price": sale, "date_on_sale_from": dates[0] or "", "date_on_sale_to": dates[1] or ""}
	if not sale and (left := _sale_left_at_store(writer, path, payload.get("ends"))):
		return left
	if held := choices_would_go_out_of_stock(writer, path):
		return held
	try:
		answer = writer.change(path, body)
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return _lost(exc)
	except StoreRefused as exc:
		if _not_at_store(exc):
			return SendResult(
				OUTCOME_REFUSED,
				error_code="not_at_store",
				message=f"The store has no product at {path} any more. Check the store number the PIM keeps.",
			)
		return _refused(exc, sent=True)
	shown = (answer.data or {}).get("sale_price") if isinstance(answer.data, dict) else None
	number = path.rsplit("/", 1)[-1]
	if not sale:
		after = answer.data if isinstance(answer.data, dict) else {}
		if shown or after.get("date_on_sale_from") or after.get("date_on_sale_to"):
			return SendResult(
				OUTCOME_SENT,
				external_reference=number,
				message=f"The end of the sale was sent, but the store still shows {_sale_words(after)}. Look at the product at the store.",
			)
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message="The sale ended at the store: the product has no sale price and no sale dates now.",
		)
	if shown is None or _same_price(shown, sale) is False:
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message=f"Sale price {sale} sent; the store shows {shown}.",
		)
	return SendResult(
		OUTCOME_SENT, external_reference=number, message=f"The store shows the sale price {sale}."
	)


def _order_status(writer, payload):
	"""Change one order's status at the store, and nothing else about it.

	Only an order the store has, and only from processing or on hold: the order is read first, and
	any other status stops for a person. An order the store already shows in that status is left as
	it is.
	"""
	path = str(payload.get("path") or "")
	status = str(payload.get("status") or "")
	if not ORDER_PATH.match(path) or status not in ORDER_STATUSES_SET:
		return SendResult(
			OUTCOME_REFUSED,
			error_code="bad_order_status",
			message="The change of the order's status is not complete, so it was not sent.",
		)
	number = path.rsplit("/", 1)[-1]
	gone = (
		f"The store has no order number {number} any more. Look for it at the store, then Cancel this change."
	)
	try:
		now = writer.get(path).data
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except StoreRefused as exc:
		if exc.status == 404:
			return SendResult(OUTCOME_REFUSED, error_code="not_at_store", message=gone)
		return _refused(exc, sent=False)
	current = str((now or {}).get("status") or "") if isinstance(now, dict) else ""
	if current == status:
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message=f"The store already shows order {number} as {status}. Nothing was changed.",
		)
	if current not in ORDER_CHANGED_FROM:
		return SendResult(
			OUTCOME_REFUSED,
			error_code="order_status_at_store",
			message=(
				f"The store shows order {number} as {current or 'having no status'}, so its status was not "
				f"changed. Look at the order at the store; if it should be {status}, change it there by hand. "
				"Then Cancel this change."
			),
		)
	try:
		answer = writer.change(path, {"status": status})
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="answer_lost",
			message=(
				f"The change went out and no answer came back ({exc}). Look at order {number} at the store: "
				f"if it shows {status}, say It arrived; if not, say It did not arrive."
			),
		)
	except StoreRefused as exc:
		if exc.status == 404:
			return SendResult(OUTCOME_REFUSED, error_code="not_at_store", message=gone)
		return _refused(exc, sent=True)
	shown = answer.data.get("status") if isinstance(answer.data, dict) else None
	if shown != status:
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message=f"The status {status} was sent for order {number}; the store shows {shown or 'no status'}.",
		)
	return SendResult(
		OUTCOME_SENT, external_reference=number, message=f"The store shows order {number} as {status}."
	)


def _same_price(shown, price):
	try:
		return abs(float(shown) - float(price)) < 0.005
	except TypeError, ValueError:
		return False


def _sale_left_at_store(writer, path, ends):
	"""Before the end of a sale goes: the result that stops it, or None when it may go.

	The product's sale is read at the store first (one request). The end goes only when the store
	still shows the sale this change ends, the one the store app sent: the same sale price and the
	same days. When the store shows no sale, nothing is left to clear. When it shows another, someone
	set it at the store, and it is left as it is. Nothing is changed at the store by this.
	"""
	number = path.rsplit("/", 1)[-1]
	try:
		now = writer.get(path, {"_fields": "id,sale_price,date_on_sale_from,date_on_sale_to"}).data
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except StoreRefused as exc:
		if _not_at_store(exc):
			return SendResult(
				OUTCOME_REFUSED,
				error_code="not_at_store",
				message=f"The store has no product at {path} any more. Check the store number the PIM keeps.",
			)
		return _refused(exc, sent=False)
	now = now if isinstance(now, dict) else {}
	if not (now.get("sale_price") or now.get("date_on_sale_from") or now.get("date_on_sale_to")):
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message="The store shows no sale price and no sale dates for this product, so nothing was changed.",
			nothing_told=True,
		)
	if not isinstance(ends, dict) or not ends.get("sale_price"):
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message=f"Nothing was changed: the store shows {_sale_words(now)}, and this change does not say which sale the store app sent. A sale set at the store is left as it is.",
			nothing_told=True,
		)
	if not _same_sale(now, ends):
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message=f"Nothing was changed: the store shows {_sale_words(now)}, but this change ends {_sale_words(ends)}. A sale set at the store is left as it is.",
			nothing_told=True,
		)
	return None


def _same_sale(shown, sent):
	"""The same sale price, starting and ending on the same days.

	A store that shows no start day for a sale whose start day has come shows that sale too:
	WooCommerce before 10.5 empties a sale's start once the sale starts (`wc_scheduled_sales`), so
	the store app's own sale would otherwise be taken for one set at the store and left running
	(review of 0.14.0, finding 1). WooCommerce 11.3.1 keeps the start (read on the staging shop).
	"""
	start = _day(sent.get("date_on_sale_from"))
	shown_start = _day(shown.get("date_on_sale_from"))
	same_start = shown_start == start or (not shown_start and start and start <= frappe.utils.nowdate())
	return bool(
		_same_price(shown.get("sale_price"), sent.get("sale_price"))
		and same_start
		and _day(shown.get("date_on_sale_to")) == _day(sent.get("date_on_sale_to"))
	)


def _day(value):
	return str(value or "")[:10]


def _sale_words(sale):
	"""A sale in words: its price and its days, as the desk writes dates."""
	price = str(sale.get("sale_price") or "")
	start, end = (_day_words(sale.get(field)) for field in ("date_on_sale_from", "date_on_sale_to"))
	days = (
		f"from {start} to {end}"
		if start and end
		else f"from {start}"
		if start
		else f"until {end}"
		if end
		else ""
	)
	if price:
		return f"the sale price {price}, {days}" if days else f"the sale price {price}, with no dates"
	return f"sale dates {days}, with no sale price" if days else "no sale"


def _day_words(value):
	day = _day(value)
	return frappe.utils.formatdate(day) if DAY_SHAPE.match(day) else day


def _category(writer, document, store):
	"""Create a category the store does not have, under its parent. Never changes one it has."""
	known = store.get("known_reference")
	if known:
		return SendResult(
			OUTCOME_SENT,
			external_reference=str(known),
			message=f"The store already has this category as number {known}. It was left as it is.",
		)
	try:
		parent = _number(store["waits_for_reference"]) if store.get("waits_for_reference") else 0
	except ValueError as exc:
		return SendResult(OUTCOME_REFUSED, error_code="bad_reference", message=str(exc))
	name = _plain(document.get("name"))
	if not name:
		return SendResult(OUTCOME_REFUSED, error_code="empty_change", message="The category has no name.")
	try:
		found = (
			writer.get("products/categories", {"search": name, "parent": parent, "per_page": 100}).data or []
		)
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except StoreRefused as exc:
		return _refused(exc, sent=False)
	same = [
		row
		for row in found
		if isinstance(row, dict)
		and _plain(row.get("name")).lower() == name.lower()
		and int(row.get("parent") or 0) == parent
	]
	if same:
		numbers = ", ".join(str(row.get("id")) for row in same)
		return SendResult(
			OUTCOME_REFUSED,
			error_code="already_at_store",
			message=(
				f"The store already has a category {name} there (number {numbers}). Nothing was created. "
				"Map it to this PIM category on The Map, so that the PIM keeps its number."
			),
		)
	body = {"name": name, "parent": parent}
	if document.get("description"):
		body["description"] = document["description"]
	try:
		answer = writer.create("products/categories", body)
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return _lost(exc)
	except StoreRefused as exc:
		return _refused(exc, sent=True)
	number = answer.data.get("id") if isinstance(answer.data, dict) else None
	if not number:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="no_number",
			message="The store answered without the category's number. Look at the store before going on.",
		)
	where = f"under number {parent}" if parent else "at the top"
	return SendResult(
		OUTCOME_SENT,
		external_reference=str(number),
		message=f"Created at the store as category number {number}, {where}.",
	)


def _create(writer, base, document, operation, note="", arrive_as=None, other_sku=None):
	"""Create the record where no customer sees it, unless the store already has it: a hidden draft, or
	Pending review (``arrive_as``), which one press on Publish puts on sale. A choice is always a draft.
	``other_sku``: the SKU it would have had there before the shop was given each company's own."""
	try:
		already = _already_at_store(writer, document, operation)
		if not already and other_sku:
			already = _already_at_store(writer, {"sku": other_sku}, VARIATION)
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except StoreRefused as exc:
		return _refused(exc, sent=False)
	if already:
		return SendResult(OUTCOME_REFUSED, error_code="already_at_store", message=already)

	document = {key: value for key, value in document.items() if value is not None}
	if operation == PRODUCT:
		document["status"] = "draft"
		document["catalog_visibility"] = "hidden"
		if arrive_as == PENDING_REVIEW:
			document["status"] = "pending"
			# Nobody sees a pending product, so its visibility is the one it is to have when published.
			document["catalog_visibility"] = "visible"
			document["meta_data"] = [*(document.get("meta_data") or []), {"key": ARRIVAL_META, "value": "1"}]
	document, pictures, shown, stop = _with_files(writer, document)
	if stop:
		return stop
	try:
		answer = writer.create(base, document)
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return dataclasses.replace(_lost(exc), files_shown=shown)
	except StoreRefused as exc:
		return _refused(exc, sent=True)
	sent = _sent(writer, base, answer.data, document, True, pictures, note, shown)
	return dataclasses.replace(sent, created=sent.outcome == OUTCOME_SENT)


def _change(writer, base, number, document, note=""):
	"""Change the copy of a record the store has. Its status and visibility stay as they are."""
	document = {
		key: value
		for key, value in document.items()
		if key not in ON_CREATE_ONLY and value is not None and not (key in NOT_WHEN_EMPTY and not value)
	}
	document, pictures, shown, stop = _with_files(writer, document)
	if stop:
		return stop
	try:
		answer = writer.change(f"{base}/{number}", document)
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return dataclasses.replace(_lost(exc), files_shown=shown)
	except StoreRefused as exc:
		if _not_at_store(exc):
			return SendResult(
				OUTCOME_REFUSED,
				error_code="not_at_store",
				message=(
					f"The store has no record number {number} any more. Find out what happened to it at the "
					"store; correct or remove the store number in the PIM, then send again."
				),
			)
		return _refused(exc, sent=True)
	return _sent(writer, base, answer.data, document, False, pictures, note, shown)


def _with_files(writer, document):
	"""The document with its pictures and documents as this shop takes them.

	Returns the document; which PIM picture is at which place, for the numbers the store gives; the
	addresses in the shared store the shop will show; and a result that stops the sending, or None.
	"""
	document = dict(document)
	named = document.pop("pim_documents", None)
	files = documents_of(named)
	images = document.get("images") or []
	found = {code: current_copy(code) for code in map(_asset_of, images) if code}
	waiting = [copy for copy in found.values() if copy and copy.state == WAITING and copy.patient]
	if waiting or (files.waiting and files.patient):
		return (
			None,
			None,
			(),
			SendResult(
				OUTCOME_FAILED,
				error_code="pictures_being_copied",
				message="Its pictures are being copied to the shared picture store. It goes by itself when they are there.",
			),
		)
	shown = []
	if named is not None:
		lines = files.documents + files.videos
		document["meta_data"] = [
			*(document.get("meta_data") or []),
			{"key": DOCUMENTS_META, "value": json.dumps(lines)},
		]
		shown += [line["url"] for line in files.documents]
	down = {code for code, copy in found.items() if copy and copy.state == TAKEN_DOWN}
	if down:
		images = document["images"] = [image for image in images if _asset_of(image) not in down]
	ready = {code: copy for code, copy in found.items() if copy and copy.state == READY}
	shared = {}
	if ready:
		try:
			shared = _shared_entries(writer, images, ready)
		except (StoreUnreachable, AnswerLost) as exc:
			# Asking twice gives the same entries, so an answer that was lost is simply asked again.
			return (
				None,
				None,
				(),
				SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc)),
			)
		except StoreRefused as exc:
			return None, None, (), _refused(exc, sent=False)
		shown += [ready[code].url for code in shared]
	try:
		document, pictures = _with_picture_links(document, shared)
	except frappe.ValidationError as exc:
		return None, None, (), SendResult(OUTCOME_REFUSED, error_code="picture", message=str(exc))
	return document, pictures, tuple(shown), None


def _version_pictures(instance, codes):
	"""A choice's own picture and the further ones, by the numbers the shop gave them on the main product.

	Without one the choice shows the main product's pictures. ``gallery_image_ids`` is WooCommerce's own
	list of further pictures of a choice; a shop too old to know it leaves it aside. None while the shop
	has given one of them no number: the main product, sent first, brings it.
	"""
	copies = {code: current_copy(code) for code in codes}
	codes = [code for code in codes if not (copies[code] and copies[code].state == TAKEN_DOWN)]
	numbers = [reference_of(instance, "PIM Media Asset", code, "media") for code in codes]
	if not all(str(number or "").isdigit() for number in numbers):
		return None
	numbers = list(dict.fromkeys(int(number) for number in numbers))
	return {
		"image": {"id": numbers[0] if numbers else 0},
		"gallery_image_ids": numbers[1:],
	}


def _asset_of(image):
	return image.get("pim_media_asset") or image.get("keep_number_of")


def _shared_entries(writer, images, ready):
	"""``{PIM picture: the shop's number}`` for the pictures it will show from the shared store.

	The shop's helper file (``shop_helpers/cetech-shared-pictures.php``) makes an entry that holds the
	addresses and no file, or turns the entry the shop already has into one. Empty for a shop without
	the helper: it then fetches a copy of its own, as before.
	"""
	rows, codes = [], []
	for image in images:
		code = _asset_of(image)
		copy = ready.get(code)
		if not copy or code in codes:
			continue
		row = {
			"key": hashlib.sha256(code.encode()).hexdigest()[:32],
			"url": copy.url,
			"width": copy.width,
			"height": copy.height,
			"sizes": copy.sizes,
			"name": image.get("name") or code,
			"alt": image.get("alt") or "",
		}
		if image.get("id"):
			row["id"] = image["id"]
		rows.append(row)
		codes.append(code)
	try:
		answer = writer.create(SHARED_PICTURES, {"pictures": rows}).data
	except StoreRefused as exc:
		if exc.status == 404 and "rest_no_route" in str(exc):
			return {}
		raise
	given = {row.get("key"): row.get("id") for row in (answer or {}).get("pictures") or []}
	return {code: given[row["key"]] for code, row in zip(codes, rows, strict=True) if given.get(row["key"])}


def _with_picture_links(document, shared=None):
	"""Give each picture the store does not have yet as an address it can fetch.

	A picture in ``shared`` goes by the number of the entry that shows it from the shared store. Any
	other goes as its copy in the public picture store when there is one (picture_store/), and
	otherwise as a fresh 30-minute link to the original.

	A picture the PIM holds as a web address of its own keeps that address; it is marked
	``keep_number_of``, so that the number the store gives it is kept as well and it is not
	fetched again at the next sending.

	A field with no value is left out: WooCommerce 11.3.1 refuses the whole product when a
	picture's name is null ("Invalid parameter(s): images"; met on staging, 30 Nov 2026), and a
	picture held as a web address has no file name.

	Returns the document to send, and which PIM picture is at which place in its picture list.
	"""
	images = document.get("images")
	if not images:
		return document, []
	sent, pictures = [], []
	for index, image in enumerate(sorted(images, key=lambda row: row.get("position") or 0)):
		image = dict(image)
		asset = image.pop("pim_media_asset", None)
		by_address = image.pop("keep_number_of", None)
		if number := (shared or {}).get(asset or by_address):
			if not image.get("id"):
				pictures.append((index, asset or by_address))
			image["id"] = number
			image.pop("src", None)
		elif image.get("id"):
			pass
		elif asset:
			image["src"] = ready_jpeg(asset) or make_link(asset)
			pictures.append((index, asset))
		elif by_address and image.get("src") and not image.get("id"):
			pictures.append((index, by_address))
		sent.append({key: value for key, value in image.items() if value is not None})
	return {**document, "images": sent}, pictures


def _picture_numbers(data, pictures):
	"""The store's numbers for the pictures it fetched, by their place in the list."""
	images = (data or {}).get("images") or [] if isinstance(data, dict) else []
	found = []
	for index, asset in pictures:
		number = images[index].get("id") if index < len(images) and isinstance(images[index], dict) else None
		if number:
			found.append(
				{
					"doctype": "PIM Media Asset",
					"name": asset,
					"entity_type": "media",
					"reference": str(number),
				}
			)
	return tuple(found)


def _already_at_store(writer, document, operation):
	"""Words for a person when the store already has this record, or None. Reads only."""
	sku = (document.get("sku") or "").strip()
	if sku:
		found = writer.get("products", {"sku": sku, "status": "any", "per_page": 5}).data or []
		if operation == VARIATION and not found:
			return None
		if found:
			numbers = ", ".join(str(row.get("id")) for row in found if isinstance(row, dict))
			return (
				f"The store already has a product with SKU {sku} (number {numbers}). Nothing was created. "
				"Match it to this PIM product in Store Products, so that the PIM keeps its number, then send "
				"again: the store's product will then be changed, not made twice."
			)
		return None
	slug = (document.get("slug") or "").strip()
	if operation == PRODUCT and slug:
		found = writer.get("products", {"slug": slug, "status": "any", "per_page": 5}).data or []
		if found:
			numbers = ", ".join(str(row.get("id")) for row in found if isinstance(row, dict))
			return (
				f"The store already has a product with the web path {slug} (number {numbers}). Nothing "
				"was created. Match it to this PIM product in Store Products, then send again."
			)
	return None


def _sent(writer, base, data, document, created, pictures=(), note="", shown=()):
	"""The store confirmed. Read the record back and say how it compares with what was sent.

	``note`` is a sentence about the search title and description, said after the reading back.
	``shown`` is the addresses in the shared picture store the shop shows from now on.
	"""
	number = data.get("id") if isinstance(data, dict) else None
	if not number:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="no_number",
			message="The store answered without the record's number. Look at the store before going on.",
		)
	done = "Created" if created else "Changed"
	numbers = _picture_numbers(data, pictures)
	own = sum(1 for index, _asset in pictures if (document["images"][index]).get("src"))
	fetched = (
		" The store fetched 1 picture and gave it a number."
		if numbers and own == 1
		else f" The store fetched {own} pictures and gave them numbers."
		if numbers and own
		else ""
	)
	if shown:
		fetched += " It shows its pictures and documents from the shared picture store."
	try:
		back = writer.get(f"{base}/{number}").data or {}
	except StoreUnreachable, StoreRefused:
		return SendResult(
			OUTCOME_SENT,
			external_reference=str(number),
			message=f"{done} at the store as number {number}. Reading it back did not answer.{fetched}{note}",
			more_references=numbers,
			files_shown=shown,
		)
	return SendResult(
		OUTCOME_SENT,
		external_reference=str(number),
		message=_read_back(done, number, back, document)
		+ product_details.read_back(document, back)
		+ fetched
		+ note,
		more_references=numbers,
		files_shown=shown,
	)


def _read_back(done, number, back, document):
	differ = []
	for field, label in (("name", "name"), ("sku", "SKU"), ("status", "status"), ("type", "kind")):
		if field not in document:
			continue
		sent, shown = _plain(document.get(field)), _plain(back.get(field))
		if sent != shown:
			differ.append(f"{label}: sent {sent or '(none)'}, the store shows {shown or '(none)'}")
	search_differ, search_sentence = search_read_back(document, back)
	differ.extend(search_differ)
	state = ", ".join(str(back.get(key)) for key in ("status", "catalog_visibility") if back.get(key))
	where = f"{done} at the store as number {number}" + (f" ({state})" if state else "")
	if differ:
		return f"{where}. Read back, it differs: " + "; ".join(differ) + "." + search_sentence
	return f"{where}. Read back: as sent." + search_sentence


def choices_would_go_out_of_stock(writer, path):
	"""Before a price goes to a choice: the result that holds it back, or None when it may go.

	Found by the run against the staging shop (30 Nov 2026, line 32 of the sending sheet): when a
	product's stock is counted on its main product (``manage_stock`` true there, the choices answer
	``"parent"``) and that count is 0 or none, WooCommerce marks every choice out of stock as soon as
	one is saved, even those that showed in stock before. The main product is read first (one
	request); the choice only when the main product's count is 0 or less, or none. Nothing is
	changed at the store by this.
	"""
	found = CHOICE_PATH.match(path)
	if not found:
		return None
	main_number = found.group(1)
	try:
		main = writer.get(f"products/{main_number}", {"_fields": "id,manage_stock,stock_quantity"}).data
		main = main if isinstance(main, dict) else {}
		if main.get("manage_stock") is not True:
			return None
		count = main.get("stock_quantity")
		if count is not None and _whole(count) > 0:
			return None
		choice = writer.get(path, {"_fields": "id,manage_stock,stock_status"}).data
		choice = choice if isinstance(choice, dict) else {}
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except StoreRefused as exc:
		if _not_at_store(exc):
			return SendResult(
				OUTCOME_REFUSED,
				error_code="not_at_store",
				message=f"The store has no product at {path} any more. Check the store number the PIM keeps.",
			)
		return _refused(exc, sent=False)
	if choice.get("manage_stock") != "parent" or choice.get("stock_status") != "instock":
		return None
	counted = "with no count" if count is None else f"at {_whole(count)}"
	return SendResult(
		OUTCOME_REFUSED,
		error_code="choices_would_go_out_of_stock",
		message=(
			f"Not sent: the store counts this product's stock on its main product (number {main_number}), "
			f"{counted}. Sending would make the store show its choices out of stock. Check the stock at the "
			"store, then press Try again now."
		),
	)


def _whole(value):
	try:
		return int(float(value))
	except TypeError, ValueError:
		return 0


def _not_at_store(exc):
	"""The store has no record at the number the PIM holds.

	WooCommerce 11.3.1 answers a change to a number it does not have with 400 and
	``woocommerce_rest_product_invalid_id`` (or ``..._variation_invalid_id``, or ``..._term_invalid``
	for a category), not with 404: met on staging, 30 Nov 2026. A read of such a number answers 404.
	"""
	if exc.status == 404:
		return True
	return exc.status == 400 and any(
		code in str(exc) for code in ("_product_invalid_id", "_variation_invalid_id", "rest_term_invalid")
	)


def _refused(exc, sent):
	status = exc.status or 0
	if status in BUSY:
		return SendResult(
			OUTCOME_FAILED,
			error_code=f"http_{status}",
			message=f"The store was busy: {exc}. Tried again later.",
			retry_after_seconds=120,
		)
	if sent and status in UNSURE:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code=f"http_{status}",
			message=f"The store broke while handling the change ({exc}). Look at the store before going on.",
		)
	if status == 400 and "image" in str(exc).lower():
		return SendResult(
			OUTCOME_REFUSED,
			error_code="picture_not_fetched",
			message=(
				f"The store could not fetch or would not take a picture ({exc}). Nothing was created. Check that "
				"the store can reach this site and accepts the picture's kind of file, then Try again now."
			),
		)
	if status in (401, 403):
		return SendResult(
			OUTCOME_REFUSED,
			error_code=f"http_{status}",
			message=f"The store did not accept the key for this ({exc}). Check that the key is made for Read and Write.",
		)
	if not sent and status in UNSURE:
		return SendResult(OUTCOME_FAILED, error_code=f"http_{status}", message=f"The store broke: {exc}.")
	return SendResult(OUTCOME_REFUSED, error_code=f"http_{status}", message=f"The store said no: {exc}.")


def _lost(exc):
	return SendResult(
		OUTCOME_NOT_CONFIRMED,
		error_code="answer_lost",
		message=(
			f"The change went out and no answer came back ({exc}). Look at the store: if the record is "
			"there, say It arrived and give its number."
		),
	)


def _again(result):
	"""For a stock figure and a stop: where nobody can tell whether it arrived, it is sent again.

	The same figure twice changes nothing at the store. Left as Not Confirmed, one lost answer would
	hold back every later figure for that product until a person looked.
	"""
	if result.outcome != OUTCOME_NOT_CONFIRMED:
		return result
	return SendResult(
		OUTCOME_FAILED,
		error_code=result.error_code,
		message="No clear answer came back from the store, so it is sent again by itself.",
		retry_after_seconds=120,
	)


def _unreachable(exc):
	return f"The store could not be reached ({exc}). Nothing was sent."


def _connection_of(external_instance):
	if not external_instance:
		return None
	return frappe.db.get_value(
		CONNECTION,
		{"external_instance": external_instance},
		[
			"name",
			"key_access",
			"sending_allowed",
			"seo_fields",
			"send_local_words",
			"send_product_details",
			"new_products_arrive_as",
		],
		as_dict=True,
	)


def _number(reference):
	text = str(reference or "").strip()
	if not text.isdigit():
		raise ValueError(f"The store number {text or '(none)'} the PIM holds is not a WooCommerce number.")
	return int(text)


def _plain(value):
	return html.unescape(str(value or "")).strip()
