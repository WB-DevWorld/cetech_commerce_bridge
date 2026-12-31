# Watching: the regular comparison and alerts

Two things that keep a person told without anyone having to look (jobs 13 and 14 in `CLAUDE.md`). Both only read from the store.

## The regular comparison

Code: `cetech_commerce_bridge/woocommerce/comparison.py`.

**Turning it on:** on a store's Store Connection, tick **Compare Every Day**. The connection has to work (Test the connection says Works), and the store's products must have been brought in at least once.

**What it does, once a day:**
1. It asks the store only for what it changed since the last reading. WooCommerce's own "changed after" filter is used, in GMT, with 15 minutes to spare. This is a reading of the kind **Changes Only**, an Import Run like any other.
2. It updates the holding list.
3. It writes down what differs, as **Differences** (Store App, Watching):

| Kind | Meaning |
| --- | --- |
| New at the Store | A product the holding list did not have |
| Changed at the Store after It Was Matched | A product a person matched or took in, which the store has changed since. Look whether the PIM needs the change too |
| Product Count Differs | The store says it has more or fewer products than the holding list. A full reading (Bring in products) settles which are new or gone |
| Store Number Points at Nothing | The PIM keeps a store number the store no longer has |
| Gone from the Store | A product in the holding list the store no longer has (from 0.7.0). It is marked gone, with its choices; a PIM record it was matched to is left as it is |
| Stock Differs at the Store | The shop shows more pieces than it was told, or no longer counts the product. ERPNext's figure goes again by itself (`docs/STOCK.md`) |
| Price Differs at the Store | The shop shows another price than it was told. A person decides: **Send ERPNext's price again**, or the price in ERPNext's list (`docs/PRICES.md`) |

The last two need neither the tick nor products that were brought in: they are looked at for every shop that is sent stock or prices.

**What happens to a difference over time:**
- A difference found again stays one line, with its last date.
- Product Count Differs, Store Number Points at Nothing and the two about stock and prices are worked out afresh every time: one not found again becomes **No Longer True**.
- A PIM Manager marks differences **Seen** or **Resolved** (with a note): on their page, or several at once from the list's Actions menu.
- **Assign To** (Actions) gives a difference an owner.

**To compare at once:** Bringing in, **Compare with the store now**, on the Store Connection.

**How cheap it is:** on the staging shop on 19 Nov 2026, nothing had changed since the last reading. The comparison took one request and three seconds.

**Products deleted at the store** (from 0.7.0): after the reading, the store is asked for the numbers of all its products, and nothing else (100 to a page: about 50 short requests for the staging shop). A product the holding list has and the store no longer lists is marked gone. Only a complete answer is used: if a page fails, or the count changes while it is being asked, or the answer is empty, nothing is taken for gone that day.

**Choices (variations)** (from 0.9.0): WooCommerce does not always count a change to a choice as a change to its main product. So, for each product with choices that a person matched or took in (or one of whose choices they did), the store is asked for its choices' numbers and dates, and nothing else: one short request for each such product.

- A choice the store no longer has is marked gone and listed as **Gone from the Store**.
- A choice changed at the store since it was read is read again, whole, and listed as **Changed at the Store after It Was Matched**.
- A choice new at the store is kept and listed as **New at the Store**.
- Only a complete answer is used: if the answer is short or empty, nothing about that product's choices is decided that day.

**What it does not see:** the choices of products nobody has matched. A full reading (Bring in products) catches them.

## Alerts

Code: `cetech_commerce_bridge/monitoring.py`. Settings: **Alerts** (Store App, Watching).

**What is counted, every hour:**
- changes needing attention;
- changes not confirmed;
- store reference problems;
- messages needing attention;
- open differences;
- failed readings of a store;
- pictures that could not be copied to the public picture store;
- store orders needing a person;
- payments to check (store orders waiting for a person because of their payment).

**Who is told:** when any count has gone up since the last hour, every PIM Manager gets **one** notification in the bell (top right). It says which counts went up, from what to what, and opens the overview. Sales Managers are told about the two order counts only (Frank's choice of 23 Nov 2026); their notification opens the list of store orders waiting for a person. A count that stays the same or goes down tells nobody. By email as well only when **Also by Email** is ticked on the Alerts page (from 17 Dec 2026), and only while the site has an outgoing email account; without one the bell alone tells them.

Alerts start switched on: each upgrade switches them on if nobody has ever set the switch.

The Alerts page shows **Counts Last Time** in words, one count to a line ("Store orders needing a person: 2"), and when they were counted.

**Switching it off:** untick "Tell People When Something Needs Them" on the Alerts page. The counting goes on, so turning it on again does not alert about old news.
