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
