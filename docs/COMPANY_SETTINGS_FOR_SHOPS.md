# What a shop that follows ERPNext is given

The contract between the store app and a shop's own team, for a company's delivery days and times. Code: `company_settings/for_shops.py`, and `medusa/delivery_settings.py` for the sending to a Medusa store. Tests: `test_company_settings_for_shops`, `test_medusa_delivery_settings`, `tests/js/test_company_settings.js`. Built on 26 Dec 2026, unreleased, and **off for every shop until a System Manager ticks the box on that shop's Store Connection**.

The owner decided on 26 Dec 2026: **a shop that is not connected to ERPNext is changed by its own admins. For a shop that is connected to ERPNext, the ERPNext admins have the final say.** The form below was agreed among the Medusa, Delivery Engine, Matlao and CETECH storefront teams and ours on Delivery Engine issue 285 the same day.

## The rule that stands above all of it

**Nothing here ever stops a customer ordering or paying.** A shop takes orders and payments at every hour of every day, on closed days too (the owner, 26 Dec 2026). What a shop is given says when goods are delivered. A shop uses it for two things only: the day it promises, and which delivery or collection choices it shows. A shop that cannot read its document, or cannot understand a value in it, keeps the last good one and goes on selling.

## What a shop is given

The finished result, and nothing else. In ERPNext a company's settings hold everywhere, and a storefront, a location, a market or a country keeps only what differs there (`docs/COMPANY_SETTINGS.md`). The store app works out which value holds for a shop. The shop never learns the levels or who wins among them, and never repeats that work.

One document for each company that sells in a store:

```json
{
  "version": 1,
  "company": "the company's name in ERPNext; in a document sent to Medusa, its short code there",
  "as_of": "2026-12-26T18:40:00Z",
  "shop": "the key of your own entry",
  "channels": {
    "*": { "the whole set for the company": "with no exception of any place" },
    "your shop": {
      "timezone": "Africa/Accra",
      "closed_weekdays": ["sunday"],
      "closed": [{ "date": "2027-01-01", "name": "New Year's Day" }],
      "open": [{ "date": "2027-03-06", "name": "We deliver" }],
      "same_day": { "order_by": "15:00", "free_before": "13:00", "counted_from": "payment", "included": false },
      "next_day": { "order_by": "17:00", "counted_from": "payment", "included": true },
      "countries": { "TG": { "the whole set": "for an order sent to that country" } }
    }
  }
}
```

| Field | What it holds |
| --- | --- |
| `version` | `1`. A change that an older reader could misread gets a new number |
| `company` | For a shop that reads its document, the company's name in ERPNext. In a document sent to a Medusa store, the company's short code at Medusa, the one on its stock locations and in its tax lines (`cb`, `cetech`) |
| `as_of` | When the document was worked out, in UTC. Pass over a document that is older than the last one you kept |
| `shop` | The key of your own entry under `channels`, so that you need not know it beforehand. Only in a document that one shop reads |
| `channels["*"]` | The company's values with no exception of any place. For reference: you never need it to complete your own entry |
| `channels[shop]` | **Your whole set.** Every field is there, with the company's values already worked in |
| `timezone` | An IANA name. The clock for every time and day in the set |
| `closed_weekdays` | The days of the week **without** delivery, English names in small letters |
| `closed` | The days without delivery from today for 60 days, each as `{ "date", "name" }`, apart from the days of the week above. `[]` means none. `name` is what staff wrote for the day in ERPNext, or the holiday's name in the company's holiday list; a shop may show it, and the page tells staff to write nothing private there |
| `open` | The days ERPNext itself keeps open although a holiday list or the day of the week would close them, in the same form |
| `same_day.order_by` | Same-day delivery: paid before this time, `"HH:MM"` in 24 hours |
| `same_day.free_before` | The same, when the Same-day delivery costs the customer nothing |
| `next_day.order_by` | Next-day delivery: paid by this time |
| `counted_from` | Always `"payment"`: the time counts from when the order was paid |
| `included` | Whether the minute named still counts. `false`: paid before 15:00:00. `true`: the whole minute, so 17:00:59 is in time and 17:01:00 is late |
| `countries` | Left out unless something differs for a country. Then the whole set for an order sent there, under the country's two-letter code |

### Who has the say over a day

For a shop that follows ERPNext:

1. **A day in `closed` is closed.** The shop's own admin does not open it.
2. **A day in `open` is open,** although its day of the week is in `closed_weekdays` or the shop holds it as a holiday. The shop's own admin does not close it.
3. **Where ERPNext says nothing about a day,** the shop's own admin decides: the shop may add a closed day of its own.

A day on which the place the goods leave from is closed is in `closed` like any other closed day. No mark sets it apart, because every day in `closed` is final.

To deliver on a day that is in `closed`, an ERPNext admin marks it Open on the page Company Settings, for the company or for the one storefront. It then moves to `open` at the next reading.

## The door, for a WooCommerce shop

```
GET /api/method/cetech_commerce_bridge.company_settings.for_shops.read
Authorization: token <api key>:<api secret>
```

- **The key says who asks.** Nothing in the address and no field names a shop or a company. Each shop has an ERPNext login of its own, and the answer is that shop's document.
- **The answer** comes in Frappe's usual envelope: `{ "message": { the document } }`. It holds `"*"` and your own entry, and no other shop's.
- **The login** has one role, **Company Settings Reader**, which may read no record and cannot open ERPNext. Its key and secret reach the shop's team privately, through the owner. They are never written in a repository, an issue or a log. `Bearer` is read by Frappe as an OAuth token: send `token`.
- **What a key looks like.** ERPNext makes the key and the secret itself (Generate Keys on the login): 15 characters each, digits and the small letters a to f. Neither holds a colon, since ERPNext splits the line at it. A reader that allows letters, digits, `-` and `_` is safe.
- **HTTPS only.** The address has no slash at the end and answers a `GET` directly: JSON with 200, 401 or 403, never a sign-in page or a redirect.
- **Refusals.** 401: the key is wrong or was withdrawn. 403: the login has no such role, the box is unticked for the shop, or the request is not a `GET`.
- **Pace.** About one reading an hour, on a schedule, never while a customer waits.

Tried on 26 Dec 2026 on a practice site over HTTP with a shop's own key: 403 without a key, 401 with a wrong key and with `Bearer`, 403 before the box was ticked, 200 with the document after it, 403 for `POST`, and 403 for every record the same key asked for.

**A WooCommerce shop with the Delivery Engine plugin uses only `closed` and `timezone` at first** (its team, 26 Dec 2026). Cut-off times and days of the week stay in the shop's own date rules until the plugin reads them too, so a change of those in ERPNext does not reach such a shop yet. The page Company Settings says so on the storefront's page, under **What the Shop Reads from Here**. For a shop that follows ERPNext the owner's rule covers times and days of the week as well; they are in the document from the first day.

### Switching it on (a System Manager, on the owner's word)

1. Make a User for the shop with the one role **Company Settings Reader** and no other role that opens ERPNext. On the User, **API Access**, **Generate Keys**. The key and secret go to the shop's team privately.
2. On the shop's Store Connection, tab **Delivery and Payments**, section **The Company's Delivery Days and Times**: tick **Let This Shop Read the Company's Delivery Days and Times** and choose **The Shop's Login for Reading Them**. Save.
3. On the page Company Settings, open the shop's storefront. **What the Shop Reads from Here** now says that the reading is switched on.

Saving refuses a login without the role, a login that can open ERPNext's desk, and a login that already reads for another shop. Unticking the box shuts the door at once; the login may keep its role.

## A Medusa store

A Medusa store holds several shops and is paid for several companies. It does not read: it is **sent** one document for each selling company, with one entry for each Medusa sales channel, keyed by the sales channel's id (`for_shops.for_store`), and no `shop` field. With **Several Companies May Sell the Same Product** ticked, each company's entry takes the warehouse on its line of Who Sells in Each Shop as the place its goods leave from. A sales channel with no entry uses `"*"`.

The Medusa team named its side on Delivery Engine issue 285 (26 Dec 2026), and the store app is built to it (`medusa/delivery_settings.py`):

- **The address.** `POST /admin/bridge/delivery-settings`, one document in each request, so one request for each selling company.
- **The key.** The limited key the store app already uses for that Medusa store, sent as for `/admin/bridge/tax-lines`. Until Medusa lets that key use the address, it answers 403.
- **`company`** is the company's short code at Medusa (`cb`, `cetech`), read from the `company` word on its stock locations there, as for tax lines. A company that sells in the store and has no such word is set aside, and the Store Connection says so.
- **What Medusa answers.** 200 when it keeps the document. 200 with `"kept": false` when it already holds one with a newer `as_of`: that is no fault, and the send list says so. 400 for a company it does not know or a form it cannot read, 401 or 403 for the key, 404 while its server does not have the address: each stops for a person on the send list, with what to do. Whenever Medusa says no, it keeps the last good document. The store app shows only the short `type` of Medusa's answer, never its whole message.
- **When.** Every hour a company's document goes on the send list when something in it differs from the last one, and once a day although nothing differs, so that Medusa can tell how old its copy is. Soon after Company Settings or a Holiday List is saved, too. **Send delivery days and times now** on the Store Connection sends every company's again.
- **Only the agreed form leaves.** The store app checks each document against the form above before it goes, and refuses any other field.

### Switching it on for a Medusa store

A System Manager ticks **Send the Company's Delivery Days and Times to This Store** on the store's Store Connection, tab **Delivery and Payments**, section **The Company's Delivery Days and Times**. As for everything sent, nothing leaves until the store is Live, its key is Read and Write and Sending to This Store Is Allowed is ticked. Beside the box the connection says what was last worked out, and for which companies.

Two things come first, and the box stays unticked on every store until both are there:

1. **The owner's word for the address.** The store app writes to a Medusa store only at addresses on a short list that the owner approves (`medusa/client.py`, held by `tests/test_bridge_app.py`). This address is not on it yet. Until it is, saving refuses the tick and nothing can leave for it.
2. **Medusa's receiving side.** Its team builds it after the launch and says on issue 285 when it is on its staging.

Until both are there nothing changes for a Medusa shop: it shows the times in fixed words of its own and keeps its own holiday list, the store app counts an order with ERPNext's values and with both holiday lists, and the draft Sales Order says when the customer read an earlier day (`docs/MEDUSA.md`). So for a company that sells through Medusa, change no time and no day of the week in ERPNext yet.

## What is not built

- Counting an order with the values the order itself carries, once a shop shows ERPNext's values. Until then the store app counts with its own.
- A right for a shop's own admin to change that shop's exception in ERPNext. Today a System Manager or a PIM Manager changes every level.
