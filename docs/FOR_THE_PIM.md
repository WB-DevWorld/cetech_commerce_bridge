# What the store app tells the PIM's page of a product

The PIM never imports the store app. Where its page of a product has to show something only the store app knows, it asks through a hook: it calls every function a store app registered under the hook's name, and shows what comes back to a person who may read the product. A store app that fails is logged and left out, and the page still opens (`cetech_pim/services/in_shops.py` is the pattern).

Two hooks about a product at the shops, and four about products that customers asked for and we do not have (part 4), all registered in `cetech_commerce_bridge/hooks.py`. They read this site's own records only: no shop is asked, and nothing of a shop's key or of the inner settings of its connection is ever in an answer. Only `pim_product_added_for` writes, on customers' requests. Code: `cetech_commerce_bridge/guided/product_shops.py` and `cetech_commerce_bridge/new_products.py`. Tests: `tests/test_guided_product_shops.py`, `tests/test_new_products.py`.

| Hook | Function | For |
| --- | --- | --- |
| `pim_product_delivery` | `cetech_commerce_bridge.guided.product_shops.delivery(product, surface, country=None)` | Step 3 of preparing a product, "Prepare a shop and market": delivery for this product at this shop, and for one country where the PIM names the market's |
| `pim_product_in_shops` | `cetech_commerce_bridge.simple.product_in_shops(product)` | "Review and publish": how far the product has come at each shop |
| `pim_products_asked_for` | `cetech_commerce_bridge.new_products.waiting()` | My Work: what customers asked for that nobody has added yet |
| `pim_products_goods_here` | `cetech_commerce_bridge.new_products.goods_here(products)` | My Work and All Products: which of these products have goods here, so that their row leads to the photos |
| `pim_product_asked_for` | `cetech_commerce_bridge.new_products.of_product(product)` | Every step of a product: that customers wait for it, and what happens next with their requests |
| `pim_product_added_for` | `cetech_commerce_bridge.new_products.added(product, key)` | Which product a request became |

One function the page may call by name, because a line of the second answer gives that name:

| Function | For |
| --- | --- |
| `cetech_commerce_bridge.guided.product_shops.try_again(product, shop)` | Try again, for the one shop that did not take the product |

## 1. Delivery at one shop: `pim_product_delivery`

`delivery(product, surface, country=None)`

- `product`: the name of a PIM Product Model.
- `surface`: the code of a PIM Sales Surface (its name).
- `country`: nothing, or the one country to answer for (26 Dec 2026; "For one country" below).

Without a country it returns one object with exactly these nine keys:

| Key | What it holds |
| --- | --- |
| `state` | One of `ready`, `missing`, `not_checked`, `held`, `off`, `unknown` (the table below) |
| `title` | One line in staff words, with the shop's name: "Delivery is set up for Matlao" |
| `lines` | A list of plain sentences, in this order: each delivery set-up of the shop for where it sells (the country and place, each delivery and pick-up choice with its promise in words, the first three of each kind by name and the rest as "and 4 more", and the day it was checked); why a set-up does not count yet; the product's own delivery wish at this shop, or that it has none (and that a PIM Manager can give it one, for whoever may not); what is missing for a product the customer collects; whether a new listing waits |
| `holds` | `true` when this shop holds a new listing of this product until delivery is put right: the listing waits on the send list now, or will wait when it is sent. `false` otherwise, also for a product the shop already has, which is never held |
| `who` | Who can put it right, in words ("A PIM Manager"), or `null` when nothing is wrong or nothing is known |
| `fix` | `{"label", "route"}` or `null`. The one task that puts delivery right at this shop, for a login that may do it (a PIM Manager or System Manager). `route` is a Desk address that opens it: the set-up to check, or a new set-up with the shop and its country filled in (`/desk/bridge-delivery-set-up/new?external_instance=…&country=…`). `null` for anybody else, and when the state is `ready` or `unknown` |
| `shop` | The shop's name as staff know it, or `null` when the state is `unknown` |
| `wish` | The product's own delivery wish at this shop in words ("Pick-up only"), or `null` when it follows the shop's set-up |
| `change_wish` | `{"label", "route"}` or `null`. Where a PIM Manager writes or changes this product's wish, with the product and the shop already chosen, on a store of several shops also its sales channel. On that form a line leads back to the product's page. `null` for anybody else |

| `state` | When |
| --- | --- |
| `ready` | The shop has a set-up that counts for where it sells (enabled, with a choice, checked by a person), and a product the customer collects finds a pick-up choice in it |
| `not_checked` | A set-up is written for where the shop sells and does not count yet |
| `missing` | The shop holds new products for delivery and nothing is written; or the product's wish says the customer collects it and the checked set-up has no pick-up choice |
| `held` | A listing of this product waits on the send list for the shop's delivery set-up at this moment |
| `off` | Nothing is written and the shop does not hold new products for delivery: advice, and nothing waits for it |
| `unknown` | The store app cannot say: it sends nothing to this sales surface, the surface or the product does not exist, or the person may not read the product. Then `lines` is empty or one sentence, and nothing else is told |

The rules are those of `docs/DELIVERY_SETUP.md` (PIM D76); this answer adds none. A shop is found from the sales surface: the surface's own shop, or the Medusa store whose connection names the surface. A wish written for the surface's own sales channel is said before one for the whole store.

### For one country

Step 3 prepares one shop and one market, and the market has a country. Asked for the shop as a whole, the answer above showed the set-ups of the country of the shop's own market, also to a person preparing words for another country. With `country` the answer is for that destination and no other.

**How the country is named.** By the name of an ERPNext Country record ("Togo"). The PIM's places and sales surfaces link to that record type and so does a delivery set-up, so the PIM hands over the name it holds and nothing is translated on the way. The record's two-letter code is understood as well ("tg", in either case). Nothing, an empty text, or a country this site has no record of: the answer is the one for the shop as a whole, exactly as above, with nine keys.

**How the caller knows which answer it got.** An answer for one country has a tenth key, `country`: the name of the Country record it answered for. An answer without that key is for the shop as a whole. A caller that asked about a country and reads no `country` back says so to the person, and does not show the answer as that market's.

**What the answer holds.** The same keys, said for that country:

| `state` | When, for the country asked about |
| --- | --- |
| `ready` | The shop has a set-up for this country that counts, and a product the customer collects finds a pick-up choice in it |
| `not_checked` | A set-up is written for this country and does not count yet |
| `missing` | Nothing is written for this country, and the shop holds new products for delivery or has checked set-ups for other countries; or the customer collects the product and this country's checked set-up has no pick-up choice |
| `held` | A listing of this product waits on the send list for the shop's delivery set-up at this moment |
| `off` | Nothing is written for any country and the shop does not hold new products for delivery |
| `unknown` | As above; then there is no key `country` |

`title` names the country and the shop ("Delivery to Togo is set up for Matlao", "No delivery set-up for Togo at Matlao yet"). `lines` holds only this country's set-ups. Where nothing is written for it, a line says so, and where the shop has checked set-ups for other countries they are named and nothing more: "Its checked set-ups are for Ghana. They say nothing about Togo." Another country's choices are never in the answer. `fix` opens this country's set-up, or a new one with the shop and this country filled in.

**What happens to a new product is said as it is.** The box **Hold New Products Until Delivery Is Set Up** belongs to a shop, not to a country (`docs/DELIVERY_SETUP.md`): it looks at the country of the shop's market, or, for a shop with no market, at any checked set-up whichever country it is for. It never looks at the country asked about here. So `holds` and the last of the `lines` are read from the send list's own decision (`delivery_setup.held_reason`) and say one of these:

| What is so | What the line says | `holds` |
| --- | --- | --- |
| A listing of this product waits now | The send list's own sentence for it | `true` |
| The box is ticked, the shop does not have the product, and no set-up the box looks at is checked | "New products are held at this shop until a delivery set-up for Ghana is checked: the listing waits on the send list, and goes by itself afterwards." For a shop with no market: "... until one of its delivery set-ups is checked, for whichever country: ..." Where the box looks at another country than the one asked about, one more line: "The hold looks at Ghana, the country of this shop's market. A set-up for Togo does not end it." | `true` |
| The box is ticked, the customer collects the product, and no checked set-up the box looks at has a pick-up choice | The same, said for the pick-up choice | `true` |
| The state is `ready` and nothing holds | No line | `false` |
| The shop already has the product | "Nothing waits for it: the shop already has this product, and a product the shop has is never held." | `false` |
| The box is not ticked | "Nothing waits for it: Hold New Products Until Delivery Is Set Up is not ticked for this shop, so a new product goes there without a checked set-up for Togo." | `false` |
| The box is ticked and another checked set-up is enough for it | "Nothing waits for it, though Hold New Products Until Delivery Is Set Up is ticked for this shop: ..." with which set-up is enough for it, and "A new product goes there without a checked set-up for Togo." | `false` |

So a country with no set-up is never called held when the send list would let the product through, and a country whose set-up is ready is still called held where the shop's own hold looks at another country that has none. A hold for each destination would be a new rule; this answer adds none (PIM D76, D81 point 13).

**Who sees what.** Until now only a PIM Manager or System Manager saw a shop's delivery set-ups. Through this answer, anybody who may read the product is shown the set-up's choices in words on the product's page. They hold no price and no rule.

## 2. How far a product has come at each shop: `pim_product_in_shops`

`product_in_shops(product)`, with `product` the name of a PIM Product Model. It returns a list with one object for each shop the store app is connected to, and an empty list for a person who may not read the product.

The six keys the PIM has read until now are unchanged, in name and in what they hold:

| Key | What it holds |
| --- | --- |
| `shop` | The shop (its External Instance) |
| `title` | The shop's name |
| `key` | Where the product stands: `sent`, `there`, `waiting`, `stopped`, `unsure`, `not_sent`, `not_listed`, `off`, and the keys of a product that is kept back (`off_sale`, `stop_waiting`, `stop_refused`, `by_hand`) |
| `label` | The same in staff words, shown as it is |
| `tone` | `green`, `blue`, `orange` or `gray` |
| `note` | What to do, or `null` |

Nine more keys stand beside them (26 Dec 2026; `newer`, `go`, `retry.helps` and `sellers` 27 Dec 2026):

| Key | What it holds |
| --- | --- |
| `surfaces` | The codes of the PIM Sales Surfaces that are this shop's, so that a line can be shown with the destination it belongs to |
| `sellers` | `{surface code: [company names]}`: who sells what is listed there. At a Medusa store the company named for the surface, and after it those of Who Sells in Each Shop while Several Companies May Sell the Same Product is ticked; at any other shop its Company for Orders. A surface without a company is left out |
| `stage` | One of `not_for_shop`, `prepared`, `queued`, `held`, `failed`, `unsure`, `accepted`, `seen`, `visible`, `off_sale` (the table below) |
| `stages` | A list of five steps, in order, with the keys `prepared`, `queued`, `accepted`, `seen`, `visible`. Each is `{"key", "label", "number", "state", "note"}`, the shape `pimJourney.steps(rows)` takes. `state` is `done`, `todo`, `waiting`, `blocked` or `open`; `note` is a short sentence or `null` |
| `last` | `{"result", "when", "on"}` or `null`: the last thing that is known for certain, in words ("The shop took it", "A reading of the shop found it published"), when in staff words ("26 Dec, 10:15") and as a date and time |
| `who` | Who puts it right when it does not go on by itself, in words ("A PIM Manager", "A System Manager"), or `null` |
| `retry` | `{"label", "method", "args", "confirm", "helps"}` or `null`. Only when the stage is `failed` and the login may decide about a change (a PIM Manager or System Manager). `label` is "Try again"; `method` is `cetech_commerce_bridge.guided.product_shops.try_again`; `args` is `{"product", "shop"}` for exactly this line; `confirm` is the question to ask first; `helps` is `true` where the shop could not be reached or was busy, so that sending it again is the thing to do, and `false` where it refused something that is put right first |
| `newer` | `true` where the shop has the product and a newer approved version is not on the send list yet. The stage is then `prepared`, and `note` says that it waits |
| `go` | `{"label", "address"}` or `null`. Only when the stage is `unsure` and the login may decide: the update on the send list, where a person says whether it arrived |

| `stage` | What is known | The step `queued` | Later steps |
| --- | --- | --- | --- |
| `not_for_shop` | The PIM does not list the product for this shop | `todo` | `todo` |
| `prepared` | Listed for this shop; nothing is on the send list yet | `todo`, "Not sent yet" | `todo` |
| `queued` | A change waits its turn on the send list, or is being sent | `waiting` | `todo` |
| `held` | Every change that waits is held for a reason a person ends; the note says the reason | `blocked` | `todo` |
| `failed` | The shop did not take it | `blocked` | `todo` |
| `unsure` | It went out and no answer came back | `open` | `todo` |
| `accepted` | The shop answered that it took it; it has not been read since, or a reading did not find it (then `seen` is `blocked`) | `done` | `accepted` is `done` |
| `seen` | A reading of the shop made afterwards found it there, not published | `done` | `seen` is `done`, `visible` is `open` with why |
| `visible` | That reading found it published | `done` | all `done` |
| `off_sale` | The product is kept back, or taken off this shop's list | `todo` | `todo` |

While a newer version is prepared, waits, failed or is not confirmed and the shop still has an older one, the stage is that of the newer version, the step `accepted` carries the note "It has the version of …", and `last` says when the shop took the older one.

**Seen and visible** are known only where the shop is read back after it took the product: for a Medusa store its comparison (Compare Every Day on the connection, or Compare with the store now), for a WooCommerce shop the reading of its products into Store Products. Without such a reading the stage stays `accepted` and the step `seen` says "The shop has not been read since". Visible means published at the shop on the day of that reading. A new product that the store app puts on sale by itself at a WooCommerce shop (Put New Products on Sale by Themselves) is known without such a reading: `seen` once it was looked at there, with "Not on sale there yet" on the last step, and `visible` from the day it went on sale, which the step names. A later reading of the shop counts before that. Whether the price and the stock let a customer buy it is not judged here. At a WooCommerce shop a stop that hid the product ends all that was found before it, also once the product is sold again: `seen` names the day it was taken off sale and `visible` stays `open` ("Taken off sale on 31 Dec, 14:48. A person publishes it at the shop") until a later reading finds it published.

**Not told:** which boxes of the product changed between two versions. The send list keeps each change whole, not what differs from the one before.

## 3. Try again: `try_again(product, shop)`

A POST call, with `product` and `shop` exactly as a line's `retry.args` gives them. It returns `{"again": how many changes, "message": one sentence for the person}`.

- It gives another round only to the changes of this product for this shop that stand at Needs Attention, the oldest first, through the send list's own Try again now. Nothing of another shop or another product is touched.
- It sends nothing itself. The send list sends in its next round, under its own locks: the shop Live, sending allowed, a key for Read and Write.
- `pim_products_not_taken` (27 Dec 2026): `fn()` gives `[{"product", "shops", "unsure"}]` for a login that may decide, and an empty list for every other: the products that a shop did not take and those whose answer never came, by the names of the shops, which are the names of the sales surfaces the product is listed for (27 Dec 2026; the connection's name only where it is listed for none). The PIM puts them on My Work. At most 24 at once, the longest waiting first.
- A change that is Not Confirmed is never sent again from here: the shop may have it. A PIM Manager looks at the shop and settles it on the send list.
- Refused, with a sentence that says what to do: a login that may not read the product, or that is not a PIM Manager or System Manager (`PermissionError`); a product or shop that does not exist (`DoesNotExistError`); nothing stopped (`ValidationError`: "Nothing of this product stopped at …").
- Pressed twice, the second press finds nothing stopped and is refused: no change is listed twice.

## 4. Products that customers asked for

The PIM's side is its decision D81, point 17 (`cetech_pim/services/asked_for.py`), which holds the contract. The rules are in `docs/CUSTOMER_REQUESTS.md`, "A product that is new to us". No answer names a customer.

**`waiting()`** gives a list of `{"key", "words", "line", "mark", "go"}`, the oldest first. One line stands for every waiting request in the same words; `key` is the oldest of them. `line` says how many want how many, at which shops and since when; `mark` the earliest day a customer named; `go` is the request's page, and empty for a login that may not open it. Somebody kept to some companies by User Permissions sees the requests of those companies.

**`of_product(product)`** gives nothing, or `{"line", "why", "state", "go", "label"}` for a product that a request names and that is not finished. `state` is one of:

- `needs_item`: no version has a stock item that can be bought;
- `choose`: it has versions, and a person says on the request which one is wanted;
- `goes_on`: there is nothing to choose, or the requests have their Item and wait for the goods;
- `goods_here`: goods that customers wait for have come, all of them or the first pieces, also while a request does not say yet which version its customer wants (`why` then says both). The PIM then opens the product at Step 1 while it has no photo.

**`added(product, key)`** puts the product on the request `key` and on every other waiting request in the same words. It refuses with a `ValidationError` in staff words where the request is gone, waits no more, or was given another product a moment ago; the PIM then makes no product. The same product again changes nothing. It commits nothing; the requests take the stock item in a job after the PIM has saved, and the round of every minute looks again.
