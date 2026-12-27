# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Several companies selling the same product at one Medusa store.

Frank, 24 Dec 2026: CETECH Ghana sells its goods itself, on Matlao and in its own shop, and also
through Consolidated Businesses and Intl Buyers Company; Consolidated Businesses sells in cedis and
Intl Buyers Company in US dollars, to a customer anywhere. So one product may have several sellers,
in one shop too (CETECH-ERPNext ADR-0014).

Off until **Several Companies May Sell the Same Product** is ticked on the Store Connection. While
it is off, a product listed for two companies is left out, and nothing here is asked.

**Who sells.** Each line of **Who Sells in Each Shop** says: in this Medusa sales channel, this
company sells what is listed on this PIM Sales Surface, at the prices of this price list. The price
list's currency is the currency the line sells in. For one item, in one shop, in one currency, the
seller is the first line, from the top, whose surface lists the item and whose list has a price for
it. The customer's country is never asked. So a company's own surface, put above the shop company's,
means: what is listed there it sells itself, and the shop company sells the rest.

**One price in each currency.** A Medusa variant has one price in a currency, the same in every
sales channel. Where the sellers of two shops differ on it, the line nearest the top keeps its
price, and the product is kept out of the other shop, never sold there at the wrong price. It is
also kept out of a shop where nobody sells it in a currency it has a price in, because a customer
could pay there and nobody would be the seller. Quantity prices go only where every seller in that
currency has the same ones.

**What the store is told.** ``metadata.cetech_sellers`` on the product and on each variant:
``{sales channel id: {currency: {"company": short word, "company_name": Company}}}``. With **Send
Each Company's SKU** ticked (off), a seller whose company has its own SKU for the item in the PIM
carries it as ``sku`` too (PIM D73, ``company_skus.py``).

**Orders** (``medusa/orders.py``). A line's seller is read from its variant's ``cetech_sellers``,
by the order's sales channel and currency: what the shop showed the customer. Medusa's stock
location no longer says who sells. Once an order is kept, its lines stay with their companies,
whatever is changed later. The seller's own stock location gives the draft its warehouse, cost
centre and accounts; the location that holds the stock is kept beside it, for the fulfilment.

**One stock count** (``medusa/stock.py``). The goods are the same goods whoever sells them, and
Medusa adds up the levels of every location a shop may sell from. So one location shows the figure:
what all the companies that sell the item have free together. At any other location an item is given
only what Medusa already holds there for its orders, so nothing more can be sold from it.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.medusa.client import CONNECTION, StoreRefused
from cetech_commerce_bridge.medusa.quantity_prices import goes_on_from, quantity_steps
from cetech_commerce_bridge.woocommerce.prices import store_price
from cetech_commerce_bridge.woocommerce.stock import on_shelf

SWITCH = "several_sellers"
SKU_SWITCH = "send_company_skus"
SELLER_ROW = "Bridge Medusa Seller"
SURFACE_ROW = "Bridge Medusa Surface"
LISTING = "PIM Listing"
ORDER = "Bridge Store Order"
# The product's and the variant's metadata field.
SELLERS = "cetech_sellers"


def is_on(store):
	return bool(cint(frappe.db.get_value(CONNECTION, store, SWITCH)))


def seller_lines(store):
	"""The lines of Who Sells in Each Shop, from the top, with each one's currency."""
	rows = frappe.get_all(
		SELLER_ROW,
		filters={"parent": store, "parenttype": CONNECTION},
		fields=["medusa_sales_channel as channel", "company", "sales_surface as surface", "price_list"],
		order_by="idx",
	)
	for row in rows:
		row.channel = (row.channel or "").strip()
		row.currency = (frappe.db.get_value("Price List", row.price_list, "currency") or "").upper()
	return rows


def check_sellers(connection):
	"""Store Connection, on save: what the lines must hold before the switch may be on."""
	rows = connection.get("medusa_sellers") or []
	seen = set()
	surfaces = {row.sales_surface for row in connection.get("medusa_surfaces") or []}
	for row in rows:
		row.medusa_sales_channel = (row.medusa_sales_channel or "").strip()
		key = (row.medusa_sales_channel, row.company, row.sales_surface, row.price_list)
		if key in seen:
			frappe.throw(
				_("Who Sells in Each Shop has the same line twice (line {0}). Keep one.").format(row.idx),
				frappe.ValidationError,
			)
		seen.add(key)
		if not frappe.db.get_value("Price List", row.price_list, "selling"):
			frappe.throw(
				_("{0} is not a selling price list. Choose one used for selling.").format(row.price_list),
				frappe.ValidationError,
			)
		if row.sales_surface not in surfaces:
			frappe.throw(
				_(
					"Line {0} of Who Sells in Each Shop names the sales surface {1}, which is not under Which Company Each Sales Surface Sells For. Add it there first."
				).format(row.idx, row.sales_surface),
				frappe.ValidationError,
			)
	if not cint(connection.get(SWITCH)):
		return
	if connection.store_kind != "medusa":
		frappe.throw(
			_("Several Companies May Sell the Same Product is for a Medusa store only. Untick it."),
			frappe.ValidationError,
		)
	named = {(row.sales_surface, row.company) for row in rows}
	for surface in connection.get("medusa_surfaces") or []:
		if (surface.sales_surface, surface.company) not in named:
			frappe.throw(
				_(
					"Who Sells in Each Shop has no line for {0} selling what is listed on {1}. Add one, or untick Several Companies May Sell the Same Product."
				).format(surface.company, surface.sales_surface),
				frappe.ValidationError,
			)
	if not rows:
		frappe.throw(
			_("Fill in Who Sells in Each Shop first, or untick Several Companies May Sell the Same Product."),
			frappe.ValidationError,
		)


# Products
# --------


def usable_lines(store, locations, setting):
	"""(the lines whose company can sell at the store, why each other one was left aside)."""
	usable, problems = [], []
	for row in seller_lines(store):
		location = location_of(row.company, locations)
		if not location:
			problems.append(
				_(
					"No stock location at Medusa names the company {0} with a short word, a usable warehouse and a cost centre, so {0} sells nothing in {1}."
				).format(row.company, row.channel)
			)
			continue
		words = (setting or {}).get(row.channel)
		if not isinstance(words, list) or location.company_key not in [str(word).lower() for word in words]:
			problems.append(
				_(
					"The sales channel {0} at Medusa does not list the company {1} (the store's `channel_companies` metadata), so {2} sells nothing there."
				).format(row.channel, location.company_key, row.company)
			)
			continue
		usable.append(frappe._dict(row, company_key=location.company_key))
	return usable, list(dict.fromkeys(problems))


def location_of(company, locations):
	"""The company's usable stock location with a short word, the same one each time; or None."""
	found = [
		location
		for location in locations.values()
		if company and location.company == company and not location.problem and location.company_key
	]
	return sorted(found, key=lambda location: location.id)[0] if found else None


def offers(lines, listed_on):
	"""Who sells each item where: ``{sku: {channel: {currency: line with its price}}}``.

	``listed_on``: ``{sku: (Item, {the surfaces that list it}, how many units it holds)}``."""
	found = {}
	for sku, (item, surfaces, units) in listed_on.items():
		prices = {}
		mine = found.setdefault(sku, {})
		for rank, line in enumerate(lines):
			if line.surface not in surfaces or not item:
				continue
			if line.currency in mine.get(line.channel, {}):
				continue
			if line.price_list not in prices:
				prices[line.price_list] = store_price(item, line.price_list, units)
			if price := prices[line.price_list]:
				mine.setdefault(line.channel, {})[line.currency] = frappe._dict(line, price=price, rank=rank)
	return found


def agree(found, channels):
	"""(the channels of ``channels`` the product can be sold in, ``{sku: {currency: line}}`` for its prices).

	Takes out, one at a time and the one furthest down the lines first, each channel whose seller
	asks another price than the line nearest the top, or that has no seller in a currency the item
	has a price in."""
	rank = {}
	for by_channel in found.values():
		for channel, by_currency in by_channel.items():
			first = min(line.rank for line in by_currency.values())
			rank[channel] = min(first, rank.get(channel, first))
	kept = sorted((channel for channel in channels if channel in rank), key=rank.get)
	while True:
		prices = {sku: _prices(by_channel, kept) for sku, by_channel in found.items()}
		wrong = [
			channel
			for channel in kept
			if any(
				(mine := found[sku].get(channel, {}).get(currency)) is None or mine.price != line.price
				for sku, by_currency in prices.items()
				for currency, line in by_currency.items()
			)
		]
		if not wrong:
			return kept, prices
		kept.remove(wrong[-1])


def _prices(by_channel, channels):
	first = {}
	for channel in channels:
		for currency, line in by_channel.get(channel, {}).items():
			if currency not in first or line.rank < first[currency].rank:
				first[currency] = line
	return first


def steps_of_all(item, by_channel, channels, units=1):
	"""``(steps, left out)``: the quantity prices of one item (``medusa/quantity_prices.py``) in every
	currency. A step holds in every shop, like the price itself, so those of a currency go only when
	all its sellers have the same; otherwise none do, and they are counted as left out.

	The steps are those of one unit; ``units``: how many the prices in ``by_channel`` are for."""
	asked, steps, left_out = {}, [], 0
	for channel in channels:
		for currency, line in by_channel.get(channel, {}).items():
			seller = (line.company, line.price_list)
			if seller not in asked.setdefault(currency, {}):
				asked[currency][seller] = quantity_steps(
					item, flt(line.price) / units, line.price_list, currency, line.company
				)
	for _currency, answers in sorted(asked.items()):
		found = [answer[0] for answer in answers.values()]
		left_out += sum(answer[1] for answer in answers.values())
		if all(answer == found[0] for answer in found):
			steps += found[0]
		else:
			left_out += max(len(answer) for answer in found)
	return steps, left_out


def goes_on_for_all(item, by_channel, channels, units=1):
	"""Where the last bulk price goes on (``quantity_prices.goes_on_from``), when it is the same quantity
	for every seller and currency; else None, since one number has to be true of all."""
	starts = {
		goes_on_from(item, flt(line.price) / units, line.price_list, currency, line.company)
		for channel in channels
		for currency, line in by_channel.get(channel, {}).items()
	}
	return starts.pop() if len(starts) == 1 else None


def told(by_channel, channels, skus=None):
	"""What the store is told of who sells one item: the metadata's form.

	``skus`` (from ``company_skus.codes_of``, only with Send Each Company's SKU ticked):
	``{Company: its own SKU for the item}``; a seller whose company has one carries it as ``sku``."""
	return {
		channel: {
			currency.lower(): {
				"company": line.company_key,
				"company_name": line.company,
				**({"sku": skus[line.company]} if skus and skus.get(line.company) else {}),
			}
			for currency, line in sorted(by_channel[channel].items())
		}
		for channel in sorted(channels)
		if channel in by_channel
	}


def skus_are_sent(store):
	return bool(cint(frappe.db.get_value(CONNECTION, store, SKU_SWITCH)))


# Orders
# ------


def kept_sellers(store, order_id):
	"""``{Medusa line id: Company}`` of an order already kept, so that reading it again never moves a line.

	With the switch off, only the parts whose seller was found here: any other is read as before."""
	kept = {}
	on = None
	for part in frappe.get_all(
		ORDER,
		filters={"external_instance": store, "store_order_id": str(order_id or "")},
		fields=["order_company", "store_record"],
	):
		if not part.order_company:
			continue
		record = frappe.parse_json(part.store_record or "{}")
		if not (record.get("cetech_part") or {}).get("by_seller"):
			on = is_on(store) if on is None else on
			if not on:
				continue
		for line in record.get("items") or []:
			kept[line.get("id")] = part.order_company
	return kept


class LineSellers:
	"""Who sells each line of one order: from what the store was told of its variant."""

	def __init__(self, client, store, record, locations):
		self.client = client
		self.kept = kept_sellers(store, record.get("id"))
		self.on = is_on(store)
		self.channel = str(record.get("sales_channel_id") or "")
		self.currency = str(record.get("currency_code") or "").lower()
		self.by_word = {}
		for location in sorted(locations.values(), key=lambda location: location.id or ""):
			if not location.problem and location.company_key:
				self.by_word.setdefault(location.company_key, location.company)
		self.products = {}

	def of(self, line):
		"""(Company or None, why the seller cannot be told or None). (None, None): as before, by location."""
		if line.get("id") in self.kept:
			return self.kept[line.get("id")], None
		if not self.on:
			return None, None
		try:
			told_sellers = self._told(line)
		except StoreRefused, ValueError:
			return None, _(
				"The store no longer shows the product of the line {0}, so who sold it cannot be told. Make its Sales Order by hand, then press Dealt With by Hand."
			).format(line.get("title") or line.get("id"))
		if told_sellers is None:
			# Not sent since several sellers may sell it: the location still says who sells.
			return None, None
		seller = (told_sellers.get(self.channel) or {}).get(self.currency) or {}
		word = str(seller.get("company") or "").strip().lower()
		title = line.get("title") or line.get("id")
		company = self.by_word.get(word)
		if not company:
			return None, _(
				"Nobody is named to sell the line {0} in {1} in the sales channel this order was placed in. Choose who sells it, make its Sales Order by hand, then press Dealt With by Hand."
			).format(title, self.currency.upper() or "-")
		shown = (line.get("metadata") or {}).get("cetech_seller")
		# The company's short word, or the same {"company", "company_name"} as on the variant.
		shown = str((shown.get("company") if isinstance(shown, dict) else shown) or "").strip().lower()
		if shown and shown != word:
			return company, _(
				"The shop showed the customer the seller {0} for the line {1}, but {2} sells it there. Check who sold it before a Sales Order is made."
			).format(shown, title, company)
		return company, None

	def _told(self, line):
		product_id = line.get("product_id")
		if not product_id:
			return None
		if product_id not in self.products:
			product = self.client.product(product_id)
			on_sale_here = self.channel in {row.get("id") for row in product.get("sales_channels") or []}
			self.products[product_id] = found = {}
			for variant in product.get("variants") or []:
				sellers = (variant.get("metadata") or {}).get(SELLERS)
				if sellers == {} and on_sale_here:
					# The sellers were taken back and the shop still sells it: as before. Once it is
					# out of the shop too, {} names nobody, and a person decides.
					sellers = None
				found[str(variant.get("sku") or "").strip()] = sellers
		return self.products[product_id].get(str(line.get("variant_sku") or "").strip())


def price_list_of(store, channel, currency, company):
	"""The price list this company sells from in this shop and currency, or None."""
	if not is_on(store):
		return None
	for line in seller_lines(store):
		if (line.channel, line.currency, line.company) == (
			str(channel or ""),
			str(currency or "").upper(),
			company,
		):
			return line.price_list
	return None


# One stock count
# ---------------


def companies_of(store, items):
	"""``{Item: [the companies that sell it at this store]}``, in the order of the connection's surfaces."""
	items = sorted({item for item in items if item})
	if not items or not is_on(store):
		return {}
	order = [
		(row.sales_surface, row.company)
		for row in frappe.get_all(
			SURFACE_ROW,
			filters={"parent": store, "parenttype": CONNECTION},
			fields=["sales_surface", "company"],
			order_by="idx",
		)
	]
	# The surfaces' own companies come first: the first of them is where the stock level is made.
	order += [(line.surface, line.company) for line in seller_lines(store)]
	listed = defaultdict(set)
	for row in frappe.get_all(
		LISTING,
		filters={
			"enabled": 1,
			"item_code": ("in", items),
			"sales_surface": ("in", sorted({surface for surface, _company in order}) or [""]),
		},
		fields=["item_code", "sales_surface"],
		limit=0,
	):
		listed[row.item_code].add(row.sales_surface)
	return {
		item: list(dict.fromkeys(company for surface, company in order if surface in surfaces))
		for item, surfaces in listed.items()
	}


def shared_stock(companies, locations, levels):
	"""(the warehouses the item's figure counts, the id of the one location that shows it).

	``levels``: the ids of the locations where Medusa has a level for it. (None, None) when no
	company that sells it has a usable location."""
	places = [place for company in companies if (place := location_of(company, locations))]
	if not places:
		return None, None
	usable = [place.id for place in places if place.id in levels]
	return sorted({place.warehouse for place in places}), (usable[0] if usable else None)


def between_sellers(warehouses, items):
	"""``{Item: units}`` that submitted Sales Orders reserve in these warehouses for another of their companies.

	When one company supplies another's order, the same units are reserved twice: once for the
	customer, once for the company that sells to the customer. Together they are one sale."""
	return _supplied(warehouses, items, warehouses)


def _supplied(warehouses, items, buyers):
	"""{Item: units still to deliver} on submitted Sales Orders from ``warehouses`` to the companies of ``buyers``."""
	companies = frappe.get_all("Warehouse", filters={"name": ("in", list(buyers))}, pluck="company")
	items = {item for item in items if item}
	if not companies or not items or not warehouses:
		return {}
	rows = frappe.db.sql(
		"""select item.item_code,
			sum(greatest(item.qty - ifnull(item.delivered_qty, 0), 0) * ifnull(item.conversion_factor, 1))
		from `tabSales Order Item` item
		join `tabSales Order` sales_order on sales_order.name = item.parent
		join `tabCustomer` customer on customer.name = sales_order.customer
		where sales_order.docstatus = 1 and sales_order.status not in ('Closed', 'Completed')
			and customer.is_internal_customer = 1 and customer.represents_company in %(companies)s
			and item.item_code in %(items)s and item.warehouse in %(warehouses)s
			and ifnull(item.delivered_by_supplier, 0) = 0
		group by item.item_code""",
		{"companies": tuple(set(companies)), "items": tuple(items), "warehouses": tuple(warehouses)},
	)
	return {item: flt(units) for item, units in rows}


def owed_elsewhere(warehouses, items, count_open):
	"""``{Item: units}`` of these warehouses already sold by another company that sells the same item.

	A sale by Consolidated Businesses of goods that stand with CETECH Ghana is reserved in
	Consolidated Businesses' warehouse, which is short of them. Every shop that sells from CETECH
	Ghana's warehouse, a WooCommerce one too, has to leave them out. Units already on a submitted
	order from here to that company are in this warehouse's own reserved figure.

	``count_open(warehouses, items)``: the units sold and not yet booked there."""
	owed = defaultdict(float)
	asked = set(warehouses or ())
	for store in frappe.get_all(CONNECTION, filters={SWITCH: 1}, pluck="name"):
		groups = defaultdict(set)
		for item, companies in companies_of(store, items).items():
			if len(companies) < 2:
				continue
			pool = _warehouses_of(store, companies)
			others = frozenset(pool - asked)
			if others and pool & asked:
				groups[others].add(item)
		for others, group in groups.items():
			free = on_shelf(others, group)
			opened = count_open(list(others), group)
			inside = between_sellers(others, group)
			supplied = _supplied(asked, group, others)
			for item in group:
				short = opened.get(item, 0) - free.get(item, 0) - inside.get(item, 0) - supplied.get(item, 0)
				if short > 0:
					# Two stores may sell the same goods: the same shortage is counted once.
					owed[item] = max(owed[item], short)
	return owed


def keep_warehouses(store, locations):
	"""Note each company's warehouse at this store, as its stock location says, for the other shops' figures."""
	found = {}
	for row in seller_lines(store):
		if location := location_of(row.company, locations):
			found[row.company] = location.warehouse
	for name, company, warehouse in frappe.get_all(
		SELLER_ROW,
		filters={"parent": store, "parenttype": CONNECTION},
		fields=["name", "company", "warehouse"],
		as_list=True,
	):
		if company in found and found[company] != warehouse:
			frappe.db.set_value(SELLER_ROW, name, "warehouse", found[company], update_modified=False)


def _warehouses_of(store, companies):
	return set(
		frappe.get_all(
			SELLER_ROW,
			filters={
				"parent": store,
				"parenttype": CONNECTION,
				"company": ("in", companies),
				"warehouse": ("is", "set"),
			},
			pluck="warehouse",
		)
	)
