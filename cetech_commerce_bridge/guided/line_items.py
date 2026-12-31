# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order that stops because ERPNext cannot take one of its products: which product, why, and one press.

A shop sells thousands of products, and some of them stand in ERPNext switched off, under another code,
as a product with versions, or not at all. Such an order waits under Orders that need help. Its page said
what ERPNext had answered and left the rest to the person: the product was to be found by its code in a
list that hides switched-off products, and a code that was corrected at the shop was not read again,
because the shop tells of an order only when the order itself changed.

Now the page looks at the products itself, says for the first one what is wrong and what puts it right,
and does what can be done in one press: **Switch it on in ERPNext**, or **Add it to ERPNext** with the
shop's code and name filled in. Both make the draft Sales Order straight after. **Read the order from the
shop again** does so for a code that was corrected at a WooCommerce shop, and makes the draft
(`orders.read_again`). **It is ...** says once and for all which product of ERPNext one of the shop's is
(the connection's Shop Products under Another Item Code), where ERPNext has more than one for it.

It gives nobody a right: ERPNext's own rules for Item decide who may switch one on or add one, and a
person without them reads whom to ask.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of
from cetech_commerce_bridge.woocommerce import admin_pages

ORDER = "Bridge Store Order"
ITEM = "Item"
CONNECTION = "Bridge Store Connection"
OFF, VERSIONS, UNKNOWN, TWO, NO_UNIT = "off", "versions", "unknown", "two", "no unit"
SWITCH_ON = "cetech_commerce_bridge.guided.line_items.switch_on"
IT_IS = "cetech_commerce_bridge.guided.line_items.it_is"
VERSIONS_NAMED = 6
# The card's case where something is to be found out or put right at the shop before a press helps: the
# row of a list then says that, and not the press.
CASE = "line_item"
# How many products under the shop's number are named on the card.
MOST_NAMED = 5


def _lines_of(order):
	from cetech_commerce_bridge import simple

	return simple._lines(order, simple._record(order))


def stopped_lines(lines):
	"""The lines that no Sales Order can name, as they stand on the order, each with its ``case``."""
	items = {
		row.name: row
		for row in frappe.get_all(
			ITEM,
			filters={"name": ("in", [line["item"] for line in lines if line["item"]] or [""])},
			fields=["name", "item_name", "disabled", "has_variants"],
		)
	}
	stopped = []
	for line in lines:
		if line.get("charge"):
			# No product: it is booked under the shop's Item for a Charge on Its Own.
			continue
		item = items.get(line["item"])
		if not item:
			case = TWO if line.get("either") else NO_UNIT if line.get("no_unit") else UNKNOWN
		elif cint(item.disabled):
			case = OFF
		elif cint(item.has_variants):
			case = VERSIONS
		else:
			continue
		if not any(line["code"] == before["code"] and case == before["case"] for before in stopped):
			stopped.append({**line, "case": case, "item_name": item and item.item_name})
	return stopped


def say_so(card, order, lines=()):
	"""Say on the card what is wrong with the first product that stops this order, and what puts it right.
	``lines`` as ``simple._lines`` gives them, where the page has them already. True when the card is about
	a product now."""
	if order.sales_order or cint(order.payment_problem) or order.intake_state != "Needs a Person":
		return False
	lines = lines or _lines_of(order)
	stopped = stopped_lines(lines)
	if not stopped:
		return _all_in_order(card, order, lines)
	line = stopped[0]
	make = [button for button in card["buttons"] if button.get("action") == "make"]
	rest = [button for button in card["buttons"] if button.get("action") != "make"]
	# Only a WooCommerce shop is read once more: there the product's code is typed in by hand.
	corrects = kind_of(order.external_instance) != MEDUSA and bool(make)
	if corrects:
		make = [
			{
				**make[0],
				"label": _("Read the order from the shop again"),
				"does": _("If its products are right by then, the draft Sales Order is made."),
			}
		]
	# Where the code is put right at the shop, the product's page there is one press away.
	at_shop = admin_pages.product_button(order, line) if corrects else []
	if line["case"] == OFF:
		title, why, first, tip = _off(order, line, at_shop, corrects, bool(make))
	elif line["case"] == VERSIONS:
		title, why, first, tip = _versions(line, at_shop, corrects)
	elif line["case"] == TWO:
		title, why, first, tip = _two(order, line)
		# Reading the order again changes nothing here: a person has to say which one it is.
		make = _lesser(make)
		if not first:
			card["who"] = _("A System Manager says which one it is.")
	elif line["case"] == NO_UNIT:
		title, why, first, tip = _no_unit(line)
	else:
		title, why, first, tip = _unknown(order, line, at_shop, corrects)
	if len(stopped) > 1:
		others = ", ".join(str(other["name"] or other["code"]) for other in stopped[1:4])
		why += " " + _("After it, also: {0}.").format(others)
	leads = [button for button in first if not button.get("minor")]
	lesser = [button for button in first if button.get("minor")]
	again = make if corrects or not leads else []
	card.update(
		title=title,
		why=why,
		tip=tip,
		buttons=leads + (lesser + make if line["case"] == TWO else again + lesser) + rest,
	)
	if line["case"] == TWO or all(button["action"] == admin_pages.ACTION for button in leads):
		card["case"] = CASE
	return True


def _all_in_order(card, order, lines):
	"""Its products were put right somewhere else, and the order still says what ERPNext answered before.
	Only while a product it was refused for is newer than that answer: an answer that came later is about
	something else, and stays on the page."""
	words = str(order.problem or "")
	named = [line["item"] for line in lines if str(line["code"] or line["name"]) in words]
	since = {"name": ("in", named), "modified": (">", order.modified)}
	if not named or not any(button.get("action") == "make" for button in card["buttons"]):
		return False
	if not frappe.db.exists(ITEM, since):
		return False
	card.update(
		title=_("Its products are in order now"),
		why=_("ERPNext can take every product of this order. Make its draft Sales Order."),
		tip=None,
	)
	return True


def _lesser(buttons):
	return [{**button, "minor": 1} for button in buttons]


def _off(order, line, at_shop, corrects, decides):
	why = _(
		"The shop sold {0}. In ERPNext its code {1} is {2}, and that product is switched off, so no Sales Order can name it."
	).format(line["name"], line["item"], line["item_name"] or line["item"])
	buttons, tip = [], None
	if not decides:
		return _("A product of this order is switched off in ERPNext"), why, buttons, tip
	if frappe.has_permission(ITEM, "write"):
		buttons = [
			{
				"action": "post",
				"label": _("Switch it on in ERPNext"),
				"method": SWITCH_ON,
				"args": {"order": order.name, "item": line["item"]},
				"confirm": _(
					"Is {0} at the shop the same product as {1} in ERPNext, and do we sell it? It is switched on for everybody, and the draft Sales Order is made."
				).format(line["name"], line["item_name"] or line["item"]),
				"ask": None,
				"does": _("It asks once more, switches the product on, and makes the draft Sales Order."),
			}
		]
		if corrects:
			tip = _(
				"Did the shop sell something else? Then give the shop's product the code of the right product as its SKU, and press Read the order from the shop again."
			)
	else:
		tip = _("Ask whoever looks after the stock items to switch it on. Then make the draft Sales Order.")
	return _("A product of this order is switched off in ERPNext"), why, buttons + _lesser(at_shop), tip


def _versions(line, at_shop, corrects):
	rows = frappe.get_all(
		ITEM,
		filters={"variant_of": line["item"], "disabled": 0},
		fields=["name", "item_name"],
		order_by="name asc",
		limit=VERSIONS_NAMED + 1,
	)
	named = "; ".join(f"{row.name} ({row.item_name})" for row in rows[:VERSIONS_NAMED])
	if len(rows) > VERSIONS_NAMED:
		named += "; ..."
	why = _(
		"The shop sold {0} with the code {1}. In ERPNext that is a product with versions, and a Sales Order names one of them."
	).format(line["name"], line["item"])
	if named:
		why += " " + _("Its versions: {0}.").format(named)
	tip = (
		_(
			"At the shop, give the product the code of its version as SKU. If the order does not say which one, ask the customer. Then press Read the order from the shop again."
		)
		if corrects
		else _("Ask a PIM Manager to match the shop's product to its version.")
	)
	return _("Which version did the customer buy?"), why, at_shop, tip


def _two(order, line):
	"""The number at the shop and the SKU lead to two products that can both be sold: a person says which."""
	rows = _with_stock(order, line["either"])
	stocked = [row for row in rows if row.pieces > 0]
	why = _(
		"The shop sold {0}. ERPNext has two products for it: {1} under its number at the shop, and {2} under its SKU."
	).format(line["name"], *(_counted(row) for row in rows))
	if not _may_say_which(order):
		return (
			_("ERPNext has two products for this one"),
			why,
			[],
			_("Look which one it is, and tell a System Manager: they say it here, once for every order."),
		)
	# The one that is in stock leads. Where both are, or neither, a person has to look first.
	presses = [_it_is(order, line, row, minor=not (len(stocked) == 1 and row is stocked[0])) for row in rows]
	return (
		_("ERPNext has two products for this one"),
		why,
		presses,
		_(
			"Look which one it is, usually the one with stock. You say it once: every later order takes it too."
		),
	)


def _no_unit(line):
	"""The shop sells it by a unit, such as a box, that its Item had when that was written and has no more."""
	item, unit = line["no_unit"]
	why = _(
		"The shop sells {0} by the {1}, and in ERPNext {2} has no unit {1} any more. Nobody can say how many go for one."
	).format(line["name"], unit, item)
	presses, tip = (
		[],
		_("Ask whoever looks after the stock items to add the unit {0} to {1}.").format(unit, item),
	)
	if frappe.has_permission(ITEM, "write"):
		presses = [
			{
				"action": "open",
				"label": _("Add the unit {0} to it").format(unit),
				"doctype": ITEM,
				"name": item,
				"ask": None,
				"does": _(
					"It opens the product. Under Units of Measure, write {0} and how many are in one."
				).format(unit),
			}
		]
		tip = _("Then come back here and press Read the order from the shop again.")
	return _("ERPNext does not know how many are in one {0}").format(unit), why, presses, tip


def _may_say_which(order):
	return frappe.has_permission(CONNECTION, "write", doc=order.external_instance)


def _with_stock(order, items):
	"""These Items in this order, each with how many ERPNext counts in the company's shops and stores."""
	company = frappe.db.get_value(CONNECTION, order.external_instance, "order_company")
	rows = {
		row.name: row
		for row in frappe.db.sql(
			"""select item.name, item.item_name, item.disabled, coalesce(sum(if(place.name is null, 0,
				bin.actual_qty)), 0) as pieces
			from `tabItem` item left join `tabBin` bin on bin.item_code = item.name
			left join `tabWarehouse` place on place.name = bin.warehouse and place.company = %s
			where item.name in %s group by item.name, item.item_name, item.disabled""",
			(company, tuple(items)),
			as_dict=True,
		)
	}
	return [rows[item] for item in items if item in rows]


def _counted(row):
	return _("{0}, {1} in stock").format(_named(row), f"{flt(row.pieces):g}")


def _it_is(order, line, row, minor):
	number = line["numbers"][0]
	press = {
		"action": "post",
		"label": _("It is {0}").format(row.name),
		"method": IT_IS,
		"args": {"order": order.name, "number": number, "item": row.name},
		"ask": None,
		"confirm": _(
			"From now on every order of this shop for {0} takes {1} from ERPNext. Is it the same product?"
		).format(line["name"], _named(row)),
		"does": _("The shop's product is kept as this one, and the draft Sales Order is made."),
	}
	return {**press, "minor": 1} if minor else press


def _unknown(order, line, at_shop, corrects):
	title = _("ERPNext does not know this product")
	if line["code"]:
		why = _("The shop sold {0} with the code {1}, and no product in ERPNext has that code.").format(
			line["name"], line["code"]
		)
	else:
		why = _("The shop sold {0}, and the product has no code (SKU) there.").format(line["name"])
	if not corrects:
		# At a Medusa shop every product comes from the PIM: one it does not know is matched there.
		tip = (
			_("Ask a PIM Manager to match the shop's product to ours, or to add it.")
			if line["code"]
			else _("Ask a PIM Manager to match the shop's product to ours.")
		)
		return title, why, [], tip
	add = _add_button(order, line)
	if found := _under_its_number(line):
		number, rows = found
		why += " " + _("The shop's own number for it is {0}, and ERPNext has: {1}.").format(
			number, ", ".join(_named(row) for row in rows)
		)
		if add:
			# The number may be another product's by chance: adding stays possible, and is never the dark press.
			add = _lesser(add)
		if sellable := _sellable(line) if _may_say_which(order) else []:
			presses = [_it_is(order, line, row, minor=len(sellable) > 1) for row in sellable]
			return (
				title,
				why,
				presses + _lesser(at_shop) + add,
				_(
					"Is that the product? Then do not add it a second time: say so here, once for every order of this shop."
				),
			)
		return (
			title,
			why,
			at_shop + add,
			_(
				"Is that the product? Then do not add it a second time: give the shop's product that code as its SKU, and press Read the order from the shop again."
			),
		)
	same = frappe.get_all(
		ITEM, filters={"item_name": line["name"], "disabled": 0, "has_variants": 0}, pluck="name", limit=3
	)
	if same:
		why += " " + _("A product of the same name has the code {0}.").format(_(" or ").join(same))
		return title, why, at_shop, _other_code()
	if not line["code"]:
		return (
			title,
			why,
			at_shop,
			_(
				"At the shop, give the product the code it has in ERPNext as SKU. Then press Read the order from the shop again."
			),
		)
	if not add:
		words = _("Ask a PIM Manager to match the shop's product to ours, or to add it.")
		return title, why, _lesser(at_shop), words
	return title, why, add + _lesser(at_shop), _other_code()


def _add_button(order, line):
	"""The press that adds the product, in a list, or an empty list for whoever may not or without a code."""
	if not line["code"] or not frappe.has_permission(ITEM, "create"):
		return []
	return [
		{
			"action": "add_item",
			"label": _("Add it to ERPNext"),
			"item": {"item_code": line["code"], "item_name": line["name"]},
			"order": order.name,
			"ask": None,
			"does": _(
				"It opens a new product with this code and name. Once it is saved, the draft Sales Order is made."
			),
		}
	]


def _under_its_number(line):
	"""``(the shop's number, [Items])`` where ERPNext keeps this product under the shop's own number of it,
	alone or with the version behind it (``8155-42``), or None. A shop's catalogue was once brought into
	ERPNext that way: whoever adds such a product by the shop's code makes it a second time."""
	for number in line.get("numbers") or []:
		if not number.isdigit():
			continue
		rows = frappe.get_all(
			ITEM,
			or_filters=[["name", "=", number], ["name", "like", f"{number}-%"]],
			fields=["name", "item_name", "disabled", "has_variants"],
			order_by="disabled asc, name asc",
			limit=MOST_NAMED + 1,
		)
		if len(rows) > 1:
			# The product that only holds the versions is nothing an order can name.
			rows = [row for row in rows if not cint(row.has_variants)] or rows
		if rows:
			return number, rows[:MOST_NAMED]
	return None


def _sellable(line):
	"""Those of them that an order can name: ERPNext sells neither a switched-off one nor one with versions."""
	_number, rows = _under_its_number(line) or (None, [])
	return [row for row in rows if not cint(row.disabled) and not cint(row.has_variants)]


def _named(row):
	words = row.name if row.item_name in (None, "", row.name) else f"{row.name} ({row.item_name})"
	return _("{0}, switched off").format(words) if cint(row.disabled) else words


def _other_code():
	return _(
		"Is it in ERPNext under another code? Then give the shop's product that code as its SKU, and press Read the order from the shop again."
	)


@frappe.whitelist(methods=["POST"])
def it_is(order, number, item):
	"""Keep which product of ERPNext the shop's product ``number`` is, on the shop's connection, as the person
	who asks, and make the draft Sales Order. Only for a product that stops this order, and only one of those
	the page named."""
	from cetech_commerce_bridge.woocommerce import orders

	orders._check(orders.READERS)
	doc = frappe.get_doc(ORDER, order)
	line = next(
		(
			line
			for line in stopped_lines(_lines_of(doc))
			if line.get("numbers") and line["numbers"][0] == str(number) and item in _candidates(line)
		),
		None,
	)
	if not line:
		frappe.throw(_("This product does not stop the order any more. Open the order again."))
	connection = frappe.get_doc(CONNECTION, doc.external_instance)
	connection.check_permission("write")
	row = next((row for row in connection.shop_numbers if cint(row.shop_number) == cint(number)), None)
	if row:
		if row.item != item:
			# Its unit was one of the other product's.
			row.unit = None
		row.item = item
	else:
		connection.append("shop_numbers", {"shop_number": cint(number), "item": item})
	connection.save()
	return orders.make_sales_orders(names=json.dumps([order]))


def _candidates(line):
	if line["case"] == TWO:
		return line["either"]
	return [row.name for row in _sellable(line)]


@frappe.whitelist(methods=["POST"])
def switch_on(order, item):
	"""Switch on a product that stops this order, as the person who asks, and make the draft Sales Order."""
	from cetech_commerce_bridge.woocommerce import orders

	orders._check(orders.READERS)
	lines = _lines_of(frappe.get_doc(ORDER, order))
	if not any(line["case"] == OFF and line["item"] == item for line in stopped_lines(lines)):
		frappe.throw(_("This product does not stop the order any more. Open the order again."))
	product = frappe.get_doc(ITEM, item)
	product.check_permission("write")
	product.disabled = 0
	product.save()
	return orders.make_sales_orders(names=json.dumps([order]))
