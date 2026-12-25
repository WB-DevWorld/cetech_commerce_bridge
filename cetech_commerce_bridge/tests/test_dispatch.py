# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Fulfilment plan, Dispatch Board and rider page (dispatch/, CETECH-ERPNext ADR-0013)."""

from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_item

from cetech_commerce_bridge.dispatch import RUN, SETTINGS, board, cash, rider, router
from cetech_commerce_bridge.tests import erp


class TheRoutes(PIMTestCase):
	"""The plan's rules, without a database."""

	def test_shelf_then_supplier_then_a_person(self):
		lines = [
			("r1", "A", 2, "CETECH Ghana", 0),
			("r2", "A", 2, "CETECH Ghana", 0),
			("r3", "B", 1, "KingSales", 0),
			("r4", "C", 1, None, 1),
			("r5", "D", 1, None, 0),
		]
		plan = router.route(lines, {"A": 3, "B": 0}, {"KingSales"})
		self.assertEqual(
			[where for _r, _i, _q, where, _w in plan],
			[router.SHELF, router.PERSON, router.SUPPLY, router.DIRECT, router.PERSON],
		)
		self.assertIn("a person decides", router.words(plan).lower())

	def test_cash_rules(self):
		self.assertIsNone(rider.cash_allowed(100, 50, 0))
		self.assertIsNone(rider.cash_allowed(100, 50, 150))
		self.assertTrue(rider.cash_allowed(100, 60, 150))
		self.assertTrue(rider.cash_allowed(0, -1, 0))
		self.assertTrue(rider.cash_allowed(0, float("nan"), 0))

	def test_cash_is_read_as_typed_and_never_guessed(self):
		for typed, means in (("12.50", 12.5), (" 100 ", 100), (100, 100), (100.5, 100.5), ("", 0), (None, 0)):
			self.assertEqual(rider.read_cash(typed), means)
		for typed in (
			"nan",
			"NaN",
			"inf",
			"-5",
			"1,5",
			"12,50",
			"1,250",
			"1e3",
			"ten",
			"5 GHS",
			float("nan"),
		):
			with self.subTest(typed=typed), self.assertRaisesRegex(frappe.ValidationError, "in figures"):
				rider.read_cash(typed)

	def test_only_checked_cash_is_handed_in(self):
		stops = [
			{"payment_entry": "PE-1", "cash_collected": 40},
			{"payment_entry": "PE-2", "cash_collected": 25},
			{"payment_entry": "PE-3", "cash_collected": 10},
			{"payment_entry": None, "cash_collected": 0},
		]
		self.assertEqual(cash.what_is_handed_in(stops, {"PE-1": 1, "PE-2": 1, "PE-3": 2}), (65, []))
		self.assertEqual(cash.what_is_handed_in(stops, {"PE-1": 1, "PE-2": 0}), (40, ["PE-2"]))

	def test_the_couriers_in_order_each_once(self):
		self.assertEqual(board.couriers_of("Yango\n Bolt \n\nYango\nUber"), ["Yango", "Bolt", "Uber"])
		self.assertEqual(board.couriers_of(None), [])

	def test_what_is_left_to_pay_and_codes(self):
		self.assertEqual(board.to_collect(100, 30), 70)
		self.assertEqual(board.to_collect(100, 120), 0)
		self.assertRegex(board.new_code(), r"^\d{4}$")
		self.assertNotEqual(board.secret_hash("a"), "a")


class DispatchCase(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		erp.test_company()
		erp.selling_setup()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		self.item = make_item("DISPATCH-DRILL", item_name="Dispatch drill").name
		frappe.db.set_value("Item", self.item, "is_stock_item", 0)
		self.shelf = erp.warehouse("Dispatch Shelf")
		self.cash = self.rider_cash_account()
		self.driver = self.make_driver()
		self.vehicle = self.make_vehicle()
		self.configure(enabled=1)

	def configure(self, **values):
		doc = frappe.get_single(SETTINGS)
		doc.update(
			{
				"company": erp.COMPANY,
				"shelf_warehouse": self.shelf,
				"vehicle": self.vehicle,
				"link_hours": 18,
				"rider_cash_account": self.cash,
				**values,
			}
		)
		doc.save(ignore_permissions=True)
		frappe.clear_document_cache(SETTINGS, SETTINGS)

	def rider_cash_account(self, name="Dispatch Rider Cash"):
		full = f"{name} - {erp.ABBR}"
		if not frappe.db.exists("Account", full):
			parent = frappe.db.get_value(
				"Account", {"company": erp.COMPANY, "is_group": 1, "account_type": "Cash"}, "name"
			) or frappe.db.get_value(
				"Account",
				{"company": erp.COMPANY, "is_group": 1, "root_type": "Asset"},
				"name",
				order_by="lft desc",
			)
			frappe.get_doc(
				{
					"doctype": "Account",
					"company": erp.COMPANY,
					"account_name": name,
					"parent_account": parent,
					"account_type": "Cash",
				}
			).insert(ignore_permissions=True)
		return full

	def make_driver(self):
		name = frappe.db.get_value("Driver", {"full_name": "Dispatch Rider"}, "name")
		if name:
			return name
		return (
			frappe.get_doc({"doctype": "Driver", "full_name": "Dispatch Rider", "status": "Active"})
			.insert(ignore_permissions=True)
			.name
		)

	def make_vehicle(self):
		if not frappe.db.exists("Vehicle", "RIDER-MOTORBIKE"):
			frappe.get_doc(
				{
					"doctype": "Vehicle",
					"license_plate": "RIDER-MOTORBIKE",
					"make": "Any",
					"model": "Motorbike",
					"last_odometer": 0,
					"fuel_type": "Petrol",
					"uom": frappe.db.get_value("UOM", {}, "name"),
				}
			).insert(ignore_permissions=True)
		return "RIDER-MOTORBIKE"

	def customer(self):
		name = "_Dispatch Customer"
		if not frappe.db.exists("Customer", name):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": name,
					"customer_group": "_Bridge Customers",
					"territory": "_Bridge Territory",
				}
			).insert(ignore_permissions=True)
		address = frappe.db.get_value("Dynamic Link", {"link_name": name, "parenttype": "Address"}, "parent")
		if not address:
			address = (
				frappe.get_doc(
					{
						"doctype": "Address",
						"address_title": name,
						"address_type": "Shipping",
						"address_line1": "School Junction",
						"city": "Accra",
						"country": frappe.db.get_value("Company", erp.COMPANY, "country") or "Ghana",
						"links": [{"link_doctype": "Customer", "link_name": name}],
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
		return name, address

	def packed(self, submit_order=True):
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

		customer, address = self.customer()
		order = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": erp.COMPANY,
				"customer": customer,
				"shipping_address_name": address,
				"customer_address": address,
				"delivery_date": frappe.utils.nowdate(),
				"selling_price_list": erp.PRICE_LIST,
				"currency": erp.currency(),
				"conversion_rate": 1,
				"set_warehouse": self.shelf,
				"items": [{"item_code": self.item, "qty": 2, "rate": 50, "warehouse": self.shelf}],
			}
		).insert(ignore_permissions=True)
		order.submit()
		note = make_delivery_note(order.name)
		note.insert(ignore_permissions=True)
		note.submit()
		return order, note

	def on_a_run(self, notes, submit=True):
		made = board.make_run([note.name for note in notes], self.driver)
		if submit:
			trip = frappe.get_doc("Delivery Trip", made["delivery_trip"])
			trip.submit()
		return made, made["link"].split("run=", 1)[1]


class TestOffByDefault(DispatchCase):
	def test_with_the_settings_off_nothing_works_and_nothing_is_planned(self):
		self.configure(enabled=0, router_enabled=0)
		with self.assertRaises(frappe.ValidationError):
			board.ready()
		with self.assertRaises(frappe.PermissionError):
			rider.view("anything")
		order, _note = self.packed()
		comments = frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Sales Order",
				"reference_name": order.name,
				"comment_type": "Comment",
			},
		)
		self.assertEqual(comments, [])


class TestThePlan(DispatchCase):
	def test_a_submitted_order_gets_its_plan_as_a_comment(self):
		self.configure(router_enabled=1)
		order, _note = self.packed()
		[comment] = frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Sales Order",
				"reference_name": order.name,
				"comment_type": "Comment",
			},
			pluck="content",
		)
		self.assertIn("Where each line comes from", comment)
		self.assertIn(self.item, comment)


class TestTheBoardAndTheRider(DispatchCase):
	def test_a_packed_order_is_ready_until_it_is_on_a_run(self):
		_order, note = self.packed()
		self.assertIn(note.name, [row["delivery_note"] for row in board.ready()["orders"]])
		made, _secret = self.on_a_run([note], submit=False)
		self.assertEqual(frappe.db.get_value("Delivery Trip", made["delivery_trip"], "docstatus"), 0)
		self.assertNotIn(note.name, [row["delivery_note"] for row in board.ready()["orders"]])

	def test_only_a_hash_of_the_link_is_kept(self):
		_order, note = self.packed()
		made, secret = self.on_a_run([note])
		stored = frappe.db.get_value(RUN, made["delivery_trip"], "token_hash")
		self.assertNotEqual(stored, secret)
		self.assertEqual(stored, board.secret_hash(secret))

	def test_the_rider_marks_a_drop_delivered_and_the_stop_is_visited(self):
		_order, note = self.packed()
		made, secret = self.on_a_run([note])
		seen = rider.view(secret)
		self.assertEqual([drop["delivery_note"] for drop in seen["drops"]], [note.name])
		self.assertFalse(seen["drops"][0]["delivered"])
		rider.delivered(secret, note.name)
		trip = frappe.get_doc("Delivery Trip", made["delivery_trip"])
		self.assertEqual(trip.delivery_stops[0].visited, 1)
		# Its only drop is delivered, so the run is finished and its link shows nothing more.
		with self.assertRaises(frappe.PermissionError):
			rider.view(secret)

	def test_a_draft_trip_wrong_link_or_old_link_does_not_work(self):
		_order, note = self.packed()
		made, secret = self.on_a_run([note], submit=False)
		with self.assertRaises(frappe.PermissionError):
			rider.view(secret)
		with self.assertRaises(frappe.PermissionError):
			rider.view("not-the-link")
		frappe.get_doc("Delivery Trip", made["delivery_trip"]).submit()
		frappe.db.set_value(
			RUN, made["delivery_trip"], "link_expires_on", frappe.utils.add_to_date(None, hours=-1)
		)
		with self.assertRaises(frappe.PermissionError):
			rider.view(secret)
		fresh = board.new_link(made["delivery_trip"])["link"].split("run=", 1)[1]
		self.assertTrue(rider.view(fresh)["drops"])
		with self.assertRaises(frappe.PermissionError):
			rider.view(secret)

	def test_the_delivery_code_is_asked_when_the_settings_say(self):
		self.configure(require_delivery_code=1)
		_order, note = self.packed()
		made, secret = self.on_a_run([note])
		code = made["codes"][note.name]
		wrong = "xxxx"
		self.assertFalse(rider.delivered(secret, note.name, code=wrong)["delivered"])
		rider.delivered(secret, note.name, code=code)
		self.assertEqual(frappe.db.get_value("Delivery Stop", {"delivery_note": note.name}, "visited"), 1)

	def test_wrong_codes_stop_after_five_until_a_new_link(self):
		self.configure(require_delivery_code=1)
		_order, note = self.packed()
		_order, other = self.packed()
		made, secret = self.on_a_run([note, other])
		code = made["codes"][note.name]
		for _ in range(rider.MOST_WRONG_CODES):
			self.assertFalse(rider.delivered(secret, note.name, code="xxxx")["delivered"])
		self.assertEqual(
			frappe.db.get_value("Bridge Dispatch Run Stop", {"delivery_note": note.name}, "wrong_codes"), 5
		)
		self.assertFalse(rider.delivered(secret, note.name, code=code)["delivered"])
		self.assertEqual(frappe.db.get_value("Delivery Stop", {"delivery_note": note.name}, "visited"), 0)
		fresh = board.new_link(made["delivery_trip"])["link"].split("run=", 1)[1]
		self.assertTrue(rider.delivered(fresh, note.name, code=code)["delivered"])

	def test_a_stopped_link_and_a_finished_run_show_nothing(self):
		_order, note = self.packed()
		_order, other = self.packed()
		made, secret = self.on_a_run([note, other])
		board.stop_link(made["delivery_trip"])
		with self.assertRaises(frappe.PermissionError):
			rider.view(secret)
		secret = board.new_link(made["delivery_trip"])["link"].split("run=", 1)[1]
		rider.delivered(secret, note.name)
		done = next(d for d in rider.view(secret)["drops"] if d["delivery_note"] == note.name)
		self.assertEqual((done["address"], done["phone"], done["to_collect"]), ("", "", 0))
		rider.delivered(secret, other.name)
		with self.assertRaises(frappe.PermissionError):
			rider.view(secret)

	def test_a_link_shows_only_its_own_run(self):
		_order, note = self.packed()
		_order, elsewhere = self.packed()
		_made, secret = self.on_a_run([note])
		self.on_a_run([elsewhere])
		self.assertEqual([d["delivery_note"] for d in rider.view(secret)["drops"]], [note.name])
		with self.assertRaises(frappe.ValidationError):
			rider.delivered(secret, elsewhere.name)
		self.assertEqual(
			frappe.db.get_value("Delivery Stop", {"delivery_note": elsewhere.name}, "visited"), 0
		)

	def test_cash_only_when_riders_collect_it_and_within_the_limit(self):
		_order, note = self.packed()
		_made, secret = self.on_a_run([note])
		rider.delivered(secret, note.name, cash=100)
		self.assertFalse(
			frappe.db.get_value("Bridge Dispatch Run Stop", {"delivery_note": note.name}, "payment_entry")
		)

		self.configure(riders_collect_cash=1, rider_cash_limit=150)
		_order, second = self.packed()
		_order, third = self.packed()
		_made, secret = self.on_a_run([second, third])
		self.assertEqual(rider.view(secret)["drops"][0]["to_collect"], 100)
		rider.delivered(secret, second.name, cash=100)
		payment = frappe.db.get_value(
			"Bridge Dispatch Run Stop", {"delivery_note": second.name}, "payment_entry"
		)
		entry = frappe.get_doc("Payment Entry", payment)
		self.assertEqual((entry.docstatus, entry.paid_to, entry.paid_amount), (0, self.cash, 100))
		with self.assertRaises(frappe.ValidationError):
			rider.delivered(secret, third.name, cash=100)
		self.assertEqual(frappe.db.get_value("Delivery Stop", {"delivery_note": third.name}, "visited"), 0)
		with self.assertRaises(frappe.ValidationError):
			rider.delivered(secret, third.name, cash=100.5)

	def test_staff_without_stock_roles_cannot_use_the_board(self):
		with patch("frappe.get_roles", return_value=["Guest"]):
			with self.assertRaises(frappe.PermissionError):
				board.ready()

	def test_a_run_s_checked_cash_is_handed_in_once_as_a_draft_journal_entry(self):
		till = self.rider_cash_account("Dispatch Till Cash")
		self.configure(riders_collect_cash=1, rider_cash_limit=500, cash_handed_in_to=till)
		_order, first = self.packed()
		_order, second = self.packed()
		made, secret = self.on_a_run([first, second])
		rider.delivered(secret, first.name, cash=100)
		with self.assertRaises(frappe.ValidationError):
			cash.hand_in(made["delivery_trip"])
		entry = frappe.db.get_value(
			"Bridge Dispatch Run Stop", {"delivery_note": first.name}, "payment_entry"
		)
		frappe.get_doc("Payment Entry", entry).submit()
		handed = cash.hand_in(made["delivery_trip"])
		journal = frappe.get_doc("Journal Entry", handed["journal_entry"])
		self.assertEqual((journal.docstatus, handed["amount"]), (0, 100))
		self.assertEqual(
			sorted(
				(row.account, row.debit_in_account_currency, row.credit_in_account_currency)
				for row in journal.accounts
			),
			sorted([(till, 100, 0), (self.cash, 0, 100)]),
		)
		self.assertFalse(cash.hand_in(made["delivery_trip"])["made"])

	def test_cash_is_not_handed_in_while_riders_do_not_collect_it(self):
		_order, note = self.packed()
		made, _secret = self.on_a_run([note])
		with self.assertRaises(frappe.ValidationError):
			cash.hand_in(made["delivery_trip"])

	def shop_address(self):
		name = frappe.db.get_value(
			"Dynamic Link",
			{"parenttype": "Address", "link_doctype": "Company", "link_name": erp.COMPANY},
			"parent",
		)
		if name:
			return name
		return (
			frappe.get_doc(
				{
					"doctype": "Address",
					"address_title": "Dispatch shop",
					"address_type": "Office",
					"address_line1": "1 Shop Road",
					"city": "Accra",
					"country": frappe.db.get_value("Company", erp.COMPANY, "country") or "Ghana",
					"is_your_company_address": 1,
					"links": [{"link_doctype": "Company", "link_name": erp.COMPANY}],
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def test_send_by_courier_makes_one_draft_shipment_and_the_order_leaves_the_board(self):
		self.configure(pickup_address=self.shop_address(), couriers="Yango\nBolt")
		_order, note = self.packed()
		self.assertIn(note.name, [row["delivery_note"] for row in board.ready()["orders"]])
		with self.assertRaises(frappe.ValidationError):
			board.send_by_courier([note.name], "Swoove")
		made = board.send_by_courier([note.name], "Yango")["shipments"][note.name]
		shipment = frappe.get_doc("Shipment", made)
		self.assertEqual(
			(shipment.docstatus, shipment.carrier, shipment.delivery_customer), (0, "Yango", note.customer)
		)
		self.assertEqual([row.delivery_note for row in shipment.shipment_delivery_note], [note.name])
		self.assertNotIn(note.name, [row["delivery_note"] for row in board.ready()["orders"]])
		self.assertEqual(board.send_by_courier([note.name], "Bolt")["shipments"][note.name], made)
		self.assertEqual(board.ready()["couriers"], ["Yango", "Bolt"])
