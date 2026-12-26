# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Delivery set-ups: what a shop offers for delivery and pick-up in a country, a seller's wish for one
product at one shop, and the hold on new products until a person has checked a set-up.

The owner's brief (section 8, "Delivery Configuration Within Stage 3"): delivery belongs to a shop and
a market, not to the product in general; a shop has a set-up for each country or place, one product may
differ from it, and a product is not published to a shop that has no delivery set-up.

Who owns what stays as it is (CETECH-ERPNext ADR-0012, `docs/DELIVERY_SETUP.md`). The delivery system
keeps the areas, the rate cards, the prices and the promise rules: the Delivery Engine at a WooCommerce
shop, the shop's own shipping options at Medusa, Delivery HQ later. The store app never prices a
delivery and never writes to either. So everything here is words, and none of it is sent to a shop
as a delivery rule:

- **A set-up** (`Bridge Delivery Set-up`) says, for one shop and one country, or one region or town of
  it, which delivery and pick-up choices the customer has, each with its promise in words. It **counts**
  only when it is enabled, holds at least one choice and a person has pressed **I have checked this
  set-up**. Changing the shop, the place, who keeps the rules or a choice takes the check back, so that
  the check always stands for what is written.
- **A wish** (`Bridge Product Delivery`) says what the seller wants for one product at one shop where it
  differs: pick-up only, not delivered from this shop, or ask the customer service first.
- **The hold.** With **Hold New Products Until Delivery Is Set Up** ticked on a shop's Store Connection
  (off to start with), a product the shop does not have yet waits on the send list while the shop has
  no counting set-up for the country it sells in (its market's country; with no market, any counting
  set-up of the shop), or while its wish says customers collect it and no counting set-up has a pick-up
  choice. It goes by itself once that is put right. A product the shop has, or may have, is never held:
  its later changes keep flowing. Stock figures, prices and stops are never held. With the box
  unticked nothing here is asked at all.

The hold is one more reason on the send list (`sending/outbox.py` asks `held_reason`), so it is the
same for a WooCommerce shop, where a PIM Manager presses Send to the store, and for a Medusa shop,
where products are worked out every hour. Nothing here reaches a shop: `medusa/delivery_choices.py`
reads a Medusa shop's choices into a set-up.
"""

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from cetech_commerce_bridge.markets import store_name
from cetech_commerce_bridge.sending import (
	CHANGE,
	DUE_STATUSES,
	HELD_FOR_DELIVERY,
	HELD_NO_DELIVERY_SETUP,
	HELD_NO_PICK_UP,
	MANAGER_ROLES,
	NOT_CONFIRMED,
	SENDING,
	SENT,
	store_ids,
)

SETUP = "Bridge Delivery Set-up"
CHOICE = "Bridge Delivery Choice"
WISH = "Bridge Product Delivery"
CONNECTION = "Bridge Store Connection"
MARKET = "Bridge Market"
MODEL = "PIM Product Model"
LISTING = "PIM Listing"
# The box on a Store Connection.
SWITCH = "hold_until_delivery"
# The one kind of change the hold looks at: a product's own. Every kind of store names it so.
PRODUCT_OPERATION = "catalogue.product.save"

DELIVERY = "Delivery"
PICK_UP = "Pick-up"

BY_ENGINE = "The Delivery Engine at the shop"
BY_MEDUSA = "The shop's own delivery choices (Medusa)"
BY_HAND = "By hand"

AS_THE_SHOP = "As the shop's set-up"
PICK_UP_ONLY = "Pick-up only"
NOT_DELIVERED = "Not delivered from this shop"
ASK_FIRST = "Ask the customer service first"
# The wishes under which the customer collects the product: the shop needs a pick-up choice for them.
COLLECTED = (PICK_UP_ONLY, NOT_DELIVERED)
# A wish as a shop is told it (`metadata.cetech_delivery_wish` at Medusa). The usual one is not told.
WISH_CODES = {PICK_UP_ONLY: "pick_up_only", NOT_DELIVERED: "not_delivered", ASK_FIRST: "ask_first"}
# The product's metadata field at Medusa with that word.
WISH_FIELD = "cetech_delivery_wish"


# What counts
# -----------


def counts(setup):
	"""True when a set-up counts: enabled, checked by a person, and holding at least one choice.
	``setup``: its name, or the record."""
	if isinstance(setup, str):
		row = frappe.db.get_value(SETUP, setup, ["enabled", "confirmed_by", "confirmed_on"], as_dict=True)
		if not row:
			return False
		choices = frappe.db.count(CHOICE, {"parent": setup, "parenttype": SETUP})
	else:
		row, choices = setup, len(setup.get("choices") or [])
	return bool(cint(row.enabled) and row.confirmed_by and row.confirmed_on and choices)


def why_not(setup):
	"""Why a set-up does not count yet, in plain words with what to do; None when it counts."""
	if not cint(setup.enabled):
		return _("It is not enabled. Tick Enabled and save.")
	if not setup.get("choices"):
		return _("It holds no choice yet. Add at least one delivery or pick-up choice.")
	if not (setup.confirmed_by and setup.confirmed_on):
		return _("Nobody has checked it yet. Read the choices, then press I have checked this set-up.")
	return None


def countries_of(store):
	"""The countries a shop sells in: the country of its market. Empty for a shop with no market, where
	any counting set-up of the shop will do."""
	market = frappe.db.get_value(CONNECTION, store, "market") if store else None
	country = frappe.db.get_value(MARKET, market, "country") if market else None
	return [country] if country else []


def counting_setups(store):
	"""The names of the shop's set-ups that count for where it sells."""
	if not store:
		return []
	filters = {"external_instance": store, "enabled": 1, "confirmed_on": ("is", "set")}
	if countries := countries_of(store):
		filters["country"] = ("in", countries)
	return [name for name in frappe.get_all(SETUP, filters=filters, pluck="name") if counts(name)]


def offers_pick_up(setups):
	"""True when one of these set-ups has a pick-up choice."""
	return bool(
		setups and frappe.db.exists(CHOICE, {"parent": ("in", setups), "parenttype": SETUP, "kind": PICK_UP})
	)


def hold_is_on(store):
	"""True when the shop's connection holds new products until its delivery is set up."""
	return bool(store and cint(frappe.db.get_value(CONNECTION, store, SWITCH)))


def wish_of(product, store):
	"""The seller's wish for one product (a PIM Product Model) at one shop. As the shop's set-up when
	nobody wrote one down."""
	if not product:
		return AS_THE_SHOP
	return frappe.db.get_value(WISH, {"product": product, "external_instance": store}, "wish") or AS_THE_SHOP


def wish_code(product, store):
	"""The wish as a shop is told it, or None for the usual one."""
	return WISH_CODES.get(wish_of(product, store))


# The hold
# --------


def held_reason(change, known=None):
	"""Why this change waits for the shop's delivery set-up, in the words of the Held Because box; None
	when it does not.

	``change``: its store, kind, key and the PIM record it is about, as the send list keeps them.
	``known``: a dict that remembers, for a page of changes of one store, what is the same for all.
	"""
	if change.operation != PRODUCT_OPERATION:
		return None
	shop = _shop(change.external_instance, known)
	if not shop.hold or at_the_shop(change):
		return None
	if not shop.setups:
		return HELD_NO_DELIVERY_SETUP
	if not shop.pick_up and wish_of(product_of(change), change.external_instance) in COLLECTED:
		return HELD_NO_PICK_UP
	return None


def at_the_shop(change):
	"""True when the shop has the product, or may have it: the PIM holds the shop's number for it, or a
	change to it reached the shop, is on its way, or went out with no answer. Such a product is never
	held, whatever becomes of the shop's set-up afterwards."""
	if store_ids.known_reference(change):
		return True
	return bool(
		frappe.db.exists(
			CHANGE,
			{
				"external_instance": change.external_instance,
				"operation": change.operation,
				"business_key": change.business_key,
				"status": ("in", (SENT, SENDING, NOT_CONFIRMED)),
				"name": ("!=", change.name),
			},
		)
	)


def product_of(change):
	"""The PIM product a product's change is about. A WooCommerce shop's simple product may be kept
	against its listing: then that listing's product."""
	if change.subject_doctype == MODEL:
		return change.subject_name
	if change.subject_doctype == LISTING and change.subject_name:
		return frappe.db.get_value(LISTING, change.subject_name, "product_model")
	return None


def release(store):
	"""Something about a shop's delivery changed: its changes that waited for it are looked at again
	in the next round, in their place in line. One that still has to wait is held again then."""
	if not store:
		return
	frappe.db.sql(
		f"""
		update `tab{CHANGE}` set held_for = ''
		where external_instance = %(store)s and status in %(due)s and held_for in %(held)s
		""",
		{"store": store, "due": DUE_STATUSES, "held": HELD_FOR_DELIVERY},
	)


def why_it_waits(names):
	"""For a person who has just listed these changes: why one of them waits for the shop's delivery
	set-up, in plain words with what to do, or None."""
	held = (
		frappe.get_all(
			CHANGE,
			filters={"name": ("in", names), "held_for": ("in", HELD_FOR_DELIVERY)},
			pluck="held_for",
			limit=1,
		)
		if names
		else []
	)
	return held_words(held[0]) if held else None


def held_words(reason):
	"""A delivery reason of the Held Because box, said in full with what to do."""
	return {
		HELD_NO_DELIVERY_SETUP: _(
			"This shop has no checked delivery set-up for the country it sells in, so this product, which the shop does not have yet, waits on the send list. It goes by itself once a PIM Manager has checked one: open the shop's Store Connection and look under Delivery Set-ups."
		),
		HELD_NO_PICK_UP: _(
			"This product's delivery wish says customers collect it, and the shop's checked delivery set-up has no pick-up choice. It waits on the send list, and goes by itself once a checked set-up has a pick-up choice or the wish is changed."
		),
	}.get(reason)


def waiting(store):
	"""How many products wait on the send list for this shop's delivery set-up."""
	return frappe.db.count(CHANGE, waiting_filters(store))


def waiting_filters(store):
	return {
		"external_instance": store,
		"status": ("in", DUE_STATUSES),
		"held_for": ("in", HELD_FOR_DELIVERY),
	}


def _shop(store, known):
	"""What the hold needs to know of one shop: whether it holds, its counting set-ups, and whether one
	of them has a pick-up choice."""
	if known is not None and store in known:
		return known[store]
	shop = frappe._dict(hold=hold_is_on(store), setups=[], pick_up=False)
	if shop.hold:
		shop.setups = counting_setups(store)
		shop.pick_up = offers_pick_up(shop.setups)
	if known is not None:
		known[store] = shop
	return shop


# What a person does
# ------------------


@frappe.whitelist(methods=["POST"])
def confirm(name):
	"""I have checked this set-up: a PIM Manager or System Manager says the choices written here are
	what the shop offers. Returns when it was checked, and whether the set-up counts now."""
	doc = for_a_manager(name)
	if not doc.get("choices"):
		frappe.throw(
			_(
				"This set-up holds no choice yet, so there is nothing to check. Add at least one delivery or pick-up choice, save, then press I have checked this set-up."
			),
			frappe.ValidationError,
		)
	doc.confirmed_by = frappe.session.user
	doc.confirmed_on = now_datetime()
	doc.flags.checked_by_a_person = True
	doc.save()
	return {"confirmed_on": doc.confirmed_on, "counts": counts(doc), "why_not": why_not(doc)}


def may_manage():
	"""True for a login that may check a set-up: a PIM Manager or a System Manager."""
	user = frappe.session.user
	return user == "Administrator" or bool(MANAGER_ROLES & set(frappe.get_roles(user)))


def for_a_manager(name):
	"""The set-up, for a login that may change it."""
	if not may_manage():
		frappe.throw(
			_("Your login may not check or change a delivery set-up. Ask a PIM Manager."),
			frappe.PermissionError,
		)
	if not frappe.db.exists(SETUP, name):
		frappe.throw(_("This delivery set-up does not exist. Load the list again."), frappe.DoesNotExistError)
	doc = frappe.get_doc(SETUP, name)
	doc.check_permission("write")
	return doc


# For the pages
# -------------


def of_shop(store):
	"""A shop's set-ups in a line each, for its Store Connection's page: only those the person may read."""
	if not store or not frappe.has_permission(SETUP, "read"):
		return []
	rows = []
	for name in frappe.get_all(
		SETUP, filters={"external_instance": store}, pluck="name", order_by="country asc, place asc"
	):
		doc = frappe.get_doc(SETUP, name)
		rows.append(
			{
				"name": doc.name,
				"country": doc.country,
				"place": doc.place or "",
				"choices": len(doc.choices),
				"pick_up": any(row.kind == PICK_UP for row in doc.choices),
				"counts": counts(doc),
				"why_not": why_not(doc),
			}
		)
	return rows


def shop_words(store):
	"""What a shop's Store Connection page says about its delivery set-ups: the lines, whether the hold is
	on, the countries it asks a set-up for, and how many products wait."""
	return {
		"rows": of_shop(store),
		"hold": hold_is_on(store),
		"countries": countries_of(store),
		"set_up": bool(counting_setups(store)),
		"waiting": waiting(store) if frappe.has_permission(CHANGE, "read") else 0,
	}


def home_groups():
	"""For the simple page: one line for each shop that holds new products and has some waiting."""
	groups = []
	for store in frappe.get_all(CONNECTION, filters={SWITCH: 1}, pluck="external_instance", order_by="name"):
		count = waiting(store)
		if not count:
			continue
		groups.append(
			{
				"key": f"delivery-{store}",
				"title": _("Products waiting for a delivery set-up at {0}").format(store_name(store)),
				"note": _("Check a delivery set-up for this shop, and they go by themselves."),
				"count": count,
				"rows": [],
				"mine": True,
				"kind": "list",
				"list": CHANGE,
				"filters": {
					field: list(value) if isinstance(value, tuple) else value
					for field, value in waiting_filters(store).items()
				},
			}
		)
	return groups


def forget_wishes_of(doc, method=None):
	"""A PIM product is being deleted: its delivery wishes go with it, so that they never stand in the
	way of the deletion. Frappe runs this before it checks what links to the product."""
	for name in frappe.get_all(WISH, filters={"product": doc.name}, pluck="name"):
		frappe.delete_doc(WISH, name, ignore_permissions=True, force=True)
