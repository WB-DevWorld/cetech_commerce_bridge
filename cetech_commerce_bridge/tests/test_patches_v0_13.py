# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The three patches the upgrade to 0.13.3 runs, on a site that has nothing for them.

Review of 0.13.3, finding 8. That each changes nothing when run a second time is tested beside
what each puts right (`test_catalogue_import`, `test_intake`, `test_take_in_imported`), with
`what_the_patches_touch` below.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase

from cetech_commerce_bridge.patches.v0_13 import (
	category_sending_settled,
	holding_list_without_html_codes,
	variations_matched_after_undo,
)

PATCHES = (holding_list_without_html_codes, category_sending_settled, variations_matched_after_undo)


def what_the_patches_touch():
	"""Every row the three patches could change, as it is now, and the counts of what they could add."""
	rows = {
		doctype: frappe.db.sql(f"select * from `tab{doctype}` order by name", as_dict=True)
		for doctype in ("Bridge Store Product", "Bridge Map Line")
	}
	rows["category numbers"] = frappe.db.sql(
		"""select * from `tabPIM External Entity Mapping`
		where internal_doctype = 'PIM Category' order by name""",
		as_dict=True,
	)
	for doctype in ("PIM Sync Log", "Error Log", "Version"):
		if frappe.db.table_exists(doctype):
			rows[doctype] = frappe.db.count(doctype)
	return rows


class TestTheUpgradePatchesOf0133(PIMTestCase):
	def test_on_a_site_with_no_store_and_no_data_they_do_nothing(self):
		for doctype in ("Bridge Store Product", "Bridge Map Line", "Bridge Store Connection"):
			frappe.db.delete(doctype)
		before = what_the_patches_touch()
		for module in PATCHES:
			module.execute()
		self.assertEqual(what_the_patches_touch(), before)
		self.assertEqual((before["Bridge Store Product"], before["Bridge Map Line"]), ([], []))

	def test_on_a_site_without_the_store_apps_tables_they_read_nothing(self):
		with (
			patch.object(frappe.db, "table_exists", return_value=False),
			patch.object(frappe.db, "sql", side_effect=AssertionError("a patch read a table")) as sql,
		):
			for module in PATCHES:
				module.execute()
		self.assertFalse(sql.called)
