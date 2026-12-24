# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Delivery HQ, first part: master sets in the contract's shape, the charge check, and that nothing is wired."""

import re
from pathlib import Path
from unittest.mock import patch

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


def _weighs(grams):
	return {"offer": {"gross_weight": grams, "weight_uom": "Gram"}}


class TestMoney(PIMTestCase):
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

	def test_no_record_is_named_by_the_bridges_own_word(self):
		self.assertEqual(quote_check.compare("10", "XTS", None), ["record_missing"])

	def test_a_quote_not_fully_priced_says_so_even_when_the_amount_matches(self):
		record = {"snapshot": {**RECORD["snapshot"], "quote_status": "partly_priced"}}
		self.assertEqual(quote_check.compare("10", "XTS", record), ["not_fully_priced"])
		priced = {"snapshot": {**RECORD["snapshot"], "quote_status": "priced"}}
		self.assertEqual(quote_check.compare("10", "XTS", priced), [])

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
		self.assertRegex(origins["generated_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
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

	def test_a_products_facts_come_from_its_sealed_copy_and_only_what_is_known(self):
		sealed = {
			"logistics": {
				"offer": {
					"gross_weight": "1500",
					"weight_uom": "Gram",
					"package_length": "30",
					"package_width": "20",
					"package_height": None,
					"dimension_uom": "cm",
				},
				"handling": {
					"logistics_profile": "Bulky Truck Load",
					"contains_battery": True,
					"flammable": False,
					"fragile": True,
				},
			}
		}
		self.assertEqual(
			masters.product_facts("_HQ-ONE", sealed),
			{
				"product_code": "_HQ-ONE",
				"packed_weight_kg": 1.5,
				"packed_length_cm": 30.0,
				"packed_width_cm": 20.0,
				"delivery_class": "bulky_truck_load",
				"flags": ["battery", "fragile"],
			},
		)
		self.assertEqual(masters.product_facts("_HQ-NONE", {}), {"product_code": "_HQ-NONE"})

	def test_a_pack_no_rider_brings_is_for_collection_only(self):
		sealed = {
			"logistics": {
				"offer": {"fulfillment_class": "Pickup Only"},
				"handling": {"logistics_profile": "Bulky Truck Load"},
			}
		}
		self.assertEqual(masters.product_facts("_HQ-HEAVY", sealed)["delivery_class"], "collection_only")

	def test_a_piece_and_a_box_are_told_apart(self):
		rows = [frappe._dict(name=name, item_code="_HQ-SCREW") for name in ("one", "box", "one-again")]
		sealed = {
			"one": {"identity": {"store_sku": "SCREW"}, "logistics": _weighs("5")},
			"box": {"identity": {"store_sku": "SCREW-100"}, "logistics": _weighs("500")},
			"one-again": {"identity": {"store_sku": "SCREW"}, "logistics": _weighs("7")},
		}
		with (
			patch.object(masters, "_rows", return_value=[]),
			patch.object(masters.frappe, "get_all", return_value=rows),
			patch.object(masters, "_sealed", side_effect=sealed.get),
		):
			told = masters.build("products")["items"]
		self.assertEqual(
			told,
			[
				{"product_code": "SCREW", "packed_weight_kg": 0.005},
				{"product_code": "SCREW-100", "packed_weight_kg": 0.5},
			],
		)

	def test_origin_is_the_items_default_warehouse_when_it_is_listed(self):
		item = make_item("_HQ-ORIGIN")
		item.append("item_defaults", {"company": COMPANY, "default_warehouse": self.store})
		item.save()
		self.assertEqual(masters.product_facts("_HQ-ORIGIN", {}, {self.store})["origin_id"], self.store)
		self.assertNotIn("origin_id", masters.product_facts("_HQ-ORIGIN", {}, {self.shelf}))

	def test_an_item_without_an_approved_listing_is_not_sent(self):
		make_item("_HQ-UNLISTED")
		codes = [p["product_code"] for p in masters.build("products")["items"]]
		self.assertNotIn("_HQ-UNLISTED", codes)
		self.assertTrue(all("price" not in p and "rate" not in p for p in masters.build("products")["items"]))

	def test_an_unknown_kind_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			masters.build("prices")


class TestPreview(PIMTestCase):
	def test_only_a_system_manager_may_look_and_products_are_cut_to_twenty(self):
		answer = preview_masters("products")
		self.assertLessEqual(len(answer["items"]), 20)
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
