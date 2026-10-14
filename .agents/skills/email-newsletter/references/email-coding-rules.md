# Outlook-safe HTML email — core coding rules

These rules exist because Outlook desktop (Windows) renders HTML email using
Microsoft Word's rendering engine, not a browser engine. Word does not
support: CSS flexbox/grid, `position`, `float` (reliably), `background`
shorthand on `<div>`, CSS `max-width` on non-table elements consistently,
`margin` on block elements in many cases, or web fonts without fallback.
Gmail strips `<style>` tags in some contexts (webmail) and requires classes
rather than only relying on `<head>` styles for media queries. Apple
Mail/iOS is the most standards-compliant and rarely the problem.

The fix that works everywhere: **table-based layout with fully inlined
CSS**, plus a `<style>` block in `<head>` reserved only for things that
can't be inlined (media queries for mobile, `:hover`, dark-mode overrides
via `@media (prefers-color-scheme: dark)`).

## Required document skeleton

Always start from this structure. Do not use `<div>` for structural layout
— only tables. `<div>` is fine for small inline content inside a table
cell (e.g. wrapping a line of text) but never for anything that needs
width, centering, or background color to survive Outlook.

```html
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta http-equiv="X-UA-Compatible" content="IE=edge">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark">
<!--[if mso]>
<noscript>
<xml>
<o:OfficeDocumentSettings>
<o:PixelsPerInch>96</o:PixelsPerInch>
</o:OfficeDocumentSettings>
</xml>
</noscript>
<![endif]-->
<title>{{PREVIEW_TITLE}}</title>
<style>
  /* Reset */
  body, table, td, a { -webkit-text-size-adjust: 100%; -ms-text-size-adjust: 100%; }
  table, td { mso-table-lspace: 0pt; mso-table-rspace: 0pt; }
  img { -ms-interpolation-mode: bicubic; border: 0; height: auto; line-height: 100%; outline: none; text-decoration: none; }
  body { margin: 0; padding: 0; width: 100% !important; height: 100% !important; }

  /* Mobile */
  @media only screen and (max-width: 600px) {
    .email-container { width: 100% !important; max-width: 100% !important; }
    .stack-column { display: block !important; width: 100% !important; }
    .mobile-padding { padding-left: 20px !important; padding-right: 20px !important; }
    .mobile-hide { display: none !important; }
    .mobile-full-width { width: 100% !important; }
    .mobile-center { text-align: center !important; }
    .hero-heading { font-size: 24px !important; line-height: 30px !important; }
  }

  /* Dark mode */
  @media (prefers-color-scheme: dark) {
    .dark-bg { background-color: #1a1a1a !important; }
    .dark-text { color: #f0f0f0 !important; }
    .dark-card { background-color: #2a2a2a !important; }
    .dark-border { border-color: #3a3a3a !important; }
  }
</style>
</head>
<body style="margin:0; padding:0; background-color:#f4f4f5;" class="dark-bg">
<!-- Preheader text: hidden but shows in inbox preview -->
<div style="display:none; max-height:0; overflow:hidden; opacity:0; mso-hide:all;">
  {{PREHEADER_TEXT}}&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;
</div>

<center style="width:100%; background-color:#f4f4f5;" class="dark-bg">
<!--[if mso]>
<table role="presentation" width="600" align="center" cellpadding="0" cellspacing="0" border="0">
<tr><td>
<![endif]-->
<table role="presentation" class="email-container" width="100%" style="max-width:600px; margin:0 auto;" cellpadding="0" cellspacing="0" border="0" align="center">
  <!-- BODY CONTENT ROWS GO HERE -->
</table>
<!--[if mso]>
</td></tr>
</table>
<![endif]-->
</center>
</body>
</html>
```

Key points about this skeleton:

- The `<!--[if mso]>` conditional wraps a fixed-width table specifically
  for Outlook, because Outlook ignores `max-width` on the fluid table.
  Non-Outlook clients skip that block and use the fluid `max-width:600px`
  table instead. Both must be present — this is not optional duplication.
- The hidden preheader div is what shows next to the subject line in the
  inbox list. Always fill it with real preview text relevant to the email;
  never leave it as boilerplate. The `&zwnj;` sequence pads it so Gmail/Apple
  Mail don't fall back to pulling visible body text into the preview.
- `role="presentation"` on every layout table tells screen readers to skip
  announcing it as tabular data, which keeps the email accessible despite
  the table-based layout.

## Building rows and columns

Every content block is a `<tr><td>` in the outer table. For side-by-side
columns (e.g. a two-column footer, or product images in a row), nest an
inner table and use the `stack-column` class so columns collapse to full
width on mobile:

```html
<tr>
  <td style="padding:24px 20px;" class="mobile-padding">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
      <tr>
        <td class="stack-column" width="50%" style="vertical-align:top; padding-right:10px;">
          <!-- left column content -->
        </td>
        <td class="stack-column" width="50%" style="vertical-align:top; padding-left:10px;">
          <!-- right column content -->
        </td>
      </tr>
    </table>
  </td>
</tr>
```

Outlook does not respect `width` set only in CSS on `<td>` — always set the
HTML `width` attribute too, in addition to the inline style, for anything
where the width matters structurally (images, spacer cells, columns).

## Buttons (bulletproof pattern)

Never use a plain `<a>` styled with `padding` and `background` as a button
— Outlook (Word engine) frequently ignores padding on anchor tags. Use the
VML bulletproof button pattern:

```html
<table role="presentation" cellpadding="0" cellspacing="0" border="0" align="center">
<tr>
<td style="border-radius:6px; background-color:#2563eb;">
<!--[if mso]>
<v:roundrect xmlns:v="urn:schemas-microsoft-com:vml" xmlns:w="urn:schemas-microsoft-com:office:word" href="{{URL}}" style="height:44px;v-text-anchor:middle;width:220px;" arcsize="10%" strokecolor="#2563eb" fillcolor="#2563eb">
<w:anchorlock/>
<center style="color:#ffffff;font-family:Arial,sans-serif;font-size:16px;font-weight:bold;">{{BUTTON_TEXT}}</center>
</v:roundrect>
<![endif]-->
<!--[if !mso]><!-->
<a href="{{URL}}" target="_blank" style="background-color:#2563eb; border-radius:6px; color:#ffffff; display:inline-block; font-family:Arial,sans-serif; font-size:16px; font-weight:bold; line-height:44px; text-align:center; text-decoration:none; width:220px; -webkit-text-size-adjust:none;">{{BUTTON_TEXT}}</a>
<!--<![endif]-->
</td>
</tr>
</table>
```

## Fonts

Only use web-safe fonts or a font stack with safe fallbacks — never rely
on a `@font-face` web font as the only source, since Outlook won't load
it and Gmail often strips `@import`/`@font-face` too. Recommended stacks:

- Sans: `Arial, Helvetica, sans-serif` or `'Segoe UI', Arial, sans-serif`
- Serif: `Georgia, 'Times New Roman', serif`

If the user wants a specific brand webfont, use it inside a
`@media` block guarded so non-supporting clients fall back cleanly, and
always set the fallback stack as the primary inline `font-family`.

## Images

- Always set explicit `width` and `height` attributes on every `<img>` (in
  addition to CSS) — this prevents layout jumps in clients that block
  images by default and is required for several Outlook versions to size
  correctly.
- Always include meaningful `alt` text — many clients block images by
  default and the alt text is what the recipient sees until they choose
  to load images.
- Host images externally (the skill cannot upload images) — leave a clear
  `{{IMAGE_URL}}` placeholder and tell the user where to plug in their own
  hosted asset URL.

## Dark mode

Two layers are needed together:

1. `<meta name="color-scheme" content="light dark">` and
   `<meta name="supported-color-schemes" content="light dark">` in `<head>`
   opt the email into client-native dark mode handling (Apple Mail, iOS,
   some Outlook mobile).
2. The `@media (prefers-color-scheme: dark)` block in `<style>` with
   `dark-bg` / `dark-text` / `dark-card` / `dark-border` classes provides
   explicit overrides for clients that respect it (Apple Mail, Outlook.com,
   some Gmail mobile) but ignore the meta tags alone.

Gmail webmail does NOT support `prefers-color-scheme` at all and will
always show the light version — that's expected and fine; just make sure
the light version has enough contrast to still read acceptably if Gmail's
own automatic dark-mode image/color inversion kicks in (avoid pure white
text on transparent backgrounds, avoid logos that are only dark pixels on
a transparent PNG).

## CAN-SPAM / compliance footer

Every marketing or newsletter email (welcome, promotion, newsletter
layouts) must end with a footer row containing:

- Sender's physical mailing address (postal address — required by law,
  not optional even for a small business/solo sender)
- An unsubscribe link that is clearly visible, not hidden or tiny
- Why they're receiving this (e.g. "You're receiving this because you
  signed up at {{COMPANY}}")

Transactional emails (receipt, notification) don't legally require an
unsubscribe link since they aren't "commercial" messages under CAN-SPAM,
but should still include the company name/address footer for trust and
support purposes. See `assets/footer-partial.html` for the ready-made
markup — drop it in before `</table>` in the main content table.

## Never do this

- Never use `<div>` with `display:flex` or `display:grid` for structural
  layout — Outlook renders it as if the CSS didn't exist, collapsing
  everything.
- Never rely on external `<link rel="stylesheet">` — many clients strip
  it entirely. All structural/color CSS must be inlined on the element;
  the `<style>` block is only for mobile media queries and dark mode.
- Never use `margin` for spacing between blocks in the main flow — use
  `padding` on table cells, or empty spacer rows
  (`<tr><td height="24" style="line-height:24px; font-size:24px;">&nbsp;</td></tr>`)
  instead. Margin support on block elements is inconsistent in Outlook.
- Never assume JavaScript will run — it never does in any major email
  client. Interactive-looking elements (accordions, carousels) must be
  built as CSS-only fallbacks or skipped.
- Never output multiple files per request — the skill's contract is one
  self-contained `{email_reason}.html` file with everything inlined, so
  it can be pasted straight into an ESP's HTML editor.
