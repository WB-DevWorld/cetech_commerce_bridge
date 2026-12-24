# CETECH Commerce Bridge: start here

Owner and only approver: Frank. Read, in this order:

1. `AGENTS.md`: the working rules (merging, what stays with Frank, rule 2 on sending).
2. `docs/ARCHITECTURE.md` in CETECH-ERPNext: the three repositories, systems of record, contracts.
3. `docs/DECISIONS.md` in cetech_pim: decisions D1 and up and the standing rules; they apply here.
4. `docs/JOBS.md`: the fifteen jobs from the source documents and the state of each.
5. `docs/ENGINEERING_NOTES.md`: what was read in Frappe and learned while building.

The Bridge takes the PIM only through `cetech_pim.api` (ADR-0005; `tests/test_pim_public_surface.py`). The progress log up to 16 Dec 2026 is in `docs/history/`.

## Progress log

- 2026-12-16: CLAUDE.md split into `docs/JOBS.md`, `docs/ENGINEERING_NOTES.md` and `docs/history/`.
- 2026-12-23 (Claude, "Finish remaining Bridge work"): Medusa order changes after the draft, five-minute reading, comparison with the store, promised delivery day, unlisted products off sale, refund steps in the staff guide. `docs/JOBS.md` says what is still to build and whom it waits on. Next: packs of several units at Medusa, tried on the staging store.
- 2026-12-23 (Claude, "One shared media store"): the picture store widened (`docs/PICTURE_STORE.md`): WooCommerce shows shared pictures through `shop_helpers/cetech-shared-pictures.php`, the same file stored once, linked pictures, PDFs and videos, and the clean-up. Next: Frank's bucket; the helper on the staging shop; an offload plugin tried there for the shop's own uploads.
- 2026-12-23 (Claude, "One shared media store"): each shop shows what the PIM chose for it (PIM D42; `picture_store/shop_choice.py`, `metadata.cetech_media_by_channel` at Medusa), and the main picture on ERPNext Items (`picture_store/items.py`). Next: the Medusa storefronts read their own set.
- 2026-12-23 (Claude, "One shared media store"): choosing a colour shows its pictures (PIM D43; `picture_store/version_pictures.py`). Next: the Medusa storefronts read `cetech_variant_pictures`; until then they have the thumbnail.
- 2026-12-23 (Claude, "Build AI product check-in and local-market content"): words for places and for one shop go to WooCommerce too (`woocommerce/local_words.py`, `shop_helpers/cetech-local-words.php`), off by default. Next: Frank's word for the helper on the staging shop; try it there with WoodMart and the search plugin.
- 2026-12-23 (Claude, "Improve PIM and Commerce Bridge"): one page of what needs each person (`simple.py`, `page/store_home`), a short menu, `pim_product_in_shops` for the PIM. Next: the other pages of the store app (shop settings in tabs, lists and forms); a real staff member tries the page (EA-011).
- 2026-12-24 (Claude, "Get CETECH shop ready to open"): for the CETECH shop at Medusa, each off by default: quantity prices shop by shop (`medusa/quantity_prices.py`), specifications, search words and handling (`medusa/product_facts.py`), the day's exchange rate (`medusa/exchange_rate.py`), dollar orders and a card charged in cedis (`medusa/orders.py`). Next: try each on staging.
- 2026-12-24 (Claude, "Let one product have several sellers"): several companies may sell one product at Medusa (`medusa/sellers.py`, docs/MEDUSA.md, ADR-0014), off by default. Next: try it on staging with an order from each seller; what comes before a production shop is in docs/MEDUSA.md.
- 2026-12-24 (Claude, "Let one product have several sellers"): one payment for goods of two companies at Medusa, with what the paid company owes the other as drafts (`medusa/shared_payments.py`), off while its table is empty. Next: the accounts by `one_payment.py` in CETECH-ERPNext, then staging.
- 2026-12-24 (Claude, "Finish remaining Bridge work"): at Medusa, each off by default: packs of several units (`medusa/packs.py`), priced as that many single pieces, and the PIM's categories (`medusa/categories.py`). Next: Medusa's team adds up a pack and its pieces in one basket (CETECH_Medusa issue 63) and opens categories to the key (issue 53); then both on the staging store.
- 2026-12-24 (Claude, "Connect ERPNext login to AccessLobby"): staff sign-in with AccessLobby beside the password (`signin/`, docs/SIGN_IN.md, CETECH-ERPNext ADR-0015), off by default; tried against AccessLobby's own code run locally. On at staging since 24 Dec, where a real sign-in worked. Next: production's own registration, on Frank's word.
- 2026-12-24 (Claude, "Prepare systems for every product type"): Google's file says used, for whom, whose sizes, how much is inside, features and specifications, from the codes of the PIM's ready-made kinds (PIM D52; `google_feed/entries.py`). Next: look at a feed made on staging.
- 2026-12-24 (Claude, "Finish remaining Bridge work"): one refused draft order no longer stops the rest (`refused_drafts.py`); for the new CETECH shop at Medusa, each off by default: key features (`medusa/product_facts.py`) and sale prices, was and now (`medusa/sale_prices.py`). Next: the key at Medusa (issue 64), then both on the staging store.
- 2026-12-24 (Claude, "Finish remaining Bridge work"): the rest the new CETECH product page needs at Medusa, off by default (box Send Product Page Details; `medusa/product_facts.py`), and each specification's group. Next: Matlao's team agrees (it shows the subtitle), then on staging with a PIM that has D50 and D51.
- 2026-12-24 (Claude, "Complete our part of DonLoft requests"): the picture store before its first picture: JPEG of 2000 pixels, the "made with AI" mark stays (`picture_store/made_with.py`), pictures named by orders are kept, `kind` in `cetech_pictures`. **Take down now** for a file published by mistake (`picture_store/take_down.py`). Next: Frank's bucket; tell Matlao's team the public address before switching on.
- 2026-12-24 (Claude, "Research and build better product content"): a formatted short description to WooCommerce and readable tables in Google's file (PIM D59). Next: look at a formatted description on the staging shop and at Medusa.
