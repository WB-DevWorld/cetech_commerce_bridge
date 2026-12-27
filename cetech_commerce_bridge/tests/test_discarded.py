# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A discarded draft lets go of the goods on its lines (discarded.py)."""

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_item

from cetech_commerce_bridge.patches.v0_38 import lines_of_discarded_drafts
from cetech_commerce_bridge.tests import erp

REQUEST = "Material Request"


class TestDiscarded(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		erp.test_company()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		self.item = make_item("DISCARD-HAMMER").name

	def draft(self):
		return frappe.get_doc(
			{
				"doctype": REQUEST,
				"material_request_type": "Purchase",
				"company": erp.COMPANY,
				"schedule_date": frappe.utils.nowdate(),
				"items": [
					{
						"item_code": self.item,
						"qty": 2,
						"schedule_date": frappe.utils.nowdate(),
						"warehouse": erp.warehouse("Discard Shelf"),
					}
				],
			}
		).insert()

	def lines(self, doc):
		return frappe.get_all(REQUEST + " Item", filters={"parent": doc.name}, pluck="docstatus")

	def test_its_lines_are_cancelled_with_it_and_another_draft_keeps_its_own(self):
		gone, kept = self.draft(), self.draft()
		gone.discard()
		self.assertEqual((self.lines(gone), self.lines(kept)), ([2], [0]))

	def test_the_patch_does_the_same_for_drafts_that_were_discarded_before(self):
		gone, kept = self.draft(), self.draft()
		gone.discard()
		frappe.db.set_value(REQUEST + " Item", {"parent": gone.name}, "docstatus", 0)
		lines_of_discarded_drafts.execute()
		self.assertEqual((self.lines(gone), self.lines(kept)), ([2], [0]))
