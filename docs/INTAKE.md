# From the holding list towards the PIM

After a store's products are brought in (`docs/IMPORTING_PRODUCTS.md`), these steps take them towards the PIM in bulk, with a person approving each batch or run. Parts 1 to 3 create nothing in the PIM; parts 4 and 5 make PIM products, and the PIM makes ERPNext Items where none has the code. Nothing here writes anything at the store.

Code: `cetech_commerce_bridge/woocommerce/intake.py`. On the store's Store Connection, the **Bringing in** button group holds every step.

## 1. The map

**Update the map** lists every category, attribute and brand the store's products use, as **The Map** (`Bridge Map Line`), with how many products use each and examples. A line whose name is the same as, or very close to, a PIM family, category, attribute or brand is **Suggested**. Everything else is **To Map**.

- Tick suggested lines and choose **Confirm suggestions** (Actions menu) to accept them together.
- Open a line to choose its PIM record by hand; it becomes **Mapped**. Or set it to **Leave Out**.
- A store category mapped to a **PIM category** keeps the store's category number in the PIM (from 0.6.0). That is what sending a product in that category needs. The PIM keeps one number for one category: when several store categories are mapped to the same PIM category, the first one's number is kept, and products are sent to that one. A line mapped before 0.6.0 keeps its number when it is saved again.
- Several store attributes may go to one PIM attribute: `size`, `size-1` up to `size-9` all become Size.
- The store app never changes a line a person decided. Running Update the map again only refreshes counts and examples.
- **A suggestion stays a suggestion until a person confirms it.** Take in as imported (part 5) uses only Mapped lines: a product none of whose categories is mapped to a PIM family is held back and listed in Intake Exceptions with what the line suggests, and the next run takes it in once the line is confirmed. A category line's page says so, and **Products held back for this line** opens them. A suggested brand or attribute that is not confirmed is not used either: the product comes in without that brand or value, and that is listed.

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

**Undo this batch** puts the store products back, then removes what the batch made, newest first: the store numbers, each item, its ERPNext Item, the product. It removes nothing by force. An ERPNext Item is removed through the PIM's own step, which removes only an Item the PIM made and keeps one that has a price, a stock record or variants, or that ERPNext still links to; the undo goes through, and the batch's page says which Item was kept and why. Once a product or item it made is in use or approved, the undo is refused and nothing is removed. The batch says in words what it made for each product (Made by This Batch: the product's name, its text's language, each item by its PIM code with its ERPNext Item, the store's numbers), and keeps that after an undo. For a batch undone before 0.13.0, whose rows had no such words yet, the upgrade writes each record as removed since: its number may have been given to a later record of the same kind, so it is not looked up.

## 5. Taking the whole catalogue in as imported

For moving the existing catalogue into the PIM as it is at the store, to be refined there (lane 3, 28 Nov 2026). Code: `woocommerce/take_in_imported.py`. Needs cetech_pim with the imported mark (`cetech_pim.services.imported`).

On the store's Store Connection, a PIM Manager chooses **Bringing in > Take in as imported**, says whether the pictures come too, and presses Start. The **Take-In Run** page opens and shows the numbers as they grow. Start is refused while The PIM Makes ERPNext Items is not ticked in PIM Settings (under ERPNext Items): a product whose codes match no ERPNext Item would come in without its items, and no later run adds them.

For each main product of the holding list that is still at the store:

| It is | What happens | Counted as |
| --- | --- | --- |
| Already taken in by an earlier run, and unchanged at the store | Nothing | Already Taken In, Unchanged |
| Already taken in, and changed at the store since in what the take-in reads (name, text, address name, SKU, categories, brands, pictures, choices, the store's own product fields; not a view counter, a price or a theme's setting), or a choice new or gone | Nothing in the PIM; listed once as **Changed at the Store**, saying whether anybody has refined it yet | Changed at the Store Since, Listed |
| Matched to a PIM product by a person, or taken in as new (parts 3 and 4) | Nothing | Already in the PIM Another Way |
| Left for later by a person | Nothing | Left for Later by a Person |
| Possibly in the PIM already: its SKU, or a choice's, is on a PIM item or listing (Matched or More Than One Possible in the holding list), or Suggest matches found it the same or possibly the same as a PIM product | Not taken in; listed as **Possibly Already in the PIM**, naming the PIM product, until a person decides | Held Back, Listed |
| Grouped or external at the store, or none of its categories mapped to a PIM family by a person, or it failed | Not taken in; listed with the reason | Held Back, Listed |
| Anything else | Taken in | Taken In by This Run |

The numbers add up to Products in the Holding List: **shop products = PIM products (taken in, or already there) + products held back**, and each held-back product has an open line in Intake Exceptions.

What a product taken in becomes:
- a **draft** PIM product, marked by the PIM **Imported, not yet refined**, with the store and the time; the mark becomes Refined after import when the product is first sent for review;
- its name as the store has it, without the selling line after a dash; the store's whole name as the title of its text in the PIM's main language, with the short description (as plain words), the long description (as the store wrote it) and the store's address name for it;
- the family and category of its first category mapped to a family, the PIM categories of its other mapped categories, its mapped brand;
- its pictures, at most 12, read from the store's own picture addresses: the main picture first, then the others, then the variations' own. A store's own picture is on its own host, or on WordPress's picture service under its own host (`https://i0.wp.com/staging.cetechbpa.com/wp-content/uploads/...`); the second is read from the store itself (`https://staging.cetechbpa.com/wp-content/uploads/...`, without the service's resizing), so nothing is asked of wp.com. An address with a `.` or `..` part in its path, plainly or encoded, is refused. Pictures are read over https with the certificate checked, without the key, and with no redirect followed;
- one item for a simple product, one for each variation of a variable product, with the values of the family's variant dimensions read through the mapped attributes, as in part 4. Each item is **linked to the ERPNext Item whose code is exactly the store's SKU for it, or else its number at the store**; nothing is written to that Item. Only where no Item has either does the PIM make one (PIM Settings, ERPNext Items);
- the store's numbers kept in the PIM: the product's for the PIM product, each variation's for its item.

**Nothing is dropped unseen.** What cannot be read is kept as the store wrote it and listed in **Intake Exceptions**, one line each, with the reason and what to do:

| What | Meaning |
| --- | --- |
| Category Not Mapped | Held back: none of its categories gives it a PIM family (not in The Map, only suggested, left out, or mapped to a PIM category alone: Mapped, No Family in The Map). Says what The Map suggests; Map Line says which line decides it, and that line's Products held back for this line opens it. A PIM Manager chooses the PIM family on the line, or confirms its suggestion, and the next run takes the product in |
| No Category at the Store | Held back: the store puts it in no category. Put it in one at the store, and once the store is read again the next run takes it in; or a PIM Editor adds it by hand |
| Not a Single Product | Held back: a grouped or external product at the store |
| Could Not Be Taken In | Held back: something refused it; nothing of it was kept in the PIM |
| Possibly Already in the PIM | Held back: the PIM may have it already (its SKU, or a choice's, is on a PIM item or listing; or Suggest matches found it the same or possibly the same). PIM Product names it; Reason says why. If it is the same product, a PIM Manager opens it in Store Products and chooses Intake > Confirm the suggested PIM product (or Match to another PIM product); if it is not, Intake > Take in as new. The next run closes the line once a person has decided |
| Brand Not Mapped | Taken in without a brand: the store's brand is not mapped to an ERPNext Brand |
| Category Kept as Written | Taken in; other categories of it are not mapped |
| Choice Not Read | Taken in; a value could not be read (no unit the attribute allows, a choice the PIM does not have, no mapped attribute, values two items share). The value is left empty, and where no value could be kept the item is named with the store's choices |
| Item Not Taken In | The item was not added: its ERPNext Item is already another product's, or its code differs from an Item's only in capitals, or the PIM could not make the Item |
| Check the Linked Item | The item was linked, but the ERPNext Item's name has little in common with the store's, or the Item is disabled |
| Picture Not Taken In | A picture will not come: it is not one of the store's own pictures, not a picture file or one the site cannot open as a picture, larger than 15 MB, not at that address, or one of more than 12. The product comes in without it |
| Pictures Not Fetched Yet | The store could not hand these pictures out now (no answer, its certificate not accepted, busy), or the run was started without pictures. The addresses are kept here; the next run with pictures fetches them, once, and closes the line |
| Text Kept as Written | The name was longer than a title takes; the store's web path could not be the web path (Slug) of the text (another product's text has it, named; or it has no letter or digit the PIM takes), or was longer than 140 letters and was cut at a hyphen; or the store keeps facts in fields of its own (Advanced Custom Fields: value proposition, benefits, ideal for, what's included, warranty, datasheet, manual, certificate and others), which the PIM has no place for yet |
| Name Changed | Another product of the family already had the name; this one carries its store number in brackets |
| Changed at the Store | See the table above |

A PIM Manager ticks the lines that have been put right and chooses **Actions > Dealt with**, with a note of what was done. A later run closes a held-back line itself when it takes the product in, a Possibly Already in the PIM line once a person has matched the product or taken it in as new, and a Changed at the Store line when the store changes the product again (it lists it afresh). A Changed at the Store line marked Dealt with is not listed again for the same change; a later change at the store is listed.

**Batches and undo.** The run works 50 products at a time, in the background. Each batch that took products in is an **Intake Batch** (What Was Done: Take In As Imported). **Undo this batch** removes what the batch made, newest first, and what was listed about those products, and puts the store products back as waiting: the items (an ERPNext Item the PIM made goes with its item, but not while it has a price, a stock record or variants; an Item that was already there is never touched), the pictures, the text and the store's text kept as evidence for write-ups (Shop text), the store's numbers, the product. **Everything is checked before anything is removed.** It is refused at once, with nothing removed, once one of the batch's products has been sent for review, or once someone has added to one of them since: a picture or document, evidence for write-ups, an item, text, a write-up asked for, a store product matched to it, or anything else that uses it, and evidence a write-up proposal names. The refusal names each product (up to ten) and what was added, and says to change those products by hand, or to take off what was added and undo again. An ERPNext Item the PIM made that now has a price, a stock record or variants is kept and the undo goes through, as for Take in as new; the batch says which Item was kept and why. Picture files leave the disk only once the undo is saved. Otherwise it runs in the background, because ERPNext checks every Item before it is removed: on the laptop a batch of 50 products took 8 minutes. The batch's page says it is being undone, and, if the undo did not go through, why; nothing is removed then. Once undone, it says who undid it, when, and what was removed and kept ("50 products removed, with their text, pictures and items; 65 ERPNext Items the PIM had made removed; 34 ERPNext Items that were there before kept."). A batch of Take in as imported shows Taken In By and Taken In On: the PIM Manager who started the run, not an approval. Changes made by hand to a product that is still a draft are lost with it; the question before the undo says so ("Remove the 50 draft products this batch took in, and put their store products back as waiting? Changes made by hand to these draft products since are lost.").

**One product at a time.** A product's pictures are read from the store first, while nothing is written; then the product is written and saved on its own, with the run's numbers and the last product looked at. So the PIM's code counters are never held while a picture downloads, and a run that stops or fails keeps every product saved before.

**Stopping and going on.** **Stop after this batch** on the run's page ends the run after the batch it is on (it waits a moment for the product being written); **Go on** takes it further from the product after the last one it looked at. A run that failed (Error says why) is taken further the same way. A new run does the same: nothing is taken in twice.

## 6. Codes that say something (D21) and packs sold as a choice (D22)

**Codes That Say Something**, a report for a PIM Manager (in the store app's menu under Bringing in, after Intake Exceptions, and on the overview's Bringing in card), lists, with the reason in words under Why Listed:
- **D21**: every ERPNext Item whose code is not a plain number or a PIM code, with what it seems to say (a colour, a size or quantity, a pack, other letters such as a maker's model) and the PIM item that links it. Tick **Only Items of products taken in** to see only those of products taken in from a store;
- **D22**: every store product sold with a pack or quantity choice (Quantity: Piece / Half box / Box of 200), with the choice as the store has it.

It reads only, and says so under its title. Nothing is given a new code: what to do with each is Frank's decision.
