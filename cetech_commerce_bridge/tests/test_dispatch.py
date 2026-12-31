# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Fulfilment plan, Dispatch Board and rider page (dispatch/, CETECH-ERPNext ADR-0013)."""

from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_item, make_user

from cetech_commerce_bridge.dispatch import RUN, SETTINGS, board, cash, money, rider, router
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

	def test_a_rider_holds_what_was_not_counted_yet_and_a_cancelled_payment_counts_for_nothing(self):
		entries = [("PE-1", 1, 40), ("PE-2", 0, 25), ("PE-3", 2, 10)]
		self.assertEqual(cash.what_is_held(entries, 0), (65, ["PE-2"]))
		self.assertEqual(cash.what_is_held(entries, 40), (25, ["PE-2"]))

	def test_the_couriers_in_order_each_once(self):
		self.assertEqual(board.couriers_of("Yango\n Bolt \n\nYango\nUber"), ["Yango", "Bolt", "Uber"])
		self.assertEqual(board.couriers_of(None), [])

	def test_the_codes_and_the_link_s_hash(self):
		self.assertRegex(board.new_code(), r"^\d{4}$")
		self.assertNotEqual(board.secret_hash("a"), "a")


class SmallThings(PIMTestCase):
	def test_an_address_in_one_line_without_the_phone_under_it(self):
		self.assertEqual(
			board.in_one_line(
				"12 Oxford Street<br>Osu<br>\nAccra<br>Ghana<br>Phone: 020 000<br>Email: a@b.c"
			),
			"12 Oxford Street, Osu, Accra, Ghana",
		)
		self.assertEqual(board.in_one_line(None), "")

	def test_the_first_of_several_numbers(self):
		self.assertEqual(board.first_number("020 111 2222<br>030 333 4444"), "020 111 2222")
		self.assertEqual(board.first_number(None), "")


class Acting:
	"""The functions of a module as one kind of person presses them. The rider has no login at all, and
	until 27 Dec 2026 no test said so: ERPNext refused every payment a rider wrote down."""

	def __init__(self, module, role):
		self.module, self.role = module, role

	def __getattr__(self, name):
		def press(*args, **kwargs):
			who = "Guest" if self.role == "Guest" else f"dispatch.{frappe.scrub(self.role)}@example.test"
			if not frappe.db.exists("User", who):
				make_user(who, self.role)
			frappe.set_user(who)
			try:
				return getattr(self.module, name)(*args, **kwargs)
			finally:
				frappe.set_user("Administrator")

		return press


phone, desk, accounts = Acting(rider, "Guest"), Acting(board, "Stock User"), Acting(cash, "Accounts User")
manager = Acting(board, "Stock Manager")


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

	def on_a_run(self, notes, leaves=True):
		"""The name of the run, and the rider's link once they left."""
		trip = desk.make_run([note.name for note in notes], self.driver)["trip"]
		return trip, self.secret(desk.leave(trip)) if leaves else None

	def secret(self, page):
		return page["link"].split("run=", 1)[1]

	def on_the_board(self, note):
		return next((row for row in desk.ready()["orders"] if row["delivery_note"] == note.name), None)

	def stop(self, note, *fields):
		return frappe.db.get_value(
			"Bridge Dispatch Run Stop", {"delivery_note": note.name}, fields, as_dict=1
		)


class TestTheBoardWithManyOrders(DispatchCase):
	"""A shop's Delivery Notes only grow in number. The board read the oldest five hundred and left out the
	ones that were done: after five hundred deliveries it would have been empty for good."""

	def test_what_waits_is_there_whatever_was_delivered_or_collected_before_it(self):
		on_a_run, handed, collected, waits = (self.packed()[1] for _one in range(4))
		self.on_a_run([on_a_run])
		desk.has_it(handed.name)
		real = board.orders_of

		def the_shops_record_says(names):
			found = real(names)
			if collected.name in found:
				found[collected.name]["collects"] = True
			return found

		with (
			patch.object(board, "MOST_LOOKED_AT", 1),
			patch.object(board, "orders_of", the_shops_record_says),
		):
			self.assertEqual(
				[row["delivery_note"] for row in board.packed(frappe.get_single(SETTINGS))], [waits.name]
			)

	def test_an_order_made_ready_to_be_collected_is_not_on_it(self):
		order, note = self.packed()
		self.assertTrue(self.on_the_board(note))
		shops = frappe.get_doc({"doctype": "Bridge Store Order", "sales_order": order.name})
		shops.update({"ready_to_collect_on": frappe.utils.now(), "order_number": "9001"})
		shops.name = "dispatch-o-9001"
		shops.flags.name_set = True
		shops.db_insert()
		self.assertIsNone(self.on_the_board(note))


class TestOffByDefault(DispatchCase):
	def test_with_the_settings_off_nothing_works_and_nothing_is_planned(self):
		self.configure(enabled=0, router_enabled=0)
		with self.assertRaises(frappe.ValidationError):
			desk.ready()
		with self.assertRaises(frappe.PermissionError):
			phone.view("anything")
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


class TestTheBoard(DispatchCase):
	def test_a_packed_order_waits_until_it_is_on_a_run(self):
		_order, note = self.packed()
		self.assertTrue(self.on_the_board(note))
		trip, _secret = self.on_a_run([note], leaves=False)
		self.assertEqual(frappe.db.get_value("Delivery Trip", trip, "docstatus"), 0)
		self.assertIsNone(self.on_the_board(note))
		self.assertIn(trip, [row["trip"] for row in desk.ready()["runs"]])

	def test_an_order_without_an_address_goes_out_once_its_customer_has_one(self):
		_order, note = self.packed()
		_customer, address = self.customer()
		note.db_set(dict.fromkeys(("shipping_address_name", "customer_address", "shipping_address"), None))
		note.db_set("address_display", None)
		frappe.db.set_value("Address", address, "disabled", 1)
		self.assertEqual(self.on_the_board(note)["address"], "")
		with self.assertRaisesRegex(frappe.ValidationError, "no address"):
			desk.make_run([note.name], self.driver)
		# ERPNext lets nobody write one on a submitted Delivery Note, so the customer's own is used.
		frappe.db.set_value("Address", address, "disabled", 0)
		self.assertIn("School Junction", self.on_the_board(note)["where"])
		trip, _secret = self.on_a_run([note], leaves=False)
		self.assertIn("School Junction", desk.run(trip)["drops"][0]["where"])

	def test_the_number_to_ring_is_the_one_of_the_address_the_goods_go_to(self):
		_order, note = self.packed()
		_customer, address = self.customer()
		note.db_set("contact_mobile", "020 111 2222")
		self.assertEqual(self.on_the_board(note)["phone"], "020 111 2222")
		frappe.db.set_value("Address", address, "phone", "024 333 4444")
		self.assertEqual(self.on_the_board(note)["phone"], "024 333 4444")

	def test_a_courier_is_offered_only_to_whoever_may_make_a_shipment(self):
		self.assertFalse(desk.ready()["may_ship"])
		self.assertTrue(manager.ready()["may_ship"])

	def test_a_run_that_is_not_needed_gives_its_orders_back(self):
		_order, note = self.packed()
		trip, _secret = self.on_a_run([note], leaves=False)
		desk.take_back(trip)
		# Its rows are not the rows of a draft any more: the order's page asks them.
		self.assertEqual(
			frappe.db.get_value("Delivery Stop", {"parent": trip}, "docstatus"), 2, "discarded.py did not run"
		)
		self.assertTrue(self.on_the_board(note))
		trip, secret = self.on_a_run([note])
		desk.take_back(trip)
		self.assertTrue(self.on_the_board(note))
		with self.assertRaises(frappe.PermissionError):
			phone.view(secret)

	def test_a_run_with_a_delivery_written_down_is_not_taken_back(self):
		_order, note = self.packed()
		_order, other = self.packed()
		trip, secret = self.on_a_run([note, other])
		phone.not_delivered(secret, note.name, "Nobody was there")
		with self.assertRaises(frappe.ValidationError):
			desk.take_back(trip)

	def test_two_people_cannot_take_the_same_order(self):
		_order, note = self.packed()
		self.on_a_run([note], leaves=False)
		with self.assertRaisesRegex(frappe.ValidationError, "somebody has taken it"):
			self.on_a_run([note], leaves=False)

	def test_what_left_before_the_board_was_used_does_not_wait_there(self):
		_order, note = self.packed()
		self.configure(packed_from=frappe.utils.add_days(None, 1))
		self.assertIsNone(self.on_the_board(note))
		self.configure(enabled=0, packed_from=None)
		self.configure(enabled=1, packed_from=None)
		self.assertEqual(str(frappe.db.get_single_value(SETTINGS, "packed_from")), frappe.utils.nowdate())

	def test_the_customer_has_it_already_and_that_can_be_undone(self):
		_order, note = self.packed()
		self.assertNotIn(note.name, [row["delivery_note"] for row in desk.has_it(note.name)["orders"]])
		self.assertIn(note.name, [row["delivery_note"] for row in desk.ready()["handed"]])
		self.assertEqual(board.customer_has([note.name]), {note.name})
		desk.not_after_all(note.name)
		self.assertTrue(self.on_the_board(note))

	def test_goods_that_all_came_back_wait_for_nobody(self):
		from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_return

		_order, note = self.packed()
		back = make_sales_return(note.name)
		back.insert(ignore_permissions=True)
		back.submit()
		self.assertIsNone(self.on_the_board(note))

	def test_staff_without_stock_roles_cannot_use_the_board(self):
		with patch("frappe.get_roles", return_value=["Guest"]):
			with self.assertRaises(frappe.PermissionError):
				desk.ready()

	def test_where_the_board_is_off_its_page_says_so(self):
		self.configure(enabled=0)
		self.assertEqual(board.page(), {"off": True})
		self.assertIsNone(board.home_group())
		self.configure(enabled=1)
		_order, note = self.packed()
		trip, _secret = self.on_a_run([note], leaves=False)
		self.assertIn(f"run/{trip}", [row["go"] for row in board.home_group()["rows"]])


class TestWhatIsLeftToPay(DispatchCase):
	def pay(self, order, amount, submit):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		payment = get_payment_entry("Sales Order", order.name, party_amount=amount)
		payment.paid_to = self.cash
		payment.reference_no, payment.reference_date = "TEST", frappe.utils.nowdate()
		payment.insert(ignore_permissions=True)
		if submit:
			payment.submit()
		return payment

	def test_a_payment_counts_from_the_day_it_is_written_down(self):
		order, note = self.packed()
		self.assertEqual(money.left_to_pay(note.name), 100)
		payment = self.pay(order, 30, submit=False)
		self.assertEqual(money.left_to_pay(note.name), 70)
		payment.submit()
		self.assertEqual(money.left_to_pay(note.name), 70)

	def test_the_invoice_takes_the_payment_over_and_it_counts_once(self):
		from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

		order, note = self.packed()
		self.pay(order, 30, submit=True)
		invoice = make_sales_invoice(note.name)
		invoice.allocate_advances_automatically = 1
		invoice.insert(ignore_permissions=True)
		invoice.submit()
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "outstanding_amount"), 70)
		self.assertEqual(money.left_to_pay(note.name), 70)

	def test_an_order_paid_at_its_shop_has_nothing_left_whatever_is_booked(self):
		order, note = self.packed()
		with patch.object(money, "_paid_at_the_shop", return_value={order.name}):
			self.assertEqual(money.left_to_pay(note.name), 0)
			self.assertEqual(self.on_the_board(note)["to_collect"], 0)

	def test_a_rider_asks_for_less_once_the_customer_has_paid_something(self):
		self.configure(riders_collect_cash=1, rider_cash_limit=500)
		order, note = self.packed()
		_trip, secret = self.on_a_run([note])
		self.assertEqual(phone.view(secret)["drops"][0]["to_collect"], 100)
		self.pay(order, 100, submit=False)
		self.assertEqual(phone.view(secret)["drops"][0]["to_collect"], 0)
		with self.assertRaises(frappe.ValidationError):
			phone.delivered(secret, note.name, cash=100)


class TestTheRider(DispatchCase):
	def test_only_a_hash_of_the_link_is_kept_and_it_is_made_when_the_rider_leaves(self):
		_order, note = self.packed()
		trip, _none = self.on_a_run([note], leaves=False)
		self.assertFalse(frappe.db.get_value(RUN, trip, "token_hash"))
		with self.assertRaises(frappe.ValidationError):
			desk.new_link(trip)
		page = desk.leave(trip)
		stored = frappe.db.get_value(RUN, trip, "token_hash")
		self.assertNotEqual(stored, self.secret(page))
		self.assertEqual(stored, board.secret_hash(self.secret(page)))
		self.assertEqual(frappe.db.get_value("Delivery Trip", trip, "docstatus"), 1)
		# Read again, the page has the link no more.
		self.assertNotIn("link", desk.run(trip))

	def test_the_rider_marks_a_drop_delivered_and_the_stop_is_visited(self):
		_order, note = self.packed()
		trip, secret = self.on_a_run([note])
		seen = phone.view(secret)
		self.assertEqual([drop["delivery_note"] for drop in seen["drops"]], [note.name])
		self.assertFalse(seen["drops"][0]["delivered"])
		answer = phone.delivered(secret, note.name)
		self.assertEqual(frappe.get_doc("Delivery Trip", trip).delivery_stops[0].visited, 1)
		# Its only drop is delivered, so the run is finished and its link shows no customer any more.
		self.assertTrue(answer["run"]["finished"])
		self.assertEqual((phone.view(secret)["drops"], phone.view(secret)["bring_back"]), ([], []))
		self.assertEqual(desk.run(trip)["next"]["tone"], "green")

	def test_a_wrong_link_or_an_old_link_does_not_work(self):
		_order, note = self.packed()
		trip, secret = self.on_a_run([note])
		with self.assertRaises(frappe.PermissionError):
			phone.view("not-the-link")
		frappe.db.set_value(RUN, trip, "link_expires_on", frappe.utils.add_to_date(None, hours=-1))
		with self.assertRaises(frappe.PermissionError):
			phone.view(secret)
		# The one dark button of the run is then a new link.
		self.assertEqual(desk.run(trip)["next"]["buttons"][0]["action"], "new_link")
		self.assertFalse(desk.run(trip)["next"]["buttons"][0]["minor"])
		fresh = self.secret(desk.new_link(trip))
		self.assertTrue(phone.view(fresh)["drops"])
		with self.assertRaises(frappe.PermissionError):
			phone.view(secret)

	def test_the_delivery_code_is_asked_when_the_settings_say(self):
		self.configure(require_delivery_code=1)
		_order, note = self.packed()
		trip, secret = self.on_a_run([note])
		code = desk.run(trip)["drops"][0]["code"]
		self.assertFalse(phone.delivered(secret, note.name, code="xxxx")["delivered"])
		phone.delivered(secret, note.name, code=code)
		self.assertEqual(frappe.db.get_value("Delivery Stop", {"delivery_note": note.name}, "visited"), 1)

	def test_wrong_codes_stop_after_five_until_a_new_link(self):
		self.configure(require_delivery_code=1)
		_order, note = self.packed()
		_order, other = self.packed()
		trip, secret = self.on_a_run([note, other])
		code = desk.run(trip)["drops"][0]["code"]
		for _ in range(rider.MOST_WRONG_CODES):
			self.assertFalse(phone.delivered(secret, note.name, code="xxxx")["delivered"])
		self.assertEqual(self.stop(note, "wrong_codes").wrong_codes, 5)
		self.assertTrue(desk.run(trip)["drops"][0]["too_many_codes"])
		self.assertFalse(phone.delivered(secret, note.name, code=code)["delivered"])
		self.assertEqual(frappe.db.get_value("Delivery Stop", {"delivery_note": note.name}, "visited"), 0)
		fresh = self.secret(desk.new_link(trip))
		self.assertTrue(phone.delivered(fresh, note.name, code=code)["delivered"])

	def test_a_stopped_link_and_a_finished_run_show_no_customer(self):
		_order, note = self.packed()
		_order, other = self.packed()
		trip, secret = self.on_a_run([note, other])
		desk.stop_link(trip)
		with self.assertRaises(frappe.PermissionError):
			phone.view(secret)
		secret = self.secret(desk.new_link(trip))
		phone.delivered(secret, note.name)
		done = next(d for d in phone.view(secret)["drops"] if d["delivery_note"] == note.name)
		self.assertEqual((done["address"], done["phone"], done["to_collect"]), ("", "", 0))
		phone.delivered(secret, other.name)
		self.assertEqual(phone.view(secret)["drops"], [])

	def test_a_link_shows_only_its_own_run(self):
		_order, note = self.packed()
		_order, elsewhere = self.packed()
		_trip, secret = self.on_a_run([note])
		self.on_a_run([elsewhere])
		self.assertEqual([d["delivery_note"] for d in phone.view(secret)["drops"]], [note.name])
		for press in (phone.delivered, lambda run, name: phone.not_delivered(run, name, "Nobody was there")):
			with self.assertRaises(frappe.ValidationError):
				press(secret, elsewhere.name)
		self.assertEqual(
			frappe.db.get_value("Delivery Stop", {"delivery_note": elsewhere.name}, "visited"), 0
		)


class TestADeliveryThatFailed(DispatchCase):
	def test_it_waits_on_the_board_again_with_why_and_goes_out_on_another_run(self):
		_order, note = self.packed()
		trip, secret = self.on_a_run([note])
		with self.assertRaises(frappe.ValidationError):
			phone.not_delivered(secret, note.name, "  ")
		answer = phone.not_delivered(secret, note.name, "Nobody was there")
		self.assertEqual(answer["run"]["bring_back"], [note.customer_name])
		self.assertIn("Nobody was there", self.on_the_board(note)["came_back"])
		page = desk.run(trip)
		self.assertEqual(
			(page["next"]["tone"], page["next"]["buttons"][0]["route"]),
			("orange", f"{board.PAGE}/{note.name}"),
		)

		again, secret = self.on_a_run([note])
		self.assertIsNone(self.on_the_board(note))
		self.assertEqual(desk.run(trip)["next"]["tone"], "green")
		phone.delivered(secret, note.name)
		self.assertIsNone(self.on_the_board(note))
		self.assertEqual(frappe.db.get_value("Delivery Note", note.name, "delivery_trip"), again)

	def test_given_up_and_delivered_after_all_on_the_same_run(self):
		_order, note = self.packed()
		_order, other = self.packed()
		trip, secret = self.on_a_run([note, other])
		phone.not_delivered(secret, note.name, "Nobody was there")
		phone.delivered(secret, note.name)
		self.assertIsNone(self.on_the_board(note))
		self.assertFalse(self.stop(note, "failed_on").failed_on)
		self.assertEqual(frappe.db.get_value("Delivery Note", note.name, "delivery_trip"), trip)

	def test_given_up_and_on_another_run_since_is_not_this_rider_s_any_more(self):
		_order, note = self.packed()
		_order, other = self.packed()
		_trip, secret = self.on_a_run([note, other])
		phone.not_delivered(secret, note.name, "Nobody was there")
		self.on_a_run([note], leaves=False)
		with self.assertRaisesRegex(frappe.ValidationError, "another run"):
			phone.delivered(secret, note.name)

	def test_the_shop_writes_it_down_for_a_rider_who_rings(self):
		self.configure(require_delivery_code=1)
		_order, note = self.packed()
		_order, other = self.packed()
		trip, _secret = self.on_a_run([note, other])
		desk.say(trip, note.name, "failed", why="The address was not found")
		self.assertEqual(self.stop(note, "said_by").said_by, "dispatch.stock_user@example.test")
		page = desk.say(trip, other.name, "delivered")
		self.assertEqual([drop["state"] for drop in page["drops"]], ["failed", "delivered"])
		self.assertIn("Written down by", page["drops"][1]["words"])


class TestTheCash(DispatchCase):
	def test_cash_only_when_riders_collect_it_and_within_the_limit(self):
		_order, note = self.packed()
		_trip, secret = self.on_a_run([note])
		phone.delivered(secret, note.name, cash=100)
		self.assertFalse(self.stop(note, "payment_entry").payment_entry)

		self.configure(riders_collect_cash=1, rider_cash_limit=150)
		_order, second = self.packed()
		_order, third = self.packed()
		_trip, secret = self.on_a_run([second, third])
		self.assertEqual(phone.view(secret)["drops"][0]["to_collect"], 100)
		phone.delivered(secret, second.name, cash=100)
		entry = frappe.get_doc("Payment Entry", self.stop(second, "payment_entry").payment_entry)
		self.assertEqual((entry.docstatus, entry.paid_to, entry.paid_amount), (0, self.cash, 100))
		with self.assertRaises(frappe.ValidationError):
			phone.delivered(secret, third.name, cash=100)
		self.assertEqual(frappe.db.get_value("Delivery Stop", {"delivery_note": third.name}, "visited"), 0)
		with self.assertRaises(frappe.ValidationError):
			phone.delivered(secret, third.name, cash=100.5)

	def test_cash_is_counted_and_booked_in_one_press_and_the_rider_may_hold_new_cash(self):
		till = self.rider_cash_account("Dispatch Till Cash")
		self.configure(riders_collect_cash=1, rider_cash_limit=150, cash_handed_in_to=till)
		_order, first = self.packed()
		_order, second = self.packed()
		trip, secret = self.on_a_run([first, second])
		phone.delivered(secret, first.name, cash=100)
		self.assertEqual(cash.held_by(self.driver), 100)
		with self.assertRaisesRegex(frappe.ValidationError, r"<a href="):
			accounts.take_in(trip, "90")
		self.assertEqual(
			frappe.db.get_value(
				"Payment Entry", self.stop(first, "payment_entry").payment_entry, "docstatus"
			),
			0,
		)
		page = accounts.take_in(trip, "100")
		self.assertTrue(page["cash"]["taken_in"])
		self.assertEqual(
			frappe.db.get_value(
				"Payment Entry", self.stop(first, "payment_entry").payment_entry, "docstatus"
			),
			1,
		)
		journal = frappe.get_doc("Journal Entry", frappe.db.get_value(RUN, trip, "hand_in_entry"))
		self.assertEqual(
			(journal.docstatus, sorted((r.account, r.debit, r.credit) for r in journal.accounts)),
			(1, sorted([(till, 100, 0), (self.cash, 0, 100)])),
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Nothing is left"):
			accounts.take_in(trip, "100")
		# What was counted is held no longer: the second door is within the limit again.
		self.assertEqual(cash.held_by(self.driver), 0)
		phone.delivered(secret, second.name, cash=100)
		self.assertIn(f"run/{trip}", [row["go"] for row in cash.home_group()["rows"]])
		accounts.take_in(trip, "100")
		self.assertNotIn(f"run/{trip}", [row["go"] for row in cash.home_group()["rows"]])

	def test_a_payment_that_was_corrected_is_what_is_counted(self):
		till = self.rider_cash_account("Dispatch Till Cash")
		self.configure(riders_collect_cash=1, rider_cash_limit=500, cash_handed_in_to=till)
		_order, note = self.packed()
		trip, secret = self.on_a_run([note])
		phone.delivered(secret, note.name, cash=100)
		payment = frappe.get_doc("Payment Entry", self.stop(note, "payment_entry").payment_entry)
		payment.paid_amount = payment.received_amount = 90
		payment.references[0].allocated_amount = 90
		payment.save()
		accounts.take_in(trip, "90")
		journal = frappe.db.get_value(RUN, trip, "hand_in_entry")
		self.assertEqual(frappe.db.get_value("Journal Entry", journal, "total_debit"), 90)

	def test_cash_is_not_taken_in_while_riders_do_not_collect_it(self):
		_order, note = self.packed()
		trip, _secret = self.on_a_run([note])
		with self.assertRaises(frappe.ValidationError):
			accounts.take_in(trip, "100")


class TestTheCourier(DispatchCase):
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
		self.assertIn(note.name, [row["delivery_note"] for row in manager.ready()["orders"]])
		with self.assertRaises(frappe.ValidationError):
			manager.send_by_courier([note.name], "Swoove")
		said = {note.name: {"weight": 1.5, "count": 2}}
		for nothing in ({"weight": 0, "count": 1}, {"weight": 1, "count": -1}):
			with self.assertRaises(frappe.ValidationError):
				manager.send_by_courier([note.name], "Yango", {note.name: nothing})
		made = manager.send_by_courier([note.name], "Yango", frappe.as_json(said))["shipments"][note.name]
		shipment = frappe.get_doc("Shipment", made)
		self.assertEqual([(row.weight, row.count) for row in shipment.shipment_parcel], [(1.5, 2)])
		self.assertEqual(
			(shipment.docstatus, shipment.carrier, shipment.delivery_customer), (0, "Yango", note.customer)
		)
		self.assertEqual([row.delivery_note for row in shipment.shipment_delivery_note], [note.name])
		self.assertNotIn(note.name, [row["delivery_note"] for row in manager.ready()["orders"]])
		self.assertEqual(manager.send_by_courier([note.name], "Bolt")["shipments"][note.name], made)
		self.assertEqual(manager.ready()["couriers"], ["Yango", "Bolt"])

	def test_a_couriers_shipment_has_all_that_erpnext_wants_when_it_goes(self):
		"""Until 31 Dec 2026 the last press of the storekeeper, Say it is with the courier, ended in ERPNext's
		refusal: nobody handed the parcel over, the courier had nobody to phone, and no parcel stood there."""
		self.configure(pickup_address=self.shop_address(), couriers="Yango")
		_order, note = self.packed()
		for contact in frappe.get_all(
			"Dynamic Link",
			{"parenttype": "Contact", "link_doctype": "Customer", "link_name": note.customer},
			pluck="parent",
		):
			frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
		made = manager.send_by_courier([note.name], "Yango", {note.name: {"weight": 1}})
		shipment = frappe.get_doc("Shipment", made["shipments"][note.name])
		self.assertEqual(shipment.pickup_contact_person, "dispatch.stock_manager@example.test")
		self.assertEqual(
			frappe.db.get_value(
				"Dynamic Link",
				{"parenttype": "Contact", "parent": shipment.delivery_contact_name},
				"link_name",
			),
			note.customer,
		)
		self.assertTrue(shipment.pickup_address and shipment.delivery_address)
		shipment.submit()
		self.assertEqual(shipment.status, "Submitted")
