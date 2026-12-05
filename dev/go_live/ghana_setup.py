"""The store app's set-up for the Ghana market at go-live, from Frank's answers of 5 December 2026.

Questions 6 and 16 of the store app's questions, and input lines B12 to B14 (README beside this file).

Run by a System Manager on the server, from the bench's `sites` folder, as plain Python:

	../env/bin/python /path/to/ghana_setup.py <site>                         dry run: reads, writes nothing
	../env/bin/python /path/to/ghana_setup.py <site> --apply                 makes what is missing
	../env/bin/python /path/to/ghana_setup.py <site> --pair-store "<store>"  dry run of one store's pairing
	../env/bin/python /path/to/ghana_setup.py <site> --pair-store "<store>" --apply

It cannot run through `bench --site <site> execute`: that runs only functions of an installed app
(Frappe 16.52, `frappe.get_attr`: "App ghana_setup is not installed"), and the app does not ship
its `dev` folder.

Options of the set-up, each replacing one name of GHANA below (the company's abbreviation is added
where ERPNext adds it):
	--company <name>  --order-warehouse <name>  --stock-warehouses "<name>,<name>"
	--tax-template <title>  --tax-account <name>  --sale-price-list <name>

The set-up makes, when missing: a Customer Group heading for wholesale with the eight B2BKing groups
of the training shop under it; one selling price list in GHS for each group (B2B Users takes the
general wholesale list); the account for delivery charges under the company's income accounts; the
store app's market for Ghana with those links. The pairing fills, on one store's Store Connection,
each B2BKing group's ERPNext Customer Group and price list, by the group's name.

What it never does: change or remove anything that exists (a difference is reported and left for a
person); write an Item, stock, a price, a ledger entry or anything at a shop; tick a switch on a
Store Connection. With --apply it writes everything or nothing: when something is refused, or a
record cannot be made, nothing from that run is kept. A second run makes nothing.
"""

import sys
from collections import Counter

# The names the set-up uses. Frank's answers name some by their role only: those are marked
# "to confirm" and the README lists them.
GHANA = {
	# Q16: "the main company the ERPNext set-up makes, in GHS". Read on the copy of production by the
	# PIM session's set-up script on 4 Dec 2026 (its dev/erpnext_setup/setup_settings.py).
	"company": "CETECH Ghana",
	"market": "Ghana",
	"country": "Ghana",
	"currency": "GHS",
	"language": "en",
	# B12's default and Q16's "the shop's dispatch warehouse for order lines". To confirm.
	"order_warehouse": "Stores",
	# Q16: "its selling warehouses for stock". The new site has one selling warehouse. To confirm.
	"stock_warehouses": ("Stores",),
	# B12's default.
	"store_price_list": "Standard Selling",
	# Not in the answers. Empty: the stores keep their own sale prices (docs/PRICES.md).
	"sale_price_list": None,
	# Q16: "the Ghana tax template from the set-up with tax included in the price": production's own.
	"sales_tax_template": "Inclusive - Ghana Standard Sales 2026",
	# B13: "a new Delivery Income account". The PIM session's set-up (step B9) makes the same one.
	"delivery_account": "Delivery Income",
	# Q16: "the tax accounts from the set-up". The set-up keeps VAT, NHIL and GETFund in three
	# accounts and names none for a store's tax. Empty: an order the store charged tax on waits for a
	# person. To confirm.
	"tax_account": None,
	# Q6: a heading for wholesale, and one Customer Group and one selling price list for each of the
	# training shop's eight B2BKing groups (training.cetechbpa.com, read on 5 Dec 2026), named after
	# them. B2B Users takes the general wholesale list (the PIM session's set-up, step B3, makes it too).
	"heading": "Wholesale",
	"groups": (
		("B2B Users", "Wholesale"),
		("Distributor", "Distributor"),
		("Wholesaler", "Wholesaler"),
		("Reseller", "Reseller"),
		("Retailer", "Retailer"),
		("Contractor", "Contractor"),
		("Corporate", "Corporate"),
		("VIP", "VIP"),
	),
}

# The only record types the set-up makes; it changes none. The pairing changes one thing only: the
# B2BKing groups table of one Store Connection.
MAKES = ("Customer Group", "Price List", "Account", "Bridge Market")
PAIRS_ON = "Bridge Store Connection"
MARKET = "Bridge Market"
SAVEPOINT = "store_app_ghana_setup"

WOULD, THERE, NOTE, REFUSED = "would", "there", "note", "refused"

# The market's boxes as its form names them.
MARKET_BOXES = (
	("country", "Country"),
	("currency", "Currency"),
	("language", "Language"),
	("order_company", "Company for Orders"),
	("order_warehouse", "Warehouse for Order Lines"),
	("sales_tax_template", "Sales Tax Template"),
	("delivery_account", "Account for Delivery Charges"),
	("tax_account", "Account for Tax"),
	("store_price_list", "Price List for the Store's Prices"),
	("sale_price_list", "Price List for Sale Prices"),
)
STOCK_BOX = "Warehouses Whose Stock the Stores Show"
# A market keeps Frappe's language codes; people read the names (as the market's form shows them).
LANGUAGES = {"en": "English", "fr": "French"}


def in_words(field, value):
	"""A market box's value as a person reads it."""
	return LANGUAGES.get(value, value) if field == "language" else shown(value)


def plural(count, word, words=None):
	return f"{count} {word if count == 1 else (words or word + 's')}"


def upper_first(text):
	return text[:1].upper() + text[1:]


def shown(value):
	return value if value not in (None, "") else "(empty)"


def key(name):
	"""A group's name as compared: spaces and capitals do not count."""
	return " ".join((name or "").split()).casefold()


def full(name, abbr):
	"""A company record's name as ERPNext keeps it: with the company's abbreviation at the end."""
	if not name:
		return None
	return name if name.endswith(f" - {abbr}") else f"{name} - {abbr}"


class Run:
	"""What one run found and does. Lines are kept, printed at the end when echo is on."""

	def __init__(self, apply, made="made", there="already there", echo=True):
		self.apply = apply
		self.made, self.there_word, self.echo = made, there, echo
		self.entries = []
		self.counts = Counter()
		self.todo = []
		self.failed = None
		self.written = False

	def section(self, text):
		self.entries.append(("section", text))

	def line(self, what, status, why=""):
		self.counts[status] += 1
		self.entries.append(("line", what, status, why))

	def would(self, what, make, why=""):
		self.line(what, WOULD, why)
		self.todo.append((what, make))

	@property
	def ok(self):
		return not self.counts[REFUSED] and not self.failed

	def words(self, status):
		if status == WOULD:
			return self.made if self.written else f"would be {self.made}"
		return {THERE: self.there_word, NOTE: "note", REFUSED: "refused"}[status]

	def text(self):
		out = []
		for entry in self.entries:
			if entry[0] == "section":
				out.append(entry[1])
				continue
			_kind, what, status, why = entry
			out.append(f"  {what}: {self.words(status)}" + (f". {why}" if why else ""))
		return out

	def summary(self):
		c = self.counts
		found = f"{c[THERE]} {self.there_word}, {plural(c[NOTE], 'note')}, {c[REFUSED]} refused"
		if self.failed:
			return [f"FAILED while making {self.failed}", "Nothing from this run was kept."]
		if not self.apply:
			tail = "Nothing was written."
			if c[REFUSED]:
				tail += " With --apply nothing would be made until what was refused is put right."
			return [f"Dry run: {c[WOULD]} would be {self.made}, {found}.", tail]
		if c[REFUSED]:
			return [
				f"Nothing was written: {c[REFUSED]} refused.",
				"Put right what was refused, then run this again.",
			]
		if not c[WOULD]:
			return [f"Applied: nothing was missing; {found}.", "Nothing needed writing."]
		return [f"Applied: {c[WOULD]} {self.made}, {found}.", "Written."]


def finish(run, commit):
	"""Apply what the run planned, all or nothing, then print what it found."""
	import frappe

	if run.apply and run.ok and run.todo:
		frappe.db.savepoint(SAVEPOINT)
		making = None
		try:
			for step, make in run.todo:
				making = step
				make()
		except Exception as exc:
			frappe.db.rollback(save_point=SAVEPOINT)
			frappe.clear_messages()
			run.failed = f"{making}: {frappe.utils.strip_html(str(exc)).strip()}"
		else:
			run.written = True
			if commit:
				frappe.db.commit()
	if run.echo:
		for text in run.text() + run.summary():
			print(text, flush=True)
	return run


# ---------------------------------------------------------------- the set-up


def names_with(overrides):
	names = dict(GHANA)
	for field, value in (overrides or {}).items():
		if field not in names:
			raise SystemExit(f"Unknown name {field!r}. Names: {', '.join(names)}.")
		if field == "stock_warehouses" and isinstance(value, str):
			value = tuple(part.strip() for part in value.split(",") if part.strip())
		names[field] = value
	return names


def run_setup(apply=False, commit=True, echo=True, **overrides):
	"""The set-up: plan it, then (with apply) make what is missing. Returns the Run."""
	run = Run(apply, echo=echo)
	plan_setup(run, names_with(overrides))
	return finish(run, commit)


def plan_setup(run, names):
	import frappe

	company = names["company"]
	books = frappe.db.get_value("Company", company, ["abbr", "default_currency"], as_dict=True)
	if not books:
		run.line(
			f"company {company}",
			REFUSED,
			"There is no company of that name on this site, so nothing can be made for it. "
			"Run ERPNext's set-up first, or name the company with --company",
		)
		return
	abbr, currency = books.abbr, names["currency"]
	run.section(f"Company {company} ({abbr}), its accounts kept in {books.default_currency}")
	if books.default_currency != currency:
		run.line(
			f"company {company}",
			REFUSED,
			f"Its accounts are kept in {books.default_currency}, not in the market's {currency}. "
			"The store app converts nothing. Name a company whose accounts are kept in "
			f"{currency} with --company",
		)
		return
	plan_groups(run, names)
	plan_price_lists(run, names, currency)
	delivery = plan_delivery_account(run, names, company, abbr)
	links = plan_market_links(run, names, company, abbr, currency)
	plan_market(run, names, company, links | {"delivery_account": delivery})


def plan_groups(run, names):
	import frappe
	from frappe.utils.nestedset import get_root_of

	heading = names["heading"]
	run.section(f"Customer Groups: the heading {heading} and the eight B2BKing groups under it")
	root = get_root_of("Customer Group")
	found = frappe.db.get_value(
		"Customer Group", heading, ["is_group", "parent_customer_group"], as_dict=True
	)
	if found and not found.is_group:
		run.line(
			f"heading {heading}",
			REFUSED,
			"A customer group of that name exists, but customers can be in it: it is not a heading, so "
			"the eight groups cannot go under it. A System Manager renames it in the tree of Customer "
			"Groups, then runs this again",
		)
	elif found:
		run.line(f"heading {heading} (under {shown(found.parent_customer_group)})", THERE)
	elif not root:
		run.line(
			f"heading {heading}",
			REFUSED,
			"The tree of Customer Groups has no top. Run ERPNext's set-up first",
		)
	else:

		def make_heading():
			frappe.get_doc(
				{
					"doctype": "Customer Group",
					"customer_group_name": heading,
					"is_group": 1,
					"parent_customer_group": root,
				}
			).insert()

		run.would(f"heading {heading}, under {root}", make_heading)
	for group, _price_list in names["groups"]:
		found = frappe.db.get_value(
			"Customer Group", group, ["is_group", "parent_customer_group"], as_dict=True
		)
		if found and found.is_group:
			run.line(
				f"customer group {group}",
				REFUSED,
				"It is a heading in the tree of Customer Groups: a customer cannot be in it, so B2BKing's "
				"group cannot be paired with it. A System Manager renames it in the tree, then runs this again",
			)
		elif found:
			why = (
				""
				if found.parent_customer_group == heading
				else f"It is under {shown(found.parent_customer_group)}, not under {heading}; left there"
			)
			run.line(f"customer group {group}", THERE if not why else NOTE, why)
		else:

			def make_group(group=group):
				frappe.get_doc(
					{
						"doctype": "Customer Group",
						"customer_group_name": group,
						"is_group": 0,
						"parent_customer_group": heading,
					}
				).insert()

			run.would(f"customer group {group}, under {heading}", make_group)


def plan_price_lists(run, names, currency):
	import frappe

	run.section(f"Price lists for the B2BKing groups, for selling in {currency}")
	seen = set()
	for _group, price_list in names["groups"]:
		if price_list in seen:
			continue
		seen.add(price_list)
		users = ", ".join(g for g, p in names["groups"] if p == price_list)
		found = frappe.db.get_value(
			"Price List", price_list, ["selling", "currency", "enabled"], as_dict=True
		)
		if found and (not found.selling or found.currency != currency):
			kind = "not for selling" if not found.selling else f"in {found.currency}"
			run.line(
				f"price list {price_list} (for {users})",
				REFUSED,
				f"It exists, but it is {kind}. The group's prices need a selling list in {currency}. "
				f"A System Manager puts that right on the price list's form, then runs this again",
			)
		elif found:
			why = "" if found.enabled else "It is switched off (Enabled unticked); left as it is"
			run.line(f"price list {price_list} (for {users})", NOTE if why else THERE, why)
		else:

			def make_list(price_list=price_list):
				frappe.get_doc(
					{
						"doctype": "Price List",
						"price_list_name": price_list,
						"selling": 1,
						"buying": 0,
						"currency": currency,
						"enabled": 1,
					}
				).insert()

			run.would(
				f"price list {price_list} (for {users}), for selling, in {currency}, with no prices",
				make_list,
			)


def income_group(company):
	"""Where ERPNext's chart keeps the company's income: the group of its Default Income Account,
	else its group Direct Income. The PIM session's set-up (step B9) looks in the same places."""
	import frappe

	income = frappe.get_cached_value("Company", company, "default_income_account")
	parent = income and frappe.db.get_value("Account", income, "parent_account")
	if parent:
		return parent
	return frappe.db.get_value(
		"Account", {"company": company, "is_group": 1, "account_name": "Direct Income"}, "name"
	)


def plan_delivery_account(run, names, company, abbr):
	"""The Account for Delivery Charges (B13). Returns its name, found or to be made, or None."""
	import frappe

	account_name = names["delivery_account"]
	run.section("The account for delivery charges")
	if not account_name:
		run.line("account for delivery charges", NOTE, "None named; the market's box is left empty")
		return None
	given = full(account_name, abbr)
	plain = account_name[: -len(f" - {abbr}")] if account_name.endswith(f" - {abbr}") else account_name
	found = frappe.db.get_value(
		"Account",
		{"company": company, "account_name": plain},
		["name", "parent_account", "is_group", "disabled"],
		as_dict=True,
	)
	if found and found.is_group:
		run.line(
			f"account {found.name}",
			REFUSED,
			"It is a group of accounts: a charge cannot go to it. A System Manager renames it in the "
			"chart of accounts, then runs this again",
		)
		return None
	if found and found.disabled:
		run.line(
			f"account {found.name}",
			REFUSED,
			"It is switched off (Disabled ticked): a delivery charge cannot go to it. A System Manager "
			"unticks Disabled on it, then runs this again",
		)
		return None
	if found:
		run.line(f"account {found.name} (under {shown(found.parent_account)})", THERE)
		return found.name
	parent = income_group(company)
	if not parent:
		run.line(
			f"account {given}",
			REFUSED,
			"The company's chart has no group for income (neither the group of its Default Income "
			"Account nor Direct Income). A System Manager makes the account by hand under the "
			"company's income, then runs this again",
		)
		return None

	def make_account():
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": plain,
				"parent_account": parent,
				"company": company,
				"is_group": 0,
				"account_type": "",
			}
		).insert()

	run.would(f"account {given}, under {parent}", make_account)
	return given


def plan_market_links(run, names, company, abbr, currency):
	"""Check what the market names and the set-up does not make. Returns the market's links."""
	import frappe

	run.section("What the market uses and this set-up does not make")
	links = {
		"order_warehouse": full(names["order_warehouse"], abbr),
		"stock_warehouses": [full(w, abbr) for w in names["stock_warehouses"] or ()],
		"sales_tax_template": full(names["sales_tax_template"], abbr),
		"tax_account": full(names["tax_account"], abbr),
		"store_price_list": names["store_price_list"],
		"sale_price_list": names["sale_price_list"],
	}
	for label, warehouse in [("warehouse for order lines", links["order_warehouse"])] + [
		("warehouse whose stock the stores show", w) for w in links["stock_warehouses"]
	]:
		found = frappe.db.get_value("Warehouse", warehouse, ["company", "is_group", "disabled"], as_dict=True)
		if not found:
			why = "There is no warehouse of that name. Name the right one with --order-warehouse or --stock-warehouses"
		elif found.company != company:
			why = f"It belongs to {found.company}, not to {company}. Name one of {company}'s"
		elif found.is_group or found.disabled:
			why = "It is a group of warehouses or switched off: stock cannot be kept in it. Name another one"
		else:
			run.line(f"{label} {warehouse}", THERE)
			continue
		run.line(f"{label} {warehouse}", REFUSED, why)
	if not links["stock_warehouses"]:
		run.line("warehouses whose stock the stores show", NOTE, "None named; the market's box is left empty")
	template = links["sales_tax_template"]
	if template:
		found = frappe.db.get_value(
			"Sales Taxes and Charges Template", template, ["company", "disabled"], as_dict=True
		)
		rows = frappe.get_all(
			"Sales Taxes and Charges",
			filters={"parent": template, "parenttype": "Sales Taxes and Charges Template"},
			pluck="included_in_print_rate",
		)
		if not found:
			why = "There is no sales tax template of that name. Name the right one with --tax-template"
		elif found.company != company:
			why = f"It belongs to {found.company}, not to {company}. Name one of {company}'s"
		elif found.disabled:
			why = "It is switched off. A System Manager switches it on, or names another with --tax-template"
		elif not rows:
			why = "It holds no tax lines. Name the one that holds Ghana's taxes with --tax-template"
		elif not all(rows):
			why = (
				"It adds tax on top of the price; the Ghana market takes tax included in the price "
				"(question 16). Name the template with tax included with --tax-template"
			)
		else:
			run.line(f"sales tax template {template} (tax included in the price)", THERE)
			why = None
		if why:
			run.line(f"sales tax template {template}", REFUSED, why)
	else:
		run.line("sales tax template", NOTE, "None named; the market's box is left empty")
	if links["tax_account"]:
		found = frappe.db.get_value(
			"Account", links["tax_account"], ["company", "is_group", "disabled"], as_dict=True
		)
		if not found or found.company != company or found.is_group or found.disabled:
			run.line(
				f"account for tax {links['tax_account']}",
				REFUSED,
				f"It is not an account of {company} that a charge can go to. Name another with --tax-account",
			)
		else:
			run.line(f"account for tax {links['tax_account']}", THERE)
	else:
		run.line(
			"account for tax",
			NOTE,
			"None named, so the market's Account for Tax stays empty: an order the store charged tax "
			"on waits for a person. To choose one later, a System Manager fills it on the market's form",
		)
	for label, field in (
		("for the store's prices", "store_price_list"),
		("for sale prices", "sale_price_list"),
	):
		price_list = links[field]
		if not price_list:
			if field == "store_price_list":
				run.line(f"price list {label}", NOTE, "None named; the market's box is left empty")
			continue
		found = frappe.db.get_value("Price List", price_list, ["selling", "currency"], as_dict=True)
		if not found or not found.selling or found.currency != currency:
			run.line(
				f"price list {label} {price_list}",
				REFUSED,
				f"It is not a selling price list in {currency}. Name another"
				+ (" with --sale-price-list" if field == "sale_price_list" else ""),
			)
		else:
			run.line(f"price list {label} {price_list}", THERE)
	if links["sale_price_list"] and links["sale_price_list"] == links["store_price_list"]:
		run.line(
			f"price list for sale prices {links['sale_price_list']}",
			REFUSED,
			"It is the same as the one for the store's prices. Name a second list, or none",
		)
	return links


def plan_market(run, names, company, links):
	import frappe

	market = names["market"]
	run.section(f"The store app's market {market}")
	wanted = {
		"country": names["country"],
		"currency": names["currency"],
		"language": names["language"],
		"order_company": company,
		"order_warehouse": links["order_warehouse"],
		"sales_tax_template": links["sales_tax_template"],
		"delivery_account": links["delivery_account"],
		"tax_account": links["tax_account"],
		"store_price_list": links["store_price_list"],
		"sale_price_list": links["sale_price_list"],
	}
	others = frappe.get_all(MARKET, filters={"order_company": company, "name": ("!=", market)}, pluck="name")
	if others:
		run.line(
			f"other markets of {company}",
			NOTE,
			f"{', '.join(others)} already use{'s' if len(others) == 1 else ''} this company; left as "
			f"{'it is' if len(others) == 1 else 'they are'}",
		)
	if frappe.db.exists(MARKET, market):
		doc = frappe.get_doc(MARKET, market)
		differences = []
		for field, label in MARKET_BOXES:
			want = wanted[field]
			if want and (doc.get(field) or None) != want:
				differences.append(
					f"{label} is {in_words(field, doc.get(field))}, this script's is {in_words(field, want)}"
				)
		have = [row.warehouse for row in doc.stock_warehouses or []]
		if links["stock_warehouses"] and sorted(have) != sorted(links["stock_warehouses"]):
			differences.append(
				f"{STOCK_BOX} are {', '.join(have) or '(none)'}, this script's are "
				f"{', '.join(links['stock_warehouses'])}"
			)
		if not differences:
			run.line(f"market {market}", THERE)
		for difference in differences:
			run.line(
				f"market {market}",
				NOTE,
				f"{difference}. Left as it is: a System Manager changes it on the market's form if it should",
			)
		return

	def make_market():
		frappe.get_doc(
			{
				"doctype": MARKET,
				"market_name": market,
				**{field: value for field, value in wanted.items() if value},
				"stock_warehouses": [{"warehouse": w} for w in links["stock_warehouses"]],
			}
		).insert()

	run.would(f"market {market}", make_market)
	for field, label in MARKET_BOXES:
		run.entries.append(("section", f"    {label}: {in_words(field, wanted[field])}"))
	run.entries.append(("section", f"    {STOCK_BOX}: {', '.join(links['stock_warehouses']) or '(empty)'}"))


# ---------------------------------------------------------------- the pairing of one store


def find_connection(store):
	"""A Store Connection by its own name, or by the store's name."""
	import frappe

	if not store:
		return None
	if frappe.db.exists(PAIRS_ON, store):
		return store
	found = frappe.get_all(PAIRS_ON, filters={"store_name": store}, pluck="name")
	return found[0] if len(found) == 1 else None


def run_pairing(store, apply=False, commit=True, echo=True, groups=None):
	"""One store's B2BKing groups paired with the set-up's Customer Groups and price lists, by name."""
	run = Run(apply, made="paired", there="already paired", echo=echo)
	plan_pairing(run, store, groups or GHANA["groups"])
	return finish(run, commit)


def plan_pairing(run, store, groups):
	import frappe
	from frappe.utils import cint

	connection = find_connection(store)
	if not connection:
		run.line(
			f"store {store}",
			REFUSED,
			"No Store Connection has that name, or more than one store has it. Give the store's name "
			"as its Store Connection shows it",
		)
		return
	doc = frappe.get_doc(PAIRS_ON, connection)
	shop = doc.store_name or connection
	run.section(f"B2BKing groups on the Store Connection of {shop}")
	rows = doc.b2bking_groups or []
	if not rows:
		run.line(
			f"store {shop}",
			REFUSED,
			"Its Store Connection holds no B2BKing groups yet. A PIM Manager or System Manager presses "
			"Read the B2BKing groups on it (Wholesale and quantity prices), then this is run again",
		)
		return
	wanted = {key(group): (group, price_list) for group, price_list in groups}
	unmatched, changes, at_store = [], [], set()
	for row in rows:
		label = f"B2BKing group {row.group_name or '(no name yet)'} ({row.group_number})"
		if not cint(row.at_store):
			run.line(label, NOTE, "It is no longer at the store; left as it is")
			continue
		pair = wanted.get(key(row.group_name))
		if not pair:
			if row.customer_group and row.price_list:
				run.line(
					label,
					NOTE,
					f"Paired by a person with {row.customer_group} and {row.price_list}; left as it is",
				)
			else:
				unmatched.append(label)
			continue
		at_store.add(key(row.group_name))
		group, price_list = pair
		missing = [
			f"the {kind} {name}"
			for kind, doctype, name in (
				("customer group", "Customer Group", group),
				("price list", "Price List", price_list),
			)
			if not frappe.db.exists(doctype, name)
		]
		if missing:
			run.line(
				label,
				REFUSED,
				f"{upper_first(' and '.join(missing))} {'is' if len(missing) == 1 else 'are'} not on this "
				"site yet. Run the set-up first (this script without --pair-store), then this again",
			)
			continue
		boxes, kept = {}, []
		for field, box, want in (
			("customer_group", "ERPNext Customer Group", group),
			("price_list", "Price List for This Group", price_list),
		):
			have = row.get(field)
			if not have:
				boxes[field] = want
			elif have != want:
				kept.append(f"its {box} is {have}, not {want}; left as it is")
		if boxes:
			changes.append((row.name, boxes))
			run.line(
				f"{label}: Customer Group {boxes.get('customer_group', row.customer_group)}, "
				f"Price List {boxes.get('price_list', row.price_list)}",
				WOULD,
				upper_first("; ".join(kept)),
			)
		elif kept:
			run.line(label, NOTE, upper_first("; ".join(kept)))
		else:
			run.line(f"{label}: Customer Group {group}, Price List {price_list}", THERE)
	if unmatched:
		run.line(
			", ".join(unmatched),
			REFUSED,
			f"{'Its name is' if len(unmatched) == 1 else 'Their names are'} not one of the eight this "
			f"script pairs ({', '.join(g for g, _p in groups)}), so nothing is paired. A System Manager "
			"pairs "
			f"{'it' if len(unmatched) == 1 else 'them'} by hand on the Store Connection (Wholesale and "
			"Quantity Prices), then runs this again",
		)
	absent = [g for g, _p in groups if key(g) not in at_store]
	if absent:
		run.line(
			"not at this store",
			NOTE,
			f"{', '.join(absent)}: nothing to pair for {'it' if len(absent) == 1 else 'them'} here",
		)
	if changes:

		def save_pairs():
			by_row = dict(changes)
			for row in doc.b2bking_groups:
				for field, value in by_row.get(row.name, {}).items():
					row.set(field, value)
			doc.save()

		run.todo.append((f"the pairing on the Store Connection of {shop}", save_pairs))
	run.entries.append(
		(
			"section",
			f"  Send Group Prices to This Store is {'on' if doc.send_group_prices else 'off'}, Set Customers' "
			f"Groups from the Store is {'on' if doc.read_customer_groups else 'off'}: this script never "
			"ticks or unticks them.",
		)
	)


# ---------------------------------------------------------------- from the command line

OPTIONS = {
	"--company": "company",
	"--order-warehouse": "order_warehouse",
	"--stock-warehouses": "stock_warehouses",
	"--tax-template": "sales_tax_template",
	"--tax-account": "tax_account",
	"--sale-price-list": "sale_price_list",
}


def parse(argv):
	site, store, apply, overrides = None, None, False, {}
	i = 0
	while i < len(argv):
		arg = argv[i]
		if arg == "--apply":
			apply = True
		elif arg == "--pair-store" and i + 1 < len(argv):
			store = argv[i + 1]
			i += 1
		elif arg in OPTIONS and i + 1 < len(argv):
			overrides[OPTIONS[arg]] = argv[i + 1]
			i += 1
		elif arg.startswith("-") or site:
			raise SystemExit(__doc__)
		else:
			site = arg
		i += 1
	if not site:
		raise SystemExit(__doc__)
	if store and overrides:
		raise SystemExit("The options name the set-up's records; --pair-store takes none of them.")
	return site, store, apply, overrides


def main(argv):
	site, store, apply, overrides = parse(argv)
	import frappe

	frappe.init(site=site, sites_path=".")
	frappe.connect()
	frappe.set_user("Administrator")
	try:
		import cetech_commerce_bridge

		does = "pairs what is not paired yet" if store else "makes what is missing"
		mode = f"APPLY: {does}" if apply else "DRY RUN: reads only, writes nothing"
		what = f"the pairing of the store {store}" if store else "the set-up for the Ghana market"
		print(
			f"Site {site}, store app {cetech_commerce_bridge.__version__}, Frappe {frappe.__version__}: "
			f"{what}. {mode}.",
			flush=True,
		)
		run = run_pairing(store, apply=apply) if store else run_setup(apply=apply, **overrides)
		if not run.written:
			frappe.db.rollback()
	finally:
		frappe.destroy()
	return 0 if run.ok else 1


if __name__ == "__main__":
	sys.exit(main(sys.argv[1:]))
