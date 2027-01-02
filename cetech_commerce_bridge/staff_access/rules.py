# Copyright (c) 2027, CETECH Ghana
# License: MIT. See license.txt

"""What a set of roles lets one person do, in words, and which two things one person should not do alone.

The same rules as CETECH-ERPNext `erpnext/staff/role_profiles.py`, which the audit of 2 January 2027 was
made with: change both. Nothing here reads the database.
"""

ADMIN = "System Manager"
# Roles that Frappe gives every login by itself.
AUTOMATIC = ("All", "Desk User", "Guest")

# What one person can do, as the permission rules of the site say it: any one of the pairs is enough.
ABLE = {
	"Give logins their rights": (("User", "write"), ("Role Profile", "write")),
	"Change suppliers": (("Supplier", "write"), ("Supplier", "create")),
	"Order goods": (("Purchase Order", "submit"),),
	"Write orders to suppliers": (("Purchase Order", "create"),),
	"Receive goods": (("Purchase Receipt", "submit"),),
	"Hand out goods": (("Delivery Note", "submit"),),
	"Correct the stock count": (("Stock Reconciliation", "submit"),),
	"Book suppliers' bills": (("Purchase Invoice", "submit"),),
	"Book payments": (("Payment Entry", "submit"),),
	"Book by hand in the journal": (("Journal Entry", "submit"),),
	"Close a till": (("POS Closing Entry", "submit"),),
	"Sell": (("Sales Order", "submit"), ("Sales Invoice", "submit")),
	"Set prices": (("Item Price", "write"),),
	"Change employee records": (("Employee", "write"),),
	"Book pay": (("Salary Slip", "submit"), ("Payroll Entry", "submit")),
	"Write products": (("PIM Product Model", "create"),),
}

# (one thing, the other, high or medium, what could happen)
CLASHES = (
	("Give logins their rights", "Book payments", "high", "could give themselves any right and move money"),
	(
		"Give logins their rights",
		"Book by hand in the journal",
		"high",
		"could give themselves any right and change the books",
	),
	("Change suppliers", "Book payments", "high", "could make a supplier and pay it"),
	("Order goods", "Book payments", "high", "could order and pay without a second person"),
	("Order goods", "Book suppliers' bills", "high", "could order and book the bill without a second person"),
	("Receive goods", "Book payments", "high", "could say goods came and pay for them"),
	("Change employee records", "Book pay", "high", "could make an employee and pay them"),
	("Book pay", "Book payments", "high", "could book pay and pay it out"),
	("Close a till", "Book by hand in the journal", "high", "could hide a missing amount"),
	("Write orders to suppliers", "Order goods", "medium", "can approve their own order"),
	("Order goods", "Receive goods", "medium", "could order and say it came"),
	("Hand out goods", "Correct the stock count", "medium", "could hand out goods and write them off"),
	("Set prices", "Sell", "medium", "could lower a price and sell at it"),
)

# What the ready-made Role Profiles are for. A profile that is not here is shown with its name alone.
ABOUT = {
	"Employee Self-Service": "Own record, own leave, own expenses",
	"Management View": "Reads sales, buying, stock and the books. Changes nothing",
	"Shop Manager": "Runs one shop: sales, its goods, the till, web orders",
	"Team Leader": "Says yes or no to the leave and expenses of their own people",
	"Finance Manager": "The books, taxes, limits, closing of a period",
	"Accountant": "Invoices, suppliers' bills, payments, bank and journal",
	"Price Keeper": "Selling prices and price lists",
	"Cashier": "Sells at the till and closes their own shift",
	"Sales Executive": "Quotations, orders, customers, web orders",
	"Sales Manager": "The same, and decides on stopped orders",
	"Customer Support": "Answers customers and finds their orders",
	"Storekeeper": "Receives, checks, moves, packs and hands over goods",
	"Warehouse Supervisor": "The same, and counts and corrects the stock",
	"Buyer": "Asks for prices and writes orders to suppliers",
	"Head of Buying": "The same, approves orders and keeps suppliers",
	"HR Officer": "Employee records, leave, attendance",
	"HR Manager": "All of HR, and pay",
	"Product Editor": "Adds products, their texts and pictures",
	"Product Reviewer": "Checks what editors send",
	"Product Manager": "Approves products and sends them to the shops",
	"System Administrator": "Logins, rights and settings: an administrator",
}


def may(roles, rules, right):
	"""Whether these roles, with the ones everybody has, give a right on every record of one kind (not only
	on one's own)."""
	mine = {*roles, *AUTOMATIC}
	return any(
		rule.get("role") in mine
		and rule.get(right)
		and not int(rule.get("permlevel") or 0)
		and not rule.get("if_owner")
		for rule in rules
	)


def able(roles, rules_of):
	"""What the holder of these roles can do, in the order of ABLE. `rules_of(kind)`: the rules in force."""
	return [
		what
		for what, pairs in ABLE.items()
		if any(may(roles, rules_of(kind), right) for kind, right in pairs)
	]


def clashes(abilities):
	return [
		{"one": one, "other": other, "weight": weight, "why": why}
		for one, other, weight, why in CLASHES
		if one in abilities and other in abilities
	]


def empty_kinds(roles, standard, own):
	"""The kinds of record that ERPNext lets these roles read and this site does not: where a site has rules
	of its own for a kind of record, the standard ones count no more. {kind: rules} twice. What everybody
	may read is not counted: it says nothing about these roles."""

	def meant_for_them(rule):
		return (
			rule.get("role") in roles
			and rule.get("read")
			and not int(rule.get("permlevel") or 0)
			and not rule.get("if_owner")
		)

	return sorted(
		kind
		for kind, rules in own.items()
		if any(map(meant_for_them, standard.get(kind, ()))) and not may(roles, rules, "read")
	)
