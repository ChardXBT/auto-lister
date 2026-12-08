# Incident 2026-12-07: a re-bought item was pinged with its earlier cost

Status: resolved. All times are UTC.

This file is plaintext on purpose (see `.gitattributes`) so it is readable on
GitHub. It holds no account, inventory, price or credential data. The private
details are in `DEV_LOG.md` ("Re-bought Items Keep Their Own Cost").

## Summary

Two items came off their trade hold on 2026-12-06. The off-trade-hold Discord
ping showed a purchase cost for each that was wrong. Both items had been won
at marketplace auctions on 2026-11-28. Months earlier the bot had owned the
same physical items, sold them, and recorded their costs. A re-bought item
gets a new asset ID. The cost lookup did not find the new asset ID and fell
back to the item's name and float. That record still held the cost of the
earlier ownership.

The auction bidder was not involved. It does not publish costs.

## Impact

- Two pings showed a wrong cost. Both costs were above the real price.
- The daily inventory snapshot recorded the correct cost for both assets
  about ten hours later.
- After that, the name+float records of both items held two conflicting
  costs. Smart Sell would have held both items as a cost conflict.
- No listing, delisting, sale record or workbook row was affected.

## Root cause

Name+float cost evidence was not tied to an ownership. After a sale and a
re-buy of the same item, the evidence of the sold ownership was still used
for the new one.

## Fix

- A sale in the sale journal (minus reversed sales) now ends that ownership
  for name+float evidence: in the cost-basis rebuild, when the cost basis is
  read, in the external purchase feed, in Smart Sell's cost check and in the
  purchase-history candidates. The sold asset keeps its own cost record.
- A ping with no known cost reads the recent verified purchase history
  before it is sent. An auction purchase there carries the final price.
- Regression tests reproduce the case. The test harness no longer reads the
  live sale journal or calls the marketplace for ping costs.
- The two cost records were corrected by hand from the verified purchases.

## Timeline

- 2026-11-28 23:56: both auctions end and are won.
- 2026-12-06 01:20: the off-trade-hold pings show the earlier costs.
- 2026-12-06 11:09: the daily snapshot records the correct asset costs.
- 2026-12-07: the owner reports the wrong ping. The cause is found, the fix
  is tested and the records are corrected.
