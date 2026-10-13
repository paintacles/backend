"""Notification templates. Plain stdlib string building with HTML-escaped
user content — no template engine dependency. One template per order event.
"""

import html

TEMPLATES = (
    "order_confirmation",
    "order_shipped",
    "order_delivered",
    "order_cancelled",
    "order_refunded",
)


def render(template: str, context: dict) -> tuple[str, str, str]:
    """Returns (subject, html, text). Unknown template → ValueError."""
    if template not in TEMPLATES:
        raise ValueError(f"unknown template: {template}")
    esc = {k: html.escape(str(v)) for k, v in context.items()}
    order_no = esc.get("order_number", "?")
    if template == "order_confirmation":
        subject = f"Order {order_no} confirmed"
        body = f"Thanks {esc.get('name', 'there')} — order {order_no} for {esc.get('total', '?')} is confirmed and will route to print shortly."
    elif template == "order_shipped":
        subject = f"Order {order_no} shipped"
        body = f"Good news — order {order_no} shipped. Tracking: {esc.get('tracking', 'pending')} ({esc.get('carrier', '')})."
    elif template == "order_delivered":
        subject = f"Order {order_no} delivered"
        body = f"Order {order_no} was delivered. Something wrong? Reply within 30 days for defects."
    elif template == "order_cancelled":
        subject = f"Order {order_no} cancelled"
        body = f"Order {order_no} was cancelled ({esc.get('reason', 'at your request')}). Refunds land within 5-10 days."
    else:
        subject = f"Order {order_no} refunded"
        body = f"Order {order_no} was refunded ({esc.get('reason', 'see receipt')}). Refunds land within 5-10 days."
    text = body
    page = f"<html><body><p>{body}</p><p>— Paintacles</p></body></html>"
    return subject, page, text
