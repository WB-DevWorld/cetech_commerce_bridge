"""The store app's set-up for the Ghana market at go-live, from Frank's answers of 5 December 2026.

Questions 6, 16, 19, 42 and 43 of the store app's questions, and input lines B12 to B14 (README beside
this file).

Run on the server, inside the site's backend container, as the container's own user (never as
root), from the bench's `sites` folder, as plain Python. It acts as Administrator. Take a backup
first. The README beside this file gives the exact commands.

	../env/bin/python -W ignore /tmp/ghana_setup.py <site>                          dry run: reads, writes nothing
	../env/bin/python -W ignore /tmp/ghana_setup.py <site> --apply \\
		--order-warehouse "<name>" --stock-warehouses "<name>,<name>"                makes what is missing
	../env/bin/python -W ignore /tmp/ghana_setup.py <site> --pair-store "<store>"   dry run of one store's pairing
	../env/bin/python -W ignore /tmp/ghana_setup.py <site> --pair-store "<store>" --apply

--apply refuses until both warehouses are named on the command line: they are Frank's answers to
questions 37 to 42, which come first. A dry run shows this script's suggestion.

It cannot run through `bench --site <site> execute`: that runs only functions of an installed app
(Frappe 16.52, `frappe.get_attr`: "App ghana_setup is not installed"), and the app does not ship
its `dev` folder.

Options of the set-up, each replacing one name of GHANA below (the company's abbreviation is added
where ERPNext adds it):
	--company <name>  --order-warehouse <name>  --stock-warehouses "<name>,<name>"
	--tax-template <title>  --tax-account <name>  --delivery-account <name>
	--store-price-list <name>  --sale-price-list <name>  --sales-region <name>

The set-up makes, when missing: one selling price list in GHS for each of the training shop's eight
B2BKing groups, named as its group (B2B Users' is the general wholesale list); a Customer Group
heading for wholesale with the eight groups under it, each with its own list as its Default Price
List (question 42); the account for delivery charges under the company's income accounts, with the
Account Type Chargeable (question 43); the Sales Region Ghana (question 19); the store app's market
for Ghana with those links; and the Sales Region tag in ERPNext's accounts (an accounting dimension
on Sales Region, required on no entry). The pairing fills, on one store's Store Connection, each
B2BKing group's ERPNext Customer Group and price list, by the group's name.

Of what exists it changes three boxes only, and only when they are empty: a group's Default Price
List, the delivery account's Account Type, and the market's Sales Region. Any other value there, and
every other difference, is reported and left for a person. So is a price list under the general
list's earlier name, Wholesale: it is never renamed or removed.

ERPNext adds the tag's box to its record types itself, in the background, once the tag is saved. A
later run that finds the tag without all its boxes, and no such work of ERPNext's waiting or running,
adds the missing ones with ERPNext's own function, after everything else of that run is saved: a
change to a table saves what came before it.

What it never does: remove anything; write an Item, stock, a price, a ledger entry or anything at a
shop; tick a switch on a Store Connection. The Sales Region tag is ERPNext's own: ERPNext's code adds
its box to ERPNext's record types, and this script tags no entry.

With --apply it writes everything or nothing: when something is refused, or a record cannot be made
or set, nothing from that run is kept (the tag's missing boxes apart, which come last, after the rest
is saved). A second run makes and sets nothing.

Exit codes:
	0  finished; nothing differs
	1  nothing was written: something was refused, a record could not be made, or the run was stopped
	   before it saved
	2  finished, and records that exist differ from this script's names: they are listed as "differs"
	   and nothing was changed for them (with --apply, what was missing was made)
	3  stopped or failed while saving or after saving: a dry run shows what is on the site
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
	# B12's suggestion for Q16's "the shop's dispatch warehouse for order lines". Not decided: --apply
	# refuses until it is named on the command line (questions 37 to 42).
	"order_warehouse": "Stores",
	# Q16: "its selling warehouses for stock". Not decided, as above.
	"stock_warehouses": ("Stores",),
	# B12.
	"store_price_list": "Standard Selling",
	# Not in the answers. Empty: the stores keep their own sale prices (docs/PRICES.md). To confirm.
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
	# them. B2B Users' list is the general wholesale list (the PIM session's set-up, step B3, makes it
	# too). Each list carries its group's exact name and "Wholesale" is only the heading (plan of 5 Dec
	# 2026, section 7, "Names"; the name "B2B Users" for the general list is to confirm with Frank).
	"heading": "Wholesale",
	"groups": (
		("B2B Users", "B2B Users"),
		("Distributor", "Distributor"),
		("Wholesaler", "Wholesaler"),
		("Reseller", "Reseller"),
		("Retailer", "Retailer"),
		("Contractor", "Contractor"),
		("Corporate", "Corporate"),
		("VIP", "VIP"),
	),
	# Lists made under a name used before, with the list that took over: up to 6 Dec 2026 both set-ups
	# called the general wholesale list "Wholesale". One that is on a site is listed as differs and left
	# as it is: never renamed, never removed, given to no group.
	"earlier_lists": (("Wholesale", "B2B Users"),),
	# Q19, answered 5 Dec 2026 15:56 UTC: revenue, cost and profit for each place a sale is made. The
	# plan of that day, section 1: one Sales Region for each place, Ghana for the Ghana market.
	"sales_region": "Ghana",
}

# The only record types the set-up makes. Of records that exist it fills two empty boxes only (FILLS).
# The pairing changes one thing only: the B2BKing groups table of one Store Connection.
MAKES = ("Customer Group", "Price List", "Account", "Bridge Market", "Sales Region", "Accounting Dimension")
FILLS = (
	("Customer Group", "default_price_list"),
	("Account", "account_type"),
	("Bridge Market", "sales_region"),
)
PAIRS_ON = "Bridge Store Connection"
MARKET = "Bridge Market"
SAVEPOINT = "store_app_ghana_setup"
# Question 43: an account is offered for a charge added by hand to a Sales Order's taxes and charges
# when its type is Tax, Chargeable or Expense Account (`public/js/controllers/accounts.js`, ERPNext
# 16.60.0). No ERPNext check ties the type to the account's root type.
CHARGEABLE = "Chargeable"

WOULD, SET, THERE, DIFFERS, NOTE, REFUSED = "would", "set", "there", "differs", "note", "refused"
DONE, NOTHING_WRITTEN, DIFFERENCES, CHECK_WITH_A_DRY_RUN = 0, 1, 2, 3

# Where a run is, for the closing line when it is stopped: reading, writing, saving or saved.
STAGE = {"now": "reading"}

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
REGION_BOX = "Sales Region"
# A market keeps Frappe's language codes; people read the names (as the market's form shows them).
LANGUAGES = {"en": "English", "fr": "French"}
# Frank's answers that name the warehouses (and the rest of what is "to confirm").
OPEN_QUESTIONS = "questions 37 to 42"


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
	"""A name as compared: capitals and runs of spaces do not count; hyphens and other marks do."""
	return " ".join((name or "").split()).casefold()


def full(name, abbr):
	"""A company record's name as ERPNext keeps it: with the company's abbreviation at the end."""
	if not name:
		return None
	return name if name.endswith(f" - {abbr}") else f"{name} - {abbr}"


def same_name(doctype, name, filters=None, field="name"):
	"""The record whose `field` is `name` apart from capitals and runs of spaces, or None.

	The database already finds a name whatever its capitals and trailing spaces; this also finds
	"B2B  Users" for "B2B Users", so that a second record is never made beside it. "B2B-Users" is
	another name."""
	import frappe

	if not name or not name.strip():
		return None
	pattern = "%".join(
		word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") for word in name.split()
	)
	rows = frappe.get_all(
		doctype,
		filters={**(filters or {}), field: ("like", pattern)},
		fields=sorted({"name", field}),
		order_by="creation asc",
	)
	matching = [row for row in rows if key(row[field]) == key(name)]
	exact = [row for row in matching if row[field] == name]
	return (exact or matching)[0].name if matching else None


def spelt(found, name):
	"""Why a record found under another spelling is still this one."""
	return "" if found == name else f"It is on this site as {found!r}; used as it is"


class Run:
	"""What one run found and does. Lines are kept, printed at the end when echo is on."""

	def __init__(self, apply, made="made", there="already there", echo=True):
		self.apply = apply
		self.made, self.there_word, self.echo = made, there, echo
		self.entries = []
		self.counts = Counter()
		self.todo = []
		self.fills = set()
		# What changes ERPNext's tables, which saves what came before it: done after the rest is saved.
		self.after = []
		self.failed = None
		self.failed_after = None
		self.written = False

	def section(self, text):
		self.entries.append(("section", text))

	def line(self, what, status, why=""):
		self.counts[status] += 1
		self.entries.append(("line", what, status, why))

	def would(self, what, make, why=""):
		self.line(what, WOULD, why)
		self.todo.append((what, make))

	def fill(self, what, change, why=""):
		"""An empty box of a record that exists, to be filled in (FILLS)."""
		self.line(what, SET, why)
		self.todo.append((what, change))
		self.fills.add(what)

	def after_saving(self, what, make, why=""):
		"""Something to make once the rest of the run is saved (`after`)."""
		self.line(what, WOULD, why)
		self.after.append((what, make))

	@property
	def ok(self):
		return not self.counts[REFUSED] and not self.failed

	@property
	def exit_code(self):
		if self.failed_after:
			return CHECK_WITH_A_DRY_RUN
		if not self.ok:
			return NOTHING_WRITTEN
		return DIFFERENCES if self.counts[DIFFERS] else DONE

	def words(self, status):
		if status == WOULD:
			return self.made if self.written else f"would be {self.made}"
		if status == SET:
			return "set" if self.written else "would be set"
		return {THERE: self.there_word, DIFFERS: "differs", NOTE: "note", REFUSED: "refused"}[status]

	def text(self):
		out = []
		for entry in self.entries:
			if entry[0] == "section":
				out.append(entry[1])
				continue
			_kind, what, status, why = entry
			words = self.words(status)
			if self.failed_after and any(what == step for step, _make in self.after):
				words = f"not {self.made}: it failed (below)"
			out.append(f"  {what}: {words}" + (f". {why}" if why else ""))
		return out

	def summary(self):
		c = self.counts
		differ = f"{plural(c[DIFFERS], 'difference')}, " if c[DIFFERS] else ""
		found = f"{c[THERE]} {self.there_word}, {differ}{plural(c[NOTE], 'note')}, {c[REFUSED]} refused"
		if self.failed:
			return [
				f"FAILED while {self.failed}",
				"Nothing from this run was kept, so nothing needs undoing. Put right what it names, then "
				"run the script again.",
			]
		if self.failed_after:
			return [
				f"FAILED after saving, while {self.failed_after}",
				"Everything this run made or set before that was saved. A dry run shows what is on the "
				"site; put right what it names, then run the script again.",
			]
		if not self.apply:
			tail = "Nothing was written."
			if c[REFUSED]:
				tail += f" With --apply nothing would be {self.made} until what was refused is put right."
			setting = f"{c[SET]} would be set, " if c[SET] else ""
			lines = [f"Dry run: {c[WOULD]} would be {self.made}, {setting}{found}.", tail]
		elif c[REFUSED]:
			return [
				f"Nothing was written: {c[REFUSED]} refused.",
				"Put right what was refused, then run the script again.",
			]
		elif not c[WOULD] and not c[SET]:
			lines = [f"Applied: nothing was missing; {found}.", "Nothing needed writing."]
		else:
			setting = f"{c[SET]} set, " if c[SET] else ""
			lines = [f"Applied: {c[WOULD]} {self.made}, {setting}{found}.", "Written."]
		if c[DIFFERS] and not c[REFUSED]:
			lines.append(
				f"Exit code 2: {plural(c[DIFFERS], 'difference')} from this script's names, and nothing was "
				f"changed for {'it' if c[DIFFERS] == 1 else 'them'}. Read the lines marked differs before "
				"going on."
			)
		return lines


def undo():
	"""Back to before this run's writes: to the savepoint or, when the database has already ended the
	transaction (a deadlock, a lost connection), the whole transaction. Nothing has been saved."""
	import frappe

	try:
		frappe.db.rollback(save_point=SAVEPOINT)
	except Exception:
		try:
			frappe.db.rollback()
		except Exception:
			pass  # The connection is gone: the database keeps nothing that was not saved.


def finish(run, commit):
	"""Apply what the run planned, all or nothing, then print what it found."""
	import frappe

	if run.apply and run.ok and run.todo:
		STAGE["now"] = "writing"
		frappe.db.savepoint(SAVEPOINT)
		making = None
		try:
			for step, make in run.todo:
				making = step
				make()
		except Exception as exc:
			undo()
			frappe.clear_messages()
			STAGE["now"] = "reading"
			doing = "setting" if making in run.fills else "making"
			run.failed = f"{doing} {making}: {frappe.utils.strip_html(str(exc)).strip()}"
		except BaseException:
			# Ctrl-C or a stop from outside: back to before the writes, and main() says so.
			undo()
			STAGE["now"] = "reading"
			raise
		else:
			run.written = True
			if commit:
				STAGE["now"] = "saving"
				frappe.db.commit()
				STAGE["now"] = "saved"
	if run.apply and run.ok and run.after:
		make_after_saving(run, commit)
	if run.echo:
		for text in run.text() + run.summary():
			print(text, flush=True)
	return run


def make_after_saving(run, commit):
	"""What changes ERPNext's tables (`Run.after`), once everything else of the run is saved.

	A change to a table saves what came before it (MariaDB; Frappe's `sql_ddl` saves first), and a
	new box saves after it even when its column is there already (Frappe's `updatedb` commits), so
	it cannot be undone with the rest: it comes last, and a failure here says that the rest was saved."""
	import frappe

	STAGE["now"] = "saving"
	making = None
	try:
		for step, make in run.after:
			making = step
			make()
	except Exception as exc:
		try:
			frappe.db.rollback()
		except Exception:
			pass  # The connection is gone: the database keeps nothing that was not saved.
		frappe.clear_messages()
		run.failed_after = f"making {making}: {frappe.utils.strip_html(str(exc)).strip()}"
		return
	run.written = True
	if commit:
		frappe.db.commit()
	STAGE["now"] = "saved"


# ---------------------------------------------------------------- the set-up


def names_with(overrides):
	"""GHANA with the given names in place. `named` says which were given (on the command line)."""
	names = dict(GHANA)
	for field, value in (overrides or {}).items():
		if field not in names:
			raise SystemExit(f"Unknown name {field!r}. Names: {', '.join(names)}.")
		if field == "stock_warehouses" and isinstance(value, str):
			value = tuple(part.strip() for part in value.split(",") if part.strip())
		names[field] = value
	names["named"] = frozenset(overrides or ())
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
	# The lists come first: a group made or set here takes its list as its Default Price List.
	lists = plan_price_lists(run, names, currency)
	plan_groups(run, names, lists)
	delivery = plan_delivery_account(run, names, company, abbr)
	links = plan_market_links(run, names, company, abbr, currency)
	region = plan_sales_region(run, names)
	plan_market(run, names, company, links | {"delivery_account": delivery, "sales_region": region})
	plan_region_tag(run, names, region)


def customer_clash(group):
	"""A customer with the group's name: ERPNext (from 16.60) refuses a Customer Group named like a
	customer, and a customer named like a group (`customer_group.py` validate, `customer.py`
	on_update)."""
	import frappe

	found = frappe.db.get_value("Customer", group, ["name", "customer_name"], as_dict=True)
	if not found:
		return None
	also = f" ({found.customer_name})" if found.customer_name and found.customer_name != found.name else ""
	return (
		f"A customer is named {found.name}{also}, and ERPNext does not allow a Customer Group and a "
		f"customer of one name. Ask Frank which of the two is renamed: the customer {found.name}, or "
		f"the Customer Group {group}, which needs a change to this script. Then the script is run again"
	)


def plan_groups(run, names, lists):
	"""The heading and the eight groups under it, each with its own list as its Default Price List.
	`lists` holds each group's list as it is found on the site or is to be made (plan_price_lists)."""
	import frappe
	from frappe.utils.nestedset import get_root_of

	heading = names["heading"]
	run.section(f"Customer Groups: the heading {heading} and the eight B2BKing groups under it")
	root = get_root_of("Customer Group")
	existing = same_name("Customer Group", heading)
	found = existing and frappe.db.get_value(
		"Customer Group", existing, ["is_group", "parent_customer_group"], as_dict=True
	)
	if found and not found.is_group:
		run.line(
			f"heading {existing}",
			REFUSED,
			"A customer group of that name exists, but customers can be in it: it is not a heading, so "
			"the eight groups cannot go under it. Ask Frank which: a System Manager renames that group in "
			"the tree of Customer Groups, or the heading gets another name (a change to this script). "
			"Then the script is run again",
		)
	elif found:
		why = spelt(existing, heading)
		run.line(
			f"heading {existing} (under {shown(found.parent_customer_group)})", NOTE if why else THERE, why
		)
		heading = existing
	elif not root:
		run.line(
			f"heading {heading}",
			REFUSED,
			"The tree of Customer Groups has no top. Run ERPNext's set-up first",
		)
	elif clash := customer_clash(heading):
		run.line(f"heading {heading}", REFUSED, clash)
	else:

		def make_heading(heading=heading):
			frappe.get_doc(
				{
					"doctype": "Customer Group",
					"customer_group_name": heading,
					"is_group": 1,
					"parent_customer_group": root,
				}
			).insert()

		run.would(f"heading {heading}, under {root}", make_heading)
	for group, price_list in names["groups"]:
		own = lists.get(price_list)
		existing = same_name("Customer Group", group)
		found = existing and frappe.db.get_value(
			"Customer Group",
			existing,
			["is_group", "parent_customer_group", "default_price_list"],
			as_dict=True,
		)
		if found and found.is_group:
			run.line(
				f"customer group {existing}",
				REFUSED,
				"It is a heading in the tree of Customer Groups: a customer cannot be in it, so B2BKing's "
				"group cannot be paired with it. Ask Frank which: a System Manager renames it in the tree, "
				"or the group gets another name (a change to this script). Then the script is run again",
			)
		elif found and key(found.parent_customer_group) != key(heading):
			why = (
				f"It is under {shown(found.parent_customer_group)}, not under {heading}; left there. It "
				"can still be paired. If Frank wants it under the heading, a System Manager moves it in "
				"the tree of Customer Groups"
			)
			if existing != group:
				why = f"{spelt(existing, group)}. {why}"
			run.line(f"customer group {existing}", DIFFERS, why)
			plan_default_list(run, existing, found.default_price_list, own)
		elif found:
			why = spelt(existing, group)
			run.line(f"customer group {existing}", NOTE if why else THERE, why)
			plan_default_list(run, existing, found.default_price_list, own)
		elif clash := customer_clash(group):
			run.line(f"customer group {group}", REFUSED, clash)
		else:

			def make_group(group=group, heading=heading, own=own):
				frappe.get_doc(
					{
						"doctype": "Customer Group",
						"customer_group_name": group,
						"is_group": 0,
						"parent_customer_group": heading,
						"default_price_list": own,
					}
				).insert()

			with_list = f", with Default Price List {own}" if own else ""
			run.would(f"customer group {group}, under {heading}{with_list}", make_group)


def plan_default_list(run, group, current, own):
	"""Question 42: a group that exists takes its own list as its Default Price List, so that a Sales
	Order made by hand for one of its customers starts from the group's prices. Only an empty box is
	filled: another list there is left as it is. No line when its list is refused (`own` is None)."""
	import frappe

	if not own or (current and key(current) == key(own)):
		return
	if current:
		run.line(
			f"customer group {group}",
			DIFFERS,
			f"Its Default Price List is {current}, not {own}; left as it is. If Frank says it should "
			"change, a System Manager changes it on the Customer Group's form",
		)
		return
	what = f"customer group {group}, Default Price List {own}"
	# ERPNext (from 16.60) saves no change to a Customer Group while a customer has its name.
	if clash := customer_clash(group):
		run.line(what, REFUSED, clash)
		return

	def set_default(group=group, own=own):
		doc = frappe.get_doc("Customer Group", group)
		doc.default_price_list = own
		doc.save()

	run.fill(
		what,
		set_default,
		"A Sales Order made by hand for a customer in this group then starts from the same prices the "
		"store gives the group",
	)


def plan_price_lists(run, names, currency):
	"""The groups' lists. Returns each list's name as found on the site or to be made; a refused one
	is left out."""
	import frappe

	run.section(f"Price lists for the B2BKing groups, for selling in {currency}")
	seen, to_make, lists = set(), [], {}
	for _group, price_list in names["groups"]:
		if price_list in seen:
			continue
		seen.add(price_list)
		users = ", ".join(g for g, p in names["groups"] if p == price_list)
		existing = same_name("Price List", price_list)
		found = existing and frappe.db.get_value(
			"Price List", existing, ["selling", "currency", "enabled"], as_dict=True
		)
		if found and (not found.selling or found.currency != currency):
			kind = "not for selling" if not found.selling else f"in {found.currency}"
			run.line(
				f"price list {existing} (for {users})",
				REFUSED,
				f"It exists, but it is {kind}. The group's prices need a selling list in {currency}. Ask "
				"Frank first; if he agrees, a System Manager puts that right on the price list's form. "
				"Then the script is run again",
			)
		elif found and not found.enabled:
			run.line(
				f"price list {existing} (for {users})",
				DIFFERS,
				"It is switched off (Enabled unticked); left as it is. ERPNext refuses a switched-off list "
				"on orders, so the pairing will not use it. If Frank agrees, a System Manager ticks "
				"Enabled on it",
			)
			lists[price_list] = existing
		elif found:
			why = spelt(existing, price_list)
			run.line(f"price list {existing} (for {users})", NOTE if why else THERE, why)
			lists[price_list] = existing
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

			to_make.append(price_list)
			lists[price_list] = price_list
			run.would(
				f"price list {price_list} (for {users}), for selling, in {currency}, with no prices",
				make_list,
			)
	for earlier, now in names["earlier_lists"]:
		existing = same_name("Price List", earlier)
		if not existing or key(earlier) in {key(price_list) for price_list in seen}:
			continue
		run.line(
			f"price list {existing}",
			DIFFERS,
			f"Up to 6 Dec 2026 the general wholesale list was called {earlier}; it is now {now}, named as "
			"its group. This one is left as it is: not renamed, not removed, and given to no group. Ask "
			f"Frank whether its prices move to {now} and whether it is then switched off (Enabled unticked)",
		)
	# ERPNext makes a new selling list the default of Selling Settings when it has none
	# (`price_list.py`, set_default_if_missing): this script would then change a setting.
	if to_make and not frappe.db.get_single_value("Selling Settings", "selling_price_list", cache=False):
		run.line(
			"Selling Settings, Default Price List",
			REFUSED,
			f"It is empty. ERPNext would make the first new list, {to_make[0]}, which holds no prices, the "
			"default for every new quotation, order and till. A System Manager sets Selling Settings' "
			"Default Price List first (ask Frank which; ERPNext's set-up sets Standard Selling). Then the "
			"script is run again",
		)
	return lists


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
	from frappe.utils.nestedset import get_descendants_of

	account_name = names["delivery_account"]
	run.section("The account for delivery charges")
	if not account_name:
		run.line("account for delivery charges", NOTE, "None named; the market's box is left empty")
		return None
	given = full(account_name, abbr)
	plain = account_name[: -len(f" - {abbr}")] if account_name.endswith(f" - {abbr}") else account_name
	existing = same_name("Account", plain, {"company": company}, field="account_name")
	if existing:
		found = frappe.db.get_value(
			"Account",
			existing,
			["name", "parent_account", "is_group", "disabled", "root_type", "company", "account_type"],
			as_dict=True,
		)
		problem = (
			"a group of accounts"
			if found.is_group
			else "switched off (Disabled ticked)"
			if found.disabled
			else f"not an income account (its root type is {shown(found.root_type)})"
			if found.root_type != "Income"
			else None
		)
		if problem:
			run.line(
				f"account {found.name}",
				REFUSED,
				f"It is {problem}: a delivery charge cannot be booked to it. Ask Frank first: a System "
				"Manager can put it right in the chart of accounts, or another is named with "
				"--delivery-account. Then the script is run again",
			)
			return None
		why = spelt(found.name, given)
		run.line(f"account {found.name} (under {shown(found.parent_account)})", NOTE if why else THERE, why)
		plan_account_type(run, found, company)
		return found.name
	parent = income_group(company)
	group = parent and frappe.db.get_value(
		"Account", parent, ["root_type", "is_group", "company", "disabled"], as_dict=True
	)
	if not group or group.root_type != "Income" or not group.is_group or group.company != company:
		run.line(
			f"account {given}",
			REFUSED,
			(
				f"The group that would hold it, {parent}, is not a group of {company}'s income"
				if parent
				else "The company's chart has no group for income (neither the group of its Default "
				"Income Account nor Direct Income)"
			)
			+ ". Ask Frank first: a System Manager can make the account by hand under the company's "
			"income. Then the script is run again",
		)
		return None
	below = get_descendants_of("Company", company)
	if below:
		run.line(
			f"account {given}",
			REFUSED,
			f"{company} has companies under it ({', '.join(below)}): ERPNext would make this account in "
			"each of them too, and this script makes nothing in other companies. Ask Frank first: a "
			"System Manager can make the account by hand. Then the script is run again",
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
				"account_type": CHARGEABLE,
			}
		).insert()

	run.would(f"account {given}, under {parent}, with Account Type {CHARGEABLE}", make_account)
	return given


def plan_account_type(run, found, company):
	"""Question 43: the delivery account that exists takes the Account Type Chargeable, so that ERPNext
	offers it when a delivery charge is added by hand to a Sales Order's taxes and charges. It changes
	no figure. Only an empty box is filled: another type there is left as it is."""
	import frappe
	from frappe.utils.nestedset import get_descendants_of

	if found.account_type == CHARGEABLE:
		return
	if found.account_type:
		run.line(
			f"account {found.name}",
			DIFFERS,
			f"Its Account Type is {found.account_type}, not {CHARGEABLE}; left as it is. If Frank says it "
			"should change, a System Manager changes it in the chart of accounts",
		)
		return
	what = f"account {found.name}, Account Type {CHARGEABLE}"
	# Saving the account, ERPNext changes or makes the account of this name in every company under it
	# (`account.py`, validate_root_company_and_sync_account_to_children).
	below = get_descendants_of("Company", company)
	if below:
		run.line(
			what,
			REFUSED,
			f"{company} has companies under it ({', '.join(below)}): ERPNext would change or make this "
			"account in each of them too, and this script changes nothing in other companies. Ask Frank "
			"first: a System Manager can set the Account Type by hand. Then the script is run again",
		)
		return

	def set_type(name=found.name):
		doc = frappe.get_doc("Account", name)
		doc.account_type = CHARGEABLE
		doc.save()

	run.fill(
		what,
		set_type,
		"ERPNext then offers it when a delivery charge is added by hand to a Sales Order's taxes and charges",
	)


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
	unnamed = [
		option
		for field, option in (
			("order_warehouse", "--order-warehouse"),
			("stock_warehouses", "--stock-warehouses"),
		)
		if field not in names["named"]
	]
	if unnamed:
		run.line(
			"the market's warehouses",
			REFUSED if run.apply else NOTE,
			f"Not named with {' and '.join(unnamed)}, so the lines below show this script's suggestion, "
			f"which is not decided. They are Frank's answers to {OPEN_QUESTIONS}; the run that makes "
			"the market names them" + ("" if run.apply else ". --apply refuses until then"),
		)
	for label, option, warehouse in [
		("warehouse for order lines", "--order-warehouse", links["order_warehouse"])
	] + [
		("warehouse whose stock the stores show", "--stock-warehouses", w) for w in links["stock_warehouses"]
	]:
		found = frappe.db.get_value("Warehouse", warehouse, ["company", "is_group", "disabled"], as_dict=True)
		if not found:
			why = f"There is no warehouse of that name. Name the right one with {option}"
		elif found.company != company:
			why = f"It belongs to {found.company}, not to {company}. Name one of {company}'s with {option}"
		elif found.is_group or found.disabled:
			why = (
				"It is a group of warehouses or switched off: stock cannot be kept in it. Name another "
				f"with {option}"
			)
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
			why = f"It belongs to {found.company}, not to {company}. Name one of {company}'s with --tax-template"
		elif found.disabled:
			why = (
				"It is switched off. Ask Frank first: a System Manager can switch it on, or another is "
				"named with --tax-template"
			)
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
			"on waits for a person. Which account, if any, is Frank's choice; a System Manager then fills "
			"it on the market's form",
		)
	for label, field, option in (
		("for the store's prices", "store_price_list", "--store-price-list"),
		("for sale prices", "sale_price_list", "--sale-price-list"),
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
				f"It is not a selling price list in {currency}. Name another with {option}",
			)
		else:
			run.line(f"price list {label} {price_list}", THERE)
	if links["sale_price_list"] and links["sale_price_list"] == links["store_price_list"]:
		run.line(
			f"price list for sale prices {links['sale_price_list']}",
			REFUSED,
			"It is the same as the one for the store's prices. Name a second list with "
			"--sale-price-list, or none",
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
		# Question 19: compared and filled for a market that exists by plan_region_tag, not here.
		"sales_region": links.get("sales_region"),
	}
	existing = same_name(MARKET, market)
	others = frappe.get_all(
		MARKET, filters={"order_company": company, "name": ("!=", existing or market)}, pluck="name"
	)
	if others:
		run.line(
			f"other markets of {company}",
			NOTE,
			f"{', '.join(others)} already use{'s' if len(others) == 1 else ''} this company; left as "
			f"{'it is' if len(others) == 1 else 'they are'}",
		)
	if existing:
		doc = frappe.get_doc(MARKET, existing)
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
			why = spelt(existing, market)
			run.line(f"market {existing}", NOTE if why else THERE, why)
		for difference in differences:
			run.line(
				f"market {existing}",
				DIFFERS,
				f"{difference}. Left as it is; if Frank says it should change, a System Manager changes "
				"it on the market's form",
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
	run.entries.append(("section", f"    {REGION_BOX}: {shown(wanted['sales_region'])}"))


# ---------------------------------------------------------------- the Sales Region (question 19)

REGION = "Sales Region"
DIMENSION = "Accounting Dimension"
# ERPNext's own work that adds a dimension's box to its record types. ERPNext starts it in the
# background when a dimension is saved (`accounting_dimension.py`, on_update; ERPNext 16.51.1 and
# 16.60.0), and Frappe names the work after the function.
ADDS_THE_BOXES = (
	"erpnext.accounts.doctype.accounting_dimension.accounting_dimension.make_dimension_in_accounting_doctypes"
)


def region_missing():
	"""Why this site's store app cannot hold a Sales Region yet, or None."""
	import frappe

	if frappe.db.exists("DocType", REGION) and frappe.get_meta(MARKET).has_field("sales_region"):
		return None
	return (
		"The store app on this site has no Sales Region yet: it comes with a later version than the "
		"one installed. The store app is upgraded first; then the script is run again"
	)


def plan_sales_region(run, names):
	"""The market's Sales Region (question 19). Returns its name, found or to be made, or None."""
	import frappe

	region = " ".join((names["sales_region"] or "").split())
	run.section("The Sales Region of the market: the place its sales are made, for profit per place")
	if not region:
		run.line(
			"sales region",
			NOTE,
			"None named; the market's Sales Region is left empty, so the store app tags no order",
		)
		return None
	if problem := region_missing():
		run.line(f"sales region {region}", REFUSED, problem)
		return None
	existing = same_name(REGION, region, field="region_name")
	if existing:
		why = spelt(existing, region)
		run.line(f"sales region {existing}", NOTE if why else THERE, why)
		return existing

	def make_region(region=region):
		frappe.get_doc({"doctype": "Sales Region", "region_name": region}).insert()

	run.would(f"sales region {region}", make_region)
	return region


def plan_region_tag(run, names, region):
	"""The market's Sales Region box when the market exists, and the Sales Region tag in ERPNext's
	accounts: an accounting dimension on Sales Region, required on no entry, and its box on each of
	ERPNext's record types. Made only when a region is named. Nothing of ERPNext's that exists is
	changed."""
	import frappe

	run.section("The Sales Region tag in ERPNext's accounts")
	if problem := region_missing():
		# Said once: with a region named, plan_sales_region has refused already.
		if not (names["sales_region"] or "").strip():
			run.line("the Sales Region tag", REFUSED, problem)
		return
	market = same_name(MARKET, names["market"])
	if market and region:
		plan_market_region(run, market, region)
	found = frappe.db.get_value(
		DIMENSION, {"document_type": REGION}, ["name", "fieldname", "disabled"], as_dict=True
	)
	what = "the Sales Region tag"
	if not found and not region:
		# Review of 0.14.0, finding 4: with no region named nothing would be tagged, so ERPNext's
		# record types are not given the box either.
		run.line(
			what,
			NOTE,
			"Not made: no Sales Region is named, so no order would be tagged, and ERPNext's record "
			"types are left as they are. To make it, run the script again with --sales-region",
		)
		return
	if not found:
		other = frappe.db.get_value(DIMENSION, REGION, "document_type")
		if other:
			run.line(
				what,
				REFUSED,
				f"ERPNext already has an accounting dimension named {REGION}, for {other}, so it cannot "
				"make a second of that name. Ask Frank first: a System Manager renames or removes that "
				"one in ERPNext. Then the script is run again",
			)
			return

		def make_tag():
			frappe.get_doc(
				{"doctype": "Accounting Dimension", "document_type": REGION, "label": REGION}
			).insert()

		run.would(
			f"{what}, an accounting dimension on Sales Region required on no entry",
			make_tag,
			"ERPNext then adds its Sales Region box to its record types by itself, in the background, "
			"once this run is saved. A dry run afterwards shows whether all of them have it",
		)
		return
	what = f"{what} (accounting dimension {found.name})"
	if found.disabled:
		run.line(
			what,
			DIFFERS,
			"It is switched off in ERPNext: its boxes are read-only, and the store app puts no Sales "
			"Region on its drafts. Left as it is; if Frank wants it on, a System Manager switches it on "
			"in ERPNext's Accounting Dimension list",
		)
		return
	run.line(what, THERE)
	required = sorted(
		{
			row.company
			for row in frappe.get_all(
				"Accounting Dimension Detail",
				filters={"parent": found.name, "parenttype": DIMENSION},
				fields=["company", "mandatory_for_pl", "mandatory_for_bs"],
			)
			if row.mandatory_for_pl or row.mandatory_for_bs
		}
	)
	if required:
		run.line(
			what,
			NOTE,
			f"It is required on entries of {', '.join(required)}; left as it is. Whether it is required "
			"is Frank's choice: this script makes it required on none",
		)
	plan_tag_boxes(run, found.name, found.fieldname)


def plan_market_region(run, market, region):
	"""Question 19: a market that exists takes the Sales Region when its box is empty. Another one
	there is left as it is."""
	import frappe

	current = frappe.db.get_value(MARKET, market, "sales_region")
	if current and key(current) == key(region):
		run.line(f"market {market}, {REGION_BOX} {current}", THERE)
		return
	if current:
		run.line(
			f"market {market}",
			DIFFERS,
			f"Its {REGION_BOX} is {current}, not {region}; left as it is. If Frank says it should change, "
			"a System Manager changes it on the market's form",
		)
		return

	def set_region(market=market, region=region):
		doc = frappe.get_doc(MARKET, market)
		doc.sales_region = region
		doc.save()

	run.fill(
		f"market {market}, {REGION_BOX} {region}",
		set_region,
		"Its stores' draft Sales Orders then carry it, once the tag below is set up",
	)


def plan_tag_boxes(run, dimension, field):
	"""The tag's box on each of ERPNext's record types for dimensions (its hook
	`accounting_dimension_doctypes`). ERPNext adds them itself in the background; what is missing
	while none of that work is waiting or running is added with ERPNext's own function, last."""
	import frappe

	# Each app adds its own to the hook, and two may name the same one (Lending names Sales Invoice).
	doctypes = [
		d
		for d in dict.fromkeys(frappe.get_hooks("accounting_dimension_doctypes"))
		if frappe.db.exists("DocType", d)
	]
	missing = [d for d in doctypes if not frappe.get_meta(d).has_field(field)]
	where = f"the Sales Region box on ERPNext's {plural(len(doctypes), 'record type')}"
	if not missing:
		run.line(where, THERE)
		return
	which = ", ".join(missing[:4]) + (f" and {len(missing) - 4} more" if len(missing) > 4 else "")
	busy = erpnext_still_adding()
	if busy is None:
		run.line(
			where,
			NOTE,
			f"Missing on {len(missing)} ({which}). The site's queue of background work could not be "
			"read, so this run cannot tell whether ERPNext is still adding them, and adds none. Run the "
			"dry run again in a few minutes; if they are still missing, ask whoever runs the server to "
			"check the site's background workers",
		)
		return
	if busy:
		run.line(
			where,
			NOTE,
			f"Missing on {len(missing)} ({which}): ERPNext is still adding them in the background. Run "
			"the dry run again in a few minutes",
		)
		return

	def add_boxes(dimension=dimension, missing=tuple(missing)):
		from erpnext.accounts.doctype.accounting_dimension.accounting_dimension import (
			make_dimension_in_accounting_doctypes,
		)

		make_dimension_in_accounting_doctypes(frappe.get_doc(DIMENSION, dimension), doclist=list(missing))

	run.after_saving(
		f"the Sales Region box on {len(missing)} of ERPNext's {plural(len(doctypes), 'record type')} "
		f"({which})",
		add_boxes,
		"ERPNext did not add them in the background, and none of that work is waiting or running. They "
		"are added with ERPNext's own function, after the rest of this run is saved",
	)


def erpnext_still_adding():
	"""Whether ERPNext's background work that adds a dimension's boxes is waiting or running for this
	site. None when the site's queue cannot be read."""
	import frappe
	from frappe.utils.background_jobs import get_queue, get_queue_list, get_running_jobs_in_queue

	try:
		queues = [get_queue(name) for name in get_queue_list()]
		jobs = [job for queue in queues for job in [*queue.jobs, *get_running_jobs_in_queue(queue)]]
	except Exception:
		return None
	for job in jobs:
		try:
			kwargs = job.kwargs or {}
		except Exception:
			continue  # Work that cannot be read here is not ERPNext's work for this site.
		if kwargs.get("site") == frappe.local.site and kwargs.get("job_name") == ADDS_THE_BOXES:
			return True
	return False


# ---------------------------------------------------------------- the pairing of one store


def find_connection(store):
	"""A Store Connection by its own name, or by the store's name."""
	import frappe

	if not store or not store.strip():
		return None
	if frappe.db.exists(PAIRS_ON, store):
		return store
	found = frappe.get_all(PAIRS_ON, filters={"store_name": store}, pluck="name")
	return found[0] if len(found) == 1 else None


def run_pairing(store, apply=False, commit=True, echo=True, **overrides):
	"""One store's B2BKing groups paired with the set-up's Customer Groups and price lists, by name.
	The overrides are the set-up's names (the tests' own); the command line gives none."""
	run = Run(apply, made="paired", there="already paired", echo=echo)
	plan_pairing(run, store, names_with(overrides))
	return finish(run, commit)


def plan_connection(run, doc, shop, names):
	"""What the Store Connection must be before its groups are paired: in the market, in its
	currency, and not yet sending group prices (pairing would change what goes out)."""
	market, currency = names["market"], names["currency"]
	where = f"store {shop}"
	existing = same_name(MARKET, market)
	if not existing:
		run.line(
			where,
			REFUSED,
			f"The market {market} is not on this site yet. Run the set-up first (this script without "
			"--pair-store), then the pairing again",
		)
	elif doc.market != existing:
		run.line(
			where,
			REFUSED,
			f"Its Market is {shown(doc.market)}, not {existing}. A System Manager chooses {existing} in "
			"the Market box of its Store Connection and saves it; then the script is run again",
		)
	if not doc.store_main_currency:
		run.line(
			where,
			REFUSED,
			"The store's main currency has not been read yet. A System Manager presses Test the "
			"connection on its Store Connection; then the script is run again",
		)
	elif doc.store_main_currency != currency:
		run.line(
			where,
			REFUSED,
			f"The store's main currency is {doc.store_main_currency}, not {currency}: the groups' price "
			f"lists in {currency} cannot serve it. Ask Frank; nothing is paired",
		)
	if doc.send_group_prices:
		run.line(
			where,
			REFUSED,
			"Send Group Prices to This Store is ticked, so pairing now would start sending group prices "
			"in the next round. Ask Frank first: a System Manager unticks it, the script is run, and it "
			"is ticked again on Frank's word",
		)


def plan_pairing(run, store, names):
	import frappe
	from frappe.utils import cint

	groups = names["groups"]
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
	plan_connection(run, doc, shop, names)
	rows = doc.b2bking_groups or []
	if not rows:
		run.line(
			f"store {shop}",
			REFUSED,
			"Its Store Connection holds no B2BKing groups yet. A PIM Manager or System Manager presses "
			"Read the B2BKing groups on it (Wholesale and quantity prices), then the script is run again",
		)
		return
	wanted = {key(group): (group, price_list) for group, price_list in groups}
	at_store = [row for row in rows if cint(row.at_store)]
	same = {}
	for row in at_store:
		same.setdefault(key(row.group_name), []).append(row)
	unmatched, changes, seen = [], [], set()

	def label_of(row):
		return f"B2BKing group {row.group_name or '(no name yet)'} ({row.group_number})"

	for row in rows:
		label = label_of(row)
		if not cint(row.at_store):
			run.line(label, NOTE, "It is no longer at the store; left as it is")
			continue
		pair = wanted.get(key(row.group_name))
		if not pair:
			if row.customer_group or row.price_list:
				run.line(
					label,
					NOTE,
					f"Not one of the eight; paired by a person (Customer Group {shown(row.customer_group)}, "
					f"Price List {shown(row.price_list)}); left as it is",
				)
			else:
				unmatched.append(label)
			continue
		seen.add(key(row.group_name))
		group, price_list = pair
		twins = same[key(row.group_name)]
		if len(twins) > 1:
			if row is twins[0] and any(not (r.customer_group or r.price_list) for r in twins):
				run.line(
					" and ".join(label_of(r) for r in twins),
					REFUSED,
					"Their names are the same apart from capitals and spaces, so the script cannot tell "
					f"which one is {group}; nothing is paired. Ask Frank which; a System Manager fills the "
					"boxes of each by hand on the Store Connection (Wholesale and Quantity Prices). Then "
					"the script is run again",
				)
			elif row is twins[0]:
				run.line(
					" and ".join(label_of(r) for r in twins),
					NOTE,
					"Their names are the same apart from capitals and spaces; each was paired by a person; "
					"left as they are",
				)
			continue
		found_group = same_name("Customer Group", group)
		found_list = same_name("Price List", price_list)
		missing = [
			f"the {kind} {name}"
			for kind, name, found in (
				("customer group", group, found_group),
				("price list", price_list, found_list),
			)
			if not found
		]
		if missing:
			run.line(
				label,
				REFUSED,
				f"{upper_first(' and '.join(missing))} {'is' if len(missing) == 1 else 'are'} not on this "
				"site yet. Run the set-up first (this script without --pair-store), then the pairing again",
			)
			continue
		if not cint(frappe.db.get_value("Price List", found_list, "enabled")):
			run.line(
				label,
				REFUSED,
				f"The price list {found_list} is switched off (Enabled unticked), and ERPNext refuses it on "
				"orders. Ask Frank first: a System Manager can tick Enabled on it. Then the pairing is run "
				"again",
			)
			continue
		group, price_list = found_group, found_list
		have = {"customer_group": row.customer_group, "price_list": row.price_list}
		want = {"customer_group": group, "price_list": price_list}
		other = [
			f"its {box} is {have[field]}, not {want[field]}"
			for field, box in (
				("customer_group", "ERPNext Customer Group"),
				("price_list", "Price List for This Group"),
			)
			if have[field] and key(have[field]) != key(want[field])
		]
		if other:
			# A person paired it differently: the row is left whole, its empty box too.
			run.line(label, NOTE, f"Paired by a person: {'; '.join(other)}; left as it is")
			continue
		boxes = {field: value for field, value in want.items() if not have[field]}
		if boxes:
			changes.append((row.name, boxes))
			run.line(f"{label}: Customer Group {group}, Price List {price_list}", WOULD)
		else:
			run.line(f"{label}: Customer Group {group}, Price List {price_list}", THERE)
	if unmatched:
		run.line(
			", ".join(unmatched),
			REFUSED,
			f"{'Its name is' if len(unmatched) == 1 else 'Their names are'} not one of the eight this "
			f"script pairs ({', '.join(g for g, _p in groups)}), so nothing is paired. Ask Frank how "
			f"{'it is' if len(unmatched) == 1 else 'they are'} paired; a System Manager fills at least "
			f"one box of {'it' if len(unmatched) == 1 else 'each'} by hand on the Store Connection "
			"(Wholesale and Quantity Prices), and the script then leaves "
			f"{'it as it is' if len(unmatched) == 1 else 'them as they are'}. Then the script is run again",
		)
	absent = [g for g, _p in groups if key(g) not in seen]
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
	"--delivery-account": "delivery_account",
	"--store-price-list": "store_price_list",
	"--sale-price-list": "sale_price_list",
	"--sales-region": "sales_region",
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
			if not store.strip():
				raise SystemExit("--pair-store needs the store's name, as its Store Connection shows it.")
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
	if store is not None and overrides:
		raise SystemExit("The options name the set-up's records; --pair-store takes none of them.")
	return site, store, apply, overrides


def say(text):
	"""A closing line, on the screen even when the output it was piped into is gone."""
	for stream in (sys.stdout, sys.stderr):
		try:
			print(text, file=stream, flush=True)
			return
		except Exception:
			continue


def stopped(exc):
	"""The closing line and exit code of a run stopped by an error or by Ctrl-C."""
	import traceback

	import frappe

	stage = STAGE["now"]
	if stage in ("reading", "writing"):
		try:
			frappe.db.rollback()
		except Exception:
			pass  # The connection is gone: the database keeps nothing that was not saved.
	if not isinstance(exc, KeyboardInterrupt):
		try:
			traceback.print_exception(exc)
		except Exception:
			pass
	if stage == "saved":
		say("Stopped after everything was written and saved. A dry run shows what is on the site.")
		return CHECK_WITH_A_DRY_RUN
	if stage == "saving":
		say("Stopped while saving. A dry run shows whether this run's records were kept.")
		return CHECK_WITH_A_DRY_RUN
	say("Stopped: nothing from this run was kept. It can be run again.")
	return NOTHING_WRITTEN


def main(argv):
	site, store, apply, overrides = parse(argv)
	import frappe

	STAGE["now"] = "reading"
	frappe.init(site=site, sites_path=".")
	frappe.connect()
	frappe.set_user("Administrator")
	try:
		import cetech_commerce_bridge

		if store is not None:
			does, what = "pairs what is not paired yet", f"the pairing of the store {store}"
		else:
			does, what = "makes what is missing", "the set-up for the Ghana market"
		mode = f"APPLY: {does}" if apply else "DRY RUN: reads only, writes nothing"
		print(
			f"Site {site}, store app {cetech_commerce_bridge.__version__}, Frappe {frappe.__version__}, "
			f"as Administrator: {what}. {mode}.",
			flush=True,
		)
		run = run_pairing(store, apply=apply) if store is not None else run_setup(apply=apply, **overrides)
		if not run.written:
			frappe.db.rollback()
		return run.exit_code
	except SystemExit:
		raise
	except BaseException as exc:
		return stopped(exc)
	finally:
		try:
			frappe.destroy()
		except Exception:
			pass


if __name__ == "__main__":
	sys.exit(main(sys.argv[1:]))
