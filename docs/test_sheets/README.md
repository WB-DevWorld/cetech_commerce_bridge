# The test sheets

A test sheet is a list of lines, each saying what to do, as which login, and what must be seen on the screen, in the screen's own words. A line passes only when everything it says must be seen is seen.

| Sheet | Feature (the Commerce Bridge brief of 28 November 2026) | Lines | On a real shop |
| --- | --- | --- | --- |
| `DELIVERY_TEST_SHEET.md` | 2. Delivery: the Delivery Engine's record, the draft Delivery Note, telling the shop | 32 | 5 |
| `WHOLESALE_TEST_SHEET.md` | 3. Wholesale through B2BKing: groups, group prices, customers' groups | 29 | 5 |
| `QUANTITY_PRICES_TEST_SHEET.md` | 4. Quantity prices: WoodMart's quantity discounts beside ERPNext's Pricing Rules | 13 | 4 |
| `MARKETS_TEST_SHEET.md` | 5. Markets: company, currency, price lists, warehouses and tax for each store | 23 | 5 |
| `SENDING_TEST_SHEET.md` | 1. Sending. Run by a script, not by hand: against a stand-in shop on the laptop, or against the staging shop with Frank's word and a key. It says how | 32 | |

The first four were written by an independent checker on 30 November 2026 for round 0.12, from the docs alone, and run on a laptop site (`Claude outputs/cb_lanes_2026-11-28/checker_round_0.12/`). They were brought up to date with store app 0.12.1 on 4 December 2026: the lines that failed then now expect what was put right, and each line says which of the checker's lines it was.

Each sheet ends with a part **On a real shop**: the lines that prove the rest of the brief's "proven when" and need the staging shop or a training shop. They are not run from the laptop. Each says what it needs: **a key** (a WooCommerce key for that shop, typed by Frank into the key tool) or **Frank's word** (his yes in the session for that run, because it writes to a shop or places an order there).

## Who runs them

Someone who has **not** seen the store app's code: a person, or an agent given only this folder, the docs under `docs/` and the screens. Not the person who wrote the change being checked. The runner may read the docs; the sheets name the ones each follows. Where a screen says something the sheet does not, the screen is what is recorded.

## Nothing reaches a shop

The laptop site's four stores are stand-ins: no key, an address where nothing answers (`https://127.0.0.1:9`), and not Live, so anything put on the send list waits there. Where a sheet needs a shop's answer (its orders, B2BKing's groups, WoodMart's discounts, the shop's main currency), a step of `dev/test_sheets/` gives it in the shop's own shape, inside the laptop. The customers, people and streets in the made-up orders are made up; their emails end in `@sheets.test`.

While running:

- Do not press **Bring in orders**: the steps read the orders in its place. Never start a background worker (`bench worker`) or the scheduler on the laptop: a worker there serves every site of every session.
- Do not enter a key, change a store's address, or set a store Live.
- Run only the lines of the four laptop sheets. The lines On a real shop are recorded as Not run unless the session gives what they need.

## Make the laptop site

Any bench of the CETECH laptop image (Frappe 16, ERPNext 16, `cetech_pim` and this app) will do, with a site whose name ends in `.localhost`. On Frank's laptop the store app session uses its bench script, `Claude outputs/cb_bench_2026-11-28/cb_bench.sh` (Git Bash; outside this repository), with the database and cache it already runs.

Three names are the runner's choice, one of each for the run: the container (`<container>`), the site (`<site>`, ending in `.localhost`) and the port (`<port>`). The examples below use `cb-sheets`, `cbsheets.localhost` and `8267`; a run beside another session's uses others (the re-run of 4 December 2026 used `cb-rerun`, `cbrerun.localhost` and `8270`). Put yours in place of them everywhere, the logins' addresses included.

```bash
B="Claude outputs/cb_bench_2026-11-28/cb_bench.sh"
bash "$B" bench <container> <port> "<absolute path of the PIM checkout>" "<absolute path of this checkout>"
bash "$B" site <container> <site>      # about 10 minutes
```

The checkouts are mounted read-only and live. To run the two apps' test suites on the same site, run them **before** the step `prepare` (or use another site): the sheets' data changes ERPNext settings the suites do not expect.

## Make the stand-in data

From the root of this checkout, in Git Bash:

```bash
bash dev/test_sheets/run_step.sh <container> <site> prepare
```

`prepare` makes everything the four sheets start from: two companies (Sheets Company, GHS; Sheets Market Company, USD) with warehouses, accounts and two tax templates; six price lists; three Customer Groups; four items with prices and stock; two Pricing Rules; one PIM product for each item; the four stand-in stores (Sheets Delivery Shop, Sheets Wholesale Shop, Sheets Quantity Shop, Sheets Market Shop) with their Store Connections, every new feature on them left off; and four logins, switched off. It first sets the site's time zone to Africa/Accra, before anything is dated (a new laptop site starts in Asia/Kolkata, 5.5 hours ahead, which then shows under every date and time; set later, a site prepared in the evening had its stock and its Item Prices dated tomorrow). It also marks ERPNext's setup as done, with the desk's home page the workspace, as ERPNext's setup wizard leaves it (left at the setup wizard, the desk and the wizard send each other back after a migrate), sets each sheet login's time zone to Africa/Accra, lets each address keep its own sign-in, and allows up to 30 sign-in links an hour for each address (Frappe's own limit is 5). Run again, it leaves what is there as it is. It refuses any site whose name does not end in `.localhost`.

The other steps are named in the sheets' lines, at the moment they are needed:

| Step | Sheet | What it does |
| --- | --- | --- |
| `login <who> [<address>]` | all | Switches one login on and prints a link that signs it in once, within 30 minutes |
| `narrow sales-user` / `narrow sales-manager` | all | Gives the Narrow login only that role |
| `logins-off` | all | Switches the four logins off again |
| `count` | all | The safety counts: the made-up items' price records, each store's send list, send attempts |
| `delivery-orders`, `delivery-cancelled` | Delivery | Reads the made-up orders 8101 to 8108; reads 8105 again, cancelled at the shop |
| `wholesale-groups-first`, `wholesale-groups-again`, `wholesale-groups-odd` | Wholesale | B2BKing's answer: first reading, second reading, an answer not in B2BKing's shape |
| `wholesale-prices-gone`, `wholesale-prices-back` | Wholesale | A person's change to the wholesale price list, and back |
| `wholesale-orders`, `wholesale-price-rules` | Wholesale | Reads the made-up orders 8201 to 8205; reads the store's price rules with the shop's answer |
| `quantity-read-no-helper`, `quantity-read`, `quantity-order` | Quantity prices | Reads the store's price rules without and with the helper's answer; reads order 8301 |
| `market-currency USD\|GHS\|none`, `market-orders`, `market-usd`, `market-list-currency GHS\|USD` | Markets | The shop's main currency in place of Test the connection; orders 8401 to 8407; the second market; a person's change to a price list |

Each sheet can be run alone after `prepare`, in any order; the lines of a sheet in their order. A sheet is run once on a site: its orders, Sales Orders and changes stay. To run it again, make a new site.

## Serve the site and sign in

```bash
bash "$B" serve <container> <site>
```

The site then answers on `<port>` at any address of the laptop. Each login uses its own address, so that its sign-in is kept apart from the others' (a browser keeps one sign-in for each address):

| Login | Roles | Address |
| --- | --- | --- |
| System | System Manager, with ERPNext's Sales User and Accounts User (the docs: a System Manager alone cannot pick price lists, Customer Groups, warehouses or accounts in the store app's boxes) | `http://127.0.0.1:<port>` |
| Sales | Sales Manager, Sales User | `http://localhost:<port>` |
| PIM | PIM Manager | `http://sheets-pim.localhost:<port>` |
| Narrow | Sales User to start with; changed by the step `narrow` between lines | `http://sheets-narrow.localhost:<port>` |

For each: `bash dev/test_sheets/run_step.sh <container> <site> login system http://127.0.0.1:<port>` (then `sales`, `pim`, `narrow`, each with its address from the table; on port 8267 the address may be left out), and open the printed link once, in a browser window of its own. The link signs in once and lasts 30 minutes; it is never written into the results or the evidence. `<address>` in a sheet means that login's address. After the step `narrow`, reload the Narrow login's page. At the end: `logins-off`.

**When a sign-in ends.** A sign-in can end in the middle of a sheet: the page says "Session Expired", or asks to sign in (on 4 December 2026 the System login's ended after a laptop step, before W.19). Run the step `login` for that login again and open the new link in the same window, then go back to the line where it ended. If the new link does not keep the sign-in (the desk shows ERPNext's setup page for a moment, or the sign-in page again), make one more and open it. Each address may open 30 links an hour (after `prepare`); past that, the link's page breaks with an error, and the only cure is to wait until the hour is over, so keep a sign-in rather than making links freely. Record in the results which line it happened at.

## Record the results

One results file for the run, with a part for each sheet. Name it as the task that asked for the run says (the re-run of 4 December 2026 was asked for `RESULTS.md` beside an `evidence` folder); without a word on it, `results_<date>.md` in the evidence folder below.

| # | Result | What was seen |
| --- | --- | --- |
| D.1 | Passed | The two ticks, both off, with their lines as written |
| D.18 | Failed | Expected one box titled Not made. Seen: "..." (the words copied exactly), then the page went to the desk's home |
| DR.1 | Not run | Needs a key |

- **Passed**: everything the line says must be seen was seen. Say briefly what was seen; copy any words that differ, even slightly.
- **Failed**: anything the line expects was not seen, or more was seen than it allows. Copy the words seen exactly and say what was expected instead. Go on with the next line unless the sheet cannot go on.
- **Not run**: say why (the line needs a key or Frank's word; an earlier line failed in a way that stops it).
- Under each sheet, the **wording points**: every on-screen line met that is not plain English, does not say what to do next and who does it, or shows a code (the last line of each sheet).
- At the top: the date, the site, the store app's version and commit (`git log -1 --oneline` in the checkout), the PIM's, who ran it, and for each sheet the counts of Passed, Failed and Not run.

## Where the evidence goes

Outside this repository: in the session's folder on Frank's laptop, `Claude outputs/<the day's folder>/evidence_<the task>/`. There: the results file; each step's output, as printed (`run_step.sh ... | tee "<evidence folder>/<line>_<step>.txt"`); a screenshot or the page's text for each line that is not plain from a step's output, named by its line (`D06_store_order_8101.png`). Never a key, a password or a sign-in link in any of it.

## Kept in this repository

`dev/test_sheets/`: the steps (`sheet_data.py`, which runs one step; `sheets_base.py`, what the sheets share; one file of data for each sheet) and `run_step.sh`. The steps use the store app's own reading code, with a stand-in in place of the shop, and the PIM's test factories; they hold no customer's details and no key.
