# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Watching: the regular comparison with a store, and alerts to PIM Managers.

No store is reached: the store is a stand-in, as in the import tests.
"""

import json
import re
from datetime import timedelta
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_family, make_group, make_mapping, make_model, make_user
from frappe.utils import now_datetime

from cetech_commerce_bridge import monitoring
from cetech_commerce_bridge.tests.test_catalogue_import import ImportCase, StandInStore, product
from cetech_commerce_bridge.woocommerce import comparison
from cetech_commerce_bridge.woocommerce.catalogue_import import PRODUCT, RUN
from cetech_commerce_bridge.woocommerce.client import Answer
from cetech_commerce_bridge.woocommerce.comparison import (
	CHANGED,
	COUNT,
	DIFFERENCE,
	GONE,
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

	def __init__(self, products, variations=None, total=None, everything=None):
		super().__init__(products, variations)
		self.params = []
		self.total = total
		# What the whole store holds, for the sweep of product numbers; the changed ones otherwise.
		self.everything = everything

	def get(self, path, params=None):
		self.params.append(dict(params or {}))
		if self.everything is not None and "_fields" in (params or {}):
			return StandInStore(self.everything).get(path, params)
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
	def first_reading_with_choices(self):
		parent = product(20, "", kind="variable")
		choices = {
			20: [dict(product(21, "C-21"), type="variation"), dict(product(22, "C-22"), type="variation")]
		}
		run, _result = self.run_with(StandInStore([product(1, "A-1"), parent], choices))
		frappe.db.set_value(RUN, run, "started_on", now_datetime() - timedelta(days=1))
		return run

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
			self.changes_run(),
			client=RecordingStore(
				[product(1, "A-1", regular_price="11")], everything=[product(1, "A-1"), product(2, "A-2")]
			),
			commit=False,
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

	def test_a_product_deleted_at_the_store_is_marked_gone_and_listed(self):
		self.first_reading([product(1, "A-1"), product(2, "A-2"), product(3, "A-3")])
		store = RecordingStore([], everything=[product(1, "A-1"), product(3, "A-3")])
		found = find_differences(self.store, self.changes_run(), store)
		self.assertEqual(found[GONE], 1)
		self.assertEqual(frappe.db.get_value(PRODUCT, f"{self.store}-2", "gone_from_store"), 1)
		self.assertEqual(frappe.db.get_value(PRODUCT, f"{self.store}-1", "gone_from_store"), 0)
		gone = self.differences(kind=GONE)
		self.assertEqual([(d.state, d.store_product) for d in gone], [("Open", f"{self.store}-2")])
		self.assertIn("no longer has", gone[0].detail)
		sweep = [p for p in store.params if "_fields" in p]
		self.assertEqual(sweep[0]["_fields"], "id")
		# Found again the next day: still one line, nothing marked twice.
		find_differences(self.store, self.changes_run(), store)
		self.assertEqual(len(self.differences(kind=GONE)), 1)

	def test_its_choices_go_with_a_deleted_product(self):
		self.first_reading_with_choices()
		find_differences(self.store, self.changes_run(), RecordingStore([], everything=[product(1, "A-1")]))
		self.assertEqual(
			frappe.get_all(PRODUCT, filters={"parent_product": f"{self.store}-20"}, pluck="gone_from_store"),
			[1, 1],
		)

	def test_an_answer_that_is_not_complete_takes_nothing_for_gone(self):
		self.first_reading([product(1, "A-1"), product(2, "A-2")])

		class Short(RecordingStore):
			def get(self, path, params=None):
				answer = super().get(path, params)
				if "_fields" in (params or {}):
					return type(answer)(data=answer.data, total=2, pages=answer.pages)
				return answer

		found = find_differences(self.store, self.changes_run(), Short([], everything=[product(1, "A-1")]))
		self.assertEqual(found[GONE], 0)
		self.assertEqual(frappe.db.get_value(PRODUCT, f"{self.store}-2", "gone_from_store"), 0)
		# An empty answer, the same.
		found = find_differences(self.store, self.changes_run(), RecordingStore([], everything=[]))
		self.assertEqual(found[GONE], 0)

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


class ChoiceStore(RecordingStore):
	"""Also answers for one product's choices: their numbers and dates, or one choice whole."""

	def __init__(self, choices, products=None, everything=None):
		super().__init__(products or [], everything=everything)
		self.choices = choices

	def get(self, path, params=None):
		found = re.fullmatch(r"products/(\d+)/variations(?:/(\d+))?", path)
		if not found:
			return super().get(path, params)
		self.params.append(dict(params or {}, path=path))
		rows = self.choices.get(int(found.group(1)), [])
		if found.group(2):
			one = next((row for row in rows if row["id"] == int(found.group(2))), None)
			return Answer(data=one, total=None, pages=None)
		short = [{"id": row["id"], "date_modified_gmt": row["date_modified_gmt"]} for row in rows]
		return Answer(data=short, total=len(short), pages=1)


def choice(number, sku, **extra):
	return dict(product(number, sku), type="variation", **extra)


class TestChoices(ComparisonCase):
	def setUp(self):
		super().setUp()
		parent = product(20, "", kind="variable")
		self.first = {20: [choice(21, "C-21"), choice(22, "C-22")]}
		run, _result = self.run_with(StandInStore([product(1, "A-1"), parent], self.first))
		frappe.db.set_value(RUN, run, "started_on", now_datetime() - timedelta(days=1))

	def matched(self, name):
		frappe.db.set_value(PRODUCT, f"{self.store}-{name}", "intake_state", "Matched by a Person")

	def test_a_choice_changed_at_the_store_is_read_again_and_listed(self):
		self.matched(20)
		later = {
			20: [
				choice(21, "C-21", regular_price="12.00", date_modified_gmt="2026-11-19T10:00:00"),
				choice(22, "C-22"),
			]
		}
		store = ChoiceStore(later)
		found = find_differences(self.store, self.changes_run(), store)
		self.assertEqual(found[CHANGED], 1)
		self.assertEqual(frappe.db.get_value(PRODUCT, f"{self.store}-21", "regular_price"), "12.00")
		changed = self.differences(kind=CHANGED)
		self.assertEqual(changed[0].store_product, f"{self.store}-21")
		self.assertIn("choice", changed[0].detail)
		asked = [p for p in store.params if p.get("path") == "products/20/variations"]
		self.assertEqual(asked[0]["_fields"], "id,date_modified_gmt")
		# Only the changed choice is read whole.
		self.assertEqual(
			[p["path"] for p in store.params if p.get("path", "").count("/") == 3],
			["products/20/variations/21"],
		)

	def test_a_choice_deleted_at_the_store_is_marked_gone_and_listed(self):
		self.matched(22)
		found = find_differences(self.store, self.changes_run(), ChoiceStore({20: [choice(21, "C-21")]}))
		self.assertEqual(found[GONE], 1)
		self.assertEqual(frappe.db.get_value(PRODUCT, f"{self.store}-22", "gone_from_store"), 1)
		self.assertEqual(frappe.db.get_value(PRODUCT, f"{self.store}-21", "gone_from_store"), 0)
		self.assertIn("choice", self.differences(kind=GONE)[0].detail)

	def test_a_new_choice_at_the_store_is_kept_and_listed(self):
		self.matched(20)
		more = {20: [*self.first[20], choice(23, "C-23", date_modified_gmt="2026-11-19T10:00:00")]}
		found = find_differences(self.store, self.changes_run(), ChoiceStore(more))
		self.assertEqual(found[NEW], 1)
		self.assertTrue(frappe.db.exists(PRODUCT, f"{self.store}-23"))
		self.assertEqual(
			frappe.db.get_value(PRODUCT, f"{self.store}-23", "parent_product"), f"{self.store}-20"
		)

	def test_products_nobody_matched_are_not_asked_about(self):
		store = ChoiceStore({20: [choice(21, "C-21")]})
		self.assertEqual(find_differences(self.store, self.changes_run(), store)[GONE], 0)
		self.assertFalse([p for p in store.params if "variations" in p.get("path", "")])

	def test_an_empty_or_short_answer_takes_no_choice_for_gone(self):
		self.matched(20)
		self.assertEqual(find_differences(self.store, self.changes_run(), ChoiceStore({20: []}))[GONE], 0)

		class Short(ChoiceStore):
			def get(self, path, params=None):
				answer = super().get(path, params)
				if path == "products/20/variations":
					return Answer(data=answer.data, total=5, pages=1)
				return answer

		self.assertEqual(
			find_differences(self.store, self.changes_run(), Short({20: [choice(21, "C-21")]}))[GONE], 0
		)
		self.assertEqual(frappe.db.get_value(PRODUCT, f"{self.store}-22", "gone_from_store"), 0)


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

	def test_by_email_only_when_ticked_and_only_with_an_outgoing_account(self):
		self.first_reading([product(1, "A-1")])
		find_differences(self.store, self.changes_run(), RecordingStore([], total=5))
		with patch.object(monitoring, "send_email") as send:
			monitoring.check()
		send.assert_not_called()
		self.assertEqual(len(self.notes()), 1)

		frappe.db.set_single_value(monitoring.SETTINGS, {"email_alerts": 1, "last_counts": "{}"})
		with patch.object(monitoring, "send_email") as send:
			monitoring.check()
		send.assert_called_once()
		people, subject, lines, link = send.call_args.args
		self.assertIn(self.manager.email, people)
		self.assertIn("open differences", subject)
		self.assertIn("Open differences", lines)
		self.assertEqual(link, monitoring.OVERVIEW)

	def test_no_email_without_an_outgoing_account(self):
		from frappe.email.doctype.email_account.email_account import EmailAccount

		with (
			patch.object(EmailAccount, "find_outgoing", return_value=None),
			patch.object(monitoring.frappe, "sendmail") as sendmail,
		):
			self.assertFalse(monitoring.send_email([self.manager.email], "Subject", "<li>x</li>", "/desk"))
		sendmail.assert_not_called()

	def test_one_email_to_each_person_with_an_outgoing_account(self):
		from frappe.email.doctype.email_account.email_account import EmailAccount

		other = make_user("watch.manager.mail@example.com", "PIM Manager")
		with (
			patch.object(EmailAccount, "find_outgoing", return_value=object()),
			patch.object(monitoring.frappe, "sendmail") as sendmail,
		):
			self.assertTrue(
				monitoring.send_email(
					[self.manager.email, other.email], "Subject", "<li>x</li>", monitoring.OVERVIEW
				)
			)
		self.assertEqual(sendmail.call_count, 2)
		self.assertIn("store-app-overview", sendmail.call_args.kwargs["message"])

	def test_only_pim_managers_are_told(self):
		editor = make_user("watch.editor2@example.com", "PIM Editor")
		self.assertIn(self.manager.email, monitoring.managers_to_tell())
		self.assertNotIn(editor.email, monitoring.managers_to_tell())


class TestOrderAlerts(ComparisonCase):
	def setUp(self):
		super().setUp()
		self.manager = make_user("watch.order.manager@example.com", "PIM Manager")
		self.sales = make_user("watch.sales@example.com", "Sales Manager")
		frappe.db.set_single_value(
			monitoring.SETTINGS, {"alerts_on": 1, "last_counts": json.dumps(monitoring.current_counts())}
		)

	def notes(self, user):
		return frappe.get_all("Notification Log", filters={"for_user": user.name}, fields=["subject", "link"])

	def waiting_order(self, number, payment=0):
		frappe.get_doc(
			{
				"doctype": "Bridge Store Order",
				"name": f"{self.store}-o-{number}",
				"external_instance": self.store,
				"store_order_id": str(number),
				"intake_state": "Needs a Person",
				"payment_problem": payment,
			}
		).db_insert()

	def test_sales_managers_are_told_about_orders_only(self):
		self.waiting_order(7001, payment=1)
		self.first_reading([product(1, "A-1")])
		find_differences(self.store, self.changes_run(), RecordingStore([], total=5))
		risen = monitoring.check()
		self.assertIn("Store orders needing a person", risen)
		self.assertIn("Payments to check", risen)
		(sales,) = self.notes(self.sales)
		self.assertIn("payments to check", sales.subject)
		self.assertNotIn("open differences", sales.subject)
		self.assertEqual(sales.link, monitoring.ORDERS_LIST)
		(manager,) = self.notes(self.manager)
		self.assertIn("open differences", manager.subject)
		self.assertIn("store orders needing a person", manager.subject)
		self.assertEqual(manager.link, monitoring.OVERVIEW)

	def test_a_sales_manager_is_not_told_about_the_catalogue(self):
		self.first_reading([product(1, "A-1")])
		find_differences(self.store, self.changes_run(), RecordingStore([], total=5))
		monitoring.check()
		self.assertEqual(self.notes(self.sales), [])
