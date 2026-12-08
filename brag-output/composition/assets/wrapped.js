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

  // ---- psychedelic backdrop -------------------------------------------------
  // A tunnel of eccentric rings: big tonal bands in the scene colour that close in
  // on an "eye" of rainbow rings, warped by a turbulence displacement so the bands
  // ripple like liquid. Everything moves from the timeline: the tunnel turns and
  // zooms, the warp swells and the rainbow cycles its hue.
  const hex = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
  const mix = (a, b, t) => "#" + hex(a).map((v, i) => Math.round(v + (hex(b)[i] - v) * t).toString(16).padStart(2, "0")).join("");
  const RAINBOW = ["#FF4F8B", "#FF9F45", "#FFE45C", "#55F2A0", "#38C6FF", "#6F6BFF", "#E25CFF"];
  const NS = "http://www.w3.org/2000/svg";

  function psy(tl, R, o) {
    const bg = R.querySelector(".wr-bg");
    const id = "psy-" + R.dataset.compositionId;
    const base = o.base, dark = !!o.dark, dur = o.dur || 8, seed = o.seed || 3;
    const fx = o.eye[0], fy = o.eye[1], cx = o.centre ? o.centre[0] : 540, cy = o.centre ? o.centre[1] : 760;
    const tint = o.tint || (dark ? "#000000" : "#FFFFFF"), t1 = o.t1 ?? (dark ? 0.28 : 0.16), t2 = o.t2 ?? (dark ? 0.45 : 0.3);
    const tones = [base, mix(base, tint, t1), mix(base, tint, t2), mix(base, tint, t1)];
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 1080 1920");
    svg.setAttribute("class", "psy");
    svg.innerHTML =
      `<defs><filter id="${id}-w" x="-10%" y="-10%" width="120%" height="120%" color-interpolation-filters="sRGB">` +
      `<feTurbulence type="fractalNoise" baseFrequency="0.0030 0.0042" numOctaves="2" seed="${seed}" result="n"/>` +
      `<feDisplacementMap in="SourceGraphic" in2="n" scale="110" xChannelSelector="R" yChannelSelector="G" result="d"/>` +
      `<feGaussianBlur in="d" stdDeviation="2.5"/></filter>` +
      `<filter id="${id}-h" color-interpolation-filters="sRGB"><feColorMatrix type="hueRotate" values="0"/></filter></defs>` +
      `<rect width="1080" height="1920" fill="${base}"/><g filter="url(#${id}-w)"><g class="tun"></g></g>`;
    const tun = svg.querySelector(".tun");
    const rings = 24, eyeFrom = 16, outer = 2300;
    const circles = [];
    let eyeG = null;
    for (let i = 0; i < rings; i++) {
      const t = i / (rings - 1);
      const r = outer * Math.pow(1 - t, 1.7) + 14;
      const k = Math.pow(t, 0.75);
      const c = document.createElementNS(NS, "circle");
      c.setAttribute("cx", (cx + (fx - cx) * k).toFixed(1));
      c.setAttribute("cy", (cy + (fy - cy) * k).toFixed(1));
      c.setAttribute("r", r.toFixed(1));
      if (i >= eyeFrom) {
        if (!eyeG) {
          eyeG = document.createElementNS(NS, "g");
          eyeG.setAttribute("filter", `url(#${id}-h)`);
          tun.appendChild(eyeG);
        }
        c.setAttribute("fill", RAINBOW[(i - eyeFrom) % RAINBOW.length]);
        eyeG.appendChild(c);
      } else {
        c.setAttribute("fill", tones[i % tones.length]);
        tun.appendChild(c);
      }
      circles.push({ c, k });
    }
    bg.style.background = base;
    bg.appendChild(svg);
    // the tunnel turns and pushes in; the eye drifts; the warp breathes; the rainbow cycles
    tl.fromTo(tun, { rotation: -10, scale: 1, svgOrigin: `${fx} ${fy}` }, { rotation: 14, scale: 1.16, svgOrigin: `${fx} ${fy}`, duration: dur, ease: "none" }, 0);
    const dx = o.drift ? o.drift[0] : -60, dy = o.drift ? o.drift[1] : -40;
    circles.forEach(({ c, k }) => {
      const x0 = +c.getAttribute("cx"), y0 = +c.getAttribute("cy");
      tl.fromTo(c, { attr: { cx: x0, cy: y0 } }, { attr: { cx: x0 + dx * k, cy: y0 + dy * k }, duration: dur, ease: "sine.inOut" }, 0);
    });
    const disp = svg.querySelector("feDisplacementMap"), turb = svg.querySelector("feTurbulence");
    tl.fromTo(disp, { attr: { scale: 70 } }, { attr: { scale: 170 }, duration: dur, ease: "sine.inOut" }, 0);
    tl.fromTo(turb, { attr: { baseFrequency: "0.0030 0.0042" } }, { attr: { baseFrequency: "0.0042 0.0030" }, duration: dur, ease: "sine.inOut" }, 0);
    tl.fromTo(svg.querySelector("feColorMatrix"), { attr: { values: 0 } }, { attr: { values: 300 }, duration: dur, ease: "none" }, 0);
  }

  window.WR = { W, H, poly, circle, star, flower, blob, roundRect, fmt, fitSize, counters, entry, words, wordsIn, wordsOut, deco, psy, mix };
})();
