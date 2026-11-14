# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Several workers reaching for the same change at once, each on a connection of its own.

These tests commit, because a second connection cannot see or wait for work that is not
committed. Everything they create is deleted again at the end.
"""

import threading
import time
import traceback
from typing import ClassVar
from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_instance, make_system

from cetech_commerce_bridge.sending import ATTEMPT, CHANGE, OUTCOME_SENT, SENT
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.senders import SendResult
from cetech_commerce_bridge.sending.worker import process_change, process_due

SYSTEM_CODE = "sametime_shop"
STORE_CODE = "sametime_store"
SENDERS = "cetech_commerce_bridge.sending.senders.registered_senders"


class SlowSender:
	"""Takes a moment, so that the other workers arrive while it is busy."""

	received: ClassVar[list] = []
	lock = threading.Lock()

	def send(self, change):
		with type(self).lock:
			type(self).received.append(change["name"])
		time.sleep(0.3)
		return SendResult(OUTCOME_SENT, external_reference="1")


STAND_IN = f"{SlowSender.__module__}.SlowSender"


class TestSendListAtTheSameMoment(PIMTestCase):
	WORKERS = 6

	def setUp(self):
		super().setUp()
		SlowSender.received = []
		self._remove_everything()
		system = make_system(SYSTEM_CODE, "Same Time Shop")
		make_instance(STORE_CODE, "Same Time Store", system.name, outbound_mode="Live")
		frappe.db.commit()
		self.site = frappe.local.site
		self.sites_path = frappe.local.sites_path
		patcher = patch(SENDERS, return_value={SYSTEM_CODE: STAND_IN})
		patcher.start()
		self.addCleanup(patcher.stop)

	def tearDown(self):
		frappe.db.rollback()
		self._remove_everything()
		super().tearDown()

	def _remove_everything(self):
		names = frappe.get_all(CHANGE, filters={"external_instance": STORE_CODE}, pluck="name")
		if names:
			frappe.db.delete(ATTEMPT, {"outgoing_change": ("in", names)})
			frappe.db.delete(CHANGE, {"name": ("in", names)})
		frappe.db.delete("PIM External Instance", {"name": STORE_CODE})
		frappe.db.delete("PIM External System", {"name": SYSTEM_CODE})
		frappe.db.commit()

	def _list(self, key):
		name = enqueue_change(
			external_instance=STORE_CODE,
			operation="catalogue.product.save",
			business_key=key,
			payload={"title": key},
		)["name"]
		frappe.db.commit()
		return name

	def _as_another_worker(self, work, results, errors, started):
		frappe.init(self.site, sites_path=self.sites_path)
		frappe.connect()
		frappe.flags.in_test = True
		try:
			started()
			results.append(work())
		except Exception:
			frappe.db.rollback()
			errors.append(traceback.format_exc())
		finally:
			frappe.destroy()

	def _run(self, work):
		results, errors = [], []
		barrier = threading.Barrier(self.WORKERS)
		threads = [
			threading.Thread(
				target=self._as_another_worker,
				args=(work, results, errors, lambda: barrier.wait(timeout=30)),
			)
			for _worker in range(self.WORKERS)
		]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join(timeout=120)
		self.assertFalse([thread for thread in threads if thread.is_alive()], "a worker never finished")
		self.assertEqual(errors, [])
		frappe.db.rollback()
		return results

	def test_one_change_reached_for_by_many_is_sent_once(self):
		name = self._list("product:one")
		results = self._run(lambda: process_change(name, commit=True))
		self.assertEqual(sorted(results), ["sent"] + ["skipped"] * (self.WORKERS - 1))
		self.assertEqual(SlowSender.received, [name])
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), SENT)
		self.assertEqual(frappe.db.get_value(CHANGE, name, "attempts"), 1)
		self.assertEqual(frappe.db.count(ATTEMPT, {"outgoing_change": name}), 1)

	def test_many_rounds_at_once_send_each_change_once(self):
		names = [self._list(f"product:{number}") for number in range(8)]
		self._run(lambda: process_due(commit=True))
		self.assertEqual(sorted(SlowSender.received), sorted(names))
		for name in names:
			self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), SENT, name)
			self.assertEqual(frappe.db.count(ATTEMPT, {"outgoing_change": name}), 1, name)
