"""BC_AU_Trial_CBO_Sep2026 (120251284365570121): its tags, its plan and its fresh start.

    cd backend && python verification/verify_meta_ads_new_campaign.py

Pure functions of the shipped service module, so no database is needed.

What a reader can be misled by, and so what is measured:
  * A registration through the new ads must be RECOGNISED as the new campaign's
    own. Asserting only that it "matches" proves nothing, because an unknown tag
    with utm_source=meta already matches by the loosest fallback. The two checks
    that can fail are: the tag is in the campaign's own set, and the same signup
    is NOT swept into the OLD campaign's count (a known tag of another campaign
    is refused by the fallback).
  * The old campaign's tags must still belong to the old campaign and not leak
    into the new one (the restart is meant to start from zero).
  * The plan is the new one, not the A$750 / 30 day fallback, and pacing starts
    at the restart date rather than reaching back across A$1,700 of history.

Control runs must REPORT, not crash: every read of something this change adds
goes through .get / presence-safe helpers.
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import meta_ads as m  # noqa: E402

NEW = "120251284365570121"
OLD = "120250149119070121"
NEW_TAG = "BC_AU_Trial_CBO_Sep2026"
RESTART = date(2026, 11, 10)

pass_n = fail_n = 0


def ck(name, cond, extra=""):
    global pass_n, fail_n
    if cond:
        pass_n += 1
        print(f"PASS {name}")
    else:
        fail_n += 1
        print(f"FAIL {name}  {extra}")


def using(cid):
    m._active_campaign.set(cid)


def signup(content, campaign=NEW_TAG, source="meta"):
    return {"utm_source": source, "utm_medium": "paid_social",
            "utm_campaign": campaign, "utm_content": content, "click_source": "facebook"}


# The one ad delivering when this was written, and the tag Ads Manager must carry.
LIVE_AD = "120251342626760121"
LIVE_CONTENT = "check_out_your_club_v2"

# ── tags ─────────────────────────────────────────────────────────────────────
own_tags = {t.lower() for t in (m.CAMPAIGN_UTM_CAMPAIGNS.get(NEW) or set())}
ck("the new campaign has its own utm_campaign set", NEW_TAG.lower() in own_tags, str(own_tags))

using(NEW)
ck("a signup through the live ad is counted for the new campaign", m._attribution_matches_campaign(signup(LIVE_CONTENT)))
using(OLD)
ck("the same signup is NOT swept into the old campaign (known tag of another campaign)",
   not m._attribution_matches_campaign(signup(LIVE_CONTENT)))

using(NEW)
old_trial = signup("spreadsheet_hero", campaign="trial_evergreen_sep2026")
old_aug = signup("club_history_hero", campaign="BC_AU_Trials_CBO_Aug2026")
ck("the old campaign's tags do not count for the new one (fresh start)",
   not m._attribution_matches_campaign(old_trial) and not m._attribution_matches_campaign(old_aug))
using(OLD)
ck("and they still count for the old one (paired, so the check above can fail)",
   m._attribution_matches_campaign(old_trial) and m._attribution_matches_campaign(old_aug))

# ── ads ──────────────────────────────────────────────────────────────────────
entry = m.AD_DESTINATIONS.get(LIVE_AD) or {}
ck("the live ad is mapped to the new campaign", entry.get("campaign_id") == NEW, str(entry))
ck("with the utm_content the ad must carry", entry.get("utm_content") == LIVE_CONTENT, str(entry.get("utm_content")))
ck("and it sells the trial", m.stream_for_ad(LIVE_AD, "Ad_CheckOutYourClub_v2_Relaunch") == m.STREAM_TRIAL)
using(NEW)
mine = m._current_campaign_utm_contents()
ck("the new campaign's own utm_contents include the live ad's", LIVE_CONTENT in mine, str(mine))

# The history video, live 16 Nov 2026 (tags read from its creative's url_tags that day).
VIDEO_AD, VIDEO_CONTENT = "120252402536450121", "history_video_4x5"
ventry = m.AD_DESTINATIONS.get(VIDEO_AD) or {}
ck("the history video ad is mapped to the new campaign", ventry.get("campaign_id") == NEW, str(ventry))
ck("with the exact utm_content its creative carries", ventry.get("utm_content") == VIDEO_CONTENT, str(ventry.get("utm_content")))
ck("and it sells the trial", m.stream_for_ad(VIDEO_AD, "Ad_Video_History_4x5_Nov2026") == m.STREAM_TRIAL)
ck("its tag is one of the new campaign's own", VIDEO_CONTENT in m._current_campaign_utm_contents())
ck("a signup through the video counts for the new campaign", m._attribution_matches_campaign(signup(VIDEO_CONTENT)))
using(OLD)
ck("and not for the old one", not m._attribution_matches_campaign(signup(VIDEO_CONTENT)))
using(NEW)

mapped = {k: v for k, v in m.AD_DESTINATIONS.items() if v.get("campaign_id") == NEW}
contents = [v.get("utm_content") for v in mapped.values() if v.get("utm_content")]
ck("every new-campaign ad that is mapped carries a utm_content", bool(mapped) and len(contents) == len(mapped), str(mapped.keys()))
ck("no two new-campaign ads share a utm_content", len(contents) == len(set(contents)), str(contents))
others = {v.get("utm_content") for v in m.AD_DESTINATIONS.values()
          if v.get("campaign_id") != NEW and v.get("utm_content")}
ck("none of them reuses another campaign's tag", bool(contents) and not (set(contents) & others), str(set(contents) & others))

# ── the paused ads, with the tags their URLs carry TODAY (read from Meta, 10 Nov 2026) ──
using(NEW)
sheet_v2 = {"utm_source": "meta", "utm_medium": "paid_social", "utm_campaign": "trial_evergreen_sep2026", "utm_content": "spreadsheet_hero_v2"}
sheet_v3 = dict(sheet_v2, utm_content="spreadsheet_hero_v3")
ck("the Spreadsheet ad's real tag (spreadsheet_hero_v2) is on record for the new campaign",
   (m.AD_DESTINATIONS.get("120251284367910121") or {}).get("utm_content") == "spreadsheet_hero_v2")
ck("a signup through it counts for the new campaign even though its campaign tag is the old taxonomy's",
   m._attribution_matches_campaign(sheet_v2) and m._attribution_matches_campaign(sheet_v3))
baked = {"utm_source": "facebook", "utm_medium": "paid_social", "utm_campaign": "bc_au_trials_cbo_aug2026", "utm_content": "checkout_your_club_v2"}
ck("a ClubSearch signup carrying its baked-in Aug tags is REFUSED by the new campaign (so the URL must be stripped first)",
   not m._attribution_matches_campaign(baked))
using(OLD)
ck("and the old campaign claims it", m._attribution_matches_campaign(baked))

# ── plan and fresh start ─────────────────────────────────────────────────────
using(NEW)
ck("the plan is A$787 over 42 days (extended on 7 Dec), not the A$750 fallback", m._campaign_plan() == (787.0, 42), str(m._campaign_plan()))
ck("the restart is recorded as a deliberate change", m._last_change_date() == RESTART, str(m._last_change_date()))
notes = m.campaign_annotations()
ck("and it is on the chart with a label", bool(notes) and bool(notes[0].get("label")) and bool(notes[0].get("detail")), str(notes))
form = [a for a in notes if a.get("label") == "Sign-up form shortened"]
ck("the shorter sign-up form (16 Nov) is on the chart too", len(form) == 1 and form[0]["date"] == "2026-11-16", str(notes))
ck("but it does not restart the spend and pacing window", form and form[0].get("resets") is False and m._last_change_date() == RESTART,
   str(m._last_change_date()))
bump = [a for a in notes if a.get("date") == "2026-12-07"]
ck("the 7 Dec budget rise and audience test is on the chart", len(bump) == 1 and bool(bump[0].get("label")) and bool(bump[0].get("detail")), str(notes))
ck("and it does not restart pacing either", bool(bump) and bump[0].get("resets") is False and m._last_change_date() == RESTART,
   str(m._last_change_date()))
using(OLD)
ck("the old campaign's plan and markers are untouched", m._campaign_plan() == (900.0, 30) and m._last_change_date() == date(2026, 9, 8),
   f"{m._campaign_plan()} {m._last_change_date()}")

# Conversion from the link click, reach on its own (v9.152.1). Measured from impressions, 6 signups
# of 22,000 impressions read as 0.0%; from 157 link clicks they are 3.8%. Paired with the full funnel
# so the check could fail on the old shape.
b = {"impressions": 22000, "link_clicks": 157, "landing_page_views": 140, "leads": 45,
     "result_label": "Free trial signups"}
full = m.compute_stream_funnel(b, 6, club_selected=47)
# Presence-safe: on the previous commit these functions are absent and must FAIL, not crash.
_conv_fn = getattr(m, "compute_stream_conversion_funnel", None) or (lambda *a, **k: [{}])
_reach_fn = getattr(m, "compute_stream_reach_funnel", None) or (lambda *a, **k: [{}])
ck("the full funnel still runs from impressions (signups 0.0% of top)",
   full[0]["key"] == "impressions" and full[-1]["pct_of_top"] == 0.0, str(full[-1]))
conv = _conv_fn(b, 6, club_selected=47)
ck("the conversion funnel starts at link clicks",
   [s_.get("key") for s_ in conv] == ["link_clicks", "landing_page_views", "club_selected", "results"], str(conv))
ck("signups read as 3.8% of link clicks", conv[-1].get("pct_of_top") == 3.8, str(conv[-1]))
ck("club selected to signup stays 12.8%", conv[-1].get("pct_of_prev") == 12.8, str(conv[-1]))
ck("the Meta Lead note rides along on Club selected", len(conv) > 2 and conv[2].get("meta_leads") == 45)
reach = _reach_fn(b)
ck("the reach funnel is impressions to landing page views",
   [s_.get("key") for s_ in reach] == ["impressions", "link_clicks", "landing_page_views"]
   and reach[-1].get("pct_of_top") == 0.6, str(reach))
web = _conv_fn({**b, "result_label": "Webinar registrations"}, 3)
ck("the webinar conversion funnel has no Club selected step",
   [s_.get("key") for s_ in web] == ["link_clicks", "landing_page_views", "results"], str(web))
ck("no clicks yields 0%, not a divide by zero",
   _conv_fn({"link_clicks": 0}, 0)[-1].get("pct_of_top") == 0.0)

print(f"\n{pass_n} passed, {fail_n} failed")
sys.exit(1 if fail_n else 0)
