# Delivery set-ups: what a shop offers, a product's wish, and the hold on new products

Built on 26 December 2026 from section 8 of the owner's description of the product stages ("Delivery Configuration Within Stage 3"): delivery belongs to a shop and a market, not to the product in general; a shop has a set-up for each country or place; one product may differ from it; and a product is not published to a shop that has no delivery set-up. **Everything here starts switched off or does nothing until a person uses it.** Not released.

## Who owns what stays as it is

Nothing in this part changes who decides about delivery (CETECH-ERPNext ADR-0012, accepted by Frank on 23 Dec 2026):

| What | Where it is kept and changed |
| --- | --- |
| Areas, offers, rate cards, prices, surcharges and promise rules | The delivery system: the Delivery Engine at a WooCommerce shop, the shop's own delivery choices (shipping options) at Medusa, Delivery HQ later (`docs/DELIVERY_HQ.md`) |
| Packed weight and size, delivery class, battery, flammable, fragile, sent abroad | The PIM |
| Warehouses, pickup points, couriers, riders | ERPNext |
| Holidays | The company's Default Holiday List in ERPNext, and a Medusa shop's own list at Medusa, one for each selling company (all teams, 25 Dec 2026): a day is closed when either closes it, because for a connected shop the ERPNext admins have the final say (the owner, 26 Dec 2026). A day kept open against a list, or a closed or open day for one storefront, location, market or country: Company Settings (`docs/COMPANY_SETTINGS.md`) |
| Cut-off times and the days of the week with delivery, for the day ERPNext counts | Company Settings (`docs/COMPANY_SETTINGS.md`). The words a customer reads stay with the shop |
| What a customer chose and what it cost | The shop, at checkout; the store app reads it with the order (`docs/ORDERS.md`, `docs/DELIVERY_ENGINE_FIELDS.md`) |

**The store app never prices a delivery**, and it never writes to the Delivery Engine or to a Medusa shop's delivery choices. So a set-up here is words only. It has no box for an amount of money, and a test fails if one appears.

## What a set-up is, and is not

A **delivery set-up** (`Bridge Delivery Set-up`) writes down, for **one shop** and **one country**, or one region or town of it, which delivery and pick-up choices the customer has there:

| Box | What it is |
| --- | --- |
| Store | The shop. It cannot be changed afterwards |
| Country | The country the customers are in |
| Region or Town | Empty for the whole country. Filled in when the shop offers something else in one place, such as Greater Accra |
| Who Keeps the Delivery Rules | The Delivery Engine at the shop, The shop's own delivery choices (Medusa), or By hand. It says where the rules are kept; it changes nothing there. Left empty, a Medusa shop gets its own choices and any other shop By hand |
| Delivery and Pick-up Choices | One line for each choice: its name as the customer reads it, Delivery or Pick-up, the promise in words ("Next working day"), a note for staff |
| Enabled | Untick to set the set-up aside without deleting it |
| Checked By, Checked On | Written only by the button **I have checked this set-up** |

There is one set-up for a shop, a country and a place; a second one is refused, with what to do.

**A set-up counts only when all three are true:** it is enabled, it holds at least one choice, and a person has pressed **I have checked this set-up**. Changing the country, the place, who keeps the rules, or a choice's name, kind or promise takes the check back, and the page says so: the check always stands for what is written. A note for staff does not.

It is not a rule, a rate card or a price, and it is not sent to a shop as one. It is what staff agreed the shop offers, kept where the people who publish products can see it.

### Reading the choices from the shop

- **A Medusa shop:** the button **Read the delivery choices from the shop** on a saved set-up reads the shop's delivery choices for the set-up's country and fills in their names and whether each is delivery or pick-up. It only reads, at an address the store app's key may already read (the shop's stock locations, with their delivery and pick-up sets, areas and choices, as Medusa's own Locations page asks for them; Medusa 2.24.3). It asks for no price. A choice the table has keeps what a person typed beside it; a new one is added, with where it sends from in its note; one the shop no longer offers there is left and named, for a person to remove; lines typed by hand are never touched. The promise in words is typed by a person: Medusa keeps no box for one, and a choice says it at most in its name ("Same-day ...", "Next-day ...", from which `medusa/promise.py` works out the day of an order). A shop that cannot be reached, that refuses, or that answers in a shape the store app does not know gets a plain message, and nothing is changed. Not tried against a real Medusa yet.
- **A WooCommerce shop with the Delivery Engine:** there is no address to read the engine's offers from today, so the choices are typed by hand, and the page says so. The store app does not touch the plugin (rule 2 of `AGENTS.md`).

Reading is not checking: a person reads what came in, types the promises, and presses **I have checked this set-up**.

## A product's wish at one shop

A **product delivery wish** (`Bridge Product Delivery`) says what the seller wants for one product at one shop, where it differs from the shop's set-up:

| Delivery Wish | Meaning |
| --- | --- |
| As the shop's set-up | Nothing special. The same as having no line |
| Pick-up only | The customer collects it |
| Not delivered from this shop | It is not delivered from here; the customer collects it |
| Ask the customer service first | The customer is asked to get in touch before ordering |

One line for a product at a shop. A Medusa store may be several shops, one for each of its sales channels: there the optional box **For This Sales Channel Only** makes the wish one for one shop of the store (one of the lines under Sales Channel for Each Medusa Sales Channel on its connection; the page offers them by the name their orders get). With the box empty the wish is for every shop of the store. A product has at most one wish for the whole store and one for each channel, and the box is chosen when the wish is made. It holds a wish and a note, never a price or a rule. The delivery system still decides what a customer is offered: a wish that it is to follow has to be set up there as well (see the questions below). A deleted PIM product takes its wishes with it.

**At a Medusa shop** a product whose wish is not the usual one carries `metadata.cetech_delivery_wish`, whenever a person wrote one, whatever the box below says: the box only holds new products (agreed with the storefront team, CETECH-ERPNext issue 206, 26 Dec 2026). A product that never had a wish is sent exactly as before, without the field.

| The product's wishes at the store | `metadata.cetech_delivery_wish` |
| --- | --- |
| One, for the whole store | One word: `"pick_up_only"`, `"not_delivered"` or `"ask_first"` |
| One that names a sales channel | An object by Medusa sales channel id: `{"sc_...": "pick_up_only"}`. A channel with no wish is not in it |
| One for the whole store and one for a channel | The object, in which the whole store's wish fills the other channels of the connection: `{"sc_A": "pick_up_only", "sc_B": "ask_first"}` |
| A channel whose own wish is As the shop's set-up | That channel is left out, also beside a wish for the whole store |
| None, or only the usual one | The field is not there, or is sent as null once it was |

A storefront may show it; one that does not know the field shows the product as before. The store hears of a wish at once: when one is written, changed or removed, the product's last change goes again with the wish as it stands, and takes the place of one that still waits on the send list. So a new product that was held carries its wish when it goes (the first walk found that it came an hourly round later). A product that was never worked out for the store gets it with the hourly round.

## The hold

On a shop's **Store Connection**, under **Delivery Set-ups** on the tab Delivery and Payments: **Hold New Products Until Delivery Is Set Up**. Off until a System Manager ticks it. With the box unticked nothing below happens, and nothing is asked.

With it ticked, a **product the shop does not have yet** waits on the send list:

| While | Held Because |
| --- | --- |
| The shop has no set-up that counts for the country it sells in: the country of its **Market**, whether the set-up is for the whole country or for one place in it; for a shop with no market, any set-up of the shop that counts | **No Delivery Set-up for This Shop Yet** |
| One of its wishes at the store, for the whole store or for one sales channel, is Pick-up only or Not delivered from this shop, and no set-up that counts has a pick-up choice | **No Pick-up Choice at This Shop Yet** |

It goes by itself, at the next round of the send list, once that is put right: a set-up is checked, a pick-up choice is added and checked, the wish is changed, or the box is unticked.

What the hold never does:

- **A product the shop has is never held**, taken off or frozen. Its later changes keep flowing, also when its set-up is set aside or deleted afterwards. "Has" means the PIM holds the shop's number for it, or a change to it reached the shop, is on its way, or went out with no answer.
- **Stock figures, prices and stops are never held.** Only a product's own change is looked at (`catalogue.product.save`). A choice of a product waits for its main product, as it always did.
- It deletes nothing, cancels nothing and changes nothing at a shop.

The hold is one more reason on the send list, so it is the same for both kinds of shop:

- **WooCommerce:** a PIM Manager presses **Send to the store** on the product's store plan, as before. The product goes on the send list and waits there, and the answer to the press says why and what to do.
- **Medusa:** the hourly round works out the products as before. A new one waits on the send list; one the shop has gets its changes and prices.

Both wishes that mean "the customer collects it" need a pick-up choice. The owner's description names Not delivered from this shop; Pick-up only is held in the same way, because a product that may only be collected cannot be bought at a shop that offers no pick-up.

## Where staff see it

- **On the Store Connection**, under Delivery Set-ups: the shop's set-ups in a line each, whether each one counts and why not, how many products wait, and, under **Set up** top right, **Add a delivery set-up** (with the market's country filled in).
- **On Orders and Shops** (`store-home`), the page of what needs you: one line for each shop with the box ticked that has products waiting, "Products waiting for a delivery set-up at" the shop, with the number. It opens those changes on the send list.
- **On the send list:** Held Because, with a line that says what ends it.

## Who may do what

| Who | What |
| --- | --- |
| System Manager | Ticks Hold New Products Until Delivery Is Set Up on the Store Connection |
| PIM Manager, System Manager | Make and change set-ups and wishes, read a Medusa shop's choices, press I have checked this set-up |
| PIM Editor, PIM Reviewer, PIM Viewer | Read a product's wish. They do not see set-ups, which belong to the store app's own pages |
| Sales staff | Neither |

## Questions for the delivery teams

For the store app to read each system's choices through an address, as section 8.1 of the owner's description asks:

**The Delivery Engine team (WooCommerce, and Delivery HQ):**

1. Is there, or can there be, a read-only address that lists the offers a shop makes, by area: for each, its public name, whether it is delivery or pick-up, the countries, regions and towns it covers, and the promise as the customer reads it? No prices are needed.
2. Which key reads it: the WooCommerce key the store app holds, with which WordPress right, or the signed call of the Delivery HQ contract?
3. Does an offer have a number that stays the same when it is renamed, so that a set-up can keep what a person typed beside it?
4. Can a product be marked pick-up only, or not delivered, at the engine (its product price exceptions, or the PIM's delivery class `collection_only`), and should the store app send the seller's wish there? Under which product code?
5. For Delivery HQ: will the contract get a call that lists published offers per shop and area, so that one reading serves every kind of shop?

**The Medusa team:**

1. May the store app's key go on reading stock locations with `fulfillment_sets`, their `service_zones`, `geo_zones` and `shipping_options` in the `fields` it asks for? The address is already allowed; this asks whether the wider answer is meant to be.
2. Do the shop's service zones always name their countries in `geo_zones.country_code`, also once Delivery HQ gives one calculated option (ADR-0012, CM6)? Then the reading by country stays right.
3. Is the fulfilment set's `type` always `shipping` or `pickup`?
4. Is the promise a customer reads kept anywhere at the shop (an option's `data` or `metadata`, or a text of the storefront), so that it can be read and need not be typed?
5. Will the storefronts read `metadata.cetech_delivery_wish` (`pick_up_only`, `not_delivered`, `ask_first`), and what should each show? Answered in part on 26 Dec 2026 (issue 206): the storefront walked it to its payment page; the field is one word, or an object by sales channel id, as above.
6. Can a product be kept to pick-up at Medusa itself (a shipping profile of its own, or a rule on the options)? The store app sends every product with the default shipping profile today.

## For whoever builds on it

`guided/product_shops.py`: `delivery(product, surface, country=None)`, what the PIM's page of a product shows about delivery at one shop, and for one destination country where the PIM names the market being prepared (`docs/FOR_THE_PIM.md`); it reads only and adds no rule. The hold stays a shop's: for a country the box does not look at, the answer says that nothing waits, in those words.

`delivery_setup.py`: `counts(setup)`, `counting_setups(store)`, `countries_of(store)`, `wish_of(product, store)` (the whole store's), `wishes_of`, `is_collected`, `wish_told(product, store)` (what a Medusa store is told), `channels_for_a_wish(store)` (for the page), `held_reason(change)` (asked by `sending/outbox.held_reason` after every other reason), `at_the_shop(change)`, `release(store)` (gives waiting changes their place in line back when a set-up, a wish, the box or the market changes), `confirm(name)`. `medusa/delivery_choices.py`: `read_choices(name)`, `choices_in(locations, country)`. `MedusaClient.delivery_sets()`. The two reasons are in `sending/__init__.py` (`HELD_NO_DELIVERY_SETUP`, `HELD_NO_PICK_UP`), with the other reasons about one change, which the worker leaves standing when a store opens.

`medusa/products.carry_delivery_wish(store, product)` sends a product's last change again with its wish. Tests: `tests/test_delivery_setup.py`, `tests/js/test_delivery_set_up.js`, `tests/js/test_bridge_product_delivery.js`.

## Not yet

- A shop that sells in several countries has one market, so one country is asked for. Several countries wait for markets per sales channel.
- The set-up is not sent to a shop, and a storefront does not read the promise from it.
- Nothing is read from the Delivery Engine.
- A wish is told to a Medusa shop only. At WooCommerce it holds a new product, and nothing is sent.
- The set-ups and wishes are not in the store app's menu: they are reached from the Store Connection. A wish is made from its list (`/app/bridge-product-delivery`). The PIM's product page can ask what a shop offers and what a product's wish is, and where a PIM Manager puts either right (the hook `pim_product_delivery`, `docs/FOR_THE_PIM.md`).
