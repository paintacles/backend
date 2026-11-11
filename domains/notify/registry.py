"""What each email is: its category, whether a customer can switch it off, and which context
keys it tolerates being absent.

The templates themselves are files in `templates/`; this is the registry that says which exist
and how the rest of the system may treat them. A key a template needs and that has no default
here is required: rendering without it raises instead of sending a blank where it belonged.
"""

from collections.abc import Mapping
from typing import Any, NamedTuple

# Mandatory mail is the money trail and the account's security: it is never gated by a
# preference. Optional mail is gated per category (see CATEGORY_DEFAULTS). Audience says who
# receives it.
ORDER_UPDATES = "order_updates"
ORDER_MONEY = "order_money"
ACCOUNT_SECURITY = "account_security"
ADMIN = "admin"
MARKETING = "marketing"
REVIEWS = "reviews"
WISHLIST_ALERTS = "wishlist_alerts"
# The note to a gift's recipient: not a customer choice, so it is not in CATEGORY_DEFAULTS.
GIFTS = "gifts"

CUSTOMER = "customer"
STAFF = "staff"
# Someone a customer gave us the address of. They have no account and no preferences, so the one
# message they get is mandatory and has no way out because nothing follows it.
RECIPIENT = "recipient"


class TemplateMeta(NamedTuple):
    audience: str
    category: str
    mandatory: bool
    # Context keys the template may be given without, and what they then are.
    defaults: Mapping[str, Any] = {}


_NAME = {"name": "there"}
_LINK = {"link": ""}
_PROMO = {"description": "", "link": "", "unsubscribe_url": "", "starts_on": ""}

TEMPLATE_META: dict[str, TemplateMeta] = {
    "order_confirmation": TemplateMeta(
        CUSTOMER,
        ORDER_MONEY,
        True,
        {**_NAME, "hold_minutes": 0, "release_at": "", "is_gift": False},
    ),
    # An admin-created order waiting for its buyer to pay: the money trail, so mandatory.
    "bulk_order_ready": TemplateMeta(
        CUSTOMER, ORDER_MONEY, True, {**_NAME, **_LINK, "retire_days": 7}
    ),
    # One reminder when the buyer has not paid an admin-created order: the money trail, so
    # mandatory, and sent to nobody who did not already get the order from us.
    "bulk_payment_reminder": TemplateMeta(CUSTOMER, ORDER_MONEY, True, {**_NAME, **_LINK}),
    # Sent once the event product and the design files of the order are gone.
    "bulk_design_deleted": TemplateMeta(CUSTOMER, ORDER_UPDATES, True, {**_NAME, "retire_days": 7}),
    "order_shipped": TemplateMeta(
        CUSTOMER,
        ORDER_UPDATES,
        False,
        {"carrier": "", "tracking": "", "tracking_url": "", "unsubscribe_url": ""},
    ),
    "order_delivered": TemplateMeta(CUSTOMER, ORDER_UPDATES, False, {"unsubscribe_url": ""}),
    "order_cancelled": TemplateMeta(CUSTOMER, ORDER_MONEY, True, {"refunded": False}),
    "order_receipt": TemplateMeta(
        CUSTOMER, ORDER_MONEY, True, {**_NAME, "discount_raw": 0, "discount": "", "lines": []}
    ),
    "credit_note_issued": TemplateMeta(CUSTOMER, ORDER_MONEY, True),
    "refund_approved": TemplateMeta(CUSTOMER, ORDER_MONEY, True, {"manual": False}),
    "refund_declined": TemplateMeta(CUSTOMER, ORDER_MONEY, True),
    "charge_returned": TemplateMeta(CUSTOMER, ORDER_MONEY, True, {"kind": ""}),
    "account_verify_email": TemplateMeta(
        CUSTOMER, ACCOUNT_SECURITY, True, {**_NAME, **_LINK, "welcome": False}
    ),
    "account_password_reset": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True, {**_NAME, **_LINK}),
    "account_password_changed": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True, _NAME),
    "account_email_changed": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True, _NAME),
    "account_confirm_email_change": TemplateMeta(
        CUSTOMER, ACCOUNT_SECURITY, True, {**_NAME, **_LINK}
    ),
    "account_email_change_requested": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True, _NAME),
    "account_locked": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True, _NAME),
    "account_data_exported": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True, _NAME),
    "account_deleted": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True, _NAME),
    # Promotional mail: opt-in (the customer's marketing choice), never mandatory, and each message
    # carries its own way out. `cart_reminder` is a nudge about a cart left alone and offers
    # nothing; `lines` and `subtotal` have no default on purpose, so it never goes out blank.
    "cart_reminder": TemplateMeta(
        CUSTOMER, MARKETING, False, {**_NAME, "more": 0, "link": "", "unsubscribe_url": ""}
    ),
    "promotion_announcement": TemplateMeta(CUSTOMER, MARKETING, False, {**_NAME, **_PROMO}),
    "promotion_reminder": TemplateMeta(
        CUSTOMER, MARKETING, False, {**_NAME, **_PROMO, "ending": False}
    ),
    "reward_issued": TemplateMeta(CUSTOMER, MARKETING, False, {**_NAME, **_PROMO}),
    "egg_discovered": TemplateMeta(CUSTOMER, MARKETING, False, {**_NAME, **_PROMO, "place": ""}),
    # Mail about something the customer set in motion: optional, never marketing, and each has
    # its own category so its unsubscribe link switches off that mail alone.
    "wishlist_digest": TemplateMeta(
        CUSTOMER, WISHLIST_ALERTS, False, {**_NAME, "more_count": 0, "unsubscribe_url": ""}
    ),
    "review_request": TemplateMeta(
        CUSTOMER, REVIEWS, False, {**_NAME, "link": "", "unsubscribe_url": ""}
    ),
    "review_reminder": TemplateMeta(
        CUSTOMER, REVIEWS, False, {**_NAME, "link": "", "unsubscribe_url": ""}
    ),
    "review_thanks": TemplateMeta(CUSTOMER, REVIEWS, False, {"unsubscribe_url": ""}),
    # Recorded on the customer's behalf by an admin: a notice about their account, so mandatory.
    "review_added": TemplateMeta(CUSTOMER, ACCOUNT_SECURITY, True, _NAME),
    "admin_invite": TemplateMeta(STAFF, ADMIN, True, {**_NAME, **_LINK, "invited_by": ""}),
    "admin_mfa_reset": TemplateMeta(STAFF, ADMIN, True, _NAME),
    "admin_mfa_enabled": TemplateMeta(STAFF, ADMIN, True, _NAME),
    "admin_mfa_disabled": TemplateMeta(STAFF, ADMIN, True, _NAME),
    "admin_password_reset": TemplateMeta(STAFF, ADMIN, True, {**_NAME, **_LINK}),
    "admin_password_changed": TemplateMeta(STAFF, ADMIN, True, _NAME),
    "admin_new_signin": TemplateMeta(STAFF, ADMIN, True, _NAME),
    "admin_backup_code_used": TemplateMeta(STAFF, ADMIN, True, _NAME),
    # Work waiting for the owner. Sent to every active owner, never to a customer.
    "gift_check_in": TemplateMeta(RECIPIENT, GIFTS, True, {**_NAME, "keep_days": 90}),
    "admin_gift_paid": TemplateMeta(STAFF, ADMIN, True, {**_NAME, "release_at": ""}),
    "admin_gift_waiting": TemplateMeta(STAFF, ADMIN, True, _NAME),
    "quote_received": TemplateMeta(
        CUSTOMER,
        ORDER_UPDATES,
        True,
        {**_NAME, "quote_type": "personalisation", "item_title": "", "details": ""},
    ),
    "admin_quote_waiting": TemplateMeta(
        STAFF,
        ADMIN,
        True,
        {
            **_NAME,
            "quote_type": "personalisation",
            "item_title": "",
            "customer_email": "",
            "customer_name": "",
            "details": "",
            **_LINK,
        },
    ),
    # A refund on an offline payment: the owner sends the money by hand and confirms it.
    "admin_manual_refund_due": TemplateMeta(
        STAFF,
        ADMIN,
        True,
        {
            **_NAME,
            "order_number": "",
            "amount": "",
            "original_method": "",
            "original_reference": "",
            **_LINK,
        },
    ),
    # An admin-created order was paid by the buyer's card, or an owner recorded money received
    # outside the card processor. The second is also the check on the first owner's word.
    "admin_bulk_order_paid": TemplateMeta(
        STAFF,
        ADMIN,
        True,
        {
            **_NAME,
            "order_number": "",
            "total": "",
            "offline": False,
            "method": "",
            "reference": "",
            "recorded_by": "",
            **_LINK,
        },
    ),
    "quote_declined": TemplateMeta(
        CUSTOMER, ORDER_UPDATES, True, {**_NAME, "item_title": "", "customer_message": ""}
    ),
}
TEMPLATES = tuple(TEMPLATE_META)

# The categories a customer can switch, and whether each is on until they say otherwise.
# Marketing is opt-in and lives on the customer row (marketing_emails), not in the preference
# table, so there is one source of truth for the consent and its timestamp.
CATEGORY_DEFAULTS: dict[str, bool] = {
    ORDER_UPDATES: True,
    MARKETING: False,
    # Mail the customer set in motion themselves (a review of something they bought, a saved item
    # coming back), so it starts on; each has its own switch and its own unsubscribe link.
    REVIEWS: True,
    WISHLIST_ALERTS: True,
}
