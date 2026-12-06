# The store app's set-up for the Ghana market at go-live

`ghana_setup.py` makes, on the new site, what the store app needs for the Ghana market and for wholesale, from Frank's answers of 5 December 2026: questions 6, 16, 19, 42 and 43 of the store app's questions (`Claude outputs/cb_lanes_2026-11-28/QUESTIONS_FOR_FRANK.md`), and input lines B12 to B14 (`Claude outputs/go_live_72h_2026-11-27/02_INPUTS_FROM_FRANK.md`).

It is not part of the app: the image leaves out `dev/`. The file is copied into the site's backend container for the run (below).

**Before `--apply`: Frank's answers to questions 37 to 42.** They name the warehouses, the Account for Tax, the sale price list and the lists' names. Question 42 is answered: see What it sets on what exists, below. `--apply` refuses until both warehouses are named on the command line; a dry run shows this script's suggestion.

## What it makes, when missing

| What | Name | From |
| --- | --- | --- |
| Eight selling price lists, in GHS, with no prices | **B2B Users, Distributor, Wholesaler, Reseller, Retailer, Contractor, Corporate, VIP** | Q6: one list for each group, with the group's exact name. B2B Users' list is the general wholesale list; up to 6 Dec 2026 it was called Wholesale (plan of 5 Dec 2026, section 7, "Names") |
| A Customer Group heading | **Wholesale**, under All Customer Groups | Q6 |
| Eight Customer Groups, under Wholesale, each with its own list above as its **Default Price List** | **B2B Users, Distributor, Wholesaler, Reseller, Retailer, Contractor, Corporate, VIP** | Q6; the training shop's eight B2BKing groups, read on 5 Dec 2026. Q42 for the Default Price List |
| The account for delivery charges | **Delivery Income - CETECH**, an income account with the **Account Type Chargeable**, under the group of the company's Default Income Account (Direct Income - CETECH) | B13. Q43 for the Account Type |
| A Sales Region | **Ghana**: the place the Ghana market's sales are made | Q19 (5 Dec 2026, 15:56 UTC): revenue, cost and profit for each place. The plan of that day, section 1 |
| The store app's market | **Ghana**, see below, with Sales Region Ghana | Q16, B12, Q19 |
| The Sales Region tag in ERPNext's accounts | An **accounting dimension** named **Sales Region**, on the record type Sales Region, **required on no entry** and with no default. ERPNext then adds a Sales Region box to its record types (see The Sales Region tag below) | Q19. Required or not is Frank's choice; not required by default |

The lists are made first, so that a group made in the same run can take its list as its default. The Sales Region is made before the market, and the tag after it.

## What it sets on what exists, when empty

Three boxes only, and only when they are empty. A value a person or another script put there is left as it is and listed as **differs** (exit code 2).

| Box | Set to | Why | From |
| --- | --- | --- | --- |
| A wholesale group's **Default Price List** (one of the eight above, wherever it is in the tree) | The group's own list | A Sales Order made by hand for a customer in the group then starts from the same prices the store gives the group. ERPNext takes a customer's own Default Price List first, then its group's; a switched-off list it passes over until Enabled is ticked | Q42, answered yes on 5 Dec 2026 |
| The market Ghana's **Sales Region**, when the market exists already | Ghana | Its stores' draft Sales Orders then carry it, once the tag is set up. Another region there is left as it is and listed as differs | Q19 |
| Delivery Income's **Account Type** | Chargeable | ERPNext then offers it in the list when staff add a delivery charge by hand to a Sales Order's taxes and charges. The list holds only accounts of type Tax, Chargeable or Expense Account; an account without a type shows only once staff type part of its name and no account of those types matches it. It changes no figure: no entry is made or moved | Q43, answered as recommended on 5 Dec 2026 |

Checked in ERPNext 16.60.0's own code (`account.py`, `customer_group.py`, `party.py`, `public/js/controllers/accounts.js`): nothing ties an Account Type to the account's root type, so an income account may be Chargeable, and a ledger account's type may be changed (ERPNext stops a change only away from Stock when stock entries exist, and warns on one away from Receivable or Payable when entries exist). Saving the account also changes or makes an account of that name in every company under CETECH Ghana, and ERPNext 16.60 saves no change to a Customer Group while a customer has its name. The script refuses both cases before anything is written.

The market Ghana:

| Box | Value | |
| --- | --- | --- |
| Country, Currency, Language | Ghana, GHS, English | |
| Company for Orders | CETECH Ghana | Q16: the company the ERPNext set-up made (its name read on the copy of production, 4 Dec 2026) |
| Warehouse for Order Lines | named with `--order-warehouse` | **Frank's answer.** Suggested in a dry run: Stores - CETECH, B12's default for "the shop's dispatch warehouse". Not decided: the new site has seven warehouses (Warehouse Goods (Live in Market), Shipped from Abroad, Physical Store, Goods In Transit, Finished Goods, Work In Progress, Stores) |
| Warehouses Whose Stock the Stores Show | named with `--stock-warehouses "A,B"` | **Frank's answer**: "its selling warehouses". Suggested in a dry run: Stores - CETECH. If it is the wrong one, a store shows its products out of stock once Send Stock Figures is on |
| Sales Tax Template | Inclusive - Ghana Standard Sales 2026 - CETECH | Q16: production's template with tax included in the price |
| Account for Delivery Charges | Delivery Income - CETECH | B13 |
| Account for Tax | empty | **To confirm**: the set-up keeps VAT, NHIL and GETFund in three accounts and names none for a store's tax. Empty: an order the store charged tax on waits for a person. The shops work out no tax today (read 4 Dec), so the template does the tax |
| Price List for the Store's Prices | Standard Selling | B12 |
| Price List for Sale Prices | empty | **To confirm**: not in the answers; empty keeps the shops' own sale prices |
| Sales Region | Ghana | Q19. Named with `--sales-region`; `--sales-region ""` leaves the box empty and makes no accounting dimension, so no order is tagged and ERPNext's record types are left as they are |

Also **to confirm**: the name of the general wholesale list, **B2B Users**. Each list carries its group's exact name, so "Wholesale" is only the heading of the customer group tree, with "Wholesaler" a group under it. This is the plan's recommendation of 5 Dec 2026 (section 7, "Names"), made in both set-ups on 6 Dec 2026 before either has run on the new site; Frank has not confirmed the name.

**A price list called Wholesale** (the general list's name up to 6 Dec 2026, for instance on a site where an earlier version of either set-up ran) is never renamed or removed, and the script gives it to no group. It is listed as **differs**, with exit code 2, until a person decides with Frank whether its prices move to B2B Users and whether it is then switched off. A B2B Users group that already has it as its Default Price List keeps it and is listed as differs too; a B2BKing group a person paired with it is left as it is.

The company, the warehouses, the template and Standard Selling are not made: they come from the site. A run refuses, saying which, when one is missing or does not fit (another company's, a template that adds tax on top, a list not for selling in GHS).

The PIM session's ERPNext set-up (`cetech_pim/dev/erpnext_setup/setup_settings.py`) also makes the general list B2B Users (its step B3) and Delivery Income, with the Account Type Chargeable (step B9), in the same place. Either may run first: each finds the other's as already there and makes nothing twice (tried both ways on the laptop on 6 Dec 2026). The PIM's set-up up to its version of 5 Dec 2026 (PIM 0.20.3) still makes a list called Wholesale and a Delivery Income with no Account Type: run with that one, this script lists the Wholesale list as differs, and sets Chargeable on Delivery Income in one line marked would be set, then set.

### The Sales Region tag

An ERPNext accounting dimension is a tag ERPNext writes on every ledger line beside the cost centre. Read in ERPNext's own code before building (16.51.1 on the laptop, `accounting_dimension.py` and `hooks.py`):

- Saving a new dimension makes ERPNext add a box of its name to each record type in its hook `accounting_dimension_doctypes`, among them Sales Order, Sales Order Item, Sales Taxes and Charges, Delivery Note and its items, Sales Invoice and its items, Purchase Invoice, Journal Entry, Payment Entry, GL Entry, Payment Ledger Entry, Stock Entry, POS Invoice and Budget. Other apps add to the hook: 53 record types with ERPNext 16.51.1 alone; 66 with the apps of the suite's image (read in it on 6 Dec 2026: ERPNext 16.60.0 names 54, HR adds 5 and Lending 8, one of them Sales Invoice again). ERPNext does it **in the background** (its long queue), after the save. Each box is a change to a table.
- A change to a table saves what came before it in the same database transaction (MariaDB; Frappe's `sql_ddl` saves first), and adding a box saves too, even when its column is already there: Frappe brings the table up to date and then saves (`updatedb`, Frappe 16.52.0; found when a test of this step saved its records on the laptop). So the tag is made with the rest of the run, all or nothing, and the boxes come after the run is saved, by ERPNext's background work.
- The dry run afterwards lists **the Sales Region box on ERPNext's 66 record types: already there** (66 with the suite's apps, 53 with ERPNext 16.51.1 alone) once ERPNext has added them all. While ERPNext's work is waiting or running for the site, it says so (note) and adds nothing. When some are missing and none of that work is waiting or running (the site's workers were stopped, or the work failed), the next `--apply` adds the missing ones with ERPNext's own function, **after** everything else of that run is saved; a failure there ends with exit code 3, "FAILED after saving", and a dry run shows what is on the site.
- The dimension is made **not required** (no line for the company under Dimension Defaults) and with **no default**: ERPNext fills a default only on its own screens, so the till, purchases and costs would be tagged Ghana by themselves. Whether it becomes required for profit and loss entries is Frank's choice, once the till and purchase entries have been tried with it. When it is found required, the script says so (note) and leaves it.
- An existing tag that is switched off is listed as differs and left off: the store app tags nothing while it is off. An accounting dimension named Sales Region for another record type is refused.
- It is not made when the app is installed or migrated, and the app never makes it: it is the site's set-up, run on purpose.

### What the site must hold first, or the run refuses

- **No customer with the name of the heading or of one of the eight groups.** ERPNext 16.60 does not allow a Customer Group and a customer of one name, either way round: it refuses a new Customer Group named like a customer, and a customer named like a group, and it saves no change to a group while a customer has its name (so a group that exists with an empty Default Price List cannot be given one). The dry run names both; Frank decides which is renamed. Afterwards, a new store customer called exactly "VIP" or "Retailer" (a shop's company or person name) would be refused by ERPNext too, and that order would wait for a person.
- **A Default Price List in Selling Settings.** When it is empty, ERPNext makes the first new selling list the default for every new quotation, order and till. The new site's set-up wizard sets Standard Selling.
- **An income group for the account**, in the company's own chart, and **no companies under CETECH Ghana**: ERPNext would make the account in each of them as well, or, when it exists with no Account Type, change theirs too.
- An existing Delivery Income must be an income account of the company, not a group, not switched off. With no Account Type it is given Chargeable; with another type it is left and listed as differs.
- **A store app with Sales Regions** (the version after 0.13.3 that brings them). With an older one the run refuses, saying the store app is upgraded first.
- **No accounting dimension named Sales Region for another record type.**

Names are found whatever their capitals and runs of spaces ("B2B  Users" is B2B Users, and is used as it is); a hyphen makes another name.

## How to run on the server

The PIM session runs it, with Frank's word given in that session. It acts as Administrator: whoever runs it has the server, and what it makes shows as made by Administrator.

```
B=<the site's backend container>          # docker ps --format '{{.Names}}' | grep backend
SITE=pim.cetechbpa.com
BENCH=/home/frappe/frappe-bench

# 1. A backup first.
docker exec $B bash -c "cd $BENCH && bench --site $SITE backup"

# 2. The file into the container.
docker cp ghana_setup.py $B:/tmp/ghana_setup.py

# 3. As the container's own user (no -u root), from the sites folder. -W ignore hides harmless
#    SyntaxWarnings from a package in the image.
docker exec $B bash -c "cd $BENCH/sites && ../env/bin/python -W ignore /tmp/ghana_setup.py $SITE"
docker exec $B bash -c "cd $BENCH/sites && ../env/bin/python -W ignore /tmp/ghana_setup.py $SITE --apply --order-warehouse '<name>' --stock-warehouses '<name>,<name>'"
docker exec $B bash -c "cd $BENCH/sites && ../env/bin/python -W ignore /tmp/ghana_setup.py $SITE"

# 4. The file out again (docker cp left it owned by root).
docker exec -u root $B rm -f /tmp/ghana_setup.py
```

Never run the script itself with `-u root`: it could leave log files the site can no longer write. It cannot run through `bench --site <site> execute`, which runs only functions of an installed app ("App ghana_setup is not installed", Frappe 16.52).

To use other names than those above: `--company`, `--order-warehouse`, `--stock-warehouses "A,B"` (without " - CETECH"; it is added), `--tax-template` (the title), `--tax-account`, `--delivery-account`, `--store-price-list`, `--sale-price-list`, `--sales-region`.

Each line says what was looked at and what happens: **would be made** (dry run), **made**, **would be set** (dry run) and **set** (an empty box of a record that exists, filled in: see What it sets on what exists), **already there**, **differs** (a record that exists has other values than these names; reported and left as it is), **note** (for a person to read) or **refused** (with what to do). The last lines count them.

| Exit code | Meaning |
| --- | --- |
| 0 | Finished; nothing differs |
| 1 | Nothing was written: something was refused, a record could not be made, or the run was stopped before it saved |
| 2 | Finished, and records that exist differ from these names: the lines marked differs say how, and nothing was changed for them (with `--apply`, what was missing was made) |
| 3 | Stopped while saving or after saving, or failed while adding the Sales Region tag's missing boxes after the rest was saved: a dry run shows what is on the site |

- It removes nothing. Of what exists it changes three boxes only, and only when they are empty: a wholesale group's Default Price List, Delivery Income's Account Type and the market's Sales Region. Every other difference is listed as differs and left as it is.
- With `--apply` it writes everything or nothing: if anything is refused, nothing is written; if a record cannot be made or set, nothing from that run is kept and nothing needs undoing. The one exception is the Sales Region tag's missing boxes, when a later run adds them: they come last, after the rest is saved (The Sales Region tag, above).
- Stopped part-way (Ctrl-C, a lost connection, a deadlock), its last line says "Stopped: nothing from this run was kept". Stopped after it saved, the last line says so, and a dry run shows the site as it is.
- A second `--apply` makes and sets nothing; a dry run afterwards is the check that all is there.
- It writes no Item, stock, price, ledger entry, order or send-list change, and reaches no shop. It ticks no switch. The Sales Region tag changes ERPNext's record types (a box on each), through ERPNext's own code; no entry is tagged by the script.

## Pairing one store's B2BKing groups

Per store, once its groups have been read, from the same place:

```
docker exec $B bash -c "cd $BENCH/sites && ../env/bin/python -W ignore /tmp/ghana_setup.py $SITE --pair-store '<store>'"
docker exec $B bash -c "cd $BENCH/sites && ../env/bin/python -W ignore /tmp/ghana_setup.py $SITE --pair-store '<store>' --apply"
```

The store's name is as its Store Connection shows it (or the connection's own name); an empty name is refused. It refuses, and pairs nothing, unless the connection is ready: its Market is Ghana, its main currency was read as GHS (Test the connection), and Send Group Prices to This Store is off (pairing with it on would start sending group prices in the next round).

For each B2BKing group in the connection's table, found by its name (spaces and capitals do not count), it fills ERPNext Customer Group and Price List for This Group with the group and list above (each group with the list of its own name), only where both are empty or one already holds this script's choice. Otherwise:

- A row a person paired differently (either box holds something else) is left whole and listed; its empty box stays empty.
- A group with another name than the eight: when a person has filled either of its boxes, it is left as it is and listed. When both are empty, the script refuses and pairs nothing; it lists them. Ask Frank how each is paired; a System Manager fills at least one box by hand on the Store Connection (with ERPNext's Sales User role as well, or the boxes refuse to offer a list or a group: `docs/WHOLESALE.md`), then the script is run again.
- Two groups at the store with one name apart from capitals and spaces: refused, both named; a person pairs them by hand.
- A group no longer at the store is left alone. A group's list that is switched off is refused for that group.

The Store Connection's own checks apply when it is saved. It never ticks or unticks Send Group Prices to This Store or Set Customers' Groups from the Store.

**Rows read before 0.13.3.** Up to store app 0.13.2, on a site where Selling Settings has a Default Customer Group (the PIM session's set-up, step B5, sets Individual), **Read the B2BKing groups** put that group into ERPNext Customer Group on every new row, and could put the person's own default price list into Price List for This Group. The script then counted each row as paired by a person and paired nothing (seen on the laptop on 5 Dec 2026, evidence 50 to 53; after the boxes were emptied by hand, the pairing paired all eight, 57 to 60). From 0.13.3 a new row comes in with both boxes empty. Rows read before stay as they were, and the pairing lists them as paired by a person: empty a row's boxes by hand if no one chose them, then pair again. The live site has no Store Connection, so it has no such row.

## On the new site, in this order

1. The PIM session's ERPNext set-up, if it is to run (it may also come after).
2. Frank's answers to questions 37 to 42. A backup.
3. This script: dry run; read every line; `--apply` with the warehouses Frank named; a dry run again (0 would be made, none would be set, exit code 0). If that dry run says ERPNext is still adding the Sales Region box, run it again a few minutes later, until it says **the Sales Region box on ERPNext's 66 record types: already there** (the number is that of the site's apps). This must be done before the first real web order: tagging later means correcting entries already made.
4. Frank types the shop's key into its Store Connection, in a browser opened for him. A System Manager or PIM Manager presses **Test the connection**: it reads the store's main currency, which has to be GHS.
5. A System Manager chooses **Market: Ghana** on the connection.
6. **Read the B2BKing groups** on the connection (Wholesale and quantity prices). Check the ERPNext Customer Group and Price List for This Group boxes are empty (a row read before 0.13.3 may hold Individual: see Rows read before 0.13.3 above).
7. `--pair-store "<store>"`: dry run, then `--apply`.
8. Every switch stays off (Sending to This Store Is Allowed, Send Stock Figures to This Store, Send Prices to This Store, Read Orders Every Hour, Tell the Store When an Order Is Delivered, Send Group Prices to This Store, Set Customers' Groups from the Store) until Frank's word for each.

## On the day of the swap (B14)

Frank answered: draft Sales Orders only for orders placed from the day of the swap. This is a setting, not part of the script:

- On the live shop's Store Connection, under Orders, a System Manager sets **Only Orders Placed From** to the day of the swap, and saves, before anyone presses **Bring in orders (read only)**. Every reading then asks the store only for the orders placed on or after that day, so no older order, and none of its customer's details, is brought in; Make draft Sales Orders goes only through those orders (`docs/ORDERS.md`).
- Nothing else that day. Read Orders Every Hour stays off until Frank says who checks and submits the drafts each day (B15); once ticked, it also starts no earlier than that day.

## Rehearsed

On 5 December 2026, on laptop sites, each with ERPNext's set-up wizard for CETECH Ghana (CETECH, GHS) and the PIM session's `laptop_fixture.py`, as that session tries its own set-up, plus the three warehouses the new site has beyond the wizard's. Outputs: `Claude outputs/cb_lanes_2026-12-04/evidence_golive_setup/` (`RESULTS.md` there lists them).

- **Production's versions** (Frappe 16.60.2, ERPNext 16.60.0, PIM 0.20.2, this script as it is now), the PIM session's set-up first (64 changes): dry run 17 would be made; `--apply` without the warehouses refused; a customer named VIP refused in the dry run and in `--apply`, nothing written; `--apply` with the warehouses named 17 made; again nothing; ERPNext's own two name rules seen. Pairing a stand-in with the training shop's eight groups: 8 paired after the boxes Frappe had filled were emptied by hand (put right in the app for 0.13.3), then nothing; a group named "Trade customers" refused. A market with other warehouses: both differences listed, exit code 2.
- **The laptop's versions** (Frappe 16.52.0, ERPNext 16.51.1), with this script before the review of 5 Dec: this script first, 19 made; the PIM session's set-up first, 17 made; then nothing; pairing 8.
- On all: no Item, price, stock, ledger entry, order or send-list change.

Questions 42 and 43 (after 0.13.3) are tried by the tests only, on a laptop site (Frappe 16.52.0, ERPNext 16.51.1, PIM 0.20.2): each group made with its list as its default, one that exists with none given it, one with another left and listed; Delivery Income made Chargeable, one with no type given it, one of another type left and listed; the dry run of each writes nothing. Not yet rehearsed on a site set up as the new one. Outputs: `Claude outputs/cb_lanes_2026-12-04/evidence_setup0134/`.

On 6 December 2026, with the general list called B2B Users in both set-ups (store app branch `cb/wholesale-names`, PIM branch `fix/setup-b2b-users-chargeable`), on fresh laptop sites through ERPNext's set-up wizard for CETECH Ghana and the PIM's `laptop_fixture.py`. Outputs: `Claude outputs/lanes_2026-12-06/evidence_names/`.

- **Production's versions** (Frappe 16.60.2, ERPNext 16.60.0), **this script first**: dry run 19 would be made (B2B Users among the eight lists, Delivery Income with the Account Type Chargeable); `--apply` with the warehouses named, 19 made. Then the PIM's set-up: its list B2B Users and Delivery Income, Chargeable, already right; 62 changes made (its 64 less those two), a second `--apply` 0. This script's dry run afterwards: nothing to make, exit code 0.
- **The laptop's versions** (Frappe 16.52.0, ERPNext 16.51.1), **the PIM's set-up first**: the PIM's set-up made 64, then 10 held ones with `--include-held`. This script's dry run: 17 would be made, the list B2B Users and Delivery Income among the 6 already there; `--apply` 17 made; a second `--apply` nothing missing, exit code 0. The PIM's dry run afterwards: 0 changes.
- On the same site, by hand afterwards: Delivery Income given the Account Type Income Account is listed as differs, exit code 2, and left; a price list called Wholesale added beside B2B Users is listed as differs ("Up to 6 Dec 2026 the general wholesale list was called Wholesale ..."), exit code 2, and left as it was. Neither run wrote an Item, price, stock or ledger entry.

The list of output files is `RESULTS.md` in that folder.

Tests: `cetech_commerce_bridge/tests/test_go_live_setup.py`.
