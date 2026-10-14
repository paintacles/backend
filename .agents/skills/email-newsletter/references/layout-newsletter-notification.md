# Newsletter layout

Multi-block content with structured hierarchy — this is the layout for
"here's what's new" digest-style emails covering several unrelated items
(blog roundup, product updates, curated links, company news).

## Structure

1. **Logo/header row**, optionally with an issue label ("Issue #14 · March 2026")
2. **Intro line** — one or two sentences from the sender, sets tone for the issue
3. **Content blocks** — repeat for each story/item, in order of priority:
   - Optional image (16:9 or square, consistent per block)
   - Headline (linked)
   - 1-3 sentence summary
   - "Read more →" text link (not necessarily a heavy button — newsletters
     read better with lighter-weight links than promo-style buttons,
     since there are multiple items competing rather than one CTA)
4. **Divider row** between each content block (reuse the divider markup
   from `assets/footer-partial.html`)
5. **Footer** — marketing variant, unsubscribe required.

## Content block markup

```html
<tr>
  <td style="padding:24px 20px;" class="mobile-padding">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
      <!-- optional image -->
      <tr>
        <td style="padding:0 0 16px 0;">
          <img src="{{BLOCK_IMAGE_URL}}" width="560" alt="{{BLOCK_IMAGE_ALT}}" style="display:block; width:100%; max-width:560px; height:auto; border-radius:6px;">
        </td>
      </tr>
      <tr>
        <td>
          <a href="{{BLOCK_URL}}" style="text-decoration:none;">
            <p style="margin:0 0 8px 0; font-family:Arial,sans-serif; font-size:18px; font-weight:bold; color:#111827;" class="dark-text">{{BLOCK_HEADLINE}}</p>
          </a>
          <p style="margin:0 0 12px 0; font-family:Arial,sans-serif; font-size:14px; line-height:21px; color:#4b5563;" class="dark-text">{{BLOCK_SUMMARY}}</p>
          <a href="{{BLOCK_URL}}" style="font-family:Arial,sans-serif; font-size:14px; font-weight:bold; color:#2563eb; text-decoration:none;">Read more &rarr;</a>
        </td>
      </tr>
    </table>
  </td>
</tr>
```

## What to ask the user if not given

- How many stories/items and their content (headline, summary, link) —
  if the user pastes rough notes or a list of links, structure them into
  blocks rather than asking them to pre-format
- Whether items have images available (hosted URLs) or should be text-only
- Issue numbering/dating convention, if they use one

---

# Notification layout

Focused, single-action alert. The simplest layout — think password reset,
"someone commented on your post," billing failure alert, security alert.
No hero, no multiple blocks, minimal copy. Speed of comprehension matters
most: the recipient should understand what happened and what to do in
under 5 seconds of scanning.

## Structure

1. **Logo/header row** (small)
2. **Icon or status indicator** (optional) — a simple colored circle/badge
   row can signal severity (info/warning/error) without needing an image asset:

```html
<tr>
  <td style="padding:32px 32px 0 32px; text-align:center;" class="mobile-padding">
    <table role="presentation" cellpadding="0" cellspacing="0" border="0" align="center">
      <tr><td width="56" height="56" style="background-color:{{STATUS_COLOR}}; border-radius:50%; text-align:center; line-height:56px; font-family:Arial,sans-serif; font-size:24px; color:#ffffff;">{{STATUS_SYMBOL}}</td></tr>
    </table>
  </td>
</tr>
```
   Suggested `{{STATUS_COLOR}}` / `{{STATUS_SYMBOL}}` pairs: info `#2563eb`
   / "i", success `#16a34a` / "✓", warning `#d97706` / "!", error `#dc2626` / "!".

3. **Headline** — states exactly what happened, plain language, no cleverness.
4. **One or two sentences of detail** (what triggered it, when, relevant
   specifics like device/location for security alerts).
5. **Single CTA** if action is needed ("Reset password", "Review activity"),
   or omit entirely if the notification is informational only.
6. **Footer** — transactional variant; these are almost always
   account/security notifications, not marketing.

## What to ask the user if not given

- What the notification is about and the exact trigger event
- Whether an action is required, and if so the CTA destination
- Severity (info/success/warning/error) if it affects styling — default
  to "info" styling if unclear rather than guessing at alarm level
