# The store app's set-up for the Ghana market at go-live

`ghana_setup.py` makes, on the new site, what the store app needs for the Ghana market and for wholesale, from Frank's answers of 5 December 2026: questions 6 and 16 of the store app's questions (`Claude outputs/cb_lanes_2026-11-28/QUESTIONS_FOR_FRANK.md`), and input lines B12 to B14 (`Claude outputs/go_live_72h_2026-11-27/02_INPUTS_FROM_FRANK.md`).

It is not part of the app: the image leaves out `dev/`. Copy the file to the server for the run.

## What it makes, when missing

| What | Name | From |
| --- | --- | --- |
| A Customer Group heading | **Wholesale**, under All Customer Groups | Q6 |
| Eight Customer Groups, under Wholesale | **B2B Users, Distributor, Wholesaler, Reseller, Retailer, Contractor, Corporate, VIP** | Q6; the training shop's eight B2BKing groups, read on 5 Dec 2026 |
| Eight selling price lists, in GHS, with no prices | **Wholesale** (for B2B Users), **Distributor, Wholesaler, Reseller, Retailer, Contractor, Corporate, VIP** | Q6: one list for each group, named after it; B2B Users takes the general wholesale list |
| The account for delivery charges | **Delivery Income - CETECH**, under the group of the company's Default Income Account (Direct Income - CETECH) | B13 |
| The store app's market | **Ghana**, see below | Q16, B12 |

The market Ghana:

| Box | Value | |
| --- | --- | --- |
| Country, Currency, Language | Ghana, GHS, English | |
| Company for Orders | CETECH Ghana | Q16: the company the ERPNext set-up made (its name read on the copy of production, 4 Dec 2026) |
| Warehouse for Order Lines | Stores - CETECH | **To confirm**: B12's default for "the shop's dispatch warehouse" |
| Sales Tax Template | Inclusive - Ghana Standard Sales 2026 - CETECH | Q16: production's template with tax included in the price |
| Account for Delivery Charges | Delivery Income - CETECH | B13 |
| Account for Tax | empty | **To confirm**: the set-up keeps VAT, NHIL and GETFund in three accounts and names none for a store's tax. Empty: an order the store charged tax on waits for a person. The shops work out no tax today (read 4 Dec), so the template does the tax |
| Warehouses Whose Stock the Stores Show | Stores - CETECH | **To confirm**: "its selling warehouses"; the new site has one selling warehouse |
| Price List for the Store's Prices | Standard Selling | B12 |
| Price List for Sale Prices | empty | **To confirm**: not in the answers; empty keeps the shops' own sale prices |

Also **to confirm**: the price lists' names (one name for a group and its list, as Q6 proposed; "Wholesaler" and "Wholesale" sit side by side).

The company, the warehouses, the template and Standard Selling are not made: they come from the site. A run refuses, saying which, when one is missing or does not fit (another company's, a template that adds tax on top, a list not for selling in GHS).

The PIM session's ERPNext set-up (`cetech_pim/dev/erpnext_setup/setup_settings.py`) also makes the Wholesale list (its step B3) and Delivery Income (step B9), in the same shape and place. Either may run first: tried both ways on the laptop, and each finds the other's as already there.

## How to run

As a System Manager on the server, from the bench's `sites` folder, as plain Python:

```
../env/bin/python /path/to/ghana_setup.py <site>             # dry run: reads, writes nothing
../env/bin/python /path/to/ghana_setup.py <site> --apply     # makes what is missing
```

It cannot run through `bench --site <site> execute`, which runs only functions of an installed app ("App ghana_setup is not installed", Frappe 16.52).

To use other names than those above: `--company`, `--order-warehouse`, `--stock-warehouses "A,B"` (without " - CETECH"; it is added), `--tax-template` (the title), `--tax-account`, `--sale-price-list`.

Each line says what was looked at and what happens: **would be made** (dry run), **made**, **already there**, **note** (something differs from these names and is left as it is, for a person) or **refused** (with what to do). The last lines count them. The exit code is 1 when something was refused or failed.

- It never changes or removes anything that exists. A market Ghana, a group or a list that is already there with other values is reported as a note and left.
- With `--apply` it writes everything or nothing: if anything is refused, nothing is written; if a record cannot be made, nothing from that run is kept.
- A second `--apply` makes nothing; a dry run afterwards is the check that all is there.
- It writes no Item, stock, price, ledger entry, order or send-list change, and reaches no shop. It ticks no switch.

## Pairing one store's B2BKing groups

Per store, once its groups have been read:

```
../env/bin/python /path/to/ghana_setup.py <site> --pair-store "<store's name>"           # dry run
../env/bin/python /path/to/ghana_setup.py <site> --pair-store "<store's name>" --apply
```

The store's name is as its Store Connection shows it (or the connection's own name). For each B2BKing group in the connection's table, found by its name (spaces and capitals do not count), it fills ERPNext Customer Group and Price List for This Group with the group and list above (B2B Users with Wholesale). It refuses, and pairs nothing, when a group at the store has another name: it lists them; a System Manager pairs those by hand on the Store Connection (with ERPNext's Sales User role as well, or the boxes refuse to offer a list or a group: `docs/WHOLESALE.md`), then runs it again. A box a person already filled is left as it is; a group no longer at the store is left alone. The Store Connection's own checks apply when it is saved (a list in another currency than the store's is refused). It never ticks Send Group Prices to This Store or Set Customers' Groups from the Store.

## On the new site, in this order

1. The PIM session's ERPNext set-up, if it is to run (it may also come after).
2. This script: dry run; read it; `--apply`; a dry run again (0 would be made).
3. Frank types the shop's key into its Store Connection, in a browser opened for him. A System Manager or PIM Manager presses **Test the connection**: it reads the store's main currency, which has to be GHS.
4. **Read the B2BKing groups** on the connection (Wholesale and quantity prices).
5. A System Manager chooses **Market: Ghana** on the connection.
6. `--pair-store "<store>"`: dry run, then `--apply`.
7. Every switch stays off (Sending to This Store Is Allowed, Send Stock Figures to This Store, Send Prices to This Store, Read Orders Every Hour, Tell the Store When an Order Is Delivered, Send Group Prices to This Store, Set Customers' Groups from the Store) until Frank's word for each.

## On the day of the swap (B14)

Frank answered: draft Sales Orders only for orders placed from the day of the swap. This is a setting, not part of the script:

- On the live shop's Store Connection, under Orders, a System Manager sets **Drafts Only for Orders Placed From** to the day of the swap, and saves. Make draft Sales Orders then goes only through orders placed on or after that day; older orders stay as Store Orders (`docs/ORDERS.md`).
- Nothing else that day. Read Orders Every Hour stays off until Frank says who checks and submits the drafts each day (B15); once ticked, it also starts no earlier than that day.

## Rehearsed

On 5 December 2026, on laptop sites (Frappe 16.52.0, ERPNext 16.51.1, PIM 0.20.2, store app 0.13.1), each with ERPNext's set-up wizard for CETECH Ghana (CETECH, GHS) and the PIM session's `laptop_fixture.py`, as that session tries its own set-up, plus the three warehouses the new site has beyond the wizard's:

- **This script first**: dry run 19 would be made; `--apply` 19 made; again nothing; then the PIM session's B3 and B9 found the list and the account already right. Pairing a stand-in store with the training shop's eight groups and numbers: 8 paired, then nothing; a stand-in with a group named "Trade customers" refused, nothing written. With `--company "No Such Company"`: refused, exit code 1.
- **The PIM session's set-up first** (64 changes): dry run 17 would be made (the Wholesale list and Delivery Income already there); `--apply` 17; again nothing.
- On both: no Item, price, stock, ledger entry, order or send-list change.

The outputs: `Claude outputs/cb_lanes_2026-12-04/evidence_golive_setup/`. Tests: `cetech_commerce_bridge/tests/test_go_live_setup.py`.
