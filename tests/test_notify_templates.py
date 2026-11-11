"""The email templates: the registry, every message rendered, and the guarantees around them
(strict inputs, escaping, one-line subjects, text that matches the HTML, brand colours)."""

import re
from html.parser import HTMLParser

import pytest
from jinja2 import UndefinedError

from domains.notify.registry import (
    ACCOUNT_SECURITY,
    ADMIN,
    CATEGORY_DEFAULTS,
    CUSTOMER,
    MARKETING,
    ORDER_MONEY,
    ORDER_UPDATES,
    RECIPIENT,
    STAFF,
    TEMPLATE_META,
    TEMPLATES,
    WISHLIST_ALERTS,
)
from domains.notify.rendering import BRAND, TEMPLATE_DIR, render
from domains.notify.samples import SAMPLE_CONTEXTS

# -- the registry ---------------------------------------------------------------------------------


def test_there_are_thirty_nine_templates_and_each_is_described():
    assert len(TEMPLATES) == 47
    assert set(TEMPLATES) == set(TEMPLATE_META) == set(SAMPLE_CONTEXTS)


def test_every_email_is_a_pair_of_files_and_nothing_else_is_left_over():
    names = {p.name for p in (TEMPLATE_DIR / "emails").iterdir()}
    expected = {f"{t}.{ext}.j2" for t in TEMPLATES for ext in ("html", "txt")}
    assert names == expected


def test_the_only_optional_emails_are_shipping_updates_promotions_and_saved_item_alerts():
    """Receipts, refunds, cancellations and everything about the account are not a choice.
    Making one optional is a product decision: change this test with it."""
    optional = {name for name, meta in TEMPLATE_META.items() if not meta.mandatory}
    promotional = {
        "cart_reminder",
        "promotion_announcement",
        "promotion_reminder",
        "reward_issued",
        "egg_discovered",
    }
    reviewing = {"review_request", "review_reminder", "review_thanks"}
    assert (
        optional
        == {"order_shipped", "order_delivered", "wishlist_digest"} | reviewing | promotional
    )
    assert {TEMPLATE_META[name].category for name in reviewing} == {"reviews"}
    assert TEMPLATE_META["review_added"].mandatory
    assert {TEMPLATE_META[name].category for name in promotional} == {MARKETING}
    assert TEMPLATE_META["wishlist_digest"].category == WISHLIST_ALERTS
    assert {TEMPLATE_META[name].category for name in ("order_shipped", "order_delivered")} == {
        ORDER_UPDATES
    }


def test_who_receives_what_follows_the_template_name():
    for name, meta in TEMPLATE_META.items():
        if name.startswith("admin_"):
            assert (meta.audience, meta.category, meta.mandatory) == (STAFF, ADMIN, True)
        elif name.startswith("account_"):
            assert (meta.audience, meta.category, meta.mandatory) == (
                CUSTOMER,
                ACCOUNT_SECURITY,
                True,
            )
        else:
            assert meta.audience == (RECIPIENT if name == "gift_check_in" else CUSTOMER)


def test_money_emails_are_mandatory():
    for name in (
        "order_confirmation",
        "order_receipt",
        "order_cancelled",
        "credit_note_issued",
        "refund_approved",
        "refund_declined",
        "charge_returned",
    ):
        assert TEMPLATE_META[name].category == ORDER_MONEY and TEMPLATE_META[name].mandatory


def test_marketing_is_opt_in_and_order_updates_are_opt_out():
    assert CATEGORY_DEFAULTS == {
        "order_updates": True,
        "marketing": False,
        "reviews": True,
        "wishlist_alerts": True,
    }


def test_an_unknown_template_is_refused():
    with pytest.raises(ValueError, match="unknown template"):
        render("nope", {})


# -- every message renders ------------------------------------------------------------------------

SUBJECTS = {
    "order_confirmation": "Payment received for order PT-10042",
    "bulk_order_ready": "Order PT-10042 is ready for payment",
    "bulk_payment_reminder": "Order PT-10042 is still waiting for your payment",
    "bulk_design_deleted": "The custom design for order PT-10042 has been deleted",
    "order_shipped": "Order PT-10042 has shipped",
    "order_delivered": "Order PT-10042 was delivered",
    "order_cancelled": "Order PT-10042 cancelled",
    "order_receipt": "Receipt INV-2026-000042 for order PT-10042",
    "credit_note_issued": "Credit note CN-2026-000007 for order PT-10042",
    "refund_approved": "Your refund for order PT-10042 was approved",
    "refund_declined": "Update on your refund request for order PT-10042",
    "charge_returned": "We are returning a charge of $99.50 for order PT-10042",
    "cart_reminder": "You left something in your cart",
    "wishlist_digest": "Back in stock: 5 items you saved",
    "review_request": "How did order PT-10042 turn out?",
    "review_reminder": "You can still review order PT-10042",
    "review_thanks": "Thank you for reviewing Harbour at Dusk, A2 poster",
    "review_added": "We added your review of Harbour at Dusk, A2 poster",
    "promotion_announcement": "Autumn sale: 10% off",
    "promotion_reminder": "Autumn sale ends on 30 November 2026",
    "reward_issued": "A reward for you: 15% off",
    "egg_discovered": "You discovered a hidden reward in Harbour at Dusk, A2 poster",
    "account_verify_email": "Welcome to Paintacles: confirm your email",
    "account_password_reset": "Reset your password",
    "account_password_changed": "Your password was changed",
    "account_email_changed": "Your account email was changed",
    "account_confirm_email_change": "Confirm your new email",
    "account_email_change_requested": "Email change requested on your account",
    "account_locked": "Too many failed sign-in attempts",
    "account_data_exported": "Your data was downloaded",
    "account_deleted": "Your Paintacles account was deleted",
    "admin_invite": "You are invited to the Paintacles admin console",
    "admin_mfa_reset": "An owner switched off your authenticator",
    "admin_mfa_enabled": "Your authenticator is on",
    "admin_mfa_disabled": "Your authenticator was switched off",
    "admin_password_reset": "Reset your admin password",
    "admin_password_changed": "Your admin password was changed",
    "admin_new_signin": "New sign-in to the admin console",
    "admin_backup_code_used": "A backup code was used to sign in",
    "admin_gift_waiting": "Gift order PT-10042 is waiting for you",
    "admin_gift_paid": "New gift order PT-10042",
    "gift_check_in": "Have you received your gift?",
    "quote_received": "We received your quote request for Harbour at Dusk Hoodie",
    "admin_quote_waiting": "New personalisation quote waiting for review",
    "admin_manual_refund_due": "Send a $524.24 refund for order PT-10042",
    "admin_bulk_order_paid": "Order PT-10042 was marked paid offline",
    "quote_declined": "Update on your quote request for Harbour at Dusk Hoodie",
}


@pytest.mark.parametrize("template", TEMPLATES)
def test_each_email_renders_with_its_subject_unchanged(template):
    subject, html, text = render(template, SAMPLE_CONTEXTS[template])
    assert subject == SUBJECTS[template]
    assert html.startswith("<!DOCTYPE html>") and text.strip()
    assert "\n" not in subject and subject == subject.strip()


@pytest.mark.parametrize("template", TEMPLATES)
def test_no_template_markup_leaks_into_the_output(template):
    _, html, text = render(template, SAMPLE_CONTEXTS[template])
    for output in (html, text):
        assert "{{" not in output and "{%" not in output and "{#" not in output
        assert "Undefined" not in output


def required_keys(template):
    return [k for k in SAMPLE_CONTEXTS[template] if k not in TEMPLATE_META[template].defaults]


@pytest.mark.parametrize(("template", "key"), [(t, k) for t in TEMPLATES for k in required_keys(t)])
def test_a_missing_required_value_fails_instead_of_sending_a_blank(template, key):
    context = {k: v for k, v in SAMPLE_CONTEXTS[template].items() if k != key}
    with pytest.raises(UndefinedError):
        render(template, context)


@pytest.mark.parametrize("template", TEMPLATES)
def test_optional_values_may_be_left_out(template):
    context = {k: SAMPLE_CONTEXTS[template][k] for k in required_keys(template)}
    subject, html, text = render(template, context)
    assert subject and html and text


def test_a_blank_name_reads_as_there_not_as_a_gap():
    context = {**SAMPLE_CONTEXTS["account_password_changed"], "name": ""}
    _, html, text = render("account_password_changed", context)
    assert "Hi there," in text and "Hi there," in html
    _, _, none_text = render("account_password_changed", {**context, "name": None})
    assert "Hi there," in none_text


# -- escaping -------------------------------------------------------------------------------------

HOSTILE = "<script>alert(1)</script>\"&'"
URL_KEYS = {"link", "tracking_url", "unsubscribe_url", "image_url"}


def hostile_context(template):
    context = {}
    for key, value in SAMPLE_CONTEXTS[template].items():
        if key in URL_KEYS or not isinstance(value, str):
            context[key] = value
        else:
            context[key] = HOSTILE
    if "items" in context:
        context["items"] = [{"title": HOSTILE} for _ in SAMPLE_CONTEXTS[template]["items"]]
    if "products" in context:
        context["products"] = [HOSTILE]
    if "paragraphs" in context:
        context["paragraphs"] = [HOSTILE for _ in SAMPLE_CONTEXTS[template]["paragraphs"]]
    if "lines" in context:
        context["lines"] = [
            {k: (v if k in URL_KEYS else HOSTILE) for k, v in line.items()}
            for line in SAMPLE_CONTEXTS[template]["lines"]
        ]
    return context


@pytest.mark.parametrize("template", TEMPLATES)
def test_nothing_a_customer_typed_can_become_markup(template):
    _, html, _ = render(template, hostile_context(template))
    assert "<script" not in html and "alert(1)</script>" not in html
    assert "&lt;script&gt;" in html or not any(
        isinstance(v, str) and k not in URL_KEYS for k, v in SAMPLE_CONTEXTS[template].items()
    )


def test_the_subject_is_plain_text_never_html_escaped():
    context = {**SAMPLE_CONTEXTS["order_shipped"], "order_number": "A&B <1>"}
    subject, html, text = render("order_shipped", context)
    assert subject == "Order A&B <1> has shipped"
    assert "<title>Order A&amp;B &lt;1&gt; has shipped</title>" in html
    assert "A&B <1>" in text


@pytest.mark.parametrize("template", [t for t in TEMPLATES if "link" in SAMPLE_CONTEXTS[t]])
@pytest.mark.parametrize("bad", ["javascript:alert(1)", "data:text/html,x", "ftp://x", ""])
def test_a_link_that_is_not_http_never_becomes_a_button_or_a_line(template, bad):
    _, html, text = render(template, {**SAMPLE_CONTEXTS[template], "link": bad})
    assert "javascript" not in html + text and "data:text" not in html + text
    assert "ftp://" not in html + text
    assert "btn-primary-a" not in html.split("</style>")[1]  # the style rule is in <head> only


def test_a_tracking_link_that_is_not_http_is_dropped():
    context = {**SAMPLE_CONTEXTS["order_shipped"], "tracking_url": "javascript:alert(1)"}
    _, html, text = render("order_shipped", context)
    assert "javascript" not in html + text and "Track your parcel" not in html.split("</style>")[1]


# -- the parts that vary --------------------------------------------------------------------------


def test_the_button_appears_only_with_a_safe_link():
    with_link = render("account_password_reset", SAMPLE_CONTEXTS["account_password_reset"])[1]
    without = render(
        "account_password_reset", {**SAMPLE_CONTEXTS["account_password_reset"], "link": ""}
    )[1]
    assert "Choose a new password</a>" in with_link and "<v:roundrect" in with_link
    assert "Choose a new password</a>" not in without and "<v:roundrect" not in without


def test_a_welcome_and_a_plain_confirmation_say_different_things():
    base = SAMPLE_CONTEXTS["account_verify_email"]
    welcome = render("account_verify_email", {**base, "welcome": True})
    plain = render("account_verify_email", {**base, "welcome": False})
    assert welcome[0].startswith("Welcome to Paintacles") and "Your account is ready" in welcome[2]
    assert plain[0] == "Confirm your email" and "Your account is ready" not in plain[2]


def test_the_confirmation_says_whether_the_order_is_held():
    base = SAMPLE_CONTEXTS["order_confirmation"]
    held = render("order_confirmation", base)[2]
    free = render("order_confirmation", {**base, "hold_minutes": 0})[2]
    assert "on hold for 60 minutes, until 2026-10-17 15:00 UTC" in held
    assert "going to print now" in free and "on hold" not in free


def test_a_gift_confirmation_does_not_promise_an_automatic_print():
    base = SAMPLE_CONTEXTS["order_confirmation"]
    gift = render("order_confirmation", {**base, "is_gift": True})[2]
    assert "gift message to the order by hand" in gift and "can no longer be cancelled" in gift
    assert "goes to print and can no longer be cancelled" not in gift
    assert "gift message" not in render("order_confirmation", base)[2]


def test_a_cancellation_says_whether_money_is_coming_back():
    base = SAMPLE_CONTEXTS["order_cancelled"]
    assert "refunded automatically" in render("order_cancelled", base)[2]
    assert "You were not charged" in render("order_cancelled", {**base, "refunded": False})[2]


def test_a_receipt_lists_every_line_and_shows_a_discount_only_when_there_is_one():
    base = SAMPLE_CONTEXTS["order_receipt"]
    _, html, text = render("order_receipt", base)
    assert "Harbour at Dusk" in html and "Wildflower Study" in html and "-$10.00" in html
    assert "Discount -$10.00" in text and "Total paid $99.50" in text
    _, html2, text2 = render("order_receipt", {**base, "discount_raw": 0, "discount": ""})
    assert "Discount" not in html2 and "Discount" not in text2


def test_a_charge_notice_tells_a_duplicate_from_a_mismatch():
    base = SAMPLE_CONTEXTS["charge_returned"]
    assert "charged twice" in render("charge_returned", base)[2]
    other = render("charge_returned", {**base, "kind": "mismatch"})[2]
    assert "did not match this order" in other and "charged twice" not in other


def test_a_shipping_notice_names_the_carrier_only_when_it_has_one():
    base = SAMPLE_CONTEXTS["order_shipped"]
    assert "with DHL" in render("order_shipped", base)[2]
    bare = render("order_shipped", {**base, "carrier": "", "tracking": ""})[2]
    assert "with" not in bare.splitlines()[0] and "Tracking number" not in bare


@pytest.mark.parametrize("template", ["order_shipped", "order_delivered"])
def test_optional_mail_carries_its_way_out_only_when_given_one(template):
    base = SAMPLE_CONTEXTS[template]
    _, html, text = render(template, base)
    assert 'href="https://shop.example.com/unsubscribe?token=abc123"' in html
    assert "Stop these emails: https://shop.example.com/unsubscribe?token=abc123" in text
    _, html2, text2 = render(template, {**base, "unsubscribe_url": ""})
    assert "Stop these emails" not in html2 and "Stop these emails" not in text2


def test_mandatory_mail_never_has_an_unsubscribe_line():
    for template in TEMPLATES:
        if TEMPLATE_META[template].mandatory:
            _, html, text = render(template, SAMPLE_CONTEXTS[template])
            assert "Stop these emails" not in html + text


# -- text and HTML say the same thing ------------------------------------------------------------


class _Visible(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "title", "head"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("style", "title", "head"):
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def visible_text(html):
    parser = _Visible()
    parser.feed(html)
    return re.sub(r"\s+", " ", " ".join(parser.parts))


@pytest.mark.parametrize("template", TEMPLATES)
def test_every_value_in_the_html_is_in_the_text_and_the_other_way_round(template):
    _, html, text = render(template, SAMPLE_CONTEXTS[template])
    seen_html = visible_text(html)
    seen_text = re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", text))  # links are not copy
    for key, value in SAMPLE_CONTEXTS[template].items():
        if key in URL_KEYS or isinstance(value, (bool, list)):
            continue
        # The whole value ("15" is not "2015" or "15.5"), though a full stop may follow it.
        whole = re.compile(rf"(?<!\w)(?<!\d\.){re.escape(str(value))}(?!\w)(?!\.\d)")
        assert bool(whole.search(seen_html)) == bool(whole.search(seen_text)), (key, value)
    for line in SAMPLE_CONTEXTS[template].get("lines", []):
        assert line["title"] in seen_html and line["title"] in seen_text


@pytest.mark.parametrize("template", TEMPLATES)
def test_the_inbox_preview_line_is_real_text(template):
    _, html, _ = render(template, SAMPLE_CONTEXTS[template])
    preheader = re.search(r'mso-hide:all;">\s*(.*?)&nbsp;', html, re.DOTALL).group(1).strip()
    assert len(preheader) > 10 and "{{" not in preheader


# -- structure and brand ------------------------------------------------------------------------


class _Structure(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.imgs, self.divs, self.stack, self.stray = [], [], [], [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag not in ("img", "br", "meta", "link", "hr", "center"):
            self.stack.append(tag)
        if tag == "table":
            self.tables.append(attrs)
        if tag == "img":
            self.imgs.append(attrs)
        if tag == "div":
            self.divs.append(attrs)

    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack and self.stack.pop() != tag:
                pass

    def handle_data(self, data):
        if data.strip() and self.stack and self.stack[-1] in ("table", "tbody", "tr"):
            self.stray.append(data.strip()[:30])


@pytest.mark.parametrize("template", TEMPLATES)
def test_the_markup_is_outlook_safe_table_layout(template):
    html = render(template, SAMPLE_CONTEXTS[template])[1]
    parsed = _Structure()
    parsed.feed(html)
    assert all(t.get("role") == "presentation" for t in parsed.tables)
    assert not parsed.stray  # text between rows is moved out of the table by browsers
    assert len(parsed.divs) == 1 and "display:none" in parsed.divs[0]["style"]  # the preheader
    assert "<!--[if mso]>" in html and 'width="600"' in html
    assert 'lang="en"' in html and 'name="color-scheme"' in html
    assert "<script" not in html


DARK = {"#1e1d1c", "#272624", "#f4f1ec", "#a8a6a2", "#3b3a38", "#2e2d2b"}
ALLOWED = {v for v in BRAND.values() if v.startswith("#")} | DARK | {"#ffffff"}


@pytest.mark.parametrize("template", TEMPLATES)
def test_only_brand_colours_appear(template):
    html = render(template, SAMPLE_CONTEXTS[template])[1]
    used = {c.lower() for c in re.findall(r"#[0-9a-fA-F]{6}\b", html)}
    assert used <= ALLOWED, used - ALLOWED


def _luminance(hex_colour):
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize(
    ("text", "background", "why"),
    [
        (BRAND["ink"], BRAND["white"], "body text"),
        (BRAND["navy"], BRAND["white"], "headings, links, totals"),
        ("#ffffff", BRAND["navy"], "primary button"),
        (BRAND["ink"], BRAND["amber"], "eyebrow badge"),
        (BRAND["muted"], BRAND["cream"], "footer on the page"),
        (BRAND["muted"], BRAND["white"], "meta text on the card"),
        ("#f4f1ec", "#272624", "dark: body on card"),
        ("#a8a6a2", "#272624", "dark: muted on card"),
        (BRAND["amber"], "#272624", "dark: links on card"),
        (BRAND["amber"], "#1e1d1c", "dark: footer link on page"),
        ("#1e1d1c", BRAND["amber"], "dark: button"),
    ],
)
def test_text_meets_aa_contrast_on_its_background(text, background, why):
    assert contrast(text, background) >= 4.5, why


def test_amber_is_never_a_text_colour_on_a_light_surface_and_never_carries_white():
    for template in TEMPLATES:
        html = render(template, SAMPLE_CONTEXTS[template])[1]
        body = html.split("</style>")[1]
        for style in re.findall(r'style="([^"]*)"', body):
            assert not re.search(r"(?<![-\w])color:\s*#db7c0c", style), style
            if "background-color:#db7c0c" in style:
                assert not re.search(r"(?<![-\w])color:\s*#fff", style), style


# -- the logo -----------------------------------------------------------------------------------


def test_without_logo_files_the_name_is_a_text_wordmark(monkeypatch):
    monkeypatch.delenv("EMAIL_LOGO_URL", raising=False)
    monkeypatch.delenv("EMAIL_LOGO_DARK_URL", raising=False)
    html = render("order_cancelled", SAMPLE_CONTEXTS["order_cancelled"])[1]
    assert "<img" not in html and ">Paintacles</span>" in html


def test_with_both_logo_files_a_light_and_a_dark_image_are_used(monkeypatch):
    monkeypatch.setenv("EMAIL_LOGO_URL", "https://cdn.example.com/logo.png")
    monkeypatch.setenv("EMAIL_LOGO_DARK_URL", "https://cdn.example.com/logo-dark.png")
    html = render("order_cancelled", SAMPLE_CONTEXTS["order_cancelled"])[1]
    assert (
        'class="logo-light" src="https://cdn.example.com/logo.png" width="227" height="40" alt="Paintacles"'
        in html
    )
    assert 'class="logo-dark" src="https://cdn.example.com/logo-dark.png"' in html
    assert ">Paintacles</span>" not in html


@pytest.mark.parametrize(
    ("light", "dark"),
    [
        ("https://cdn.example.com/a.png", ""),
        ("", "https://cdn.example.com/b.png"),
        ("http://cdn.example.com/a.png", "http://cdn.example.com/b.png"),
        ("javascript:alert(1)", "https://cdn.example.com/b.png"),
    ],
)
def test_one_logo_or_an_insecure_one_falls_back_to_the_wordmark(monkeypatch, light, dark):
    monkeypatch.setenv("EMAIL_LOGO_URL", light)
    monkeypatch.setenv("EMAIL_LOGO_DARK_URL", dark)
    html = render("order_cancelled", SAMPLE_CONTEXTS["order_cancelled"])[1]
    assert "<img" not in html and ">Paintacles</span>" in html


def test_the_bulk_order_email_states_how_long_designs_are_kept_and_avoids_forbidden_words():
    _, html, text = render("bulk_order_ready", SAMPLE_CONTEXTS["bulk_order_ready"])
    for body in (html, text):
        assert "7 days after your order is delivered or cancelled" in body
        assert "do not keep them" in body
        assert "print on demand" not in body.lower() and "printify" not in body.lower()
    assert "https://shop.example.com/orders/" in text


def test_the_manual_refund_email_says_the_owner_sends_the_money():
    subject, html, text = render(
        "admin_manual_refund_due", SAMPLE_CONTEXTS["admin_manual_refund_due"]
    )
    for body in (html, text):
        assert "send the money yourself" in body
        assert "TRF-88231" in body
    assert "card" not in subject.lower()


def test_a_refund_on_an_offline_payment_is_not_described_as_a_card_refund():
    context = {**SAMPLE_CONTEXTS["refund_approved"], "manual": True}
    _, html, text = render("refund_approved", context)
    for body in (html, text):
        assert "send the refund to you ourselves" in body
        assert "card issuer" not in body and "Card refunds" not in body
        assert "printify" not in body.lower()
    _, _, card_text = render("refund_approved", SAMPLE_CONTEXTS["refund_approved"])
    assert "Card refunds" in card_text


def test_the_payment_reminder_and_the_deletion_notice_avoid_forbidden_words():
    for name in ("bulk_payment_reminder", "bulk_design_deleted"):
        _, html, text = render(name, SAMPLE_CONTEXTS[name])
        for body in (html, text):
            assert "print on demand" not in body.lower() and "printify" not in body.lower()
    _, _, reminder = render("bulk_payment_reminder", SAMPLE_CONTEXTS["bulk_payment_reminder"])
    assert "https://shop.example.com/orders/" in reminder and "paid us directly" in reminder
    _, _, deleted = render("bulk_design_deleted", SAMPLE_CONTEXTS["bulk_design_deleted"])
    assert "7 days after the order was delivered or cancelled" in deleted


def test_the_paid_alert_reads_differently_for_a_card_and_an_offline_payment():
    card = {**SAMPLE_CONTEXTS["admin_bulk_order_paid"], "offline": False}
    subject, html, text = render("admin_bulk_order_paid", card)
    assert subject == "Order PT-10042 was paid"
    for body in (html, text):
        assert "by card" in body and "TRF-88231" not in body
    subject, html, text = render("admin_bulk_order_paid", SAMPLE_CONTEXTS["admin_bulk_order_paid"])
    for body in (html, text):
        assert "TRF-88231" in body and "Sam Owner" in body and "do not recognise" in body
