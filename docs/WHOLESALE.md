# Wholesale prices and customers' groups (B2BKing)

Feature 3 of Frank's list of 27 November 2026: B2BKing's groups, group prices and customers' groups tied to ERPNext's Customer Groups and price lists. Everything here **starts switched off**.

- **Groups**: each B2BKing group of a store is paired, on its Store Connection, with an ERPNext Customer Group and a price list.
- **ERPNext to the store**: each group's price, from its price list, goes to the store's products in B2BKing's own field for that group.
- **The store to ERPNext**: a customer's B2BKing group puts their ERPNext Customer in the paired Customer Group, when the store app makes or finds the Customer for an order.
- **Quantity prices to the store** (since 27 December 2026): ERPNext's selling Pricing Rules on an item, for everyone and for each paired group, go to B2BKing's tiered prices.
- **Read and listed, never written**: B2BKing's rules. Listed beside what ERPNext holds: the group prices and tiered prices the store has.

No ERPNext price record is written, and nothing the store holds becomes an ERPNext price. The only ERPNext record changed is a Customer's group.

## What was checked first

On 28 November 2026, before anything was built.

**B2BKing's own documentation**

- "Does B2BKing have a REST API? WP and WooCommerce APIs" (https://b2bkingplugin.com/docs/does-b2bking-have-a-rest-api-wp-and-woo-apis/, updated 2 March 2026): "B2BKing does not have its own API"; group and tiered prices are product data that "can be edited with either the WooCommerce API or the WP API".
- Support's answer on importing group prices (https://webwizards.ticksy.com/ticket/3511976, November 2023): the fields are `b2bking_regular_product_price_group_GROUPID` and `b2bking_sale_product_price_group_GROUPID`.
- "Tiered Pricing & Tiered Pricing Table" (https://b2bkingplugin.com/docs/b2bking-tiered-pricing-setup-auto-generated-tiered-pricing-table/, updated 3 August 2024): tiers are kept in `b2bking_product_pricetiers_group_<group>` (and `..._group_b2c` for everyone) as "quantity:price;", final prices unless the setting "Enter % Instead of Prices" is on.
- "Set user group programmatically" (https://b2bkingplugin.com/docs/how-to-set-user-group-programmatically-during-import-in-bulk-with-scripts/, updated 1 March 2026): a customer's group is `b2bking_customergroup` (the group's number) with `b2bking_b2buser` = yes.
- "Import or Set Up Dynamic Rules Programmatically" (https://b2bkingplugin.com/docs/import-or-setup-dynamic-rules-programatically/, updated 1 March 2026): rules are posts of the kind `b2bking_rule`; a change made through the API waits until B2BKing's rule cache is cleared.

**B2BKing Pro 5.6.80 on the staging shop** (`wp-content/plugins/b2bking/`, read only)

- The group price fields have no `_` in front, so WooCommerce's API shows them in a product's or choice's `meta_data` and takes them there.
- B2BKing's own saving of these fields (`b2bking_individual_product_pricing_data_save`, `save_variation_settings_fields`) runs only from the shop's product screens: its admin part is loaded only in the admin. A change through WooCommerce's API is therefore not undone by it. Its new "price storage" module concerns only prices for single customers, and is not switched on.
- The shop reads a group's price straight from the product's field each time; WooCommerce clears its own copy of a variable product's prices when the product is saved.
- B2BKing writes on every order `b2bking_is_b2b_order` (yes or no) and `b2bking_b2b_group` (the customer's group number at the time). The store app already reads the whole order.
- B2BKing's route `wc/v3/b2bking/status` gives the group numbers and accepts the store's key. Group names and published rules are in WordPress's public lists (`wp/v2/b2bking_group`, `wp/v2/b2bking_rule`), which **any visitor of the shop can read without signing in**; the store's key is not accepted there (WooCommerce 11.3.1 takes its keys only on its own routes).

## Setting it up

On the store's **Store Connection**, section **Wholesale and Quantity Prices** (the last on the page):

1. **Read the B2BKing groups** (a PIM Manager or a System Manager, under Wholesale and quantity prices). Each group of the store appears in the table B2BKing Groups with its number and name. Reading again adds new groups, brings names up to date, and marks a group the store no longer has (Still at the Store unticked); a pairing a person made is never removed. A group is marked gone only when the store's answer is complete and in B2BKing's own shape (`{"active": true, "group_ids": [...]}`, read in B2BKing Pro 5.6.80's code); any other answer changes nothing in the table, and the connection says it could not be read. A new row comes with ERPNext Customer Group and Price List for This Group empty, whatever Selling Settings or the person's own defaults hold, and so does a row added by hand: only a person, or the go-live set-up script, pairs a group. Up to 0.13.2, on a site whose Selling Settings has a Default Customer Group (Individual, on a site where the PIM's ERPNext set-up script has run), each new row came in with that group already in it, and could come in with the person's own default price list; such rows were left as they are, as no one can tell them from a person's choice, so check them before pairing or ticking anything.
2. For each group (a System Manager): its **ERPNext Customer Group**, and its **Price List for This Group**, a selling price list in the store's own currency and not the one for the store's normal prices. Leave either empty to leave that side alone.
3. Tick **Send Group Prices to This Store** and/or **Set Customers' Groups from the Store**.

The connection refuses a group number twice, a heading of the Customer Group tree, a list that is not for selling, a list in another currency than the store's own, and Send Group Prices with no group that has a price list. The store's own currency is its market's when it has one; else its main currency, once Test the connection has read it; else the currency the test read from the store's status; when none is known yet, the list for the store's normal prices. A connection test, or a reading of the groups, is never refused for it.

**ERPNext's own permissions.** A System Manager alone cannot pick a price list, a Customer Group, a warehouse, an account or a tax template in these boxes: ERPNext lets only some of its own roles read or pick those records, and System Manager is not one of them (the box answers "Insufficient Permission for Price List", say). The person who sets them up also needs ERPNext's **Sales User** role, which covers all five; **Accounts User** also does. Read in ERPNext's own permissions (16.51.1, on the laptop) on 30 November 2026.

### At go-live

Frank answered question 1 below on 5 December 2026: the recommendation stands. `dev/go_live/ghana_setup.py` makes on the new site the Customer Group heading Wholesale with one group under it for each of the training shop's eight B2BKing groups (B2B Users, Distributor, Wholesaler, Reseller, Retailer, Contractor, Corporate, VIP), and one selling price list in GHS for each, with the group's exact name; B2B Users' list is the general wholesale list, called B2B Users since 6 Dec 2026 (it was Wholesale; "Wholesale" is now only the heading of the customer group tree, as the plan of 5 Dec 2026 recommends, section 7, "Names"). A list still called Wholesale on a site is left as it is, never renamed or removed, and listed for a person. Each group takes its own list as its Default Price List in ERPNext (question 42, 5 December 2026), so a Sales Order made by hand for a customer in the group starts from the group's prices; a group that already has another default keeps it, and the script lists it. Then, for one store at a time, once its groups have been read and its Market is Ghana, `--pair-store` fills step 2 above by the groups' names, and only boxes that are empty; a row a person paired differently is left whole. It pairs nothing when a group at the store has another name and neither of its boxes is filled, and lists it; it refuses while Send Group Prices to This Store is ticked. It ticks neither switch of step 3. Its README says how. Up to 0.13.2, on a site whose Selling Settings has a Default Customer Group, Read the B2BKing groups put that group on every new row; from 0.13.3 a new row comes in empty (step 1 above), and the README says what to do with rows read before.

## Group prices to the store

Every hour, and at once with **Send group prices now**, for each group that has a price list, is still at the store and whose list is in the store's currency:

- for each product or choice the store has (the PIM keeps its store number, or the box for products that are not in the PIM is ticked, `docs/PRICES.md`), the item's price in the group's list: for everyone, valid today, in the item's own unit, times the pack's quantity for a pack offer, as for the normal price (`docs/PRICES.md`);
- a price that differs from the last one put on the send list for that product and group goes on it (`price.group.save`); no price, or nought, gives nothing: the store's group price is never emptied or set to nought;
- the store is told `meta_data: [{key: "b2bking_regular_product_price_group_<group>", value: "<price>"}]` for that product, and nothing else. The answer is read back and the change says what the store shows. A product the store no longer has stops for a person.

Group prices go only while sending to the store is allowed, as products and prices do: the store Live, a key made for Read and Write, and Sending to This Store Is Allowed. The connection shows when they were last worked out and what was found.

**Taken back.** A group price still waiting on the send list (Waiting, Will Retry or Needs Attention) is cancelled when the next working-out finds no valid price for that product and group: the item's price was removed from the group's list or set to nought, the group lost its price list or is no longer at the store, or the store no longer has the product. The change keeps a note saying why ("Taken back: PIM-000123 has no price above nought in Wholesale for B2BKing group Wholesaler (49242) any more..."), and the connection's note counts them. Unticking Send Group Prices to This Store takes back every group price still waiting, in the same way. A change that has gone, or is going, is never touched. Before 30 November 2026 such a change stayed and would have gone once sending was allowed.

**A choice whose stock is counted on its main product** at 0 or none, and that still shows in stock, gets no group price: the change stops for a person (`docs/PRICES.md`, What the store is told).

**Not sent**: a group's sale price.

## Quantity prices to the store

Asked for by the owner on 27 December 2026: bulk prices are made once, in ERPNext, and the shop shows them. Off until a System Manager ticks **Send Quantity Prices to This Store**. Every hour, and at once with **Send quantity prices now** (Wholesale and quantity prices):

- **From which rules.** The selling Pricing Rules on the item, valid today, for the store's company or for none, that give a rate, a percentage off or an amount off from a quantity. The rules for everyone go to `b2bking_product_pricetiers_group_b2c`, counted from the price in the list for the store's prices; the rules of a Customer Group that is paired with a B2BKing group go to that group's field, counted from the group's own price list (with VAT where Add VAT to Group Prices is ticked). A Medusa shop's quantity prices follow the same rules (`medusa/quantity_prices.py`), so both kinds of shop charge what ERPNext says.
- **What it looks like at the store.** ERPNext: 5 to 20 at 320, 21 to 30 at 310. The store: `5:320.00;21:310.00;`. A B2BKing tier has a beginning only and runs to the next one. So a gap between two rules goes as a tier at the price of one, and above the last rule its price goes on: the owner's rule for bulk prices (more may be bought at the last bulk price). ERPNext itself, at the till for instance, asks the full price again above the last rule until somebody presses **Let this price go on** on that Pricing Rule; Store Price Lines says "Differs" for that last step until then.
- **Left out and counted in the note**: a rule that names no price list (nothing then says whether its figure has the tax inside; a percentage needs none. ERPNext's form hides For Price List on a rule with a Rate and empties it when Rate is chosen, so such a rule is made by Duplicate from one that has its list, or by the price sheet, `erpnext/prices` in CETECH-ERPNext), one in another unit or currency, one that is not below the price of one, one with a coupon, a warehouse, an amount or a condition; all rules of an item where two begin at the same quantity with different prices; an item without a price of one; a product sold as a pack of several.
- **Counted, and sent as ERPNext uses it**: a product where a larger quantity costs more each than a smaller one, because an earlier rule without an end holds again. Give that rule its last quantity.
- **Only what changed**, only products the store has (`price.tiers.save`). A product whose rules are gone from ERPNext gets an empty field, but only while the store still shows what the store app sent. Tiers that a person typed in the shop for a product without a rule in ERPNext are never touched; where ERPNext has a rule, ERPNext's figures replace them.
- **Taken back**: what still waits when the box is unticked, when the rule is gone, or when the store's currency or market no longer fits. What has gone stays at the store.

**Prices, not percentages: a person looks first.** B2BKing reads the same figures as percentages when **Enter % Instead of Prices** is on (B2BKing, Settings, Tiered Pricing), and the store's key cannot read that setting: 320.00 would be 320% off. So the connection asks for a second tick, **B2BKing Takes Them as Prices**, and refuses the first without it. Whoever changes that setting later first unticks Send Quantity Prices.

**Not tried yet at a real B2BKing**, because the plugin is not on the practice shop. On the staging shop, before it is ticked for a live one, with one product: the table on the product's page; the basket at 1, 4, 5, 20, 21 and 40 pieces; two choices of one product together; a customer of a wholesale group; a product on sale; WoodMart's quantity discounts, which have to be off for the same products (`docs/QUANTITY_PRICES.md`).

## Customers' groups from the store

When Make draft Sales Orders makes or finds the Customer for a store order (`docs/ORDERS.md`) and the connection has Set Customers' Groups from the Store ticked:

- if the order says it is a wholesale order and names a group paired with a Customer Group, the Customer is put in that Customer Group;
- but only when the Customer is in the group new customers get, or in one of the paired groups: a Customer a person put in another group in ERPNext is left there;
- a retail order, or a group with no Customer Group paired, changes nothing.

The store's group number and what was done are kept on the **Store Customer** (B2BKing Group at the Store, shown by the group's name at the store with its number as the connection's table holds it; About the Customer Group).

## What the store holds, listed: Store Price Lines

**Read the store's price rules** on the connection (a PIM Manager or a System Manager: only they may open a Store Connection, which holds the store's key) replaces the store's list in **Store Price Lines** with:

- **B2BKing Rule**: each published rule, in words ("5% off, for group Wholesaler (49242), on the whole cart, when the cart holds more than 9..."). Not compared; a rule for one customer does not name them. Draft rules are not in the shop's public list and do not appear;
- **B2BKing Group Price**: each group price a product holds at the store, beside the item's price in the group's list: Agrees, Differs, Only at the Store, Only in ERPNext, or Not Compared (no ERPNext Item; no price list for the group; a group's price list in another currency than the store's; the store's currency not known yet; or a store whose own currency is not its market's). Amounts name their currency, as WoodMart's lines do ("11.50 GHS"). Nothing is compared across currencies, by hand or otherwise: a list in another currency says that a System Manager chooses one in the store's currency for the group, and that if it is the store's own currency that is wrong, whoever looks after the shop puts it right there, then a PIM Manager or System Manager presses Test the connection;
- **B2BKing Group Sale Price**: listed, not compared;
- **B2BKing Tiered Price**: each tier, beside ERPNext's selling Pricing Rules on the item for the group's Customer Group (for everyone, for B2BKing's "everyone" tiers: also rules for All Customer Groups or All Territories), in the store's own currency and for the store's company. A Pricing Rule in another currency is for another market, as on WoodMart's lines: it is not set beside the store's tier, and is named only where it starts at the tier's quantity. A tier that differs says what differs: the price of one, the quantities it covers (with both sides' quantities: "the store from 10 to 49, ERPNext from 10 to 20"), or both. Where the price of one could not be worked out (ERPNext gives an amount or a percentage off and has no price for the item to take it off), the tier is Not Compared, not Differs, and says who adds the missing price. A Pricing Rule for everyone that no tier for everyone starts beside says what was looked at: "ERPNext has this quantity price for everyone. B2BKing at the store has none from this quantity; WoodMart's quantity discounts were not read, so the store may have one there. A PIM Manager or System Manager sees why on the Store Connection.", unless WoodMart's line for the product shows it already: each Pricing Rule is listed once, except where WoodMart and B2BKing both start a price at its quantity, and then both lines say the store has two set-ups there (`docs/QUANTITY_PRICES.md`, What a line says; what the comparison does not look at yet is under Not yet);
- WoodMart's quantity discounts, when the shop can show them (`docs/QUANTITY_PRICES.md`).

The note counts the wholesale prices the store holds apart from those only ERPNext has: "Wholesale prices found in the store products already brought in: 7. Wholesale prices only in ERPNext: 1." (before 5 December 2026 one figure counted both, so a price the store did not hold was counted as found in its products).

A line for everyone (a rule or a tier for everyone, a WoodMart quantity discount) names no Customer Group. Up to 0.13.2 it showed Selling Settings' Default Customer Group there, on a site that has one; reading the price rules again puts that right.

The group and tiered prices come from the list of store products as last brought in (**Bring in products** or **Compare with the store now**), so bring the products in again first for a fresh comparison. A person decides what to change, in ERPNext or at the store.

What was found, and what could not be read and why, is said where the person is: with nothing to list, a box on the connection says why ("Nothing to list") and no empty list opens; otherwise Store Price Lines opens and the same words show for a while, top right. They are also kept on the connection, in What the Last Reading of Price Rules Found.

Each line shows the store by its name (Store Name), for everyone who may read the lines. B2BKing Group is shown only on a line that has one: not on a WoodMart line.

**Who reads the lines.** PIM Managers, System Managers and Sales Managers may read Store Price Lines; nobody may change one, and a Sales User may not open them. A Sales Manager cannot open the Store Connection, so cannot press Read the store's price rules: they ask a PIM Manager to read them again, then open the list in the store app's menu, **Store Price Lines** under Watching (or type Store Price Line in the search bar).

## Read on the shops, 28 November 2026

Read over SSH, reading only, no customer's details: at 15:39 UTC and again at 20:56 UTC on 28 November (staff were setting both features up in between). Readings kept with this lane's evidence (`01_shop_shapes_2026-11-28.txt`, `05_shop_shapes_evening.txt`).

| | Staging, 15:39 | Staging, 20:56 | Training, 15:39 | Training, 20:56 |
| --- | --- | --- | --- | --- |
| B2BKing | Pro 5.6.80, core 5.2.80, hybrid | the same | the same | the same |
| Groups | 1 (B2B Users) | 1 | 8: B2B Users, Distributor, Wholesaler, Reseller, Retailer, Contractor, Corporate, VIP | 8 |
| Group prices on products | none | none | 3 products; on one, a group's sale price (36) is above its group price (35) | the same |
| Tiered prices | none | 1 product, for everyone: `11:49;20:47;50:45;` | none | none |
| Customers in a group | 0 | 0 | 14 | 14 |
| Rules | 3 published, 2 empty drafts | 2 published (3% and 5% off one product for every customer with an account, by the cart's quantity), 5 drafts | 5 published, 20 drafts | all 25 published: 24 for one group each, 1 for several |

Read a third time on 30 November at 10:30 UTC (`06_shop_shapes_2026-11-30.txt`): staging as at 20:56; training as at 20:56, except that no product there holds a group price, group sale price or tier any more.

The shapes the store app relies on were the same at all three readings: group prices and tiers in the product's fields as above, tiers as "quantity:price;", groups and published rules in the public lists, drafts not.

## Questions for Frank

1. Which ERPNext Customer Group and price list for each B2BKing group (proposed: one Customer Group and one selling price list for each of the training shop's eight groups, named after them, under a "Wholesale" heading; B2B Users paired with the general wholesale list). Answered on 5 December 2026: the recommendation stands. Since 6 Dec 2026 the general list is called **B2B Users**, as its group (the plan's recommendation; the name is still to confirm with Frank).
2. How the store app should read B2BKing's list of groups and rules: as now, or with a WordPress application password (a second key)?
3. When a shop customer leaves wholesale (a retail order after wholesale ones), should their ERPNext Customer go back to the retail group? Today it is left where it is.
4. Should tiered prices be sent, and should group sale prices come from a second list per group? Tiered prices: yes, 27 December 2026 (Quantity prices to the store, above).

## For whoever builds on it

`woocommerce/b2bking.py` (`read_groups`, `check_groups`, `queue_group_prices`, `send_group_price`, `apply_store_group`, `rule_lines`, `holding_list_lines`), `woocommerce/quantity_tiers.py` (quantity prices to the store), `woocommerce/price_lines.py`, `woocommerce/client.py` (`get_public`, for the two public lists only, never with the key). Record types `Bridge B2BKing Group` (the table on the connection) and `Bridge Store Price Line`; fields on `Bridge Store Customer`. Tests: `tests/test_wholesale.py`, `tests/test_quantity_tiers.py`.
