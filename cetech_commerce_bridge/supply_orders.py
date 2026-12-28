# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Each business sees and supplies its own goods of an online order (Frank, 20 Dec 2026, ADR-0011).

The shop (Consolidated Businesses) sells every online order to the customer as one Sales Order.
When that order holds goods of a supplying business (the Item's "Owning business", CETECH-ERPNext
``erpnext/receipts/receipt_templates.py``) whose Company form has "Supplies the shop per online
order" ticked (``erpnext/bridge/order_tags.py``), submitting the shop's Sales Order makes, for each
such business:

1. a Purchase Order in the shop to that business's internal Supplier, for its lines only, priced from
   "Shop transfer (before VAT)" (the business's price to the shop: retail before VAT less its shop
   commission), submitted: the shop's order to the business;
2. from it, by ERPNext's own inter-company step, a **draft** Sales Order in the business's company,
   with the same storefront, platform and store order number. The business checks and submits it,
   delivers to the shop and invoices it; the shop's Purchase Invoice follows from that invoice.

A business whose box is not ticked is not ordered from: the shop sells from its own shelf (goods it
has already bought from the business), and the business reads those sales in the report "Shop sales
of our goods". So no sale is ever invoiced to the shop twice.

Never stops the submit: whatever goes wrong is noted on the shop's Sales Order for a person, and a
business already ordered from for that Sales Order is not ordered from again.
"""

import frappe
from frappe import _
from frappe.utils import flt, formatdate, getdate, nowdate

from cetech_commerce_bridge.order_tags import ONLINE, ORDER_NUMBER, PLATFORM, has_field

OWNER = "owning_company"
SUPPLIES = "supplies_online_orders"
TRANSFER_LIST = "Shop transfer (before VAT)"


def lines_by_owner(sales_order, ticked=True):
	"""``{business: [Sales Order Item rows]}``: the businesses that own an Item of this order and are not
	the order's company, with "Supplies the shop per online order" ticked (``ticked=False``: not ticked)."""
	if not has_field("Item", OWNER) or not has_field("Company", SUPPLIES):
		return {}
	codes = sorted({row.item_code for row in sales_order.get("items") or [] if row.item_code})
	owners = dict(
		frappe.get_all("Item", filters={"name": ["in", codes or [""]]}, fields=["name", OWNER], as_list=True)
	)
	found = {}
	for row in sales_order.get("items") or []:
		owner = owners.get(row.item_code)
		if not owner or owner == sales_order.company:
			continue
		if bool(frappe.db.get_value("Company", owner, SUPPLIES)) != ticked:
			continue
		found.setdefault(owner, []).append(row)
	return found


def internal_supplier(business, shop):
	"""The enabled internal Supplier that stands for `business` and may trade with `shop`, or None."""
	for name in frappe.get_all(
		"Supplier",
		filters={"is_internal_supplier": 1, "represents_company": business, "disabled": 0},
		pluck="name",
	):
		if frappe.db.exists(
			"Allowed To Transact With", {"parenttype": "Supplier", "parent": name, "company": shop}
		):
			return name
	return None


def already_ordered(sales_order, supplier):
	"""A Purchase Order to `supplier` for this Sales Order, not cancelled, or None."""
	found = frappe.db.sql(
		"""select po.name from `tabPurchase Order` po
		join `tabPurchase Order Item` row on row.parent = po.name
		where row.sales_order = %s and po.supplier = %s and po.docstatus < 2 limit 1""",
		(sales_order, supplier),
	)
	return found[0][0] if found else None


def on_sales_order_submit(doc, method=None):
	"""Sales Order, on submit: order an online order's goods from the businesses that supply it per order."""
	if not has_field("Sales Order", PLATFORM) or doc.get(PLATFORM) not in ONLINE:
		return []
	plan = lines_by_owner(doc)
	made = []
	# A business whose box is not ticked: said on the order too, so that no one waits for its order.
	for business in sorted(lines_by_owner(doc, ticked=False)):
		_note(
			doc,
			_(
				"{0}'s goods on this order come from the shop's own shelf: \"Supplies the shop per online order\" is not ticked on {0}. {0} is not sent an order; it sees this sale in its report Shop Sales of Our Goods."
			).format(business),
		)
	for business, rows in sorted(plan.items()):
		frappe.db.savepoint("bridge_supply_order")
		try:
			result, why = order_from(doc, business, rows)
		except Exception as error:
			frappe.db.rollback(save_point="bridge_supply_order")
			frappe.clear_last_message()
			frappe.log_error(
				title=_("Store app: order to a business not made"), message=frappe.get_traceback()
			)
			result, why = None, _("ERPNext refused it: {0}").format(str(error)[:300])
		if result:
			made.append(result)
			_note(
				doc,
				_(
					"{0} supplies this order (\"Supplies the shop per online order\" is ticked on {0}): the shop's Purchase Order {1}; {0}'s draft Sales Order {2} waits for {0} to check, submit, deliver to the shop and invoice."
				).format(business, result[0], result[1]),
			)
		elif why:
			_note(doc, _("Not ordered from {0}: {1}").format(business, why))
	return made


def order_from(sales_order, business, rows, placed_on=None):
	"""((Purchase Order, the business's Sales Order), None), or (None, why not, in plain words).
	``placed_on``: the day of the Purchase Order, for one that is made later than the order of the customer."""
	from erpnext.buying.doctype.purchase_order.purchase_order import make_inter_company_sales_order

	shop = sales_order.company
	supplier = internal_supplier(business, shop)
	if not supplier:
		return None, _(
			"it has no internal Supplier allowed to trade with {0}. Run the companies set-up (business_companies.py) or add one."
		).format(shop)
	if already_ordered(sales_order.name, supplier):
		return None, None
	if not frappe.db.exists("Price List", {"name": TRANSFER_LIST, "buying": 1, "selling": 1}):
		return None, _('the price list "{0}" (buying and selling) is missing.').format(TRANSFER_LIST)
	day = max(getdate(sales_order.delivery_date or nowdate()), getdate(placed_on or "1900-01-01"))
	order = frappe.get_doc(
		{
			"doctype": "Purchase Order",
			"company": shop,
			"supplier": supplier,
			"transaction_date": getdate(placed_on or sales_order.transaction_date or nowdate()),
			"schedule_date": day,
			"currency": sales_order.currency,
			"buying_price_list": TRANSFER_LIST,
			"items": [
				{
					"item_code": row.item_code,
					"qty": row.qty,
					"uom": row.uom,
					"conversion_factor": row.conversion_factor or 1,
					"schedule_date": day,
					"warehouse": row.warehouse,
					"sales_order": sales_order.name,
					"sales_order_item": row.name,
				}
				for row in rows
			],
		}
	)
	# The shop's input VAT, as on the business's Sales Order: the Tax Rule for internal suppliers
	# (CETECH-ERPNext erpnext/tax/company_tax.py) names the purchase template; ERPNext applies it
	# only on its own screens, so it is put here.
	template = _purchase_template(supplier, shop, order.transaction_date)
	if template:
		order.taxes_and_charges = template
		order.append_taxes_from_master()
	copy_tags(sales_order, order)
	order.flags.ignore_permissions = True
	order.insert()
	_refuse_without_a_price(order)
	order.submit()
	# Whoever orders may have no right to Sales Orders: the store app writes this one, as a draft for the business.
	theirs = frappe.new_doc("Sales Order")
	theirs.flags.ignore_permissions = True
	theirs = make_inter_company_sales_order(order.name, theirs)
	theirs.delivery_date = day
	for row in theirs.get("items") or []:
		row.delivery_date = day
	copy_tags(sales_order, theirs)
	theirs.flags.ignore_permissions = True
	theirs.insert()
	return (order.name, theirs.name), None


def _refuse_without_a_price(order):
	"""ERPNext orders a line it finds no price for at 0.00: goods would change hands for nothing. A price that
	was added after the order's day is one it does not find."""
	bare = [row.item_name or row.item_code for row in order.items if flt(row.rate) <= 0]
	if bare:
		frappe.throw(
			_("the list {0} has no price for {1} on {2}. Ask whoever looks after prices.").format(
				TRANSFER_LIST, ", ".join(bare), formatdate(order.transaction_date)
			)
		)


def _purchase_template(supplier, company, day):
	from erpnext.accounts.party import set_taxes

	return set_taxes(
		supplier,
		"Supplier",
		day,
		company,
		supplier_group=frappe.db.get_value("Supplier", supplier, "supplier_group"),
	)


def copy_tags(source, target):
	"""The platform, the store order number and the Sales Channel (on the document and its lines)."""
	from cetech_commerce_bridge.channels import tag_field

	for field in (PLATFORM, ORDER_NUMBER):
		if source.get(field) and has_field(target.doctype, field):
			target.set(field, source.get(field))
	field = tag_field()
	if not field or not source.get(field):
		return
	if has_field(target.doctype, field):
		target.set(field, source.get(field))
	child = frappe.get_meta(target.doctype).get_field("items").options
	if has_field(child, field):
		for row in target.get("items") or []:
			row.set(field, source.get(field))


def _note(sales_order, text):
	sales_order.add_comment("Comment", text)
