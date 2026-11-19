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
2. The product's store plan (its **WooCommerce Publication Profile**) can go as it is: every category and picture has its number at the store. Capture plan for review says what is missing.
   - A category the store has: map it on The Map (from 0.6.0 that keeps its number).
   - A category the store does not have: **Send missing categories** on the profile (from 0.7.0). It puts each missing category of the product's path on the send list, the one above first; a category waits until the one above it is at the store. At the store, a category of the same name under the same parent is never made twice: the change stops for a person, who maps it on The Map. A category the store has is never changed.
3. On the profile, a PIM Manager presses **Send to the store**, under Publication, and says yes.

That puts the product on the send list:

| Kind of product | What goes on the list |
| --- | --- |
| Simple | One change: the product |
| With choices (Variable) | One change for the main product, and one for each choice. A choice waits (Its Main Record Is Not at the Store Yet) until the main product is at the store |

Pressing again with nothing changed adds nothing. After a change in the PIM, prepare the listing again and press again: the newer change takes the place of one that has not gone yet.

## What the store is sent

| The store | What happens |
| --- | --- |
| Does not have the product yet (the PIM holds no store number for it) | First the store is asked for a product with the same SKU, or, with no SKU, the same web address. If it has one, nothing is created: the change stops for a person, who matches that product in **Store Products** and sends again. Otherwise the product is **created as a hidden draft**. It is then read back, and the attempt says whether the store shows what was sent |
| Has the product (the PIM holds its number, from an earlier sending or from a match in Store Products) | Its words, pictures, categories and attributes are **changed**. Its status and its visibility are never sent: a product that is live stays live, a draft stays a draft. An empty list of pictures or categories is left out, so it never clears what the store has |

Never sent: a price, a stock figure, a deletion. The plan holds no price or stock, and the store app has no way to delete.

The store's number is kept in the PIM against the record that already holds one, so both sides agree: a new simple product and a main product against the PIM product (as Store Products matches them), a new choice against its SKU (as Take in as new records it).

## When something goes wrong

| What happened | What the change shows |
| --- | --- |
| The store could not be reached; nothing went | Will Retry, tried again after 1, 5, 15, 60, then 240 minutes |
| The store said it was busy (429, 503) | Will Retry |
| The change went out and no answer came back, or the store broke while handling it (500, 502, 504) | Not Confirmed: a person looks at the store, then says It arrived (with the store's number) or It did not arrive. Never sent again on a guess |
| The store did not accept the key (401, 403) | Needs Attention: check that the key is made for Read and Write |
| The store already has the product, by SKU or web address | Needs Attention: match it in Store Products, then Try again now |
| The store no longer has the number the PIM holds | Needs Attention |

Each attempt is kept, with what the store said and the reading back.

## Not yet

- Uploading a picture the store does not have. A picture needs its number at the store first (an External Entity Mapping of kind media), or a public web address. WooCommerce's key cannot upload files; that needs a WordPress application password, a later step.
- Telling the PIM's Sync Log what became of a sending (its Create and Update lines are not open to this app yet).
- Prices, stock, orders: later steps of the order agreed on 14 November.

## For whoever builds on it

- `woocommerce/publishing.py`, `send_to_store(profile_name)`: the plan to the send list.
- `woocommerce/sender.py`, `Sender`: one change to the store; `store_held_reason(instance)` gives the connection's locks to the send list.
- `woocommerce/client.py`, `StoreWriter`: `create` (POST) and `change` (PUT), only for a connection that allows sending. `tests/test_bridge_app.py` fails if the client gains another way to write.
- A change that needs another record at the store first names it in its payload as `waits_for`; the send list holds it until the PIM has that record's number.
- Tests: `tests/test_sender.py`, against a stand-in store.
