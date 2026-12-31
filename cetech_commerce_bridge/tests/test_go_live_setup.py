# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The go-live set-up script for the Ghana market (`dev/go_live/ghana_setup.py`).

It is run on the new site from the server, not by the app, so the app does not ship it: the tests
load it from the repository. They run it on the tests' own company with names of their own (the
real names are checked as they are written, not made), and a store's B2BKing groups are read from
a stand-in, as in the wholesale tests. Nothing reaches a store.
"""

import contextlib
import importlib.util
import io
import re
from pathlib import Path
from unittest import mock

import frappe
from cetech_pim.tests.base import PIMTestCase
from frappe.model.document import Document

from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests import test_sender as base
from cetech_commerce_bridge.tests.test_markets import second_currency, tax_template
from cetech_commerce_bridge.tests.test_sales_region import region, sales_region_tag
from cetech_commerce_bridge.tests.test_wholesale import Shop
from cetech_commerce_bridge.woocommerce.b2bking import read_groups

CONNECTION = "Bridge Store Connection"
MARKET = "Bridge Market"
SCRIPT = Path(frappe.get_app_path("cetech_commerce_bridge")).parent / "dev" / "go_live" / "ghana_setup.py"
GROUPS = tuple(
	(f"_GL {group}", f"_GL {price_list}")
	for group, price_list in (
		("B2B Users", "B2B Users"),
		("Distributor", "Distributor"),
		("Wholesaler", "Wholesaler"),
		("Reseller", "Reseller"),
		("Retailer", "Retailer"),
		("Contractor", "Contractor"),
		("Corporate", "Corporate"),
		("VIP", "VIP"),
	)
)
INCLUSIVE = "_GL Ghana Inclusive"
EXCLUSIVE = "_GL Ghana Exclusive"
DISPATCH, SHOP_FLOOR = "_GL Dispatch", "_GL Shop Floor"
DELIVERY = f"_GL Delivery Income - {erp.ABBR}"
# The general wholesale list's name up to 6 Dec 2026, as the tests' own (the heading keeps the name).
EARLIER = "_GL Wholesale"
# Question 19: the tests' own Sales Region. It and the Sales Region tag are made once and kept, as the
# tests' company is (test_go_live_sales_region.py makes them in a run, and removes them for that).
REGION = "_GL Ghana Region"
# What must never change when the script runs: items, stock, prices, the ledger, orders, the send list.
UNTOUCHED = (
	"Item",
	"Item Price",
	"Bin",
	"Stock Ledger Entry",
	"GL Entry",
	"Sales Order",
	"Bridge Outgoing Change",
)

# The training shop's group numbers; one name with odd spaces and capitals, as a store may hold it.
GROUPS_AT_STORE = {49179: "_GL B2B Users", 49215: "_GL  distributor ", 49242: "_GL Wholesaler"}

_script = None


def script():
	global _script
	if _script is None:
		spec = importlib.util.spec_from_file_location("ghana_setup_under_test", SCRIPT)
		_script = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(_script)
	return _script


def country():
	return "Ghana" if frappe.db.exists("Country", "Ghana") else frappe.db.get_value("Country", {}, "name")


def test_names(**changes):
	"""The script's names for the tests' own company: every name is the tests' own."""
	names = {
		"company": erp.COMPANY,
		"market": "_GL Ghana",
		"country": country(),
		"currency": erp.currency(),
		"language": "en",
		"order_warehouse": DISPATCH,
		"stock_warehouses": (DISPATCH, SHOP_FLOOR),
		"store_price_list": erp.PRICE_LIST,
		"sale_price_list": None,
		"sales_tax_template": INCLUSIVE,
		"delivery_account": "_GL Delivery Income",
		"tax_account": None,
		"heading": "_GL Wholesale",
		"groups": GROUPS,
		"earlier_lists": ((EARLIER, "_GL B2B Users"),),
		"sales_region": REGION,
	}
	names.update(changes)
	return names


def counts(doctypes):
	return {doctype: frappe.db.count(doctype) for doctype in doctypes}


def prepare():
	"""The tests' company, its selling list, two warehouses and the two templates, kept for the run."""
	erp.test_company()
	erp.selling_setup()
	for name in (DISPATCH, SHOP_FLOOR):
		erp.warehouse(name)
	for title, inclusive in ((INCLUSIVE, True), (EXCLUSIVE, False)):
		if not frappe.db.exists("Sales Taxes and Charges Template", f"{title} - {erp.ABBR}"):
			tax_template(title, 15, inclusive)
		frappe.db.set_value("Sales Taxes and Charges Template", f"{title} - {erp.ABBR}", "disabled", 0)
	sales_region_tag()
	region(REGION)
	frappe.db.commit()


def group(name, parent="All Customer Groups", is_group=0):
	return (
		frappe.get_doc(
			{
				"doctype": "Customer Group",
				"customer_group_name": name,
				"is_group": is_group,
				"parent_customer_group": parent,
			}
		)
		.insert()
		.name
	)


def earlier_list():
	"""The general wholesale list under its name of before 6 Dec 2026, as an earlier set-up made it."""
	return (
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": EARLIER,
				"selling": 1,
				"buying": 0,
				"currency": erp.currency(),
				"enabled": 1,
			}
		)
		.insert()
		.name
	)


def market(**boxes):
	return (
		frappe.get_doc(
			{
				"doctype": MARKET,
				"market_name": "_GL Ghana",
				"country": country(),
				"currency": erp.currency(),
				"order_company": erp.COMPANY,
				"sales_region": REGION,
				**boxes,
			}
		)
		.insert()
		.name
	)


class GoLiveCase(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not SCRIPT.exists():
			raise __import__("unittest").SkipTest("dev/go_live/ghana_setup.py is not in this copy of the app")
		erp.leave_no_tax_behind(cls)
		prepare()

	def set_up(self, apply, **changes):
		return script().run_setup(apply=apply, commit=False, echo=False, **test_names(**changes))

	def text(self, run):
		return "\n".join(run.text() + run.summary())


class TestTheNames(GoLiveCase):
	def test_the_names_are_franks_answers(self):
		"""Questions 6 and 16 and input lines B12 and B13, as answered on 5 Dec 2026."""
		ghana = script().GHANA
		self.assertEqual(
			[group for group, _list in ghana["groups"]],
			[
				"B2B Users",
				"Distributor",
				"Wholesaler",
				"Reseller",
				"Retailer",
				"Contractor",
				"Corporate",
				"VIP",
			],
		)
		# Each list carries its group's exact name, the general list B2B Users' too; "Wholesale" is only
		# the heading (plan of 5 Dec 2026, section 7). The earlier name is listed, never used.
		lists = dict(ghana["groups"])
		self.assertEqual(lists, {group: group for group in lists})
		self.assertEqual(lists["B2B Users"], "B2B Users")
		self.assertEqual(ghana["heading"], "Wholesale")
		self.assertNotIn("Wholesale", lists.values())
		self.assertEqual(ghana["earlier_lists"], (("Wholesale", "B2B Users"),))
		self.assertEqual(
			(ghana["company"], ghana["currency"], ghana["market"], ghana["country"]),
			("CETECH Ghana", "GHS", "Ghana", "Ghana"),
		)
		self.assertEqual(
			(ghana["order_warehouse"], ghana["store_price_list"]), ("Stores", "Standard Selling")
		)
		self.assertEqual(ghana["sales_tax_template"], "Inclusive - Ghana Standard Sales 2026")
		self.assertEqual(ghana["delivery_account"], "Delivery Income")
		self.assertIsNone(ghana["tax_account"])
		self.assertEqual(ghana["sales_region"], "Ghana")
		self.assertEqual(
			script().MAKES,
			(
				"Customer Group",
				"Price List",
				"Account",
				"Bridge Market",
				"Sales Region",
				"Accounting Dimension",
			),
		)

	def test_the_script_makes_only_its_four_kinds_of_record_and_reaches_no_store(self):
		"""Read in the text; the real run is watched as it writes as well (TestTheSetUp)."""
		text = SCRIPT.read_text(encoding="utf-8")
		made = set(re.findall(r'"doctype":\s*"([^"]+)"', text))
		made |= {script().MARKET} if '"doctype": MARKET' in text else set()
		self.assertLessEqual(made, set(script().MAKES))
		self.assertEqual(text.count('"doctype":'), 7)
		# What exists is saved in four places only: the pairing's Store Connection, and the three empty
		# boxes the set-up fills (questions 42, 43 and 19).
		self.assertEqual(text.count(".save()"), 4)
		self.assertEqual(
			script().FILLS,
			(
				("Customer Group", "default_price_list"),
				("Account", "account_type"),
				("Bridge Market", "sales_region"),
			),
		)
		self.assertEqual(script().CHARGEABLE, "Chargeable")
		for never in (
			"requests",
			"woocommerce.client",
			"Item Price",
			"Stock Entry",
			"Journal Entry",
			"Payment Entry",
			"delete_doc",
			".delete(",
			"db.set_value",
			"set_single_value",
			"db.sql",
		):
			self.assertNotIn(never, text)

	def test_the_command_line(self):
		parse = script().parse
		self.assertEqual(parse(["pim.example.test"]), ("pim.example.test", None, False, {}))
		self.assertEqual(
			parse(["s", "--apply", "--order-warehouse", "Dispatch", "--stock-warehouses", "A, B"]),
			("s", None, True, {"order_warehouse": "Dispatch", "stock_warehouses": "A, B"}),
		)
		self.assertEqual(
			parse(["s", "--delivery-account", "D", "--store-price-list", "L"]),
			("s", None, False, {"delivery_account": "D", "store_price_list": "L"}),
		)
		self.assertEqual(parse(["s", "--pair-store", "Staging Shop"]), ("s", "Staging Shop", False, {}))
		for wrong in (
			[],
			["s", "--bogus"],
			["s", "t"],
			["s", "--pair-store", "x", "--company", "y"],
			["s", "--pair-store", ""],
			["s", "--pair-store", "  ", "--apply"],
		):
			with self.assertRaises(SystemExit, msg=repr(wrong)):
				parse(wrong)
		self.assertEqual(script().names_with({"stock_warehouses": "A, B,"})["stock_warehouses"], ("A", "B"))
		self.assertEqual(script().names_with({"company": "C"})["named"], {"company"})


class TestTheSetUp(GoLiveCase):
	def test_a_dry_run_says_what_it_would_make_and_writes_nothing(self):
		before = counts(script().MAKES)
		run = self.set_up(False)
		self.assertTrue(run.ok, run.text())
		self.assertEqual(run.exit_code, 0)
		# The heading, 8 groups, 8 lists (B2B Users' is the general wholesale list), the account, the market.
		self.assertEqual(run.counts["would"], 19, run.text())
		self.assertFalse(run.written)
		self.assertEqual(counts(script().MAKES), before)
		text = self.text(run)
		self.assertIn("heading _GL Wholesale, under All Customer Groups: would be made", text)
		self.assertIn("price list _GL B2B Users (for _GL B2B Users)", text)
		# No price list under the heading's name (the group _GL Wholesaler's list is another name).
		self.assertNotRegex(text, r"price list _GL Wholesale\b")
		# Questions 42 and 43, on what the run makes.
		self.assertIn(
			"customer group _GL B2B Users, under _GL Wholesale, with Default Price List _GL B2B Users: "
			"would be made",
			text,
		)
		self.assertIn(
			"customer group _GL VIP, under _GL Wholesale, with Default Price List _GL VIP: would be made",
			text,
		)
		self.assertRegex(
			text, rf"account {re.escape(DELIVERY)}, under .+, with Account Type Chargeable: would be made"
		)
		# Nothing to set when nothing exists: the summary names no setting.
		self.assertRegex(text, r"Dry run: 19 would be made, \d+ already there")
		self.assertNotIn("would be set", text)
		self.assertIn("Dry run: 19 would be made", text)
		self.assertIn("Nothing was written.", text)
		self.assertIn("account for tax: note", text)
		self.assertNotIn("differ", text)
		# A box is shown as a person reads it on the market's form: the language by its name.
		self.assertIn("    Language: English", text)
		self.assertNotIn("Language: en\n", text + "\n")

	def test_a_real_run_makes_what_is_missing_and_nothing_else(self):
		before = counts(UNTOUCHED)
		default = frappe.db.get_single_value("Selling Settings", "selling_price_list", cache=False)
		written = []
		insert, save = Document.insert, Document.save

		def watched(method):
			def run(doc, *args, **kwargs):
				written.append(doc.doctype)
				return method(doc, *args, **kwargs)

			return run

		with (
			mock.patch.object(Document, "insert", watched(insert)),
			mock.patch.object(Document, "save", watched(save)),
		):
			run = self.set_up(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(run.exit_code, 0)
		# Watched as it wrote: only its own kinds of record, and nothing else saved on the way. The
		# Sales Region and the tag are there already (prepare); test_go_live_sales_region.py watches a
		# run that makes them.
		self.assertEqual(
			sorted(set(written)),
			sorted(set(script().MAKES) - {"Sales Region", "Accounting Dimension"}),
			written,
		)
		self.assertEqual(
			frappe.db.get_single_value("Selling Settings", "selling_price_list", cache=False), default
		)
		self.assertEqual(run.counts["would"], 19)
		self.assertIn("Applied: 19 made", "\n".join(run.summary()))
		heading = frappe.db.get_value(
			"Customer Group", "_GL Wholesale", ["is_group", "parent_customer_group"], as_dict=True
		)
		self.assertEqual((heading.is_group, heading.parent_customer_group), (1, "All Customer Groups"))
		for group_name, price_list in GROUPS:
			# Question 42: each group with its own list as its Default Price List.
			self.assertEqual(
				frappe.db.get_value(
					"Customer Group",
					group_name,
					["is_group", "parent_customer_group", "default_price_list"],
				),
				(0, "_GL Wholesale", price_list),
			)
			self.assertEqual(
				frappe.db.get_value("Price List", price_list, ["selling", "buying", "currency", "enabled"]),
				(1, 0, erp.currency(), 1),
			)
			self.assertFalse(frappe.db.count("Item Price", {"price_list": price_list}))
		self.assertFalse(frappe.db.get_value("Customer Group", "_GL Wholesale", "default_price_list"))
		income = frappe.db.get_value("Company", erp.COMPANY, "default_income_account")
		# Question 43: an income account of type Chargeable.
		self.assertEqual(
			frappe.db.get_value(
				"Account", DELIVERY, ["company", "is_group", "parent_account", "root_type", "account_type"]
			),
			(
				erp.COMPANY,
				0,
				frappe.db.get_value("Account", income, "parent_account"),
				"Income",
				"Chargeable",
			),
		)
		made = frappe.get_doc(MARKET, "_GL Ghana")
		self.assertEqual(
			(
				made.country,
				made.currency,
				made.order_company,
				made.order_warehouse,
				made.sales_tax_template,
				made.delivery_account,
				made.tax_account,
				made.store_price_list,
				made.sale_price_list,
			),
			(
				country(),
				erp.currency(),
				erp.COMPANY,
				f"{DISPATCH} - {erp.ABBR}",
				f"{INCLUSIVE} - {erp.ABBR}",
				DELIVERY,
				None,
				erp.PRICE_LIST,
				None,
			),
		)
		self.assertEqual(
			[row.warehouse for row in made.stock_warehouses],
			[f"{DISPATCH} - {erp.ABBR}", f"{SHOP_FLOOR} - {erp.ABBR}"],
		)
		self.assertEqual(made.sales_region, REGION)
		self.assertEqual(counts(UNTOUCHED), before)

	def test_a_second_run_changes_nothing(self):
		self.set_up(True)
		made = {
			(doctype, name): frappe.db.get_value(doctype, name, "modified")
			for doctype, name in (
				(MARKET, "_GL Ghana"),
				("Customer Group", "_GL VIP"),
				("Price List", "_GL B2B Users"),
				("Account", DELIVERY),
			)
		}
		again = self.set_up(True)
		self.assertTrue(again.ok, again.text())
		self.assertEqual(again.exit_code, 0)
		self.assertEqual((again.counts["would"], again.counts["refused"]), (0, 0), again.text())
		self.assertFalse(again.written)
		# The heading, 8 groups, 8 lists, the account, 3 warehouses, the template, the store's list, the
		# market; the Sales Region, the market's Sales Region, the tag and its boxes.
		self.assertTrue(
			again.summary()[0].startswith("Applied: nothing was missing; 28 already there, "), again.summary()
		)
		self.assertEqual(again.summary()[1:], ["Nothing needed writing."])
		for (doctype, name), modified in made.items():
			self.assertEqual(frappe.db.get_value(doctype, name, "modified"), modified)
		dry = self.set_up(False)
		self.assertEqual(dry.counts["would"], 0)

	def test_it_refuses_when_the_company_is_missing(self):
		before = counts(script().MAKES)
		run = self.set_up(True, company="_GL No Such Company")
		self.assertFalse(run.ok)
		self.assertEqual(run.exit_code, 1)
		self.assertFalse(run.written)
		self.assertEqual((run.counts["refused"], run.counts["would"]), (1, 0))
		self.assertEqual(counts(script().MAKES), before)
		text = self.text(run)
		self.assertIn("There is no company of that name on this site", text)
		self.assertIn("Run ERPNext's set-up first, or name the company with --company", text)
		self.assertIn("Nothing was written: 1 refused.", text)
		self.assertIn("Put right what was refused, then run the script again.", text)

	def test_a_company_in_another_currency_is_refused(self):
		run = self.set_up(True, currency=second_currency())
		self.assertFalse(run.ok)
		self.assertIn("The store app converts nothing", "\n".join(run.text()))
		self.assertFalse(frappe.db.exists("Customer Group", "_GL Wholesale"))

	def test_one_refusal_and_nothing_at_all_is_written(self):
		"""A group's list in another currency cannot serve the group: nothing is made, not even the rest."""
		other = second_currency()
		frappe.db.set_value("Currency", other, "enabled", 1)
		frappe.get_doc(
			{"doctype": "Price List", "price_list_name": "_GL VIP", "selling": 1, "currency": other}
		).insert()
		before = counts(script().MAKES)
		run = self.set_up(True)
		self.assertEqual(run.counts["refused"], 1, run.text())
		self.assertFalse(run.written)
		self.assertEqual(counts(script().MAKES), before)
		self.assertIn(
			f"price list _GL VIP (for _GL VIP): refused. It exists, but it is in {other}.",
			"\n".join(run.text()),
		)
		self.assertIn("Ask Frank first", "\n".join(run.text()))
		self.assertEqual(frappe.db.get_value("Price List", "_GL VIP", "currency"), other)
		dry = self.set_up(False)
		self.assertIn(
			"With --apply nothing would be made until what was refused is put right.", self.text(dry)
		)

	def test_a_template_that_adds_tax_on_top_is_refused(self):
		run = self.set_up(True, sales_tax_template=EXCLUSIVE)
		self.assertFalse(run.ok)
		self.assertIn("It adds tax on top of the price", "\n".join(run.text()))
		self.assertFalse(frappe.db.exists(MARKET, "_GL Ghana"))

	def test_missing_warehouses_and_lists_are_refused_by_name(self):
		run = self.set_up(False, order_warehouse="_GL Nowhere", store_price_list="_GL No Such List")
		text = "\n".join(run.text())
		self.assertEqual(run.counts["refused"], 2, text)
		self.assertIn(
			f"warehouse for order lines _GL Nowhere - {erp.ABBR}: refused. There is no warehouse of that "
			"name. Name the right one with --order-warehouse",
			text,
		)
		self.assertIn(
			"price list for the store's prices _GL No Such List: refused. It is not a selling price list "
			f"in {erp.currency()}. Name another with --store-price-list",
			text,
		)

	def test_apply_refuses_until_the_warehouses_are_named(self):
		"""Frank's answers 37 to 42 name them; the script's own suggestion is shown, never written."""
		names = test_names()
		unnamed = {
			field: value
			for field, value in names.items()
			if field not in ("order_warehouse", "stock_warehouses")
		}
		dry = script().run_setup(apply=False, commit=False, echo=False, **unnamed)
		self.assertIn(
			"the market's warehouses: note. Not named with --order-warehouse and --stock-warehouses, so "
			"the lines below show this script's suggestion, which is not decided. They are Frank's "
			"answers to questions 37 to 42; the run that makes the market names them. --apply refuses "
			"until then",
			self.text(dry),
		)
		self.assertIn(f"    Warehouse for Order Lines: Stores - {erp.ABBR}", self.text(dry))
		before = counts(script().MAKES)
		run = script().run_setup(apply=True, commit=False, echo=False, **unnamed)
		self.assertFalse(run.ok or run.written)
		self.assertEqual(
			run.counts["refused"], 1 + (not frappe.db.exists("Warehouse", f"Stores - {erp.ABBR}")) * 2
		)
		self.assertIn(
			"the market's warehouses: refused. Not named with --order-warehouse and", self.text(run)
		)
		self.assertEqual(counts(script().MAKES), before)
		half = script().run_setup(apply=True, commit=False, echo=False, **unnamed, order_warehouse=DISPATCH)
		self.assertIn("refused. Not named with --stock-warehouses, so", self.text(half))
		self.assertFalse(half.written)

	def test_a_customer_with_a_groups_name_is_refused(self):
		"""ERPNext 16.60 refuses a Customer Group named like a customer: the dry run says so first."""
		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_GL VIP",
				"customer_type": "Company",
				"customer_group": "_Bridge Customers",
				"territory": "_Bridge Territory",
			}
		).insert(set_name="_GL VIP")
		self.assertEqual(customer.name, "_GL VIP")
		dry = self.set_up(False)
		self.assertEqual(dry.counts["refused"], 1, dry.text())
		self.assertIn(
			"customer group _GL VIP: refused. A customer is named _GL VIP, and ERPNext does not allow a "
			"Customer Group and a customer of one name. Ask Frank which of the two is renamed: the "
			"customer _GL VIP, or the Customer Group _GL VIP, which needs a change to this script. Then "
			"the script is run again",
			self.text(dry),
		)
		run = self.set_up(True)
		self.assertFalse(run.written)
		self.assertFalse(frappe.db.exists("Customer Group", "_GL Wholesale"))

	def test_the_heading_is_checked_against_customers_too(self):
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_GL Wholesale",
				"customer_group": "_Bridge Customers",
				"territory": "_Bridge Territory",
			}
		).insert(set_name="_GL Wholesale")
		run = self.set_up(False)
		self.assertIn("heading _GL Wholesale: refused. A customer is named _GL Wholesale", self.text(run))

	def test_the_delivery_account_must_be_an_income_ledger(self):
		for case, make in (
			(
				"not an income account (its root type is Liability)",
				lambda: erp.account("_GL Delivery Income", "Tax"),
			),
			("a group of accounts", lambda: self.income_account(is_group=1)),
			("switched off (Disabled ticked)", lambda: self.income_account(disabled=1)),
		):
			with self.subTest(case):
				frappe.db.savepoint("gl_case")
				make()
				run = self.set_up(True)
				self.assertFalse(run.ok or run.written, run.text())
				self.assertIn(
					f"account {DELIVERY}: refused. It is {case}: a delivery charge cannot be booked to "
					"it. Ask Frank first: a System Manager can put it right in the chart of accounts, or "
					"another is named with --delivery-account",
					self.text(run),
				)
				self.assertFalse(frappe.db.exists(MARKET, "_GL Ghana"))
				frappe.db.rollback(save_point="gl_case")

	def income_account(self, **values):
		"""Delivery Income as the PIM session's set-up makes it (step B9): an income ledger, no type."""
		income = frappe.db.get_value("Company", erp.COMPANY, "default_income_account")
		doc = frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": "_GL Delivery Income",
				"company": erp.COMPANY,
				"parent_account": frappe.db.get_value("Account", income, "parent_account"),
				"is_group": values.get("is_group", 0),
				"account_type": values.get("account_type", ""),
			}
		).insert()
		if values.get("disabled"):
			frappe.db.set_value("Account", doc.name, "disabled", 1)
		return doc.name

	def test_an_account_already_there_is_used_and_kept(self):
		account = erp.account("_GL Delivery Income", "Chargeable")
		run = self.set_up(True)
		self.assertTrue(run.ok, run.text())
		self.assertEqual(run.exit_code, 0)
		self.assertEqual(frappe.db.get_value(MARKET, "_GL Ghana", "delivery_account"), account)
		self.assertEqual(frappe.db.get_value("Account", account, "account_type"), "Chargeable")
		# Already Chargeable: nothing to set, and no line says so.
		self.assertEqual(run.counts["set"], 0, run.text())
		self.assertNotIn("Account Type", self.text(run))

	def test_an_account_with_no_type_is_given_chargeable(self):
		"""Question 43, the PIM session's set-up first: its Delivery Income has no Account Type."""
		account = self.income_account()
		before = frappe.db.get_value("Account", account, ["parent_account"], as_dict=True)
		dry = self.set_up(False)
		self.assertTrue(dry.ok, dry.text())
		self.assertEqual((dry.exit_code, dry.counts["would"], dry.counts["set"]), (0, 18, 1), dry.text())
		text = self.text(dry)
		self.assertIn(f"account {account} (under {before.parent_account}): already there", text)
		self.assertIn(
			f"account {account}, Account Type Chargeable: would be set. ERPNext then offers it when a "
			"delivery charge is added by hand to a Sales Order's taxes and charges",
			text,
		)
		self.assertIn("Dry run: 18 would be made, 1 would be set, ", text)
		# The dry run wrote nothing.
		self.assertFalse(frappe.db.get_value("Account", account, "account_type"))
		run = self.set_up(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(run.exit_code, 0)
		self.assertIn(
			f"account {account}, Account Type Chargeable: set. ERPNext then offers it", self.text(run)
		)
		self.assertIn("Applied: 18 made, 1 set, ", self.text(run))
		after = frappe.db.get_value(
			"Account",
			account,
			["parent_account", "root_type", "is_group", "account_type"],
			as_dict=True,
		)
		self.assertEqual(
			(after.parent_account, after.root_type, after.is_group, after.account_type),
			(before.parent_account, "Income", 0, "Chargeable"),
		)
		self.assertEqual(frappe.db.get_value(MARKET, "_GL Ghana", "delivery_account"), account)
		again = self.set_up(True)
		self.assertEqual((again.counts["would"], again.counts["set"]), (0, 0), again.text())
		self.assertFalse(again.written)

	def test_an_account_of_another_type_is_left_and_listed(self):
		account = self.income_account(account_type="Income Account")
		dry = self.set_up(False)
		self.assertEqual((dry.ok, dry.exit_code, dry.counts["set"]), (True, 2, 0), dry.text())
		self.assertIn(
			f"account {account}: differs. Its Account Type is Income Account, not Chargeable; left as it "
			"is. If Frank says it should change, a System Manager changes it in the chart of accounts",
			self.text(dry),
		)
		run = self.set_up(True)
		self.assertTrue(run.written, run.text())
		self.assertEqual(run.exit_code, 2)
		self.assertEqual(frappe.db.get_value("Account", account, "account_type"), "Income Account")
		self.assertEqual(frappe.db.get_value(MARKET, "_GL Ghana", "delivery_account"), account)

	def test_no_type_is_set_for_a_company_with_companies_under_it(self):
		"""ERPNext would change or make the account in each company under it too (account.py)."""
		account = self.income_account()
		with mock.patch("frappe.utils.nestedset.get_descendants_of", return_value=["_GL Branch"]):
			run = self.set_up(True)
		self.assertFalse(run.ok or run.written)
		self.assertIn(
			f"account {account}, Account Type Chargeable: refused. {erp.COMPANY} has companies under it "
			"(_GL Branch): ERPNext would change or make this account in each of them too, and this script "
			"changes nothing in other companies",
			self.text(run),
		)
		self.assertFalse(frappe.db.get_value("Account", account, "account_type"))

	def test_the_group_for_a_new_account_must_be_the_companys_income(self):
		liabilities = frappe.db.get_value(
			"Account", {"company": erp.COMPANY, "is_group": 1, "root_type": "Liability"}, "name"
		)
		with mock.patch.object(script(), "income_group", return_value=liabilities):
			run = self.set_up(True)
		self.assertFalse(run.ok or run.written)
		self.assertIn(
			f"account {DELIVERY}: refused. The group that would hold it, {liabilities}, is not a group of "
			f"{erp.COMPANY}'s income",
			self.text(run),
		)

	def test_no_account_is_made_for_a_company_with_companies_under_it(self):
		"""ERPNext would make the account in each company under it too (validate_root_company...)."""
		with mock.patch("frappe.utils.nestedset.get_descendants_of", return_value=["_GL Branch"]):
			run = self.set_up(True)
		self.assertFalse(run.ok or run.written)
		self.assertIn(
			f"{erp.COMPANY} has companies under it (_GL Branch): ERPNext would make this account in each "
			"of them too, and this script makes nothing in other companies",
			self.text(run),
		)
		self.assertFalse(frappe.db.exists("Account", DELIVERY))

	def test_an_empty_selling_default_is_refused_before_erpnext_fills_it(self):
		"""ERPNext makes a new selling list the default when there is none (price_list.py)."""
		frappe.db.set_single_value("Selling Settings", "selling_price_list", None)
		run = self.set_up(True)
		self.assertFalse(run.ok or run.written)
		self.assertIn(
			"Selling Settings, Default Price List: refused. It is empty. ERPNext would make the first new "
			"list, _GL B2B Users, which holds no prices, the default for every new quotation, order and "
			"till",
			self.text(run),
		)
		self.assertFalse(frappe.db.get_single_value("Selling Settings", "selling_price_list", cache=False))
		self.assertFalse(frappe.db.exists("Price List", "_GL B2B Users"))

	def test_what_exists_is_left_as_it_is_and_the_run_ends_with_exit_code_2(self):
		"""A market with other boxes, a group under another heading: reported as differences, never
		changed; what is missing is still made."""
		group("_GL Retailer")
		market(order_warehouse=f"{SHOP_FLOOR} - {erp.ABBR}")
		run = self.set_up(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(run.exit_code, 2)
		text = self.text(run)
		self.assertIn("customer group _GL Retailer: differs. It is under All Customer Groups", text)
		self.assertIn(
			f"market _GL Ghana: differs. Warehouse for Order Lines is {SHOP_FLOOR} - {erp.ABBR}, this "
			f"script's is {DISPATCH} - {erp.ABBR}. Left as it is; if Frank says it should change",
			text,
		)
		self.assertIn(
			f"market _GL Ghana: differs. {script().STOCK_BOX} are (none), this script's are "
			f"{DISPATCH} - {erp.ABBR}, {SHOP_FLOOR} - {erp.ABBR}",
			text,
		)
		self.assertIn(
			"Exit code 2: 6 differences from this script's names, and nothing was changed for them.", text
		)
		self.assertEqual(
			frappe.db.get_value("Customer Group", "_GL Retailer", "parent_customer_group"),
			"All Customer Groups",
		)
		made = frappe.get_doc(MARKET, "_GL Ghana")
		self.assertEqual(made.order_warehouse, f"{SHOP_FLOOR} - {erp.ABBR}")
		self.assertFalse(made.sales_tax_template or made.delivery_account or made.stock_warehouses)
		# The rest was made.
		self.assertTrue(frappe.db.exists("Price List", "_GL Retailer"))

	def test_a_switched_off_group_list_is_a_difference(self):
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": "_GL VIP",
				"selling": 1,
				"currency": erp.currency(),
				"enabled": 0,
			}
		).insert()
		dry = self.set_up(False)
		self.assertEqual((dry.ok, dry.exit_code), (True, 2), dry.text())
		self.assertIn("price list _GL VIP (for _GL VIP): differs. It is switched off", self.text(dry))
		run = self.set_up(True)
		self.assertTrue(run.written)
		self.assertEqual(frappe.db.get_value("Price List", "_GL VIP", "enabled"), 0)
		# The group still takes it as its default: ERPNext passes over a switched-off default on an
		# order (`party.py`, get_default_price_list) and uses it once Enabled is ticked.
		self.assertEqual(frappe.db.get_value("Customer Group", "_GL VIP", "default_price_list"), "_GL VIP")

	def heading_with_vip(self, **values):
		"""The heading and the group VIP under it, made by hand before the run."""
		group("_GL Wholesale", is_group=1)
		name = group("_GL VIP", parent="_GL Wholesale")
		if values:
			doc = frappe.get_doc("Customer Group", name)
			doc.update(values)
			doc.save()
		return name

	def test_a_group_with_no_default_list_is_given_its_own(self):
		"""Question 42, on a group that exists: its empty Default Price List is filled, nothing else."""
		vip = self.heading_with_vip()
		dry = self.set_up(False)
		self.assertTrue(dry.ok, dry.text())
		self.assertEqual((dry.exit_code, dry.counts["would"], dry.counts["set"]), (0, 17, 1), dry.text())
		text = self.text(dry)
		self.assertIn("customer group _GL VIP: already there", text)
		self.assertIn(
			"customer group _GL VIP, Default Price List _GL VIP: would be set. A Sales Order made by hand "
			"for a customer in this group then starts from the same prices the store gives the group",
			text,
		)
		self.assertIn("Dry run: 17 would be made, 1 would be set, ", text)
		self.assertFalse(frappe.db.get_value("Customer Group", vip, "default_price_list"))
		written = []
		save = Document.save

		def watched(doc, *args, **kwargs):
			written.append(doc.doctype)
			return save(doc, *args, **kwargs)

		with mock.patch.object(Document, "save", watched):
			run = self.set_up(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(run.exit_code, 0)
		self.assertEqual(written, ["Customer Group"])
		self.assertIn(
			"customer group _GL VIP, Default Price List _GL VIP: set. A Sales Order", self.text(run)
		)
		self.assertIn("Applied: 17 made, 1 set, ", self.text(run))
		self.assertEqual(
			frappe.db.get_value(
				"Customer Group", vip, ["is_group", "parent_customer_group", "default_price_list"]
			),
			(0, "_GL Wholesale", "_GL VIP"),
		)
		again = self.set_up(True)
		self.assertEqual((again.counts["would"], again.counts["set"]), (0, 0), again.text())
		self.assertEqual(again.summary()[1:], ["Nothing needed writing."])

	def test_a_group_with_another_default_list_is_left_and_listed(self):
		"""A person's choice is not written over: listed as differs, exit code 2."""
		vip = self.heading_with_vip(default_price_list=erp.PRICE_LIST)
		dry = self.set_up(False)
		self.assertEqual((dry.ok, dry.exit_code, dry.counts["set"]), (True, 2, 0), dry.text())
		self.assertIn(
			f"customer group _GL VIP: differs. Its Default Price List is {erp.PRICE_LIST}, not _GL VIP; "
			"left as it is. If Frank says it should change, a System Manager changes it on the Customer "
			"Group's form",
			self.text(dry),
		)
		run = self.set_up(True)
		self.assertTrue(run.written, run.text())
		self.assertEqual(run.exit_code, 2)
		self.assertIn("Exit code 2: 1 difference from this script's names", self.text(run))
		self.assertEqual(frappe.db.get_value("Customer Group", vip, "default_price_list"), erp.PRICE_LIST)
		# The other seven were made with their own.
		self.assertEqual(
			frappe.db.get_value("Customer Group", "_GL Retailer", "default_price_list"), "_GL Retailer"
		)

	def test_a_list_under_the_earlier_name_is_left_and_listed(self):
		"""Up to 6 Dec 2026 both set-ups called the general list Wholesale. One on a site is never renamed
		or removed and given to no group; the run lists it and ends with exit code 2."""
		earlier = earlier_list()
		kept = frappe.db.get_value("Price List", earlier, ["modified", "enabled", "selling", "currency"])
		line = (
			"price list _GL Wholesale: differs. Up to 6 Dec 2026 the general wholesale list was called "
			"_GL Wholesale; it is now _GL B2B Users, named as its group. This one is left as it is: not "
			"renamed, not removed, and given to no group. Ask Frank whether its prices move to _GL B2B "
			"Users and whether it is then switched off (Enabled unticked)"
		)
		dry = self.set_up(False)
		self.assertEqual((dry.ok, dry.exit_code, dry.counts["would"]), (True, 2, 19), dry.text())
		self.assertIn(line, self.text(dry))
		run = self.set_up(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(run.exit_code, 2)
		self.assertIn(line, self.text(run))
		self.assertIn("Exit code 2: 1 difference from this script's names", self.text(run))
		self.assertEqual(
			frappe.db.get_value("Price List", earlier, ["modified", "enabled", "selling", "currency"]), kept
		)
		self.assertEqual(
			frappe.db.get_value("Customer Group", "_GL B2B Users", "default_price_list"), "_GL B2B Users"
		)
		self.assertFalse(frappe.db.exists("Customer Group", {"default_price_list": earlier}))
		again = self.set_up(True)
		self.assertEqual(
			(again.counts["would"], again.counts["set"], again.exit_code), (0, 0, 2), again.text()
		)
		self.assertIn(line, self.text(again))
		self.assertTrue(frappe.db.exists("Price List", earlier))

	def test_a_group_given_the_earlier_list_keeps_it_and_both_are_listed(self):
		"""What the set-ups of before 6 Dec 2026 made: B2B Users with Wholesale as its Default Price
		List. The group keeps it; its own list is made beside it."""
		earlier = earlier_list()
		group("_GL Wholesale", is_group=1)
		users = group("_GL B2B Users", parent="_GL Wholesale")
		doc = frappe.get_doc("Customer Group", users)
		doc.default_price_list = earlier
		doc.save()
		run = self.set_up(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(run.exit_code, 2)
		text = self.text(run)
		self.assertIn("price list _GL Wholesale: differs. Up to 6 Dec 2026", text)
		self.assertIn(
			"customer group _GL B2B Users: differs. Its Default Price List is _GL Wholesale, not _GL B2B "
			"Users; left as it is.",
			text,
		)
		self.assertIn("Exit code 2: 2 differences from this script's names", text)
		self.assertEqual(frappe.db.get_value("Customer Group", users, "default_price_list"), earlier)
		self.assertTrue(frappe.db.exists("Price List", "_GL B2B Users"))

	def test_the_earlier_name_is_not_listed_while_a_group_uses_it(self):
		"""Should the general list keep its earlier name after all, it is a group's list, not a leftover."""
		earlier_list()
		dry = self.set_up(False, groups=((GROUPS[0][0], EARLIER), *GROUPS[1:]))
		self.assertEqual((dry.ok, dry.exit_code), (True, 0), dry.text())
		self.assertIn("price list _GL Wholesale (for _GL B2B Users): already there", self.text(dry))
		self.assertNotIn("Up to 6 Dec 2026", self.text(dry))

	def test_a_group_named_like_a_customer_is_not_given_a_default(self):
		"""ERPNext (from 16.60) saves no change to a Customer Group while a customer has its name. A
		customer of that name can be older than 16.60; written here past ERPNext's own check."""
		vip = self.heading_with_vip()
		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_GL VIP",
				"customer_type": "Company",
				"customer_group": "_Bridge Customers",
				"territory": "_Bridge Territory",
			}
		)
		customer.name = "_GL VIP"
		customer.db_insert()
		run = self.set_up(True)
		self.assertFalse(run.ok or run.written, run.text())
		self.assertIn(
			"customer group _GL VIP, Default Price List _GL VIP: refused. A customer is named _GL VIP, and "
			"ERPNext does not allow a Customer Group and a customer of one name.",
			self.text(run),
		)
		self.assertFalse(frappe.db.get_value("Customer Group", vip, "default_price_list"))

	def test_a_failure_while_setting_says_setting_and_keeps_nothing(self):
		module = script()
		run = module.Run(True, echo=False)
		module.plan_setup(run, module.names_with(test_names()))

		def cannot():
			frappe.throw("A stand-in box that cannot be set.")

		run.fill("a stand-in box", cannot)
		module.finish(run, commit=False)
		self.assertFalse(run.ok or run.written)
		self.assertEqual(
			run.summary()[0], "FAILED while setting a stand-in box: A stand-in box that cannot be set."
		)
		self.assertFalse(frappe.db.exists("Customer Group", "_GL Wholesale"))

	def test_a_name_with_other_spaces_is_found_and_not_made_twice(self):
		"""Runs of spaces and capitals do not count; a hyphen does."""
		odd = group("_GL  vip", parent="All Customer Groups")
		hyphen = group("_GL-Corporate", parent="All Customer Groups")
		run = self.set_up(True)
		self.assertTrue(run.written, run.text())
		text = self.text(run)
		self.assertIn(f"customer group {odd}: differs. It is on this site as {odd!r}; used as it is.", text)
		# Under another heading, it still takes its own list as its default (question 42).
		self.assertIn(f"customer group {odd}, Default Price List _GL VIP: set.", text)
		self.assertEqual(frappe.db.get_value("Customer Group", odd, "default_price_list"), "_GL VIP")
		self.assertFalse(
			frappe.db.exists("Customer Group", {"name": "_GL VIP", "parent_customer_group": "_GL Wholesale"})
		)
		self.assertEqual(frappe.db.count("Customer Group", {"name": ("like", "_GL%vip")}), 1)
		self.assertEqual(
			frappe.db.get_value("Customer Group", "_GL Corporate", "parent_customer_group"), "_GL Wholesale"
		)
		self.assertTrue(frappe.db.exists("Customer Group", hyphen))

	def test_the_refusals_for_what_exists_in_the_wrong_shape(self):
		template = f"{INCLUSIVE} - {erp.ABBR}"
		dispatch = f"{DISPATCH} - {erp.ABBR}"
		cases = (
			(
				"heading _GL Wholesale: refused. A customer group of that name exists, but customers can be "
				"in it: it is not a heading",
				lambda: group("_GL Wholesale"),
			),
			(
				"customer group _GL VIP: refused. It is a heading in the tree of Customer Groups",
				lambda: group("_GL VIP", is_group=1),
			),
			(
				f"sales tax template {template}: refused. It belongs to _GL Elsewhere, not to {erp.COMPANY}. "
				f"Name one of {erp.COMPANY}'s with --tax-template",
				lambda: frappe.db.set_value(
					"Sales Taxes and Charges Template", template, "company", "_GL Elsewhere"
				),
			),
			(
				f"sales tax template {template}: refused. It is switched off. Ask Frank first",
				lambda: frappe.db.set_value("Sales Taxes and Charges Template", template, "disabled", 1),
			),
			(
				f"sales tax template {template}: refused. It holds no tax lines.",
				lambda: frappe.db.delete("Sales Taxes and Charges", {"parent": template}),
			),
			(
				f"warehouse for order lines {dispatch}: refused. It belongs to _GL Elsewhere",
				lambda: frappe.db.set_value("Warehouse", dispatch, "company", "_GL Elsewhere"),
			),
			(
				f"warehouse for order lines {dispatch}: refused. It is a group of warehouses or switched off: "
				"stock cannot be kept in it. Name another with --order-warehouse",
				lambda: frappe.db.set_value("Warehouse", dispatch, "is_group", 1),
			),
			(
				f"warehouse whose stock the stores show {dispatch}: refused. It is a group of warehouses or "
				"switched off: stock cannot be kept in it. Name another with --stock-warehouses",
				lambda: frappe.db.set_value("Warehouse", dispatch, "disabled", 1),
			),
		)
		for expected, make in cases:
			with self.subTest(expected[:40]):
				frappe.db.savepoint("gl_case")
				make()
				run = self.set_up(True)
				self.assertFalse(run.ok or run.written, run.text())
				self.assertEqual(run.exit_code, 1)
				self.assertIn(expected, self.text(run))
				self.assertFalse(frappe.db.exists(MARKET, "_GL Ghana"))
				frappe.db.rollback(save_point="gl_case")

	def test_the_other_paths_of_the_market(self):
		tax = erp.account("_GL Ghana Output Tax", "Tax")
		run = self.set_up(False, tax_account="_GL Ghana Output Tax")
		self.assertIn(f"account for tax {tax}: already there", self.text(run))
		self.assertIn(f"    Account for Tax: {tax}", self.text(run))
		same = self.set_up(False, sale_price_list=erp.PRICE_LIST)
		self.assertIn(
			f"price list for sale prices {erp.PRICE_LIST}: refused. It is the same as the one for the "
			"store's prices. Name a second list with --sale-price-list, or none",
			self.text(same),
		)
		frappe.get_doc(
			{
				"doctype": MARKET,
				"market_name": "_GL Elsewhere Market",
				"country": country(),
				"currency": erp.currency(),
				"order_company": erp.COMPANY,
				"order_warehouse": f"{SHOP_FLOOR} - {erp.ABBR}",
			}
		).insert()
		others = self.set_up(False)
		self.assertIn(
			f"other markets of {erp.COMPANY}: note. _GL Elsewhere Market already uses this company; left "
			"as it is",
			self.text(others),
		)
		self.assertTrue(others.ok)

	def test_a_failure_while_making_keeps_nothing(self):
		module = script()
		run = module.Run(True, echo=False)
		module.plan_setup(run, module.names_with(test_names()))

		def cannot():
			frappe.throw("A stand-in record that cannot be made.")

		run.todo.append(("a stand-in record", cannot))
		with mock.patch.object(frappe.db, "commit") as commit:
			module.finish(run, commit=True)
		commit.assert_not_called()
		self.assertFalse(run.ok or run.written)
		self.assertEqual(run.exit_code, 1)
		self.assertEqual(
			run.summary(),
			[
				"FAILED while making a stand-in record: A stand-in record that cannot be made.",
				"Nothing from this run was kept, so nothing needs undoing. Put right what it names, then "
				"run the script again.",
			],
		)
		self.assertFalse(frappe.db.exists("Customer Group", "_GL Wholesale"))
		self.assertFalse(frappe.db.exists(MARKET, "_GL Ghana"))

	def test_a_saving_run_saves_once_at_the_end(self):
		with mock.patch.object(frappe.db, "commit") as commit:
			run = script().run_setup(apply=True, commit=True, echo=False, **test_names())
		self.assertTrue(run.written)
		commit.assert_called_once_with()
		self.assertEqual(script().STAGE["now"], "saved")

	def test_ctrl_c_while_writing_keeps_nothing(self):
		module = script()
		run = module.Run(True, echo=False)
		module.plan_setup(run, module.names_with(test_names()))

		def interrupted():
			raise KeyboardInterrupt

		run.todo.insert(3, ("a stand-in record", interrupted))
		with self.assertRaises(KeyboardInterrupt):
			module.finish(run, commit=False)
		self.assertFalse(run.written)
		self.assertEqual(module.STAGE["now"], "reading")
		self.assertFalse(frappe.db.exists("Customer Group", "_GL Wholesale"))


class TestTheCommandLine(GoLiveCase):
	"""main(): its first line, exit codes, the final rollback and the closing lines. The site is the
	tests' own: opening and closing it, saving and rolling back are watched, not done."""

	def main(self, *argv, fail=None):
		module = script()
		out = io.StringIO()
		with (
			mock.patch.dict(module.GHANA, test_names()),
			mock.patch.object(frappe, "init"),
			mock.patch.object(frappe, "connect"),
			mock.patch.object(frappe, "set_user"),
			mock.patch.object(frappe, "destroy") as destroy,
			mock.patch.object(frappe.db, "commit") as commit,
			mock.patch.object(frappe.db, "rollback") as rollback,
			contextlib.redirect_stdout(out),
			contextlib.redirect_stderr(out),
		):
			if fail:
				with mock.patch.object(module, "run_setup", side_effect=fail):
					code = module.main(["test.site", *argv])
			else:
				code = module.main(["test.site", *argv])
		destroy.assert_called_once_with()
		return code, out.getvalue(), commit, rollback

	def named(self):
		return ("--order-warehouse", DISPATCH, "--stock-warehouses", f"{DISPATCH},{SHOP_FLOOR}")

	def test_a_dry_run_ends_with_0_and_rolls_back(self):
		code, out, commit, rollback = self.main(*self.named())
		self.assertEqual(code, 0, out)
		self.assertIn(
			"as Administrator: the set-up for the Ghana market. DRY RUN: reads only, writes nothing.", out
		)
		self.assertIn("Dry run: 19 would be made", out)
		commit.assert_not_called()
		rollback.assert_called_once_with()

	def test_apply_ends_with_0_and_saves_once(self):
		code, out, commit, rollback = self.main("--apply", *self.named())
		self.assertEqual(code, 0, out)
		self.assertIn("APPLY: makes what is missing.", out)
		commit.assert_called_once_with()
		rollback.assert_not_called()

	def test_a_refusal_ends_with_1(self):
		code, out, commit, rollback = self.main("--apply")
		self.assertEqual(code, 1, out)
		self.assertIn("Nothing was written:", out)
		commit.assert_not_called()
		rollback.assert_called_once_with()

	def test_differences_end_with_2(self):
		market(order_warehouse=f"{SHOP_FLOOR} - {erp.ABBR}")
		code, out, commit, _rollback = self.main("--apply", *self.named())
		self.assertEqual(code, 2, out)
		self.assertIn("Exit code 2:", out)
		commit.assert_called_once_with()

	def test_ctrl_c_says_nothing_was_kept(self):
		code, out, commit, rollback = self.main(*self.named(), fail=KeyboardInterrupt)
		self.assertEqual(code, 1)
		self.assertIn("Stopped: nothing from this run was kept. It can be run again.", out)
		self.assertNotIn("Traceback", out)
		commit.assert_not_called()
		rollback.assert_called_once_with()

	def test_an_error_while_reading_says_nothing_was_kept(self):
		code, out, _commit, _rollback = self.main(fail=RuntimeError("lost connection"))
		self.assertEqual(code, 1)
		self.assertIn("Traceback", out)
		self.assertTrue(
			out.rstrip().endswith("Stopped: nothing from this run was kept. It can be run again.")
		)

	def test_an_error_after_saving_says_everything_was_written(self):
		def saved_then_broken(**_names):
			script().STAGE["now"] = "saved"
			raise BrokenPipeError

		code, out, _commit, rollback = self.main("--apply", *self.named(), fail=saved_then_broken)
		self.assertEqual(code, 3)
		self.assertIn(
			"Stopped after everything was written and saved. A dry run shows what is on the site.", out
		)
		rollback.assert_not_called()

	def test_the_pairing_says_what_it_does(self):
		module = script()
		out = io.StringIO()
		with (
			mock.patch.object(frappe, "init"),
			mock.patch.object(frappe, "connect"),
			mock.patch.object(frappe, "set_user"),
			mock.patch.object(frappe, "destroy"),
			mock.patch.object(frappe.db, "rollback"),
			contextlib.redirect_stdout(out),
		):
			code = module.main(["test.site", "--pair-store", "_GL No Such Store", "--apply"])
		self.assertEqual(code, 1)
		self.assertIn(
			"the pairing of the store _GL No Such Store. APPLY: pairs what is not paired yet.", out.getvalue()
		)


class TestThePairing(base.SenderCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not SCRIPT.exists():
			raise __import__("unittest").SkipTest("dev/go_live/ghana_setup.py is not in this copy of the app")
		erp.leave_no_tax_behind(cls)
		prepare()

	def setUp(self):
		super().setUp()
		self.connection = self.connect()
		frappe.db.set_value(CONNECTION, self.connection, "store_main_currency", erp.currency())

	def read(self, groups=None):
		read_groups(self.store.name, client=Shop(groups=groups or GROUPS_AT_STORE), commit=False)

	def set_up(self):
		run = script().run_setup(apply=True, commit=False, echo=False, **test_names())
		self.assertTrue(run.written, run.text())
		frappe.db.set_value(CONNECTION, self.connection, "market", "_GL Ghana")

	def pair(self, apply, store=None, **names):
		return script().run_pairing(
			store or self.store.instance_name,
			apply=apply,
			commit=False,
			echo=False,
			**{"groups": GROUPS, "market": "_GL Ghana", "currency": erp.currency(), **names},
		)

	def rows(self):
		return {
			row.group_number: (row.customer_group, row.price_list)
			for row in frappe.get_doc(CONNECTION, self.connection).b2bking_groups
		}

	def person_pairs(self, pairs):
		doc = frappe.get_doc(CONNECTION, self.connection)
		for row in doc.b2bking_groups:
			for field, value in pairs.get(row.group_number, {}).items():
				row.set(field, value)
		doc.save()

	def text(self, run):
		return "\n".join(run.text() + run.summary())

	def test_a_dry_run_says_what_it_would_pair_and_writes_nothing(self):
		self.read()
		self.set_up()
		run = self.pair(False)
		self.assertTrue(run.ok, run.text())
		self.assertEqual(run.counts["would"], 3)
		self.assertEqual(set(self.rows().values()), {(None, None)})
		text = self.text(run)
		self.assertIn(
			"B2BKing group _GL B2B Users (49179): Customer Group _GL B2B Users, Price List _GL B2B Users: would be paired",
			text,
		)
		self.assertIn("Dry run: 3 would be paired", text)
		self.assertIn("not at this store: note. _GL Reseller, _GL Retailer", text)

	def test_the_groups_are_paired_by_name_and_no_switch_is_ticked(self):
		self.read()
		self.set_up()
		run = self.pair(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(run.exit_code, 0)
		self.assertEqual(
			self.rows(),
			{
				49179: ("_GL B2B Users", "_GL B2B Users"),
				49215: ("_GL Distributor", "_GL Distributor"),
				49242: ("_GL Wholesaler", "_GL Wholesaler"),
			},
		)
		self.assertEqual(
			frappe.db.get_value(CONNECTION, self.connection, ["send_group_prices", "read_customer_groups"]),
			(0, 0),
		)
		self.assertEqual(self.shop.writes, [])
		again = self.pair(True)
		self.assertEqual((again.counts["would"], again.counts["there"]), (0, 3), again.text())
		self.assertFalse(again.written)

	def test_b2b_users_is_paired_with_its_own_list_beside_the_earlier_one(self):
		"""The general list under its earlier name, on the site: B2B Users is paired with its own list."""
		earlier_list()
		self.read()
		self.set_up()
		run = self.pair(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(self.rows()[49179], ("_GL B2B Users", "_GL B2B Users"))

	def test_the_store_is_found_by_its_connection_too(self):
		self.read()
		self.set_up()
		self.assertTrue(self.pair(True, store=self.connection).written)

	def test_a_group_whose_name_is_not_one_of_the_eight_stops_the_pairing(self):
		self.read({**GROUPS_AT_STORE, 49300: "Trade customers"})
		self.set_up()
		run = self.pair(True)
		self.assertFalse(run.ok or run.written)
		self.assertEqual(run.counts["refused"], 1)
		text = self.text(run)
		self.assertIn(
			"B2BKing group Trade customers (49300): refused. Its name is not one of the eight", text
		)
		self.assertIn(
			"Ask Frank how it is paired; a System Manager fills at least one box of it by hand on the "
			"Store Connection (Wholesale and Quantity Prices), and the script then leaves it as it is.",
			text,
		)
		self.assertIn("Nothing was written: 1 refused.", text)
		self.assertEqual(set(self.rows().values()), {(None, None)})
		self.assertIn("With --apply nothing would be paired until", self.text(self.pair(False)))

	def test_an_unknown_group_a_person_dealt_with_does_not_stop_the_pairing(self):
		"""One box is enough: a group paired with a Customer Group only, with no group prices."""
		self.read({**GROUPS_AT_STORE, 49300: "Trade customers"})
		self.set_up()
		self.person_pairs({49300: {"customer_group": "_GL VIP"}})
		run = self.pair(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertIn(
			"B2BKing group Trade customers (49300): note. Not one of the eight; paired by a person "
			"(Customer Group _GL VIP, Price List (empty)); left as it is",
			self.text(run),
		)
		self.assertEqual(self.rows()[49300], ("_GL VIP", None))
		self.assertEqual(self.rows()[49179], ("_GL B2B Users", "_GL B2B Users"))

	def test_a_row_a_person_paired_differently_is_left_whole(self):
		self.read()
		self.set_up()
		self.person_pairs({49242: {"customer_group": "_GL Retailer"}})
		run = self.pair(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(self.rows()[49242], ("_GL Retailer", None))
		self.assertIn(
			"B2BKing group _GL Wholesaler (49242): note. Paired by a person: its ERPNext Customer Group is "
			"_GL Retailer, not _GL Wholesaler; left as it is",
			self.text(run),
		)

	def test_a_row_with_half_of_this_scripts_pair_is_completed(self):
		self.read()
		self.set_up()
		self.person_pairs({49242: {"customer_group": "_GL Wholesaler"}})
		run = self.pair(True)
		self.assertTrue(run.written, run.text())
		self.assertEqual(self.rows()[49242], ("_GL Wholesaler", "_GL Wholesaler"))

	def test_two_store_groups_of_one_name_stop_the_pairing(self):
		self.read({**GROUPS_AT_STORE, 49247: "_GL VIP", 49300: "_gl vip"})
		self.set_up()
		run = self.pair(True)
		self.assertFalse(run.ok or run.written)
		self.assertIn(
			"B2BKing group _GL VIP (49247) and B2BKing group _gl vip (49300): refused. Their names are "
			"the same apart from capitals and spaces, so the script cannot tell which one is _GL VIP",
			self.text(run),
		)
		self.assertEqual(set(self.rows().values()), {(None, None)})

	def test_the_connection_must_be_ready(self):
		self.read()
		self.set_up()
		for expected, field, value in (
			("Its Market is (empty), not _GL Ghana. A System Manager chooses _GL Ghana", "market", None),
			("The store's main currency has not been read yet.", "store_main_currency", None),
			(
				f"The store's main currency is {second_currency()}, not {erp.currency()}",
				"store_main_currency",
				second_currency(),
			),
			("Send Group Prices to This Store is ticked, so pairing now would start", "send_group_prices", 1),
		):
			with self.subTest(field=field, value=value):
				frappe.db.savepoint("gl_case")
				frappe.db.set_value(CONNECTION, self.connection, field, value)
				run = self.pair(True)
				self.assertFalse(run.ok or run.written, run.text())
				self.assertIn(f"store Sender Store: refused. {expected}", self.text(run))
				frappe.db.rollback(save_point="gl_case")
		self.assertEqual(set(self.rows().values()), {(None, None)})

	def test_a_switched_off_list_is_not_paired(self):
		self.read()
		self.set_up()
		frappe.db.set_value("Price List", "_GL Wholesaler", "enabled", 0)
		run = self.pair(True)
		self.assertFalse(run.ok or run.written)
		self.assertIn(
			"B2BKing group _GL Wholesaler (49242): refused. The price list _GL Wholesaler is switched off",
			self.text(run),
		)

	def test_a_group_no_longer_at_the_store_is_left_alone(self):
		self.read()
		self.read({49179: "_GL B2B Users"})
		self.set_up()
		run = self.pair(True)
		self.assertTrue(run.ok, run.text())
		self.assertEqual(run.counts["would"], 1)
		self.assertIn("It is no longer at the store; left as it is", "\n".join(run.text()))
		self.assertEqual(self.rows()[49242], (None, None))

	def test_the_set_up_comes_first(self):
		self.read()
		run = self.pair(True)
		self.assertFalse(run.ok or run.written)
		self.assertIn(
			"store Sender Store: refused. The market _GL Ghana is not on this site yet. Run the set-up first",
			self.text(run),
		)
		self.assertIn(
			"The customer group _GL B2B Users and the price list _GL B2B Users are not on this site yet",
			self.text(run),
		)

	def test_the_groups_are_read_first(self):
		self.set_up()
		run = self.pair(True)
		self.assertFalse(run.ok)
		self.assertIn("presses Read the B2BKing groups on it", "\n".join(run.text()))

	def test_an_unknown_store_is_refused(self):
		run = self.pair(False, store="_GL No Such Store")
		self.assertFalse(run.ok)
		self.assertIn("No Store Connection has that name", "\n".join(run.text()))

	def test_what_the_store_connection_refuses_keeps_nothing(self):
		"""A group paired with the store's normal list: the connection's own check refuses the save."""
		self.read()
		self.set_up()
		groups = (("_GL B2B Users", erp.PRICE_LIST), *GROUPS[1:])
		run = self.pair(True, groups=groups)
		self.assertFalse(run.ok or run.written)
		self.assertIn("FAILED while making the pairing on the Store Connection", run.summary()[0])
		self.assertIn("the same price list as the store's normal prices", run.summary()[0])
		self.assertEqual(set(self.rows().values()), {(None, None)})
