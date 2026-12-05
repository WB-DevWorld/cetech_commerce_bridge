# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The go-live set-up script for the Ghana market (`dev/go_live/ghana_setup.py`).

It is run on the new site by a System Manager, not by the app, so the app does not ship it: the
tests load it from the repository. They run it on the tests' own company with names of their own
(the real names are checked as they are written, not made), and a store's B2BKing groups are read
from a stand-in, as in the wholesale tests. Nothing reaches a store.
"""

import importlib.util
import re
from pathlib import Path

import frappe
from cetech_pim.tests.base import PIMTestCase

from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests import test_sender as base
from cetech_commerce_bridge.tests.test_markets import second_currency, tax_template
from cetech_commerce_bridge.tests.test_wholesale import Shop
from cetech_commerce_bridge.woocommerce.b2bking import read_groups

CONNECTION = "Bridge Store Connection"
MARKET = "Bridge Market"
SCRIPT = Path(frappe.get_app_path("cetech_commerce_bridge")).parent / "dev" / "go_live" / "ghana_setup.py"
GROUPS = tuple(
	(f"_GL {group}", f"_GL {price_list}")
	for group, price_list in (
		("B2B Users", "Wholesale"),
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
	frappe.db.commit()


class GoLiveCase(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not SCRIPT.exists():
			raise __import__("unittest").SkipTest("dev/go_live/ghana_setup.py is not in this copy of the app")
		prepare()

	def set_up(self, apply, **changes):
		return script().run_setup(apply=apply, commit=False, echo=False, **test_names(**changes))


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
		lists = dict(ghana["groups"])
		self.assertEqual(lists["B2B Users"], "Wholesale")
		self.assertEqual(
			{group: price_list for group, price_list in lists.items() if group != "B2B Users"},
			{group: group for group in lists if group != "B2B Users"},
		)
		self.assertEqual(ghana["heading"], "Wholesale")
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
		self.assertEqual(script().MAKES, ("Customer Group", "Price List", "Account", "Bridge Market"))

	def test_the_script_makes_only_its_four_kinds_of_record_and_reaches_no_store(self):
		text = SCRIPT.read_text(encoding="utf-8")
		made = set(re.findall(r'"doctype":\s*"([^"]+)"', text))
		made |= {script().MARKET} if '"doctype": MARKET' in text else set()
		self.assertLessEqual(made, set(script().MAKES))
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
		self.assertEqual(parse(["s", "--pair-store", "Staging Shop"]), ("s", "Staging Shop", False, {}))
		for wrong in ([], ["s", "--bogus"], ["s", "t"], ["s", "--pair-store", "x", "--company", "y"]):
			with self.assertRaises(SystemExit, msg=repr(wrong)):
				parse(wrong)
		self.assertEqual(script().names_with({"stock_warehouses": "A, B,"})["stock_warehouses"], ("A", "B"))


class TestTheSetUp(GoLiveCase):
	def test_a_dry_run_says_what_it_would_make_and_writes_nothing(self):
		before = counts(script().MAKES)
		run = self.set_up(False)
		self.assertTrue(run.ok, run.text())
		# The heading, 8 groups, 8 lists (B2B Users' is the general wholesale list), the account, the market.
		self.assertEqual(run.counts["would"], 19, run.text())
		self.assertFalse(run.written)
		self.assertEqual(counts(script().MAKES), before)
		text = "\n".join(run.text() + run.summary())
		self.assertIn("heading _GL Wholesale, under All Customer Groups: would be made", text)
		self.assertIn("price list _GL Wholesale (for _GL B2B Users)", text)
		self.assertIn("Dry run: 19 would be made", text)
		self.assertIn("Nothing was written.", text)
		self.assertIn("account for tax: note", text)
		# A box is shown as a person reads it on the market's form: the language by its name.
		self.assertIn("    Language: English", text)
		self.assertNotIn("Language: en\n", text + "\n")

	def test_a_real_run_makes_what_is_missing_and_nothing_else(self):
		before = counts(UNTOUCHED)
		run = self.set_up(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(run.counts["would"], 19)
		self.assertIn("Applied: 19 made", "\n".join(run.summary()))
		heading = frappe.db.get_value(
			"Customer Group", "_GL Wholesale", ["is_group", "parent_customer_group"], as_dict=True
		)
		self.assertEqual((heading.is_group, heading.parent_customer_group), (1, "All Customer Groups"))
		for group, price_list in GROUPS:
			self.assertEqual(
				frappe.db.get_value("Customer Group", group, ["is_group", "parent_customer_group"]),
				(0, "_GL Wholesale"),
			)
			self.assertEqual(
				frappe.db.get_value("Price List", price_list, ["selling", "buying", "currency", "enabled"]),
				(1, 0, erp.currency(), 1),
			)
			self.assertFalse(frappe.db.count("Item Price", {"price_list": price_list}))
		account = f"_GL Delivery Income - {erp.ABBR}"
		income = frappe.db.get_value("Company", erp.COMPANY, "default_income_account")
		self.assertEqual(
			frappe.db.get_value("Account", account, ["company", "is_group", "parent_account"]),
			(erp.COMPANY, 0, frappe.db.get_value("Account", income, "parent_account")),
		)
		market = frappe.get_doc(MARKET, "_GL Ghana")
		self.assertEqual(
			(
				market.country,
				market.currency,
				market.order_company,
				market.order_warehouse,
				market.sales_tax_template,
				market.delivery_account,
				market.tax_account,
				market.store_price_list,
				market.sale_price_list,
			),
			(
				country(),
				erp.currency(),
				erp.COMPANY,
				f"{DISPATCH} - {erp.ABBR}",
				f"{INCLUSIVE} - {erp.ABBR}",
				account,
				None,
				erp.PRICE_LIST,
				None,
			),
		)
		self.assertEqual(
			[row.warehouse for row in market.stock_warehouses],
			[f"{DISPATCH} - {erp.ABBR}", f"{SHOP_FLOOR} - {erp.ABBR}"],
		)
		self.assertEqual(counts(UNTOUCHED), before)

	def test_a_second_run_changes_nothing(self):
		self.set_up(True)
		made = {
			doctype: frappe.db.get_value(doctype, name, "modified")
			for doctype, name in (
				(MARKET, "_GL Ghana"),
				("Customer Group", "_GL VIP"),
				("Price List", "_GL Wholesale"),
				("Account", f"_GL Delivery Income - {erp.ABBR}"),
			)
		}
		again = self.set_up(True)
		self.assertTrue(again.ok, again.text())
		self.assertEqual((again.counts["would"], again.counts["refused"]), (0, 0), again.text())
		self.assertFalse(again.written)
		# The heading, 8 groups, 8 lists, the account, 3 warehouses, the template, the store's list, the market.
		self.assertTrue(
			again.summary()[0].startswith("Applied: nothing was missing; 24 already there, "), again.summary()
		)
		self.assertEqual(again.summary()[1], "Nothing needed writing.")
		for doctype, modified in made.items():
			name = {
				MARKET: "_GL Ghana",
				"Customer Group": "_GL VIP",
				"Price List": "_GL Wholesale",
				"Account": f"_GL Delivery Income - {erp.ABBR}",
			}[doctype]
			self.assertEqual(frappe.db.get_value(doctype, name, "modified"), modified)
		dry = self.set_up(False)
		self.assertEqual(dry.counts["would"], 0)

	def test_it_refuses_when_the_company_is_missing(self):
		before = counts(script().MAKES)
		run = self.set_up(True, company="_GL No Such Company")
		self.assertFalse(run.ok)
		self.assertFalse(run.written)
		self.assertEqual((run.counts["refused"], run.counts["would"]), (1, 0))
		self.assertEqual(counts(script().MAKES), before)
		text = "\n".join(run.text() + run.summary())
		self.assertIn("There is no company of that name on this site", text)
		self.assertIn("Run ERPNext's set-up first, or name the company with --company", text)
		self.assertIn("Nothing was written: 1 refused.", text)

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
		self.assertEqual(frappe.db.get_value("Price List", "_GL VIP", "currency"), other)

	def test_a_template_that_adds_tax_on_top_is_refused(self):
		run = self.set_up(True, sales_tax_template=EXCLUSIVE)
		self.assertFalse(run.ok)
		self.assertIn("It adds tax on top of the price", "\n".join(run.text()))
		self.assertFalse(frappe.db.exists(MARKET, "_GL Ghana"))

	def test_missing_warehouses_and_lists_are_refused_by_name(self):
		run = self.set_up(False, order_warehouse="_GL Nowhere", store_price_list="_GL No Such List")
		text = "\n".join(run.text())
		self.assertEqual(run.counts["refused"], 2, text)
		self.assertIn(f"warehouse for order lines _GL Nowhere - {erp.ABBR}: refused", text)
		self.assertIn("price list for the store's prices _GL No Such List: refused", text)

	def test_what_exists_is_left_as_it_is(self):
		"""A market with other boxes, a group under another heading: reported, never changed."""
		frappe.get_doc(
			{
				"doctype": "Customer Group",
				"customer_group_name": "_GL Retailer",
				"is_group": 0,
				"parent_customer_group": "All Customer Groups",
			}
		).insert()
		frappe.get_doc(
			{
				"doctype": MARKET,
				"market_name": "_GL Ghana",
				"country": country(),
				"currency": erp.currency(),
				"order_company": erp.COMPANY,
				"order_warehouse": f"{SHOP_FLOOR} - {erp.ABBR}",
			}
		).insert()
		run = self.set_up(True)
		self.assertTrue(run.ok and run.written, run.text())
		text = "\n".join(run.text())
		self.assertIn("customer group _GL Retailer: note. It is under All Customer Groups", text)
		self.assertIn(
			f"market _GL Ghana: note. Warehouse for Order Lines is {SHOP_FLOOR} - {erp.ABBR}, this "
			f"script's is {DISPATCH} - {erp.ABBR}. Left as it is",
			text,
		)
		self.assertEqual(
			frappe.db.get_value("Customer Group", "_GL Retailer", "parent_customer_group"),
			"All Customer Groups",
		)
		market = frappe.get_doc(MARKET, "_GL Ghana")
		self.assertEqual(market.order_warehouse, f"{SHOP_FLOOR} - {erp.ABBR}")
		self.assertFalse(market.sales_tax_template or market.delivery_account or market.stock_warehouses)
		# The rest was made.
		self.assertTrue(frappe.db.exists("Price List", "_GL Retailer"))

	def test_an_account_already_there_is_used_and_kept(self):
		account = erp.account("_GL Delivery Income", "Chargeable")
		run = self.set_up(True)
		self.assertTrue(run.ok, run.text())
		self.assertEqual(frappe.db.get_value(MARKET, "_GL Ghana", "delivery_account"), account)
		self.assertEqual(frappe.db.get_value("Account", account, "account_type"), "Chargeable")

	def test_a_failure_while_making_keeps_nothing(self):
		module = script()
		run = module.Run(True, echo=False)
		module.plan_setup(run, test_names())

		def cannot():
			frappe.throw("A stand-in record that cannot be made.")

		run.todo.append(("a stand-in record", cannot))
		module.finish(run, commit=False)
		self.assertFalse(run.ok or run.written)
		self.assertEqual(
			run.summary(),
			[
				"FAILED while making a stand-in record: A stand-in record that cannot be made.",
				"Nothing from this run was kept.",
			],
		)
		self.assertFalse(frappe.db.exists("Customer Group", "_GL Wholesale"))
		self.assertFalse(frappe.db.exists(MARKET, "_GL Ghana"))


class TestThePairing(base.SenderCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not SCRIPT.exists():
			raise __import__("unittest").SkipTest("dev/go_live/ghana_setup.py is not in this copy of the app")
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

	def pair(self, apply, store=None):
		return script().run_pairing(
			store or self.store.instance_name, apply=apply, commit=False, echo=False, groups=GROUPS
		)

	def rows(self):
		return {
			row.group_number: (row.customer_group, row.price_list)
			for row in frappe.get_doc(CONNECTION, self.connection).b2bking_groups
		}

	def test_a_dry_run_says_what_it_would_pair_and_writes_nothing(self):
		self.read()
		self.set_up()
		run = self.pair(False)
		self.assertTrue(run.ok, run.text())
		self.assertEqual(run.counts["would"], 3)
		self.assertEqual(set(self.rows().values()), {(None, None)})
		text = "\n".join(run.text() + run.summary())
		self.assertIn(
			"B2BKing group _GL B2B Users (49179): Customer Group _GL B2B Users, Price List _GL Wholesale: would be paired",
			text,
		)
		self.assertIn("Dry run: 3 would be paired", text)
		self.assertIn("not at this store: note. _GL Reseller, _GL Retailer", text)

	def test_the_groups_are_paired_by_name_and_no_switch_is_ticked(self):
		self.read()
		self.set_up()
		run = self.pair(True)
		self.assertTrue(run.ok and run.written, run.text())
		self.assertEqual(
			self.rows(),
			{
				49179: ("_GL B2B Users", "_GL Wholesale"),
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
		text = "\n".join(run.text() + run.summary())
		self.assertIn(
			"B2BKing group Trade customers (49300): refused. Its name is not one of the eight", text
		)
		self.assertIn("pairs it by hand on the Store Connection", text)
		self.assertIn("Nothing was written: 1 refused.", text)
		self.assertEqual(set(self.rows().values()), {(None, None)})

	def test_a_pairing_a_person_made_is_left_as_it_is(self):
		self.read({**GROUPS_AT_STORE, 49300: "Trade customers"})
		self.set_up()
		doc = frappe.get_doc(CONNECTION, self.connection)
		for row in doc.b2bking_groups:
			if row.group_number == 49300:
				row.customer_group, row.price_list = "_GL VIP", "_GL VIP"
			if row.group_number == 49242:
				row.customer_group = "_GL Retailer"
		doc.save()
		run = self.pair(True)
		self.assertTrue(run.ok and run.written, run.text())
		rows = self.rows()
		self.assertEqual(rows[49300], ("_GL VIP", "_GL VIP"))
		self.assertEqual(rows[49242], ("_GL Retailer", "_GL Wholesaler"))
		text = "\n".join(run.text())
		self.assertIn("Paired by a person with _GL VIP and _GL VIP; left as it is", text)
		self.assertIn("Its ERPNext Customer Group is _GL Retailer, not _GL Wholesaler; left as it is", text)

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
		self.assertIn("Run the set-up first", "\n".join(run.text()))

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
		"""A store that sells in another currency: its connection refuses the GHS lists."""
		self.read()
		self.set_up()
		frappe.db.set_value(CONNECTION, self.connection, "store_main_currency", second_currency())
		run = self.pair(True)
		self.assertFalse(run.ok or run.written)
		self.assertIn("FAILED while making the pairing on the Store Connection", run.summary()[0])
		self.assertIn("but the store sells in", run.summary()[0])
		self.assertEqual(set(self.rows().values()), {(None, None)})
