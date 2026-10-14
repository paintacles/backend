---
name: email-newsletter
description: Generate production-ready, Outlook-safe, responsive HTML email templates — welcome/onboarding sequences, newsletters, promotions, transactional receipts, and notifications. Use this skill whenever the user asks for an HTML email, email template, newsletter, marketing email, welcome email, onboarding email, order confirmation/receipt email, or notification/alert email — even if they don't say "HTML" explicitly, since any request to draft or design an email meant to be sent (not just written as plain text) belongs here. Also trigger for requests to fix, redesign, or make an existing email "Outlook-safe," "responsive," "dark-mode ready," or compatible across Gmail/Outlook/Apple Mail. Produces a single self-contained .html file with fully inlined CSS, table-based layout, and a CAN-SPAM compliant footer — ready to paste into any ESP (Mailchimp, Klaviyo, SendGrid, Customer.io, etc.).
---

# Email Newsletter Skill

Generates HTML email templates engineered to survive the fragmented email
client landscape — Gmail, Outlook (Word rendering engine), Apple Mail, and
mobile clients — by using table-based layout with fully inlined CSS instead
of modern CSS that breaks in Outlook.

**Check the user's uploaded documents first** — if they've attached brand
guidelines, a previous email, a logo, copy, or product/order data, read
those before asking questions; only ask about what's genuinely missing.

## Workflow

1. **Identify the layout type.** Match the request to one of the five
   supported layouts below. If ambiguous (e.g. "email for my product
   launch" could be Promotion or Newsletter), pick the closest fit and
   say which one you picked rather than stopping to ask — proceed unless
   the choice would produce a substantially wrong shape of output.

2. **Read the relevant reference file(s)** before writing any HTML — each
   layout has structural specifics (what blocks it needs, in what order,
   what markup patterns) that aren't fully repeated here:
   - Welcome / onboarding sequence → `references/layout-welcome.md`
   - Newsletter (multi-block digest) → `references/layout-newsletter-notification.md`
   - Promotion (hero + urgency + single CTA) → `references/layout-promotion.md`
   - Receipt / order confirmation → `references/layout-receipt.md`
   - Notification / single-action alert → `references/layout-newsletter-notification.md`

   Also read `references/email-coding-rules.md` on your first use of this
   skill in a session (or whenever you're unsure of a pattern) — it has
   the base document skeleton, the bulletproof button pattern, dark-mode
   rules, and the full list of things that break in Outlook. Don't
   hand-roll table markup from general knowledge; the specific
   conditional-comment and inlining patterns in that file are what make
   the output actually Outlook-safe, and deviating from them (e.g. using
   `<div>` for layout, or CSS `max-width` without the MSO conditional
   fallback) is the most common way this kind of output silently breaks.

3. **Gather what's missing.** Each layout reference file ends with a
   "What to ask the user if not given" list. Check the conversation and
   any uploaded documents against that list first. Only ask about content
   that's truly required and not inferable — e.g. don't ask for a brand
   color if a reasonable neutral default works fine; do ask for order
   line items on a receipt, since inventing purchase data is not
   acceptable. Ask everything you need in one pass rather than
   round-tripping question by question.

4. **Build the file** starting from the base skeleton in
   `references/email-coding-rules.md`, inserting the layout-specific rows
   from the matched layout reference, and appending the footer from
   `assets/footer-partial.html` (marketing variant with unsubscribe link
   for Welcome/Newsletter/Promotion; transactional variant without it for
   Receipt/Notification, unless the user's Welcome email is explicitly a
   required account-setup email rather than a commercial one).

   Fill every `{{PLACEHOLDER}}` with real content from the user or the
   conversation. Never leave a `{{PLACEHOLDER}}` token in the delivered
   file — if a value is genuinely unknown (e.g. no hosted image URL yet),
   replace it with a clearly-labeled literal placeholder the user will
   obviously notice and replace (e.g. `https://your-cdn.com/hero-image.jpg`
   with a code comment noting it needs replacing), not the raw
   double-brace token.

5. **Name and save the output** as `{email_reason}.html` — a short,
   descriptive, kebab-case name reflecting the email's purpose (e.g.
   `welcome-new-user.html`, `black-friday-promo.html`,
   `order-confirmation-receipt.html`, `password-reset-alert.html`). For a
   multi-step onboarding sequence, generate one file per email in the
   sequence with a step-numbered name (e.g.
   `welcome-step-1-getting-started.html`,
   `welcome-step-2-first-project.html`). Save to
   `/mnt/user-data/outputs/` and present the file(s) with `present_files`.

6. **After presenting**, give one or two lines noting anything the user
   should still fill in (placeholder image URLs, unresolved amounts on a
   receipt) — don't write a long explanatory report; the file speaks for
   itself.

## Supported layouts at a glance

| Layout | Purpose | Footer variant |
|---|---|---|
| Welcome | Onboarding new users, single or multi-step sequence | Marketing (usually) |
| Newsletter | Multi-block digest of several items | Marketing |
| Promotion | Hero-driven single offer, urgency-capable | Marketing |
| Receipt | Transactional order/purchase confirmation | Transactional |
| Notification | Single-action or informational alert | Transactional |

## Validation before delivering

Quickly sanity-check the generated HTML against this list — these are the
failure modes that actually break rendering, not stylistic nice-to-haves:

- [ ] Every layout table has `role="presentation"`
- [ ] The MSO conditional wrapper (`<!--[if mso]>...<![endif]-->`) is
      present around the fixed-width table, matching the fluid table below it
- [ ] No `<div>` is used for structural width/centering/background — only
      for small inline text wrapping, if at all
- [ ] Any button uses the bulletproof VML pattern, not a padded `<a>` alone
- [ ] All CSS affecting layout/color/spacing is inlined on the element;
      the `<style>` block only contains the mobile media query and dark-mode
      overrides
- [ ] Every `<img>` has explicit `width`/`height` attributes and real `alt` text
- [ ] The footer contains a physical address + unsubscribe link (marketing)
      or company name + support contact (transactional)
- [ ] No `{{PLACEHOLDER}}` tokens remain unfilled
- [ ] The file is a single self-contained `.html` — no external CSS/JS dependencies

If you're fixing or redesigning an email the user already has (uploaded
or pasted), read it first, diagnose which of the "Never do this" items in
`references/email-coding-rules.md` it's violating, and rebuild it onto
the compliant skeleton rather than patching the broken structure in place
— partial patches on a `<div>`-based layout usually don't actually fix
Outlook rendering.
