# Sending a product to a store

From 0.6.0 (Frank's "Build the sender", 19 November 2026). The store app can create and change a product at a WooCommerce store. **Nothing goes to a store until three locks are open**, and the send list says which one is shut:

| Lock | Who opens it | Held Because, while it is shut |
| --- | --- | --- |
| The store's External Instance and its External System are Enabled, and the instance's Outbound Mode is Live | A PIM Manager | Store Switched Off, Store Not Live |
| The store has a Store Connection | A System Manager | No Connection to This Store |
| That connection holds a key made for **Read and Write**, and **Sending to This Store Is Allowed** is ticked | A System Manager, on the owner's word | Sending Not Allowed for This Store |

Until then a change waits on the send list, and goes out when the last lock opens. A PIM Manager who no longer wants it cancels it first.

## Sending one product

1. The product and its listing are approved and the listing is prepared, as for **Capture plan for review**.
2. The product's store plan (its **WooCommerce Publication Profile**) can go as it is: every category has its number at the store. Capture plan for review says what is missing. Pictures do not stop it (from 0.7.0): see Pictures below.
   - A category the store has: map it on The Map (from 0.6.0 that keeps its number).
   - A category the store does not have: **Send missing categories** on the profile (from 0.7.0). It puts each missing category of the product's path on the send list, the one above first; a category waits until the one above it is at the store. At the store, a category of the same name under the same parent is never made twice: the change stops for a person, who maps it on The Map. A category the store has is never changed.
3. On the profile, a PIM Manager presses **Send to the store**, under Publication, and says yes.

That puts the product on the send list:

| Kind of product | What goes on the list |
| --- | --- |
| Simple | One change: the product |
| With choices (Variable) | One change for the main product, and one for each choice. A choice waits (Its Main Record Is Not at the Store Yet) until the main product is at the store |

**Where the shop holds new products until its delivery is set up** (26 Dec 2026, off by default; `docs/DELIVERY_SETUP.md`): the product goes on the send list as always, and one the shop does not have yet waits there, Held Because "No Delivery Set-up for This Shop Yet", until a PIM Manager has checked a delivery set-up for the shop's country. The answer to the press says so and what to do. It goes by itself afterwards. A product the shop has goes as before.

Pressing again with nothing changed adds nothing. (Right after a product's first sending, when the store gave its pictures numbers, one more change is listed: the plan now gives the pictures by number. It goes as a change to the same product and creates nothing.) After a change in the PIM, prepare the listing again and press again: the newer change takes the place of one that has not gone yet.

## What the store is sent

| The store | What happens |
| --- | --- |
| Does not have the product yet (the PIM holds no store number for it) | First the store is asked for a product with the same SKU (and, where the shop gets each company's own, with the PIM's code), or, with no SKU, the same web path. If it has one, nothing is created: the change stops for a person, who matches that product in **Store Products** and sends again. Otherwise the product is **created as a hidden draft**. It is then read back, and the attempt says whether the store shows what was sent |
| Has the product (the PIM holds its number, from an earlier sending or from a match in Store Products) | Its words, pictures, categories and attributes are **changed**. Its status and its visibility are never sent: a product that is live stays live, a draft stays a draft. An empty list of pictures or categories is left out, so it never clears what the store has |

**Putting it on sale is a person's step at the shop**, unless the shop asks for it by itself (below). A new product arrives as a hidden draft, and each of its choices (variations) arrives as a draft of its own. In the shop's admin a person looks at it, sets it to Published and its catalogue visibility to Shop and search results. For a product with choices that is not enough: WooCommerce does not put a draft choice on sale when the main product is published, and the page then says "This product is currently out of stock and unavailable". Open the product's **Variations**, tick **Enabled** on each choice and press **Save changes**. Later sendings leave all of this as the person set it (tried on a real WooCommerce 11.4, 26 Dec 2026, `sites/woo_journeys` in CETECH-ERPNext).

Never sent with a product: a price, a stock figure. The plan holds no price or stock; prices (`docs/PRICES.md`) and stock figures (`docs/STOCK.md`) go as changes of their own. Never sent at all: a deletion. The store app has no way to delete.

The store's number is kept in the PIM against the record that already holds one, so both sides agree: a new simple product and a main product against the PIM product (as Store Products matches them), a new choice against its SKU (as Take in as new records it).

## Whose SKU a product has at the shop

The same goods may be sold by several of the owner's companies, in one shop or in several, and the SKU says whose sale it is. The PIM gives each company that sells an item a code of its own for it, and one for each pack of it (its decision D73). A WooCommerce shop belongs to one company, the one whose books its orders are in.

- **Off** (as it starts): a product goes with the item's own PIM code, the same whoever sells it.
- **Send Each Company's SKU ticked** on the connection: each product, choice and pack goes with the SKU of that company (`woocommerce/shop_skus.py`).
  - **Nothing is sent because of the box.** A product that is at the shop gets its new SKU with its next sending; one that nobody sends keeps the SKU it has.
  - **A company without a SKU** for an item: the PIM's code goes, as before. Whoever presses **Send to the store** reads for how many, and **What Is On** on the connection counts them all.
  - **No product is made twice.** Before a new product is made, the shop is asked for one with the company's SKU and for one with the PIM's code.
  - **Orders.** A line is found by the product's number at the shop first. After that any SKU we ever gave the goods finds them: the PIM's code, a pack's code, and the SKU of a company, for a unit or for a pack with its number of pieces. None of them is ever given to anything else. A line with another company's SKU waits for a person.
  - **Bring in products** matches a shop's product by its company's SKU too. Where the SKU is another company's, a person decides.

What does not follow the box: Google's file made here goes on naming each product by the PIM's code, so that Google does not take it for a new one.

## By themselves: sent after approval, and put on sale once complete

Two boxes and a choice for a WooCommerce shop, under **New and Approved Products** on the Store Connection (the owner's request of 31 Dec 2026). All off, or as before, until a System Manager changes them; no ready-made set-up ticks them.

**Send Approved Products by Themselves.** Nobody presses Send to the store any more.

- **What happens.** Every minute the store app looks for approvals it has not followed yet, makes the product's store plan where there is none, and puts the product on the send list. The three locks above still hold. The same checks as at the press decide whether it can go.
- **From when.** **Follow Approvals From** is the moment of the tick, so the catalogue does not go at once. Set it earlier to include what was approved before.
- **The plan it makes.** One approved listing: Simple. Several, all approved: Variable. A version approved later joins a plan with choices. A plan a person made is used as it is.
- **What waits** has one record in **Approved Products** (menu, under Sending) with the reason, which also stands on the product's page. It is tried again every hour, and at once after a new approval. A person decides where a product has several plans, places or languages, and presses **Send missing categories** for a category the shop lacks: categories are never made by themselves.
- **Words for the shop**, which have a check of their own after the product's, follow by themselves as well, where the shop is sent such words (below).
- **A person's word stands.** After somebody cancels a product's change on the send list, it goes again only after its next approval.
- **Unticking** stops new ones. What is on the send list still goes; cancel it there if it should not.

**New Products Arrive As.** **Draft** (as always): a hidden draft. **Pending Review**: WooCommerce's own status for "ready, somebody look", with the visibility it is to have, so that one press on Publish puts a product without choices on sale. Customers see neither. Such a product carries the mark `_cetech_new_arrival`; with the helper `shop_helpers/cetech-new-arrivals.php` the shop's list of products has **New from ERPNext** beside All and Pending.

**Put New Products on Sale by Themselves.**

- **Which ones.** Only a product or choice that the store app makes at the shop while the box is ticked. Each has a record in **New Arrivals** (menu, under Sending). What the shop had before is never touched.
- **When it is complete at the shop**, asked every five minutes: a price above nought, a stock figure above nought, a picture, a category other than Uncategorized, and a delivery set-up of the shop that a person has checked (`docs/DELIVERY_SETUP.md`), with a pick-up choice where the product is only collected. What is missing is written on the arrival, on the product's page and counted on the first page of a manager. A price that is missing names the price list that this shop takes its prices from: a price typed on another list, as the product's page in the PIM writes the site's usual one, does not reach the shop. A product nobody has given a stock figure is not complete, although WooCommerce calls it "in stock".
- **Choices** go on sale one by one when each has its price and stock, and the main product after the first of them.
- **How it goes.** As a change of its own on the send list (`catalogue.product.publish`). The shop is asked once more at the moment of sending.
- **Once.** What a person published, hid, binned or took off sale again at the shop stays as they left it. **Leave it to a person** on the arrival keeps the store app away before that. Unticking takes back what has not gone and leaves it to a person.

`woocommerce/auto_send.py`, `woocommerce/arrivals.py`, `woocommerce/sender.py` (`_publish`); tests: `tests/test_auto_send.py`, `tests/test_arrivals.py`; the journey `an_approved_product_goes_on_sale_by_itself` in CETECH-ERPNext.

## A product the PIM keeps back

A product marked **Not Sold Online** (**Stop selling this** on its page), **Not Sold On**, **Discontinued** or **Archived** in the PIM, or of a business whose goods the sales surface does not take, stays on sale at a WooCommerce shop that already has it, because a product's sending never says its status. Off by default: **Take Stopped Products off Sale**, under **Products the PIM Keeps Back** on the Store Connection, takes it off.

- **What happens.** The shop is asked whether it still shows the product. If so, a change of its own goes on the send list (`catalogue.product.stop`) and makes the product **private**: customers no longer see its page or its choices. Nothing is deleted.
- **When.** Soon after the product is saved in the PIM, and every hour for all of them. Someone who publishes it at the shop while the PIM keeps it back finds it taken off again.
- **Back on sale.** Never by the store app. Untick it in the PIM, then publish it at the shop. If the PIM allows it again before the change went out, nothing is changed.
- **Many at once.** More than 20 in one go is more likely a wrong tick than a wish: none goes, and the note asks a PIM Manager to press **Take stopped products off sale now**.
- **A shop with several sales surfaces** (retail and trade) has one page for the product. It is taken off only when every sales surface of the shop that is switched on keeps it back; the note counts the others.

- **What staff see.** The product's page in the PIM has one line for each shop: Off sale since, Waiting to be sent, Not shown by the shop, or May still be on sale when this shop does not take stops and a person does it there by hand (`off_sale.py`).

`woocommerce/stops.py`; tests: `tests/test_stops.py`, `tests/test_off_sale.py`.

## Words for places, and for this shop alone

The PIM can hold approved words of a product for a country, a region or a city, and for one sales surface alone (PIM D37). WooCommerce has one text for a product, so they go beside it. Off by default: **Send Words for Places and for This Shop**, under **Words for Places** on the Store Connection, set by a System Manager.

- **What goes.** With the tick on, each product sent (never a choice of it) carries its approved words in one field of its own data, `_cetech_local_words`: a list in the shape of `docs/MEDUSA.md`, "Words for the customer's place". A row whose words were approved with search phrases (PIM D74) also carries them as `search_words`, a list beside `text`: they are for the shop's search and its tags, no longer for staff only. A row without phrases is as it always was. None approved: an empty list, so that words withdrawn in the PIM leave the shop.
- **Only this shop's country.** With **Send Only the Words for This Shop's Country** ticked as well (off; under Each Shop's Words, Each Company's SKU and Wholesale), the words for places of other countries than the one of the connection's Market stay behind. It needs a market with a country.
- **When.** With the product: press **Send to the store** again after words were approved or withdrawn. Where **Send Approved Products by Themselves** is ticked, words approved for the shop go by themselves within a few minutes, for a product that went that way; words that were withdrawn still need the press. The tick is read again at the moment of sending.
- **What customers see.** Nothing changes until the shop has the helper file `shop_helpers/cetech-local-words.php` (its README says how to put it there and what it does). The helper shows the words and does nothing with the search phrases: whoever looks after the shop reads them from the same field for its search plugin or its tags.
- **Turning it off** stops sending. Words the shop already has stay there; take the helper file away to stop showing them.

`woocommerce/local_words.py`, `shop_words.py`; tests: `tests/test_local_words.py`.

## Product details for the shop's own fields

Off by default: **Send Product Details**, under **Product Details** on the Store Connection. With the tick on, each product sent (never a choice of it) also carries its specifications by code, its key features and its model as `cetech_details`, for a shop that has the plugin CETECH Product Details. The visible attributes go as before. What the plugin does with them, and how it comes to a shop: `docs/PRODUCT_DETAILS.md`.

`woocommerce/product_details.py`; tests: `tests/test_product_details.py`.

## Search title and description

Not released (branch `cb/seo-fields`, 6 December 2026; step 1 of section 2 of Frank's answers of 5 December). Off until a System Manager chooses otherwise.

A listing's **Search Title** and **Search Description** are the title and the line or two a search engine shows for the product. The PIM keeps them with the product's text in each language, and seals them into the listing's prepared copy with the rest. On a WooCommerce shop they are kept by an SEO plugin, in fields of its own, and not by WooCommerce. The Store Connection's **Send the Search Title and Description To** says which plugin's fields get them:

| Choice | What goes with a product |
| --- | --- |
| None (the default) | Neither, as before |
| Yoast SEO | The search title in `_yoast_wpseo_title`, the search description in `_yoast_wpseo_metadesc` |
| Rank Math | The search title in `rank_math_title`, the search description in `rank_math_description` |

- **From the sealed copy only.** The text is the one the listing was prepared with (`content.seo_title` and `content.meta_description` in the PIM's publication contract, 1.0 to 1.4), carried by the store plan. A later change in the PIM goes once the listing is approved and prepared again, as for the product's other words.
- **Only a product.** A simple product, or the main product of one with choices. A choice has no page of its own at the shop, and gets neither.
- **Never a blank.** Only a text the listing has is sent. An empty one, or one of spaces only, is left out, so it never writes a blank over what the shop holds; the shop keeps its own. The store app never clears either field: to take one away at the shop, a person clears it in the shop's admin. Line breaks and runs of spaces become one space, as both are one-line fields.
- **Changed, never made twice.** For a product the shop has, WooCommerce changes the field the product already holds, and adds it when there is none. The product's other fields are left as they are.
- **Read back.** The attempt says which plugin's fields got the text ("Its search title and description went into Yoast SEO's fields."), or how the shop shows it when it differs: Yoast SEO takes out tags, for example. When the choice names a plugin and the listing has neither text, it says so.
- **Read at the moment of sending.** A change that waits on the send list goes with the choice the connection has when it goes. Choosing None stops them at once.
- **A product already at the shop.** A new choice makes **Send to the store** list the product again (its change says which plugin, as `search_fields`, which is never sent to the shop). Press it on each product that is to get them. With None chosen, Send to the store lists exactly what it did before.

How it was settled (6 December 2026, read in the staging shop's code, nothing written): WooCommerce 11.3.1's REST API writes each row of a product's `meta_data` with its own `update_meta_data`, refusing only WooCommerce's own internal fields, and its answer shows the rows; neither plugin's fields are among WooCommerce's own. Yoast SEO 29.0 keeps its fields with a cleaning function and builds its page data again when one of them changes; it offers no route of its own to write them. Rank Math 1.0.283 reads its own two fields; its route to write them needs a signed-in WordPress user, which a WooCommerce key is not. Evidence: `Claude outputs/lanes_2026-12-06/evidence_seo/`. Not tried against a shop yet.

Not yet: the search keyword (the PIM has no field for it yet; contract 1.5), text per place and language, and WPML (section 2 of Frank's answers of 5 December).

## Pictures

From 0.7.0, on Frank's choice of the short-lived link (19 Nov 2026). WooCommerce's key cannot upload a file, but WooCommerce fetches a picture from a web address it is given. So:

| The picture | What the store is sent |
| --- | --- |
| The store has it (the PIM holds its number, kind media) | Its number |
| Its copy is in the public picture store (`docs/PICTURE_STORE.md`), and the shop has the helper `cetech-shared-pictures.php` | The number of an entry that shows the shared picture. The shop fetches and keeps nothing |
| The same, at a shop without the helper, for a picture the store does not have | The address of that JPEG. The store fetches it and keeps its own copy |
| The store does not have it, and it is only a file on this site | A link to it, made at the moment of sending, good for **30 minutes** |
| The store does not have it, and the PIM holds it as a web address (External URL) | That address. The number the store gives it is kept, as for a link, so the store fetches it once and not again at each sending (put right on 28 Nov 2026: before, each sending made the store fetch it again and keep one more copy) |

The link (`woocommerce/picture_links.py`), `https://<this site>/bridge-picture/<picture>/<until>/<seal>/<file name>`:

- opens that one picture, an enabled PIM Media Asset of the kind Image with a file, and nothing else;
- carries a seal made with this site's own secret, so it cannot be made up or changed;
- ends in the file's name, which WooCommerce needs;
- answers "not found" when it is wrong, too old, or for anything else; turns away more than 120 requests a minute from one address; tells browsers and search engines not to keep it.

The store answers with a number for each picture it fetched; the number is kept in the PIM, so next time the picture goes by its number and is not fetched again. If the store could not fetch a picture, or would not take it, nothing is created and the change stops for a person.

The store has to be able to reach this site: on 19 Nov 2026 the staging server reached `pim.cetechbpa.com` in 0.3 seconds, and takes uploads of up to 100 MB. The link starts with this site's own address (Frappe's `host_name`), which has to be the https address the store can reach.

## When something goes wrong

| What happened | What the change shows |
| --- | --- |
| The store could not be reached; nothing went | Will Retry, tried again after 1, 5, 15, 60, then 240 minutes |
| The store said it was busy (429, 503) | Will Retry |
| The change went out and no answer came back, or the store broke while handling it (500, 502, 504) | Not Confirmed: a person looks at the store, then says It arrived (with the store's number) or It did not arrive. Never sent again on a guess |
| The store did not accept the key (401, 403) | Needs Attention: check that the key is made for Read and Write |
| The store already has the product, by SKU or web path | Needs Attention: match it in Store Products, then Try again now |
| The store no longer has the number the PIM holds | Needs Attention |
| The store could not fetch a picture, or would not take it | Needs Attention, picture_not_fetched: check that the store can reach this site, then Try again now |

Each attempt is kept, with what the store said and the reading back.

## The PIM's Sync Log

From PIM 0.20.2 (released 4 Dec 2026), which has the Sent to Store line. When the store has confirmed a product or a choice that the send list created or changed there, the PIM's **Sync Log** gets one line of the kind **Sent to Store**, status Succeeded:

| On the line | What it holds |
| --- | --- |
| External Instance | The store |
| External Entity Type, External ID | What the store holds (product, or variation for a choice) and its number there |
| Listing, Sales Surface | The listing the change was about: a simple product's, or a choice's. The main product of a product with choices is about several listings and names none |
| Correlation ID | The same as the change's on the send list, so the line leads back to it |

The line is written once, by the send list, after the change has become Sent and that has been saved: the line comes after, in a step of its own, so nothing that goes wrong with it can undo the Sent record (not even a database deadlock, which throws away everything not yet saved). Nothing is written for a change that failed, was refused, waits or is not confirmed, nor when a person settles a change with It arrived. Categories, stock figures, prices and orders get no such line. If the line cannot be written, the change stays Sent, the store's number is still kept, and the cause goes to the Error Log. On a PIM without this kind of line (0.20.1 and before) nothing is written and sending works as before. A new product's number also gets the PIM's usual Identity Recorded line, as before.

## Not yet

- Stock and prices go the same way as a product: `docs/STOCK.md`, `docs/PRICES.md`. Orders come in: `docs/ORDERS.md`.

## For whoever builds on it

- `woocommerce/publishing.py`, `send_to_store(profile_name)`: the plan to the send list.
- `woocommerce/sender.py`, `Sender`: one change to the store; `store_held_reason(instance)` gives the connection's locks to the send list.
- `woocommerce/client.py`, `StoreWriter`: `create` (POST) and `change` (PUT), only for a connection that allows sending. `tests/test_bridge_app.py` fails if the client gains another way to write.
- A change that needs another record at the store first names it in its payload as `waits_for`; the send list holds it until the PIM has that record's number.
- A product or a choice change names its one PIM listing in its payload as `listing` (never sent to the store); `sending/sync_log_line.py` puts it on the Sync Log line.
- `woocommerce/search_fields.py`: the search title and description, `for_store(document, plugin)` before sending and `read_back(document, back)` after. A product's change names the chosen plugin in its payload as `search_fields` (never sent to the store) only when one is chosen. Tests: `tests/test_search_fields.py`.
- Tests: `tests/test_sender.py` and `tests/test_sync_log_line.py`, against a stand-in store.

## Packed sizes and weights (off until ticked)

With **Send Packed Sizes and Weights** ticked on the Store Connection, a product or choice goes with its `weight` and `dimensions`, from the packed size and gross weight entered for what is sold (PIM Offer Logistics, in the listing's prepared copy). The change on the send list holds grams and millimetres (`pim_package`, never sent as such); at the moment of sending the shop is asked for its own units (`settings/products/woocommerce_weight_unit` and `woocommerce_dimension_unit`, which a read key may read) and the figures are put in those. A measure that is missing, or in a unit the store app does not know, is left out, so the shop keeps its own. When the shop does not say its units, the product goes without them and the attempt says so. Code: `package_sizes.py`.

The shop may work out delivery charges from these figures (a shipping plugin, the Delivery Engine). Tick the box on a live shop only after a few products were checked on its staging copy.
