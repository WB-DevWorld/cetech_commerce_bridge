# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A new product is put on sale at a WooCommerce shop by itself, once it is complete there.

The store app makes a new product at a shop where no customer sees it, and a person looks at it there and
presses Publish. While Put New Products on Sale by Themselves is ticked on the store's connection, the store
app does that too (the owner's word of 31 Dec 2026). Off until ticked, and never ticked by a ready-made set-up.

- **Only what the store app made there itself while the box was ticked.** The sender's answer says that it
  created the record; that is when a Bridge New Arrival is written. What was at the shop before, and every
  product a person made, is never touched.
- **Complete is asked of the shop, not of the plan** (`lacks`): a price above nought, a stock figure above nought, a picture, a
  category other than the shop's Uncategorized, and a delivery set-up of the shop that a person has checked
  (`delivery_setup.py`). What is missing is kept in words on the arrival, and it is looked at again every
  five minutes.
- **Choices first.** Each choice goes on sale when it has a price and stock; the main product only once
  the shop shows at least one of its choices, so that no page stands there with nothing to buy.
- **Once.** After an arrival was put on sale, or a person published, hid or binned it, the store app never
  touches its status again. **Leave it to a person** on the arrival says so before that.
- The sender looks once more at the moment of sending (`woocommerce/sender.py`, ``_publish``).
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from cetech_commerce_bridge import delivery_setup, round_notes
from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.sending import (
	CANCELLED,
	CHANGE,
	MANAGER_ROLES,
	REPLACEABLE_STATUSES,
	SENT,
	UNFINISHED_STATUSES,
	store_ids,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of, stores
from cetech_commerce_bridge.woocommerce import prices, stops
from cetech_commerce_bridge.woocommerce.client import CONNECTION, ReadOnlyClient
from cetech_commerce_bridge.woocommerce.sender import PRODUCT, PUBLISH, VARIATION
from cetech_commerce_bridge.woocommerce.stock import LISTING, MAPPING, MODEL, item_of
from cetech_commerce_bridge.wording import in_words

SWITCH = "publish_arrivals"
RECORD = "Bridge New Arrival"
WAITS = "Not Complete Yet"
GOING = "Going on Sale"
ON_SALE = "On Sale"
LEFT = "Left to a Person"
GONE = "No Longer at the Shop"
OPEN = (WAITS, GOING)
# What the shop calls a product that nobody has put on sale or taken off it.
NOT_YET = ("draft", "pending")
NO_CATEGORY = "uncategorized"
AT_ONCE = 200
PAGE = 50
PRODUCT_FIELDS = "id,type,status,price,manage_stock,stock_status,images,categories,meta_data"
CHOICE_FIELDS = "id,status,price,manage_stock,stock_status"


def is_on(store):
	return bool(store and cint(frappe.db.get_value(CONNECTION, store, SWITCH)) and kind_of(store) != MEDUSA)


def note_arrival(change, number):
	"""The sender has just made this product or choice at the shop: keep an eye on it, where ticked."""
	store = change.external_instance
	if change.operation not in (PRODUCT, VARIATION) or not number or not is_on(store):
		return None
	kind = "variation" if change.operation == VARIATION else "product"
	scope = {"external_instance": store, "store_entity_type": kind, "external_id": str(number)}
	if frappe.db.exists(RECORD, scope):
		return None
	subject = (change.subject_doctype, change.subject_name)
	product = subject[1] if subject[0] == MODEL else item_of(*subject)[2]
	parent = store_ids.reference_of(store, MODEL, product, "product") if kind == "variation" else None
	if not product or (kind == "variation" and not parent):
		return None
	doc = frappe.get_doc(
		{
			"doctype": RECORD,
			**scope,
			"title": frappe.db.get_value(CHANGE, change.name, "title") or product,
			"state": WAITS,
			"product_model": product,
			"parent_id": parent,
			"arrived_on": now_datetime(),
		}
	)
	doc.flags.from_store_app = True
	doc.insert(ignore_permissions=True)
	return doc.name


# What is missing
# ---------------


def lacks(store, product, now, choices, is_choice):
	"""What a new product or choice still needs at the shop before customers may see it, a sentence each.

	``now``: the shop's own answer about it. ``choices``: the shop's answers about its choices, for a
	product with choices."""
	missing = []
	with_choices = not is_choice and now.get("type") == "variable"
	if with_choices:
		if not any(row.get("status") == "publish" for row in choices or ()):
			missing.append(_("None of its choices is on sale yet."))
	else:
		if flt(now.get("price")) <= 0:
			missing.append(_no_price(store, now.get("id"), is_choice))
		if not now.get("manage_stock"):
			# WooCommerce calls a product that nobody counts "in stock", also one that has just arrived.
			missing.append(_("The shop has no stock figure for it yet."))
		elif now.get("stock_status") != "instock":
			missing.append(_("The shop shows none in stock."))
	if is_choice:
		return missing
	if not now.get("images"):
		missing.append(_("It has no picture at the shop."))
	if not any((row.get("slug") or "") != NO_CATEGORY for row in now.get("categories") or ()):
		missing.append(_("It is in no category at the shop."))
	setups = delivery_setup.counting_setups(store)
	if not setups:
		missing.append(_("This shop has no delivery set-up that a person has checked."))
	elif delivery_setup.is_collected(product, store) and not delivery_setup.offers_pick_up(setups):
		missing.append(_("The customer is to collect it, and the shop has no pick-up choice."))
	if product and stops.is_stopped(store, now.get("id"), product):
		missing.append(_("The PIM says it is not to be sold at this shop."))
	return missing


def _no_price(store, number, is_choice):
	"""Why the shop has no price for it. The PIM's page of a product writes one price list, and the shop
	may take its prices from another: whoever set the price reads here which one is empty."""
	words = _("The shop has no price above nought for it.")
	if not cint(frappe.db.get_value(CONNECTION, store, "send_prices")):
		return words + " " + _("Prices are not sent to this shop from here: type it at the shop.")
	price_list = store_values(store, "store_price_list")
	record = frappe.db.get_value(
		MAPPING,
		{
			"external_instance": store,
			"external_entity_type": "variation" if is_choice else "product",
			"external_id": str(number),
		},
		["internal_doctype", "internal_name"],
	)
	item = item_of(*record)[0] if record else None
	if not price_list or not item:
		return words
	if prices.store_price(item, price_list):
		return words + " " + _("Its price in ERPNext goes there by itself within the hour.")
	return (
		words
		+ " "
		+ _(
			"{0} has none on the price list {1}, where this shop's prices come from. Whoever sets prices adds an Item Price for that list in ERPNext."
		).format(item, price_list)
	)


def read_one(client, path):
	"""One record as the shop has it now, with its choices when it is a product with choices."""
	is_choice = "/variations/" in path
	now = client.get(path, {"_fields": CHOICE_FIELDS if is_choice else PRODUCT_FIELDS}).data or {}
	return now, (read_choices(client, path) if now.get("type") == "variable" else [])


def read_choices(client, path):
	found, page = [], 1
	while True:
		rows = client.get(
			f"{path}/variations", {"per_page": 100, "page": page, "_fields": CHOICE_FIELDS}
		).data
		found += rows or []
		if len(rows or ()) < 100:
			return found
		page += 1


# The round
# ---------


def queue_due_stores():
	"""Scheduler, every five minutes: a job for each shop that is ticked and has a new arrival."""
	for store in stores({SWITCH: 1}):
		if frappe.db.exists(RECORD, {"external_instance": store, "state": ("in", OPEN)}):
			frappe.enqueue(
				"cetech_commerce_bridge.woocommerce.arrivals.look",
				queue="long",
				store=store,
				job_id=f"bridge-new-arrivals-{store}",
				deduplicate=True,
			)


@frappe.whitelist(methods=["POST"])
def look_now(store):
	"""The button: look at the new arrivals of this shop now. Returns the counts."""
	_require_manager()
	if not is_on(store):
		frappe.throw(
			_("Tick Put New Products on Sale by Themselves first, and save."), frappe.ValidationError
		)
	return look(store)


def look(store, commit=True):
	"""Look at the arrivals that wait, the longest unlooked first, and put the complete ones on the send
	list to go on sale. Returns counts."""
	counts = frappe._dict(looked=0, listed=0, waits=0, done=0)
	if not is_on(store):
		return counts
	rows = frappe.get_all(
		RECORD,
		filters={"external_instance": store, "state": ("in", OPEN)},
		fields=["name", "title", "state", "store_entity_type", "external_id", "parent_id", "product_model"],
		order_by="looked_on asc, creation asc",
		limit=AT_ONCE,
	)
	if not rows:
		return counts
	products, choices = _read(store, rows)
	for row in rows:
		is_choice = row.store_entity_type == "variation"
		main = row.parent_id if is_choice else row.external_id
		now = choices.get(main, {}).get(row.external_id) if is_choice else products.get(main)
		state, words = _decide(store, row, now, list(choices.get(main, {}).values()), is_choice)
		counts.looked += 1
		counts.listed += int(state == GOING and row.state != GOING)
		counts.waits += int(state == WAITS)
		counts.done += int(state not in OPEN)
		frappe.db.set_value(
			RECORD, row.name, {"state": state, "missing": words or "", "looked_on": now_datetime()}
		)
	if commit:
		frappe.db.commit()
	_note(store, commit)
	return counts


def _read(store, rows):
	"""``({number: product}, {number: {number: choice}})`` as the shop has them now."""
	client = ReadOnlyClient(frappe.db.get_value(CONNECTION, {"external_instance": store}, "name"))
	numbers = sorted({row.parent_id or row.external_id for row in rows}, key=int)
	products, choices = {}, defaultdict(dict)
	for start in range(0, len(numbers), PAGE):
		found = client.get(
			"products",
			{
				"include": ",".join(numbers[start : start + PAGE]),
				"per_page": PAGE,
				"status": "any",
				"_fields": PRODUCT_FIELDS,
			},
		).data
		products.update({str(row.get("id")): row for row in found or ()})
	for number, product in products.items():
		if product.get("type") == "variable":
			choices[number] = {str(row.get("id")): row for row in read_choices(client, f"products/{number}")}
	return products, choices


def _decide(store, row, now, choices, is_choice):
	"""``(state, words)`` for one arrival, and its change on the send list when it is complete."""
	number = row.external_id
	path = f"products/{row.parent_id}/variations/{number}" if is_choice else f"products/{number}"
	last = _last_change(store, row)
	if last and last.status in UNFINISHED_STATUSES:
		return GOING, _("It is on the send list to go on sale.")
	if _was_put_on_sale(last):
		return ON_SALE, _("The store app put it on sale.")
	if last and last.status == CANCELLED:
		return LEFT, _("Somebody cancelled putting it on sale.")
	if not now:
		return GONE, _("The shop does not have it any more, or it is in the shop's bin.")
	if now.get("status") == "publish":
		return ON_SALE, _("A person put it on sale at the shop.")
	if now.get("status") not in NOT_YET:
		return LEFT, _("A person changed its status at the shop.")
	if missing := lacks(store, row.product_model, now, choices, is_choice):
		return WAITS, " ".join(missing)
	enqueue_change(
		external_instance=store,
		operation=PUBLISH,
		business_key=_key(row),
		payload={"path": path, "product": row.product_model},
		revision=0 if last is None else cint(last.revision) + 1,
		title=_("On sale: {0}").format(row.title)[:140],
		subject_doctype=MODEL,
		subject_name=row.product_model,
	)
	return GOING, _("It is complete and on the send list to go on sale.")


def _was_put_on_sale(last):
	return bool(last and last.status == SENT and not last.nothing_told)


def _key(row):
	return f"publish:{row.store_entity_type}:{row.external_id}"


def _last_change(store, row):
	return frappe.db.get_value(
		CHANGE,
		{"external_instance": store, "operation": PUBLISH, "business_key": _key(row)},
		["name", "status", "revision", "nothing_told", "sent_on"],
		as_dict=True,
		order_by="revision desc",
	)


def _note(store, commit):
	waits = frappe.db.count(RECORD, {"external_instance": store, "state": WAITS})
	going = frappe.db.count(RECORD, {"external_instance": store, "state": GOING})
	words = [
		in_words(
			going,
			_("1 new product or choice is going on sale."),
			_("{0} new products or choices are going on sale."),
		)
		if going
		else "",
		in_words(
			waits,
			_("1 is not complete yet, with what is missing."),
			_("{0} are not complete yet, each with what is missing."),
		)
		if waits
		else "",
	]
	words = " ".join(filter(None, words)) or _("No new product waits to go on sale.")
	round_notes.write(store, {"last_arrivals_on": now_datetime(), "last_arrivals_note": words}, commit)


# A person's word
# ---------------


@frappe.whitelist(methods=["POST"])
def leave_to_a_person(names):
	"""The button and the list's action: the store app never puts these on sale. ``names``: a list, as JSON.
	Returns how many."""
	_require_manager()
	left = 0
	for name in frappe.parse_json(names):
		row = frappe.db.get_value(
			RECORD, name, ["external_instance", "state", "store_entity_type", "external_id"], as_dict=True
		)
		if not row or row.state not in OPEN:
			continue
		words = _("{0} left it to a person.").format(frappe.utils.get_fullname())
		_take_back({"external_instance": row.external_instance, "business_key": _key(row)}, words)
		frappe.db.set_value(RECORD, name, {"state": LEFT, "missing": words})
		left += 1
	return left


def take_back_when_unticked(connection):
	"""Store Connection, on update: unticked means that nothing more goes on sale by itself, also not what
	stood on the send list. What had not gone on sale by then is left to a person."""
	if connection.get(SWITCH) or not connection.has_value_changed(SWITCH):
		return
	if connection.get_doc_before_save() is None:
		return
	words = _("Put New Products on Sale by Themselves was unticked.")
	_take_back({"external_instance": connection.external_instance}, words)
	for row in frappe.get_all(
		RECORD,
		filters={"external_instance": connection.external_instance, "state": ("in", OPEN)},
		fields=["name", "store_entity_type", "external_id"],
	):
		if _was_put_on_sale(_last_change(connection.external_instance, row)):
			values = {"state": ON_SALE, "missing": _("The store app put it on sale.")}
		else:
			values = {"state": LEFT, "missing": words}
		frappe.db.set_value(RECORD, row.name, values)


def _take_back(scope, note):
	for name in frappe.get_all(
		CHANGE,
		filters={**scope, "operation": PUBLISH, "status": ("in", REPLACEABLE_STATUSES)},
		pluck="name",
	):
		prices._cancel(name, note)


def words_for(store, product):
	"""For the product's page (`simple._at_shop`): that customers do not see it yet, and why. None once it
	is on sale, and where the shop is not ticked."""
	if not is_on(store):
		return None
	row = frappe.db.get_value(
		RECORD,
		{"external_instance": store, "product_model": product, "store_entity_type": "product"},
		["state", "missing"],
		as_dict=True,
	)
	if not row or row.state not in (WAITS, LEFT):
		return None
	words = [_("Customers do not see it there yet."), row.missing or ""]
	# A product with choices waits for them: what they wait for, each thing once.
	of_choices = frappe.get_all(
		RECORD,
		filters={
			"external_instance": store,
			"product_model": product,
			"store_entity_type": "variation",
			"state": WAITS,
			"missing": ("is", "set"),
		},
		pluck="missing",
		order_by="creation asc",
		limit=AT_ONCE,
	)
	words += list(dict.fromkeys(of_choices))[:2]
	return " ".join(word for word in words if word)


def found_there(store, product):
	"""What the looks at a new product found of it at the shop, for the steps on the product's page
	(`guided/product_shops.py`): ``visible``, ``when``, and ``words`` and ``last`` where it went on sale.
	None where nobody knows: it was left to a person, it is gone, or it never arrived this way.

	Going on sale is said as what happened on a day. Whoever hides it at the shop afterwards is read by
	the next reading of the shop's products, which counts before this where it is newer."""
	row = frappe.db.get_value(
		RECORD,
		{"external_instance": store, "product_model": product, "store_entity_type": "product"},
		["state", "looked_on", "store_entity_type", "external_id"],
		as_dict=True,
	)
	if not row:
		return None
	last = _last_change(store, row) if row.state in (GOING, ON_SALE) else None
	if _was_put_on_sale(last):
		return frappe._dict(
			visible=True, when=last.sent_on, words=_("Put on sale on {0}"), last=_("It went on sale there")
		)
	if row.state == ON_SALE and row.looked_on:
		return frappe._dict(
			visible=True,
			when=row.looked_on,
			words=_("Found on sale on {0}"),
			last=_("A person put it on sale there"),
		)
	if row.state in OPEN and row.looked_on:
		return frappe._dict(visible=False, when=row.looked_on)
	return None


def forget(doc, method=None):
	"""A PIM product is being deleted: what the store app kept about its arrival never stops that."""
	frappe.db.delete(RECORD, {"product_model": doc.name})


def _require_manager():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
