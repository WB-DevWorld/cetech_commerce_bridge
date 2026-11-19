# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A PIM Manager stops an import while it is reading, from a connection of their own.

This test commits, because the stop has to come from another connection while the import is
part way through, as it does on a real site. Everything it creates is deleted at the end.
"""

import threading
import traceback
from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_instance, make_system

from cetech_commerce_bridge.tests.test_catalogue_import import StandInStore, product
from cetech_commerce_bridge.woocommerce import catalogue_import
from cetech_commerce_bridge.woocommerce.catalogue_import import PRODUCT, RUN, run_import, stop_import

SYSTEM_CODE = "stopping_shop"
STORE_CODE = "stopping_store"


class TestStoppingAnImportFromOutside(PIMTestCase):
	def setUp(self):
		super().setUp()
		self._remove_everything()
		system = make_system(SYSTEM_CODE, "Stopping Shop")
		make_instance(STORE_CODE, "Stopping Store", system.name, base_url="https://shop.example.com")
		run = frappe.get_doc({"doctype": RUN, "external_instance": STORE_CODE, "status": "Waiting"})
		run.flags.from_import = True
		run.insert(ignore_permissions=True)
		self.run_name = run.name
		frappe.db.commit()
		self.site = frappe.local.site
		self.sites_path = frappe.local.sites_path
		patcher = patch.object(catalogue_import, "PAUSE", 0)
		patcher.start()
		self.addCleanup(patcher.stop)

	def tearDown(self):
		frappe.db.rollback()
		self._remove_everything()
		super().tearDown()

	def _remove_everything(self):
		frappe.db.delete(PRODUCT, {"external_instance": STORE_CODE})
		frappe.db.delete(RUN, {"external_instance": STORE_CODE})
		frappe.db.delete("PIM External Instance", {"name": STORE_CODE})
		frappe.db.delete("PIM External System", {"name": SYSTEM_CODE})
		frappe.db.commit()

	def _stop_from_another_connection(self, errors):
		frappe.init(self.site, sites_path=self.sites_path)
		frappe.connect()
		frappe.flags.in_test = True
		try:
			frappe.set_user("Administrator")
			stop_import(self.run_name)
			frappe.db.commit()
		except Exception:
			errors.append(traceback.format_exc())
		finally:
			frappe.destroy()

	def test_a_stop_asked_for_mid_page_ends_the_run_as_stopped(self):
		errors = []
		test = self

		class StopsWhileReading(StandInStore):
			def get(self, path, params=None):
				if (params or {}).get("page") == 2:
					# The second page is being read when a PIM Manager presses Stop.
					thread = threading.Thread(target=test._stop_from_another_connection, args=(errors,))
					thread.start()
					thread.join(timeout=60)
				return super().get(path, params)

		store = StopsWhileReading([product(n, f"S-{n}") for n in range(1, 101)])
		result = run_import(self.run_name, client=store, commit=True)
		self.assertEqual(errors, [])
		self.assertEqual(result, "Stopped")
		run = frappe.db.get_value(RUN, self.run_name, ["status", "products_read", "error"], as_dict=True)
		self.assertEqual(run.status, "Stopped")
		self.assertEqual(run.products_read, 50)
		self.assertIsNone(run.error)
