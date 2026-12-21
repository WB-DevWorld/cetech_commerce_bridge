# CETECH product experience and quality standard

Adopted 21 Dec 2026 on Frank's word ("go", 21 Dec 19:03), as the CETECH project standard under Chameleon. The same text is in `cetech_pim` and `cetech_commerce_bridge` (`docs/quality/STANDARD.md`); change both together.

## Where it sits

Chameleon is Frank's quality standard for all his products. Its order of authority is: the Chameleon Constitution v1.0 (approved 30 Nov 2026), then the mandatory requirements, then **this project standard**, then implementation decisions. This standard never waives a Constitution rule, and it does not give CETECH another product's look. The Chameleon source files stay private, on Frank's machine. This file quotes only what CETECH needs.

It adds to the rules already here. The PIM's wording rules (`docs/WORDING.md` in cetech_pim) and decisions (`docs/DECISIONS.md` in cetech_pim), the Bridge's jobs (`docs/JOBS.md` in cetech_commerce_bridge) and the safety boundaries in the tests still apply.

## The standard

Every screen, message, workflow, integration and report of the CETECH apps must help the person do the real job, correctly, with the least effort, and must never tell them something the system has not confirmed. New features must not make the overall experience worse. A change is not complete just because it works technically: it is complete when the gate (`QUALITY-GATE.md`) has been answered honestly.

What that means here:

1. **Honest status.** Show only what the owning system has confirmed. Keep these apart: received, being worked on, confirmed, and failed. For example, a draft Sales Order is not a confirmed order. A send that the store accepted has not yet been checked in the store. "Ready for collection" means the goods are set aside. (Constitution rule 2; requirement CT-03.)
2. **Every state designed.** Each screen covers empty, loading, partial, pending, refused, failed, offline and expired states, not only the success case. (CX-05.)
3. **The whole journey.** Judge a change by the person's whole task, across apps. For example: from PIM draft to product visible in the shop, from shop order to delivered, from till sale to partial return. Every handover between systems names six things: who started it, who received it, who may confirm it, what the customer currently believes, who owns the fix if it fails, and how it is checked afterwards.
4. **Words staff use.** These are the PIM wording rules, which apply to both apps. A message says what is wrong and what to do next. No function names appear on screen. (CX-07.)
5. **Rules held by the server.** Permissions, money, tax and stock rules are enforced in Python, never only by hiding a button. (CA-01, CT-01.)
6. **Adaptable, not identical.** A cashier, an editor and a manager each get the shortest path for their own job. Power-user depth is still there for those allowed it. Every role is tested as itself, never only as Administrator. (P04, CX-02, CA-03.)
7. **Accessible.** The target is WCAG 2.2 AA where our own pages and scripts allow it. ERPNext Desk is upstream, so our forms and scripts must not make it worse. An automated score is not proof: it needs a check by a person. (CX-09.)
8. **Fast and frugal.** Measure the time a staff task takes, and the server work behind it, before and after a change. There are no unbounded queries and no hidden heavy loops on save. (CE-01, CE-04, CE-10.)
9. **Recoverable.** A failed send, an interrupted import or a half-made document can be found, understood and finished or undone by a second person, using ordinary records. (P15, CE-07.)
10. **Configure before custom.** Use ERPNext's own features and settings first. Build only what the business needs and upstream does not give. Never patch upstream. (Constitution rule 8.)

## The three permanent practices

| Practice | Where |
| --- | --- |
| Design and wording reference | The wording rules (`docs/WORDING.md` in cetech_pim) and the staff guides of each app. The look is ERPNext Desk's, so no separate design system is kept. |
| Living experience audit | `docs/quality/EXPERIENCE-AUDIT.md`: findings EA-xxx, severity S1 (stops the job or misleads about money or stock) to S4 (polish), with evidence and status. |
| Quality gate | `docs/quality/QUALITY-GATE.md` and the "Quality gate" section of the pull request template. The `Quality gate` workflow reads it and reports. It does not block a merge. Frank, 21 Dec 2026: keep it report-only for a month, then decide (about 21 Jan 2027) whether it may block. |

## Four kinds of evidence, never merged

- **Adopted:** the rule exists.
- **Implemented:** the code is in.
- **Tested:** it was checked on a bench or on staging, by role, with the date and version written down.
- **Accepted:** a real staff member or customer did the task unaided on staging or production.

A finding is closed only at the level its claim needs.
