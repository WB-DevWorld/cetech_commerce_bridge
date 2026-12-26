# How a change reaches the site

The rule behind it: **`main` always works.** Work comes in small slices, each one improvement with its tests, its changelog line and, where staff see it, its line in the staff guide.

| Step | What happens | Who |
|---|---|---|
| 1. Build and test | A branch from `main`; suite, JS tests, lint, a look as each role | Whoever does the work |
| 2. Check | [`ci.yml`](../.github/workflows/ci.yml): lint, public-safety check, JS tests, the whole suite on a fresh site | GitHub |
| 3. Merge | [`auto-merge.yml`](../.github/workflows/auto-merge.yml), when green, not a draft, not labelled `needs-frank` and no gated file touched | GitHub; the owner for gated files |
| 4. Release | A pull request that raises `__version__` with a heading `## x.y.z` and an "Upgrading" note in the changelog. [`release-tag.yml`](../.github/workflows/release-tag.yml) makes the tag | The release owner |
| 5. Image, staging, rehearsal, production | In CETECH-ERPNext: the [development guide](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/engineering/DEVELOPMENT_GUIDE.md#8-release), then the [operations guide](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/operations/OPERATIONS_GUIDE.md#updating) | GitHub to staging; the owner for production |

**Version numbers.** `0.10.0` to `0.10.1`: fixes only. `0.10.x` to `0.11.0`: something new for staff or the site; the changelog says what an upgrade needs. Every version installs fresh, and upgrades from the one before with `bench migrate`.

`dev/image`, `dev/practice_site` and the workflow `suite-image.yml` belong to the [route before December](history/DELIVERY_practice_site_2026-11.md). They are removed after the launch, once what is still used has been moved.

## The key CI reads the PIM with

CI checks out `cetech_pim` with a read-only deploy key, kept in this repository's secret `PIM_READ_KEY`. Without it the Python suite does not run and the workflow says so. Only the owner sets it: a deploy key on `cetech_pim` (read only, no write), its private half in the secret. To end the access, delete the deploy key named "cetech_commerce_bridge CI (read-only)".

Which branch of the PIM is tested against is the first line of [`dev/PIM_REF`](../dev/PIM_REF): normally `main`.

## The first time this app goes onto a site

Install this app, then migrate, in that order. On a site that used the WooCommerce records inside `cetech_pim` up to 0.13, the records then change owner in one step and nothing is lost ([how it was tried](history/DELIVERY_practice_site_2026-11.md#the-first-time-this-app-goes-onto-a-site)).

## Delivery to customers is another page

This page is about delivering a change to the site. Delivering goods to customers is in [`DELIVERY_SETUP.md`](DELIVERY_SETUP.md), [`DELIVERY_HQ.md`](DELIVERY_HQ.md), [`DISPATCH.md`](DISPATCH.md) and [`DELIVERY_ENGINE_FIELDS.md`](DELIVERY_ENGINE_FIELDS.md). In short, from 26 Dec 2026 (not released):

- **Who owns what stays as it is.** The delivery system keeps the areas, the offers, the rate cards, the prices and the promise rules: the Delivery Engine at a WooCommerce shop, the shop's own delivery choices at Medusa, Delivery HQ later. The store app never prices a delivery and never writes to either.
- **A delivery set-up** writes down, in words, which delivery and pick-up choices one shop gives its customers in one country or place. It counts once it is enabled, holds a choice and a person has checked it. It is not a rule, a rate card or a price.
- **The hold.** With Hold New Products Until Delivery Is Set Up ticked on a Store Connection (off by default), a product the shop does not have yet waits on the send list until the shop has a set-up that counts for the country it sells in. A product the shop has, a stock figure, a price and a stop are never held.

**If the work stops:** whatever is on `main` is a working version. To carry on, start from the [handover](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/knowledge/HANDOVER.md).
