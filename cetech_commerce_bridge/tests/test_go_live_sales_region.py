# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The go-live set-up's Sales Region step (question 19): the region, the market's box, the tag.

The tag is ERPNext's accounting dimension on Sales Region. On a real site ERPNext adds its box to its
record types in the background once the run is saved; in tests it adds them at once
(`frappe.in_test`), so a run that makes the tag here stands ERPNext's work aside where only the run's
own writes are watched. The tests' company, its tag and its region are made once and kept
(test_go_live_setup.prepare); a test that needs them gone removes them inside its transaction.
"""

from types import SimpleNamespace
from unittest import mock

import frappe
from frappe.model.document import Document

from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_go_live_setup import (
	MARKET,
	REGION,
	GoLiveCase,
	counts,
	market,
	script,
	test_names,
)
from cetech_commerce_bridge.tests.test_sales_region import forget_cached_boxes, without_the_tag

DIMENSION = "Accounting Dimension"
ERPNEXT_ADDS_THE_BOXES = (
	"erpnext.accounts.doctype.accounting_dimension.accounting_dimension.make_dimension_in_accounting_doctypes"
)
TAG = "the Sales Region tag (accounting dimension Sales Region)"


def the_tag():
	return frappe.db.get_value(
		DIMENSION, {"document_type": "Sales Region"}, ["name", "fieldname"], as_dict=True
	)


class RegionStepCase(GoLiveCase):
	def without_region_and_tag(self):
		"""As on a new site: neither the tests' region nor the tag."""
		without_the_tag(self)
		frappe.delete_doc("Sales Region", REGION, ignore_permissions=True, force=True)

	def box_missing_on(self, doctype):
		"""ERPNext's box taken from one record type, for this test only."""
		field = the_tag().fieldname
		self.addCleanup(forget_cached_boxes)
		frappe.db.delete("Custom Field", {"dt": doctype, "fieldname": field})
		frappe.clear_cache(doctype=doctype)


class TestOnANewSite(RegionStepCase):
	def test_a_dry_run_names_the_region_and_the_tag_and_writes_nothing(self):
		self.without_region_and_tag()
		before = counts(script().MAKES)
		run = self.set_up(False)
		self.assertTrue(run.ok, run.text())
		self.assertEqual(run.exit_code, 0)
		self.assertFalse(run.written)
		self.assertEqual(counts(script().MAKES), before)
		text = self.text(run)
		self.assertIn(f"sales region {REGION}: would be made", text)
		self.assertIn(f"    Sales Region: {REGION}", text)
		self.assertIn(
			"the Sales Region tag, an accounting dimension on Sales Region required on no entry: would be "
			"made. ERPNext then adds its Sales Region "
			"box to its record types by itself, in the background, once this run is saved",
			text,
		)
		# The heading, 8 groups, 8 lists, the account, the market; the region and the tag.
		self.assertEqual(run.counts["would"], 21, text)
		self.assertNotIn("Sales Region box on", text)

	def test_a_real_run_makes_the_region_the_market_with_it_and_the_tag_required_on_nothing(self):
		self.without_region_and_tag()
		written = []
		insert, save = Document.insert, Document.save

		def watched(method):
			def run(doc, *args, **kwargs):
				written.append(doc.doctype)
				return method(doc, *args, **kwargs)

			return run

		# ERPNext's own work that adds the boxes runs in the background on a real site, after the run.
		with (
			mock.patch(ERPNEXT_ADDS_THE_BOXES) as erpnext_adds,
			mock.patch.object(Document, "insert", watched(insert)),
			mock.patch.object(Document, "save", watched(save)),
		):
			run = self.set_up(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual((run.exit_code, run.counts["would"]), (0, 21), run.text())
		self.assertEqual(sorted(set(written)), sorted(script().MAKES), written)
		self.assertTrue(frappe.db.exists("Sales Region", REGION))
		self.assertEqual(frappe.db.get_value(MARKET, "_GL Ghana", "sales_region"), REGION)
		tag = frappe.get_doc(DIMENSION, {"document_type": "Sales Region"})
		self.assertEqual((tag.label, tag.fieldname, tag.disabled), ("Sales Region", "sales_region", 0))
		# Required on no entry, and no default: a till or a purchase is never tagged by itself.
		self.assertEqual(tag.dimension_defaults, [])
		erpnext_adds.assert_called_once()
		self.assertFalse(run.after)

	def test_without_a_region_named_the_market_is_left_empty_and_no_tag_made(self):
		# Review of 0.14.0, finding 4: no region, no change to ERPNext's record types.
		self.without_region_and_tag()
		with mock.patch(ERPNEXT_ADDS_THE_BOXES) as erpnext_adds:
			run = self.set_up(True, sales_region=None)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertIn(
			"sales region: note. None named; the market's Sales Region is left empty, so the store app tags "
			"no order",
			self.text(run),
		)
		self.assertIn(
			"the Sales Region tag: note. Not made: no Sales Region is named, so no order would be tagged",
			self.text(run),
		)
		self.assertIn("    Sales Region: (empty)", self.text(run))
		self.assertFalse(frappe.db.get_value(MARKET, "_GL Ghana", "sales_region"))
		self.assertFalse(the_tag())
		erpnext_adds.assert_not_called()

	def test_a_region_written_with_other_spaces_is_found_and_not_made_twice(self):
		run = self.set_up(False, sales_region="  _GL   ghana region ")
		self.assertIn(f"sales region {REGION}: note. It is on this site as {REGION!r}", self.text(run))
		self.assertEqual(run.counts["would"], 19, run.text())


class TestASecondRun(RegionStepCase):
	def test_a_second_run_changes_nothing(self):
		self.set_up(True)
		region_made = frappe.db.get_value("Sales Region", REGION, "modified")
		market_made = frappe.db.get_value(MARKET, "_GL Ghana", "modified")
		tag_made = frappe.db.get_value(DIMENSION, the_tag().name, "modified")
		again = self.set_up(True)
		self.assertEqual(
			(again.exit_code, again.counts["would"], again.counts["set"]), (0, 0, 0), again.text()
		)
		self.assertFalse(again.written or again.after)
		text = self.text(again)
		self.assertIn(f"sales region {REGION}: already there", text)
		self.assertIn(f"market _GL Ghana, Sales Region {REGION}: already there", text)
		self.assertIn(f"{TAG}: already there", text)
		self.assertRegex(text, r"the Sales Region box on ERPNext's \d+ record types: already there")
		self.assertEqual(frappe.db.get_value("Sales Region", REGION, "modified"), region_made)
		self.assertEqual(frappe.db.get_value(MARKET, "_GL Ghana", "modified"), market_made)
		self.assertEqual(frappe.db.get_value(DIMENSION, the_tag().name, "modified"), tag_made)


class TestWhatExists(RegionStepCase):
	def test_a_market_with_an_empty_box_is_given_the_region(self):
		market(
			order_warehouse=f"_GL Dispatch - {erp.ABBR}",
			sales_region=None,
		)
		dry = self.set_up(False)
		self.assertEqual(dry.counts["set"], 1, dry.text())
		self.assertIn(
			f"market _GL Ghana, Sales Region {REGION}: would be set. Its stores' draft Sales Orders then "
			"carry it, once the tag below is set up",
			self.text(dry),
		)
		self.assertFalse(frappe.db.get_value(MARKET, "_GL Ghana", "sales_region"))
		run = self.set_up(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertIn(f"market _GL Ghana, Sales Region {REGION}: set", self.text(run))
		self.assertEqual(frappe.db.get_value(MARKET, "_GL Ghana", "sales_region"), REGION)

	def test_a_market_with_another_region_is_left_and_listed(self):
		frappe.get_doc({"doctype": "Sales Region", "region_name": "_GL Togo"}).insert()
		market(order_warehouse=f"_GL Dispatch - {erp.ABBR}", sales_region="_GL Togo")
		run = self.set_up(True)
		self.assertEqual(run.exit_code, 2, run.text())
		self.assertIn(
			f"market _GL Ghana: differs. Its Sales Region is _GL Togo, not {REGION}; left as it is. If "
			"Frank says it should change, a System Manager changes it on the market's form",
			self.text(run),
		)
		self.assertEqual(frappe.db.get_value(MARKET, "_GL Ghana", "sales_region"), "_GL Togo")

	def test_a_switched_off_tag_is_a_difference_and_left_off(self):
		frappe.db.set_value(DIMENSION, the_tag().name, "disabled", 1)
		run = self.set_up(True)
		self.assertEqual(run.exit_code, 2, run.text())
		self.assertIn(f"{TAG}: differs. It is switched off in ERPNext", self.text(run))
		self.assertEqual(frappe.db.get_value(DIMENSION, the_tag().name, "disabled"), 1)

	def test_a_tag_required_on_entries_is_noted_and_left(self):
		tag = frappe.get_doc(DIMENSION, the_tag().name)
		tag.append("dimension_defaults", {"company": erp.COMPANY, "mandatory_for_pl": 1})
		with mock.patch(ERPNEXT_ADDS_THE_BOXES):
			tag.save(ignore_permissions=True)
		run = self.set_up(True)
		self.assertEqual(run.exit_code, 0, run.text())
		self.assertIn(
			f"{TAG}: note. It is required on entries of {erp.COMPANY}; left as it is. Whether "
			"it is required is Frank's choice: this script makes it required on none",
			self.text(run),
		)
		self.assertEqual(len(frappe.get_doc(DIMENSION, the_tag().name).dimension_defaults), 1)

	def test_a_dimension_of_that_name_for_another_record_type_is_refused(self):
		without_the_tag(self)
		with mock.patch(ERPNEXT_ADDS_THE_BOXES):
			frappe.get_doc(
				{"doctype": DIMENSION, "document_type": "Bridge Market", "label": "Sales Region"}
			).insert(ignore_permissions=True)
		before = counts(script().MAKES)
		run = self.set_up(True)
		self.assertEqual((run.exit_code, run.written), (1, False), run.text())
		self.assertIn(
			"the Sales Region tag: refused. ERPNext already has an accounting dimension named Sales Region, for Bridge "
			"Market, so it cannot make a second of that name",
			self.text(run),
		)
		self.assertEqual(counts(script().MAKES), before)

	def test_an_older_store_app_is_refused_before_anything_is_written(self):
		before = counts(script().MAKES)
		module = script()
		with mock.patch.object(
			module, "region_missing", return_value="The store app on this site has no Sales Region yet"
		):
			run = self.set_up(True)
			bare = self.set_up(False, sales_region=None)
		self.assertEqual((run.exit_code, run.counts["refused"], run.written), (1, 1, False), run.text())
		self.assertIn(
			f"sales region {REGION}: refused. The store app on this site has no Sales Region yet",
			self.text(run),
		)
		self.assertEqual(counts(script().MAKES), before)
		self.assertIn(
			"the Sales Region tag: refused. The store app on this site has no Sales Region yet",
			self.text(bare),
		)
		self.assertEqual(bare.counts["refused"], 1)


class TestTheTagsBoxes(RegionStepCase):
	def test_a_box_erpnext_did_not_add_is_added_after_the_rest_is_saved(self):
		self.box_missing_on("Sales Order")
		module = script()
		with mock.patch.object(module, "erpnext_still_adding", return_value=False):
			dry = self.set_up(False)
			self.assertEqual(dry.counts["would"], 19 + 1, dry.text())
			self.assertRegex(
				self.text(dry),
				r"the Sales Region box on 1 of ERPNext's \d+ record types \(Sales Order\): would be made\. "
				r"ERPNext did not add them in the background",
			)
			self.assertFalse(frappe.get_meta("Sales Order").has_field("sales_region"))
			order = []
			real = module.make_after_saving

			def watched(run, commit):
				order.append(("after", frappe.db.exists(MARKET, "_GL Ghana")))
				return real(run, commit)

			def table_change(doctype, meta=None):
				order.append(("table", doctype))

			# Adding a box brings the record type's table up to date, and Frappe saves after doing so
			# (`updatedb`, Frappe 16.52.0), whatever came before it: on a real site that is why the
			# box comes last. Here the column is still there, and the test's writes are not saved.
			with (
				mock.patch.object(module, "make_after_saving", watched),
				mock.patch.object(frappe.db, "updatedb", table_change),
			):
				run = self.set_up(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(run.exit_code, 0)
		# Last: the rest of the run (the market among it) was written before the box.
		self.assertEqual(order, [("after", "_GL Ghana"), ("table", "Sales Order")])
		self.assertRegex(
			self.text(run), r"the Sales Region box on 1 of ERPNext's \d+ record types \(Sales Order\): made"
		)
		self.assertTrue(frappe.get_meta("Sales Order").has_field("sales_region"))
		with mock.patch.object(module, "erpnext_still_adding", return_value=False):
			again = self.set_up(True)
		self.assertFalse(again.after or again.written, again.text())

	def test_missing_boxes_wait_while_erpnext_is_still_adding_them(self):
		self.box_missing_on("Delivery Note")
		module = script()
		for busy, words in (
			(True, "ERPNext is still adding them in the background. Run the dry run again in a few minutes"),
			(None, "The site's queue of background work could not be read"),
		):
			with mock.patch.object(module, "erpnext_still_adding", return_value=busy):
				run = self.set_up(True)
			self.assertFalse(run.after, run.text())
			self.assertTrue(run.ok, run.text())
			self.assertIn(words, self.text(run))
			self.assertIn("Missing on 1 (Delivery Note)", self.text(run))
			self.assertFalse(frappe.get_meta("Delivery Note").has_field("sales_region"))

	def test_a_record_type_two_apps_name_is_counted_once(self):
		"""Lending names Sales Invoice in the hook as ERPNext does (read in the suite's image, 6 Dec)."""
		real = frappe.get_hooks

		def hooks(hook=None, *args, **kwargs):
			found = real(hook, *args, **kwargs)
			return [*found, "Sales Invoice"] if hook == "accounting_dimension_doctypes" else found

		hooked = {d for d in real("accounting_dimension_doctypes") if frappe.db.exists("DocType", d)}
		with mock.patch.object(frappe, "get_hooks", hooks):
			run = self.set_up(False)
		self.assertIn(
			f"the Sales Region box on ERPNext's {len(hooked)} record types: already there", self.text(run)
		)

	def test_a_failure_after_saving_says_the_rest_was_saved(self):
		module = script()
		run = module.Run(True, echo=False)
		module.plan_setup(run, module.names_with(test_names()))

		def cannot():
			frappe.throw("A stand-in table that cannot be changed.")

		run.after_saving("a stand-in box", cannot)
		with mock.patch.object(frappe.db, "commit") as commit:
			module.finish(run, commit=True)
		self.assertEqual(commit.call_count, 1)  # The rest, saved before the box was tried.
		self.assertTrue(run.written)
		self.assertEqual(run.exit_code, 3)
		self.assertEqual(
			run.summary(),
			[
				"FAILED after saving, while making a stand-in box: A stand-in table that cannot be changed.",
				"Everything this run made or set before that was saved. A dry run shows what is on the "
				"site; put right what it names, then run the script again.",
			],
		)
		self.assertEqual(module.STAGE["now"], "saving")
		self.assertIn("  a stand-in box: not made: it failed (below)", self.text(run))


class TestERPNextsBackgroundWork(RegionStepCase):
	def queue(self, *jobs):
		return mock.patch.multiple(
			"frappe.utils.background_jobs",
			get_queue_list=mock.Mock(return_value=["long"]),
			get_queue=mock.Mock(return_value=SimpleNamespace(jobs=list(jobs))),
			get_running_jobs_in_queue=mock.Mock(return_value=[]),
		)

	def job(self, site, job_name):
		return SimpleNamespace(kwargs={"site": site, "job_name": job_name})

	def test_it_is_read_from_the_sites_own_queue(self):
		still_adding = script().erpnext_still_adding

		class Unreadable:
			@property
			def kwargs(self):
				raise ValueError("cannot be read")

		site = frappe.local.site
		with self.queue(Unreadable(), self.job("other.site", ERPNEXT_ADDS_THE_BOXES)):
			self.assertIs(still_adding(), False)
		with self.queue(self.job(site, "frappe.something.else"), self.job(site, ERPNEXT_ADDS_THE_BOXES)):
			self.assertIs(still_adding(), True)
		with mock.patch("frappe.utils.background_jobs.get_queue_list", side_effect=ConnectionError):
			self.assertIsNone(still_adding())
		self.assertEqual(script().ADDS_THE_BOXES, ERPNEXT_ADDS_THE_BOXES)

	def test_the_command_line_takes_the_regions_name(self):
		self.assertEqual(
			script().parse(["s", "--sales-region", "Nigeria"]),
			("s", None, False, {"sales_region": "Nigeria"}),
		)
