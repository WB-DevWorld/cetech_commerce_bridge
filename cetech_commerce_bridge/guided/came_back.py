"""Goods of a shop's order that a customer had and that came back into stock.

ERPNext takes what came back off what was delivered, so its Sales Order says "To Deliver" again, and a
storekeeper would be asked to pack the same goods a second time. Sometimes that is right (another
piece for a broken one, a parcel that never reached the customer), and mostly it is not: the customer
gets the money back. Nothing in ERPNext says which. So the order leaves the lists of what is to be
packed, and sales staff say it, in one press:

- **Nothing more is sent** closes the Sales Order with ERPNext's own Close, and keeps what was agreed
  as a comment on it. It can be opened again there.
- **Send it again** makes a new Delivery Note, and from its draft on the order goes its usual way.

A parcel whose courier said that it failed is not asked about here: its order leads to a second try
by itself (guided/courier.py). Nothing is kept for all this: it is read from ERPNext's own numbers.
"""

import frappe
from frappe import _
from frappe.utils import flt, format_date, strip_html

from cetech_commerce_bridge.collection import DELIVERABLE
from cetech_commerce_bridge.guided import addresses

SALES_ORDER = "Sales Order"
NOTE = "Delivery Note"
CLOSED = "Closed"
CASE = "came_back"
OVER = "came_back_and_closed"
NOTHING_MORE = "nothing_more"
SAID = "Nothing more is sent."
MOST_NAMED = 3
A_BIT = 0.0001


def pieces(sales_orders):
	"""``{sales order: [{item, pieces}]}`` of the submitted Sales Orders where all that is not delivered
	was delivered once and came back. An order of which something never left is not among them: it goes on
	being packed."""
	names = [name for name in sales_orders if name]
	if not names:
		return {}
	found, unsent = {}, set()
	for row in frappe.db.sql(
		"""select line.parent, line.item_name, line.item_code, line.uom, line.returned_qty,
			line.qty - line.delivered_qty as missing
		from `tabSales Order Item` line join `tabSales Order` so on so.name = line.parent
		where line.parent in %s and so.docstatus = 1 and so.skip_delivery_note = 0
			and line.delivered_by_supplier = 0
			and line.qty - line.delivered_qty > %s
		order by line.parent, line.idx""",
		(tuple(names), A_BIT),
		as_dict=True,
	):
		if flt(row.missing) > flt(row.returned_qty) + A_BIT:
			unsent.add(row.parent)
			continue
		found.setdefault(row.parent, []).append(
			frappe._dict(item=row.item_name or row.item_code, pieces=flt(row.missing), uom=row.uom)
		)
	return {name: rows for name, rows in found.items() if name not in unsent}


def undecided(sales_orders):
	"""The same for the open Sales Orders where nobody has said yet what happens: no new Delivery Note
	is made, and no courier said that the delivery failed."""
	found = pieces(sales_orders)
	if not found:
		return {}
	names = tuple(found)
	decided = set(
		frappe.db.sql_list(
			f"""select name from `tab{SALES_ORDER}` where name in %s and status in ('On Hold', 'Closed')""",
			(names,),
		)
	)
	decided.update(
		frappe.db.sql_list(
			"""select distinct line.against_sales_order from `tabDelivery Note Item` line
			join `tabDelivery Note` dn on dn.name = line.parent
			where line.against_sales_order in %s and dn.docstatus = 0 and dn.is_return = 0""",
			(names,),
		)
	)
	decided |= _failed(names)
	return {name: rows for name, rows in found.items() if name not in decided}


def waits(sales_order):
	"""Whether this Sales Order (its row, as guided/orders.py read it) waits for that answer."""
	return bool(
		sales_order
		and sales_order.docstatus == 1
		and flt(sales_order.per_delivered) < 100
		and undecided([sales_order.name])
	)


def _failed(sales_orders):
	"""Those whose last return is of a delivery that failed, as the courier's Shipment says it."""
	from cetech_commerce_bridge.guided.orders import FAILED_DELIVERY

	last = {}
	for order, delivered, _when in frappe.db.sql(
		"""select distinct line.against_sales_order, back.return_against, back.creation
		from `tabDelivery Note Item` line join `tabDelivery Note` back on back.name = line.parent
		where line.against_sales_order in %s and back.docstatus = 1 and back.is_return = 1
		order by back.creation""",
		(tuple(sales_orders),),
	):
		last[order] = delivered
	if not last:
		return set()
	failed = set(
		frappe.db.sql_list(
			"""select distinct carried.delivery_note from `tabShipment Delivery Note` carried
			join `tabShipment` parcel on parcel.name = carried.parent
			where carried.delivery_note in %s and parcel.docstatus = 1 and parcel.tracking_status in %s""",
			(tuple(last.values()), tuple(FAILED_DELIVERY)),
		)
	)
	return {order for order, delivered in last.items() if delivered in failed}


def words(rows):
	"""What came back, in a few words: "2 x Cordless drill, 1 x Bulb"."""
	said = [f"{flt(row.pieces):g} x {row.item}" for row in rows[:MOST_NAMED]]
	if len(rows) > MOST_NAMED:
		said.append(_("{0} more").format(len(rows) - MOST_NAMED))
	return ", ".join(said)


def say_so(card, order, facts):
	"""The card of an order whose goods came back. Returns True where goods came back, so that nothing is
	said about goods to pack; ``facts.back`` says whether somebody decided what happens with them."""
	sales_order = facts.sales_order
	if not sales_order or sales_order.docstatus != 1 or facts.get("withdrawn"):
		return False
	if flt(sales_order.per_delivered) >= 100 or not facts.returns:
		return False
	name = sales_order.name
	over = sales_order.status == CLOSED
	rows = (pieces if over else undecided)([name]).get(name)
	if not rows:
		return False
	facts.back = OVER if over else CASE
	if order.intake_state in DELIVERABLE:
		(_over if over else _ask)(card, facts, rows)
	# Else a payment to check or a question of the shop comes first.
	return True


def _ask(card, facts, rows):
	sales_order = facts.sales_order
	decides = bool(frappe.has_permission(SALES_ORDER, "submit", doc=sales_order.name))
	last = facts.returns[-1]
	first = _before_it_is_closed(facts)
	card.update(
		tone="orange",
		case=CASE,
		title=_("Say whether it is sent again"),
		why=_("{0} came back on {1}. Nobody is asked to pack it again until somebody says so.").format(
			words(rows), format_date(last.posting_date, "d MMM yyyy")
		),
		tip=_("Does the customer get money back? Give it back at the shop: the store app never sends money."),
		who=None,
		buttons=[],
	)
	if not decides:
		card["who"] = _("Someone with the Sales User or Sales Manager role says it.")
		card["waits_for"] = _("for sales staff to say whether it is sent again")
	elif first:
		card["who"] = first
		card["waits_for"] = _("for its invoice, by accounts")
	else:
		card["buttons"].append(
			{
				"action": NOTHING_MORE,
				"label": _("Nothing more is sent"),
				"ask": _("What did you agree with the customer?"),
				"does": _(
					"It closes the Sales Order and keeps your words on it. No stock and no money moves. It can be opened again there."
				),
			}
		)
	if frappe.has_permission(NOTE, "create") and not addresses.of_selling(sales_order):
		card["buttons"].append(
			{
				"action": "make_note",
				"make_note": 1,
				"minor": 1,
				"label": _("Send it again"),
				"doctype": SALES_ORDER,
				"name": sales_order.name,
				"ask": None,
				"does": _(
					"It opens a new Delivery Note with what came back. It is a draft: nothing leaves stock yet."
				),
			}
		)


def _before_it_is_closed(facts):
	"""What accounts do first, in a sentence: ERPNext takes no invoice for a closed Sales Order, and what
	the customer kept is still to be invoiced."""
	sent = [row.name for row in facts.notes if row.docstatus == 1]
	if sent and frappe.db.exists(
		NOTE, {"name": ("in", sent), "status": ("in", ("To Bill", "Partially Billed"))}
	):
		return _(
			"Accounts first book the invoice for what the customer kept: ERPNext takes none once the Sales Order is closed. After that you can say that nothing more is sent."
		)
	return None


def _over(card, facts, rows):
	card.update(
		tone="green",
		case=OVER,
		title=_("Nothing more is sent"),
		why=_("{0} came back, and the Sales Order is closed.").format(words(rows)),
		tip=None,
		who=None,
	)
	for button in card.get("buttons") or []:
		button.update(
			minor=1,
			does=_(
				"It opens the Sales Order. Is it sent again after all? Choose Status, then Re-open, there."
			),
		)


@frappe.whitelist(methods=["POST"])
def nothing_more(sales_order, note):
	"""What came back is not sent again: ERPNext's own Close on the Sales Order, by whoever ERPNext lets
	do it (the right to submit it), with what was agreed as a comment on it."""
	from cetech_commerce_bridge.woocommerce.orders import _what_was_done

	note = _what_was_done(note)
	doc = frappe.get_doc(SALES_ORDER, sales_order)
	doc.check_permission("submit")
	if doc.name not in undecided([doc.name]):
		frappe.throw(
			_("Nothing of this order came back that waits for an answer. Reload the page."),
			frappe.ValidationError,
		)
	doc.update_status(CLOSED)
	doc.add_comment("Comment", f"{_(SAID)} {frappe.utils.escape_html(note)}")
	return doc.name


def said(sales_order):
	"""``[(when, who, words)]``: each time somebody said that nothing more is sent."""
	return [
		(row.creation, row.comment_email or row.owner, " ".join(strip_html(row.content or "").split()))
		for row in frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": SALES_ORDER,
				"reference_name": sales_order,
				"comment_type": "Comment",
				"content": ("like", f"%{_(SAID)}%"),
			},
			fields=["creation", "comment_email", "owner", "content"],
			order_by="creation asc",
		)
	]
