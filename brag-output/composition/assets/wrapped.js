// Shared helpers for every BetterCricket Wrapped scene. Pure functions of their
// inputs: no clocks, no randomness, so every frame renders the same way twice.
(function () {
  if (window.gsap && window.MorphSVGPlugin) gsap.registerPlugin(MorphSVGPlugin);

  const W = 1080, H = 1920, N = 96; // every shape is a 96-point polygon so any two morph cleanly

  function poly(fn) {
    let d = "";
    for (let i = 0; i < N; i++) {
      const a = (i / N) * Math.PI * 2 - Math.PI / 2;
      const [x, y] = fn(a, i);
      d += (i ? " L" : "M") + x.toFixed(1) + " " + y.toFixed(1);
    }
    return d + " Z";
  }
  const circle = (cx, cy, r) => poly((a) => [cx + r * Math.cos(a), cy + r * Math.sin(a)]);
  // Smooth star: a cosine wave on the radius, `pts` lobes, sharpness via power.
  const star = (cx, cy, ro, ri, pts, rot = 0) =>
    poly((a) => {
      const k = Math.pow(Math.abs(Math.cos(((a + rot) * pts) / 2)), 6);
      const r = ri + (ro - ri) * k;
      return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
    });
  // Soft "flower" blob, the Wrapped sticker shape.
  const flower = (cx, cy, r, lobes, amp, rot = 0) =>
    poly((a) => {
      const rr = r * (1 + amp * Math.cos(lobes * (a + rot)));
      return [cx + rr * Math.cos(a), cy + rr * Math.sin(a)];
    });
  // Wobbly organic blob from three summed waves (fixed phases, so deterministic).
  const blob = (cx, cy, r, seed = 1) =>
    poly((a) => {
      const rr = r * (1 + 0.09 * Math.sin(3 * a + seed) + 0.06 * Math.sin(5 * a + seed * 2.1) + 0.04 * Math.cos(2 * a + seed * 0.7));
      return [cx + rr * Math.cos(a), cy + rr * Math.sin(a)];
    });
  // Rounded rectangle traced with the same 96 points (for blob -> card morphs).
  const roundRect = (x, y, w, h, r) => {
    const cx = x + w / 2, cy = y + h / 2;
    return poly((a) => {
      const dx = Math.cos(a), dy = Math.sin(a);
      // ray from centre to the rounded-rect edge
      const hw = w / 2 - r, hh = h / 2 - r;
      let lo = 0, hi = Math.max(w, h);
      for (let k = 0; k < 30; k++) {
        const m = (lo + hi) / 2, px = Math.abs(dx * m), py = Math.abs(dy * m);
        const qx = Math.max(px - hw, 0), qy = Math.max(py - hh, 0);
        const inside = px <= w / 2 && py <= h / 2 && Math.hypot(qx, qy) <= r;
        inside ? (lo = m) : (hi = m);
      }
      return [cx + dx * lo, cy + dy * lo];
    });
  };

  const fmt = (n) => Math.round(n).toLocaleString("en-AU");

  // Big-number sizing from character widths of Archivo Black (digits ~0.66em, comma ~0.3em).
  function fitSize(text, maxW, maxSize) {
    let em = 0;
    for (const ch of text) em += ch === "," ? 0.3 : ch === "." ? 0.3 : 0.68;
    return Math.min(maxSize, Math.floor(maxW / em));
  }

  // Counters are drawn from the timeline's own time, so a seek to any frame
  // shows the right number without relying on tween callbacks firing in order.
  function counters(tl, list) {
    const draw = () => {
      const t = tl.time();
      for (const c of list) {
        const p = Math.min(1, Math.max(0, (t - c.at) / c.dur));
        const e = 1 - Math.pow(1 - p, 4);
        c.el.textContent = (c.prefix || "") + fmt(c.target * e) + (c.suffix || "");
      }
    };
    tl.eventCallback("onUpdate", draw);
    draw();
    return draw;
  }

  // Scene entrances. Each finishes at t = 0.5 so the next scene owns the beat.
  // kind: blob | iris | stumps | card
  function entry(tl, R, kind, o = {}) {
    const stage = R.querySelector(".wr-stage");
    const bg = R.querySelector(".wr-bg");
    const content = R.querySelector(".wr-content");
    const ox = o.x ?? W / 2, oy = o.y ?? H / 2, colour = o.colour;
    if (kind === "blob") {
      const svg = R.querySelector(".wr-entry");
      const p = svg.querySelector("path");
      p.setAttribute("fill", colour);
      tl.set(bg, { opacity: 0 }, 0);
      tl.set(p, { attr: { d: star(ox, oy, 60, 26, 8) } }, 0);
      tl.to(p, { morphSVG: flower(ox, oy, 420, 5, 0.16), duration: 0.24, ease: "power2.in" }, 0);
      tl.to(p, { morphSVG: blob(ox, oy, 2400, 3), duration: 0.26, ease: "power3.in" }, 0.24);
      tl.set(bg, { opacity: 1 }, 0.5);
    } else if (kind === "iris") {
      tl.fromTo(stage, { clipPath: `circle(0px at ${ox}px ${oy}px)` },
        { clipPath: `circle(2300px at ${ox}px ${oy}px)`, duration: 0.5, ease: "power3.in" }, 0);
    } else if (kind === "stumps") {
      // six stumps shoot up from the crease and fill the frame: the logo's bars, as a wipe
      const bars = R.querySelectorAll(".wr-stump");
      bars.forEach((b) => (b.style.background = colour));
      tl.set(bg, { opacity: 0 }, 0);
      tl.fromTo(bars, { scaleY: 0 }, { scaleY: 1, duration: 0.34, ease: "power3.in", stagger: 0.03 }, 0);
      tl.set(bg, { opacity: 1 }, 0.5);
    } else if (kind === "card") {
      // a card in the middle of the frame grows past the edges and becomes the world
      tl.fromTo(stage, { clipPath: "inset(38% 22% 38% 22% round 64px)" },
        { clipPath: "inset(0% 0% 0% 0% round 0px)", duration: 0.5, ease: "power2.inOut" }, 0);
    }
    if (content) tl.fromTo(content, { opacity: 0 }, { opacity: 1, duration: 0.15, ease: "none" }, 0.38);
  }

  // Per-word blur-in for a headline: wrap words in spans once, then tween them.
  function words(el) {
    if (!el.dataset.split) {
      el.innerHTML = el.textContent.trim().split(/\s+/).map((w) => `<span class="w">${w}</span>`).join(" ");
      el.dataset.split = "1";
    }
    return el.querySelectorAll(".w");
  }
  function wordsIn(tl, el, at, gap = 0.07) {
    tl.fromTo(words(el), { opacity: 0, filter: "blur(8px)" },
      { opacity: 1, filter: "blur(0px)", duration: 0.16, ease: "power2.out", stagger: gap }, at);
  }
  function wordsOut(tl, el, at) {
    tl.to(words(el), { opacity: 0, filter: "blur(8px)", duration: 0.14, ease: "power2.in", stagger: 0.03 }, at);
  }

  // A deco shape that morphs to new outlines on chosen beats and turns slowly.
  function deco(tl, path, shapes, at, opts = {}) {
    tl.set(path, { attr: { d: shapes[0] } }, 0);
    shapes.slice(1).forEach((s, i) => tl.to(path, { morphSVG: s, duration: 0.45, ease: "back.out(1.4)" }, at[i]));
    if (opts.spin) tl.fromTo(path, { rotation: 0, svgOrigin: opts.origin }, { rotation: opts.spin, svgOrigin: opts.origin, duration: opts.dur, ease: "none" }, 0);
  }

  window.WR = { W, H, poly, circle, star, flower, blob, roundRect, fmt, fitSize, counters, entry, words, wordsIn, wordsOut, deco };
})();
