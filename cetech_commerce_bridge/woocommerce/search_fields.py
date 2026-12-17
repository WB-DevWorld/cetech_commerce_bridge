# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A product's search title and description, in the fields of the store's SEO plugin. Off by default.

The text is the listing's Search Title and Search Description as the PIM sealed them when the
listing was prepared (the publication contract's ``content.seo_title`` and
``content.meta_description``). The store plan carries them as ``catalogue_seo``; they are never
read from the PIM's live records. The Store Connection's **Send the Search Title and Description
To** says which plugin's fields get them: None (the default), Yoast SEO or Rank Math.

Read in the staging shop's code on 6 December 2026 (WooCommerce 11.3.1, Yoast SEO 29.0, Rank
Math 1.0.283), before this was built:

- **Yoast SEO** keeps a post's own search title in ``_yoast_wpseo_title`` and its description in
  ``_yoast_wpseo_metadesc`` (``WPSEO_Meta``, prefix ``_yoast_wpseo_``). It registers them with a
  cleaning function (tags taken out; line breaks, tabs and double spaces made one space) and
  without a REST route of their own. Its pages read them from its own table, which it builds
  again when one of its fields is added or changed (``Indexable_Post_Meta_Watcher``).
- **Rank Math** keeps them in ``rank_math_title`` and ``rank_math_description`` (``Metadata``,
  prefix ``rank_math_``). Its own route (``rankmath/v1/updateMeta``) needs a WordPress user signed
  in; a WooCommerce key signs in to WooCommerce's own routes only, and the store app's client goes
  nowhere else.
- **WooCommerce's REST API** writes each row of a product's ``meta_data`` with
  ``update_meta_data`` (``MetaDataUtil::update``): a row with the key of one the product has
  changes it, a new key adds one. It refuses only its own internal keys, and neither plugin's
  are among them; its answer shows them in ``meta_data``.

What goes, and what does not:

- Only a product (a simple product, or the main product of one with choices). A choice has no
  page of its own, and gets none.
- Only a value the sealed listing has. An empty or missing one is left out, so the store app
  never writes a blank over what the store holds, and never clears one. Line breaks and runs of
  spaces become one space: both are one-line fields.
- Never the plan's ``catalogue_seo`` itself: WooCommerce does not know it.
"""

import html
import re

NONE = "None"
YOAST = "Yoast SEO"
RANK_MATH = "Rank Math"
PLUGINS = (YOAST, RANK_MATH)
CHOICES = (NONE, *PLUGINS)

# The PIM's name for each text, the plugin's field for it, and the words for a person.
# The search keyword (cetech_pim 1.5) goes into each plugin's focus keyword: Yoast SEO's
# ``_yoast_wpseo_focuskw`` and Rank Math's ``rank_math_focus_keyword``.
FIELDS = {
	YOAST: (
		("seo_title", "_yoast_wpseo_title"),
		("meta_description", "_yoast_wpseo_metadesc"),
		("search_keyword", "_yoast_wpseo_focuskw"),
	),
	RANK_MATH: (
		("seo_title", "rank_math_title"),
		("meta_description", "rank_math_description"),
		("search_keyword", "rank_math_focus_keyword"),
	),
}
WORDS = {
	"seo_title": "search title",
	"meta_description": "search description",
	"search_keyword": "search keyword",
}
# Every field above, to the plugin and the PIM's name for it.
KEYS = {key: (plugin, text) for plugin, pairs in FIELDS.items() for text, key in pairs}
PLAN_KEY = "catalogue_seo"
SPACES = re.compile(r"\s+")


def one_line(value):
	"""The text as one line, or None when nothing is left of it."""
	if not isinstance(value, str):
		return None
	text = SPACES.sub(" ", value).strip()
	return text or None


def rows_for(texts, plugin):
	"""The ``meta_data`` rows for the chosen plugin: one for each text the listing has."""
	if plugin not in FIELDS:
		return []
	texts = texts if isinstance(texts, dict) else {}
	rows = []
	for text, key in FIELDS[plugin]:
		value = one_line(texts.get(text))
		if value:
			rows.append({"key": key, "value": value})
	return rows


def for_store(document, plugin):
	"""The document as the store is to get it, and a sentence for the attempt.

	``catalogue_seo`` is always taken out. With a plugin chosen, the listing's search title and
	description are added to ``meta_data`` under that plugin's fields; the sentence says when the
	listing had neither, so that a person knows why none went.
	"""
	document = dict(document)
	texts = document.pop(PLAN_KEY, None)
	if plugin not in FIELDS:
		return document, ""
	rows = rows_for(texts, plugin)
	if not rows:
		return (
			document,
			f" The listing has no search title or description, so nothing went into {plugin}'s fields. "
			"To send them, add them to the product's text in the PIM, and prepare the listing again once "
			"it is approved.",
		)
	ours = {row["key"] for row in rows}
	kept = [
		row
		for row in document.get("meta_data") or []
		if not (isinstance(row, dict) and row.get("key") in ours)
	]
	document["meta_data"] = kept + rows
	return document, ""


def read_back(document, back):
	"""How the store shows the search fields that were sent: ``(differences, sentence)``.

	``differences`` are lines in the read-back's own form ("search title: sent ..., the store
	shows ..."); ``sentence`` says which plugin's fields were written, when all agree.
	"""
	sent = [
		row
		for row in (document or {}).get("meta_data") or []
		if isinstance(row, dict) and row.get("key") in KEYS
	]
	if not sent:
		return [], ""
	differ = []
	for row in sent:
		shown = field_shown(back, row["key"])
		if _plain(shown) != _plain(row.get("value")):
			words = WORDS[KEYS[row["key"]][1]]
			differ.append(f"{words}: sent {row.get('value')}, the store shows {_plain(shown) or '(none)'}")
	plugin = KEYS[sent[0]["key"]][0]
	names = {KEYS[row["key"]][1] for row in sent}
	what = _what(names)
	sentence = "" if differ else f" Its {what} went into {plugin}'s fields."
	return differ, sentence


def _what(names):
	"""The words for the texts sent: "search title and description", "search keyword", ..."""
	if names == {"seo_title", "meta_description"}:
		return "search title and description"
	if names == {"seo_title", "meta_description", "search_keyword"}:
		return "search title, description and keyword"
	words = [WORDS[name] for name in ("seo_title", "meta_description", "search_keyword") if name in names]
	return " and ".join(words)


def field_shown(record, key):
	"""The value the store shows for one of a product's fields (``meta_data``), or None."""
	rows = record.get("meta_data") if isinstance(record, dict) else None
	for row in rows or []:
		if isinstance(row, dict) and row.get("key") == key:
			value = row.get("value")
			return None if value is None else str(value)
	return None


def _plain(value):
	return one_line(html.unescape(str(value or ""))) or ""
