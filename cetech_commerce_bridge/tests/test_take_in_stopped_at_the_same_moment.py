# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A PIM Manager stops a Take in as imported while a product is being written, from a connection of their own.

The run writes its record with every product (review of 4 Dec 2026, finding 3), so a Stop meets
a record that is being written. This test commits, because the stop has to come from another
connection while the run is part way through, as it does on a real site. Everything it creates
is deleted at the end.
"""

import threading
import time
import traceback
from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_instance, make_system

from cetech_commerce_bridge.tests.test_catalogue_import import StandInStore, product
from cetech_commerce_bridge.woocommerce import catalogue_import, take_in_imported
from cetech_commerce_bridge.woocommerce.catalogue_import import PRODUCT, run_import
from cetech_commerce_bridge.woocommerce.take_in_imported import RUN, run_take_in, stop_take_in

SYSTEM_CODE = "takein_stopping_shop"
STORE_CODE = "takein_stopping_store"


class TestStoppingATakeInFromOutside(PIMTestCase):
	def setUp(self):
		super().setUp()
		self._remove_everything()
		system = make_system(SYSTEM_CODE, "Take-in Stopping Shop")
		make_instance(STORE_CODE, "Take-in Stopping Store", system.name, base_url="https://shop.example.com")
		with patch.object(catalogue_import, "PAUSE", 0):
			reading = frappe.get_doc(
				{"doctype": catalogue_import.RUN, "external_instance": STORE_CODE, "status": "Waiting"}
			)
			reading.flags.from_import = True
			reading.insert(ignore_permissions=True)
			run_import(
				reading.name,
				client=StandInStore([product(n, f"TS-{n}") for n in range(1, 11)]),
				commit=False,
			)
		run = frappe.get_doc(
			{"doctype": RUN, "external_instance": STORE_CODE, "status": "Waiting", "with_pictures": 0}
		)
		run.flags.from_take_in = True
		run.insert(ignore_permissions=True)
		self.run_name = run.name
		frappe.db.commit()
		self.site = frappe.local.site
		self.sites_path = frappe.local.sites_path

	def tearDown(self):
		frappe.db.rollback()
		self._remove_everything()
		super().tearDown()

	def _remove_everything(self):
		frappe.db.delete(PRODUCT, {"external_instance": STORE_CODE})
		frappe.db.delete(catalogue_import.RUN, {"external_instance": STORE_CODE})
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
			stop_take_in(self.run_name)
			frappe.db.commit()
		except Exception:
			errors.append(traceback.format_exc())
		finally:
			frappe.destroy()

	def test_a_stop_pressed_while_a_product_is_written_waits_for_it_and_stops_the_run(self):
		errors = []
		threads = []

		def one_product(row, context):
			# The first product is being written when a PIM Manager presses Stop.
			if not threads:
				thread = threading.Thread(target=self._stop_from_another_connection, args=(errors,))
				threads.append(thread)
				thread.start()
				time.sleep(2)  # long enough for the Stop to reach the run's record
			context.counts["looked_at"] += 1

		with (
			patch.object(take_in_imported, "_one_product", one_product),
			patch.object(take_in_imported, "_job_is_there", return_value=True),
		):
			result = run_take_in(self.run_name, commit=True, batch_size=1)
		for thread in threads:
			thread.join(timeout=60)
		self.assertEqual(errors, [])
		self.assertEqual(result, "Stopped")
		run = frappe.db.get_value(
			RUN, self.run_name, ["status", "stop_requested", "looked_at", "error"], as_dict=True
		)
		self.assertEqual((run.status, run.stop_requested, run.error), ("Stopped", 0, None))
		self.assertLess(run.looked_at, 10)
