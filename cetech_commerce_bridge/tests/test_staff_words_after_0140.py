# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Older wording, said the way cetech_pim 0.20.4 says it on its own screens (6 Dec 2026).

- The PIM's product text box Slug is called Web Path. The store app called the same thing Slug,
  "web address" and "Address Name"; it says web path everywhere now (one word for one thing). The
  messages that say it are tested where they are made: `test_google_feed`, `test_google_feed_rules`,
  `test_take_in_imported`, `test_sender`.
"""

import frappe
from cetech_pim.tests.base import PIMTestCase


class TestTheStoreProductSaysWebPath(PIMTestCase):
	def test_the_stores_web_path_is_called_web_path_with_a_line_under_it(self):
		field = frappe.get_meta("Bridge Store Product").get_field("slug")
		self.assertEqual(field.label, "Web Path")
		self.assertEqual(
			field.description,
			"The end of the product's page address at the store, such as silverine-surface-pump.",
		)
		self.assertTrue(field.read_only)
