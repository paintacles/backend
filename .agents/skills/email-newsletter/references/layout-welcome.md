# Welcome / onboarding layout

For new SaaS user registrations and multi-step onboarding flows. Two
distinct shapes fall under this layout — clarify which the user wants:

- **Single welcome email** — one email, warm greeting, sets expectations,
  one clear "get started" CTA. Simpler; use this if the user just says
  "welcome email."
- **Multi-step onboarding sequence** — several emails (commonly 3-5) sent
  over days, each focused on one next action (e.g. Email 1: welcome +
  first action, Email 2: feature highlight, Email 3: social proof + upgrade
  nudge). If the user says "onboarding sequence" or "multi-step," ask how
  many emails and what each one's goal is if they haven't said, then
  generate each as its own file (still one email = one file, following the
  {email_reason}.html convention — e.g. `welcome-step-1-getting-started.html`).

## Structure (per email)

1. **Logo/header row**
2. **Greeting** — personalized if a name token is available
   (`Hi {{FIRST_NAME}},`), otherwise a warm generic opener.
3. **Context line** — one sentence: why they're getting this / what step
   this is ("You're 1 step away from your first project").
4. **Numbered step list or single focused instruction** — this is the
   core of an onboarding email. Use a simple numbered layout, not a dense
   feature list:

```html
<tr>
  <td style="padding:8px 32px;" class="mobile-padding">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
      <tr>
        <td width="36" style="vertical-align:top; padding:8px 0;">
          <table role="presentation" cellpadding="0" cellspacing="0" border="0">
            <tr><td width="28" height="28" style="background-color:#2563eb; border-radius:50%; text-align:center; font-family:Arial,sans-serif; font-size:14px; font-weight:bold; color:#ffffff; line-height:28px;">1</td></tr>
          </table>
        </td>
        <td style="vertical-align:top; padding:8px 0 8px 12px;">
          <p style="margin:0 0 4px 0; font-family:Arial,sans-serif; font-size:15px; font-weight:bold; color:#111827;" class="dark-text">{{STEP_TITLE}}</p>
          <p style="margin:0; font-family:Arial,sans-serif; font-size:14px; line-height:20px; color:#6b7280;" class="dark-text">{{STEP_DESCRIPTION}}</p>
        </td>
      </tr>
    </table>
  </td>
</tr>
```
   Repeat the row (incrementing the number) for each step.

5. **Primary CTA** — bulletproof button, single action ("Complete your
   profile", "Create your first project").
6. **Reassurance/support line** — low-pressure close: "Reply to this
   email if you need help" or link to docs/help center.
7. **Footer** — marketing variant (welcome emails are typically still
   subject to CAN-SPAM as commercial-adjacent; include unsubscribe unless
   the user confirms this is a required transactional/account email, in
   which case the transactional footer is fine).

## What to ask the user if not given

- Product/company name and what the user just signed up for
- The single most important first action (what should the numbered
  steps or single CTA point to)
- If multi-step: how many emails, roughly what cadence, and what each
  one's distinct goal is — don't guess a sequence structure for a SaaS
  product you don't have details on; ask rather than inventing generic
  filler steps
- Support contact / help center URL for the reassurance line
