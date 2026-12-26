# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Each company's delivery days and times, from ERPNext to a Medusa store.

The owner, 26 Dec 2026: for a shop that is connected to ERPNext, the ERPNext admins have the final
say. A Medusa store holds several shops and is paid for several companies, so it does not read its
days and times as a WooCommerce shop does: it is sent one document for each company that sells in
it, with one entry for each of its sales channels (`company_settings/for_shops.py` works them out;
`docs/COMPANY_SETTINGS_FOR_SHOPS.md` is the contract, and the Medusa team named the address on
Delivery Engine issue 285).

**None of this ever stops a customer ordering or paying.** Medusa uses it for the day it promises
and for which delivery choices it shows.

Off until a System Manager ticks Send the Company's Delivery Days and Times to This Store on the
connection; and, as for everything sent, nothing leaves until the store is Live, its key is Read and
Write and Sending to This Store Is Allowed is ticked. The store app may write to the address by
the owner's word (`medusa/client.py`, `WRITE_PATHS`); were it ever taken off that list, the box
would be refused on save and nothing could leave.

- **Where it goes.** To CETECH_Medusa's own address for it, ``POST /admin/bridge/delivery-settings``,
  one document in each request, with the key the store app already uses. Until Medusa's side lets
  the key use the address it answers 403, and the change stops for a person.
- **Which company at Medusa.** ``company`` is the short word of the company's stock locations at
  Medusa, as for tax lines (``cetech``, ``cb``), not its name in ERPNext. A company that sells in the
  store and has no such word is set aside, and the note on the connection says so.
- **Which shops.** The keys under ``channels`` are Medusa's sales channel ids, from the connection's
  lines, and ``"*"`` for a sales channel that has no entry.
- **When.** Every hour a company's document goes on the send list when something in it differs from
  the last one put there, and once a day although nothing differs, so that Medusa can tell how old
  its copy is. Soon after Company Settings or a Holiday List is saved, too. Medusa keeps the
  document with the newest ``as_of``: an older one that arrives late changes nothing there.
"""

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from cetech_commerce_bridge.company_settings import for_shops
from cetech_commerce_bridge.medusa.client import (
	COMPANY_WORD,
	CONNECTION,
	EVERY_CHANNEL,
	MedusaClient,
	NoKey,
	StoreRefused,
	StoreUnreachable,
	may_send_delivery_settings,
	no_key_words,
	why_unreachable,
)
from cetech_commerce_bridge.medusa.locations import location_map
from cetech_commerce_bridge.medusa.tax_lines import last_body, next_revision
from cetech_commerce_bridge.sending import MANAGER_ROLES
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.store_kinds import MEDUSA, stores

OPERATION = "delivery.settings.save"
SWITCH = "send_delivery_settings"
NOT_ALLOWED_YET = "The store app may not send to Medusa's address for delivery days and times yet: a new address to send to waits for the owner's word."


def queue_due_stores():
	"""Scheduler, hourly: put changed days and times on the send list for every Medusa store that asks."""
	for store in stores({SWITCH: 1}, kind=MEDUSA):
		try:
			queue_documents(store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: Medusa delivery days and times for {store}")


def on_change(doc=None, method=None):
	"""Company Settings or a Holiday List was saved: work the documents out again soon. Only a note:
	it stops nothing."""
	if not stores({SWITCH: 1}, kind=MEDUSA):
		return
	try:
		frappe.enqueue(
			"cetech_commerce_bridge.medusa.delivery_settings.queue_due_stores",
			queue="short",
			enqueue_after_commit=True,
			job_id="bridge-medusa-delivery-settings",
			deduplicate=True,
		)
	except Exception:
		# A closed day is never refused because the queue cannot be reached: the hour's round sends it.
		frappe.log_error(title="Bridge: Medusa delivery days and times could not be queued")


@frappe.whitelist(methods=["POST"])
def send_now(store):
	"""Work out the days and times of one Medusa store now, and send each company's again."""
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
	if not cint(frappe.db.get_value(CONNECTION, store, SWITCH)):
		frappe.throw(
			_("Tick Send the Company's Delivery Days and Times to This Store on the connection first."),
			frappe.ValidationError,
		)
	return queue_documents(store, again=True)


def check_connection(connection):
	"""Store Connection, on save: the box is ticked only once the store app may write to the address."""
	if not cint(connection.get(SWITCH)) or connection.get("store_kind") != MEDUSA:
		return
	if not may_send_delivery_settings():
		frappe.throw(
			_(NOT_ALLOWED_YET) + " " + _("Untick Send the Company's Delivery Days and Times to This Store."),
			frappe.ValidationError,
		)


def queue_documents(store, client=None, commit=True, again=False, now=None):
	"""Put each company's document that changed, or was last made on an earlier day (``again``: every
	company's), on the send list. Returns counts."""
	counts = frappe._dict(companies=0, listed=0, unchanged=0, set_aside=0)
	if not may_send_delivery_settings():
		_note(store, _(NOT_ALLOWED_YET), commit)
		return counts
	documents = for_shops.for_store(store, now=now)
	if not documents:
		_note(
			store,
			_("This store has no Company for Orders yet, so it has no delivery days and times to send."),
			commit,
		)
		return counts
	try:
		locations = location_map(client or MedusaClient(store))
	except NoKey:
		_note(store, no_key_words(), commit)
		return counts
	except StoreUnreachable as exc:
		_note(
			store,
			_("The store could not be reached: {0}. Nothing was worked out.").format(why_unreachable(exc)),
			commit,
		)
		return counts
	except StoreRefused as exc:
		_note(store, _("The store refused the reading ({0}). Nothing was worked out.").format(exc), commit)
		return counts
	problems, said = [], []
	words = words_of_companies(locations, problems)
	for document in documents:
		company = document["company"]
		counts.companies += 1
		word = words.get(company)
		if not word:
			counts.set_aside += 1
			if not any(company in problem for problem in problems):
				problems.append(
					_(
						"{0} sells in this store, and no usable stock location at Medusa carries its short word (company in the location's metadata): nothing is sent for it."
					).format(company)
				)
			continue
		body = {**document, "company": word}
		key = f"delivery:{word}"
		said.append(_("{0} ({1} at Medusa): {2}.").format(company, word, _short(body)))
		if not again and _same_today(last_body(store, key, OPERATION), body):
			counts.unchanged += 1
			continue
		enqueue_change(
			external_instance=store,
			operation=OPERATION,
			business_key=key,
			payload=body,
			title=_("Delivery days and times of {0}: {1}").format(company, _short(body)),
			revision=next_revision(store, key, OPERATION),
		)
		counts.listed += 1
	companies = _("1 company") if counts.companies == 1 else _("{0} companies").format(counts.companies)
	text = [
		_("{0}; {1} put on the send list; {2} unchanged today; {3} set aside.").format(
			companies, counts.listed, counts.unchanged, counts.set_aside
		),
		*said,
		*problems,
	]
	_note(store, " ".join(text), commit)
	return counts


def words_of_companies(locations, problems):
	"""``{ERPNext Company: its short word at Medusa}`` from the store's usable stock locations. A
	word that stands for two companies names neither, and a company with two words is not named."""
	by_word, by_company = {}, {}
	for location in locations.values():
		if location.problem or not location.company_key:
			continue
		by_word.setdefault(location.company_key, set()).add(location.company)
		by_company.setdefault(location.company, set()).add(location.company_key)
	found = {}
	for company, words in sorted(by_company.items()):
		[word, *more] = sorted(words)
		if more:
			problems.append(
				_(
					"{0} has more than one short word on Medusa's stock locations ({1}): nothing is sent for it."
				).format(company, ", ".join(sorted(words)))
			)
		elif len(by_word[word]) > 1:
			problems.append(
				_(
					"The short word {0} is on Medusa stock locations of more than one ERPNext company, {1} among them: nothing is sent for it."
				).format(word, company)
			)
		elif not COMPANY_WORD.match(word):
			problems.append(
				_(
					"The short word of {0} at Medusa ({1}) is not one Medusa takes: small letters, digits, - and _ only. Nothing is sent for it."
				).format(company, word)
			)
		else:
			found[company] = word
	return found


def _same_today(last, body):
	"""Whether the last document put on the list says the same, and was made on the same day (UTC)."""
	if not last:
		return False
	return (
		_without_moment(last) == _without_moment(body) and str(last.get("as_of"))[:10] == body["as_of"][:10]
	)


def _without_moment(body):
	return {key: value for key, value in body.items() if key != "as_of"}


def _short(body):
	shops = len(body["channels"]) - (1 if EVERY_CHANNEL in body["channels"] else 0)
	if not shops:
		return _("one set for every shop")
	if shops == 1:
		return _("the company's set, and 1 shop's own")
	return _("the company's set, and {0} shops' own").format(shops)


def _note(store, text, commit):
	frappe.db.set_value(
		CONNECTION,
		store,
		{"last_delivery_settings_on": now_datetime(), "last_delivery_settings_note": text[:2000]},
		update_modified=False,
	)
	if commit:
		frappe.db.commit()
