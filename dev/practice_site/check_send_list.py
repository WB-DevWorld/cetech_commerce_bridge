"""Checks of the send list after `bench migrate`, from store app 0.2.0 on; of the incoming list from 0.4.0;
of the sender from 0.6.0.

    ../env/bin/python check_send_list.py <site>         the checks. Reads only
    ../env/bin/python check_send_list.py <site> try     also, on a throwaway copy only: put one
                                                        change on the list, run one round, and
                                                        show that it waits and nothing was tried

Run from the bench `sites` folder. `try` refuses a site whose name is the real one. The checks
of the rest of the store app are in cetech_pim's `check_after_migrate.py`.
"""

import sys

import frappe

SITE = sys.argv[1]
TRY = len(sys.argv) > 2 and sys.argv[2] == "try"
if TRY and SITE == "pim.cetechbpa.com":
	sys.exit("`try` is for a throwaway copy, not for the real site.")

frappe.init(site=SITE)
frappe.connect()
frappe.set_user("Administrator")

import cetech_commerce_bridge
from cetech_commerce_bridge.install import BRIDGE_INDEXES
from cetech_commerce_bridge.sending import ATTEMPT, CHANGE, MANAGER_ROLES
from cetech_commerce_bridge.sending.senders import registered_senders

failed = []


def check(label, ok, detail=""):
	print(("ok   " if ok else "FAIL ") + label + (f"  [{detail}]" if detail != "" else ""))
	if not ok:
		failed.append(label)


def one(sql, values=None):
	rows = frappe.db.sql(sql, values or ())
	return rows[0][0] if rows else None


version = cetech_commerce_bridge.__version__
recorded = one("select app_version from `tabInstalled Application` where app_name = 'cetech_commerce_bridge'")
check(f"the site records the store app's installed version, {version}", recorded == version, recorded)

owners = {doctype: frappe.db.get_value("DocType", doctype, "module") for doctype in (CHANGE, ATTEMPT)}
check(
	"the two send list record types are there and belong to the store app",
	all(module == "Commerce Bridge" for module in owners.values()),
	owners,
)

missing = []
for spec in BRIDGE_INDEXES:
	doctype, index_name = spec[0], spec[2]
	if doctype not in (CHANGE, ATTEMPT):
		continue
	found = one(
		"select count(*) from information_schema.statistics "
		"where table_schema = database() and table_name = %s and index_name = %s",
		(f"tab{doctype}", index_name),
	)
	if not found:
		missing.append(index_name)
check("the send list's three indexes are there", not missing, missing or "")

for doctype in (CHANGE, ATTEMPT):
	meta = frappe.get_meta(doctype)
	readers = {row.role for row in meta.permissions if row.read}
	writers = {row.role for row in meta.permissions if row.create or row.write or row.delete}
	check(f"{doctype}: only a PIM Manager or System Manager may read", readers == set(MANAGER_ROLES), readers)
	check(f"{doctype}: nobody may create, change or delete one by hand", not writers, writers or "")
	secrets = [field.fieldname for field in meta.fields if field.fieldtype == "Password"]
	check(f"{doctype}: no field for a password or key", not secrets, secrets or "")

# From 0.6.0 the WooCommerce sender is registered. It sends only to a store that is Live and
# whose Store Connection has a Read and Write key with Sending to This Store Is Allowed ticked.
check(
	"the WooCommerce sender is the only sender",
	registered_senders() == {"woocommerce": "cetech_commerce_bridge.woocommerce.sender.Sender"},
	registered_senders() or "none",
)
open_stores = []
if frappe.db.has_column("Bridge Store Connection", "sending_allowed"):
	for row in frappe.get_all(
		"Bridge Store Connection",
		filters={"sending_allowed": 1, "key_access": "Read and Write"},
		fields=["name", "external_instance"],
	):
		instance = frappe.db.get_value(
			"PIM External Instance", row.external_instance, ["enabled", "outbound_mode"], as_dict=True
		)
		if instance and instance.enabled and instance.outbound_mode == "Live":
			open_stores.append(row.external_instance)
# Not a failure: a store becomes open on the owner's word. Said plainly, so that whoever reads
# the checks knows whether this site can send.
print(
	"note "
	+ (
		"stores this site may send to: " + ", ".join(open_stores)
		if open_stores
		else "this site may send to no store: none is Live with sending allowed"
	)
)
print(f"note send attempts made on this site so far: {frappe.db.count(ATTEMPT)}")

job = frappe.db.get_value(
	"Scheduled Job Type",
	{"method": "cetech_commerce_bridge.sending.worker.process_due"},
	["frequency", "stopped"],
	as_dict=True,
)
check(
	"the round that works the list is scheduled",
	bool(job) and not job.stopped,
	dict(job) if job else "missing",
)

# From 0.3.0: the overview the app's tile opens, its counts and its menu.
if frappe.db.exists("Workspace", "Store App Overview"):
	import cetech_commerce_bridge.hooks as hooks

	cards = frappe.get_all("Number Card", filters={"module": "Commerce Bridge"}, pluck="name")
	check(
		"the store app's tile opens the overview",
		hooks.app_home == "/desk/store-app-overview",
		hooks.app_home,
	)
	incoming = bool(frappe.db.exists("DocType", "Bridge Incoming Message"))
	importing = bool(frappe.db.exists("DocType", "Bridge Store Product"))
	watching = bool(frappe.db.exists("DocType", "Bridge Difference"))
	# From 0.10.0: two order counts, and Store Orders in the menu.
	order_counts = bool(
		frappe.db.exists("DocType", "Bridge Store Connection")
		and frappe.get_meta("Bridge Store Connection").has_field("read_orders_hourly")
	)
	expected_cards = 10 if watching else 9 if importing else 8 if incoming else 6
	expected_cards += 2 if order_counts else 0
	check(f"the overview's {expected_cards} counts are there", len(cards) == expected_cards, sorted(cards))
	broken = []
	for card in cards:
		doc = frappe.get_doc("Number Card", card)
		try:
			from frappe.desk.doctype.number_card.number_card import get_result

			get_result(doc, doc.filters_json)
		except Exception as exc:
			broken.append(f"{card}: {type(exc).__name__}")
	check("every count can be counted", not broken, broken or "")
	labels = frappe.get_all(
		"Sidebar Item", filters={"parent": "Commerce Bridge", "type": "Link"}, pluck="label", order_by="idx"
	)
	receiving = ["Incoming Messages", "Handling Attempts"] if incoming else []
	connections = ["Store Connections"] if frappe.db.exists("DocType", "Bridge Store Connection") else []
	# From 0.12.0: markets.
	if frappe.db.exists("DocType", "Bridge Market"):
		connections.append("Markets")
	# From 0.14.0: the Sales Regions, after the markets that name them.
	if frappe.db.exists("DocType", "Sales Region"):
		connections.append("Sales Regions")
	bringing_in = ["Store Products", "Import Runs"] if importing else []
	if frappe.db.exists("DocType", "Bridge Map Line"):
		bringing_in += ["The Map", "Intake Batches"]
	# From the lane 3 take-in (Take in as imported): its runs and what it could not read.
	if frappe.db.exists("DocType", "Bridge Take-In Run"):
		bringing_in += ["Take-In Runs", "Intake Exceptions"]
	# The report of codes that say something, beside them (checker's look of 30 Nov 2026).
	if frappe.db.exists("Report", "Codes That Say Something"):
		bringing_in.append("Codes That Say Something")
	if frappe.db.exists("DocType", "Bridge Difference"):
		bringing_in += ["Differences", "Alerts"]
	# From 0.12.0: the store's prices beside ERPNext's.
	if frappe.db.exists("DocType", "Bridge Store Price Line"):
		bringing_in.append("Store Price Lines")
	orders = ["Store Orders"] if order_counts else []
	# From 0.11.0: which ERPNext Customer each of a store's customer numbers is.
	if frappe.db.exists("DocType", "Bridge Store Customer"):
		orders.append("Store Customers")
	expected = [
		"Overview",
		*connections,
		"Outgoing Changes",
		"Send Attempts",
		*receiving,
		*orders,
		*bringing_in,
	]
	plans = ["Store Profiles", "Captured Plans"]
	# From 0.12.1: Channels > Product Feeds, after the store plans.
	if frappe.db.exists("DocType", "Bridge Product Feed"):
		plans.append("Product Feeds")
	check("the menu names things in words", labels == [*expected, *plans], labels)
else:
	print("note: no overview on this site; it comes with store app 0.3.0")

by_status = dict(frappe.db.sql(f"select status, count(*) from `tab{CHANGE}` group by status"))
print(f"note: changes on the list: {by_status or 'none'}; attempts recorded: {frappe.db.count(ATTEMPT)}")
unexplained = frappe.db.count(CHANGE, {"status": "Waiting", "held_for": ("in", ("", None))})
check("every waiting change says why it waits", unexplained == 0, unexplained)

# From 0.4.0: the incoming list, its door, and nothing that checks or acts on a message yet.
if frappe.db.exists("DocType", "Bridge Incoming Message"):
	from cetech_commerce_bridge.receiving import HANDLING, MESSAGE
	from cetech_commerce_bridge.receiving.handlers import registered_handlers
	from cetech_commerce_bridge.receiving.receivers import registered_receivers

	for doctype in (MESSAGE, HANDLING):
		meta = frappe.get_meta(doctype)
		readers = {row.role for row in meta.permissions if row.read}
		writers = {row.role for row in meta.permissions if row.create or row.write or row.delete}
		check(f"{doctype}: belongs to the store app", meta.module == "Commerce Bridge", meta.module)
		check(
			f"{doctype}: only a PIM Manager or System Manager may read",
			readers == set(MANAGER_ROLES),
			readers,
		)
		check(f"{doctype}: nobody may create, change or delete one by hand", not writers, writers or "")
	absent = [
		spec[2]
		for spec in BRIDGE_INDEXES
		if spec[0] in (MESSAGE, HANDLING)
		and not one(
			"select count(*) from information_schema.statistics "
			"where table_schema = database() and table_name = %s and index_name = %s",
			(f"tab{spec[0]}", spec[2]),
		)
	]
	check("the incoming list's three indexes are there", not absent, absent or "")
	check(
		"nothing checks or acts on a store's message: the door turns everything away",
		registered_receivers() == {} and registered_handlers() == {},
		{**registered_receivers(), **registered_handlers()} or "",
	)
	round_job = frappe.db.get_value(
		"Scheduled Job Type",
		{"method": "cetech_commerce_bridge.receiving.worker.process_due"},
		["frequency", "stopped"],
		as_dict=True,
	)
	check(
		"the round that works the incoming list is scheduled",
		bool(round_job) and not round_job.stopped,
		dict(round_job) if round_job else "missing",
	)
	by_status = dict(frappe.db.sql(f"select status, count(*) from `tab{MESSAGE}` group by status"))
	print(f"note: messages on the incoming list: {by_status or 'none'}")
else:
	print("note: no incoming list on this site; it comes with store app 0.4.0")

if TRY:
	from cetech_commerce_bridge.sending.outbox import enqueue_change
	from cetech_commerce_bridge.sending.worker import process_due

	print("== one change on the list, on the copy only")
	store = frappe.db.get_value("PIM External Instance", {}, "name", order_by="creation asc")
	if not store:
		print("note: the copy has no External Instance, so no change could be listed")
	else:
		mode = frappe.db.get_value("PIM External Instance", store, "outbound_mode")
		before = frappe.db.count(ATTEMPT)
		listed = enqueue_change(
			external_instance=store,
			operation="rehearsal.send_list.try",
			business_key="rehearsal:one",
			payload={"note": "made by check_send_list.py on a throwaway copy"},
			title="Rehearsal: one change that must wait",
		)
		frappe.db.commit()
		result = process_due()
		change = frappe.db.get_value(CHANGE, listed["name"], ["status", "held_for", "attempts"], as_dict=True)
		print(f"store {store} (Outbound Mode {mode}); the round answered {result}")
		check("the change is on the list and waits", change.status == "Waiting", change.status)
		check("it says why it waits", bool(change.held_for), change.held_for)
		check("no attempt to send was made", change.attempts == 0 and frappe.db.count(ATTEMPT) == before)
		again = enqueue_change(
			external_instance=store,
			operation="rehearsal.send_list.try",
			business_key="rehearsal:one",
			payload={"note": "made by check_send_list.py on a throwaway copy"},
		)
		check(
			"asked for a second time, it is the same line",
			again["name"] == listed["name"] and not again["created"],
		)

frappe.destroy()
print("SEND LIST FAILED: " + "; ".join(failed) if failed else "ALL SEND LIST CHECKS PASSED")
sys.exit(1 if failed else 0)
