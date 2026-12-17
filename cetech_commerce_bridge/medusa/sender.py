# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The Medusa sender: hands one stock figure from the send list to a Medusa store.

It is the send list's sender for stores of the kind ``medusa`` (``hooks.py``). Nothing goes
unless all of these hold, and the send list says which one is missing:

- the store's External Instance and its External System are enabled, and the instance is Live;
- the store has a Bridge Store Connection whose What the Key May Do is Read and Write;
- a System Manager ticked Sending to This Store Is Allowed on that connection.

It knows one kind of change: **a stock figure** (``stock.level.save``, from ``medusa/stock.py``),
set as the ``stocked_quantity`` of one inventory item at one stock location. It reads the level
back from Medusa's answer. It never creates a product, an item or a level, and never deletes
anything. It writes nothing to the database: the send list records what came of each attempt.
"""

import frappe

from cetech_commerce_bridge.medusa.client import (
	CONNECTION,
	READ_AND_WRITE,
	AnswerLost,
	MedusaWriter,
	SendingNotAllowed,
	StoreRefused,
	StoreUnreachable,
)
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
OPERATIONS = (STOCK,)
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
		return _stock(writer, change.get("payload") or {})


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
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="answer_lost",
			message=(
				f"The figure went out and no answer came back ({exc}). Look at the item's stock at the location in "
				"Medusa: if it shows the figure, say It arrived."
			),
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
			OUTCOME_NOT_CONFIRMED,
			error_code=f"http_{status}",
			message=f"The store broke while handling the figure ({exc}). Look at the item's stock in Medusa before going on.",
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
