# Company settings, with exceptions for one place

Each company has one list of settings. What the company chooses holds everywhere. A **storefront**, a **location**, a **market** or a **country** keeps only what differs there, and follows the company in everything else. Nothing is copied: a place with no exception has no record at all.

Asked for by the owner on 26 Dec 2026. Built the same day. **Nothing changes on a site until a person writes a value or a day:** a company that wrote nothing gets exactly what the store app did before (3 pm, 1 pm, 5 pm, Monday to Saturday, and the company's Default Holiday List in ERPNext).

## The rule that stands above all of it

**An online shop takes orders and payments at every hour of every day** (the owner, 26 Dec 2026). Closed days, the days of the week and cut-off times decide the day a customer is promised, and nothing else. No code that takes an order, reads a payment or sends a product, a price or stock may ask for them.

A test keeps it so (`tests/test_company_settings.py`, `TestBuyingIsNeverTiedToHours`): only `medusa/promise.py`, which works out the promised day, may ask for a company's days and times, and only the making of a draft Sales Order may ask for the promised day. A new place that asks has to be added to that test by name, with its reason.

## The levels

| Level | What it is in ERPNext | Example |
| --- | --- | --- |
| The whole company | The Company | The default for everything the company sells |
| Storefront | A Sales Channel: where the customer placed the order (`docs/SALES_CHANNELS.md`) | The web store, the app, the shop till |
| Location | A Warehouse of the company: where the goods leave from. An exception for a group of warehouses holds for every warehouse under it, and the nearest one wins | One branch |
| Market | A Market whose Company for Orders is this company (`docs/MARKETS.md`) | Ghana in cedis |
| Country | The country of the customer's delivery address | Togo |

**When two exceptions disagree,** the one higher in the company's order wins. The order starts as storefront, location, market, country, then the whole company, and after that the store app's usual value. A System Manager or PIM Manager moves a level up or down on the page; the whole company is always last. Each company has its own order.

Every answer says where it comes from: the usual value, the company, or one named place, and which other places said something else and were passed over.

**What a location cannot do always counts.** Goods do not leave a warehouse that is closed, whatever the shop says. So two things stand outside the order of who wins:

- A day written as **Closed** for the location the goods leave from, or for a group of warehouses over it, is closed for every order that leaves from there. No storefront, market or country opens it, and moving a level up or down does not either.
- The **Days of the Week with Delivery** written for that location count as well as the winner's: a day needs both. A storefront that adds Sunday does not make a warehouse work on Sunday.

Only the location itself opens a day of its own: its own line **Open**, which is nearer than its group's Closed and comes before its own days of the week. Everything a place merely chooses, such as a cut-off time, follows the order of who wins. Check a case says it in words: "The goods leave from … which is closed on this day", and beside the storefront's line "says open, but that does not open the place the goods leave from". (From the POII team's review of this page's first pull request, 26 Dec 2026.)

**A limit to know.** The location is the warehouse of the order's own part: each seller's part of a Medusa order counts with its own warehouse. Where the goods stand with another company and pass to the shop for the order (`docs/MEDUSA.md`, When the goods stand with another company), the closed days of that other company's warehouse are not counted.

## The page

**Company Settings** in the store app's menu, under Shops (`/desk/company-settings`). System Managers and PIM Managers change things. Sales Managers read. Nobody else can open it.

- **The whole company:** each setting with its value and where the value comes from, the places where it differs, the closed days from today on, and the order of who wins.
- **Storefronts, Locations, Markets, Countries:** the places of that level, those that differ first. Open one to see every setting as it holds there. **Make it differ here** keeps one line for that place; **Follow the company again** removes it. A place that says nothing any more has its record removed.
- **Check a case:** choose a storefront, a location, a market and a country, and read every setting and closed day that holds for such an order, with what was passed over. Use it before and after a change.

The page waits for the server before it says Saved, and reads everything again.

## The settings there are

All four are in the group **Delivery Days and Times**. They are used for the day promised to a customer of a Medusa shop who chose a Same-day or Next-day delivery (`docs/MEDUSA.md`).

| Setting | Usual value | What it decides |
| --- | --- | --- |
| Days of the Week with Delivery | Monday to Saturday | A day of the week that is left out is passed over |
| Same-day Delivery: Paid Before | 3:00 pm | Paid before it: the same day. Later: the next day with delivery |
| Same-day Delivery That Was Free: Paid Before | 1:00 pm | The same, where the delivery cost the customer nothing |
| Next-day Delivery: Paid By | 5:00 pm | Paid by it: the day after. Later: the day after that. The minute named still counts whole: 5:00:59 pm is in time |

**The shops still show these rules in fixed words of their own** ("paid before 3:00 pm", "Monday to Saturday"). Until a shop reads them from its orders, a change here changes only the day ERPNext counts. So agree a change with the shop's team first, and for a company that sells through Medusa change none of them yet (agreed with the Medusa team on 26 Dec 2026). Where ERPNext does count a later day than the shop's words gave, the draft Sales Order says so in its comment, with the day the customer read, so that somebody tells the customer.

## Closed days

A closed day has no delivery. A customer can still order and pay on it.

For one day, the first of these that speaks decides:

1. **The location the goods leave from keeps the day closed:** its own line Closed, or its group's (see What a location cannot do always counts, above).
2. **A place or the company names the day on this page,** in the order of who wins. A line says **Closed**, or **Open**: open here although the company is closed or the day of the week has no delivery. Where another place's Open decides, the days of the week written for the location still have to allow the day.
3. **The holiday lists: a day is closed when either closes it.** One is the company's Default Holiday List in ERPNext, without its weekly days off. The other is the shop's own list, which Medusa copies onto each Same-day and Next-day choice of the order (`metadata.cetech_delivery.closed`; all teams, 25 Dec 2026). Each of its days comes as `{"date": "YYYY-MM-DD", "name": …}` or as the plain date; both are read. An order without that list, or with one that holds no readable day, is counted with ERPNext's list alone.
4. **The days of the week,** as the setting above holds for the order, and as written for the location the goods leave from.

**For a shop that is connected to ERPNext, the ERPNext admins have the final say** (the owner, 26 Dec 2026; a shop that is not connected is changed by its own admins). That is why the two lists are joined and neither stands in for the other: a shop's list adds a closed day where ERPNext says nothing, it does not open a day that ERPNext's list closes, and it does not close a day that this page marks Open. As first merged on 26 Dec 2026, a few hours before that decision, the shop's list stood in for ERPNext's; that form was never released.

Two things follow for the people who keep the lists:

- **ERPNext uses the Default Holiday List for staff holidays too.** A day added there for staff reasons stops deliveries in every shop of the company. To keep delivering on such a day, press **Deliver on this day all the same** beside it on this page (it marks the day Open for the whole company; **Remove** takes that away), or mark it Open for one storefront only.
- **"Deliveries available: yes" at Medusa is not enough by itself** when ERPNext's list closes the day. The shops' shared case (1 January marked "yes" at Medusa, Next-day paid on Thursday by 5 pm, promised Friday 1 January) holds only while ERPNext's list does not close 1 January, or this page marks it Open. Where the two differ, the customer read the earlier day and the draft Sales Order says so.

A day closed here for one place is not sent to any shop: tell the shop's team, who add it at Medusa by hand for now.

## Shops that follow ERPNext (agreed among the teams; partly built)

On 26 Dec 2026 the Medusa, Delivery Engine, Matlao and CETECH storefront teams and ours agreed a proposal on Delivery Engine issue 285. The owner decided its main question the same day: **a shop that is not connected to ERPNext is changed by its own admins; for a shop that is connected, the ERPNext admins have the final say.**

Built, and off for every shop until a box is ticked: the joining of the two holiday lists (above), the finished result for each shop, the door at which a WooCommerce shop reads its own, and the sending to a Medusa store. The contract for the shops' teams, with the form of the document, the address, the key and how to switch it on, is [`COMPANY_SETTINGS_FOR_SHOPS.md`](COMPANY_SETTINGS_FOR_SHOPS.md). The sending to a Medusa store cannot be ticked until the owner allows its address and Medusa's side takes it. Not built: counting an order with the order's own values.

- **One source.** A company's hours, days of the week and closed days are edited in ERPNext, on this page, with the exceptions. What ERPNext closes stays closed in a connected shop, and what this page marks Open stays open there. A shop's own admin adds closed days in the shop's system (Medusa's holiday list, or the Delivery Engine plugin for a WooCommerce shop) only where ERPNext says nothing about the day. That last sentence is our reading of "final say", told to the owner. A shop that is not connected, such as a WooCommerce shop whose plugin stands by itself, keeps its own days and is not touched.
- **One form.** The store app works out who wins and gives each shop the finished result (`company_settings/for_shops.py`): for each selling company and each sales channel, the values that hold there, in the names the shops already read (`order_by`, `free_before`, `counted_from`, `closed_weekdays`, `closed`, `timezone`), with `open` for the days ERPNext itself keeps open. A WooCommerce shop reads its document with a read-only key of its own (built, off until ticked on its Store Connection). To a Medusa store it is sent when something changes and once a day, one request for each selling company (`medusa/delivery_settings.py`; built, off until ticked on its Store Connection).
- **Said where it is changed.** A storefront's page here has a card **What the Shop Reads from Here**: for each shop that sells as that storefront, whether it reads its days from ERPNext or is sent them, and what does not reach it yet. A WooCommerce shop with the Delivery Engine plugin uses only its closed days at first.
- **The order's own values then count.** Once a shop receives the finished result, the promised day is counted with what the order carries, so the day in ERPNext is the day the customer read; this page is asked only for a value the order does not carry. Until then it stays as it is now: this page first, and the draft says when the customer read an earlier day.

Until that runs on a staging, the rule above stands: for a company that sells through Medusa, change no time and no day of the week here.

## Adding a setting

1. Add it to `SETTINGS` in `company_settings/catalogue.py`: a key, its label, its kind (a time, days of the week, a whole number, or yes or no), the usual value, its group and one sentence on what it decides. Where the setting says what a place can or cannot do, as against what it chooses, give it `location_counts=True`: the value written for the location the goods leave from then counts beside the winner's.
2. Add its label to the options of **Setting** in `Bridge Setting Value`. A test fails while the two lists differ.
3. Ask for it where it is used: `company_settings.rules(company, storefront=…, location=…, market=…, country=…).value("the_key")`.

A setting that would touch ordering, paying or what a shop is sent does not belong here: see the rule above.

## The records

| Record | What it holds |
| --- | --- |
| Bridge Company Settings | One for a company's whole-company choices and one for each place that differs: the company, the level, the place, **Enabled** (untick to set it aside without deleting), and three tables |
| Bridge Setting Value | A line: the setting, its value, and why it differs |
| Bridge Closed Day | A line: the day, Closed or Open, and what the day is |
| Bridge Settings Level | Only on a whole-company record: the order of who wins |

A record is refused, with what to do, when its place is not named or belongs to another company, when the company already has one for that place, when a setting or a day is there twice, or when a value cannot be read ("… needs a time of day by the 24-hour clock, such as 15:00 for 3 pm"). The full form of a record has **Back to Company Settings**.

Upgrade: `bench migrate`. Four new record types, no patch, and no record that exists is changed.
