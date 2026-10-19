# Wishlist: Domain Specification

## Purpose

The wishlist lets a signed-in customer keep specific variants they might buy later, and tells them
once a week when something they wanted is back. It exists because print-on-demand variants go in and
out of stock outside our control, and a customer who saved a size should hear when it returns instead
of searching again. It sits between the catalog (which knows what can be bought) and the cart (where
the buying starts).

## Core Concepts

**Saved variant.** What is saved is a variant (one size and colour), never a product. A customer who
saves the medium navy tee has not saved the small one.

**Derived availability.** A saved item is never stored as in stock or out of stock. Every read asks the
catalog's single "can this be bought" rule, the same one the cart and checkout use, so the wishlist
can never disagree with them.

**Confirmation before the cart.** A saved item reaches the cart only through a preview that shows its
size, options and price, and a token that proves the customer saw exactly that. The wish and the
purchase are different decisions, and a size tapped by mistake must not be bought unseen.

**Restock marker.** The availability sync stamps a saved item when its variant goes from not
buyable to buyable. The weekly digest stamps it again when the customer has been told. An item is
"waiting" while its restock stamp is newer than its notified stamp.

## Entities

**Wishlist item.** One customer, one variant, when it was saved, when it was last restocked and when
the customer was last told. A customer can save a variant once. A customer holds at most 100 items
(configurable).

**Relationships.** An item belongs to exactly one customer and one variant. Deleting the variant
removes the item. The customer row is never deleted (it is anonymised), so account deletion removes
the items explicitly.

## Behaviors

**Saving.** A variant of a live product can be saved even when it is out of stock; that is the point.
A retired variant, an unknown variant and a variant of a product that is not live cannot be saved.
Saving what is already saved succeeds and changes nothing.

**Availability.** `available` means it can be bought now. `unavailable` means it cannot be bought now
but may return (out of stock, not priced). `removed` means it is gone or hidden for good (retired,
hidden by us, product not live). Items in all three states stay on the list.

**Moving to the cart.** The preview returns the live spec and, only when the item can be bought, a
token bound to the customer, the variant and what was shown. The move needs that token. If the options
or the price changed in between, the move is refused with the fresh preview and nothing moves. A move
locks the saved row and deletes it in the same transaction as the cart write, so two taps or two
devices produce one cart line.

**The weekly email.** Once a week, in a Saturday window split into hourly runs, each customer with
waiting items gets one email listing up to six that can still be bought, with small pictures, and a
link to see all. Every waiting item of that customer is marked told, including items that went out of
stock again and items the customer's preferences stopped, so the sweep never repeats itself. Only live,
verified accounts are emailed.

## Use Cases

**Saving a size for later.** A customer likes a tee that is out of stock in their size. They save it.
It stays on their wishlist, marked unavailable.

**Hearing it is back.** The sync notices the size returned. On Saturday the customer gets one email
with that tee and a link. They click through, review the spec and move it to the cart.

**Catching a wrong size.** A customer saved medium by mistake. At move time the screen shows "Size: M".
They see it, remove the item and pick large.

## Design Decisions

**Variant based.** Decision: save the variant. Why: the size is the purchase. Tradeoff: a customer who
wants "this tee in any size" saves several rows.

**Availability is derived, not stored.** Why: one rule for every surface, no stale state. Tradeoff:
every list read evaluates the rule per item.

**No price drop alerts.** Why: they need price history and fan-out on every price change for little
value. Tradeoff: customers are only told about stock.

**One digest a week, spread across hours.** Why: batching reduces mail volume and avoids a burst that
mail providers penalise. Tradeoff: a restock waits up to a week to be announced.

**Single-use move.** Why: the saved row is the proof that the move has not happened yet. Tradeoff: a
customer who wants the item saved and in the cart must save it again.

## Constraints and Non-Goals

**Constraints.** Only the owner sees their items; another customer's item reads as not found. The
wishlist never charges, reserves stock or changes a price. The digest never contains a discount or a
countdown.

**Non-goals.** Guest wishlists on the server (the browser keeps those and merges after sign-in),
sharing a wishlist, price alerts, notes on items, instant stock emails.

## Side Effects

**On restock.** The availability sync stamps matching saved items. No email is sent at that moment.

**On the weekly run.** Emails are queued in the same transaction that marks items told. The email is
optional mail: switching off `wishlist_alerts` stops it, and its unsubscribe link switches off only
that.

**On account deletion.** All saved items are deleted. The data export lists them.

## Glossary

**Wishlist item.** A saved variant of one customer.

**Restocked.** A variant went from not buyable to buyable; the first sync of a variant never counts.

**Waiting.** A saved item whose restock is newer than the last time the customer was told.

**Spec token.** A short-lived signed token proving the customer was shown a variant's exact options and
price.

## Changelog

### 2026-10-22

**Added**
- The whole domain.
