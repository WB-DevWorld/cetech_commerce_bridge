# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The short-lived links through which a store fetches a product picture from this site."""

import time

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_media_asset, make_private_file

from cetech_commerce_bridge.woocommerce.picture_links import (
	LIFETIME_SECONDS,
	PictureLink,
	make_link,
	read_picture,
)

PNG = b"\x89PNG\r\n\x1a\nlink-test"


class TestPictureLinks(PIMTestCase):
	def setUp(self):
		super().setUp()
		file = make_private_file("link test drill.png", content=PNG)
		self.asset = make_media_asset("link_drill", "Drill", file=file.name).name

	def path_of(self, link):
		return link.split("://", 1)[1].split("/", 1)[1]

	def test_a_link_opens_its_picture_and_ends_in_its_file_name(self):
		link = make_link(self.asset)
		self.assertIn("/bridge-picture/link_drill/", link)
		self.assertTrue(link.endswith("/link-test-drill.png"), link)
		content, mimetype, _name = read_picture(self.path_of(link))
		self.assertEqual((content, mimetype), (PNG, "image/png"))
		response = PictureLink(self.path_of(link)).render()
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.get_data(), PNG)
		self.assertEqual(response.headers["Cache-Control"], "no-store")
		self.assertIn("noindex", response.headers["X-Robots-Tag"])

	def test_a_link_stops_after_thirty_minutes(self):
		now = int(time.time())
		path = self.path_of(make_link(self.asset, now=now))
		self.assertIsNotNone(read_picture(path, now=now + LIFETIME_SECONDS - 1)[0])
		self.assertIsNone(read_picture(path, now=now + LIFETIME_SECONDS + 1)[0])

	def test_a_changed_or_made_up_link_opens_nothing(self):
		path = self.path_of(make_link(self.asset))
		prefix, asset, until, seal, name = path.split("/")
		for wrong in (
			f"{prefix}/{asset}/{int(until) + 600}/{seal}/{name}",
			f"{prefix}/{asset}/{until}/{'0' * 40}/{name}",
			f"{prefix}/other_asset/{until}/{seal}/{name}",
			f"{prefix}/{asset}/{until}/{seal}/other.png",
			f"{prefix}/{asset}/{until}/{seal}",
			prefix,
		):
			self.assertIsNone(read_picture(wrong)[0], wrong)
			self.assertEqual(PictureLink(wrong).render().status_code, 404, wrong)

	def test_only_an_enabled_picture_can_be_linked(self):
		path = self.path_of(make_link(self.asset))
		frappe.db.set_value("PIM Media Asset", self.asset, "enabled", 0)
		self.assertIsNone(read_picture(path)[0])
		with self.assertRaises(frappe.ValidationError):
			make_link(self.asset)
		document = make_media_asset(
			"link_manual",
			"Manual",
			kind="Document",
			file=make_private_file("manual.txt", content=b"A manual.").name,
		).name
		with self.assertRaises(frappe.ValidationError):
			make_link(document)

	def test_the_address_is_this_apps_alone(self):
		self.assertTrue(PictureLink("bridge-picture/a/b/c/d.png").can_render())
		self.assertFalse(PictureLink("bridge-pictures").can_render())
		self.assertFalse(PictureLink("products/drill").can_render())
