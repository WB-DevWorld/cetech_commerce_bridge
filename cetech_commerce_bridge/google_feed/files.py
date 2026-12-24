# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The two file formats Google accepts for products, from the feed's entries. Writes text only.

XML, as Google's RSS 2.0 page shows it: ``<rss xmlns:g="http://base.google.com/ns/1.0"
version="2.0">``, a ``<channel>`` with its title, link and description, and one ``<item>`` per
product. Every product attribute carries the ``g:`` prefix, title, link and description too, as
in Google's own example; an attribute without the prefix would be ignored. A repeated attribute
(``additional_image_link``) is one element per value. Text is escaped as XML; characters XML
does not allow are dropped. The file is UTF-8.

Tab-separated, as Google's page for tab-delimited files says: the first line names the
attributes, one product per line, no tab or line break inside a value, no tab at the end of a
line. A repeated attribute is one cell with its values separated by commas, and a comma inside
an image's address is written %2C. A value with a double quote in it is put in double quotes,
its own doubled ("quoted attributes", on by default for a new data source in Merchant Center).
Only the columns that some product fills are written, and ``condition``, always filled, is last,
so that no line ends with a tab.

A title or description written with AI goes under ``structured_title`` or
``structured_description`` instead, with ``trained_algorithmic_media`` as its source, as Google
asks (answers 14743464, 6324415 and 6324468): two elements inside one in XML; in the tab-separated
file the source, a colon and the text, which is put in quotes when it holds a colon or a quote.

A specification (``product_detail``) is a name and a value: two elements inside one in XML; in the
tab-separated file ``:name:value``, the empty first part being Google's section name. There a part,
or a highlight, that holds a comma, a colon or a quote is put in quotes (answers 9218260, 9216100).
"""

import re
from xml.sax.saxutils import escape

from cetech_commerce_bridge.google_feed import GOOGLE_NAMESPACE
from cetech_commerce_bridge.google_feed.entries import ATTRIBUTE_ORDER, WRITTEN_WITH_AI

NOT_IN_XML = re.compile("[^\u0009\u000a\u000d -퟿-�\U00010000-\U0010ffff]")


AI_SOURCE = "trained_algorithmic_media"
STRUCTURED = {"title": "structured_title", "description": "structured_description"}


def _by_ai(attributes, name):
	return name in STRUCTURED and name in (attributes.get(WRITTEN_WITH_AI) or [])


def xml_text(value):
	return escape(NOT_IN_XML.sub("", str(value)))


def make_xml(entries, title, link, description):
	"""The RSS 2.0 file, as text. ``entries`` are the attribute dicts of the products in the file."""
	lines = [
		'<?xml version="1.0" encoding="UTF-8"?>',
		f'<rss xmlns:g="{GOOGLE_NAMESPACE}" version="2.0">',
		"<channel>",
		f"<title>{xml_text(title)}</title>",
		f"<link>{xml_text(link)}</link>",
		f"<description>{xml_text(description)}</description>",
	]
	for attributes in entries:
		lines.append("<item>")
		for name in ATTRIBUTE_ORDER:
			value = attributes.get(name)
			for one in value if isinstance(value, list) else [value]:
				if one in (None, ""):
					continue
				if name == "product_detail":
					lines.append(
						f"<g:product_detail><g:attribute_name>{xml_text(one[0])}</g:attribute_name>"
						f"<g:attribute_value>{xml_text(one[1])}</g:attribute_value></g:product_detail>"
					)
					continue
				if _by_ai(attributes, name):
					lines.append(
						f"<g:{STRUCTURED[name]}><g:digital_source_type>{AI_SOURCE}</g:digital_source_type>"
						f"<g:content>{xml_text(one)}</g:content></g:{STRUCTURED[name]}>"
					)
					continue
				lines.append(f"<g:{name}>{xml_text(one)}</g:{name}>")
		lines.append("</item>")
	lines.extend(["</channel>", "</rss>"])
	return "\n".join(lines) + "\n"


def tsv_cell(name, value):
	"""One cell: no tab or line break inside, a repeated value joined with commas."""
	if name == "product_detail":
		value = ",".join(f":{_part(label)}:{_part(text)}" for label, text in value or [])
	elif name == "product_highlight":
		value = ",".join(_part(one) for one in value or [])
	elif isinstance(value, list):
		value = ",".join(one.replace(",", "%2C") for one in value if one)
	text = re.sub(r"[\t\r\n]+", " ", str(value or "")).strip()
	text = re.sub(r" {2,}", " ", text)
	if '"' in text or (name == "product_type" and "," in text):
		text = '"' + text.replace('"', '""') + '"'
	return text


def _part(text):
	"""One part of a cell that holds several, in quotes when it could be read as more than one."""
	if re.search(r'[,:"]', text):
		return '"' + text.replace('"', '""') + '"'
	return text


def make_tsv(entries):
	"""The tab-separated file, as text. Only the columns some product fills; ``condition`` last."""
	entries = [_told_apart(attributes) for attributes in entries]
	used = [name for name in TSV_ORDER if name != "condition" and any(_filled(e.get(name)) for e in entries)]
	columns = [*used, "condition"]
	lines = ["\t".join(columns)]
	for attributes in entries:
		lines.append("\t".join(tsv_cell(name, attributes.get(name)) for name in columns))
	return "\n".join(lines) + "\n"


TSV_ORDER = tuple(
	column
	for name in ATTRIBUTE_ORDER
	for column in ((name, STRUCTURED[name]) if name in STRUCTURED else (name,))
)


def _told_apart(attributes):
	"""The columns of one product: a text written with AI moves to its structured column."""
	columns = dict(attributes)
	for name, structured in STRUCTURED.items():
		if _by_ai(attributes, name) and attributes.get(name):
			text = re.sub(r"\s+", " ", str(columns.pop(name))).strip()
			if ":" in text or '"' in text:
				text = '"' + text.replace('"', '""') + '"'
			columns[structured] = f"{AI_SOURCE}:{text}"
	return columns


def _filled(value):
	if isinstance(value, list):
		return any(value)
	return value not in (None, "")
