# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Packed sizes and weights to a WooCommerce shop (package_sizes.py). Off, nothing is any different."""

import json

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import ensure_measured_uom

from cetech_commerce_bridge.package_sizes import GRAMS, in_unit, package_of
from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import test_sender
from cetech_commerce_bridge.tests.test_sender import CONNECTION, Answer, SenderCase
from cetech_commerce_bridge.woocommerce.publishing import send_to_store

DOCUMENT = {"name": "Sender Hammer", "sku": "CT-900001", "type": "simple", "images": []}
PACKAGE = {"weight_g": 2500, "length_mm": 305, "width_mm": 200, "height_mm": 50}


class TestUnits(SenderCase):
	def test_what_staff_entered_in_grams_and_millimetres(self):
		pack = {
			"gross_weight": 2.5,
			"weight_uom": "Kg",
			"package_length": 12,
			"package_width": "10",
			"package_height": 0,
			"dimension_uom": "Inch",
		}
		self.assertEqual(
			package_of({"logistics": {"offer": pack}}),
			{"weight_g": 2500, "length_mm": 304.8, "width_mm": 254},
		)

	def test_nothing_entered_or_an_unknown_unit_is_left_out(self):
		self.assertEqual(package_of({}), {})
		self.assertEqual(package_of({"logistics": {"offer": None}}), {})
		self.assertEqual(package_of({"logistics": {"offer": {"gross_weight": 3, "weight_uom": "Box"}}}), {})
		self.assertIsNone(in_unit(5, GRAMS, None))


class TestAtTheShop(SenderCase):
	def units(self, weight="kg", size="cm"):
		real = self.shop.get
		given = {
			"settings/products/woocommerce_weight_unit": weight,
			"settings/products/woocommerce_dimension_unit": size,
		}

		def get(url, params=None, **kwargs):
			path = url.split("/wp-json/wc/v3/", 1)[1]
			if path in given:
				return Answer(200, {"value": given[path]}) if given[path] else Answer(403, {"code": "no"})
			return real(url, params, **kwargs)

		from unittest.mock import patch

		from cetech_commerce_bridge.tests.test_sender import GET

		patcher = patch(GET, side_effect=get)
		patcher.start()
		self.addCleanup(patcher.stop)

	def send(self, package):
		self.connect()
		document = {**DOCUMENT, **({"pim_package": package} if package else {})}
		name = self.product_change(self.model().name, document=document)
		self.assertEqual(process_change(name, commit=False), "sent")
		return name, self.shop.writes[-1][2]

	def test_they_go_in_the_shop_s_own_units(self):
		self.units()
		_name, body = self.send(PACKAGE)
		self.assertEqual(body["weight"], "2.5")
		self.assertEqual(body["dimensions"], {"length": "30.5", "width": "20", "height": "5"})
		self.assertNotIn("pim_package", body)

	def test_only_what_is_known_goes(self):
		self.units(weight="lbs", size="in")
		_name, body = self.send({"weight_g": 1000})
		self.assertEqual(body["weight"], "2.2046")
		self.assertNotIn("dimensions", body)

	def test_a_shop_that_does_not_say_its_units_gets_the_product_without_them(self):
		self.units(weight=None)
		name, body = self.send(PACKAGE)
		self.assertNotIn("weight", body)
		self.assertNotIn("dimensions", body)
		self.assertNotIn("pim_package", body)
		self.assertIn("packed size and weight were left out", self.attempt(name).error_message or "")

	def test_a_product_without_them_asks_the_shop_nothing_more(self):
		_name, body = self.send(None)
		self.assertNotIn("weight", body)
		self.assertFalse([path for path, _params in self.shop.reads if path.startswith("settings")])


class TestTheBox(PIMTestCase):
	"""Off: exactly the change of before. On: what is sold carries its pack."""

	# The helpers of the button's own tests, without their tests.
	for name in ("_catalogue", "_approved", "_act", "_profile", "ready"):
		locals()[name] = getattr(test_sender.TestSendToTheStore, name)
	del name

	def setUp(self):
		super().setUp()
		# As ERPNext files them on every site its setup wizard has run on. A bare test site has none.
		ensure_measured_uom("Centimeter", "Length")
		ensure_measured_uom("Kg", "Mass")

	def listed(self, code, on):
		built, profile = self.ready(code)
		address = "https://shop.example.com/"
		frappe.db.set_value("PIM External Instance", built["instance"].name, "base_url", address)
		frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": built["instance"].name,
				"key_access": "Read Only",
				**({"send_package_sizes": 1} if on else {}),
			}
		).insert(ignore_permissions=True)
		change = send_to_store(profile.name)["changes"][0]
		return json.loads(frappe.db.get_value(CHANGE, change, "payload"))["document"]

	def _approve(self, doc, *args):
		if doc.doctype == "PIM Listing":
			frappe.get_doc(
				{
					"doctype": "PIM Offer Logistics",
					"sellable_offer": doc.sellable_offer,
					"gross_weight": 4,
					"weight_uom": "Kg",
					"package_length": 40,
					"package_width": 30,
					"package_height": 20,
					"dimension_uom": "Centimeter",
				}
			).insert(ignore_permissions=True)
		return test_sender.TestSendToTheStore._approve(self, doc, *args)

	def test_off_nothing_is_named(self):
		self.assertNotIn("pim_package", self.listed("sizeoff", False))

	def test_on_the_pack_of_what_is_sold_goes_with_it(self):
		self.assertEqual(
			self.listed("sizeon", True)["pim_package"],
			{"weight_g": 4000, "length_mm": 400, "width_mm": 300, "height_mm": 200},
		)
