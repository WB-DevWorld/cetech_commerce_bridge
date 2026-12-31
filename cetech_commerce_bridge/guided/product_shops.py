# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Two answers for the PIM's page of a product: delivery at one shop, and how far the product has come
at each shop.

The PIM never imports the store app. It asks through hooks, and shows what it is told to a person who
may read the product. Both answers read this site's own records only: no shop is asked, nothing is
written, and nothing about a shop's key or the inner settings of its connection is ever in them.

**Delivery at one shop** (hook ``pim_product_delivery``, function ``delivery``). Step 3 of preparing a
product, "Prepare a shop and market", shows what the shop offers for delivery and pick-up where it
sells, in words, the product's own wish where it has one, and whether a new listing waits for it. The
rules are the ones of ``delivery_setup.py`` (PIM D76) and nothing is added to them: a set-up counts when
it is enabled, holds a choice and a person has checked it; a new product is held only where the shop's
connection has Hold New Products Until Delivery Is Set Up ticked; a product the shop has is never held.

Asked with a country, it answers for that one destination: the shop's set-ups written for that country
and no other, and what the shop's hold really does with a new product, which is decided for the shop
as a whole and not for the country that was asked about. Where the two differ the answer says so in
words; it never calls a new product held that the send list would let through, or the other way round.

**How far it has come at each shop** (hook ``pim_product_in_shops``, function
``simple.product_in_shops``, to whose lines ``reach`` adds). The line of each shop keeps the six words
it always had. Beside them it now says the stage, the five steps a product passes at a shop in the
shape the shared drawing of steps takes, the last thing that is known for certain and when, who puts a
failure right, and a Try again for a login that may press it. The stages are read from what is kept:

- *prepared*: the PIM lists the product for this shop, and nothing is on the send list yet;
- *queued*: a change waits its turn on the send list, or is being sent;
- *held*: it waits there for a reason a person ends (the shop is not switched on, no delivery set-up);
- *failed*: the shop did not take it;
- *unsure*: it went out and no answer came back, so nobody knows whether the shop has it;
- *accepted*: the shop answered that it took it;
- *seen*: a later reading of the shop found it there;
- *visible*: that reading found it published, so customers could see it.

Accepted is the shop's own answer on the day. Seen and visible are known only where the shop is read
back afterwards (Compare Every Day on its connection, or Compare with the store now), and say so with
the day of that reading; until then the line says that the shop has not been read since. A new product
that the store app puts on sale by itself at a WooCommerce shop is known better: its steps say the day it
went on sale, or that it is not on sale yet (`woocommerce/arrivals.py`, ``found_there``).

**Try again** sends again only what this one shop did not take of this one product. A change nobody
is sure about is never sent again from here: the shop may have it, and a person looks first.
"""

from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.utils import cint, format_date, get_datetime

from cetech_commerce_bridge import delivery_setup, off_sale
from cetech_commerce_bridge.markets import store_name
from cetech_commerce_bridge.medusa import sellers
from cetech_commerce_bridge.sending import (
	CHANGE,
	DUE_STATUSES,
	HELD_BY_ANOTHER_CHANGE,
	HELD_FOR_DELIVERY,
	MANAGER_ROLES,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	SENDING,
	SENT,
	STOP_OPERATION,
	WILL_RETRY,
	WITHDRAWN_STATUSES,
)
from cetech_commerce_bridge.store_kinds import CONNECTION, MEDUSA, kind_of
from cetech_commerce_bridge.woocommerce import arrivals

MODEL = "PIM Product Model"
SURFACE = "PIM Sales Surface"
SURFACE_ROW = "Bridge Medusa Surface"
CHANNEL_ROW = "Bridge Medusa Channel"
MAPPING = "PIM External Entity Mapping"
STORE_PRODUCT = "Bridge Store Product"
DIFFERENCE = "Bridge Difference"
LISTING = "PIM Listing"
SKU = "PIM SKU"
OFFER = "PIM Sellable Offer"

# What `delivery` answers in `state`.
READY, MISSING, NOT_CHECKED, HELD, OFF, UNKNOWN = "ready", "missing", "not_checked", "held", "off", "unknown"

# What `reach` answers in `stage`, and the five steps of `stages`.
NOT_FOR_SHOP, PREPARED, QUEUED, FAILED, UNSURE = "not_for_shop", "prepared", "queued", "failed", "unsure"
ACCEPTED, SEEN, VISIBLE, OFF_SALE = "accepted", "seen", "visible", "off_sale"
# The keys of `simple.product_in_shops` that say the product is kept back or taken off this shop.
KEPT_BACK = ("off", "by_hand", "stop_waiting", "stop_refused", "off_sale")
# What the daily comparison lists for a product that is at the shop and that customers do not see.
GONE = "Gone from the Store"
NOT_PUBLISHED = "Not Published at the Store"
OTHER_CHANNELS = "Sales Channels Differ at the Store"

TRY_AGAIN = "cetech_commerce_bridge.guided.product_shops.try_again"
# Why a change stopped: the shop could not be reached or was busy, so sending it again is what helps;
# or it did not accept our key, which only a System Manager puts right.
NO_ANSWER = frozenset({"unreachable", "http_408", "http_429", "http_500", "http_502", "http_503", "http_504"})
KEY_REFUSED = frozenset({"http_401", "http_403"})
CHANGE_FORM = "/desk/bridge-outgoing-change/"
# How many products My Work of the PIM is told of at once. The rest come up as these are done.
MOST_STOPPED = 24


# Delivery at one shop
# --------------------


def delivery(product, surface, country=None):
	"""What Step 3 shows about delivery for one product at one shop (a PIM Sales Surface's code).

	``country``: the destination being prepared, as the name of an ERPNext Country (what the PIM's
	places and shops hold; its two-letter code is understood too). With it the answer is for that
	country alone and carries one more key, ``country``. Without it, or with a country nobody knows,
	the answer is for the shop as a whole, as it always was.

	Returns ``{"state", "title", "lines", "holds", "who", "fix", "shop", "wish", "change_wish"}``; the
	page `docs/FOR_THE_PIM.md` says what each holds. A person who may not read the product, and a sales
	surface the store app has no shop for, get the state ``unknown`` and no line. It reads only.
	"""
	answer = {
		"state": UNKNOWN,
		"title": _("Delivery is not known here for this shop"),
		"lines": [],
		"holds": False,
		"who": None,
		"fix": None,
		"shop": None,
		"wish": None,
		"change_wish": None,
	}
	if not (product and surface) or not frappe.db.exists(MODEL, product):
		return answer
	if not frappe.has_permission(MODEL, "read", doc=product):
		return answer
	store = store_of(surface)
	if not store:
		answer["lines"] = [
			_("The store app sends nothing to this sales surface, so it keeps no delivery set-up for it.")
		]
		return answer
	shop = store_name(store)
	answer["shop"] = shop
	wish = _wish_at(product, store, surface)
	answer["wish"] = None if wish == delivery_setup.AS_THE_SHOP else _(wish)
	destination = country_named(country)
	if destination:
		return _for_one_country(answer, product, store, surface, shop, wish, destination)
	countries = delivery_setup.countries_of(store)
	counting = delivery_setup.counting_setups(store)
	written = _written(store, countries)
	collected = delivery_setup.is_collected(product, store)
	hold = delivery_setup.hold_is_on(store)
	waits = _waits_for_delivery(product, store)
	no_pick_up = bool(counting) and collected and not delivery_setup.offers_pick_up(counting)

	if waits:
		state = HELD
		title = _("This product waits for the delivery set-up of {0}").format(shop)
	elif counting and not no_pick_up:
		state, title = READY, _("Delivery is set up for {0}").format(shop)
	elif no_pick_up:
		state, title = MISSING, _("No pick-up choice at {0} yet").format(shop)
	elif written:
		state, title = NOT_CHECKED, _("The delivery set-up for {0} is not checked yet").format(shop)
	elif hold:
		state, title = MISSING, _("No delivery set-up for {0} yet").format(shop)
	else:
		state, title = OFF, _("Delivery set-ups are not in use at {0}").format(shop)

	lines = [_setup_words(name) for name in (counting or written)]
	if not (counting or written):
		lines.append(
			_("Nobody has written down what {0} offers for delivery in {1}.").format(shop, _places(countries))
			if countries
			else _("Nobody has written down what {0} offers for delivery.").format(shop)
		)
	for name in [] if counting else written:
		why = delivery_setup.why_not(frappe.get_doc(delivery_setup.SETUP, name))
		if why:
			lines.append(why)
	lines.append(_wish_words(wish))
	if no_pick_up:
		lines.append(
			_(
				"The customer collects this product, and the checked set-up has no pick-up choice. Add one and check the set-up again, or change the wish."
			)
		)
	holds = bool(waits) or (hold and state in (MISSING, NOT_CHECKED) and not _at_the_shop(product, store))
	if waits:
		lines.append(delivery_setup.held_words(waits))
	elif holds:
		lines.append(
			_(
				"New products are held at this shop until this is put right: the listing waits on the send list, and goes by itself afterwards."
			)
		)
	elif state in (MISSING, NOT_CHECKED, OFF):
		lines.append(
			_(
				"Nothing waits for it: this shop does not hold new products for delivery, or it already has this product."
			)
		)
	answer.update(state=state, title=title, lines=[line for line in lines if line], holds=holds)
	if state not in (READY,):
		answer["who"] = _("A PIM Manager")
	if delivery_setup.may_manage():
		answer["fix"] = _fix(state, store, shop, countries, counting, written, no_pick_up)
		answer["change_wish"] = _wish_task(product, store, surface)
	return answer


# Delivery for one destination
# ----------------------------

# The box on a shop's Store Connection, by the name staff read on it.
HOLD_BOX = "Hold New Products Until Delivery Is Set Up"
AND_GOES = "the listing waits on the send list, and goes by itself afterwards."


def country_named(country):
	"""The ERPNext Country a destination names: by its name, as the PIM's places and shops hold it, or
	by its two-letter code. None when nothing is named, or nobody here knows such a country."""
	named = (country or "").strip() if isinstance(country, str) else ""
	if not named:
		return None
	return frappe.db.get_value("Country", named, "name") or frappe.db.get_value(
		"Country", {"code": named.lower()}, "name"
	)


def _for_one_country(answer, product, store, surface, shop, wish, country):
	"""The answer for one destination country.

	Two things are read apart and never mixed. What the shop offers there: its set-ups written for
	this country, and no other country's. And what happens to a new product: the hold, exactly as
	``delivery_setup.held_reason`` decides it, which looks at the shop as a whole (the country of its
	market, or with no market any checked set-up) and never at the country asked about here.
	"""
	here = _written(store, [country])
	counting = [name for name in here if delivery_setup.counts(name)]
	collected = delivery_setup.is_collected(product, store)
	no_pick_up = bool(counting) and collected and not delivery_setup.offers_pick_up(counting)
	elsewhere = _checked_elsewhere(store, country)
	waits = _waits_for_delivery(product, store)
	hold = delivery_setup.hold_is_on(store)

	if waits:
		state = HELD
		title = _("This product waits for the delivery set-up of {0}").format(shop)
	elif counting and not no_pick_up:
		state, title = READY, _("Delivery to {0} is set up for {1}").format(country, shop)
	elif no_pick_up:
		state, title = MISSING, _("No pick-up choice for {0} at {1} yet").format(country, shop)
	elif here:
		state = NOT_CHECKED
		title = _("The delivery set-up for {0} at {1} is not checked yet").format(country, shop)
	elif hold or elsewhere:
		state, title = MISSING, _("No delivery set-up for {0} at {1} yet").format(country, shop)
	else:
		state, title = OFF, _("Delivery set-ups are not in use at {0}").format(shop)

	lines = [_setup_words(name) for name in (counting or here)]
	if not here:
		lines.append(_("Nobody has written down what {0} offers for delivery in {1}.").format(shop, country))
		if elsewhere:
			# Named, and nothing more: another country's choices are never shown as this one's.
			lines.append(
				_("Its checked set-ups are for {0}. They say nothing about {1}.").format(
					_places(elsewhere), country
				)
			)
	for name in [] if counting else here:
		why = delivery_setup.why_not(frappe.get_doc(delivery_setup.SETUP, name))
		if why:
			lines.append(why)
	lines.append(_wish_words(wish))
	if no_pick_up:
		lines.append(
			_(
				"The customer collects this product, and the checked set-up has no pick-up choice. Add one and check the set-up again, or change the wish."
			)
		)
	hold_lines, holds = _what_the_hold_does(product, store, country, state, waits, hold, collected)
	lines += hold_lines
	answer.update(
		state=state, title=title, lines=[line for line in lines if line], holds=holds, country=country
	)
	if state != READY:
		answer["who"] = _("A PIM Manager")
	if delivery_setup.may_manage():
		answer["fix"] = _fix(state, store, shop, [country], counting, here, no_pick_up)
		answer["change_wish"] = _wish_task(product, store, surface)
	return answer


def _checked_elsewhere(store, country):
	"""The other countries this shop has a counting set-up for, each once, by name."""
	rows = frappe.get_all(
		delivery_setup.SETUP,
		filters={"external_instance": store, "enabled": 1, "country": ("!=", country)},
		fields=["name", "country"],
		order_by="country asc",
	)
	return list(dict.fromkeys(row.country for row in rows if row.country and delivery_setup.counts(row.name)))


def _what_the_hold_does(product, store, country, state, waits, hold, collected):
	"""What really happens to a new listing of this product at this shop, in sentences, and whether it
	is held. The same reading as the send list's own (``delivery_setup.held_reason``), said for a
	person who asked about one country.
	"""
	if waits:
		return [delivery_setup.held_words(waits)], True
	looked_at = delivery_setup.countries_of(store)
	for_the_hold = delivery_setup.counting_setups(store)
	at_the_shop = _at_the_shop(product, store)
	if hold and not at_the_shop:
		lines = []
		if not for_the_hold:
			lines.append(
				_(
					"New products are held at this shop until a delivery set-up for {0} is checked: {1}"
				).format(_places(looked_at), _(AND_GOES))
				if looked_at
				else _(
					"New products are held at this shop until one of its delivery set-ups is checked, for whichever country: {0}"
				).format(_(AND_GOES))
			)
		elif collected and not delivery_setup.offers_pick_up(for_the_hold):
			lines.append(
				_(
					"The customer collects this product, and no checked set-up the hold looks at has a pick-up choice: {0}"
				).format(_(AND_GOES))
			)
		if lines:
			if looked_at and country not in looked_at:
				lines.append(
					_(
						"The hold looks at {0}, the country of this shop's market. A set-up for {1} does not end it."
					).format(_places(looked_at), country)
				)
			return lines, True
	if state == READY:
		return [], False
	if at_the_shop:
		return [
			_(
				"Nothing waits for it: the shop already has this product, and a product the shop has is never held."
			)
		], False
	if not hold:
		return [
			_(
				"Nothing waits for it: {0} is not ticked for this shop, so a new product goes there without a checked set-up for {1}."
			).format(_(HOLD_BOX), country)
		], False
	if looked_at:
		why = _(
			"the box looks at {0}, the country of this shop's market, and a set-up for it is checked"
		).format(_places(looked_at))
	else:
		why = _(
			"any checked set-up of the shop is enough for the box, whichever country it is for, and the shop has one"
		)
	return [
		_(
			"Nothing waits for it, though {0} is ticked for this shop: {1}. A new product goes there without a checked set-up for {2}."
		).format(_(HOLD_BOX), why, country)
	], False


def store_of(surface):
	"""The shop (its External Instance) a PIM Sales Surface is sold at, where the store app has a
	connection for it: the surface's own shop, or the Medusa store whose connection names the surface."""
	own = frappe.db.get_value(SURFACE, surface, "external_instance")
	if own and frappe.db.exists(CONNECTION, own):
		return own
	for row in (SURFACE_ROW, CHANNEL_ROW):
		found = frappe.get_all(
			row, filters={"sales_surface": surface, "parenttype": CONNECTION}, pluck="parent", limit=1
		)
		if found:
			return found[0]
	return None


def surfaces_of(store):
	"""The codes of the PIM Sales Surfaces that are this shop's, or that its connection names."""
	found = set(frappe.get_all(SURFACE, filters={"external_instance": store}, pluck="name"))
	for row in (SURFACE_ROW, CHANNEL_ROW):
		found.update(
			frappe.get_all(row, filters={"parent": store, "parenttype": CONNECTION}, pluck="sales_surface")
		)
	found.discard(None)
	found.discard("")
	return sorted(found)


def sellers_of(store):
	"""``{sales surface: [the companies that sell what is listed on it]}`` at this shop.

	At a Medusa store the connection names a company for each surface, and Who Sells in Each Shop adds
	the others while Several Companies May Sell the Same Product is ticked. Any other shop sells for its
	Company for Orders. A surface nobody named a company for is left out: nothing is guessed.
	"""
	found = {}
	if kind_of(store) == MEDUSA:
		rows = frappe.get_all(
			SURFACE_ROW,
			filters={"parent": store, "parenttype": CONNECTION},
			fields=["sales_surface as surface", "company"],
			order_by="idx",
		)
		for row in rows + (sellers.seller_lines(store) if sellers.is_on(store) else []):
			if row.surface and row.company:
				found.setdefault(row.surface, []).append(row.company)
	else:
		company = frappe.db.get_value(CONNECTION, store, "order_company")
		if company:
			found = {surface: [company] for surface in surfaces_of(store)}
	return {surface: list(dict.fromkeys(companies)) for surface, companies in found.items()}


def _names_here(product, row):
	"""The names a person knows this line by: the shops of the store that the product is listed for, as
	Step 3 of its page names them. One store may hold two shops, and its own name says neither."""
	listed = frappe.get_all(
		LISTING,
		filters={
			"product_model": product,
			"enabled": 1,
			"sales_surface": ("in", row["surfaces"] or [""]),
		},
		pluck="sales_surface",
	)
	names = frappe.get_all(
		SURFACE, filters={"name": ("in", listed or [""])}, pluck="surface_name", order_by="surface_name asc"
	)
	return [name for name in names if name] or [row["title"]]


def _channels_of(store, surface):
	"""The Medusa sales channels of a store that sell what this surface lists."""
	return [
		(channel or "").strip()
		for channel in frappe.get_all(
			CHANNEL_ROW,
			filters={"parent": store, "parenttype": CONNECTION, "sales_surface": surface},
			pluck="medusa_sales_channel",
			order_by="idx asc",
		)
		if (channel or "").strip()
	]


def _wish_at(product, store, surface):
	"""The product's wish for this shop: the one written for its own sales channel, else the one for
	the whole store, else the usual one (as a Medusa store is told it, ``delivery_setup.wish_told``)."""
	wishes = delivery_setup.wishes_of(product, store)
	for channel in _channels_of(store, surface):
		if wishes.get(channel):
			return wishes[channel]
	return wishes.get("") or delivery_setup.AS_THE_SHOP


def _wish_words(wish):
	if wish == delivery_setup.AS_THE_SHOP:
		usual = _("This product has no delivery wish of its own here: it follows the shop's set-up.")
		# Whoever may write one has the button for it right under these lines.
		return usual if delivery_setup.may_manage() else f"{usual} {_('A PIM Manager can give it one.')}"
	meaning = {
		delivery_setup.PICK_UP_ONLY: _("The customer collects it."),
		delivery_setup.NOT_DELIVERED: _("It is not delivered from this shop: the customer collects it."),
		delivery_setup.ASK_FIRST: _("The customer is asked to get in touch before ordering."),
	}.get(wish, "")
	return " ".join(filter(None, (_("This product's own delivery wish here: {0}.").format(_(wish)), meaning)))


def _written(store, countries):
	"""The shop's set-ups for where it sells, counting or not, the whole country before its places."""
	filters = {"external_instance": store}
	if countries:
		filters["country"] = ("in", countries)
	return frappe.get_all(
		delivery_setup.SETUP, filters=filters, pluck="name", order_by="country asc, place asc"
	)


# How many delivery or pick-up choices of one set-up a sentence names before it counts the rest.
MOST_NAMED = 3


def _setup_words(name):
	"""One set-up in a sentence: where it is for, then each choice with its promise."""
	doc = frappe.get_doc(delivery_setup.SETUP, name)
	where = (
		_("{0}, {1}").format(doc.country, doc.place)
		if doc.place
		else _("{0}, the whole country").format(doc.country)
	)
	kinds = []
	for kind, label in ((delivery_setup.DELIVERY, _("Delivery")), (delivery_setup.PICK_UP, _("Pick-up"))):
		choices = [
			f"{row.title} ({row.promise})" if row.promise else row.title
			for row in doc.choices
			if row.kind == kind and row.title
		]
		if len(choices) > MOST_NAMED:
			# A shop with many choices: the first few by name and how many more, so that the card on a
			# product's page stays a sentence. The set-up's own page has them all.
			named = ", ".join(choices[:MOST_NAMED])
			kinds.append(_("{0}: {1} and {2} more").format(label, named, len(choices) - MOST_NAMED))
		elif choices:
			kinds.append(f"{label}: {', '.join(choices)}")
	if not kinds:
		return _("{0}: no choice is written down yet.").format(where)
	words = f"{where}. {'. '.join(kinds)}."
	if delivery_setup.counts(doc):
		words += " " + _("Checked on {0}.").format(format_date(doc.confirmed_on, "d MMM yyyy"))
	return words


def _places(countries):
	return ", ".join(countries)


def _waits_for_delivery(product, store):
	"""The reason, as the send list keeps it, when a change of this product waits there for the shop's
	delivery set-up; else None."""
	found = frappe.get_all(
		CHANGE,
		filters={
			"external_instance": store,
			"status": ("in", DUE_STATUSES),
			"held_for": ("in", HELD_FOR_DELIVERY),
			"subject_name": ("in", _subjects(product)),
		},
		pluck="held_for",
		limit=1,
	)
	return found[0] if found else None


def _subjects(product):
	"""The names a product's own change can be kept against: the product, or one of its listings."""
	return [product, *frappe.get_all(LISTING, filters={"product_model": product}, pluck="name")]


def _at_the_shop(product, store):
	"""True when the shop has the product, or may have it, so that the hold never touches it: the PIM
	holds the shop's number for it, or a change of it reached the shop, is on its way or went out with
	no answer (the same reading as ``delivery_setup.at_the_shop``, without a change in hand)."""
	subjects = _subjects(product)
	if frappe.db.exists(
		MAPPING,
		{
			"external_instance": store,
			"internal_doctype": ("in", (MODEL, LISTING)),
			"internal_name": ("in", subjects),
		},
	):
		return True
	return bool(
		frappe.db.exists(
			CHANGE,
			{
				"external_instance": store,
				"operation": delivery_setup.PRODUCT_OPERATION,
				"subject_name": ("in", subjects),
				"status": ("in", (SENT, SENDING, NOT_CONFIRMED)),
			},
		)
	)


def _fix(state, store, shop, countries, counting, written, no_pick_up):
	"""The one task that puts delivery right for this shop, for a login that may do it; None when
	nothing is wrong."""
	if state == READY:
		return None
	if no_pick_up and counting:
		return {
			"label": _("Add a pick-up choice for {0}").format(shop),
			"route": _form(delivery_setup.SETUP, counting[0]),
		}
	if written:
		return {
			"label": _("Check the delivery set-up for {0}").format(shop),
			"route": _form(delivery_setup.SETUP, written[0]),
		}
	values = {"external_instance": store}
	if countries:
		values["country"] = countries[0]
	return {
		"label": _("Add a delivery set-up for {0}").format(shop),
		"route": _new(delivery_setup.SETUP, values),
	}


def _wish_task(product, store, surface):
	"""Where a PIM Manager writes or changes this product's wish at this shop, with both chosen."""
	wishes = frappe.get_all(
		delivery_setup.WISH,
		filters={"product": product, "external_instance": store},
		fields=["name", "medusa_sales_channel"],
		order_by="creation asc",
	)
	channels = _channels_of(store, surface)
	own = [row for row in wishes if (row.medusa_sales_channel or "").strip() in channels]
	whole = [row for row in wishes if not (row.medusa_sales_channel or "").strip()]
	if own or whole:
		return {
			"label": _("Change this product's delivery wish"),
			"route": _form(delivery_setup.WISH, (own or whole)[0].name),
		}
	values = {"product": product, "external_instance": store}
	if channels and len({row["value"] for row in delivery_setup.channels_for_a_wish(store)}) > 1:
		# Asked for from one of the store's shops, so it is for that shop; emptied, it is for them all.
		values["medusa_sales_channel"] = channels[0]
	return {
		"label": _("Write a delivery wish for this product"),
		"route": _new(delivery_setup.WISH, values),
	}


def _slug(doctype):
	return frappe.scrub(doctype).replace("_", "-")


def _form(doctype, name):
	"""The Desk address of one record."""
	return f"/desk/{_slug(doctype)}/{quote(str(name), safe='')}"


def _new(doctype, values):
	"""The Desk address of a new record with these boxes filled in already."""
	return f"/desk/{_slug(doctype)}/new?{urlencode(values)}"


# How far a product has come at one shop
# --------------------------------------


def reach(product, store, records, row, found=None):
	"""What the line of one shop says beside its six words: ``surfaces``, ``sellers``, ``stage``, ``stages``,
	``last``, ``who``, ``retry``, ``newer`` and ``go`` (`docs/FOR_THE_PIM.md`).

	``records``: the PIM records of the product that a change can be about, as ``simple`` gathers them.
	``row``: the line ``simple`` worked out. The stage follows that line and never contradicts it; this
	only looks closer at what waits, and at what a later reading of the shop found. ``found``: what
	``changes`` answered, where whoever asks has read it already.
	"""
	found = changes(store, records) if found is None else found
	latest = {}
	for change in found:
		latest.setdefault(change.business_key, change)
	waiting = [change for change in latest.values() if change.status in (*DUE_STATUSES, SENDING)]
	held = [change for change in waiting if change.held_for]
	failed = [change for change in latest.values() if change.status == NEEDS_ATTENTION]
	arrived = [change for change in found if change.status == SENT and change.sent_on]
	accepted_on = max((get_datetime(change.sent_on) for change in arrived), default=None)
	key = row.get("key")
	looked = _looked(product, store, records, accepted_on) if key in ("sent", "there") else None

	if key in KEPT_BACK:
		stage = OFF_SALE
	elif key == "stopped":
		stage = FAILED
	elif key == "unsure":
		stage = UNSURE
	elif key == "waiting":
		stage = HELD if waiting and len(held) == len(waiting) else QUEUED
	elif key in ("sent", "there") and row.get("newer"):
		# The shop has an older version, and nothing is on the send list for the newer one yet.
		stage = PREPARED
	elif key in ("sent", "there"):
		stage = VISIBLE if looked and looked.visible else SEEN if looked and looked.seen else ACCEPTED
	elif key == "not_sent":
		stage = PREPARED
	else:
		stage = NOT_FOR_SHOP

	reason = _held_words(held[0].held_for) if held else None
	unsure = [change for change in latest.values() if change.status == NOT_CONFIRMED]
	return {
		"surfaces": surfaces_of(store),
		"sellers": sellers_of(store),
		"stage": stage,
		"stages": _stages(stage, row, reason, accepted_on, looked),
		"last": _last(accepted_on, looked),
		"who": _who(stage, held, failed),
		"retry": _retry(product, store, failed) if stage == FAILED else None,
		"newer": bool(row.get("newer")),
		"go": _look_at(unsure) if stage == UNSURE else None,
	}


def changes(store, records):
	"""The changes that say where a product stands at this shop, the newest first, without its stops: the
	newest one about each thing (``business_key``), and the newest of each kind the shop took of it.

	The database picks them. Reading a number of the newest ones lost what stopped long ago: a choice the
	shop had refused looked taken once its product had been saved often enough after it."""
	about, values = [], [store, STOP_OPERATION, WITHDRAWN_STATUSES]
	for doctype, names in records.items():
		if names:
			about.append("(subject_doctype = %s and subject_name in %s)")
			values += [doctype, tuple(names)]
	if not about:
		return []
	return frappe.db.sql(
		f"""select * from (
			select name, status, held_for, sent_on, business_key, creation, operation, last_error_code,
				last_error, next_attempt_after,
				row_number() over (partition by business_key order by creation desc, name desc) as newest,
				row_number() over (partition by business_key, operation, status
					order by creation desc, name desc) as newest_of_its_kind
			from `tab{CHANGE}`
			where external_instance = %s and operation != %s and status not in %s
			and ({" or ".join(about)})
		) picked
		where newest = 1 or (status = %s and newest_of_its_kind = 1)
		order by creation desc, name desc""",
		(*values, SENT),
		as_dict=True,
	)


def _stages(stage, row, reason, accepted_on, looked):
	"""The five steps of a product at a shop, as the shared drawing of steps takes them
	(``pimJourney.steps``): ``key``, ``label``, ``number``, ``state`` and ``note``."""
	done, todo = "done", "todo"
	steps = {
		PREPARED: [todo, None],
		QUEUED: [todo, None],
		ACCEPTED: [todo, None],
		SEEN: [todo, None],
		VISIBLE: [todo, None],
	}

	def reached(*keys):
		for key in keys:
			steps[key][0] = done

	if stage == PREPARED:
		reached(PREPARED)
		steps[QUEUED][1] = _("Not sent yet")
	elif stage in (QUEUED, HELD, FAILED, UNSURE):
		reached(PREPARED)
		steps[QUEUED] = {
			QUEUED: ["waiting", _("Waits its turn on the send list")],
			HELD: ["blocked", reason or _("Waits on the send list")],
			FAILED: ["blocked", _("The shop did not take it")],
			UNSURE: ["open", _("Not sure it arrived")],
		}[stage]
	elif stage in (ACCEPTED, SEEN, VISIBLE):
		reached(PREPARED, QUEUED, ACCEPTED)
		if looked and looked.seen:
			reached(SEEN)
			steps[SEEN][1] = _("Found there on {0}").format(_day(looked.when))
			if looked.visible:
				reached(VISIBLE)
				steps[VISIBLE][1] = looked.words or _("Published when last read")
			else:
				steps[VISIBLE] = ["open", looked.why or _("Not published when last read")]
		elif looked and looked.gone:
			steps[SEEN] = ["blocked", _("Not found at the shop on {0}").format(_day(looked.when))]
		else:
			steps[SEEN][1] = _("The shop has not been read since")
	if accepted_on and steps[ACCEPTED][0] == done:
		steps[ACCEPTED][1] = _("The shop took it on {0}").format(_day(accepted_on))
	elif accepted_on and stage in (PREPARED, QUEUED, HELD, FAILED, UNSURE):
		# An older version is at the shop while a newer one waits, failed or is not confirmed.
		steps[ACCEPTED][1] = _("It has the version of {0}").format(_day(accepted_on))
	labels = {
		PREPARED: _("Prepared"),
		QUEUED: _("On the send list"),
		ACCEPTED: _("Accepted by the shop"),
		SEEN: _("Seen at the shop"),
		VISIBLE: _("Visible to buy"),
	}
	return [
		{"key": key, "label": labels[key], "number": number, "state": state, "note": note}
		for number, (key, (state, note)) in enumerate(steps.items(), start=1)
	]


def _last(accepted_on, looked):
	"""The last thing known for certain about the product at this shop, and when; None when nothing is."""
	if (
		looked
		and (looked.seen or looked.gone)
		and not (accepted_on and get_datetime(looked.when) < accepted_on)
	):
		if looked.gone:
			result = _("A reading of the shop did not find it there")
		elif looked.visible:
			result = looked.last or _("A reading of the shop found it published")
		else:
			result = looked.last or _("A reading of the shop found it, not published")
		return {"result": result, "when": _day(looked.when), "on": str(looked.when)}
	if accepted_on:
		return {"result": _("The shop took it"), "when": _day(accepted_on), "on": str(accepted_on)}
	return None


def why_not_taken(change, there):
	"""Why the shop did not take it, in staff words. ``there``: the shop has an older version."""
	if change.last_error_code in NO_ANSWER:
		words = _("The shop did not answer, and it was tried as often as allowed.")
	elif change.last_error_code in KEY_REFUSED:
		words = _(
			"The shop did not accept our key. A System Manager checks the key on the Store Connection first."
		)
	else:
		words = " ".join(str(change.last_error or "").split())
		words = words if len(words) <= 300 else words[:297] + "…"
	if there:
		words = " ".join(filter(None, (words, _("Customers there go on seeing what the shop had before."))))
	return words or None


def tried_already(waiting):
	"""That the last try failed and when the next one is, for changes that are tried again by themselves."""
	days = [
		change.next_attempt_after
		for change in waiting
		if change.status == WILL_RETRY and change.next_attempt_after
	]
	if not days:
		return None
	return _("The last try did not get through. It is tried again by itself, from {0}.").format(
		_day(min(days))
	)


def _look_at(unsure):
	"""The update nobody is sure of, for a login that may say whether it arrived."""
	if not unsure or not _may_decide():
		return None
	return {"label": _("Look at the update"), "address": CHANGE_FORM + unsure[0].name}


def stopped():
	"""Hook ``pim_products_not_taken``: products that a shop did not take (``shops``, by the names the
	product's page gives them) or may not have taken (``unsure``), for My Work of whoever may put it right: ``[{"product", "shops",
	"unsure"}]``, the longest waiting first. Empty for every other login."""
	from cetech_commerce_bridge.simple import product_in_shops

	if not _may_decide():
		return []
	names = []
	# Only what no newer change stands above. The others are over, and one that was never confirmed keeps
	# that word for good: enough of them would hide what stopped today.
	for change in frappe.db.sql(
		f"""select bad.subject_doctype, bad.subject_name from `tab{CHANGE}` bad
		where bad.status in %s and bad.operation != %s and bad.subject_doctype in %s
		and not exists (select 1 from `tab{CHANGE}` newer
			where newer.external_instance = bad.external_instance and newer.operation = bad.operation
			and newer.business_key = bad.business_key and newer.creation > bad.creation
			and newer.status not in %s)
		order by bad.modified asc limit 200""",
		(
			(NEEDS_ATTENTION, NOT_CONFIRMED),
			STOP_OPERATION,
			(MODEL, LISTING, SKU, OFFER),
			WITHDRAWN_STATUSES,
		),
		as_dict=True,
	):
		product = _product_of(change)
		if product and product not in names:
			names.append(product)
	rows = []
	for product in names:
		if len(rows) == MOST_STOPPED:
			break
		# The product's own page decides: it knows of a stop, and of a list the product was taken off.
		at = {FAILED: [], UNSURE: []}
		for row in product_in_shops(product):
			if row["stage"] in at:
				at[row["stage"]] += _names_here(product, row)
		if any(at.values()):
			rows.append({"product": product, "shops": at[FAILED], "unsure": at[UNSURE]})
	return rows


def _product_of(change):
	"""The product a change is about."""
	name = change.subject_name
	if change.subject_doctype == OFFER:
		name = frappe.db.get_value(OFFER, name, "sku")
	if change.subject_doctype in (OFFER, SKU):
		return frappe.db.get_value(SKU, name, "product_model")
	if change.subject_doctype == LISTING:
		return frappe.db.get_value(LISTING, name, "product_model")
	return name if frappe.db.exists(MODEL, name) else None


def _who(stage, held, failed=()):
	"""Who puts it right when it does not go on by itself; None when nobody has to."""
	if stage == FAILED and any(change.last_error_code in KEY_REFUSED for change in failed):
		return _("A System Manager")
	if stage in (FAILED, UNSURE):
		return _("A PIM Manager")
	if stage == HELD and held:
		reason = held[0].held_for
		if reason in HELD_BY_ANOTHER_CHANGE:
			return None
		return _("A PIM Manager") if reason in HELD_FOR_DELIVERY else _("A System Manager")
	return None


def _held_words(reason):
	from cetech_commerce_bridge.simple import held_words

	return held_words(reason)


def _retry(product, store, failed):
	"""Try again, for a login that may decide about a change, when this shop did not take the product."""
	if not failed or not _may_decide():
		return None
	shop = store_name(store)
	return {
		"label": _("Try again"),
		"method": TRY_AGAIN,
		"args": {"product": product, "shop": store},
		"confirm": _(
			"Send this product to {0} again? Only what {0} did not take is sent again. Nothing goes to any other shop."
		).format(shop),
		# Whether sending it again is what helps: nothing about the product or the key was refused.
		"helps": all(change.last_error_code in NO_ANSWER for change in failed),
	}


def _may_decide():
	user = frappe.session.user
	return user == "Administrator" or bool(MANAGER_ROLES & set(frappe.get_roles(user)))


@frappe.whitelist(methods=["POST"])
def try_again(product, shop):
	"""Send again what one shop did not take of one product. Returns ``{"again", "message"}``.

	Only the product's changes for this shop that stand at Needs Attention are given another round, the
	oldest first, through the send list's own Try again now (``sending/outbox.try_again``), which
	checks once more that the login may decide. A change that is Not Confirmed is left alone: the shop
	may have it. Nothing of another shop or another product is touched, and nothing is sent here: the
	send list sends in its next round, under its own locks.
	"""
	from cetech_commerce_bridge.sending import outbox
	from cetech_commerce_bridge.simple import _records_of

	if not frappe.db.exists(MODEL, product):
		frappe.throw(_("This product does not exist. Load the page again."), frappe.DoesNotExistError)
	frappe.has_permission(MODEL, "read", doc=product, throw=True)
	if not frappe.db.exists(CONNECTION, shop):
		frappe.throw(
			_("The store app has no shop of this name. Load the page again."), frappe.DoesNotExistError
		)
	if not _may_decide():
		frappe.throw(
			_("Your login may not send a product to a shop again. Ask a PIM Manager."), frappe.PermissionError
		)
	latest = {}
	for change in changes(shop, _records_of(product)):
		latest.setdefault(change.business_key, change)
	failed = sorted(
		(change for change in latest.values() if change.status == NEEDS_ATTENTION),
		key=lambda change: (change.creation, change.name),
	)
	if not failed:
		frappe.throw(
			_(
				"Nothing of this product stopped at {0}, so there is nothing to send again. Load the page again to see where it stands."
			).format(store_name(shop)),
			frappe.ValidationError,
		)
	note = _("Try again, pressed on the product's page.")
	for change in failed:
		outbox.try_again(change.name, note)
	count = len(failed)
	return {
		"again": count,
		"message": (
			_("1 update goes to {0} again at the send list's next round.").format(store_name(shop))
			if count == 1
			else _("{0} updates go to {1} again at the send list's next round.").format(
				count, store_name(shop)
			)
		),
	}


# What a later reading of the shop found
# --------------------------------------


def _looked(product, store, records, accepted_on):
	"""What a reading of the shop made after it took the product found: ``seen``, ``visible``,
	``gone``, ``when`` and ``why`` (why customers do not see it). None when the shop has not been read
	since, or when nothing here can tell."""
	if kind_of(store) == MEDUSA:
		return _looked_at_medusa(product, store, accepted_on)
	return _since_the_stop(
		product, store, _newest(accepted_on, _looked_at_woocommerce(store, records), _arrived(product, store))
	)


def _since_the_stop(product, store, found):
	"""What was found before a stop hid the product there is over, also when it is sold again since: the
	store app never publishes it again by itself (`woocommerce/stops.py`)."""
	off = off_sale.hidden_since(product, store)
	if not off or (found and get_datetime(found.when) > get_datetime(off)):
		return found
	return frappe._dict(
		seen=True,
		gone=False,
		visible=False,
		when=off,
		why=_("Taken off sale on {0}. A person publishes it at the shop").format(_day(off)),
		last=_("It was taken off sale there"),
	)


def _newest(accepted_on, reading, arrival):
	"""The newer of the last reading of the shop's products and the looks at a new arrival. A reading made
	before the shop took the newest version says nothing about it, but it still stands before an older
	arrival: whoever hid the product at the shop since then is known only from it."""
	if arrival and not (reading and get_datetime(reading.when) > get_datetime(arrival.when)):
		return arrival
	if not reading or not accepted_on or get_datetime(reading.when) <= accepted_on:
		return None
	return reading


def _arrived(product, store):
	"""What the store app found while it put a new product on sale by itself (`woocommerce/arrivals.py`)."""
	found = arrivals.found_there(store, product)
	if not found:
		return None
	return frappe._dict(
		seen=True,
		gone=False,
		visible=found.visible,
		when=found.when,
		why=None if found.visible else _("Not on sale there yet"),
		words=found.words.format(_day(found.when)) if found.words else None,
		last=found.last,
	)


def _looked_at_medusa(product, store, accepted_on):
	"""The daily comparison reads every product of a Medusa store and lists what differs. A product it
	compared and lists nothing for is there as it was sent."""
	compared = frappe.db.get_value(CONNECTION, store, "last_compared_on")
	if not (compared and accepted_on) or get_datetime(compared) <= accepted_on:
		return None
	kinds = set(
		frappe.get_all(
			DIFFERENCE,
			filters={
				"external_instance": store,
				"pim_record": product,
				"state": ("in", ("Open", "Seen")),
				"kind": ("in", (GONE, NOT_PUBLISHED, OTHER_CHANNELS)),
			},
			pluck="kind",
		)
	)
	found = frappe._dict(seen=GONE not in kinds, gone=GONE in kinds, visible=False, when=compared, why=None)
	if found.seen:
		if NOT_PUBLISHED in kinds:
			found.why = _("A draft at the shop: no customer sees it")
		elif OTHER_CHANNELS in kinds:
			found.why = _("Sold in other sales channels than it was sent for")
		else:
			found.visible = True
	return found


def _looked_at_woocommerce(store, records):
	"""A WooCommerce shop's products are read into the holding list (Store Products), each with the
	shop's own status and when it was last seen."""
	numbers = []
	for doctype, names in records.items():
		if names:
			numbers += frappe.get_all(
				MAPPING,
				filters={
					"external_instance": store,
					"internal_doctype": doctype,
					"internal_name": ("in", names),
					"external_entity_type": "product",
				},
				pluck="external_id",
			)
	if not numbers:
		return None
	rows = frappe.get_all(
		STORE_PRODUCT,
		filters={"external_instance": store, "store_id": ("in", numbers)},
		fields=["store_status", "gone_from_store", "last_seen_on"],
		order_by="last_seen_on desc",
		limit=1,
	)
	if not rows or not rows[0].last_seen_on:
		return None
	row = rows[0]
	found = frappe._dict(
		seen=not cint(row.gone_from_store),
		gone=bool(cint(row.gone_from_store)),
		visible=False,
		when=row.last_seen_on,
		why=None,
	)
	if found.seen:
		if row.store_status == "publish":
			found.visible = True
		else:
			found.why = _('The shop marks it "{0}": no customer sees it').format(row.store_status or "-")
	return found


def _day(value):
	return frappe.utils.format_datetime(get_datetime(value), "d MMM, HH:mm") if value else None
