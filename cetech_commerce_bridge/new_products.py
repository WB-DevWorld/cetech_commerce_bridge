# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A customer asks for a product that is new to us: from their words to its Item, and on to buying.

A request without an Item cannot be bought (``customer_requests.py``, rule 3). Rule 13 is what happens
until it has one, and this module does it. The owner's brief for the staff workflow asks for it:
"guide staff to create or link the minimum valid identity required by ERPNext, then return to the
waiting request with the Item selected".

- **What waits** is shown to whoever adds products, on their own page in the PIM (My Work): the
  customers' words, how many want it, and never a customer's name. Requests in the same words
  (capitals and spaces aside) are one line.
- **The product is added once.** When it is made there, or a person says that one the PIM has already is
  the one asked for, every waiting request in those words names it (``new_product``). A later request in
  the same words joins them while they still wait, so new demand leads to one product.
- **The request takes the product's Item by itself** as soon as there is nothing to choose: the product
  has one version, with no colour or size to pick (a size called "One size" is none to pick), and its
  stock item is in ERPNext. It is saved as a person would save it, so rules 1 and 2 place it: in stock, or on the draft Material Request.
- **With versions to choose from** (a colour, a size) a person chooses on the request: only whoever
  spoke with the customer knows which one is wanted.

The PIM asks through four hooks and never imports the store app: ``pim_products_asked_for``
(``waiting``), ``pim_product_asked_for`` (``of_product``), ``pim_products_goods_here`` (``goods_here``) and
``pim_product_added_for`` (``added``). The contract is docs/FOR_THE_PIM.md. Nothing here submits anything, and nobody is told anything by message.
"""

import frappe
from frappe import _
from frappe.core.doctype.user_permission.user_permission import get_user_permissions
from frappe.utils import cint, cstr, flt, format_date, getdate

from cetech_commerce_bridge import customer_requests
from cetech_commerce_bridge.customer_requests import (
	FINISHED,
	NEW,
	ON_REQUEST,
	READY,
	REQUEST,
	WAITS_FOR_PRODUCT,
	item_problem,
)

PRODUCT = "PIM Product Model"
VERSION = "PIM SKU"
CHOSEN = "PIM Product Attribute Value"
# Where a request's own page is, and the page of the PIM that adds the product a request asks for.
REQUEST_PAGE = "/desk/store-home/request/"
ADD_PAGE = "/desk/pim-home/add/asked/"
PRODUCT_PAGE = "/desk/pim-home/product/"
MOST_LOOKED_AT = 500
# A size that leaves the customer nothing to pick, as people write it.
ONE_SIZE = frozenset({"one size", "one-size", "one size fits all", "one size fits most", "free size"})
FIELDS = (
	"name",
	"item",
	"asked_for",
	"quantity",
	"customers",
	"customer_name",
	"phone",
	"email",
	"needed_by",
	"company",
	"warehouse",
	"status",
	"creation",
	"new_product",
)


# What the PIM asks
# -----------------


def waiting():
	"""Hook ``pim_products_asked_for``: what customers asked for that nobody has added yet, the oldest
	first. The PIM asks only for somebody who may add products; no customer's name is in it."""
	filters = {"status": WAITS_FOR_PRODUCT, "item": ("is", "not set"), "new_product": ("is", "not set")}
	if companies := _only_these_companies():
		filters["company"] = ("in", companies)
	groups = {}
	for row in _requests(filters):
		if words := same_words(row.asked_for):
			groups.setdefault(words, []).append(row)
	first = [rows[0].name for rows in groups.values()]
	readable = _readable(first)
	return [_line(rows, rows[0].name in readable) for rows in groups.values()]


def of_product(product):
	"""Hook ``pim_product_asked_for``: that customers wait for this product, and what happens next with
	their requests. None where no request names it, or every one of them is finished."""
	rows = _requests({"new_product": product, "status": ("not in", FINISHED)})
	if not rows:
		return None
	without = [row for row in rows if not row.item]
	first = (without or rows)[0]
	readable = _readable([first.name])
	answer = {"line": _who_wants(rows), "go": REQUEST_PAGE + first.name if readable else "", "label": ""}
	if readable:
		answer["label"] = _("See the request")
	here = next((row for row in rows if row.status in READY), None)
	if here and not without:
		return {**answer, "state": "goods_here", "why": _("The goods are at {0}.").format(here.warehouse)}
	# Fewer than anybody waits for, a minute before the requests are looked at, or bought before anybody
	# said on a request which version it is: no customer is rung yet, and the photos can be taken all the same.
	some = _some_are_here(rows, _items_of([product]) if without else {}) or (here and here.warehouse)
	came = _("There are goods at {0} now.").format(some) if some else ""
	if not without:
		if some:
			return {**answer, "state": "goods_here", "why": came}
		return {**answer, "state": "goes_on", "why": _gone_on(first)}
	stands = how_it_stands(product)
	if stands["state"] == "needs_item":
		why = _(
			"Nothing can be bought until it has its stock item in ERPNext, at Step 2. The request then takes that by itself and goes to buying."
		)
	elif stands["state"] == "choose":
		if stands["only"]:
			why = _(
				"It has one version, {0}. Whoever spoke with the customer says on the request whether that is the one they want. It then goes to buying by itself."
			).format(stands["versions"][0]["name"])
		else:
			why = _(
				"It has versions to choose from, so a person says on the request which one the customer wants. It then goes to buying by itself."
			)
		if readable:
			answer["label"] = (
				_("Say it on the request") if stands["only"] else _("Choose the version on the request")
			)
	else:
		why = _(
			"It has its stock item, {0}. The request takes it within a few minutes and goes to buying by itself."
		).format(stands["item"])
	if came and stands["state"] != "needs_item":
		return {**answer, "state": "goods_here", "why": f"{came} {why}"}
	return {**answer, "state": stands["state"], "why": why}


def goods_here(products):
	"""Hook ``pim_products_goods_here``: those of these products whose goods have come, all of them or the
	first pieces, by the same rule as ``of_product`` and in one question for a whole list."""
	if not products:
		return []
	waits = {}
	for row in _requests({"new_product": ("in", list(products)), "status": ("not in", FINISHED)}):
		waits.setdefault(row.new_product, []).append(row)
	unsaid = [product for product, rows in waits.items() if not all(row.item for row in rows)]
	items = _items_of(unsaid)
	shelves = _on_the_shelf([row for rows in waits.values() for row in rows], items)
	here = [
		product
		for product, rows in waits.items()
		if any(row.status in READY or shelves & _places(row, items) for row in rows)
	]
	return [name for name in here if name not in unsaid or how_it_stands(name)["state"] != "needs_item"]


def added(product, key):
	"""Hook ``pim_product_added_for``: the product was made for the request ``key``, or a person said that
	it is the one asked for. Every waiting request in the same words names it from now on.

	Refused in words where the request no longer waits for a product, so that nobody adds a product
	that was added a moment ago. Nothing is committed here."""
	first = frappe.db.get_value(
		REQUEST, cstr(key).strip(), ["name", "status", "asked_for", "new_product"], as_dict=True
	)
	if not first:
		frappe.throw(
			_("This customer's request is not here any more. Return to My Work and open it from there."),
			frappe.ValidationError,
		)
	if first.new_product == product:
		return
	if first.new_product:
		frappe.throw(
			_(
				"Somebody has added this product already: {0}. Return to My Work: it is not in the list any more."
			).format(title_of(first.new_product)),
			frappe.ValidationError,
		)
	if first.status != WAITS_FOR_PRODUCT:
		frappe.throw(
			_(
				'This customer\'s request does not wait for a product any more: it stands as "{0}". Return to My Work.'
			).format(_(first.status)),
			frappe.ValidationError,
		)
	waits = {"status": WAITS_FOR_PRODUCT, "item": ("is", "not set"), "new_product": ("is", "not set")}
	alike = [row.name for row in _requests(waits) if same_words(row.asked_for) == same_words(first.asked_for)]
	for name in sorted({first.name, *alike}):
		_names(frappe.get_doc(REQUEST, name), product)
	_go_on_soon(product)


# One product, however often it is asked for
# ------------------------------------------


def same_words(text):
	"""The customers' words without what does not count: capitals and spaces."""
	return " ".join(cstr(text).lower().split())


def look_for_the_same(doc):
	"""On saving a request that has no Item: another one in the same words may name its product already.

	Only one that still waits for that product counts. Once its goods are on order the words alone are
	no proof any more that this customer means the same thing, and a person says so."""
	before = None if doc.is_new() else doc.get_doc_before_save()
	if doc.new_product and before and same_words(before.asked_for) != same_words(doc.asked_for):
		_forget(
			doc, _("The customer's words changed, so the product that was being added is not named here now.")
		)
	if doc.new_product or not same_words(doc.asked_for):
		return
	others = _requests({"status": WAITS_FOR_PRODUCT, "new_product": ("is", "set"), "name": ("!=", doc.name)})
	for other in others:
		if same_words(other.asked_for) == same_words(doc.asked_for):
			_names(doc, other.new_product, _("Another customer asked in the same words."))
			_go_on_soon(other.new_product)
			return


def _names(doc, product, why=None):
	doc.db_set("new_product", product)
	customer_requests._note(
		doc,
		" ".join(
			filter(
				None,
				(
					why,
					_(
						"The product for this request is {0}. Once that has its stock item, the request goes on by itself."
					).format(title_of(product)),
				),
			)
		),
	)


def _forget(doc, why):
	doc.db_set("new_product", None)
	customer_requests._note(doc, why)


@frappe.whitelist(methods=["POST"])
def another_product(name):
	"""The product named on the request is not what the customer asked for. The request waits again, and
	stands on the page of whoever adds products again. For this one request only."""
	doc = frappe.get_doc(REQUEST, name)
	doc.check_permission("write")
	if doc.status != WAITS_FOR_PRODUCT or not doc.new_product:
		frappe.throw(
			_('No product is being added for this request: it stands as "{0}".').format(_(doc.status)),
			frappe.ValidationError,
		)
	_forget(
		doc, _("{0} is not what the customer asked for. It waits again.").format(title_of(doc.new_product))
	)
	return {"name": doc.name}


def forget_product(doc, method=None):
	"""PIM Product Model ``on_trash``: its requests name it no more, so that they never stand in the way
	of the deletion, and the ones that still wait show again to whoever adds products."""
	for name in frappe.get_all(REQUEST, filters={"new_product": doc.name}, pluck="name"):
		request = frappe.get_doc(REQUEST, name)
		if request.status == WAITS_FOR_PRODUCT:
			_forget(
				request, _("The product {0} was deleted. The request waits again.").format(title_of(doc.name))
			)
		else:
			request.db_set("new_product", None)


# From the product to the Item
# ----------------------------


def how_it_stands(product):
	"""Whether a request for this product can go on: ``{state, item, versions, only}``.

	``needs_item``: no version has a stock item that can be bought. ``choose``: a person chooses among
	``versions`` (``[{item, name, label}]``). ``goes_on``: there is nothing to choose, ``item`` is the one.
	``only``: the product has one version, with a size or a colour of its own. The customer may have asked
	for another one, so a person still says that it is right before it is bought."""
	rows = frappe.get_all(
		VERSION,
		filters={"product_model": product, "enabled": 1},
		fields=["name", "erp_item", "variant_label"],
		order_by="creation asc, name asc",
	)
	ready = [row for row in rows if row.erp_item and not item_problem(row.erp_item)]
	if not ready:
		return {"state": "needs_item", "item": None, "versions": [], "only": False}
	if len(rows) == 1 and not _something_to_pick(rows[0].name):
		return {"state": "goes_on", "item": ready[0].erp_item, "versions": [], "only": False}
	names = dict(
		frappe.get_all(
			"Item",
			filters={"name": ("in", [row.erp_item for row in ready])},
			fields=["name", "item_name"],
			as_list=True,
		)
	)
	return {
		"state": "choose",
		"item": None,
		"only": len(rows) == 1,
		"versions": [
			{
				"item": row.erp_item,
				"name": row.variant_label or names.get(row.erp_item) or row.erp_item,
				"label": " · ".join(
					dict.fromkeys(filter(None, (row.variant_label or names.get(row.erp_item), row.erp_item)))
				),
			}
			for row in ready
		],
	}


def _something_to_pick(version):
	"""Whether this version has a size or a colour that a customer could have wanted otherwise."""
	values = frappe.get_all(CHOSEN, {"parent": version, "parenttype": VERSION}, pluck="display_value")
	return any(same_words(value) not in ONE_SIZE for value in values)


def on_version_saved(doc, method=None):
	"""PIM SKU ``on_update``: a product customers wait for may have its stock item now. The work is done
	after the PIM has saved, and this never stops the saving."""
	try:
		if (
			doc.erp_item
			and doc.product_model
			and frappe.db.exists(REQUEST, {"new_product": doc.product_model, "status": WAITS_FOR_PRODUCT})
		):
			_go_on_soon(doc.product_model)
	except Exception:
		# The round of every minute finds it anyway.
		pass


def _go_on_soon(product):
	frappe.enqueue(
		"cetech_commerce_bridge.new_products.go_on",
		queue="short",
		enqueue_after_commit=True,
		product=product,
	)


def look_at_all(commit=True):
	"""Scheduler, every minute: every product that customers wait for, in case it could not go on at once."""
	products = frappe.get_all(
		REQUEST,
		filters={"status": WAITS_FOR_PRODUCT, "new_product": ("is", "set")},
		pluck="new_product",
		distinct=True,
		order_by=None,
	)
	return [name for product in sorted(products) for name in go_on(product, commit)]


def go_on(product, commit=True):
	"""Give the product's Item to every request that waits for it, where there is nothing to choose.
	Returns the requests that took it."""
	stands = how_it_stands(product)
	if stands["state"] != "goes_on":
		return []
	took = []
	for name in frappe.get_all(
		REQUEST,
		filters={"new_product": product, "status": WAITS_FOR_PRODUCT},
		pluck="name",
		order_by="creation asc, name asc",
	):
		frappe.db.savepoint("new_product_for_request")
		said = len(frappe.local.message_log or [])
		try:
			if take(name, stands["item"]):
				took.append(name)
		except Exception as error:
			frappe.db.rollback(save_point="new_product_for_request")
			frappe.local.message_log = (frappe.local.message_log or [])[:said]
			# Said once on the request: its page offers the same press, and says the reason again.
			customer_requests._say_once(
				frappe.get_doc(REQUEST, name),
				_("It could not take the Item {0} by itself. Open its page and press Go on with it.").format(
					stands["item"]
				),
			)
			if not isinstance(error, frappe.ValidationError):
				frappe.log_error(title=f"Bridge: customer request {name} and its new product")
		if commit:
			frappe.db.commit()
	return took


def take(name, item):
	"""Put the Item on one request that still waits and save it as its form would: the rules then check
	it against stock and place it. Whoever asked may do so; the round does it as the store app."""
	doc = frappe.get_doc(REQUEST, name, for_update=True)
	if doc.item or doc.status != WAITS_FOR_PRODUCT:
		return False
	doc.item = item
	doc.flags.ignore_permissions = True
	customer_requests._note(doc, _("The product has its stock item now: {0}.").format(item))
	doc.save()
	return True


# In words
# --------


def _requests(filters):
	return frappe.get_all(
		REQUEST,
		filters=filters,
		fields=list(FIELDS),
		order_by="creation asc, name asc",
		limit_page_length=MOST_LOOKED_AT,
	)


def _readable(names):
	"""Which of these requests this login may open."""
	if not names or not frappe.has_permission(REQUEST, "read"):
		return set()
	return set(frappe.get_list(REQUEST, filters={"name": ("in", names)}, pluck="name", limit_page_length=0))


def _only_these_companies():
	"""The companies somebody is kept to by User Permissions; empty for everybody else. Whoever adds
	products has no right of their own to requests, so what ERPNext would check is read here."""
	kept = get_user_permissions(frappe.session.user).get("Company") or []
	return sorted({row.doc for row in kept if row.get("applicable_for") in (None, "", REQUEST)})


def _line(rows, readable):
	days = [getdate(row.needed_by) for row in rows if row.needed_by]
	places = sorted({cstr(row.warehouse) for row in rows if row.warehouse})
	return {
		"key": rows[0].name,
		"words": " ".join(cstr(rows[0].asked_for).split()),
		"line": " · ".join(
			filter(
				None,
				(
					_who_wants(rows),
					", ".join(places),
					_("since {0}").format(_day(rows[0].creation)),
				),
			)
		),
		"mark": _("Needed by {0}").format(_day(min(days))) if days else "",
		"go": REQUEST_PAGE + rows[0].name if readable else "",
	}


def _who_wants(rows):
	"""How many customers want how many, with nobody's name."""
	behind = sum(cint(row.customers) for row in rows)
	people = {
		same_words(row.phone or row.email or row.customer_name) for row in rows if not cint(row.customers)
	}
	wanted = customer_requests._number(sum(flt(row.quantity) for row in rows))
	if behind + len(people) == 1:
		return _("1 customer wants {0}").format(wanted)
	return _("{0} customers want {1} in all").format(behind + len(people), wanted)


def _items_of(products):
	"""``{product: its stock items}``, for the requests that do not say yet which version is wanted."""
	found = {}
	if products:
		for row in frappe.get_all(
			VERSION,
			filters={"product_model": ("in", products), "enabled": 1, "erp_item": ("is", "set")},
			fields=["product_model", "erp_item"],
		):
			found.setdefault(row.product_model, []).append(row.erp_item)
	return found


def _places(row, items):
	"""Where the goods of a request would stand: its own Item, or any of its product's while none is said."""
	wanted = [row.item] if row.item else items.get(row.new_product, [])
	return {(item, row.warehouse) for item in wanted if row.warehouse}


def _some_are_here(rows, items):
	"""The shop or store of one of these requests where pieces of its goods stand, or None."""
	return min((shelf for _item, shelf in _on_the_shelf(rows, items)), default=None)


def _on_the_shelf(rows, items):
	"""``{(item, warehouse)}`` of these requests where at least one piece stands."""
	at = {place for row in rows for place in _places(row, items)}
	if not at:
		return set()
	bins = frappe.get_all(
		"Bin",
		filters={
			"item_code": ("in", sorted({item for item, _shelf in at})),
			"warehouse": ("in", sorted({shelf for _item, shelf in at})),
			"actual_qty": (">", 0),
		},
		fields=["item_code", "warehouse"],
	)
	return at & {(row.item_code, row.warehouse) for row in bins}


def _gone_on(row):
	if row.status == ON_REQUEST:
		return _(
			"It is with buying now. Its photos are taken when the goods come; whatever does not need the goods can be prepared before."
		)
	if row.status == NEW:
		return _("The request has its stock item. Buying or sales staff look at it again.")
	return _("The request has its stock item.")


def title_of(product):
	return cstr(frappe.db.get_value(PRODUCT, product, "product_name")) or product


def _day(value):
	return format_date(value, "d MMM yyyy")
