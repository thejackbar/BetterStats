# Trial nurture templates

Eight full-HTML email templates for a BetterCricket trial campaign, in the style of the follow-up and demo-booking examples (dark navy, green accent, 600px card, Jack and Elton booking cards). Each file is a complete document: paste it into Comms, Templates, as HTML.

| # | Step title | File | Suggested subject | Suggested timing |
|---|---|---|---|---|
| 1 | Welcome and demo | `01-welcome-and-demo.html` | Welcome to BetterCricket for {{club}} | Day 0, on enrolment |
| 2 | Setup and data help | `02-setup-and-data-help.html` | Can we help {{club}} get set up? | 3 days after the previous step |
| 3 | Feature tour | `03-feature-tour.html` | Six things BetterCricket can do for {{club}} | 3 days after the previous step |
| 4 | Why BetterCricket | `04-why-bettercricket.html` | What clubs get from BetterCricket | 3 days after the previous step |
| 5 | Trial ending soon | `05-trial-ending-soon.html` | {{club}}'s trial ends on {{trial_end_date}} | Anchor: trial end, 2 days left |
| 6 | Need more time? | `06-need-more-time.html` | How did {{club}}'s BetterCricket trial go? | Anchor: after trial end, about 5 to 7 days, see below |
| 7 | Thanks for subscribing | `07-thanks-for-subscribing.html` | Thanks for subscribing, {{club}} | Its own campaign, see below |
| 8 | Stay in touch | `08-stay-in-touch.html` | Thanks for trialling BetterCricket, {{club}} | Anchor: after trial end, about 3 weeks |

The step title is the one to use for the campaign step and the template name, for example "1. Welcome and demo".

## Merge variables used

`{{first_name}}`, `{{club}}`, `{{utm_code}}` in every template, plus `{{trial_end_date}}` in 5 and 6, and `{{club_page_url}}` and `{{club_page_image_url}}` in 1. All of them exist already. `{{trial_days_left}}` is deliberately not used, so nothing reads "1 days left" or goes blank for a club with no dated trial. `{{rep_name}}` from the examples is not a defined variable, so the emails are signed "Jack and Elton".

## The home page picture in email 01

Email 01 shows a picture of the club's live BetterCricket home page, linked to that page, with a line saying it is live. It sits inside `<!--if:club_page_image_url-->...<!--/if-->`: the send drops that whole section when no picture exists, so nothing broken or empty goes out. The picture is drawn by the platform once the club's page has games or players in it (usually within the first sync). In a Campaign, a step whose template contains `{{club_page_image_url}}` is held until the picture exists, for up to 24 hours from when it was due, then goes out without the section. A one-off send or a test does not hold: it simply omits the section if there is no picture yet. If you copy the section into another template, keep the `if` markers around it.

## What the send path adds

- The unsubscribe sentence and sender footer are added before `</body>` on every send. The templates do not include their own.
- Per-club tracking (`utm_id`) is added to every link. Each link here also carries `utm_source={{utm_code}}`, `utm_medium=trial_nurture_email`, a `utm_campaign` per step (`trial_nurture_1_welcome` and so on) and a `utm_content` per link, so Step and template results can be read by step.
- Images come from `https://betterat.cricket/email/` (logo, Jack, Elton and the module marks all exist there). Booking links are the Calendly links from the demo example.

## Two sends that need care

- **6 (Need more time?)** should only go to a club that is unlikely to subscribe soon. Use an entry segment such as: trial expired, no paid module, and little or no activity (page views or engagement score low). The template itself says nothing that is wrong for a club that subscribes, but it asks for feedback and offers more time, so sending it to a club that is about to pay is a poor look.
- **7 (Thanks for subscribing)** cannot sit inside the trial campaign, because a paid-module goal ends the campaign for that club. Make it its own one-step rolling campaign whose entry segment is clubs that now hold a paid module.

## Copy sources and things to check

- Module summaries and the bullets in 3 and 4 come from the public module pages (`frontend/src/data/modules-marketing.js`), so they match the website. No prices are quoted. 4 links to `/pricing` instead, so the email cannot go stale when prices change.
- Step 5 repeats the subscribe steps from your follow-up example. Step 6 offers "a little longer" and step 2 offers to help prepare older records. Those are offers someone has to honour, so check you are happy with them.
- Step 8 links to the blog. Change that link if there is a better "what's new" page.
