# A customer asks for something we do not have

Asked for by Frank on 26 December 2026 (the retail workflow, sections 2 and 19: "a customer requests a
product that is unavailable"). Built in the store app; unreleased. Code: `customer_requests.py`, the
record type **Bridge Customer Request**, the report **What Customers Asked For**. Tests:
`test_customer_requests`, `test_customer_request_lines` and `tests/js/test_bridge_customer_request.js`.

The second part followed the same day (decision D75), after two shop teams wrote how they will use the
door (CETECH-ERPNext issues 202 and 206): a shop adds equal wishes up into one line, sends no name and no
contact, and tells its own customers. That is "A line an online shop sends for its own customers" below,
and the door's contract under "The online door, for a shop's team".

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
7. Save. The request's own page opens (below) and says what happens next.

Once an Item and a company are chosen, the form says where the Item is free to sell ("Free to sell: 3 at
Stores, 0 at Front Shop") and what customers already wait for. Goods that came and still have to be
checked, or are on the road, are named apart: nobody can sell them yet. If it is at another of your shops,
offer the customer that shop, or save and press **Have them brought from ...** on the request's page.

### What happens when you save

| The request says | What it means | What to do |
| --- | --- | --- |
| **In stock, tell the customer** | The shop or store you chose holds enough that nobody else waits for. No Material Request was made | Tell the customer, then press **Customer Told** |
| **On a Material Request** | The goods were put on the company's **draft** Material Request, or they are already asked for or on order. The request's activity, at the foot of the form, says which | Nothing. A buyer checks the draft and submits it |
| **Waits for the product to be added** | No Item was chosen: ERPNext cannot ask for a product it does not know | Nothing. Whoever adds products finds the customer's words on their page **My Work** in the PIM and adds it, and the request then goes on by itself ("A product that is new to us", below). Do we sell it after all? Press **We sell it already: choose its Item** |
| **Arrived, tell the customer** | The goods came into the shop or store the customer wants them at | Tell the customer, then press **Customer Told** |
| **In stock, the shop tells its customers** or **Arrived, the shop tells its customers** | The goods are here for a line an online shop sent for its own customers (below) | Nothing: nobody here has to ring anyone. The shop tells its customers and says so |
| **Customer told** | Somebody told them; the form says who and when | Nothing. The sale is made as any other |
| **Closed without goods** | Closed with a reason | Nothing |
| **New** | Written down, and not on any list yet. ERPNext refused its Material Request, or the draft was deleted. The activity says why | Put right what it says, then save the request again; or close it |

### A product that is new to us

You write down what the customer said, and save. Then it goes from one person to the next, and nobody
has to pass it on:

1. **Whoever adds products** finds "Customers asked for these: add the product" on **My Work** in the PIM,
   with the customers' own words, how many want it and by when, and no customer's name. Everybody who
   asked in the same words is one line. They look first whether the PIM has it under another name, and
   otherwise add it with its name and its kind. The goods need not be here.
2. **The product gets its stock item** at Step 2, which the PIM asks for first while customers wait.
3. **The request takes that Item by itself**, within a few minutes at the most, and is checked against
   stock: it says In stock, or goes on the draft Material Request. In a hurry, press **Go on with it** on
   the request's page.
4. **Does the product come in versions**, such as colours or sizes? Then the request says **Choose the
   version the customer wants**, on the page of sales and buying staff and of whoever wrote it down. Only
   the customer can say which one they want, so ring them if their words do not say it.
5. **When the goods come**, the same product opens at Step 1 for its photos.

The request's page names the product as soon as there is one. If it is not what the customer meant,
press **It is another product**: the request waits again and is back on the page of whoever adds products.

**Customers to tell** shows on Orders and Shops once the goods of a request are here, with a row for
each of those you may see. Press a row for the request's page. Whoever wrote the request down also gets
a note under the bell when its goods arrive.

**Sold before anybody rang.** Once a request's goods have come, nothing keeps them for that customer: a
till may sell them. Where fewer are free in the shop or store than the customer asked for, the row and
the page say **Look before you ring**, how many are left, and offer **Ask for the goods again** beside
**Customer Told** (`customer_requests.ready_and_gone`, `guided/requests._sold_since`). ERPNext's count is
read each time the page is opened; no status is written, and goods that come back free end it.

**Close Without Goods** (the customer no longer wants it, or the goods will not come) asks why. What the
request added is taken off the draft Material Request. A Material Request that is already submitted is
never changed: the message says so, and you tell the buyer. Its pieces no longer count as on the way
for the next customer who asks (rule 5 below).

Once a request is on a Material Request, its Item, How Many, Unit, Company and Shop or Store cannot be
changed. Close it and write a new one.

### From the request to the goods, guided

Asked for by Frank on 26 December 2026 (the staff workflow, "From customer demand to check-in"): nobody
should have to search, guess or go back to find the next thing to do. Code: `guided/requests.py`, which
holds no rule (rules 1 to 11 stay in `customer_requests.py`), `public/js/store_guided_requests.js`,
`public/js/store_guided_requests_form.js` (the banner on ERPNext's forms) and
`public/css/store_guided.css`. Tests: `test_guided_requests` and
`tests/js/test_store_guided_requests.js`.

**One place decides what is next.** For a request, `guided.requests.next_task` says the step it stands
at, the one thing to do, whose turn it is and, when it is another person's, who has it and how this
person will know the outcome. The lists on the first page, the request's page and the box on ERPNext's
forms all ask it. Whose turn a buying or receiving task is comes from the role that does this work
together with ERPNext's own permission (`TURNS`): a buyer who may make a Purchase Receipt in ERPNext is
still told that receiving is the storekeeper's.

**The first page** (Orders and Shops). For whoever may write a request down, **A customer asks for
something we do not have** stands at the top. Under it each person's own lists, one row for each task,
oldest first:

| List | Whose | A row |
| --- | --- | --- |
| Customers to tell | Sales staff, and whoever wrote the request down | One request: opens its page |
| Requests that wait for a product to be added | Sales and buying staff, and whoever wrote it down | One request: opens its page |
| Requests to look at again | Sales and buying staff, and whoever wrote it down | One request: opens its page |
| Material Requests to check for customers | Buying staff | One draft Material Request: opens it |
| Goods to order for customers | Buying staff | One Material Request with goods not yet ordered: opens a new Purchase Order with them filled in. A draft Purchase Order: opens it |
| Goods to receive for customers | Stock staff | One Purchase Order with goods to come: opens a new Purchase Receipt with them filled in. A draft Purchase Receipt: opens it |
| Goods to bring from another shop or store for customers | Stock staff | One Material Request that asks for goods to be moved: opens a new Stock Entry with them filled in, or the draft somebody began |
| Goods for customers that came damaged or wrong | Buying staff | One Purchase Receipt whose last pieces came damaged or wrong, with nothing else on order for them: opens it, and it says how to settle them |
| Goods to put on the shelf for customers | Stock staff | One Purchase Receipt whose goods came and wait to be checked: opens a new Stock Entry with them filled in, or the draft somebody began |

On the first page the last six stand inside each person's own buying work (`guided/buying.py`): **Material Requests to check**, **Material Requests to order**, **Purchase Orders to finish**, **Goods to receive**, **Goods to bring from another shop or store**, **Goods that are late**, **Goods that came damaged or wrong** and **Goods to check and put on the shelf** hold every such record the person may read, with the rows customers wait for marked **A customer waits for this** and first. The lists above remain as pages of their own, reached from a form's **Return to**.

A row for an ERPNext record says for how many customers it is. **Requests that wait for someone else**
is one line with its count, and its list says for each request who has it now. A day the customer
named that has passed is said on the row.

**A request's own page** (`/desk/store-home/request/<number>`) shows the whole way from request to
support with this station marked, the goods, the customer, the company and the shop or store; five
named steps (Asked for, Checked against stock, Ordered, Goods came, Customer told), each with its state
in words; the one button with a sentence on what it does, or who has it now; what happened at the step
looked at, with its ERPNext records for whoever may open them; every note on the request with who and
when; **Return to** the list; **Every detail** (the full form, which leads back here) and **Close
Without Goods**. Pressing a step only shows it. After Customer Told the page says what the server
answered and offers the next customer to tell.

**The box on ERPNext's forms.** A Material Request and a Purchase Order that customers' requests stand
behind, and every Purchase Receipt, carry a box at the top: which customers wait (each opens their
request), what this form is for, one button, **Back to** the record before it and **Return to** the
request or the list. The return needs no browser history. The buttons do what ERPNext's own Save,
Submit and Create do, and nothing else, so ERPNext's own checks and its question before a submit stay.
A request stands behind its own Material Request, the Purchase Orders made from it and their Purchase
Receipts; a request that is covered by what was already asked for or on order stands behind every
record of its company with its Item on it. On a Purchase Receipt the box says how to count accepted,
short and damaged goods and cartons, and once the goods are in stock it leads to the product in the
PIM: its page where it is not approved yet, **Start the product from photos** where it has none, or the
words of who prepares it next for somebody who may not open the PIM.

**Goods that came damaged or wrong** (27 December 2026, `guided/damaged.py`, `test_guided_damaged`).
ERPNext counts a piece that was turned down as delivered. Until this was built nobody had it: the box on the
receipt said "Receiving is finished", and the request of a customer who waited for that piece said "Nothing is
on order for these goods now", or went on waiting for an order that expected nothing. Now:

- *What is counted* is what still stands in a warehouse with **Is Rejected Warehouse** ticked and came there by
  a Purchase Receipt: turned down on it (Rejected Quantity), or moved there in its name when the delivery was
  checked, less what was sent back from there, and never more than ERPNext's own count (Bin). What customers
  brought back came by no receipt and is no part of it.
- *Who has it* is whoever buys: a group of its own on the first page, and on the receipt what to do in each case
  (a replacement, the money back, a supplier who does not take them). **Send them back to the supplier** opens
  ERPNext's own return of that receipt with only these goods filled in, in the units they came in. Once it is
  submitted the Purchase Order expects as many again, which is ERPNext's own rule, and the replacement is
  received like any delivery. Nothing is decided or sent by itself.
- *Everybody else* reads the outstanding quantity and its owner: the receipt, the move and the request name what
  is still to come on which Purchase Order, what came damaged and that a buyer has it, and "Receiving is
  finished" is said only when nothing is open. A request says how many of its pieces are here already.
- *In the check* the move out of the checking area has **Some are damaged or wrong**: one number for each kind of
  goods, and the form writes the row to the company's warehouse for them. Where a company has none, or several
  and none named "Damaged on Arrival", the box says what to do by hand.

**Goods that are late** (27 December 2026, `guided/late.py`, `test_guided_late`). A supplier who does not come on
the day used to be nobody's: the order stood under Goods to receive for a storekeeper who can only wait, and the
request went on saying "expected by" a day that had passed. Now:

- *Whoever buys* has a group of its own on the first page: each submitted Purchase Order with goods that should
  have come before today, the longest late first, with what is still to come and how many customers wait.
- *On the order* **Write the supplier's new day** asks for one day. It is written to ERPNext's own Required By, for
  the order and for the rows with goods still to come, and to nothing else; ERPNext lets it be changed on a submitted
  order. A supplier who rings before the day has passed is written down in the same way.
- *Everybody who waits* reads it: the request says the new day and has a line under What happened, whoever wrote it
  down gets a note under the bell, the storekeeper's row names the day, and an online shop that asks where its line
  stands gets it as `expected_by`. Nothing is sent to the supplier or to a customer.

**How many are bought for a customer.** Where a part of a request was already asked for or on order (rule 2), the
buyer's row, the Material Request and the Purchase Order name only the pieces that had to be asked for, beside how
many the customer waits for. A request that a Material Request covered (ERPNext's own reorder, or a colleague's)
follows that one to the goods, not another order that happens to hold the same Item.

**From the checking area to the shelf** (27 December 2026, `guided/checking.py`, `test_guided_checking`).
A company may receive its goods into a warehouse of the type Receiving, "Goods Received, To Check" in
CETECH-ERPNext's buying set-up. Nothing is sold from there (`docs/STORE_CONNECTION.md`), and a request is
marked only when its goods are at its own shop or store. Until this was built the box on the submitted
receipt said "Receiving is finished", the request of a customer who waited for those goods said "Nothing is on
order for these goods now", and the move to the shelf was named nowhere. Now:

- The box on the receipt says **Next: check the goods, then put them on the shelf**, the same row stands on the
  storekeeper's first page, and one press opens ERPNext's own Stock Entry (Material Transfer) with what still
  waits filled in. That form carries the box too: what goes from where to where, how to leave out what is not
  good, **Save what you checked**, **Put them on the shelf**, and at the end where the goods stand, whether the
  company's till can sell them (it needs a price and nothing else), and who has the product next.
- *What waits* is ERPNext's own count in such warehouses (Bin), shared out to the Purchase Receipts that brought
  it: what was moved in the name of a receipt (`Reference Purchase Receipt`) comes off that receipt, and the rest
  belongs to the newest deliveries. What no receipt accounts for (a cash bill with Update Stock, a stock count) is
  one row for its warehouse.
- *The shelf* is the warehouse the goods were asked for or ordered for, else the Item's own default warehouse in
  that company, else the one warehouse this company's tills and shops sell from. Where none of these says it, the
  box is left empty and the person chooses. A warehouse nothing is sold from is never filled in.
- A request whose goods wait there says so: step Goods came, "Waiting to be checked", a storekeeper has it.

**Goods with a serial number, a batch or an expiry date** (27 December 2026, `guided/numbers.py`,
`public/js/store_guided_numbers.js`, `test_guided_numbers`). ERPNext refuses such goods only at the last press,
"Serial No / Batch No are mandatory", hides the boxes for them unless a user default is set, shows a stock login
an empty list of batches, and its own window for new batches keeps no expiry date. Now:

- *On the draft Purchase Receipt* the one thing to do is to write them down, in one window for the whole
  delivery; **Put the goods into stock** comes after it. What cannot be right is refused with what to do: a number
  that is on another piece or in stock, one written twice, pieces that do not add up, goods that have expired as
  good ones, a batch on record with another expiry date. A pack without a number gets one from the receipt. An Item
  whose numbers ERPNext makes by itself (a series, a shelf life) is not asked about.
- *What is written* is ERPNext's own: Serial No, Batch with its expiry date, and a Serial and Batch Bundle where one
  row holds several batches. When the count is corrected afterwards, a bundle that no longer fits is taken off the
  row, because ERPNext refuses the save otherwise, and its batches are offered again.
- *Afterwards* the move to the shelf and the return to the supplier name the pieces that stand there now, one row for
  each batch. ERPNext's own return of what was turned down names the serial numbers of the good pieces. Where fewer
  pieces go than numbers stand on a row, the person ticks which, and the quantity follows.
- *Rights*: whoever may write the Purchase Receipt and create a Serial and Batch Bundle. Others read who does it.

**Goods that stand free in another store are brought, not bought** (`guided/bring.py`; 27 Dec 2026). Where
one other shop or store of the company holds all that a waiting request asks for, its page says where, and
has **Have them brought from ...**. With several such places a window asks which. For somebody who only
waits for a buyer this is the main button; a buyer has it beside **Check the Material Request**, and reads on
the Material Request which customers' goods need not be bought.

- *What the press does.* The pieces come off the draft that asks for buying, and the store app submits a
  Material Request of ERPNext's own kind Material Transfer for this one customer. Nothing is moved by it.
  From then on the pieces are promised: the form and the rules no longer offer them to another request.
- *The storekeeper* finds it under **Goods to bring from another shop or store**, opens the Stock Entry with
  the goods filled in, takes them from the shelf, saves, and presses **They are there: book the move** once
  they are in the customer's shop. Pieces with serial numbers are ticked. Fewer on the shelf? A smaller Qty
  leaves the rest asked for. The request is marked as arrived within a few minutes.
- *They cannot be brought: buy them instead* stands beside it, on the request and on the Stock Entry. The move
  is stopped and the goods are asked for afresh. From then on bringing them stays possible and is no longer
  the main button.
- *Another person asked for the move*, or ERPNext's own reorder: it stands in the same list, and is led the
  same way.
- *Nothing is on its way for a request any more*, because its Material Request or Purchase Order was stopped,
  closed or cancelled: **Ask for the goods again** checks the stock and asks afresh.

**What it does not do.** Nothing here submits an order, receives or moves stock by itself. A market purchase with a cash
bill is ERPNext's own Purchase Order, Purchase Receipt and paid Purchase Invoice, each made by whoever does
that part (`guided/market.py`, `guided/bills.py`; 27 Dec 2026).
The pages show the whole way and the named steps through the PIM's `pimJourney`; where that is not
there they show everything else.

### A line an online shop sends for its own customers

An online shop may add up what several of its customers asked for and send it as one line: the product,
how many pieces, and how many customers stand behind it. It sends no name, no phone and no email. On
such a request **Customers Behind This Line** says how many, and the top of the form says whose job the
telling is.

- **Nobody here has to ring anyone.** The shop tells its own customers. The line is never among
  **Customers to tell**, and nobody gets a note under the bell for it.
- **Its goods are asked for as any request's are**: in stock, on the company's draft Material Request, or
  waiting for its product to be added. What stands ready for the shop's customers is not promised to
  the next one who asks.
- **When the goods are here** the request says "In stock, the shop tells its customers" or "Arrived, the
  shop tells its customers". The shop reads that, tells its customers and says so; the request then
  says **Customer told**, with the shop's login and the time.
- **If the shop never says so**, press **The Shop Has Told Them** once you know it has. It is not the
  coloured button, and it asks first. **Close Without Goods** works as on any request.
- **When only part of the goods came.** A line is marked as arrived only when all its pieces are here.
  If the last pieces never come, for example because they arrived broken and nobody sends new ones,
  the shop may have served all its customers from the rest. The shop can then finish the line itself:
  the request says **Customer told**, and a note says that not all its pieces had come and how many are
  free now. What still comes for it is sold as stock. Where its Material Request still asks for the
  missing pieces, that Material Request gets a comment: stop it if nothing more is to be bought. If
  the shop does not finish such a line and you know nothing more will come, **Close Without Goods**,
  with the reason.
- **More customers may join.** The shop then sends the line again with other numbers: How Many, Customers
  Behind This Line, Needed By and Buying change by themselves, and the row on the draft Material Request
  follows in the same moment. The request's activity says what it had and what it has. Once a buyer has
  submitted the Material Request, or the goods are here, the numbers stay as they are, and the shop sends
  the customers who joined later as a new line. A person at the screen still cannot change How Many of
  a placed request.
- **The shop may take the line back** when none of its customers wants the goods any more. The request
  then says **Closed without goods**, with "The shop took this line back" as the reason, and its pieces
  are off the draft Material Request. Once a buyer has submitted the Material Request, or the goods are
  here, nothing changes: the request's activity says that the shop's customers no longer want them, and
  the goods are sold as stock. Press **Close Without Goods**, or **The Shop Has Told Them** once they
  are here, so that they are free for the next customer who asks.
- **Why the Shop Could Not Give It** (it was sold out, the version they wanted is not there, or the shop
  does not have this product) and **The Ways They Buy**, when the shop's customers buy in more than one
  way, are as the shop said them. Nobody types in these boxes.

A shop may also still send one customer's request with a name and a phone or an email. That one is
yours to tell, like a request written down at the counter.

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
3. **A product that is new to us** (`new_products.py`). Without an Item the request only waits, and
   nothing is asked for. Once it has an Item, rules 1 and 2 apply. How it gets one:
   - *One product for one demand.* When the product is made for a request, or somebody says that one the
     PIM has is the one asked for, every waiting request in the same words (capitals and spaces aside)
     names it, whatever its company, and nobody can add it a second time for them. A later request in
     those words joins while they still wait. Once they are with buying, equal words are no proof any more
     that a new customer means the same thing, and a person says so again.
   - *The Item goes on by itself* only where there is nothing to choose: one version in use, with no colour
     or size (a size called "One size" is none), and its Item not switched off. The request is saved as a person would save it. What ERPNext
     or a rule refuses then is said once on the request, whose page offers the same press with the reason.
   - *With versions a person chooses*, also while there is only one so far: one colour in the PIM is no
     proof that the customer wants that colour.
   - *Changed words*, **It is another product** and a product that is deleted let the request wait again.
     Nobody can type the product into the request.
4. **Arrival.** When goods are received into a warehouse, the requests that wait for that Item at that
   warehouse are marked within about a minute: the oldest first, as far as the free pieces reach. A
   request is marked only when all its pieces are there; one that asks for more is passed over, and a
   later, smaller one may be marked. Goods in another warehouse, such as goods received and still to be
   checked, do not count until they are moved. Once an hour every waiting request is looked at again.
5. **Goods that came without their Material Request.** Goods a submitted Material Request asks for may be
   bought at the market with a cash bill (a Purchase Invoice with Update Stock), which cannot name the
   Material Request. They come in and the request is marked, but ERPNext goes on saying that they are
   asked for, because the Material Request stays Pending. The store app counts them off: pieces its own
   requests added to a submitted Material Request no longer count as "asked for or on order" once those
   requests stand as Arrived, Customer told or Closed without goods, as far as the Material Request's
   row is still open (asked for, with no Purchase Order). So the next customer's goods are asked for in
   full. What another request still waits for on that Material Request, what a buyer added himself, and
   what is on a Purchase Order stay counted, and the figure never goes below nought. The Material
   Request is not changed: at the moment the request is marked it gets one comment that names the
   request and says that it can be stopped if nothing more is to be bought on it.
6. **Goods that came and wait to be checked.** They are off their Purchase Order and on no shelf yet, so for
   a while ERPNext shows nothing on the way. They count as on the way until they reach a shop or store, so
   the next customer who asks is covered by them ("Covered by ... 10 that came and wait to be checked in
   Goods Received, To Check") and nobody buys them twice.
7. **A line whose goods came only in part.** A shop may finish a line it answers for itself although
   not all its pieces are here, when its goods are ordered (on a Material Request that is no longer a
   draft) and some of them have come into its shop or store since the line was written down. What
   the shelf holds at that moment is not asked: the shop's customers may have bought every piece that
   came. The line then stands as Customer told and waits for nothing; rule 5 applies to what its
   Material Request still asks for. With none of its goods here the shop cannot finish it: before
   the order it takes the line back with quantity 0, and after the order staff close it.

8. **Brought instead of bought.** Goods at another shop or store count only when a person asks for them to be
   brought, and only where one place holds all that the request waits for, free and checked.
   - *For one customer.* The Material Request for the move is made for this request alone. Its goods cover
     nobody else's request, and when they come this request is marked before the others. Until the move is
     booked no other request is given the pieces where they stand. ERPNext does not reserve them: a till or a
     shop can still sell them, and the request and the Stock Entry then say how many are left.
   - *Not brought after all.* Where the request is marked from other goods, told, closed or deleted
     first, its move is stopped, and ERPNext refuses a Stock Entry that still names it.
   - *A submitted Material Request for buying* that held the pieces is not changed. It gets one comment that says
     they are not needed for that customer any more.
   - *For the shop* the line goes on standing as `on_order`, without a day.

### For whoever buys

- The draft is in ERPNext under **Material Request**, as a draft of type Purchase. Its activity names
  each customer request that added to it, by its number, never by the customer's name.
- The report **What Customers Asked For** (in the menu of the store app) adds the requests up: one
  line for each Item, and one for each thing asked for that we do not have yet, with how many customers
  asked, how many pieces, at which shops, how many still wait and how many only wait to be told. A line
  an online shop added up counts for as many customers as the shop said. **The Shop Tells** counts such
  lines whose goods are here: the shop tells its own customers.
- If you take goods off the draft, or cancel a submitted Material Request or its order, the requests that
  leaned on it are not asked for again by themselves. Each says that nothing is on its way, with **Ask for the
  goods again**, or close them.
- The Material Request says which customers' goods stand free in another store and need not be bought, and of
  which some stand in the customer's own shop already. The whole request is asked for all the same (rule 2):
  nothing keeps those pieces until the rest comes. Lower the quantity where that is safe.
- If goods of a submitted Material Request come in without it (a Purchase Invoice with Update Stock, a Stock
  Entry), the Material Request stays Pending. **Bought at the market with cash** on it avoids that.
  Its activity then says which customer request's goods came in without it. When nothing more is to be
  bought on it, press **Stop** on the Material Request, so that nobody buys the goods a second time.

### Who may do what

Sales User, Stock User, Purchase User and their managers write requests down, read them and press the
buttons. Only the managers (and a System Manager) delete one. Somebody kept to one company in ERPNext
(a User Permission on Company) sees and writes that company's requests only, and is shown that
company's stock only.

Sales, stock and buying staff all have the tile **CETECH Commerce Bridge**, which opens **Orders and
Shops**. Its menu has **Customer Requests** and **What Customers Asked For**. Stock and buying staff see
these and nothing else of the store app: no order, no shop and no product.

### When a customer asks to be erased

A System Manager erases a customer from one of their Store Orders, their Store Customer, their Trade
Account Request, or one of their Customer Requests: **Erase this customer's details** in the page's menu
(the three dots), as `docs/PERSONAL_DATA.md` describes.

- The customer's requests are found by their **email**, at any shop. A request that shares only a phone
  number or an ERPNext Customer may be somebody else's: it is named on the page and left as it is.
- A request **loses** the name, the phone, the email and the town, and the note under the bell that
  named the customer. In the Note and in Why It Was Closed the name, phone and email are taken out.
- It **keeps** what was asked for, how many, where, and where it stands, so the buying is not lost.
- A request that is **still open** is finished first: tell the customer and press Customer Told, or press
  Close Without Goods. The page names it. After the erasure nobody could be told.
- A line an online shop added up names nobody, so there is nothing to erase on it, and the menu is not
  offered there.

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
- **Nothing is sent to a shop.** The shop asks where its lines stand, and says when it has told its
  customers. The store app calls nobody.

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
The Company for Orders can be filled in on a Medusa connection that lists payment accounts of several
companies: on a Medusa store an account of another company is never a reason to refuse the save.

### A store that holds several shops

One Medusa store can serve several shops, each a sales channel of its own, built by a team of its own
and selling for a company of its own. One login and one company for the whole store would mix them:
both teams would hold the same key, every request would go into one company's books, and a number that
both shops use would be read as the same line. So each shop has its own door (26 Dec 2026, after the
staging store, which serves two shops and three companies, could not be given one company).

On the connection, tab Orders, open the shop's line under **Sales Channel for Each Medusa Sales
Channel** and fill in two boxes:

| Box | What goes in it |
| --- | --- |
| **This Shop's Login for Customer Requests** | A login of this shop's own, with only the role Customer Request Sender |
| **Shop or Store Its Requests Are For** | The shop or store this shop's goods are sold from. The company is the one that shop or store belongs to |

Then tick **Receive Customer Requests from This Store**. The Shop's Login for Customer Requests of
the store itself, and its Company for Orders, stay empty on such a store.

- A request sent with a shop's login goes to that shop's shop or store and into its company's books,
  and carries the shop's Medusa sales channel (**Medusa Sales Channel It Came From** on the request).
- A shop reads, changes, finishes and takes back its own lines only. Another shop of the same store is
  another shop: its request number answers "That request number belongs to another shop", and `status`
  answers as for a number nobody sent.
- Nothing changes in what a shop sends: the same address, fields and answers as below.
- The save says what a line still needs: a login without its shop or store or the other way round, one
  login on two lines or on two connections, two lines of one sales channel with a login, a group of
  warehouses, or a warehouse nothing is sold from (goods turned down, on the road, or waiting to be
  checked).
- A store may also keep its own login beside its shops' lines. Its requests go to the Company for
  Orders, and they are no one shop's.

### Send a request

`POST /api/method/cetech_commerce_bridge.customer_requests.receive`, with the login's API key and a
JSON body. A shop sends one of two things to this one address:

- **A line it has added up** (with `customers`): the equal wishes of several of its customers as one
  line, with no name and no contact. The shop tells its own customers when the goods are here, and
  nobody at CETECH rings anyone.
- **One customer's request** (without `customers`): with the customer's name and a phone or an email.
  CETECH's staff tell that customer.

| Field | Rule |
|---|---|
| `request_id` | required: the shop's own reference for this request or line, which stays the same. Letters, digits and `_ . : -`, at most 100 |
| `sku` or `asked_for` | one of the two. `sku` is the product's code at the shop, matched to an ERPNext Item as a line of that shop's orders is matched. `asked_for` is the customer's own words, up to 1,000 characters |
| `missing` | optional: `sold_out`, `version`, `unknown`. Why the shop could not give it. Kept for staff to read |
| `quantity` | required: a number above 0, at most 100,000. Counted in the unit of `sku` and turned into single pieces (two of a pack of 6 are 12). Only for a line sent before, `0` takes it back (below) |
| `customers` | optional whole number, 1 or more: how many customers stand behind the line. With it, `customer_name`, `phone` and `email` may all be left out (and are not kept if sent empty): the shop tells its customers itself |
| `customer_name`, `phone`, `email` | without `customers`: the name, and at least one of the phone and the email |
| `needed_by`, `town` | optional. `needed_by` is a day, written like `2027-01-31`; a day that has passed is left out |
| `buying_as` | one word or a list of `retail`, `bulk`, `business`; `wholesale` is read as `business`. Left out, it is `retail` |

Every text is at most 140 characters, except `asked_for`.

A line the shop added up:

```json
{
  "request_id": "line_0042",
  "sku": "HAMMER-16OZ",
  "missing": "sold_out",
  "quantity": 3,
  "customers": 3,
  "needed_by": "2027-01-31",
  "town": "Kumasi",
  "buying_as": ["retail", "wholesale"]
}
```

One customer's request:

```json
{
  "request_id": "ask_0001",
  "customer_name": "Ama Mensah",
  "phone": "0200000000",
  "sku": "HAMMER-16OZ",
  "quantity": 2,
  "buying_as": "retail"
}
```

Answer to both: `{"message": {"received": true, "reference": "ASK-00012"}}`.

- A `sku` ERPNext has no Item for is kept in the note, and the request waits for its product.
- A `sku` that is a pack at a Medusa shop is counted in single pieces.
- A missing or wrong field answers 417 with the field named. A login without the role, or a shop whose
  switch is off, answers 403. A `request_id` another shop has used answers 417.

### Send a line again, when more customers joined

The same `request_id` sent again never makes a second request. What it does depends on what is sent:

| Sent again | Answer |
|---|---|
| The same numbers | `{"received": true, "reference": "ASK-00012"}`, as before. Nothing changes |
| A line with another `quantity`, `customers`, `needed_by` or `buying_as` | `{"received": true, "reference": "ASK-00012", "changed": true}`. The line has the new numbers, and its row on the draft Material Request follows |
| The same, once the numbers can no longer change | `{"received": true, "reference": "ASK-00012", "changed": false, "why": "ordered", "quantity": 3, "customers": 3}`, or `"why": "finished"`. Nothing changes, and `quantity` and `customers` are the ones that stand |
| A line with `"quantity": 0`: none of its customers wants it any more | `{"received": true, "reference": "ASK-00012", "changed": true}`. The line is closed without goods, and its pieces come off the draft Material Request |
| `"quantity": 0` once the goods are ordered or here, or the line is finished | `{"received": true, "reference": "ASK-00012", "changed": false, "why": "ordered", "quantity": 3, "customers": 3}`, or `"why": "finished"`. Nothing changes, and nothing more is needed from the shop: the goods come and are sold as stock |

- **`ordered`**: a buyer has submitted the Material Request the line's goods are on, or the goods are
  already here. Send the customers who joined since as a new line with its own `request_id`.
- **`finished`**: the line is told or closed.
- **The same numbers are never refused.** They answer as in the first row whatever has happened to the
  line since: its goods ordered or here, the line told or closed, its product switched off in ERPNext.
  Only when the `sku` has come to stand for another product meanwhile does the message answer 417.
- **A request is closed, not deleted.** Staff cannot delete a request of yours that is still open: they
  close it with a reason, and you read `closed`. One that was finished and deleted afterwards is left
  out of `statuses`, answers 404 to `status`, and the same `request_id` would make a new one.
- Only `quantity`, `customers`, `needed_by` and `buying_as` are taken. `needed_by` and `buying_as` are
  taken when the message has them and stay as they are when it leaves them out; `needed_by` sent empty
  takes the day away.
- A `request_id` stays with its product: another `sku` answers 417. Fewer customers and fewer pieces are
  taken like more.
- This is for a line the shop added up. One customer's request, sent with a name and without
  `customers`, stays as it was first sent: sent again, it answers as before and nothing changes.
- **Taking a line back** (agreed with the Matlao team, issue 202): `{"request_id": "line_0042",
  "quantity": 0}` is enough, and whatever else is sent with it is not read. Fewer customers, but not
  none, are new numbers as above. A `request_id` the shop never sent answers 417: a new line needs a
  quantity above 0. One customer's request is not closed this way and answers 417: CETECH's staff
  close it, so tell them. Said again for a closed line, it answers `"why": "finished"`.

### Ask where a request stands

`GET /api/method/cetech_commerce_bridge.customer_requests.status?request_id=line_0042`, with the same
login. Answer:

```json
{"message": {"status": "on_order", "quantity": 3, "customers": 3, "material_request": "MAT-MR-2027-00012", "expected_by": "2027-01-31"}}
```

`quantity` and `customers` are there for a line the shop added up: the last numbers of yours that were
taken, counted as you sent them (two packs of 6 are 2). So when an answer was lost on its way, read
here which of your messages stands. A line that came in before this was kept says its `quantity` only
once you send it again with the same numbers.

`material_request` and `expected_by` are there while the request waits on a Material Request: its
number, and the day the goods are expected. That is the day its row asks for (Required By) until a
Purchase Order holds the goods, then the day that order says, which a buyer moves when the supplier
names another. So the day can change: read it again before you tell a customer. Goods that are brought from
another shop or store of the company have the number and no day. Otherwise both are absent, as in
`{"message": {"status": "arrived", "quantity": 3, "customers": 3}}`. No names and no stock figures are given.

| `status` | |
|---|---|
| `waiting` | written down; its product is not known yet, or it is not on a list yet |
| `in_stock` | the goods are at the shop or store. For a line: tell your customers, then say so with `told`. For one customer's request: staff tell the customer |
| `on_order` | the goods are asked for or on order |
| `arrived` | the goods came in. For a line: tell your customers, then say so with `told`. For one customer's request: staff tell the customer |
| `told` | the customers were told |
| `closed` | closed without goods |

A number this shop did not send answers 404, whether or not another shop sent it.

**The way from your own staff page to the request here:**
`<our address>/desk/bridge-customer-request?request_id=line_0042` opens the list with that one request,
for whoever may read customers' requests in ERPNext. The box **Request Number at the Shop** above the
list finds it by hand.

### Ask about many at once

`GET /api/method/cetech_commerce_bridge.customer_requests.statuses?request_ids=["line_0042","line_0043"]`,
with `request_ids` a JSON list of at most 100 of the shop's own numbers. Answer: one entry for each
number this shop sent, each as `status` answers. A number it did not send is left out.

```json
{"message": {"line_0042": {"status": "on_order", "quantity": 3, "customers": 3, "material_request": "MAT-MR-2027-00012", "expected_by": "2027-01-31"}}}
```

More than 100 numbers, or something that is no JSON list, answers 417.

### Say that the customers are told

`POST /api/method/cetech_commerce_bridge.customer_requests.told` with `{"request_id": "line_0042"}`,
once the shop has told the customers behind a line whose `status` is `in_stock` or `arrived`. Answer:
`{"message": {"status": "told"}}`. Said again, it answers the same.

- **A line whose goods came only in part** can be finished the same way. A line reads `arrived` only
  when all its pieces are here, so it can stay `on_order` for good when the last pieces never come.
  If you have told and served all its customers from the pieces that did come, call `told`: it is
  taken while the line is `on_order`, its goods are ordered, and at least some of them have come into
  your shop or store since you sent the line. The answer is the same, and the line then reads `told`.
  We do not ask how many are on the shelf at that moment: your customers may have bought them all.
- A line whose goods are not here yet, and of which none has come, answers 417, with its status named
  and what you can do instead: before the goods are ordered send other numbers or `quantity` 0, after
  that tell CETECH's staff.
- One customer's request answers 417: staff tell that customer, so the shop cannot finish it.
- A number this shop did not send answers 404.

Until the shop says so the line stands as arrived, and its pieces are kept out of what the next customer
is offered. A person at CETECH can finish it too, when the shop does not.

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
- **A shop's line is placed afresh, not patched.** When a shop sends other numbers (rule 7 in
  `customer_requests.py`), what the line added before is counted off its row and what it needs now is
  put on, in one save of the draft, so the draft keeps its number and other customers' pieces on the
  same row stay. Where the goods are in the shop by then, or an order covers them, the line's pieces
  come off the draft. A Material Request that is no longer a draft is never changed.
- **The calls are tested as a shop makes them**: `test_customer_request_lines` passes each one through
  Frappe's own reading of the JSON body and the address, and checks that each takes only its method.
- **The guided pages add no record, box, switch, patch or round.** `guided/requests.py` reads; its two
  presses (`choose_item`, `check_again`) save the request as the full form does, for a person who may
  write it. `hooks.py` loads `store_guided_requests.js` and `store_guided.css` on every desk page, for
  the box on ERPNext's three forms. Which product an Item belongs to is read from the PIM's stock items
  (`PIM SKU.erp_item`), because `cetech_pim.api` has no function for it yet.
- **Upgrading:** `bench migrate`: one record type, one report, one role and two boxes on the Store
  Connection, one unticked and one empty. The second part adds five boxes to the Customer Request (all
  empty on a request that exists) and two statuses, one count to Erased Customers' Details, two lines
  to the menu and four roles to the page Orders and Shops. No patch, and no existing record changes.
