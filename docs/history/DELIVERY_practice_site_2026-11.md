# How a change reaches the practice site

> **History.** The route used in November and December 2026, before CETECH-ERPNext built the images. Kept word for word. The route of today: [../DELIVERY.md](../DELIVERY.md).

This is the route every change to `cetech_commerce_bridge` takes, from an idea to `pim.cetechbpa.com`. It is the same route as `cetech_pim` (`cetech_pim/docs/DELIVERY.md`), with one more step at the end, because this app sits on top of the PIM. It is written so that the work can stop at any point and still be usable, and so that someone else can pick it up.

The rule behind it: **`main` always works.** Work is done in small slices. A slice is one improvement with its tests and its line in the changelog. A slice is finished or it is not on `main`.

## The route

| Step | What happens | Who or what does it |
|------|--------------|---------------------|
| 1. Build | One slice on a branch cut from `main`. Tests are written with it. | Developer |
| 2. Test on the laptop | Python suite in a real bench with both apps, JS tests, lint, and a look in the browser as a PIM Manager. | Developer (`dev/laptop/README.md`) |
| 3. Check on GitHub | Every push to a pull request, and every push to `main`: lint, the JS tests, and the Python suite on a fresh install. | Automatic (`.github/workflows/ci.yml`), on `origin`. See the first setting below for the other remote |
| 4. Merge | The branch is moved onto `main` on both remotes, only when step 3 is green. | Developer, on the owner's word |
| 5. Release | The version in `cetech_commerce_bridge/__init__.py`, the changelog section and a tag `vX.Y.Z` on both remotes. | Developer, on the owner's word |
| 6. Image | The suite image with that version added: the base named in `dev/image/BASE_IMAGE`, with only `apps/cetech_commerce_bridge` added or replaced. | Automatic on a version tag (`.github/workflows/suite-image.yml`), once the second setting below is made |
| 7. Rehearse | The change is run on a throwaway copy of the site made from a fresh backup. | `dev/practice_site/rehearse_on_copy.sh`, with `check_after_migrate.py` from `cetech_pim/dev/practice_site/` |
| 8. Deploy | The image name is set in Dokploy and Deploy is pressed. | The owner |
| 9. Upgrade | Backup, the install of this app if the site does not have it yet, `bench migrate`, record counts before and after, checks. | `dev/practice_site/upgrade_site.sh`, on the owner's word |

Steps 1 to 7 change nothing that staff use. Steps 8 and 9 do, and happen only when the owner says so.

## Two apps, one image

The site runs one image that holds every app. It is built in two layers:

1. `cetech_pim` releases a version. Its workflow builds the suite image with that PIM in it.
2. That image's digest is put into `dev/image/BASE_IMAGE` here. This app releases a version. Its workflow adds this app on top and publishes the image the site will run.

So a release of the PIM alone is followed by a rebuild of this app's image on the new base, even when this app did not change. Until this app is on the site, the PIM's own image is what the site runs, as before.

## Settings only the owner can make

| Setting | What for | State on 13 Nov 2026 |
|---------|----------|----------------------|
| Secret `PIM_READ_KEY` on each bridge repository, and the matching read-only deploy key on the `cetech_pim` repository of the same account | Lets step 3 read `cetech_pim` to run the Python suite | Made on 13 Nov on both accounts, on the owner's word. On `WB-DevWorld` the owner first switched deploy keys on for the organisation (Settings, Member privileges, Deploy keys). To end the access, delete the deploy key named "cetech_commerce_bridge CI (read-only)" |
| GitHub, package `cetech-frappe-suite-pim`, Package settings, Manage Actions access: add repository `cetech_commerce_bridge` with the role Write | Lets step 6 read the base image and publish the new one | Made by the owner on 13 Nov. The workflow ran for the first time on tag `v0.1.0` and published |

## The first time this app goes onto a site

A site that used the WooCommerce records inside `cetech_pim` up to 0.13 keeps them. They were tried on two laptop sites holding real walk data, in both orders:

- **Install this app, then migrate** (the order to use): the four record types change owner from the PIM to this app, and every profile and plan is as it was.
- **Migrate first, then install**: the migrate takes the four record types off the list of record types, and leaves their tables and rows untouched. Installing this app puts them back on the list, over the same tables. Nothing is lost, but between the two steps the plan screens do not open.

## If the work stops

Whatever is on `main` is a working version. To see where things stand:

- `CLAUDE.md`: the rules, what is built, and a dated progress log. The owner's decisions are in `cetech_pim/CLAUDE.md` (D1 and up).
- `CHANGELOG.md`: what each version changed and what an upgrade needs.
- `README.md`: what the app is, what it owns and what it must not do.

To carry on: read `CLAUDE.md`, bring up the laptop stack (`dev/laptop/README.md`), run both suites, cut a branch from `main`.

## What is not built yet, and why

| Thing | State | What it waits for |
|-------|-------|-------------------|
| Sending to a store | Built (products from 0.6.0, stock from 0.8.0, prices from 0.9.0). Nothing goes until a store is Live, its key is made for Read and Write and Sending to This Store Is Allowed is ticked (`docs/SENDING_PRODUCTS.md`) | The owner's word for the staging shop |
| Wholesale prices, quantity discounts | Not built. The staging shop has no wholesale or quantity-discount set-up to build from (read 23 and 25 Nov 2026) | CETECH setting B2BKing up, or saying how wholesale is sold today |
| Delivery | Built 28 Nov 2026, not released: the Delivery Engine's record read into each store order and the draft Sales Order, the draft Delivery Note, and the order's Completed told to the store; each behind its own tick, off (`docs/ORDERS.md`, parts 4 and 5). Not built: reading the plugin's shipments, which have no route for another system | The plugin is not to be touched; a route for its shipments would be a change to it, Frank's call |
| Shopify, Medusa, WPML, currency plugins, markets | Not built | The owner's choice |
