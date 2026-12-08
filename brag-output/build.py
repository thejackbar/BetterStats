#!/usr/bin/env python3
"""Writes the BetterCricket Wrapped Hyperframes project from one spec.

Edit copy, colours and timing here, then run:  python3 build.py
Figures live in composition/assets/stats.js (filled from wrapped-stats.sql).
"""
from pathlib import Path

OUT = Path(__file__).parent / "composition"
(OUT / "compositions").mkdir(parents=True, exist_ok=True)

C = dict(navy="#0B1220", green="#16C784", lime="#C6F432", violet="#6C4BFF", coral="#FF5A5F",
         yellow="#FFD23F", blue="#3D7BFF", pink="#FF4FA3", orange="#FF9F1C", cream="#F4F1E8", white="#FFFFFF")

# Scene cues: the moment each scene fully covers the last one, locked to strong beats of the bed
# track (114.8 BPM, beat 0.5225 s). Each scene's own clock reaches its cue at local 0.5 s.
CUES = [0.0, 5.80, 12.65, 17.91, 23.70, 28.97, 34.76, 40.02, 44.76, 52.65, 59.49, 68.96, 76.34, 81.59]
END = 88.5
BEAT = 0.5225


def b(k):
    """Local time of beat k after a scene's cue."""
    return round(0.5 + BEAT * k, 3)


PSY_EYE = {"s1": (260, 1790), "s2": (230, 1620), "s3": (260, 1580), "s4": (240, 1560), "s5": (300, 1640),
           "s6": (230, 1580), "s7": (260, 1600), "s8": (300, 1560), "s9": (250, 1620), "s10": (280, 1640),
           "s11": (240, 1620), "s12": (300, 1640), "s13": (540, 1620), "s14": (230, 1760)}
# band tint per base colour: (towards, first band, second band)
PSY_TINT = {C["navy"]: ("#8A3CFF", 0.2, 0.36), C["cream"]: ("#FF4FA3", 0.12, 0.22), C["yellow"]: ("#FF9F1C", 0.2, 0.38),
            C["lime"]: ("#FFFFFF", 0.3, 0.5)}


def scene_file(sid, bg, markup, script, entry_svg=False, stumps=False):
    dark = bg in (C["navy"], C["violet"])
    ex, ey = PSY_EYE[sid]
    dur = dur_of(int(sid[1:]) - 1)[1]
    drift = "[60, -40]" if ex < 540 else "[-60, -40]"
    tint = ""
    if bg in PSY_TINT:
        tint = f"tint: '{PSY_TINT[bg][0]}', t1: {PSY_TINT[bg][1]}, t2: {PSY_TINT[bg][2]}, "
    script = (f"\n      WR.psy(tl, R, {{base: '{bg}', dark: {str(dark).lower()}, eye: [{ex}, {ey}], {tint}"
              f"drift: {drift}, dur: {dur}, seed: {int(sid[1:]) * 7}}});") + script
    extra = ""
    if entry_svg:
        extra += '<svg class="wr-entry" viewBox="0 0 1080 1920"><path d="M0 0"/></svg>'
    if stumps:
        extra += '<div class="wr-stumps">' + '<div class="wr-stump"></div>' * 6 + "</div>"
    return f"""<template>
  <style>
    #root {{ position: absolute; inset: 0; overflow: hidden; }}
  </style>
  <div id="root" data-composition-id="{sid}" data-width="1080" data-height="1920">
    <div class="wr-stage">
      {extra}
      <div class="wr-bg" style="background:{bg}"></div>
{markup}
    </div>
  </div>
  <script>
    (function () {{
      const R = document.querySelector('[data-composition-id="{sid}"]');
      const q = (s) => R.querySelector(s), qa = (s) => R.querySelectorAll(s);
      const tl = gsap.timeline({{ paused: true }});
{script}
      window.__timelines["{sid}"] = tl;
    }})();
  </script>
</template>
"""


def deco_svg(paths):
    inner = "".join(f'<path class="{cls}" fill="{fill}" d="M0 0"/>' for cls, fill in paths)
    return f'      <div class="wr-deco" data-layout-ignore><svg viewBox="0 0 1080 1920">{inner}</svg></div>'


scenes = []  # (sid, file_text)


def dur_of(i):
    start = 0.0 if i == 0 else CUES[i] - 0.5
    end = CUES[i + 1] if i + 1 < len(CUES) else END
    return start, round(end - start, 3)


# ---------------------------------------------------------------- S1 hook
markup = deco_svg([("d1", C["green"]), ("d2", C["lime"])]) + """
      <div class="wr-content" style="opacity:1">
        <div class="badge hook-badge"><img src="assets/brand/bettercricket-white.png" alt="BetterCricket"></div>
        <div class="hook-brand">BetterCricket</div>
        <div class="hook-wrapped">Wrapped</div>
        <div class="hook-year">2026</div>
        <div class="hook-sub">Year one, in numbers.</div>
      </div>"""
script = """
      WR.deco(tl, q('.d1'), [WR.flower(900,1640,380,6,0.14), WR.star(880,1640,470,250,8), WR.blob(860,1660,430,2)], [1.60, 3.70], {spin: 25, origin: '880 1650', dur: 6});
      WR.deco(tl, q('.d2'), [WR.circle(910,190,90), WR.star(910,190,130,60,6), WR.flower(910,190,110,4,0.2)], [2.65, 4.75], {spin: -40, origin: '910 190', dur: 6});
      // beat-locked: 1.60s, the year punches on the first downbeat
      tl.fromTo(q('.hook-badge'), {scale: 0.3, opacity: 0, rotation: -14}, {scale: 1, opacity: 1, rotation: 0, duration: 0.6, ease: 'back.out(1.7)'}, 0.15);
      tl.fromTo(q('.hook-year'), {scale: 1}, {scale: 1.07, duration: 0.09, ease: 'power2.out', transformOrigin: '0% 50%'}, 1.55);
      tl.to(q('.hook-year'), {scale: 1, duration: 0.4, ease: 'expo.out'}, 1.64);
      tl.fromTo(q('.hook-wrapped'), {color: '#16C784'}, {color: '#C6F432', duration: 0.3, ease: 'power2.inOut'}, 1.60);
      WR.wordsIn(tl, q('.hook-sub'), 3.70);"""
scenes.append(("s1", scene_file("s1", C["navy"], markup, script)))

# ---------------------------------------------------------------- S2 intro
markup = deco_svg([("d1", C["lime"]), ("d2", C["navy"])]) + """
      <div class="wr-content">
        <div class="col">
          <div class="badge"><img src="assets/brand/bettercricket-white.png" alt="BetterCricket"></div>
          <div class="intro-line l1">BetterCricket started in 2026.</div>
          <div class="intro-line l2"></div>
          <div class="intro-line l3">And this is just the beginning.</div>
        </div>
      </div>"""
script = """
      WR.entry(tl, R, 'blob', {colour: '#16C784', x: 330, y: 470});
      q('.l2').textContent = WRAPPED.clubs.toLocaleString('en-AU') + ' clubs joined us in year one.';
      WR.deco(tl, q('.d1'), [WR.blob(930,1700,330,1), WR.flower(930,1700,360,7,0.12)], [3.63], {spin: 20, origin: '930 1700', dur: 7.4});
      WR.deco(tl, q('.d2'), [WR.star(950,250,70,30,5), WR.circle(950,250,60)], [5.20], {spin: 60, origin: '950 250', dur: 7.4});
      tl.fromTo(q('.badge'), {scale: 0.4, opacity: 0}, {scale: 1, opacity: 1, duration: 0.6, ease: 'back.out(1.6)'}, 0.55);
      WR.wordsIn(tl, q('.l1'), 0.75, 0.08);
      WR.wordsOut(tl, q('.l1'), 2.85);
      WR.wordsIn(tl, q('.l2'), 3.10, 0.08);
      WR.wordsOut(tl, q('.l2'), 5.05);
      WR.wordsIn(tl, q('.l3'), 5.30, 0.09);
      tl.fromTo(q('.l3'), {scale: 1}, {scale: 1.05, duration: 0.1, ease: 'power2.out', transformOrigin: '0% 50%'}, 5.85);
      tl.to(q('.l3'), {scale: 1, duration: 0.4, ease: 'expo.out'}, 5.95);"""
scenes.append(("s2", scene_file("s2", C["green"], markup, script, entry_svg=True)))


# ---------------------------------------------------------------- S3-S7 stat scenes
def stat_scene(sid, bg, ink, numc, entry, key, label, unit, quip, shapes, origin=None):
    markup = deco_svg([("d1", shapes[0]), ("d2", shapes[1])]) + f"""
      <div class="wr-content">
        <div class="col" style="color:{ink}">
          <div class="label">{label}</div>
          <div class="num" style="color:{numc}">0</div>
          <div class="unit">{unit}</div>
          <div class="quip">{quip}</div>
        </div>
      </div>"""
    eo = f", x: {origin[0]}, y: {origin[1]}" if origin else ""
    script = f"""
      WR.entry(tl, R, '{entry}', {{colour: '{bg}'{eo}}});
      const n = q('.num'), target = WRAPPED.{key};
      n.style.fontSize = WR.fitSize(WR.fmt(target), 768, 360) + 'px';
      WR.deco(tl, q('.d1'), [WR.flower(880,1700,360,5,0.16), WR.star(880,1700,440,240,7), WR.blob(880,1700,400,4)], [{b(4)}, {b(8)}], {{spin: 22, origin: '880 1700', dur: 6.4}});
      WR.deco(tl, q('.d2'), [WR.circle(160,190,70), WR.star(160,190,110,50,5)], [{b(6)}], {{spin: -50, origin: '160 190', dur: 6.4}});
      tl.fromTo(q('.label'), {{opacity: 0, x: -30}}, {{opacity: 1, x: 0, duration: 0.4, ease: 'expo.out'}}, 0.55);
      tl.fromTo(n, {{opacity: 0, scale: 0.55}}, {{opacity: 1, scale: 1, duration: 0.6, ease: 'back.out(1.7)', transformOrigin: '0% 60%'}}, 0.62);
      WR.wordsIn(tl, q('.unit'), 1.05, 0.08);
      WR.wordsIn(tl, q('.quip'), {b(5)}, 0.08);
      WR.counters(tl, [{{el: n, target, at: 0.62, dur: 1.9}}]);"""
    return scene_file(sid, bg, markup, script, entry_svg=(entry == "blob"), stumps=(entry == "stumps"))


scenes.append(("s3", stat_scene("s3", C["violet"], C["white"], C["lime"], "stumps", "visitors", "Visitors",
                                "people previewed their club page this year", "Plenty of them came back for more.", [C["lime"], C["pink"]])))
scenes.append(("s4", stat_scene("s4", C["lime"], C["navy"], C["navy"], "card", "pageViews", "This year",
                                "page views on BetterCricket", "That's a lot of people checking their average.",
                                [C["violet"], C["coral"]])))
scenes.append(("s5", stat_scene("s5", C["coral"], C["navy"], C["navy"], "blob", "matches", "All time",
                                "matches on record for our clubs", "Every scorecard, saved.", [C["yellow"], C["cream"]],
                                origin=(400, 560))))
scenes.append(("s6", stat_scene("s6", C["yellow"], C["navy"], C["navy"], "iris", "runs", "All time",
                                "runs on record", "Each one on somebody's career page.", [C["green"], C["coral"]],
                                origin=(400, 560))))
scenes.append(("s7", stat_scene("s7", C["navy"], C["white"], C["green"], "stumps", "wickets", "All time",
                                "wickets on record", "Bowlers, we see you too.", [C["coral"], C["lime"]])))

# ---------------------------------------------------------------- S8 headliners
rows = [("BetterStats", "Profiles, StatLab and records", "betterstats"),
        ("BetterSelect", "Selection, availability and votes", "betterselect"),
        ("BetterSocials", "Club posts in a few clicks", "bettersocials"),
        ("BetterAdmin", "Emails, fees, payments, merch", "betteradmin")]
row_html = "".join(
    f'<div class="hrow"><img class="htile" src="assets/brand/modules/{c}.svg" alt=""><div><div class="hname">{n}</div>'
    f'<div class="hdesc">{d}</div></div></div>' for n, d, c in rows)
markup = deco_svg([("d1", C["green"]), ("d2", C["pink"])]) + f"""
      <div class="wr-content">
        <div class="col" style="color:{C['navy']}">
          <div class="label">Year one</div>
          <div class="h-title">The headliners</div>
          <div class="hrows">{row_html}</div>
        </div>
      </div>"""
script = f"""
      WR.entry(tl, R, 'card', {{}});
      WR.deco(tl, q('.d1'), [WR.blob(940,1720,300,5), WR.flower(940,1720,320,6,0.15)], [{b(6)}], {{spin: 18, origin: '940 1720', dur: 5.3}});
      WR.deco(tl, q('.d2'), [WR.star(140,1760,120,60,6), WR.circle(140,1760,90)], [{b(3)}], {{spin: -40, origin: '140 1760', dur: 5.3}});
      tl.fromTo(q('.label'), {{opacity: 0}}, {{opacity: 1, duration: 0.3}}, 0.5);
      WR.wordsIn(tl, q('.h-title'), 0.6, 0.08);
      // beat-grid: one row per beat, then the whole list holds
      qa('.hrow').forEach((r, i) => {{
        tl.fromTo(r, {{opacity: 0, x: 80}}, {{opacity: 1, x: 0, duration: 0.45, ease: 'expo.out'}}, [{b(2)}, {b(3)}, {b(4)}, {b(5)}][i]);
        tl.fromTo(r.querySelector('.htile'), {{scale: 0, rotation: -90}}, {{scale: 1, rotation: 0, duration: 0.5, ease: 'back.out(2)'}}, [{b(2)}, {b(3)}, {b(4)}, {b(5)}][i]);
      }});"""
scenes.append(("s8", scene_file("s8", C["cream"], markup, script)))


# ---------------------------------------------------------------- feature scenes
def feature_scene(sid, bg, entry, module, head, chips, cards, card_beats, chip_beats, deco_cols, origin=None,
                  stickers=(), sticker_fill=C["lime"]):
    chip_html = "".join(f'<span class="chip">{c}</span>' for c in chips)
    card_html = "".join(f'<div class="card"><img src="assets/shots/{c}.jpg" alt="" data-o="{o}"></div>' for c, o in cards)
    stk_html = ""
    if stickers:
        txt = "".join(f'<div class="stk-txt"><div class="stk-num" data-k="{k}"></div><div class="stk-lab">{l}</div></div>'
                      for k, l, _ in stickers)
        stk_html = (f'<div class="stk"><svg viewBox="0 0 250 250"><path class="stk-shape" fill="{sticker_fill}" d="M0 0"/></svg>'
                    f'{txt}</div>')
    markup = deco_svg([("d1", deco_cols[0]), ("d2", deco_cols[1])]) + f"""
      <div class="wr-content">
        <div class="col">
          <div class="kicker"><img src="assets/brand/modules/{module.lower()}.svg" alt="">{module}</div>
          <div class="f-head">{head}</div>
          <div class="chips">{chip_html}</div>
        </div>
        <div class="cards">{card_html}</div>
        {stk_html}
      </div>"""
    eo = f", x: {origin[0]}, y: {origin[1]}" if origin else ""
    rots = [-3.5, 2.5, -2, 3, -1.5]
    script = f"""
      WR.entry(tl, R, '{entry}', {{colour: '{bg}'{eo}}});
      WR.deco(tl, q('.d1'), [WR.flower(960,1720,300,6,0.15), WR.star(960,1720,380,200,8), WR.blob(960,1720,330,6)], [{card_beats[1]}, {card_beats[-1]}], {{spin: 20, origin: '960 1720', dur: 10}});
      WR.deco(tl, q('.d2'), [WR.circle(110,1640,80), WR.star(110,1640,120,55,5)], [{chip_beats[-1]}], {{spin: -45, origin: '110 1640', dur: 10}});
      tl.fromTo(q('.kicker'), {{opacity: 0, y: 20}}, {{opacity: 1, y: 0, duration: 0.45, ease: 'expo.out'}}, 0.55);
      WR.wordsIn(tl, q('.f-head'), 0.7, 0.08);
      const chipsEl = qa('.chip'), cardEls = qa('.card'), rots = {rots};
      const chipAt = {chip_beats}, cardAt = {card_beats};
      chipsEl.forEach((c, i) => tl.fromTo(c, {{opacity: 0, scale: 0.6}}, {{opacity: 1, scale: 1, duration: 0.4, ease: 'back.out(2)'}}, chipAt[i]));
      // card stack: each new card lands on top, the older ones step back
      cardEls.forEach((c, k) => {{
        tl.fromTo(c, {{y: 1250, rotation: 14 * (k % 2 ? -1 : 1), opacity: 1, scale: 1}},
          {{y: 0, rotation: rots[k], duration: 0.65, ease: 'expo.out'}}, cardAt[k]);
        // slow push-in on the part of the screen worth reading
        const img = c.querySelector('img'), hold = (k + 1 < cardEls.length ? cardAt[k + 1] : cardAt[k] + 3.2) - cardAt[k] + 0.5;
        tl.fromTo(img, {{scale: 1.0, transformOrigin: img.dataset.o}}, {{scale: 1.1, duration: hold, ease: 'sine.inOut'}}, cardAt[k] + 0.15);
        for (let j = 0; j < k; j++) {{
          const d = k - j;
          tl.to(cardEls[j], {{y: -26 * d, scale: 1 - 0.06 * d, opacity: d > 2 ? 0 : 1, duration: 0.5, ease: 'power3.out'}}, cardAt[k]);
        }}
      }});
      // stat sticker: slaps on, then its outline morphs each time the figure changes
      const stk = q('.stk');
      if (stk) {{
        const shapes = [WR.star(125,125,125,104,12), WR.flower(125,125,112,8,0.09), WR.star(125,125,125,100,10)];
        const T = qa('.stk-txt'), at = {[t for _, _, t in stickers]};
        T.forEach((t) => {{
          const n = t.querySelector('.stk-num'), v = WRAPPED[n.dataset.k];
          n.textContent = n.dataset.k === 'feeDollars' ? '$' + Math.round(v / 1000) + 'K' : WR.fmt(v);
        }});
        tl.set(q('.stk-shape'), {{attr: {{d: shapes[0]}}}}, 0);
        tl.fromTo(stk, {{scale: 0, rotation: -40}}, {{scale: 1, rotation: -8, duration: 0.55, ease: 'back.out(1.8)'}}, at[0]);
        T.forEach((t, i) => {{
          tl.fromTo(t, {{opacity: 0, scale: 0.7}}, {{opacity: 1, scale: 1, duration: 0.3, ease: 'back.out(2)'}}, at[i] + 0.1);
          if (i > 0) {{
            tl.to(T[i - 1], {{opacity: 0, scale: 0.7, duration: 0.15, ease: 'power2.in'}}, at[i] - 0.1);
            tl.to(q('.stk-shape'), {{morphSVG: shapes[i % shapes.length], duration: 0.4, ease: 'back.out(1.6)'}}, at[i] - 0.05);
          }}
        }});
      }}"""
    return scene_file(sid, bg, markup, script, entry_svg=(entry == "blob"), stumps=(entry == "stumps"))


scenes.append(("s9", feature_scene("s9", C["green"], "blob", "BetterStats", "Every career, on the record.",
                                   ["Club dashboards", "Player profiles", "StatLab", "Leaderboards"],
                                   [("z-kalamunda", "50% 0%"), ("z-profile-lt", "8% 30%"), ("z-statlab-lt", "10% 12%"), ("z-leeming", "50% 0%")],
                                   [b(2), b(5), b(8), b(11)], [b(2), b(5), b(8), b(11)],
                                   [C["lime"], C["navy"]], origin=(504, 1300),
                                   stickers=[("players", "player profiles", b(3))], sticker_fill=C["yellow"])))
scenes.append(("s10", feature_scene("s10", C["blue"], "iris", "BetterSelect", "Selection night, minus the group chat.",
                                    ["Selection", "Availability", "Player votes"],
                                    [("z-select", "20% 45%"), ("z-avail", "25% 35%"), ("z-votes", "15% 30%")],
                                    [b(2), b(6), b(10)], [b(2), b(6), b(10)],
                                    [C["lime"], C["yellow"]], origin=(504, 1000),
                                    stickers=[("availability", "availability replies", b(7))])))

# ---------------------------------------------------------------- S11 BetterSocials (post carousel)
posts = [("p-event", "Events"), ("p-wrap", "Results"),
         ("post-milestones", "Milestones"), ("post-totw", "Team of the Week"), ("post-potm", "Player of the Match")]
post_html = "".join(f'<div class="post"><img src="assets/shots/{p}.jpg" alt=""></div>' for p, _ in posts)
lab_html = "".join(f'<span class="plabel">{l}</span>' for _, l in posts)
markup = deco_svg([("d1", C["yellow"]), ("d2", C["navy"])]) + f"""
      <div class="wr-content">
        <div class="col">
          <div class="kicker"><img src="assets/brand/modules/bettersocials.svg" alt="">BetterSocials</div>
          <div class="f-head">Pick a post. Download it. Done.</div>
          <div class="plabels">{lab_html}<span class="plabel">Every post type, one click</span></div>
        </div>
        <div class="posts">{post_html}<div class="post wide"><img src="assets/shots/p-picker-lt.jpg" alt=""></div></div>
      </div>"""
script = f"""
      WR.entry(tl, R, 'stumps', {{colour: '{C['pink']}'}});
      WR.deco(tl, q('.d1'), [WR.blob(950,1730,320,7), WR.flower(950,1730,330,5,0.18), WR.star(950,1730,400,220,9), WR.flower(950,1730,330,8,0.12)], [{b(4)}, {b(8)}, {b(12)}], {{spin: 24, origin: '950 1730', dur: 10}});
      WR.deco(tl, q('.d2'), [WR.circle(120,1660,70), WR.star(120,1660,110,50,6)], [{b(10)}], {{spin: -50, origin: '120 1660', dur: 10}});
      tl.fromTo(q('.kicker'), {{opacity: 0, y: 20}}, {{opacity: 1, y: 0, duration: 0.45, ease: 'expo.out'}}, 0.55);
      WR.wordsIn(tl, q('.f-head'), 0.7, 0.09);
      // beat-grid: a new post every two beats, the label swaps with it
      const P = qa('.post'), L = qa('.plabel');
      const at = [{b(2)}, {b(4)}, {b(6)}, {b(8)}, {b(11)}, {b(14)}];  // longer labels get three beats
      P.forEach((p, i) => {{
        tl.fromTo(p, {{x: 1000, rotation: 9, opacity: 1}}, {{x: 0, rotation: i % 2 ? 2 : -2, duration: 0.55, ease: 'expo.out'}}, at[i]);
        tl.fromTo(L[i], {{opacity: 0, y: 24, filter: 'blur(6px)'}}, {{opacity: 1, y: 0, filter: 'blur(0px)', duration: 0.3, ease: 'power3.out'}}, at[i] + 0.05);
        tl.fromTo(p.querySelector('img'), {{scale: 1}}, {{scale: 1.12, transformOrigin: '30% 30%', duration: (i < P.length - 1 ? at[i + 1] - at[i] : 2.4) + 0.3, ease: 'sine.inOut'}}, at[i] + 0.1);
        if (i < P.length - 1) {{
          tl.to(p, {{x: -1000, rotation: -10, duration: 0.5, ease: 'power3.in'}}, at[i + 1] - 0.12);
          tl.to(L[i], {{opacity: 0, y: -20, filter: 'blur(6px)', duration: 0.18, ease: 'power2.in'}}, at[i + 1] - 0.12);
        }}
      }});"""
scenes.append(("s11", scene_file("s11", C["pink"], markup, script, stumps=True)))

scenes.append(("s12", feature_scene("s12", C["orange"], "card", "BetterAdmin", "The club's back office, sorted.",
                                    ["Bulk emails", "Fee tracking", "Player payments", "Merch stock"],
                                    [("z-comms", "30% 35%"), ("z-payments", "40% 45%"), ("z-diary-lt", "15% 25%")],
                                    [b(2), b(6), b(10)], [b(2), b(3), b(4), b(5)],
                                    [C["yellow"], C["navy"]],
                                    stickers=[("emails", "emails sent", b(3)), ("feeDollars", "in fees tracked", b(7)),
                                              ("stockMoves", "merch stock moves", b(11))])))

# ---------------------------------------------------------------- S13 summary card (blob morphs into the card)
cells = [("Clubs", "clubs"), ("2026 visitors", "visitors"), ("2026 page views", "pageViews"),
         ("All-time matches", "matches"), ("All-time runs", "runs"), ("All-time wickets", "wickets")]
cell_html = "".join(f'<div class="cell"><div class="clab">{l}</div><div class="cval" data-k="{k}"></div></div>'
                    for l, k in cells)
markup = deco_svg([("card", C["green"]), ("d2", C["lime"])]) + f"""
      <div class="wr-content">
        <div class="sum">
          <div class="sum-top"><div class="badge sm"><img src="assets/brand/bettercricket-white.png" alt=""></div>
            <div><div class="sum-brand">BetterCricket</div><div class="sum-title">Wrapped 2026</div></div></div>
          <div class="grid">{cell_html}</div>
          <div class="sum-foot"><div class="foot-lab">Year one. Just the beginning.</div><div class="mods"><img src="assets/brand/modules/betterstats.svg" alt=""><img src="assets/brand/modules/betterselect.svg" alt=""><img src="assets/brand/modules/bettersocials.svg" alt=""><img src="assets/brand/modules/betteradmin.svg" alt=""></div></div>
        </div>
      </div>"""
script = f"""
      WR.entry(tl, R, 'iris', {{x: 504, y: 760}});
      // the sticker blob morphs into the summary card
      tl.set(q('.card'), {{attr: {{d: WR.star(504,770,90,40,8)}}}}, 0);
      tl.to(q('.card'), {{morphSVG: WR.flower(504,770,330,6,0.16), duration: 0.35, ease: 'back.out(1.6)'}}, 0.5);
      tl.to(q('.card'), {{morphSVG: WR.roundRect(124,300,760,950,56), duration: 0.5, ease: 'power3.inOut'}}, 0.9);
      WR.deco(tl, q('.d2'), [WR.circle(930,1600,80), WR.star(930,1600,150,70,7)], [{b(4)}], {{spin: 40, origin: '930 1600', dur: 5.8}});
      qa('.cval').forEach((v) => {{
        const t = WRAPPED[v.dataset.k]; v.textContent = WR.fmt(t);
        v.style.fontSize = WR.fitSize(WR.fmt(t), 300, 76) + 'px';
      }});
      tl.fromTo(q('.sum-top'), {{opacity: 0, y: 20}}, {{opacity: 1, y: 0, duration: 0.4, ease: 'expo.out'}}, 1.30);
      tl.fromTo(qa('.cell'), {{opacity: 0, scale: 0.7}}, {{opacity: 1, scale: 1, duration: 0.4, ease: 'back.out(1.8)', stagger: 0.1}}, 1.50);
      tl.fromTo(q('.sum-foot .foot-lab'), {{opacity: 0}}, {{opacity: 1, duration: 0.3}}, 2.20);
      tl.fromTo(qa('.sum-foot .mods img'), {{scale: 0, rotation: -30}}, {{scale: 1, rotation: 0, duration: 0.4, ease: 'back.out(2)', stagger: 0.12}}, 2.30);"""
scenes.append(("s13", scene_file("s13", C["navy"], markup, script)))

# ---------------------------------------------------------------- S14 CTA
markup = deco_svg([("d1", C["lime"]), ("d2", C["navy"])]) + """
      <div class="wr-content">
        <div class="col">
          <div class="badge"><img src="assets/brand/bettercricket-white.png" alt="BetterCricket"></div>
          <div class="cta-head">Start your Free Trial of BetterCricket Today</div>
          <div class="cta-pill">betterat.cricket/trial</div>
          <div class="cta-small">Free 14-day trial, no card.</div>
          <div class="mods cta-mods"><img src="assets/brand/modules/betterstats.svg" alt=""><img src="assets/brand/modules/betterselect.svg" alt=""><img src="assets/brand/modules/bettersocials.svg" alt=""><img src="assets/brand/modules/betteradmin.svg" alt=""></div>
        </div>
      </div>"""
script = f"""
      WR.entry(tl, R, 'stumps', {{colour: '{C['green']}'}});
      WR.deco(tl, q('.d1'), [WR.star(900,1700,420,230,8), WR.flower(900,1700,400,6,0.14)], [{b(3)}], {{spin: 18, origin: '900 1700', dur: 7.5}});
      WR.deco(tl, q('.d2'), [WR.circle(150,1720,80), WR.star(150,1720,120,55,5)], [{b(6)}], {{spin: -45, origin: '150 1720', dur: 7.5}});
      tl.fromTo(q('.badge'), {{scale: 0.3, opacity: 0, rotation: -12}}, {{scale: 1, opacity: 1, rotation: 0, duration: 0.6, ease: 'back.out(1.7)'}}, 0.55);
      WR.wordsIn(tl, q('.cta-head'), 0.75, 0.08);
      tl.fromTo(q('.cta-pill'), {{scaleX: 0.2, opacity: 0}}, {{scaleX: 1, opacity: 1, duration: 0.5, ease: 'expo.out', transformOrigin: '0% 50%'}}, {b(4)});
      tl.fromTo(q('.cta-small'), {{opacity: 0, y: 16}}, {{opacity: 1, y: 0, duration: 0.4, ease: 'power3.out'}}, {b(6)});
      tl.fromTo(qa('.cta-mods img'), {{scale: 0, rotation: -30}}, {{scale: 1, rotation: 0, duration: 0.4, ease: 'back.out(2)', stagger: 0.12}}, {b(8)});"""
scenes.append(("s14", scene_file("s14", C["green"], markup, script, stumps=True)))

for sid, text in scenes:
    (OUT / "compositions" / f"{sid}.html").write_text(text)

# ---------------------------------------------------------------- root
hosts = []
for i, (sid, _) in enumerate(scenes):
    start, dur = dur_of(i)
    hosts.append(f'      <div id="{sid}" data-composition-id="{sid}" data-composition-src="compositions/{sid}.html" '
                 f'data-start="{start:.2f}" data-duration="{dur}" data-track-index="{1 + i % 2}" '
                 f'data-track-kind="graphics" data-width="1080" data-height="1920" style="z-index:{i + 1}"></div>')

sfx = []
for i, c in enumerate(CUES[2:7]):  # stat numbers landing
    sfx.append((f"sfx-num{i}", f"impactSoft_medium_00{i}.ogg", round(c + 0.13, 2), 0.75))
for i, c in enumerate([CUES[8], CUES[9], CUES[10], CUES[11]]):  # first card or post of each feature
    sfx.append((f"sfx-card{i}", f"card-slide-{1 + i % 3}.ogg", round(c - 0.5 + b(2) + 0.04, 2), 0.6))
sfx.append(("sfx-sum", "impactSoft_medium_001.ogg", round(CUES[12] - 0.5 + 0.92, 2), 0.7))
sfx.append(("sfx-bell", "impactBell_heavy_000.ogg", round(CUES[13] + 0.08, 2), 0.55))
import subprocess
def _len(f):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(OUT / "assets" / "sfx" / f)], capture_output=True, text=True).stdout
    return round(float(out) + 0.02, 2)
sfx_html = "\n".join(f'      <audio id="{i}" src="assets/sfx/{f}" data-start="{t}" data-duration="{_len(f)}" data-volume="{v}" data-track-index="8"></audio>'
                     for i, f, t, v in sfx)

index = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1080, height=1920" />
    <title>BetterCricket Wrapped 2026</title>
    <script src="assets/vendor/gsap.min.js"></script>
    <script src="assets/vendor/MorphSVGPlugin.min.js"></script>
    <script src="assets/stats.js"></script>
    <script src="assets/wrapped.js"></script>
    <style>
      :root {{ {' '.join(f'--{k}: {v};' for k, v in C.items())} }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: var(--navy); }}
      #main {{ width: 1080px; height: 1920px; position: relative; font-family: Outfit, sans-serif; }}
      .wr-stage, .wr-bg, .wr-content, .wr-deco {{ position: absolute; inset: 0; }}
      .wr-entry {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; }}
      .wr-stumps {{ position: absolute; inset: 0; display: flex; }}
      .wr-stump {{ flex: 1; height: 100%; margin: 0 -1px; transform-origin: 50% 100%; }}
      .wr-deco svg {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; overflow: visible; }}
      .col {{ position: absolute; left: 120px; top: 312px; width: 768px; }}
      .label {{ font: 700 40px/1 Outfit; letter-spacing: 0.14em; text-transform: uppercase; margin-bottom: 26px; }}
      .num {{ font-family: 'Archivo Black'; line-height: 1; letter-spacing: -0.02em; white-space: nowrap; }}
      .unit {{ width: 660px; font: 400 76px/1.04 'Archivo Black'; margin-top: 18px; letter-spacing: -0.01em; }}
      .quip {{ width: 660px; margin-top: 64px; font: 700 48px/1.18 Outfit; }}
      .w {{ display: inline-block; }}
      .hook-badge {{ position: absolute; left: 120px; top: 312px; }}
      .hook-year {{ position: absolute; left: 120px; top: 800px; font: 400 236px/1 'Archivo Black'; color: var(--lime); letter-spacing: -0.03em; }}
      .hook-brand {{ position: absolute; left: 120px; top: 540px; font: 400 104px/1 'Archivo Black'; color: #fff; letter-spacing: -0.02em; }}
      .hook-wrapped {{ position: absolute; left: 120px; top: 652px; font: 400 140px/1 'Archivo Black'; color: var(--green); letter-spacing: -0.03em; }}
      .hook-sub {{ position: absolute; left: 120px; top: 1070px; width: 660px; font: 700 52px/1.15 Outfit; color: #fff; }}
      .badge {{ width: 176px; height: 176px; border-radius: 40px; background: var(--navy); display: flex; align-items: center; justify-content: center; }}
      .badge img {{ width: 128px; }}
      .badge.sm {{ width: 104px; height: 104px; border-radius: 26px; }}
      .badge.sm img {{ width: 76px; }}
      .intro-line {{ position: absolute; left: 0; top: 230px; width: 768px; font: 400 90px/1.04 'Archivo Black'; color: var(--navy); letter-spacing: -0.02em; }}
      .h-title {{ font: 400 92px/1.02 'Archivo Black'; letter-spacing: -0.02em; margin-bottom: 44px; }}
      .hrows {{ display: flex; flex-direction: column; gap: 34px; }}
      .hrow {{ display: flex; align-items: center; gap: 30px; }}
      .htile {{ width: 112px; height: 112px; flex: none; display: block; }}
      .hname {{ font: 400 62px/1 'Archivo Black'; letter-spacing: -0.02em; }}
      .hdesc {{ font: 700 34px/1.2 Outfit; margin-top: 6px; }}
      .kicker {{ display: inline-flex; align-items: center; gap: 16px; background: var(--navy); color: #fff; font: 400 40px/1 'Archivo Black'; padding: 14px 30px 14px 16px; border-radius: 999px; }}
      .kicker img {{ height: 60px; width: 60px; }}
      .f-head {{ font: 400 82px/1.03 'Archivo Black'; color: var(--navy); letter-spacing: -0.02em; margin-top: 30px; }}
      .chips {{ display: flex; flex-wrap: wrap; gap: 14px; margin-top: 28px; }}
      .chip {{ background: #fff; color: var(--navy); font: 700 32px/1 Outfit; padding: 12px 22px; border-radius: 999px; border: 4px solid var(--navy); }}
      .cards {{ position: absolute; left: 170px; top: 860px; width: 740px; height: 540px; }}
      .card {{ position: absolute; left: 0; top: 0; width: 740px; height: 540px; border-radius: 28px; overflow: hidden; border: 6px solid var(--navy); background: var(--navy); box-shadow: 0 26px 60px rgba(11,18,32,0.35); }}
      .card img {{ width: 100%; height: 100%; object-fit: cover; object-position: 0% 0%; display: block; }}
      .plabels {{ position: relative; height: 80px; margin-top: 28px; }}
      .plabel {{ position: absolute; left: 0; top: 0; background: var(--navy); color: var(--lime); font: 400 42px/1 'Archivo Black'; padding: 16px 28px; border-radius: 999px; white-space: nowrap; }}
      .posts {{ position: absolute; left: 260px; top: 800px; width: 560px; height: 560px; }}
      .post {{ position: absolute; inset: 0; border-radius: 30px; overflow: hidden; border: 6px solid var(--navy); background: var(--navy); box-shadow: 0 26px 60px rgba(11,18,32,0.35); }}
      .post img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
      .post.wide {{ left: -110px; right: -110px; top: 50px; bottom: 70px; }}
      .post.wide img {{ object-fit: cover; }}
      .sum {{ position: absolute; left: 124px; top: 300px; width: 760px; height: 950px; padding: 54px 56px; color: var(--navy); }}
      .sum-top {{ display: flex; align-items: center; gap: 26px; }}
      .sum-brand {{ font: 700 36px/1 Outfit; }}
      .sum-title {{ font: 400 70px/1 'Archivo Black'; letter-spacing: -0.02em; margin-top: 8px; }}
      .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 40px 36px; margin-top: 60px; }}
      .clab {{ font: 700 26px/1 Outfit; letter-spacing: 0.06em; text-transform: uppercase; white-space: nowrap; }}
      .cval {{ font-family: 'Archivo Black'; line-height: 1.05; margin-top: 10px; white-space: nowrap; letter-spacing: -0.02em; }}
      .sum-foot {{ position: absolute; left: 56px; right: 56px; bottom: 50px; font: 700 34px/1.2 Outfit; }}
      .mods {{ display: flex; gap: 18px; margin-top: 16px; }}
      .mods img {{ width: 84px; height: 84px; display: block; }}
      .cta-mods {{ margin-top: 36px; }}
      .cta-head {{ width: 660px; font: 400 88px/1.0 'Archivo Black'; color: var(--navy); letter-spacing: -0.025em; margin-top: 40px; }}
      .cta-pill {{ display: inline-block; margin-top: 44px; background: var(--navy); color: var(--lime); font: 400 50px/1 'Archivo Black'; padding: 26px 40px; border-radius: 999px; }}
      .cta-small {{ font: 700 40px/1.2 Outfit; color: var(--navy); margin-top: 30px; width: 660px; }}
      .stk {{ position: absolute; left: 540px; top: 1000px; width: 250px; height: 250px; }}
      .stk svg {{ position: absolute; inset: 0; width: 250px; height: 250px; overflow: visible; }}
      .stk-txt {{ position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; color: var(--navy); padding: 0 34px; }}
      .stk-num {{ font: 400 46px/1 'Archivo Black'; letter-spacing: -0.02em; white-space: nowrap; }}
      .stk-lab {{ font: 700 28px/1.05 Outfit; margin-top: 6px; }}
      .grain {{ position: absolute; inset: 0; background: url(assets/grain.png); opacity: 0.09; mix-blend-mode: overlay; pointer-events: none; }}
      .psy {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; }}
      #draft-tag span {{ position: absolute; right: 60px; top: 1300px; background: #fff; color: #B00020; font: 700 30px/1 Outfit; letter-spacing: 0.12em; padding: 12px 20px; border-radius: 12px; border: 4px solid #B00020; }}
    </style>
  </head>
  <body>
    <div id="main" data-composition-id="main" data-start="0" data-duration="{END}" data-width="1080" data-height="1920">
{chr(10).join(hosts)}
      <div id="grain" class="clip grain" data-start="0" data-duration="{END}" data-track-index="4" data-layout-ignore style="z-index:98"></div>
      <div id="draft-tag" class="clip" data-start="0" data-duration="{END}" data-track-index="3" data-layout-ignore style="position:absolute;inset:0;z-index:99"><span>DRAFT FIGURES</span></div>
      <audio id="bgm" data-timeline-role="music" src="assets/music/bed.mp3" data-start="0" data-duration="87.6" data-volume="0.9" data-fade-out="1.8" data-track-index="9"></audio>
{sfx_html}
    </div>
    <script>
      if (!window.WRAPPED.draft) document.querySelector('#draft-tag span').style.opacity = 0;
      const tl = gsap.timeline({{ paused: true }});
      tl.fromTo('#grain', {{backgroundPosition: '0px 0px'}}, {{backgroundPosition: '13310px 9790px', duration: {END}, ease: 'steps({int(END * 15)})'}}, 0);
      window.__timelines["main"] = tl;
    </script>
  </body>
</html>
"""
(OUT / "index.html").write_text(index)
print("wrote", len(scenes), "scenes, duration", END)
