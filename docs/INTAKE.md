# From the holding list towards the PIM

After a store's products are brought in (`docs/IMPORTING_PRODUCTS.md`), three steps take them towards the PIM in bulk, with a person approving each batch. Nothing here creates a PIM product, an ERPNext Item, or anything at the store.

Code: `cetech_commerce_bridge/woocommerce/intake.py`. On the store's Store Connection, the **Bringing in** button group holds every step.

## 1. The map

**Update the map** lists every category, attribute and brand the store's products use, as **The Map** (`Bridge Map Line`), with how many products use each and examples. A line whose name is the same as, or very close to, a PIM family, category, attribute or brand is **Suggested**. Everything else is **To Map**.

- Tick suggested lines and choose **Confirm suggestions** (Actions menu) to accept them together.
- Open a line to choose its PIM record by hand; it becomes **Mapped**. Or set it to **Leave Out**.
- Several store attributes may go to one PIM attribute: `size`, `size-1` up to `size-9` all become Size.
- The store app never changes a line a person decided. Running Update the map again only refreshes counts and examples.

**Read the suggestions before confirming them.** Names do not always mean the same thing. On the staging shop every attribute called "Size" was suggested to the pilot's Size attribute, which is a clothing size; for drill bits, nails or hoses it is a different measure.

## 2. Suggestions

**Suggest matches** gives each main product waiting in the holding list the PIM product it most likely is:

| Suggestion | Meaning |
| --- | --- |
| Same Product | One PIM product fits clearly: every word of its name is in the store's name, nothing else comes close, and no other store product is suggested for it |
| Possibly the Same | One fits, but not clearly. Why says what is missing or what else is close. Look before confirming |
| New to the PIM | Nothing in the PIM is close |

How close is worked out from:
- **the name, most:** the store's name without the selling line after a dash and without brackets, with numbers read apart ("66Nm" is 66 Nm);
- **the brand:** from the map, or the brand's name in the store's title;
- **the family:** from the map.

Variations go with their main product. A PIM product is one store product, so when several store products are close to one PIM product, none of them is "Same Product".

Tried on the laptop against the staging shop's 4,633 products and the 18 pilot products made as PIM products: every one of the 18 store products pointed at its own PIM product, 13 of them as Same Product. Corded rotary hammers, which earlier counted as the same as the cordless one, are now only Possibly the Same.

## 3. Intake batches

In **Store Products**, filter (Suggestion, Store, Kind, a brand or category in the search), tick lines, and choose from the Actions menu:

- **Confirm suggested matches.** Each store product is matched to its suggested PIM product. The store's number for it is kept in the PIM, through the PIM's own route (`record_external_identity`), so the link is a fact from then on.
- **Leave for later.** Nothing in the PIM changes.

On one store product's page, under **Intake**, a person can also **Match to another PIM product** they choose.

Every step is a **Batch** (`Bridge Intake Batch`): who approved it, when, and which store product went to which PIM product.
- **At most 200 at a time.**
- **Undo this batch** puts every store product back as it was and removes the store numbers the batch kept. A batch cannot be undone under a later batch for the same products.

A batch is refused, before anything is written, when:
- a line is a variation (choose its main product);
- a line was already decided;
- a line has no suggestion;
- one PIM product would get two store products, in the batch or because one is already kept.

## Not built: taking a product in as new

A store product with nothing like it in the PIM would become a new PIM product. Its main record (a Product Model, with its family, brand, category and attribute values from the map) can be made without ERPNext. Its CETECH SKU cannot: in the PIM a SKU is tied to an ERPNext Item, and the PIM does not create Items (its decisions D1 and D14). This waits for the owner's decision.
