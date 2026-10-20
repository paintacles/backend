# Marketing newsletters (for the Brevo UI)

Two self-contained, Outlook-safe HTML emails in the Paintacles brand. They are **not** the system
emails: those are Jinja templates in `domains/notify/templates/` and are sent by the backend. These
two are pasted into Brevo and sent as campaigns.

| File | What it is |
|---|---|
| `newsletter-digest.html` | Multi-story digest: hero, intro, three story cards, two product picks |
| `newsletter-new-collection.html` | New collection announcement: hero, three print tiles, one call to action |

## Using one in Brevo

Create a new template (or campaign) and choose the option to paste your own HTML (I believe it is
called "Paste your code"), then paste the whole file. Send a test to yourself before sending.

## Replace before sending

- **Logo:** `your-cdn.com/paintacles-logo.png` (light) and `paintacles-logo-dark.png` (cream lettering
  for dark mode), both shown at 227 x 40, so export them at 453 x 80.
- **Images:** the digest uses `newsletter-story-1.jpg` to `-3.jpg` (1120 x 630) and `pick-1.jpg`,
  `pick-2.jpg` (544 x 544). The collection uses `collection-1.jpg` to `-3.jpg` (320 x 400).
  Host them anywhere public over https and swap the `your-cdn.com` URLs. Give each image real alt text.
- **Links:** every `https://your-store.com/...` URL.
- **Postal address:** the footer line `YOUR STREET ADDRESS, CITY, POSTCODE, COUNTRY` (a legal requirement).
- **Copy:** headlines, stories, product names and the `From $XX` prices are sample text.
- **Unsubscribe:** the footer uses `{{ unsubscribe }}`, which I believe is Brevo's campaign merge tag.
  Check that Brevo replaces it in your test send.

## Good to know

- Brand fonts (Fraunces, Hanken Grotesk) load only where the client allows web fonts; everyone else
  sees Georgia and Arial.
- Dark mode works in Apple Mail, iOS Mail and Outlook.com. Gmail always shows the light version.
- A Brevo campaign unsubscribe does not update `marketing_emails` on the customer in our database.
