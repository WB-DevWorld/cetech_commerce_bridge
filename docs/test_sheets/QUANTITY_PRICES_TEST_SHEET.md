# Quantity prices (WoodMart's quantity discounts): the test sheet

Feature 4 of the store app's five (the Commerce Bridge brief of 28 November 2026): **ERPNext pricing rules and the shop's quantity rules agree, and a web order at a quantity price arrives at that price.** First written by an independent checker on 30 November 2026 (round 0.12: 8 lines passed, 2 failed, and line 4.11 found); brought up to date with store app 0.12.1 on 4 December 2026. The docs this sheet follows: `docs/QUANTITY_PRICES.md`, `docs/WHOLESALE.md` (Store Price Lines), `docs/STAFF_GUIDE.md`.

Run it on a laptop site, as `README.md` in this folder says. Nothing in this sheet reaches a shop.

## What the sheet uses

- **The store:** Sheets Quantity Shop (`sheets_quantity`). Its Store Connection: `<address>/app/bridge-store-connection/sheets_quantity`. No key; its address leads nowhere. Its Selling Price List is Sheets Selling. The PIM knows three of its products: 7001 Sheets Drill (`SHEET-DRILL`, 10.00 at the shop and in Sheets Selling), 7002 Sheets Saw (`SHEET-SAW`, 400.00), 7003 Sheets Rope (`SHEET-ROPE`, 15.00).
- **ERPNext, as a person set it up:** the Pricing Rule "Sheets Drill from 10": selling, for everyone, Sheets Company, `SHEET-DRILL`, from a quantity of 10, price 9.70. Find it in Selling, Pricing Rule: `<address>/app/pricing-rule?title=Sheets%20Drill%20from%2010`.
- **WoodMart's quantity discounts**, given by the steps in place of the shop. Only the staging shop has the helper that shows them (since 5 December 2026; `docs/QUANTITY_PRICES.md`), and the laptop reaches no shop; the stand-in answers as the helper is written up to answer, `{"enabled": true, "rules": [...]}`, each rule with WoodMart 8.6.8's own fields, or as a shop without the helper (not found). Its five rules:

| Rule | State | For | Tiers | How the cart is counted |
| --- | --- | --- | --- | --- |
| 9001 Drill ten or more | published | product 7001 | 3% off from 10 | each item on its own |
| 9002 Saw five to nine | published | product 7002 | 2.00 off from 5 to 9 | all choices of one product added up |
| 9003 Rope five or more | draft | product 7003 | 5% off from 5 | each item on its own |
| 9004 Blue things | published, lower priority | products with an attribute's value | 4% off from 3 | each item on its own |
| 9005 Hammer three or more | published | product 7009, which the PIM does not know | 2.00 off from 3 | each item on its own |

- **Logins:** System, Sales, PIM, Narrow, as in `README.md`. Store Price Lines for this store: Commerce Bridge menu, Watching, Store Price Lines; `<address>/app/bridge-store-price-line?store_name=Sheets%20Quantity%20Shop`.

## The lines

| # | 30 Nov | As | Do this | Must be seen |
| --- | --- | --- | --- | --- |
| Q.1 | 4.1 | PIM | On Sheets Quantity Shop's connection press **Read the store's price rules** (Wholesale and quantity prices); answer Yes | A box titled **Nothing to list**, and the page stays on the connection: "B2BKing's rules were not read, because the store could not be reached: no connection could be made to it. Check the address on the store's External Instance, and that the store is up. Wholesale prices found in the store products already brought in: 0. WoodMart's quantity discounts were not read: reading them needs the store's key, and none has been entered on this store's connection yet. A System Manager enters the store's key under The Store's Key on the Store Connection and saves, then presses Test the connection." The same words in What the Last Reading of Price Rules Found. Nothing written |
| Q.2 | 4.2 | Laptop, then PIM | Run the step `quantity-read-no-helper` (a shop without the helper); reload the connection | The step: "Lines listed: 0." What the Last Reading of Price Rules Found: "0 published B2BKing rules listed. Wholesale prices found in the store products already brought in: 0. WoodMart's quantity discounts: the shop does not show them to the store app yet. That needs a small addition to the shop, which only the owner can approve. Nothing was read." |
| Q.3 | 4.3 | Laptop, then Sales | Run the step `quantity-read` (the helper's answer with the five rules); open Store Price Lines for Sheets Quantity Shop; open the line "Quantity prices: Sheets Drill (SHEET-DRILL)" | The step: "Lines listed: 5." and "... WoodMart's quantity discounts: 4 rules in use at the store; 5 lines." The drill's line: Kind WoodMart Quantity Discount; Store and ERPNext **Agrees**; Store's Number '7001 (rule 9001, "Drill ten or more")'; At the Store "3% off from 10"; In ERPNext "price 9.70 GHS from 10"; What Was Found 'from 10: 9.70 GHS each on both sides: the store's 10.00 less 3%, ERPNext's price 9.70 (Pricing Rule "Sheets Drill from 10", PRLE-…).'; From Quantity 10, Up to Quantity "No upper limit" (on 4 Dec it showed 0) |
| Q.4 | 4.4 | Sales, Laptop, then Sales | Open the Pricing Rule "Sheets Drill from 10"; set Rate to 9.50; Save. Run the step `quantity-read` again; open the drill's line | The Pricing Rule saves. The step: "Lines listed: 5." again (the store's last list replaced, not added to: still five lines in Store Price Lines). The drill's line **Differs**; In ERPNext "price 9.50 GHS from 10"; "from 10: 3% off at the store, price 9.50 GHS in ERPNext (Pricing Rule "Sheets Drill from 10", PRLE-…). That is 9.70 GHS each at the store (10.00 less 3%)." |
| Q.5 | 4.5 | Sales | Open the line "Rule 9003: Rope five or more" | Not Compared; At the Store "5% off from 5"; "Not published at the store (draft), so not in use." |
| Q.6 | 4.5 | Sales | Open the line "Quantity prices: Sheets Rope (SHEET-ROPE)" | Not Compared; Store's Number '7003 (rule 9004, "Blue things")'; "Rule 9004 at the store has a condition the store app cannot follow (by attribute or by a category's sub-categories). Look at the rule at the store." |
| Q.7 | 4.6 | Sales | Open the line "Quantity prices: Sheets Saw (SHEET-SAW)" | **Only at the Store**; Store's Number '7002 (rule 9002, "Saw five to nine")'; At the Store "2.00 GHS off each from 5 to 9"; What Was Found: "from 5 to 9: 2.00 GHS off each at the store; nothing in ERPNext." and "At the store the quantities of all choices of one product in the cart are added up; ERPNext counts each item on its own unless its Pricing Rule says otherwise." |
| Q.8 | 4.11 | Sales | On the same line, read From Quantity and Up to Quantity | From Quantity 5, **Up to Quantity 9** (on 30 Nov Up to Quantity was empty, while its help says "0 means no upper limit.") |
| Q.13 | new (5 Dec) | Sales | Open the line "Rule 9005: Hammer three or more" | Not Compared; Store's Number "7009 (rule 9005)"; At the Store "2.00 GHS off each from 3"; From Quantity 3, Up to Quantity "No upper limit"; What Was Found: "Not compared: store product 7009 is not matched to a PIM product with an ERPNext Item, so ERPNext has nothing to set beside this rule. A PIM Manager matches it to its PIM product in Store Products (after Bring in products, if it is not listed there), then reads the store's price rules again." (before 5 Dec such a rule was only counted in the note, and shown nowhere) |
| Q.9 | 4.7 | Laptop | Run the step `count` | "made or changed by a login other than the steps: 0" for the Item Prices; the Pricing Rule "Sheets Drill from 10" at 9.50, last changed by the Sales login (Q.4), the other Pricing Rule unchanged; "Send list, Sheets Quantity Shop: nothing"; send attempts 0 |
| Q.10 | 4.8 | Laptop, then Sales | Run the step `quantity-order` (a made-up web order 8301: 12 drills at 9.70, the shop's quantity price of rule 9001; total 116.40); open Store Order 8301 (`<address>/app/bridge-store-order/sheets_quantity-o-8301`); press Make its draft Sales Order; open the Sales Order | Made. The Sales Order's line: 12 × SHEET-DRILL at Rate 9.70, Amount 116.40; Grand Total 116.40, the store's total; Ignore Pricing Rule ticked (so ERPNext's own rule, 9.50 since Q.4, is not applied). On 8301 the help under the Sales Order box says why: "Its lines keep the prices the store accepted: Ignore Pricing Rule is ticked on it (section Currency and Price List), so ERPNext's Pricing Rules do not change them." (on 4 Dec nothing said it; the Sales Order's own page still does not, as ERPNext keeps the tick in a folded section) |
| Q.11 | 4.9 | PIM, System, Sales; Laptop, then Narrow | Look for Read the store's price rules on Sheets Quantity Shop's connection. Run the step `narrow sales-user`; as Narrow open Store Price Lines | PIM and System have the button (Q.1). Sales cannot open the connection (Frappe refuses it) and reads the lines in Store Price Lines instead (Q.3); on 30 Nov the docs said a Sales Manager presses the button. Narrow (Sales User only) may not open Store Price Lines |
| Q.12 | 4.10 | All | Read again every on-screen line met above | Each is plain English, says what to do next and who does it, and shows no code (rule 12). Write down any that falls short |

## On a real shop

These lines prove the rest of the brief's "proven when" for quantity prices. They are **not run from the laptop**. **Needs a key**: a WooCommerce key for that shop, typed by Frank into the key tool. **Needs Frank's word**: his yes in the session, because it changes a shop or places an order there.

| # | Do this | Needs | Must be seen |
| --- | --- | --- | --- |
| QR.1 | Have the helper of `docs/QUANTITY_PRICES.md` put on the staging shop (done on 5 December 2026 at 09:24, on Frank's answer 12; it answered the store app's key that morning) | Frank's word (only the owner approves a change to a shop) | The helper's route answers the store app's key; nothing else of the shop changes |
| QR.2 | Read the store's price rules of the staging shop | Needs a key (and QR.1) | WoodMart's real rules beside ERPNext's Pricing Rules, as in Q.3 to Q.8 |
| QR.3 | A **test** order at the staging shop at a quantity price (enough of one product for a WoodMart rule), by the one test customer Frank approved; read it; make its draft Sales Order | Needs a key and Frank's word (the shop must not email real customers) | The Sales Order at the shop's quantity price, Ignore Pricing Rule ticked, as in Q.10 |
| QR.4 | Read the store's price rules of a training shop that has both B2BKing and WoodMart's quantity discounts | Needs a key and Frank's word (for the helper there) | B2BKing's lines and WoodMart's in one list |

## Found while writing this sheet (4 December 2026)

- All 30 November lines kept; 4.9, which failed, now expects the docs of 0.12.0 (PIM and System Managers press the button, a Sales Manager reads the lines); 4.11, found by the checker, is line Q.8. The rule by an attribute's value, not tried on 30 Nov because its stored name was not in the docs, is line Q.6. The web order is now at the shop's own quantity price for the drill (rule 9001), so the line shows that price arriving.
- All the expected words were seen on 4 December 2026 in a dry run of every line on a laptop site, by calls made as each login (`Claude outputs/cb_lanes_2026-12-04/evidence_sheets/`), not on screen.

## Changed after the re-run of 4 December 2026 (store app, not released)

- Lines brought up to the screens after the fixes of the re-run (`Claude outputs/cb_lanes_2026-12-04/rerun_sheets/RESULTS.md`): Q.1 and Q.2 (the note without a key; the holding list's count), Q.3, Q.4, Q.6, Q.7 (items and Pricing Rules by name, No upper limit), Q.10 (why Ignore Pricing Rule is ticked).

## Changed after the reading of staging's WoodMart rule (5 December 2026; store app, not released)

- The fixes of that reading (`Claude outputs/cb_lanes_2026-12-04/evidence_woodmart_staging/RESULTS.md`, F1 to F6; `CHANGELOG.md`, Unreleased): Q.3, Q.4 and Q.7 (amounts and prices name the currency, an amount off says "each"; an agreement says what was compared and names the Pricing Rule), Q.3, Q.6 and Q.7 (Store's Number names the store's rule by its own title). The stand-in has a fifth rule, 9005, for a store product the PIM does not know, so Q.3 and Q.4 count five lines, and the new line Q.13 shows a rule that is on no product's line. Not on this sheet: prices in two currencies (Not Compared) and a Pricing Rule set beside both WoodMart and B2BKing (listed once). The sheet's store and its Pricing Rules are all in GHS and its shop has no B2BKing tiers for everyone; `tests/test_woodmart_compare.py` holds both.
- The expected words of Q.2 to Q.7 and Q.13 were seen on 5 December 2026 in a run of the steps on a laptop site (`Claude outputs/cb_lanes_2026-12-04/evidence_wmfix/07_sheet_steps.txt`; Q.4's new rate set by a script in place of the Sales login), not on screen.
