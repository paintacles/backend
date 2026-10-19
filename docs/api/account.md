# Account data: export and deletion, `/api/v1/customers/me`

Two privacy routes. Both ask for the password again (a borrowed or stolen session cannot take the data
or close the account), count wrong answers toward the lockout in customers.md, and email the owner.

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/export` | customer (10/min) | `{password}` | 200 `application/json` file (`Content-Disposition: attachment; filename="paintacles-account-data.json"`, `no-store`) | 401 `invalid_credentials`, 429 `too_many_attempts` |
| POST | `/deletion` | customer (10/min) | `{password, confirm: true}` | 204 | 401 `invalid_credentials`, 409 `account_has_open_orders`, 422 (`confirm` not true), 429 `too_many_attempts` |

## Export

Call it with `fetch` (it is a POST, so a plain link will not do) and save the response body as a file.
It holds everything we keep about the account: `profile` (the phone and the birthday month in clear), `addresses`, `orders` (as
the customer sees them: no routing or pricing internals), `payments` and `refund_requests` (amounts,
statuses, dates), `invoices`, `coupons` (the customer's coupons, archived ones included: wording, value, expiry, status), `saved_cards` (last four digits and expiry only, never a card number)
`signed_in_devices` (label, address, times) and `staff_access_to_personal_data` (when staff looked at the phone number: the field and the time, not who).
The owner is emailed "your data was downloaded".

## Deletion

Show a clear warning and a confirm step first; it cannot be undone. On success the session is over
(the next request is `401 session_ended`): send the customer to the home page and clear the stored tokens.

What happens: the email, name, phone, password, addresses, carts, sessions and emailed tokens are
removed; saved cards are deleted and their tokens dropped; the shipping address on every past order
keeps only its country and province; the birthday month is cleared; the email address becomes an unusable placeholder (so the same
address can register again). **Orders, payments, invoices and the coupons the customer held stay**, without contact details, because
tax and accounting records must keep their owner. A closing email goes to the old address.

Deletion is refused with `409 account_has_open_orders` (`meta.order_numbers`) while any order is paid
and not yet delivered, was delivered in the last 30 days (the defect window), or has an open refund
request. Show those order numbers and tell the customer to try again once they are settled. Unpaid
orders are cancelled automatically.

## Changelog

### 2026-10-22

- The export includes a `reviews` list (product, stars, title, text, status, dates); deletion keeps each review but replaces the name with "Verified buyer" and removes the customer's open review requests.
- The export includes a `wishlist` list; deletion removes the saved items.

### 2026-10-20

- The export includes `profile.birthday_month`; deletion clears it.

### 2026-10-17

- New: `POST /customers/me/export` and `POST /customers/me/deletion`.
