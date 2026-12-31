# CETECH store app: guide for staff

For Sales Managers and Sales Users, the PIM Manager and the System Manager; stock and buying staff have one part, "A customer asks for something we do not have". Written on 30 November 2026 after a walk of every screen (version 0.12.0), and added to with nearly every version since, by whoever changed a screen. It was not walked again from top to bottom, so where a screen says something else than this page, go by the screen and tell a PIM Manager.

## What this is

The store app (CETECH Commerce Bridge) sits between ERPNext, the PIM and the web stores. It reads a store's orders and products, keeps one list of every change meant for a store, and sets the store's wholesale and quantity prices beside ERPNext's.

What it never does, whatever is switched on:

- It never deletes anything at a store. It has no way to.
- It never puts a product on sale, unless a System Manager ticked **Put New Products on Sale by Themselves** for a WooCommerce shop, and then only new products it made there itself, once each. A product's sending leaves its status and visibility alone: one on sale stays on sale, a hidden draft stays a hidden draft. One more exception: with **Take Stopped Products off Sale** ticked on the Store Connection, a product marked Not Sold Online, Not Sold On, Discontinued or Archived in the PIM is made private at the shop. To sell it again, untick it in the PIM and publish it at the shop.
- It never sends a change again on a guess. When nobody knows whether a change arrived, a person looks at the store first.
- It never submits anything. It makes **draft** Sales Orders and **draft** Delivery Notes, and a **draft** Material Request for goods customers asked for; a person checks each one and submits it. The one exception, off until a System Manager ticks it for a shop: **Submit a Paid Order by Itself** ("A paid order that submits itself", below). It never submits a Payment Entry or an invoice.
- It never writes ERPNext stock, a price or an accounts entry, and it makes no ERPNext Item itself (the PIM makes one for a new product taken in, when a PIM Manager has switched that on). Prices and stock are kept in ERPNext, as before.

Everything that reads from a store or sends to one starts switched off. "What is switched off, and who switches it on" lists each switch.

## Words

| Word | Meaning | Example |
| --- | --- | --- |
| Store | A web store the store app reads from or sends to | the staging shop |
| Store order | An order read from a store, kept as the store had it. Nobody changes one by hand | Order 8001 |
| Draft Sales Order | The ERPNext Sales Order the store app makes from a store order, with the store's total. It waits for a person to submit it | SAL-ORD-2026-00005 |
| Waits for a person | The store app has stopped, and a person decides. The page says why and what to do | an order line with no ERPNext Item |
| Send list | Every change meant for a store, from the moment it is listed until the store has it | Outgoing Changes |
| Store Connection | The page that holds a store's key and its switches | the staging shop's connection |
| Market | The country and currency a store sells in, with the company, warehouses, price lists and tax its orders use | Ghana |
| Sales Region | The place a sale is made, so that ERPNext's accounts show revenue, cost and profit for each place. A market names it, and the store app puts it on that market's draft Sales Orders | Ghana, Nigeria, Togo |
| Customer Request | What one customer asked for and could not get, with where it stands. It is not an order: nothing is charged | ASK-00012 |
| Store Products | The store's products as last read, before they are matched to the PIM | Claw Hammer 16oz (store number 8100) |
| Imported, not yet refined | A draft PIM product taken in from a store as the store had it, waiting for a person to refine it | |
| Intake Exception | One thing a take-in could not read as the PIM wants it, kept as the store wrote it, with what to do | Brand Not Mapped |
| Store Price Lines | What the store holds about wholesale and quantity prices, each line beside what ERPNext holds | Wholesaler price: Agrees |
| B2BKing, WoodMart | The store's add-ons for wholesale groups (B2BKing) and quantity discounts (WoodMart) | |

The menu on the left and the heading of a list use these words. The search bar uses the record's own name, which starts with "Bridge": **Store Orders** is **Bridge Store Order** there. They are the same thing.

Long pages have tabs under their heading. A Store Connection has **Connection** (the key and the last test), **Orders** (with the market), **Delivery and Payments**, **Products** (with search text and the comparison), **Stock and Prices** (with wholesale) and **Messages** (webhooks). Where this guide names a part, such as Store Connection, Stock, it is on the tab of that kind. Where help ends in **More**, press it for the rest. On a phone, a page's buttons are under the line at its top.

## Where to find it

On the apps screen, the tile **CETECH Commerce Bridge** (its name may show cut short, "CETECH Co...") opens **Orders and Shops**, the page of what needs you. Everyone who may open something in the store app's menu has the tile, and the page and the menu on the left show each person only what they may open. Stock and buying staff have the tile for customers' requests ("A customer asks for something we do not have", below): for them the page and the menu show those, and no shop or product. A storekeeper (Stock User) also sees the orders to pack and the Delivery Notes to hand over or send out, by their order number and without the customer's details. Accounts have the tile for suppliers' bills to write down and to pay ("For accounts: a supplier's bill", below) and, where a shop's connection has Make Payment Entries ticked, for the payments of its orders.

### The short way: one page for what needs you

- **The first page** lists what waits for you, most urgent first: payments to check, orders that need help, paid orders to start, Sales Orders to check, orders to deliver, orders waiting to be collected. A PIM Manager also sees what waits at the shops. What somebody else does is one line with its count. When nothing waits, the page says so.
- **Somebody sent you a link that your login does not open?** The page says whose it is, and its one button leads on: for an order, to the Sales Order, where your part of it is.
- **Two people may have the same list open.** Whoever presses second gets the draft that the first person began, not a second one. Is it finished already, a window says "Somebody has done it since you opened this page", and the list is read again.
- **Find an order** by typing its number, the customer's name or their phone in the box at the top.
- **A customer asks for something we do not have** opens a new Customer Request, for everybody who may write a request down. It stands at the top of the page for sales staff, and after their own work for stock and buying staff. Your own lists of customers' requests have one row for each task: **Customers to tell**, **Requests that wait for a product to be added** and **Requests to look at again**. Buying and receiving for customers stand with the rest of that work, marked **A customer waits for this** and first: under **Material Requests to check**, **Suppliers' prices to ask for and compare**, **Material Requests to order**, **Purchase Orders to finish** and **Goods to receive**. A row says what needs doing and for which goods, and one press opens that task. **Requests that wait for someone else** is one line with its count. **What customers asked for** opens the list of every request. Sales, stock and buying staff each see their own lists; the part of that name below says what to do. The menu on the left has **Customer Requests** and **What Customers Asked For** too.
- **An order's page** says at the top where the order stands, why, and what to do, with the buttons there. They do what the buttons on the Store Order do. A button that only opens a record is named by what you go there to do: **Check and submit the Sales Order**, **Hand it over**, **Send it out**. Below are what was bought, the customer and the delivery, and buttons that open its Sales Order and other records. **Every detail** opens the full Store Order.
- **Each order says what comes next.** In a list, a row says "Next:" and the action when it is yours, or where the order stands and who acts. On the order's page you see the whole way with Fulfilment marked, the order's steps with what is done and what remains, who did what, and one main button named by what it brings about, with a sentence under it on what the press does. **Back to** goes to the step before; **Return to** goes to the list you came from. Opening a step shows its record and changes nothing.
- **A list shows its first rows and how many there are.** **See all 41** under it opens the whole list. A form opened from there says **Return to Payments to book**, and coming back you stand at the row you opened.
- **One after another.** When a payment is booked, an order is packed, a delivery is counted or a supplier's bill is booked, the page names the next one of the list you came from: **Next: Order 57: check and book the payment**. Press it, or **Return to** the list. Lists of work show who has waited longest first.
- **Accounts** see **Payments to book** there: each row opens a draft Payment Entry in one press. This shows only where a shop's connection has Make Payment Entries ticked. **Suppliers' bills to write down** and **Suppliers' bills to pay** follow. **A storekeeper** sees **Orders to pack** and **Delivery Notes to hand over or send out**; each row opens its Sales Order or its Delivery Note.
- **Is a product in the shops?** says for each shop whether it has the product: The shop has it, On its way, Not sent yet, The shop did not take it, Not sure it arrived, Taken off this shop's list, Not for this shop. "The shop has it" means the shop accepted it; look at the shop to see what customers see. It also says when a newer version waits, when an update is tried again by itself, and why a shop did not take one. A PIM Manager finds those products on My Work of the PIM and sends them again there, to that shop only. For a product stopped in the PIM it says Off sale since, Waiting to be sent, Not shown by the shop, or May still be on sale: then take it off sale at that shop by hand.

### The full lists and counts

In the menu, **Daily > Orders and Shops** is that page. (**My Work** is the first page of the PIM.) Everything else is under a closed heading: press the heading to open it. **Watching > All Counts** opens **Store App Overview**, with every count:

- **PIM Manager and System Manager:** every count and every card; the menu lists everything.
- **Sales Manager:** the counts Store Orders Needing a Person and Payments to Check; the cards **Orders** (Store Orders, Store Customers) and **Stores and prices** (Markets, Store Price Lines); the same in the menu, with Sales Regions after Markets.
- **Sales User:** the same two counts and the card **Orders** (Store Orders, Store Customers).

A Sales Manager is also told when orders wait: the bell (top right) says "The store app has something for you"; click the message and the list of orders waiting for a person opens. Typing **Store Order** in the search bar at the top, and choosing **Bridge Store Order List**, still works too.

## What is switched off, and who switches it on

Each switch is off until the person named switches it on, on Frank's word. Unticking it stops that part at once; nothing is lost.

| What | Where | Who |
| --- | --- | --- |
| Sending anything to a store | the store's External Instance in the PIM: Enabled, and Outbound Mode set to Live | PIM Manager |
| | the store's Store Connection: a key made for Read and Write, What the Key May Do set to Read and Write, and **Sending to This Store Is Allowed** ticked | System Manager |
| A product's search title and description to the store | Store Connection, Search Title and Description: **Send the Search Title and Description To** (None means not sent) | System Manager |
| A product's words for a country, region or city, and for one shop alone, to a WooCommerce store | Store Connection, Words for Places: **Send Words for Places and for This Shop**; the shop also needs a helper file (`docs/SENDING_PRODUCTS.md`) | System Manager |
| Each shop's own words and search phrases to a Medusa store | Store Connection, Products, Each Shop's Words, Each Company's SKU and Wholesale: **Send Each Shop's Own Words** (`docs/MEDUSA.md`) | System Manager |
| Only the words for the country a shop sells in | the same section: **Send Only the Words for This Shop's Country**; the connection needs a Market | System Manager |
| Each company's own SKU: to a WooCommerce shop as the product's SKU, to a Medusa store beside each seller | the same section: **Send Each Company's SKU**; at a WooCommerce shop the connection names its Company for Orders, at a Medusa store only with Several Companies May Sell the Same Product | System Manager |
| Above the last quantity price, that price still holds, and the shop is told where wholesale begins. Give every quantity price before the last one its last quantity (Max Qty) too: one left open holds again where a later one ends, so that more pieces cost more each, and no wholesale begins. The connection's note **What Was Found** counts such items | the same section: **Say Where Wholesale Begins**; only where quantity prices are sent | System Manager |
| Copying approved pictures to the public picture store | **Channels > Picture Store**: **Copy Approved Pictures to This Store** | System Manager |
| Reading the store's orders every hour | Store Connection, Orders: **Read Orders Every Hour** | System Manager |
| Stock figures to the store | Store Connection, Stock: **Send Stock Figures to This Store** | System Manager |
| Prices to the store | Store Connection, Prices: **Send Prices to This Store**. Read the report **Shop Prices Beside ERPNext Prices** first (Bringing in, on the same page): it says for each product what would change. The first price that differs from the shop's waits in Outgoing Changes; tick the ones that are right and press **Try again now** | System Manager |
| Prices also to the shop's products that ERPNext has and the PIM does not | the same section: **Send Prices Also to Products That Are Not in the PIM**, after **Bring in products** (`docs/PRICES.md`) | System Manager |
| The daily comparison with the store | Store Connection, Regular Comparison: **Compare Every Day** | System Manager |
| The Delivery Engine's details on each order | Store Connection, Delivery: **Keep the Delivery Engine's Details** | System Manager |
| Telling the store an order is delivered | Store Connection, Delivery: **Tell the Store When an Order Is Delivered** | System Manager |
| Telling a Medusa store that an order is ready to collect, and that it was collected | Store Connection, Orders the Customer Collects: **Tell the Store When an Order Is Ready to Collect** | System Manager |
| A paid order's Sales Order submitted by the store app | Store Connection, Paid Orders: **Submit a Paid Order by Itself** | System Manager |
| Holding a new product until the shop has a checked delivery set-up | Store Connection, Delivery Set-ups: **Hold New Products Until Delivery Is Set Up** | System Manager |
| Wholesale group prices to the store | Store Connection, Wholesale and Quantity Prices: **Send Group Prices to This Store** | System Manager |
| Bulk prices ("5 to 20 pieces: 320 each") to a shop with B2BKing | Make them in ERPNext as Pricing Rules that name the shop's price list. Then Store Connection, Wholesale and Quantity Prices: **Send Quantity Prices to This Store**, and **B2BKing Takes Them as Prices** after looking in the shop (`docs/WHOLESALE.md`) | System Manager |
| Customers' wholesale groups from the store | Store Connection, Wholesale and Quantity Prices: **Set Customers' Groups from the Store** | System Manager |
| A market for a store | Store Connection, Market: **Market** | System Manager |
| A market's draft Sales Orders tagged with its place | Market: **Sales Region** (it tags nothing while ERPNext has no Sales Region accounting dimension, or has it switched off; the go-live set-up makes it) | System Manager |
| New PIM products with their ERPNext Items (Take in as new) | PIM Settings, ERPNext Items: **The PIM Makes ERPNext Items** | PIM Manager |
| What a shop's customers asked for and could not get, as Customer Requests | Store Connection, Orders, What Customers Ask For: **Receive Customer Requests from This Store**, with **The Shop's Login for Customer Requests** (`docs/CUSTOMER_REQUESTS.md`) | System Manager |
| A WooCommerce shop reads the company's closed days and delivery times from ERPNext | Store Connection, Delivery and Payments, The Company's Delivery Days and Times: **Let This Shop Read the Company's Delivery Days and Times**, with **The Shop's Login for Reading Them** (`docs/COMPANY_SETTINGS_FOR_SHOPS.md`) | System Manager |
| A Medusa store is sent each company's closed days and delivery times from ERPNext | Store Connection, Delivery and Payments, The Company's Delivery Days and Times: **Send the Company's Delivery Days and Times to This Store**. Tick it only once the people who look after the Medusa server say that it takes them (`docs/COMPANY_SETTINGS_FOR_SHOPS.md`) | System Manager |
| Staff sign-in with AccessLobby | **AccessLobby Settings**: **Let Staff Sign In with AccessLobby** (`docs/SIGN_IN.md`) | System Manager |
| Reading WoodMart's quantity discounts | a small addition to the store: on the staging shop since 5 December 2026, on no other shop | Frank decides, for each shop |

The one thing that starts switched on is the alerts in the bell ("PIM Manager: the overview and the alerts").

## Sales Manager and Sales User: store orders

A Sales User may read store orders and store customers. The buttons on a store order are a Sales Manager's (or a System Manager's). The Store Connection is not yours to open: it holds the store's key. Anything that needs it, ask a System Manager.

### What each state means

**Store Orders** lists every order read from a store, with its **State**. The line at the top of each order says the same in a sentence, and what to do next.

| State | What it means | What to do |
| --- | --- | --- |
| Waiting | No draft Sales Order yet, or the store has not been paid yet. An order paid by Mobile Money or a transfer that somebody at the shop still has to confirm says "The shop is waiting for this order's money ... Pack nothing for it yet." | Once it is paid: **Make its draft Sales Order** on the order. For an order that waits for its money: nothing is confirmed here. The first page of Orders and Shops counts these orders under **Orders that wait for their money**. Whoever confirms payments looks for the money in the account it was sent to, then confirms or refuses the payment in the shop's own admin. At a WooCommerce shop, **Open this order in the shop** on the order's page opens it there in a new tab, with your own login at the shop. The transaction number that the customer typed may stand only there: a shop writes it on the order when somebody confirms the payment, so ERPNext shows it on the draft payment and not before. Where the shop has its own list of Mobile Money payments, confirm in that list and leave the order's status alone. Once it is confirmed, its draft comes with the next reading; once it is refused, the order is Not for ERPNext and needs nothing |
| Made | A draft Sales Order exists, with the store's total | Open the Sales Order, check it, submit it |
| Needs a Person | The store app has stopped. **What Needs a Person** says why | Put it right, then make the draft again; or deal with it by hand |
| Dealt With by Hand | A person did what it needed. **What Was Done** says how | Nothing; or, where its Sales Order is submitted, its Delivery Note (the line at the top says so) |
| Not for ERPNext | Cancelled, refunded or deleted at the store before anything was made | Nothing |

To narrow the list, use the State box, type an order number in the Order Number box, or type part of a store's name in the **Store Name** box.

A sale at a shop's own till is not in this list: the customer has the goods, so there is nothing to pack. A shop whose till sales are to be booked here has **Make Draft Sales Orders for Till Sales Too** ticked on its Store Connection by a System Manager. Such an order's draft Sales Order then says "sold at the shop's till, so the customer already has the goods": do not send it again.

### Make the draft Sales Order

1. Open the store order (State Waiting).
2. Press **Make its draft Sales Order**, top right. The State becomes Made, and the **Sales Order** box names the draft.
3. Open the Sales Order from that box. Check the customer, the lines and the total. **Customer's Purchase Order** says "Store order" and the store's order number. When the store said how the customer chose to receive the order, or the customer wrote a note, the Sales Order's activity, at the foot of the form, says so: "From the store: delivery method ..." and, where the Delivery Engine's details are kept, "From the Delivery Engine: ...". These notes change nothing in the lines or the total.
   For an order of a WooCommerce shop that works with the Delivery Engine, **Delivery Date** is the last day the shop promised the customer. **Where it goes** at the top of the form says it too. Does it say "(the Sales Order says ...)" behind the day? Then the shop moved the day after the Sales Order was submitted: go by the shop's day, and put it right with **Update Items**.
   For a Medusa order sent Same-day or Next-day, **Delivery Date** is the day the customer was promised, worked out from when they paid (Sundays and closed days are passed over), and the activity says "Promised for ...". Where the activity also says **"The shop's own words gave the customer ..."**, your company's settings or closed days moved the day later than the shop told the customer: tell the customer the new day. Any other choice shows the order's own day: agree the day with the customer.
4. Submit it as usual. The store app does not submit it for you, unless a System Manager has ticked Submit a Paid Order by Itself for the shop ("A paid order that submits itself", below).

Every store order says where it came from, on the Sales Order and on everything made from it: **Sales Channel** (the storefront, for example CETECH web store, Matlao app or CETECH Woo), **Commerce platform** (Medusa or WooCommerce; ERPNext till or ERPNext desk for sales typed in ERPNext) and **Store order number** (the platform's own number; type it in the list's filter to find every document of that order).

When you submit the shop's Sales Order of an online order, its activity says, for each business whose goods are on it, how they reach the customer:
- "... supplies this order": that business has **Supplies the shop per online order** ticked on its Company form. The shop's Purchase Order to it is made, and the business has a draft Sales Order to check, submit, deliver to the shop and invoice. Wait for its delivery before delivering to the customer.
- "... come from the shop's own shelf": the box is not ticked. Deliver from the shop's shelf as usual; nothing is sent to the business.

### A business's own view: Shop Sales of Our Goods

Staff of a supplying business open the report **Shop Sales of Our Goods** and choose their company and the days. It lists what the shop sold of their goods, at the till and online, with storefront, platform and store order number, and what is due to them before VAT at today's transfer price. The line at the top says whether their company's box is ticked and what that means. It is for reading: the invoices to the shop are what is owed.

### Invoices between a business and the shop are exact to the pesewa

An invoice or order between a business and the shop (the customer or supplier is one of our own companies) is not rounded to whole cedis: 116.39 stays 116.39, so the weekly statement and both companies' books agree line by line. The box Disable Rounded Total is ticked by itself; leave it ticked. Till sales and invoices to customers still round to whole cedis as before.

### Supplies the shop per online order (System Manager or Accounts Manager)

On a supplying business's **Company** form. Tick it only if that business keeps the stock for its online sales and delivers them to the shop itself. Leave it unticked if the shop sells its goods from the shop's own shelf. The help text under the box says the same. Either way a sale is invoiced to the shop only once.

The store's total is never changed. Each line keeps the price the store accepted, after the store's discounts, so a web order at a quantity price arrives at that price. If ERPNext's total would not match, the draft is kept and the order waits for a person, naming both totals.

The line at the top of an order names only the buttons you have. A Sales User, or a PIM Manager, has none of them, and reads who does it instead, for example "a Sales Manager makes its draft Sales Order". A System Manager is also told about **Make draft Sales Orders** on the Store Connection, which makes the drafts of all of a store's waiting orders at once; only a System Manager can reach it.

### An order that waits for a person

Read **What Needs a Person**. The usual causes:

| What Needs a Person says | What to do |
| --- | --- |
| A product of this order is switched off in ERPNext | Is it the same product, and do you sell it? Then press **Switch it on in ERPNext** and Yes: the product is switched on and the draft Sales Order is made. Without the right to change products, ask whoever looks after the stock items |
| Which version did the customer buy? | The shop's product has the code of a product with versions, such as colours; the page names the versions. At the shop, give the product the code of its version as SKU, then press **Read the order from the shop again**. If the order does not say which version, ask the customer |
| ERPNext does not know this product | It is in ERPNext under another code: press **Open the product in the shop**, give the product that code as its SKU there and save it, come back to the order and press **Read the order from the shop again**. The page names what ERPNext has under the shop's own number of the product (a whole catalogue was once brought in that way) and, where there is none, a product of the same name: compare the names, and do not add it a second time. Is it that one? A System Manager presses **It is ...** instead of changing the shop: it counts for every later order too. It is not in ERPNext: press **Add it to ERPNext**, choose its group and unit, and save: the draft Sales Order is made. At a Medusa shop the codes come from the PIM: a PIM Manager matches the product, then press **Make its draft Sales Order** |
| ERPNext does not know how many are in one Box (or Roll, Bundle) | The shop sells the product by the box and ERPNext counts pieces. The product had a unit for that and has it no more. Press **Add the unit Box to it**, write the unit and how many are in one under Units of Measure, and save. Come back to the order and press **Read the order from the shop again** |
| ERPNext has two products for this one | One stands under the product's number at the shop, the other under its SKU, and both can be sold. The page names both, with how many ERPNext counts of each. Look which one it is, usually the one with stock, then press **It is ...**: from then on every order of this shop takes that one, and the draft Sales Order is made. A System Manager may press it; who may not reads whom to ask |
| Its products are in order now | Somebody put the product right in the meantime. Press **Make its draft Sales Order** |
| The shop's order could not be taken over | ERPNext refuses something that stands on the order at the shop, and the page names it. ERPNext has the order's number only. Press **Open this order in the shop**, correct what is named there, then press **Read the order from the shop again**: the draft Sales Order is made. The other orders are not held up by it |
| ERPNext refused the draft Sales Order | Read the reason after it, such as a price below its floor. Put that right, then press **Make its draft Sales Order**. Nothing was half made |
| The line ... carries the SKU ..., which is the SKU of ... for this item, but this order is in the books of ... | The line names one company's own SKU, and the order stands with another company. Check at the shop who sold it. If it is a sale for ERPNext, make its Sales Order by hand for the right company, then press **Dealt With by Hand** |
| The store marks this order "..." , which the store app does not know | A state that another add-on at the store uses (a delivery service, a till). Check the order at the store. When the store moves it on, the next reading puts it back to Waiting by itself. If it is a sale for ERPNext, make its Sales Order by hand; then **Dealt With by Hand** |
| No account for a delivery charge or a tax | A System Manager chooses the account on the Store Connection (or on its market). Then press **Make its draft Sales Order** again |
| The totals differ | Read both totals. Make the Sales Order by hand if needed, then **Dealt With by Hand** |
| Cancelled or refunded at the store after the draft was made | The order says **Cancelled or refunded at the shop**. Press **Cancel or change the Sales Order** and follow "When money goes back to a customer" below, then **Dealt With by Hand**. **The payment is right** is not offered for such an order, and accounts do not book its draft Payment Entry as it is |
| The shop changed this order | Somebody at the shop changed the order after its Sales Order was made (a piece more, another product, another delivery charge), which a shop allows while an order waits for its payment. The page says what differs, for example "Hammer 500 g: 3 at the shop, 1 on the Sales Order". Is the Sales Order still a draft? Check that the customer paid what the order costs now, then press **Make the Sales Order again** and write what you checked: the draft is deleted and made anew from the shop's order. Is it submitted already? Press **Change the Sales Order** and use ERPNext's **Update Items** there; once both say the same, press **The payment is right**. Is only the amount different, such as the delivery charge? Accounts put that right on the customer's invoice |
| Paid in another currency than the market's, or the store's currency is not known yet | Check the order at the store. A System Manager or PIM Manager presses Test the connection on the Store Connection when the message asks for it; make the Sales Order by hand if it is a sale for ERPNext, then **Dealt With by Hand** |

**Dealt With by Hand.** Once you have done what the order needs, by hand in ERPNext or at the store, press **Dealt With by Hand** on the order. It asks "What did you do?": write it in a few words and press Submit. The State becomes Dealt With by Hand, the order leaves the count of orders waiting for a person, and no Sales Order is made from it. Who, when and what are kept on the order. Where its Sales Order is submitted (you put it right and submitted it yourself), **Make its draft Delivery Note** is still offered on the order, with the delivery details, and the line at the top says so; where its Sales Order is cancelled, or there is none, the line says nothing more is made from it. An order you dealt with by hand does not come back to you unless the shop does something new with it, such as one more refund.

**Many at once.** In the Store Orders list, tick the orders, choose **Actions > Dealt With by Hand**, write one note for all of them and press Submit. At most 500 at a time. A ticked order that does not wait for a person is left as it was; the answer counts both, for example "Marked as dealt with: 1. Left as they were, because they did not wait for a person: 1."

### Payments to check

An order waits with **Payment Needs Checking** ticked when its payment reference is also on another order, when the shop had put it on hold because too little was paid by card (or in another currency), when the shop calls it Failed although it was paid before (the customer had two payment pages open), when the store refunded part of it, when the store's staff changed it after its Sales Order was made, or when it says it was paid by Paystack but holds no payment reference. Where a System Manager has switched the Paystack check on, it also waits when Paystack does not hold the payment or took another amount; the order says which, and **Check the payment with Paystack** asks again. Cash on delivery does not wait for this.

1. Check the payment in Paystack.
2. On the store order, press **The payment is right**. It asks "What did you check?": write it and press Submit.
3. The order goes back to Waiting. Press **Make its draft Sales Order**.

Unless a System Manager has switched on draft Payment Entries for the store, the store app records nothing as paid in ERPNext. Where it is on, submitting the Sales Order makes a draft Payment Entry; an Accounts User checks it against the money received and submits it.

### When money goes back to a customer

The store app never sends money back and never makes a credit note. A refund has two halves, and both are done by people: the money at the store, and the books in ERPNext. When the store refunds a Medusa order after its draft was made, the store order goes to **Needs a Person** and says so.

1. Write on the order what the customer wants (When a customer comes back about an order, below). Agree the refund with whoever decides it in your business, and make it at the store (or in Paystack, or by Mobile Money). Write down the amount and its reference.
2. The store app reads the refund at the store and the order's page says what comes next. What it is depends on how far the order went:

| How far it went | What to do in ERPNext |
| --- | --- |
| It was cancelled, and the shop shows no money given back | Accounts book the payment, then **Give the customer their money back**: open the order in the shop and refund it there. Given back by Mobile Money already? Enter it there as a refund made by hand. After the next reading, **Write down the money that went back** |
| All of it was cancelled or refunded | One press on the order's page: delete the draft, cancel the Sales Order or close it (An order the shop cancelled, below) |
| Part of the money went back, and not everything has left | The order asks **Does the customer still get all the goods?** Yes (a discount, a late delivery): press **The payment is right**, and accounts credit the money once the order is invoiced. No: press **Change the Sales Order** first and take out there what the customer does not get (**Update Items**, or the rows of a draft). Then the page says **The shop gave money back, and the Sales Order is smaller already**: press **The payment is right**. If the payment was not booked before that, accounts read **The payment is larger than its Sales Order now** and press **Fit the payment to the Sales Order**, then book it, then **Write down the money that went back** |
| Goods came back, or the customer keeps them for less | Nothing on the Sales Order. The line says what came back, what the customer wanted and how much the shop gave back: is that right? Then press **The payment is right** |
| It was invoiced already | Accounts find the order under **Customers' invoices**, with the credit note filled in, for goods that came back and for money that was given back without goods (step 10 below) |

3. If a payment was recorded, accounts write down the money that went back, from the same list, with the refund's reference.

### The Delivery Engine's details and the draft Delivery Note

Only where a System Manager has ticked Keep the Delivery Engine's Details on the store's connection.

- The store order has a section **Delivery, as the Delivery Engine Recorded It**: delivery or pickup, the delivery option, the estimate, the charge quoted, the area and zone, cash on delivery, the pickup location, and whether the Delivery Engine has made its own shipment.
- Once the Sales Order is submitted, press **Make its draft Delivery Note** on the store order. ERPNext's own Delivery Note opens, with the message "Draft Delivery Note ... made. Check it and submit it. The delivery details are in its Instructions box, under More Info, Additional Info." The delivery details, and for cash on delivery the amount to collect, are in that **Instructions** box (on the **More Info** tab, in the section **Additional Info**, which ERPNext keeps folded: open it). Check it and submit it. Pressed again, the button opens the same draft. The line at the top of the store order says what comes next and who does it; once all of it is delivered it says "All of it is delivered. Nothing more needs doing here." and the button is gone.
- Pressed before the Sales Order is submitted, it answers "The Sales Order ... is not submitted. Check it and submit it, then make its Delivery Note." When the Sales Order is on hold or closed, the answer says which choice under Status on the Sales Order lets it go ahead (Resume, Re-open). ERPNext offers those to a login that may submit Sales Orders (Sales User, Sales Manager); a login that may not is told so, and whom to ask: "Your login may not re-open it: if something is still to be delivered, ask someone with the Sales User or Sales Manager role to open it and choose Status, Re-open. Then press this button again."
- It needs ERPNext's **Sales User** or **Stock User** role as well. Without one, the button is not there, and the line at the top says: "Ask someone with the Sales User or Stock User role to make its Delivery Note: your login may not make Delivery Notes in ERPNext." The on hold and closed answers then end the same way, in place of "press this button again".

When a System Manager has also ticked Tell the Store When an Order Is Delivered, submitting the Delivery Note that delivers the whole order tells the store the order is completed, through the send list. **The store then emails the customer its Completed order email.** A part delivery tells the store nothing.

Where that box is not ticked, somebody sets the order to **Completed** in the shop. Once all of a paid order has left, and no run or Shipment says that it is still on its way, the order's page says so: *All of its goods have gone, and the shop still says "Processing"*. Press **Open this order in the shop**, set the status to Completed and press Update. The sentence is gone as soon as ERPNext has read the order again, within a few minutes.

### An order from paid to handed over, step by step

The same line stands on the order's page and over its Sales Order, Delivery Note and Payment Entry in ERPNext. It names the order, its steps, the one thing to do next and who does it. Follow its main button.

1. **Sales staff: check the Sales Order.** Open the order from Sales Orders to check. Press **Check and submit the Sales Order**, compare it with the shop's order, then press **Submit the Sales Order** on its line. ERPNext asks once more. Submitting holds the goods for the customer; it books no money.
2. **Accounts: book the payment.** Open the order from Payments to book. Check the amount, the account and the reference against the shop's payment, then press **Book the payment**. ERPNext asks once more. The store app never books a payment itself. Book it before you make the order's Sales Invoice: ERPNext then takes it off the invoice. Was the invoice booked first? ERPNext then takes the money against the invoice only: press **Put it on the invoice** on the payment's line, and book it.
3. **Storekeeper: pack it.** Open the order from Orders to pack. The row names the delivery the customer chose, so take first what goes today. At the top of the form stands **Where it goes**, with the person who gets the parcel, the phone number and what the customer wrote, for example the bus station; it stays there after the goods left, for when you phone them. A parcel may go to somebody else than the customer on the form: go by this line. **Print the paper for the parcel**, where you see it, prints all of that without prices, once the Delivery Note is saved. Pack the goods, press **Make its Delivery Note**, check the quantities, then press **Save the draft Delivery Note**. Nothing leaves stock yet. Goods with a serial number: press **Write which pieces you packed** and copy the numbers from the pieces in the parcel, because the customer's guarantee and a return go by them. Goods with a batch: the line says which batch to pack ("Pack these: 2 of batch ..."), and that one is booked out.
4. **An order the customer collects:** once the goods are set aside, press **Ready to Collect** (below): the storekeeper who packed it, on its Sales Order or its Delivery Note, or sales staff on the order's page. When the customer comes, open the order from Delivery Notes to hand over or send out, or from Waiting to be collected, and press **Hand it over**. That submits the Delivery Note: the goods leave stock and the hand-over is recorded, once.
5. **An order that is delivered:** when the goods leave, open its Delivery Note and press **Send it out**. Where a rider's run or a courier's Shipment names the Delivery Note, the order also says whether it has arrived. 
6. **When a courier brings it** (a login with the Stock Manager role): the first page has **Parcels with a courier**. Open the row and follow the dark button: fill in the Shipment and save it, press **Say it is with the courier** when the parcel is handed over, and press **The customer has the goods** once the courier says so. A signed slip or a photo can be attached to the Shipment.
7. **When the delivery failed:** press **The delivery failed**. Then either **Send it again**, which asks for the day the courier collects it and keeps the same Shipment, or **Book the goods back into stock**, which opens a return: check it, save it and submit it. Fewer pieces with a serial number came back than went out? You are asked to tick the ones that did. After that the order asks you to agree with the customer first, and leads to a new Delivery Note if they still want the goods. For a parcel the courier lost, set Tracking Status to Lost in the form and save; what happens next is a person's decision.
8. **When a customer brings goods back:** somebody writes on the order what the customer wants (below), and a storekeeper presses **Take the goods back** on it. Once the return is booked the goods are in stock again, and the order leaves the packing list and stands under **Goods that came back**. Did nobody write down what the customer wants? Then sales staff are asked: press **Nothing more is sent** and write what you agreed, or **Send it again**, which makes a new Delivery Note. ERPNext closes the Sales Order with the first; Status, then Re-open, on the Sales Order takes that back. Has the customer kept part of the goods? Then accounts book the invoice for those first.
9. **Accounts: write the customer's invoice.** Until it is booked, the sale and its VAT are not in the books. Once the goods have left and the payment is booked, the order stands under **Customers' invoices**. One press on the row opens the invoice filled in. Check it, press **Save the invoice**, then **Book the invoice**. A payment that is booked for the order is taken off by itself. Did the goods leave in an earlier month? The line says so and how to date the invoice. Money that comes later, such as cash paid at the door, stands last in the same list: open the row when the money is there and press **Write down the payment**.
10. **Accounts: when something went back after the invoice.** Goods that came back, or money that the shop gave back without goods, stand first in **Customers' invoices**. Press the row, check the credit note, save it and book it. For money without goods it is filled in with exactly what was given back, its part of the delivery fee and the VAT included, and the goods stay with the customer. For goods that came back, was the delivery fee not given back? Type 0 in its row under Taxes and Charges before you save. A credit note moves no money. If the invoice was paid, press **Write down the money that went back** and write the reference of the refund. The same money is not asked for twice when the goods come back after it.

### When our own rider brings it

Only where the Dispatch Board is switched on.

1. **Storekeeper: make the run.** Once the parcel is packed and its Delivery Note is submitted, press **Send it with a rider or a courier**, or open **Dispatch Board** on the first page. Tick the orders that go together, choose the rider, press **Make the run of …**. An order without an address can not go: ask sales staff to write one on the customer.
2. **Hand over the parcels.** Compare each parcel with the address on the page, then press **The rider leaves now**. Send the rider the link with **Send it by WhatsApp** or **Copy the link**. It is shown once; if it gets lost, press **Make a new link**, and the old one stops. Is a delivery code asked for? Tell it to the customer, not to the rider.
3. **Rider: say at each door how it went.** Open the link on the phone; no password is needed. Press **The customer has it**, type the code and the cash if the page asks for them (0 if the customer gave nothing). Nobody there? Press **I could not deliver it** and say why. After the last door the page says which parcels go back to the shop and how much cash you hand in.
4. **The rider rings instead:** open the run, press **Say how it went** at that order and write it down.
5. **A parcel that came back** stands first on the Dispatch Board, with why. Agree a new day with the customer, then send it out again with a rider or a courier. If they do not want it any more, press **Book the goods back into stock** on the order.
6. **Accounts: count the cash.** **Riders' cash to count** stands on your first page. Open the run, press **Count the cash** and type what you counted. It agrees: it is booked. It does not: nothing is booked, and you read at which orders it can be. Ask the rider, correct that Payment Entry, count again.

Made a run by mistake? **Not this run after all** takes it back while nothing is written down on it. Did the customer get the goods some other way? Tick the order and press **The customer has it already**.

### When a customer comes back about an order

A customer rings, writes or stands at the counter. Open the order (search for its number or the customer's name in Orders and Shops) and press **Write down what the customer wants**, at the foot of its page or of the line over its Sales Order and Delivery Note. Choose what they want, type how many of which goods, and write their own words. The window says what happens then, and its button is named after it. What you wrote stays on the order, where everybody who opens it reads it. Nobody is told by it: the order goes to the list of whoever acts next.

| The customer wants to | What happens next |
| --- | --- |
| **Cancel the order**, before anything left | Sales staff press **Stop the goods**: the Sales Order is on hold and ERPNext lets nobody send them. Cancel the order at the shop and give the money back there. Does the customer want it after all? **The customer wants it after all** lets it go on |
| **Bring goods back and get the same again** | The storekeeper takes the goods back, then presses **Send it again** |
| **Bring goods back and get the money back** | The storekeeper takes the goods back. The order then says **Give the money back at** the shop. Once the store app has read the refund there, press **Nothing more is sent** |
| **Bring goods back and have something else** | As for the money. The customer orders the other goods at the shop as a new order |
| **Have it repaired or replaced under its warranty** | A login with the Maintenance User role gets ERPNext's Warranty Claim, filled in. When it is done press **Say that it is settled** and write what was done: it stands on the order too. A claim moves no stock. Is it replaced? Write on the order that the customer brings it back and gets the same again |
| **Keep the goods and get part of the money back** | The order says **Give part of the money back at** the shop until the store app has read there that it went back |
| **Something else: a question or a complaint** | The words stay on the order. Ring or write to whoever answers the customer |

- **Taking goods back** (storekeeper): the order stands under **Customers who came back about an order**. Look at the goods and count them, press **Take the goods back**, check the draft return and press **Book the goods back into stock**. Press **Some are broken** first for pieces that cannot be sold again: they go to the warehouse for damaged goods, where nobody sells them. What happens to them there is for a person to decide; nothing in the store app asks for it.
- **The store app never sends money.** Money goes back at the shop, by whoever may do that there.
- **Whoever checks payments** looks at each refund once: the line says how much went back, which goods came back and what the customer wanted.
- Nothing is lost when the wrong thing was written: **The customer keeps them after all**, **The customer wants it after all** and **Nothing goes back at the shop** end what was asked for, with your words.

### An order the shop cancelled

When the shop cancelled an order or gave all of its money back after its Sales Order was made, three people each have an end of it. Each finds it on the first page.

1. **Sales staff:** press the one dark button on the order: **Delete the draft Sales Order**, **Cancel the Sales Order**, or **Close the Sales Order** where goods went out and came back. Are the goods still with the customer? Then the line says to ask for them first; a Sales Manager can press **The customer keeps the goods**.
2. **Storekeeper:** a parcel that was packed already stands under **Parcels that stay here**. Put the goods back on the shelf and press **The goods are back on the shelf**: that deletes the draft Delivery Note. Where your own riders or couriers bring the goods, a parcel whose Delivery Note is submitted stands there too until somebody takes it: keep it here, and book the goods back into stock from its page.
3. **Accounts:** a draft payment stands under **Payments to book**. Did the money come in? Take it off the cancelled Sales Order where the line asks for that, and book it; the money that went back is written down next, from **Customers' invoices**, with the refund's reference, and the store app sets the two against each other. Did none come in? Press **No money came in: delete the draft**.

**Only one button is dark**, here and at the top of ERPNext's own form. If you have just changed something on the form it is ERPNext's **Save**; otherwise it is the one on the line. When none is dark there is nothing for you to do on that document.

Once the goods have left, the line says **Sent out** or **Handed over**. It says "Nothing more needs doing" only when that is so: while the payment is not booked it says "Its payment is still to book", and accounts find the order under Payments to book. The same goes for its invoice and for money that is still to come in: accounts find both under Customers' invoices.

If the line says "ERPNext does not let your login read this customer's address" (or, on a Purchase Order, "this supplier's address"), the button to make or submit that document is not there for you: ERPNext would refuse it. Do what the line says: someone with the role it names does that step, or a System Manager lets your role read addresses. Everything else on the line stays yours.

**The customer wants it at another address.** Change the address on the order in the shop: the page and the forms have a button that opens it there. After the next reading, a few minutes later, the new address stands on the Sales Order, on the Delivery Note and on the rider's page, and the line says so: "The address changed at the shop on 5 Jan, 10:12. Before: ...". Then do what the line says: print the paper for the parcel again if it was printed before, ring the rider if they have the parcel, and look at the delivery the customer paid for if the new address is in another region. Goods that a courier took already go to the old address: ring the courier and tell the customer. Did somebody put another address on the Sales Order by hand? It stays, and the line asks you to find out from the customer which one is right.

**The customer pays when the goods arrive (cash on delivery).** Such an order is not paid when you pack it. The lists say "not paid yet: collect GHS 39.00", and so do its page, its Sales Order, its Delivery Note and that note's Instructions (More Info tab). The printed paper does not say it: tell whoever brings the goods, or write the amount on the paper. Once the goods are gone the order goes on naming it until the money is booked: accounts write the customer's invoice, which stands on their first page, and write the money down on it when it is in. At a WooCommerce shop, set the order to Completed only then. Do the goods go in more than one parcel, or does the customer collect a part of them? Then each Delivery Note says how much to collect with it, and together they come to the order's total.

**The goods are not on the shelf.** The till can sell the last piece while a web order for it still waits, because the customer at the till has it in hand. The order then says so before anybody promises or packs it: how many it needs, how many ERPNext counts there, what a supplier still brings, and which other store of the company has some. While its Sales Order is a draft, ask whoever keeps the store whether the goods can come. If they can, check and submit it: the customer waits for them. If not, agree with the customer and cancel or refund the order at the shop. Once it is submitted, look on the shelf first, because the count can be wrong. In Orders to pack such an order stands last and names the goods.

**They are there: count them.** With the right to make a Stock Reconciliation in ERPNext (its Stock Manager role), the order, its Sales Order and its Delivery Note have this button. A window names each product that is short. Type how many are in the store now: all of them, also those for this order and those set aside for others. Where ERPNext does not know what one cost, type that too; a number that stands there says where it comes from, and an estimate is called one. Leave a product empty to leave it out. **Book what I counted** books them into stock, and the order goes on. If somebody sold or booked some while you counted, nothing is booked and the window says so: look once more. Goods with serial numbers or batches are counted with ERPNext's own Stock Reconciliation, which asks for them.

**They are not there: ask for them.** Sales staff, whoever packs and buyers have this button on the same page once the Sales Order is submitted, beside the other one for whoever may count. Look on the shelf first: the button asks whether you did, and says how many it asks for. The goods go onto the buyer's list: one draft Material Request that collects what the company's orders lack, so that a buyer orders them together. It asks for no more than is missing: what is on order already and nobody else waits for is taken off. From then on the order reads **Waits for its goods** and says where they are: on the buyer's list, still to be ordered, on order with the day they are expected, or here and still to be checked. When they are on the shelf it leads on to packing by itself.

**Only a part is there: Send what is there.** The order asks for a hammer and six pumps, and four pumps are on the shelf. Ask the customer first whether they want it in two deliveries. Then press **Send what is there** (**Hand over what is there** where the customer collects): the Delivery Note opens with the hammer and the four pumps and nothing else. Save it and send it out as usual. The draft names what follows later, and the order stays on the list for it. If you began a Delivery Note with everything on it, lower the quantities on that one instead.

**Other orders come first for these goods.** Several customers ordered the same product and there are not enough for all of them. The order names the ones that are packed before it, and how many are left for it. Press **Ask for more**, so that the buyer hears of it today and not when the shelf is empty. Is this order the urgent one? **Make its Delivery Note** still works, and the others then wait longer: tell whoever looks after the shop's orders.

**Another store of the company has them?** Then they need not be bought. The order has **Have them brought from ...** first, and asking a buyer stands beside it. A storekeeper finds the move under **Goods to bring from another shop or store**, marked "An order waits for this", takes the goods from the shelf there, presses **Save the move**, and once they are here **They are there: book the move**. The box then leads on to the order. None there after all? Press **They cannot be brought**: the order asks for its goods in another way. If the shop cancels the order meanwhile, the same place reads **Nobody waits for these goods any more**, with **Stop the move**. A store that has only a part of what the order needs? Have that part brought first. The card then asks for what is still missing, and names afterwards what comes from where.

**Another of our companies has them?** The order says so, for example "Company A has 26 of Hammer 500 g in Stores - A. They are in that company's books: do not count them here." Seeing them on a shelf is not enough: counted for this order, the same hammers would stand in the books of both companies. They are passed on instead, and each step says who does it:

1. Whoever buys presses **Have them passed on from ...** on the order. That orders them from the other company for this order.
2. Whoever checks the other company's Sales Orders presses **Submit ...'s Sales Order**, where the first press could not do that by itself.
3. Accounts find it under **Goods that pass between our companies** on their first page: **Make ...'s invoice**, save it, book it. The goods leave the other company's stock.
4. Accounts press **Take the goods in for ...**, save the bill and book it. The goods are on the shelf of the order, and **Go on with order ...** leads back to it.

Is there a sentence and no button? Then the two companies are not set up to trade with each other, or the product has no price on "Shop transfer (before VAT)": it says whom to ask.

For a buyer, a list that holds goods of an order says so ("An order waits for this") and names the order, with a way there and back. When the last of an order's goods are received, the line over the Purchase Receipt says that the order can be packed and leads to it.

When a shop takes such an order back, its goods leave the buyer's list while that is a draft. Has buying taken it over already, close the Sales Order instead of cancelling it: ERPNext does not cancel an order that goods were ordered for. A list on which nobody waits any more says so and asks the buyer: **Stop it: nothing is bought**, or order the goods all the same because the shop can sell them.

Payment and packing do not wait for each other. A cancelled order says so on every step that was still to come and offers nothing to press. A till cashier's login opens neither this page nor a Delivery Note: the hand-over is made by a login with the Sales User or Stock User role.

### An order the customer collects

For an order the customer collects from the shop. The store app knows it from the shop's own record of the order; where that record does not say so, nothing below is offered and the order is delivered as usual.

1. Submit its Sales Order as usual. From then on the goods are held for this customer.
2. Pack the order and set it aside.
3. On the store order, or on its page in Orders and Shops, press **Ready to Collect**. It asks "Is this order packed and set aside for the customer?", because a shop that is told may tell the customer. The order now shows **Ready to Collect Since**, **Made Ready By** and, where the shop keeps one, the **Last Day to Collect**. For an order of a WooCommerce shop with the Delivery Engine, that day is the shop's own: it appears a little later, once the shop has answered.
4. When the customer comes, submit its **Delivery Note**: that is the hand-over.

- Ready to Collect is for whoever sells the order and whoever packs it: ERPNext's **Sales User** or **Sales Manager** role (whoever may change the Sales Order), and **Stock User** or **Stock Manager** (whoever may make its Delivery Note). A storekeeper presses it on the order's Sales Order or Delivery Note, and takes it back there with **Not Ready After All**. Anyone else who opens the order is told "someone with the Sales User or the Stock User role presses Ready to Collect".
- **For an order at a Medusa store, never make the fulfilment in Medusa by hand.** There, any fulfilment of an order the customer collects reads as "ready", whoever made it, so the shop could tell the customer before the goods are set aside. The press here makes the fulfilment, with the last day where the shop keeps one.
- Pressed before the Sales Order is submitted, it answers "Its Sales Order is still a draft. Check it and submit it first: the goods are held for this customer only from then on."
- **Waiting to be collected**, on the first page of Orders and Shops, counts these orders. The ones past their last day come first and say "Past its last day to collect". **Nothing happens by itself**: phone the customer, then decide what becomes of the order. Nothing is cancelled and nothing goes back on the shelf until a person does it. Where the shop's own delivery system named the last day (a WooCommerce shop with the Delivery Engine), the line also says **ask the shop before putting the goods back**: staff at the shop may have agreed to keep the goods longer, and that later day is not shown here.
- **Pressed by mistake, or not ready after all?** Press **Not Ready After All** on the same page; it needs the same role as Ready to Collect. If no shop was told yet, the order simply waits to be made ready again. If the shop was already told, the answer says "The shop was already told that this order is ready, or may have been, and it may have told the customer": nothing is changed, so tell the customer that the order is not ready yet, and carry on once it is.
- If the Sales Order is cancelled after the press, a comment on the store order says what to do at the shop. Nothing is cancelled there for you. Once the order is cancelled at the shop too, the store order needs a person one last time and says that its Sales Order is already cancelled: if a Payment Entry was made for the order, delete its draft or book the refund, then press **Dealt With by Hand** and say what was done.
- The store app sends the customer no message. Where a System Manager has switched it on, the shop is told that the order is ready and, at the Delivery Note, that it was collected, and the shop tells the customer.
- If the order's page says "The shop was not told that this order is ready: its Delivery Engine has no shipment for it", the shop does not record pick-ups and sends the customer no message. **Tell the customer yourself that the order is ready.** Hand it over with its Delivery Note as usual.

### An order with goods to deliver and goods to collect

At a shop with the Delivery Engine the customer chooses for each product: delivered, or collected at the shop. An order can hold both. Its page then says **A part is delivered, and the customer collects the rest**, and beside each product which it is.

1. Submit its Sales Order as usual. Each line says how its goods go.
2. The page has a card for each part, with its goods by name. Do them in any order: the parcel first, or the counter first when the customer is already there.
   - **The parcel:** pack those goods only, press **Make its Delivery Note**, save it, and press **Send it out** when it leaves. The goods that the customer collects are not on it.
   - **What is collected:** set those goods aside and press **Ready to Collect**. When the customer comes, press **Make the Delivery Note for what they collect**, save it, and press **Hand it over**.
3. Goods missing for one part do not hold up the other: ask for them on their own card.
4. Accounts write an invoice for each Delivery Note. The delivery charge stands on the parcel's.

If the page says that it is not known which goods are collected, somebody changed the Sales Order so far that its lines no longer match the shop's. Look at the order in the shop, then make the two Delivery Notes by hand with **Create, Delivery Note**, each with its own goods.

### A paid order that submits itself

Only where a System Manager has ticked **Submit a Paid Order by Itself** on the shop's connection. Then a paid order's draft Sales Order is submitted by the store app, within about five minutes, when the shop says it is paid in full through a payment service, every line found its Item, the draft's total is what the customer paid to the cent, and the store app wrote no warning on the order.

- The Sales Order's activity then says "Submitted by the store app". Go on with the delivery as usual.
- When one of the rules does not hold, the draft stays a draft and its activity says why: "The store app did not submit this Sales Order by itself. ... A person checks it and submits it." The store app does not try that order again: check it and submit it yourself.
- An order that is not paid yet is never submitted for you: cash on delivery stays a draft, and a transfer or Mobile Money nobody has confirmed has no draft at all until the shop says the money is there.
- Money that somebody at the shop confirmed by hand is yours to check too: its draft is never submitted for you, even when the shop holds a payment reference for it.
- **No money is booked.** The payment's draft Payment Entry is made as before, where that is switched on, and a person in Accounts checks it and submits it.

### Store customers

**Store Customers** shows which ERPNext Customer each store customer's orders go to, from their first draft Sales Order, and the store by its name. It is filled by the store app only. With Set Customers' Groups from the Store switched on, it also shows the customer's wholesale group at the store, by its name there with its number (for example Wholesaler (49242)), and what was done with their ERPNext Customer Group (B2BKing Group at the Store is shown only when the customer has one).

### Store price lines (Sales Manager)

**Store Price Lines** (Watching, in the menu, or the card Stores and prices on the overview) lists what the store holds about wholesale and quantity prices, each line beside ERPNext, with the store by its name (Store Name). It changes nothing: you decide what to change, in ERPNext or at the store.

| Kind | What it is |
| --- | --- |
| B2BKing Rule | A published B2BKing rule, in words ("5% off, for group Wholesaler (49242), on the whole cart, when ..."). Not compared |
| B2BKing Group Price | A wholesale group's price for a product, beside the item's price in that group's ERPNext price list |
| B2BKing Group Sale Price | Listed, not compared |
| B2BKing Tiered Price | A wholesale price from a quantity, beside ERPNext's Pricing Rules for that group |
| WoodMart Quantity Discount | The store's discount from a quantity, beside ERPNext's Pricing Rules for the item (only once the store has the small addition Frank decides on) |

The column **Store and ERPNext** says Agrees, Differs, Only at the Store, Only in ERPNext, or Not Compared. Open a line: **At the Store** and **In ERPNext** give each side, for example "3% off from 10 to 20; 5% off from 21" beside "4% off from 10 to 20", and **What Was Found** says it in words. Up to Quantity says No upper limit when the price holds however many are bought; a line that covers no quantities (a group price, a rule) shows neither quantity box. A line names the ERPNext Item by its name with its code beside it, and ERPNext's Pricing Rule the same way (a long rule title is shortened, ending in "…", so that its code stays whole). B2BKing Group is shown only on a line that has one, so not on a WoodMart line. On WoodMart's and B2BKing's lines, amounts and prices name their currency ("2.00 GHS off each from 5 to 9", "11.50 GHS"). On a WoodMart line, Store's Number names the store's rule by its title as the store keeps it, and What Was Found says what was compared ("9.70 GHS each on both sides: the store's 10.00 less 3%, ERPNext's price 9.70"). Only figures in the store's own currency are compared: a Pricing Rule in another currency is for another market and is left out; a group's price list in another currency, or a store whose own currency is not its market's, gives Not Compared and says who puts it right. Nothing is compared by hand across currencies, because the store's own currency may be what is wrong. Where the price of one could not be worked out on one side, the line is Not Compared, not Differs, and says who adds the missing price. A store rule that no product's line shows has a line of its own, titled "Rule" with its number and title, saying why and what to do (for example: match its product to a PIM product; give the matched product one item switched on, with its ERPNext Item; Bring in products; or, where a rule before it has a condition the store app cannot follow, whoever looks after the shop checks the rules there). Each ERPNext Pricing Rule for everyone is on one line, WoodMart's or B2BKing's, except where WoodMart and B2BKing both start a price at its quantity: then it is on both, and both lines say that the store has two set-ups there and that what the cart charges has not been tried. When WoodMart's discounts were not read, a B2BKing line says so, rather than that the store has none. A long value ends in "…", cut after a whole word or a whole tier. The lines are as fresh as the last reading: to read them again, ask a PIM Manager or a System Manager. A Sales User does not see these lines.

### The last bulk price, for whoever buys more

ERPNext's bulk prices are Pricing Rules with a quantity from and to. Where the last one ends at 30, the 31st piece brings the full price of one back: 30 cost 324.00 and 31 cost 372.00. Our rule is that whoever buys more than the last bulk price names still pays that price, and that better prices above it are for business customers.

Open the last Pricing Rule of the item. An orange line says where its price stops, for example "This price stops at 30". Press **Let this price go on above 30**: a second Pricing Rule from 31 on, without an end, at the same price is made. It counts at the till, in the desk and in the shops from the next sale. The first rule stays as it is, and with **Say Where Wholesale Begins** ticked a Medusa shop still says that wholesale prices begin at 31. When the price of the last step changes, change both rules. The line is there only for a rule of selling on one or more items, for everybody or for a customer group, and the button only for whoever may make Pricing Rules.

### Markets

A Sales Manager may read **Markets** (Shops, in the menu, or the card Stores and prices on the overview), to see which company, warehouse, price lists, tax and Sales Region a store's orders use, and **Sales Regions** in the menu. Only a System Manager changes one.

A Sales Manager may also read **Company Settings** in the menu: the cut-off times, the days with delivery and the closed days that hold for each company, storefront, location, market and country, and under **Check a case** which of them holds for one order (see Company settings under PIM Manager). They decide the day a customer is promised, never whether a customer can order or pay.

## The till

For a cashier. The till is ERPNext's own (Point of Sale); the store app only fills in what is known and says what comes next.

1. **Start your shift.** The box **Start your shift at the till** has your till filled in, if you are named on one (POS Profile, Applicable for Users). Count the cash in the drawer, type it as the Opening Amount of Cash and press **Start the shift**. If you are named on several tills, or on none, choose the company and the till yourself.
2. **Your last shift is still open.** ERPNext refuses sales on a shift of another day. Press **Count the cash and close it** in that message, and start today's shift afterwards.
3. **Take the money.** The whole amount stands on Cash. For Mobile Money or a card, press that way of paying: the whole amount moves to it, and the screen says "The whole amount is now Mobile Money." To type another amount, press Delete until it is gone and type it with its pesewas: 3000 is 30.00. To split the payment, type the cash part that way, then press the other way of paying: it takes the rest.
4. **Packs.** Scan the pack's own barcode: one pack at the pack's price goes in the cart. When fewer pieces are left than a pack holds, the till says how many and leaves the pack out: sell the single pieces.
   **Goods with a serial number.** Scan the number on the piece, each piece once. The cart names it under the product. If the till says that a number was sold already, or stands in another warehouse, it is not for sale here: the message says whom to ask. If you press the product instead of scanning, the till takes the oldest number and asks whether it is on this piece: look, because the customer's guarantee goes by it. **Goods with a batch** need nothing from you: the till takes the oldest batch, or the one you scan.
5. **A business customer with prices of their own.** Choose the customer first. The screen then shows the prices of their list and names it; where that list is before VAT, the VAT comes on top in the Grand Total. Goods that show 0 have no price in that list, and the till refuses them: ask sales staff for a price, or sell them to an ordinary customer (Walk in). Everybody else buys at the shelf price, with its VAT inside.
6. **"Price is not set for the item."** The goods have no price in the till's price list: ask whoever looks after prices. **"... is not available under warehouse ..."**: ERPNext counts none on the till's shelf. If they lie in front of you, ask the storekeeper: they may still wait to be checked (Buying and receiving, below).
7. **An order waits for these goods.** Where a System Manager switched it on, this message says that a web order needs the piece you are selling. The sale can go on. The order itself then says that its goods are not on the shelf, for sales staff and the storekeeper.
8. **A customer brings something back.** Press **Recent Orders**: the paid sales are listed. Type the number on the receipt, or the customer's name, in the search; a sale of last week is found too. Choose it and press **Return**. The screen asks **What does the customer bring back?** Everything of the sale is filled in: press − until only what lies in front of you is left, or type the number. Tick **Broken or used: not for sale again** for goods nobody can buy any more: they go to the warehouse for damaged goods instead of the shelf. Put them with the other damaged goods and tell the buyer, because no list names them yet. The dark button says how much goes back, for example **Next: give back ₵ 25.00**. The next screen has it on the way the customer paid; give the money back that way, then press **The money is given back: finish the return**. To give it another way, press that way first, where the sale has it. Nothing comes back after all: press **Stop: nothing is brought back**. An exchange is a return first and then a new sale. Goods with a serial number are not counted: take away the tick from each number that stays with the customer. Whether goods may be brought back is the shop's rule: the screen does not decide it.
9. **Close your shift.** In the menu (the three dots) choose **Close the POS**. Count the cash, press **Go to the count** and type what you counted as the Closing Amount: ERPNext has filled in what it expects, so do not leave it unread. Press **Save**, then **Submit**. The line at the top says how the count came out.

## A customer asks for something we do not have

For sales, stock and buying staff. A customer asks at the shop, by phone or by message for goods you cannot give them: ours but out of stock, or something we have never sold. Write it down as a **Customer Request**, so that the goods are asked for once and somebody tells the customer when they are here. The whole of it, with the rules, is in `docs/CUSTOMER_REQUESTS.md`.

Nothing here sends the customer a message, takes a payment or holds goods back. A person tells the customer.

### Write it down

1. On **Orders and Shops**, press **A customer asks for something we do not have**. Or choose **Customer Requests** in the menu on the left and add one. Were you called away before you saved? The first page says **Not saved yet: what ... asked for** under that button, and one press leads back to it, as long as you did not close the window or load the page again.
2. Fill in **Customer's Name** and a **Phone** or an **Email**. Without the name the page answers "Enter the customer's name.", and without one of the two "Enter the customer's phone number or email, so that somebody can tell them when the goods are here."
3. Choose the **Item** when we sell the product already. For a product that is new to us, leave Item empty and write **What the Customer Asked For** in their own words.
4. **How Many**, and the **Shop or Store** the customer wants it at. The one of your last request is filled in already; the **Company** that would sell it follows from the shop. **Needed By** when the customer named a day.
5. Save. The request's own page opens and says what happens next: tell the customer, or who buys the goods.

With an Item and a company chosen, the form says where the Item is free to sell, for example "Free to sell: 3 at Stores, 0 at Front Shop.", and what customers already wait for. Goods that came and still have to be checked, or are on the road, are named apart: nobody can sell them yet. Goods at another of your shops are yours to offer: say so to the customer and choose that shop, or save the request and have them brought (see "Goods that stand in another store" below).

### What the request then says

| Status | What it means | What to do |
| --- | --- | --- |
| In stock, tell the customer | The shop or store you chose holds enough that nobody else waits for | Tell the customer, then press **Customer Told** |
| On a Material Request | The goods are on the company's draft Material Request, or already asked for or on order. The notes at the foot of the form say which | Nothing: a buyer checks the draft and submits it |
| Waits for the product to be added | No Item was chosen | Nothing: whoever adds products finds it on their page My Work in the PIM, and the request goes on by itself. The request's page asks you only when the product has versions: **Choose the version the customer wants** |
| Arrived, tell the customer | The goods came into the shop or store the customer wants them at | Tell the customer, then press **Customer Told** |
| In stock, the shop tells its customers; Arrived, the shop tells its customers | The goods are here for a line an online shop sent for its own customers | Nothing: nobody here has to ring anyone. The shop tells its customers and says so |
| Customer told | Somebody told them; the form says who and when | Nothing |
| Closed without goods | Closed, with the reason | Nothing |
| New | Not on any list: ERPNext refused its Material Request, or the draft was deleted. The notes say why | Put right what they say and save again, or close it |

**Customers to tell** on Orders and Shops lists the requests whose goods are here. Whoever wrote a request down also gets a note under the bell when its goods arrive.

**The goods came and were sold before anybody rang.** They may have gone over the counter to somebody else. The list then says **Look before you ring** the customer, and the request's page says how many are left. Go to the shelf. If the goods are there after all, or were kept aside, tell the customer and press **Customer Told**. If they are gone, press **Ask for the goods again**: the request goes back to whoever buys, and the customer is told once new ones come.

### The request's own page

A row on Orders and Shops opens the request's page. It answers the same questions for every request:

- **Which request**: the goods, the customer, the company and the shop or store, at the top.
- **Where it stands**: five named steps, **Asked for**, **Checked against stock**, **Ordered**, **Goods came** and **Customer told**. Each says in words whether it is done, where you are, waiting or blocked. Press a step to see what happened at it and its ERPNext records; **Back to** the present step is on it. Looking at a step changes nothing.
- **What you do next**: one button, named by what it does, with a sentence under it that says what happens when you press it. When the task is another person's, the page says **Who has it now** and how you will know the outcome. It then has at most a light way out, for a wait that rests on a mistake: **We sell it already: choose its Item**, or **It is another product**.
- **What happened**: every note on the request, with who and when.
- **Return to** the list you came from is at the top. **Every detail** opens the full form, which leads back to this page.

After **Customer Told** the page says so, and **Next: Tell ...** opens the next customer who waits to be told.

### Buying and receiving, step by step

On a Material Request, a Request for Quotation, a Supplier Quotation, a Purchase Order and a Purchase Receipt, a box at the top of the form says which customers wait for these goods (press one to open their request), what to do on this form, and the one button for it. **Back to** opens the record before it, and **Return to** leads to the request, or to the list on the first page you opened it from. A Purchase Order, and a Material Request for buying, that no customer waits for has the same box without the customers: what to do on it, the one button, and **Return to Orders and Shops**. A draft Purchase Order above the amount of an ERPNext approval rule says who approves it, and only that person is offered **Place the order**. The buttons are ERPNext's own Save, Submit and Create under plainer names. Before anything is submitted you are asked once more, in the button's words ("Put the goods into stock? After this, Purchase Receipt MAT-PRE-… cannot be changed, only cancelled."): answer **No** and nothing has happened.

| Who | The row on Orders and Shops | What the form's button does |
| --- | --- | --- |
| A buyer | **Check Material Request ... and pass it to buying**, under Material Requests to check | **Pass it to buying** submits the draft Material Request |
| A buyer | **Order the goods of Material Request ...**, under Material Requests to order: opens a new Purchase Order with the goods filled in | Choose the supplier, then **Save the Purchase Order**, then **Place the order**. **Ask suppliers for prices first**, on the new order and on the Material Request, asks several suppliers before you choose (see below) |
| A buyer | **Write down the price of ...**, or **Compare the prices, then order from one supplier**, under Suppliers' prices to ask for and compare: opens the Request for Quotation | Write down each price as it comes, then **Order from ...** |
| A storekeeper | **Receive the goods from ...** (the supplier), under Goods to receive: opens a new Purchase Receipt with the goods filled in | Count, then **Save the count**, then **Put the goods into stock** |
| A storekeeper | **Check the count on Purchase Receipt ...** for a receipt that is saved and not yet submitted | **Put the goods into stock** |
| A storekeeper | **Bring ... from ... to ...**, under Goods to bring from another shop or store: opens a new Stock Entry with the goods filled in | Take them from the shelf, then **Save the move**, then **They are there: book the move** |
| A storekeeper | **Check the goods, then put them on the shelf**, under Goods to check and put on the shelf: opens a new Stock Entry with the goods filled in | Look at the goods, then **Save what you checked**, then **Put them on the shelf** |
| A buyer | **Ask ... when the goods come**, under Goods that are late: opens the Purchase Order | Ask the supplier, then **Write the supplier's new day** and choose the day |
| A buyer | **Settle with ... what came damaged or wrong**, under Goods that came damaged or wrong: opens the Purchase Receipt they came by | **Send them back to the supplier** opens a new return with these goods filled in; then **Save the return**, then **The goods went back** |

**From the checking area to the shelf.** Your company may receive its goods into a warehouse where they wait to be looked at, such as "Goods Received, To Check". No till and no shop sells from there, so receiving is finished only once they are on the shelf. The box on the submitted Purchase Receipt says so, with **Put them on the shelf**, and the row stays on the first page until it is done. The new Stock Entry has what still waits, from where and to which shelf: the shop or store the goods were asked for, or the one they usually stand in. When its Target Warehouse is empty, choose it. Take out what is not good: a smaller **Qty** leaves the rest in the checking area and on your list. For damaged or wrong goods press **Some are damaged or wrong** and type how many: the form writes their row itself, to the warehouse for damaged goods. Afterwards the box says where the goods stand and whether the till can sell them: the till needs a price and nothing else, no photo, no words and no approval. A customer who waits for the goods is found when they are on the shelf, not before.

**Goods that stand in another store.** A customer waits for something at your shop, and another shop or store of the same company has enough of it. Then it need not be bought.

1. The request's page says where it stands free and has **Have them brought from ...**. Several stores have it? A window asks from which one. Sales, stock and buying staff can press it.
2. A storekeeper finds it on Orders and Shops, under **Goods to bring from another shop or store**. The row opens a new Stock Entry with everything filled in. Take the goods from the shelf and press **Save the move**. Goods with serial numbers: **Tick the pieces that go**.
3. When the goods are in the customer's shop, press **They are there: book the move**. Only now can they be sold there. The customer's request says Arrived within a few minutes.

Fewer on the shelf than it says? Write how many you take under Qty; the rest stays asked for. None there, or they are needed where they are? Press **They cannot be brought: buy them instead**: a buyer gets them on the list. Once a move is asked for, its pieces are promised to that customer, and no other customer's request is offered them. The till and the online shops can still sell them, so take them off the shelf soon.

**Suppliers' prices, before you order.** You do not have to know the supplier or the price when you open a new Purchase Order: press **Ask suppliers for prices first**.

1. Add one row for each supplier you want to ask and press **Save the list of suppliers**. The goods are filled in.
2. A head of buying (a login with the Purchase Manager role) checks it and presses **Start asking for prices**, or **Send it to the suppliers** where ERPNext can send e-mail and a supplier has an address. The box names who gets an e-mail from ERPNext and whom you ask yourself, by phone or by message. **Tools**, then **Download PDF** makes a list of the goods for one supplier.
3. When a supplier answers, press **Write down the price of ...**. Type the price under **Rate** on each line, change **Valid Till** to the day the supplier names, and remove the row of anything they do not have. Open a row to write the day they bring it, under **Expected Delivery Date**: it goes on the order. **Save the price**, then **Keep this price**. Nothing is ordered by keeping a price.
4. **See all the prices** puts them side by side: how much, for how much of the goods, by which day, and until when the price holds. You need not wait for everybody. The lowest price for everything is marked; the choice is yours. **Order from ...** opens the Purchase Order with the supplier, the goods and the prices filled in.

A supplier who has only some of the goods: order that part from them. The rest stays on your page and is compared again by itself, and nothing is ordered twice. You changed your mind after making the order? Delete the draft order and the prices are there again. No price is needed, or one supplier is enough? **Order without comparing prices** goes on at once. While prices are asked for, the Material Request stands under **Suppliers' prices to ask for and compare** and no longer under Material Requests to order.

**Goods that are late** are the buyer's too. When the day on a Purchase Order passes and goods are still to come, the order shows under Goods that are late with the day and how many customers wait. Ask the supplier, open the order, press **Write the supplier's new day** and choose the day they name. That is all: the customers' requests say the new day, whoever wrote them down gets a note under the bell and can tell the customer, and the storekeeper sees when to expect the goods. The supplier rings you before the day has passed? The same button stands on the order at any time. The goods will never come? Choose **Status**, then **Close** on the order: they no longer count as coming.

**Goods that came damaged or wrong** are the buyer's from the moment the storekeeper turned them down, on the Purchase Receipt or in the check. They stand in the warehouse for damaged goods, nobody can sell them, and ERPNext counts them as delivered until they go back. The box on the receipt says what to do in each case. The supplier sends new ones: press **Send them back to the supplier**, check the return, save it, give the goods to the supplier, then press **The goods went back**; the Purchase Order expects as many again and the storekeeper receives the replacement like any delivery. The supplier gives the money back and sends none: send them back in the same way, then close the Purchase Order under Status. The supplier does not take them: somebody with the Stock Manager role takes them out of stock with a Stock Entry of the type Material Issue. The task goes away by itself once the goods are out of that warehouse. A storekeeper reads on the receipt what is still to come and what came damaged, and has nothing more to do about it. A customer who waits for the last piece is not forgotten: the request says that a part is here, that the rest came damaged, and that a buyer has it.

**Buying and receiving that no customer asked for** is on the same first page, in the same groups. A storekeeper has **Goods to receive**: every Purchase Order with goods still to come (**Receive the goods from ...** opens a new Purchase Receipt with the goods filled in) and every draft Purchase Receipt (**Check the count, then put the goods into stock**). A buyer has **Material Requests to check**, **Suppliers' prices to ask for and compare**, **Material Requests to order** (**Order these goods** opens a new Purchase Order) and **Purchase Orders to finish**; a head of buying also has **Purchase Orders that wait for your approval**. A row that a customer waits for says **A customer waits for this** and comes first. A group shows five rows; under them "and N more" leads to ERPNext's own list of the same records. Your own work comes first on the page: goods to receive and orders to pack for a storekeeper, buying for a buyer, payments to book and suppliers' bills for accounts, orders and customers to tell for sales staff.

For packs and cartons the Purchase Receipt's box says how this delivery is counted, for example "12 Pack with 6 Nos in each make 72 Nos in stock": type how many packs came under Accepted Quantity, and ERPNext puts the pieces into stock.

On the Purchase Receipt the box says how to count: **Accepted Quantity** is what came and is good; for a short delivery type only what came, and the rest stays on the Purchase Order as still to come; damaged or wrong goods go under **Rejected Quantity** (their warehouse is filled in for you where your company has one for them), and are never free to sell; for cartons and packs the row's unit and its conversion factor say how many pieces one holds.

**Goods with a serial number, a batch or an expiry date.** ERPNext takes them into stock only with what stands on them, so the box asks for it as soon as the count is saved: press **Write the serial numbers**, **Write the batch and expiry date**, or whatever the button is called for these goods.

1. **Serial numbers**: one on each line, copied or scanned from the pieces in front of you, those of damaged pieces apart. Nothing stands on them? Press **No numbers on the pieces: make some** and write each number on its piece.
2. **A batch**: its number from the pack and its expiry date. Only a month and a year on the pack means the last day of that month. No number on the pack? Tick **No number on the pack**: one is made from the receipt's number, and you write it on the goods.
3. **More than one batch came?** Press **Some are of another batch** and write how many pieces came of each. They have to add up to what you counted.

Press **Write them down**, then **Put the goods into stock**. You have the numbers of only some of the goods? Write those; the button comes back for the rest. A date that has passed is refused for good pieces: go back to the count and type them under Rejected Quantity. A wrong number can be corrected under **Correct the serial numbers or batches** until the goods are in stock. Goods that ERPNext numbers by itself are not asked about.

From then on the numbers go with the goods. The move to the shelf and the return to the supplier are filled in with the pieces that stand there. Only when fewer pieces go than numbers stand on the row are you asked: tick the ones that go, and the quantity follows. **Some are damaged or wrong** asks in the same way which pieces they are.

Once the goods are on the shelf, the box leads on (while they wait to be checked, the way to the product stands beside **Put them on the shelf**, for its photos while you have the goods in your hands): **Go on to the product** opens its page in the PIM when the product is not yet approved for the shops, and **Start the product from photos** when it has no page yet. Somebody who may not open the PIM is told who prepares the product next. Customers who waited are found within about a minute and show under Customers to tell.

**Goods bought at the market with cash** go the same way as every other purchase, and each person does their own part once:

1. **The buyer**, back from the market, opens the submitted Material Request and presses **Bought at the market with cash**. The goods are filled in. Write what you paid under Rate, take out what you did not find, press **Save the purchase**, then **Pass the goods to the storekeeper**. A line without a price is named before you press. Nobody had asked for the goods? Then start with **I bought goods at the market with cash** on Orders and Shops: choose the shop or store and write one line for each thing. Put a photo of the cash bill under Attachments and give the bill itself to accounts.
2. **The storekeeper** finds it under Goods to receive, counts the goods and puts them into stock, as with any delivery.
3. **Accounts** find it under Suppliers' bills to write down: the bill opens as already paid from the company's cash box, and booking it finishes the purchase.

The Material Request says that its goods came, and the customers who waited are found. What was not found at the market stays to be ordered. You bought more than was asked for, a full carton for example? Leave the line as it is and add a new row with the same goods for the rest. No tax is filled in, because a cash bill is no VAT invoice; a seller who gave you one is a supplier like any other, so make the order in that supplier's name. The button shows only where one supplier stands for the market, which the buying set-up makes. ERPNext's own way, a Purchase Invoice with Update Stock ticked, still works for accounts; it puts the goods into stock uncounted, and the Material Request goes on asking for them.

### For accounts: a supplier's bill

**Suppliers' bills to write down** has every delivery that no bill holds yet, with the supplier, the goods and the day they came. One press opens the bill.

1. **Compare it with the supplier's bill.** The goods and prices are filled in from the delivery. Write the number on the paper under Supplier Invoice No and its day under Supplier Invoice Date, then **Save the bill**. The paper asks for another price than the buyer agreed? Give it back to the buyer. One paper covers several deliveries? Add the others with **Get Items From**, then **Purchase Receipt**.
2. **Book the bill.** From then on the money is owed. Nothing is paid by it.
3. **Suppliers' bills to pay** has what is owed, the first that is due first, and says when a day has passed. Open the bill, press **Write down the payment**, check the amount and the account, and save. Send the money the way you usually do: nothing is sent from here. Then press **The money has gone out**. For a bank account ERPNext asks for the bank's reference and its day.

**Goods that went back** after their bill was written stand first in the list, as **Write the debit note for what went back to ...**. The bill itself says **Take off what went back before you pay** until that is done. Where the bill is not paid yet, the debit note takes the goods off it and that much less is paid. Where it was paid, the supplier owes us the money: the debit note then stands under Suppliers' bills to pay as **Get back ... from ...**, and **Write down the money that came back** books it when it comes. (ERPNext shows a message about "Update Outstanding for Self" with it. Close it, nothing is wrong.) The supplier takes it off the next bill instead? Press **Open Payment Reconciliation**: the supplier is filled in, so mark the debit note and the bill, press **Allocate**, then **Reconcile**. Before you pay a supplier who still owes us, the bill says so and how much.

**The supplier replaced them?** Then there is nothing to write: the first bill counted the broken pieces, and the new ones came in their place. Neither the return nor the new delivery stands on your list, and the new delivery's Purchase Receipt says why. ERPNext goes on calling it "To Bill". Only when you had booked a debit note before the new ones came are they on the list: write their bill, without a number if the supplier sent no paper for them.

A bill for no goods, such as rent or a repair, stays as ERPNext has it, and so does a bill between our own companies.

**A line from an online shop.** A shop may add up what several of its customers asked for and send one line, with how many customers stand behind it and no name: **Customers Behind This Line** on the request says how many. The shop tells its own customers, so nobody here has to ring anyone: the line is never among Customers to tell, and nobody gets a note under the bell. When its goods are here it says "In stock, the shop tells its customers" or "Arrived, the shop tells its customers" until the shop says it has told them; then it says Customer told. If the shop never says so and you know it has told them, press **The Shop Has Told Them**. A line is marked as arrived only when all its pieces are here: where the last pieces never come, the shop can finish the line itself once it has served its customers from the rest, and the notes then say that not all had come; if it does not and nothing more will come, press **Close Without Goods** with the reason. The shop may send the line again when more customers join: How Many and its row on the draft Material Request then change by themselves, until a buyer has submitted that Material Request or the goods are here. The shop may also take a line back when none of its customers wants it any more: the request then says Closed without goods, "The shop took this line back", and its pieces are off the draft. Once the goods are ordered or here nothing changes and the notes say so: sell them as stock, and close the request.

**Close Without Goods** asks why. What the request added is taken off the draft Material Request. A Material Request that is already submitted is never changed: the answer says so, and you tell the buyer.

Once a request is on a Material Request, its Item, How Many, Unit, Company and Shop or Store stay as they are: "Press Close Without Goods and write a new request."

### For whoever buys

- Every request of one company joins one **draft** Material Request of type Purchase: one row for each Item and warehouse, and only what is not already asked for or on order. Its notes name the requests that added to it. Check it, change it as you see fit and submit it; the next request then starts a new draft.
- Deleting the draft puts its requests back to New, with a note. Goods you take off the draft, or an order you cancel later, are not asked for again by themselves: each request says that nothing is on its way, with **Ask for the goods again**, or can be closed.
- The box on a Material Request says which customers' goods stand free in another store and need not be bought: press the customer's request there, then **Have them brought from ...**.
- Buy at the market with **Bought at the market with cash** on the Material Request. Goods that come in another way (a Purchase Invoice with Update Stock, a Stock Entry) come without it, and it stays Pending. Its notes then name the customer request whose goods came, and the next customer's goods are asked for in full. When nothing more is to be bought on it, press **Stop** on the Material Request.
- The report **What Customers Asked For** (in the menu on the left) adds up what was asked for: one line for each Item, and one for each thing we do not have yet, with how many customers, how many pieces, at which shops, and how many still wait. A line an online shop added up counts for as many customers as the shop said; **The Shop Tells** counts such lines whose goods are here.
- The row of a shop's line on the draft may change by itself while the draft is a draft, when the shop sends other numbers. The draft's notes say so each time. Once you submit it, nothing here changes it.

## PIM Manager

### The overview and the alerts

**Watching > All Counts** opens **Store App Overview**. Each count is something waiting for a person. Click the **number** (not its title) to open exactly those records. Below the counts, cards lead to the lists: Sending, Receiving, Bringing in, Watching, Store plans, Orders, and Stores and prices (Store Connections, Markets, Store Price Lines). Sales staff see the same page with only their own counts and cards.

| Count | What it counts |
| --- | --- |
| Changes Needing Attention | Changes the store refused, or that failed as often as allowed |
| Changes Not Confirmed | Changes sent whose answer did not come back: look at the store |
| Store Reference Problems | Changes that reached the store, whose number there does not agree with the PIM's |
| Changes Waiting to Go | Changes waiting, or waiting to be tried again |
| Changes Sent Today | Changes the store has had today |
| Messages Needing Attention, Messages Waiting | Messages from a store about its orders. They come in only where the shop's signing secret is on its Store Connection, under Messages from the Store; without one the store app reads the orders by itself on its rounds |
| Store Orders Needing a Person, Payments to Check | Store orders, for a Sales Manager |
| Store Products to Match | Store products with no match in the PIM, or more than one |
| Open Differences | What the regular comparison found |
| Store Profiles | Store plans |

**Alerts.** Every hour the store app counts these. When a count has gone up, every PIM Manager gets one notification in the bell, naming the counts that went up; it opens the page of what needs you. Sales Managers are told only about store orders waiting for a person and payments to check. No email is sent. The Alerts page shows **Counts Last Time** in words, one count to a line. To stop the notifications: **Watching > Alerts**, untick **Tell People When Something Needs Them**, Save. The counting goes on, so switching it on again does not repeat old news.

### The send list

**Sending > Outgoing Changes** holds every change meant for a store, until the store has it. Each change has a Status; the line at the top of its page says what it means and what to do.

| Status | What it means | What you can do |
| --- | --- | --- |
| Waiting | Not sent yet. **Held Because** says why, if something holds it | **Cancel this change** |
| Sending | On its way at this moment | Load the page again in a minute |
| Sent | The store has it | Nothing (see Reference checked below) |
| Nothing to Send | Closed without a word to the store, because there was nothing to tell it: a pick-up order for a system that keeps deliveries only, say. **Nothing Was Sent** on its page says why. In a filter it counts as Sent | Nothing |
| Will Retry | The last attempt failed. The next one is after **Next Attempt After** | **Try again now**, **Cancel this change** |
| Needs Attention | It failed as often as allowed, or the store refused it. Read **Last Error** | Put the cause right, then **Try again now**; or **Cancel this change** |
| Not Confirmed | Sent, but no answer came back: nobody knows whether the store has it | Look at the store, then **It arrived** or **It did not arrive** |
| Replaced | A newer change to the same thing took its place. Not sent | Nothing |
| Cancelled | A PIM Manager stopped it. Not sent | Nothing |

What can hold a waiting change, and what ends it:

| Held Because | What ends it |
| --- | --- |
| Store Switched Off | A PIM Manager ticks Enabled on the store's External Instance and on its External System |
| Store Not Live | A PIM Manager sets Outbound Mode to Live on the store's External Instance, on Frank's word |
| No Connection to This Store | A System Manager adds the store's Store Connection |
| Sending Not Allowed for This Store | A System Manager enters a key made for Read and Write and ticks Sending to This Store Is Allowed, on Frank's word |
| An Earlier Change Is Not Finished | The earlier change to the same thing is sent, cancelled or settled: find it in the list |
| Its Main Record Is Not at the Store Yet | The main product of a choice, or the category above, reaches the store first |
| No Delivery Set-up for This Shop Yet | A PIM Manager checks a delivery set-up for the country the shop sells in ("Delivery set-ups for a shop", below). Only a product the shop does not have yet is held, and only where a System Manager ticked Hold New Products Until Delivery Is Set Up |
| No Pick-up Choice at This Shop Yet | The product's delivery wish says customers collect it: a checked set-up of the shop gets a pick-up choice, or the wish is changed |

A held change is not thrown away: it goes when the store is switched on. If you no longer want it, cancel it first.

- **Try again now** puts a change that stopped back on the list as Waiting, with more attempts allowed. It goes at the next round, usually within a few minutes, unless something holds it or many changes wait before it. Use it once the cause in Last Error is put right. After a longer outage, use the list: filter by **Store** and **Status**, tick the changes, then **Actions**, **Try again now** sends them all again.
- **Cancel this change** asks for a **Note**: what you saw and why. Press Cancel this change in the box. It is never sent.
- **It arrived**: you looked at the store and the change is there. Type the store's number for it in **Store's Reference** if you can see it (leave it empty if you cannot), write a Note, press **Mark as sent**. The change becomes Sent.
- **It did not arrive**: you looked and it is not there. Write a Note and press **Send it again**. The change goes back to Waiting and is sent again. Never press it without looking: the store could end up with the change twice.
- **Sent, Reference Problem** in the list: the store's number for a record does not agree with the number the PIM keeps. Read **Reference Problem** ("The store answered with reference ..., but the PIM holds ... Neither was changed."). Find out which number is right; if the PIM's is wrong, correct the External Entity Mapping in the PIM. Then press **Reference checked**, write a Note and confirm. The button changes nothing in the PIM; it records that a person looked.

**Sending > Send Attempts** keeps every attempt, with what the store said. Nobody changes or deletes one.

### Sending a product to a store

Once a product and its listings are approved and prepared, and its store plan is captured (the PIM's staff guide, Manager steps 3 and 4): on the store plan (**Store plans > Store Profiles**), **Publication > Send to the store**, and say yes. A product with choices is listed as its main product and one change for each choice. If the store lacks one of the product's categories, **Publication > Send missing categories** lists those first. Nothing goes until every switch in "Sending anything to a store" is on; until then the changes wait and say why. Prices and stock figures go as changes of their own, from the Store Connection's switches.

**Where Send Approved Products by Themselves is ticked for the shop**, nobody presses: an approved product goes within a few minutes. **Approved Products** (under Sending) names what cannot go yet and why; put that right, and it is tried again within the hour.

**Then somebody puts it on sale at the shop.** A new product arrives at a WooCommerce shop as a hidden draft: in the shop's admin, look at it, set it to **Published** and its catalogue visibility to **Shop and search results**. A product with choices needs one step more, because each choice arrives as a draft too: open its **Variations**, tick **Enabled** on each choice and press **Save changes**. Until then its page says "This product is currently out of stock and unavailable", whatever the stock is. You do this once; later sendings leave it as you set it.

Where the shop's connection says **New Products Arrive As: Pending Review**, the product waits at the shop under **New from ERPNext** and one press on **Publish** is enough for a product without choices. Where **Put New Products on Sale by Themselves** is ticked, it goes on sale without you once the shop shows a price, stock, a picture and a category for it and the shop's delivery set-up is checked; **New Arrivals** (under Sending) says what each one still lacks. To keep one off sale, open it there and press **Leave it to a person**. One that you hide at the shop stays hidden.

Where a System Manager ticked **Hold New Products Until Delivery Is Set Up** for the shop, a product the shop does not have yet also waits until the shop has a checked delivery set-up, and the answer to Send to the store says so. A product the shop has is never held.

### A store's connection: what a PIM Manager may do

**Shops > Store Connections**, then the store. You can read it, not change it: the key and the switches are a System Manager's. The line at the top says how the last test went. The buttons, top right:

- **Test the connection** (it only reads). Works: the store answered and took the key. No Key: no key has been entered yet, so nothing was asked of the store; a System Manager enters it. Refused: **What the Store Said** gives the reason. Could Not Reach: the address is wrong or the store is down. A test that could not read the store empties nothing that was known before (its currency and main currency stay).
- **Bringing in**: Check the products again, Update the map, Take in as imported, Compare with the store now, Suggest matches, and, once the test says Works, Bring in products (read only). See the next parts.
- **Wholesale and quantity prices**:
  - **Read the B2BKing groups** lists the store's wholesale groups in the table B2BKing Groups, each with its ERPNext Customer Group and price list empty. A System Manager then pairs each with an ERPNext Customer Group and a price list.
  - **Read the store's price rules** reads B2BKing's rules, the group and tiered prices of the products last brought in, and WoodMart's discounts, then opens **Store Price Lines**, replacing the store's last list; what was found shows for a while, top right. When nothing could be listed, no empty list opens: a box on the connection, "Nothing to list", says what could not be read and why. Both are also kept in **What the Last Reading of Price Rules Found**. Bring the products in again first for a fresh comparison.
  - **Send group prices now** (only once a System Manager has switched group prices on) puts each group's price on the send list at once, instead of at the next hour.

Bring in orders and Make draft Sales Orders are not offered to a PIM Manager. Orders are read by a System Manager; Sales Managers work on them.

### Delivery set-ups for a shop

A delivery set-up writes down, in words, which delivery and pick-up choices a shop gives its customers in one country, or in one region or town of it. **It holds no price and no rule.** The delivery system keeps the areas, the prices and the promises: the Delivery Engine at a WooCommerce shop, the shop's own delivery choices at Medusa. Nothing you type here changes anything there (`docs/DELIVERY_SETUP.md`).

1. On the shop's Store Connection, under **Delivery Set-ups** on the tab Delivery and Payments, the shop's set-ups are listed, each with whether it counts. Press **Set up**, top right, then **Add a delivery set-up**.
2. Choose the **Country**. Leave **Region or Town** empty for the whole country. Save.
3. Fill in **Delivery and Pick-up Choices**, one line for each choice: its name as the customer reads it, **Delivery** or **Pick-up**, and the promise in words, such as "Next working day".
   - **A Medusa shop:** press **Read the delivery choices from the shop**. It only reads. The names and kinds come in for that country; you type the promises. A choice the shop no longer offers there is left and named in the note under the table, for you to remove.
   - **A WooCommerce shop with the Delivery Engine:** type them by hand, from the engine's own pages. The store app cannot read them yet.
4. Read it against what the shop really offers, then press **I have checked this set-up**. Your name and the time are kept.

A set-up counts only when it is **enabled**, holds **at least one choice** and has been **checked**; the line at the top of its page says which of these is missing. Changing the country, the place, who keeps the rules, or a choice's name, kind or promise takes the check back: read it again and press the button again. A note does not.

**A product that differs at one shop.** A Delivery Wish (`/app/bridge-product-delivery`, **Add**) names the product, the shop and one of: As the shop's set-up, Pick-up only, Not delivered from this shop, Ask the customer service first. One line for a product at a shop; no price. Where one store is several shops (a Medusa store), **For This Sales Channel Only** makes the wish one for one of them; left empty it is for every shop of the store, and a wish for the whole store beside one for a shop counts for the other shops. A Medusa shop is told the wish at once, whether the box below is ticked or not. The delivery system still decides what a customer is offered, so tell whoever keeps its rules as well.

**The hold.** Where a System Manager ticked **Hold New Products Until Delivery Is Set Up** on the connection, a product the shop does not have yet waits on the send list until the shop has a set-up that counts for the country it sells in (the country of its Market). A product with a wish of Pick-up only or Not delivered from this shop, for the whole store or for one of its shops, waits until a set-up that counts has a pick-up choice. It goes by itself afterwards. Orders and Shops shows "Products waiting for a delivery set-up at" the shop while any wait. A product the shop has, a stock figure, a price and a stop are never held.

### Company settings, and what one place keeps differently

**Company Settings** (Shops, in the menu) holds each company's own list of settings. What the company chooses holds everywhere. A storefront, a location, a market or a country keeps only what differs there, and follows the company in everything else, so nothing is typed twice. A System Manager or a PIM Manager changes them; a Sales Manager reads them. All of it is in `docs/COMPANY_SETTINGS.md`.

**None of it ever stops a customer ordering or paying.** The online shops take orders and payments at every hour of every day. These settings only decide the day a customer is promised.

1. Choose the **Company** at the top. The first tab, **The whole company**, shows each setting with its value and where the value comes from: **The usual value**, or **Chosen for the company**.
2. **Change** a value for the whole company. **Back to the usual value** takes your choice away again.
3. For one place, open **Storefronts**, **Locations**, **Markets** or **Countries** and then the place. **Make it differ here** keeps that one setting for that place. **Follow the company again** removes it. A location is added with **Add an exception for a location**; an exception for a group of warehouses holds for every warehouse under it.
4. **Closed days.** A closed day has no delivery. **Add a closed day for the whole company** closes a day everywhere. On a place's page, **Add a day that differs here** closes a day there only, or opens one there although the company is closed. The days of the company's holiday list in ERPNext have no delivery either, in every shop, and are changed in that list. ERPNext uses the same list for staff holidays, so a day added there for staff stops deliveries too: to keep delivering on such a day, press **Deliver on this day all the same** beside it (**Remove** takes that away again). A Medusa shop keeps a holiday list of its own at Medusa as well, and for its orders both lists count: a day is closed when either closes it. The shop's list cannot open a day that ERPNext closes, because for a shop connected to ERPNext the ERPNext admins have the final say. A day you write on this page still comes first.
5. **When two exceptions disagree,** the level higher in the list at the foot of the first tab wins. **Move up** and **Move down** change the order for this company. One thing stands outside that order: a day closed at the location the goods leave from stays closed, and the days of the week written for that location always count. Goods do not leave a closed warehouse, so a storefront marked Open on that day does not open it. To have delivery from a warehouse on such a day, mark the day Open on the warehouse's own page.
6. **Check a case** answers "what holds for an order from this storefront, this location, this market and this country?", and names what was passed over. Look there before and after a change.
7. **What the Shop Reads from Here**, on a storefront's page, says for each shop that sells as that storefront whether it reads its closed days from ERPNext, or, for a Medusa store, whether it is sent them. A shop that reads nothing keeps its own days: a closed day you add here does not reach it, so tell the shop's team. A shop that reads is given, about once an hour, what holds for it: what is closed here is closed in the shop, and what is kept open here stays open there. A WooCommerce shop uses only the closed days at first; its cut-off times and days of the week are still set in the shop itself. A System Manager switches the reading on for one shop, on the owner's word, on the shop's Store Connection (`docs/COMPANY_SETTINGS_FOR_SHOPS.md`).

**Before you change a time or the days of the week:** the shops still show these rules in their own fixed words, such as "paid before 3:00 pm". Agree the change with the shop's team first. For a company that sells through Medusa, change none of them until the shop reads them from its orders. A closed day for one place is not sent to a shop either: tell the shop's team, who add it at Medusa. Where ERPNext does count a later day than the shop told the customer, the draft Sales Order says so.

### Bringing in a store's products

Nothing in this part changes the store. Matching keeps the store's number for a product in the PIM; Take in as new makes draft PIM products.

1. **Bringing in > Bring in products (read only)**, on the Store Connection. It reads every product and choice into **Store Products**, in the background. Its **Import Run** page opens: load it again to watch the numbers grow; **Stop this import** stops it after the page it is on. The staging shop takes about an hour and a half (96 minutes on 5 Dec 2026). Running it again later updates what changed and marks what the store no longer has as Gone From the Store; nothing is deleted.
2. **Bringing in > Store Products**. Each line has a **Status** (Matched, More Than One Possible, No Match, No SKU), a **Suggestion**, and **Things to Tidy**: open it to read **What to Tidy** (no SKU at the store, no picture, a SKU on two products, and so on).
3. **Update the map** (on the connection). Every category, attribute and brand the store uses is listed in **The Map**, with how many products use it. Lines close to a PIM name are Suggested. Tick the right ones and choose **Actions > Confirm suggestions**; a line that was not Suggested is left as it is. Any other line: open it, and under **In the PIM** choose its **PIM Family** and **PIM Category** (for a category), or set **State** to Leave Out; Save. It becomes Mapped. **Read a suggestion before you confirm it**: on the staging shop every "Size" was suggested as the pilot's clothing size, which is wrong for drill bits and hoses. When two store categories are mapped to one PIM category, products are sent to one of them: of two with the same name, the one with the most products. **Where Products Are Sent**, on each of their lines, says which and why; a line reading **Mapped, Not Sent Here** in the list is for you to check. If its products belong there, open it and press **Send products here** (PIM Manager); your choice stays.
4. **Suggest matches** (on the connection, in the background) gives each store product the PIM product it most likely is: **Same Product**, **Possibly the Same** (open it: **Why** lists the words in common and the words missing), or **New to the PIM**.
5. In **Store Products**, tick lines (the Suggestion box filters them) and choose from **Actions**, then Yes:
   - **Confirm suggested matches**: each store product is matched to its suggested PIM product, and the store's number is kept in the PIM. Its status becomes Matched by a Person.
   - **Leave for later**: nothing in the PIM changes.
   - **Take in as new**, for a product the PIM does not have: a new **draft** PIM product, with an item for each choice and each item's ERPNext Item (its code is the item's PIM code, such as PIM-000123 (CT-000123 for items made before 20 Dec 2026); never a price, cost or stock). It needs The PIM Makes ERPNext Items ticked in PIM Settings, and the product's store category mapped to a PIM family on The Map. If any ticked product cannot be taken in, **nothing is**, and each reason is listed. Take in as new takes in the product you ticked whether the shop has published it or not (pending review, a draft or private); only Take in as imported keeps to published products.
   The answer says what was done in words ("1 store product matched.") with a link, "Open its intake batch, to see it or undo it.".
   On one store product's page, the **Intake** menu has the same, and **Match to another PIM product**, to choose the PIM product yourself.
6. Every step is an **Intake Batch** (Bringing in > Intake Batches): who, when, which store product went to which PIM product. At most 200 at a time. **Undo this batch**, then Yes, puts everything back; the page then says "This batch was undone." An undo is refused once something the batch made is in use or approved, and then nothing is removed.

**Check the products again** matches every product already brought in again, without asking the store. Use it after products were added to the PIM. It takes about 7 minutes for the staging shop. **Store Products to Match** on the overview counts what is left.

### Taking the whole store in as imported

For moving the store's whole catalogue into the PIM as it is, to be refined there. Every product becomes a **draft** PIM product marked **Imported, not yet refined**. Nothing is changed at the store. The full rules: `docs/INTAKE.md`, part 5.

Before you start:

- The store's products are in **Store Products** (Bring in products, above), read recently.
- The Map's category lines are mapped to a **PIM Family** by a person (Mapped). A product whose categories give it no family is held back, not guessed. A line that is only Suggested does not count until you confirm it.
- **The PIM Makes ERPNext Items** is ticked in PIM Settings, under ERPNext Items (a PIM Manager does this); Start is refused until it is. The PIM then makes the ERPNext Item for an item whose code has none. An item whose ERPNext Item is already there is linked to it, and that Item is not changed.

1. On the Store Connection, **Bringing in > Take in as imported**. The window says what will happen. Leave **Take the pictures in too** ticked, unless you want a quicker run without pictures (they can come with a later run; a run without pictures asks the shop nothing). Press **Start**. Only products the shop has **published** are taken in: one that is pending review, a draft or private is held back and listed (Not Published at the Store), and a later run takes it in once the shop publishes it.
2. The **Take-In Run** page opens. It loads itself again as it goes and shows the numbers: **Taken In by This Run**, **Already Taken In, Unchanged**, **Changed at the Store Since, Listed**, **Held Back, Listed**, **Pictures Taken In**. They add up to Products in the Holding List. The run works 50 products at a time, in the background; a whole store takes a long time, so leave the page and come back. With pictures, a batch of 50 takes one to two minutes, and the staging shop's whole catalogue would take about 4 hours (about 6,500 pictures, 1.4 GB). A product keeps the shop's name whole, with what is in brackets or after a dash ("Wall Plug (M12) - 1pcs"); refine names in the PIM afterwards.
3. **Stop after this batch** ends the run once the batch it is on is finished: the 50 products in hand are finished first, so give it a minute or two (70 to 85 seconds on 5 Dec 2026). **Go on** takes a stopped or failed run further from where it stood; nothing is taken in twice. Only one run per store at a time.
4. **Intake batches**, on the run's page, opens the run's batches. Each batch of 50 is an Intake Batch (What Was Done: Take In As Imported). Its page lists, on each product's line, what was made ("Product: ...", "Item PIM-008419, with the ERPNext Item the PIM made for it", the pictures).
5. **Undo this batch**, then Yes, removes what that batch made and what was listed about its products, and puts the store products back as waiting, each choice with the match it had before. The question says how many draft products it removes, and that changes made by hand to them since are lost. An ERPNext Item that was there before is never removed; one the PIM made is kept while it has a price, a stock record or variants, and the page then says which and why. The undo is refused at once, with nothing removed, if one of the batch's products has been sent for review, or if someone has added to one of them since (a picture, evidence for write-ups, an item, text, a write-up); the message names each product and what was added. Otherwise it runs in the background (about 9 seconds a product, so 7 to 8 minutes for 50): the page says it is being undone; load it again later. Once undone, the page says who undid it, when, and what was removed and kept, and the run's page says how many of its batches were undone and how many products they took back out of the PIM that are still waiting in the holding list (its numbers stay as the run left them).

A product the PIM may have already (its SKU is on a PIM item, or Suggest matches found it the same or possibly the same) is held back and listed as **Possibly Already in the PIM**, not made again.

Run it again later, as often as you like: a product taken in before is not made twice, and one changed at the store since is listed once in Intake Exceptions (Changed at the Store); the PIM product is not changed.

### Intake Exceptions

**Bringing in > Intake Exceptions** lists everything the take-in could not read as the PIM wants it, one line each, with the product's name, the reason in words and what to do. Nothing is dropped unseen: a held-back product has an open line here, and what could not be read is kept as the store wrote it. A PIM Editor may read this list too.

The most common lines:

- **Category Not Mapped**: held back; none of its categories gives it a PIM family. **Map Line** names the line of The Map that decides it. Open that line, choose its PIM Family (or confirm its suggestion), and the next run takes the product in. On a map line, **Products held back for this line** opens the products it holds back.
- **No Category at the Store**: held back; the store puts it in no category.
- **Not Published at the Store**: held back; the shop has not published it (pending review, a draft, private or scheduled; As Written at the Store says which, or No status). If it is to be sold, whoever looks after the shop publishes it there; once the products are brought in again, the next run takes it in. If it is not to be sold, nothing needs doing.
- **Possibly Already in the PIM**: held back, so that the PIM does not get it twice: its SKU (or one of its choices') is already on a PIM item, or Suggest matches found it the same or possibly the same as a PIM product. **PIM Product** names it. Open the store product in **Store Products**: if it is the same product, choose **Intake > Confirm the suggested PIM product** (or **Match to another PIM product**); if it is not, **Intake > Take in as new**. The next run closes the line.
- **Brand Not Mapped**: taken in without a brand; map the brand on The Map, then choose the brand on the product.
- **Choice Not Read**, **Check the Linked Item**, **Item Not Taken In**: an item's value, its ERPNext Item, or the item itself needs a person's look.
- **Picture Not Taken In** and **Pictures Not Fetched Yet**: a picture that will not come, and pictures the store could not hand out yet (the next run with pictures fetches them once).
- **Changed at the Store**: the store changed the product after it was taken in; nothing in the PIM was changed. Once you mark it Dealt with, it is not listed again, unless the store changes the product again.

When you have put a line right, tick it in the list, choose **Actions > Dealt with** and write what was done (PIM Manager). A later run closes a held-back line itself when it takes the product in.

### Codes That Say Something

**Bringing in > Codes That Say Something** is a list only; nothing is changed. It shows ERPNext Items whose code says more than which item it is (a colour, a size, a pack or other letters), with the PIM item that links each, and store products sold with a pack or quantity as a choice. **Why Listed** says which. The business owner decides what happens to these codes. Tick **Only Items of products taken in** to see only those of products taken in from a store.

### Watching the store

- **Bringing in > Compare with the store now** (on the connection) reads only what the store changed since the last reading and lists what differs in **Watching > Differences**: New at the Store, Changed at the Store after It Was Matched, Product Count Differs, Store Number Points at Nothing, Gone from the Store. With Compare Every Day ticked by a System Manager, this happens once a day.
- **Stock and prices** that a WooCommerce shop was sent are compared every day in any case. **Stock Differs at the Store** is put right by itself; if it comes back, find out who types numbers at the shop. **Price Differs at the Store** waits for you: **Send ERPNext's price again** if ERPNext is right, or change the price in ERPNext's list if the shop is right.
- **A stock figure under Needs Attention that says the shop shows fewer than it was told**: somebody sold at the shop's own till, or typed a number there, and nothing was sent, so that no sold piece comes back on sale. Count the goods. Are pieces gone? Put the stock right in ERPNext, and the right figure goes by itself. Is ERPNext right? Press **Try again now**. Is an order named? Put that order right first.
- Open a difference, look at the store and the PIM, and put right what needs it. Then **Mark seen** (someone is on it; a note is optional) or **Mark resolved** (put right, or nothing needed; a note is required). Several at once: tick them in the list, Actions. **Actions > Assign To** gives one an owner. A difference not found again becomes No Longer True by itself.

### Store price lines

As for the Sales Manager above. You read them again with **Read the store's price rules** on the connection.

## System Manager

You keep each store's key and its switches. Any switch that reads real orders or sends anything to a store waits for Frank's word. **What Is On**, at the top of a Store Connection, says in plain words what is switched on. For a new shop, **Use a ready-made set-up** ticks the usual boxes for you; it shows them first, and never allows sending.

### The roles you also need

A System Manager alone cannot pick a price list, a Customer Group, a warehouse, an account or a tax template in the boxes of a Store Connection or a Market: the box answers "Insufficient Permission for Price List" or the like. Whoever sets these up also needs ERPNext's **Sales User** role (it covers all five; Accounts User also does). To make a draft Delivery Note from a store order, a login needs Sales User or Stock User.

### Set up a store's connection

1. In the store's WordPress, as an administrator: WooCommerce, Settings, Advanced, REST API, **Add key**. A plain description ("CETECH store app, read only"), a user who manages the store, and **Read** permission. WooCommerce shows the Consumer Key and Consumer Secret once.
2. In the PIM, the store's **External Instance** has its address, starting https.
3. **Shops > Store Connections**, Add. Choose the Store. Under **The Store's Key**, paste the Consumer Key and the Consumer Secret, and Save. The person who made the key types it here; it is never sent by chat or kept in a file. It is kept encrypted and never shown again; to change it, paste a new one.
4. Press **Test the connection**. Works shows the store's WooCommerce version, its currency, its main currency and how many products it has. No Key means the key was not saved: paste it again and Save.

To stop the store app reaching the store at all, revoke the key in WooCommerce.

### Sending

Sending needs a key made for **Read/Write** at the store, **What the Key May Do** set to Read and Write, and **Sending to This Store Is Allowed** ticked, on Frank's word. Untick it to stop sending at once: changes then wait on the send list. A PIM Manager also sets the store's Outbound Mode to Live in the PIM.

**Send the Search Title and Description To**, under Search Title and Description, starts at None: a product's search title and description are not sent. On Frank's word, choose the SEO plugin the store uses, Yoast SEO or Rank Math. Each product sent from then on carries its listing's approved Search Title and Search Description in that plugin's fields; an empty one is left out and never clears what the store holds. For a product already at the store, a PIM Manager presses **Send to the store** on it again. Choose None to stop at once.

**Old records.** A busy store leaves thousands of records of sent stock figures and prices. On the Store Connection, under Messages, **Remove Old Stock and Price Records** removes those older than 180 days every day; the newest of every product stays. It is off until you tick it.

### The public picture store

1. **Channels > Picture Store.** Fill in Storage Address, Bucket, Public Address, Access Key ID and Secret Access Key, and Save. Leave **Copy Approved Pictures to This Store** unticked. Whoever made the key types it here; it is kept encrypted and never shown again. `docs/PICTURE_STORE.md` says where each comes from at Cloudflare.
2. Press **Test the store**. It stores a small text file and reads it back from the public address.
3. When it works, on Frank's word, tick **Copy Approved Pictures to This Store** and Save. Pictures are copied as each product prepared for a shop is worked out. Anyone may open a copied picture.

**Picture Copies** lists each picture: Waiting, Ready or Failed. A failed one says why; a PIM Manager puts it right and presses **Try again**. If **Problem With the Store** on Picture Store says something, that comes first: no picture is copied until it is put right.

**Nothing has to be deleted by hand.** A picture or manual that no product, Item or shop uses any more is deleted from the store by itself after 30 days; **What It Did** on Picture Store says what went. To delete one sooner, open it under Picture Copies and press **Delete now**: it says no, and why, while something still uses it. If What It Did says that unusually many are not used any more, find out why before a System Manager presses **Clean-up > Clean up now**.

**Pictures that are only links to an old website** are copied too: a System Manager names the website under **Also Copy Pictures From**, then presses **Copy linked pictures** and, some time later, **Show the copies on Items** (both under Pictures that are links).

### Orders

Under **Orders** on the connection:

1. Fill in **Company for Orders**, **Warehouse for Order Lines**, **Selling Price List** (it only fills the form; each line keeps the store's price), **Account for Delivery Charges**, **Account for Other Charges** (for a fee that a plugin of the shop adds, such as a handling charge) and **Account for Tax**. A shop with a market has these on its market instead. Without an account, an order with that charge waits for a person: the order's page says which box is empty, and **Choose it in the shop's settings** opens it. Where a shop asks for a delivery fee after the order, also choose **Item for a Charge on Its Own**: such a fee comes as an order without goods.
2. **Only Orders Placed From**: the first day whose orders are read and become drafts. Choose it before the first Bring in orders: every reading asks the store only for the orders placed from that day, so that the store's older orders and their customers' details are not brought in, not even when the store changes such an order later, and years of old orders never all become drafts at once. Until it is chosen, no orders are read and Make draft Sales Orders makes none; each says so.
3. Save.
4. **Orders > Bring in orders (read only)**. It asks first: "It reads only, but it brings in the customers' names, emails, phones and addresses." Yes: "Reading orders in the background." **What the Last Reading Found**, on the connection, then says how many orders were read, or why the reading stopped. For a real store, only on Frank's word.
5. **Orders > Make draft Sales Orders** makes the drafts of the store's waiting orders from that day. Nothing is submitted. Its answer counts the drafts made, the orders waiting for a person, the orders not paid yet and the older orders left as they are, for example "Draft Sales Orders made: 3. Waiting for a person: 1. Not paid yet: 2. Left as Store Orders, placed before (the day chosen): 7. Nothing was submitted." Open **Store Orders** to see what was made.
6. **Read Orders Every Hour** does steps 4 and 5 by itself, for orders placed from the moment it was ticked. It is saved only with the day of step 2 chosen.

7. **Submit a Paid Order by Itself** (under Paid Orders): off until ticked, and only on Frank's word for each shop. From the moment it is ticked, a paid order whose draft is exactly the shop's order is submitted by the store app; every other draft waits for a person as before (`docs/ORDERS.md`, part 7). No Payment Entry is ever submitted. Unticking it stops it at once.

Nothing clears customers' details by a clock: the store app keeps what it read (`docs/PERSONAL_DATA.md`).

### What customers ask the shop for

A shop can send what a customer asked for and could not get. Under **What Customers Ask For**, on the tab Orders of the connection:

1. Make a login for the shop that has the role **Customer Request Sender** and no other. It may read nothing.
2. Choose it in **The Shop's Login for Customer Requests**, tick **Receive Customer Requests from This Store** and save. Ticked without a login, the page answers "Choose The Shop's Login for Customer Requests, or untick Receive Customer Requests from This Store."
3. Give the login's API key to the shop's team privately, never in a repository.

Each request arrives for the connection's **Company for Orders** and **Warehouse for Order Lines** (or its market's), whatever the shop sends, and follows the same rules as one staff wrote down. A shop sends one customer's request with a name and a contact, which staff tell, or a line it added up for several customers with no name, which it tells itself. What the shop sends and is answered is in `docs/CUSTOMER_REQUESTS.md`.

### A customer asks to be erased

Open one of their Store Orders, their Store Customer, their Trade Account Request or one of their Customer Requests. In the menu (the three dots) choose **Erase this customer's details**. The page shows every order and every customer request it found: check that they are all this customer's. Then type ERASE and press **Erase the details**. It cannot be undone. Orders that still wait for somebody, and customer requests that are still open, are finished first; the page says which.

Afterwards the page lists the ERPNext records with this customer (Customer, Contacts, Addresses, invoices and so on). Those you deal with by hand, with the accountant: tax law asks for some of them to be kept. Erase the customer at the shop too. A Customer Request with the customer's email loses the name, phone, email and town and keeps what was asked for; one that shares only a phone number is named for you to look at. A line an online shop added up names nobody and has nothing to erase. **Erased Customers' Details** keeps who did it and when, and never whose.

### Stock and prices

- **Stock**: choose **Warehouses Whose Stock the Store Shows**, then tick **Send Stock Figures to This Store**. Choose the shop's own shelves: a warehouse for goods that were turned down (Is Rejected Warehouse ticked in ERPNext, such as Damaged on Arrival) for goods on the road (Warehouse Type Transit), or for goods that still wait to be counted and checked (Warehouse Type Receiving, as on "Goods Received, To Check") is refused when you add it, here and as Warehouse for Order Lines. A "Goods Received, To Check" that has no Warehouse Type yet cannot be refused: do not choose it. Every hour the store is told what may be sold (on hand, less what Sales Orders hold, less goods past their expiry date). Once ticked, **Sending > Send stock figures now** works them out at once.
- **Prices**: choose **Price List for the Store's Prices** (a selling list in the store's currency) and, if wanted, **Price List for Sale Prices**; tick **Send Prices to This Store**. A product with no price in the list keeps the store's price; a price of nought is never sent. Once ticked, **Sending > Send prices now** works them out at once.

Both go only while sending is allowed. Until then they wait on the send list, and only the newest for each product goes. The two Sending buttons answer how many went on the send list ("12 stock figures put on the send list.", "1 price put on the send list."); the connection's notes, What Was Found and What Was Found About Prices, say the rest.

### Delivery

- **Keep the Delivery Engine's Details**: each order read from then on keeps what the Delivery Engine recorded at checkout, and Make its draft Delivery Note is offered on the store order. It only reads.
- **Tell the Store When an Order Is Delivered**: once the submitted Delivery Notes deliver all of a store order, the store is told the order is completed, through the send list. **The store then emails the customer.** It needs sending allowed and the store Live.
- **Days Kept for Collection** (under Orders the Customer Collects): how many days an order stays at the shop once a person has pressed Ready to Collect. It starts empty, and empty means no last day is written or told to anyone. Type the number the shop really keeps to. It is used only where the shop's own delivery system names no last day: a Medusa store, or a WooCommerce shop without the Delivery Engine. Where the Delivery Engine handles the order, the engine keeps the day and tells the customer, and the store app shows the engine's day; to change that number, ask whoever looks after the Delivery Engine.
- **Tell the Store When an Order Is Ready to Collect** (a Medusa store): at the press the order is fulfilled at Medusa, with the last day where there is one, and at the Delivery Note that fulfilment is marked delivered. **The shop may then tell the customer.** Agree that message with whoever looks after the shop first. A WooCommerce shop's Delivery Engine is told the same under Tell the Delivery Engine How Deliveries Go.
- **Hold New Products Until Delivery Is Set Up** (under Delivery Set-ups): off until ticked. Then a product this shop does not have yet waits on the send list until a PIM Manager has checked a delivery set-up for the shop's country ("Delivery set-ups for a shop", under PIM Manager). Tick it only once the set-up is there, or every new product waits. Products the shop has, stock figures, prices and stops are never held, and unticking it lets the waiting products go at the next round.

### Wholesale and quantity prices

1. **Wholesale and quantity prices > Read the B2BKing groups** (a PIM Manager may also do it).
2. In the table **B2BKing Groups**, for each group: its **ERPNext Customer Group** and its **Price List for This Group** (a selling list in the store's own currency, not the list for the normal prices). Leave either empty to leave that side alone. Save. A list in another currency is refused, with what to do.
3. Tick **Send Group Prices to This Store** (each group's price goes to the store's products every hour) and/or **Set Customers' Groups from the Store** (a wholesale order puts the ERPNext Customer in the paired group, unless a person chose another group for them). Unticking Send Group Prices takes back every group price still waiting on the send list.

Tiered prices and group sale prices are listed only, never sent.

### Each shop's own words, each company's SKU and where wholesale begins

Four boxes on the tab Products of the connection, under **Each Shop's Words, Each Company's SKU and Wholesale**. All are off, and with all off a shop gets exactly what it got before. Tick one only once whoever looks after the shop says their side reads it. What the shop is sent is in `docs/MEDUSA.md`.

- **Send Each Shop's Own Words** (a Medusa store): each shop gets the words and search phrases that were approved for it alone in the PIM. For that, the shop's line under **Sales Channel for Each Medusa Sales Channel** has to name the shop's PIM sales surface in What May Be Sold Here. Where words are for a surface that no line names, **What Was Found** says how many products, and that no shop is told to show them. Products that have such words are sent once more.
- **Send Only the Words for This Shop's Country**: of the words for places, only those for the country of the connection's **Market** go. Without a market the page answers "Send Only the Words for This Shop's Country needs a Market that names its country." Words for the shop alone always go.
- **Send Each Company's SKU**. Nothing is typed here: a company gets its SKU for an item, and for each pack of it, in the PIM.
  - **A WooCommerce shop:** each product goes with the SKU of the company that sells there, the one in **Company for Orders**. A product that is at the shop already gets it the next time it is sent, not before. Orders with the old SKU still find their Item. **What Is On** says for how many products the company has no SKU yet; they keep the PIM's code until a PIM Manager adds the company on the product's page. Before you tick it, tell whoever uses the SKUs at the shop, for labels, lists or advertising.
  - **A Medusa store** (with Several Companies May Sell the Same Product): the shop is told, beside each seller of an item, that company's SKU. The item's own SKU at the store stays as it is.
- **Say Where Wholesale Begins** (a Medusa store, where quantity prices are sent): when an item's last quantity price ends at a quantity, such as 21 to 30, the shop is sent that price without an end and is told that wholesale begins at 31. So 31 pieces cost the last price each, not the price of one. Give the last Pricing Rule a Max Qty in ERPNext for the items this is wanted for; a last price without an end stays as it is.

On a WooCommerce store the second and the third box are used, and the other two are refused with "... is for a Medusa store only. Untick it."

### Markets

A market is the country and currency stores sell in, with what those stores use in ERPNext.

1. **Shops > Markets**, Add: Market Name, Country, Sales Region (optional, see below), **Currency** (it starts empty: choose it), Language, then Company for Orders, Warehouse for Order Lines, Sales Tax Template (optional), the two accounts, Warehouses Whose Stock the Stores Show, Price List for the Store's Prices and Price List for Sale Prices. Save. The page refuses, with what to do, a company kept in another currency, a list that is not for selling or is in another currency, and a warehouse, account or template of another company.
2. On a store's connection, under **Market** near the end, choose the market and Save. From then on the store uses the market's company, warehouses, accounts, price lists and tax, and none of the connection's own (they are kept, not used). Empty the box to go back.

**Sales Regions** (Shops > Sales Regions) are the places sales are made: Ghana, Nigeria, Togo and so on. A System Manager adds one with its name, which cannot be changed afterwards, and chooses it in a market's **Sales Region** box. Every draft Sales Order the store app then makes for that market's stores carries it, on the order, each line, and the delivery and tax rows, so that ERPNext's accounts can show revenue, cost and profit for each place. Leave the box empty to tag nothing. Staff tag their own costs for a place (a courier abroad, customs) in the same Sales Region box on the purchase or journal entry. PIM Managers and Sales Managers may open the list; Sales Users and accounts, purchase and stock staff pick a region in the box without opening the list.

Nothing is converted between currencies. The store's main currency (read by Test the connection), the market's currency, its company's and its price lists' must be one. When they are not, the store's orders wait for a person and no stock or price is worked out, each saying why. An order paid in another currency than the market's waits for a person. A store that is only read (Sending to This Store Is Allowed is unticked) may keep its prices in another currency than its market: its orders paid in the market's currency become drafts, all others wait.

### The daily comparison

Under **Regular Comparison**, tick **Compare Every Day**. The connection has to work and the store's products must have been brought in once.

## When something stops you

| What you see | What it means and what to do |
| --- | --- |
| "Your login may not do this. Ask a Sales Manager." | That step is a Sales Manager's. Ask one, or ask a System Manager for the role |
| "Your login may not do this. Ask a PIM Manager." | That step is a PIM Manager's |
| "... is a warehouse for goods that were turned down ...", "... for goods on the road ..." or "... for goods that have arrived and still wait to be counted and checked ... A shop cannot sell from it" | On a Store Connection you chose a warehouse nothing is sold from. Choose the shop or store the goods are sold from. A connection that named such a warehouse before is not held up; change it when you can |
| "Not permitted" on a store app page | Your login may not open that page. The Store Connection is a System Manager's and a PIM Manager's |
| "Insufficient Permission for PIM External Instance" | A box that leads to a store's External Instance, which Sales staff may not read. In a list, filter by **Store Name** instead |
| "Your login may not make Delivery Notes in ERPNext, so none was made. ..." | Ask for ERPNext's Sales User or Stock User role, or ask someone who has it to press the button |
| "Serial No / Batch No are mandatory for Item ..." on a Purchase Receipt | These goods go into stock only with what stands on them. Press **Write the serial numbers** (or the batch) in the box at the top of the form, then put the goods into stock |
| "... stands in ..., and this order goes out of ..." (the serial number of a piece you packed) | That piece belongs to another shop or store. Take one from the shelf this order goes out of, or move the piece there first |
| "Batch ... is on record with the expiry date ..., and ... is written here." | Look at the pack again. If the date on record is the wrong one, ask whoever keeps the stock items to correct the batch: goods may have been sold by it |
| "The Sales Order ... is not submitted. Check it and submit it, then make its Delivery Note." | Submit the Sales Order first |
| "The Sales Order ... was cancelled in ERPNext, so no Delivery Note can be made from it. ..." | A cancelled Sales Order cannot be submitted again. If the order is still a sale, make its Sales Order by hand and its Delivery Note from that |
| "The Sales Order ... is on hold" or "... is closed" | Open the Sales Order: Status, Resume (or Re-open), then press the button again. If the message says your login may not, ask someone with the Sales User or Sales Manager role, as it says; if it says your login may not make Delivery Notes, ask someone with the Sales User or Stock User role to make it |
| "The store app took this change back before it went to the store, so it was not sent. ..." (a change on the send list) | Nothing is needed. The Note under Decision says why; Decided By is empty, as no person decided it |
| "No key has been entered for this store yet, so the connection has not been tested. ..." (a Store Connection) | A System Manager enters the store's key under The Store's Key on the Store Connection and saves, then presses Test the connection |
| "Only a System Manager changes a market. If something here should change, ask one." | You may read the market; ask a System Manager for any change |
| "Choose a day in Only Orders Placed From on the Store Connection first. ..." | A System Manager chooses the day on the connection |
| "Choose a day in Only Orders Placed From first, or untick Read Orders Every Hour. ..." (saving a Store Connection) | Choose the day under Orders on the connection, or untick Read Orders Every Hour, then save |
| "No orders were read: no day is chosen in Only Orders Placed From on the Store Connection. ..." (Bring in orders, or What the Last Reading Found on the connection) | A System Manager chooses the day under Orders on the Store Connection and saves, then presses Bring in orders (read only) |
| "Insufficient Permission for Price List" in a box | Your login also needs ERPNext's Sales User role |
| "The PIM does not make ERPNext Items on this site yet, so new products cannot get their items. ..." | A PIM Manager ticks The PIM Makes ERPNext Items in PIM Settings, under ERPNext Items, on Frank's word |
| "Nothing was taken in. Put these right first, or untick them: ..." | Each line says what to put right, often a store category not mapped to a family on The Map |
| "This batch cannot be undone: something it made is now in use or approved ..." | Nothing was removed. Take that record out of use in the PIM first |
| "This batch could not be undone just now, and nothing was removed: the server has too much work waiting. ..." | Try again in a few minutes. If it is refused again, the System Manager looks at the System Health Report |
| "The undo of this batch was refused, and nothing was removed. Give the System Manager this time, ..." | A step of the undo was refused without saying why on screen. Give the System Manager the time the message names: the Error Log holds an entry of that time named after the batch, with the reason |
| "This batch cannot be undone: some of its products have been worked on since they were taken in ..." | Nothing was removed. The message names each product and what was added to it. Change those products by hand instead, or take off what was added and undo the batch again |
| "The PIM does not make ERPNext Items on this site yet, so products whose codes match no ERPNext Item would come in without their items ..." | Take in as imported did not start. A PIM Manager ticks The PIM Makes ERPNext Items in PIM Settings, under ERPNext Items, on Frank's word, then starts it again |
| "A PIM product can be one store product only. Nothing was confirmed." | Two store products point at one PIM product. Match one by hand, or leave one for later |
| "This set-up holds no choice yet, so there is nothing to check. ..." | Add at least one delivery or pick-up choice, save, then press I have checked this set-up |
| "Your login may not check or change a delivery set-up. Ask a PIM Manager." | Set-ups are a PIM Manager's and a System Manager's |
| Send to the store answers that the product waits for a delivery set-up | The shop holds new products until its delivery is set up. A PIM Manager checks a set-up for the shop's country; the product then goes by itself |
| A change Not Confirmed | Look at the store before you press anything |
| Test the connection: No Key | Nothing was asked of the store. A System Manager pastes the key, Saves, then tests again |
| Test the connection: Could Not Reach | Check the address on the store's External Instance, and that the store is up |
| Read the store's price rules answers "Nothing to list" | The box says what could not be read and why; the same words stay in What the Last Reading of Price Rules Found on the connection |
| What the Last Reading Found, on the connection: "The reading stopped. ..." | The rest of the sentence says why and who acts (no key: a System Manager enters it; the store could not be reached: check its address and that it is up). What was read is kept |

## Who to ask

- An order, a payment, a Delivery Note: a Sales Manager.
- Goods a customer waits for, and their Material Request: whoever buys for the company.
- A store product, a match, the send list, a difference: a PIM Manager.
- A key, a switch, a market, a box that refuses you for want of a role: a System Manager.
- Switching on anything that reads real orders or sends anything to a store: Frank.
- The screen shows an error you cannot read: note what you were doing and tell a PIM Manager.
