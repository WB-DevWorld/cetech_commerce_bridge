# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The way before the product, said one step at a time (Frank's walk of staging, 26 Dec 2026).

A customer's request passes through several hands: whoever wrote it down, a buyer, a storekeeper and
whoever tells the customer. Each of them has to see, without being told where to click, which request
this is, how far it has come, what they do now and what that does, or who has it when it is not
theirs, and the way back.

This module holds no rule. The rules are those of ``customer_requests.py`` (1 to 14) and ERPNext's
own. It reads where a request stands from the ordinary records, with the person's own rights, and
says it in one place:

- ``next_task`` decides what is next for one request and whose turn it is. The rows on the first
  page (``home``), the list behind each of them (``queue``), the request's own page (``request``) and
  the banner on ERPNext's buying forms (``banner``) all ask it or the words beside it, so they cannot
  disagree.
- Where the buying stands is read from ERPNext, the furthest step first: a draft Purchase Receipt, a
  Purchase Order whose goods are still to come, a draft Purchase Order, a submitted Material Request
  that still asks for the goods, the request's own draft.
- Whose turn it is follows the roles ERPNext gives: buying staff ask for and order goods, stock staff
  receive them, sales staff and whoever wrote the request down tell the customer. A person is only
  ever offered what ERPNext lets their login do, and looking at a page never saves anything.

Three presses at the end save the request exactly as its own form does (``choose_item``,
``take_item``, ``check_again``): the rules then place it as on any save.
"""

import html
import json

import frappe
from frappe import _
from frappe.utils import cint, flt, format_date, format_datetime, getdate, nowdate, strip_html

from cetech_commerce_bridge import customer_requests, new_products
from cetech_commerce_bridge.customer_requests import (
	CLOSED,
	FINISHED,
	IN_STOCK,
	IN_STOCK_SHOP,
	MATERIAL_REQUEST,
	NEW,
	ON_REQUEST,
	READY,
	REQUEST,
	SHOP_TELLS,
	TINY,
	TO_TELL,
	TOLD,
	WAITS_FOR_PRODUCT,
)
from cetech_commerce_bridge.guided import addresses, bring, checking, damaged, for_orders, market, numbers
from cetech_commerce_bridge.one_page import one_page
from cetech_commerce_bridge.shop_shelves import why_no_shelf
from cetech_commerce_bridge.wording import in_words

ORDER = "Purchase Order"
RECEIPT = "Purchase Receipt"
MOVE = checking.MOVE
# Suppliers' prices, asked for and answered (guided/prices.py).
ASKING = "Request for Quotation"
ANSWER = "Supplier Quotation"
BILL = "Purchase Invoice"
PAYMENT = "Payment Entry"
# What the page says of a new Purchase Receipt that takes goods back to the supplier.
RETURN = "Return"
# The ERPNext forms that say what they are for, for the requests behind them. A Stock Entry only where
# it moves goods out of a checking area (guided/checking.py) or brings them from another shop or store
# (guided/bring.py).
FORMS = (MATERIAL_REQUEST, ASKING, ANSWER, ORDER, RECEIPT, MOVE, BILL, PAYMENT)
PRODUCT = "PIM Product Model"
PIM_SKU = "PIM SKU"
CHECK_IN = "PIM Check In"

# The named steps of one request, in the order the work happens.
STEPS = (
	("asked", "Asked for"),
	("checked", "Checked against stock"),
	("ordered", "Ordered"),
	("came", "Goods came"),
	("told", "Customer told"),
)
# Each person's lists on the first page, in the order they are shown. The last is nobody's turn here.
QUEUES = {
	"tell": "Customers to tell",
	"product": "Requests that wait for a product to be added",
	"again": "Requests to look at again",
	"pass_on": "Material Requests to check for customers",
	"order": "Goods to order for customers",
	"receive": "Goods to receive for customers",
	"shelf": "Goods to put on the shelf for customers",
	"bring": "Goods to bring from another shop or store for customers",
	"damaged": "Goods for customers that came damaged or wrong",
	"waiting": "Requests that wait for someone else",
}
WAITING = "waiting"

SELLING = {"Sales User", "Sales Manager"}
BUYING = {"Purchase User", "Purchase Manager"}
STOCK = {"Stock User", "Stock Manager"}
ACCOUNTS = {"Accounts User", "Accounts Manager"}

MAKE_ORDER = "cetech_commerce_bridge.guided.once.order"
MAKE_QUOTATION = "cetech_commerce_bridge.guided.prices.ask_for"
MAKE_RECEIPT = "cetech_commerce_bridge.guided.once.receive"

FIELDS = (
	"name",
	"status",
	"item",
	"asked_for",
	"quantity",
	"stock_qty",
	"uom",
	"customer_name",
	"customers",
	"company",
	"warehouse",
	"material_request",
	"added_qty",
	"covered_by",
	"owner",
	"creation",
	"needed_by",
	"external_instance",
	"new_product",
)
# The sign between how many and what: 2 of something, as the order pages write it.
TIMES = "\u00d7"
ROWS_ON_HOME = 5
ROWS_ON_LIST = 100
MOST_LOOKED_AT = 500
MOST_NAMED = 5


# What is next for one request
# ----------------------------


def next_task(doc, memo=None):
	"""What happens next with one request, and whose turn it is.

	``{key, step, state, queue, title, why, mine, who, then, action, also, record}``: ``step`` is the
	named step the request stands at and ``state`` how (here, waiting, blocked, open, done); ``queue``
	the list it shows in for the person whose turn it is; ``action`` the one thing to press, only when
	it is this person's turn; ``who`` says who has it otherwise, and ``then`` how this person will know
	the outcome. ``memo`` keeps what was read from ERPNext, for a list of many requests."""
	memo = {} if memo is None else memo
	status = doc.status
	if status == TOLD:
		return _task("finished", "told", "done", _("Finished: the customer was told"), _told_words(doc))
	if status == CLOSED:
		return _task(
			"closed",
			"asked",
			"done",
			_("Closed without goods"),
			" ".join(filter(None, (doc.get("closed_why"), _("Nothing more happens with this request.")))),
		)
	if status in TO_TELL:
		return _sold_since(doc, memo) or _tell(doc)
	if status in SHOP_TELLS:
		return _task(
			"shop_tells",
			"told",
			WAITING,
			_("The shop tells its customers"),
			_(
				"An online shop sent this line and tells its own customers that the goods are at {0}. Nobody here has to ring anyone."
			).format(doc.warehouse),
			who=_("The online shop has it now."),
			then=_(
				"The line is finished when the shop says it has told them. It then stands as Customer told."
			),
		)
	if status == WAITS_FOR_PRODUCT:
		return _add_product(doc, memo)
	if status == NEW:
		return _look_again(
			doc,
			"again",
			_("Check this request again"),
			_(
				"It is not on a Material Request: ERPNext refused it, or its draft was deleted. What happened says why. Once that is put right, check it again."
			),
			{
				"kind": "press",
				"method": "cetech_commerce_bridge.guided.requests.check_again",
				"label": _("Check stock and buying again"),
				"does": _(
					"Saves the request again: it is checked against stock and put on the draft Material Request of {0}."
				).format(doc.company),
			},
		)
	return _buy(doc, memo)


def _task(
	key,
	step,
	state,
	title,
	why,
	queue=None,
	mine=False,
	who=None,
	then=None,
	action=None,
	also=(),
	ways_out=(),
):
	"""One answer of ``next_task``. A press is only given to the person whose turn it is; ``ways_out``
	are the light ones that somebody who waits may press too, because the wait may rest on a mistake."""
	return {
		"key": key,
		"step": step,
		"state": state,
		"queue": queue,
		"title": title,
		"why": why,
		"mine": bool(mine),
		"who": None if mine else who,
		"then": None if mine else then,
		"action": action if mine else None,
		"also": [*(also if mine else ()), *ways_out],
		"record": None,
	}


def _turn(mine):
	return "here" if mine else WAITING


def _tell(doc):
	mine = bool(_has(SELLING) or _wrote(doc)) and _may_write()
	here = (
		_("The goods were in stock at {0}.") if doc.status == IN_STOCK else _("The goods have come into {0}.")
	).format(doc.warehouse)
	return _task(
		"tell",
		"told",
		_turn(mine),
		_("Tell {0}").format(doc.customer_name or _("the customer")),
		" ".join(
			(
				here,
				_(
					"Ring or message the customer, then press Customer Told. Nothing is sent to the customer from here."
				),
			)
		),
		queue="tell",
		mine=mine,
		who=_who_tells(doc),
		then=_("Once somebody has told the customer, this request stands as Customer told."),
		action=_told(),
	)


def _who_tells(doc):
	return " ".join(filter(None, (_("Sales staff tell the customer."), _who_wrote(doc), _has_a_note(doc))))


def _told():
	return {
		"kind": "press",
		"method": "cetech_commerce_bridge.customer_requests.customer_told",
		"label": _("Customer Told"),
		"does": _(
			"Finishes this request and notes that you told them. Nothing is kept back for the customer after that: they buy the goods as anyone does."
		),
	}


def _sold_since(doc, memo):
	"""The goods came for this customer and went to somebody else before anybody rang, or None. The page
	said "The goods have come, ring the customer" all the same (found in the role-played business day: the
	last pieces were sold at the till)."""
	if "gone" not in memo:
		memo["gone"] = customer_requests.ready_and_gone()
	left = memo["gone"].get(doc.name)
	if left is None:
		return None
	mine = bool(_has(SELLING) or _wrote(doc)) and _may_write()
	return _task(
		"gone",
		"told",
		"blocked" if mine else WAITING,
		_("Look before you ring {0}").format(doc.customer_name or _("the customer")),
		_(
			"The goods came for this customer, and {0} of {1} stand free at {2} now. The others were sold or promised since, maybe to this customer. Does the customer have them? Then press Customer Told. If not, ask for the goods again."
		).format(_number(left), _number(doc.stock_qty), doc.warehouse),
		queue="tell",
		mine=mine,
		who=_who_tells(doc),
		then=_("Once somebody has asked for the goods again, this request goes on by itself."),
		action=bring.again(),
		also=[_told()],
	)


def _add_product(doc, memo):
	"""A request with no Item: somebody adds the product, the product gets its stock item, and only where
	there are versions does a person choose (new_products.py)."""
	may_choose = bool(_has(SELLING | BUYING) or _wrote(doc)) and _may_write()
	if doc.get("new_product"):
		return _being_added(doc, may_choose)
	mine = _may_add_products()
	return _task(
		"product",
		"checked",
		"blocked" if mine else WAITING,
		_("Add this product") if mine else _("It waits for the product to be added"),
		_(
			"This product is new to us, so nothing can be bought yet. Its name and its kind are enough to start: the goods need not be here. Once it has its stock item, this request takes it by itself and goes to buying."
		),
		queue="product",
		mine=mine,
		who=_("Somebody who adds products. The request stands on their page My Work in the PIM."),
		then=_(
			"Nothing for you to do here. The request goes on by itself, and this page says how far it is."
		),
		action={
			"kind": "link",
			"href": new_products.ADD_PAGE + _asked_first(doc, memo),
			"label": _("Add this product"),
			"does": _(
				"Opens Add a product in the PIM with the customer's words. Nothing is made by opening it."
			),
		},
		ways_out=[_choose_an_item()] if may_choose else [],
	)


def _asked_first(doc, memo):
	"""The request the PIM knows these words by: the oldest one that waits in the same words."""
	if "asked_first" not in memo:
		memo["asked_first"] = {
			new_products.same_words(row["words"]): row["key"] for row in new_products.waiting()
		}
	return memo["asked_first"].get(new_products.same_words(doc.asked_for), doc.name)


def _choose_an_item():
	return {"kind": "item", "label": _("We sell it already: choose its Item")}


def _being_added(doc, may_choose):
	"""The product for this request is known, and the request has not taken its Item yet."""
	stands = new_products.how_it_stands(doc.new_product)
	# Its name is said to everybody here: whoever spoke with the customer sees a wrong one first.
	named = new_products.title_of(doc.new_product)
	ways_out = []
	if may_choose:
		ways_out = [
			{
				"kind": "press",
				"method": "cetech_commerce_bridge.new_products.another_product",
				"label": _("It is another product"),
			}
		]
	if stands["state"] == "goes_on":
		return _task(
			"take_item",
			"checked",
			_turn(may_choose),
			_("Go on with its stock item"),
			_(
				"{0} has its stock item now, {1}. The request takes it by itself within a few minutes, and you need not wait for that."
			).format(named, stands["item"])
			if may_choose
			else _("{0} has its stock item now, {1}.").format(named, stands["item"]),
			queue="again",
			mine=may_choose,
			who=_("The store app: the request takes the stock item by itself within a few minutes."),
			then=_("It is then checked against stock and goes to buying."),
			action={
				"kind": "press",
				"method": "cetech_commerce_bridge.guided.requests.take_item",
				"label": _("Go on with it"),
				"does": _(
					"Puts the Item on this request. It is then checked against stock and put on the draft Material Request of {0}."
				).format(doc.company),
			},
			ways_out=ways_out,
		)
	if stands["state"] == "choose" and stands["only"]:
		return _task(
			"choose_version",
			"checked",
			"blocked" if may_choose else WAITING,
			_("Is {0} what the customer wants?").format(stands["versions"][0]["name"]),
			_(
				"{0} has this one version. Compare it with what the customer asked for before it is bought. Do they want another one? Then somebody who adds products adds that version first, and you choose it here."
			).format(named),
			queue="again",
			mine=may_choose,
			who=_("Sales or buying staff, or whoever wrote the request down, say it here."),
			then=_("The request then goes on by itself."),
			action={
				"kind": "press",
				"method": "cetech_commerce_bridge.guided.requests.take_item",
				"label": _("Yes, it is the one they want"),
				"does": _(
					"Puts it on this request. It is then checked against stock and goes to buying by itself."
				),
			},
			ways_out=ways_out,
		)
	if stands["state"] == "choose":
		return _task(
			"choose_version",
			"checked",
			"blocked" if may_choose else WAITING,
			_("Choose the version the customer wants"),
			_("It is {0}, which comes in versions. Only the customer can say which one they want.").format(
				named
			),
			queue="again",
			mine=may_choose,
			who=_("Sales or buying staff, or whoever wrote the request down, choose it here."),
			then=_("The request then goes on by itself."),
			action={
				"kind": "item",
				"label": _("Choose the version"),
				"versions": stands["versions"],
				"does": _(
					"Puts that version on this request. It is then checked against stock and goes to buying by itself."
				),
			},
			ways_out=ways_out,
		)
	mine = _may_add_products() and frappe.has_permission(PRODUCT, "read", doc.new_product)
	return _task(
		"product_item",
		"checked",
		"blocked" if mine else WAITING,
		_("Give {0} its stock item").format(named) if mine else _("{0} is being added").format(named),
		_(
			"The request takes the stock item by itself once it is there, and goes to buying. The goods need not be here for that."
		),
		queue="product",
		mine=mine,
		who=_("Somebody who adds products. The product stands on their page My Work in the PIM."),
		then=_(
			"Nothing for you to do here. The request goes on by itself, and this page says how far it is."
		),
		action={
			"kind": "link",
			"href": f"{new_products.PRODUCT_PAGE}{doc.new_product}/step-2",
			"label": _("Go on to Step 2 of the product"),
			"does": _("Opens the product under Prepare product. Nothing is changed by opening it."),
		},
		ways_out=ways_out,
	)


def _look_again(doc, key, title, why, action=None):
	mine = bool(_has(SELLING | BUYING) or _wrote(doc)) and _may_write()
	return _task(
		key,
		"checked" if key == "again" else "ordered",
		"open",
		title,
		why,
		queue="again",
		mine=mine,
		who=_("Buying or sales staff look at it."),
		then=_know(doc),
		action=action,
	)


def _buy(doc, memo):
	"""A request that waits for goods: the task is wherever the buying stands in ERPNext, or the bringing
	where they come from another shop or store of the company."""
	return bring.next_task(doc, memo) or bought(doc, memo)


def bought(doc, memo):
	"""The task of goods that are bought, by where the buying stands. ``doc`` is a request, or the goods that
	a shop's order waits for, with the same names on it (guided/for_orders.py)."""
	found = _buying(doc, memo)
	stage = found["stage"]
	if here := _to_check(doc, stage, memo):
		return here
	request, order, receipt = found.get("material_request"), found.get("order"), found.get("receipt")
	if stage == "request_draft":
		mine = _my_turn("pass_on")
		task = _task(
			stage,
			"ordered",
			_turn(mine),
			_("Check Material Request {0} and pass it to buying").format(request),
			_(
				"The goods for this request are on the draft Material Request {0}. Nothing is ordered until it is submitted."
			).format(request),
			queue="pass_on",
			mine=mine,
			who=_("A buyer checks the draft Material Request and submits it."),
			then=_know(doc),
			action=_open(
				MATERIAL_REQUEST,
				request,
				_("Check the Material Request"),
				_("Opens {0}. There you check each line and pass it to buying.").format(request),
			),
		)
		task["record"] = _record(MATERIAL_REQUEST, request)
	elif stage == "to_order" and (asking := _prices_asked(request, memo)):
		task = _task(
			"prices",
			"ordered",
			_turn(asking["mine"]),
			asking["title"],
			_(
				"Suppliers are asked for their prices before the goods of Material Request {0} are ordered."
			).format(request),
			queue="order",
			mine=asking["mine"],
			who=asking["who"],
			then=_know(doc),
			action=asking["open"],
			also=[_open(MATERIAL_REQUEST, request, _("Open Material Request {0}").format(request), None)],
		)
		task["record"] = _record(asking["open"]["doctype"], asking["open"]["name"])
	elif stage == "to_order":
		mine = _my_turn("order")
		task = _task(
			stage,
			"ordered",
			_turn(mine),
			_("Order the goods of Material Request {0}").format(request),
			_("Material Request {0} asks for the goods and no Purchase Order holds them yet.").format(
				request
			),
			queue="order",
			mine=mine,
			who=_("A buyer orders the goods."),
			then=_know(doc),
			action=_make(
				MAKE_ORDER,
				MATERIAL_REQUEST,
				request,
				_("Make the Purchase Order"),
				_(
					"Opens a new Purchase Order with the goods of {0} filled in. Nothing is saved until you press Save."
				).format(request),
			),
			also=[
				*_ask_for_prices(request),
				_open(MATERIAL_REQUEST, request, _("Open Material Request {0}").format(request), None),
			],
		)
		task["record"] = _record(MATERIAL_REQUEST, request)
	elif stage == "to_move":
		# Asked to be moved by somebody else, ERPNext's own reorder for example.
		mine = _my_turn("move")
		stands = bring.how_it_stands(request)
		task = _task(
			stage,
			"ordered",
			_turn(mine),
			_("Bring the goods of Material Request {0}").format(request),
			_("{0}. Take them from the shelf there.").format("; ".join(bring.ways(stands.rows))),
			queue="bring",
			mine=mine,
			who=_("A storekeeper brings the goods."),
			then=_know(doc),
			action=bring.book(stands),
		)
		task["record"] = _record(MATERIAL_REQUEST, request)
	elif stage == "order_draft":
		mine = _my_turn("place")
		task = _task(
			stage,
			"ordered",
			_turn(mine),
			_("Check Purchase Order {0} and place the order").format(order),
			_("Purchase Order {0} is a draft. The goods are not on order until it is submitted.").format(
				order
			),
			queue="order",
			mine=mine,
			who=_("A buyer checks the draft Purchase Order and submits it."),
			then=_know(doc),
			action=_open(
				ORDER,
				order,
				_("Check the Purchase Order"),
				_("Opens {0}. There you check it and place the order.").format(order),
			),
		)
		task["record"] = _record(ORDER, order)
	elif stage == "to_receive":
		mine, refused = _not_refused("receive", ORDER, order)
		here = _here_already(doc)
		task = _task(
			stage,
			"came",
			_turn(mine),
			# Whoever stands at the door sees whose van it is, not the number of our order.
			_("Receive the goods from {0}").format(_supplier_of(order)),
			" ".join(
				filter(
					None,
					(
						_("The goods are on order with Purchase Order {0}.").format(order),
						_expected_words(found.get("expected")),
						here,
						_("When the rest comes, count it and make the Purchase Receipt.")
						if here
						else _("When they come, count them and make the Purchase Receipt."),
					),
				)
			),
			queue="receive",
			mine=mine,
			who=refused
			or (
				_(
					"A buyer asks the supplier for the new day. A storekeeper receives the goods when they come."
				)
				if _is_past(found.get("expected"))
				else _("A storekeeper receives the goods when they come.")
			),
			then=_know(doc),
			action=_make(
				_receipt_method(order),
				ORDER,
				order,
				_("Receive the goods"),
				_(
					"Opens a new Purchase Receipt with the goods of {0} filled in. Nothing is in stock until it is submitted."
				).format(order),
			),
			also=[_open(ORDER, order, _("Open Purchase Order {0}").format(order), None)],
		)
		task["record"], task["pieces"] = _record(ORDER, order), found["pieces"]
		task["expected"] = found.get("expected")
	elif stage == "receipt_draft":
		mine, refused = _not_refused("put_in", RECEIPT, receipt)
		task = _task(
			stage,
			"came",
			_turn(mine),
			_("Check the count on Purchase Receipt {0}").format(receipt),
			_("Purchase Receipt {0} is a draft. The goods are not in stock until it is submitted.").format(
				receipt
			),
			queue="receive",
			mine=mine,
			who=refused or _("A storekeeper checks the count and submits the Purchase Receipt."),
			then=_know(doc),
			action=_open(
				RECEIPT,
				receipt,
				_("Check the Purchase Receipt"),
				_("Opens {0}. There you check the count and put the goods into stock.").format(receipt),
			),
		)
		task["record"] = _record(RECEIPT, receipt)
	elif stage == "damaged":
		task = _settle(doc, receipt, found["pieces"], memo)
	elif here := bring.marking(doc):
		return here
	else:
		task = _look_again(
			doc,
			"nothing_coming",
			_("Nothing is on order for these goods now"),
			_(
				"ERPNext shows no Material Request and no Purchase Order that still has them to come: what covered this request was stopped, closed or cancelled, or the goods went to somebody else. Does the customer still want them? Then ask for them again."
			),
			bring.again(),
		)
	return task


def _prices_asked(request, memo):
	"""What is next with the prices that suppliers are asked for before these goods are ordered, or None
	when nobody asks (guided/prices.py)."""
	from cetech_commerce_bridge.guided import prices

	key = (ASKING, request)
	if key not in memo:
		name = prices.asked([request]).get(request)
		memo[key] = prices.step(name) if name else None
	return memo[key]


def _ask_for_prices(request):
	"""The light way beside ordering at once, for a login that ERPNext lets write a Request for Quotation."""
	if not _my_turn("begin_asking"):
		return []
	return [_make(MAKE_QUOTATION, MATERIAL_REQUEST, request, _("Ask suppliers for prices first"), None)]


def _bought_at_the_market(request):
	"""The way for a buyer who paid cash at the market (guided/market.py), where a supplier stands for it."""
	if not market.supplier():
		return []
	return [_make(market.MAKE_ORDER, MATERIAL_REQUEST, request, _("Bought at the market with cash"), None)]


def _new_market_order(form):
	"""What was bought at the market, not saved yet: the prices are the buyer's to write."""
	asked = any(row.material_request for row in form.rows)
	task = _form_task(
		"request",
		"order",
		_("Write what you paid for each line, then save")
		if asked
		else _("Write down what you bought and what you paid, then save"),
		_(
			"The goods are filled in from the Material Request. The price goes under Rate, for one of the unit on the line. Take out what you did not find: it stays on the Material Request, to be bought another time."
		)
		if asked
		else _(
			"Check the company, choose the shop or store the goods go to under Set Target Warehouse, then write one line for each thing you bought. The price goes under Rate, for one of the unit on the line."
		),
		True,
		None,
		{
			"kind": "save",
			"label": _("Save the purchase"),
			"does": _("Saves it as a draft Purchase Order. The storekeeper does not see it yet."),
		},
	)
	task["help"] = [
		_(
			"Keep the cash bill for accounts. A photo of it can go under Attachments once this purchase is saved."
		),
		*_more_than_asked(form),
	]
	if not asked:
		task["help"] += [
			_(
				"Were the goods asked for on a Material Request? Start from that one instead, with Bought at the market with cash: then it stops asking for them."
			),
			_("Goods that are new to us have no Item yet: whoever adds products makes it first."),
		]
	return task


def _more_than_asked(form):
	"""ERPNext refuses more on a row than its Material Request asks for, with words about a limit."""
	if not market.takes_no_more() or not any(row.material_request for row in form.rows):
		return []
	return [
		_(
			"More pieces than were asked for, a full carton for example? Leave the line as it is and add a new row with the same goods for the rest: ERPNext takes no more on this line than the Material Request asks for."
		)
	]


def _without_a_price(form):
	"""The goods of a draft Purchase Order whose line has no price, in a sentence, or None."""
	free = list(dict.fromkeys(row.item_code for row in form.rows if row.item_code and not flt(row.rate)))
	if not free:
		return None
	memo = {}
	goods = [_item_name(item, memo) for item in free[:MOST_NAMED]] + (
		[_("and more")] if len(free) > MOST_NAMED else []
	)
	return _("No price stands on the line of {0}: write it under Rate first.").format(", ".join(goods))


def _new_order(form):
	"""A Purchase Order that nobody saved yet: made from a supplier's price, from a Material Request, for
	what was bought at the market, or written by hand."""
	if market.is_market(form.supplier):
		return _new_market_order(form)
	priced = any(row.supplier_quotation for row in form.rows)
	if priced:
		title = _("Check each line and the day, then save")
		why = _(
			"The supplier, the goods and the prices are filled in from the price you chose. Check how many and the day they are expected. Nothing is ordered until this Purchase Order is saved and then submitted."
		)
	else:
		title = _("Choose the supplier, check each line, then save")
		why = (
			_(
				"The goods are filled in from the Material Request. Check the supplier, how many, the price and the day they are expected. Nothing is ordered until this Purchase Order is saved and then submitted."
			)
			if any(row.material_request for row in form.rows)
			else _(
				"Check the supplier, the goods, how many, the price and the day they are expected. Nothing is ordered until this Purchase Order is saved and then submitted."
			)
		)
	task = _form_task(
		"request",
		"order",
		title,
		why,
		True,
		None,
		{
			"kind": "save",
			"label": _("Save the Purchase Order"),
			"does": _("Saves it as a draft. Nothing is ordered yet."),
		},
		also=[] if priced else _prices_first(form),
	)
	task["help"] = [] if priced else _more_than_asked(form)
	if any(_is_past(row.day) if row.day else row.material_request for row in form.rows):
		# ERPNext refuses to save a day that has passed, and its words name a row and not the box above. In an
		# order made straight from a Material Request it leaves such a day out, and then asks for one.
		task["help"].insert(
			0,
			_(
				"The day these goods were needed by has passed. Write the day the supplier brings them under Required By, above the goods."
			),
		)
	return task


def _prices_first(form):
	"""On a new Purchase Order for one Material Request, for a buyer who does not know the price yet:
	asking comes before choosing the supplier. Not where the suppliers were asked already."""
	names = {row.material_request for row in form.rows if row.material_request}
	if len(names) != 1:
		return []
	request = names.pop()
	return [] if _prices_asked(request, {}) else _ask_for_prices(request)


def _here_already(doc):
	"""A part of what this request waits for is here and promised to nobody. It is marked when all is."""
	free = customer_requests.free_pieces(doc.item, doc.warehouse)
	if free <= TINY or free + TINY >= flt(doc.stock_qty):
		return None
	return _("{0} of the {1} are free at {2} already.").format(
		_number(free), _number(doc.stock_qty), doc.warehouse
	)


def _settle(doc, receipt, pieces, memo):
	"""Nothing more is on its way because a part came damaged or wrong: until that is settled with the
	supplier, ERPNext counts it as delivered and expects no other."""
	mine = _my_turn("send_back")
	task = _task(
		"damaged",
		"came",
		_turn(mine),
		_("Settle what came damaged on Purchase Receipt {0} with the supplier").format(receipt),
		" ".join(
			filter(
				None,
				(
					_("{0} came damaged or wrong, and no other is on order for it.").format(
						_times(pieces, _item_name(doc.item, memo))
					),
					_here_already(doc),
				),
			)
		),
		queue="damaged",
		mine=mine,
		who=_("A buyer settles it with the supplier: a replacement, or the money back."),
		then=_know(doc),
		action=_open(
			RECEIPT,
			receipt,
			_("Settle the damaged goods"),
			_("Opens {0}, which says how. Nothing is changed by opening it.").format(receipt),
		),
	)
	task["record"], task["pieces"] = _record(RECEIPT, receipt), pieces
	return task


def _to_check(doc, stage, memo):
	"""The goods of this request are in the building and wait to be checked: the task is to put them on
	the shelf. None while what waits there is not enough and more is still to come."""
	key = ("to check", doc.item, doc.company)
	if key not in memo:
		memo[key] = checking.waiting(doc.company, doc.item)
	receipts, rest = memo[key]
	places = {row.warehouse for rows in receipts.values() for row in rows.values()} | set(rest)
	pieces = sum(row.pieces for rows in receipts.values() for row in rows.values())
	pieces += sum(sum(found.values()) for found in rest.values())
	settled = stage in ("nothing_coming", "damaged")
	if pieces <= TINY or (not settled and pieces + TINY < flt(doc.stock_qty)):
		return None
	mine = _my_turn("move")
	# The oldest delivery first: it has waited longest.
	receipt = next(reversed(receipts), None)
	place = sorted(places)[0]
	task = _task(
		"to_shelf",
		"came",
		_turn(mine),
		_("Check the goods of Purchase Receipt {0}, then put them on the shelf").format(receipt)
		if receipt
		else _("Check the goods in {0}, then put them on the shelf").format(place),
		_(
			"{0} came and wait in {1}. Nothing is sold from there: this request is marked when they are at {2}."
		).format(_times(pieces, _item_name(doc.item, memo)), " and ".join(sorted(places)), doc.warehouse),
		queue="shelf",
		mine=mine,
		who=_("A storekeeper checks the goods and puts them on the shelf."),
		then=_know(doc),
		action=_shelf_action(receipt, place),
	)
	task["record"] = _record(RECEIPT, receipt) if receipt else _record("Warehouse", place)
	task["pieces"] = pieces
	return task


def _shelf_action(receipt, place=None):
	"""The one press that opens the move out of the checking area: the draft somebody began, or a new
	one with what waits filled in."""
	begun = checking.drafts([receipt]).get(receipt) if receipt else None
	if begun:
		return _open(
			MOVE,
			begun,
			_("Finish the move to the shelf"),
			_("Opens the draft {0}. Nothing is moved until it is submitted.").format(begun),
		)
	return _make(
		checking.TO_THE_SHELF if receipt else checking.REST_TO_THE_SHELF,
		RECEIPT if receipt else "Warehouse",
		receipt or place,
		_("Put them on the shelf"),
		_("Opens a new Stock Entry with these goods filled in. Nothing is moved until it is submitted."),
	)


def _open(doctype, name, label, does):
	return {"kind": "open", "doctype": doctype, "name": name, "label": label, "does": does}


def _make(method, doctype, name, label, does):
	"""A new ERPNext record, filled in from one that exists. Nothing is saved by opening it."""
	return {"kind": "make", "method": method, "doctype": doctype, "name": name, "label": label, "does": does}


def _record(doctype, name):
	return {"doctype": doctype, "name": name}


# Where the buying stands
# -----------------------


def _buying(doc, memo):
	"""Where the buying of a waiting request's goods stands in ERPNext: ``{stage, material_request,
	order, receipt, expected}``. The request's own Material Request is followed first, then the one that
	covered it (a reorder, a colleague's); where neither leads anywhere any more, whatever still has the
	Item to come for the company."""
	request, covering = doc.get("material_request"), _covering(doc)
	key = (doc.item, doc.company, request, covering)
	if key not in memo:
		memo[key] = (
			_own_buying(doc.item, request)
			or _own_buying(doc.item, covering)
			or _any_buying(doc.item, doc.company)
			or {"stage": "nothing_coming"}
		)
	return memo[key]


def _covering(doc):
	"""The Material Request that already asked for these goods when the request was placed, or None.
	Only its number was kept, as the last word of Covered By (``customer_requests._what_covers``)."""
	words = (doc.get("covered_by") or "").split()
	return words[-1] if words and frappe.db.exists(MATERIAL_REQUEST, words[-1]) else None


def _own_buying(item, material_request):
	if not material_request:
		return None
	request = frappe.db.get_value(
		MATERIAL_REQUEST, material_request, ["docstatus", "status", "material_request_type"], as_dict=True
	)
	if not request or request.docstatus == 2:
		return None
	if request.docstatus == 0:
		return {"stage": "request_draft", "material_request": material_request}
	orders = frappe.db.sql(
		"""select po.name, po.docstatus, min(line.schedule_date),
			sum((line.qty - line.received_qty) * coalesce(nullif(line.conversion_factor, 0), 1))
		from `tabPurchase Order Item` line join `tabPurchase Order` po on po.name = line.parent
		where line.material_request = %s and line.item_code = %s and po.docstatus < 2
		and po.status not in ('Closed', 'On Hold')
		group by po.name, po.docstatus order by po.creation asc, po.name asc""",
		(material_request, item),
	)
	if found := _furthest(item, orders, material_request):
		return found
	still_open = frappe.db.sql(
		"""select sum(stock_qty - ordered_qty) from `tabMaterial Request Item`
		where parent = %s and item_code = %s and stock_qty > ordered_qty""",
		(material_request, item),
	)
	if request.status != "Stopped" and still_open and flt(still_open[0][0]) > TINY:
		return _asks_for(material_request, request.material_request_type)
	return _came_damaged(item, [row[0] for row in orders if row[1] == 1], material_request)


def _came_damaged(item, orders, material_request):
	"""Every piece these Purchase Orders asked for was delivered, and some of them came damaged."""
	if not orders:
		return None
	company = frappe.db.get_value(ORDER, orders[0], "company")
	found = damaged.of_orders(orders, item, company)
	if not found:
		return None
	name = next(reversed(found))
	return {
		"stage": "damaged",
		"material_request": material_request,
		"receipt": name,
		"pieces": found[name],
	}


def _any_buying(item, company):
	"""The same for a request that added nothing of its own: it is covered by what was asked for or on
	order already, so whatever still has its Item to come for the company is what it waits for."""
	orders = frappe.db.sql(
		"""select po.name, po.docstatus, min(line.schedule_date),
			sum((line.qty - line.received_qty) * coalesce(nullif(line.conversion_factor, 0), 1))
		from `tabPurchase Order Item` line join `tabPurchase Order` po on po.name = line.parent
		where line.item_code = %s and po.company = %s and po.docstatus < 2
		and po.status not in ('Closed', 'On Hold')
		group by po.name, po.docstatus order by po.creation asc, po.name asc""",
		(item, company),
	)
	if found := _furthest(item, orders, None):
		return found
	asked = frappe.db.sql(
		f"""select mr.name, line.warehouse, mr.material_request_type, sum(line.stock_qty - line.ordered_qty)
		from `tabMaterial Request Item` line
		join `tabMaterial Request` mr on mr.name = line.parent
		join `tabWarehouse` warehouse on warehouse.name = line.warehouse
		where line.item_code = %s and warehouse.company = %s and mr.docstatus = 1
		and mr.status != 'Stopped' and mr.material_request_type != 'Material Issue'
		and line.stock_qty > line.ordered_qty and not ({customer_requests.FOR_ONE_CUSTOMER})
		group by mr.name, line.warehouse, mr.material_request_type
		order by mr.creation asc, mr.name asc""",
		(item, company),
	)
	# What no longer counts as coming (rule 9) is passed over, as the rules pass it over.
	gone = customer_requests._no_longer_coming(item, company) if asked else {}
	for name, warehouse, kind, still_open in asked:
		if flt(still_open) - gone.get((name, warehouse), 0) > TINY:
			return _asks_for(name, kind)
	return _came_damaged(item, [row[0] for row in orders if row[1] == 1], None)


def _asks_for(material_request, kind):
	stage = "to_move" if kind == "Material Transfer" else "to_order"
	return {"stage": stage, "material_request": material_request}


def _furthest(item, orders, material_request):
	"""The furthest of these Purchase Orders: one with a draft Purchase Receipt, one whose goods are
	still to come, a draft. None when no order has this Item to come."""
	coming = [row for row in orders if row[1] == 1 and flt(row[3]) > TINY]
	for name, _state, expected, _left in coming:
		receipt = frappe.db.sql(
			"""select pr.name from `tabPurchase Receipt Item` line
			join `tabPurchase Receipt` pr on pr.name = line.parent
			where line.purchase_order = %s and line.item_code = %s and pr.docstatus = 0 and pr.is_return = 0
			order by pr.creation asc limit 1""",
			(name, item),
		)
		if receipt:
			return {
				"stage": "receipt_draft",
				"material_request": material_request,
				"order": name,
				"receipt": receipt[0][0],
				"expected": expected,
			}
	if coming:
		name, _state, expected, left = coming[0]
		return {
			"stage": "to_receive",
			"material_request": material_request,
			"order": name,
			"expected": expected,
			"pieces": flt(left),
		}
	drafts = [row for row in orders if row[1] == 0]
	if drafts:
		return {"stage": "order_draft", "material_request": material_request, "order": drafts[0][0]}
	return None


# Who a person is, for the way
# ----------------------------


def _has(roles):
	return frappe.session.user == "Administrator" or bool(roles & set(frappe.get_roles()))


def _may(doctype, what):
	return bool(frappe.has_permission(doctype, what))


# Whose turn a task of buying or receiving is: the role that does this work, and ERPNext's own
# permission for it. The first page, a request's page and the banner on a form all ask here, so that
# a buyer who may receive in ERPNext is still told that receiving is the storekeeper's.
TURNS = {
	"pass_on": (BUYING, MATERIAL_REQUEST, "submit"),
	"begin_asking": (BUYING, ASKING, "create"),
	"ask": (BUYING, ASKING, "submit"),
	"write_price": (BUYING, ANSWER, "create"),
	"keep_price": (BUYING, ANSWER, "submit"),
	"order": (BUYING, ORDER, "create"),
	"place": (BUYING, ORDER, "submit"),
	"move": (STOCK, "Stock Entry", "create"),
	"receive": (STOCK, RECEIPT, "create"),
	"put_in": (STOCK, RECEIPT, "submit"),
	"send_back": (BUYING, RECEIPT, "create"),
	"bill": (ACCOUNTS, BILL, "create"),
	"book_bill": (ACCOUNTS, BILL, "submit"),
	"pay": (ACCOUNTS, PAYMENT, "create"),
	"book_payment": (ACCOUNTS, PAYMENT, "submit"),
}


def _my_turn(turn):
	roles, doctype, what = TURNS[turn]
	return bool(_has(roles) and _may(doctype, what))


def _not_refused(turn, doctype, name):
	"""Whether receiving is this person's turn on this Purchase Order or draft Purchase Receipt, and
	the words for a login whose turn it would be but which ERPNext would refuse, because it may not
	read the supplier's address (``guided/addresses.py``). Such a login gets those words and no
	button: a press would end in ERPNext's refusal."""
	if not _my_turn(turn):
		return False, None
	if addresses.of_buying(doctype, name):
		return False, addresses.purchase_receipt_words()
	return True, None


def _may_write():
	return _may(REQUEST, "write")


def _wrote(doc):
	return doc.owner == frappe.session.user


def _may_add_products():
	"""Whether this person may add a product in the PIM (its own page checks again)."""
	return bool(
		frappe.db.exists("DocType", CHECK_IN) and _may(PRODUCT, "create") and _may(CHECK_IN, "create")
	)


def _person(user):
	"""A member of staff by name. The store app's own work is not a person's."""
	if not user or user == "Administrator":
		return _("The store app")
	return frappe.db.get_value("User", user, "full_name") or user


def _who_wrote(doc):
	if _is_a_shop(doc):
		return None
	return _("{0} wrote this request down.").format(_person(doc.owner))


def _is_a_shop(doc):
	return bool(doc.get("external_instance"))


def _has_a_note(doc):
	"""Said only when the note under the bell was really written."""
	if not frappe.db.exists(
		"Notification Log", {"document_type": REQUEST, "document_name": doc.name, "for_user": doc.owner}
	):
		return None
	return _("They have a note under the bell.")


def _know(doc):
	"""How this person will know that the goods are here."""
	if customer_requests.shop_tells(doc):
		return _("When the goods are at {0}, the online shop tells its own customers.").format(doc.warehouse)
	if _wrote(doc):
		return _(
			"You get a note under the bell when the goods are at {0}. The request then shows under Customers to tell."
		).format(doc.warehouse)
	if _has(SELLING):
		return _(
			"When the goods are at {0}, the request shows under Customers to tell on your first page."
		).format(doc.warehouse)
	return _(
		"When the goods are at {0}, the request stands as Arrived and sales staff tell the customer."
	).format(doc.warehouse)


def _told_words(doc):
	if not doc.get("told_on"):
		return _("Nothing more needs doing.")
	return _("{0} said so on {1}. Nothing more needs doing.").format(
		_person(doc.get("told_by")), _day(doc.told_on)
	)


# The first page and the lists behind it
# --------------------------------------


def home(queues=None):
	"""This person's part of the way, for the first page: ``{takes, mine, groups, waiting}``.
	``queues``: what ``_queues()`` found, where the caller has asked already.

	``groups`` are the lists with something in them that is this person's turn, each with its first
	rows; ``mine`` is how many rows that makes; ``waiting`` counts the requests that wait for someone
	else. None for somebody who may not read requests."""
	if not _may(REQUEST, "read"):
		return None
	queues = _queues() if queues is None else queues
	groups = []
	for key, title in QUEUES.items():
		rows = queues.get(key) or []
		if key == WAITING or not rows:
			continue
		groups.append({"key": key, "title": _(title), "count": len(rows), "rows": rows[:ROWS_ON_HOME]})
	return {
		"takes": _may(REQUEST, "create"),
		"mine": sum(group["count"] for group in groups),
		"groups": groups,
		"waiting": {"key": WAITING, "title": _(QUEUES[WAITING]), "count": len(queues.get(WAITING) or [])},
	}


@frappe.whitelist()
def queue(group=None):
	"""One list of the first page in full: ``{key, title, rows, more}``. With no group, every request
	that is not finished, whoever has it."""
	frappe.has_permission(REQUEST, "read", throw=True)
	queues = _queues()
	if group in QUEUES:
		rows = queues.get(group) or []
		title = _(QUEUES[group])
	else:
		group = ""
		rows = [row for key in QUEUES for row in queues.get(key) or []]
		title = _("Requests that are not finished")
	return {
		"key": group,
		"title": title,
		"rows": rows[:ROWS_ON_LIST],
		"more": len(rows) > ROWS_ON_LIST,
		"takes": _may(REQUEST, "create"),
	}


def _queues():
	"""``{list: rows}`` of every request this person may see that is not finished, oldest first. All of
	them are read: whose turn it is shows only then, and a number of the oldest ones hid the new ones once
	that many waited for goods. Requests that wait for the same goods cost nothing more (``memo``).

	A task about one request is one row. A task about a Material Request, Purchase Order or Purchase
	Receipt is one row for that record, however many requests stand behind it."""
	found = frappe.get_list(
		REQUEST,
		filters={"status": ("not in", FINISHED)},
		fields=list(FIELDS),
		order_by="creation asc, name asc",
		limit_page_length=0,
	)
	memo, queues, records = {}, {}, {}
	for doc in found:
		task = next_task(doc, memo)
		if not task["mine"] or not task["queue"]:
			queues.setdefault(WAITING, []).append(_waiting_row(doc, task, memo))
			continue
		if not task["record"]:
			queues.setdefault(task["queue"], []).append(_request_row(doc, task, memo))
			continue
		key = (task["key"], task["record"]["name"])
		if key not in records:
			records[key] = {"task": task, "behind": [], "pieces": {}}
			queues.setdefault(task["queue"], []).append(records[key])
		records[key]["behind"].append(doc)
		if task.get("pieces"):
			records[key]["pieces"][doc.item] = task["pieces"]
	# A storekeeper plans the day by what comes first: a count that was begun, then by the supplier's day.
	queues.get("receive", []).sort(key=_expected)
	for key, rows in queues.items():
		queues[key] = [_record_row(row, memo) if "behind" in row else row for row in rows]
	return queues


def _expected(row):
	day = (row.get("task") or {}).get("expected")
	return (bool(day), getdate(day))


def _request_row(doc, task, memo):
	return {
		"title": task["title"],
		"line": " · ".join(filter(None, (_goods(doc, memo), doc.warehouse, _asked_on(doc)))),
		**_needed(doc.needed_by),
		"go": "request/" + doc.name,
	}


def _waiting_row(doc, task, memo):
	return {
		"title": " · ".join(filter(None, (_goods(doc, memo), _for_whom(doc)))),
		"line": " ".join(filter(None, (task["title"] + ".", task["who"]))),
		**_needed(doc.needed_by),
		"go": "request/" + doc.name,
	}


def _bought_for(doc):
	"""The pieces that the buying of this request is about. A request of its own Material Request may have
	added only a part to it: the rest was already asked for or on order (rule 2), and is not bought twice."""
	added = flt(doc.get("added_qty"))
	if doc.get("material_request") and added > TINY:
		return min(added, flt(doc.stock_qty))
	return flt(doc.stock_qty)


def _supplier_of(order):
	return frappe.get_cached_value(ORDER, order, "supplier_name") or order


def _record_row(row, memo):
	"""One row for a record of ERPNext: what to do with it, the goods and how many customers wait. Where
	less is at stake than the customers asked for (a part came already), the row names that."""
	task, behind = row["task"], row["behind"]
	pieces = {}
	for doc in behind:
		pieces[doc.item] = pieces.get(doc.item, 0) + _bought_for(doc)
	for item, at_stake in row["pieces"].items():
		pieces[item] = min(pieces[item], at_stake)
	goods = [_times(pieces[item], _item_name(item, memo)) for item in list(pieces)[:MOST_NAMED]]
	if len(pieces) > MOST_NAMED:
		goods.append(_("and more"))
	customers = sum(max(cint(doc.customers), 1) for doc in behind)
	days = [doc.needed_by for doc in behind if doc.needed_by]
	when = _needed(min(days) if days else None)
	if day := task.get("expected"):
		# The supplier's day stands beside the customer's, and what has passed is said by its name.
		late = _is_past(day)
		words = _("Expected by {0}: that day has passed.") if late else _("Expected by {0}")
		both = [words.format(_date(day)), when["late" if late else "needed"]]
		when["late" if late else "needed"] = (" " if late else " · ").join(filter(None, both))
	return {
		"title": task["title"],
		"line": " · ".join(
			filter(
				None,
				(
					_("Purchase Order {0}").format(task["record"]["name"])
					if task["key"] == "to_receive"
					else None,
					", ".join(goods),
					in_words(customers, _("for 1 customer"), _("for {0} customers")),
				),
			)
		),
		**when,
		"action": task["action"],
		"about": task["record"]["name"],
		# The one request behind it has its own page; with several, the form names each of them.
		"go": "request/" + behind[0].name if len(behind) == 1 else None,
	}


# One request on one page
# -----------------------


@frappe.whitelist()
def request(name):
	"""One request: which it is, its named steps, what happened and by whom, and what is next."""
	doc = frappe.get_doc(REQUEST, name)
	doc.check_permission("read")
	memo = {}
	task = next_task(doc, memo)
	bring.offer(doc, task)
	papers = _papers(doc, memo)
	return {
		"name": doc.name,
		"goods": _goods(doc, memo),
		"for_whom": _for_whom(doc),
		"company": doc.company,
		"place": doc.warehouse,
		"status": _(doc.status),
		"finished": doc.status in FINISHED,
		"next": task,
		"steps": _steps(doc, task, papers, memo),
		"happened": _happened(doc),
		"product": _product_of(doc) if doc.status in (*READY, TOLD) else None,
		"onward": _onward() if doc.status == TOLD else None,
		"may_close": doc.status not in FINISHED and bool(doc.has_permission("write")),
		"queue": _queue_of(task),
	}


def _onward():
	"""After a request is finished: the next customer this person has to tell, if there is one, so
	that nobody goes back to a list to find it."""
	rows = _queues().get("tell") or []
	return {"title": rows[0]["title"], "go": rows[0]["go"]} if rows else None


def _queue_of(task):
	"""The list this person goes back to from the request: their own, or the ones that wait for others."""
	key = task["queue"] if task["mine"] and task["queue"] else WAITING
	if task["state"] == "done":
		return {"key": "", "title": _("Requests that are not finished")}
	return {"key": key, "title": _(QUEUES[key])}


def _steps(doc, task, papers, memo):
	"""The named steps, each with its state in words and what happened at it."""
	keys = [key for key, _label in STEPS]
	at = keys.index(task["step"])
	closed = doc.status == CLOSED
	in_stock = _was_in_stock(doc)
	rows = []
	for number, (key, label) in enumerate(STEPS, start=1):
		index = keys.index(key)
		note = None
		if doc.status == TOLD or index < at or (closed and index == 0):
			state = "done"
		elif index == at and not closed:
			state = task["state"]
		else:
			state = "todo"
		if closed and index > 0:
			note = _("Closed without goods")
		elif in_stock and key == "ordered":
			note = _("Not needed")
		elif in_stock and key == "came":
			note = _("Was in stock")
		elif key == "ordered" and state == "done" and bring.is_move(doc.material_request):
			note = _("Not bought: brought from another store")
		elif index == at and state == WAITING:
			note = _("Waiting to be checked") if task["key"] == "to_shelf" else _waits_for(key)
		elif index == at and state == "blocked":
			note = _blocked_by(task["key"])
		rows.append(
			{
				"key": key,
				"label": _(label),
				"number": number,
				"state": state,
				"note": note,
				"shown": index == at,
				"said": _said(doc, key, memo),
				"facts": _facts(doc) if key == "asked" else [],
				"records": [paper for paper in papers if paper["step"] == key],
			}
		)
	return rows


def _blocked_by(key):
	"""Why a step cannot go on without this person, for the row of steps."""
	return {
		"product": _("Blocked: the product is not added yet"),
		"product_item": _("Blocked: the product has no stock item yet"),
		"choose_version": _("Blocked: no version is chosen yet"),
		"gone": _("Blocked: the goods went to somebody else"),
	}.get(key)


def _was_in_stock(doc):
	"""Whether the goods were there when the customer asked: no buying was needed for this request."""
	if doc.status in (IN_STOCK, IN_STOCK_SHOP):
		return True
	return doc.status == TOLD and not (doc.material_request or doc.covered_by)


def _waits_for(step):
	return {
		"checked": _("Waiting for its Item"),
		"ordered": _("Waiting for buying"),
		"came": _("Waiting for the goods"),
		"told": _("Waiting for the customer to be told"),
	}.get(step)


def _said(doc, step, memo):
	"""What happened at one step, from the request's own boxes, in sentences."""
	if step == "asked":
		who = (
			_("An online shop sent it on {0}.").format(_day(doc.creation))
			if _is_a_shop(doc)
			else _("{0} wrote it down on {1}.").format(_person(doc.owner), _day(doc.creation))
		)
		return [who]
	if step == "checked":
		if doc.status == NEW:
			return [_("Not checked against stock yet.")]
		if doc.status == WAITS_FOR_PRODUCT:
			return [_("Not checked yet: this request has no Item of ERPNext.")]
		if _was_in_stock(doc):
			return [
				_("{0} held enough that nobody else waited for. No buying was needed.").format(doc.warehouse)
			]
		if not doc.item or (doc.status == CLOSED and not (doc.material_request or doc.covered_by)):
			return []
		said = [_("{0} did not hold enough that nobody else waited for.").format(doc.warehouse)]
		if doc.material_request and flt(doc.added_qty) > TINY:
			words = (
				_("{0} are brought from another shop or store of the company, with Material Request {1}.")
				if bring.is_move(doc.material_request)
				else _("{0} went on Material Request {1}.")
			)
			said.append(words.format(_times(doc.added_qty, _item_name(doc.item, memo)), doc.material_request))
		if doc.covered_by:
			said.append(_("Covered by what was already asked for or on order: {0}.").format(doc.covered_by))
		if doc.status == ON_REQUEST and not bring.is_move(doc.material_request):
			said += _elsewhere(doc)
		return said
	if step == "came" and doc.status in READY:
		return [_("The goods are at {0}.").format(doc.warehouse)]
	if step == "told" and doc.status == TOLD:
		return [_told_words(doc)]
	return []


def _elsewhere(doc):
	"""Free pieces in the company's other shops and stores, for a request that still waits. Where one of
	them holds all that is wanted, the page offers to have them brought (guided/bring.py); a part of it is
	only said, and moving that is a storekeeper's own decision."""
	try:
		places = customer_requests.where_is_it(doc.item, doc.company)
	except frappe.PermissionError:
		return []
	held = [
		place
		for place in places
		if place["warehouse"] != doc.warehouse
		and flt(place["pieces"]) > TINY
		# Goods that wait to be checked or are on the road are free to sell nowhere.
		and not place["wait"]
	]
	if not held:
		return []
	where = ", ".join(_("{0} at {1}").format(_number(place["pieces"]), place["title"]) for place in held)
	if any(flt(place["pieces"]) + TINY >= flt(doc.stock_qty) for place in held):
		return [_("Free to sell elsewhere in {0}: {1}.").format(doc.company, where)]
	return [
		_(
			"Free to sell elsewhere in {0}: {1}. None of them holds all {2} of this request. A storekeeper can move them to {3} all the same: this request is marked once all of its goods are there."
		).format(doc.company, where, _number(doc.stock_qty), doc.warehouse)
	]


def _facts(doc):
	"""Who asked and how, for the step Asked for: ``[{label, value, kind}]``, empty boxes left out."""
	rows = (
		(_("Customer"), doc.customer_name, None),
		(_("Phone"), doc.phone, "phone"),
		(_("Email"), doc.email, "email"),
		(
			_("Customers behind this line"),
			cint(doc.customers) or None,
			None,
		),
		(_("Asked"), _(doc.asked_through) if doc.asked_through else None, None),
		(_("Buying"), doc.buying_kinds or (_(doc.buying_as) if doc.buying_as else None), None),
		(_("Needed by"), _date(doc.needed_by), None),
		(_("Town"), doc.town, None),
		(_("In their words"), doc.asked_for, None),
		(_("Note"), doc.note, None),
	)
	return [{"label": label, "value": str(value), "kind": kind} for label, value, kind in rows if value]


def _papers(doc, memo):
	"""The ERPNext records of this request's buying, each with where it stands in words and whether
	this person may open it: ``[{step, doctype, name, words, open}]``."""
	if not doc.item or doc.status in (NEW, WAITS_FOR_PRODUCT, IN_STOCK, IN_STOCK_SHOP):
		return []
	papers = []
	request = doc.material_request
	if request and frappe.db.exists(MATERIAL_REQUEST, request):
		papers.append(_paper("ordered", MATERIAL_REQUEST, request))
	if bring.is_move(request):
		return papers + [_paper("came", MOVE, name) for name in bring.booked_with(request)]
	if request:
		papers += [_paper("ordered", ASKING, name) for name in _asked_with(request)]
		orders = frappe.db.sql(
			"""select distinct po.name from `tabPurchase Order Item` line
			join `tabPurchase Order` po on po.name = line.parent
			where line.material_request = %s and line.item_code = %s and po.docstatus < 2
			order by po.creation asc limit 5""",
			(request, doc.item),
			pluck=True,
		)
	else:
		orders = []
	if doc.status == ON_REQUEST:
		found = _buying(doc, memo)
		if found.get("material_request") and found["material_request"] != request:
			papers.append(_paper("ordered", MATERIAL_REQUEST, found["material_request"]))
		if found.get("order") and found["order"] not in orders:
			orders.append(found["order"])
	for order in orders:
		papers.append(_paper("ordered", ORDER, order))
	if orders:
		receipts = frappe.db.sql(
			"""select distinct pr.name from `tabPurchase Receipt Item` line
			join `tabPurchase Receipt` pr on pr.name = line.parent
			where line.purchase_order in %s and line.item_code = %s and pr.docstatus < 2
			order by pr.creation asc limit 5""",
			(tuple(orders), doc.item),
			pluck=True,
		)
		for receipt in receipts:
			papers.append(_paper("came", RECEIPT, receipt))
	return papers


def _asked_with(request):
	"""The Requests for Quotation that asked suppliers for the goods of this Material Request."""
	return frappe.db.sql(
		"""select distinct rfq.name from `tabRequest for Quotation Item` line
		join `tabRequest for Quotation` rfq on rfq.name = line.parent
		where line.material_request = %s and rfq.docstatus < 2 order by rfq.creation asc limit 5""",
		(request,),
		pluck=True,
	)


def _paper(step, doctype, name):
	fields = ["docstatus", "owner", "creation", *([] if doctype == MOVE else ["status"])]
	state = frappe.db.get_value(doctype, name, fields, as_dict=True) or frappe._dict()
	# A Stock Entry has no status of its own.
	words = _("a draft") if not state.docstatus else _(state.status or "submitted")
	may = _may(doctype, "read")
	# Who made it is said only to a person who may open the record itself. A Material Request that no
	# customer's request is on was not made by the store app: ERPNext's own reorder makes them too.
	maker = _person(state.owner) if state.owner else None
	if (
		doctype == MATERIAL_REQUEST
		and state.owner == "Administrator"
		and not frappe.db.exists(REQUEST, {"material_request": name})
	):
		maker = _("the system")
	return {
		"step": step,
		"doctype": doctype,
		"name": name,
		"words": _("{0} {1}: {2}").format(_(doctype), name, words),
		"made": _("made on {0} by {1}").format(_day(state.creation), maker) if may and maker else None,
		"open": may,
	}


def _happened(doc):
	"""The notes on the request, oldest first: ``[{when, who, text}]``."""
	notes = frappe.get_all(
		"Comment",
		filters={"reference_doctype": REQUEST, "reference_name": doc.name, "comment_type": "Comment"},
		fields=["content", "owner", "creation"],
		order_by="creation asc",
		limit=50,
	)
	return [
		{
			"when": _day(note.creation),
			"who": _person(note.owner),
			"text": html.unescape(strip_html(note.content or "")).strip(),
		}
		for note in notes
	]


# The banner on ERPNext's buying forms
# ------------------------------------


@frappe.whitelist()
@one_page()
def banner(doctype, name=None, company=None, items=None, kind=None, party=None, against=None):
	"""What a Material Request, Purchase Order or Purchase Receipt is for on the way of the customers'
	requests behind it, the one thing to do on it, and the way back. The same for a Stock Entry that
	moves goods from where they wait to be checked to the shelf, or brings them from another shop or store
	(``kind``: its purpose).

	A new record that is not saved yet is described from its company and the Items on it (``items``:
	a JSON list of ``{item_code, warehouse, material_request, purchase_order}``, for a Purchase
	Receipt also ``qty, uom, stock_uom, conversion_factor``, for a payment its references), from its
	supplier (``party``) and, for a debit note, from the bill it is ``against``.

	A Request for Quotation and a Supplier Quotation are led from guided/prices.py, a supplier's bill and
	its payment from guided/bills.py. The first two, a Purchase Order and a saved Material Request for
	buying are led in the same words when no customer's request stands behind them: they are a buyer's own
	work (guided/buying.py). So is a submitted Material Request that asks for goods to be moved, for a
	storekeeper (guided/bring.py). One of another kind that nobody asked for stays as ERPNext has it. A
	Purchase Receipt always says how to count and where the goods go next."""
	if doctype not in FORMS:
		return None
	form = _form(doctype, name, company, items, kind, party, against)
	brings = bool(form and doctype == MOVE and bring.concerns(form))
	if not form or (doctype == MOVE and not brings and not _leaves_the_checking_area(form)):
		return None
	# A bill and its payment are between accounts and the supplier: no customer waits for them.
	behind = [] if doctype in (BILL, PAYMENT) else _behind(form)
	form.orders = [] if doctype in (BILL, PAYMENT) else _orders_behind(form)
	asks_for_a_move = form.kind == bring.TRANSFER and form.docstatus == 1
	if (
		doctype == MATERIAL_REQUEST
		and not behind
		and (form.new or not (form.kind == "Purchase" or asks_for_a_move))
	):
		return None
	memo = {}
	from cetech_commerce_bridge.guided import bills, prices

	leads = {
		MATERIAL_REQUEST: _on_request,
		ASKING: prices.on_request,
		ANSWER: prices.on_answer,
		ORDER: _on_order,
		RECEIPT: lambda receipt, theirs: _with_its_bill(receipt, _on_receipt(receipt, theirs)),
		MOVE: bring.on_move if brings else _on_move,
		BILL: lambda bill, _behind: bills.on_bill(bill),
		PAYMENT: lambda payment, _behind: bills.on_payment(payment),
	}
	task = leads[doctype](form, behind)
	if not task:
		return None
	station, queue = task.pop("station"), task.pop("queue")
	if doctype in (RECEIPT, MOVE) and form.docstatus == 1 and not form.is_return:
		_go_on_to_pack(form, task)
	if task["who"] and (behind or form.orders):
		# Somebody else has it: how this person learns the outcome without watching the form.
		task["then"] = (
			_("Nothing for you to do here. Each request named above says where it stands when you open it.")
			if behind
			else _(
				"Nothing for you to do here. Each order named above says where it stands when you open it."
			)
		)
	named = for_orders.entries(form.orders, MOST_NAMED)
	return {
		"station": station,
		"heading": None if behind or not form.orders else _("For orders that wait."),
		"about": " ".join(
			filter(
				None,
				(
					_about(form, behind, memo),
					for_orders.about(form.orders, lambda item: _item_name(item, memo)),
				),
			)
		)
		or None,
		"requests": [
			{
				"name": doc.name,
				"title": " · ".join(filter(None, (_goods(doc, memo), _for_whom(doc)))),
				"status": _(doc.status),
				"go": "request/" + doc.name,
			}
			for doc in behind[:MOST_NAMED]
		]
		+ named,
		"more": max(len(behind) - MOST_NAMED, 0) + len(form.orders) - len(named),
		"task": task,
		"back": _back(form, task["action"]),
		"return": _return(behind, queue, named),
	}


def _go_on_to_pack(form, task):
	"""The goods came that an order waits for: whoever packs goes on to it from here."""
	presses, said = for_orders.to_pack(form.orders)
	if not presses:
		return
	task["why"] = " ".join(filter(None, (said, task["why"])))
	if not task["action"]:
		task["action"] = presses.pop(0)
		if task["who"]:
			# Somebody else goes on with the goods, and this person with the order.
			task["why"] = " ".join((task["why"], task["who"]))
			task["who"] = None
	task["also"] = [*presses, *task["also"]]


def _orders_behind(form):
	"""The Sales Orders whose missing goods are on this record (guided/for_orders.py)."""
	return for_orders.behind(_chain(form), {row.item_code for row in form.rows if row.item_code})


def _form(doctype, name, company, items, kind=None, party=None, against=None):
	"""What the banner needs of the record: saved ones are read here, a new one is as the page sent it."""
	if name and frappe.db.exists(doctype, name):
		doc = frappe.get_doc(doctype, name)
		doc.check_permission("read")
		return frappe._dict(
			doctype=doctype,
			name=doc.name,
			new=False,
			docstatus=doc.docstatus,
			status=doc.get("status"),
			kind=doc.get({MOVE: "purpose", PAYMENT: "payment_type"}.get(doctype, "material_request_type")),
			company=doc.company,
			is_return=cint(doc.get("is_return")),
			supplier=doc.get("party") if doctype == PAYMENT else doc.get("supplier"),
			party_type=doc.get("party_type"),
			internal=cint(doc.get("is_internal_supplier")),
			against=doc.get("return_against"),
			bills=_bills_paid(doc.get("references")),
			rows=[
				frappe._dict(
					item_code=row.item_code,
					warehouse=row.get("s_warehouse") if doctype == MOVE else row.get("warehouse"),
					to=row.get("t_warehouse"),
					receipt=row.get("reference_purchase_receipt") or row.get("purchase_receipt"),
					material_request=row.get("material_request"),
					purchase_order=row.get("purchase_order"),
					request_for_quotation=row.get("request_for_quotation"),
					supplier_quotation=row.get("supplier_quotation"),
					rate=flt(row.get("base_rate")),
					qty=flt(row.get("stock_qty") or row.get("transfer_qty") or row.get("qty")),
					ordered=flt(row.get("ordered_qty")),
					received=flt(row.get("received_qty")),
					asked=flt(row.get("qty")),
					uom=row.get("uom"),
					stock_uom=row.get("stock_uom"),
					factor=flt(row.get("conversion_factor")),
				)
				for row in doc.get("items") or []
			],
			total=flt(doc.get("base_grand_total")),
			taxed=bool(doc.get("taxes")),
		)
	if not _may(doctype, "create"):
		return None
	try:
		rows = json.loads(items) if isinstance(items, str) else items
	except ValueError:
		rows = None
	if not isinstance(rows, list):
		rows = []
	return frappe._dict(
		doctype=doctype,
		name=None,
		new=True,
		docstatus=0,
		status=None,
		kind=kind,
		company=company,
		is_return=cint(doctype in (RECEIPT, BILL) and kind == RETURN),
		supplier=party,
		party_type="Supplier" if doctype == PAYMENT else None,
		internal=cint(party and frappe.db.get_value("Supplier", party, "is_internal_supplier")),
		against=against,
		bills=_bills_paid(rows),
		rows=[
			frappe._dict(
				item_code=str(row.get("item_code") or ""),
				warehouse=row.get("s_warehouse") if doctype == MOVE else row.get("warehouse"),
				to=row.get("t_warehouse"),
				receipt=row.get("reference_purchase_receipt") or row.get("purchase_receipt"),
				material_request=row.get("material_request"),
				purchase_order=row.get("purchase_order"),
				request_for_quotation=row.get("request_for_quotation"),
				supplier_quotation=row.get("supplier_quotation"),
				day=row.get("schedule_date"),
				qty=0,
				ordered=0,
				received=0,
				asked=0,
				# How many the form holds now in the row's unit: only read to say how units are counted.
				count=flt(row.get("qty")),
				uom=row.get("uom"),
				stock_uom=row.get("stock_uom"),
				factor=flt(row.get("conversion_factor")),
			)
			for row in rows[:200]
			if isinstance(row, dict) and row.get("item_code")
		],
		total=0,
	)


def _bills_paid(references):
	"""The Purchase Invoices a payment names."""
	return [
		row.get("reference_name")
		for row in references or []
		if hasattr(row, "get") and row.get("reference_doctype") == BILL and row.get("reference_name")
	]


def _behind(form):
	"""The requests this person may see that this record is about, oldest first.

	A request that is on a Material Request of its own stands behind that Material Request, the
	Purchase Orders made from it and their Purchase Receipts: its own page follows the same records
	(``_own_buying``). A request that another Material Request covered, a reorder for example, stands
	behind that one in the same way; a move made for one customer (rule 14) has that one alone behind it.
	A request that is covered by something else has nothing of its own, and stands behind every record of
	its company with its Item on it, as the rules count what is coming. A submitted Purchase Receipt also
	names the requests whose goods it brought into their shop or store."""
	items = sorted({row.item_code for row in form.rows if row.item_code})
	if not items or not form.company or not _may(REQUEST, "read"):
		return []
	filters = {"company": form.company, "item": ("in", items), "status": ON_REQUEST}
	if form.docstatus == 1 and form.doctype in (RECEIPT, MOVE) and not form.is_return:
		places = {row.to if form.doctype == MOVE else row.warehouse for row in form.rows}
		# Goods that wait to be checked reached nobody's shop yet: their requests still wait.
		if form.doctype == MOVE or not places & set(checking.areas(form.company)):
			filters["status"] = ("in", (ON_REQUEST, *READY))
			filters["warehouse"] = ("in", sorted(filter(None, places)) or [""])
	found = frappe.get_list(
		REQUEST,
		filters=filters,
		fields=list(FIELDS),
		order_by="creation asc, name asc",
		# All of these goods: which of them stand behind this record shows only below.
		limit_page_length=0,
	)
	chain = _chain(form)
	if form.doctype == MATERIAL_REQUEST and form.docstatus == 0 and not form.new:
		# A draft is the store app's own collecting list: only the requests that are on it.
		return [doc for doc in found if doc.material_request == form.name]
	if chain and all(bring.for_one_customer(name) for name in chain):
		# Brought for one customer alone: nobody else waits for these pieces.
		return [doc for doc in found if doc.material_request in chain]
	return [doc for doc in found if _stands_behind(doc, chain)]


def _stands_behind(doc, chain):
	"""Whether a request's goods come with these Material Requests: its own, or the one that covered it
	while that one still brings goods. Covered by anything else, it waits for whatever brings its Item."""
	covering = _covering(doc)
	if doc.material_request in chain or covering in chain:
		return True
	return not doc.material_request and not (covering and _own_buying(doc.item, covering))


def _chain(form):
	"""The Material Requests this record comes from: itself, or the ones its rows name. A Purchase
	Receipt's rows name their Purchase Order, whose rows name the Material Request."""
	if form.doctype == MATERIAL_REQUEST:
		return {form.name} if form.name else set()
	chain = {row.material_request for row in form.rows if row.get("material_request")}
	orders = {row.purchase_order for row in form.rows if row.get("purchase_order")}
	if form.doctype == MOVE:
		orders.update(_orders_of_receipts({row.receipt for row in form.rows if row.receipt}))
	orders = sorted(orders)
	if form.doctype in (RECEIPT, MOVE) and orders:
		chain.update(
			frappe.get_all(
				"Purchase Order Item",
				filters={"parent": ("in", orders), "material_request": ("is", "set")},
				pluck="material_request",
				limit=500,
			)
		)
	return chain


def _orders_of_receipts(receipts):
	if not receipts:
		return []
	return frappe.get_all(
		"Purchase Receipt Item",
		filters={"parent": ("in", sorted(receipts)), "purchase_order": ("is", "set")},
		pluck="purchase_order",
		distinct=True,
	)


def _about(form, behind, memo):
	"""Which customers and goods this record is for, in one sentence."""
	if not behind:
		return None
	customers = sum(max(cint(doc.customers), 1) for doc in behind)
	pieces = {}
	for doc in behind:
		pieces[doc.item] = pieces.get(doc.item, 0) + flt(doc.stock_qty)
	goods = [_times(pieces[item], _item_name(item, memo)) for item in list(pieces)[:MOST_NAMED]]
	if len(pieces) > MOST_NAMED:
		goods.append(_("and more"))
	goods = ", ".join(goods)
	said = (
		_("1 customer waits for {0}.").format(goods)
		if customers == 1
		else _("{0} customers wait for {1}.").format(customers, goods)
	)
	return " ".join(filter(None, (said, _the_rest_is_covered(form, behind, memo))))


def _the_rest_is_covered(form, behind, memo):
	"""For whoever buys: only a part of what the customers wait for was added to the Material Request,
	because the rest was already asked for or on order. Said while the goods are still being bought."""
	if form.doctype not in (MATERIAL_REQUEST, ASKING, ANSWER, ORDER):
		return None
	chain = _chain(form)
	waits, asked = {}, {}
	for doc in behind:
		waits[doc.item] = waits.get(doc.item, 0) + flt(doc.stock_qty)
		if doc.material_request in chain:
			asked[doc.item] = asked.get(doc.item, 0) + _bought_for(doc)
	pieces = {item: count for item, count in asked.items() if waits[item] - count > TINY}
	if not pieces:
		return None
	return _("Only {0} had to be asked for here: the rest was already asked for or on order.").format(
		_named_goods(pieces, memo)
	)


def _on_request(form, behind):
	"""A Material Request: pass it to buying, then order its goods."""
	if form.docstatus == 2:
		return None
	gone = [order for order in form.orders if order.gone]
	if form.docstatus == 0 and gone:
		return _take_them_off(form, gone)
	if form.docstatus == 1 and form.kind == bring.TRANSFER:
		return bring.on_request(form, behind)
	if form.docstatus == 0:
		mine = _my_turn("pass_on")
		task = _form_task(
			"request",
			"pass_on",
			_("Check each line, then pass it to buying"),
			_(
				"The store app put these goods here for customers who asked. Check how many, the shop or store and the day they are needed by. Nothing is ordered yet: a buyer makes the Purchase Order after this."
			)
			if behind
			else _(
				"Check how many, the shop or store and the day the goods are needed by. Nothing is ordered yet: a buyer makes the Purchase Order after this."
			),
			mine,
			_("A buyer checks the draft Material Request and submits it."),
			{"kind": "submit", "label": _("Pass it to buying"), "does": _("Submits this Material Request.")},
		)
		if mine:
			task["help"] = bring.free_elsewhere(behind)
		return task
	if not behind and ((form.status == "Stopped" and not form.orders) or form.kind != "Purchase"):
		return None
	if form.status == "Stopped" and not behind:
		return _stopped_for_orders(form)
	if form.status == "Stopped":
		return _form_task(
			"request",
			"order",
			_("This Material Request is stopped"),
			_(
				"Nothing more is bought on it. A customer who still waits for its goods is not covered by it any more: open their request to see what it needs."
			),
			False,
			None,
			None,
		)
	if any(row.qty - row.ordered > TINY for row in form.rows):
		if not behind and for_orders.nobody_waits(form.name):
			return _nobody_waits(form)
		if asking := _prices_asked(form.name, {}):
			return _form_task(
				"request",
				"order",
				_("Suppliers are asked for their prices first"),
				_("Next there: {0}.").format(asking["title"]),
				asking["mine"],
				asking["who"],
				asking["open"],
				also=[
					{"kind": "make", "method": MAKE_ORDER, "label": _("Order without comparing prices")},
				]
				if _my_turn("order") and asking["open"]["doctype"] == ASKING
				else [],
				light=[
					_open(
						asking["open"]["doctype"],
						asking["open"]["name"],
						_("Open {0}").format(asking["open"]["name"]),
						None,
					)
				],
			)
		task = _form_task(
			"request",
			"order",
			_("Order these goods"),
			_("This Material Request is with buying and no Purchase Order holds all of it yet."),
			_my_turn("order"),
			_("A buyer orders the goods."),
			{
				"kind": "make",
				"method": MAKE_ORDER,
				"label": _("Make the Purchase Order"),
				"does": _(
					"Opens a new Purchase Order with these goods filled in. Nothing is saved until you press Save."
				),
			},
			also=[*_ask_for_prices(form.name), *_bought_at_the_market(form.name)],
		)
		if task["mine"]:
			task["help"] = bring.free_elsewhere(behind)
		return task
	return _form_task(
		"request",
		"receive",
		_("All of it is ordered"),
		_(
			"Every line is on a Purchase Order. The goods are received from the Purchase Order when they come."
		),
		False,
		None,
		None,
	)


def _nobody_waits(form):
	"""Goods that were asked for only for orders which were taken back since."""
	return _form_task(
		"request",
		"order",
		_("Nobody waits for these goods any more"),
		_(
			"Every order they were asked for was taken back. Can the shop sell them all the same? Then order them."
		),
		_my_turn("order"),
		_("A buyer stops this Material Request, or orders the goods for the shop."),
		_set_status(form.name, "Stopped", _("Stop it: nothing is bought"), _("ERPNext keeps it as stopped.")),
		also=[{"kind": "make", "method": MAKE_ORDER, "label": _("Order them all the same")}],
	)


def _stopped_for_orders(form):
	waiting = [order for order in form.orders if not order.gone]
	return _form_task(
		"request",
		"order",
		_("This Material Request is stopped"),
		_(
			"Nothing more is bought on it, and {0} still waits for its goods. Open it again to order them."
		).format(", ".join(for_orders.called(order) for order in waiting[:MOST_NAMED]))
		if waiting
		else _("Nothing more is bought on it."),
		bool(waiting) and _my_turn("order"),
		_("A buyer opens it again.") if waiting else None,
		# ERPNext's own word for it on the form's Re-open.
		_set_status(form.name, "Submitted", _("Open it again"), _("Its goods are to be ordered again.")),
	)


def _set_status(name, status, label, does):
	"""ERPNext's own Stop and Re-open of a Material Request."""
	return {
		"kind": "call",
		"label": label,
		"does": does,
		"method": "erpnext.stock.doctype.material_request.material_request.update_status",
		"args": {"name": name, "status": status},
	}


def _take_them_off(form, gone):
	"""ERPNext saves no Material Request that names a cancelled or closed Sales Order."""
	return _form_task(
		"request",
		"pass_on",
		_("Take off what nobody waits for any more"),
		_("{0} was taken back. ERPNext does not let this draft go on while its goods are here.").format(
			", ".join(for_orders.called(order) for order in gone[:MOST_NAMED])
		),
		_my_turn("pass_on"),
		_("A buyer takes its goods off the draft Material Request."),
		{
			"kind": "call",
			"label": _("Take its goods off this list")
			if len(gone) == 1
			else _("Take their goods off this list"),
			"does": _("The other goods stay. Where nothing else is on it, the draft is deleted."),
			"method": for_orders.HERE + "take_off",
			"args": {"name": form.name},
		},
	)


def _on_order(form, behind):
	"""A Purchase Order: save it, place the order, then receive its goods."""
	if form.docstatus == 2:
		return None
	if form.new:
		return _new_order(form)
	at_the_market = market.is_market(form.supplier)
	if form.docstatus == 0:
		from cetech_commerce_bridge.guided import buying

		mine = _my_turn("place")
		title = (
			_("Compare it with the cash bill, then pass the goods on")
			if at_the_market
			else _("Check it, then place the order")
		)
		who = _("A buyer checks the draft Purchase Order and submits it.")
		rule = buying.approval(form.company, form.total)
		if rule and not rule["mine"]:
			# ERPNext refuses the submitting to anybody else, so the press is not offered to them.
			mine = False
			title = _("This order waits for approval")
			who = _(
				"It is above what a buyer may place by ERPNext's approval rule: {0} checks it and places the order."
			).format(rule["who"])
		return _form_task(
			"request",
			"order",
			title,
			" ".join(
				filter(
					None,
					(
						_without_a_price(form),
						market.taxed_words(form),
						_(
							"Once it is submitted the storekeeper sees the goods under Goods to receive, counts them and puts them into stock. Accounts then write the cash bill from that delivery."
						)
						if at_the_market
						else _(
							"Once it is submitted the goods are on order, and the storekeeper sees them under Goods to receive. Send it to the supplier as you usually do: nothing is sent from here."
						),
					),
				)
			),
			mine,
			who,
			{
				"kind": "submit",
				"label": _("Pass the goods to the storekeeper"),
				"does": _("Submits this Purchase Order."),
			}
			if at_the_market
			else {"kind": "submit", "label": _("Place the order"), "does": _("Submits this Purchase Order.")},
		)
	if not behind and form.status in ("Closed", "On Hold"):
		return None
	if form.status in ("Closed", "On Hold"):
		return _form_task(
			"request",
			"order",
			_("This Purchase Order is on hold")
			if form.status == "On Hold"
			else _("This Purchase Order is closed"),
			_(
				"Its goods do not count as coming. A customer who still waits for them is not covered by it any more: open their request to see what it needs."
			),
			False,
			None,
			None,
		)
	if any(row.asked - row.received > TINY for row in form.rows):
		from cetech_commerce_bridge.guided import late

		mine, refused = _not_refused("receive", ORDER, form.name)
		if at_the_market:
			return _form_task(
				"receiving",
				"receive",
				_("Count what came from the market"),
				_(
					"The goods were bought with cash and are here, or on their way with the buyer. Count them and make the Purchase Receipt from this order: the goods are filled in."
				),
				mine,
				refused or _("A storekeeper counts the goods and puts them into stock."),
				_receive_from_order(form.name),
			)
		day = late.day_of(form.name)
		buys = late.may_write()
		write = {
			"kind": "day",
			"label": _("Write the supplier's new day"),
			"does": _(
				"Changes Required By for the goods that are still to come. Each customer's request that waits for them says the new day."
			),
			"day": str(getdate(day)) if day else None,
		}
		if late.is_late(day):
			passed = _("They were expected by {0}, and that day has passed.").format(_date(day))
			never = _(
				"If they do not come at all, choose Status, then Close: then they no longer count as coming."
			)
			if mine:
				return _form_task(
					"receiving",
					"receive",
					_("These goods are late. Receive them when they come"),
					" ".join(
						(
							passed,
							_("Did they come? Count them and make the Purchase Receipt."),
							_("If not, ask the supplier and write the new day. {0}").format(never)
							if buys
							else _("A buyer asks the supplier for the new day."),
						)
					),
					True,
					None,
					_receive_from_order(form.name),
					also=[write] if buys else (),
				)
			return _form_task(
				"request",
				None,
				_("These goods are late: ask the supplier when they come"),
				" ".join((passed, _("Ask the supplier, then write the new day here."), never))
				if buys
				else passed,
				buys,
				refused
				or _(
					"A buyer asks the supplier for the new day. A storekeeper receives the goods when they come."
				),
				write,
			)
		return _form_task(
			"receiving",
			"receive",
			_("Receive the goods when they come"),
			" ".join(
				filter(
					None,
					(
						_("The goods are on order."),
						_expected_words(day),
						_(
							"When they come, count them and make the Purchase Receipt from this order: the goods are filled in, and what did not come stays here as still to come."
						),
					),
				)
			),
			mine,
			refused or _("A storekeeper receives the goods when they come."),
			_receive_from_order(form.name),
			# The supplier may ring before the day has passed: whoever buys can write it down at any time.
			also=[write] if buys else (),
			light=[write] if buys else (),
		)
	return _form_task(
		"receiving",
		"receive",
		_("All of it has come"),
		_("Every line of this Purchase Order is received. Nothing more to do here."),
		False,
		None,
		None,
	)


def _receipt_method(order):
	"""What opens the Purchase Receipt of this Purchase Order."""
	bought_at = frappe.db.get_value(ORDER, order, "supplier")
	return market.MAKE_RECEIPT if market.is_market(bought_at) else MAKE_RECEIPT


def _receive_from_order(order):
	return {
		"kind": "make",
		"method": _receipt_method(order),
		"label": _("Receive the goods"),
		"does": _(
			"Opens a new Purchase Receipt with these goods filled in. Nothing is in stock until it is submitted."
		),
	}


def _counting(apart=None, new=False):
	"""How to count a delivery. ``apart`` is the warehouse the form fills in for what is turned down."""
	return [
		_("Accepted Quantity is what came and is good. It goes into stock at the row's warehouse."),
		_("Short: type only what came. What did not come stays on the Purchase Order as still to come."),
		_(
			"Damaged or wrong: type it under Rejected Quantity. It goes to {0} and is never free to sell."
		).format(apart)
		if apart
		else _(
			"Damaged or wrong: type it under Rejected Quantity and choose the Rejected Warehouse. It is never free to sell."
		),
		_(
			"Cartons and packs: the row's unit and its conversion factor say how many pieces one holds. Stock Quantity is what goes into stock, in pieces."
		),
		_(
			"The supplier's bill came with the goods? Hand it to accounts, who write it down from this delivery. A photo of it can go under Attachments once this is saved."
		)
		if new
		else _(
			"The supplier's bill came with the goods? Hand it to accounts, who write it down from this delivery. A photo of it can go under Attachments."
		),
	]


def _with_its_bill(form, task):
	"""A submitted delivery is also where accounts write the supplier's bill (guided/bills.py): the main
	thing for a login that has nothing else to do here, a light button beside it for one that has."""
	from cetech_commerce_bridge.guided import bills

	found = bills.on_receipt(form) if task else None
	if not found:
		return task
	if not found["action"]:
		task["help"] = [*(task.get("help") or []), found["why"]]
		return task
	if task["mine"]:
		task["also"] = [*task["also"], found["action"]]
		return task
	return _form_task(
		task["station"],
		None,
		found["title"],
		" ".join(filter(None, (found["why"], None if form.is_return else _what_is_open(form)))),
		True,
		None,
		found["action"],
		also=task["also"],
	)


def _on_receipt(form, behind):
	"""A Purchase Receipt: count, put the goods into stock, then go on to the product. A return of one
	has its own words."""
	if form.docstatus == 2:
		return None
	if form.is_return:
		return _on_return(form)
	apart = checking.damaged_place(form.company) if form.company else None
	counting = [*_units(form), *_counting(apart, form.new)]
	if form.new and any(numbers.asked_for(row.item_code) for row in form.rows):
		counting.append(
			_(
				"Some of these goods are kept by a serial number, a batch or an expiry date. You are asked for them once the count is saved."
			)
		)
	if form.new:
		task = _form_task(
			"receiving",
			"receive",
			_("Count what came, then save"),
			_("Nothing is in stock until this Purchase Receipt is saved and then submitted."),
			True,
			None,
			{
				"kind": "save",
				"label": _("Save the count"),
				"does": _("Saves it as a draft. Nothing is in stock yet."),
			},
		)
		task |= {"help": counting, "damaged": apart}
		return task
	if form.docstatus == 0:
		mine, refused = _not_refused("put_in", RECEIPT, form.name)
		area = _checking_area(form)
		numbered = numbers.of_receipt(frappe.get_doc(RECEIPT, form.name))
		if mine and any(not line.done for line in numbered):
			return _numbers_first(numbered)
		task = _form_task(
			"receiving",
			"receive",
			_("Check the count, then put the goods into stock"),
			_(
				"Once it is submitted the accepted goods stand in {0}. Nothing is sold from there: the next step is to check them and put them on the shelf."
			).format(area)
			if area
			else _(
				"Once it is submitted the accepted goods are in stock. Customers who wait for them are found within about a minute, and whoever wrote their request down gets a note under the bell."
			)
			if behind
			else _("Once it is submitted the accepted goods are in stock."),
			mine,
			refused or _("A storekeeper checks the count and submits the Purchase Receipt."),
			{
				"kind": "submit",
				"label": _("Put the goods into stock"),
				"does": _("Submits this Purchase Receipt."),
			},
			also=[{"kind": "numbers", "label": _("Correct the serial numbers or batches")}]
			if numbered and _may(numbers.BUNDLE, "create")
			else [],
		)
		task |= {"help": counting, "damaged": apart}
		return task
	left = checking.of_receipt(form.name, form.company)
	broken = damaged.of_receipt(form.name, form.company)
	form.missing = _still_to_come(form)
	if broken and _my_turn("send_back") and not (left and _my_turn("move")):
		return _send_them_back(form, behind, broken)
	form.broken = broken
	if left:
		return _next_the_shelf(form, behind, left)
	area = _checking_area(form)
	return _to_the_product(
		form, behind, _("The accepted goods were checked and are out of {0}.").format(area) if area else None
	)


def _numbers_first(numbered):
	"""ERPNext takes goods that are kept by a serial number, a batch or an expiry date into stock only with
	them, and says so after the last press. They are asked for before it (guided/numbers.py)."""
	open_ones = [line for line in numbered if not line.done]
	serial, dated = any(line.serial for line in open_ones), any(line.expiry for line in open_ones)
	batch = any(line.batch for line in open_ones)
	if serial and batch:
		title, label = (
			(
				_("Write down the serial numbers, batches and expiry dates")
				if dated
				else _("Write down the serial numbers and batches")
			),
			_("Write the numbers down"),
		)
	elif serial:
		title, label = _("Write down the serial number of each piece"), _("Write the serial numbers")
	elif dated:
		title, label = _("Write down the batch and its expiry date"), _("Write the batch and expiry date")
	else:
		title, label = _("Write down the batch"), _("Write the batch")
	goods = [_times(line.good + line.bad, line.title) for line in open_ones[:MOST_NAMED]]
	if len(open_ones) > MOST_NAMED:
		goods.append(_("and more"))
	return _form_task(
		"receiving",
		"receive",
		title,
		_("{0}: these goods go into stock only with what stands on them. The count is saved.").format(
			", ".join(goods)
		),
		_may(numbers.BUNDLE, "create"),
		_("Somebody whose login may make a Serial and Batch Bundle in ERPNext writes them down."),
		{
			"kind": "numbers",
			"label": label,
			"does": _("Opens a window for them. Nothing is in stock yet."),
		},
	)


def _still_to_come(form):
	"""``{Purchase Order: {Item: pieces}}`` of the goods on this record that did not come yet."""
	orders = sorted({row.purchase_order for row in form.rows if row.get("purchase_order")})
	if not orders:
		return {}
	coming = {}
	for name, item, pieces in frappe.db.sql(
		"""select line.parent, line.item_code,
			sum((line.qty - line.received_qty) * coalesce(nullif(line.conversion_factor, 0), 1))
		from `tabPurchase Order Item` line join `tabPurchase Order` po on po.name = line.parent
		where po.name in %s and po.docstatus = 1 and po.status not in ('Closed', 'On Hold')
		and line.item_code in %s and line.qty > line.received_qty
		group by line.parent, line.item_code order by line.parent asc, min(line.idx) asc""",
		(tuple(orders), tuple({row.item_code for row in form.rows})),
	):
		coming.setdefault(name, {})[item] = flt(pieces)
	return coming


def _named_goods(pieces, memo=None):
	memo = {} if memo is None else memo
	goods = [_times(count, _item_name(item, memo)) for item, count in list(pieces.items())[:MOST_NAMED]]
	return ", ".join(goods + ([_("and more")] if len(pieces) > MOST_NAMED else []))


def _by_item(rows):
	pieces = {}
	for row in rows:
		pieces[row.item] = pieces.get(row.item, 0) + row.pieces
	return pieces


def _what_is_open(form):
	"""What of a submitted receipt is not settled, in sentences: what did not come, and what came
	damaged. So that nobody reads "in stock" as "all of it"."""
	said = [
		_("Still to come on Purchase Order {0}: {1}.").format(order, _named_goods(pieces))
		for order, pieces in (form.get("missing") or {}).items()
	]
	if broken := form.get("broken"):
		said.append(
			_("Came damaged or wrong: {0}, in {1}. A buyer settles it with the supplier.").format(
				_named_goods(_by_item(broken.values())),
				_(" and ").join(sorted({row.warehouse for row in broken.values()})),
			)
		)
	return " ".join(said)


def _send_them_back(form, behind, broken):
	"""A submitted receipt with goods that came damaged or wrong, for whoever settles them."""
	form.broken = None
	goods = _named_goods(_by_item(broken.values()))
	place = _(" and ").join(sorted({row.warehouse for row in broken.values()}))
	begun = damaged.begun([form.name]).get(form.name)
	onward = _to_the_product(form, behind, "")
	task = _form_task(
		"receiving",
		"damaged",
		_("Settle with the supplier what came damaged or wrong"),
		" ".join(
			filter(
				None,
				(
					_(
						"In {0}: {1}. Nobody can sell these goods, and ERPNext counts them as delivered until they go back."
					).format(place, goods),
					_what_is_open(form),
				),
			)
		),
		True,
		None,
		_open(
			RECEIPT,
			begun,
			_("Finish the return"),
			_("Opens the draft {0}. Nothing has left stock until it is submitted.").format(begun),
		)
		if begun
		else _make(
			damaged.SEND_BACK,
			RECEIPT,
			form.name,
			_("Send them back to the supplier"),
			_("Opens a new return with these goods filled in. Nothing leaves stock until it is submitted."),
		),
		also=[onward["action"]] if onward["action"] else [],
	)
	task["help"] = [
		_("The supplier sends new ones: send these back. The Purchase Order then expects as many again."),
		_(
			"The supplier gives the money back and sends none: send these back, then close the Purchase Order under Status."
		),
		_(
			"The supplier does not take them: somebody with the Stock Manager role takes them out of {0} with a Stock Entry of the type Material Issue. This task then goes away."
		).format(place),
	]
	task["products"] = onward["products"]
	return task


def _on_return(form):
	"""Goods that go back to the supplier: check, submit once they are gone, and what is expected again."""
	places = _(" and ").join(sorted({row.warehouse for row in form.rows if row.warehouse}))
	who = _("Whoever settles it with the supplier submits the return once the goods are gone.")
	if form.new:
		return _form_task(
			"receiving",
			"damaged",
			_("Check what goes back to the supplier, then save"),
			_(
				"The goods are filled in with a minus before their number, because they leave {0}. Take out what stays here."
			).format(places),
			True,
			None,
			{
				"kind": "save",
				"label": _("Save the return"),
				"does": _("Saves it as a draft. Nothing has left stock yet."),
			},
		)
	if form.docstatus == 0:
		mine, refused = _not_refused("send_back", RECEIPT, form.name)
		if not mine and not refused:
			mine, refused = _not_refused("put_in", RECEIPT, form.name)
		if mine and (unsaid := numbers.unsaid(frappe.get_doc(RECEIPT, form.name))):
			return _which_pieces(
				"damaged",
				_("Say which pieces go back"),
				_("{0}. The others stay in {1}.").format(_too_many_numbers(unsaid), places),
			)
		return _form_task(
			"receiving",
			"damaged",
			_("Give the goods to the supplier, then submit"),
			_(
				"Once it is submitted they are out of {0}, and the Purchase Order expects as many again."
			).format(places),
			mine,
			refused or who,
			{
				"kind": "submit",
				"label": _("The goods went back"),
				"does": _("Submits this return. The goods are taken out of stock."),
			},
		)
	coming = _still_to_come(form)
	again = "; ".join(
		_("Purchase Order {0} expects {1}").format(order, _named_goods(pieces))
		for order, pieces in coming.items()
	)
	return _form_task(
		"receiving",
		"damaged",
		_("The goods went back to the supplier"),
		" ".join(
			(
				_("They are out of stock."),
				again + ". " + _("No more comes? Then close the Purchase Order under Status.")
				if again
				else _("Nothing more is expected for them."),
			)
		),
		False,
		_("A storekeeper receives the replacement when it comes, from the same Purchase Order.")
		if again
		else None,
		None,
	)


def _checking_area(form):
	"""The warehouse of this receipt where goods wait to be checked, or None."""
	areas = set(checking.areas(form.company)) if form.company else set()
	return next((row.warehouse for row in form.rows if row.warehouse in areas), None)


def _next_the_shelf(form, behind, left):
	"""A submitted receipt whose goods still wait to be checked: nobody can sell them yet. The way on to
	the product stands beside it, for its photos while the goods are in front of the person."""
	memo = {}
	goods = [_times(row.pieces, _item_name(row.item, memo)) for row in list(left.values())[:MOST_NAMED]]
	if len(left) > MOST_NAMED:
		goods.append(_("and more"))
	place = next(iter(left.values())).warehouse
	why = _("{0}: they wait in {1}. No till and no shop sells from there.").format(", ".join(goods), place)
	if behind:
		why += " " + _("The customers who wait for them are found once the goods are on the shelf.")
	why = " ".join(filter(None, (why, _what_is_open(form))))
	onward = _to_the_product(form, behind, "")
	task = _form_task(
		"receiving",
		"shelf",
		_("Next: check the goods, then put them on the shelf"),
		why,
		_my_turn("move"),
		_("A storekeeper checks the goods and puts them on the shelf."),
		_shelf_action(form.name),
		also=[onward["action"]] if onward["action"] else [],
	)
	task["products"] = onward["products"]
	return task


def _leaves_the_checking_area(form):
	"""Whether this Stock Entry moves goods from where they wait to be checked. Its other rows, if any,
	are no part of the way and are left out."""
	if form.kind != checking.TRANSFER or not form.company:
		return False
	areas = set(checking.areas(form.company))
	form.rows = [row for row in form.rows if row.warehouse in areas and row.to not in areas]
	return bool(form.rows)


def _on_move(form, behind):
	"""A Stock Entry out of the checking area: look at the goods, save, put them on the shelf."""
	if form.docstatus == 2:
		return None
	area = form.rows[0].warehouse
	bad = set(damaged.places(form.company))
	good_rows = [row for row in form.rows if row.to not in bad]
	bad_rows = [row for row in form.rows if row.to in bad]
	shelves = sorted({row.to for row in good_rows if row.to})
	if form.docstatus == 1:
		return _on_the_shelf(form, behind, area, shelves, good_rows, bad_rows)
	apart = checking.damaged_place(form.company)
	looking = [
		*(
			[]
			if all(row.to for row in form.rows)
			else [_("Target Warehouse is empty: choose the shop or store the goods are sold from.")]
		),
		_(
			"Qty is what you looked at and found good. What you leave out stays in {0} and on the first page."
		).format(area),
		_("Damaged or wrong: press Some are damaged or wrong and type how many. They go to {0}.").format(
			apart
		)
		if apart
		else _(
			"Damaged or wrong: give them a row of their own, with your warehouse for damaged goods as its Target Warehouse."
		),
	]
	goes = []
	if good_rows:
		goods = _moving(form, good_rows)
		goes.append(
			_("{0} go from {1} to {2}.").format(goods, area, ", ".join(shelves))
			if shelves
			else _("{0} leave {1}.").format(goods, area)
		)
	if bad_rows:
		goes.append(
			_("Damaged or wrong, to {0}: {1}.").format(
				", ".join(sorted({row.to for row in bad_rows})), _moving(form, bad_rows)
			)
		)
	goes = " ".join(goes)
	mine = _my_turn("move") and _may(MOVE, "submit")
	who = _("A storekeeper checks the goods and puts them on the shelf.")
	unsaid = [] if form.new else numbers.unsaid(frappe.get_doc(MOVE, form.name))
	if mine and unsaid:
		return _which_pieces(
			"shelf",
			_("Say which pieces go to the shelf"),
			_("{0}. The others stay in {1} and on the first page.").format(_too_many_numbers(unsaid), area),
		)
	# The form writes the rows itself (store_guided_requests_form.js): nobody has to know the warehouse.
	ways = [{"kind": "apart", "label": _("Some are damaged or wrong"), "place": apart}] if apart else []
	if form.new:
		task = _form_task(
			"receiving",
			"shelf",
			_("Look at the goods, then save"),
			goes + " " + _("Nothing is moved until this is saved and then submitted."),
			mine,
			who,
			{
				"kind": "save",
				"label": _("Save what you checked"),
				"does": _("Saves it as a draft. The goods still wait in {0}.").format(area),
			},
			also=ways,
		)
	else:
		task = _form_task(
			"receiving",
			"shelf",
			_("Put the goods on the shelf") if good_rows else _("Put the damaged goods apart"),
			" ".join(
				filter(
					None,
					(
						goes,
						_("Once this is submitted, what is on the shelf can be sold.") if good_rows else None,
					),
				)
			),
			mine,
			who,
			{
				"kind": "submit",
				"label": _("Put them on the shelf") if good_rows else _("Put them apart"),
				"does": _("Submits this Stock Entry."),
			},
			also=ways,
		)
	task["help"] = looking
	return task


def _too_many_numbers(rows):
	return "; ".join(
		_("{0}, but {1} serial numbers").format(
			_times(
				abs(flt(row.get("transfer_qty") or row.get("stock_qty") or row.qty)),
				row.item_name or row.item_code,
			),
			len(numbers.get_serial_nos(row.serial_no)),
		)
		for row in rows[:MOST_NAMED]
	)


def _which_pieces(queue, title, why):
	"""Fewer pieces go than serial numbers stand on the row. ERPNext refuses that at the last press."""
	return _form_task(
		"receiving",
		queue,
		title,
		why,
		True,
		None,
		{
			"kind": "which",
			"label": _("Tick the pieces that go"),
			"does": _("The quantity follows what you tick. Nothing is moved yet."),
		},
	)


def _moving(form, rows):
	"""These goods of the move in words, in pieces, however their rows count them."""
	memo, pieces = {}, {}
	for row in rows:
		count = flt(row.count) * (flt(row.factor) or 1) if form.new else flt(row.qty)
		pieces[row.item_code] = pieces.get(row.item_code, 0) + count
	goods = [_times(pieces[item], _item_name(item, memo)) for item in list(pieces)[:MOST_NAMED]]
	if len(pieces) > MOST_NAMED:
		goods.append(_("and more"))
	return ", ".join(goods)


def _on_the_shelf(form, behind, area, shelves, good_rows, bad_rows):
	"""The goods are where they are sold from. What is still missing for the till is said here, because
	the till needs a price and nothing else: no photo, no words and no approval."""
	receipts = sorted({row.receipt for row in form.rows if row.receipt})
	_still_open_of(form, receipts, {row.item_code for row in form.rows})
	waits = None
	if any(checking.of_receipt(receipt, form.company) for receipt in receipts):
		waits = _("Some of this delivery still waits in {0}: it stays on the first page.").format(area)
	if not good_rows:
		return _form_task(
			"receiving",
			"shelf",
			_("The damaged goods stand apart"),
			" ".join(filter(None, (_what_is_open(form), waits))),
			False,
			_("A buyer settles them with the supplier: a replacement, or the money back."),
			None,
		)
	told = [_("The goods stand in {0} now.").format(", ".join(shelves)), waits]
	told.append(_till_words({row.item_code for row in good_rows}, form.company, shelves))
	return _to_the_product(form, behind, " ".join(filter(None, told)))


def _still_open_of(form, receipts, items):
	"""For a move: what of its deliveries did not come yet and what came damaged, as on the receipt."""
	came = (
		frappe.get_all(
			"Purchase Receipt Item",
			filters={"parent": ("in", receipts), "item_code": ("in", sorted(items))},
			fields=["item_code", "purchase_order"],
		)
		if receipts
		else []
	)
	form.missing = _still_to_come(frappe._dict(rows=came)) if came else {}
	form.broken = {}
	for receipt in receipts:
		found = damaged.of_receipt(receipt, form.company)
		form.broken.update({name: row for name, row in found.items() if row.item in items})


def _till_words(items, company, shelves):
	"""Whether the company's tills at these shelves can sell the goods now, or which has no price."""
	tills = frappe.get_all(
		"POS Profile",
		filters={"company": company, "disabled": 0, "warehouse": ("in", shelves or [""])},
		pluck="selling_price_list",
		distinct=True,
	)
	memo = {}
	for price_list in filter(None, tills):
		priced = set(
			frappe.get_all(
				"Item Price",
				filters={"price_list": price_list, "item_code": ("in", sorted(items))},
				or_filters=[["valid_upto", "is", "not set"], ["valid_upto", ">=", nowdate()]],
				pluck="item_code",
			)
		)
		without = sorted(items - priced)
		if without:
			return _("The till cannot sell {0} yet: it has no price in {1}.").format(
				_item_name(without[0], memo), price_list
			)
	return _("The till can sell them from now on.") if any(tills) else None


def _units(form):
	"""How this receipt's own rows are counted where a row's unit holds several pieces: so many packs
	with so many pieces in each make so many pieces in stock. Nothing is said for a row counted in
	the Item's own unit."""
	lines, memo = [], {}
	for row in form.rows:
		factor = flt(row.get("factor"))
		if not row.get("uom") or row.uom == row.get("stock_uom") or factor in (0, 1):
			continue
		count = flt(row.get("count") if form.new else row.asked)
		name = _item_name(row.item_code, memo)
		if count:
			lines.append(
				_("{0}: {1} {2} with {3} {4} in each make {5} {4} in stock.").format(
					name,
					_number(count),
					row.uom,
					_number(factor),
					row.stock_uom,
					_number(count * factor),
				)
			)
		else:
			lines.append(
				_("{0}: one {1} holds {2} {3}.").format(name, row.uom, _number(factor), row.stock_uom)
			)
		if len(lines) == MOST_NAMED:
			break
	return lines


def _to_the_product(form, behind, told=None):
	"""Receiving ends here: the one way on to the product in the PIM, for whoever may open it. ``told``
	says where the goods are now, where there is more to say than that they are in stock."""
	told = _("The accepted goods are in stock.") if told is None else told
	products = _products(sorted({row.item_code for row in form.rows if row.item_code}))
	still_open = _what_is_open(form)
	if behind:
		told += " " + (
			_("Each customer named here is told once all that they asked for is here.")
			if still_open
			else _("Sales staff tell the customers who waited: their requests are named here.")
		)
	told = " ".join(filter(None, (told, still_open)))
	# With a part missing or broken, "finished" would be read as "all of it".
	finished = _("What came good is in stock") if still_open else _("Receiving is finished")
	unfinished = next(
		(row for row in products if row["product"] and row["open"] and not row["approved"]), None
	)
	without = next((row for row in products if not row["product"]), None)
	waiting = [row["title"] for row in products if not row["approved"]]
	if unfinished:
		task = _form_task(
			"receiving",
			"receive",
			_("Next: prepare the product"),
			" ".join(
				(
					told,
					_("{0} is not approved for the shops yet. Its page says what it still needs.").format(
						unfinished["title"]
					),
				)
			),
			True,
			None,
			{
				"kind": "link",
				"href": "/desk/pim-home/product/" + unfinished["product"],
				"label": _("Go on to the product: {0}").format(unfinished["title"]),
				"does": _("Opens its page under Prepare product. Nothing is changed by opening it."),
			},
		)
	elif without and _may_add_products():
		task = _form_task(
			"receiving",
			"receive",
			_("Next: start the product from photos"),
			" ".join(
				(
					told,
					_(
						"{0} has no product page yet. Take its photos now, while the goods are in front of you: the pack, the piece and the label."
					).format(without["title"]),
				)
			),
			True,
			None,
			{
				"kind": "link",
				"href": "/desk/pim-home/photos",
				"label": _("Start the product from photos"),
				"does": _(
					"Opens Start from photos under Prepare product. Nothing is made until the first photo."
				),
			},
		)
	elif waiting:
		named = ", ".join(waiting[:MOST_NAMED] + ([_("and more")] if len(waiting) > MOST_NAMED else []))
		task = _form_task(
			"receiving",
			"receive",
			finished,
			" ".join((told, _("Still to be prepared for the shops: {0}.").format(named))),
			False,
			_("Somebody with the PIM Editor role prepares the product next."),
			None,
		)
	else:
		task = _form_task(
			"receiving",
			"receive",
			finished,
			" ".join(
				(told, _("Every product on this receipt is prepared already. Nothing more to do here."))
			),
			False,
			None,
			None,
		)
	task["products"] = [row for row in products if row["product"] and row["open"]]
	return task


def _form_task(station, queue, title, why, mine, who, action, also=(), light=()):
	"""One answer of ``banner``. ``also`` are the light presses of whoever has the task; ``light`` those of
	somebody who only waits for it."""
	return {
		"station": station,
		"queue": queue,
		"title": title,
		"why": why,
		"mine": bool(mine),
		"who": None if mine else who,
		"action": action if mine else None,
		"also": list(also if mine else light),
	}


def _back(form, action=None):
	"""The step before this record: the Material Request a Purchase Order or a Request for Quotation was
	made from, the Request for Quotation a price answers, the Purchase Order of a Purchase Receipt, the
	Purchase Receipt of a bill, the bill a payment is for. None when its lines come from several or from
	none, and where ``action`` opens it already."""
	if form.doctype == ORDER and (
		priced := {row.supplier_quotation for row in form.rows if row.supplier_quotation}
	):
		# The prices it was chosen from, where somebody asked for several.
		return _back_to(_asked_by(priced), ASKING, action, _("Back to all the prices"))
	if form.doctype in (ORDER, ASKING):
		field, doctype = "material_request", MATERIAL_REQUEST
	elif form.doctype == ANSWER:
		field, doctype = "request_for_quotation", ASKING
	elif form.doctype == RECEIPT:
		field, doctype = "purchase_order", ORDER
	elif form.doctype == PAYMENT:
		return _back_to(set(form.bills), BILL, action)
	elif form.doctype == MOVE and any(row.material_request for row in form.rows if not row.receipt):
		# Goods that are brought from another shop or store.
		field, doctype = "material_request", MATERIAL_REQUEST
	elif form.doctype in (BILL, MOVE):
		field, doctype = "receipt", RECEIPT
	else:
		return None
	return _back_to({row.get(field) for row in form.rows if row.get(field)}, doctype, action)


def _asked_by(answers):
	"""The Requests for Quotation that these Supplier Quotations answer."""
	return set(
		frappe.get_all(
			"Supplier Quotation Item",
			filters={"parent": ("in", sorted(answers)), "request_for_quotation": ("is", "set")},
			pluck="request_for_quotation",
		)
	)


def _back_to(names, doctype, action, label=None):
	if len(names) != 1:
		return None
	name = names.pop()
	if not frappe.db.exists(doctype, name) or not _may(doctype, "read"):
		return None
	if action and action.get("kind") == "open" and action.get("name") == name:
		# The one thing to do here leads there already.
		return None
	return {
		"doctype": doctype,
		"name": name,
		"label": label or _("Back to {0} {1}").format(_(doctype), name),
	}


def _return(behind, queue, orders=()):
	"""The way back from a form, which needs no browser history: the one request or order behind it, or the
	list this record shows in. A task of the first page's own (no ``queue``) leads back there."""
	if not behind and len(orders) == 1 and orders[0]["go"]:
		return {"go": orders[0]["go"], "label": orders[0]["back"]}
	if not queue:
		return {"go": "", "label": _("Return to Orders and Shops")}
	if len(behind) == 1:
		doc = behind[0]
		return {
			"go": "request/" + doc.name,
			"label": _("Return to the request of {0}").format(doc.customer_name)
			if doc.customer_name
			else _("Return to the request"),
		}
	if not behind:
		return {"go": "", "label": _("Return to Orders and Shops")}
	return {"go": "requests/" + queue, "label": _("Return to {0}").format(_(QUEUES[queue]))}


# The product in the PIM
# ----------------------


def _products(items):
	"""For each Item: its product in the PIM, whether that is approved, and whether this person may
	open it. ``[{item, title, product, approved, open}]``. Only read: the PIM's own page decides
	everything else."""
	if not items:
		return []
	models = {}
	for row in frappe.get_all(
		PIM_SKU,
		filters={"erp_item": ("in", items)},
		fields=["erp_item", "product_model"],
		order_by="creation asc",
	):
		models.setdefault(row.erp_item, row.product_model)
	names = sorted({name for name in models.values() if name})
	# Whether it is approved is said to everybody: receiving ends with who prepares it, or with nobody.
	approved = set(
		frappe.get_all(
			PRODUCT, filters={"name": ("in", names or [""]), "editorial_state": "Approved"}, pluck="name"
		)
	)
	seen = {
		row.name: row
		for row in (
			frappe.get_list(PRODUCT, filters={"name": ("in", names)}, fields=["name", "product_name"])
			if names and _may(PRODUCT, "read")
			else []
		)
	}
	item_names = dict(
		frappe.get_all("Item", filters={"name": ("in", items)}, fields=["name", "item_name"], as_list=True)
	)
	rows = []
	for item in items:
		product = models.get(item)
		found = seen.get(product)
		rows.append(
			{
				"item": item,
				"title": (found.product_name if found else None) or item_names.get(item) or item,
				"product": product,
				"approved": product in approved,
				"open": bool(found),
			}
		)
	return rows


def _product_of(doc):
	"""The product of a request whose goods are here, for whoever may open it in the PIM."""
	if not doc.item:
		return None
	found = _products([doc.item])[0]
	if not found["product"] or not found["open"]:
		return None
	return {
		"href": "/desk/pim-home/product/" + found["product"],
		"title": found["title"],
		"approved": found["approved"],
	}


# What a person presses
# ---------------------


@frappe.whitelist(methods=["POST"])
def choose_item(name, item):
	"""Put the Item on a request that waits for its product, and save it as its form would: the rules
	then check it against stock and place it (rules 1 and 2). Returns the request's page afresh."""
	doc = frappe.get_doc(REQUEST, name)
	doc.check_permission("write")
	if doc.status != WAITS_FOR_PRODUCT:
		frappe.throw(
			_('This request has its Item already: it stands as "{0}".').format(_(doc.status)),
			frappe.ValidationError,
		)
	if not item or not frappe.db.exists("Item", item):
		frappe.throw(_("Choose the Item of the product the customer asked for."), frappe.ValidationError)
	doc.item = item
	doc.save()
	return request(doc.name)


@frappe.whitelist(methods=["POST"])
def take_item(name):
	"""Put the stock item of the product that was added for a request on it now: in place of waiting for
	the round, or because a person said that its one version is what the customer wants. ERPNext's own words
	come up where it is refused. Returns the request's page afresh."""
	doc = frappe.get_doc(REQUEST, name)
	doc.check_permission("write")
	stands = new_products.how_it_stands(doc.new_product) if doc.new_product else None
	if stands and stands["only"]:
		# A second version that was added meanwhile takes this away: then there is something to choose.
		stands = {**stands, "state": "goes_on", "item": stands["versions"][0]["item"]}
	if doc.status == WAITS_FOR_PRODUCT and (not stands or stands["state"] != "goes_on"):
		frappe.throw(
			_("The product has no stock item this request can take by itself. Open the request again."),
			frappe.ValidationError,
		)
	# Taken by the round a moment ago: there is nothing left to do, and the page says where it stands.
	if stands:
		new_products.take(doc.name, stands["item"])
	return request(doc.name)


@frappe.whitelist(methods=["POST"])
def check_again(name):
	"""Save a request that is not on a Material Request again, as its form would: the rules check it
	against stock and place it. Returns the request's page afresh."""
	doc = frappe.get_doc(REQUEST, name)
	doc.check_permission("write")
	if doc.status != NEW:
		frappe.throw(
			_('Only a request that stands as "New" is checked again. This one stands as "{0}".').format(
				_(doc.status)
			),
			frappe.ValidationError,
		)
	doc.save()
	return request(doc.name)


# Small things
# ------------


def _goods(doc, memo):
	"""What the request is for: two times Claw Hammer, or the customer's own words for a new product."""
	if doc.item:
		return _times(doc.stock_qty or doc.quantity, _item_name(doc.item, memo))
	words = " ".join(str(doc.asked_for or "").split())
	if len(words) > 60:
		words = words[:57].rsplit(" ", 1)[0] + "…"
	return _times(doc.quantity, f"“{words}”")


def _times(quantity, what):
	return f"{_number(quantity)} {TIMES} {what}"


def _item_name(item, memo):
	key = ("item", item)
	if key not in memo:
		memo[key] = frappe.db.get_value("Item", item, "item_name") or item
	return memo[key]


def _for_whom(doc):
	if cint(doc.customers):
		return in_words(
			cint(doc.customers),
			_("for 1 customer of an online shop"),
			_("for {0} customers of an online shop"),
		)
	return _("for {0}").format(doc.customer_name) if doc.customer_name else None


def _asked_on(doc):
	return _("asked {0}").format(format_date(doc.creation, "d MMM"))


def _needed(day):
	"""The day the customer named, in words, and whether it has passed: ``{"late", "needed"}``. Only
	one of the two is said, and neither when the customer named no day."""
	if not day:
		return {"late": None, "needed": None}
	if getdate(day) < getdate(nowdate()):
		return {"late": _("Needed by {0}: that day has passed.").format(_date(day)), "needed": None}
	return {"late": None, "needed": _("Needed by {0}").format(_date(day))}


def _is_past(day):
	return bool(day) and getdate(day) < getdate(nowdate())


def _expected_words(day):
	"""The day the goods are expected, in words; a day that has passed is not said as if it were to come."""
	if not day:
		return None
	if _is_past(day):
		return _("They were expected by {0}, and that day has passed.").format(_date(day))
	return _("They are expected by {0}.").format(_date(day))


def _date(value):
	return format_date(value, "d MMM yyyy") if value else None


def _day(value):
	return format_datetime(value, "d MMM, HH:mm") if value else None


def _number(value):
	return customer_requests._number(value)
