# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The store app's bench commands. Bench finds them here (`frappe.utils.bench_helper`)."""

import click
from frappe.commands import get_site, pass_context


@click.command("make-product-feed")
@click.argument("feed", required=False)
@pass_context
def make_product_feed(context, feed=None):
	"""Make the file of a product feed in Google's format, or of every feed when none is named.

	FEED is the feed's name, as on its page, or its reference. The file is saved on the feed, as
	the Make the file button does. Nothing is sent to Google, and nothing in ERPNext is changed.
	"""
	import frappe

	from cetech_commerce_bridge.google_feed.feed import find_feeds, make_file

	frappe.init(site=get_site(context))
	frappe.connect()
	try:
		frappe.set_user("Administrator")
		names = find_feeds(feed)
		if not names:
			raise click.ClickException(
				f"No product feed is called {feed}." if feed else "There is no product feed on this site yet."
			)
		for name in names:
			title = frappe.db.get_value("Bridge Product Feed", name, "feed_name")
			result = make_file(name, commit=True)
			click.echo(f"{title} ({name}): {describe(result)}")
	finally:
		frappe.destroy()


def describe(result):
	"""One line for a terminal: what went in, what was left out, and where the files are."""

	def count(number, one, many):
		return f"{number} {one if number == 1 else many}"

	parts = [count(result["items_in"], "item in the file", "items in the file")]
	if result["items_with_problems"]:
		parts.append(f"{result['items_with_problems']} of them with problems")
	parts.append(count(result["items_left_out"], "listing left out", "listings left out"))
	parts.append(count(result["not_approved"], "listing not approved yet", "listings not approved yet"))
	text = ", ".join(parts) + f". Google's rules: {result['check_result']}."
	if result.get("file_problems"):
		text += f" {result['file_problems']}"
	return text + f" XML: {result['xml_file']}. Tab-separated: {result['tsv_file']}."


commands = [make_product_feed]
