# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Watching: the regular comparison with a store, and alerts to PIM Managers.

No store is reached: the store is a stand-in, as in the import tests.
"""

import json
from datetime import timedelta
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_family, make_group, make_mapping, make_model, make_user
from frappe.utils import now_datetime

from cetech_commerce_bridge import monitoring
from cetech_commerce_bridge.tests.test_catalogue_import import ImportCase, StandInStore, product
from cetech_commerce_bridge.woocommerce import comparison
from cetech_commerce_bridge.woocommerce.catalogue_import import PRODUCT, RUN
from cetech_commerce_bridge.woocommerce.comparison import (
	CHANGED,
	COUNT,
	DIFFERENCE,
	NEW,
	NOTHING,
	compare_now,
	find_differences,
	mark,
	run_comparison,
	start_comparison,
)
from cetech_commerce_bridge.woocommerce.intake import confirm_matches, suggest


class RecordingStore(StandInStore):
	"""Also remembers the filters it was asked with."""

	def __init__(self, products, variations=None, total=None):
		super().__init__(products, variations)
		self.params = []
		self.total = total

	def get(self, path, params=None):
		self.params.append(dict(params or {}))
		answer = super().get(path, params)
		if self.total is not None and path == "products" and (params or {}).get("per_page") == 1:
			answer = type(answer)(data=answer.data, total=self.total, pages=answer.pages)
		return answer


class ComparisonCase(ImportCase):
	def first_reading(self, products):
		run, _result = self.run_with(StandInStore(products))
		frappe.db.set_value(RUN, run, "started_on", now_datetime() - timedelta(days=1))
		return run

	def changes_run(self):
		run = frappe.get_doc(
			{
				"doctype": RUN,
				"external_instance": self.store,
				"status": "Waiting",
				"scope": "Changes Only",
				"changes_since": now_datetime() - timedelta(days=1),
				"started_on": now_datetime(),
			}
		)
		run.flags.from_import = True
		run.insert(ignore_permissions=True)
		return run.name

	def differences(self, **filters):
		return frappe.get_all(
			DIFFERENCE,
			filters={"external_instance": self.store, **filters},
			fields=["kind", "state", "store_product", "detail"],
		)


class TestTheComparison(ComparisonCase):
	def test_a_changes_only_reading_asks_the_store_for_what_changed(self):
		self.first_reading([product(1, "A-1")])
		run = self.changes_run()
		store = RecordingStore([product(1, "A-1")])
		run_comparison(run, client=store, commit=False)
		asked = store.params[0]
		self.assertIn("modified_after", asked)
		self.assertEqual(asked["dates_are_gmt"], "true")
		self.assertEqual(frappe.db.get_value(RUN, run, ["status", "gone_records"]), ("Finished", 0))

	def test_a_changes_only_reading_does_not_take_unread_products_for_gone(self):
		self.first_reading([product(1, "A-1"), product(2, "A-2")])
		run_comparison(
			self.changes_run(), client=RecordingStore([product(1, "A-1", regular_price="11")]), commit=False
		)
		self.assertEqual(frappe.db.get_value(PRODUCT, f"{self.store}-2", "gone_from_store"), 0)

	def test_a_new_product_at_the_store_is_a_difference(self):
		self.first_reading([product(1, "A-1")])
		run_comparison(
			self.changes_run(),
			client=RecordingStore([product(1, "A-1"), product(3, "A-3")], total=2),
			commit=False,
		)
		new = self.differences(kind=NEW)
		self.assertEqual([d.store_product for d in new], [f"{self.store}-3"])
		self.assertEqual(new[0].state, "Open")

	def test_a_matched_product_changed_at_the_store_is_a_difference(self):
		group = make_group("watch_group", "Watch")
		family = make_family("watch_family", "Watch Things", [])
		model = make_model("watch_rake", "QUORVIN Garden Rake", family.name, no_manufacturer_model=1)
		self.first_reading([product(1, "A-1", name="QUORVIN Garden Rake")])
		suggest(self.store, commit=False)
		confirm_matches([f"{self.store}-1"])
		run_comparison(
			self.changes_run(),
			client=RecordingStore(
				[product(1, "A-1", name="QUORVIN Garden Rake", regular_price="99")], total=1
			),
			commit=False,
		)
		changed = self.differences(kind=CHANGED)
		self.assertEqual(len(changed), 1)
		self.assertIn(model.name, changed[0].detail)
		self.assertTrue(group)

	def test_an_unchanged_product_is_no_difference(self):
		self.first_reading([product(1, "A-1")])
		run_comparison(self.changes_run(), client=RecordingStore([product(1, "A-1")], total=1), commit=False)
		self.assertEqual(self.differences(), [])

	def test_the_product_count_differs_and_later_no_longer_does(self):
		self.first_reading([product(1, "A-1")])
		run_comparison(self.changes_run(), client=RecordingStore([], total=5), commit=False)
		self.assertEqual([(d.kind, d.state) for d in self.differences()], [(COUNT, "Open")])
		self.assertIn("5 products", self.differences()[0].detail)
		find_differences(self.store, self.changes_run(), RecordingStore([], total=1))
		self.assertEqual([(d.kind, d.state) for d in self.differences()], [(COUNT, "No Longer True")])

	def test_a_store_number_the_store_no_longer_has_is_a_difference(self):
		family = make_family("watch_family_2", "Watch Things Two", [])
		model = make_model("watch_saw", "QUORVIN Saw", family.name, no_manufacturer_model=1)
		make_mapping(self.store, "PIM Product Model", model.name, "777", entity_type="product")
		self.first_reading([product(1, "A-1")])
		find_differences(self.store, self.changes_run())
		nothing = self.differences(kind=NOTHING)
		self.assertEqual(len(nothing), 1)
		self.assertIn("777", nothing[0].detail)

	def test_a_difference_found_again_stays_one_line(self):
		self.first_reading([product(1, "A-1")])
		find_differences(self.store, self.changes_run(), RecordingStore([], total=5))
		find_differences(self.store, self.changes_run(), RecordingStore([], total=6))
		self.assertEqual(len(self.differences(kind=COUNT)), 1)
		self.assertIn("6 products", self.differences(kind=COUNT)[0].detail)

	def test_compare_needs_a_reading_to_compare_with(self):
		with self.assertRaises(frappe.ValidationError):
			compare_now(self.store)
		self.first_reading([product(1, "A-1")])
		with patch.object(comparison.frappe, "enqueue") as enqueue:
			run = start_comparison(self.store)
		self.assertEqual(frappe.db.get_value(RUN, run, "scope"), "Changes Only")
		self.assertTrue(frappe.db.get_value(RUN, run, "changes_since"))
		self.assertEqual(enqueue.call_args.kwargs["run"], run)

	def test_a_manager_marks_differences_and_an_editor_may_not(self):
		self.first_reading([product(1, "A-1")])
		find_differences(self.store, self.changes_run(), RecordingStore([], total=5))
		name = frappe.db.get_value(DIFFERENCE, {"external_instance": self.store}, "name")
		self.assertEqual(mark([name], "Resolved", note="Two products were deleted at the store."), 1)
		self.assertEqual(
			frappe.db.get_value(DIFFERENCE, name, ["state", "decided_by"]), ("Resolved", "Administrator")
		)
		editor = make_user("watch.editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			mark([name], "Seen")


class TestAlerts(ComparisonCase):
	def setUp(self):
		super().setUp()
		self.manager = make_user("watch.manager@example.com", "PIM Manager")
		frappe.db.set_single_value(
			monitoring.SETTINGS, {"alerts_on": 1, "last_counts": json.dumps(monitoring.current_counts())}
		)

	def notes(self):
		return frappe.get_all("Notification Log", filters={"for_user": self.manager.name}, pluck="subject")

	def test_a_count_that_goes_up_tells_the_pim_managers_once(self):
		self.first_reading([product(1, "A-1")])
		find_differences(self.store, self.changes_run(), RecordingStore([], total=5))
		risen = monitoring.check()
		self.assertIn("Open differences", risen)
		self.assertEqual(len(self.notes()), 1)
		self.assertIn("open differences", self.notes()[0])
		monitoring.check()
		self.assertEqual(len(self.notes()), 1)

	def test_a_count_that_stays_or_goes_down_tells_nobody(self):
		self.assertEqual(monitoring.check(), {})
		self.assertEqual(self.notes(), [])

	def test_alerts_start_switched_on_even_after_the_round_has_run(self):
		from cetech_commerce_bridge.install import ensure_alerts_default

		frappe.db.delete("Singles", {"doctype": monitoring.SETTINGS})
		monitoring.check()
		ensure_alerts_default()
		self.assertEqual(frappe.db.get_single_value(monitoring.SETTINGS, "alerts_on"), 1)
		frappe.db.set_single_value(monitoring.SETTINGS, "alerts_on", 0)
		ensure_alerts_default()
		self.assertEqual(frappe.db.get_single_value(monitoring.SETTINGS, "alerts_on"), 0)

	def test_switched_off_nobody_is_told_but_the_counts_are_kept(self):
		frappe.db.set_single_value(monitoring.SETTINGS, "alerts_on", 0)
		self.first_reading([product(1, "A-1")])
		find_differences(self.store, self.changes_run(), RecordingStore([], total=5))
		self.assertIn("Open differences", monitoring.check())
		self.assertEqual(self.notes(), [])
		counts = json.loads(frappe.db.get_single_value(monitoring.SETTINGS, "last_counts"))
		self.assertGreaterEqual(counts["Open differences"], 1)

	def test_only_pim_managers_are_told(self):
		editor = make_user("watch.editor2@example.com", "PIM Editor")
		self.assertIn(self.manager.email, monitoring.managers_to_tell())
		self.assertNotIn(editor.email, monitoring.managers_to_tell())
