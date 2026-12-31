# AGENTS.md: CETECH_ERPNext_Commerce_Bridge (Frappe app `cetech_commerce_bridge`)

Read this, then [`docs/ARCHITECTURE.md`](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/ARCHITECTURE.md) in CETECH-ERPNext; everything else is found from its [PROJECT_KNOWLEDGE_INDEX.md](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/PROJECT_KNOWLEDGE_INDEX.md) (the rules below win over anything older; the old log is in `docs/history/`). Owner and only approver: Frank.

Before you start: the [guide for agents](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/knowledge/AI_AGENT_GUIDE.md) and the [lessons](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/knowledge/LESSONS_LEARNED.md) of all three repositories say what went wrong before and how to avoid it. A new lesson goes into your pull request under `Learned:`; it is collected from there every day.

Before a design or an answer about the business: [docs/business](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/business/README.md) in CETECH-ERPNext. An approved decision wins over newer code. What you build holds for every company and every shop, or says for which it does not.

## This app owns
Everything about one kind of store: connections and keys (Password fields, System Manager only), the store's ids (written through the PIM's `record_external_identity`), take-in from a store, the send and incoming lists, store plans, stock, prices, orders, customers, delivery, Google feed, markets, comparisons and alerts. One folder per store kind (`woocommerce/`, `medusa/`). Shop-side helper plugins (`shop_helpers/`).

## Never here
- Rules true of every store: they go into the PIM's contract, by an issue.
- New imports of PIM internals or new direct writes to PIM tables. The Bridge uses only the PIM's public functions (`cetech_pim/api.py`, ADR-0005, enforced by `tests/test_pim_public_surface.py`). A new need is added to the PIM's `api.py` first. `cetech_commerce_bridge/tests/test_bridge_app.py` holds the one-way dependency.
- Dockerfiles, images, Compose, server scripts, ERPNext set-up. They live in CETECH-ERPNext.
- Credentials of any kind.

## Rules
- This repository is public. No server addresses, keys, private emails, staff names or business figures in files, commit messages or pull requests; `scripts/check_public_safe.py` catches the first three in CI.
1. Nothing is sent to any store unless its instance is Live and its connection allows sending with a read-write key. Frank types keys and flips each switch. The pull request also corrects every page it makes untrue ([which ones](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/knowledge/DOCUMENTATION_MAINTENANCE.md)).
2. Never touch the live shop (cetechbpa.com) or the Delivery Engine plugin without Frank's word for that step.
3. Every new connection gets a row in CETECH-ERPNext `docs/CONNECTIONS.md` before it is switched on.
4. Branch `bridge/<topic>`, draft pull request, CI green. Merged automatically when every check is green and no gated path is touched (ARCHITECTURE.md §12); tags follow the changelog. Production and the gates of §12.3 stay with Frank.
5. A release is a tag naming the PIM versions it works with. The image is built in CETECH-ERPNext.

## Tests
Both suites in one bench (this app needs the PIM, pinned by tag in CI), the JS tests, `ruff check`, and a screen look as a PIM Manager.

Reports to Frank in plain English: done, next, left.

## Merging
Release tags are made by `.github/workflows/release-tag.yml` (Frank, 21 Dec 2026): when CI passes on `main` and `__version__` names a version that has a `## x.y.z` heading in CHANGELOG.md and no tag yet, it tags that commit `vx.y.z`. So a release is a release pull request that bumps `__version__` and the changelog; nobody makes the tag by hand. A repair of a version already named for production is cut from its tag on a branch whose name ends in the new version; the same workflow, run by hand on `main` with `repair` set to that branch, tags it once CI passed on that commit. The repair goes to `main` as a pull request too.

Pull requests from `claude/*`, `pim/*`, `bridge/*` or `suite/*` branches are merged by `.github/workflows/auto-merge.yml` once every check on the last commit has passed, unless they are drafts, carry the label `needs-frank`, or change a gated file listed in that workflow. Gated files, production, keys, shop switches and business decisions stay with Frank.
