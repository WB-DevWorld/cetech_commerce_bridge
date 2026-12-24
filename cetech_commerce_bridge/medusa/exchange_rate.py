# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The day's exchange rate, from ERPNext to a Medusa store (Frank, 24 Dec 2026: selling in dollars).

Medusa takes cedis only from cards in Ghana, so a shop that charges a dollar order in cedis needs the
rate the books use. It is ERPNext's own **Currency Exchange**, which a person enters: from the foreign
currency to the store's, For Selling, with its day. ERPNext's free rate service has no cedi rate.

Off until a System Manager ticks Send the Day's Exchange Rate to This Store; and, as for everything
sent, nothing leaves until the store is Live, its key is Read and Write and Sending to This Store Is
Allowed is ticked.

- **Where it goes.** To CETECH_Medusa's own address for it, ``POST /admin/bridge/exchange-rate`` (its PR 54):
  ``{"from": "usd", "to": "ghs", "rate": "11.25", "date": "2026-12-24", "valid_until": "2026-12-27",
  "source": "ERPNext"}``, once for each currency of its regions that is not that of the connection's
  Selling Price List. The rate is text, so that nobody rounds it. Medusa keeps it as
  ``metadata.cetech_rate`` of the dollar region, where the shop reads it. Until their release has the
  address and the store has a dollar region, it answers 404 and the change stops for a person.
- **When.** Every hour, and soon after a Currency Exchange is saved, when it differs from the last sent.
- **An old rate** stays at the store with its own day, and the connection says that today's is missing.
  ``valid_until`` is the last day it may be used: its day and the connection's Days a Rate May Be Used
  After Its Own Day. Whoever charges by it has to look at that; the store app never dates a rate anew.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, now_datetime, nowdate

from cetech_commerce_bridge.medusa.client import (
	CONNECTION,
	MedusaClient,
	NoKey,
	StoreRefused,
	StoreUnreachable,
	no_key_words,
	why_unreachable,
)
from cetech_commerce_bridge.medusa.tax_lines import last_body, next_revision
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.store_kinds import MEDUSA, stores

RATE = "exchange.rate.save"
EXCHANGE = "Currency Exchange"


def queue_due_stores():
	"""Scheduler, hourly: put a changed rate on the send list for every Medusa store that asks."""
	for store in stores({"send_exchange_rate": 1}, kind=MEDUSA):
		try:
			queue_rates(store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: Medusa exchange rate for {store}")


def on_rate_change(doc, method=None):
	"""A Currency Exchange was saved: look again soon. Only a note: it stops nothing."""
	if stores({"send_exchange_rate": 1}, kind=MEDUSA):
		frappe.enqueue(
			"cetech_commerce_bridge.medusa.exchange_rate.queue_due_stores",
			queue="short",
			enqueue_after_commit=True,
			job_id="bridge-medusa-exchange-rate",
			deduplicate=True,
		)


def queue_rates(store, client=None, commit=True):
	"""Put the newest rate of each foreign currency of one store on the send list, if it changed. Returns counts."""
	counts = frappe._dict(currencies=0, listed=0, unchanged=0, without_a_rate=0)
	home = _home_currency(store)
	if not home:
		_note(
			store,
			_("The connection has no Selling Price List, so the store's currency is not known."),
			commit,
		)
		return counts
	try:
		regions = (client or MedusaClient(store)).regions()
	except NoKey:
		_note(store, no_key_words(), commit)
		return counts
	except StoreUnreachable as exc:
		_note(store, _("The store could not be reached: {0}.").format(why_unreachable(exc)), commit)
		return counts
	except StoreRefused as exc:
		_note(store, _("The store refused the reading ({0}).").format(exc), commit)
		return counts
	days = cint(frappe.db.get_value(CONNECTION, store, "rate_valid_days"))
	words = []
	currencies = {str(region.get("currency_code") or "").upper() for region in regions}
	for currency in sorted(currencies - {"", home}):
		counts.currencies += 1
		rate = newest_rate(currency, home, days)
		if not rate:
			counts.without_a_rate += 1
			words.append(
				_("ERPNext has no selling rate from {0} to {1}: add one under Currency Exchange.").format(
					currency, home
				)
			)
			continue
		words.append(_("1 {0} = {1} {2} of {3}.").format(currency, rate["rate"], home, rate["date"]))
		if rate["date"] != nowdate():
			words.append(_("Today's rate from {0} is not entered yet.").format(currency))
		key = f"rate:{currency.lower()}"
		if last_body(store, key, RATE) == rate:
			counts.unchanged += 1
			continue
		enqueue_change(
			external_instance=store,
			operation=RATE,
			business_key=key,
			payload=rate,
			title=_("Exchange rate: 1 {0} = {1} {2}").format(currency, rate["rate"], home),
			revision=next_revision(store, key, RATE),
		)
		counts.listed += 1
	_note(store, " ".join(words) or _("Every region of the store is in {0}.").format(home), commit)
	return counts


def newest_rate(currency, home, days=0):
	"""What the store is told: ERPNext's newest selling rate up to today, or None. ``days``: how many
	days after its own it may still be used."""
	found = frappe.get_all(
		EXCHANGE,
		filters={
			"from_currency": currency,
			"to_currency": home,
			"for_selling": 1,
			"date": ("<=", nowdate()),
			"exchange_rate": (">", 0),
		},
		fields=["date", "exchange_rate"],
		order_by="date desc, modified desc",
		limit=1,
	)
	if not found:
		return None
	return {
		"from": currency.lower(),
		"to": home.lower(),
		"rate": f"{flt(found[0].exchange_rate):.9f}".rstrip("0").rstrip("."),
		"date": str(getdate(found[0].date)),
		"valid_until": str(add_days(getdate(found[0].date), days)),
		"source": "ERPNext",
	}


def _home_currency(store):
	price_list = frappe.db.get_value(CONNECTION, store, "order_price_list") or frappe.db.get_single_value(
		"Selling Settings", "selling_price_list"
	)
	return frappe.db.get_value("Price List", price_list, "currency") if price_list else None


def _note(store, text, commit):
	frappe.db.set_value(
		CONNECTION,
		store,
		{"last_rate_on": now_datetime(), "last_rate_note": text[:2000]},
		update_modified=False,
	)
	if commit:
		frappe.db.commit()
