# Promotion layout

High-impact, hero-first, built to drive a single conversion action
(shop now, claim discount, book before it's gone). Everything below the
hero supports that one CTA — resist the urge to add multiple competing
CTAs unless the user explicitly wants a multi-offer email (in which case
lean on the Newsletter layout instead, which is built for multiple blocks).

## Structure

1. **Logo/header row** — small, centered or left-aligned logo.
2. **Hero image or hero color block** — full-width, `mobile-hero-heading`
   sized headline overlaid or directly beneath it. If the user has no
   hero image, use a solid/gradient color block with the headline instead
   of leaving a placeholder image (a broken image icon looks worse than
   no image).
3. **Urgency marker** (if the promo is time-boxed) — short, high-contrast
   line above or below the headline: "48 hours only", "Ends Sunday
   midnight", "While supplies last". Keep it to one line, don't overdo
   scarcity language — one clear urgency cue reads as credible, three
   reads as spammy and can hurt deliverability.
4. **Supporting copy** — 1-3 sentences, benefit-focused not feature-focused.
5. **Primary CTA button** — the bulletproof button pattern, one clear action.
6. **Optional secondary content block** — a couple of product highlights
   or a discount code displayed in a bordered box.
7. **Footer** — marketing variant (unsubscribe required — this is
   commercial email under CAN-SPAM).

## Hero block markup (color-block version, no image)

```html
<tr>
  <td style="background-color:#111827; padding:48px 32px; text-align:center;" class="dark-card">
    <p style="margin:0 0 12px 0; font-family:Arial,sans-serif; font-size:13px; font-weight:bold; letter-spacing:1px; text-transform:uppercase; color:#facc15;">
      {{URGENCY_MARKER}}
    </p>
    <h1 style="margin:0 0 16px 0; font-family:Arial,sans-serif; font-size:32px; line-height:38px; font-weight:bold; color:#ffffff;" class="hero-heading">
      {{HEADLINE}}
    </h1>
    <p style="margin:0; font-family:Arial,sans-serif; font-size:16px; line-height:24px; color:#d1d5db;">
      {{SUPPORTING_COPY}}
    </p>
  </td>
</tr>
```

## Hero block markup (image version)

```html
<tr>
  <td style="padding:0;">
    <img src="{{HERO_IMAGE_URL}}" width="600" alt="{{HERO_IMAGE_ALT}}" style="display:block; width:100%; max-width:600px; height:auto;" class="mobile-full-width">
  </td>
</tr>
<tr>
  <td style="padding:32px 32px 0 32px; text-align:center;" class="mobile-padding">
    <h1 style="margin:0 0 16px 0; font-family:Arial,sans-serif; font-size:32px; line-height:38px; font-weight:bold; color:#111827;" class="hero-heading dark-text">
      {{HEADLINE}}
    </h1>
  </td>
</tr>
```

## Discount code box

```html
<tr>
  <td style="padding:24px 32px;" class="mobile-padding">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
      <tr>
        <td style="background-color:#f9fafb; border:2px dashed #d1d5db; border-radius:8px; padding:20px; text-align:center;" class="dark-card dark-border">
          <p style="margin:0 0 4px 0; font-family:Arial,sans-serif; font-size:12px; color:#6b7280;" class="dark-text">Use code</p>
          <p style="margin:0; font-family:Arial,sans-serif; font-size:22px; font-weight:bold; letter-spacing:2px; color:#111827;" class="dark-text">{{DISCOUNT_CODE}}</p>
        </td>
      </tr>
    </table>
  </td>
</tr>
```

## What to ask the user if not given

- The offer itself (what discount/deal, and on what)
- Deadline/urgency framing, if any — don't invent a fake deadline if they
  didn't give one; evergreen promos are fine without urgency copy
- Whether they have a hosted hero image URL, or want the color-block version
- Primary CTA destination URL and button label
- Brand color for the button/accent (default to a neutral blue `#2563eb`
  if not specified)
