# Signed order webhooks from Medusa: the contract

For the CETECH Medusa team (repository `WB-DevWorld/CETECH_Medusa`), who send them, and for whoever
turns them on in the store app. Written 18 Dec 2026; the store app takes them from its next release after 0.14.2.

Medusa has no outgoing webhooks of its own. The Medusa team sends them from a subscriber, in the
[Standard Webhooks](https://www.standardwebhooks.com) form: the `standardwebhooks` npm package
signs them exactly as the store app checks them.

## Where

```
POST https://<ERPNext site>/api/method/cetech_commerce_bridge.receiving.door.receive?store=<External Instance>
```

The exact address is shown on the store's connection (Store Connection, Messages from the Store,
Delivery URL for the Store's Webhooks).

## What one message looks like

Headers:

| Header | Value |
|---|---|
| `content-type` | `application/json` |
| `webhook-id` | The message's own number, such as `msg_01J...`. Letters, digits, `_ . : -`, at most 120. **The same number when the same message is sent again**: that is how a repeat is known. |
| `webhook-timestamp` | When it was signed: whole seconds since 1970, UTC. More than five minutes from the store app's clock, it is turned away. |
| `webhook-signature` | `v1,<base64 of HMAC-SHA256(key, "<webhook-id>.<webhook-timestamp>.<body>")>`. Several may be given, separated by spaces (while a secret is changed); one match is enough. |

Body, as signed (the exact bytes sent):

```json
{"type": "order.placed", "timestamp": "2026-12-18T09:00:00.000Z", "data": {"id": "order_01J..."}}
```

- `type`: one of `order.placed`, `order.updated`, `order.canceled`, `order.completed`,
  `order.archived` (Medusa's own event names). Any other type is answered 200 and not kept.
- `data.id`: the Medusa order's id (`order_...`). Nothing else in the body is read: the store app
  reads the order itself, as it is at that moment, through the admin API with its own key
  (`GET /admin/orders/{id}`). So the body never needs the customer's details, and a message that
  arrives late or twice does no harm.

The key: the secret is made once, as `whsec_` followed by base64 of at least 24 random bytes
(`standardwebhooks` makes one). The HMAC key is the decoded bytes. A secret typed without
`whsec_` is used as typed. A System Manager types the same secret on the store's connection, in
**Secret of the Store's Webhooks**; it is never sent anywhere.

## What the store app answers

| Answer | When | What Medusa should do |
|---|---|---|
| 200 `Kept.` | Genuine. Kept on the incoming list (or already kept), dealt with within a minute. | Nothing more. |
| 401 | No secret typed on the connection, the signature does not match, or the time is too far off. Nothing is kept. | Do not retry with the same signature; check the secret and the clock. |
| 404 | No such store, the store is switched off, or nothing here takes its messages. | Do not retry. |
| 413 | The body is over 1 MB. | Never happens with the body above. |
| 429 / 5xx | Too many at once, or the site is down. | Retry later, with the **same** `webhook-id` and a fresh timestamp and signature. |

## What the store app does with an order

Exactly what **Bring in orders** and the hourly reading do (`docs/MEDUSA.md`): the order is split
into one Store Order per company, and, when **Read Orders Every Hour** is ticked, each paid part
placed since it was ticked becomes a draft Sales Order straight away. Only orders placed on or
after **Only Orders Placed From** are kept. Nothing is ever written to Medusa from a message.

The hourly reading goes on as before and catches anything a webhook missed.

## Turning it on

1. The Medusa team sends to the address above, from staging first.
2. A System Manager types the secret on the store's connection and saves. Until then every
   message is turned away (401) and nothing is kept.
3. A row for it in CETECH-ERPNext `docs/CONNECTIONS.md`.
