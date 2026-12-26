# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Each company's delivery days and times, sent to a Medusa store (medusa/delivery_settings.py; the
owner, 26 Dec 2026: for a shop connected to ERPNext, the ERPNext admins have the final say).

No store is reached: the stand-in of ``test_medusa`` answers, and keeps a company's document as the
Medusa team wrote that its server will (Delivery Engine issue 285, 26 Dec 2026): the newest
``as_of`` is kept, an older one is not, and a company it does not know is refused.

The store app may not write to that address until the owner allows it, and the list of addresses is
held by ``test_bridge_app``. So the tests here that send allow it for themselves, and one test holds
what happens without it.
"""

from datetime import UTC, datetime
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge.company_settings import LOCATION, STOREFRONT, for_shops
from cetech_commerce_bridge.medusa import client, delivery_settings
from cetech_commerce_bridge.medusa.client import MedusaWriter
from cetech_commerce_bridge.medusa.sender import _delivery_settings
from cetech_commerce_bridge.sending import CHANGE, OUTCOME_FAILED, OUTCOME_REFUSED, OUTCOME_SENT
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_company_settings import NEXT_DAY, SAME_DAY, settings
from cetech_commerce_bridge.tests.test_medusa import (
	CONNECTION,
	KEY,
	REQUEST,
	SECOND,
	SECOND_ABBR,
	Answer,
	MedusaCase,
	StandInMedusa,
)
from cetech_commerce_bridge.tests.test_sales_channel import APP, WEB, sales_channel

ADDRESS = "bridge/delivery-settings"
FIRST, OTHER = "sc_DAYSFIRST", "sc_DAYSOTHER"
MORNING = datetime(2026, 12, 28, 10, 0, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 28, 11, 0, 0, tzinfo=UTC)
NEXT_MORNING = datetime(2026, 12, 29, 0, 30, 0, tzinfo=UTC)


class StandInWithDays(StandInMedusa):
	"""The stand-in, with ``/admin/bridge/delivery-settings`` as Medusa's team described it."""

	def __init__(self):
		super().__init__()
		self.held = {}
		self.known = {"first", "second"}
		self.answers = None

	def request(self, method, url, params=None, json=None, auth=None, **kwargs):
		path = url.split("/admin/", 1)[1]
		if path != ADDRESS or self.trouble or auth != (KEY, ""):
			return super().request(method, url, params=params, json=json, auth=auth, **kwargs)
		self.calls.append((method, path, dict(params or {}), json, auth))
		if self.answers:
			return self.answers
		if json["company"] not in self.known:
			return Answer(400, {"type": "unknown_company", "message": "No company " + json["company"]})
		held = self.held.get(json["company"])
		if held and json["as_of"] < held["as_of"]:
			return Answer(200, {"kept": False, "as_of": held["as_of"]})
		self.held[json["company"]] = json
		return Answer(200, {"kept": True, "as_of": json["as_of"]})


class DaysCase(MedusaCase):
	def setUp(self):
		super().setUp()
		locations = self.medusa.locations
		self.medusa = StandInWithDays()
		self.medusa.locations = locations
		patcher = patch(REQUEST, side_effect=self.medusa.request)
		patcher.start()
		self.addCleanup(patcher.stop)
		# As it is once the owner has allowed the address.
		allowed = patch.object(client, "WRITE_PATHS", (*client.WRITE_PATHS, client.DELIVERY_SETTINGS_PATH))
		allowed.start()
		self.addCleanup(allowed.stop)
		self.web, self.app = sales_channel(WEB), sales_channel(APP)

	def connected(self, **more):
		"""A Medusa store with two shops, which sells for the first company from the front store."""
		return self.connect(
			order_company=erp.COMPANY,
			order_warehouse=self.front,
			sales_channel=self.web,
			medusa_channels=[
				{"medusa_sales_channel": FIRST, "sales_channel": self.web},
				{"medusa_sales_channel": OTHER, "sales_channel": self.app},
			],
			**{delivery_settings.SWITCH: 1, **more},
		)

	def queue(self, now=MORNING, **more):
		return delivery_settings.queue_documents(self.store.name, commit=False, now=now, **more)

	def changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": delivery_settings.OPERATION},
			fields=["name", "status", "business_key", "payload", "title"],
			order_by="creation asc, revision asc",
		)

	def note(self):
		return frappe.db.get_value(CONNECTION, self.store.name, "last_delivery_settings_note")

	def sent(self):
		return [(call[0], call[1], call[3]) for call in self.medusa.writes()]


class TestSendingToMedusa(DaysCase):
	def test_a_company_s_document_goes_once_to_medusa_s_own_address_under_its_short_word(self):
		self.connected()
		settings(STOREFRONT, self.app, values={NEXT_DAY: "16:00"})
		counts = self.queue()
		self.assertEqual((counts.companies, counts.listed, counts.set_aside), (1, 1, 0))
		[change] = self.changes()
		self.assertEqual(change.business_key, "delivery:first")
		self.assertEqual(
			process_change(change.name, commit=False),
			"sent",
			frappe.db.get_value(CHANGE, change.name, "last_error"),
		)
		held = self.medusa.held["first"]
		# The short word of the company's stock locations at Medusa, never its name in ERPNext.
		self.assertEqual(
			(held["version"], held["company"], held["as_of"]), (1, "first", "2026-12-28T10:00:00Z")
		)
		self.assertNotIn(erp.COMPANY, frappe.as_json(held))
		self.assertNotIn("shop", held)
		self.assertEqual(sorted(held["channels"]), ["*", FIRST, OTHER])
		self.assertEqual(held["channels"][FIRST]["next_day"]["order_by"], "17:00")
		self.assertEqual(held["channels"][OTHER]["next_day"]["order_by"], "16:00")
		self.assertEqual(self.sent(), [("POST", ADDRESS, held)])
		self.assertIn(f"{erp.COMPANY} (first at Medusa): the company's set, and 2 shops' own.", self.note())
		self.assertTrue(self.note().startswith("1 company; 1 put on the send list; 0 unchanged today"))

	def test_it_goes_again_when_something_changes_and_once_a_day_although_nothing_does(self):
		self.connected()
		self.assertEqual(self.queue(MORNING).listed, 1)
		# An hour later nothing differs: nothing is listed.
		counts = self.queue(LATER)
		self.assertEqual((counts.listed, counts.unchanged), (0, 1))
		# A cut-off time changes for one shop: its company's document goes again.
		settings(STOREFRONT, self.app, values={SAME_DAY: "14:00"})
		self.assertEqual(self.queue(LATER).listed, 1)
		self.assertEqual(self.queue(LATER).unchanged, 1)
		# After midnight it goes once more, so that Medusa can tell how old its copy is.
		self.assertEqual(self.queue(NEXT_MORNING).listed, 1)
		self.assertEqual(self.queue(NEXT_MORNING).unchanged, 1)
		moments = [frappe.parse_json(change.payload)["as_of"] for change in self.changes()]
		self.assertEqual(moments, ["2026-12-28T10:00:00Z", "2026-12-28T11:00:00Z", "2026-12-29T00:30:00Z"])
		# The button sends it again whatever the day.
		self.assertEqual(self.queue(NEXT_MORNING, again=True).listed, 1)

	def test_each_company_that_sells_in_the_store_has_its_own_request(self):
		theirs = f"Medusa Other - {SECOND_ABBR}"
		day = str(frappe.utils.add_days(frappe.utils.nowdate(), 8))
		settings(LOCATION, theirs, days={day: "Closed"}, company=SECOND)
		doc = frappe.get_doc(CONNECTION, self.connected())
		doc.several_sellers = 1
		doc.set(
			"medusa_sellers",
			[
				{"medusa_sales_channel": FIRST, "company": erp.COMPANY, "warehouse": self.front},
				{"medusa_sales_channel": FIRST, "company": SECOND, "warehouse": theirs},
			],
		)
		# The lines alone are what is read here; what else the switch asks for is tested with it.
		doc.flags.ignore_validate = True
		doc.flags.ignore_mandatory = True
		doc.save(ignore_permissions=True)
		counts = self.queue()
		self.assertEqual((counts.companies, counts.listed), (2, 2))
		self.assertTrue(self.note().startswith("2 companies; 2 put on the send list"))
		for change in self.changes():
			self.assertEqual(process_change(change.name, commit=False), "sent")
		self.assertEqual(sorted(self.medusa.held), ["first", "second"])
		self.assertEqual(sorted(call[3]["company"] for call in self.medusa.writes()), ["first", "second"])
		# The second company's own warehouse is closed that day; the first company's is not.
		closed = [{"date": day, "name": f"Closed on {day}"}]
		self.assertEqual(self.medusa.held["second"]["channels"][FIRST]["closed"], closed)
		self.assertEqual(self.medusa.held["first"]["channels"][FIRST]["closed"], [])

	def test_a_store_without_lines_is_sent_the_company_s_one_set(self):
		self.connect(
			order_company=erp.COMPANY,
			order_warehouse=self.front,
			sales_channel=self.web,
			**{delivery_settings.SWITCH: 1},
		)
		self.assertEqual(self.queue().listed, 1)
		[change] = self.changes()
		self.assertEqual(list(frappe.parse_json(change.payload)["channels"]), ["*"])
		self.assertIn("one set for every shop", change.title)

	def test_a_company_with_no_short_word_at_medusa_is_set_aside_and_said(self):
		self.connected()
		# Nobody wrote the company's word on its stock location at Medusa.
		del self.medusa.locations[0]["metadata"]["company"]
		counts = self.queue()
		self.assertEqual((counts.companies, counts.listed, counts.set_aside), (1, 0, 1))
		self.assertEqual(self.changes(), [])
		self.assertIn(f"{erp.COMPANY} sells in this store, and no usable stock location", self.note())

	def test_a_word_of_two_companies_or_two_words_of_one_names_nobody(self):
		self.connected()
		# One word on locations of two companies.
		self.medusa.locations[1]["metadata"]["company"] = "first"
		self.assertEqual(self.queue().set_aside, 1)
		self.assertIn("The short word first is on Medusa stock locations of more than one", self.note())
		# Two words for one company.
		self.medusa.locations[1]["metadata"].update({"company": "also", "erpnext_company": erp.COMPANY})
		self.medusa.locations[1]["metadata"]["erpnext_warehouse"] = self.front
		self.medusa.locations[1]["metadata"]["erpnext_cost_center"] = f"Main - {erp.ABBR}"
		self.assertEqual(self.queue().set_aside, 1)
		self.assertIn(f"{erp.COMPANY} has more than one short word", self.note())
		# A word Medusa would not take.
		self.medusa.locations[1]["metadata"]["company"] = "second"
		self.medusa.locations[1]["metadata"]["erpnext_company"] = SECOND
		self.medusa.locations[0]["metadata"]["company"] = "First Company"
		self.assertEqual(self.queue().set_aside, 1)
		self.assertIn("is not one Medusa takes", self.note())
		self.assertEqual(self.changes(), [])

	def test_a_store_with_no_company_for_orders_has_nothing_to_send(self):
		self.connect(**{delivery_settings.SWITCH: 1})
		counts = self.queue()
		self.assertEqual((counts.companies, counts.listed), (0, 0))
		self.assertIn("no Company for Orders yet", self.note())
		# Nothing was asked of the store for it.
		self.assertEqual(self.medusa.calls, [])

	def test_with_the_box_off_no_store_is_read_and_nothing_is_listed(self):
		self.connected(**{delivery_settings.SWITCH: 0})
		self.medusa.calls.clear()
		delivery_settings.queue_due_stores()
		self.assertEqual((self.medusa.calls, self.changes()), ([], []))

	def test_nothing_goes_while_sending_is_not_allowed(self):
		self.connected(access="Read Only", allowed=0)
		self.queue()
		[change] = self.changes()
		process_change(change.name, commit=False)
		self.assertEqual(self.medusa.writes(), [])

	def test_a_store_that_cannot_be_reached_is_said_and_nothing_is_listed(self):
		self.connected()
		self.medusa.trouble = 503
		self.assertEqual(self.queue().listed, 0)
		self.assertIn("refused the reading", self.note())
		self.assertNotIn(KEY, self.note())


class TestWhatMedusaAnswers(DaysCase):
	def body(self, now=MORNING):
		self.connected()
		self.queue(now)
		return frappe.parse_json(self.changes()[-1].payload)

	def result(self, body):
		return _delivery_settings(MedusaWriter(self.store.name), body)

	def test_kept_says_which_moment_medusa_now_holds(self):
		found = self.result(self.body())
		self.assertEqual((found.outcome, found.external_reference), (OUTCOME_SENT, "delivery:first"))
		self.assertIn(
			"Medusa holds the delivery days and times of first as of 2026-12-28T10:00:00Z", found.message
		)

	def test_an_older_document_that_arrives_late_changes_nothing_and_is_not_a_fault(self):
		body = self.body()
		self.medusa.held["first"] = {**body, "as_of": "2026-12-28T12:00:00Z"}
		found = self.result(body)
		self.assertEqual(found.outcome, OUTCOME_SENT)
		self.assertIn(
			"already holds newer delivery days and times of first (of 2026-12-28T12:00:00Z) than these of 2026-12-28T10:00:00Z",
			found.message,
		)
		self.assertEqual(self.medusa.held["first"]["as_of"], "2026-12-28T12:00:00Z")

	def test_a_company_medusa_does_not_know_stops_for_a_person(self):
		self.medusa.known = {"second"}
		body = self.body()
		[change] = self.changes()
		self.assertEqual(process_change(change.name, commit=False), "refused")
		self.assertEqual(self.changes()[0].status, "Needs Attention")
		found = self.result(body)
		self.assertEqual((found.outcome, found.error_code), (OUTCOME_REFUSED, "http_400"))
		# Medusa's short reason is said, and that the store keeps what it had.
		self.assertIn("HTTP 400: unknown_company", found.message)
		self.assertIn("It keeps the days and times it had", found.message)

	def test_a_key_that_may_not_use_the_address_yet_is_said_with_the_address(self):
		body = self.body()
		self.medusa.answers = Answer(403, {"type": "not_allowed", "message": "no"})
		found = self.result(body)
		self.assertEqual((found.outcome, found.error_code), (OUTCOME_REFUSED, "http_403"))
		self.assertIn("check that the key may use /admin/bridge/delivery-settings", found.message)

	def test_a_server_without_the_address_is_said_with_what_to_untick(self):
		body = self.body()
		self.medusa.answers = Answer(404, {"type": "not_found"})
		found = self.result(body)
		self.assertEqual((found.outcome, found.error_code), (OUTCOME_REFUSED, "http_404"))
		self.assertIn("does not have /admin/bridge/delivery-settings yet", found.message)
		self.assertIn("untick Send the Company's Delivery Days and Times to This Store", found.message)

	def test_a_busy_store_is_tried_again_by_itself(self):
		body = self.body()
		self.medusa.answers = Answer(503, {"type": "busy"})
		found = self.result(body)
		self.assertEqual((found.outcome, found.retry_after_seconds), (OUTCOME_FAILED, 120))


class TestOnlyTheAgreedForm(DaysCase):
	def test_the_writer_refuses_whatever_the_contract_does_not_name(self):
		self.connected()
		self.queue()
		good = frappe.parse_json(self.changes()[0].payload)
		writer = MedusaWriter(self.store.name)
		whole = good["channels"]["*"]

		def with_set(**changed):
			return {**good, "channels": {**good["channels"], "*": {**whole, **changed}}}

		without_open = {key: value for key, value in whole.items() if key != "open"}
		for wrong in (
			{**good, "company": erp.COMPANY},
			{**good, "shop": "medusa_test_store"},
			{**good, "source": {"erpnext_company": erp.COMPANY}},
			{**good, "version": 2},
			{**good, "as_of": "2026-12-28 10:00:00"},
			{**good, "channels": {FIRST: whole}},
			{**good, "channels": {"*": whole, "Web store": whole}},
			{**good, "channels": {"*": without_open}},
			with_set(warehouse="Stores"),
			with_set(closed_weekdays=["Sunday"]),
			with_set(closed=["2027-01-01"]),
			with_set(closed=[{"date": "1 January", "name": "New Year"}]),
			with_set(same_day={**whole["same_day"], "order_by": "3 pm"}),
			with_set(next_day={**whole["next_day"], "counted_from": "order"}),
			with_set(countries={"Togo": without_open}),
			with_set(countries={"TG": {**whole, "countries": {}}}),
		):
			with self.assertRaises(ValueError, msg=wrong):
				writer.set_delivery_settings(wrong)
		self.assertEqual(self.medusa.writes(), [])
		# A country's own set, where it differs, is part of the form.
		answer = writer.set_delivery_settings(with_set(countries={"TG": whole}))
		self.assertIs(answer["kept"], True)


class TestTheBoxOnTheConnection(DaysCase):
	def test_the_box_is_ticked_only_once_the_store_app_may_write_to_the_address(self):
		without = tuple(shape for shape in client.WRITE_PATHS if shape is not client.DELIVERY_SETTINGS_PATH)
		name = self.connect(order_company=erp.COMPANY, order_warehouse=self.front)
		with patch.object(client, "WRITE_PATHS", without):
			self.assertFalse(client.may_send_delivery_settings())
			doc = frappe.get_doc(CONNECTION, name)
			doc.set(delivery_settings.SWITCH, 1)
			with self.assertRaises(frappe.ValidationError) as refused:
				doc.save(ignore_permissions=True)
			self.assertIn("waits for the owner's word", str(refused.exception))
			self.assertIn("Untick Send the Company's Delivery Days and Times", str(refused.exception))
			# And were the box ticked some other way, nothing would be listed and nothing could leave.
			frappe.db.set_value(CONNECTION, name, delivery_settings.SWITCH, 1)
			self.assertEqual(self.queue().listed, 0)
			self.assertIn("waits for the owner's word", self.note())
			with self.assertRaises(ValueError):
				MedusaWriter(name)._call("POST", ADDRESS, body={})
			self.assertEqual(self.medusa.calls, [])
			frappe.db.set_value(CONNECTION, name, delivery_settings.SWITCH, 0)
		self.assertTrue(client.may_send_delivery_settings())
		doc = frappe.get_doc(CONNECTION, name)
		doc.set(delivery_settings.SWITCH, 1)
		doc.save(ignore_permissions=True)
		self.assertEqual(self.queue().listed, 1)

	def test_a_medusa_store_is_sent_them_and_never_reads_them_at_the_door(self):
		for_shops.ensure_role()
		doc = frappe.get_doc(CONNECTION, self.connected())
		doc.set(for_shops.SWITCH, 1)
		with self.assertRaises(frappe.ValidationError) as refused:
			doc.save(ignore_permissions=True)
		self.assertIn(
			"it is sent them, under Send the Company's Delivery Days and Times", str(refused.exception)
		)

	def test_the_storefront_s_page_says_that_the_store_is_sent_them(self):
		name = self.connected(**{delivery_settings.SWITCH: 0})
		self.assertEqual(
			for_shops.shops_of(self.app), [{"store": self.store.name, "kind": "medusa", "reads": False}]
		)
		frappe.db.set_value(CONNECTION, name, delivery_settings.SWITCH, 1)
		self.assertEqual(
			for_shops.shops_of(self.web), [{"store": self.store.name, "kind": "medusa", "reads": True}]
		)

	def test_the_button_needs_the_tick_and_a_manager(self):
		name = self.connected(**{delivery_settings.SWITCH: 0})
		with self.assertRaises(frappe.ValidationError):
			delivery_settings.send_now(self.store.name)
		frappe.db.set_value(CONNECTION, name, delivery_settings.SWITCH, 1)
		sales = make_user("days.sender.sales@example.test", "Sales Manager")
		frappe.set_user(sales.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				delivery_settings.send_now(self.store.name)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(self.changes(), [])


class TestToldSoonAfterAChange(DaysCase):
	def queued(self, work):
		with patch("cetech_commerce_bridge.medusa.delivery_settings.frappe.enqueue") as enqueue:
			work()
		return [call.kwargs.get("job_id") for call in enqueue.call_args_list]

	def test_saving_company_settings_or_a_holiday_list_works_the_documents_out_again_soon(self):
		self.connected()
		job = "bridge-medusa-delivery-settings"
		record = settings(values={SAME_DAY: "14:00"})
		self.assertIn(job, self.queued(record.save))
		self.assertIn(job, self.queued(record.delete))
		listed = frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": "_Bridge Days Sent",
				"from_date": "2027-01-01",
				"to_date": "2027-12-31",
			}
		)
		self.assertIn(job, self.queued(lambda: listed.insert(ignore_permissions=True)))

	def test_a_queue_that_cannot_be_reached_never_stops_the_save(self):
		self.connected()
		with patch(
			"cetech_commerce_bridge.medusa.delivery_settings.frappe.enqueue", side_effect=ConnectionError()
		):
			record = settings(values={SAME_DAY: "14:00"})
		self.assertTrue(frappe.db.exists(record.doctype, record.name))

	def test_with_no_store_that_asks_nothing_is_queued(self):
		self.connected(**{delivery_settings.SWITCH: 0})
		record = settings(values={SAME_DAY: "14:00"})
		self.assertEqual(self.queued(record.save), [])
