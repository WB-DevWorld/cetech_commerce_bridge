# Signed order webhooks from Medusa

What the store app takes from a Medusa store, and how to turn it on. Written 18 Dec 2026. The
sending side is the CETECH Medusa team's: CETECH_Medusa PR 4, `src/lib/bridge-webhook.ts` and
`docs/handover/MEDUSA-FOR-THE-BRIDGE.md` section 2. That document is the contract; this receiver
(`medusa/receiver.py`) takes exactly what it describes.

## Where Medusa sends

```
POST https://<ERPNext site>/api/method/cetech_commerce_bridge.receiving.door.receive?store=<External Instance>
```

This is `BRIDGE_WEBHOOK_URL` in Medusa's environment. The exact address is shown on the store's
connection (Store Connection, Messages from the Store, Delivery URL for the Store's Webhooks).

## What is checked

| Header | Used for |
|---|---|
| `X-Medusa-Timestamp` | Whole seconds since 1970, UTC. More than five minutes from this site's clock: turned away. |
| `X-Medusa-Signature` | base64 of HMAC-SHA256(secret, `<timestamp>.<raw body>`), compared in constant time. |
| `X-Medusa-Topic`, `X-Medusa-Event-Id` | Not trusted: they are not signed. The topic and event id are read from the signed body. |

The body's `id` (a UUID, the same on each of Medusa's three tries) is the message's number on the
incoming list, so a message sent again is kept once. Of the body, only `topic` and `order.id` are
read: the handler (`medusa/order_messages.py`) reads the order itself from Medusa with the
store's key (`GET /admin/orders/{id}`), so a message that comes late, twice or out of order
changes nothing that reading the order would not.

Topics kept, each as `medusa.<topic>`: `order.placed`, `order.canceled`, `order.completed`,
`order.archived`, `order.fulfillment_created`, `order.fulfillment_canceled`, `payment.captured`,
`payment.refunded`. Any other is answered 200 and not kept.

## Answers

| Answer | When |
|---|---|
| 200 | Genuine, kept (or already kept). Usually dealt with within a minute or two by the incoming list. |
| 401 | Not taken, and nothing kept. The answer is the same for every reason: no such store, the store is switched off, no secret typed on its connection, the signature does not match, or the time is too far off. |
| 413 | Larger than 1 MB. |

## What happens to the order

What **Bring in orders** and the hourly reading do (`docs/MEDUSA.md`): one Store Order per company,
and with **Read Orders Every Hour** ticked, each paid part placed since it was ticked becomes a
draft Sales Order at once. Only orders placed on or after **Only Orders Placed From** are kept.
Nothing is written to Medusa. The hourly reading goes on and catches anything a message missed.

## Turning it on

1. A row in CETECH-ERPNext `docs/CONNECTIONS.md`.
2. A System Manager types `BRIDGE_WEBHOOK_SECRET` (the same 32 characters or more as at Medusa) in
   **Secret of the Store's Webhooks** on the Medusa store's connection, and saves. Until then
   every message is turned away and nothing is kept.
3. The Medusa team sets `BRIDGE_WEBHOOK_URL` to the address above.
