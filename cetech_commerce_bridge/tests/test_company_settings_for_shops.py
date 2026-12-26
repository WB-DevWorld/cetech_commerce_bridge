# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a shop that follows ERPNext is given (`company_settings/for_shops.py`): the finished result of
the company's delivery days and times for that shop, and the door a WooCommerce shop reads it at.

The owner, 26 Dec 2026: for a shop connected to ERPNext the ERPNext admins have the final say."""

import re
from datetime import UTC, datetime, timezone

import frappe
from cetech_pim.tests.factories import make_instance, make_system, make_user
from frappe.utils import add_days, get_system_timezone, getdate, nowdate

from cetech_commerce_bridge.company_settings import COUNTRY, LOCATION, RECORD, STOREFRONT, for_shops, page
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_company_settings import (
	DAYS,
	NEXT_DAY,
	SAME_DAY,
	SettingsCase,
	holiday_list,
	settings,
)
from cetech_commerce_bridge.tests.test_medusa import SECOND, SECOND_ABBR

CONNECTION = "Bridge Store Connection"
USUAL = {
	"closed_weekdays": ["sunday"],
	"closed": [],
	"open": [],
	"same_day": {"order_by": "15:00", "free_before": "13:00", "counted_from": "payment", "included": False},
	"next_day": {"order_by": "17:00", "counted_from": "payment", "included": True},
}


def as_user(user, work, *args, **kwargs):
	frappe.set_user(user if isinstance(user, str) else user.name)
	try:
		return work(*args, **kwargs)
	finally:
		frappe.set_user("Administrator")


def soon(days):
	return str(add_days(nowdate(), days))


class ShopsCase(SettingsCase):
	def setUp(self):
		super().setUp()
		for_shops.ensure_role()
		self.store = self.shop("days_store", "Days Store")
		self.reader = self.login("days-shop@example.test")

	def shop(self, code, name, **more):
		"""A WooCommerce shop that sells as the web storefront, from the branch."""
		system = make_system(f"{code}_system", f"{name} System")
		store = make_instance(code, name, system.name, base_url=f"https://{code}.example.test").name
		frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": store,
				"order_company": erp.COMPANY,
				"order_warehouse": self.branch,
				"sales_channel": self.web,
				**more,
			}
		).insert(ignore_permissions=True)
		return store

	def login(self, email, role=for_shops.ROLE):
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "Shop", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
		user.add_roles(role)
		return user

	def switch_on(self, store=None, reader=None):
		doc = frappe.get_doc(CONNECTION, store or self.store)
		doc.update({for_shops.SWITCH: 1, for_shops.LOGIN: (reader or self.reader).name})
		doc.save(ignore_permissions=True)
		return doc

	def given(self, store=None):
		[found] = for_shops.for_store(store or self.store)
		return found


class TestWhatAShopIsGiven(ShopsCase):
	def test_with_nothing_written_a_shop_is_given_the_usual_values(self):
		found = for_shops.for_store(self.store, now=datetime(2026, 12, 26, 18, 40, 5, 123456, tzinfo=UTC))
		[found] = found
		self.assertEqual(
			(found["version"], found["company"], found["shop"], found["as_of"]),
			(1, erp.COMPANY, self.store, "2026-12-26T18:40:05Z"),
		)
		self.assertEqual(sorted(found["channels"]), ["*", self.store])
		for key in ("*", self.store):
			self.assertEqual(found["channels"][key], {"timezone": get_system_timezone(), **USUAL}, key)
		# The moment is said in UTC, to the second, when nobody names it.
		self.assertTrue(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", self.given()["as_of"]))

	def test_a_shop_s_entry_is_whole_and_already_holds_the_company_s_values(self):
		settings(values={SAME_DAY: "14:00"})
		settings(STOREFRONT, self.web, values={NEXT_DAY: "16:00", DAYS: "Mon, Tue, Wed, Thu, Fri"})
		found = self.given()["channels"]
		every, own = found["*"], found[self.store]
		self.assertEqual((every["same_day"]["order_by"], every["next_day"]["order_by"]), ("14:00", "17:00"))
		self.assertEqual(every["closed_weekdays"], ["sunday"])
		# The shop never joins its entry with "*": the company's 2 pm is in it.
		self.assertEqual((own["same_day"]["order_by"], own["next_day"]["order_by"]), ("14:00", "16:00"))
		self.assertEqual(own["same_day"]["free_before"], "13:00")
		self.assertEqual(own["closed_weekdays"], ["saturday", "sunday"])

	def test_the_days_of_the_week_of_the_place_the_goods_leave_from_count_too(self):
		# The storefront delivers every day; its goods leave from a branch that works Monday to Friday.
		settings(STOREFRONT, self.web, values={DAYS: "Mon, Tue, Wed, Thu, Fri, Sat, Sun"})
		settings(LOCATION, self.branch, values={DAYS: "Mon, Tue, Wed, Thu, Fri"})
		found = self.given()["channels"]
		self.assertEqual(found[self.store]["closed_weekdays"], ["saturday", "sunday"])
		self.assertEqual(found["*"]["closed_weekdays"], ["sunday"])

	def test_closed_days_are_final_and_the_days_erpnext_keeps_open_are_named(self):
		holiday, kept, stock_count, branch_day, far = soon(10), soon(12), soon(20), soon(25), soon(70)
		holiday_list("_Bridge Shops Holidays", {holiday: "A holiday", kept: "A staff day", far: "Far away"})
		settings(days={kept: "Open"})
		settings(STOREFRONT, self.web, days={stock_count: "Closed"})
		settings(LOCATION, self.branch, days={branch_day: "Closed"})
		found = self.given()["channels"]
		self.assertEqual(found["*"]["closed"], [{"date": holiday, "name": "A holiday"}])
		self.assertEqual(found["*"]["open"], [{"date": kept, "name": f"Open on {kept}"}])
		own = found[self.store]
		self.assertEqual(
			own["closed"],
			[
				{"date": holiday, "name": "A holiday"},
				{"date": stock_count, "name": f"Closed on {stock_count}"},
				{"date": branch_day, "name": f"Closed on {branch_day}"},
			],
		)
		self.assertEqual(own["open"], [{"date": kept, "name": f"Open on {kept}"}])
		# Today and sixty days after it: the day seventy days away is not in it yet.
		self.assertNotIn(far, [day["date"] for day in own["closed"]])

	def test_a_day_opened_on_a_day_of_the_week_without_delivery_is_in_open(self):
		today = getdate(nowdate())
		sunday = str(add_days(today, (6 - today.weekday()) % 7 or 7))
		# Written without a note: the day is given a plain name.
		doc = frappe.new_doc(RECORD)
		doc.update({"company": self.company, "level": STOREFRONT, "storefront": self.web})
		doc.append("closed_days", {"day": sunday, "what": "Open"})
		doc.insert(ignore_permissions=True)
		found = self.given()["channels"]
		self.assertEqual(found[self.store]["open"], [{"date": sunday, "name": "Delivery on this day"}])
		self.assertEqual(found[self.store]["closed_weekdays"], ["sunday"])
		self.assertEqual(found["*"]["open"], [])

	def test_a_day_closed_where_the_goods_leave_from_is_closed_though_the_storefront_opens_it(self):
		day = soon(9)
		settings(STOREFRONT, self.web, days={day: "Open"})
		settings(LOCATION, self.branch, days={day: "Closed"})
		own = self.given()["channels"][self.store]
		self.assertEqual(own["closed"], [{"date": day, "name": f"Closed on {day}"}])
		self.assertEqual(own["open"], [])

	def test_a_country_is_named_only_where_something_differs_for_it(self):
		self.assertNotIn("countries", self.given()["channels"][self.store])
		settings(COUNTRY, "Togo", values={NEXT_DAY: "12:00"})
		# An exception that changes nothing for this shop adds no country.
		settings(COUNTRY, "Benin", values={NEXT_DAY: "17:00"})
		found = self.given()["channels"]
		for key in ("*", self.store):
			self.assertEqual(sorted(found[key]["countries"]), ["TG"], key)
			there = found[key]["countries"]["TG"]
			self.assertEqual(
				(there["next_day"]["order_by"], there["same_day"]["order_by"]), ("12:00", "15:00")
			)
			self.assertNotIn("countries", there)
			self.assertEqual(found[key]["next_day"]["order_by"], "17:00")

	def test_a_store_without_a_company_has_no_document(self):
		system = make_system("days_bare_system", "Days Bare System")
		bare = make_instance("days_bare", "Days Bare", system.name, base_url="https://bare.example.test").name
		frappe.get_doc({"doctype": CONNECTION, "external_instance": bare}).insert(ignore_permissions=True)
		self.assertEqual(for_shops.for_store(bare), [])
		self.assertEqual(for_shops.for_store("no such store"), [])


class TestAMedusaStore(ShopsCase):
	"""One Medusa store holds several shops and is paid for several companies: one document for each
	company, one entry for each Medusa sales channel. They are sent (`test_medusa_delivery_settings`)."""

	FIRST, OTHER = "sc_DAYS_FIRST", "sc_DAYS_OTHER"

	def setUp(self):
		super().setUp()
		# The kind of a store is its External System, so this one is the Medusa system itself.
		system = frappe.db.get_value("PIM External System", {"system_code": "medusa"}, "name")
		self.medusa = make_instance(
			"days_medusa",
			"Days Medusa",
			system or make_system("medusa", "Medusa").name,
			base_url="https://medusa.example.test",
		).name
		self.connection = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": self.medusa,
				"order_company": erp.COMPANY,
				"order_warehouse": self.branch,
				"sales_channel": self.web,
				"medusa_channels": [
					{"medusa_sales_channel": self.FIRST, "sales_channel": self.web},
					{"medusa_sales_channel": self.OTHER, "sales_channel": self.app},
				],
			}
		).insert(ignore_permissions=True)

	def test_each_medusa_sales_channel_has_its_own_entry(self):
		settings(STOREFRONT, self.app, values={NEXT_DAY: "16:00"})
		[found] = for_shops.for_store(self.medusa)
		self.assertEqual(found["company"], erp.COMPANY)
		self.assertNotIn("shop", found)
		self.assertEqual(sorted(found["channels"]), ["*", self.FIRST, self.OTHER])
		self.assertEqual(found["channels"][self.FIRST]["next_day"]["order_by"], "17:00")
		self.assertEqual(found["channels"][self.OTHER]["next_day"]["order_by"], "16:00")

	def test_each_company_that_sells_in_the_store_has_its_own_document(self):
		theirs = f"Days Other - {SECOND_ABBR}"
		if not frappe.db.exists("Warehouse", theirs):
			frappe.get_doc(
				{"doctype": "Warehouse", "warehouse_name": "Days Other", "company": SECOND}
			).insert(ignore_permissions=True)
		day = soon(8)
		settings(LOCATION, theirs, days={day: "Closed"}, company=SECOND)
		settings(values={SAME_DAY: "14:00"})
		self.connection.reload()
		self.connection.several_sellers = 1
		self.connection.set(
			"medusa_sellers",
			[
				{"medusa_sales_channel": self.FIRST, "company": erp.COMPANY, "warehouse": self.branch},
				{"medusa_sales_channel": self.FIRST, "company": SECOND, "warehouse": theirs},
			],
		)
		# The lines alone are what is read here; what else the switch asks for is tested with it.
		self.connection.flags.ignore_validate = True
		self.connection.flags.ignore_mandatory = True
		self.connection.save(ignore_permissions=True)
		ours, other = for_shops.for_store(self.medusa)
		self.assertEqual((ours["company"], other["company"]), tuple(sorted([erp.COMPANY, SECOND])))
		if ours["company"] != erp.COMPANY:
			ours, other = other, ours
		self.assertEqual(sorted(ours["channels"]), ["*", self.FIRST])
		self.assertEqual(ours["channels"][self.FIRST]["same_day"]["order_by"], "14:00")
		# The other company's own warehouse is closed that day, and its own times are the usual ones.
		self.assertEqual(other["channels"][self.FIRST]["closed"], [{"date": day, "name": f"Closed on {day}"}])
		self.assertEqual(other["channels"][self.FIRST]["same_day"]["order_by"], "15:00")
		self.assertEqual(other["channels"]["*"]["closed"], [])

	def test_a_medusa_store_cannot_be_given_the_door(self):
		self.connection.update({for_shops.SWITCH: 1, for_shops.LOGIN: self.reader.name})
		with self.assertRaises(frappe.ValidationError) as refused:
			self.connection.save(ignore_permissions=True)
		self.assertIn(
			"A Medusa store does not read the company's delivery days and times", str(refused.exception)
		)


class TestTheDoor(ShopsCase):
	def test_it_is_shut_until_the_box_is_ticked(self):
		with self.assertRaises(frappe.PermissionError) as refused:
			as_user(self.reader, for_shops.read)
		self.assertIn("not switched on for this shop", str(refused.exception))
		self.switch_on()
		found = as_user(self.reader, for_shops.read)
		self.assertEqual((found["shop"], found["company"]), (self.store, erp.COMPANY))
		self.assertEqual(sorted(found["channels"]), ["*", self.store])
		# Unticked again, it is shut again, though the login keeps its role.
		frappe.db.set_value(CONNECTION, self.store, for_shops.SWITCH, 0)
		with self.assertRaises(frappe.PermissionError):
			as_user(self.reader, for_shops.read)

	def test_only_the_shop_s_own_login_reads_and_staff_do_not(self):
		self.switch_on()
		for user in (
			make_user("days.manager@example.test", "System Manager"),
			make_user("days.sales@example.test", "Sales Manager"),
			self.login("days-requests@example.test", "Customer Request Sender"),
			self.login("days-unnamed@example.test"),
		):
			with self.assertRaises(frappe.PermissionError, msg=user.name):
				as_user(user, for_shops.read)
		with self.assertRaises(frappe.PermissionError):
			as_user("Guest", for_shops.read)

	def test_each_shop_is_given_its_own_and_no_other_shop_s(self):
		other_channel = self.app
		other = self.shop("days_other_store", "Days Other Store", sales_channel=other_channel)
		their_reader = self.login("days-other-shop@example.test")
		settings(STOREFRONT, self.app, values={NEXT_DAY: "16:00"})
		self.switch_on()
		self.switch_on(other, their_reader)
		ours, theirs = as_user(self.reader, for_shops.read), as_user(their_reader, for_shops.read)
		self.assertEqual((ours["shop"], sorted(ours["channels"])), (self.store, ["*", self.store]))
		self.assertEqual((theirs["shop"], sorted(theirs["channels"])), (other, ["*", other]))
		self.assertEqual(ours["channels"][self.store]["next_day"]["order_by"], "17:00")
		self.assertEqual(theirs["channels"][other]["next_day"]["order_by"], "16:00")

	def test_the_login_may_read_no_record(self):
		self.switch_on()
		for doctype in (CONNECTION, "Bridge Company Settings", "Sales Order", "Company"):
			self.assertFalse(frappe.has_permission(doctype, "read", user=self.reader.name), doctype)
		self.assertEqual(frappe.db.get_value("User", self.reader.name, "user_type"), "Website User")
		self.assertEqual(frappe.db.get_value("Role", for_shops.ROLE, "desk_access"), 0)

	def test_the_door_only_reads(self):
		self.assertIn(for_shops.read, frappe.whitelisted)
		self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func[for_shops.read], ["GET"])
		self.assertNotIn(for_shops.read, frappe.guest_methods)


class TestTheBoxOnTheConnection(ShopsCase):
	def refused(self, words, **values):
		doc = frappe.get_doc(CONNECTION, self.store)
		doc.update({for_shops.SWITCH: 1, **values})
		with self.assertRaises(frappe.ValidationError) as refused:
			doc.save(ignore_permissions=True)
		self.assertIn(words, str(refused.exception))

	def test_it_starts_unticked_and_holds_nothing_up_while_it_is(self):
		meta = frappe.get_meta(CONNECTION)
		self.assertEqual(str(meta.get_field(for_shops.SWITCH).default), "0")
		doc = frappe.get_doc(CONNECTION, self.store)
		self.assertFalse(doc.get(for_shops.SWITCH))
		# A login named while the box is unticked is not looked at.
		doc.set(for_shops.LOGIN, "Administrator")
		doc.save(ignore_permissions=True)

	def test_it_needs_a_login_of_its_own_that_cannot_open_erpnext(self):
		self.refused("Choose The Shop's Login for Reading Them")
		staff = make_user("days.staff@example.test", "Sales User")
		self.refused("does not have the role Company Settings Reader", **{for_shops.LOGIN: staff.name})
		staff.add_roles(for_shops.ROLE)
		self.refused("can open ERPNext's desk", **{for_shops.LOGIN: staff.name})
		self.switch_on()

	def test_one_login_reads_for_one_shop(self):
		self.switch_on()
		other = self.shop("days_twin_store", "Days Twin Store")
		doc = frappe.get_doc(CONNECTION, other)
		doc.update({for_shops.SWITCH: 1, for_shops.LOGIN: self.reader.name})
		with self.assertRaises(frappe.ValidationError) as refused:
			doc.save(ignore_permissions=True)
		self.assertIn("Give each shop its own login", str(refused.exception))


class TestTheStorefrontsPage(ShopsCase):
	def test_a_storefront_s_page_names_its_shops_and_what_each_reads(self):
		self.assertEqual(
			page.place(self.company, STOREFRONT, self.web)["shops"],
			[{"store": self.store, "kind": "woocommerce", "reads": False}],
		)
		self.switch_on()
		[shop] = page.place(self.company, STOREFRONT, self.web)["shops"]
		self.assertTrue(shop["reads"])
		# A storefront no shop sells as, and a place that is no storefront, name none.
		self.assertEqual(page.place(self.company, STOREFRONT, self.app)["shops"], [])
		self.assertEqual(page.place(self.company, LOCATION, self.branch)["shops"], [])
