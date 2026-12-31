# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Make a feed's file: read the approved listings' sealed copies, price and stock; check; save.

Reads the PIM (listings, their sealed copies, the shop's numbers the PIM keeps) and ERPNext
(Item Price for the price, Bin for stock, Item Barcode for a GTIN, File for a picture's address).
Writes only the feed record, its lines, and the two files attached to it. Nothing in ERPNext or
in the PIM is changed, and nothing leaves the site.

Price and stock are worked out exactly as for a WooCommerce shop (`woocommerce/prices.py`,
`store_price`; `woocommerce/stock.py`, `may_be_sold`), so that the file and the shop's page say
the same, which Google asks for. The sale price too: when the sales surface's store has a Store
Connection with Send Prices to This Store ticked and a Price List for Sale Prices, the sale the
store app sends the shop (`store_sale`, lower than the normal price only) is the sale in the file,
with its dates. When the shop takes its normal prices from another list than the feed, the file
says so.
"""

import json
from datetime import datetime, time
from urllib.parse import quote, unquote
from zoneinfo import ZoneInfo

import frappe
from cetech_pim.api import (
	CONTRACT_VERSION,
	evaluate_publication_eligibility,
	latest_snapshot,
	snapshot_is_current,
)
from frappe import _
from frappe.utils import flt, get_system_timezone, get_url, getdate, now_datetime, nowdate

from cetech_commerce_bridge import company_skus
from cetech_commerce_bridge.google_feed import (
	FEED,
	HAS_PROBLEMS,
	IN_FILE,
	IN_FILE_WITH_PROBLEMS,
	LEFT_OUT,
	PASSES,
)
from cetech_commerce_bridge.google_feed.entries import FeedEntry, build_entry
from cetech_commerce_bridge.google_feed.files import make_tsv, make_xml
from cetech_commerce_bridge.google_feed.gtin import digits_of, gtin_problem
from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.picture_store import copies
from cetech_commerce_bridge.picture_store.version_pictures import for_one_item, said
from cetech_commerce_bridge.sending import MANAGER_ROLES
from cetech_commerce_bridge.woocommerce import shop_skus
from cetech_commerce_bridge.woocommerce.prices import store_price, store_sale
from cetech_commerce_bridge.woocommerce.stock import may_be_sold

CONNECTION = "Bridge Store Connection"
LISTING = "PIM Listing"
SNAPSHOT = "PIM Publication Snapshot"
MAPPING = "PIM External Entity Mapping"
PRIMARY_IMAGE = "primary_image"
# Barcode kinds in ERPNext that are never a GTIN, whatever their digits.
NOT_GTIN = frozenset({"CODE-39", "ISSN", "PZN", "ISBN-10"})
ORDER = {IN_FILE_WITH_PROBLEMS: 0, LEFT_OUT: 1, IN_FILE: 2}


@frappe.whitelist(methods=["POST"])
def make_feed_file(feed):
	"""The screen's button: make the file of one feed now. Returns what was found."""
	check_may_make(feed)
	return make_file(feed)


def find_feeds(feed=None):
	"""The feeds a bench command means: one by its reference or its name, or every feed."""
	if not feed:
		return frappe.get_all(FEED, order_by="creation asc", pluck="name")
	if frappe.db.exists(FEED, feed):
		return [feed]
	return frappe.get_all(FEED, filters={"feed_name": feed}, order_by="creation asc", pluck="name")


def check_may_make(feed):
	user = frappe.session.user
	allowed = user == "Administrator" or bool(MANAGER_ROLES & set(frappe.get_roles(user)))
	if not allowed or not frappe.has_permission(FEED, "write", doc=feed):
		frappe.throw(_("Your login may not make a product file. Ask a PIM Manager."), frappe.PermissionError)


def make_file(feed, commit=False):
	"""Make the feed's file and keep it on the feed, with what went in and what was left out."""
	doc = frappe.get_doc(FEED, feed)
	# The price list's currency is checked when the feed is saved; it can change afterwards.
	doc._check_price_list()
	warehouses = [row.warehouse for row in doc.warehouses or [] if row.warehouse]
	if not warehouses:
		frappe.throw(
			_("Choose at least one warehouse whose stock counts, then make the file again."),
			frappe.ValidationError,
		)
	listings, not_approved = listings_to_consider(doc.sales_surface, doc.language)
	instance = frappe.db.get_value("PIM Sales Surface", doc.sales_surface, "external_instance")
	shop_list, sale_list = shop_price_lists(instance)
	context = {
		"instance": instance,
		"company": company_skus.seller_of(instance, doc.sales_surface, doc.currency),
		"warehouses": warehouses,
		# A sale in another currency than the file's is not the shop's sale for this file.
		"sale_list": sale_list
		if sale_list and frappe.db.get_value("Price List", sale_list, "currency") == doc.currency
		else None,
	}
	entries = [read_listing(doc, listing, context) for listing in listings]
	give_item_groups(entries)
	included = [entry for entry in entries if not entry.left_out]
	file_findings = run_check(included, doc.currency, file_notes(doc, shop_list))
	stamp = now_datetime()
	title = doc.feed_name
	description = _("Products of the sales surface {0}, in {1}, made by CETECH's store app.").format(
		frappe.db.get_value("PIM Sales Surface", doc.sales_surface, "surface_name") or doc.sales_surface,
		doc.language,
	)
	rows = [entry.attributes for entry in included]
	xml = make_xml(rows, title, doc.shop_address, description)
	tsv = make_tsv(rows)
	base = file_base_name(doc)
	doc.xml_file = save_file(doc, "xml_file", f"{base}.xml", xml)
	doc.tsv_file = save_file(doc, "tsv_file", f"{base}.txt", tsv)
	with_problems = [entry for entry in included if has_problem(entry.findings)]
	doc.set("lines", lines_of(entries))
	doc.items_in = len(included)
	doc.items_with_problems = len(with_problems)
	doc.items_left_out = len(entries) - len(included)
	doc.not_approved_count = not_approved
	doc.file_problems = "\n".join(finding.text for finding in file_findings)
	doc.check_result = HAS_PROBLEMS if with_problems or has_problem(file_findings) else PASSES
	doc.last_made_on = stamp
	doc.last_made_by = frappe.session.user
	doc.save(ignore_permissions=True)
	if commit:
		frappe.db.commit()
	return {
		"check_result": doc.check_result,
		"items_in": doc.items_in,
		"items_with_problems": doc.items_with_problems,
		"items_left_out": doc.items_left_out,
		"not_approved": doc.not_approved_count,
		"file_problems": doc.file_problems,
		"xml_file": doc.xml_file,
		"tsv_file": doc.tsv_file,
	}


def run_check(entries, currency, notes=()):
	"""The check against Google's rules, on every file made. Fills each entry's findings.

	What was noted while an entry was made, and ``notes`` about the whole file, are added as
	warnings: worth knowing, not a reason for Google to refuse the item.
	"""
	from cetech_commerce_bridge.google_feed.rules import WARNING, Finding, check_feed

	per_item, file_findings = check_feed([entry.attributes for entry in entries], currency)
	for entry, findings in zip(entries, per_item, strict=True):
		entry.findings = findings + [Finding(WARNING, "", note) for note in entry.notes]
	return file_findings + [Finding(WARNING, "", note) for note in notes]


def shop_price_lists(instance):
	"""The price lists the store app sends the shop its prices from: (normal, sale), or (None, None).

	As `woocommerce/prices.py` does: only for a store whose connection has Send Prices to This
	Store ticked, and a sale list only in the normal list's currency. A store with a market takes
	its lists from the market (`markets.store_values`), as the store app's own prices do.
	"""
	if not instance or not frappe.db.exists(CONNECTION, instance):
		return None, None
	row = store_values(instance, ("send_prices", "store_price_list", "sale_price_list"), as_dict=True)
	if not row or not int(row.send_prices or 0) or not row.store_price_list:
		return None, None
	sale = row.sale_price_list
	if sale and frappe.db.get_value("Price List", sale, "currency") != frappe.db.get_value(
		"Price List", row.store_price_list, "currency"
	):
		sale = None
	return row.store_price_list, sale or None


def file_notes(doc, shop_list):
	"""Warnings about the whole file: the shop taking its prices from another list than the feed."""
	if shop_list and shop_list != doc.price_list:
		return [
			_(
				"The shop is sent its prices from the price list {0} (on its Store Connection), but this feed takes them from {1}. Google refuses an item whose price differs from its page: choose {0} on this feed."
			).format(shop_list, doc.price_list)
		]
	return []


def has_problem(findings):
	return any(finding.level == "problem" for finding in findings or [])


def listings_to_consider(surface, language):
	"""The listings of this surface and language that are approved or were prepared, and a count of the rest.

	A listing that was never approved nor prepared is not in the file and not among the lines: on
	a site with many drafts that list would bury the ones a person can act on. It is counted.
	"""
	rows = frappe.get_all(
		LISTING,
		filters={"sales_surface": surface, "locale": language, "enabled": 1},
		fields=["name", "editorial_state"],
		order_by="name asc",
	)
	prepared = set(
		frappe.get_all(
			SNAPSHOT, filters={"sales_surface": surface, "locale": language}, pluck="listing", distinct=True
		)
	)
	chosen = [row.name for row in rows if row.editorial_state == "Approved" or row.name in prepared]
	return chosen, len(rows) - len(chosen)


def read_listing(doc, listing, context):
	"""The feed entry of one listing: its current sealed copy, its price and stock, its link."""
	row = frappe.db.get_value(
		LISTING,
		listing,
		["name", "store_sku", "listing_title", "product_model", "sku", "sellable_offer"],
		as_dict=True,
	)
	entry = FeedEntry(
		listing=listing, attributes={"id": row.store_sku or "", "title": row.listing_title or ""}
	)
	try:
		eligibility = evaluate_publication_eligibility(listing)
		snapshot = latest_snapshot(listing) if eligibility.eligible else None
		current = bool(snapshot) and snapshot_is_current(snapshot)
	except frappe.PermissionError:
		frappe.clear_last_message()
		entry.left_out.append(
			_(
				"Your login may not read everything this listing is made from, so it was left out. Ask whoever looks after the site which catalogue roles your login needs."
			)
		)
		return entry
	if not eligibility.eligible:
		entry.left_out.append(
			_("It is not approved as it is now. {0}").format(
				" ".join(str(reason) for reason in eligibility.reasons)
			)
		)
		return entry
	if not snapshot:
		entry.left_out.append(
			_(
				"Its sealed copy has not been prepared. In the Listing list, tick it and choose Actions > Prepare catalogue snapshots, then make the file again."
			)
		)
		return entry
	if not current and (snapshot.contract_version or "") != CONTRACT_VERSION:
		# After the PIM changes what a sealed copy holds, every older copy is out of date at once.
		entry.left_out.append(
			_(
				"Its sealed copy was made by an older version of the PIM. Prepare it again (Listing list, Actions > Prepare catalogue snapshots), then make the file again."
			)
		)
		return entry
	if not current:
		entry.left_out.append(
			_(
				"It was changed or approved again after its sealed copy was made. Prepare it again (Listing list, Actions > Prepare catalogue snapshots), then make the file again."
			)
		)
		return entry
	payload = json.loads(snapshot.canonical_payload)
	return build_entry(listing, payload, facts_of(doc, row, payload, context), translate=_)


def facts_of(doc, row, payload, context):
	"""What the feed needs to know outside the sealed copy: price, stock, link, pictures, GTIN."""
	offer = payload.get("offer") or {}
	identity = payload.get("identity") or {}
	item = (payload.get("erp_reference") or {}).get("item_code")
	pack = flt(offer.get("quantity")) or 1
	facts = {"item": item, "currency": doc.currency, "price_list": doc.price_list}
	if context.get("company"):
		facts["company_sku"] = shop_skus.code_of(context["company"], identity)
	facts["no_condition_is_new"] = bool(int(doc.no_condition_is_new or 0))
	if item:
		facts["price"] = store_price(item, doc.price_list, pack)
		facts["in_stock"] = may_be_sold(item, context["warehouses"], pack) >= 1
		facts["gtin"] = gtin_of(item, identity, offer)
		if facts["price"] and context.get("sale_list"):
			facts.update(sale_of(item, context["sale_list"], pack, facts["price"]))
	facts.update(link_of(doc, row, payload, context))
	facts.update(pictures_of(payload))
	facts["written_with_ai"] = written_with_ai(row.product_model, payload)
	facts["broad_google_category"] = is_broad_google_category(payload)
	return facts


def is_broad_google_category(payload):
	"""True when Google's list has more exact categories below the one in the sealed copy (PIM D58).

	Under a PIM that cannot say so yet, the category goes into the file as before.
	"""
	try:
		from cetech_pim.api import broad_google_categories
	except ImportError:
		return False
	category = (payload.get("product") or {}).get("google_product_category")
	number = category.get("id") if isinstance(category, dict) else None
	return bool(number and broad_google_categories([number]))


def written_with_ai(model, payload):
	"""Which of the sealed copy's texts were written with AI. None with a PIM that cannot say."""
	try:
		from cetech_pim.api import written_with_ai as ask
	except ImportError:
		return []
	content = payload.get("content") or {}
	names = ("title", "short_description", "long_description")
	return ask(model, {name: content[name] for name in names if content.get(name)})


def link_of(doc, row, payload, context):
	"""The product's page on the shop, from its web path (`slug`); or why there is none."""
	slug = ((payload.get("content") or {}).get("slug") or "").strip().strip("/")
	if not slug:
		return {
			"link": None,
			"link_missing": _(
				"Its product has no web path, so its page on the shop is not known. Fill in Web Path on the product's text, have it approved, then prepare the listing again."
			),
		}
	if int(doc.only_products_the_shop_has or 0) and not on_the_shop(context["instance"], row):
		return {
			"link": None,
			"link_missing": _(
				"The PIM keeps no number of the shop's for this product, so its page may not be there yet. It goes in once the product is on the shop. If its page is there already, untick Only Products the Shop Has on this feed."
			),
		}
	page = doc.product_page.replace("{slug}", quote(slug, safe="-._~"))
	return {"link": f"{doc.shop_address}{page}"}


def on_the_shop(instance, row):
	"""Whether the PIM keeps the shop's own number for this listing, its product or its item."""
	if not instance:
		return False
	pairs = [(LISTING, row.get("name")), ("PIM Product Model", row.product_model), ("PIM SKU", row.sku)]
	for doctype, name in pairs:
		if name and frappe.db.exists(
			MAPPING, {"external_instance": instance, "internal_doctype": doctype, "internal_name": name}
		):
			return True
	return False


def pictures_of(payload):
	"""The main picture's public address and up to ten more; or why there is no main picture."""
	images = [row for row in payload.get("media") or [] if row.get("asset_kind") == "Image"]
	main = next((row for row in images if row.get("media_role") == PRIMARY_IMAGE), None)
	if main and said(payload):
		# The item's own colour leads, and another colour's pictures are left out.
		images = for_one_item(payload, sorted(images, key=lambda row: row is not main))
		# One Google cannot open yet does not keep the item out while the main one is there.
		main = next((row for row in images if public_address(row)), images[0])
	more = [address for address in (public_address(row) for row in images if row is not main) if address]
	if not main:
		return {
			"main_picture": None,
			"picture_missing": _(
				"Its product has no main picture. Add one (Pictures > Add main picture), have the product approved again, then prepare the listing again."
			),
			"more_pictures": more[:10],
		}
	address = public_address(main)
	copy = None if address else copies.copy_of(main)
	if copy and copy.state == copies.WAITING:
		return {
			"main_picture": None,
			"picture_missing": _(
				"Its main picture is being copied to the public picture store. Make the file again in a few minutes."
			),
			"more_pictures": more[:10],
		}
	if copy and copy.state == copies.TAKEN_DOWN:
		return {
			"main_picture": None,
			"picture_missing": _(
				"Its main picture was taken down from the public picture store. Give the product another one (Pictures), have it approved again, then prepare the listing again."
			),
			"more_pictures": more[:10],
		}
	if copy:
		return {
			"main_picture": None,
			"picture_missing": _(
				"Its main picture could not be copied to the public picture store. Picture Copies says why."
			),
			"more_pictures": more[:10],
		}
	if not address:
		return {
			"main_picture": None,
			"picture_missing": _(
				"Its main picture is private on this site, so Google could not open it. Ask whoever looks after the site whether product pictures may be public."
			),
			"more_pictures": more[:10],
		}
	return {"main_picture": address, "more_pictures": more[:10]}


def public_address(media):
	"""A picture's address anyone may open: its web address, its copy in the public picture store, or a
	public file of this site. Else None."""
	if media.get("source_type") == "External URL":
		copy = copies.copy_of(media)
		if copy and copy.state == copies.READY:
			return copy.url
		if copy and copy.state == copies.TAKEN_DOWN:
			return None
		url = (media.get("external_url") or "").strip()
		if url.lower().startswith(("https://", "http://")):
			return quote(url, safe=":/?#[]@!$&'()*+,;=%-._~")
		return None
	name = media.get("file")
	if not name:
		return None
	copy = copies.copy_of(media)
	if copy and copy.state == copies.READY:
		return copy.url
	if copy and copy.state == copies.TAKEN_DOWN:
		return None
	row = frappe.db.get_value("File", name, ["file_url", "is_private"], as_dict=True)
	if not row or int(row.is_private or 0) or not (row.file_url or "").startswith("/files/"):
		return None
	return get_url(quote(unquote(row.file_url), safe="/"))


def gtin_of(item, identity, offer, borrow=True):
	"""A barcode of the ERPNext Item that is a GTIN Google takes, for this offer. Else None.

	One unit of the item: a barcode with no unit or the item's own. A pack: first a barcode of the
	pack's own ERPNext unit (a pack the maker made has a GTIN of its own); else the single item's,
	since Google's gtin page says a pack the shop made up carries its single product's GTIN, MPN
	and brand (the file says it is a pack with ``multipack``). Without ``borrow``, a pack has only its own.
	"""
	single = identity.get("single_unit")
	single = True if single is None else bool(single)
	stock_uom = frappe.db.get_value("Item", item, "stock_uom") or ""
	barcodes = frappe.get_all(
		"Item Barcode",
		filters={"parent": item, "parenttype": "Item"},
		fields=["barcode", "barcode_type", "uom"],
		order_by="idx asc",
	)

	def first(units):
		for barcode in barcodes:
			if (barcode.barcode_type or "") in NOT_GTIN or (barcode.uom or "") not in units:
				continue
			if gtin_problem(barcode.barcode) is None:
				return digits_of(barcode.barcode)
		return None

	own = {"", stock_uom}
	if single:
		return first(own)
	pack_unit = offer.get("erp_uom") or ""
	return (first({pack_unit}) if pack_unit and pack_unit != stock_uom else None) or (
		first(own) if borrow else None
	)


def sale_of(item, sale_list, pack, price):
	"""The sale the store app sends the shop for this item, as Google writes it.

	Returns ``sale_price`` and ``sale_dates`` (Google's "start/end": from the start day at 00:00
	to the end day at 23:59, in the site's time zone), or nothing. As the store app does, only a
	sale lower than the normal price counts, and the one running today, else the next to start.
	A sale that runs today with no end date has no dates: Google then applies it at once. A sale
	that starts later with no end date cannot be given to Google (it needs an end), so the file
	keeps the normal price and says so.
	"""
	sale = store_sale(item, sale_list, pack)
	if not sale or flt(sale["sale_price"]) >= flt(price):
		return {}
	start = (sale.get("date_on_sale_from") or "")[:10]
	end = (sale.get("date_on_sale_to") or "")[:10]
	today = getdate(nowdate()).isoformat()
	if not end:
		if start and start > today:
			return {
				"notes": [
					_(
						"A sale price of {0} starts on {1} with no end date. Google needs an end date for a sale that starts later, so this file gives the normal price. Make the file again once the sale has started, or give the sale a Valid Upto date in the price list {2}."
					).format(sale["sale_price"], start, sale_list)
				]
			}
		return {"sale_price": sale["sale_price"], "sale_dates": ""}
	return {
		"sale_price": sale["sale_price"],
		"sale_dates": f"{google_time(start or today, 0, 0)}/{google_time(end, 23, 59)}",
	}


def google_time(day, hour, minute):
	"""A day and time as Google's dates are written: 2026-12-01T00:00+0000, in the site's time zone."""
	moment = datetime.combine(getdate(day), time(hour, minute), tzinfo=ZoneInfo(get_system_timezone()))
	return moment.strftime("%Y-%m-%dT%H:%M%z")


def give_item_groups(entries):
	"""The items of one product that differ from each other, sold one at a time, share an item group.

	The group is the product's code. A product with one such item in the file gets none: Google
	says not to give an item group to a product that is not a variant. A pack is never in a group;
	it is its own product in the file, with its quantity as ``multipack``.
	"""
	counts = {}
	for entry in entries:
		if not entry.left_out and entry.single_unit and entry.differs and entry.product_code:
			counts[entry.product_code] = counts.get(entry.product_code, 0) + 1
	for entry in entries:
		if (
			not entry.left_out
			and entry.single_unit
			and entry.differs
			and counts.get(entry.product_code, 0) >= 2
		):
			entry.attributes["item_group_id"] = entry.product_code


def lines_of(entries):
	"""One line for each listing considered: those with problems first, then those left out."""
	lines = []
	for entry in entries:
		if entry.left_out:
			outcome = LEFT_OUT
			details = "\n".join(entry.left_out)
		else:
			outcome = IN_FILE_WITH_PROBLEMS if has_problem(entry.findings) else IN_FILE
			ordered = sorted(entry.findings, key=lambda finding: finding.level != "problem")
			details = "\n".join(finding.text for finding in ordered)
		attributes = entry.attributes
		lines.append(
			{
				"listing": entry.listing,
				"item_id": (attributes.get("id") or "")[:140],
				"outcome": outcome,
				"details": details,
				"title": (attributes.get("title") or "")[:255],
				"price": "" if entry.left_out else attributes.get("price") or "",
				"availability": "" if entry.left_out else attributes.get("availability") or "",
			}
		)
	lines.sort(key=lambda line: (ORDER[line["outcome"]], line["item_id"], line["listing"]))
	return lines


def file_base_name(doc):
	"""The file's name: the feed's name in plain letters, the same every time it is made.

	Merchant Center takes a file again only under the name it was first given.
	"""
	base = frappe.scrub(doc.feed_name or "")
	base = "".join(ch for ch in base if ch.isascii() and (ch.isalnum() or ch == "_")).strip("_")
	return base or "product_feed"


def save_file(doc, fieldname, file_name, text):
	"""Keep the file on the feed, privately, in place of the last one. Returns its address."""
	for old in frappe.get_all(
		"File",
		filters={"attached_to_doctype": FEED, "attached_to_name": doc.name, "attached_to_field": fieldname},
		pluck="name",
	):
		frappe.delete_doc("File", old, ignore_permissions=True, force=True)
	file_doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": file_name,
			"attached_to_doctype": FEED,
			"attached_to_name": doc.name,
			"attached_to_field": fieldname,
			"is_private": 1,
			"content": text.encode("utf-8"),
		}
	)
	file_doc.insert(ignore_permissions=True)
	return file_doc.file_url
