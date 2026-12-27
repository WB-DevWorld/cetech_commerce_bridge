# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Products to a Medusa store: what the PIM approved, with ERPNext's prices, in the right company and channels.

Frank's "yes" of 18 Dec 2026 (item 1 of the Medusa readiness answer): products, prices and sales
channels go to Medusa from the PIM's approved listings, the way the WooCommerce store plan does,
with one PIM Sales Surface for each company. Off until a System Manager ticks Send Products to This
Store on the connection; and, as for everything sent, nothing leaves until the store is Live, its
key is Read and Write and Sending to This Store Is Allowed is ticked.

Where each part comes from (the contract of CETECH_Medusa, ``docs/handover/``):

- **Which products.** Each row of the connection's **Which Company Each Sales Surface Sells For**
  names a PIM Sales Surface of this store and the ERPNext Company that sells what is listed on it.
  Every enabled listing on that surface whose latest prepared copy (its snapshot) is current is
  taken: the PIM's own approval decides, as for WooCommerce. One Medusa product for each PIM
  product; one variant for each item listed (sold one stock unit at a time). An item listed on two
  surfaces of one company, such as the web store's and the app's, is still one variant: the
  words and pictures of the surface named first on the connection are used.
- **Company.** The product's ``metadata.company`` is the short word of the company's stock
  location at Medusa (the location's ``company`` metadata), ``metadata.company_name`` the ERPNext
  Company's name. Its variants' stock levels are made at that location.
- **Several sellers.** With **Several Companies May Sell the Same Product** ticked, a product may be
  listed for more than one company; who sells it in which shop and currency, at which price, comes
  from **Who Sells in Each Shop** (``medusa/sellers.py``). With **Send Each Company's SKU** ticked
  too, each seller is named with its company's own SKU for the item (``company_skus.py``).
- **Owner.** ``metadata.owner`` and ``metadata.owner_name`` name the business that owns the goods
  (the Item's Owning business), beside the selling company; each variant names its own Item's
  owner too. Matlao keeps them on every cart line, so one basket of many businesses' goods is still
  one checkout (Frank, 21 Dec 2026; ``medusa/owners.py``).
- **Sales channels.** The channels whose line in the store's ``metadata.channel_companies`` lists
  that word; the product is taken out of the others when its next change goes.
- **Where the PIM says no** (PIM D33, Frank 21 Dec 2026: "upstream can say no, Matlao can say no,
  and only upstream can say yes"). A line of **Sales Channel for Each Medusa Sales Channel** on the
  connection may name a PIM Sales Surface: that channel then gets only products the PIM does not
  keep off that surface (Not Sold Online, Not Sold On, or an owning business kept off it, asked of
  ``cetech_pim.api.sale_bar`` with the product's Items' owners). A surface switched off, or one of
  another store, lets nothing into its channel. A product the PIM keeps out of every channel is
  taken out of them all at Medusa, and one the store does not have yet is not made. Medusa holds
  the rule at checkout: a product not in the channel cannot be put in that channel's cart.
- **Words and pictures.** From the listing's sealed copy: the title, short and long description and
  web path in the listing's language, and its pictures with a web address that stays: the copy in
  the public picture store when that is on (``picture_store/``), an https address the PIM holds, or
  a public file of this site. A private file with no copy is left out, and the note says how many.
  A product whose pictures are still being copied waits for them, for an hour at most.
- **Manuals, datasheets and videos.** ``metadata.cetech_documents`` and ``metadata.cetech_videos``:
  each a title, a kind and an address (``picture_store/documents.py``).
- **Words for a place or for this shop alone** (PIM D37, from cetech_pim 0.27). Where the PIM holds
  an approved text for a country, region or city, or for this surface only, the product's
  ``metadata.cetech_local_texts`` carries it: only the boxes that differ there. The storefront
  chooses by the customer's place (docs/MEDUSA.md); one that does not know the field shows the
  main words as before. With **Send Each Shop's Own Words** ticked, the words of every shop whose
  channel line names its surface go, each row for one shop saying which channels are that shop,
  and ``metadata.cetech_words_by_channel`` gives each shop its own words for everywhere; with
  **Send Only the Words for This Shop's Country** ticked, the words for places of other countries
  stay behind (``shop_words.py``).
- **Prices.** The variant's price in cedis (the store's currency) from the store's price list (its
  market's, or its own), for the item's own unit, as for WooCommerce. A variant with no price is
  left out: Matlao hides one anyway. With **Send Quantity Prices to This Store** ticked, ERPNext's
  quantity prices for everyone follow it as steps (``medusa/quantity_prices.py``); with **Say Where
  Wholesale Begins** ticked, a last step that ends runs on, and the variant says from how many
  pieces wholesale begins. A price does not wait
  for the PIM: a product open for changes there goes again as it was sent last, with today's prices.
- **Categories.** With Send Categories ticked, the PIM's categories the product is in, as Medusa's
  own (``medusa/categories.py``).
- **The seller's delivery wish.** A product with a wish at this store that is not the shop's usual
  way carries ``metadata.cetech_delivery_wish``, whenever a person wrote one (CETECH-ERPNext issue
  206): one word, ``pick_up_only``, ``not_delivered`` or ``ask_first``, when its only wish is for the
  whole store, and ``{sales channel id: word}`` once a wish names one sales channel
  (``delivery_setup.wish_told``). A wish only: the store's own delivery choices decide what a
  customer is offered. A product that never had a wish is sent as it always was. When a wish is
  written, changed or removed, the product's last change goes again at once with the wish as it is
  (``carry_delivery_wish``), so a change that waits on the send list carries it. With Hold New
  Products Until Delivery Is Set Up ticked, a product the store does not have yet waits on the send
  list until the shop's delivery set-up has been checked; the box holds new products and nothing else.
- **What is never sent:** a deletion, a status after the product is made, a price of nought, a pack
  of several units (its stock is the item's, counted differently: left out, and
  said), stock (``medusa/stock.py`` sends that).

A product the PIM no longer lists on any surface of this store is taken out of every sales channel, so
that no one can put it in a cart; the product itself stays at the store.

A product's change goes on the send list (``catalogue.product.save``) only when what it would send
differs from the last change put there; a newer change takes the place of one that has not gone
yet. The sender (``medusa/sender.py``) makes or changes it.
"""

import frappe
from cetech_pim.api import PRIMARY_IMAGE_ROLE as MAIN_PICTURE
from cetech_pim.api import (
	canonical_json,
	item_owner,
	latest_snapshot,
	normalize_slug,
	payload_hash,
	sale_bar,
	snapshot_is_current,
)
from frappe import _
from frappe.utils import cint, get_url, now_datetime

from cetech_commerce_bridge import company_skus, delivery_setup, shop_words
from cetech_commerce_bridge.google_feed.feed import gtin_of
from cetech_commerce_bridge.markets import market_problem, store_values
from cetech_commerce_bridge.medusa.categories import MAIN_CATEGORY, categories_of
from cetech_commerce_bridge.medusa.client import (
	CONNECTION,
	MedusaClient,
	NoKey,
	StoreRefused,
	StoreUnreachable,
	no_key_words,
	why_unreachable,
)
from cetech_commerce_bridge.medusa.locations import location_map
from cetech_commerce_bridge.medusa.owners import item_owners, owner_values
from cetech_commerce_bridge.medusa.packs import PACK_CHOICE, pack_of, pack_prices, singles_of, size_words
from cetech_commerce_bridge.medusa.product_facts import (
	KEY_FEATURES,
	KEY_FEATURES_SWITCH,
	PAGE_DETAILS_SWITCH,
	PICTURE_WORDS,
	key_features,
	page_details,
	product_facts,
	related,
)
from cetech_commerce_bridge.medusa.product_facts import SWITCH as PRODUCT_FACTS
from cetech_commerce_bridge.medusa.quantity_prices import (
	WHOLESALE_FROM,
	dearer_for_more,
	goes_on_from,
	last_step_runs_on,
	quantity_steps,
	says_wholesale,
)
from cetech_commerce_bridge.medusa.sale_prices import SALE_ENDS, sale_ends, setting_of
from cetech_commerce_bridge.medusa.sellers import (
	SELLERS,
	agree,
	goes_on_for_all,
	is_on,
	offers,
	skus_are_sent,
	steps_of_all,
	told,
	usable_lines,
)
from cetech_commerce_bridge.package_sizes import package_of
from cetech_commerce_bridge.picture_store import copies
from cetech_commerce_bridge.picture_store.cleaning import addresses_taken_down
from cetech_commerce_bridge.picture_store.documents import documents_of
from cetech_commerce_bridge.picture_store.shop_choice import keeps_documents, keeps_pictures, media_of
from cetech_commerce_bridge.picture_store.version_pictures import of_version, said
from cetech_commerce_bridge.picture_store.words import picture_words
from cetech_commerce_bridge.sending import (
	CHANGE,
	MANAGER_ROLES,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	SENDING,
	SENT,
	WITHDRAWN_STATUSES,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.store_ids import reference_of
from cetech_commerce_bridge.store_kinds import MEDUSA, stores
from cetech_commerce_bridge.woocommerce.prices import store_price
from cetech_commerce_bridge.wording import in_words

PRODUCT = "catalogue.product.save"
SURFACE_ROW = "Bridge Medusa Surface"
CHANNEL_ROW = "Bridge Medusa Channel"
LISTING = "PIM Listing"
MODEL = "PIM Product Model"
PIM_SKU = "PIM SKU"
# The product's metadata field with the words for a place or for this shop alone (PIM D37).
LOCAL_TEXTS = "cetech_local_texts"
# The product's metadata fields with its manuals and videos.
DOCUMENTS = "cetech_documents"
VIDEOS = "cetech_videos"
# What the shared picture store holds of its pictures, in every size.
PICTURES = "cetech_pictures"
# What a sales channel shows where the PIM chose other pictures, videos or documents for it:
# ``{sales channel id: {"cetech_pictures": [...], "cetech_documents": [...], "cetech_videos": [...]}}``.
# A field that is left out is the same as the product's own.
BY_CHANNEL = "cetech_media_by_channel"
# Medusa's own name for the one choice of a product that has none (its admin does the same).
ONE_CHOICE = ("Default option", "Default option value")
# Matlao shows up to 8 kinds of choice, with 40 values each (CETECH_Medusa's storefront contract).
MOST_CHOICES = 8
MOST_VALUES = 40


def queue_due_stores():
	"""Scheduler, hourly: put changed products on the send list for every Medusa store that asks."""
	for store in stores({"send_products": 1}, kind=MEDUSA):
		try:
			queue_products(store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: Medusa products for {store}")


@frappe.whitelist(methods=["POST"])
def send_products_now(store, product=None, again=0):
	"""Work out the products of one Medusa store now, or only ``product`` (a PIM Product Model).
	Returns what was found. ``again``: also those that have not changed since they were last sent, to
	put right what someone changed at the store."""
	_check_manager()
	if product and not frappe.db.exists(MODEL, product):
		frappe.throw(_("There is no product {0} in the PIM.").format(product), frappe.ValidationError)
	if not frappe.db.get_value(CONNECTION, store, "send_products"):
		frappe.throw(_("Tick Send Products to This Store on the connection first."), frappe.ValidationError)
	return queue_products(store, product=product or None, again=bool(cint(again)))


def queue_products(store, client=None, commit=True, product=None, again=False):
	"""Put each product whose change differs from the last one on the send list. Returns counts.
	``product`` (a PIM Product Model) works out that one alone and leaves every other as it is.
	``again`` sends a product also when nothing changed since its last sending."""
	counts = frappe._dict(
		products=0,
		listed=0,
		unchanged=0,
		no_price=0,
		packs=0,
		not_current=0,
		private_pictures=0,
		waiting_pictures=0,
		pictures_not_https=0,
		two_companies=0,
		shops_differ=0,
		stock_not_linked=0,
		two_owners=0,
		surfaces_set_aside=0,
		kept_out=0,
		kept_out_of_all=0,
		taken_off=0,
		stopped=0,
		prices_alone=0,
		quantity_prices=0,
		quantity_rules_left_out=0,
		quantity_prices_dearer=0,
		words_without_shop=0,
	)
	problems = []
	if problem := market_problem(store):
		_note(store, problem, commit)
		return counts
	price_list = store_values(store, "store_price_list")
	if not price_list:
		_note(
			store,
			_(
				"No price list is chosen for this store (on its market, or under Prices on the connection), so no product was worked out: a product without a price is not shown at Medusa. A System Manager chooses one."
			),
			commit,
		)
		return counts
	# Prices go in the price list's own currency; a market checks it against the store's (markets.py).
	currency = frappe.db.get_value("Price List", price_list, "currency")
	rows = frappe.get_all(
		SURFACE_ROW,
		filters={"parent": store, "parenttype": CONNECTION},
		fields=["sales_surface", "company"],
		order_by="idx",
	)
	if not rows:
		_note(
			store,
			_(
				"No sales surface is named under Which Company Each Sales Surface Sells For, so no product was worked out."
			),
			commit,
		)
		return counts
	try:
		client = client or MedusaClient(store)
		locations = location_map(client)
		setting = (client.store().get("metadata") or {}).get("channel_companies") or {}
		profile = _default_profile(client.shipping_profiles())
		linked = client.location_channels() if is_on(store) else {}
	except NoKey:
		_note(store, no_key_words(), commit)
		return counts
	except StoreUnreachable as exc:
		_note(
			store,
			_("The store could not be reached: {0}. No product was worked out.").format(why_unreachable(exc)),
			commit,
		)
		return counts
	except StoreRefused as exc:
		_note(store, _("The store refused the reading ({0}). No product was worked out.").format(exc), commit)
		return counts
	publish, packs, sizes, facts, categories, features, details = (
		cint(value)
		for value in frappe.db.get_value(
			CONNECTION,
			store,
			[
				"publish_new_products",
				"send_packs",
				"send_package_sizes",
				PRODUCT_FACTS,
				"send_categories",
				KEY_FEATURES_SWITCH,
				PAGE_DETAILS_SWITCH,
			],
		)
	)
	quantity_shops = _quantity_shops(store)
	sales = setting_of(store)
	gates = channel_gates(store)
	# Each shop's own words, each company's SKU and where wholesale begins (PIM D80): all off at first.
	words_setting = shop_words.setting_of(store)
	company_codes = is_on(store) and skus_are_sent(store)
	wholesale = says_wholesale(store)
	lines = None
	if is_on(store):
		lines, why = usable_lines(store, locations, setting)
		problems += why
	products = {}
	# {PIM product: its listings that are not prepared, or out of date}.
	waiting = {}
	for row in rows:
		place, why = _place(store, row, locations, setting)
		if why:
			counts.surfaces_set_aside += 1
			problems.append(why)
			continue
		for listing in frappe.get_all(
			LISTING,
			filters={
				"sales_surface": row.sales_surface,
				"enabled": 1,
				**({"product_model": product} if product else {}),
			},
			pluck="name",
			order_by="name",
		):
			payload = _sealed(listing)
			barred = False
			if not payload:
				payload = _barred_copy(listing, row.sales_surface)
				barred = bool(payload)
			if not payload:
				counts.not_current += 1
				model = frappe.db.get_value(LISTING, listing, "product_model")
				waiting.setdefault(model, []).append(frappe._dict(place=place, listing=listing))
				continue
			code = (payload.get("product") or {}).get("product_model_code")
			if not code:
				counts.not_current += 1
				continue
			found = products.setdefault(code, [])
			found.append(frappe._dict(place=place, listing=listing, payload=payload, barred=barred))
	worked_out = set()
	stopped = set()
	for code in sorted(products):
		found = products[code]
		model = frappe.db.get_value(MODEL, {"product_model_code": code}, "name")
		if all(line.barred for line in found):
			if model in waiting and _each_has_a_line(found, gates):
				# Kept off one surface, and on another it only waits for approval: that is no word against
				# the other, so only the channel it is kept off closes (_stop_without_working_out).
				continue
			stopped.add(code)
		# A surface the PIM keeps the product off is one it was taken off, where a channel of the
		# connection answers to it: only the companies of the surfaces that let it in count.
		if lines is None and len({line.place.company for line in _where_let_in(found, gates)[0]}) > 1:
			counts.two_companies += 1
			problems.append(_two_companies_words(code, found, gates))
			continue
		if lines is None:
			found, barred = _where_let_in(found, gates)
			if barred:
				stopped.add(code)
		else:
			# Each line of Who Sells in Each Shop names its surface: one the PIM keeps the product off
			# sells nothing there, and the others go on.
			barred = all(line.barred for line in found)
			found = [line for line in found if not line.barred] or found
		place = found[0].place
		body = product_change(
			code,
			place,
			[(line.listing, line.payload) for line in found],
			price_list,
			currency,
			profile,
			publish,
			counts,
			gates=gates,
			model=model,
			barred=barred,
			sellers=None if lines is None else _listed_lines(lines, found, packs),
			with_packs=packs,
			with_sizes=sizes,
			facts=facts,
			details=details,
			quantity_shops=quantity_shops,
			sales=sales,
			company_codes=company_codes,
			wholesale=wholesale,
		)
		if not body:
			continue
		worked_out.add(code)
		if (
			model
			and not body["product"]["sales_channels"]
			and not reference_of(store, MODEL, model, "product")
			and not _channels(frappe.parse_json(_last_change(store, f"product:{code}", "payload") or "{}"))
		):
			# Kept out of every channel, and the store neither has it nor is about to get it on sale:
			# nothing to make.
			continue
		counts.products += 1
		if lines is not None:
			# Its stock shows at this one location (sellers.shared_stock): a shop not linked to it has none.
			shops = {channel["id"] for channel in body["product"]["sales_channels"]}
			if without := sorted(shops - linked.get(body["location_id"], set())):
				counts.stock_not_linked += 1
				for channel in without:
					words = _(
						"The stock location {0} at Medusa is not linked to the sales channel {1}, so products whose stock shows there cannot be bought in that shop."
					).format(locations[body["location_id"]].name, channel)
					if words not in problems:
						problems.append(words)
		if not model:
			continue
		key = f"product:{code}"
		by_shop = {}
		if words_setting.each_shop:
			words, by_shop, without_shop = shop_words.of_product(
				model, place.surface, gates, words_setting.country
			)
			counts.words_without_shop += without_shop
		else:
			words = _local_texts(model, place.surface, words_setting.country)
		# An empty list takes the words back at a store that has them; a product that never had any
		# keeps the change it had before this field came.
		if words or _sent_field(store, key, LOCAL_TEXTS):
			body["product"]["metadata"][LOCAL_TEXTS] = words
		if by_shop or _sent_field(store, key, shop_words.WORDS_BY_CHANNEL):
			body["product"]["metadata"][shop_words.WORDS_BY_CHANNEL] = by_shop
		if features:
			body["product"]["metadata"][KEY_FEATURES] = key_features([line.payload for line in found])
		if wish := delivery_setup.wish_told(model, store):
			# Whenever a person wrote one, whatever the box that holds new products says.
			body["product"]["metadata"][delivery_setup.WISH_FIELD] = wish
		elif _sent_field(store, key, delivery_setup.WISH_FIELD):
			# As the shop's set-up again: the word is taken back at a store that has it.
			body["product"]["metadata"][delivery_setup.WISH_FIELD] = None
		sealed = found[0].payload
		if categories:
			if of_product := categories_of(sealed):
				body["categories"] = of_product
				body["product"]["metadata"][MAIN_CATEGORY] = of_product["in"][0]
			elif _sent_field(store, key, "categories"):
				# In no category any more: it leaves the ones it was put in.
				body["categories"] = {"tree": [], "in": []}
				body["product"]["metadata"][MAIN_CATEGORY] = None
		taken_back = [] if keeps_documents(sealed) else [DOCUMENTS, VIDEOS]
		if keeps_pictures(sealed):
			# The shop's own pictures stay, and must not stand beside a list of ours.
			taken_back.append(PICTURES)
		for field in taken_back:
			# In the same way: an empty list takes back a manual that is no longer on the product.
			if field not in body["product"]["metadata"] and _sent_field(store, key, field):
				body["product"]["metadata"][field] = []
		if BY_CHANNEL not in body["product"]["metadata"] and _sent_field(store, key, BY_CHANNEL):
			body["product"]["metadata"][BY_CHANNEL] = {}
		if SELLERS not in body["product"]["metadata"] and _sent_field(store, key, SELLERS):
			body["product"]["metadata"][SELLERS] = {}
			for variant in body["variants"]:
				variant[SELLERS] = {}
		if _sent_field(store, key, WHOLESALE_FROM):
			# No end any more, or the box unticked: the number is taken back at a store that has it.
			for variant in body["variants"]:
				variant.setdefault(WHOLESALE_FROM, None)
		digest = payload_hash(canonical_json(body))
		if _last_digest(store, key) == digest and not (again and _last_change(store, key, "status") == SENT):
			counts.unchanged += 1
			continue
		enqueue_change(
			external_instance=store,
			operation=PRODUCT,
			business_key=key,
			payload=body,
			title=_("Product {0} for {1}").format(body["product"]["title"], place.company)[:140],
			revision=_next_revision(store, key),
			subject_doctype=MODEL,
			subject_name=model,
			store_entity_type="product",
			takes_off_sale=_takes_off_sale(store, key, body),
		)
		counts.listed += 1
	settled = (
		worked_out
		| stopped
		| {code for code, found in products.items() if not all(line.barred for line in found)}
	)
	# Before the stops, which take the last change as it is and must have the last word.
	_prices_without_working_out(
		store,
		waiting,
		settled,
		price_list,
		currency,
		lines,
		quantity_shops,
		sales,
		packs,
		counts,
		company_codes=company_codes,
		wholesale=wholesale,
	)
	counts.taken_off = _take_off_unlisted(store, set(products), product)
	counts.stopped = _stop_without_working_out(store, worked_out, stopped, gates, product)
	words = _words(counts, problems)
	if product:
		name = frappe.db.get_value(MODEL, product, "product_name") or product
		words = _("Only {0} was worked out: {1}").format(name, words)[:2000]
	_note(store, words, commit)
	return counts


def _take_off_unlisted(store, codes, product=None):
	"""Take out of every sales channel each product that was sent and that the PIM lists on no surface
	of this store any more (only upstream can say yes). The store's product stays, and goes back in its
	channels with its next change once it is listed again. Returns how many were put on the send list."""
	taken = 0
	for key in frappe.get_all(
		CHANGE,
		filters={"external_instance": store, "operation": PRODUCT, "status": ("not in", WITHDRAWN_STATUSES)},
		pluck="business_key",
		distinct=True,
		order_by="business_key",
		limit=0,
	):
		code = key.removeprefix("product:")
		model = frappe.db.get_value(MODEL, {"product_model_code": code}, "name")
		if code in codes or not model or (product and model != product) or _is_listed(store, model):
			continue
		body = frappe.parse_json(_last_change(store, key, "payload") or "{}")
		if not (body.get("product") or {}).get("sales_channels"):
			continue
		body["product"]["sales_channels"] = []
		_send_again(
			store,
			key,
			model,
			body,
			_("Product {0}: no longer listed, out of every sales channel").format(
				body["product"].get("title") or code
			),
		)
		taken += 1
	return taken


def _prices_without_working_out(
	store,
	waiting,
	settled,
	price_list,
	currency,
	lines,
	quantity_shops,
	sales,
	packs,
	counts,
	company_codes=False,
	wholesale=False,
):
	"""Carry today's prices to products the store has whose approval is out of date in the PIM.

	Words and pictures wait for the approval, and a price is ERPNext's: it must not wait with them. What was
	sent last goes again with only its prices worked out anew, as ``product_change`` does: the price
	of one, the quantity steps, a pack's, and when a sale ends. No variant and no sales channel is added;
	with several sellers a shop is taken away where ``sellers.agree`` keeps the product out of it.
	A variant with no price today keeps what it had. Left as it is: a product in no sales channel, one
	that another company sells now, and one that shows a file taken down since."""
	taken_down = None
	for model, rows in waiting.items():
		code = model and frappe.db.get_value(MODEL, model, "product_model_code")
		if not code or code in settled:
			continue
		key = f"product:{code}"
		text = _last_change(store, key, "payload")
		if not text:
			continue
		body = frappe.parse_json(text)
		product, variants = body["product"], body["variants"]
		company = product["metadata"].get("company_name")
		channels = [channel["id"] for channel in product.get("sales_channels") or []]
		if not channels or any(bool(variant.get(SELLERS)) != (lines is not None) for variant in variants):
			continue
		if lines is None and {row.place.company for row in rows} != {company}:
			continue
		if taken_down is None:
			taken_down = addresses_taken_down()
		if any(url in text for url in taken_down):
			continue
		sold = None
		if lines is None:
			for variant in variants:
				item = variant.get("item")
				price = store_price(item, price_list, _units(variant)) if item else None
				variant["today"] = [_price_line(currency, price)] if price else []
		else:
			listed_on = _listed_lines(lines, [row for row in rows if _last_copy(row)], packs).listed_on
			skus = {variant["sku"] for variant in variants}
			sold = offers(lines, {sku: found for sku, found in listed_on.items() if sku in skus})
			open_to, by_currency = agree(sold, channels)
			if not open_to:
				continue
			kept = [channel for channel in channels if channel in open_to]
			counts.shops_differ += len(kept) < len(channels)
			channels = kept
			product["sales_channels"] = [{"id": channel} for channel in channels]
			for variant in variants:
				variant["today"] = _price_lines(by_currency.get(variant["sku"], {}))
		priced = []
		for variant in variants:
			if today := variant.pop("today"):
				variant["prices"] = today
				priced.append(variant)
				if sold is not None:
					variant[SELLERS] = told(
						sold[variant["sku"]], channels, _company_codes(variant) if company_codes else None
					)
		if sold is not None:
			product["metadata"][SELLERS] = variants[0][SELLERS]
		_steps_and_sales(
			priced,
			channels,
			price_list,
			currency,
			company,
			quantity_shops,
			sales,
			counts,
			sold=sold,
			wholesale=wholesale,
		)
		if canonical_json(body) == canonical_json(frappe.parse_json(text)):
			continue
		title = product.get("title") or code
		_send_again(store, key, model, body, _("Product {0}: today's prices").format(title))
		counts.prices_alone += 1


def _last_copy(row):
	"""Put the listing's last prepared copy, out of date as it is, on the row. False when it has none."""
	latest = latest_snapshot(row.listing)
	row.payload = frappe.parse_json(latest.canonical_payload) if latest and latest.canonical_payload else None
	return bool(row.payload)


def _stop_without_working_out(store, worked_out, stopped, gates, product=None):
	"""Carry a stop to products that could not be worked out this time (no price, listed for two
	companies, their approval out of date).

	Such a product keeps what the store has until it can be worked out again, but a stop must not wait
	for a price or an approval. What was sent last goes again with fewer sales channels: none for a
	product in ``stopped``, otherwise without those whose surface the PIM keeps it off. It only ever
	takes channels away. Returns how many were put on the send list."""
	taken = 0
	for key in frappe.get_all(
		CHANGE,
		filters={"external_instance": store, "operation": PRODUCT, "status": ("not in", WITHDRAWN_STATUSES)},
		pluck="business_key",
		distinct=True,
		order_by="business_key",
		limit=0,
	):
		code = key.removeprefix("product:")
		if code in worked_out or not (code in stopped or gates):
			continue
		model = frappe.db.get_value(MODEL, {"product_model_code": code}, "name")
		if not model or (product and model != product):
			continue
		body = frappe.parse_json(_last_change(store, key, "payload") or "{}")
		channels = (body.get("product") or {}).get("sales_channels") or []
		if not channels:
			continue
		if _last_change(store, key, "status") == NEEDS_ATTENTION:
			# The shop refused this copy and would refuse it again: the stop goes with the one it took.
			body = _last_taken(store, key) or body
		left = []
		if code not in stopped:
			items = [variant.get("item") for variant in body.get("variants") or []]
			owners = tuple(sorted({owner for owner in (item_owner(item) for item in items if item) if owner}))
			# A channel whose surface is switched off is not a word about this product: it stays.
			left = [
				channel
				for channel in channels
				if not gates.get(channel["id"])
				or sale_bar(model, gates[channel["id"]], owners=owners) is None
			]
		if len(left) == len(channels):
			continue
		body["product"]["sales_channels"] = left
		title = body["product"].get("title") or code
		_send_again(store, key, model, body, _("Product {0}: stopped by the PIM").format(title))
		taken += 1
	return taken


def _send_again(store, key, model, body, title):
	"""Put a product's changed copy on the send list as its next change."""
	enqueue_change(
		external_instance=store,
		operation=PRODUCT,
		business_key=key,
		payload=body,
		title=title[:140],
		revision=_next_revision(store, key),
		subject_doctype=MODEL,
		subject_name=model,
		store_entity_type="product",
		takes_off_sale=_takes_off_sale(store, key, body),
	)


def carry_delivery_wish(store, product):
	"""A product's delivery wish at this store was written, changed or removed: its last change goes
	again now with the wish as it stands, and takes the place of one that has not gone yet. Returns
	True when a change was listed.

	The first walk of the whole cycle (26 Dec 2026): a product's change was worked out, then its wish
	was written; the change waited for the shop's delivery set-up, went as it was, and the store heard
	of the wish an hourly round later. Now the change that goes carries it.

	Nothing for a store that is not sent products, and nothing for a product that was never worked
	out for this store: the hourly round works it out, with its wish."""
	if not cint(frappe.db.get_value(CONNECTION, store, "send_products")):
		return False
	code = frappe.db.get_value(MODEL, product, "product_model_code")
	payload = _last_change(store, f"product:{code}", "payload") if code else None
	body = frappe.parse_json(payload) if payload else None
	if not body or not isinstance(body.get("product"), dict):
		return False
	metadata = body["product"].setdefault("metadata", {})
	wish = delivery_setup.wish_told(product, store)
	if metadata.get(delivery_setup.WISH_FIELD) == wish:
		return False
	# None takes the word back at a store that has it.
	metadata[delivery_setup.WISH_FIELD] = wish
	_send_again(
		store,
		f"product:{code}",
		product,
		body,
		_("Product {0}: its delivery wish").format(body["product"].get("title") or code),
	)
	return True


def _takes_off_sale(store, key, body):
	"""True when this change takes the product out of a sales channel the store has it in, or may have:
	such a change goes first on the send list."""
	at_store = frappe.db.get_value(
		CHANGE,
		{
			"external_instance": store,
			"operation": PRODUCT,
			"business_key": key,
			"status": ("in", (SENT, SENDING, NOT_CONFIRMED)),
		},
		"payload",
		order_by="revision desc, creation desc",
	)
	if not at_store:
		return False
	return bool(_channels(frappe.parse_json(at_store)) - _channels(body))


def _channels(body):
	return {channel["id"] for channel in (body.get("product") or {}).get("sales_channels") or []}


def _is_listed(store, model):
	"""True while the PIM has an enabled listing of the product on any sales surface of this store.
	A surface switched off, or not named on the connection, still counts: that is not a word about
	this product."""
	surfaces = set(frappe.get_all("PIM Sales Surface", filters={"external_instance": store}, pluck="name"))
	surfaces.update(
		frappe.get_all(
			SURFACE_ROW, filters={"parent": store, "parenttype": CONNECTION}, pluck="sales_surface"
		)
	)
	return bool(
		surfaces
		and frappe.db.exists(
			LISTING,
			{"product_model": model, "enabled": 1, "sales_surface": ("in", sorted(filter(None, surfaces)))},
		)
	)


def _listed_lines(lines, found, with_packs=False):
	"""What ``product_change`` needs to know of the sellers: the lines, and which surfaces list each SKU."""
	listed_on = {}
	singles = singles_of([(line.listing, line.payload) for line in found]) if with_packs else {}
	for line in found:
		identity = line.payload.get("identity") or {}
		pack = None
		if not identity.get("single_unit"):
			pack = pack_of(line.payload, singles)
			if not pack:
				continue
		sku = identity.get("store_sku") or identity.get("sku_code")
		item = (line.payload.get("erp_reference") or {}).get("item_code")
		listed_on.setdefault(sku, (item, set(), pack["units"] if pack else 1))[1].add(line.place.surface)
	return frappe._dict(lines=lines, listed_on=listed_on)


def _where_let_in(found, gates):
	"""The lines of one product to send, and whether it goes in no channel at all.

	The PIM may keep a product off one surface of a company and not off another (the app's, not the
	web store's). Where a channel of the connection answers to the surface it is kept off, that
	channel is closed to it by ``allowed_channels`` and the product goes to the others. Where none
	does, nothing would keep it out of the wrong channel, so it goes in none."""
	open_lines = [line for line in found if not line.barred]
	if len(open_lines) == len(found):
		return found, False
	if open_lines and _each_has_a_line(found, gates):
		return open_lines, False
	return found, True


def _two_companies_words(code, found, gates):
	"""Why a product listed for two companies was left out, and what a person can still do about it."""
	said = _(
		"The product {0} is listed on sales surfaces of two companies; one Medusa product sells for one company."
	).format(code)
	still_sold_by = {line.place.company for line in found if not line.barred}
	if not still_sold_by:
		# Kept off every one of them: it is stopped, and nothing is left for a person to do.
		return said + " " + _("It was left out.")
	if len(still_sold_by) == 1 and not _each_has_a_line(found, gates):
		# Its Not Sold On list already names the other company's surface, and that did not help.
		return (
			said
			+ " "
			+ _(
				"It is on the Not Sold On list for one of them, but no line under Sales Channel for Each Medusa Sales Channel names that surface, so nothing would keep it out of that shop. It was left out: name the surface on the shop's line there."
			)
		)
	return (
		said
		+ " "
		+ _(
			"It was left out: put the surface of one company on the product's Not Sold On list (Where It Is Sold, in the PIM)."
		)
	)


def _each_has_a_line(found, gates):
	"""True when each surface the product is kept off has a channel of the connection that answers to it."""
	kept_off = {line.place.surface for line in found if line.barred}
	return kept_off <= {surface for surface in (gates or {}).values() if surface}


def product_change(
	code,
	place,
	listings,
	price_list,
	currency,
	profile,
	publish,
	counts,
	gates=None,
	model=None,
	barred=False,
	sellers=None,
	with_packs=False,
	with_sizes=False,
	facts=False,
	details=False,
	quantity_shops=(),
	sales=None,
	company_codes=False,
	wholesale=False,
):
	"""What one product's change carries: the product, and each variant it may have. None when none may go.

	``gates`` (from ``channel_gates``) keeps the product out of each channel whose PIM Sales Surface
	the PIM keeps it off; ``model`` is the PIM product's name, for asking the PIM. ``barred``: the
	PIM keeps the product off the company's own surface, so it goes in no channel at all.
	``sellers`` (from ``_listed_lines``): several companies may sell it, so its channels and its price
	in each currency come from who sells it there (``medusa/sellers.py``).
	``quantity_shops``: the channels that charge ERPNext's quantity prices. Medusa keeps those on the
	variant, for every channel, so they follow the price of one only when every channel of the product is one.
	``sales`` (from ``sale_prices.setting_of``): each variant says when its sale ends, or null.
	``company_codes``: each seller is named with its company's own SKU for the item (``company_skus.py``).
	``wholesale``: a last quantity step that ends runs on, and the variant says where wholesale begins.
	``facts``: the product carries its specifications, search words and handling, and with
	``details`` its short description, model, uses, picture words, barcodes and units (``product_facts``)."""
	# In the order they came in for one Store SKU: the surface named first on the connection leads.
	listings = sorted(listings, key=lambda pair: (pair[1].get("identity") or {}).get("store_sku") or "")
	first = listings[0][1]
	content = first.get("content") or {}
	product = first.get("product") or {}
	title = content.get("title") or product.get("product_name") or code
	words = picture_words(model)
	pictures = _pictures(first.get("media") or [], words)
	documents = documents_of(first.get("media"))
	counts.private_pictures += pictures.private
	counts.pictures_not_https += pictures.not_https
	choices = {}
	variants = []
	seen = set()
	barcodes = set()
	if sellers:
		sold = offers(sellers.lines, sellers.listed_on)
		wanted = list(dict.fromkeys(line.channel for line in sellers.lines))
		items = [item for item, _surfaces, _units in sellers.listed_on.values()]
		let_in = [] if barred else allowed_channels(model, wanted, gates, items)
		# Kept out of every shop: its prices still go with the change that takes it out.
		open_to, by_currency = agree(sold, let_in or wanted)
	singles = singles_of(listings) if with_packs else {}
	packs = {}
	for listing, payload in listings:
		identity = payload.get("identity") or {}
		pack = None
		if not identity.get("single_unit"):
			pack = pack_of(payload, singles)
			if not pack:
				counts.packs += 1
				continue
		item = (payload.get("erp_reference") or {}).get("item_code")
		sku = identity.get("store_sku") or identity.get("sku_code")
		if sku in seen:
			# The same item, listed on another surface of the company too: one variant.
			continue
		seen.add(sku)
		if sellers:
			prices = _price_lines(by_currency.get(sku, {}))
		else:
			price = store_price(item, price_list, pack["units"] if pack else 1) if item else None
			prices = [_price_line(currency, price)] if price else []
		if not sku or not prices:
			counts.no_price += 1
			continue
		barcode = gtin_of(item, identity, payload.get("offer") or {}, borrow=False) if details else None
		if barcode in barcodes:
			# Medusa takes a barcode once: the first variant of the Item has it.
			barcode = None
		barcodes.add(barcode)
		options = _variant_choices(payload, choices)
		variants.append(
			{
				"sku": sku,
				"title": _variant_title(payload, title),
				"options": options,
				"prices": prices,
				"item": item,
				"listing": listing,
				"pim_sku": frappe.db.get_value(PIM_SKU, {"sku_code": identity.get("sku_code")}, "name")
				if identity.get("sku_code") and not pack
				else None,
				**_version_pictures(payload, pictures),
				**({"pack": pack} if pack else {}),
				**(
					{"barcode": barcode, "unit": (payload.get("offer") or {}).get("base_uom")}
					if details
					else {}
				),
				**({"package": package} if with_sizes and (package := package_of(payload)) else {}),
			}
		)
		packs[sku] = size_words(payload)
	variants = _with_pack_choice(variants, packs, choices, counts, title)
	if not variants:
		return None
	# Whose goods each variant is, beside the company that sells it (medusa/owners.py).
	owners = item_owners([variant["item"] for variant in variants])
	for variant in variants:
		variant.update(owner_values(owners.get(variant["item"]), place.company, place.company_key))
	if len({variant["owner"] for variant in variants}) > 1:
		counts.two_owners += 1
	if sellers:
		sells_in = [channel for channel in wanted if any(channel in found for found in sold.values())]
		channels = [channel for channel in open_to if channel in let_in]
		counts.shops_differ += bool(len(channels) < len(set(sells_in) & set(let_in)))
		sells_in = [channel for channel in sells_in if channel not in let_in or channel in channels]
	else:
		sells_in = place.channels
		channels = (
			[]
			if barred
			else allowed_channels(model, sells_in, gates, [variant["item"] for variant in variants])
		)
	_steps_and_sales(
		variants,
		channels,
		price_list,
		currency,
		place.company,
		quantity_shops,
		sales,
		counts,
		sold=sold if sellers else None,
		wholesale=wholesale,
	)
	if len(channels) < len(sells_in):
		counts.kept_out += 1
		if not channels:
			counts.kept_out_of_all += 1
	by_channel, more_to_come = _by_channel(model, place.surface, channels, gates, first, words)
	if len(channels) == len(sells_in) and (
		(pictures.waiting and pictures.patient) or (documents.waiting and documents.patient) or more_to_come
	):
		# Its pictures or documents are being copied; the change goes when they are there. A product the PIM keeps
		# out of a channel never waits: it has to leave that channel.
		counts.waiting_pictures += 1
		return None
	if not choices:
		choices = {ONE_CHOICE[0]: [ONE_CHOICE[1]]}
		for variant in variants:
			variant["options"] = {ONE_CHOICE[0]: ONE_CHOICE[1]}
	body = {
		"product": {
			"title": title,
			"subtitle": None,
			"description": content.get("long_description") or content.get("short_description") or None,
			"handle": normalize_slug(content.get("slug") or title) or code.lower(),
			"external_id": code,
			"images": [{"url": url} for url in pictures.urls],
			"thumbnail": pictures.urls[0] if pictures.urls else None,
			"metadata": {
				"company": place.company_key,
				"company_name": place.company,
				"owner": variants[0]["owner"],
				"owner_name": variants[0]["owner_name"],
				"cetech_product": code,
				"cetech_family": product.get("family_code"),
				"cetech_brand": product.get("brand"),
			},
			"sales_channels": [{"id": channel} for channel in channels],
			"shipping_profile_id": profile,
		},
		"options": [{"title": name, "values": values} for name, values in choices.items()],
		"variants": variants,
		"location_id": place.location,
		"status_if_new": "published" if publish else "draft",
	}
	if sellers:
		for variant in variants:
			variant[SELLERS] = told(
				sold.get(variant["sku"], {}), channels, _company_codes(variant) if company_codes else None
			)
		# The product's own: of its first variant. Each variant says its own.
		body["product"]["metadata"][SELLERS] = variants[0][SELLERS]
	if pictures.sizes:
		body["product"]["metadata"][PICTURES] = pictures.sizes
	if documents.documents:
		body["product"]["metadata"][DOCUMENTS] = documents.documents
	if documents.videos:
		body["product"]["metadata"][VIDEOS] = documents.videos
	if by_channel:
		body["product"]["metadata"][BY_CHANNEL] = by_channel
	if details:
		# Without a long text the short one is the description already. Empty, not None, which is never sent.
		short = content.get("short_description") if content.get("long_description") else None
		body["product"]["subtitle"] = short or ""
		body["product"]["metadata"].update({**page_details(first), **related(model)})
		body["product"]["metadata"][PICTURE_WORDS] = (
			{} if pictures.sizes or keeps_pictures(first) else pictures.words
		)
	if facts:
		body["product"]["metadata"].update(
			product_facts(
				[payload for _listing, payload in listings], [listing for listing, _payload in listings]
			)
		)
	unsure = pictures.waiting or (copies.is_on() and pictures.private and not pictures.urls)
	if keeps_pictures(first) or (unsure and not pictures.taken_down):
		# An empty list would take away the pictures the shop has: say nothing about them instead.
		del body["product"]["images"], body["product"]["thumbnail"]
		for variant in variants:
			variant.pop("pictures", None)
	return body


def _units(variant):
	return variant["pack"]["units"] if variant.get("pack") else 1


def _price_line(currency, price):
	return {"currency_code": currency.lower(), "amount": float(price)}


def _price_lines(by_currency):
	"""The price of one in each currency, from ``sellers.agree``."""
	return [_price_line(money, line.price) for money, line in sorted(by_currency.items())]


def _company_codes(variant):
	"""``{Company: its own SKU}`` for one variant's Item. A pack has none: the code stands for one unit."""
	return {} if variant.get("pack") else company_skus.codes_of(variant.get("item"))


def _steps_and_sales(
	variants,
	channels,
	price_list,
	currency,
	company,
	quantity_shops,
	sales,
	counts,
	sold=None,
	wholesale=False,
):
	"""Put on the variants, each with its price of one, what follows from it in these sales channels: the
	quantity steps, and when its sale ends. ``sold`` (from ``sellers.offers``): several companies sell it.
	``wholesale``: a last step that ends runs on, and the variant says where wholesale begins: there, or where
	a second rule in ERPNext lets the last price go on."""
	begins = {}
	if channels and set(channels) <= set(quantity_shops):
		for variant in variants:
			units = _units(variant)
			if sold is not None:
				steps, left_out = steps_of_all(variant["item"], sold[variant["sku"]], channels, units)
			else:
				one = variant["prices"][0]["amount"] / units
				steps, left_out = quantity_steps(variant["item"], one, price_list, currency, company)
			dearer = dearer_for_more(steps)
			if wholesale:
				steps, begins[variant["sku"]] = last_step_runs_on(steps)
				if not begins[variant["sku"]]:
					begins[variant["sku"]] = (
						goes_on_for_all(variant["item"], sold[variant["sku"]], channels, units)
						if sold is not None
						else goes_on_from(variant["item"], one, price_list, currency, company)
					)
			if variant.get("pack"):
				# ERPNext's rules count single units, and Medusa counts packs. Its single unit is counted in the note.
				variant["prices"] = _pack_prices(variant["prices"], steps, units)
				continue
			variant["prices"].extend(steps)
			counts.quantity_prices += bool(steps)
			counts.quantity_rules_left_out += left_out
			counts.quantity_prices_dearer += dearer
	for variant in variants:
		if begins.get(variant["sku"]):
			variant[WHOLESALE_FROM] = begins[variant["sku"]]
		elif WHOLESALE_FROM in variant:
			# It said so when it was sent last, and no longer does: null takes the number back.
			variant[WHOLESALE_FROM] = None
	if sales:
		ends = sale_ends(sales, channels, [variant["sku"] for variant in variants])
		for variant in variants:
			variant[SALE_ENDS] = ends.get(variant["sku"])


def _pack_prices(prices, steps, units):
	"""A pack's price lines in every currency, from the quantity prices of its single unit."""
	found, more = [], []
	for price in prices:
		mine = [step for step in steps if step["currency_code"] == price["currency_code"]]
		amount, of_packs = pack_prices(price["amount"] / units, mine, units)
		found.append({**price, "amount": amount})
		more += of_packs
	return found + more


def _with_pack_choice(variants, words, choices, counts, title):
	"""The variants, each with its Pack size where the product is also sold in packs. A pack whose single
	unit did not go (no price), or that a customer could not tell from another, is left out."""
	kept, told = [], set()
	going = {variant["sku"] for variant in variants if not variant.get("pack")}
	if not any(variant.get("pack") for variant in variants):
		return variants
	for variant in sorted(variants, key=lambda row: (row.get("pack") or {}).get("units", 1)):
		size = words.get(variant["sku"])
		options = {**variant["options"], PACK_CHOICE: size}
		same = tuple(sorted(options.items(), key=str))
		if variant.get("pack") and (variant["pack"]["counted_from"] not in going or not size or same in told):
			counts.packs += 1
			continue
		told.add(same)
		kept.append({**variant, "options": options})
	if any(variant.get("pack") for variant in kept):
		for variant in kept:
			variant["title"] = _with_size(variant["title"], variant["options"][PACK_CHOICE], title)
		choices[PACK_CHOICE] = list(dict.fromkeys(variant["options"][PACK_CHOICE] for variant in kept))
		return kept
	for variant in kept:
		del variant["options"][PACK_CHOICE]
	return kept


def _with_size(name, size, title):
	"""A variant's name with its pack size: it is all a customer sees of it in the basket and on the order."""
	return size if name == title else f"{name}, {size}"


def _place(store, row, locations, setting):
	"""Where one surface's products go at Medusa: the company's location and channels, or why not."""
	surface = frappe.db.get_value(
		"PIM Sales Surface", row.sales_surface, ["name", "external_instance", "enabled"], as_dict=True
	)
	if not surface or surface.external_instance != store:
		return None, _("The sales surface {0} is not one of this store's, so it was left aside.").format(
			row.sales_surface
		)
	if not cint(surface.enabled):
		return None, _("The sales surface {0} is switched off, so it was left aside.").format(surface.name)
	usable = [
		location
		for location in locations.values()
		if not location.problem and location.company == row.company
	]
	if not usable:
		return None, _(
			"No stock location at Medusa names the company {0} with a usable warehouse and cost centre, so the products of {1} were left aside. The shop's administrator sets the location's metadata at Medusa."
		).format(row.company, surface.name)
	location = sorted(usable, key=lambda found: found.id)[0]
	if not location.company_key:
		return None, _(
			"The stock location {0} at Medusa has no short word for its company (its metadata `company`), so the products of {1} were left aside."
		).format(location.name, surface.name)
	channels = sorted(
		channel
		for channel, words in (setting or {}).items()
		if isinstance(words, list) and location.company_key in [str(word).lower() for word in words]
	)
	if not channels:
		return None, _(
			"No sales channel at Medusa sells the company {0} (the store's `channel_companies` metadata), so the products of {1} were left aside."
		).format(location.company_key, surface.name)
	return (
		frappe._dict(
			company=row.company,
			company_key=location.company_key,
			location=location.id,
			channels=channels,
			surface=surface.name,
		),
		None,
	)


def channel_gates(store):
	"""``{Medusa sales channel id: (PIM Sales Surface, or None when it lets nothing in)}`` for each
	line of the connection that names a surface. A channel with no such line is not asked about."""
	gates = {}
	for row in frappe.get_all(
		CHANNEL_ROW,
		filters={"parent": store, "parenttype": CONNECTION},
		fields=["medusa_sales_channel", "sales_surface"],
		order_by="idx asc",
	):
		channel = (row.medusa_sales_channel or "").strip()
		if not channel or not row.sales_surface or channel in gates:
			continue
		surface = frappe.db.get_value(
			"PIM Sales Surface", row.sales_surface, ["name", "external_instance", "enabled"], as_dict=True
		)
		usable = surface and surface.external_instance == store and cint(surface.enabled)
		gates[channel] = surface.name if usable else None
	return gates


def _quantity_shops(store):
	"""The Medusa sales channels whose line on the connection has Quantity Prices ticked. A channel with
	two lines counts by its first, as everywhere."""
	first = {}
	for row in frappe.get_all(
		CHANNEL_ROW,
		filters={"parent": store, "parenttype": CONNECTION},
		fields=["medusa_sales_channel", "quantity_prices"],
		order_by="idx asc",
	):
		first.setdefault((row.medusa_sales_channel or "").strip(), cint(row.quantity_prices))
	return {channel for channel, ticked in first.items() if channel and ticked}


def allowed_channels(model, channels, gates, items=()):
	"""The channels of ``channels`` the PIM lets this product into, in their order."""
	if not gates:
		return list(channels)
	owners = tuple(sorted({owner for owner in (item_owner(item) for item in items if item) if owner}))
	kept = []
	for channel in channels:
		if channel not in gates:
			kept.append(channel)
		elif gates[channel] and model and sale_bar(model, gates[channel], owners=owners) is None:
			kept.append(channel)
	return kept


def _barred_copy(listing, surface):
	"""The listing's last prepared copy, when it is out of date only because the PIM now keeps its
	product off this surface (so the store's product can be taken out of every channel); else None."""
	row = frappe.db.get_value(LISTING, listing, ["product_model", "item_code"], as_dict=True)
	if not row or not row.product_model:
		return None
	owner = item_owner(row.item_code)
	if sale_bar(row.product_model, surface, owners=(owner,) if owner else ()) is None:
		return None
	latest = latest_snapshot(listing)
	if not latest or not latest.canonical_payload:
		return None
	return frappe.parse_json(latest.canonical_payload)


def _sealed(listing):
	"""The listing's prepared copy, when it is current. None when it has none or it is out of date."""
	latest = latest_snapshot(listing)
	if not latest or not latest.canonical_payload:
		return None
	try:
		if not snapshot_is_current(latest):
			return None
	except frappe.PermissionError:
		return None
	return frappe.parse_json(latest.canonical_payload)


def _variant_choices(payload, choices):
	"""The variant's choices as Medusa takes them ({name: value}), noting each value on the product."""
	found = {}
	for value in ((payload.get("variant") or {}).get("values") or [])[:MOST_CHOICES]:
		name = str(value.get("attribute_name") or value.get("attribute_code") or "").strip()
		shown = value.get("option_label") or _number(value.get("value"))
		if value.get("unit_symbol") and shown is not None and not value.get("option_label"):
			shown = f"{shown} {value['unit_symbol']}"
		shown = str(shown if shown is not None else "").strip()
		if not name or not shown:
			continue
		values = choices.setdefault(name, [])
		if shown not in values and len(values) < MOST_VALUES:
			values.append(shown)
		found[name] = shown
	return found


def _number(value):
	"""4.0 as 4, 2.50 as 2.5; anything else as it is."""
	if isinstance(value, float | int) and not isinstance(value, bool):
		return f"{value:g}"
	try:
		number = float(value)
	except TypeError, ValueError:
		return value
	return f"{number:g}" if str(value).replace(".", "", 1).isdigit() else value


def _variant_title(payload, title):
	variant = payload.get("variant") or {}
	if variant.get("label"):
		return variant["label"]
	values = [
		str(value.get("option_label") or value.get("value") or "") for value in variant.get("values") or []
	]
	values = [value for value in values if value.strip()]
	return " / ".join(values) or title


def _by_channel(model, surface, channels, gates, sealed, words):
	"""What each sales channel shows where the PIM chose otherwise for its surface than for ``surface``,
	and whether a new picture of one of them is still being copied.

	One Medusa product stands in several storefronts and has one list of pictures, so the storefront's
	own set goes in the product's metadata, and the storefront reads it by its sales channel. A
	storefront that does not read it yet shows the product's own list."""
	found, more_to_come = {}, False
	for channel in channels:
		other = (gates or {}).get(channel)
		if not other or other == surface:
			continue
		chosen = media_of(model, other)
		if not chosen:
			continue
		sets = {}
		if not keeps_pictures({"media_choice": chosen}):
			pictures = _pictures(chosen["media"], words)
			more_to_come = more_to_come or bool(pictures.waiting and pictures.patient)
			sets[PICTURES] = pictures.sizes or [{"url": url} for url in pictures.urls]
			if _codes(chosen["media"], True) == _codes(sealed.get("media"), True) or not sets[PICTURES]:
				del sets[PICTURES]
		if not keeps_documents({"media_choice": chosen}) and _codes(chosen["media"], False) != _codes(
			sealed.get("media"), False
		):
			files = documents_of(chosen["media"])
			more_to_come = more_to_come or bool(files.waiting and files.patient)
			sets[DOCUMENTS], sets[VIDEOS] = files.documents, files.videos
		if sets:
			found[channel] = sets
	return found, more_to_come


def _codes(media, pictures):
	"""The files of one kind in the order a shop shows them, to compare two sets."""
	return [
		row.get("asset_code")
		for row in _main_first(media or [])
		if (row.get("asset_kind") == "Image") == pictures
	]


def _main_first(media):
	"""The main picture before the others; the rest in the PIM's order."""
	return sorted(media, key=lambda row: row.get("media_role") != MAIN_PICTURE)


def _pictures(media, words=None):
	"""The product's pictures, the main one first and then in the PIM's order: ``urls`` that stay;
	``sizes``, what the public picture store holds of each; how many were ``private``; how many have an address that is
	``not_https``, which a shop's pages do not show; and whether one is ``waiting`` for its copy, and
	is new enough to wait for (``patient``); and whether one was ``taken_down``, so that the shop has to
	let go of it. ``words`` describes pictures, by their code."""
	urls, sizes, private, not_https, waiting, patient = [], [], 0, 0, False, False
	taken_down = False
	by_code, told = {}, {}
	for row in _main_first(media):
		if row.get("asset_kind") != "Image":
			continue
		url = None
		copy = copies.copy_of(row)
		if copy and copy.state == copies.READY:
			url = copy.sizes[-1]["url"]
			by_code[row.get("asset_code")] = url
			if url not in urls:
				urls.append(url)
				picture = {"url": url, "jpeg": copy.url, "sizes": copy.sizes, "kind": row.get("media_role")}
				if alt := (words or {}).get(row.get("asset_code")):
					picture["alt"] = alt
				sizes.append(picture)
			continue
		if copy and copy.state == copies.WAITING:
			waiting = True
			patient = patient or copy.patient
			continue
		if copy and copy.state == copies.TAKEN_DOWN:
			taken_down = True
			continue
		if row.get("external_url"):
			url = str(row["external_url"]).strip()
		elif row.get("file"):
			found = frappe.db.get_value("File", row["file"], ["file_url", "is_private"], as_dict=True)
			if not found or cint(found.is_private) or not str(found.file_url or "").startswith("/files/"):
				private += 1
				continue
			url = get_url(found.file_url)
		if url and url.startswith("https://"):
			by_code[row.get("asset_code")] = url
			if alt := (words or {}).get(row.get("asset_code")):
				told.setdefault(url, alt)
		if url and url.startswith("https://") and url not in urls:
			urls.append(url)
		elif url and url not in urls:
			not_https += 1
	return frappe._dict(
		urls=urls,
		by_code=by_code,
		words=told,
		sizes=sizes,
		private=private,
		not_https=not_https,
		waiting=waiting,
		patient=patient,
		taken_down=taken_down,
	)


def _version_pictures(payload, pictures):
	"""The addresses of the pictures that show this variant, or nothing while the PIM does not say."""
	if not said(payload):
		return {}
	urls = [pictures.by_code[code] for code in of_version(payload) if code in pictures.by_code]
	return {"pictures": list(dict.fromkeys(urls))}


def _default_profile(profiles):
	for profile in profiles or []:
		if profile.get("type") == "default":
			return profile.get("id")
	return (profiles or [{}])[0].get("id") if profiles else None


def _local_texts(model, surface, country=None):
	"""The PIM's approved words of a product for places, and for this surface alone. ``country``
	(from ``shop_words.setting_of``): only that country's places, or None for every place."""
	return [
		{field: row[field] for field in shop_words.ROW}
		for row in shop_words.approved(model, surface, country)
	]


def _sent_field(store, key, field):
	"""True when the last change put on the send list for this product carried the metadata field."""
	payload = _last_change(store, key, "payload")
	return bool(payload) and f'"{field}"' in payload


def _last_digest(store, key):
	return _last_change(store, key, "payload_hash")


def _last_change(store, key, field):
	return frappe.db.get_value(
		CHANGE,
		{
			"external_instance": store,
			"operation": PRODUCT,
			"business_key": key,
			"status": ("not in", WITHDRAWN_STATUSES),
		},
		field,
		order_by="revision desc, creation desc",
	)


def _last_taken(store, key):
	"""The last copy of this product that the shop took, or None."""
	payload = frappe.db.get_value(
		CHANGE,
		{"external_instance": store, "operation": PRODUCT, "business_key": key, "status": SENT},
		"payload",
		order_by="revision desc, creation desc",
	)
	return frappe.parse_json(payload) if payload else None


def _next_revision(store, key):
	newest = frappe.db.sql(
		f"""select max(revision) from `tab{CHANGE}`
		where external_instance = %s and operation = %s and business_key = %s""",
		(store, PRODUCT, key),
	)[0][0]
	return int(newest or 0) + 1


def _words(counts, problems):
	text = _(
		"{0}; {1} put on the send list; {2} unchanged. Left out: {3} not prepared or out of date in the PIM, {4} with no price, {5} packs of several units, {6} private pictures."
	).format(
		in_words(counts.products, _("1 product"), _("{0} products")),
		in_words(counts.listed, _("1 change"), _("{0} changes")),
		counts.unchanged,
		counts.not_current,
		counts.no_price,
		counts.packs,
		counts.private_pictures,
	)
	if counts.waiting_pictures:
		text += " " + in_words(
			counts.waiting_pictures,
			_("1 product waits for its pictures to be copied to the picture store, and goes after that."),
			_("{0} products wait for their pictures to be copied to the picture store, and go after that."),
		)
	if counts.pictures_not_https:
		text += " " + in_words(
			counts.pictures_not_https,
			_("1 picture was left out because its web address does not start with https."),
			_("{0} pictures were left out because their web addresses do not start with https."),
		)
		if not get_url().startswith("https://"):
			text += " " + _(
				"This site does not know its own https address: ask the person who looks after the server to set host_name in the site's settings, then send the product again."
			)
	if counts.two_owners:
		text += " " + in_words(
			counts.two_owners,
			_(
				"1 product holds the goods of more than one business: each variant names its own owner, and the product names the first variant's."
			),
			_(
				"{0} products hold the goods of more than one business: each variant names its own owner, and the product names the first variant's."
			),
		)
	if counts.stock_not_linked:
		text += " " + in_words(
			counts.stock_not_linked,
			_(
				"1 product cannot be bought in a shop that lists it, because the shop is not linked to the stock location that shows its stock. List it as well on the sales surface of a company whose location is linked to the shop, and put that surface higher under Which Company Each Sales Surface Sells For."
			),
			_(
				"{0} products cannot be bought in a shop that lists them, because the shop is not linked to the stock location that shows their stock. List them as well on the sales surface of a company whose location is linked to the shop, and put that surface higher under Which Company Each Sales Surface Sells For."
			),
		)
	if counts.shops_differ:
		text += " " + in_words(
			counts.shops_differ,
			_(
				"1 product was kept out of a shop, because two companies ask different prices for it in one currency, or nobody sells it there in a currency it has a price in. Make the prices the same on both price lists, or add the missing price or line under Who Sells in Each Shop."
			),
			_(
				"{0} products were kept out of a shop, because two companies ask different prices for them in one currency, or nobody sells them there in a currency they have a price in. Make the prices the same on both price lists, or add the missing price or line under Who Sells in Each Shop."
			),
		)
	if counts.quantity_prices:
		text += " " + in_words(
			counts.quantity_prices,
			_("1 item has quantity prices."),
			_("{0} items have quantity prices."),
		)
	if counts.quantity_rules_left_out:
		text += " " + in_words(
			counts.quantity_rules_left_out,
			_("1 Pricing Rule was left out because the store cannot charge it the same way."),
			_("{0} Pricing Rules were left out because the store cannot charge them the same way."),
		)
		text += " " + _(
			"Check that each names the store's price list, its currency and the item's own unit, asks for nothing but a quantity, is below the price of one, and does not start where another one does."
		)
	if counts.quantity_prices_dearer:
		text += " " + in_words(
			counts.quantity_prices_dearer,
			_(
				"1 item costs more for each piece at a higher quantity than at a lower one: a Pricing Rule that starts at a lower quantity holds again where a later one ends. Give the earlier rule a Max Qty just below where the next one starts."
			),
			_(
				"{0} items cost more for each piece at a higher quantity than at a lower one: a Pricing Rule that starts at a lower quantity holds again where a later one ends. Give the earlier rule a Max Qty just below where the next one starts."
			),
		)
	if counts.words_without_shop:
		text += " " + in_words(
			counts.words_without_shop,
			_(
				"1 product has words for one shop alone whose sales surface no line under Sales Channel for Each Medusa Sales Channel names, so no shop is told to show them. Choose that surface on the shop's line."
			),
			_(
				"{0} products have words for one shop alone whose sales surface no line under Sales Channel for Each Medusa Sales Channel names, so no shop is told to show them. Choose that surface on the shop's line."
			),
		)
	if counts.kept_out:
		text += " " + _(
			"The PIM kept {0} out of one or more sales channels ({1} out of every one): see Where It Is Sold on the product, or the sales surface's list of businesses."
		).format(
			in_words(counts.kept_out, _("1 product"), _("{0} products")),
			counts.kept_out_of_all,
		)
	if counts.taken_off:
		text += " " + in_words(
			counts.taken_off,
			_("1 product that the PIM no longer lists for this store is taken out of every sales channel."),
			_(
				"{0} products that the PIM no longer lists for this store are taken out of every sales channel."
			),
		)
	if counts.stopped:
		text += " " + in_words(
			counts.stopped,
			_("1 product that has no price or waits for approval was stopped in the PIM, and is taken out."),
			_(
				"{0} products that have no price or wait for approval were stopped in the PIM, and are taken out."
			),
		)
	if counts.prices_alone:
		text += " " + in_words(
			counts.prices_alone,
			_(
				"1 product that waits for approval in the PIM goes with today's prices from ERPNext; its words and pictures stay as they were last sent."
			),
			_(
				"{0} products that wait for approval in the PIM go with today's prices from ERPNext; their words and pictures stay as they were last sent."
			),
		)
	if problems:
		text += " " + " ".join(problems)
	return text[:2000]


def take_back_when_unticked(connection):
	"""Store Connection, on save: unticking Send Products takes back every product change still waiting."""
	if connection.get("send_products") or not connection.has_value_changed("send_products"):
		return 0
	if connection.get_doc_before_save() is None:
		return 0
	from cetech_commerce_bridge.woocommerce.prices import take_back

	return take_back(
		connection.external_instance,
		PRODUCT,
		note=_(
			"Taken back: Send Products to This Store was unticked on the Store Connection before this change went to the store."
		),
		ends_too=True,
	)


def _note(store, text, commit):
	frappe.db.set_value(
		CONNECTION,
		store,
		{"last_products_on": now_datetime(), "last_products_note": text},
		update_modified=False,
	)
	if commit:
		frappe.db.commit()


def _check_manager():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
