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
| Next-day Delivery: Paid By | 5:00 pm | Paid by it: the day after. Later: the day after that |

**The shops still show these rules in fixed words of their own** ("paid before 3:00 pm", "Monday to Saturday"). Until a shop reads them from its orders, a change here changes only the day ERPNext counts. So agree a change with the shop's team first, and for a company that sells through Medusa change none of them yet (agreed with the Medusa team on 26 Dec 2026). Where ERPNext does count a later day than the shop's words gave, the draft Sales Order says so in its comment, with the day the customer read, so that somebody tells the customer.

## Closed days

A closed day has no delivery. A customer can still order and pay on it.

For one day, the first of these that speaks decides:

1. **A place or the company names the day on this page,** in the order of who wins. A line says **Closed**, or **Open**: open here although the company is closed or the day of the week has no delivery.
2. **The holiday list.** For a Medusa order that is the shop's own list, which Medusa copies onto each Same-day and Next-day choice of the order (`metadata.cetech_delivery.closed`; all teams, 25 Dec 2026): it is what the customer was shown. For an order without it, the company's Default Holiday List in ERPNext, without its weekly days off.
3. **The days of the week,** as the setting above holds for the order.

So Medusa stays the home of its shops' holidays, ERPNext's list stays the fallback, and what is written on this page comes before both. A day closed here for one place is not sent to any shop: tell the shop's team, who add it at Medusa by hand for now.

## Adding a setting

1. Add it to `SETTINGS` in `company_settings/catalogue.py`: a key, its label, its kind (a time, days of the week, a whole number, or yes or no), the usual value, its group and one sentence on what it decides.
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
