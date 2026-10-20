# Admin accounts: `/api/v1/admin/auth` and `/api/v1/admin/team`

Admins exist **by invitation only** (the very first one is created with a script, see the end).
They sign in with a password **and** an authenticator-app code, hold short-lived sessions, and every
administrative action is attributed to a person and recorded in an append-only audit log. Roles:
`owner` (everything, plus the team and the audit log) and `admin` (everything else).

## Sign-in

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/auth/login` | public (10/min) | `{email, password, code}` | 200 `{token, refresh_token, expires_in, admin, backup_codes, backup_codes_remaining}` | 401 `invalid_credentials` (one answer for every failure), 403 `network_not_allowed` |
| POST | `/auth/refresh` | public (10/min) | `{refresh_token}` | 200 `{token, refresh_token, expires_in}` | 401 `invalid_refresh_token` |
| GET | `/auth/me` | admin | none | 200 profile `{id, email, name, role, status, last_login_at (null until the first sign-in), created_at}` | 401 |
| POST | `/auth/logout` | admin | none | 204 | 401 |
| POST | `/auth/logout-all` | admin | none | 204 | 401 |
| POST | `/auth/backup-codes` | admin (10/min) | `{password, code}` (current authenticator code) | 200 `{backup_codes}` (10 new, the old ones die) | 401, 429 |
| GET | `/auth/sessions` | admin | none | 200 `[{id, device, ip_address, created_at, last_used_at, current}]` | 401 |
| DELETE | `/auth/sessions/{session_id}` | admin | none | 204. That device's tokens stop at once | 404 `session_not_found` |
| POST | `/auth/password` | admin | `{current_password, new_password>=14}` | 204. Your other sessions end | 401, 429 `too_many_attempts` |
| POST | `/auth/password/forgot` | public | `{email}` | 204 always | 422 |
| POST | `/auth/password/reset` | public | `{token, new_password>=14}` | 204. Every session ends | 400 `invalid_or_expired_token`, 422 |
| POST | `/auth/accept-invite` | public | `{token, name, password>=14}` | 201 `{email, totp_secret, otpauth_uri}` | 400 `invalid_or_expired_token`, 409 `admin_exists`, 422 |
| POST | `/auth/mfa-setup` | public | `{token, password}` | 200 `{email, totp_secret, otpauth_uri}` | 400, 401 |

`code` is the 6-digit code from the authenticator app, or one of your **backup codes**
(`xxxxx-xxxxx`, case and dashes optional). A code works **once** (the app shows a new one
every 30 seconds). Unknown email, wrong password, wrong code, a disabled account and a locked one all
answer `401 invalid_credentials`. Five wrong answers (password or code) inside 15 minutes lock the
account for 15 minutes; an owner (or the script, below) can unlock it, and a password reset clears it.

Access tokens last 15 minutes, a session 12 idle hours; handle `401 token_expired` by refreshing and
`401 session_ended` by sending the admin to the login page, exactly like customers (customers.md). Every
admin route checks the session on each request, so disabling an admin, signing them out or changing
their password ends their access at once.

## Backup codes, devices and alerts

- The sign-in that switches the account on returns 10 single-use `backup_codes` (stored only as hashes,
  shown once; later sign-ins return `[]` and `backup_codes_remaining`). A backup code signs in without the
  app, counts toward the same lockout when wrong, and emails the admin "a backup code was used".
  Regenerate with `POST /auth/backup-codes`. Resetting the authenticator deletes the codes.
- `GET /auth/sessions` lists where the admin is signed in; `DELETE /auth/sessions/{id}` signs a device out.
- A sign-in from a device and network (/24 IPv4, /48 IPv6) not seen before emails "new sign-in". The very
  first sign-in does not.
- **Every successful state-changing request** (anything but GET/HEAD/OPTIONS) from an admin adds an audit
  row `action: "request"`, `target_type: "route"`, `meta: {method, route, params}` (route as a template such
  as `/api/v1/admin/team/admins/{admin_id}/disable`; never the request body). Services still add their own,
  more specific rows (`invite_created`, ...), so one action can leave two rows.
- `ADMIN_ALLOWED_IPS` (comma-separated IPs or CIDRs, unset = open) restricts every admin route, including
  sign-in and password recovery, to those networks: `403 network_not_allowed`. The caller address follows
  `TRUSTED_PROXY_HEADER` / `TRUSTED_PROXY_HOPS` as for rate limits; a bad entry stops the app starting.

## Accepting an invitation

The invitation email links to `{ADMIN_BASE_URL}/accept-invite?token=...` (valid 72 hours, once; build that
page). The admin chooses a name and a password (14+ characters), and the response shows the authenticator
secret and an `otpauth://` URI **once**: render the URI as a QR code and also show the secret as text.
The account stays `pending_mfa` until the admin signs in with a valid code from that secret, which switches
it on. If an owner resets someone's authenticator the email link goes to `{ADMIN_BASE_URL}/mfa-setup?token=...`;
that page asks for the password and calls `POST /auth/mfa-setup` for a new secret. Password recovery uses
`{ADMIN_BASE_URL}/reset-password?token=...`.

## The team (owners change it; every admin can read it)

| Method | Path | Who | Body | Success | Errors |
|---|---|---|---|---|---|
| GET | `/team` | admin | none | 200 `{admins: [...], invites: [...]}` (pending invitations). Admins are the profile above; an invite is `{id, email, role, expires_at, created_at}` | 401 |
| POST | `/team/invites` | owner | `{email, role: "admin"\|"owner", reason, confirmed}` | 201 invite. The link is emailed; a new invitation to the same address replaces the old | 403 `owner_required`, 409 `admin_exists`, 422 `unconfirmed` |
| POST | `/team/invites/{id}/revoke` | owner | `{reason, confirmed}` | 204 | 404 `invite_not_found` |
| POST | `/team/admins/{id}/role` | owner | `{role, reason, confirmed}` | 200 profile | 409 `self_change`/`last_owner` |
| POST | `/team/admins/{id}/disable` | owner | `{reason, confirmed}` | 200 profile. Their sessions end now | 409 `self_change`/`last_owner` |
| POST | `/team/admins/{id}/enable` | owner | `{reason, confirmed}` | 200 profile | 404 |
| POST | `/team/admins/{id}/reset-mfa` | owner | `{reason, confirmed}` | 200 profile (`pending_mfa`). Signs them out and emails a setup link | 409 `admin_disabled` |
| POST | `/team/admins/{id}/sign-out` | owner | `{reason, confirmed}` | 204 | 404 |
| GET | `/team/audit-log?action=&admin_id=&page=` | owner | none | 200 paginated `{admin_email, action, target_type, target_id, meta, created_at}` | 403 |

Rules that keep the console reachable: you cannot disable or change the role of **yourself**, and the
last active owner can never be disabled or demoted. Reasons are required (10+ characters) and stored in the
audit log with the action. The audit log has no edit or delete path. It records invitations, sign-ins, role
and status changes, authenticator and password resets, customer support actions and order cancellations
made from the console (other admin writes keep their own ledgers: order events, refund decisions, catalog
history).

## Creating the first owner

There is no signup and no invitation without an existing admin, so whoever holds the database runs:

```
.venv/bin/python scripts/create_first_admin.py --email you@example.com --name "Your Name"
```

It asks for a password (14+ characters; or set `ADMIN_BOOTSTRAP_PASSWORD` for provisioning and unset it
afterwards) and prints the authenticator secret **once**. It refuses to run when any admin exists. Recovery
for the same person: `--reset-mfa EMAIL` prints a new secret (signs them out), `--unlock EMAIL` lifts a
lockout. Everyone else is invited from the console.

## Changelog

### 2026-10-19

- New: backup codes, `GET/DELETE /auth/sessions`, new-device and backup-code emails, audit rows for every
  successful admin write, optional `ADMIN_ALLOWED_IPS`.
- `AdminLogin.code` now also accepts a backup code (up to 16 characters). The login response gains
  `backup_codes` and `backup_codes_remaining`.

### 2026-10-18

- New: invite-only admin accounts with authenticator codes, sessions, a team API and an audit log.
- **BREAKING:** admin tokens are no longer minted by hand. An admin route now answers `401 session_ended`
  to any token that does not belong to a live admin session (anything not obtained from `/admin/auth/login`).
