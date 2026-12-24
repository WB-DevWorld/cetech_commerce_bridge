# Daily Sales and Profit (report)

A day's sales, cost of goods and gross profit by company, shop and storefront, and the goods running low. Asked for by the storefront team (E7, CETECH-ERPNext issue 116): the owner sees the CETECH web store apart from the Matlao app, and grows profit, not only orders. Read only.

Open it from the report list: **Daily Sales and Profit**. Accounts Users, Accounts Managers and System Managers may open it, and each person sees only the companies they may open.

## Sales and profit (the default)

| Column | What it is |
|---|---|
| Company, Shop or business, Storefront | Grouped as chosen: shop and storefront (default), shop, storefront, or company |
| Sales before VAT | Income booked on the company's income accounts (goods and delivery income), returns taken off |
| Cost of goods | What ERPNext booked as Cost of Goods Sold from the stock's cost when the goods left |
| Gross profit, Margin % | Sales less cost of goods; and that over sales |

It reads ERPNext's ledger, so a sale counts once however it was made: till sales once the till is closed (ERPNext books them then), desk invoices, and invoices made from store orders. The shop is the line's cost centre (each line takes its Item's shop, `docs/SALES_CHANNELS.md`); the storefront is its Sales Channel. Fees, wages and rent are left out: for the full profit, use ERPNext's Profit and Loss Statement with "Group by Dimension" Sales Channel. Profit is only as right as the costs on the stock.

## Low stock

**Show: Low stock** lists, for each warehouse, every Item whose projected quantity (on hand, less what orders reserved, plus what is on order) is at or below its reorder level there (Item, Auto Re-order), and every Item with nothing on hand that sold in the dates chosen. "Short by" is the reorder level less the projected quantity.

Tests: `tests/test_daily_sales_and_profit.py`.
