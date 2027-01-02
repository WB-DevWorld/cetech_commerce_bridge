# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Wholesale through B2BKing: a store's groups paired with ERPNext, group prices to the store,
customers' groups from it, and B2BKing's rules listed for a person. Everything starts switched off.

Checked before anything was built (28 Nov 2026), in B2BKing's documentation and in B2BKing Pro
5.6.80's code on the staging shop (`docs/WHOLESALE.md` quotes the pages):

- B2BKing has no API of its own; its data are WordPress and WooCommerce data. A group's price on a
  product is the product's (or variation's) field ``b2bking_regular_product_price_group_<group>``;
  its sale price ``b2bking_sale_product_price_group_<group>``; its tiered prices
  ``b2bking_product_pricetiers_group_<group>``, as "quantity:price;quantity:price;".
- Those fields have no ``_`` in front, so the WooCommerce API shows and takes them in a product's
  ``meta_data``. B2BKing's own saving code runs only in the shop's admin screens, so a change made
  through the API is not undone by it.
- A customer's group is the user's ``b2bking_customergroup`` (the group's number) with
  ``b2bking_b2buser`` = yes; B2BKing copies both onto each order as ``b2bking_b2b_group`` and
  ``b2bking_is_b2b_order``. The store app reads them from the order it already reads.
- The group numbers come from B2BKing's own ``wc/v3/b2bking/status``, which takes the store's key.
  The group names and the published rules come from WordPress's public lists, which any visitor
  of the shop may read; the store app reads them without a key.

What the store app does with them:

- **Groups.** Read the B2BKing groups fills the store's connection with each group's number and
  name; a person pairs each with an ERPNext Customer Group and a price list. A group the store no
  longer has stays in the table, marked as no longer at the store, and gets nothing.
- **Group prices** (Send Group Prices to This Store). Every hour, for each paired group with a
  price list, each product the store has gets the item's price in that list under B2BKing's field
  for the group (``price.group.save``), with the same safeguards as the normal price: never empty
  or nought, only when it changed, only for products the store already has.
  With Add VAT to Group Prices ticked (off by default), the company's tax is added first, since
  wholesale lists are written before VAT and the store shows prices with tax (`group_price_vat`).
- **Customers' groups** (Set Customers' Groups from the Store). When a draft Sales Order is made,
  the Customer is put in the Customer Group paired with the B2BKing group the store gave the order.
- **Rules, group prices at the store and tiered prices** are read and listed for a person
  (`Bridge Store Price Line`, `woocommerce/price_lines.py`). Rules are never written. Tiered prices
  go only from `woocommerce/quantity_tiers.py`, once a person has said that the shop takes prices
  there: what the figures mean depends on a B2BKing setting ("Enter % instead of prices") that the
  store's key cannot read.

No ERPNext price record is written. A Customer's group is the one ERPNext record changed here.
"""

import html
import re

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.sending import (
	CANCELLED,
	CHANGE,
	MANAGER_ROLES,
	NEEDS_ATTENTION,
	OUTCOME_FAILED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
	WAITING,
	WILL_RETRY,
	WITHDRAWN_STATUSES,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.senders import SendResult
from cetech_commerce_bridge.store_kinds import stores
from cetech_commerce_bridge.woocommerce import price_lines
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	AnswerLost,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
	refusal_words,
	why_unreachable,
)
from cetech_commerce_bridge.woocommerce.price_lines import (
	AGREES,
	DIFFERS,
	NOT_COMPARED,
	ONLY_AT_STORE,
	ONLY_IN_ERPNEXT,
)
from cetech_commerce_bridge.woocommerce.price_records import price_records
from cetech_commerce_bridge.woocommerce.prices import called, names_of, no_prices_now, store_price
from cetech_commerce_bridge.woocommerce.sender import (
	GROUP_PRICE,
	PRICE_SHAPE,
	_lost,
	_refused,
	_same_price,
	_unreachable,
	choices_would_go_out_of_stock,
)

GROUP_ROW = "Bridge B2BKing Group"
STORE_CUSTOMER = "Bridge Store Customer"
PRICE_FIELD = "b2bking_regular_product_price_group_{}"
SALE_FIELD = "b2bking_sale_product_price_group_{}"
TIERS_FIELD = "b2bking_product_pricetiers_group_{}"
PRICE_FIELD_SHAPE = re.compile(r"^b2bking_regular_product_price_group_([1-9]\d{0,9})$")


# The groups
# ----------


@frappe.whitelist(methods=["POST"])
def read_groups_now(store):
	"""Read the store's B2BKing groups onto its connection. Returns what was found."""
	_check_manager()
	return read_groups(store)


def read_groups(store, client=None, commit=True):
	"""Each group's number from B2BKing, and its name from the shop's public list of groups."""
	client = client or ReadOnlyClient(store)
	try:
		status = client.get("b2bking/status").data
	except StoreUnreachable as exc:
		frappe.throw(
			_(
				"The store could not be reached: {0}. Check the address on the store's External Instance, and that the store is up."
			).format(why_unreachable(exc)),
			frappe.ValidationError,
		)
	except StoreRefused as exc:
		if exc.status == 404:
			frappe.throw(
				_(
					"The store did not answer for B2BKing. Check at the store that B2BKing Pro is switched on, then try again."
				),
				frappe.ValidationError,
			)
		frappe.throw(
			refusal_words(exc, _("The store did not let this connection's key read B2BKing's groups.")),
			frappe.ValidationError,
		)
	numbers = group_numbers(status)
	if numbers is None:
		frappe.throw(
			_(
				"The store answered, but its list of B2BKing groups was not in the form the store app knows, so it could not be read. Nothing in the table was changed. Check at the store that B2BKing Pro is switched on, then try again."
			),
			frappe.ValidationError,
		)
	names, names_read = {}, True
	try:
		for row in client.get_public("b2bking_group", {"per_page": 100}).data or []:
			if isinstance(row, dict) and cint(row.get("id")):
				title = (
					(row.get("title") or {}).get("rendered") if isinstance(row.get("title"), dict) else None
				)
				names[cint(row["id"])] = html.unescape(str(title or "")).strip()
	except (StoreUnreachable, StoreRefused):
		names_read = False
	doc = frappe.get_doc(CONNECTION, store)
	known = {cint(row.group_number): row for row in doc.b2bking_groups}
	added = 0
	for number in numbers:
		row = known.get(number)
		if not row:
			row = doc.append("b2bking_groups", {"group_number": number})
			added += 1
		row.group_name = names.get(number) or row.group_name
		row.at_store = 1
	gone = [row for number, row in known.items() if number not in numbers]
	for row in gone:
		row.at_store = 0
	doc.last_groups_on = now_datetime()
	doc.flags.from_b2bking = True
	doc.save(ignore_permissions=True)
	if commit:
		frappe.db.commit()
	return {"groups": len(numbers), "new": added, "gone": len(gone), "names_read": names_read}


def group_numbers(status):
	"""The group numbers in B2BKing's answer, or None when it is not a complete answer in its shape.

	B2BKing 5.6.80 answers ``{"active": true, "version": ..., "group_ids": [<number>, ...]}``
	(``B2bking_Shopify_Rest::get_status``, read on the staging shop on 30 Nov 2026). Only such an
	answer may mark a group as no longer at the store; an empty list says the store has none.
	"""
	if not isinstance(status, dict) or status.get("active", True) is not True:
		return None
	found = status.get("group_ids")
	if not isinstance(found, list):
		return None
	numbers = []
	for number in found:
		if isinstance(number, bool) or not str(number).strip().isdigit() or cint(number) <= 0:
			return None
		numbers.append(cint(number))
	return numbers


def check_groups(connection):
	"""The connection's checks for its B2BKing table. Called when the connection is saved."""
	seen = set()
	# A group's name at the store, from any row that has it: a row added by hand has only the number
	# (the check of 0.13.1 on screen, W.7, read "B2BKing group 49242 is in the table twice").
	names = {
		cint(row.group_number): row.group_name
		for row in connection.get("b2bking_groups") or []
		if row.group_name
	}
	for row in connection.get("b2bking_groups") or []:
		number = cint(row.group_number)
		if number <= 0:
			frappe.throw(
				_(
					"Row {0} of B2BKing Groups has no group number. Read the B2BKing groups to fill it in."
				).format(row.idx),
				frappe.ValidationError,
			)
		# The group by its name at the store with its number, as everywhere else (the re-run of
		# 4 Dec 2026, W.8 and W.9, read the number alone).
		label = group_label(row, number, names.get(number))
		if number in seen:
			frappe.throw(
				_("B2BKing group {0} is in the table twice. Remove one of the two rows.").format(label),
				frappe.ValidationError,
			)
		seen.add(number)
		if row.customer_group and cint(frappe.db.get_value("Customer Group", row.customer_group, "is_group")):
			frappe.throw(
				_(
					"{0} is a heading in the tree of Customer Groups, not a group a customer can be in. Choose one under it for B2BKing group {1}."
				).format(row.customer_group, label),
				frappe.ValidationError,
			)
		if row.price_list:
			_check_group_price_list(connection, row, label)
	if connection.get("send_group_prices") and not any(
		row.price_list for row in connection.get("b2bking_groups") or []
	):
		frappe.throw(
			_(
				"Choose a Price List for at least one B2BKing group, or untick Send Group Prices to This Store."
			),
			frappe.ValidationError,
		)


def _check_group_price_list(connection, row, label):
	selling, currency = frappe.db.get_value("Price List", row.price_list, ["selling", "currency"]) or (
		0,
		None,
	)
	if not cint(selling):
		frappe.throw(
			_("{0} is not a selling price list. Choose one used for selling for B2BKing group {1}.").format(
				row.price_list, label
			),
			frappe.ValidationError,
		)
	market = (
		frappe.db.get_value(
			"Bridge Market", connection.market, ["currency", "store_price_list"], as_dict=True
		)
		if connection.get("market")
		else None
	) or frappe._dict()
	normal_list = market.store_price_list if connection.get("market") else connection.get("store_price_list")
	if normal_list and row.price_list == normal_list:
		frappe.throw(
			_(
				"B2BKing group {0} has the same price list as the store's normal prices. Choose the group's own list, or leave it empty."
			).format(label),
			frappe.ValidationError,
		)
	# The store's own currency: its market's when it has one, else its main currency, else the one
	# the connection test read. A connection test or a reading of the groups is never refused for it.
	sells_in = market.currency or connection.get("store_main_currency") or connection.get("store_currency")
	quiet = connection.flags.from_connection_test or connection.flags.from_b2bking
	if sells_in and currency != sells_in and not quiet:
		frappe.throw(
			_(
				"The price list for B2BKing group {0}, {1}, is in {2}, but the store sells in {3}. Choose a list in {3}, or leave the group's price list empty."
			).format(label, row.price_list, currency, sells_in),
			frappe.ValidationError,
		)
	normal = normal_list and frappe.db.get_value("Price List", normal_list, "currency")
	if normal and currency != normal and not sells_in:
		frappe.throw(
			_(
				"The price list for B2BKing group {0} is in {1}, the store's normal prices in {2}. Choose a list in {2}."
			).format(label, currency, normal),
			frappe.ValidationError,
		)


def groups_of(store):
	"""The connection's B2BKing table, by group number."""
	return {
		cint(row.group_number): row
		for row in frappe.get_all(
			GROUP_ROW,
			filters={"parent": store, "parenttype": CONNECTION, "parentfield": "b2bking_groups"},
			fields=["group_number", "group_name", "customer_group", "price_list", "at_store"],
		)
	}


def group_label(row, number, name=None):
	"""A B2BKing group as staff read it: its name at the store with its number, or the number alone
	when no name is known. `name` stands in for a row that has none."""
	name = (row.group_name if row else None) or name or ""
	return f"{name} ({number})" if name else str(number)


# Group prices to the store
# -------------------------


def queue_due_stores():
	"""Scheduler, hourly: put changed group prices on the send list for every store that asks."""
	for store in stores({"send_group_prices": 1}):
		try:
			round_notes.afresh_after_a_clash(queue_group_prices, store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: group prices for {store}")


@frappe.whitelist(methods=["POST"])
def send_group_prices_now(store):
	"""Work out the group prices of one store now. Returns what was found."""
	_check_manager()
	if not frappe.db.get_value(CONNECTION, store, "send_group_prices"):
		frappe.throw(
			_("Tick Send Group Prices to This Store on the connection first."), frappe.ValidationError
		)
	return queue_group_prices(store)


def queue_group_prices(store, commit=True):
	"""Put each group price that changed on the send list. Returns counts of what was found.

	A group price still waiting to go, for which this working-out finds no valid price (no price
	above nought in the group's list, a group left out, a product the store no longer has), is
	taken back: cancelled, with a note saying why. It would otherwise go once sending is allowed.
	"""
	counts = {
		"groups": 0,
		"listed": 0,
		"unchanged": 0,
		"no_item": 0,
		"no_price": 0,
		"left_out": 0,
		"taken_back": 0,
	}
	if problem := no_prices_now(store):
		# As the normal price does: a group price still waiting would otherwise go to a store whose
		# market no longer agrees with it.
		counts["taken_back"] = take_back(
			store,
			set(),
			{},
			_("Taken back, as nothing is worked out for this store now. {0}").format(problem),
		)
		taken = (
			" " + _("Waiting group prices taken back: {0}.").format(counts["taken_back"])
			if counts["taken_back"]
			else ""
		)
		_note(store, problem + taken, commit)
		return counts
	# The store's own currency setting, where a connection test has read it: a currency switcher
	# makes the store's status report the visitor's currency, not the one its prices are kept in.
	known = store_values(store, ("store_main_currency", "store_currency"), as_dict=True) or frappe._dict()
	store_currency = known.store_main_currency or known.store_currency
	groups, left_out = [], []
	for number, row in sorted(groups_of(store).items()):
		if not row.price_list:
			continue
		currency = frappe.db.get_value("Price List", row.price_list, "currency")
		if not row.at_store or (store_currency and currency != store_currency):
			left_out.append(group_label(row, number))
			continue
		groups.append((number, row))
	counts["groups"], counts["left_out"] = len(groups), len(left_out)
	if not groups:
		counts["taken_back"] = take_back(store, set(), {})
		_note(
			store,
			_(
				"No group price was worked out: no B2BKing group that the store has, in the store's currency, has a price list. Read the B2BKing groups, then choose a price list for a group."
			)
			+ _taken_back_words(counts),
			commit,
		)
		return counts
	vat = group_price_vat(store)
	valid, reasons = set(), {}
	records = price_records(store)
	names = names_of({record["item"] for record in records if record["item"]})
	for record in records:
		if not record["item"]:
			counts["no_item"] += 1
			continue
		for number, row in groups:
			price = with_vat(
				store_price(record["item"], row.price_list, record["pack"], record.get("unit")), vat
			)
			key = record["key"].replace("stock:", f"group-price:{number}:", 1)
			if price is None:
				counts["no_price"] += 1
				reasons[key] = _(
					"Taken back: {0} has no price above nought in {1} for B2BKing group {2} any more, so this price is not sent."
				).format(record["item"], row.price_list, group_label(row, number))
				continue
			valid.add(key)
			if last_group_price(store, key) == price:
				counts["unchanged"] += 1
				continue
			enqueue_change(
				external_instance=store,
				operation=GROUP_PRICE,
				business_key=key,
				payload={
					"path": record["path"],
					"field": PRICE_FIELD.format(number),
					"price": price,
					"group": number,
					"item": record["item"],
					"price_list": row.price_list,
				},
				title=_("{0} price {1}: {2}").format(group_label(row, number), called(record, names), price),
				revision=_next_revision(store, key),
			)
			counts["listed"] += 1
	counts["taken_back"] = take_back(store, valid, reasons)
	text = _(
		"Groups with a price list: {0}. Group prices put on the send list: {1}. Unchanged: {2}. Products with no ERPNext Item: {3}. Prices missing from a group's list: {4}."
	).format(counts["groups"], counts["listed"], counts["unchanged"], counts["no_item"], counts["no_price"])
	if left_out:
		text += " " + _(
			"Left out because the store no longer has them, or their list is not in the store's currency: {0}."
		).format(", ".join(left_out))
	_note(store, text + _taken_back_words(counts), commit)
	return counts


def group_price_vat(store):
	"""The tax percent added to a group price before it goes, or 0.

	Frank, 18 Dec 2026: wholesale lists are written before VAT ("<group> (before VAT)"), while a
	WooCommerce store takes every price with tax included. With Add VAT to Group Prices ticked on
	the connection (off by default), a group price gets the tax of the store's company added: the
	sum of the rows on its net total of the company's default sales template (VAT 15 + NHIL 2.5 +
	GETFund 2.5 = 20 in Ghana since 1 Jan 2026). A company whose VAT is switched off has no enabled
	default template, so nothing is added. Unticked, the price goes as the list holds it, as before.
	"""
	if not frappe.db.get_value(CONNECTION, store, "add_vat_to_group_prices"):
		return 0
	company = store_values(store, "order_company")
	if not company:
		return 0
	template = frappe.db.get_value(
		"Sales Taxes and Charges Template", {"company": company, "is_default": 1, "disabled": 0}, "name"
	)
	if not template:
		return 0
	rows = frappe.get_all(
		"Sales Taxes and Charges",
		filters={"parent": template, "parenttype": "Sales Taxes and Charges Template"},
		fields=["charge_type", "rate", "included_in_print_rate"],
	)
	return sum(flt(r.rate) for r in rows if r.charge_type == "On Net Total" and not r.included_in_print_rate)


def with_vat(price, percent):
	"""A price as the store writes it ("120.00"), with `percent` added; None stays None."""
	if price is None or not percent:
		return price
	return f"{flt(price) * (1 + flt(percent) / 100):.2f}"


def take_back(store, valid, reasons, note=None):
	"""Cancel each group price of the store still waiting to go whose product and group is not in `valid`.

	`reasons` gives the note for a change by its business key; `note`, or a general one, for the
	rest. A change that has gone, or is going, is never touched. Returns how many were cancelled.
	"""
	general = note or _(
		"Taken back: when group prices were worked out again, there was no group price to send for this product and B2BKing group (the group has no price list in the store's currency, is no longer at the store, or the store no longer has the product), so this price is not sent."
	)
	unsent = (WAITING, WILL_RETRY, NEEDS_ATTENTION)
	taken = 0
	for change in frappe.get_all(
		CHANGE,
		filters={"external_instance": store, "operation": GROUP_PRICE, "status": ("in", unsent)},
		fields=["name", "business_key"],
	):
		if change.business_key in valid:
			continue
		if frappe.db.get_value(CHANGE, change.name, "status", for_update=True) not in unsent:
			continue
		frappe.db.set_value(
			CHANGE,
			change.name,
			{
				"status": CANCELLED,
				"held_for": "",
				"next_attempt_after": None,
				# Taken back by the store app, not decided by a person: no one is named.
				"decided_by": None,
				"decided_on": now_datetime(),
				"decision_note": (reasons.get(change.business_key) or general)[:500],
			},
		)
		taken += 1
	return taken


def take_back_when_unticked(connection):
	"""Store Connection, on save: unticking Send Group Prices takes back the group prices still waiting."""
	if connection.get("send_group_prices") or not connection.has_value_changed("send_group_prices"):
		return 0
	if connection.get_doc_before_save() is None:
		return 0
	return take_back(
		connection.external_instance,
		set(),
		{},
		_(
			"Taken back: Send Group Prices to This Store was unticked on the Store Connection before this price went to the store."
		),
	)


def _taken_back_words(counts):
	if not counts.get("taken_back"):
		return ""
	return " " + _("Waiting group prices taken back, as ERPNext no longer gives them: {0}.").format(
		counts["taken_back"]
	)


def last_group_price(store, key):
	"""The last group price put on the send list for this product and group, or None."""
	payload = frappe.db.get_value(
		CHANGE,
		{
			"external_instance": store,
			"operation": GROUP_PRICE,
			"business_key": key,
			"status": ("not in", WITHDRAWN_STATUSES),
		},
		"payload",
		order_by="revision desc, creation desc",
	)
	return frappe.parse_json(payload).get("price") if payload else None


def send_group_price(writer, payload):
	"""Tell the store one group's price on one product, in B2BKing's field for it. Nothing else.

	The sender's part for ``price.group.save`` (`woocommerce/sender.py`). Only for a product the
	store has; never empty, nought or in another field.
	"""
	path = str(payload.get("path") or "")
	field = str(payload.get("field") or "")
	price = str(payload.get("price") or "")
	if (
		not path.startswith("products/")
		or ".." in path
		or not PRICE_FIELD_SHAPE.match(field)
		or not PRICE_SHAPE.match(price)
		or float(price) <= 0
	):
		return SendResult(
			OUTCOME_REFUSED,
			error_code="bad_group_price",
			message="The group price is empty, nought, has more than two figures after the point, or is not for a B2BKing group, so it was not sent. Check the item's price in the group's price list.",
		)
	group = PRICE_FIELD_SHAPE.match(field).group(1)
	if held := choices_would_go_out_of_stock(writer, path):
		return held
	try:
		answer = writer.change(path, {"meta_data": [{"key": field, "value": price}]})
	except StoreUnreachable as exc:
		return SendResult(OUTCOME_FAILED, error_code="unreachable", message=_unreachable(exc))
	except AnswerLost as exc:
		return _lost(exc)
	except StoreRefused as exc:
		if exc.status == 404:
			return SendResult(
				OUTCOME_REFUSED,
				error_code="not_at_store",
				message=f"The store has no product at {path} any more. Check the store number the PIM keeps.",
			)
		return _refused(exc, sent=True)
	shown = field_value(answer.data, field) if isinstance(answer.data, dict) else None
	number = path.rsplit("/", 1)[-1]
	if shown is None or _same_price(shown, price) is False:
		return SendResult(
			OUTCOME_SENT,
			external_reference=number,
			message=f"Price {price} for B2BKing group {group} sent; the store shows {shown}.",
		)
	return SendResult(
		OUTCOME_SENT,
		external_reference=number,
		message=f"The store shows the price {price} for B2BKing group {group}.",
	)


def field_value(record, field):
	"""The value of one of a product's or order's extra fields (``meta_data``), or None."""
	for row in (record or {}).get("meta_data") or []:
		if isinstance(row, dict) and row.get("key") == field:
			value = row.get("value")
			return None if value is None else str(value)
	return None


# Customers' groups, from the orders
# ----------------------------------


def apply_store_group(order, record, customer):
	"""Put the Customer in the Customer Group paired with the B2BKing group the store gave the order.

	Only when the connection has Set Customers' Groups from the Store ticked, and the store marks
	the order as a wholesale one. A Customer in a group that a person chose in ERPNext (not the
	group new customers get, and not one paired in the table) is left as it is, and the store
	customer says so. Returns what was done, in words, or None.
	"""
	store = order.external_instance
	if not customer or not cint(frappe.db.get_value(CONNECTION, store, "read_customer_groups")):
		return None
	if (field_value(record, "b2bking_is_b2b_order") or "") != "yes":
		return None
	number = cint(field_value(record, "b2bking_b2b_group"))
	if number <= 0:
		return None
	groups = groups_of(store)
	row = groups.get(number)
	wanted = row.customer_group if row else None
	current = frappe.db.get_value("Customer", customer, "customer_group")
	if not wanted:
		note = _(
			"The store puts this customer in B2BKing group {0}, which has no ERPNext Customer Group on the Store Connection. The Customer was left in {1}."
		).format(group_label(row, number), current)
	elif current == wanted:
		note = _("In {0}, as the store's B2BKing group {1} says.").format(wanted, group_label(row, number))
	elif current not in {g.customer_group for g in groups.values() if g.customer_group} | {
		_new_customers_group()
	}:
		note = _(
			"The store puts this customer in B2BKing group {0}, which the Store Connection pairs with {1}, but a person put the Customer in {2}. It was left in {2}: change it by hand if the store is right."
		).format(group_label(row, number), wanted, current)
	else:
		doc = frappe.get_doc("Customer", customer)
		doc.customer_group = wanted
		doc.flags.ignore_permissions = True
		try:
			doc.save()
			note = _("Moved from {0} to {1}, as the store's B2BKing group {2} says.").format(
				current, wanted, group_label(row, number)
			)
		except frappe.ValidationError:
			frappe.clear_last_message()
			note = _(
				"ERPNext did not let the Customer be moved to {0}. It was left in {1}: open the Customer to see why."
			).format(wanted, current)
	if order.store_customer_id:
		name = frappe.db.get_value(
			STORE_CUSTOMER, {"external_instance": store, "store_customer_id": order.store_customer_id}
		)
		if name:
			frappe.db.set_value(
				STORE_CUSTOMER, name, {"b2bking_group": number, "group_note": note}, update_modified=False
			)
	return note


# What the store holds, listed for a person
# -----------------------------------------
# Read the store's price rules (`woocommerce/price_lines.py`) asks for these lines.

RULE = "B2BKing Rule"
GROUP_PRICE_LINE = "B2BKing Group Price"
GROUP_SALE_LINE = "B2BKing Group Sale Price"
TIER_LINE = "B2BKing Tiered Price"
STORE_FIELD = re.compile(
	r"^b2bking_(regular_product_price|sale_product_price|product_pricetiers)_group_(\d+|b2c)$"
)
MAX_RULE_PAGES = 20


def rule_lines(store, client=None):
	"""B2BKing's published rules, from the shop's public list, in words. Never compared, never written."""
	client = client or ReadOnlyClient(store)
	rules = []
	try:
		for page in range(1, MAX_RULE_PAGES + 1):
			answer = client.get_public("b2bking_rule", {"per_page": 100, "page": page})
			rows = [row for row in answer.data or [] if isinstance(row, dict)]
			rules += rows
			if len(rows) < 100 or not answer.pages or page >= answer.pages:
				break
	except StoreUnreachable as exc:
		return [], _(
			"B2BKing's rules were not read, because the store could not be reached: {0}. Check the address on the store's External Instance, and that the store is up."
		).format(why_unreachable(exc))
	except StoreRefused as exc:
		if exc.status == 404:
			return [], _("B2BKing's rules: the store has no list of them, so it may not use B2BKing.")
		if exc.status in (401, 403):
			return [], _(
				"B2BKing's rules were not read: the shop may have stopped showing its list of rules to visitors. Look at the shop's settings for B2BKing."
			)
		return [], _("B2BKing's rules were not read. {0}").format(refusal_words(exc))
	groups = groups_of(store)
	lines = []
	for rule in rules:
		meta = rule.get("meta") if isinstance(rule.get("meta"), dict) else {}
		who = _rule_meta(meta, "b2bking_rule_who")
		number = cint(who[len("group_") :]) if who.startswith("group_") else 0
		row = groups.get(number)
		title = (rule.get("title") or {}).get("rendered") if isinstance(rule.get("title"), dict) else ""
		lines.append(
			{
				"source": RULE,
				"agreement": NOT_COMPARED,
				"title": _("Rule {0}: {1}").format(rule.get("id"), html.unescape(str(title or "")).strip())[
					:140
				],
				"store_reference": str(rule.get("id") or ""),
				"b2bking_group": number or None,
				"customer_group": row.customer_group if row else None,
				"detail": rule_words(meta, groups),
			}
		)
	count = len(lines)
	if count == 1:
		return lines, _("1 published B2BKing rule listed.")
	return lines, _("{0} published B2BKing rules listed.").format(count)


def rule_words(meta, groups):
	"""A B2BKing rule in plain words, from its stored fields."""
	what = _rule_meta(meta, "b2bking_rule_what")
	much = _rule_meta(meta, "b2bking_rule_howmuch")
	kinds = {
		"discount_percentage": _("{0}% off").format(much),
		"discount_amount": _("{0} off each").format(much),
		"fixed_price": _("a fixed price of {0}").format(much),
		"free_shipping": _("free delivery"),
		"hidden_price": _("prices hidden"),
		"minimum_order": _("a smallest order of {0}").format(much),
		"maximum_order": _("a largest order of {0}").format(much),
		"required_multiple": _("only in multiples of {0}").format(much),
		"tax_exemption": _("no tax"),
		"tax_exemption_user": _("no tax"),
	}
	words = [kinds.get(what) or _("a rule of the kind {0}").format(what.replace("_", " ") or _("(none)"))]
	words.append(_who_words(meta, groups))
	words.append(_applies_words(meta))
	conditions = [
		_condition_words(part) for part in _rule_meta(meta, "b2bking_rule_conditions").split("|") if part
	]
	if conditions:
		words.append(_("when {0}").format(_(" and ").join(conditions)))
	return (", ".join(part for part in words if part) + ".")[:1000]


def _who_words(meta, groups):
	who = _rule_meta(meta, "b2bking_rule_who")
	options = (
		_rule_meta(meta, "b2bking_rule_who_multiple_options").split(",")
		if who == "multiple_options"
		else [who]
	)
	names = []
	for option in options:
		option = option.strip()
		if not option:
			continue
		if option.startswith("group_"):
			number = cint(option[len("group_") :])
			names.append(_("group {0}").format(group_label(groups.get(number), number)))
		elif option.startswith("user_") and option != "user_0":
			names.append(_("one customer"))
		else:
			names.append(
				{
					"all_registered": _("every customer with an account"),
					"everyone_registered_b2b": _("every wholesale customer"),
					"everyone_registered_b2c": _("every retail customer with an account"),
					"user_0": _("visitors without an account"),
				}.get(option, option.replace("_", " "))
			)
	return _("for {0}").format(", ".join(names)) if names else ""


def _applies_words(meta):
	applies = _rule_meta(meta, "b2bking_rule_applies")
	if applies in ("multiple_options", "excluding_multiple_options"):
		targets = [
			_target(part.strip())
			for part in _rule_meta(meta, "b2bking_rule_applies_multiple_options").split(",")
			if part.strip()
		]
		if applies.startswith("excluding"):
			return _("on everything except {0}").format(", ".join(targets))
		return _("on {0}").format(", ".join(targets))
	return _("on {0}").format(_target(applies)) if applies else ""


def _target(option):
	if option == "cart_total":
		return _("the whole cart")
	for prefix, label in (("category_", _("category")), ("tag_", _("tag")), ("product_", _("product"))):
		if option.startswith(prefix):
			return f"{label} {option[len(prefix) :]}"
	return option.replace("_", " ")


def _condition_words(part):
	pieces = part.split(";")
	if len(pieces) != 3:
		return part
	name, compare, value = pieces
	subject = {
		"cart_total_quantity": _("the cart holds"),
		"cart_total_value": _("the cart is worth"),
		"category_product_quantity": _("the category's quantity in the cart is"),
		"category_product_value": _("the category's items in the cart are worth"),
		"product_quantity": _("the product's quantity is"),
		"product_value": _("the product in the cart is worth"),
	}.get(name, name.replace("_", " "))
	how = {"greater": _("more than"), "smaller": _("less than"), "equal": _("exactly")}.get(compare, compare)
	return f"{subject} {how} {value}"


def _rule_meta(meta, key):
	value = (meta or {}).get(key)
	if isinstance(value, list):
		value = value[0] if value else ""
	return str(value or "").strip()


def holding_list_lines(store, woodmart=None):
	"""Group prices, group sale prices and tiered prices the store's products hold, beside ERPNext's.

	From the holding list of store products, as the last reading of the store left it.
	`woodmart` (`price_lines.woodmart_seen`) is what WoodMart's reading found. A Pricing Rule that
	WoodMart's lines already show is not listed again among the tiers for everyone as only in ERPNext
	(the WoodMart reading of 5 Dec 2026, F2: one Pricing Rule both "Agrees" with WoodMart's rule and
	"the store has none" here). One that a tier for everyone starts beside is still judged here; where
	WoodMart's rule starts at that quantity too, the line says the store has two set-ups there. When
	WoodMart's discounts were not read, a price only in ERPNext says so, never "the store has none"
	(the review of 5 Dec 2026, points 7 and 8). Without `woodmart`, they count as not read.

	The note counts what the store's products hold; prices found only in ERPNext are counted apart
	(F2: "found in the store products: 4" counted a line that only ERPNext has).

	Figures are compared only in the store's currency (`price_lines.store_currency`), as WoodMart's
	are: a group's price list in another currency, or a store whose currency is not known yet, gives
	Not Compared and says why (the WoodMart reading of 5 Dec 2026, F1, on B2BKing's lines too). Only
	ERPNext's Pricing Rules in the store's currency, and for its company, are set beside the store's
	tiers; one in another currency is for another market (the review of 5 Dec 2026, point 4). A store
	whose settings do not agree with its market is not compared at all (point 2). Money names its
	currency.
	"""
	groups = groups_of(store)
	items = price_lines.items_by_number(store)
	store_list = store_values(store, "store_price_list")
	currency = price_lines.store_currency(store)
	sides = frappe._dict(
		currency=currency,
		company=price_lines.store_company(store),
		stop=price_lines.market_stop(store),
		store_list=store_list,
		store_list_problem=price_lines.store_list_problem(store, store_list, currency),
		woodmart=price_lines.woodmart_seen() if woodmart is None else woodmart,
	)
	lines, held = [], {}
	for number, _kind, record, row in price_lines.holding_rows(store, "b2bking_"):
		values = {}
		for meta in record.get("meta_data") or []:
			if not isinstance(meta, dict):
				continue
			found = STORE_FIELD.match(str(meta.get("key") or ""))
			text = str(meta.get("value") if meta.get("value") is not None else "").strip()
			if found and text:
				values[(found.group(1), found.group(2))] = text
		if values:
			held[str(number)] = (values, row)
	for number in sorted(set(held) | set(items), key=cint):
		values, row = held.get(number, ({}, None))
		item, pack = items.get(number, (None, 1))
		lines += _group_price_lines(number, item, pack, values, groups, sides)
		lines += _tier_lines(number, item, pack, values, row, groups, sides)
	# A line with nothing at the store is ERPNext's alone, whatever was found about it.
	only_in_erpnext = sum(1 for line in lines if not line.get("store_value"))
	note = _("Wholesale prices found in the store products already brought in: {0}.").format(
		len(lines) - only_in_erpnext
	)
	if only_in_erpnext:
		note += " " + _("Wholesale prices only in ERPNext: {0}.").format(only_in_erpnext)
	return lines, note


def everyone_tiers(record):
	"""B2BKing's tiered prices for everyone that a store product's record holds, as tiers."""
	for meta in record.get("meta_data") or []:
		if isinstance(meta, dict) and meta.get("key") == TIERS_FIELD.format("b2c"):
			return parse_tiers(meta.get("value"))
	return []


def _group_price_lines(number, item, pack, values, groups, sides):
	lines, currency = [], sides.currency
	numbers = {cint(group) for (what, group) in values if group != "b2c" and what != "product_pricetiers"}
	numbers |= {group for group, row in groups.items() if row.price_list and item}
	for group in sorted(numbers):
		row = groups.get(group)
		label = group_label(row, group)
		at_store = values.get(("regular_product_price", str(group)))
		base = {
			"b2bking_group": group,
			"customer_group": row.customer_group if row else None,
			"erpnext_item": item,
			"store_reference": number,
		}
		subject = price_lines.item_words(item) or _("store product {0}").format(number)
		erp = store_price(item, row.price_list, pack) if item and row and row.price_list else None
		erp_currency = price_lines.list_currency(row.price_list) if erp else None
		if at_store or erp:
			agreement, detail = _group_price_agreement(item, row, label, at_store, erp, sides)
			lines.append(
				{
					**base,
					"source": GROUP_PRICE_LINE,
					"agreement": agreement,
					"title": _("{0} price: {1}").format(label, subject),
					"store_value": _store_figure(at_store, currency),
					"erpnext_value": price_lines.money_in(erp, erp_currency) if erp else "",
					"detail": detail,
				}
			)
		sale = values.get(("sale_product_price", str(group)))
		if sale:
			lines.append(
				{
					**base,
					"source": GROUP_SALE_LINE,
					"agreement": NOT_COMPARED,
					"title": _("{0} sale price: {1}").format(label, subject),
					"store_value": _store_figure(sale, currency),
					"detail": _(
						"Set at the store. The store app does not send group sale prices, and leaves them as they are."
					),
				}
			)
	return lines


def _store_figure(text, currency=None):
	"""A price as the store keeps it ("300"), shown as ERPNext's beside it is ("300.00 GHS").

	In the store's currency when it is known. Text that is not a plain number is shown as it is.
	"""
	try:
		return price_lines.money_in(float(str(text).strip()), currency)
	except (TypeError, ValueError):
		return text or ""


def _group_price_agreement(item, row, label, at_store, erp, sides):
	currency = sides.currency
	if not item:
		return NOT_COMPARED, _("The store product has no ERPNext Item, so there is nothing to compare with.")
	if not (row and row.price_list):
		return NOT_COMPARED, _(
			"B2BKing group {0} has no price list on the Store Connection; a System Manager chooses one there."
		).format(label)
	# A store whose settings do not agree with its market: nothing is compared, or sent (point 2).
	if sides.stop:
		return NOT_COMPARED, sides.stop
	# Only in the store's currency: the group's price list is set beside the store's figure, whichever
	# side has a price (sending, too, takes only a list in the store's currency).
	problem = price_lines.currency_problem(
		currency,
		[price_lines.list_side(row.price_list)],
		remedy=_(
			"A System Manager chooses a price list in {0} for B2BKing group {1} on the Store Connection."
		).format(currency, label),
	)
	if problem:
		return NOT_COMPARED, problem
	if not at_store:
		return ONLY_IN_ERPNEXT, _(
			"ERPNext has a price for this group; the store has none. Sending group prices would give the store {0}."
		).format(price_lines.money_in(erp, currency))
	if erp is None:
		return ONLY_AT_STORE, _("The store has a price for this group; {0}").format(
			price_lines.no_item_price(row.price_list)
		)
	if _same_price(at_store, erp):
		return AGREES, ""
	return DIFFERS, _("The store shows {0}; {1} gives {2}.").format(
		_store_figure(at_store, currency), row.price_list, price_lines.money_in(erp, currency)
	)


def _tier_lines(number, item, pack, values, row, groups, sides):
	"""Each tier the store holds beside ERPNext's Pricing Rules for the same people.

	`sides` holds what `holding_list_lines` worked out: the store's currency and company, what stops
	the store being compared (`price_lines.market_stop`), its Price List for the Store's Prices and
	what keeps that list from being used (`price_lines.store_list_problem`), and what WoodMart's
	reading found (`price_lines.woodmart_seen`).
	"""
	lines, currency = [], sides.currency
	for (what, group), text in sorted(values.items()):
		tiers = parse_tiers(text) if what == "product_pricetiers" else []
		if not tiers:
			continue
		if group == "b2c":
			label, customer_group, price_list, group_number = _("Everyone"), None, sides.store_list, None
			store_base = row.regular_price if row else None
		else:
			group_number = cint(group)
			paired = groups.get(group_number)
			label = group_label(paired, group_number)
			customer_group = paired.customer_group if paired else None
			price_list = paired.price_list if paired else None
			store_base = values.get(("regular_product_price", group)) or (row.regular_price if row else None)
		base = {
			"b2bking_group": group_number,
			"customer_group": customer_group,
			"erpnext_item": item,
			"store_reference": number,
		}
		subject = price_lines.item_words(item) or _("store product {0}").format(number)
		if not item or (group != "b2c" and not customer_group):
			why = (
				_("The store product has no ERPNext Item, so there is nothing to compare with.")
				if not item
				else _("B2BKing group {0} has no ERPNext Customer Group on the Store Connection.").format(
					label
				)
			)
			for tier in tiers:
				title = _("{0} tier {1}: {2}").format(
					label, price_lines.quantities(tier["from"], tier["to"]), subject
				)
				lines.append(
					price_lines.tier_line(
						TIER_LINE,
						tier,
						None,
						NOT_COMPARED,
						currency=currency,
						title=title,
						detail=why,
						**base,
					)
				)
			continue
		in_use, not_used = price_lines.tiers_in_use(item, customer_group, price_list, sides.company)
		every = price_lines.in_store_units(in_use, pack)
		# While the store's settings do not agree with its market, every one is shown and none compared.
		erp_tiers, other_tiers = (every, []) if sides.stop else price_lines.in_currency(every, currency)
		# The price of the item before a tier, to work out a price of one: only from a list in the
		# store's currency. Otherwise, why not, and who puts it right.
		if group == "b2c":
			no_base = sides.store_list_problem
		elif not price_list:
			no_base = _(
				"B2BKing group {0} has no price list on the Store Connection; a System Manager chooses one there."
			).format(label)
		elif currency and price_lines.list_currency(price_list) != currency:
			no_base = _(
				"The price list for B2BKing group {0}, {1}, is in {2}, not in the store's {3}; a System Manager chooses one in {3} on the Store Connection."
			).format(label, price_list, price_lines.list_currency(price_list), currency)
		else:
			no_base = None
		erp_base = store_price(item, price_list, pack) if price_list and not no_base else None
		no_base = no_base or (price_lines.no_item_price(price_list) if price_list else None)
		# Where WoodMart's rule for this product starts too (point 8).
		woodmart_rule, woodmart_starts = (
			sides.woodmart.starts.get(str(number), (None, [])) if group == "b2c" else (None, [])
		)
		for tier, twin, agreement in price_lines.compare_tiers(tiers, erp_tiers, store_base, erp_base):
			if (
				agreement == ONLY_IN_ERPNEXT
				and group == "b2c"
				and (item, twin["rule"]) in sides.woodmart.rules
			):
				continue
			# Only in the store's currency, as WoodMart's lines (F1), and only while the store's
			# settings agree with its market.
			problem = None
			if tier and twin:
				problem = sides.stop or price_lines.currency_problem(currency, [price_lines.rule_side(twin)])
			if problem:
				agreement = NOT_COMPARED
			shown = tier or twin
			title = _("{0} tier {1}: {2}").format(
				label, price_lines.quantities(shown["from"], shown["to"]), subject
			)
			# What was found first, then how the store's figure was read (the re-run of 4 Dec 2026:
			# What Was Found held only the caveat).
			if problem:
				detail = problem
			elif agreement in (DIFFERS, NOT_COMPARED):
				# Not Compared here: the price of one could not be worked out (point 3).
				detail = _tier_differences(tier, twin, store_base, erp_base, no_base)
			elif agreement == ONLY_IN_ERPNEXT:
				detail = _only_in_erpnext(group, sides.woodmart.state)
			elif agreement == ONLY_AT_STORE:
				other = price_lines.other_currency_words(tier, other_tiers, currency)
				if other:
					# Nothing in the store's currency; a rule for another market starts there (point 4).
					detail = (
						_("The store has this quantity price; ERPNext has none for it in {0}.").format(
							currency
						)
						+ " "
						+ other
					)
				else:
					detail = _("The store has this quantity price; ERPNext has none for it.")
			else:
				detail = _("The store and ERPNext give the same price of one at these quantities.")
			if agreement == ONLY_AT_STORE:
				for rule in price_lines.in_store_units(not_used, pack):
					if price_lines.same_starts([tier], [rule]) and rule["currency"] == currency:
						detail += " " + price_lines.not_used_words(rule)
			if tier and price_lines.same_starts([tier], [{"from": start} for start in woodmart_starts]):
				# WoodMart's rule by its title too, as WoodMart's own line names it (the wording check
				# of 0.13.3, F13).
				rule_title = price_lines.shorten(woodmart_rule["title"], price_lines.RULE_TITLE_LENGTH)
				both = (
					_('this B2BKing price for everyone and WoodMart\'s rule {0}, "{1}"').format(
						woodmart_rule["id"], rule_title
					)
					if rule_title
					else _("this B2BKing price for everyone and WoodMart's rule {0}").format(
						woodmart_rule["id"]
					)
				)
				detail += " " + price_lines.two_set_ups([tier["from"]], both)
			if tier:
				detail += " " + _(
					"The store's figures are read as prices of one. If the store's B2BKing setting Enter % instead of prices is on, they are percentages off."
				)
			lines.append(
				price_lines.tier_line(
					TIER_LINE, tier, twin, agreement, currency=currency, title=title, detail=detail, **base
				)
			)
	return lines


def _only_in_erpnext(group, woodmart_state):
	"""What Was Found for a Pricing Rule no tier at the store starts beside: what was looked at.

	The review of 5 Dec 2026, point 7: "the store has none" was said while WoodMart's quantity
	discounts, which are for everyone, had not been read.
	"""
	if group != "b2c":
		return _(
			"ERPNext has this quantity price for the group. B2BKing at the store has none for the group from this quantity."
		)
	if woodmart_state == price_lines.WOODMART_OFF:
		return _(
			"ERPNext has this quantity price for everyone. B2BKing at the store has none from this quantity, and WoodMart's quantity discounts are switched off at the store."
		)
	if woodmart_state == price_lines.WOODMART_NOT_READ:
		return _(
			"ERPNext has this quantity price for everyone. B2BKing at the store has none from this quantity; WoodMart's quantity discounts were not read, so the store may have one there. A PIM Manager or System Manager sees why on the Store Connection."
		)
	return _("ERPNext has this quantity price for everyone; the store has none.")


def _tier_differences(tier, twin, store_base, erp_base, no_base=None):
	"""What Was Found for a tier that differs: the price of one, the quantities it covers, or both.

	The review of 0.13.1 found "different prices of one" said of a tier whose price was the same and
	whose quantities ended elsewhere (10 to 49 at the store, 10 to 20 in ERPNext). Where the price of
	one cannot be worked out, `no_base` says why and who puts it right (the WoodMart reading of
	5 Dec 2026: "has no price for the item" said what was missing, not who adds it); over the same
	quantities that tier is Not Compared, not Differs (the review of 5 Dec 2026, point 3).
	"""
	quantities_differ, price_differs = price_lines.differences(tier, twin, store_base, erp_base)
	store_range = price_lines.quantities(tier["from"], tier["to"])
	erp_range = price_lines.quantities(twin["from"], twin["to"])
	erp_figure = price_lines.describe(twin["kind"], twin["value"], twin.get("currency"))
	if price_differs is None:
		# B2BKing's tiers are prices, so it is ERPNext's side whose price before the tier is missing.
		why = no_base or ""
		if quantities_differ:
			# What was found first, then who puts it right, as WoodMart's lines do (the wording check of
			# 0.13.3, F14).
			return (
				_(
					"The price of one could not be compared: ERPNext gives {0}, which is taken off the item's price. The quantities differ too: the store {2}, ERPNext {3}. {1}"
				)
				.format(erp_figure, why, store_range, erp_range)
				.strip()
			)
		return (
			_(
				"The price of one could not be compared at these quantities: ERPNext gives {0}, which is taken off the item's price. {1}"
			)
			.format(erp_figure, why)
			.strip()
		)
	if price_differs and quantities_differ:
		return _(
			"The store and ERPNext give different prices of one, and over different quantities: the store {0}, ERPNext {1}."
		).format(store_range, erp_range)
	if quantities_differ:
		return _(
			"The store and ERPNext give the same price of one, but over different quantities: the store {0}, ERPNext {1}."
		).format(store_range, erp_range)
	return _("The store and ERPNext give different prices of one at these quantities.")


def parse_tiers(text):
	"""B2BKing's "quantity:price;quantity:price;" as tiers of prices, lowest quantity first."""
	pairs = []
	for part in str(text or "").split(";"):
		if ":" not in part:
			continue
		quantity, price = part.split(":", 1)
		try:
			quantity, price = float(quantity.strip()), float(price.strip().replace(",", "."))
		except ValueError:
			continue
		if quantity > 0 and price > 0:
			pairs.append((quantity, price))
	pairs.sort()
	tiers = []
	for index, (quantity, price) in enumerate(pairs):
		following = pairs[index + 1][0] if index + 1 < len(pairs) else 0
		tiers.append(
			{
				"from": quantity,
				"to": following - 1 if following else 0,
				"kind": "Price",
				"value": price,
				# B2BKing gives only where a tier starts; it runs to where the next one starts.
				"implied_to": True,
			}
		)
	return tiers


# Inside
# ------


def _new_customers_group():
	"""The group a Customer the store app makes is given (as `woocommerce/orders.py` chooses it)."""
	return frappe.db.get_single_value("Selling Settings", "customer_group") or frappe.db.get_value(
		"Customer Group", {"is_group": 0}, "name", order_by="creation asc"
	)


def _next_revision(store, key):
	newest = frappe.db.sql(
		f"""select max(revision) from `tab{CHANGE}`
		where external_instance = %s and operation = %s and business_key = %s""",
		(store, GROUP_PRICE, key),
	)[0][0]
	return int(newest or 0) + 1


def _note(store, text, commit):
	round_notes.write(store, {"last_group_prices_on": now_datetime(), "last_group_prices_note": text}, commit)


def _check_manager():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
