# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Delivery HQ, first part: master sets in the contract's shape, the charge check, and that nothing is wired."""

import re
from pathlib import Path

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_item, make_user
from frappe.utils import add_days, getdate, nowdate

from cetech_commerce_bridge import hooks
from cetech_commerce_bridge.delivery_hq import SETTINGS, masters, quote_check
from cetech_commerce_bridge.delivery_hq.preview import preview_masters
from cetech_commerce_bridge.tests.erp import COMPANY, test_company, warehouse


def _list(*rows):
	settings = frappe.get_single(SETTINGS)
	settings.set("origins", [])
	for row in rows:
		settings.append("origins", row)
	settings.save()
	return settings


RECORD = {"snapshot": {"currency_code": "XTS", "package_total_delivery_amount": "10.0000"}}


class TestWeightAndMoney(PIMTestCase):
	def test_weights_become_kilograms(self):
		self.assertEqual(masters.weight_in_kg(2, "Kg"), 2.0)
		self.assertEqual(masters.weight_in_kg(1500, "Gram"), 1.5)
		self.assertEqual(masters.weight_in_kg(10, "Pound"), 4.536)
		self.assertIsNone(masters.weight_in_kg(3, "Nos"))
		self.assertIsNone(masters.weight_in_kg(0, "Kg"))
		self.assertIsNone(masters.weight_in_kg(2, None))

	def test_money_text_has_the_currencys_minor_digits(self):
		self.assertEqual(quote_check.amount_text("30", "GHS"), "30.00")
		self.assertEqual(quote_check.amount_text("12.345", "XTS"), "12.35")
		self.assertEqual(quote_check.amount_text("100.4", "XOF"), "100")
		self.assertEqual(quote_check.amount_text("abc", "GHS"), "")


class TestChargeCheck(PIMTestCase):
	def test_the_same_amount_matches(self):
		self.assertEqual(quote_check.compare("10", "XTS", RECORD), [])
		self.assertEqual(quote_check.compare(10.0, "xts", RECORD["snapshot"]), [])

	def test_a_lower_charge_is_an_amount_mismatch(self):
		self.assertEqual(quote_check.compare("5.00", "XTS", RECORD), ["amount_differs"])

	def test_another_currency_is_a_currency_mismatch(self):
		self.assertEqual(quote_check.compare("10", "GHS", RECORD), ["currency_differs"])

	def test_no_record_is_an_unknown_quote(self):
		self.assertEqual(quote_check.compare("10", "XTS", None), ["quote_unknown"])

	def test_a_record_with_no_amount_never_matches(self):
		self.assertEqual(quote_check.compare("0", "XTS", {"currency_code": "XTS"}), ["amount_differs"])


class TestMasters(PIMTestCase):
	def setUp(self):
		super().setUp()
		test_company()
		self.shelf = warehouse("HQ Shelf")
		self.store = warehouse("HQ Store")

	def test_the_switch_starts_off_and_an_empty_list_sends_no_places(self):
		self.assertEqual(frappe.get_single(SETTINGS).enabled, 0)
		_list()
		self.assertEqual(masters.build("origins")["items"], [])
		self.assertEqual(masters.build("holidays")["items"], [])

	def test_listed_warehouses_become_origins_and_only_ticked_ones_pickup_points(self):
		_list(
			{
				"warehouse": self.shelf,
				"is_pickup_point": 1,
				"opening_hours": "Mo-Sa 08:30-17:00",
				"latitude": 5.6,
				"longitude": -0.1,
			},
			{"warehouse": self.store},
		)
		origins = masters.build("origins")
		self.assertEqual(origins["source"], "erpnext")
		self.assertRegex(origins["generated_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")
		self.assertEqual([o["id"] for o in origins["items"]], [self.shelf, self.store])
		first = origins["items"][0]
		self.assertEqual(first["company"], COMPANY)
		self.assertTrue(first["is_pickup_point"])
		self.assertEqual(first["opening_hours"], "Mo-Sa 08:30-17:00")
		self.assertEqual((first["latitude"], first["longitude"]), (5.6, -0.1))
		self.assertNotIn("latitude", origins["items"][1])
		self.assertEqual([p["id"] for p in masters.build("pickup_points")["items"]], [self.shelf])

	def test_a_warehouse_twice_or_a_wrong_point_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			_list({"warehouse": self.shelf}, {"warehouse": self.shelf})
		with self.assertRaises(frappe.ValidationError):
			_list({"warehouse": self.shelf, "latitude": 95})

	def test_holidays_from_today_of_each_listed_companys_list(self):
		name = "_Bridge HQ Holidays"
		if not frappe.db.exists("Holiday List", name):
			frappe.get_doc(
				{
					"doctype": "Holiday List",
					"holiday_list_name": name,
					"from_date": add_days(nowdate(), -30),
					"to_date": add_days(nowdate(), 300),
					"holidays": [
						{"holiday_date": add_days(nowdate(), -3), "description": "Gone"},
						{"holiday_date": add_days(nowdate(), 3), "description": "<b>Coming</b>"},
					],
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Company", COMPANY, "default_holiday_list", name)
		_list({"warehouse": self.shelf}, {"warehouse": self.store})
		days = masters.build("holidays")["items"]
		self.assertEqual(
			days,
			[{"holiday_list": name, "date": str(getdate(add_days(nowdate(), 3))), "description": "Coming"}],
		)

	def test_products_carry_their_code_and_weight_in_kilograms_only(self):
		make_item(
			"_HQ-HEAVY", weight_per_unit=1500, weight_uom="Gram" if frappe.db.exists("UOM", "Gram") else None
		)
		make_item("_HQ-NOWEIGHT")
		products = {p["product_code"]: p for p in masters.build("products")["items"]}
		self.assertEqual(products["_HQ-NOWEIGHT"], {"product_code": "_HQ-NOWEIGHT"})
		if frappe.db.exists("UOM", "Gram"):
			self.assertEqual(products["_HQ-HEAVY"]["packed_weight_kg"], 1.5)
		self.assertTrue(all("price" not in p and "rate" not in p for p in products.values()))

	def test_an_unknown_kind_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			masters.build("prices")


class TestPreview(PIMTestCase):
	def test_only_a_system_manager_may_look_and_products_are_cut_to_twenty(self):
		for number in range(25):
			make_item(f"_HQ-P{number:02d}")
		answer = preview_masters("products")
		self.assertEqual(len(answer["items"]), 20)
		self.assertIn("preview_note", answer)
		make_user("hq-viewer@example.com", "PIM Manager")
		frappe.set_user("hq-viewer@example.com")
		with self.assertRaises(frappe.PermissionError):
			preview_masters("origins")


class TestNothingIsWired(PIMTestCase):
	def test_no_hook_job_or_other_part_of_the_app_calls_delivery_hq(self):
		"""With the switch off nothing changes: in this version nothing outside the folder uses it."""
		root = Path(__file__).resolve().parents[1]
		self.assertNotIn("delivery_hq", Path(hooks.__file__).read_text(encoding="utf-8"))
		for path in root.rglob("*.py"):
			parts = path.relative_to(root).parts
			if parts[0] in ("delivery_hq", "tests") or "delivery_hq_settings" in parts:
				continue
			self.assertNotRegex(path.read_text(encoding="utf-8"), r"delivery_hq\b", str(path))

	def test_the_folder_reaches_no_one(self):
		root = Path(__file__).resolve().parents[1] / "delivery_hq"
		for path in root.rglob("*.py"):
			text = path.read_text(encoding="utf-8")
			self.assertNotRegex(
				text, r"(?m)^\s*(import|from)\s+(requests|httpx|urllib\.request|aiohttp)\b", path.name
			)
			self.assertNotRegex(text, re.compile(r"frappe\.(enqueue|sendmail)\b"), path.name)
			self.assertNotIn("set_value(", text, path.name)
