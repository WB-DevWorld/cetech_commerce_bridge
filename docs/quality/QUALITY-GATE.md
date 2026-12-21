# Quality gate

Answer this before a pull request counts as complete (standard: `STANDARD.md`). The same gate is in `cetech_pim` and `cetech_commerce_bridge`.

## How to answer

Each question gets exactly one state, in the pull request's "Quality gate" section:

- `[verified]`: checked, with the evidence on the same line (test name, role and screen looked at, or a staging run).
- `[failed]`: checked and not met. Say why, and add or update an EA finding.
- `[unverified]`: not checked. This is an honest answer, never a failure of the author.
- `[n/a]`: the question does not apply. Say why in a few words.

An item nobody checked stays `[unverified]`. A ticked box without evidence counts as unverified. An automated check (lint, an accessibility tool) is evidence for its own scope only.

## The ten questions

1. **Job:** whose task does this change, and is that task now shorter or clearer, not longer?
2. **States:** are empty, loading, partial, pending, refused, failed and expired states handled where they can happen?
3. **Honest status:** does every message or status claim only what the owning system has confirmed?
4. **Words:** does the on-screen text follow the wording rules (`docs/WORDING.md` in cetech_pim) (staff words, what to do next, no function names, plurals right)?
5. **Roles:** was it looked at, or tested, as each role that uses it (not only Administrator), and do server rules hold without the UI?
6. **Journey and handover:** if it crosses apps or a store, are the six handover facts in `STANDARD.md` clear, and does the receiving side show the right result?
7. **Recovery:** can a second person find and finish or undo a failed or interrupted run from ordinary records?
8. **Access:** keyboard, focus, labels and contrast in our own pages and scripts (manual check where it matters)?
9. **Cost:** queries bounded, no new work on every save or every minute without need, and timing measured if it touches a busy path?
10. **Experience overall:** does the product feel at least as coherent as before? Anything removed that should be?

## What the workflow does

`.github/workflows/quality-gate.yml` reads the section on every pull request and writes a summary: how many questions are verified, failed, unverified, n/a or missing. **It never fails the check**, so auto-merge is not held up. A `[failed]` answer should come with an EA finding. Whether the gate may block a merge later is Frank's decision.
