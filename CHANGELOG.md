# Changelog

## Unreleased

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
