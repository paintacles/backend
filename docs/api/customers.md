# Customers — `/api/v1/customers`

Register, login, refresh, email confirmation and password reset are public behind the 10/min
auth ceiling. Everything else needs a customer token; address reads are owner-scoped
(cross-owner → 404).

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/register` | public (10/min) | `{email, password≥12, phone, first/last?, preferred_currency?}` | 201 `{customer, token, refresh_token, expires_in}`; sends the welcome email with the confirmation link | 409 `email_taken`, 422 |
| POST | `/login` | public (10/min) | `{email, password}` | 200 `{customer, token, refresh_token, expires_in}` | 401 `invalid_credentials` (email-blind) |
| POST | `/refresh` | public (10/min) | `{refresh_token}` | 200 `{token, refresh_token, expires_in}` (the old refresh token stops working) | 401 `invalid_refresh_token` |
| POST | `/logout` | customer | none | 204. Ends this session | 401 |
| GET | `/me/sessions` | customer | none | 200 `[{id, device, ip_address, created_at, last_used_at, current}]`, most recently used first | 401 |
| DELETE | `/me/sessions/{id}` | customer | none | 204. Signs that device out at once | 404 `session_not_found` |
| DELETE | `/me/sessions` | customer | none | 204. Signs out every device except this one | 401 |
| POST | `/logout-all` | customer | none | 204. Ends every session of the account | 401 |
| POST | `/verify-email` | public (10/min) | `{token}` | 204. Confirms the address; works without signing in | 400 `invalid_or_expired_token` |
| POST | `/me/verify-email/resend` | customer | none | 204 (a quiet no-op when already confirmed) | 429 `resend_too_soon` (`meta.retry_after_seconds`) |
| POST | `/password/forgot` | public (10/min) | `{email}` | 204 **always**, whether or not the address has an account | 422 |
| POST | `/password/reset` | public (10/min) | `{token, new_password≥12}` | 204. Signs out every session | 400 `invalid_or_expired_token`, 422 |
| GET | `/me` | customer | — | 200 profile (with `onboarding`) | 401 |
| PATCH | `/me` | customer | `first_name`, `last_name`, `phone` (anything else is a 422) | 200 profile | 422 |
| PATCH | `/me/preferences` | customer | `{preferred_currency?, marketing_emails?, birthday_month?}` | 200 profile | 409 `birthday_locked`, 422 |
| GET | `/me/email-preferences` | customer | none | 200 `{order_updates, marketing, reviews, wishlist_alerts, always_sent}` | 401 |
| PATCH | `/me/email-preferences` | customer | `{order_updates?, marketing?, reviews?, wishlist_alerts?}` | 200 same shape | 401, 422 |
| POST | `/me/email` | customer | `{new_email, password}` | 202 `{pending_email}`. Sends a link to the NEW address; the email changes only when it is opened | 401 `invalid_credentials`, 409 `email_taken`, 422 `email_unchanged`, 429 `too_many_attempts`/`resend_too_soon` |
| POST | `/confirm-email-change` | public (10/min) | `{token}` | 200 profile (new email, confirmed) | 400 `invalid_or_expired_token`, 409 `email_taken` |
| POST | `/me/export` | customer | `{password}` | 200 JSON file download (see account.md) | 401, 429 |
| POST | `/me/deletion` | customer | `{password, confirm: true}` | 204. Deletes the account (see account.md) | 401, 409 `account_has_open_orders`, 422, 429 |
| POST | `/me/onboarding` | customer | `{address}` | 200 profile. Saves the first (default) address; safe to repeat | 422 |
| POST | `/me/password` | customer | `{current_password, new_password≥12}` | 204. Signs out every other device; this one stays signed in | 401 `invalid_credentials`, 429 `too_many_attempts` |
| GET | `/me/coupons?state=&page=&page_size=` | customer | — | 200 paginated coupons: `available`, `used` or `archived` (expired or withdrawn, never deleted). See promotions.md | 401 |
| POST | `/me/addresses` | customer | `AddressCreate` | 201 address | 422 |
| GET | `/me/addresses?page=&page_size=` | customer | — | 200 paginated | — |
| PATCH | `/me/addresses/{id}` | customer | `AddressUpdate` (`is_default` switches atomically) | 200 address | 404 `address_not_found`, 422 |
| DELETE | `/me/addresses/{id}` | customer | — | 204 | 404 `address_not_found` |

## Signing in: access and refresh tokens

`token` is a short-lived access token (`expires_in` seconds, 15 minutes by default). Send it as
`Authorization: Bearer <token>`. `refresh_token` lasts 30 days from its last use. What to do:

1. Keep both. On any `401` with `error.code` `token_expired`, call `POST /customers/refresh` once with the
   refresh token, **replace both stored tokens with the response** (every refresh returns a new refresh token,
   and the old one stops working), then retry the request. Do the same proactively shortly before
   `expires_in` runs out so a customer on the 3DS page never gets bounced.
2. Serialize refreshes: if several requests hit `token_expired` together, send one refresh and let the
   others wait for its result. Two refreshes with the same token at once make one of them fail with
   `401 invalid_refresh_token`; if that happens just re-read the stored tokens and retry. A refresh
   token used again **later** after it was replaced is treated as stolen and ends the session.
3. `401 session_ended` means the session was ended (logout, password change or reset, a stolen token
   detected). Do not refresh; send the customer to sign in.
4. `401 invalid_refresh_token` means the same: sign in again.
5. `POST /logout` ends the session at once (the access token stops working immediately, not
   when it expires). Clear both tokens locally after calling it.

## Signed-in devices

Every sign-in (sign-up, login) is one session, and `GET /me/sessions` lists the live ones as a
device list: `device` is a short label such as "Chrome on Windows" or "Safari on iPhone" (the raw
User-Agent is never stored), `ip_address` is where it last signed in or refreshed from,
`last_used_at` moves forward each time the device refreshes (so it is accurate to about
`expires_in`, not to the second), and `current` marks the device making the request. Show a "Sign out"
button per row (`DELETE /me/sessions/{id}`; the device's tokens stop working immediately) and a
"Sign out of all other devices" button (`DELETE /me/sessions`). Revoking the `current` row is a logout.
Sessions that are logged out, revoked or idle past 30 days drop off the list. A customer who sees a
device they do not recognise should also be offered a password change, which signs out all others.

## Wrong passwords and lockout

Five wrong passwords within 15 minutes pause the account for 15 minutes and email its owner. While
paused, **sign-in answers the same `401 invalid_credentials` even for the right password** (so it never
reveals which accounts exist); the owner's email says what happened, and a password reset lifts the
pause at once. Everywhere the password is asked again while signed in (change password, change email,
export, delete) a paused account answers `429 too_many_attempts` with `meta.retry_after_seconds`.
Signing in with an unknown email takes as long as with a wrong password.

## Changing the password and the email

Both ask for the current password. The password change signs out every other device, emails a notice,
and keeps this device signed in. The email does **not** change when asked: `POST /me/email` sends a link
to the new address (valid 24 hours, one per minute) and warns the old address. Build a page at
`{FRONTEND_BASE_URL}/confirm-email-change?token=...` that calls `POST /confirm-email-change`; on
success the email is the new one and is confirmed. The old address is told it changed. `GET /me`
keeps showing the old email until then, so show "check new@x to confirm" yourself using the
`pending_email` from the 202.

## Preferences

`preferred_currency` is the currency used when a request names none. `marketing_emails` is the opt-in
for promotional email: off unless the customer turns it on (at sign-up with `marketing_emails: true` in
the register body, or `PATCH /me/preferences`), and the time of consent is kept. Order, shipping,
receipt and account-security emails are not promotional. Receipts, refunds and account-security emails are
always sent; shipping updates (`order_updates`) are on until the customer switches them off with
`PATCH /me/email-preferences` or an unsubscribe link (notify.md).

### Birthday month

`birthday_month` (1 to 12) is collected on the account profile and used for **one thing**: a reward in
that month. Show `birthday_notice` next to the field (the profile returns the wording). Only the month
is stored, never a day or a year.

- `PATCH /me/preferences {"birthday_month": 7}` sets it; `null` clears it; leaving it out changes
  nothing. Setting the same month again is a no-op.
- It can be **changed once a year**. A change inside the year is `409 birthday_locked` with
  `meta.can_change_after`. The profile's `birthday_can_change_after` says when it next can change
  (`null`: now). Clearing is always allowed, but it does not reset the clock, so clearing and setting
  again does not get around the limit.
- Deleting the account clears it. The data export includes it.

## Email confirmation and the welcome email

Registering sends **one** email that both welcomes the customer and carries the confirmation link
(valid 24 hours). `GET /me` has `email_verified`, and `onboarding` has `{has_address, email_verified,
complete}`. **Checkout answers `409 email_not_verified` until the address is confirmed**, so show a
"confirm your email" banner with a resend button (`POST /me/verify-email/resend`, at most one a
minute) when `email_verified` is false. Browsing, carts and quotes need no confirmation.

The link points at your storefront: `{FRONTEND_BASE_URL}/verify-email?token=...`. Build that page: read
`token` from the URL, call `POST /customers/verify-email`, then show success or "link expired,
send a new one". The link is single-use, and stops working if the email address is changed or a new
link is requested. The email changes only through `POST /me/email` and the link it sends to the new
address (see "Changing the password and the email"). Opening that link sets the new email and marks it
confirmed, so `email_verified` is true again with no second step. The old address gets a heads-up when
the change is requested and again when it completes.

## Forgotten password

`POST /customers/password/forgot` with the email always answers `204` (so it cannot be used to find out
who has an account). If the address has an account it gets a reset email, valid 60 minutes and
single-use, linking to `{FRONTEND_BASE_URL}/reset-password?token=...`. That page calls
`POST /customers/password/reset` with `{token, new_password}`. A successful reset signs out every device,
confirms the email address, emails a "password changed" notice, and does **not** sign the customer
in: send them to the login page. Asking again within a minute of the last request sends nothing.

## Email

Emails are case-insensitive: stored and compared lowercase. `Jane@x.com` and `jane@x.com` are the
same account.

## Phone

Required at registration, in international format with a leading `+` (8 to 15 digits). Spaces,
dashes and brackets are accepted and removed: `+1 (415) 555-0100` is stored `+14155550100`. It is
stored encrypted, saved once, and used as the default phone of every address and order, so the
customer is not asked again. It cannot be removed, only replaced.

## Preferred currency

`preferred_currency` (`USD`, `EUR`, `GBP`, `NGN`; default `USD`) is the currency carts, quotes and
checkout use when the request does not name one.

## Onboarding

`GET /me` returns `onboarding: {has_address, complete}` (the phone comes with registration). Send new customers
through a setup step until `complete`, then use `POST /me/onboarding` to save the first address. Checkout also accepts a different address inline, so the setup address is only the default.

## Addresses and validation errors

`AddressCreate`: `first_name`, `last_name`, `line1`, `line2?`, `city`, `country`, `province?`,
`postal_code`, `phone?`, `label?`, `is_default?`. `country` is a 2-letter code (case-insensitive,
stored uppercase) and must be one the shop ships to: **get the list, with each country's postal-code
and state rules, from `GET /meta/countries`** and build the form from it.

A 422 uses the standard envelope; key the UI on `error.meta.errors[]` (`{field, type, message}`):

| `type` | Field | Meaning |
|---|---|---|
| `unsupported_country` | `country` | Not a country we ship to |
| `invalid_postal_code` | `postal_code` | Wrong format for the country (or missing where required) |
| `province_required` | `province` | The country needs a state/province (US, CA, AU) |
| `invalid_province` | `province` | Not a valid state/province code for the country |
| `invalid_phone` | `phone` | Not an international number |
| `unsupported_currency` | `preferred_currency` | |

Editing an address re-checks it as a whole: changing only the country can fail on the stored postal
code (`error.code` is then the type above and `error.field` the field to fix).

## Changelog

### 2026-10-22 (email choices)

- `GET` and `PATCH /me/email-preferences` carry `reviews` and `wishlist_alerts`, both on by default (notify.md).

### 2026-10-20 (birthday month)

- New: `birthday_month` on `PATCH /me/preferences`; the profile gains `birthday_month`,
  `birthday_can_change_after` and `birthday_notice`. `409 birthday_locked`.

### 2026-10-17 (email controls)

- New: `GET` and `PATCH /me/email-preferences`. Shipped and delivered emails can now be switched off.

### 2026-10-17 (devices)

- New: `GET /me/sessions`, `DELETE /me/sessions/{id}`, `DELETE /me/sessions` (signed-in device list).

### 2026-10-17 (account controls) BREAKING

- `PATCH /me` no longer takes `email` or `preferred_currency` (it rejects them): use `POST /me/email`
  (needs the password, confirmed through the new address) and `PATCH /me/preferences`.
- Profile adds `marketing_emails`. Register takes `marketing_emails` (default false).
- New: `POST /me/export`, `POST /me/deletion` (account.md), wrong-password lockout (`429 too_many_attempts`
  on re-confirmation routes).

### 2026-10-17 BREAKING

- Sign-in responses add `refresh_token` and `expires_in`; the access token now lives 15 minutes
  (was 60), so clients must refresh. Customer tokens are tied to a session: logout, a password
  change and a password reset end it immediately (`401 session_ended`).
- New: `POST /refresh`, `/logout`, `/logout-all`, `/verify-email`, `/me/verify-email/resend`,
  `/password/forgot`, `/password/reset`.
- Registration sends a welcome email with the confirmation link. `email_verified` on the profile and
  in `onboarding`; `onboarding.complete` now also needs a confirmed email. Checkout needs a
  confirmed email (`409 email_not_verified`).
- Changing the password signs out the other devices and emails a notice. Changing the email clears
  confirmation and emails both addresses.

### 2026-10-16 BREAKING

- `phone` is **required** on `POST /register` (international format). `phone` is stored encrypted.
- `country` is validated against the registry (`GET /meta/countries`), not just two letters;
  lowercase is accepted. `postal_code` and `province` are validated per country.
- New: `preferred_currency`, `onboarding` on the profile, `POST /me/onboarding`.
- `customer` in auth responses and `GET /me` is the profile (adds `onboarding`).
- Emails are case-insensitive.
