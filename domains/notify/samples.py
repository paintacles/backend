"""A realistic context for every email: what the callers actually pass.

These are the contract for each template's inputs (a key listed here and not in the registry's
defaults is required), the fixtures for the template tests, and what `scripts/preview_emails.py`
renders so a design change can be looked at in a browser before it ships.
"""

from typing import Any

_LINK = "https://shop.example.com/verify-email?token=abc123"
_ADMIN_LINK = "https://shop.example.com/admin/accept-invite?token=abc123"

_RECEIPT = {
    "name": "Ada",
    "invoice_number": "INV-2026-000042",
    "order_number": "PT-10042",
    "date": "2026-10-17",
    "lines": [
        {"title": "Harbour at Dusk, A2 poster", "qty": 1, "line_total": "$38.00"},
        {"title": "Wildflower Study, 50 x 70 cm print", "qty": 2, "line_total": "$64.00"},
    ],
    "subtotal": "$102.00",
    "discount": "$10.00",
    "discount_raw": 1000,
    "shipping": "$7.50",
    "tax_rule": "VAT 20%",
    "tax": "$16.58",
    "total": "$99.50",
}

SAMPLE_CONTEXTS: dict[str, dict[str, Any]] = {
    "order_confirmation": {
        "name": "Ada",
        "order_number": "PT-10042",
        "total": "$99.50",
        "hold_minutes": 60,
        "release_at": "2026-10-17 15:00 UTC",
        "is_gift": False,
    },
    "order_shipped": {
        "order_number": "PT-10042",
        "carrier": "DHL",
        "tracking": "JD014600006281234567",
        "tracking_url": "https://track.example.com/JD014600006281234567",
        "unsubscribe_url": "https://shop.example.com/unsubscribe?token=abc123",
    },
    "order_delivered": {
        "order_number": "PT-10042",
        "unsubscribe_url": "https://shop.example.com/unsubscribe?token=abc123",
    },
    "order_cancelled": {"order_number": "PT-10042", "refunded": True},
    "order_receipt": _RECEIPT,
    "credit_note_issued": {
        "credit_note_number": "CN-2026-000007",
        "invoice_number": "INV-2026-000042",
        "order_number": "PT-10042",
        "date": "2026-10-20",
        "amount": "$38.00",
        "tax": "$6.33",
    },
    "refund_approved": {
        "order_number": "PT-10042",
        "amount": "$38.00",
        "requested_on": "2026-10-18",
    },
    "refund_declined": {
        "order_number": "PT-10042",
        "amount": "$38.00",
        "requested_on": "2026-10-18",
    },
    "charge_returned": {
        "order_number": "PT-10042",
        "amount": "$99.50",
        "charged_on": "2026-10-17",
        "kind": "duplicate",
    },
    "promotion_announcement": {
        "name": "Ada",
        "title": "Autumn sale",
        "description": "Ten percent off your order",
        "value": "10% off",
        "code": "AUTUMN10",
        "ends_on": "30 November 2026",
        "link": "https://shop.example.com/",
        "unsubscribe_url": "https://shop.example.com/unsubscribe?token=abc123",
    },
    "cart_reminder": {
        "name": "Ada",
        "lines": [
            {"title": "Sunset Tee, M", "qty": 1, "line_total": "$29.00"},
            {"title": "Harbour Print, A3", "qty": 2, "line_total": "$48.00"},
        ],
        "more": 1,
        "subtotal": "$77.00",
        "link": "https://shop.example.com/",
        "unsubscribe_url": "https://shop.example.com/unsubscribe?token=abc123",
    },
    "wishlist_digest": {
        "name": "Ada",
        "lines": [
            {
                "title": "Sunset Tee",
                "options": "Size: M, Colour: Navy",
                "image_url": "https://cdn.example.com/renditions/abc/320.webp",
                "link": "https://shop.example.com/account/wishlist?variant=1",
            },
            {
                "title": "Harbour Print",
                "options": "Size: A3",
                "image_url": None,
                "link": "https://shop.example.com/account/wishlist?variant=2",
            },
        ],
        "more_count": 3,
        "link": "https://shop.example.com/account/wishlist",
        "unsubscribe_url": "https://shop.example.com/unsubscribe?token=abc123",
    },
    "review_request": {
        "name": "Ada",
        "order_number": "PT-10042",
        "items": [
            {"title": "Harbour at Dusk, A2 poster"},
            {"title": "Wildflower Study, 50 x 70 cm"},
        ],
        "link": "https://shop.example.com/account/reviews?order=1",
        "unsubscribe_url": "https://shop.example.com/unsubscribe?token=abc123",
    },
    "review_reminder": {
        "name": "Ada",
        "order_number": "PT-10042",
        "closes_on": "30 November 2026",
        "items": [{"title": "Harbour at Dusk, A2 poster"}],
        "link": "https://shop.example.com/account/reviews?order=1",
        "unsubscribe_url": "https://shop.example.com/unsubscribe?token=abc123",
    },
    "review_thanks": {
        "subject_line": "Thank you for reviewing Harbour at Dusk, A2 poster",
        "paragraphs": [
            "Hi Ada, your review of Harbour at Dusk, A2 poster reached us.",
            "A person on our team reads each review before it goes on the product page, so it may take a short while to appear.",
            "Harbour at Dusk, A2 poster was chosen for a moment worth keeping. Thank you for choosing it for order PT-10042.",
        ],
        "unsubscribe_url": "https://shop.example.com/unsubscribe?token=abc123",
    },
    "review_added": {"name": "Ada", "product": "Harbour at Dusk, A2 poster"},
    "promotion_reminder": {
        "name": "Ada",
        "title": "Autumn sale",
        "value": "10% off",
        "code": "AUTUMN10",
        "ends_on": "30 November 2026",
        "ending": True,
        "link": "https://shop.example.com/",
        "unsubscribe_url": "https://shop.example.com/unsubscribe?token=abc123",
    },
    "reward_issued": {
        "name": "Ada",
        "title": "Thank you",
        "description": "A little something for being a loyal customer",
        "value": "15% off",
        "code": "THANKYOU15",
        "ends_on": "30 November 2026",
        "link": "https://shop.example.com/",
        "unsubscribe_url": "https://shop.example.com/unsubscribe?token=abc123",
    },
    "egg_discovered": {
        "name": "Ada",
        "title": "The hidden one",
        "value": "$10.00 off",
        "code": "FOUNDIT",
        "ends_on": "30 November 2026",
        "place": "Harbour at Dusk, A2 poster",
        "link": "https://shop.example.com/",
        "unsubscribe_url": "https://shop.example.com/unsubscribe?token=abc123",
    },
    "account_verify_email": {"name": "Ada", "link": _LINK, "valid_hours": 24, "welcome": True},
    "account_password_reset": {"name": "Ada", "link": _LINK, "valid_minutes": 60},
    "account_password_changed": {"name": "Ada"},
    "account_email_changed": {"name": "Ada", "new_email": "ada.new@example.com"},
    "account_confirm_email_change": {"name": "Ada", "link": _LINK, "valid_hours": 24},
    "account_email_change_requested": {"name": "Ada", "new_email": "ada.new@example.com"},
    "account_locked": {"name": "Ada", "minutes": 15},
    "account_data_exported": {"name": "Ada"},
    "account_deleted": {"name": "Ada"},
    "admin_invite": {
        "name": "Sam",
        "invited_by": "Priya",
        "role": "support",
        "link": _ADMIN_LINK,
        "valid_hours": 72,
    },
    "admin_mfa_reset": {"name": "Sam"},
    "admin_mfa_enabled": {"name": "Sam"},
    "admin_mfa_disabled": {"name": "Sam"},
    "admin_password_reset": {"name": "Sam", "link": _ADMIN_LINK, "valid_minutes": 60},
    "admin_password_changed": {"name": "Sam"},
    "admin_new_signin": {"name": "Sam", "device": "Chrome on Windows", "network": "203.0.113.7"},
    "admin_backup_code_used": {"name": "Sam", "remaining": 7},
    "gift_check_in": {"name": "Tolu"},
    "admin_gift_paid": {
        "name": "Sam",
        "order_number": "PT-10042",
        "release_at": "2026-10-17 15:00 UTC",
    },
    "admin_gift_waiting": {"name": "Sam", "order_number": "PT-10042", "hours": 6},
    "quote_received": {
        "name": "Ada",
        "quote_type": "personalisation",
        "item_title": "Harbour at Dusk Hoodie",
        "details": "Text: Ada 2019 under artwork",
    },
    "admin_quote_waiting": {
        "name": "Sam",
        "quote_type": "personalisation",
        "item_title": "Harbour at Dusk Hoodie",
        "customer_name": "Ada Lovelace",
        "customer_email": "ada@example.com",
        "details": "Text: Ada 2019 under artwork",
        "link": _ADMIN_LINK,
    },
    "quote_declined": {
        "name": "Ada",
        "item_title": "Harbour at Dusk Hoodie",
        "customer_message": "Print area is too small to fit the requested lines.",
    },
}
