# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Read a Medusa shop's delivery choices into a delivery set-up. It only reads, and changes nothing at
the shop.

At Medusa the choices a customer has are **shipping options**. Each belongs to a service zone, which
names its areas (each with its country); the zone belongs to a fulfilment set, which is for delivery
(``shipping``) or for pick-up (``pickup``); and the set belongs to a stock location. Medusa's admin
gives all of that with a stock location when it is asked for (its own Locations page does; read in
Medusa 2.24.3's code on 26 Dec 2026), and the store app's key may already read stock locations at the
CETECH store (CETECH_Medusa ``src/lib/bridge-access.ts``). So this asks for no new address there.

What is taken, for a set-up's country: each option's name, whether it is delivery or pick-up, and its
number at the shop. Never a price and never a rule: those stay at the shop (CETECH-ERPNext ADR-0012).
The promise in words is left to a person, because Medusa keeps none.

- An option the table has (by its number at the shop) gets the shop's name and kind; what a person
  typed beside it stays.
- An option the table does not have is added, with where it sends from in its note.
- An option of the table that the shop no longer offers there is left, and named: a person removes it.
- Lines typed by hand are never touched.

A change to what is offered takes the check of the set-up back, as any change does: a person reads it
and presses I have checked this set-up. A shop that cannot be reached, that refuses, or that answers
in a shape the store app does not know, gets a plain message and nothing is changed.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from cetech_commerce_bridge import delivery_setup
from cetech_commerce_bridge.delivery_setup import DELIVERY, PICK_UP
from cetech_commerce_bridge.markets import store_name
from cetech_commerce_bridge.medusa.client import (
	MedusaClient,
	NoKey,
	StoreRefused,
	StoreUnreachable,
	no_key_words,
	why_unreachable,
)
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of
from cetech_commerce_bridge.wording import in_words

# Medusa's word for a fulfilment set that customers collect from. Any other set delivers.
PICKUP_SET = "pickup"


class UnknownShape(Exception):
	"""The shop answered, but not in the shape the store app reads delivery choices from."""


@frappe.whitelist(methods=["POST"])
def read_choices(name):
	"""Read the delivery choices from the shop, for a PIM Manager or System Manager.

	Returns ``{"changed", "message"}``. Nothing is changed unless the shop answered in full.
	"""
	doc = delivery_setup.for_a_manager(name)
	store = doc.external_instance
	if kind_of(store) != MEDUSA:
		frappe.throw(
			_(
				"Delivery choices can only be read from a Medusa store. {0} is not one: type its choices by hand. The Delivery Engine has no address to read them from yet."
			).format(store_name(store)),
			frappe.ValidationError,
		)
	country = str(frappe.db.get_value("Country", doc.country, "code") or "").strip().lower()
	if not country:
		return _nothing(
			_(
				"The country {0} has no two-letter code in ERPNext, so the shop's choices for it cannot be told from those for other countries. Nothing was changed."
			).format(doc.country)
		)
	try:
		found, elsewhere = choices_in(MedusaClient(store).delivery_sets(), country)
	except NoKey:
		return _nothing(no_key_words())
	except StoreUnreachable as exc:
		return _nothing(
			_("The shop could not be reached: {0}. Nothing was changed. Try again later.").format(
				why_unreachable(exc)
			)
		)
	except StoreRefused as exc:
		return _nothing(
			_(
				"The shop refused the reading ({0}). Nothing was changed. Whoever looks after the Medusa server lets the store app's key read stock locations with their delivery choices, or type the choices by hand."
			).format(exc.status)
		)
	except UnknownShape:
		return _nothing(
			_(
				"The shop answered, but not in a way the store app can read delivery choices from. Nothing was changed. Type the choices by hand, and tell whoever looks after the store app."
			)
		)
	return _fill(doc, found, elsewhere)


def choices_in(locations, country):
	"""``([{"title", "kind", "shop_reference", "where"}], how many are for other countries)`` from the
	shop's stock locations, for one country (its two-letter code, lower case). Raises UnknownShape."""
	found, elsewhere = {}, 0
	for location in _rows(locations):
		for one in _rows(location.get("fulfillment_sets")):
			kind = PICK_UP if str(one.get("type") or "").strip().lower() == PICKUP_SET else DELIVERY
			for zone in _rows(one.get("service_zones")):
				here = any(
					str(area.get("country_code") or "").strip().lower() == country
					for area in _rows(zone.get("geo_zones"))
				)
				for option in _rows(zone.get("shipping_options")):
					number, title = option.get("id"), option.get("name")
					if not (isinstance(number, str) and number and isinstance(title, str) and title.strip()):
						raise UnknownShape()
					if not here:
						elsewhere += 1
						continue
					where = [str(part.get("name") or "").strip() for part in (location, zone)]
					found.setdefault(
						number,
						{
							"title": " ".join(title.split())[:140],
							"kind": kind,
							"shop_reference": number[:140],
							"where": ", ".join(part for part in where if part)[:140],
						},
					)
	return list(found.values()), elsewhere


def _rows(value):
	"""A list of records, as Medusa gives one; anything else is a shape the store app does not know."""
	if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
		raise UnknownShape()
	return value


def _fill(doc, found, elsewhere):
	"""Put what the shop offers into the set-up's table, and say what was found."""
	at_shop = {row["shop_reference"]: row for row in found}
	added = same = renamed = 0
	gone = []
	for row in doc.choices:
		if not row.shop_reference:
			continue
		there = at_shop.pop(row.shop_reference, None)
		if not there:
			gone.append(row.title)
		elif (row.title, row.kind) != (there["title"], there["kind"]):
			row.title, row.kind = there["title"], there["kind"]
			renamed += 1
		else:
			same += 1
	for row in at_shop.values():
		doc.append(
			"choices",
			{
				"title": row["title"],
				"kind": row["kind"],
				"shop_reference": row["shop_reference"],
				"note": row["where"],
			},
		)
		added += 1
	if not found:
		words = [_("The shop offers no delivery or pick-up choice for {0}.").format(doc.country)]
	elif len(found) == 1:
		words = [_("The shop offers 1 choice for {0}.").format(doc.country)]
	else:
		words = [_("The shop offers {0} choices for {1}.").format(len(found), doc.country)]
	if added:
		words.append(in_words(added, _("1 was added."), _("{0} were added.")))
	if renamed:
		words.append(
			in_words(renamed, _("1 has another name or kind now."), _("{0} have another name or kind now."))
		)
	if same:
		words.append(in_words(same, _("1 was here already."), _("{0} were here already.")))
	if gone:
		words.append(
			_("No longer offered there by the shop: {0}. Remove a line that should go.").format(
				", ".join(gone)
			)
		)
	if elsewhere:
		words.append(
			in_words(
				elsewhere,
				_("1 choice for other countries was left out."),
				_("{0} choices for other countries were left out."),
			)
		)
	if added or renamed:
		words.append(
			_("Type each promise in words, then press I have checked this set-up. No price was read.")
		)
	doc.last_read_on = now_datetime()
	doc.last_read_note = " ".join(words)[:2000]
	doc.save()
	return {"changed": bool(added or renamed), "message": doc.last_read_note}


def _nothing(words):
	return {"changed": False, "message": words}
