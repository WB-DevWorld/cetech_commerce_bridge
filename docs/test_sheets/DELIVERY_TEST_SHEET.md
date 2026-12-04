# Delivery: the test sheet

Feature 2 of the store app's five (the Commerce Bridge brief of 28 November 2026): **the Delivery Engine's record on an order reaches the draft Sales Order; a Delivery Note follows; the shop is told the order's progress.** First written by an independent checker on 30 November 2026 (round 0.12, 24 lines passed); brought up to date with store app 0.12.1 on 4 December 2026. The docs this sheet follows: `docs/ORDERS.md` parts 4 and 5, `docs/DELIVERY_ENGINE_FIELDS.md`, `docs/STORE_CONNECTION.md` (Delivery), `docs/STAFF_GUIDE.md`.

Run it on a laptop site, as `README.md` in this folder says: the site prepared with the step `prepare`, the site served, the four logins signed in. Nothing in this sheet reaches a shop.

## What the sheet uses

- **The store:** Sheets Delivery Shop (`sheets_delivery`). Its Store Connection: `<address>/app/bridge-store-connection/sheets_delivery`. No key; the store's address leads nowhere; its External Instance is not Live, so anything put on the send list waits there.
- **Made-up orders**, read by the step `delivery-orders` as Bring in orders reads a shop's answer. Every one is for Sheets Ladders (`SHEET-LADDER`, 125.00 GHS each). A Store Order's address: `<address>/app/bridge-store-order/sheets_delivery-o-<number>`.

| Order | What it is |
| --- | --- |
| 8101 | Delivery through the Delivery Engine, cash on delivery: 2 ladders, delivery 25.00, total 275.00 |
| 8102 | Pickup at a shop through the Delivery Engine, paid with Paystack: 2 ladders, total 250.00 |
| 8103 | Not through the Delivery Engine (the shop's own "Collect at the shop"), cash on delivery: 1 ladder, 125.00 |
| 8104 | Delivery through the Delivery Engine, whose shipment the Delivery Engine could not make |
| 8105 | Delivery, paid; a later reading finds it cancelled at the shop |
| 8106 | Delivery, paid: for the on hold and closed lines |
| 8107 | Delivery, paid: 10 ladders, delivered in two parts |
| 8108 | Delivery, paid: its Delivery Note made by hand in ERPNext |

The step makes and submits the draft Sales Orders of 8102, 8105, 8106, 8107 and 8108, as a Sales Manager would; 8101's is made on screen.

- **Logins:** System (System Manager, with ERPNext's Sales User and Accounts User), Sales (Sales Manager and Sales User), PIM (PIM Manager), Narrow (its roles changed between lines by the step `narrow`).
- **The send list** is Outgoing Changes in the Commerce Bridge menu: `<address>/app/bridge-outgoing-change?external_instance=sheets_delivery`. Only a PIM Manager or a System Manager may open it.

Numbers ERPNext gives (Sales Order `SAL-ORD-2026-…`, Delivery Note `MAT-DN-2026-…`) differ from site to site: write down the ones seen.

## The lines

The column 30 Nov gives the line's number on the checker's sheet of 30 November, where there was one.

| # | 30 Nov | As | Do this | Must be seen |
| --- | --- | --- | --- | --- |
| D.1 | 2.1 | System | Open Sheets Delivery Shop's Store Connection; find the section Delivery | Two ticks, both off: **Keep the Delivery Engine's Details** and **Tell the Store When an Order Is Delivered**. Under the first, a line that starts "Off until ticked. Then each store order read from now on keeps what the CETECH Delivery Engine recorded at checkout" and says the draft Delivery Note "can be made from the Store Order by a Sales Manager or System Manager who also has ERPNext's Sales User or Stock User role (ERPNext lets only those make Delivery Notes). Only reads from the store." Under the second, a line that starts "Off until ticked. Then, once the submitted Delivery Notes of a store order's Sales Order deliver all of it, the order's status at the store is changed to Completed, and nothing else about the order" and ends "It goes on the send list, so it needs Sending to This Store Is Allowed and the store set to Live." |
| D.2 | 2.2 | System | Open a new Store Connection (`<address>/app/bridge-store-connection/new`); do not save it | Both Delivery ticks start off. Leave the page without saving |
| D.3 | 2.3 | PIM | Open Sheets Delivery Shop's Store Connection | The two Delivery ticks are shown and cannot be changed; there is no Save |
| D.4 | | System | On Sheets Delivery Shop's connection, tick Keep the Delivery Engine's Details; Save | Saved |
| D.5 | | Laptop | Run the step `delivery-orders` | "Read 8 made-up orders into Sheets Delivery Shop, as Bring in orders would: 8 new, 0 changed." and "Draft Sales Orders made and submitted, as a Sales Manager would: 8102, 8105, 8106, 8107, 8108."; the table shows 8101, 8103 and 8104 Waiting, the five others Made. (Run before D.4, the step answers "Not done: Keep the Delivery Engine's Details is not ticked ..." and reads nothing) |
| D.6 | 2.4 | Sales | Open Store Order 8101; read the section **Delivery, as the Delivery Engine Recorded It** | Delivery Engine Record "Read, version 2"; Delivery or Pickup "Delivery"; Delivery Option "Standard Delivery"; Delivery Estimate "1 to 2 working days"; Delivery Charge Quoted 25, the same as Delivery under Money, as the Store Accepted It; Delivery Area "Accra, Greater Accra"; Delivery Engine Zone "3"; Cash on Delivery ticked; Shipment in the Delivery Engine "Made"; no Pickup Location |
| D.7 | 2.5 | Sales | Open Store Order 8102; read the same section | Delivery or Pickup "Pickup"; Delivery Option "Shop pickup"; Delivery Estimate "Ready the same day"; Pickup Location "Ring Road Shop (Ring Road Central, Accra)"; no Delivery Area and no zone; Delivery Charge Quoted 0 or empty; Cash on Delivery not ticked |
| D.8 | 2.6 | Sales | Open Store Order 8103 | **No** section Delivery, as the Delivery Engine Recorded It (on 30 Nov such an order still showed Cash on Delivery and Delivery Charge Quoted 0 under that heading). Under Money: Delivery Method "Collect at the shop", Paid By "Cash on delivery" |
| D.9 | | Sales | Open Store Order 8104 | Shipment in the Delivery Engine: "Not made: the delivery charge does not match what it quoted. Look at the order in the Delivery Engine." |
| D.10 | 2.7 | Sales | Read every box of the delivery section of 8101 and 8102 | No person's name ("Sheets Receiver"), no telephone ("0000000000"), no street ("1 Made-up Street") and no price card ("ACC-STD", "11") in any of them. (They are in the store's own record at the bottom, What the Store Holds, which keeps the order as the shop gave it) |
| D.11 | 2.8 | Sales | On 8101, read the line at the top; press **Make its draft Sales Order** | Before: "No draft Sales Order yet. Once the store has been paid, press Make its draft Sales Order." After the page reloads: State Made; the line "A draft Sales Order exists, with the store's total. A person checks it and submits it. Once its Sales Order is submitted, press Make its draft Delivery Note: it makes the Delivery Note with the delivery details in its Instructions. A person checks it and submits it." |
| D.12 | 2.8 | Sales | Open 8101's Sales Order (the box Sales Order); read its activity at the bottom | A draft; Grand Total 275.00, the store's total; two comments: "From the store: delivery method Standard Delivery." and "From the Delivery Engine: Delivery, Standard Delivery; to Accra, Greater Accra; zone 3 in the Delivery Engine; delivery charge quoted 25.00 GHS; estimate 1 to 2 working days; cash on delivery: collect 275.00 GHS." |
| D.13 | 2.14 | Sales | Back on 8101 (its Sales Order still a draft), press **Make its draft Delivery Note** | "The Sales Order SAL-ORD-2026-… is not submitted. Check it and submit it, then make its Delivery Note." No Delivery Note is made |
| D.14 | | Sales | Submit 8101's Sales Order; open 8101 again | The line at the top: "Its Sales Order is submitted, with the store's total. Press Make its draft Delivery Note to make the Delivery Note with the delivery details in its Instructions. A person checks it and submits it." The box is called Sales Order, not Draft Sales Order |
| D.15 | 2.10 | Sales | Press Make its draft Delivery Note | A green note "Draft Delivery Note MAT-DN-2026-… made. Check it and submit it." and the Delivery Note opens: a draft, 2 ladders; its Instructions box (More Info) reads: "Store order 8101." / "Delivery method at the store: Standard Delivery." / "From the Delivery Engine: Delivery, Standard Delivery; to Accra, Greater Accra; zone 3 in the Delivery Engine; delivery charge quoted 25.00 GHS; estimate 1 to 2 working days." / "Cash on delivery: collect 275.00 GHS." |
| D.16 | 2.9 | Sales | Back on 8101, press Make its draft Delivery Note again | "A draft Delivery Note MAT-DN-2026-… was already made for this order. Check it and submit it." The same draft opens; no second one is made. 8101 shows it under **Delivery Note and the Store** |
| D.17 | 2.11 | Laptop, then Narrow | Run the step `narrow sales-user`; as Narrow, open 8101 | No Make its draft Delivery Note button; no Make its draft Sales Order. The line at the top says "Its Sales Order is submitted, with the store's total." |
| D.18 | 2.12 | Laptop, then Narrow | Run the step `narrow sales-manager` (ERPNext does not let a Sales Manager alone make Delivery Notes); reload; open 8102 and press Make its draft Delivery Note | One box titled **Not made**: "Your login may not make Delivery Notes in ERPNext, so none was made. Ask for the Sales User or Stock User role, or ask someone who has it to press this button." No second message run into it, and the page stays on 8102 (on 30 Nov it jumped to the desk's home). No Delivery Note made: 8102 has none |
| D.19 | 2.13 | Sales | Open 8106's Sales Order; Status, Hold (give a reason); on 8106 press Make its draft Delivery Note | "The Sales Order SAL-ORD-2026-… is on hold, so no Delivery Note is made from it. When it may go ahead, open it and choose Status, Resume, then press this button again." Then on the Sales Order: Status, Resume; it is To Deliver and Bill again |
| D.20 | | Sales | On 8106's Sales Order: Status, Close; on 8106 press Make its draft Delivery Note | "The Sales Order SAL-ORD-2026-… is closed, so no Delivery Note is made from it. If something is still to be delivered, open it and choose Status, Re-open, then press this button again." Then Status, Re-open on the Sales Order |
| D.21 | 2.15 | Laptop, then Sales | Run the step `delivery-cancelled` (a later reading finds 8105 cancelled at the shop); open 8105 | The step: "Read 1 made-up order into Sheets Delivery Shop ...: 0 new, 1 changed." and 8105 Needs a Person. On 8105: State Needs a Person; What Needs a Person "The store says this order is now cancelled, after its Sales Order SAL-ORD-2026-… was made. Cancel or change the Sales Order."; the line at the top "This order waits for a person. What Needs a Person says why. Once you have done what it needs, by hand in ERPNext or at the store, press Dealt With by Hand and say what you did."; no Make its draft Delivery Note button |
| D.22 | 2.16 | Sales | Delete 8101's draft Delivery Note (on the Delivery Note: the menu ..., Delete); open 8101; press Make its draft Delivery Note | After the delete, 8101 has no Delivery Note (the section Delivery Note and the Store is gone). The press makes a new draft ("Draft Delivery Note … made."; ERPNext may give it the deleted one's number again) |
| D.23 | 2.17 | Sales | On 8101, try to change any box | Nothing can be changed by hand; there is no Save |
| D.24 | 2.18 | Sales, then PIM | Tell the Store is still off: submit 8101's Delivery Note (2 of 2). As PIM, open the send list for the store | The Delivery Note submits. Nothing on the send list for Sheets Delivery Shop; 8101 has no Telling the Store It Is Completed |
| D.25 | 2.19 | Sales | On 8101 (now delivered in full), press Make its draft Delivery Note | "The Sales Order SAL-ORD-2026-… has all been delivered, so there is nothing left for a Delivery Note. Nothing more needs doing here." |
| D.26 | 2.20 | System | On the connection: What the Key May Do is Read Only and Sending to This Store Is Allowed is off; tick Tell the Store When an Order Is Delivered; Save | Saved. Nothing is sent: the send list is still empty |
| D.27 | 2.21 | Sales, then PIM | On 8107 press Make its draft Delivery Note; in the draft change Qty from 10 to 4; Save; Submit. As PIM, look at the send list | Submits; nothing on the send list |
| D.28 | 2.22 | Sales, then PIM | On 8107 press Make its draft Delivery Note again | A new draft for the 6 left; Submit it. On the send list, one change: **Order 8107 at the store: completed**, Status Waiting, Held Because Store Not Live, Kind of Change `order.status.save`. Open it: its Content holds the path `orders/8107` and the status `completed`, with the store order's and Delivery Note's names for reference, nothing else. 8107 shows it under Telling the Store It Is Completed |
| D.29 | 2.23 | Sales, then PIM | Cancel that second Delivery Note (Cancel, Yes) | Cancelling goes through. The change is now Cancelled, with the Note "Taken back: the Delivery Note MAT-DN-2026-… was cancelled before this change went to the store." |
| D.30 | 2.24 | Sales, then PIM | Open 8108's Sales Order; Create, Delivery Note; Save; Submit (2 of 2) | A second change on the send list: **Order 8108 at the store: completed**, Waiting, Held Because Store Not Live. A Delivery Note made by hand counts as well |
| D.31 | | Laptop | Run the step `count` | "Send list, Sheets Delivery Shop: order.status.save Cancelled: 1; order.status.save Waiting: 1"; "Send attempts (anything that went to a shop): 0" |
| D.32 | 2.25 | All | Read again every on-screen line met above | Each is plain English, says what to do next and who does it, and shows no code (rule 12). Write down any that falls short |

## On a real shop

These lines prove the rest of the brief's "proven when" for delivery. They need the staging shop (`https://staging.cetechbpa.com`) or a training shop, and are **not run from the laptop**. Each is run only when the session has what it is marked with: **needs a key** (a WooCommerce key for that shop, typed by Frank into the key tool) and **needs Frank's word** (his yes in the session for that run, because it writes to a shop or places an order there).

| # | Do this | Needs | Must be seen |
| --- | --- | --- | --- |
| DR.1 | Read the orders of the staging shop with Keep the Delivery Engine's Details ticked, on a laptop site; open an order placed through the Delivery Engine (a test order Frank has placed, or one already there) | Needs a key | Its delivery section filled as the Delivery Engine recorded it at checkout (version 2 or 3), as in D.6; nothing written to the shop |
| DR.2 | The same for a pickup order and a cash on delivery order | Needs a key | As in D.7 and D.6; What to collect on the draft Sales Order |
| DR.3 | Make the draft Sales Order and the draft Delivery Note of a staging test order; submit both on the laptop site | Needs a key | The comment and the Instructions as in D.12 and D.15, with the shop's real words |
| DR.4 | With a Read and Write key, Sending to This Store Is Allowed and the store Live on the laptop site, deliver a staging **test** order in full | Needs a key and Frank's word (the shop's email stop must be on: WooCommerce emails the customer its Completed order email) | The order is Completed at the shop and nothing else of it changed; the change Sent |
| DR.5 | A Delivery Engine record of version 3 (the plugin's next contract), if the plugin has one by then | Needs a key | Read, version 3, with the same boxes filled; or a plain note of what could not be read |

## Found while writing this sheet (4 December 2026)

- All 30 November lines kept; the two delivery wording points of 30 November (the help that sent a Sales Manager to make a Delivery Note, the run-together refusal with a jump to the desk's home) and the on hold and delivered-in-full words are now lines D.1, D.18, D.19 and D.25. New lines: the step's own lines (D.4, D.5), a failed shipment (D.9), the top line before and after submitting (D.11, D.14), a closed Sales Order (D.20), and the counts (D.31).
- All the expected words were seen on 4 December 2026 in a dry run of every line on a laptop site, by calls made as each login (`Claude outputs/cb_lanes_2026-12-04/evidence_sheets/`), not on screen.
