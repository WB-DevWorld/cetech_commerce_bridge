# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A short description with bold and italic (cetech_pim D59): only a shop that can show it gets it formatted."""

from frappe.tests import UnitTestCase

from cetech_commerce_bridge.google_feed.entries import plain_text
from cetech_commerce_bridge.woocommerce.transform import _copy_fields

LONG = '<h2>Use</h2><ul><li>One<ul><li>Two</li></ul></li></ul><p style="text-align:center">Middle</p>'


def copied(**content):
	return _copy_fields({"content": {"title": "Hammer", "slug": "hammer", **content}})


class TestFormattedDescriptions(UnitTestCase):
	def test_woocommerce_gets_the_formatted_one_where_there_is_one(self):
		fields = copied(
			short_description="A steel hammer.",
			short_description_html="<p>A <strong>steel</strong> hammer.</p>",
			long_description=LONG,
		)
		self.assertEqual(fields["short_description"], "<p>A <strong>steel</strong> hammer.</p>")
		self.assertEqual(fields["description"], LONG)

	def test_an_approved_copy_from_before_is_sent_exactly_as_it_was(self):
		self.assertEqual(copied(short_description="Plain words")["short_description"], "Plain words")
		self.assertIsNone(copied()["short_description"])

	def test_google_gets_the_words_of_a_long_text_in_order(self):
		self.assertEqual(
			plain_text(LONG).replace("\n", " ").split(), ["Use", "-", "One", "-", "Two", "Middle"]
		)
