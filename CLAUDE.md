# CETECH Commerce Bridge — working rules and progress log

One file for every session. Read it first, update the progress log last.
Owner and sole approver: Frank. This app is the second of the two CETECH custom apps. The first is `cetech_pim` (the checkout beside this one). **Its `CLAUDE.md` holds the rules, the decision table (D1 and up) and the history; they apply here as written.** This file adds only what is particular to this app.

## What this app is for

Everything about one kind of store or sales channel: what it would be given, and later the sending, pictures, the store's ids, prices, stock and orders. The PIM holds what is store-neutral. Decision D24 (13 Nov 2026) records the split; Frank had agreed two apps in October and pointed out on 13 Nov that the WooCommerce plan had been built inside the PIM.

## Rules that do not bend

All twelve rules of `cetech_pim/CLAUDE.md`. Said again for this app, because it is the one that will one day send:

1. Nothing here writes an ERPNext Item, stock, price or ledger record.
2. Nothing is sent to any store. No web client, no credential field, no transport, until Frank names a staging store and gives the word (D13). `tests/test_bridge_app.py` holds this line. Never touch cetechbpa.com, the old ERPNext, or the CETECH Delivery Engine plugin.
3. The practice site `pim.cetechbpa.com`: looking is fine; every change needs Frank's go-ahead each time; he presses Deploy.
4. No credential in the repository, in the project folder, or in a commit.
5. Changes go to both remotes, same commits, no force-push: `origin` (janelove-tech/cetech_commerce_bridge) and `wbdevworld` (WB-DevWorld/cetech_commerce_bridge). Work branches and their draft pull requests may be pushed without asking (D19); `main`, tags and releases on Frank's word.
6. Verify by running: both suites in a real bench with both apps, the JS tests, and a browser look as a PIM Manager.
7. The dependency runs one way. This app imports the PIM; the PIM never imports this app and names no store. A test here fails if that changes.
8. One folder for each kind of store (`woocommerce/` today). What is true of every store belongs in the PIM's publication contract, not here.

Rules 10 (plain-English reports: done, next, left), 11 (small finished slices, `main` always works) and 12 (wording of on-screen text) apply as written there.

## State

| # | Item | State |
|---|------|-------|
| 1 | The app itself: installs next to the PIM, own tile and menu, tests, lint | Done, released in 0.1.0 |
| 2 | The WooCommerce plan moved from `cetech_pim` 0.13.0 (code, four record types, screens, tests) | Done, released in 0.1.0. Records on two laptop sites kept, in both install orders |
| 3 | Laptop stack with both apps | Done (`dev/laptop/`), in use |
| 4 | Image with this app added | Done. The workflow `Suite image` ran for the first time on tag `v0.1.0` and published `bridge-0.1.0-on-8c582e7a`: thirteen apps, only this app's folder different from its base |
| 5 | GitHub check | Done on both remotes: lint, JS tests and the Python suite, with a read-only key to `cetech_pim` on each account |
| 6 | Rehearsal and upgrade scripts for a site with two apps | Done (`dev/practice_site/`). Both have run: the rehearsal on a copy, the upgrade on the site |
| 7 | Release 0.1.0, together with cetech_pim 0.14.0 | Done 13 Nov: `main` and tag `v0.1.0` on both remotes at `22d0725` |
| 8 | The practice site | Done 13 Nov on Frank's Deploy and word, twice: 0.1.0 at 17:59 UTC, and 0.1.1 next to cetech_pim 0.14.1 at 19:13 UTC |
| 9 | The send list (job 12 below, outgoing half) and the store's reference for a PIM record (job 2 below) | Done, released in 0.2.0 on 14 Nov on Frank's "Yes, release 0.2.0". No sender exists; nothing is sent |

Open with Frank: whether the "Pack size" choice stays on a store plan (D22). The move changed nothing about it.

## What the source documents ask of this app (read 14 Nov 2026)

Frank, 14 Nov: "my concern is the commerce bridge... there is more work to be done on it to be complete as per all the discussions in the source docs". Read for this: the reading notes of 10 Nov (`../CETECH_reading_notes_2026-11-10.zip`, all 24 files searched for the bridge) and the original wording of the main discussion (`01_LATEST_CHATS_AND_ASSESSMENTS/ERPNext Chats CETECHGH account pt7(2).txt`, about lines 8960 to 10610). The eleven chat files were not re-read in full.

| # | Job | What the documents ask for | State |
|---|-----|----------------------------|-------|
| 1 | Store connections | Address, keys held safely, a connection test, what may be done; several stores from the start | Not built. Waits for a named staging store (D13) |
| 2 | The store's ids | Which store product, variation, order and customer belongs to which PIM or ERPNext record, per store | **For PIM records: released in 0.2.0 (14 Nov).** The send list reads the PIM's table before a change goes and fills it when one arrives (`sending/store_ids.py`). Nothing sends yet, so nothing fills it on a real site. For orders, customers, payments and deliveries: not built; they come with those steps |
| 3 | Bring in existing products | The store's products copied in as they are, matched to PIM products, SEO text and translations kept | Not built |
| 4 | Send approved products | Hidden drafts to staging, read back, result told to the PIM, pictures and categories | Plan only (0.1.0) |
| 5 | Stock | ERPNext to the store, one way; what may be sold, not the raw count | Not built |
| 6 | Prices and terms | Price lists, wholesale group prices, quantity discounts, B2BKing's behaviour kept | Not built |
| 7 | Orders | Store order to ERPNext Sales Order; every state handled; the accepted total never recalculated | Not built |
| 8 | Customers | Store customers and companies matched to ERPNext, with wholesale groups | Not built |
| 9 | Payments | Paystack references checked, nothing recorded twice, refunds | Not built |
| 10 | Delivery | Requests to the Delivery Engine; dispatch, tracking, proof of delivery back | Not built. Rule 2 says not to touch that plugin |
| 11 | Messages from the store | Received, checked as genuine, repeats dropped | Not built |
| 12 | The engine underneath | A lasting list of what goes out and what came in, every attempt logged, retries, a stop for a person, order kept | **Outgoing half released in 0.2.0 (14 Nov).** Incoming half not built |
| 13 | Reconciliation | Regular comparison of both sides, a list of differences with an owner | Not built |
| 14 | Monitoring | One screen of history, errors and alerts | The send list and its attempts can be read; no overview screen |
| 15 | Markets | Ghana, Nigeria, Togo, Benin, Côte d'Ivoire; a market is not a store or a currency | Not built. Recommended in the documents, not adopted by Frank |

Settled by Frank in the documents: two apps; this app does the sending, order import, availability, id records and reconciliation; three flows (catalogue out, stock and prices out, orders and payments in); several stores from the beginning; ERPNext is the authority for stock. Recommended only: the market model, Medusa and Shopify, the detailed lists of record types.

Order put to Frank on 14 Nov, as a recommendation. He said "Yes, start foundation", which is step 1 and nothing after it:

1. The engine underneath (job 12), with 13 and 14 started.
2. The store's ids (job 2).
3. The read-only audit of the staging store, once he names it.
4. One approved product to staging as a hidden draft, read back, with its picture (jobs 1 and 4).
5. Existing products brought in, a small batch first (job 3).
6. Stock out (job 5).
7. Orders, payments and customers in (jobs 7, 8, 9, 11).
8. Prices and wholesale terms (job 6).
9. Delivery (job 10).
10. Markets and other stores (job 15).

Rule 2 stays as written. The send list has no sender, no web client and no field for a key; `tests/test_bridge_app.py` fails if one appears.

## Engineering notes

- The four record types keep the names they had in the PIM (`PIM WooCommerce ...`), so a site's records stay in their tables. Their module is now Commerce Bridge. Renaming them is a separate, later step with a rename patch.
- Checked in the installed Frappe 16.52.0 (`frappe/model/sync.py`, `remove_orphan_doctypes`): a migrate deletes the list entry of a record type whose file is in no installed app, and says "Deleting the entry doesn't delete any data". Seen on `rehearsal.localhost`: tables and rows stayed, and installing this app registered the types again over them.
- The menu is Frappe's computed sidebar for the module (no Sidebar record is shipped). The apps-screen tile comes from `add_to_apps_screen`; its permission is `permissions.has_app_permission`.
- `ruff` sorts `cetech_pim` with third-party imports here (`pyproject.toml`, `known-third-party`).
- The tests use the PIM's helpers: `cetech_pim.tests.base.PIMTestCase` and `cetech_pim.tests.factories`.
- The send list (`sending/`, `docs/SEND_LIST.md`). Read in the installed Frappe 16.52.0 before building: `frappe/database/mariadb/database.py`, `is_deadlocked` counts MariaDB's "record has changed since last read" (1020) as a deadlock, so a second worker that reaches for a change another has just taken gets `QueryDeadlockError`; `frappe/core/doctype/scheduled_job_type/scheduled_job_type.py`, the "all" event runs every `scheduler_interval` seconds, 240 unless the site sets it; `frappe/www/login.py`, `_generate_temporary_login_link` makes the one-time sign-in link used for a browser look.
- A worker takes a change with one `update ... where status in (Waiting, Will Retry)` and commits before sending. Tried by breaking it on purpose: with the `where` taken out, the several-workers test still passed, because the database refuses the second writer; with the taking step removed altogether, both tests failed. So there are two guards, and the test notices when both are gone.
- The worker's functions take `commit=False` in tests, so a test stays inside its own transaction. Only `tests/test_send_list_at_the_same_moment.py` commits, and it deletes what it made.
- The new record types are named `Bridge ...`, not `PIM WooCommerce ...`: they are true of every kind of store. Their names are random references; the Change box says what a line is.

## Progress log

- 2026-11-13 (Claude Code on the laptop): Frank said "Yes, create the two repositories and start the store app", and repeated rule 11. Created both private repositories. Built items 1 to 3 on the branch, wrote 4 and 5. On the laptop: 58 Python tests here (31 + 27) and 312 in the PIM (274 + 38), 8 JS tests here and 97 in the PIM, Ruff clean in both. Seen in the browser on `pilot.localhost` as a throwaway PIM Manager login: a third tile, CETECH Commerce Bridge; the list of three profiles with a menu of the two record types; Publication > Capture plan for review on a profile opened the plan (`PIM-WPLAN-00009`, "Pack size: Half box (100 pieces) (CT-000011)"). The PIM's menu no longer names WooCommerce.
  - Not done: nothing released; nothing on the practice site; items 6 and 7.
  - Next: Frank's word on the read-only key and the package setting; then the release of cetech_pim 0.14.0 and this app's 0.1.0 together.
  - Pushed to both remotes: `main` with one starting commit (licence and ignore rules), and the work on `feat/0.1-woocommerce-plan` with draft pull request 1 on `origin`. Its GitHub check passed: lint and the JS tests. The Python job ended with the notice that `PIM_READ_KEY` is not set; it did not run the suite.
  - The other half, `cetech_pim` pull request 16, passed its GitHub check with the PIM installed alone (274 + 38 Python tests), so the PIM does not need this app.
- 2026-11-13 (Claude Code on the laptop): Frank said "Yes, create the key". One read-only key pair for each account, made in a temporary folder outside the project and deleted after use; no key is on the laptop or in any repository.
  - `janelove-tech`: the public half is a deploy key on `janelove-tech/cetech_pim`, read-only, named "cetech_commerce_bridge CI (read-only)" (fingerprint `SHA256:u43+A87YG9E1FofOXqJnO2NWY7WkU9VEVbKc+/75ero`); the private half is the secret `PIM_READ_KEY` on `janelove-tech/cetech_commerce_bridge`. To end this access: delete the deploy key.
  - The check on pull request 1 was run again (run 43457817112, second attempt) and for the first time did all of it: fresh install of Frappe, ERPNext, the PIM from `feat/0.14-bridge-split` and this app, then 31 + 27 Python tests, all passing. The workflow needed no correction.
  - `WB-DevWorld`: GitHub answered "Deploy keys are disabled for this repository". The secret that had been set there a moment earlier was deleted again, so nothing dangles; that key pair exists nowhere now. Frank asked how to switch deploy keys on: organisation Settings, Access, Member privileges, Deploy keys, Enabled, Save (organisation owners only; read in GitHub's documentation the same day). If he does, the second key is made the same way.
  - Next: the package setting for this repository; then the release of both apps together, on his word.
- 2026-11-13 (Claude Code on the laptop, about 17:00 UTC): Frank said "Yes release both... i have also activated deploy keys on WB DevWorld".
  - Second read-only key made for `WB-DevWorld` the same way as the first (deploy key on `WB-DevWorld/cetech_pim`, secret here), files deleted.
  - Before the release, on the branch: `dev/PIM_REF` set to `main`, `dev/image/BASE_IMAGE` set to the digest of the PIM's 0.14.0 image, changelog dated. The GitHub check passed on that commit against the PIM's released `main` (run 43468224383: 31 + 27, JS, lint).
  - Released: `main` on both remotes moved forward to `22d0725`, tag `v0.1.0` on both. Pull request 1 shows as merged.
  - Image (run 43469473993): `ghcr.io/wb-devworld/cetech-frappe-suite-pim:bridge-0.1.0-on-8c582e7a`, `ghcr.io/wb-devworld/cetech-frappe-suite-pim@sha256:99012f6e4887abf454b8448068b670481ca440ca5cab6424b3411fc37786d319`. One build warning from Docker was printed and not looked into; the build, the check and the publish all passed.
  - `dev/practice_site/`: `rehearse_on_copy.sh` and `upgrade_site.sh`, each the PIM's script with the install of this app added before the migrate. The rehearsal ran on a copy of the practice site: install exit 0, migrate 27 seconds, counts unchanged, all checks passed. Details and the Dokploy value: `cetech_pim/CLAUDE.md`, "0.14.0 release, with the store app's 0.1.0".
  - Not done: the site itself. Local commit on `main`, made after the release push, not pushed.
- 2026-11-13 (Claude Code on the laptop, 17:59 UTC): Frank said "Deployed, go on". `dev/practice_site/upgrade_site.sh 0.14.0 0.1.0 ...` ran on the practice site for the first time: both versions found in all six app containers, backup `20261113_175913` (copied to the laptop), install of this app exit 0, migrate 28 seconds exit 0, record counts unchanged, all checks passed. This app is the thirteenth installed app there. Read afterwards: the PIM finds the adapter through the hook; this app's screen file and logo are handed out. The site holds no profile and no plan yet. No screen was looked at on the live site.
  - Next slice: nothing is decided. Sending to a staging store waits for Frank to name one (D13). Local commit on `main`, not pushed.
  - Frank said "Yes, push both". This line went out in that push, so `main` on both remotes and the laptop hold the same commits. The release tag stays on the release commit; what came after it is records and site scripts.
- 2026-11-13 (Claude Code on the laptop, about 19:10 UTC): 0.1.1, on Frank's "Yes, release 0.14.1" for the PIM. No change to this app: `dev/image/BASE_IMAGE` now names the PIM's 0.14.1 image, the version is 0.1.1, and the changelog says so. Pull request 2; the GitHub check passed against `cetech_pim` `main` (run 43487437959: 31 + 27, JS, lint). `main` and tag `v0.1.1` on both remotes at `7c539a5`. Image (run 43488501779): `...:bridge-0.1.1-on-75d10fbe`, `ghcr.io/wb-devworld/cetech-frappe-suite-pim@sha256:73149d6ba55508b66a9a3115fc99d040ba6a2600b31ecb7f4433f6eba9a0b6e4`. Rehearsed on a copy of the practice site: nothing to install, migrate 32 seconds, counts unchanged, all checks passed. The site still runs 0.1.0. Details and the Dokploy value: `cetech_pim/CLAUDE.md`, "0.14.1 release, with the store app's 0.1.1".
  - This is the pattern from now on: a release of the PIM alone is followed by a release of this app that changes only the base and the version.
  - Local commit on `main`, made after the release push, not pushed.
- 2026-11-13 (Claude Code on the laptop, 19:13 UTC): Frank said "Deployed, go on". The practice site runs this app at 0.1.1 next to cetech_pim 0.14.1. `upgrade_site.sh` found the app already installed and installed nothing; backup `20261113_191351`, migrate 31 seconds, counts unchanged, all checks passed. Local commit on `main`, not pushed.
  - Frank said "Yes, push both". This line went out in that push, so `main` on both remotes and the laptop hold the same commits. The release tags stay on the release commits; what came after them is records and site scripts.
- 2026-11-14 (Claude Code on the laptop): on Frank's "Yes, run it", the first profiles and plans were made on the practice site through this app's screens, as Jeremy (PIM Manager), with the example products: `PIM-WOO-00001` and `-00002`, plans `PIM-WPLAN-00001` and `-00002`, no blockers. Nothing was sent. Found in this app, none fixed (numbers 15 to 18 in `../Claude outputs/saving_walk_2026-11-14/00_READ_ME_FIRST.md`): a new profile's Language starts at "English" and not at the catalogue's main language; a Series box with one choice; the Listing box offers listings of other products than the profile's; a profile is named by its code only, and the plan review names product, store, sales place and listings by code. The whole account: `cetech_pim/CLAUDE.md`, the entry of 13 and 14 Nov. Working tree only, not committed.
- 2026-11-14 (Claude Code on the laptop): Frank said "Yes, fix them". Built on branch `fix/0.1.2-saving-walk`; not released, not on the practice site.
  - 15: `install.ensure_locale_default` keeps a default on the profile's Language box, equal to PIM Settings' Primary Locale, as a Property Setter; run at install, at migrate and when PIM Settings is saved (a `doc_events` entry here; the PIM is not touched and does not know this app).
  - 16: `naming_series` hidden on the profile, value kept.
  - 17: `woocommerce_publication_profile.js` sets the queries: the Listing box by product, sales surface and language, the Sales Surface box by external instance. The server's rules in `woocommerce/profile.py` are unchanged.
  - 18: new read-only field `profile_title`, written in `validate` ("<product> on <sales surface>", the language added when it is not the main one), `title_field` and `show_title_field_in_link`; patch `v0_1.fill_profile_titles` for profiles made before, which keeps `modified`. A test holds that a captured plan stays current through it. The plan review puts a record's name before its code where the form already holds the name (`frappe.utils.get_link_title`); it asks the server nothing more.
  - Not done: listings on the plan review are still codes (the source row's `listing` is a Data field, so the form holds no name for it); the warning that names a specification by its code is part of the stored plan and was left.
  - Ran: 69 Python tests (42 + 27), 15 JS tests, Ruff clean. Seen in the browser on `pilot.localhost` as a throwaway PIM Manager: the three profiles carry names, a new profile starts at English (Ghana) with no Series box, the Listing box offers 8 of 13 listings for the product chosen, the plan review reads "4 x 70 Bronze Wood Screws (bronze_wood_screw_4x70)".
  - Next: the GitHub check; then the release next to cetech_pim 0.14.2, on Frank's word.
  - Pushed to both remotes as a work branch, with draft pull request 3 on `origin`, as D19 allows. Its GitHub check had started and not finished when this was written.
- 2026-11-14 (Claude Code on the laptop, a second session beside the one doing the 0.1.2 fixes): Frank asked what is left for this app to be complete "as per all the discussions in the source docs", was given the fifteen jobs above with a recommended order, and said "Yes, start foundation". Built the first slice of job 12, the send list, on `feat/0.2-send-list`.
  - What it is: `docs/SEND_LIST.md`. Two record types (`Bridge Outgoing Change`, `Bridge Send Attempt`), `cetech_commerce_bridge/sending/` (list a change, work the list, the contract for a sender), the page and list for a PIM Manager with four buttons, a scheduled round. No sender exists and none is registered, so nothing can be sent; `tests/test_bridge_app.py` fails if one appears. Nothing puts a change on the list yet.
  - Kept apart from the other session: a worktree at `../_worktrees/bridge-send-list`, and a container of its own, `cetech-bridge-sendlist`, on the laptop stack's network and sites volume, with the worktree mounted read-only over `apps/cetech_commerce_bridge` and a copy of `cetech_pim` `main` (0.14.1) over `apps/cetech_pim`. Its own site, `sendlist.localhost`; `test_site`, `pilot.localhost` and the other session's checkouts were not touched. For a browser look the same container serves that site on http://localhost:8093.
  - Frank asked "hope you using right version?". The branch was cut from `main` (0.1.1), the released version. The fixes that are to be 0.1.2 (`origin/fix/0.1.2-saving-walk` at `2ba7a31`) were then merged into it, so the send list is built on them. One clash, in the changelog, where both had written under Unreleased; both entries kept.
  - Ran on the final, combined code on `sendlist.localhost`: 109 Python tests here (82 + 27; 40 of them new for the send list), 24 JS tests (9 new), Ruff clean. Before the merge, on the same site: 98 here (71 + 27) and all 321 of the PIM (283 + 38) with this app installed. The PIM suite was not run again after the merge; the merge changed nothing in the PIM.
  - Tried by breaking it: see the engineering note on the two guards. Found while reading my own code and fixed with a test: a store that takes nothing could fill every round with its waiting changes and keep a live store's changes from their turn; such stores are now set aside whole.
  - Browser look as a throwaway PIM Manager login (one-time link, no password, disabled afterwards), with eleven example changes from `dev/laptop/send_list_look.py`: the list, a refused change, Try again now, Cancel this change with its note, It arrived with its dialog. Evidence and the three things the look found: `../Claude outputs/store_app_send_list_2026-11-14/00_READ_ME_FIRST.md`. Not seen on screen: It did not arrive; the list as an Editor.
  - Wording check done: the 65 new strings were listed with the PIM's `dev/wording/list_new_text.py`, pointed at this app's folder, and read against rule 12. Seven were changed (a message that named the wrong button, three that did not say what to do, a note that gave a code where words were wanted, "The store confirmed this change" on a change a person had settled, and four help lines added).
  - Not done: not released, not on the practice site. The other half of job 12 (messages coming in), jobs 13 and 14. A change is not sent the moment it is listed; it waits for the next round. The laptop site `sendlist.localhost`, its container and the worktree are left in place for the next slice.
  - Open with Frank: the name of the staging store and whether the read-only audit of it may run (steps 3 and 4 of the order wait for it); which step is next.
  - Pushed to both remotes as a work branch (`96995f5`), with draft pull request 4 on `origin`, as D19 allows. The second remote was pushed with that account's token for the one command, so the shared `gh` sign-in stayed on `janelove-tech` for the other session. GitHub's check had started and not finished when this was written.
- 2026-11-14 (Claude Code on the laptop, about 11:00 to 11:30 UTC): Frank said "Yes, release both". 0.1.2 is released next to cetech_pim 0.14.2. The practice site still runs 0.1.1.
  - Release commit `9b9b2ec`: `dev/image/BASE_IMAGE` names the PIM's 0.14.2 image (`sha256:c060ec54...`), version 0.1.2, changelog dated. On the laptop 69 Python tests (42 + 27), 15 JS tests, Ruff clean; its GitHub check passed against `cetech_pim` `main` at 0.14.2 (run 43588224570). `main` and tag `v0.1.2` on both remotes, moved forward without force; pull request 3 shows as merged; the check on `main` passed. The `gh` sign-in was not switched (a second session works in `_worktrees/bridge-send-list`): the pushes to `wbdevworld` used that account's token for the one command.
  - Image (run 43588767760): `...:bridge-0.1.2-on-c060ec54`, `ghcr.io/wb-devworld/cetech-frappe-suite-pim@sha256:92e7b273f9d7ef1042f548322bd96cf967106ad13c530b60fba05a94a4821ca3`.
  - Rehearsed on a copy of the practice site: nothing to install, migrate 32 seconds, counts unchanged, all checks passed, the patch for profile names among them. Details, the Dokploy value and what the rehearsal found about removing the example products: `cetech_pim/CLAUDE.md`, the entry of the same hour.
  - For the branch `feat/0.2-send-list` of the other session: `main` has moved by five commits; it will have to take `main` in before it is merged.
  - Local commit on `main`, made after the release push, not pushed.
- 2026-11-14 (Claude Code on the laptop, 11:28 UTC): Frank said "Deployed, go on". The practice site runs this app at 0.1.2 next to cetech_pim 0.14.2. `upgrade_site.sh` found the app installed and installed nothing; backup `20261114_112837`, migrate 32 seconds, counts unchanged, all checks passed, the patch for profile names among them. Read afterwards: the two profiles made in the saving walk carry their names and keep their dates, and both captured plans still read as current. Seen on screen as Jeremy, looking only: the plan review with names, a new profile form with no Series box and Language at English (Ghana). Details: `cetech_pim/CLAUDE.md`, the entry of the same minute. Local commit on `main`, not pushed.
- 2026-11-14, later (the same second session): Frank said "crosscheck merge conflict... and then next steps".
  - The cross-check. The join with the 0.1.2 fixes was right: their change as it sits in this branch and their change as they made it have the same fingerprint (`git patch-id`), and so has this branch's own change before and after the join; no conflict marker is left. What Frank saw on GitHub was something else: 0.1.2 had been released meanwhile (`main` at `9b9b2ec`, tag `v0.1.2`, next to cetech_pim 0.14.2), and its release commit had rewritten the changelog lines this branch had also touched, so pull request 4 read "conflicting". Released `main` was merged in; the one clash, the changelog, was settled by taking the released changelog word for word and putting this branch's entry under Unreleased (checked: taking the entry out again gives the released file exactly). The branch is now the released 0.1.2 plus this branch's own files and nothing else. Pull request 4 reads clean again, and GitHub's check passed on that commit against cetech_pim `main` (82 + 27, JS, lint).
  - The test container's copy of cetech_pim was changed from 0.14.1 to the tag `v0.14.2`, and `sendlist.localhost` migrated. On the released versions with the send list: 109 here (82 + 27) and all 331 of the PIM (293 + 38).
  - Next step, the store's ids (job 2, step 2 of the order), built on the same branch as a second slice: `sending/store_ids.py`. The PIM already had the table (`PIM External Entity Mapping`), the rules (one reference for a record, one record for a reference, per store) and a function that writes it (`cetech_pim.publication.identity.record_external_identity`); the WooCommerce plan already reads it. What was missing is the writing when a change arrives. A change can now name the PIM record it is about and the kind of record that is at the store; the sender is handed the reference the PIM holds; a reference the store names on Sent, or a Manager types with It arrived, is kept through the PIM's function. A reference that does not agree is never written over: the change stays Sent, shows "Sent, Reference Problem", and a PIM Manager settles it with Reference checked. This app keeps no table of its own for these, as the documents ask ("no two systems maintaining the same product-ID mapping"). Nothing in the PIM was changed.
  - Ran on the final code on `sendlist.localhost` (cetech_pim 0.14.2): 128 Python tests here (101 + 27; 19 new for the store's reference), 25 JS tests (1 new), Ruff clean. The PIM's suite was not run again after this slice; the slice changes nothing in the PIM and calls one of its functions.
  - Browser look as the throwaway PIM Manager login: a change with a reference problem, and Reference checked with a note. `../Claude outputs/store_app_send_list_2026-11-14/00_READ_ME_FIRST.md`, second part. Not seen on screen: the Reference Kept in the PIM tick on a change (read on the server instead).
  - Wording check done on the 20 new strings. One changed: a message that would have put raw error text on screen now says what to do, and the cause goes to the Error Log.
  - Not done: not released, not on the practice site. References for orders, customers, payments and deliveries; they are not PIM records and come with those steps. Nothing sends, so on a real site nothing fills the table yet.
  - Open with Frank: the staging store's name and the read-only audit (step 3); whether this foundation is released as 0.2.0 now or waits for more of it.
- 2026-11-14 (the second session, about 12:00 to 12:20 UTC): Frank said "Yes, release 0.2.0". 0.2.0 is released and its image is published. Nothing was done on the server. Evidence: `../Claude outputs/release_store_app_0.2.0_2026-11-14/00_READ_ME_FIRST.md`.
  - Before the release: the other session's two record commits on the laptop's `main` (`d4c986c`, `b158813`, not pushed) were merged into this branch, so that the released line stays one line; the one clash, at the end of this file, was settled by keeping every line of both in time order (checked: no line of either side is missing). The release therefore carried those two commits to both remotes. Then the version commit, `6e4d6d0`: version 0.2.0, the changelog section dated, the README's status.
  - Checked on `6e4d6d0`: GitHub's check passed (run 43592554811: 101 + 27 on a fresh install against cetech_pim `main`, JS, lint); on the laptop 128 Python tests (101 + 27), 25 JS tests, Ruff clean.
  - Released: `main` on both remotes moved forward from `9b9b2ec` to `6e4d6d0` without force; tag `v0.2.0` on both. Pull request 4 shows as merged. The second remote was pushed with that account's token for the one command.
  - The laptop's own `main` was not moved: it is checked out in the other session's folder (`../../cetech_commerce_bridge`, at `b158813`). It is behind the remotes by this release and can be moved forward without a merge (`git merge --ff-only origin/main`). That is for the other session to do in its own folder.
  - Image (run 43593329499, started by the tag): `ghcr.io/wb-devworld/cetech-frappe-suite-pim:bridge-0.2.0-on-c060ec54`, `ghcr.io/wb-devworld/cetech-frappe-suite-pim@sha256:871b4037d41eb46fcfaeac66ae95cb55bc15a893e89b50bdcb88e0c760e4ddf1`. Its own check passed: cetech_pim 0.14.2, cetech_commerce_bridge 0.2.0, thirteen apps, the other apps with the same checksum before and after. One Docker build warning was printed and not looked into, as for 0.1.0.
  - After the tag, on this branch (`ab78d7b`): `dev/practice_site/check_send_list.py`, and the rehearsal and upgrade scripts run it when the checks folder holds it. Tried on `sendlist.localhost`: all passed. Not tried on the server.
  - **Not done: everything on the server.** The first command to the server (a look, reading only) was refused by this session's permission check, "Unauthorized Access". It was not gone around. So: the image is not downloaded onto the server or compared there, no backup was made, and the upgrade is not rehearsed on a copy. The site runs 0.1.2 as before. The steps, in order, with the commands: the evidence file above.
  - Open with Frank: how the server steps are to be done (allow this session to connect, or have the other session do them, or he runs them); his Deploy only after a clean rehearsal; moving `main` forward to the commits made after the tag; the staging store's name and the read-only audit.
  - GitHub's check on `main` passed afterwards on both accounts (runs 43593318874 and 43593321328).
  - Asked who should do the backup and the rehearsal on the server, Frank answered "The other session". Written for it: `../Claude outputs/release_store_app_0.2.0_2026-11-14/01_HANDOVER_TO_THE_OTHER_SESSION.md` (the image, the three files to use from this worktree, the steps, what a clean rehearsal looks like). This session did not message the other session to ask for the server work: an action refused here is not passed to a peer; Frank gives that word in the other session himself.
  - The other session's part, when it reports: record here that the rehearsal ran and what it showed, before anything is said about a Deploy.
