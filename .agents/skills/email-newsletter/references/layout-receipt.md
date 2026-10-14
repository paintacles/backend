# Receipt / order confirmation layout

Transactional, single-purpose: confirm what was purchased/ordered. No
hero image, no marketing copy, no unsubscribe link required. Prioritize
scannability — the recipient wants to verify the order is correct.

## Structure (rows in the main table, after header/logo row)

1. **Status line** — short confirmation heading + order number + date.
2. **Order items table** — one row per line item: name, qty, price.
3. **Totals block** — subtotal, shipping, tax, total, right-aligned or
   in a clean key/value table, total visually heaviest (bold, larger).
4. **Shipping/billing info** (optional, if data given) — two-column
   address block using `stack-column`.
5. **CTA** (optional) — "View order" / "Track shipment" bulletproof button.
6. **Footer** — transactional variant from `assets/footer-partial.html`
   (no unsubscribe required, but keep company name + support contact).

## Order items table markup

```html
<tr>
  <td style="padding:0 20px;" class="mobile-padding">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
      <!-- header row -->
      <tr>
        <td style="padding:8px 0; border-bottom:2px solid #e5e7eb; font-family:Arial,sans-serif; font-size:12px; font-weight:bold; color:#6b7280; text-transform:uppercase;" class="dark-text dark-border">Item</td>
        <td style="padding:8px 0; border-bottom:2px solid #e5e7eb; font-family:Arial,sans-serif; font-size:12px; font-weight:bold; color:#6b7280; text-transform:uppercase; text-align:center;" class="dark-text dark-border" width="60">Qty</td>
        <td style="padding:8px 0; border-bottom:2px solid #e5e7eb; font-family:Arial,sans-serif; font-size:12px; font-weight:bold; color:#6b7280; text-transform:uppercase; text-align:right;" class="dark-text dark-border" width="80">Price</td>
      </tr>
      <!-- repeat this row per line item -->
      <tr>
        <td style="padding:12px 0; border-bottom:1px solid #f3f4f6; font-family:Arial,sans-serif; font-size:14px; color:#111827;" class="dark-text dark-border">{{ITEM_NAME}}</td>
        <td style="padding:12px 0; border-bottom:1px solid #f3f4f6; font-family:Arial,sans-serif; font-size:14px; color:#111827; text-align:center;" class="dark-text dark-border">{{ITEM_QTY}}</td>
        <td style="padding:12px 0; border-bottom:1px solid #f3f4f6; font-family:Arial,sans-serif; font-size:14px; color:#111827; text-align:right;" class="dark-text dark-border">{{ITEM_PRICE}}</td>
      </tr>
    </table>
  </td>
</tr>
```

## Totals block markup

Right-aligned key/value pairs, total row visually distinct:

```html
<tr>
  <td style="padding:16px 20px 0 20px;" class="mobile-padding">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
      <tr>
        <td style="padding:4px 0; font-family:Arial,sans-serif; font-size:13px; color:#6b7280;" class="dark-text" align="right" width="70%">Subtotal</td>
        <td style="padding:4px 0; font-family:Arial,sans-serif; font-size:13px; color:#111827;" class="dark-text" align="right">{{SUBTOTAL}}</td>
      </tr>
      <tr>
        <td style="padding:4px 0; font-family:Arial,sans-serif; font-size:13px; color:#6b7280;" class="dark-text" align="right">Shipping</td>
        <td style="padding:4px 0; font-family:Arial,sans-serif; font-size:13px; color:#111827;" class="dark-text" align="right">{{SHIPPING}}</td>
      </tr>
      <tr>
        <td style="padding:4px 0; font-family:Arial,sans-serif; font-size:13px; color:#6b7280;" class="dark-text" align="right">Tax</td>
        <td style="padding:4px 0; font-family:Arial,sans-serif; font-size:13px; color:#111827;" class="dark-text" align="right">{{TAX}}</td>
      </tr>
      <tr>
        <td style="padding:12px 0 0 0; border-top:2px solid #111827; font-family:Arial,sans-serif; font-size:16px; font-weight:bold; color:#111827;" class="dark-text dark-border" align="right">Total</td>
        <td style="padding:12px 0 0 0; border-top:2px solid #111827; font-family:Arial,sans-serif; font-size:16px; font-weight:bold; color:#111827;" class="dark-text dark-border" align="right">{{TOTAL}}</td>
      </tr>
    </table>
  </td>
</tr>
```

## What to ask the user if not given

- Order/confirmation number and date
- Line items (name, qty, unit price) — if the user pastes a raw list,
  parse it into rows rather than asking them to reformat it themselves
- Subtotal / shipping / tax / total (compute the total from parts if the
  user gives you enough to sum, but always show your arithmetic to the
  user in the summary since you must not silently make up numbers)
- Shipping address, if this is a physical goods order
- Company name, support email, and any tracking/order-detail URL for the CTA

Never invent a total, tax amount, or shipping charge that wasn't given or
derivable — leave it as `{{TOTAL}}` placeholder and flag it to the user
rather than guessing.
