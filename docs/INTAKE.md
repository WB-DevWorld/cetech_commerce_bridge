# From the holding list towards the PIM

After a store's products are brought in (`docs/IMPORTING_PRODUCTS.md`), these steps take them towards the PIM in bulk, with a person approving each batch or run. Parts 1 to 3 create nothing in the PIM; parts 4 and 5 make PIM products, and the PIM makes ERPNext Items where none has the code. Nothing here writes anything at the store.

Code: `cetech_commerce_bridge/woocommerce/intake.py`. On the store's Store Connection, the **Bringing in** button group holds every step.

## 1. The map

**Update the map** lists every category, attribute and brand the store's products use, as **The Map** (`Bridge Map Line`), with how many products use each and examples. A line whose name is the same as, or very close to, a PIM family, category, attribute or brand is **Suggested**. Everything else is **To Map**.

- Tick suggested lines and choose **Confirm suggestions** (Actions menu) to accept them together.
- Open a line to choose its PIM record by hand; it becomes **Mapped**. Or set it to **Leave Out**.
- A store category mapped to a **PIM category** keeps the store's category number in the PIM (from 0.6.0). That is what sending a product in that category needs. The PIM keeps one number for one category, so when several store categories are mapped to the same PIM category, products are sent to one of them:
  - of store categories **of the same name**, the one with the **most products** (from 0.13.2). The staging shop has two "Building Materials", with 72 products and with 4, and two "Sandpaper", with 119 and with 1; up to 0.13.1 the first mapped was kept, and on the laptop that was the small one each time. The upgrade puts that right;
  - of store categories of different names, the first one mapped, as before;
  - whichever a PIM Manager chose with **Send products here** on its line. A person's choice stays: the store app does not change it.

  Nothing is chosen silently. The line whose number is kept has **Products Are Sent Here** ticked; on each line mapped to the PIM category, **Where Products Are Sent** says which store category gets the products and why, and names the others. Where the store category's number is already kept for another PIM category, it names that category and says to map another store category instead. The line shows all of this as soon as it is saved. In the list, a line whose PIM category's products go to another store category reads **Mapped, Not Sent Here**; open it and press **Send products here** if they belong there. Products already at the store keep their categories until they are next sent. A line mapped before 0.6.0 keeps its number when it is saved again.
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

- a new **draft** PIM product, named as the store names it, whole (from 0.13.2: what is in brackets or after a dash is kept), in the PIM family and category of its mapped category, with its mapped brand;
- one PIM item (SKU) for a simple product, one for each variation of a variable product, each with the values its family's variant dimensions need, read from the store's attributes through the mapped attributes. A measurement is read as a number and a unit the PIM allows for it ("50mm" as 50 Millimeter; a unit written in the plural, "2000 Watts", "1.5 Liters", "500 Millimeters", as its unit, where the attribute lists its units; on one that lists none, "4 Boxes" is a count and is not read); a choice must be one of the PIM's choices ("Cream");
- each item's ERPNext Item, made by the PIM's own function `cetech_pim.services.items.create_sku_with_item` (code = the item's CT- code, D21; never a price, cost or stock record). This app writes no ERPNext record itself;
- the store's numbers kept in the PIM: the product's for the PIM product, each variation's for its item.

**Only confirmed map lines are used**, never a suggestion alone. Every product of a batch is checked first. If one cannot be taken in (its category not mapped to a family, a value that cannot be read, a choice the PIM does not have, the switch off), **nothing is**, and each reason is listed in words.

**Undo this batch** puts the store products back (each variation with the match it had before, worked out again as Check the products again would), then removes what the batch made, newest first: the store numbers, each item, its ERPNext Item, the product. It removes nothing by force. An ERPNext Item is removed through the PIM's own step, which removes only an Item the PIM made and keeps one that has a price, a stock record or variants, or that ERPNext still links to; the undo goes through, and the batch's page says which Item was kept and why. Once a product or item it made is in use or approved, the undo is refused and nothing is removed. The batch says in words what it made for each product (Made by This Batch: the product's name, its text's language, each item by its PIM code with its ERPNext Item, the store's numbers), and keeps that after an undo. For a batch undone before 0.13.0, whose rows had no such words yet, the upgrade writes each record as removed since: its number may have been given to a later record of the same kind, so it is not looked up.

## 5. Taking the whole catalogue in as imported

For moving the existing catalogue into the PIM as it is at the store, to be refined there (lane 3, 28 Nov 2026). Code: `woocommerce/take_in_imported.py`. Needs cetech_pim with the imported mark (`cetech_pim.services.imported`).

On the store's Store Connection, a PIM Manager chooses **Bringing in > Take in as imported**, says whether the pictures come too, and presses Start. The **Take-In Run** page opens and shows the numbers as they grow. Start is refused while The PIM Makes ERPNext Items is not ticked in PIM Settings (under ERPNext Items): a product whose codes match no ERPNext Item would come in without its items, and no later run adds them.

It takes in only products the shop has **published** (Frank, 5 Dec 2026). For each main product of the holding list that is still at the store:

| It is | What happens | Counted as |
| --- | --- | --- |
| Already taken in by an earlier run, and unchanged at the store | Nothing | Already Taken In, Unchanged |
| Already taken in, and changed at the store since in what the take-in reads (name, text, address name, SKU, categories, brands, pictures, choices, the store's own product fields; not a view counter, a price or a theme's setting), or a choice new or gone | Nothing in the PIM; listed once as **Changed at the Store**, saying whether anybody has refined it yet | Changed at the Store Since, Listed |
| Matched to a PIM product by a person, or taken in as new (parts 3 and 4) | Nothing | Already in the PIM Another Way |
| Left for later by a person | Nothing | Left for Later by a Person |
| Possibly in the PIM already: its SKU, or a choice's, is on a PIM item or listing (Matched or More Than One Possible in the holding list), or Suggest matches found it the same or possibly the same as a PIM product | Not taken in; listed as **Possibly Already in the PIM**, naming the PIM product, until a person decides | Held Back, Listed |
| Not published at the shop: pending review, a draft, private or scheduled | Not taken in, and no picture fetched; listed as **Not Published at the Store**. Once the shop publishes it and the products are brought in again, a later run takes it in | Held Back, Listed |
| Grouped or external at the store, or none of its categories mapped to a PIM family by a person, or it failed | Not taken in; listed with the reason | Held Back, Listed |
| Anything else | Taken in | Taken In by This Run |

The numbers add up to Products in the Holding List: **shop products = PIM products (taken in, or already there) + products held back**, and each held-back product has an open line in Intake Exceptions.

What a product taken in becomes:
- a **draft** PIM product, marked by the PIM **Imported, not yet refined**, with the store and the time; the mark becomes Refined after import when the product is first sent for review;
- its name as the store has it, whole, with what is in brackets or after a dash: that is often the size, colour or pack ("Wall Plug (M12) - 1pcs"), and staff refine names in the PIM (Frank, 5 Dec 2026). A name longer than the PIM takes (140 letters) is cut between two words, and listed. The same name is the title of its text in the PIM's main language, with the short description (as plain words), the long description (as the store wrote it, without WordPress's block markers, below) and the store's address name for it;
- names and plain text without the store's HTML codes: WooCommerce hands out "XH&amp;ZPI" and "it&#8217;s", and the PIM gets "XH&ZPI" and "it's". WordPress's block editor writes its layout into a long description as markers (`<!-- wp:heading -->`, `<!-- /wp:paragraph -->`), on the staging shop each in an empty paragraph of its own; the markers and those empty paragraphs are left out, and so is the half paragraph WordPress leaves round a marker at either end of a list: a closing tag that closes nothing after the first item's marker, or an opening one never closed before the end of the list (1,077 products: either would have been an empty paragraph in the list). The text, headings, lists and buttons are kept as written: checked on all 1,698 of the staging shop's products that have markers, no word of theirs is lost;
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
| Not Published at the Store | Held back: the shop has not published it; As Written at the Store says how the shop shows it (Pending review, Draft, Private, Scheduled). If it is to be sold, whoever looks after the shop publishes it there; once the store's products are brought in again (Bring in products), the next run takes it in. If it is not to be sold, nothing needs doing. The staging shop had 810 pending review, 66 drafts and 1 private on 5 Dec 2026 |
| Could Not Be Taken In | Held back: something refused it; nothing of it was kept in the PIM |
| Possibly Already in the PIM | Held back: the PIM may have it already (its SKU, or a choice's, is on a PIM item or listing; or Suggest matches found it the same or possibly the same). PIM Product names it; Reason says why. If it is the same product, a PIM Manager opens it in Store Products and chooses Intake > Confirm the suggested PIM product (or Match to another PIM product); if it is not, Intake > Take in as new. The next run closes the line once a person has decided |
| Brand Not Mapped | Taken in without a brand: the store's brand is not mapped to an ERPNext Brand |
| Category Kept as Written | Taken in; other categories of it are not mapped |
| Choice Not Read | Taken in; a value could not be read (no unit the attribute allows, a choice the PIM does not have, no mapped attribute, values two items share). The value is left empty, and where no value could be kept the item is named with the store's choices |
| Item Not Taken In | The item was not added: its ERPNext Item is already another product's, or its code differs from an Item's only in capitals, or the PIM could not make the Item |
| Check the Linked Item | The item was linked, but the ERPNext Item's name has little in common with the store's, or the Item is disabled. A choice is compared by its product's name and its own, because the store names a variation by its choices alone ("Gold"); As Written at the Store shows both names ("OXFORD Stainless Steel Door Hinges Silver / Office swivel chair") |
| Picture Not Taken In | A picture will not come: it is not one of the store's own pictures, not a picture file or one the site cannot open as a picture, larger than 15 MB, not at that address, or one of more than 12. The product comes in without it |
| Pictures Not Fetched Yet | The store could not hand these pictures out now (no answer, its certificate not accepted, busy), or the run was started without pictures. The addresses are kept here; the next run with pictures fetches them, once, and closes the line |
| Text Kept as Written | The name was longer than the PIM takes for a product's name and title (140 letters), so both were cut between two words; the store's web path could not be the web path (Slug) of the text (another product's text has it, named; or it has no letter or digit the PIM takes), or was longer than 140 letters and was cut at a hyphen; or the store keeps facts in fields of its own (Advanced Custom Fields: value proposition, benefits, ideal for, what's included, warranty, datasheet, manual, certificate and others), which the PIM has no place for yet |
| Name Changed | Another product of the family already had the name (the PIM takes one product of a name in a family); this one keeps the whole name and carries its store number in brackets after it ("Garden Rake 5 – strong steel (6)") |
| Changed at the Store | See the table above |

A PIM Manager ticks the lines that have been put right and chooses **Actions > Dealt with**, with a note of what was done. A later run closes a held-back line itself when it takes the product in, a Possibly Already in the PIM line once a person has matched the product or taken it in as new, and a Changed at the Store line when the store changes the product again (it lists it afresh). A Changed at the Store line marked Dealt with is not listed again for the same change; a later change at the store is listed.

**Batches and undo.** The run works 50 products at a time, in the background. Each batch that took products in is an **Intake Batch** (What Was Done: Take In As Imported). **Undo this batch** removes what the batch made, newest first, and what was listed about those products, and puts the store products back as waiting, each variation with the match it had before the take-in (worked out again, as Check the products again would: No SKU, No Match, or its CETECH SKU), not Not Matched Yet: the items (an ERPNext Item the PIM made goes with its item, but not while it has a price, a stock record or variants; an Item that was already there is never touched), the pictures, the text and the store's text kept as evidence for write-ups (Shop text), the store's numbers, the product. **Everything is checked before anything is removed.** It is refused at once, with nothing removed, once one of the batch's products has been sent for review, or once someone has added to one of them since: a picture or document, evidence for write-ups, an item, text, a write-up asked for, a store product matched to it, or anything else that uses it, and evidence a write-up proposal names. The refusal names each product (up to ten) and what was added, and says to change those products by hand, or to take off what was added and undo again. An ERPNext Item the PIM made that now has a price, a stock record or variants is kept and the undo goes through, as for Take in as new; the batch says which Item was kept and why. Picture files leave the disk only once the undo is saved. Otherwise it runs in the background, because ERPNext checks every Item before it is removed: about 9 seconds a product, so 7 to 8 minutes for a batch of 50 (on the laptop, 5 Dec 2026: 17 products in 147 seconds). The batch's page says it is being undone, and, if the undo did not go through, why; nothing is removed then. Once undone, it says who undid it, when, and what was removed and kept ("50 products removed, with their text, pictures and items; 65 ERPNext Items the PIM had made removed; 34 ERPNext Items that were there before kept."). The run's page keeps its numbers as the run left them, and says what undos took back since ("Since this run, 4 of its intake batches were undone. 82 products this run took in are no longer in the PIM: they are back in the holding list, and a later run can take them in again."). Only products still waiting in the holding list are counted: one a later run took in again is not. A batch of Take in as imported shows Taken In By and Taken In On: the PIM Manager who started the run, not an approval. Changes made by hand to a product that is still a draft are lost with it; the question before the undo says so ("Remove the 50 draft products this batch took in, and put their store products back as waiting? Changes made by hand to these draft products since are lost.").

**How long it takes.** Measured on the laptop with the staging shop on 5 Dec 2026, with pictures: about 4 seconds a product taken in (with 2.2 pictures each), so a batch of 50 takes 50 to 105 seconds. If every category were mapped, the staging shop's 4,640 products would bring about 6,500 pictures (at most 12 a product, about 1.4 GB, less where pictures repeat) and take **about 4 hours**, inside the run's 8-hour limit. A run without pictures asks the shop nothing; their addresses are kept, and a later run with pictures fetches them.

**One product at a time.** A product's pictures are read from the store first, while nothing is written; then the product is written and saved on its own, with the run's numbers and the last product looked at. So the PIM's code counters are never held while a picture downloads, and a run that stops or fails keeps every product saved before.

**Stopping and going on.** **Stop after this batch** on the run's page ends the run after the batch it is on: the 50 products in hand are finished first, which took 70 to 85 seconds with pictures on 5 Dec 2026; **Go on** takes it further from the product after the last one it looked at. A run that failed (Error says why) is taken further the same way. A new run does the same: nothing is taken in twice.

## 6. Codes that say something (D21) and packs sold as a choice (D22)

**Codes That Say Something**, a report for a PIM Manager (in the store app's menu under Bringing in, after Intake Exceptions, and on the overview's Bringing in card), lists, with the reason in words under Why Listed:
- **D21**: every ERPNext Item whose code is not a plain number or a PIM code, with what it seems to say (a colour, a size or quantity, a pack, other letters such as a maker's model) and the PIM item that links it. Tick **Only Items of products taken in** to see only those of products taken in from a store;
- **D22**: every store product sold with a pack or quantity choice (Quantity: Piece / Half box / Box of 200), with the choice as the store has it.

It reads only, and says so under its title. Nothing is given a new code: what to do with each is Frank's decision.
