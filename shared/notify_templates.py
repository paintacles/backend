"""Notification templates. Plain stdlib string building with HTML-escaped
user content — no template engine dependency. One template per order event.
"""

import html
from typing import NamedTuple

# What each template is for, which decides whether a customer can switch it off. Mandatory mail
# is the money trail and the account's security: it is never gated by a preference. Optional
# mail is gated per category (see CATEGORY_DEFAULTS). Audience says who receives it.
ORDER_UPDATES = "order_updates"
ORDER_MONEY = "order_money"
ACCOUNT_SECURITY = "account_security"
ADMIN = "admin"
MARKETING = "marketing"

CUSTOMER = "customer"
STAFF = "staff"


class TemplateMeta(NamedTuple):
    audience: str
    category: str
    mandatory: bool


TEMPLATE_META: dict[str, TemplateMeta] = {
    "order_confirmation": TemplateMeta(CUSTOMER, ORDER_MONEY, True),
    "order_shipped": TemplateMeta(CUSTOMER, ORDER_UPDATES, False),
    "order_delivered": TemplateMeta(CUSTOMER, ORDER_UPDATES, False),
    "order_cancelled": TemplateMeta(CUSTOMER, ORDER_MONEY, True),
    "order_receipt": TemplateMeta(CUSTOMER, ORDER_MONEY, True),
    "credit_note_issued": TemplateMeta(CUSTOMER, ORDER_MONEY, True),
    "refund_approved": TemplateMeta(CUSTOMER, ORDER_MONEY, True),
    "refund_declined": TemplateMeta(CUSTOMER, ORDER_MONEY, True),
    "charge_returned": TemplateMeta(CUSTOMER, ORDER_MONEY, True),
    "account_verify_email": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True),
    "account_password_reset": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True),
    "account_password_changed": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True),
    "account_email_changed": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True),
    "account_confirm_email_change": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True),
    "account_email_change_requested": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True),
    "account_locked": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True),
    "account_data_exported": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True),
    "account_deleted": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True),
    "admin_invite": TemplateMeta(STAFF, ADMIN, True),
    "admin_mfa_reset": TemplateMeta(STAFF, ADMIN, True),
    "admin_password_reset": TemplateMeta(STAFF, ADMIN, True),
    "admin_password_changed": TemplateMeta(STAFF, ADMIN, True),
    "admin_new_signin": TemplateMeta(STAFF, ADMIN, True),
    "admin_backup_code_used": TemplateMeta(STAFF, ADMIN, True),
}
TEMPLATES = tuple(TEMPLATE_META)

# The categories a customer can switch, and whether each is on until they say otherwise.
# Marketing is opt-in and lives on the customer row (marketing_emails), not in the preference
# table, so there is one source of truth for the consent and its timestamp.
CATEGORY_DEFAULTS: dict[str, bool] = {ORDER_UPDATES: True, MARKETING: False}

_FONT = "Arial, Helvetica, sans-serif"
_TH = (
    f"padding:8px 0; border-bottom:2px solid #e5e7eb; font-family:{_FONT}; font-size:12px; "
    "font-weight:bold; color:#6b7280; text-transform:uppercase;"
)
_TD = (
    f"padding:12px 0; border-bottom:1px solid #f3f4f6; font-family:{_FONT}; font-size:14px; "
    "color:#111827;"
)
_KEY = f"padding:4px 0; font-family:{_FONT}; font-size:13px; color:#6b7280;"
_VAL = f"padding:4px 0; font-family:{_FONT}; font-size:13px; color:#111827;"
_TOTAL = (
    f"padding:12px 0 0 0; border-top:2px solid #111827; font-family:{_FONT}; font-size:16px; "
    "font-weight:bold; color:#111827;"
)

# Outlook-safe skeleton from .agents/skills/email-newsletter (table layout, inlined CSS,
# MSO fixed-width wrapper, dark-mode overrides in <style>). Transactional footer.
_PAGE = """<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta http-equiv="X-UA-Compatible" content="IE=edge">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark">
<title>{title}</title>
<style>
  body, table, td, a {{ -webkit-text-size-adjust: 100%; -ms-text-size-adjust: 100%; }}
  table, td {{ mso-table-lspace: 0pt; mso-table-rspace: 0pt; }}
  body {{ margin: 0; padding: 0; width: 100% !important; height: 100% !important; }}
  @media only screen and (max-width: 600px) {{
    .email-container {{ width: 100% !important; max-width: 100% !important; }}
    .mobile-padding {{ padding-left: 20px !important; padding-right: 20px !important; }}
  }}
  @media (prefers-color-scheme: dark) {{
    .dark-bg {{ background-color: #1a1a1a !important; }}
    .dark-text {{ color: #f0f0f0 !important; }}
    .dark-card {{ background-color: #2a2a2a !important; }}
    .dark-border {{ border-color: #3a3a3a !important; }}
  }}
</style>
</head>
<body style="margin:0; padding:0; background-color:#f4f4f5;" class="dark-bg">
<div style="display:none; max-height:0; overflow:hidden; opacity:0; mso-hide:all;">
  {preheader}&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;
</div>
<center style="width:100%; background-color:#f4f4f5;" class="dark-bg">
<!--[if mso]>
<table role="presentation" width="600" align="center" cellpadding="0" cellspacing="0" border="0">
<tr><td>
<![endif]-->
<table role="presentation" class="email-container" width="100%" style="max-width:600px; margin:0 auto; background-color:#ffffff;" cellpadding="0" cellspacing="0" border="0" align="center" bgcolor="#ffffff">
{rows}
  <tr>
    <td style="padding:24px 20px; font-family:{font}; font-size:12px; color:#6b7280; text-align:center;" class="mobile-padding dark-text">
      Paintacles. Questions about this message? Just reply to this email.
    </td>
  </tr>
</table>
<!--[if mso]>
</td></tr>
</table>
<![endif]-->
</center>
</body>
</html>
"""


def _row(inner: str, pad: str = "0 20px") -> str:
    return f'  <tr><td style="padding:{pad};" class="mobile-padding">{inner}</td></tr>\n'


def _totals(pairs: list[tuple[str, str]], total_label: str, total_value: str) -> str:
    rows = "".join(
        f'<tr><td style="{_KEY}" class="dark-text" align="right" width="70%">{k}</td>'
        f'<td style="{_VAL}" class="dark-text" align="right">{v}</td></tr>'
        for k, v in pairs
    )
    rows += (
        f'<tr><td style="{_TOTAL}" class="dark-text dark-border" align="right">{total_label}</td>'
        f'<td style="{_TOTAL}" class="dark-text dark-border" align="right">{total_value}</td></tr>'
    )
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{rows}</table>'


def _render_receipt(ctx: dict) -> tuple[str, str, str]:
    """Context holds pre-formatted strings plus `lines`: [{title, qty, line_total}]."""
    e = {k: html.escape(str(v)) for k, v in ctx.items() if k != "lines"}
    lines = ctx.get("lines") or []
    subject = f"Receipt {e['invoice_number']} for order {e['order_number']}"
    head = (
        f'<p style="margin:0; font-family:{_FONT}; font-size:20px; font-weight:bold; '
        f'color:#111827;" class="dark-text">Thanks {e["name"]}, payment received</p>'
        f'<p style="margin:8px 0 0 0; font-family:{_FONT}; font-size:13px; color:#6b7280;" '
        f'class="dark-text">Receipt {e["invoice_number"]} &middot; Order {e["order_number"]} '
        f"&middot; {e['date']}</p>"
    )
    items = (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
        f'<tr><td style="{_TH}" class="dark-text dark-border">Item</td>'
        f'<td style="{_TH} text-align:center;" class="dark-text dark-border" width="60">Qty</td>'
        f'<td style="{_TH} text-align:right;" class="dark-text dark-border" width="90">Price</td></tr>'
    )
    for line in lines:
        items += (
            f'<tr><td style="{_TD}" class="dark-text dark-border">{html.escape(str(line["title"]))}</td>'
            f'<td style="{_TD} text-align:center;" class="dark-text dark-border">{html.escape(str(line["qty"]))}</td>'
            f'<td style="{_TD} text-align:right;" class="dark-text dark-border">{html.escape(str(line["line_total"]))}</td></tr>'
        )
    items += "</table>"
    pairs = [("Subtotal", e["subtotal"])]
    if ctx.get("discount_raw"):
        pairs.append(("Discount", "-" + e["discount"]))
    pairs += [("Shipping", e["shipping"]), (f"Tax ({e['tax_rule']})", e["tax"])]
    rows = (
        _row("&nbsp;", "12px 20px 0 20px")
        + _row(head, "16px 20px 8px 20px")
        + _row(items)
        + _row(_totals(pairs, "Total paid", e["total"]), "16px 20px 24px 20px")
    )
    page = _PAGE.format(title=subject, preheader=f"Total {e['total']}", rows=rows, font=_FONT)
    text_lines = "\n".join(f"{ln['title']} x{ln['qty']}  {ln['line_total']}" for ln in lines)
    text = (
        f"Thanks {ctx['name']}, payment received.\n"
        f"Receipt {ctx['invoice_number']} / Order {ctx['order_number']} / {ctx['date']}\n\n"
        f"{text_lines}\n\nSubtotal {ctx['subtotal']}\n"
        + (f"Discount -{ctx['discount']}\n" if ctx.get("discount_raw") else "")
        + f"Shipping {ctx['shipping']}\nTax ({ctx['tax_rule']}) {ctx['tax']}\n"
        f"Total paid {ctx['total']}\n"
    )
    return subject, page, text


def _render_refund_decision(template: str, ctx: dict) -> tuple[str, str, str]:
    """Customer email for an admin's decision on their refund request.

    Deliberately generic: the admin's written reason is an internal note and is never
    included (it may reference other customers, fraud checks or staff names).
    """
    e = {k: html.escape(str(v)) for k, v in ctx.items()}
    if template == "refund_approved":
        subject = f"Your refund for order {e['order_number']} was approved"
        heading = f"Refund of {e['amount']} approved"
        detail = (
            "We approved your refund request and sent it to your card issuer. "
            "Card refunds can take 3 to 15 days to appear, depending on your bank. "
            "We will email a credit note when it completes."
        )
    else:
        subject = f"Update on your refund request for order {e['order_number']}"
        heading = f"We could not approve your refund of {e['amount']}"
        detail = (
            "After review we were not able to approve this request. If you think this is a "
            "mistake or have more details, just reply to this email and we will take another look."
        )
    head = (
        f'<p style="margin:0; font-family:{_FONT}; font-size:20px; font-weight:bold; '
        f'color:#111827;" class="dark-text">{heading}</p>'
        f'<p style="margin:8px 0 0 0; font-family:{_FONT}; font-size:13px; color:#6b7280;" '
        f'class="dark-text">Order {e["order_number"]} &middot; Requested {e["requested_on"]}</p>'
        f'<p style="margin:12px 0 0 0; font-family:{_FONT}; font-size:14px; color:#111827;" '
        f'class="dark-text">{detail}</p>'
    )
    rows = _row("&nbsp;", "12px 20px 0 20px") + _row(head, "16px 20px 24px 20px")
    page = _PAGE.format(title=subject, preheader=heading, rows=rows, font=_FONT)
    text = (
        f"{ctx['amount']}: "
        + (
            "refund approved. "
            if template == "refund_approved"
            else "refund request not approved. "
        )
        + f"Order {ctx['order_number']}, requested {ctx['requested_on']}.\n"
        + (
            "Card refunds can take 3 to 15 days to appear. We will email a credit note when it "
            "completes.\n"
            if template == "refund_approved"
            else "Reply to this email if you think this is a mistake.\n"
        )
    )
    return subject, page, text


def _simple_page(
    subject: str, heading: str, paragraphs: list[str], button: tuple[str, str] | None = None
):
    """One heading, a few paragraphs and an optional button, in the shared skeleton."""
    body = f'<p style="margin:0; font-family:{_FONT}; font-size:20px; font-weight:bold; color:#111827;" class="dark-text">{heading}</p>'
    for paragraph in paragraphs:
        body += (
            f'<p style="margin:12px 0 0 0; font-family:{_FONT}; font-size:14px; color:#111827;" '
            f'class="dark-text">{paragraph}</p>'
        )
    if button:
        label, href = button
        body += (
            f'<p style="margin:20px 0 0 0;"><a href="{href}" style="background:#111827; color:#ffffff; '
            f"font-family:{_FONT}; font-size:14px; padding:12px 20px; text-decoration:none; "
            f'display:inline-block;">{label}</a></p>'
        )
    rows = _row("&nbsp;", "12px 20px 0 20px") + _row(body, "16px 20px 24px 20px")
    return _PAGE.format(title=subject, preheader=heading, rows=rows, font=_FONT)


def _render_order_confirmation(ctx: dict) -> tuple[str, str, str]:
    """Sent when payment is confirmed (not at checkout): says what happens next and when the
    window to cancel for a full refund closes."""
    e = {k: html.escape(str(v)) for k, v in ctx.items()}
    subject = f"Payment received for order {e['order_number']}"
    held = int(ctx.get("hold_minutes", 0) or 0) > 0
    paragraphs = [
        (
            f"Thanks {e.get('name', 'there')}, we received your payment of {e['total']} "
            f"for order {e['order_number']}."
        ),
    ]
    if held:
        paragraphs.append(
            f"Your order is on hold for {e['hold_minutes']} minutes, until {e['release_at']}. "
            "Until then you can cancel it from your account and we will refund you in full "
            "automatically. After that it goes to print and can no longer be cancelled."
        )
    else:
        paragraphs.append("Your order is going to print now.")
    paragraphs.append("We will email you again when it ships, with tracking.")
    page = _simple_page(subject, "Payment received", paragraphs)
    text = "\n\n".join(p.replace("&nbsp;", " ") for p in [html.unescape(x) for x in paragraphs])
    return subject, page, text + "\n"


def _render_account(template: str, ctx: dict) -> tuple[str, str, str]:
    """Account emails: confirm the address (with a welcome on sign-up), reset a password, and
    the notices sent when a password or email changes. Links are built by the dispatcher."""
    e = {k: html.escape(str(v)) for k, v in ctx.items()}
    name = e.get("name") or "there"
    link = _safe_url(ctx.get("link"))
    if template == "account_verify_email":
        welcome = bool(ctx.get("welcome"))
        subject = "Welcome to Paintacles: confirm your email" if welcome else "Confirm your email"
        paragraphs = [
            f"Welcome, {name}. Your account is ready." if welcome else f"Hi {name},",
            (
                "Confirm your email address so we can send you your order updates and receipts. "
                f"The link works for {e['valid_hours']} hours."
            ),
            "If you did not create this account you can ignore this email.",
        ]
        button = ("Confirm email", link) if link else None
        heading = "Welcome to Paintacles" if welcome else "Confirm your email"
        text_link = link or ""
    elif template == "account_password_reset":
        subject = "Reset your password"
        paragraphs = [
            f"Hi {name},",
            (
                "Someone asked to reset the password for this account. The link works for "
                f"{e['valid_minutes']} minutes and only once."
            ),
            "If it was not you, ignore this email. Your password has not changed.",
        ]
        button = ("Choose a new password", link) if link else None
        heading = "Reset your password"
        text_link = link or ""
    elif template == "account_password_changed":
        subject = "Your password was changed"
        paragraphs = [
            f"Hi {name},",
            (
                "The password for your Paintacles account was just changed and you were "
                "signed out on your other devices."
            ),
            "If this was not you, reset your password now and reply to this email.",
        ]
        button = None
        heading = "Password changed"
        text_link = ""
    elif template == "account_confirm_email_change":
        subject = "Confirm your new email"
        paragraphs = [
            f"Hi {name},",
            (
                "Confirm this address to make it the email on your Paintacles account. "
                f"The link works for {e['valid_hours']} hours."
            ),
            "If you did not ask for this, ignore this email and nothing changes.",
        ]
        button = ("Confirm new email", link) if link else None
        heading = "Confirm your new email"
        text_link = link or ""
    elif template == "account_email_change_requested":
        subject = "Email change requested on your account"
        paragraphs = [
            f"Hi {name},",
            (
                f"Someone asked to change the email on your Paintacles account to "
                f"{e['new_email']}. It only changes if that address confirms."
            ),
            "If this was not you, change your password now.",
        ]
        button = None
        heading = "Email change requested"
        text_link = ""
    elif template == "account_locked":
        subject = "Too many failed sign-in attempts"
        paragraphs = [
            f"Hi {name},",
            (
                f"There were several wrong password attempts on your account. Sign-in is paused "
                f"for {e['minutes']} minutes."
            ),
            "If it was not you, reset your password to unlock the account right away.",
        ]
        button = None
        heading = "Sign-in paused"
        text_link = ""
    elif template == "account_data_exported":
        subject = "Your data was downloaded"
        paragraphs = [
            f"Hi {name},",
            "A copy of your Paintacles account data was just downloaded from your account.",
            "If this was not you, change your password now.",
        ]
        button = None
        heading = "Data downloaded"
        text_link = ""
    elif template == "account_deleted":
        subject = "Your Paintacles account was deleted"
        paragraphs = [
            f"Hi {name},",
            (
                "Your account and personal details were deleted. Records we must keep for tax "
                "and accounting (orders and invoices) stay, without your contact details."
            ),
            "If this was not you, contact us right away.",
        ]
        button = None
        heading = "Account deleted"
        text_link = ""
    else:  # account_email_changed
        subject = "Your account email was changed"
        paragraphs = [
            f"Hi {name},",
            (
                f"The email on your Paintacles account was changed to {e['new_email']}. "
                "Order updates now go there."
            ),
            "If this was not you, reply to this email right away.",
        ]
        button = None
        heading = "Email changed"
        text_link = ""
    page = _simple_page(subject, heading, paragraphs, button)
    text = "\n\n".join(html.unescape(p) for p in paragraphs)
    if text_link:
        text += f"\n\n{text_link}"
    return subject, page, text + "\n"


def _render_admin(template: str, ctx: dict) -> tuple[str, str, str]:
    """Admin console emails: invitation, authenticator re-enrolment, password recovery."""
    e = {k: html.escape(str(v)) for k, v in ctx.items()}
    name = e.get("name") or "there"
    link = _safe_url(ctx.get("link"))
    if template == "admin_invite":
        subject = "You are invited to the Paintacles admin console"
        paragraphs = [
            f"{e.get('invited_by') or 'A colleague'} invited you as {e['role']}.",
            (
                "Accept the invitation to choose a password and set up an authenticator app. "
                f"The link works for {e['valid_hours']} hours and only once."
            ),
        ]
        heading, button = "Admin invitation", ("Accept invitation", link) if link else None
    elif template == "admin_mfa_reset":
        subject = "Set up your authenticator again"
        paragraphs = [
            f"Hi {name},",
            (
                "An owner reset your authenticator and signed you out. Open the link, confirm your "
                f"password and add the new secret to your app. The link works for "
                f"{e['valid_hours']} hours and only once."
            ),
            "If you did not expect this, tell an owner.",
        ]
        heading, button = "Authenticator reset", ("Set up authenticator", link) if link else None
    elif template == "admin_password_reset":
        subject = "Reset your admin password"
        paragraphs = [
            f"Hi {name},",
            (
                f"Someone asked to reset your admin password. The link works for "
                f"{e['valid_minutes']} minutes and only once. You will still need your "
                "authenticator to sign in."
            ),
            "If it was not you, ignore this email.",
        ]
        heading, button = "Reset your password", ("Choose a new password", link) if link else None
    elif template == "admin_new_signin":
        subject = "New sign-in to the admin console"
        paragraphs = [
            f"Hi {name},",
            f"Your account was just signed in from a new place: {e['device']} ({e['network']}).",
            "If this was you, nothing to do. If not, change your password now and tell an owner.",
        ]
        heading, button = "New sign-in", None
    elif template == "admin_backup_code_used":
        subject = "A backup code was used to sign in"
        paragraphs = [
            f"Hi {name},",
            (
                "A backup code was just used to sign in to your admin account. "
                f"You have {e['remaining']} left."
            ),
            "If this was not you, change your password and tell an owner right away.",
        ]
        heading, button = "Backup code used", None
    else:  # admin_password_changed
        subject = "Your admin password was changed"
        paragraphs = [
            f"Hi {name},",
            "Your admin password was just changed and your other sessions were ended.",
            "If this was not you, tell an owner right away.",
        ]
        heading, button = "Password changed", None
    page = _simple_page(subject, heading, paragraphs, button)
    text = "\n\n".join(html.unescape(p) for p in paragraphs)
    if button:
        text += f"\n\n{button[1]}"
    return subject, page, text + "\n"


def _safe_url(url: object) -> str | None:
    text = str(url or "")
    return text if text.startswith(("https://", "http://")) else None


def _unsubscribe_note(ctx: dict) -> tuple[str, str] | None:
    """The line that lets a customer stop an optional email: (html, text), or None when the
    dispatcher gave no link (the message then goes without one)."""
    url = _safe_url(ctx.get("unsubscribe_url"))
    if url is None:
        return None
    href = html.escape(url, quote=True)
    return (
        f'Do not want these updates? <a href="{href}">Stop these emails</a>.',
        f"Stop these emails: {url}",
    )


def _render_order_shipped(ctx: dict) -> tuple[str, str, str]:
    e = {k: html.escape(str(v)) for k, v in ctx.items()}
    subject = f"Order {e['order_number']} has shipped"
    carrier = f" with {e['carrier']}" if ctx.get("carrier") else ""
    number = f" Tracking number: {e['tracking']}." if ctx.get("tracking") else ""
    paragraphs = [f"Good news, order {e['order_number']} is on its way{carrier}.{number}"]
    url = _safe_url(ctx.get("tracking_url"))
    button = ("Track your parcel", html.escape(url, quote=True)) if url else None
    text = html.unescape(paragraphs[0]) + (f"\nTrack it: {url}" if url else "") + "\n"
    if note := _unsubscribe_note(ctx):
        paragraphs.append(note[0])
        text += note[1] + "\n"
    page = _simple_page(subject, "Your order has shipped", paragraphs, button)
    return subject, page, text


def _render_charge_returned(ctx: dict) -> tuple[str, str, str]:
    """Customer email: an unexpected charge on their card is being returned.

    Plain and generic: no operator reason, no provider ids. Says what happened to the order
    (a duplicate leaves it paid; a mismatch leaves it unpaid and payable)."""
    e = {k: html.escape(str(v)) for k, v in ctx.items()}
    duplicate = ctx.get("kind") == "duplicate"
    subject = f"We are returning a charge of {e['amount']} for order {e['order_number']}"
    heading = f"Refund of {e['amount']} on its way"
    if duplicate:
        detail = (
            "Your card was charged twice for this order. We have sent a refund for the extra "
            "charge to your card issuer. Your order is paid and is not affected."
        )
    else:
        detail = (
            "A charge on your card did not match this order, so we could not accept it as "
            "payment. We have sent a refund to your card issuer. Your order is still unpaid, "
            "and you can pay for it again whenever you like."
        )
    detail += " Card refunds can take 3 to 15 days to appear, depending on your bank."
    head = (
        f'<p style="margin:0; font-family:{_FONT}; font-size:20px; font-weight:bold; '
        f'color:#111827;" class="dark-text">{heading}</p>'
        f'<p style="margin:8px 0 0 0; font-family:{_FONT}; font-size:13px; color:#6b7280;" '
        f'class="dark-text">Order {e["order_number"]} &middot; Charged {e["charged_on"]}</p>'
        f'<p style="margin:12px 0 0 0; font-family:{_FONT}; font-size:14px; color:#111827;" '
        f'class="dark-text">{detail}</p>'
    )
    rows = _row("&nbsp;", "12px 20px 0 20px") + _row(head, "16px 20px 24px 20px")
    page = _PAGE.format(title=subject, preheader=heading, rows=rows, font=_FONT)
    text = (
        f"{ctx['amount']}: refund on its way. Order {ctx['order_number']}, charged "
        f"{ctx['charged_on']}.\n{detail}\n"
    )
    return subject, page, text


def _render_credit_note(ctx: dict) -> tuple[str, str, str]:
    e = {k: html.escape(str(v)) for k, v in ctx.items()}
    subject = f"Credit note {e['credit_note_number']} for order {e['order_number']}"
    head = (
        f'<p style="margin:0; font-family:{_FONT}; font-size:20px; font-weight:bold; '
        f'color:#111827;" class="dark-text">Refund of {e["amount"]} issued</p>'
        f'<p style="margin:8px 0 0 0; font-family:{_FONT}; font-size:13px; color:#6b7280;" '
        f'class="dark-text">Credit note {e["credit_note_number"]} for receipt {e["invoice_number"]} '
        f"&middot; Order {e['order_number']} &middot; {e['date']}</p>"
        f'<p style="margin:12px 0 0 0; font-family:{_FONT}; font-size:13px; color:#111827;" '
        f'class="dark-text">Card refunds can take 3 to 15 days to appear, depending on your bank.</p>'
    )
    pairs = [("Includes tax", e["tax"])]
    rows = (
        _row("&nbsp;", "12px 20px 0 20px")
        + _row(head, "16px 20px 8px 20px")
        + _row(_totals(pairs, "Refunded", e["amount"]), "16px 20px 24px 20px")
    )
    page = _PAGE.format(title=subject, preheader=f"Refunded {e['amount']}", rows=rows, font=_FONT)
    text = (
        f"Refund of {ctx['amount']} issued.\n"
        f"Credit note {ctx['credit_note_number']} for receipt {ctx['invoice_number']} "
        f"/ Order {ctx['order_number']} / {ctx['date']}\n"
        f"Includes tax {ctx['tax']}. Card refunds can take 3 to 15 days to appear.\n"
    )
    return subject, page, text


def render(template: str, context: dict) -> tuple[str, str, str]:
    """Returns (subject, html, text). Unknown template → ValueError."""
    if template not in TEMPLATES:
        raise ValueError(f"unknown template: {template}")
    if template.startswith("admin_"):
        return _render_admin(template, context)
    if template.startswith("account_"):
        return _render_account(template, context)
    if template == "order_receipt":
        return _render_receipt(context)
    if template == "order_confirmation":
        return _render_order_confirmation(context)
    if template == "order_shipped":
        return _render_order_shipped(context)
    if template == "credit_note_issued":
        return _render_credit_note(context)
    if template == "charge_returned":
        return _render_charge_returned(context)
    if template in ("refund_approved", "refund_declined"):
        return _render_refund_decision(template, context)
    esc = {k: html.escape(str(v)) for k, v in context.items()}
    order_no = esc.get("order_number", "?")
    if template == "order_delivered":
        subject = f"Order {order_no} was delivered"
        body = f"Order {order_no} was delivered. Something wrong? Reply within 30 days for defects."
    else:  # order_cancelled
        subject = f"Order {order_no} cancelled"
        if context.get("refunded"):
            body = (
                f"Order {order_no} was cancelled. It had not gone to print, so your full payment "
                "is being refunded automatically. Card refunds can take 3 to 15 days to appear, "
                "depending on your bank."
            )
        else:
            body = f"Order {order_no} was cancelled. You were not charged."
    paragraphs = [body]
    text = html.unescape(body) + "\n"
    if template == "order_delivered" and (note := _unsubscribe_note(context)):
        paragraphs.append(note[0])
        text += note[1] + "\n"
    page = _simple_page(subject, subject, paragraphs)
    return subject, page, text
