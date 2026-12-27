# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The Medusa sender: hands one stock figure from the send list to a Medusa store.

It is the send list's sender for stores of the kind ``medusa`` (``hooks.py``). Nothing goes
unless all of these hold, and the send list says which one is missing:

- the store's External Instance and its External System are enabled, and the instance is Live;
- the store has a Bridge Store Connection whose What the Key May Do is Read and Write;
- a System Manager ticked Sending to This Store Is Allowed on that connection.

It knows five kinds of change:

- **a stock figure** (``stock.level.save``, from ``medusa/stock.py``), set as the
  ``stocked_quantity`` of one inventory item at one stock location, read back from Medusa's answer;
- **what a Delivery Note sent** (``order.fulfillment.create``, from ``medusa/fulfilment.py``, off
  until the connection asks for it), made a fulfilment of the order's lines at the stock location
  they were sold from. The Delivery Note's name goes in the fulfilment's metadata: before writing,
  the order is read, and a fulfilment already carrying that name is taken as sent, so a second try
  never fulfils twice;
- **a product** (``catalogue.product.save``, from ``medusa/products.py``, off until the connection
  asks for it), made or changed with its variants and prices, in its company's sales channels,
  with a stock level of nought at its company's location for each variant it made
  (``medusa/product_sender.py``);
- **an order shipped, then delivered** (``order.fulfillment.ship``, ``order.fulfillment.deliver``,
  from ``medusa/shipping_news.py``, off until the connection asks for it): the fulfilment a
  Delivery Note made is found by its name in the fulfilment's metadata and marked shipped (with the
  courier's tracking) or delivered. Already so at the store: nothing is sent again. Not there yet:
  tried again later, since the fulfilment goes out on its own;
- **a company's tax lines** (``tax.lines.save``, from ``medusa/tax_lines.py``, off until the
  connection asks for it): the lines of its ERPNext template, or none when it charges no tax.
  Sending the same lines twice changes nothing at Medusa, so a lost answer is simply tried again;
- **the day's exchange rate** (``exchange.rate.save``, from ``medusa/exchange_rate.py``, off until
  the connection asks for it), at CETECH_Medusa's own address for it;
- **a trade group's prices** (``trade.prices.save``, from ``medusa/trade_prices.py``, off until the
  connection asks for it): the group's price list at the store made to hold them. It keeps the
  store's numbers for the group and its list on the trade group's row;
- **a trade customer's groups** (``trade.customer.groups``, from ``medusa/trade_customers.py``, off
  until the connection asks for it): put in, or taken out of, the groups made for trade prices. It
  keeps which groups they are in on the Trade Customer row. These two are the only things a sender writes.
- **a pick-up order ready to collect, then collected** (``order.pickup.ready``,
  ``order.pickup.collected``, from ``medusa/collection.py``, off until the connection asks for it):
  a fulfilment of what is still to hand over, with the last day to collect in its metadata when the
  shop keeps one, and later that fulfilment marked delivered.

It never deletes, cancels or refunds anything, and never makes a stock level for a product it did
not make. It writes
nothing to the database: the send list records what came of each attempt.
"""

import frappe

from cetech_commerce_bridge.medusa.client import (
	CONNECTION,
	MOMENT,
	READ_AND_WRITE,
	AnswerLost,
	MedusaWriter,
	SendingNotAllowed,
	StoreRefused,
	StoreUnreachable,
)
from cetech_commerce_bridge.medusa.collection import OPERATIONS as PICK_UP
from cetech_commerce_bridge.sending import (
	HELD_NO_CONNECTION,
	HELD_SENDING_NOT_ALLOWED,
	OUTCOME_FAILED,
	OUTCOME_NOT_CONFIRMED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
)
from cetech_commerce_bridge.sending.senders import SendResult

STOCK = "stock.level.save"
FULFIL = "order.fulfillment.create"
PRODUCT = "catalogue.product.save"
TAX_LINES = "tax.lines.save"
SHIP = "order.fulfillment.ship"
DELIVER = "order.fulfillment.deliver"
RATE = "exchange.rate.save"
TRADE_PRICES = "trade.prices.save"
TRADE_CUSTOMER = "trade.customer.groups"
SALE_PRICES = "sale.prices.save"
DELIVERY_SETTINGS = "delivery.settings.save"
OPERATIONS = (
	STOCK,
	FULFIL,
	PRODUCT,
	TAX_LINES,
	SHIP,
	DELIVER,
	RATE,
	TRADE_PRICES,
	TRADE_CUSTOMER,
	SALE_PRICES,
	DELIVERY_SETTINGS,
	# A pick-up order made ready to collect, then handed over (medusa/collection.py, D79).
	*PICK_UP,
)
# A store that says it is busy or down for a moment: nothing was done, try later.
BUSY = (429, 503)
# A store that broke while it may have been acting on the request.
UNSURE = (500, 502, 504)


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

	def send(self, change):
		operation = change.get("operation")
		if operation not in OPERATIONS:
			return SendResult(
				OUTCOME_REFUSED,
				error_code="unknown_operation",
				message=f"The Medusa sender does not know the kind of change {operation}.",
			)
		store = change.get("store") or {}
		connection = _connection_of(store.get("external_instance"))
		if not connection:
			return SendResult(OUTCOME_FAILED, error_code="no_connection", message=HELD_NO_CONNECTION)
		try:
			writer = MedusaWriter(connection.name)
		except SendingNotAllowed as exc:
			return SendResult(OUTCOME_FAILED, error_code="sending_not_allowed", message=str(exc))
		except StoreRefused as exc:
			return SendResult(OUTCOME_REFUSED, error_code="store_address", message=str(exc))
		if operation == FULFIL:
			return _fulfil(writer, change.get("payload") or {})
		if operation in PICK_UP:
			from cetech_commerce_bridge.medusa.collection import send as send_pick_up

			return send_pick_up(writer, operation, change.get("payload") or {})
		if operation == PRODUCT:
			from cetech_commerce_bridge.medusa.product_sender import send_product

			return send_product(writer, change)
		if operation == TAX_LINES:
			return _tax_lines(writer, change.get("payload") or {})
		if operation in (SHIP, DELIVER):
			return _shipping_news(writer, operation, change.get("payload") or {})
		if operation == RATE:
			return _rate(writer, change.get("payload") or {})
		if operation == DELIVERY_SETTINGS:
			return _delivery_settings(writer, change.get("payload") or {})
		if operation == TRADE_PRICES:
			from cetech_commerce_bridge.medusa.trade_prices import send_trade_prices

			return send_trade_prices(writer, change.get("payload") or {})
		if operation == SALE_PRICES:
			from cetech_commerce_bridge.medusa.sale_prices import send_sale_prices

			return send_sale_prices(writer, change.get("payload") or {})
		if operation == TRADE_CUSTOMER:
			from cetech_commerce_bridge.medusa.trade_customers import send_membership

			return send_membership(writer, change.get("payload") or {})
		return _stock(writer, change.get("payload") or {})


def _fulfil(writer, payload):
	"""Make one fulfilment of an order for what one Delivery Note sent, unless it is there already."""
	order_id = payload.get("order_id")
	note = payload.get("delivery_note")
	lines = {line: int(quantity) for line, quantity in (payload.get("lines") or {}).items()}
	reference = f"{order_id}@{note}"
	try:
		before = writer.order(order_id)
		if _fulfilment_of(before, note):
			return SendResult(
				OUTCOME_SENT,
				external_reference=reference,
				message=f"The store already holds a fulfilment for the Delivery Note {note}; nothing was sent again.",
			)
		try:
			after = writer.create_fulfilment(order_id, payload.get("location_id"), lines, note)
		except StoreRefused as exc:
			after = _fulfil_part(writer, before, payload.get("location_id"), lines, note, exc)
	except ValueError:
		return SendResult(
			OUTCOME_REFUSED, error_code="bad_fulfilment", message="The delivery change is not complete."
		)
	except StoreUnreachable as exc:
		return SendResult(
			OUTCOME_FAILED,
			error_code="unreachable",
			message=f"The store could not be reached ({exc}). Nothing was sent.",
		)
	except AnswerLost as exc:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="answer_lost",
			message=(
				f"The fulfilment went out and no answer came back ({exc}). Try again now: the store app reads the "
				"order first and sends nothing twice."
			),
		)
	except StoreRefused as exc:
		status = exc.status or 0
		if status in BUSY or status in (401, 403):
			return _refused(exc, None, None)
		if status in UNSURE:
			return SendResult(
				OUTCOME_NOT_CONFIRMED,
				error_code=f"http_{status}",
				message=f"The store broke while handling the fulfilment ({exc}). Try again now: the order is read first and nothing is sent twice.",
			)
		return SendResult(
			OUTCOME_REFUSED,
			error_code=f"http_{status}",
			message=(
				f"The store did not take the fulfilment ({exc}). Look at the order in Medusa: a line may already be "
				"fulfilled, or not held at that location. Put that right there, then press Try again now."
			),
		)
	shown = _fulfilment_of(after, note)
	return SendResult(
		OUTCOME_SENT,
		external_reference=(shown or {}).get("id") or reference,
		message=f"The store marks the order {after.get('fulfillment_status') or '-'}.",
	)


def _fulfil_part(writer, order, location_id, lines, note, refusal):
	"""Fulfil a part of an order line where Medusa says there is not enough stock, though its own hold has it.

	Medusa 2.24 lowers the stock first and the order's hold after. In between, a part delivery needs as
	much unsold stock as it takes, or the store answers 400, also to a person at its own screen (tried
	on a Medusa 2.24.0, 24 Dec 2026; 2.24.3 has the same code). So the level is raised by what was
	delivered, the order fulfilled, and the level put to what is left. Any other refusal is raised again."""
	short = _short_of_stock(writer, order, location_id, lines) if refusal.status == 400 else {}
	if not short:
		raise refusal
	# Whatever happens, the raised level never stays: it ends as it was, or at what is left.
	ends_at = {item: stocked for item, (stocked, _sent) in short.items()}
	what_is_left = {item: max(stocked - sent, 0) for item, (stocked, sent) in short.items()}
	try:
		try:
			for item, (stocked, sent) in short.items():
				writer.set_stocked_quantity(item, location_id, stocked + sent)
		except StoreRefused, StoreUnreachable, AnswerLost:
			raise refusal from None
		try:
			after = writer.create_fulfilment(order.get("id"), location_id, lines, note)
		except StoreRefused, StoreUnreachable:
			raise refusal from None
		except AnswerLost:
			# Not known yet whether it was fulfilled: the lower figure, so that nothing is oversold.
			ends_at = what_is_left
			after = writer.order(order.get("id"))
			if not _fulfilment_of(after, note):
				ends_at = {item: stocked for item, (stocked, _sent) in short.items()}
				raise
		ends_at = what_is_left
		return after
	finally:
		_set_levels(writer, location_id, ends_at)


def _short_of_stock(writer, order, location_id, lines):
	"""``{inventory item: (stock at the location, units delivered)}`` when a line goes in part and an item
	has less unsold stock than was delivered of it; else nothing."""
	left = {}
	for line in (order or {}).get("items") or []:
		done = (line.get("detail") or {}).get("fulfilled_quantity") or 0
		left[line.get("id")] = (line.get("quantity") or 0) - done
	if all(quantity >= left.get(line, 0) for line, quantity in lines.items()):
		return {}
	sent = {}
	for hold in writer.reservations(list(lines)):
		line, item = hold.get("line_item_id"), hold.get("inventory_item_id")
		if hold.get("location_id") != location_id or not item or not left.get(line):
			continue
		# A pack's hold is counted in units: so many for each pack still to go.
		units = lines[line] * (hold.get("quantity") or 0) / left[line]
		sent[item] = sent.get(item, 0) + units
	found = {}
	for item, units in sent.items():
		for level in writer.inventory_item(item).get("location_levels") or []:
			stocked, held = level.get("stocked_quantity") or 0, level.get("reserved_quantity") or 0
			if level.get("location_id") == location_id and stocked - held < units:
				if units != int(units) or stocked != int(stocked) or units > held:
					return {}
				found[item] = (int(stocked), int(units))
	return found


def _set_levels(writer, location_id, figures):
	"""Put these levels right. What cannot be reached now, the next stock round puts right."""
	for item, quantity in figures.items():
		try:
			writer.set_stocked_quantity(item, location_id, quantity)
		except StoreRefused, StoreUnreachable, AnswerLost:
			continue


def _shipping_news(writer, operation, payload):
	"""Mark the fulfilment a Delivery Note made as shipped, or as delivered, unless it is already."""
	order_id = payload.get("order_id")
	note = payload.get("delivery_note")
	shipping = operation == SHIP
	word = "shipped" if shipping else "delivered"
	try:
		before = writer.order(order_id)
		fulfilment = _fulfilment_of(before, note)
		if not fulfilment:
			return SendResult(
				OUTCOME_FAILED,
				error_code="no_fulfilment_yet",
				message=(
					f"The store holds no fulfilment for the Delivery Note {note} yet. It is tried again once the "
					"fulfilment has gone."
				),
				retry_after_seconds=300,
			)
		if fulfilment.get("canceled_at"):
			return SendResult(
				OUTCOME_REFUSED,
				error_code="fulfilment_cancelled",
				message=f"The fulfilment for the Delivery Note {note} was cancelled at the store; nothing was sent.",
			)
		if fulfilment.get("shipped_at" if shipping else "delivered_at"):
			return SendResult(
				OUTCOME_SENT,
				external_reference=fulfilment.get("id"),
				message=f"The store already shows the fulfilment for {note} as {word}; nothing was sent again.",
			)
		if shipping:
			lines = {line: int(quantity) for line, quantity in (payload.get("lines") or {}).items()}
			writer.ship_fulfilment(
				order_id,
				fulfilment.get("id"),
				lines,
				labels=payload.get("labels") or [],
				metadata={"erpnext_shipment": str(payload.get("shipment") or "")},
			)
		else:
			writer.mark_delivered(order_id, fulfilment.get("id"))
	except ValueError:
		return SendResult(
			OUTCOME_REFUSED, error_code="bad_shipping_news", message=f"The {word} change is not complete."
		)
	except StoreUnreachable as exc:
		return SendResult(
			OUTCOME_FAILED,
			error_code="unreachable",
			message=f"The store could not be reached ({exc}). Nothing was sent.",
		)
	except AnswerLost as exc:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="answer_lost",
			message=(
				f"It went out and no answer came back ({exc}). Try again now: the store app reads the order first "
				"and sends nothing twice."
			),
		)
	except StoreRefused as exc:
		status = exc.status or 0
		if status in BUSY or status in (401, 403):
			return _refused(exc, None, None)
		if status in UNSURE:
			return SendResult(
				OUTCOME_NOT_CONFIRMED,
				error_code=f"http_{status}",
				message=f"The store broke while handling it ({exc}). Try again now: the order is read first.",
			)
		return SendResult(
			OUTCOME_REFUSED,
			error_code=f"http_{status}",
			message=(
				f"The store did not mark the fulfilment for {note} as {word} ({exc}). Mark it in Medusa by hand, "
				"then press Try again now here: nothing is sent twice."
			),
		)
	return SendResult(
		OUTCOME_SENT,
		external_reference=fulfilment.get("id"),
		message=f"The store shows the fulfilment for {note} as {word}.",
	)


def _fulfilment_of(order, note):
	for fulfilment in (order or {}).get("fulfillments") or []:
		if ((fulfilment or {}).get("metadata") or {}).get("erpnext_delivery_note") == note:
			return fulfilment
	return None


def _stock(writer, payload):
	"""Set how many of one item a location may sell. Only for an item and location Medusa has."""
	item_id = payload.get("inventory_item_id")
	location_id = payload.get("location_id")
	quantity = payload.get("stocked_quantity")
	try:
		level = writer.set_stocked_quantity(item_id, location_id, quantity)
	except ValueError:
		return SendResult(
			OUTCOME_REFUSED, error_code="bad_stock", message="The stock change is not complete."
		)
	except StoreUnreachable as exc:
		return SendResult(
			OUTCOME_FAILED,
			error_code="unreachable",
			message=f"The store could not be reached ({exc}). Nothing was sent.",
		)
	except AnswerLost as exc:
		# The same figure sent again changes nothing at Medusa. Left as Not Confirmed it would hold
		# back every later figure for this item until a person looked.
		return SendResult(
			OUTCOME_FAILED,
			error_code="answer_lost",
			message=f"The figure went out and no answer came back ({exc}). It is sent again by itself.",
			retry_after_seconds=120,
		)
	except StoreRefused as exc:
		return _refused(exc, item_id, location_id)
	shown = level.get("stocked_quantity") if isinstance(level, dict) else None
	reference = f"{item_id}@{location_id}"
	if shown != quantity:
		return SendResult(
			OUTCOME_SENT,
			external_reference=reference,
			message=f"Stock {quantity} sent; the store shows {shown}.",
		)
	available = level.get("available_quantity")
	return SendResult(
		OUTCOME_SENT,
		external_reference=reference,
		message=f"The store holds {quantity} at this location; {available} can be bought online after its own reservations.",
	)


def _rate(writer, rate):
	"""Give Medusa the day's exchange rate. Read back from Medusa's answer."""
	try:
		held, changed = writer.set_rate(rate)
	except ValueError as exc:
		return SendResult(OUTCOME_REFUSED, error_code="bad_rate", message=f"The rate was not sent: {exc}.")
	except (StoreUnreachable, AnswerLost) as exc:
		# The same rate sent again changes nothing at Medusa: trying again is safe.
		return SendResult(
			OUTCOME_FAILED,
			error_code="unreachable",
			message=f"The store could not be reached, or its answer was lost ({exc}). Tried again later.",
			retry_after_seconds=120,
		)
	except StoreRefused as exc:
		status = exc.status or 0
		if status in BUSY or status in UNSURE:
			return SendResult(
				OUTCOME_FAILED,
				error_code=f"http_{status}",
				message=f"The store was busy or broke: {exc}. Tried again later.",
				retry_after_seconds=120,
			)
		words = f"The store said no: {exc}."
		if status in (401, 403):
			words = f"The store did not accept the key for the exchange rate ({exc}). The shop's administrator checks that the key may use /admin/bridge/exchange-rate."
		return SendResult(OUTCOME_REFUSED, error_code=f"http_{status}", message=words)
	if held != rate:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="not_shown",
			message="The rate went out, and the store's answer does not show it. Look at the rate in Medusa before going on.",
		)
	return SendResult(
		OUTCOME_SENT,
		external_reference=f"rate:{rate['from']}",
		message=f"Medusa holds 1 {rate['from'].upper()} = {rate['rate']} {rate['to'].upper()} of {rate['date']}"
		+ ("." if changed else " (it already did)."),
	)


def _delivery_settings(writer, body):
	"""Give Medusa one company's delivery days and times (medusa/delivery_settings.py). Medusa keeps
	the document with the newest ``as_of``, and its last good one whenever it says no."""
	address = "/admin/bridge/delivery-settings"
	try:
		answer = writer.set_delivery_settings(body)
	except ValueError as exc:
		return SendResult(
			OUTCOME_REFUSED,
			error_code="bad_delivery_settings",
			message=f"The delivery days and times were not sent: {exc}.",
		)
	except (StoreUnreachable, AnswerLost) as exc:
		# The same document sent again changes nothing at Medusa: trying again is safe.
		return SendResult(
			OUTCOME_FAILED,
			error_code="unreachable",
			message=f"The store could not be reached, or its answer was lost ({exc}). Tried again later.",
			retry_after_seconds=120,
		)
	except StoreRefused as exc:
		status = exc.status or 0
		if status in BUSY or status in UNSURE:
			return SendResult(
				OUTCOME_FAILED,
				error_code=f"http_{status}",
				message=f"The store was busy or broke: {exc}. Tried again later.",
				retry_after_seconds=120,
			)
		words = f"The store said no: {exc}. It keeps the days and times it had."
		if status in (401, 403):
			words = f"The store did not accept the key for delivery days and times ({exc}). The people who look after the Medusa server check that the key may use {address}. The store keeps the days and times it had."
		if status == 404:
			words = f"The Medusa server does not have {address} yet ({exc}). The people who look after it say when it does; until then untick Send the Company's Delivery Days and Times to This Store."
		return SendResult(OUTCOME_REFUSED, error_code=f"http_{status}", message=words)
	company, as_of = body.get("company"), body.get("as_of")
	if answer.get("kept") is False:
		# An older document that arrived after a newer one: Medusa is right to keep the newer.
		theirs = str(answer.get("as_of") or "")
		newer = f" (of {theirs})" if MOMENT.match(theirs) else ""
		return SendResult(
			OUTCOME_SENT,
			external_reference=f"delivery:{company}",
			message=f"Medusa already holds newer delivery days and times of {company}{newer} than these of {as_of}, and kept those.",
			nothing_told=True,
		)
	return SendResult(
		OUTCOME_SENT,
		external_reference=f"delivery:{company}",
		message=f"Medusa holds the delivery days and times of {company} as of {as_of}.",
	)


def _tax_lines(writer, payload):
	"""Give one company at Medusa its tax lines. Read back from Medusa's answer."""
	try:
		held, changed = writer.set_tax_lines(payload)
	except ValueError as exc:
		return SendResult(
			OUTCOME_REFUSED, error_code="bad_tax_lines", message=f"The tax lines are not right: {exc}."
		)
	except (StoreUnreachable, AnswerLost) as exc:
		# The same lines sent again change nothing at Medusa: trying again is safe.
		return SendResult(
			OUTCOME_FAILED,
			error_code="unreachable",
			message=f"The store could not be reached, or its answer was lost ({exc}). Tried again later.",
			retry_after_seconds=120,
		)
	except StoreRefused as exc:
		status = exc.status or 0
		if status in BUSY or status in UNSURE:
			return SendResult(
				OUTCOME_FAILED,
				error_code=f"http_{status}",
				message=f"The store was busy or broke: {exc}. Tried again later.",
				retry_after_seconds=120,
			)
		if status in (401, 403):
			return SendResult(
				OUTCOME_REFUSED,
				error_code=f"http_{status}",
				message=f"The store did not accept the key for tax lines ({exc}). A System Manager checks the secret API key on the Store Connection, and the shop's administrator that the key may use /admin/bridge/tax-lines.",
			)
		return SendResult(OUTCOME_REFUSED, error_code=f"http_{status}", message=f"The store said no: {exc}.")
	company = payload.get("company")
	if not isinstance(held, dict) or held.get("company") != company:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="not_shown",
			message="The tax lines went out, and the store's answer does not show them. Look at the company's tax lines in Medusa before going on.",
		)
	if not held.get("enabled"):
		shown = "no tax"
	else:
		shown = ", ".join(f"{line.get('name')} {line.get('rate')}%" for line in held.get("lines") or [])
	return SendResult(
		OUTCOME_SENT,
		external_reference=f"tax-lines:{company}",
		message=(
			f"Medusa holds {shown} for {company}" + ("" if changed else " (it already did)") + f", on "
			f"{held.get('products', 0)} products and {held.get('delivery_options', 0)} delivery options."
		),
	)


def _refused(exc, item_id, location_id):
	status = exc.status or 0
	if status in BUSY:
		return SendResult(
			OUTCOME_FAILED,
			error_code=f"http_{status}",
			message=f"The store was busy: {exc}. Tried again later.",
			retry_after_seconds=120,
		)
	if status in UNSURE:
		return SendResult(
			OUTCOME_FAILED,
			error_code=f"http_{status}",
			message=f"The store broke while handling the figure ({exc}). It is sent again by itself.",
			retry_after_seconds=120,
		)
	if status in (401, 403):
		return SendResult(
			OUTCOME_REFUSED,
			error_code=f"http_{status}",
			message=f"The store did not accept the key for this ({exc}). A System Manager checks the secret API key on the Store Connection.",
		)
	if status in (400, 404):
		return SendResult(
			OUTCOME_REFUSED,
			error_code="not_at_store",
			message=(
				f"The store has no stock level for item {item_id} at location {location_id} ({exc}). "
				"The store app never makes one: the shop's administrator adds the item to the location in Medusa, "
				"then Try again now."
			),
		)
	return SendResult(OUTCOME_REFUSED, error_code=f"http_{status}", message=f"The store said no: {exc}.")


def _connection_of(external_instance):
	if not external_instance:
		return None
	return frappe.db.get_value(
		CONNECTION,
		{"external_instance": external_instance},
		["name", "key_access", "sending_allowed"],
		as_dict=True,
	)
