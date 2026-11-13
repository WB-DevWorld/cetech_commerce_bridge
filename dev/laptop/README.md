# Laptop stack with both apps

This app has no stack of its own. It adds itself to the CETECH PIM laptop stack (`cetech_pim/dev/laptop/README.md`), so that the PIM stack stays usable by itself. Local only: nothing here points at the practice site or any store.

The two checkouts sit side by side in one folder: `cetech_pim/` and `cetech_commerce_bridge/`.

## Start

From the `cetech_pim` repository root:

```bash
docker compose --env-file <private>/stack.env -f dev/laptop/compose.yml -f ../cetech_commerce_bridge/dev/laptop/compose.bridge.yml up -d --build
```

This builds the PIM's laptop image first and then a second image on top of it, `cetech-pim-laptop-bridge`, in which this app is registered. The working tree of this repository is mounted read-only over `apps/cetech_commerce_bridge`, so Python and JS edits are live. After a Python edit, restart `backend` and `worker`.

The app is then in the bench. It is not on a site until it is installed there, once for each site:

```bash
docker exec cetech-pilot09-backend-1 bench --site test_site install-app cetech_commerce_bridge
```

## Run the tests

```bash
docker exec cetech-pilot09-backend-1 bench --site test_site run-tests --app cetech_commerce_bridge
```

```bash
node --test cetech_commerce_bridge/tests/js/*.js
```

Run the PIM's suite as well (`--app cetech_pim`): a change here must not break it, and a change there must not break this.

## After a change to a DocType or a patch

```bash
docker exec cetech-pilot09-backend-1 bench --site test_site migrate
```

## Going back to the PIM alone

Start the stack with the first compose file only. A site on which this app was installed will then not open, because its record of installed apps names an app the bench no longer holds. Use a site without it, or start the stack with both files again.

## What was tried on 13 November 2026

- `test_site`: the app installed next to the PIM; both suites pass.
- `pilot.localhost` (three profiles, nine captured plans from the walks): app installed, then migrate. All records kept, the newest plan still reads as current.
- `rehearsal.localhost` (three profiles, three plans): migrate first, then the app. All records kept.
