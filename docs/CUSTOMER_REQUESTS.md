# A customer asks for something we do not have

Asked for by Frank on 26 December 2026 (the retail workflow, sections 2 and 19: "a customer requests a
product that is unavailable"). Built in the store app; unreleased. Code: `customer_requests.py`, the
record type **Bridge Customer Request**, the report **What Customers Asked For**. Tests:
`test_customer_requests` and `tests/js/test_bridge_customer_request.js`.

ERPNext's own **Material Request** stays the buying document. The store app keeps only who asked, for
what, and which Material Request their goods are on. It is no second buying list.

## For staff

### Write the request down

A customer asks at the shop, by phone or by message for goods you cannot give them: ours but out of
stock, or something we have never sold.

1. On **Orders and Shops** (the tile CETECH Commerce Bridge), press **A customer asks for something we
   do not have**. Or type **Bridge Customer Request** in the search bar and choose New.
2. Fill in **Customer's Name** and a **Phone** or an **Email**: without one of the two nobody can tell
   them when the goods are here.
3. **Item**: choose it when we sell the product already. For a product that is new to us, leave Item
   empty and write **What the Customer Asked For** in their own words: what it is, the make, the size,
   the colour.
4. **How Many**, and a **Unit** only when the customer counts in another one than the Item's own (boxes
   and not pieces).
5. **Company** (the business that would sell it) and **Shop or Store** (where the customer wants it).
6. Optional: **Buying** (for themselves, in bulk, for a business), **Needed By**, **Town**, a **Note**.
7. Save.

Once an Item and a company are chosen, the form says where the Item is free to sell ("Free to sell: 3 at
Stores, 0 at Front Shop") and what customers already wait for. If it is at another of your shops, you
can say so to the customer at once, or choose that shop.

### What happens when you save

| The request says | What it means | What to do |
| --- | --- | --- |
| **In stock, tell the customer** | The shop or store you chose holds enough that nobody else waits for. No Material Request was made | Tell the customer, then press **Customer Told** |
| **On a Material Request** | The goods were put on the company's **draft** Material Request, or they are already asked for or on order. The request's activity, at the foot of the form, says which | Nothing. A buyer checks the draft and submits it |
| **Waits for the product to be added** | No Item was chosen: ERPNext cannot ask for a product it does not know | Add the product (the form links to the PIM's page for it). Then choose its **Item** on the request and save: it goes on a Material Request by itself |
| **Arrived, tell the customer** | The goods came into the shop or store the customer wants them at | Tell the customer, then press **Customer Told** |
| **Customer told** | Somebody told them; the form says who and when | Nothing. The sale is made as any other |
| **Closed without goods** | Closed with a reason | Nothing |
| **New** | Written down, and not on any list yet. ERPNext refused its Material Request, or the draft was deleted. The activity says why | Put right what it says, then save the request again; or close it |

**Customers to tell** shows on Orders and Shops once the goods of a request are here, with the count of
those you may see. Press it for the list. Whoever wrote the request down also gets a note under the bell when its goods
arrive.

**Close Without Goods** (the customer no longer wants it, or the goods will not come) asks why. What the
request added is taken off the draft Material Request. A Material Request that is already submitted is
never changed: the message says so, and you tell the buyer.

Once a request is on a Material Request, its Item, How Many, Unit, Company and Shop or Store cannot be
changed. Close it and write a new one.

### The rules, exactly

1. **In stock already.** Counted in the chosen shop or store only: what ERPNext says is on hand, less what
   Sales Orders hold, less what stands ready for customers who asked before and have not been told yet.
   Where that covers the request, it stands as "In stock, tell the customer" and no Material Request is
   made. Goods in another warehouse do not count: the form shows them, and a person decides.
2. **A known product that is not in stock.**
   - *One draft for each company.* The request joins the one draft Material Request (type Purchase) of
     its company that collects customers' requests: one row for each Item and warehouse, counted in the
     Item's own unit. The row's **Required By** day is the earliest day a customer named, or else
     ERPNext's own default (the Item's lead time from today).
   - *Nothing is asked for twice.* Only what is not covered is added: what all waiting requests for that
     Item and company need, less what the draft already holds, less what ERPNext says is asked for or on
     order in that company's warehouses. A request never adds more than its own pieces. Where nothing is
     left to add, the request says "Covered by what is already asked for or on order" and names the
     Material Request or Purchase Order where it finds one.
   - *The draft stays a draft.* A buyer checks it and submits it, then buys in whatever way suits: a
     Request for Quotation, a Purchase Order, or the market. Once it is submitted, the next request
     starts a new draft. A buyer may add rows of his own to the draft, and may delete it: its requests
     then stand as New again and say why.
3. **A product that is new to us.** Without an Item the request only waits, and nothing is asked for.
   Once somebody chooses its Item and saves, rules 1 and 2 apply.
4. **Arrival.** When goods are received into a warehouse, the requests that wait for that Item at that
   warehouse are marked within about a minute: the oldest first, as far as the free pieces reach. A
   request is marked only when all its pieces are there; one that asks for more is passed over, and a
   later, smaller one may be marked. Goods in another warehouse, such as goods received and still to be
   checked, do not count until they are moved. Once an hour every waiting request is looked at again.

### For whoever buys

- The draft is in ERPNext under **Material Request**, as a draft of type Purchase. Its activity names
  each customer request that added to it, by its number, never by the customer's name.
- The report **What Customers Asked For** (type its name in the search bar) adds the requests up: one
  line for each Item, and one for each thing asked for that we do not have yet, with how many customers
  asked, how many pieces, at which shops, how many still wait and how many only wait to be told.
- If you take goods off the draft, or cancel a submitted Material Request or its order, the requests that
  leaned on it are not asked for again by themselves. Close them, or tell whoever wrote them down.

### Who may do what

Sales User, Stock User, Purchase User and their managers write requests down, read them and press the
buttons. Only the managers (and a System Manager) delete one. Somebody kept to one company in ERPNext
(a User Permission on Company) sees and writes that company's requests only, and is shown that
company's stock only.

Sales staff have the tile and **Orders and Shops**. Stock and buying staff reach the list and the report
through the search bar: **Bridge Customer Request** and **What Customers Asked For**.

## What is not done

- **No message to the customer.** No email and no SMS: a person tells them. The note under the bell is for
  staff.
- **No payment before the goods.** A request is not an order: nothing is charged, and no Sales Order is
  made.
- **No goods held back.** What stands ready for a customer who has not been told yet is not promised to
  the next one who asks. Once the customer is told, nothing holds the goods: sell them as usual. To keep
  goods for somebody, make a Sales Order, which ERPNext holds stock for.
- **No request by itself.** Stock that runs out makes no request here. ERPNext's own reorder levels do
  that, and what they ask for counts as "already asked for".
- **A customer's details are not erased from requests by the Erase button yet** (`docs/PERSONAL_DATA.md`).
  A manager deletes the customer's requests by hand.

## The online door, for a shop's team

A shop sends what a customer asked for and could not get. Off until a System Manager ticks **Receive
Customer Requests from This Store** on the shop's Store Connection (tab Orders, What Customers Ask For)
and fills **The Shop's Login for Customer Requests**. Give that login one role only, **Customer Request
Sender** (made by `bench migrate`), which may read nothing. Its API key goes to the shop's team
privately, never in a repository. Each shop has its own login: one that already sends another shop's
requests is refused when the connection is saved.

The company and the shop or store are never taken from the message. They are the Store Connection's
**Company for Orders** and **Warehouse for Order Lines**, or its market's. A Medusa shop's orders take
their company from the sales channel, so for requests fill in the two on its connection, or give it a
market. A shop that sells for several companies sends all its requests to that one company.

### Send a request

`POST /api/method/cetech_commerce_bridge.customer_requests.receive`, with the login's API key and a
JSON body:

| Field | |
|---|---|
| `request_id` | required, the shop's own number for this request: letters, digits and `_ . : -`, at most 100. Sent again, it answers the same and makes nothing new |
| `customer_name` | required |
| `phone`, `email` | at least one of the two |
| `sku` | the product's code at the shop, when the customer asked for one of ours. Matched to an ERPNext Item as a line of that shop's orders is matched |
| `asked_for` | the customer's own words, up to 1,000 characters. Required when there is no `sku` |
| `quantity` | required, a number above 0, at most 100,000 |
| `buying_as` | `retail`, `bulk` or `business`; left out, it is `retail` |
| `needed_by` | a day, written like `2027-01-31`; may be left out. A day that has passed is left out too |
| `town` | may be left out |

Every text is at most 140 characters, except `asked_for`.

```json
{
  "request_id": "ask_0001",
  "customer_name": "Ama Mensah",
  "phone": "0200000000",
  "sku": "HAMMER-16OZ",
  "asked_for": "",
  "quantity": 2,
  "buying_as": "retail",
  "needed_by": "2027-01-31",
  "town": "Kumasi"
}
```

Answer: `{"message": {"received": true, "reference": "ASK-00012"}}`.

- A `sku` ERPNext has no Item for is kept in the note, and the request waits for its product.
- A `sku` that is a pack at a Medusa shop is counted in single pieces.
- A missing or wrong field answers 417 with the field named. A login without the role, or a shop whose
  switch is off, answers 403. A `request_id` another shop has used answers 417.

### Ask where a request stands

`GET /api/method/cetech_commerce_bridge.customer_requests.status?request_id=ask_0001`, with the same
login. Answer: `{"message": {"status": "on_order"}}`, and nothing else: no names and no stock figures.

| `status` | |
|---|---|
| `waiting` | written down; its product is not known yet, or it is not on a list yet |
| `in_stock` | the goods are at the shop or store; staff will tell the customer |
| `on_order` | the goods are asked for or on order |
| `arrived` | the goods came in; staff will tell the customer |
| `told` | staff told the customer |
| `closed` | closed without goods |

A number this shop did not send answers 404, whether or not another shop sent it.

Nothing is sent to the shop: it asks when it wants to know.

## For whoever looks after the system

- **Which Material Requests are ours** is read from the requests: a request holds the Material Request
  it was put on, as a Store Order holds its Sales Order. No box is added to ERPNext's Material Request.
  A buyer's own Material Request or Purchase Order that covers a request is named as text only, so it
  can be changed and deleted as before.
- **The draft is the store app's own.** It is saved as the store app, not as the person at the screen:
  ERPNext fills a Material Request's lines only for a login that may read Items, which the shop's login
  at the door may not, and a Sales Manager alone may not either.
- **Arrival costs a stock posting one note.** A Stock Ledger Entry of goods coming in notes its Item and
  warehouse; the round of every minute (`look_at_arrivals`) does the work, and the hourly round
  (`look_at_all_waiting`) finds what a lost note missed.
- **Upgrading:** `bench migrate`: one record type, one report, one role and two boxes on the Store
  Connection, one unticked and one empty. No patch, and no existing record changes.
