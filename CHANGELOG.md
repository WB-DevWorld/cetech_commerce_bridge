# Changelog

## Unreleased

## 0.1.2 — 2026-11-14

Released next to cetech_pim 0.14.2; the base in `dev/image/BASE_IMAGE` is the PIM's 0.14.2 image (`pim-0.14.2-on-0557b4dd`). Fixes from the first profiles and plans made on the live site, 14 November 2026, by a PIM Manager through this app's screens. Both plans were right. Nothing here publishes or sends, and nothing writes an ERPNext Item, stock, price or ledger record.

Upgrading from 0.1.1: `bench migrate` runs one patch, which gives each profile made before its on-screen name. It changes no date and nothing a plan is built from: a captured plan stays as current as it was. No contract change, nothing captured again.

- **A new profile starts in the catalogue's language.** The Language box was filled with the language of the person's own screen (English) where the catalogue's text is in English (Ghana); a profile left that way matched none of the product's listings. It now starts at the Primary Locale of PIM Settings and follows it when a Manager changes it. CETECH PIM did the same for its own boxes in 0.14.1.
- The **Series** box is off the new profile form. It had one choice and asked nothing.
- **The Listing box offers only listings that can be saved**: this product's, in this sales surface and language. Before, it offered every listing and the server refused the wrong ones on Save. The Sales Surface box follows the External Instance in the same way. The rules on the server are unchanged.
- **A profile has a name.** It was shown by its code only, `PIM-WOO-00001`. It is now called after its product and its sales surface, "Example: Work Gloves on Example web store", with the language added when it is not the main one. The name is written when the profile is saved, and profiles are found by it.
- **The plan review shows names.** Profile, product, language, store and sales surface read as their name with the code after it, "Example: Work Gloves (example_work_gloves)", and the page is headed by the profile's name. The names are the ones the form has already loaded for the person; nothing more is asked of the server. The code that was recorded always stays on the line.
- Not changed: the plan review still lists the participating listings by their codes (`PIM-LIST-00001`). The form holds no names for them, and fetching them would mean a new request from a screen that today asks the server for one thing only. The line under Variations says what each listing is: the choice and its Store SKU.
- Not changed: a warning on a plan still names a specification by its code ("example_size is marked as a variant dimension but does not vary"). That sentence is part of the stored plan; changing it would make every captured plan read as changed. It goes with the next change to the plan itself.

## 0.1.1 — 2026-11-13

No change to this app. It is released again so that the image the site runs holds cetech_pim 0.14.1: the base in `dev/image/BASE_IMAGE` is now the PIM's 0.14.1 image (`pim-0.14.1-on-0557b4dd`). Upgrading from 0.1.0: `bench migrate` and nothing else.

## 0.1.0 — 2026-11-13

The first slice: the WooCommerce plan, moved out of `cetech_pim`. Nothing here publishes or sends, and nothing writes an ERPNext Item, stock, price or ledger record.

Needs `cetech_pim` 0.14.0 or later, the first version without the WooCommerce part. Installing on a site that used the WooCommerce records inside the PIM: `bench --site <site> install-app cetech_commerce_bridge`, then `bench --site <site> migrate`. Every profile and plan is kept; `docs/DELIVERY.md` says what was tried.

- A Frappe app of its own, `cetech_commerce_bridge`, that depends on `cetech_pim`. The PIM does not know this app: it names no store and never imports it. A test here fails if that changes.
- Moved from `cetech_pim` 0.13.0 as they were, with only their import paths and module name changed: the plan builder (`woocommerce/transform.py`, adapter contract 1.3), the plan from records (`woocommerce/plan.py`), the sealed plan for review (`woocommerce/plan_snapshots.py`), the profile rules (`woocommerce/profile.py`), four record types, the Capture button and the plan review screen, and their tests.
- The record types keep their names (`PIM WooCommerce Publication Profile` and the three others), so their records stay where they are. They now belong to the module Commerce Bridge.
- The app registers its adapter with the PIM through the hook `pim_publication_adapters`. The snapshot read checks it uses are the PIM's (`cetech_pim.publication.access`).
- An entry on the apps screen, CETECH Commerce Bridge, for anyone who may read store plan profiles. It opens the list of profiles, with a menu of the two record types. This replaces the two WooCommerce lines that were in the PIM's menu.
- `dev/laptop/`: adds the app to the PIM's laptop stack. `dev/image/` and the workflow `Suite image`: add the app to the suite image. `docs/DELIVERY.md`: the route to the practice site and the two settings only the owner can make.
- Not changed by the move: what a plan says. The "Pack size" choice is built as it was in 0.13; whether it stays is the owner's decision (D22 in `cetech_pim/CLAUDE.md`).
