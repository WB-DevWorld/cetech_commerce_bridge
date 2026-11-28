# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Make a feed's file: read the approved listings' sealed copies, price and stock; check; save.

Reads the PIM (listings, their sealed copies, the shop's numbers the PIM keeps) and ERPNext
(Item Price for the price, Bin for stock, Item Barcode for a GTIN, File for a picture's address).
Writes only the feed record, its lines, and the two files attached to it. Nothing in ERPNext or
in the PIM is changed, and nothing leaves the site.

Price and stock are worked out exactly as for a WooCommerce shop (`woocommerce/prices.py`,
`store_price`; `woocommerce/stock.py`, `may_be_sold`), so that the file and the shop's page say
the same, which Google asks for.
"""

import json
from urllib.parse import quote, unquote

import frappe
from cetech_pim.publication.snapshots import latest_snapshot, snapshot_is_current
from cetech_pim.services.review import evaluate_publication_eligibility
from frappe import _
from frappe.utils import flt, get_url, now_datetime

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
from cetech_commerce_bridge.sending import MANAGER_ROLES
from cetech_commerce_bridge.woocommerce.prices import store_price
from cetech_commerce_bridge.woocommerce.stock import may_be_sold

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
	context = {
		"instance": frappe.db.get_value("PIM Sales Surface", doc.sales_surface, "external_instance"),
		"warehouses": warehouses,
	}
	entries = [read_listing(doc, listing, context) for listing in listings]
	give_item_groups(entries)
	included = [entry for entry in entries if not entry.left_out]
	file_findings = run_check(included, doc.currency)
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


def run_check(entries, currency):
	"""The check against Google's rules, on every file made. Fills each entry's findings."""
	from cetech_commerce_bridge.google_feed.rules import check_feed

	per_item, file_findings = check_feed([entry.attributes for entry in entries], currency)
	for entry, findings in zip(entries, per_item, strict=True):
		entry.findings = findings
	return file_findings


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
				"Your login may not read everything this listing is made from. Ask a System Manager to make the file."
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
	if item:
		facts["price"] = store_price(item, doc.price_list, pack)
		facts["in_stock"] = may_be_sold(item, context["warehouses"], pack) >= 1
		facts["gtin"] = gtin_of(item, identity, offer)
	facts.update(link_of(doc, row, payload, context))
	facts.update(pictures_of(payload))
	return facts


def link_of(doc, row, payload, context):
	"""The product's page on the shop, from its Slug; or why there is none."""
	slug = ((payload.get("content") or {}).get("slug") or "").strip().strip("/")
	if not slug:
		return {
			"link": None,
			"link_missing": _(
				"Its product has no Slug, so its page on the shop is not known. Add the Slug on the product's text, have it approved, then prepare the listing again."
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
	"""A picture's address anyone may open: its web address, or a public file of this site. Else None."""
	if media.get("source_type") == "External URL":
		url = (media.get("external_url") or "").strip()
		if url.lower().startswith(("https://", "http://")):
			return quote(url, safe=":/?#[]@!$&'()*+,;=%-._~")
		return None
	name = media.get("file")
	if not name:
		return None
	row = frappe.db.get_value("File", name, ["file_url", "is_private"], as_dict=True)
	if not row or int(row.is_private or 0) or not (row.file_url or "").startswith("/files/"):
		return None
	return get_url(quote(unquote(row.file_url), safe="/"))


def gtin_of(item, identity, offer):
	"""A barcode of the ERPNext Item that is a GTIN Google takes, for this offer's unit. Else None.

	One unit of the item: a barcode with no unit or the item's own. A pack: a barcode of the
	pack's ERPNext unit only, since the item's own barcode is not the pack's.
	"""
	single = identity.get("single_unit")
	single = True if single is None else bool(single)
	stock_uom = frappe.db.get_value("Item", item, "stock_uom")
	wanted = {None, "", stock_uom} if single else {offer.get("erp_uom")} - {None, ""}
	if not wanted:
		return None
	for barcode in frappe.get_all(
		"Item Barcode",
		filters={"parent": item, "parenttype": "Item"},
		fields=["barcode", "barcode_type", "uom"],
		order_by="idx asc",
	):
		if (barcode.barcode_type or "") in NOT_GTIN or (barcode.uom or "") not in {w or "" for w in wanted}:
			continue
		if gtin_problem(barcode.barcode) is None:
			return digits_of(barcode.barcode)
	return None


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
