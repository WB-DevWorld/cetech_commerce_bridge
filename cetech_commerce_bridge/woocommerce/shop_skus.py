# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The SKU a product has at a WooCommerce shop: the one of the company that sells there (PIM D73, D80).

The owner: "the pim sku is use to differentiate the some items sold by different companies on the same or
different storefronts". The PIM gives each company that sells an item a code of its own for it, and one for
each pack of it. A Medusa shop was told these beside each seller; a WooCommerce shop had the item's own PIM
code, the same for whoever sells it.

With **Send Each Company's SKU** ticked on a WooCommerce connection (it starts off), each product and each
choice goes with the SKU of the company in whose books the shop's orders are: the connection's own Company
for Orders, or its market's.

- **When.** With the next sending of the product. Nothing is sent because of the box, and a product that
  nobody sends keeps the SKU it has at the shop.
- **Only the PIM's own code is replaced.** Where a prepared copy names another SKU than the item's PIM code
  or its pack's code, that SKU goes as it did.
- **A company without a code** for an item or a pack: the PIM's code goes, as before, and the person who
  pressed Send reads for how many. The connection's page counts them all.
- **An order** finds its Item by the product's number at the shop first, and by any SKU the product ever had
  from us: the company's, the PIM's and the pack's code stay theirs for good (``woocommerce/orders.py``).
- **No second product.** Before a product is made at the shop, it is looked for there under both SKUs.
"""

import frappe
from frappe import _
from frappe.utils import cint

from cetech_commerce_bridge import company_skus
from cetech_commerce_bridge.markets import MARKET, store_values

CONNECTION = "Bridge Store Connection"
OFFER = "PIM Sellable Offer"
SWITCH = "send_company_skus"
# What the plan's document carries for the sender: the SKU the product would have had. Never sent.
PLAN_KEY = "pim_other_sku"


def company_of(instance):
	"""The company whose SKUs this shop is given, or None while the box is not ticked."""
	if not cint(frappe.db.get_value(CONNECTION, instance, SWITCH)):
		return None
	return store_values(instance, "order_company") or None


def put_on(plan, company, payload_of):
	"""Give each product and choice of a plan the company's own SKU. ``payload_of``: the prepared copy of a
	listing. Returns how many kept the PIM's code because the company has none for them."""
	without = 0
	for part in (plan.get("simple_product"), *(plan.get("variations") or [])):
		if not part:
			continue
		usual = part["document"].get("sku")
		identity = payload_of(part["listing"]).get("identity") or {}
		if not usual or usual != identity.get("store_sku"):
			continue
		code = code_of(company, identity)
		if not code:
			without += 1
			continue
		part["document"] = {**part["document"], "sku": code, PLAN_KEY: usual}
	return without


def code_of(company, identity):
	"""The company's own SKU for what a prepared copy's ``identity`` names, one unit or a pack; None without one."""
	sku_code, store_sku = identity.get("sku_code"), identity.get("store_sku")
	if not sku_code:
		return None
	if identity.get("single_unit") or store_sku == sku_code:
		return company_skus.code_for(company, sku_code)
	return company_skus.code_for(company, sku_code, pack=store_sku)


def sold_under(sku):
	"""``(PIM Sellable Offer, Company)`` for a company's own SKU: its unit or its pack; else ``(None, None)``."""
	owner = company_skus.whose(sku)
	if not owner:
		return None, None
	return frappe.db.get_value(OFFER, {"store_sku": owner["pack"] or owner["sku_code"]}), owner["company"]


def said_of(without, company):
	"""What the press on Send adds to its answer, or an empty text."""
	if not without:
		return ""
	if without == 1:
		return _(
			"1 of them has no SKU of {0} yet and goes with the PIM's code. A PIM Manager adds the company on the product's page."
		).format(company)
	return _(
		"{0} of them have no SKU of {1} yet and go with the PIM's code. A PIM Manager adds the company on the product's page."
	).format(without, company)


def for_the_connection(instance):
	"""``{"company", "without"}`` for the connection's page: whose SKUs the shop is given, and how many of the
	single units and packs prepared for it have none yet. None while the box is not ticked."""
	company = company_of(instance)
	if not company:
		return None
	return {"company": company, "without": len(without_a_code(instance, company))}


def without_a_code(instance, company):
	"""The listings prepared for this shop for which the company has no SKU of its own, by their name: read
	in one question, because a shop has many. A PIM up to 0.44 has none for packs, so each pack is among them."""
	knows_packs = frappe.db.table_exists("PIM Company Pack SKU")
	the_packs = (
		"""left join `tabPIM Company Pack SKU` packed
			on packed.sellable_offer = offer.name and packed.company = %(company)s and packed.enabled = 1"""
		if knows_packs
		else "left join (select null as name) packed on 1 = 1"
	)
	return frappe.db.sql_list(
		f"""select distinct listing.name
		from `tabPIM WooCommerce Publication Profile` profile
		join `tabPIM WooCommerce Profile Listing` part on part.parent = profile.name
		join `tabPIM Listing` listing on listing.name = part.listing and listing.enabled = 1
		join `tabPIM Sellable Offer` offer on offer.name = listing.sellable_offer
		join `tabPIM SKU` version on version.name = offer.sku
		left join `tabPIM Company SKU` one
			on one.sku = version.name and one.company = %(company)s and one.enabled = 1
		{the_packs}
		where profile.external_instance = %(instance)s
			and (one.name is null or (offer.store_sku != version.sku_code and packed.name is null))
		order by listing.name""",
		{"instance": instance, "company": company},
	)


def check_connection(connection):
	"""Store Connection, on save: whose SKUs a WooCommerce shop is given has to be known."""
	if connection.store_kind == "medusa" or not cint(connection.get(SWITCH)):
		return
	market = connection.get("market")
	if frappe.db.get_value(MARKET, market, "order_company") if market else connection.get("order_company"):
		return
	frappe.throw(
		_(
			"Send Each Company's SKU needs to know which company sells in this shop. Choose the Company for Orders on this connection, or untick the box."
		),
		frappe.ValidationError,
	)
