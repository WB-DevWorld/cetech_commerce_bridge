# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A product the PIM keeps back is taken off sale at a WooCommerce shop.

The PIM says where a product may be sold (its decision D33): Not Sold Online, Not Sold On, Discontinued,
Archived, or a business whose goods a sales surface does not take. A Medusa shop follows it with every sending. A WooCommerce
shop did not: a product it already had stayed on sale, because a change never sends the status.

While Take Stopped Products off Sale is ticked on the store's connection, each such product that the
shop shows goes on the send list as a change of its own (``catalogue.product.stop``), which makes it
private at the shop: its page and its choices are gone for customers, and nothing is deleted.

- It is asked of the shop which of them it still shows, so a product someone puts back on sale there
  while the PIM keeps it back is taken off again.
- **It never puts a product back on sale.** When the PIM allows it again, a person publishes it at the shop.
- A shop with several sales surfaces has one page for the product, so it is taken off only when every
  sales surface of that shop that is switched on keeps it back. The others are counted in the note.
- More than ``MOST_BY_ITSELF`` at once is more likely a wrong tick than a wish. Then nothing goes by
  itself, and the note on the connection asks a person to press Take stopped products off sale now.

A stop on one product is followed when the product is saved; the whole list is gone through every hour.
"""

from collections import defaultdict

import frappe
from cetech_pim.api import item_owner, sale_bar
from frappe import _
from frappe.utils import cint, now_datetime

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.sending import CHANGE, MANAGER_ROLES, UNFINISHED_STATUSES
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.store_kinds import WOOCOMMERCE, kind_of, stores
from cetech_commerce_bridge.woocommerce.client import CONNECTION, ReadOnlyClient
from cetech_commerce_bridge.woocommerce.sender import STOP
from cetech_commerce_bridge.woocommerce.stock import LISTING, MAPPING, MODEL, SKU, item_of
from cetech_commerce_bridge.wording import in_words

MOST_BY_ITSELF = 20
PAGE = 100


def queue_due_stores():
	"""Scheduler, hourly: every stopped product of every shop that asks for it."""
	for store in stores({"take_off_stopped": 1}):
		try:
			round_notes.afresh_after_a_clash(queue_stops, store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: stopped products for {store}")


def on_product_saved(doc, method=None):
	"""PIM Product Model ``on_update``: a stop just made is followed at once. Never stops the saving."""
	try:
		for store in stores({"take_off_stopped": 1}):
			frappe.enqueue(
				"cetech_commerce_bridge.woocommerce.stops.follow",
				queue="short",
				enqueue_after_commit=True,
				store=store,
				product=doc.name,
			)
	except Exception:
		# The round of every hour finds it anyway.
		pass


def follow(store, product):
	"""A stop just made, in a job of its own. Many are saved at once, and their jobs run side by side."""
	return round_notes.afresh_after_a_clash(queue_stops, store, product=product)


@frappe.whitelist(methods=["POST"])
def stop_now(store):
	"""The button: take every stopped product off sale, however many. Returns the counts."""
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
	if not frappe.db.get_value(CONNECTION, store, "take_off_stopped"):
		frappe.throw(_("Tick Take Stopped Products off Sale first, and save."), frappe.ValidationError)
	return queue_stops(store, however_many=True)


def queue_stops(store, product=None, however_many=False, commit=True):
	"""Put the stopped products the shop still shows on the send list. ``product``: that one alone."""
	counts = frappe._dict(stopped=0, shown=0, listed=0, partly=0, too_many=0)
	if not frappe.db.get_value(CONNECTION, store, "take_off_stopped") or kind_of(store) != WOOCOMMERCE:
		return counts
	stopped, counts.partly = stopped_products(store, product)
	counts.stopped = len(stopped)
	shown = shown_at(store, stopped)
	counts.shown = len(shown)
	if len(shown) > MOST_BY_ITSELF and not however_many:
		counts.too_many = 1
	else:
		counts.listed = sum(_list(store, number, *stopped[number]) for number in shown)
	if commit:
		# A stop does not wait for the words about it.
		frappe.db.commit()
	if not product or counts.stopped:
		_note(store, counts, bool(product), commit)
	return counts


def stopped_products(store, product=None):
	"""``({the shop's number: (PIM product, why)}, how many are stopped on some surfaces only)``."""
	surfaces = frappe.get_all(
		"PIM Sales Surface", filters={"external_instance": store, "enabled": 1}, order_by="name", pluck="name"
	)
	if not surfaces:
		return {}, 0
	at_shop = defaultdict(set)
	for row in frappe.get_all(
		MAPPING,
		filters={
			"external_instance": store,
			"external_entity_type": "product",
			"internal_doctype": ("in", (MODEL, LISTING)),
		},
		fields=["internal_doctype", "internal_name", "external_id"],
	):
		model = row.internal_name if row.internal_doctype == MODEL else item_of(LISTING, row.internal_name)[2]
		if model:
			at_shop[str(row.external_id)].add(model)
	stopped, partly, known = {}, 0, {}
	for number, models in at_shop.items():
		if product and product not in models:
			continue
		reasons = []
		for model in sorted(models):
			if model not in known:
				known[model] = [sale_bar(model, surface, owners=_owners(model)) for surface in surfaces]
			reasons += known[model]
		if all(reasons):
			stopped[number] = (sorted(models)[0], reasons[0])
		elif any(reasons):
			partly += 1
	return stopped, partly


def is_stopped(store, number, product):
	"""True while the PIM keeps this product of the shop back: asked again at the moment of sending."""
	return str(number) in stopped_products(store, product)[0]


def _owners(model):
	items = frappe.get_all(SKU, filters={"product_model": model}, pluck="erp_item")
	return tuple(sorted({owner for owner in (item_owner(item) for item in items if item) if owner}))


def shown_at(store, numbers):
	"""Which of these products the shop shows to customers now. Reads the shop, a hundred at a time."""
	numbers = sorted(numbers, key=int)
	if not numbers:
		return []
	client = ReadOnlyClient(frappe.db.get_value(CONNECTION, {"external_instance": store}, "name"))
	shown = []
	for start in range(0, len(numbers), PAGE):
		part = numbers[start : start + PAGE]
		rows = client.get(
			"products",
			{"include": ",".join(part), "per_page": PAGE, "status": "publish", "_fields": "id,status"},
		).data
		live = {str(row.get("id")) for row in rows or () if row.get("status") == "publish"}
		shown += [number for number in part if number in live]
	return shown


def _list(store, number, model, reason):
	"""One change, unless one for this product is still on its way. Returns how many were listed."""
	key = f"stop:product:{number}"
	scope = {"external_instance": store, "operation": STOP, "business_key": key}
	if frappe.db.exists(CHANGE, {**scope, "status": ("in", UNFINISHED_STATUSES)}):
		return 0
	last = frappe.db.get_value(CHANGE, scope, "revision", order_by="revision desc")
	enqueue_change(
		external_instance=store,
		operation=STOP,
		business_key=key,
		payload={"path": f"products/{number}", "product": model, "reason": reason},
		revision=0 if last is None else cint(last) + 1,
		title=_("Off sale: {0}").format(frappe.db.get_value(MODEL, model, "product_name") or model),
		subject_doctype=MODEL,
		subject_name=model,
	)
	return 1


def _note(store, counts, one_product, commit):
	if counts.too_many:
		words = _(
			"The PIM keeps back {0} products that this shop still shows. That is many at once, so none was taken off sale. Look at them in the PIM. If it is right, press Take stopped products off sale now."
		).format(counts.shown)
	elif one_product and not counts.listed:
		return
	else:
		words = in_words(
			counts.listed,
			_("1 stopped product was put on the send list to be taken off sale."),
			_("{0} stopped products were put on the send list to be taken off sale."),
		)
	if counts.partly:
		words += " " + in_words(
			counts.partly,
			_("1 product is stopped on only some of this shop's sales surfaces, so it stays on sale."),
			_("{0} products are stopped on only some of this shop's sales surfaces, so they stay on sale."),
		)
	values = {"last_stops_on": now_datetime(), "last_stops_note": words}
	if not one_product:
		values["stops_wait"] = counts.too_many
	round_notes.write(store, values, commit)
