"""The PIM records the sending sheet sends, made on a laptop site for one run. Laptop only.

Each run has a tag (the hour and minute it started, UTC), so that a second run never meets the
first one's products, SKUs, web addresses or categories at the shop. Every name starts
"CETECH TEST <tag>", every web address "cetech-test-<tag>-", and every SKU is a PIM code from
CT-970001 up: the SKU counter of the laptop site is moved there first, so that no test SKU is a
code the real PIM will ever give a real product.

The records are made as a person would make them, through the PIM's own rules: a family, a
product, its SKUs, offers and listings, content, a picture, then approval by an Editor, a Reviewer
and a Manager, and the listing prepared. The approval logins are made once on the site, without
a password.
"""

import base64

import frappe
from cetech_pim.publication.snapshots import prepare_publication_snapshot
from cetech_pim.tests.factories import (
	ensure_language,
	make_attribute,
	make_category,
	make_family,
	make_group,
	make_item,
	make_listing,
	make_localized_content,
	make_media_asset,
	make_model,
	make_offer,
	make_private_file,
	make_product_media,
	make_sku,
	make_surface,
	make_system,
	make_user,
)
from frappe.model.workflow import apply_workflow

PROFILE = "PIM WooCommerce Publication Profile"
MODEL = "PIM Product Model"
LOCALE = "en-GH"
CODE_FLOOR = 970000
# A one-pixel picture, so that a link on this site has a real image behind it.
PIXEL = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def move_sku_counter():
	"""PIM codes on this laptop site start at CT-970001, far above any the real PIM will give."""
	from cetech_pim.services.sku_codes import SERIES_KEY, ensure_code_counter

	ensure_code_counter()
	current = frappe.db.sql("select `current` from `tabSeries` where `name` = %s", SERIES_KEY)
	if int((current[0][0] if current else 0) or 0) < CODE_FLOOR:
		frappe.db.sql("update `tabSeries` set `current` = %s where `name` = %s", (CODE_FLOOR, SERIES_KEY))


class Catalogue:
	def __init__(self, tag, instance_code, shop_address):
		self.tag = tag
		self.instance_code = instance_code
		self.shop = shop_address
		self.made = {}

	def code(self, key):
		return f"ct{self.tag}_{key}"

	def title(self, words):
		return f"CETECH TEST {self.tag} {words}"

	def slug(self, key):
		return f"cetech-test-{self.tag}-{key}"

	# Once for the run
	# ----------------

	def basics(self):
		ensure_language(LOCALE)
		move_sku_counter()
		system = frappe.db.get_value("PIM External System", {"system_code": "woocommerce"}, "name")
		if not system:
			system = make_system("woocommerce", "WooCommerce").name
		frappe.db.set_value("PIM External System", system, "enabled", 1)
		self.system = system
		instance = frappe.db.get_value("PIM External Instance", {"instance_code": self.instance_code}, "name")
		if not instance:
			instance = (
				frappe.get_doc(
					{
						"doctype": "PIM External Instance",
						"instance_code": self.instance_code,
						"instance_name": f"Staging shop, sending sheet {self.tag}",
						"external_system": system,
						"environment": "Staging",
						"base_url": self.shop,
						"enabled": 1,
						"outbound_mode": "Live",
					}
				)
				.insert()
				.name
			)
		self.instance = instance
		surface = frappe.db.get_value("PIM Sales Surface", {"surface_code": self.code("surface")}, "name")
		self.surface = (
			surface
			or make_surface(self.code("surface"), self.title("shop"), instance, audiences=["retail"]).name
		)
		self.editor = _login("proof.editor@cbsend.test", "PIM Editor")
		self.reviewer = _login("proof.reviewer@cbsend.test", "PIM Reviewer")
		self.manager = _login("proof.manager@cbsend.test", "PIM Manager")
		self.top = self._category("tools", self.title("Tools"), None, is_group=1)
		self.drills = self._category("drills", self.title("Drills"), self.top)
		group = make_group(self.code("group"), self.title("group"))
		voltage = make_attribute(self.code("voltage"), "Voltage", group.name, "Decimal")
		colour = make_attribute(self.code("colour"), "Colour", group.name, "Text")
		volume = make_attribute(self.code("volume"), "Volume", group.name, "Text")
		self.attributes = {"voltage": voltage.name, "colour": colour.name, "volume": volume.name}
		self.family = make_family(
			self.code("family"),
			self.title("family"),
			[
				{"attribute": voltage.name, "required": 1, "sort_order": 30},
				{"attribute": colour.name, "sort_order": 10},
				{"attribute": volume.name, "variant_dimension": 1, "sort_order": 20},
			],
		).name
		self.plain_family = make_family(self.code("plain"), self.title("holders"), []).name
		frappe.db.commit()

	def _category(self, key, name, parent, is_group=0):
		found = frappe.db.get_value("PIM Category", {"category_code": self.code(key)}, "name")
		return found or make_category(self.code(key), name, parent=parent, is_group=is_group).name

	# A product to send
	# -----------------

	def product(
		self,
		key,
		words,
		choices=("4.5 L",),
		picture_address=None,
		picture_file=False,
		category=None,
		slug=None,
	):
		"""An approved product with one listing for each choice, and its store plan. Returns what was made."""
		code = self.code(key)
		model = make_model(
			code,
			self.title(words),
			self.family,
			[
				{"attribute": self.attributes["voltage"], "value_decimal": 240},
				{"attribute": self.attributes["colour"], "value_text": "Grey"},
				{"attribute": self.attributes["volume"], "value_text": "mixed"},
			],
			manufacturer_model=code.upper(),
		)
		model.primary_category = category or self.drills
		model.save()
		if picture_address:
			asset = make_media_asset(
				f"{code}_pic", self.title(words), source_type="External URL", external_url=picture_address
			)
		else:
			picture = make_private_file(f"{self.slug(key)}.png", content=PIXEL)
			asset = make_media_asset(f"{code}_pic", self.title(words), file=picture.name)
		make_product_media(model.name, asset.name, "primary_image")
		make_localized_content(
			model.name,
			locale=LOCALE,
			title=self.title(words),
			short_description=f"Test product of the sending sheet, run {self.tag}. Not for sale.",
			long_description=f"Made by the store app's sending test on {self.tag}. Not for sale.",
			seo_title=self.title(words),
			meta_description="Test product. Not for sale.",
			slug=slug or self.slug(key),
		)
		listings, skus, items = [], [], []
		for index, label in enumerate(choices):
			item = make_item(f"{code}_{index}".upper(), item_name=f"{self.title(words)} {label}")
			sku = make_sku(model.name, item.name, variant_label=label)
			offer = make_offer(f"{code}-{index}", sku.name, label, quantity=1)
			listing = make_listing(offer.name, self.surface, locale=LOCALE, audiences=["retail"])
			listings.append(listing.name)
			skus.append(sku.name)
			items.append(item.name)
		self.approve(MODEL, model.name)
		for listing in listings:
			self.approve("PIM Listing", listing)
			prepare_publication_snapshot(listing)
		profile = frappe.get_doc(
			{
				"doctype": PROFILE,
				"external_instance": self.instance,
				"sales_surface": self.surface,
				"product_model": model.name,
				"locale": LOCALE,
				"topology": "Variable" if len(choices) > 1 else "Simple",
				"participating_listings": [{"listing": name} for name in listings],
			}
		).insert()
		frappe.db.commit()
		made = {
			"model": model.name,
			"asset": asset.name,
			"listings": listings,
			"skus": skus,
			"items": items,
			"profile": profile.name,
			"sku_codes": [frappe.db.get_value("PIM SKU", name, "sku_code") for name in skus],
			"title": self.title(words),
		}
		self.made[key] = made
		return made

	def change_words(self, made, title=None, short_description=None):
		"""Change the product's words in the PIM, approve it again and prepare its listings again."""
		self.act(MODEL, made["model"], "Reopen", self.manager)
		content = frappe.get_doc("PIM Localized Content", {"product_model": made["model"], "locale": LOCALE})
		if title:
			content.title = title
			frappe.db.set_value(MODEL, made["model"], "product_name", title)
		if short_description:
			content.short_description = short_description
		content.save()
		self.approve(MODEL, made["model"])
		for listing in made["listings"]:
			self.approve("PIM Listing", listing)
			prepare_publication_snapshot(listing)
		frappe.db.commit()

	def holder(self, key, words, choices=1):
		"""A PIM product that only holds a named shop product's number, for its change lines. Not approved."""
		code = self.code(key)
		model = make_model(code, self.title(words), self.plain_family, [], no_manufacturer_model=1)
		skus, items = [], []
		for index in range(choices):
			item = make_item(f"{code}_{index}".upper(), item_name=f"{self.title(words)} {index}")
			skus.append(make_sku(model.name, item.name, variant_label=f"Choice {index}").name)
			items.append(item.name)
		frappe.db.commit()
		return {"model": model.name, "skus": skus, "items": items}

	# Approval, as the PIM's workflow has it
	# --------------------------------------

	def act(self, doctype, name, action, user):
		frappe.set_user(user)
		try:
			apply_workflow(frappe.get_doc(doctype, name), action)
		finally:
			frappe.set_user("Administrator")

	def approve(self, doctype, name):
		steps = (
			("Draft", "Begin Enrichment", self.editor),
			("Enrichment", "Submit for Review", self.editor),
			("Ready for Review", "Mark Reviewed", self.reviewer),
			("Reviewed", "Approve", self.manager),
		)
		for state, action, user in steps:
			if frappe.db.get_value(doctype, name, "editorial_state") == state:
				self.act(doctype, name, action, user)


def _login(email, role):
	if not frappe.db.exists("User", email):
		make_user(email, role)
	return email
