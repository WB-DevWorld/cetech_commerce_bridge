# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What the store app reads keeps ERPNext's boxes empty, whatever the site's or the person's defaults hold.

When a new record or table row is saved, Frappe fills each of its empty Link boxes from the site's
defaults and the person's own (`Document._set_defaults`). Selling Settings' Default Customer Group
is one of the site's defaults: the PIM session's ERPNext set-up (its step B5) sets Individual. So
every B2BKing group read from a store came in paired with Individual, and the store app took it for
a person's pairing (seen on the laptop on 5 Dec 2026). These tests set such defaults, as a site set
up for selling has them, and put them back after each test.
"""

import unittest

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests import test_intake as intake
from cetech_commerce_bridge.tests import test_orders as orders_base
from cetech_commerce_bridge.tests import test_sender as base
from cetech_commerce_bridge.tests import test_wholesale as wholesale
from cetech_commerce_bridge.tests.test_catalogue_import import product
from cetech_commerce_bridge.tests.test_wholesale import WHOLESALE_GROUP, WHOLESALE_LIST, Shop
from cetech_commerce_bridge.woocommerce import price_lines
from cetech_commerce_bridge.woocommerce.b2bking import read_groups
from cetech_commerce_bridge.woocommerce.intake import LINE as MAP_LINE
from cetech_commerce_bridge.woocommerce.intake import build_map
from cetech_commerce_bridge.woocommerce.orders import STORE_CUSTOMER

try:
	# The go-live set-up script and its tests come with round 0.13.3; without them its test is skipped.
	from cetech_commerce_bridge.tests import test_go_live_setup as go_live
except ImportError:
	go_live = None

CONNECTION = "Bridge Store Connection"
GROUP_ROW = "Bridge B2BKing Group"
# The group new customers get, as Individual on the pilot: a leaf group the tests' own selling set-up makes.
DEFAULT_GROUP = "_Bridge Customers"


def set_defaults(case, customer_group=DEFAULT_GROUP, price_list=None):
	"""Selling Settings' Default Customer Group and Default Price List, written into the site's
	defaults as Selling Settings' own save writes them, and the person's own default price list.
	All put back after the test, even when the test saved."""
	price_list = price_list or erp.PRICE_LIST
	user = frappe.session.user
	before = {
		"settings": frappe.db.get_value(
			"Selling Settings", "Selling Settings", ["customer_group", "selling_price_list"], as_dict=True
		),
		"site": {
			key: frappe.db.get_value("DefaultValue", {"parent": "__default", "defkey": key}, "defvalue")
			for key in ("customer_group", "selling_price_list")
		},
		"own": frappe.db.get_value("DefaultValue", {"parent": user, "defkey": "price_list"}, "defvalue"),
	}
	case.addCleanup(put_back, user, before)
	frappe.db.set_single_value(
		"Selling Settings", {"customer_group": customer_group, "selling_price_list": price_list}
	)
	frappe.db.set_default("customer_group", customer_group)
	frappe.db.set_default("selling_price_list", price_list)
	frappe.defaults.set_user_default("price_list", price_list, user)
	forget_new_records()


def put_back(user, before):
	frappe.db.set_single_value("Selling Settings", dict(before["settings"]))
	for key, value in before["site"].items():
		if value is None:
			frappe.defaults.clear_default(key, parent="__default")
		else:
			frappe.db.set_default(key, value)
	if before["own"] is None:
		frappe.defaults.clear_default("price_list", parent=user)
	else:
		frappe.defaults.set_user_default("price_list", before["own"], user)
	frappe.db.commit()
	frappe.clear_cache()


def forget_new_records():
	"""Frappe keeps a new record's defaults for the rest of a request; a reading is a request of its own."""
	frappe.local.new_doc_templates = {}


def rows(connection):
	return {
		row.group_number: (row.customer_group, row.price_list)
		for row in frappe.get_doc(CONNECTION, connection).b2bking_groups
	}


class TestTheGroupsRead(wholesale.WholesaleCase):
	def setUp(self):
		super().setUp()
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.set("b2bking_groups", [])
		doc.save(ignore_permissions=True)

	def test_a_group_read_from_the_store_comes_in_with_both_boxes_empty(self):
		set_defaults(self)
		# The defaults are there: a new row of the table, as Frappe makes one, would get them.
		self.assertEqual(frappe.new_doc(GROUP_ROW).customer_group, DEFAULT_GROUP)
		self.assertEqual(frappe.new_doc(GROUP_ROW).price_list, erp.PRICE_LIST)
		counts = read_groups(self.store.name, client=Shop(), commit=False)
		self.assertEqual(counts["new"], 2)
		self.assertEqual(rows(self.connection), {49179: (None, None), 49242: (None, None)})
		forget_new_records()
		counts = read_groups(
			self.store.name,
			client=Shop(groups={49179: "B2B Users", 49242: "Wholesaler", 49300: "VIP"}),
			commit=False,
		)
		self.assertEqual(counts["new"], 1)
		self.assertEqual(set(rows(self.connection).values()), {(None, None)})

	def test_a_managers_own_default_group_and_list_are_not_put_in_either(self):
		manager = make_user("rows.manager@example.com", "PIM Manager")
		for doctype, value in (("Customer Group", WHOLESALE_GROUP), ("Price List", WHOLESALE_LIST)):
			frappe.get_doc(
				{
					"doctype": "User Permission",
					"user": manager.name,
					"allow": doctype,
					"for_value": value,
					"is_default": 1,
					"apply_to_all_doctypes": 1,
				}
			).insert(ignore_permissions=True)
		self.addCleanup(frappe.clear_cache)
		frappe.set_user(manager.name)
		self.addCleanup(frappe.set_user, "Administrator")
		forget_new_records()
		self.assertEqual(frappe.new_doc(GROUP_ROW).customer_group, WHOLESALE_GROUP)
		read_groups(self.store.name, client=Shop(), commit=False)
		self.assertEqual(rows(self.connection), {49179: (None, None), 49242: (None, None)})

	def test_a_person_still_pairs_and_a_row_added_by_hand_stays_as_the_person_left_it(self):
		set_defaults(self)
		read_groups(self.store.name, client=Shop(), commit=False)
		self.pair()
		self.assertEqual(rows(self.connection)[49242], (WHOLESALE_GROUP, WHOLESALE_LIST))
		forget_new_records()
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.append("b2bking_groups", {"group_number": 49300})
		doc.save(ignore_permissions=True)
		self.assertEqual(rows(self.connection)[49300], (None, None))
		self.assertEqual(rows(self.connection)[49179], (None, None))

	def test_a_price_line_for_everyone_names_no_customer_group(self):
		set_defaults(self)
		self.assertEqual(frappe.new_doc(price_lines.LINE).customer_group, DEFAULT_GROUP)
		lines = [
			{
				"source": "B2BKing Rule",
				"agreement": "Not Compared",
				"title": "Everyone",
				"customer_group": None,
			},
			{
				"source": "B2BKing Rule",
				"agreement": "Not Compared",
				"title": "Wholesalers",
				"customer_group": WHOLESALE_GROUP,
			},
		]
		price_lines.replace_lines(self.store.name, lines)
		saved = frappe.get_all(
			price_lines.LINE,
			filters={"external_instance": self.store.name},
			fields=["title", "customer_group"],
		)
		self.assertEqual(
			{line.title: line.customer_group for line in saved},
			{"Everyone": None, "Wholesalers": WHOLESALE_GROUP},
		)


class TestThePairingAfterAReading(base.SenderCase):
	"""The go-live set-up script pairs the groups read on a site with a Default Customer Group."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if go_live is None or not go_live.SCRIPT.exists():
			raise unittest.SkipTest("dev/go_live/ghana_setup.py is not in this copy of the app")
		erp.leave_no_tax_behind(cls)
		go_live.prepare()

	def setUp(self):
		super().setUp()
		self.connection = self.connect()
		frappe.db.set_value(CONNECTION, self.connection, "store_main_currency", erp.currency())
		set_defaults(self)

	def test_the_groups_read_are_paired_by_the_script(self):
		read_groups(self.store.name, client=Shop(groups=go_live.GROUPS_AT_STORE), commit=False)
		run = go_live.script().run_setup(apply=True, commit=False, echo=False, **go_live.test_names())
		self.assertTrue(run.written, run.text())
		frappe.db.set_value(CONNECTION, self.connection, "market", "_GL Ghana")
		run = go_live.script().run_pairing(
			self.store.instance_name,
			apply=True,
			commit=False,
			echo=False,
			groups=go_live.GROUPS,
			market="_GL Ghana",
			currency=erp.currency(),
		)
		self.assertTrue(run.ok and run.written, "\n".join(run.text()))
		self.assertEqual(
			rows(self.connection),
			{
				49179: ("_GL B2B Users", "_GL B2B Users"),
				49215: ("_GL Distributor", "_GL Distributor"),
				49242: ("_GL Wholesaler", "_GL Wholesaler"),
			},
		)


class TestCustomersGroupsWithDefaults(orders_base.OrdersCase):
	"""Set Customers' Groups from the Store, on a site whose new customers are filed in a group."""

	wholesale_order = wholesale.TestCustomersGroups.wholesale_order
	made = wholesale.TestCustomersGroups.made

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		wholesale.wholesale_setup()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		set_defaults(self)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.append(
			"b2bking_groups",
			{
				"group_number": 49242,
				"group_name": "Wholesaler",
				"at_store": 1,
				"customer_group": WHOLESALE_GROUP,
			},
		)
		doc.read_customer_groups = 1
		doc.save(ignore_permissions=True)
		forget_new_records()
		# B2B Users comes in from the store, and no person pairs it.
		read_groups(self.store, client=Shop(), commit=False)

	def note(self, customer_id):
		return frappe.db.get_value(
			STORE_CUSTOMER, {"external_instance": self.store, "store_customer_id": customer_id}, "group_note"
		)

	def test_a_group_no_person_paired_moves_no_one_into_the_new_customers_group(self):
		customer = self.made(self.wholesale_order(7201, email="trade@example.com", customer_id=91))
		self.assertEqual(frappe.db.get_value("Customer", customer, "customer_group"), WHOLESALE_GROUP)
		again = self.made(
			self.wholesale_order(7202, group="49179", email="trade@example.com", customer_id=91)
		)
		self.assertEqual(again, customer)
		self.assertEqual(frappe.db.get_value("Customer", customer, "customer_group"), WHOLESALE_GROUP)
		self.assertIn("has no ERPNext Customer Group", self.note("91"))

	def test_a_new_customer_in_such_a_group_is_not_said_to_be_put_there_by_the_store(self):
		customer = self.made(
			self.wholesale_order(7203, group="49179", email="new@example.com", customer_id=92)
		)
		# A new customer gets the group of Selling Settings, as every customer the store app makes.
		self.assertEqual(frappe.db.get_value("Customer", customer, "customer_group"), DEFAULT_GROUP)
		note = self.note("92")
		self.assertIn("has no ERPNext Customer Group", note)
		self.assertNotIn("as the store's B2BKing group", note)


class TestTheMap(intake.IntakeCase):
	"""What a store's category or brand becomes in the PIM is a PIM Manager's choice."""

	def test_a_new_map_line_is_not_given_the_persons_only_family_or_brand(self):
		self.shop(
			product(
				1,
				categories=[{"id": 32, "name": "Garden &amp; Outdoor"}],
				brands=[{"id": 8, "name": "Other Make"}],
			)
		)
		manager = make_user("rows.map.manager@example.com", "PIM Manager")
		# One User Permission for a kind of record is the default for every box of that kind.
		for doctype, value in (("PIM Product Family", self.family), ("Brand", intake.brand("_Rows Make"))):
			frappe.get_doc(
				{"doctype": "User Permission", "user": manager.name, "allow": doctype, "for_value": value}
			).insert(ignore_permissions=True)
		self.addCleanup(frappe.clear_cache)
		frappe.set_user(manager.name)
		self.addCleanup(frappe.set_user, "Administrator")
		forget_new_records()
		self.assertEqual(frappe.new_doc(MAP_LINE).brand, "_Rows Make")
		build_map(self.store)
		self.assertEqual(
			frappe.db.get_value(MAP_LINE, f"{self.store}-c-32", ["state", "pim_family"]), ("To Map", None)
		)
		self.assertEqual(
			frappe.db.get_value(MAP_LINE, f"{self.store}-b-8", ["state", "brand"]), ("To Map", None)
		)
