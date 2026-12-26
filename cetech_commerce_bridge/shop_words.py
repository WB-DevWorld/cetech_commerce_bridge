# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Each shop's own words, and only the words for the country a shop sells in (PIM D74, D80).

The PIM keeps a product's approved words for a place (a country, a region, a city) and for one sales
surface alone, each with the search phrases that were checked with it. A shop gets them through
``cetech_pim.api.approved_local_texts`` and nothing else. Two boxes on the Store Connection, both
off, say how much of it goes. With both off a shop gets exactly what it got before.

**Send Each Shop's Own Words** (``send_shop_words``, a Medusa store). One Medusa product stands in
several shops (sales channels), and until now it carried the words of one sales surface only: the
one named first for it under Which Company Each Sales Surface Sells For. With the box ticked:

- ``metadata.cetech_local_texts`` holds the rows of that surface as before, and also the rows of
  every PIM sales surface that a line under Sales Channel for Each Medusa Sales Channel names. A
  row for one shop alone (``only_here`` true) says in ``channels`` which Medusa sales channels are
  that shop: the channels whose line names its surface. An empty list means that no line names the
  surface, so no shop is told to show the row; the note on the connection counts such products.
  Rows for every shop go once. A row with approved search phrases carries them as ``search_words``.
- ``metadata.cetech_words_by_channel`` gives each shop its own words for everywhere, ready to use:
  ``{sales channel id: {language: {box: words, "search_words": [...]}}}``, from the rows for that
  shop alone that name no place. Only the boxes that differ from the product's own words are
  there, and ``search_words`` only when the shop has some. A shop without words of its own is left out.

Unticked again, the rows go back to what they were, and an empty ``cetech_words_by_channel`` goes
once so that the store lets go of what it had.

**Send Only the Words for This Shop's Country** (``only_country_words``, any store). The words for
places of every other country than the store's are left out, so a shop in Ghana does not carry the
words for Lomé. The country is the one of the connection's Market. Words for the shop alone that
name no place always go. Where the market names no country, no words for a place go at all: the
save asks for a market with a country, and this holds should the market lose it later.
"""

import frappe
from frappe import _
from frappe.utils import cint

from cetech_commerce_bridge.markets import store_values

CONNECTION = "Bridge Store Connection"
MEDUSA = "medusa"
SWITCH = "send_shop_words"
COUNTRY_SWITCH = "only_country_words"
# The product's metadata field with each shop's own words for everywhere.
WORDS_BY_CHANNEL = "cetech_words_by_channel"
# What a row of ``cetech_local_texts`` has always held.
ROW = ("place", "place_name", "kind", "inside", "country", "only_here", "locale", "text")
# The boxes a customer or a search engine sees.
BOXES = ("title", "short_description", "long_description", "seo_title", "meta_description")
# The approved search phrases of a row, a list: for the shop's search and its tags.
PHRASES = "search_words"
# On a row for one shop alone: the Medusa sales channels that are that shop.
CHANNELS = "channels"
# The boxes of the connection that only a Medusa store uses, each with its name on the form.
MEDUSA_ONLY = (
	(SWITCH, "Send Each Shop's Own Words"),
	("send_company_skus", "Send Each Company's SKU"),
	("say_wholesale_from", "Say Where Wholesale Begins"),
)


def setting_of(store):
	"""What one store's connection says about words: ``each_shop`` (a Medusa store sends each shop's
	own), and ``country``: None while every place's words go, else the market's country, or False
	when the market names none."""
	each_shop, country_only = (
		cint(value) for value in frappe.db.get_value(CONNECTION, store, [SWITCH, COUNTRY_SWITCH]) or (0, 0)
	)
	country = None
	if country_only:
		country = store_values(store, "country") or False
	return frappe._dict(each_shop=bool(each_shop), country=country)


def approved(model, surface, country=None):
	"""The PIM's approved words of a product for one sales surface, as the PIM gives them.

	``country`` (from ``setting_of``): None asks for every place's words, exactly as before the box
	came; a country leaves out the places of every other one; False leaves out every place."""
	try:
		from cetech_pim.api import approved_local_texts
	except ImportError:
		return []
	if country is None:
		return approved_local_texts(model, surface)
	if not country:
		return [row for row in approved_local_texts(model, surface) if not row.get("place")]
	return approved_local_texts(model, surface, country=country)


def phrases_of(row):
	"""The approved search phrases of one row, as a list. Words approved before D74 have none."""
	found = row.get(PHRASES) or []
	return [str(phrase) for phrase in found] if isinstance(found, list | tuple) else []


def of_product(model, first_surface, gates, country=None):
	"""``(rows, by channel, without a shop)`` for a Medusa product with Send Each Shop's Own Words on.

	``rows``: what ``metadata.cetech_local_texts`` holds. ``by channel``: ``cetech_words_by_channel``.
	``without a shop``: True when a row for one shop alone names a surface no channel's line names.
	``first_surface``: the surface whose words went before the box came; ``gates`` (from
	``products.channel_gates``): ``{Medusa sales channel: the PIM sales surface its line names}``."""
	shops = {}
	for channel in sorted(gates or {}):
		if gates[channel]:
			shops.setdefault(gates[channel], []).append(channel)
	rows, by_channel, seen, without = [], {}, set(), False
	for number, surface in enumerate(dict.fromkeys([first_surface, *shops])):
		own = {}
		for row in approved(model, surface, country):
			sent = {field: row[field] for field in ROW}
			phrases = phrases_of(row)
			if row["only_here"]:
				sent[CHANNELS] = shops.get(surface, [])
				without = without or not sent[CHANNELS]
				if not row["place"]:
					words = {box: row["text"][box] for box in BOXES if row["text"].get(box)}
					if phrases:
						words[PHRASES] = phrases
					if words:
						own[row["locale"]] = words
			elif (row["place"], row["locale"]) in seen:
				# For every shop: the same row comes with each surface asked about.
				continue
			else:
				seen.add((row["place"], row["locale"]))
			if phrases:
				sent[PHRASES] = phrases
			# The PIM's own order, then the order of the surfaces.
			rows.append(((row["place"] or "", row["locale"], not row["only_here"], number), sent))
		if own:
			for channel in shops.get(surface, []):
				by_channel[channel] = own
	return [sent for _key, sent in sorted(rows, key=lambda pair: pair[0])], by_channel, without


def check_connection(connection):
	"""Store Connection, on save: what the boxes need before they may be on."""
	if connection.store_kind != MEDUSA:
		for field, label in MEDUSA_ONLY:
			if cint(connection.get(field)):
				frappe.throw(
					_("{0} is for a Medusa store only. Untick it.").format(_(label)), frappe.ValidationError
				)
	if not cint(connection.get(COUNTRY_SWITCH)):
		return
	market = connection.get("market")
	if not market or not frappe.db.get_value("Bridge Market", market, "country"):
		frappe.throw(
			_(
				"Send Only the Words for This Shop's Country needs a Market that names its country. Choose one under Market on this connection, or fill in the country on the market, or untick the box."
			),
			frappe.ValidationError,
		)
