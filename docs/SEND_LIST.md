# The send list

Every change meant for a store goes onto one list first, and stays there until the store has confirmed it. This is the part of the store app that everything that sends will stand on: products, pictures, stock, prices, messages about an order.

**In this version nothing is sent.** The list, its rules and its screens exist. The part that talks to a store, a *sender*, does not: none is installed, so every change put on the list waits and says so. A test fails if a sender, a web client or a field for a key appears before the owner names a staging store (decision D13 in `cetech_pim/CLAUDE.md`). Nothing puts a change on the list yet either; the first one will be the sending of an approved product.

## What it promises

| Promise | How |
| --- | --- |
| A change is not lost | It is a saved record (`Bridge Outgoing Change`) before anything is tried |
| The same change is not listed twice | Asking twice for the same content, for the same thing at the same store, gives the same record back (the Repeat Guard) |
| A change is not sent twice by two workers | A worker takes a change in one statement and saves that before sending. Tried with six workers at once |
| Changes to one thing arrive in order | A later change to the same thing waits until the earlier one has finished |
| Old news never overwrites new | A newer change takes the place of older ones that have not gone out. An older one that turns up late is marked Replaced and never goes |
| A failure is tried again, not for ever | After a failed attempt it waits 1, 5, 15, 60, then 240 minutes. After five failed attempts it stops and needs a person |
| Nothing is sent twice on a guess | When it is not known whether the store received a change, it becomes Not Confirmed and waits for a person to look at the store |
| Every attempt leaves a record | One `Bridge Send Attempt` for each attempt: when, how long, what came of it. Never changed, never deleted |
| No key or password is kept | A change that carries a credential is refused. An error text that looks like one is not stored |

## The stages of a change

| Status | Meaning | What a PIM Manager can do |
| --- | --- | --- |
| Waiting | Not sent yet. Held Because says why, when something holds it | Cancel this change |
| Sending | On its way at this moment | Nothing; load the page again |
| Sent | It reached the store: the store confirmed it, or a PIM Manager looked and said so | Nothing |
| Will Retry | The last attempt failed; the next is made after the time shown | Try again now, Cancel this change |
| Needs Attention | It failed as often as allowed, or the store refused it | Try again now, Cancel this change |
| Not Confirmed | Sent, but the store's answer did not come back | Look at the store, then It arrived or It did not arrive |
| Replaced | A newer change to the same thing took its place. Not sent | Nothing |
| Cancelled | A PIM Manager stopped it. Not sent | Nothing |

What can hold a waiting change:

| Held Because | What ends it |
| --- | --- |
| No Sender Installed | A later version of this app that can talk to that kind of store |
| Store Switched Off | Enabled ticked on the store's External Instance and on its External System |
| Store Not Live | Outbound Mode set to Live on the store's External Instance. Disabled and Dry Run both hold |
| An Earlier Change Is Not Finished | The earlier change to the same thing is sent, cancelled or settled |

A change held for a store that is not live is not thrown away. It goes out when the store is set to Live. A PIM Manager who does not want that cancels it first.

## Who sees it

PIM Manager and System Manager may read the list and the attempts, and use the buttons. Nobody may create, change or delete a line by hand. PIM Editor, Reviewer and Viewer do not see the list.

## For whoever builds on it

Code: `cetech_commerce_bridge/sending/`.

Put a change on the list:

```python
from cetech_commerce_bridge.sending.outbox import enqueue_change

enqueue_change(
	external_instance="example_store",       # the PIM External Instance
	operation="catalogue.product.save",      # the kind of change: dotted, lower-case
	business_key="product:PIM-PM-00012",     # the one thing at the store it is about
	payload={...},                           # what to send; never a key or password
	title="Azar Vinyl Matt Emulsion Paint",  # what a person reads in the list
	revision=7,                              # higher is newer; leave out if there is none
)
```

Use `replaces_older=False` for changes that must each arrive, such as a message about an order. They are sent one after another and none is replaced.

Write a sender, in the folder of its kind of store:

```python
from cetech_commerce_bridge.sending.senders import SendResult

class Sender:
	def send(self, change: dict) -> SendResult:
		...
```

and register it in `hooks.py` under `commerce_bridge_senders`, keyed by the System Code of the store's PIM External System. `sending/senders.py` says when to answer Sent, Failed, Refused or Not Confirmed. A sender writes nothing to the database; the worker records the result. Registering the first sender is the step that needs the owner's word and a named staging store, and the guard in `tests/test_bridge_app.py` has to be changed with it, on purpose.

The worker (`sending/worker.py`, `process_due`) runs from the scheduler every few minutes. A site without a running scheduler works the list only when `process_due` is called.

## Not built yet

- A sender for any store, and anything that puts a change on the list.
- The other direction: messages that come in from a store.
- The regular comparison of both sides, and one screen of everything that needs attention.
- Telling the PIM what became of a product's change (its Sync Log).
- Sending a change at once when it is listed; today it waits for the next round.
