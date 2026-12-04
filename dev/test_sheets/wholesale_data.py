# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Stand-in data for the wholesale sheet (docs/test_sheets/WHOLESALE_TEST_SHEET.md).

The stand-in shop answers for B2BKing as B2BKing Pro 5.6.80 does: its status route gives the
numbers of the store's groups, `{"active": true, "version": "5.6.80", "group_ids": [...]}`, and the
shop's public list `b2bking_group` gives their names. Group numbers are the training shop's own.
"""

import frappe
from frappe.utils import cint
from sheets_base import (
	CONNECTION,
	GOVERNMENT_GROUP,
	TERRITORY,
	WHOLESALE,
	WHOLESALE_STORE,
	StandInShop,
	line,
	order,
	read_into,
	say,
	set_price,
	shop_in_place,
	show_orders,
	store_product,
)

from cetech_commerce_bridge.woocommerce.b2bking import read_groups
from cetech_commerce_bridge.woocommerce.price_lines import read_price_rules

FIRST = {49179: "B2B Users", 49242: "Wholesaler", 49215: "Distributor"}
# The second reading: 49179 renamed at the store, 49215 gone, 49300 new.
AGAIN = {49179: "Trade customers", 49242: "Wholesaler", 49300: "VIP"}
ORDERS = (8201, 8202, 8203, 8204, 8205)


def group_shop(groups, status=None):
	"""B2BKing's two answers: the status route with the numbers, the public list with the names."""
	if status is None:
		status = {"active": True, "version": "5.6.80", "group_ids": list(groups)}
	names = [{"id": number, "title": {"rendered": name}} for number, name in groups.items()]
	return StandInShop(answers={"b2bking/status": status}, public={"b2bking_group": names})


def show_groups():
	say("Group   Name at the Store    Customer Group       Price List           Still at the Store")
	for row in frappe.get_doc(CONNECTION, WHOLESALE_STORE).b2bking_groups:
		say(
			f"{row.group_number:<7} {row.group_name or '':<20} {row.customer_group or '':<20} "
			f"{row.price_list or '':<20} {'yes' if cint(row.at_store) else 'no'}"
		)


def reading(shop):
	"""Read the B2BKing groups as the button does, with the stand-in in place of the shop."""
	try:
		found = read_groups(WHOLESALE_STORE, client=shop, commit=False)
	except frappe.ValidationError as exc:
		frappe.db.rollback()
		frappe.clear_messages()
		say(f"Refused, as the button would say: {exc}")
	else:
		frappe.db.commit()
		say(
			f"{found['groups']} groups found at the store, {found['new']} new, "
			f"{found['gone']} no longer at the store."
		)
	show_groups()


def groups_first():
	reading(group_shop(FIRST))


def groups_again():
	reading(group_shop(AGAIN))


def groups_odd():
	"""An answer not in B2BKing's shape: a bare list of numbers."""
	reading(group_shop(AGAIN, status=[49179, 49242]))


def prices_gone():
	"""A person sets the drill's wholesale price to nought and removes the saw's."""
	set_price("SHEET-DRILL", WHOLESALE, 0)
	set_price("SHEET-SAW", WHOLESALE, None)
	frappe.db.commit()
	say(f"In {WHOLESALE}: SHEET-DRILL now 0.00; SHEET-SAW's price removed; SHEET-ROPE left at 12.00.")


def prices_back():
	set_price("SHEET-DRILL", WHOLESALE, 8.50)
	set_price("SHEET-SAW", WHOLESALE, 350.00)
	frappe.db.commit()
	say(f"In {WHOLESALE}: SHEET-DRILL 8.50 and SHEET-SAW 350.00 again.")


def wholesale_order(number, group, b2b="yes", customer=None):
	record = order(
		number, [line("SHEET-DRILL", 2, 8.50, number * 10 + 1)], "17.00", customer_id=number + 1000
	)
	record["meta_data"] = [
		{"id": 1, "key": "b2bking_is_b2b_order", "value": b2b},
		{"id": 2, "key": "b2bking_b2b_group", "value": str(group)},
	]
	return record


def known_customer():
	"""A Customer a person put in Sheets Government, with the email the store gives."""
	name = "Sheets Buyer 8203"
	if not frappe.db.exists("Customer", name):
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": name,
				"customer_type": "Individual",
				"customer_group": GOVERNMENT_GROUP,
				"territory": TERRITORY,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "Sheets",
				"last_name": "Buyer 8203",
				"email_ids": [{"email_id": "buyer8203@sheets.test", "is_primary": 1}],
				"links": [{"link_doctype": "Customer", "link_name": name}],
			}
		).insert(ignore_permissions=True)
	return name


def orders_step():
	"""Five made-up orders: four wholesale ones (B2BKing's two order fields) and a retail one."""
	say(f"A Customer a person keeps in {GOVERNMENT_GROUP}: {known_customer()}.")
	read_into(
		WHOLESALE_STORE,
		[
			wholesale_order(8201, 49242),
			wholesale_order(8202, 49242),
			wholesale_order(8203, 49242),
			wholesale_order(8204, 0, b2b="no"),
			wholesale_order(8205, 49179),
		],
	)
	show_orders(WHOLESALE_STORE, ORDERS)


def holding_list():
	"""What the store's products hold for B2BKing, as Bring in products keeps them."""
	group, sale, tiers = (
		"b2bking_regular_product_price_group_{0}",
		"b2bking_sale_product_price_group_{0}",
		"b2bking_product_pricetiers_group_{0}",
	)
	store_product(
		WHOLESALE_STORE,
		"SHEET-DRILL",
		7001,
		"10.00",
		[(group.format(49242), "8.50"), (sale.format(49242), "8"), (group.format(49179), "9")],
	)
	store_product(
		WHOLESALE_STORE,
		"SHEET-SAW",
		7002,
		"400.00",
		[(group.format(49242), "300"), (tiers.format("b2c"), "3:380;")],
	)
	store_product(WHOLESALE_STORE, "SHEET-ROPE", 7003, "15.00", [(tiers.format(49242), "5:11;")])
	# A product the PIM does not know: no ERPNext Item.
	store_product(WHOLESALE_STORE, None, 7009, "20.00", [(group.format(49242), "18")])
	frappe.db.commit()
	say(
		"Store products as Bring in products keeps them: 7001 SHEET-DRILL, 7002 SHEET-SAW, 7003 SHEET-ROPE, 7009 (no ERPNext Item)."
	)


RULES = [
	{
		"id": 9101,
		"status": "publish",
		"title": {"rendered": "Wholesale five off"},
		"meta": {
			"b2bking_rule_what": ["discount_percentage"],
			"b2bking_rule_who": ["group_49242"],
			"b2bking_rule_applies": ["cart_total"],
			"b2bking_rule_howmuch": ["5"],
			"b2bking_rule_conditions": ["cart_total_quantity;greater;9"],
		},
	}
]


def show_lines(store, note):
	say(f"What the Last Reading of Price Rules Found: {note}")
	for row in frappe.get_all(
		"Bridge Store Price Line",
		filters={"external_instance": store},
		fields=[
			"title",
			"source",
			"agreement",
			"from_quantity",
			"to_quantity",
			"store_value",
			"erpnext_value",
			"detail",
		],
		order_by="source, title",
	):
		say(f"- {row.title} | {row.source} | {row.agreement}")
		if row.store_value or row.erpnext_value:
			say(f"    At the Store: {row.store_value or '-'}; In ERPNext: {row.erpnext_value or '-'}")
		if row.from_quantity or row.to_quantity:
			# 0 is the store app's way of keeping a quantity price with no end, as the page says it.
			up_to = f"{row.to_quantity:g}" if row.to_quantity else "no upper limit"
			say(f"    From Quantity {row.from_quantity:g}, Up to Quantity {up_to}")
		if row.detail:
			say("    " + row.detail.replace("\n", "\n    "))


def price_rules():
	"""Read the store's price rules as the button does, with the stand-in in place of the shop."""
	holding_list()
	with shop_in_place(StandInShop(public={"b2bking_rule": RULES})):
		found = read_price_rules(WHOLESALE_STORE)
	say(f"Lines listed: {found['lines']}.")
	show_lines(WHOLESALE_STORE, found["note"])


STEPS = {
	"wholesale-groups-first": groups_first,
	"wholesale-groups-again": groups_again,
	"wholesale-groups-odd": groups_odd,
	"wholesale-prices-gone": prices_gone,
	"wholesale-prices-back": prices_back,
	"wholesale-orders": orders_step,
	"wholesale-price-rules": price_rules,
}
