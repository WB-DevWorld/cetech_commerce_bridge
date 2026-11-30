# From the holding list towards the PIM

After a store's products are brought in (`docs/IMPORTING_PRODUCTS.md`), three steps take them towards the PIM in bulk, with a person approving each batch. Nothing here creates a PIM product, an ERPNext Item, or anything at the store.

Code: `cetech_commerce_bridge/woocommerce/intake.py`. On the store's Store Connection, the **Bringing in** button group holds every step.

## 1. The map

**Update the map** lists every category, attribute and brand the store's products use, as **The Map** (`Bridge Map Line`), with how many products use each and examples. A line whose name is the same as, or very close to, a PIM family, category, attribute or brand is **Suggested**. Everything else is **To Map**.

- Tick suggested lines and choose **Confirm suggestions** (Actions menu) to accept them together.
- Open a line to choose its PIM record by hand; it becomes **Mapped**. Or set it to **Leave Out**.
- A store category mapped to a **PIM category** keeps the store's category number in the PIM (from 0.6.0). That is what sending a product in that category needs. The PIM keeps one number for one category: when several store categories are mapped to the same PIM category, the first one's number is kept, and products are sent to that one. A line mapped before 0.6.0 keeps its number when it is saved again.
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

The PIM's example products (from Load example products) are never suggested. Variations go with their main product. A PIM product is one store product, so when several store products are close to one PIM product, none of them is "Same Product".

A suggestion is only the store app's guess, so it never stands in the way of deleting a PIM product: when one is deleted, every suggestion pointing at it is cleared, and Suggest matches will look again. A match a person confirmed does stop the deletion.

Tried on the laptop against the staging shop's 4,633 products and the 18 pilot products made as PIM products: every one of the 18 store products pointed at its own PIM product, 13 of them as Same Product. Corded rotary hammers, which earlier counted as the same as the cordless one, are now only Possibly the Same.

## 3. Intake batches

In **Store Products**, filter (Suggestion, Store, Kind, a brand or category in the search), tick lines, and choose from the Actions menu:

- **Confirm suggested matches.** Each store product is matched to its suggested PIM product. The store's number for it is kept in the PIM, through the PIM's own route (`record_external_identity`), so the link is a fact from then on.
- **Leave for later.** Nothing in the PIM changes.

On one store product's page, under **Intake**, a person can also **Match to another PIM product** they choose.

Every step is a **Batch** (`Bridge Intake Batch`): who approved it, when, and which store product went to which PIM product. Once a step has run, the answer says it in words ("1 store product matched.", "3 store products left for later.") with a link, "Open its intake batch, to see it or undo it."; the batch's code is not shown.
- **At most 200 at a time.**
- **Undo this batch** puts every store product back as it was and removes the store numbers the batch kept. A batch cannot be undone under a later batch for the same products.

A batch is refused, before anything is written, when:
- a line is a variation (choose its main product);
- a line was already decided;
- a line has no suggestion;
- one PIM product would get two store products, in the batch or because one is already kept.

## 4. Taking products in as new

For a store product with nothing like it in the PIM. Frank moved the PIM's decision D14 on 19 Nov 2026: the PIM makes the ERPNext Item for a new item, behind a switch in PIM Settings (ERPNext Items, off by default). Needs cetech_pim with that change (its 0.16).

Tick store products and choose **Take in as new** (Actions menu, or Intake on a product's page). For each one:

- a new **draft** PIM product, named as the store names it without the selling line, in the PIM family and category of its mapped category, with its mapped brand;
- one PIM item (SKU) for a simple product, one for each variation of a variable product, each with the values its family's variant dimensions need, read from the store's attributes through the mapped attributes. A measurement is read as a number and a unit the PIM allows for it ("50mm" as 50 Millimeter); a choice must be one of the PIM's choices ("Cream");
- each item's ERPNext Item, made by the PIM's own function `cetech_pim.services.items.create_sku_with_item` (code = the item's CT- code, D21; never a price, cost or stock record). This app writes no ERPNext record itself;
- the store's numbers kept in the PIM: the product's for the PIM product, each variation's for its item.

**Only confirmed map lines are used**, never a suggestion alone. Every product of a batch is checked first. If one cannot be taken in (its category not mapped to a family, a value that cannot be read, a choice the PIM does not have, the switch off), **nothing is**, and each reason is listed in words.

**Undo this batch** puts the store products back, then removes what the batch made, newest first: the store numbers, each item, its ERPNext Item, the product. It removes nothing by force. Once something it made is in use or approved, the undo is refused and nothing is removed. The batch keeps a written list of what it made (Made by This Batch).
