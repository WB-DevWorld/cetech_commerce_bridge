# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Each company's tax lines from ERPNext to a Medusa store, and VAT, NHIL and GETFund booked one by
one from its orders (Frank's "yes" of 18 Dec 2026; CETECH_Medusa docs/handover/GHANA-TAX.md).

No store is reached: the stand-in of ``test_medusa`` answers, with Medusa's two tax-line addresses
for the Bridge added as CETECH_Medusa PR 11 has them.
"""

from unittest.mock import patch

import frappe

from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa import tax_lines
from cetech_commerce_bridge.medusa.client import MedusaClient, MedusaWriter, StoreRefused
from cetech_commerce_bridge.sending import CHANGE, SENT
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import (
	CONNECTION,
	ORDER,
	REQUEST,
	SECOND,
	Answer,
	MedusaCase,
	OrderCase,
	StandInMedusa,
)

TEMPLATE = "Sales Taxes and Charges Template"
GHANA = (("Output VAT Payable", 15), ("Output NHIL Payable", 2.5), ("Output GETFund Payable", 2.5))
WORDS = ("first", "second")


class StandInWithTaxLines(StandInMedusa):
	"""The stand-in, with ``/admin/bridge/tax-lines`` as Medusa answers it."""

	def __init__(self):
		super().__init__()
		self.tax_lines = {}

	def request(self, method, url, params=None, json=None, auth=None, **kwargs):
		path = url.split("/admin/", 1)[1]
		if path != "bridge/tax-lines" or self.trouble:
			return super().request(method, url, params=params, json=json, auth=auth, **kwargs)
		self.calls.append((method, path, dict(params or {}), json, auth))
		if method == "GET":
			return Answer(200, {"tax_lines": list(self.tax_lines.values())})
		if json.get("company") not in WORDS:
			return Answer(400, {"type": "invalid_data", "message": "company is not one of the store's"})
		held = {**json, "set_by_bridge": True, "products": 3, "delivery_options": 1}
		changed = self.tax_lines.get(json["company"]) != held
		self.tax_lines[json["company"]] = held
		return Answer(200, {"changed": changed, "tax_lines": held})


def clear_templates():
	"""No sales template of the tests' companies but each test's own (other tests keep theirs)."""
	for name in frappe.get_all(TEMPLATE, filters={"company": ("in", (erp.COMPANY, SECOND))}, pluck="name"):
		frappe.delete_doc(TEMPLATE, name, force=True, ignore_permissions=True)


def template(company=erp.COMPANY, abbr=erp.ABBR, title="Inclusive - Medusa Test", included=1, disabled=0):
	"""A sales template of VAT 15, NHIL 2.5 and GETFund 2.5 on the net, as CETECH's set-up makes it."""
	rows = []
	for name, rate in GHANA:
		account = erp.account(name, "Tax") if company == erp.COMPANY else _account(name, company, abbr)
		rows.append(
			{
				"charge_type": "On Net Total",
				"account_head": account,
				"description": name,
				"rate": rate,
				"included_in_print_rate": included,
			}
		)
	return (
		frappe.get_doc(
			{"doctype": TEMPLATE, "title": title, "company": company, "disabled": disabled, "taxes": rows}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _account(name, company, abbr):
	full = f"{name} - {abbr}"
	if not frappe.db.exists("Account", full):
		parent = frappe.db.get_value(
			"Account",
			{"company": company, "is_group": 1, "root_type": "Liability"},
			"name",
			order_by="lft desc",
		)
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": name,
				"company": company,
				"parent_account": parent,
				"account_type": "Tax",
			}
		).insert(ignore_permissions=True)
	return full


class TaxLinesCase(MedusaCase):
	def setUp(self):
		super().setUp()
		clear_templates()
		# The stand-in of MedusaCase, with its locations, now answering the tax-line addresses too.
		plain = self.medusa
		self.medusa = StandInWithTaxLines()
		self.medusa.locations = plain.locations
		patcher = patch(REQUEST, side_effect=self.medusa.request)
		patcher.start()
		self.addCleanup(patcher.stop)

	def changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": tax_lines.TAX_LINES},
			fields=["name", "business_key", "payload", "status"],
			order_by="creation asc",
		)


class TestWhatIsSent(TaxLinesCase):
	def test_a_company_s_tax_inside_the_price_template_gives_its_three_lines(self):
		name = template()
		body, problem = tax_lines.body_for("first", erp.COMPANY)
		self.assertIsNone(problem)
		self.assertEqual(
			body,
			{
				"company": "first",
				"enabled": True,
				"included_in_price": True,
				"lines": [
					{"code": "VAT", "name": "VAT", "rate": 15},
					{"code": "NHIL", "name": "NHIL", "rate": 2.5},
					{"code": "GETFUND", "name": "GETFund", "rate": 2.5},
				],
				"source": {"erpnext_company": erp.COMPANY, "template": name},
			},
		)
		self.assertEqual(
			tax_lines.tax_accounts(erp.COMPANY),
			{
				"VAT": f"Output VAT Payable - {erp.ABBR}",
				"NHIL": f"Output NHIL Payable - {erp.ABBR}",
				"GETFUND": f"Output GETFund Payable - {erp.ABBR}",
			},
		)

	def test_a_template_with_tax_added_on_top_is_not_the_one(self):
		template(title="Exclusive - Medusa Test", included=0)
		body, problem = tax_lines.body_for("first", erp.COMPANY)
		self.assertIsNone(body)
		self.assertIn("no sales template with the tax inside the price", problem)
		self.assertEqual(tax_lines.tax_accounts(erp.COMPANY), {})

	def test_vat_switched_off_tells_the_store_the_company_charges_no_tax(self):
		name = template(disabled=1)
		body, problem = tax_lines.body_for("first", erp.COMPANY)
		self.assertIsNone(problem)
		self.assertEqual((body["enabled"], body["lines"]), (False, []))
		self.assertEqual(body["source"]["template"], name)
		# Its accounts still book an order the store took before it heard.
		self.assertEqual(len(tax_lines.tax_accounts(erp.COMPANY)), 3)

	def test_two_enabled_templates_send_nothing_and_say_why(self):
		template()
		template(title="Inclusive - Medusa Test Two")
		body, problem = tax_lines.body_for("first", erp.COMPANY)
		self.assertIsNone(body)
		self.assertIn("2 enabled sales templates", problem)

	def test_names_and_codes_come_from_the_tax_accounts(self):
		self.assertEqual(tax_lines.tax_name("Output GETFund Payable - X"), "GETFund")
		self.assertEqual(tax_lines.tax_code("GETFund"), "GETFUND")
		self.assertEqual(tax_lines.tax_code("Tourism levy 1%"), "TOURISM_LEVY_1")


class TestSending(TaxLinesCase):
	def test_each_company_s_lines_go_once_and_again_only_when_they_change(self):
		template()
		template(company=SECOND, abbr="BT2", title="Inclusive - Medusa Test")
		self.connect(send_tax_lines=1)
		counts = tax_lines.queue_tax_lines(self.store.name, commit=False)
		self.assertEqual((counts.companies, counts.listed, counts.set_aside), (2, 2, 0))
		self.assertEqual([row.business_key for row in self.changes()], ["tax:first", "tax:second"])
		for row in self.changes():
			process_change(row.name, commit=False)
		self.assertEqual({row.status for row in self.changes()}, {SENT})
		self.assertEqual([call[1] for call in self.medusa.writes()], ["bridge/tax-lines", "bridge/tax-lines"])
		self.assertEqual(
			self.medusa.tax_lines["first"]["lines"][0], {"code": "VAT", "name": "VAT", "rate": 15}
		)
		# Nothing changed: nothing new on the send list.
		again = tax_lines.queue_tax_lines(self.store.name, commit=False)
		self.assertEqual((again.listed, again.unchanged), (0, 2))
		self.assertIn("VAT 15%", frappe.db.get_value(CONNECTION, self.store.name, "last_tax_lines_note"))
		# The button sends them again (for delivery options new at Medusa).
		pressed = tax_lines.queue_tax_lines(self.store.name, commit=False, again=True)
		self.assertEqual(pressed.listed, 2)

	def test_a_company_with_no_template_is_set_aside_and_said(self):
		template()
		self.connect(send_tax_lines=1)
		counts = tax_lines.queue_tax_lines(self.store.name, commit=False)
		self.assertEqual((counts.listed, counts.set_aside), (1, 1))
		self.assertIn(SECOND, frappe.db.get_value(CONNECTION, self.store.name, "last_tax_lines_note"))

	def test_nothing_goes_while_sending_is_not_allowed(self):
		template()
		self.connect(send_tax_lines=1, access="Read Only", allowed=0)
		tax_lines.queue_tax_lines(self.store.name, commit=False)
		[row] = self.changes()
		process_change(row.name, commit=False)
		self.assertEqual(self.medusa.writes(), [])

	def test_the_button_needs_the_tick(self):
		self.connect()
		with self.assertRaises(frappe.ValidationError):
			tax_lines.send_tax_lines_now(self.store.name)

	def test_the_writer_refuses_lines_medusa_would_refuse(self):
		self.connect()
		writer = MedusaWriter(self.store.name)
		good = {
			"company": "first",
			"enabled": True,
			"included_in_price": True,
			"lines": [{"code": "VAT", "name": "VAT", "rate": 15}],
		}
		for wrong in (
			{**good, "included_in_price": False},
			{**good, "lines": []},
			{**good, "lines": [{"code": "vat", "name": "VAT", "rate": 15}]},
			{**good, "lines": [{"code": "VAT", "name": "VAT", "rate": 0}]},
			{**good, "lines": [{"code": "VAT", "name": "VAT", "rate": 15}] * 2},
			{**good, "region": "gh"},
			{**good, "company": "First Company"},
		):
			with self.assertRaises(ValueError):
				writer.set_tax_lines(wrong)
		self.assertEqual(self.medusa.writes(), [])
		held, changed = writer.set_tax_lines({**good, "enabled": False, "lines": []})
		self.assertEqual((held["enabled"], changed), (False, True))
		self.assertEqual(MedusaClient(self.store.name).tax_lines()[0]["company"], "first")
		with self.assertRaises(StoreRefused):
			writer.set_tax_lines({**good, "company": "nobody"})


class TestBookingEachTax(OrderCase):
	def setUp(self):
		super().setUp()
		clear_templates()
		template()

	def taxed(self, number, total, lines, shipping=()):
		"""An order of one drill whose price ``total`` holds these tax lines ({code: amount})."""
		record = self.order(number, paint=False)
		record["items"][0].update(
			quantity=1,
			total=total,
			tax_total=sum(lines.values()),
			tax_lines=[{"code": code, "rate": 0, "total": amount} for code, amount in lines.items()],
		)
		record["shipping_methods"] = list(shipping)
		return record

	def made(self, number):
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts(number)
		state = medusa_orders.make_sales_order(part.name)
		name = frappe.db.get_value(ORDER, part.name, "sales_order")
		return state, name and frappe.get_doc("Sales Order", name)

	def test_vat_nhil_and_getfund_each_reach_their_own_account_and_the_pesewa_goes_to_round_off(self):
		# The Medusa team's example: GHS 215.00 inside the price, unrounded as Medusa keeps it.
		net = 215 / 1.2
		self.taxed("order_GHANA", 215, {"VAT": net * 0.15, "NHIL": net * 0.025, "GETFUND": net * 0.025})
		state, sales_order = self.made("order_GHANA")
		self.assertEqual(state, medusa_orders.MADE)
		rows = {row.account_head: row.tax_amount for row in sales_order.taxes}
		self.assertEqual(rows[f"Output VAT Payable - {erp.ABBR}"], 26.88)
		self.assertEqual(rows[f"Output NHIL Payable - {erp.ABBR}"], 4.48)
		self.assertEqual(rows[f"Output GETFund Payable - {erp.ABBR}"], 4.48)
		round_off = frappe.db.get_value("Company", erp.COMPANY, "round_off_account")
		self.assertEqual(rows[round_off], -0.01)
		self.assertEqual(sales_order.net_total, 179.17)
		self.assertEqual(sales_order.grand_total, 215)

	def test_a_bulk_order_with_vat_in_its_price_keeps_the_total_the_customer_paid(self):
		# Thirty at 10.00 with 15% inside: 8.70 each comes to 261.00, the shop's net is 260.87.
		record = self.taxed("order_BULK", 300, {"VAT": 300 - 300 / 1.15})
		record["items"][0]["quantity"] = 30
		state, sales_order = self.made("order_BULK")
		self.assertEqual(state, medusa_orders.MADE)
		rows = {row.account_head: row.tax_amount for row in sales_order.taxes}
		self.assertEqual(rows[f"Output VAT Payable - {erp.ABBR}"], 39.13)
		self.assertEqual(rows[frappe.db.get_value("Company", erp.COMPANY, "round_off_account")], -0.13)
		self.assertEqual(sales_order.grand_total, 300)

	def test_each_tax_is_rounded_once_over_the_whole_order_half_up_delivery_included(self):
		# Two halves of a pesewa, on the line and on the delivery: once over the order, they make one.
		self.taxed(
			"order_HALVES",
			103.005,
			{"VAT": 15.005, "NHIL": 2.5, "GETFUND": 2.5},
			shipping=[
				{
					"id": "osm_2",
					"name": "Pick up",
					"shipping_option_id": "so_PICKUP",
					"total": 11.505,
					"tax_total": 1.505,
					"tax_lines": [{"code": "VAT", "rate": 15, "total": 1.505}],
				}
			],
		)
		record = self.medusa.orders[-1]
		self.assertEqual(medusa_orders.taxes_by_code(record), {"VAT": 16.51, "NHIL": 2.5, "GETFUND": 2.5})

	def test_a_code_the_template_does_not_have_goes_to_the_location_s_tax_account(self):
		self.taxed("order_LEVY", 110, {"VAT": 7.5, "LEVY": 2.5})
		state, sales_order = self.made("order_LEVY")
		self.assertEqual(state, medusa_orders.MADE)
		rows = {row.account_head: row.tax_amount for row in sales_order.taxes}
		self.assertEqual(rows[f"Output VAT Payable - {erp.ABBR}"], 7.5)
		self.assertEqual(rows[self.tax], 2.5)

	def test_an_order_read_without_tax_lines_keeps_its_one_tax_row(self):
		record = self.order("order_OLD", paint=False)
		self.assertIsNone(medusa_orders.taxes_by_code(record))
		state, sales_order = self.made("order_OLD")
		self.assertEqual(state, medusa_orders.MADE)
		self.assertEqual(
			sorted((row.account_head, row.tax_amount) for row in sales_order.taxes),
			sorted([(self.delivery, 25), (self.tax, 155)]),
		)
