# Automated emails to trial clubs that are now stopped

Decision (15 Dec 2026): a club on a trial is not emailed by the system. The one way BetterCricket talks to a trial club is a
BetterAdmin Campaign, where a person chooses the segment, the template and the timing. The code is in
`backend/app/services/trial_email_stop.py`; the proof is `backend/verification/verify_trial_emails_stopped.py`.

A **trial club** is one that has been on a trial and holds no paid subscription: any module row with a trial start date or
status `trial`, and no module row that is `active` or `past_due`. A club that never trialled, and a club that converted,
is not a trial club and is emailed exactly as before.

## 1. The club notification digest (the email a trial admin received)

**Stopped for trial clubs only.** The notification still appears in the app (the bell). Nothing is lost.

* **Sent by:** the daily notification scan, 08:45 Perth (`services/notification_scan.dispatch_emails`).
* **To:** every admin and every delegate with access to the relevant area of the club, who has email on for that event.
  BetterCricket staff acting as the club are never sent it.
* **Subject:** `{Club}: {N} things to know`, or `{Club}: {the notification}` when there is only one.
* **From:** the club's name, at the platform's notifications address.
* **Wording:**

  > {Club} · BetterCricket
  >
  > Hi {first name},
  >
  > Here is what has come up at the club.
  >
  > **{Section heading}**
  > - **{Notification title}** / {notification detail}
  > - (up to a cap per section, then "and N more")
  >
  > [Open BetterCricket]
  >
  > You are getting this because you administer {Club} on BetterCricket. Choose what you are told about.

* **The sections and what each says** (a club can switch each on or off; all are on by default except where noted):

| Section heading | Title | Detail line |
|---|---|---|
| What's new in BetterCricket (email off by default) | A short note on new features and fixes, written for clubs, posted at 9am Melbourne on days something changed | |
| A milestone was reached | `{Player} reached {1,000} career {runs / wickets / matches / catches}` | `Passed on {8 Dec 2026}.` |
| A milestone is coming up | `{Player} is {N} from {1,000} career {stat}` (adds "(including junior matches)" where it applies) | `Currently on {N}.` and, where juniors count, `{a} including junior matches, {b} excluding them.` |
| A grade milestone was reached | `{Player} reached {500} {stat} in {Grade}` | `Now on {N} in that grade.` |
| A grade milestone is coming up | `{Player} is {N} from {500} {stat} in {Grade}` | `Currently on {N} in that grade.` |
| A certification is about to lapse | `{Person}'s {certificate} {when}` | `Due to expire on {date}.` / `Final reminder: due to expire on {date} and no renewal has been recorded yet.` / `Today is the last day it is valid, and no renewal has been recorded.` / `Lapsed on {date}. They should not be rostered until it is renewed.` |
| Gear or a facility is due for service | `{Asset} — {service} due` or `overdue` | |
| Stock is running low | `{Item} is down to {N}` | |
| A saved report is waiting for approval | `"{Report}" is waiting for approval` | |
| A data sync failed | `A data sync did not finish` | |
| New results have landed (email off by default) | `{N} new match(es) synced` | |
| Someone signed up on the Player Dashboard | `{Name} signed up on the Player Dashboard` / `{Name} says they are {Player}` / `{Name} added themselves on the Player Dashboard` | how they were matched, or that an admin needs to confirm or approve them |
| A player has asked for their stats to be checked | `{Player} has asked for their stats to be checked` | |

The email the Essendon admin received is this digest with four sections: "A milestone was reached", "A milestone is
coming up", "A grade milestone was reached" and "A grade milestone is coming up".

**What the stop does:** a trial club is queued no email delivery for any of these. Anything already queued for email is
marked `skipped` ("Not emailed: the club is on a trial. It stays in the app."), never left pending, so a club that
subscribes later is not sent a digest of everything from its trial. From the day it subscribes it is emailed as normal.
The "Send me a test email" button on the notification settings screen is a person asking for one and is unchanged.

## 2. The six trial lifecycle emails

**Stopped for every club, outright.** The daily job (`daily_trial_lifecycle_nudges`, 08:00) is no longer scheduled, the scan
refuses to run, and the sender refuses to send. The old "Trial lifecycle nudge emails enabled" switch on the Clubs screen
is gone: it was off by default and could have been switched on by accident.

* **To:** the club's primary admin (or any club admin with an address). **From:** the platform notifications address.
* **Every one is wrapped the same way:**

  > BetterCricket
  >
  > Hi {first name},
  >
  > {paragraph 1}
  >
  > {paragraph 2}
  >
  > [{button}]
  >
  > You're getting this because your club has an active trial on BetterCricket.

| Email | When it was sent | Subject | Paragraph 1 | Paragraph 2 | Button |
|---|---|---|---|---|---|
| Trial started | first day or two of a module trial | `Your {Module} trial is live` | `{Club}'s {Module} trial just started, running until {d Month yyyy}.` | `Jump in and have a look around. Everything's already switched on, so there's nothing to set up.` | Open your dashboard |
| Trial ending soon | 3 days before the trial ends | `{Module} trial ends {d Month}` | `{Club}'s {Module} trial ends on {d Month yyyy}.` | `If it's been useful, get in touch and we'll set the club up on a proper subscription before access lapses. Have a look at what's included and what it costs on the pricing page.` | See pricing |
| Trial ended | the day after it ended, not yet subscribed | `{Module} trial has ended` | `{Club}'s {Module} trial has come to an end, so that module's back to read-only for now.` | `Keen to keep using it? Reply to this email or subscribe from the pricing page and we'll turn it back on.` | Subscribe |
| Trial converted | the trial turned into a paid subscription | `Welcome aboard, {Module} is now live` | `{Club} is now subscribed to {Module}. Thanks for backing the club with it.` | `Nothing changes day to day, the trial just doesn't run out any more.` | Open your dashboard |
| No historical data | a BetterStats trial running 5+ days, the "import stats" step not done | `Got older stats for {Club}?` | `BetterCricket pulls in everything Cricket Australia has on {Club}, but if the club's got older scorebooks, spreadsheets or a stats system from before that, you can bring that history across too.` | `It's a CSV upload from the Import page. Takes a few minutes and fills in the gaps PlayHQ doesn't cover.` | Import historical stats |
| Module unopened | an add-on trial running 5+ days with nobody having opened it | `Haven't tried {Module} yet?` | `{Club} picked up a {Module} trial, but nobody's opened it yet.` | `It's already set up and ready to go, worth a look before the trial runs out.` | Open {Module} |

BetterAdmin's three billing parts (fees, comms, merch) were sent as one email, not three.

## 3. Automated emails that are NOT stopped, and why

| Email | Why it stays |
|---|---|
| The 4-digit sign-up verification code ("Your BetterCricket verification code is …") | A person asked for it to register. Stopping it stops anyone starting a trial. |
| Password reset and "invite a user" emails | A person asked for them, and they are the only way in to an account. |
| Webinar confirmation and "Today: …" reminder | Sent to people who registered for the webinar, which is not a trial email. |
| Internal alerts to jack@ and elton@ (a returning club registered again, a trial extension was asked for or given, an unpause request) | They go to your own team, not to a club. Say if you want them stopped too. |
| Club features: member qualification and fee reminders, club diary reminders, selection and voting emails, fantasy PIN, teamwear reminders, invoices | They belong to clubs that set those features up, and none of them is sent because a club is on a trial. |
| One-to-one sales emails from the Sales Workspace and BetterAdmin Campaigns | Chosen and sent by a person (or a Campaign), which is the way trial clubs are now contacted. |
| Stripe's own receipts and payment emails | Sent by Stripe, configured in the Stripe dashboard. Check "trial will end" reminders there. |
