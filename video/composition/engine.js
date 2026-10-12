// The video engine: a timeline of scenes on a 1920x1080 stage, drawn as a pure function of time.
// render.mjs calls window.renderFrame(t) for t = 0, 1/fps, 2/fps, ... and screenshots each result.
// See ../README.md for the timeline format.

const W = 1920, H = 1080;
const stage = document.getElementById("stage");

// --- maths ------------------------------------------------------------------------------------------------

const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const lerp = (a, b, p) => a + (b - a) * p;
const EASE = {
  linear: (p) => p,
  inOutCubic: (p) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2),
  outCubic: (p) => 1 - Math.pow(1 - p, 3),
  inCubic: (p) => p * p * p,
  outExpo: (p) => (p >= 1 ? 1 : 1 - Math.pow(2, -10 * p)),
  inOutQuint: (p) => (p < 0.5 ? 16 * p ** 5 : 1 - Math.pow(-2 * p + 2, 5) / 2),
  outBack: (p) => 1 + 2.2 * Math.pow(p - 1, 3) + 1.2 * Math.pow(p - 1, 2),
};
const ease = (name) => EASE[name] || EASE.inOutCubic;
/** progress of an animation that starts at t0 and lasts dur, eased */
const prog = (t, t0, dur, e = "outCubic") => ease(e)(clamp(dur > 0 ? (t - t0) / dur : t >= t0 ? 1 : 0));

function el(tag, cls, parent, html) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html !== undefined) e.innerHTML = html;
  if (parent) parent.appendChild(e);
  return e;
}

// --- markup: *1Claw accent*  ~E2B orange~  `code`  [[green:text]] ------------------------------------------

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** Split markup into runs of {text, cls}. */
function runs(src) {
  const out = [];
  const re = /\*([^*]+)\*|~([^~]+)~|`([^`]+)`|\[\[(\w+):([^\]]+)\]\]/g;
  let last = 0, m;
  while ((m = re.exec(src))) {
    if (m.index > last) out.push({ text: src.slice(last, m.index), cls: "" });
    if (m[1] !== undefined) out.push({ text: m[1], cls: "acc" });
    else if (m[2] !== undefined) out.push({ text: m[2], cls: "e2b" });
    else if (m[3] !== undefined) out.push({ text: m[3], cls: "mono" });
    else out.push({ text: m[5], cls: "c-" + m[4] });
    last = re.lastIndex;
  }
  if (last < src.length) out.push({ text: src.slice(last), cls: "" });
  return out;
}

const markup = (src) => runs(src).map((r) => (r.cls ? `<span class="${r.cls}">${esc(r.text)}</span>` : esc(r.text))).join("");

/** Markup split into word spans (spaces kept with the word before), for word-by-word animation. */
function words(src, parent) {
  const spans = [];
  for (const r of runs(src)) {
    for (const piece of r.text.split(/(?<=\s)/)) {
      if (!piece) continue;
      const s = el("span", "w" + (r.cls ? " " + r.cls : ""), parent);
      s.textContent = piece;
      spans.push(s);
    }
  }
  return spans;
}

// --- transitions in and out of a scene ---------------------------------------------------------------------

/** How visible a scene is at t, and the filter/transform its entrance/exit adds. */
function transition(t, sc) {
  const tin = sc.in || { type: "fade", dur: 0.6 }, tout = sc.out || { type: "fade", dur: 0.6 };
  if (t < sc.start || t > sc.end) return null;
  const pi = tin.dur ? clamp((t - sc.start) / tin.dur) : 1;
  const po = tout.dur ? clamp((sc.end - t) / tout.dur) : 1;
  let opacity = 1, blur = 0, scale = 1, dy = 0;
  for (const [type, raw, entering] of [[tin.type, pi, true], [tout.type, po, false]]) {
    if (raw >= 1 || type === "cut") continue;
    const p = entering ? EASE.outCubic(raw) : EASE.inOutCubic(raw);
    opacity *= p;
    if (type === "blur") { blur += (1 - p) * 22; scale *= lerp(entering ? 1.04 : 0.985, 1, p); }
    if (type === "rise") dy += (1 - p) * (entering ? 40 : -24);
    if (type === "zoom") scale *= lerp(entering ? 0.94 : 1.06, 1, p);
  }
  return { opacity, blur, scale, dy };
}

function applyTransition(node, tr) {
  if (!tr) { node.style.opacity = 0; node.style.visibility = "hidden"; return; }
  node.style.visibility = "visible";
  node.style.opacity = tr.opacity.toFixed(4);
  node.style.filter = tr.blur > 0.05 ? `blur(${tr.blur.toFixed(2)}px)` : "none";
  node.style.transform = tr.scale !== 1 || tr.dy ? `translateY(${tr.dy.toFixed(2)}px) scale(${tr.scale.toFixed(5)})` : "none";
}

// --- backdrop: drifting glows, a grid, grain ---------------------------------------------------------------

function makeBackdrop(opts = {}) {
  const b = el("div", "backdrop", stage);
  const ga = el("div", "glow a", b), gb = el("div", "glow b", b);
  const grid = el("div", "grid", b);
  const noise = el("canvas", "noise", b);
  noise.width = W / 2; noise.height = H / 2;
  noise.style.width = W + "px"; noise.style.height = H + "px";
  const ctx = noise.getContext("2d"), img = ctx.createImageData(noise.width, noise.height);
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < img.data.length; i += 4) { const v = rnd() * 255; img.data[i] = img.data[i + 1] = img.data[i + 2] = v; img.data[i + 3] = 255; }
  ctx.putImageData(img, 0, 0);
  el("div", "vignette", b);
  return (t) => {
    ga.style.transform = `translate(${-500 + 120 * Math.sin(t * 0.13)}px, ${-700 + 90 * Math.cos(t * 0.11)}px)`;
    gb.style.transform = `translate(${1100 + 140 * Math.cos(t * 0.09)}px, ${100 + 110 * Math.sin(t * 0.12)}px)`;
    grid.style.transform = `translate(${(t * 6) % 64}px, ${(t * 3) % 64}px)`;
    // grain: jump the canvas around on whole-pixel steps, 12 times a second, so it reads as film grain
    const k = Math.floor(t * 12);
    noise.style.transform = `translate(${((k * 37) % 23) - 11}px, ${((k * 53) % 19) - 9}px) scale(1.03)`;
    b.style.opacity = opts.opacity ?? 1;
  };
}

// --- terminal: a real asciicast played back through xterm.js -----------------------------------------------

const castCache = {};
async function loadCast(path) {
  if (castCache[path]) return castCache[path];
  const text = await (await fetch(path)).text();
  const lines = text.split("\n").filter(Boolean);
  const header = JSON.parse(lines[0]);
  const events = [];
  for (const line of lines.slice(1)) {
    const [t, type, data] = JSON.parse(line);
    if (type === "o") events.push([t, data]);
  }
  return (castCache[path] = { header, events, duration: events.length ? events[events.length - 1][0] : 0 });
}

/** Map scene-local video time to cast time, given cast-time speed segments. */
function timeMap(clip, speeds) {
  const [a, b] = clip;
  const cuts = new Set([a, b]);
  for (const s of speeds) { if (s.from > a && s.from < b) cuts.add(s.from); if (s.to > a && s.to < b) cuts.add(s.to); }
  const pts = [...cuts].sort((x, y) => x - y);
  const pieces = [];
  let v = 0;
  for (let i = 0; i < pts.length - 1; i++) {
    const c0 = pts[i], c1 = pts[i + 1];
    const seg = speeds.find((s) => c0 >= s.from && c1 <= s.to);
    const speed = seg ? seg.speed : 1;
    pieces.push({ c0, c1, v0: v, v1: v + (c1 - c0) / speed, speed });
    v += (c1 - c0) / speed;
  }
  return {
    length: v,
    at(vt) {
      if (vt <= 0) return { ct: a, speed: 1 };
      for (const p of pieces) if (vt <= p.v1) return { ct: p.c0 + (vt - p.v0) * p.speed, speed: p.speed };
      return { ct: b, speed: 1 };
    },
  };
}

const side = (h) => h.side || (h.below ? "below" : "above");

class TerminalScene {
  constructor(sc, root) {
    this.sc = sc;
    this.root = root;
  }

  async init() {
    const sc = this.sc;
    this.cast = await loadCast(sc.cast);
    const cols = this.cast.header.width, rows = this.cast.header.height;
    const strip = sc.stripAltScreenExit !== false;
    this.events = this.cast.events.map(([t, d]) => [t, strip ? d.replace(/\x1b\[\?1049l/g, "").replace(/\x1b\[\?25h/g, "") : d]);
    this.clip = sc.clip || [0, this.cast.duration];
    this.map = timeMap(this.clip, sc.speeds || []);

    this.tilt = el("div", "tilt", this.root);
    this.cam = el("div", "cam", this.tilt);
    this.win = el("div", "win", this.cam);
    const bar = el("div", "bar", this.win);
    for (const c of ["r", "y", "g"]) el("span", "dot " + c, bar);
    el("div", "title", bar, esc(sc.title || this.cast.header.title || ""));
    const body = el("div", "body", this.win);
    const host = el("div", "", body);
    this.term = new Terminal({
      cols, rows, fontFamily: "JBM, monospace", fontSize: sc.fontSize || 15, lineHeight: sc.lineHeight || 1.12,
      letterSpacing: 0, allowTransparency: true, cursorBlink: false, cursorStyle: "block", scrollback: 0,
      customGlyphs: true, rescaleOverlappingGlyphs: true, drawBoldTextInBrightColors: false, minimumContrastRatio: 1,
      theme: {
        background: "#0d1117", foreground: "#e6edf3", cursor: "#0d1117", cursorAccent: "#0d1117",
        black: "#484f58", red: "#ff7b72", green: "#3fb950", yellow: "#d29922", blue: "#58a6ff", magenta: "#bc8cff",
        cyan: "#39c5cf", white: "#b1bac4", brightBlack: "#6e7681", brightRed: "#ffa198", brightGreen: "#56d364",
        brightYellow: "#e3b341", brightBlue: "#79c0ff", brightMagenta: "#d2a8ff", brightCyan: "#56d4dd", brightWhite: "#ffffff",
      },
    });
    this.term.open(host);
    this.ptr = 0;
    this.lastCt = -1;
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));

    // geometry, in window pixels: where cell (0,0) is and how big a cell is
    const screen = host.querySelector(".xterm-screen");
    this.cellW = screen.offsetWidth / cols;
    this.cellH = screen.offsetHeight / rows;
    this.originX = body.offsetLeft + 20;     // .body padding-left
    this.originY = body.offsetTop + 16;      // .body padding-top
    this.winW = this.win.offsetWidth;
    this.winH = this.win.offsetHeight;

    this.highlights = (sc.highlights || []).map((h) => {
      const d = el("div", "hl " + side(h), this.win);
      const c = h.color ? `var(--${h.color}, ${h.color})` : "var(--accent)";
      d.style.borderColor = c;
      if (h.label) { d._chip = el("div", "chip", d, markup(h.label)); d._chip.style.background = c; }
      const r = this.cellRect(h.rect);
      Object.assign(d.style, { left: r.x - 6 + "px", top: r.y - 4 + "px", width: r.w + 12 + "px", height: r.h + 8 + "px" });
      d._h = h; d._c = c;
      return d;
    });
    this.badge = sc.badge ? el("div", "stage-chip", this.root, `<span class="led"></span>${markup(sc.badge)}`) : null;
    if (this.badge) Object.assign(this.badge.style, { left: "56px", top: "44px" });
    this.speedChip = el("div", "stage-chip speed", this.root, "");
    Object.assign(this.speedChip.style, { right: "56px", top: "44px", opacity: 0 });
    this.keys = (sc.camera && sc.camera.length ? sc.camera : [{ t: 0, rect: "full" }]).map((k) => ({ ...k, state: this.camState(k) }));
  }

  cellRect(rect) {
    if (rect === "full" || !rect) return { x: 0, y: 0, w: this.winW, h: this.winH };
    const [c, r, w, h] = rect;
    return { x: this.originX + c * this.cellW, y: this.originY + r * this.cellH, w: w * this.cellW, h: h * this.cellH };
  }

  /** a camera keyframe as {s, cx, cy, rx, ry}: scale, the window point at the frame's focus, tilt */
  camState(k) {
    const r = this.cellRect(k.rect);
    const fill = k.fill || (k.rect === "full" || !k.rect ? 0.9 : 0.8);
    const full = k.rect === "full" || !k.rect;
    const s = Math.min((W * fill) / r.w, ((H - (k.captionRoom ?? (full ? 60 : 150))) * fill) / r.h, k.maxScale || 3.2);
    const tilt = k.tilt || [0, 0];
    return { s, cx: r.x + r.w / 2, cy: r.y + r.h / 2, rx: tilt[0], ry: tilt[1], fy: k.focusY ?? (k.rect === "full" || !k.rect ? 0.5 : 0.45) };
  }

  camAt(lt) {
    let cur = { ...this.keys[0].state };
    for (const k of this.keys.slice(1)) {
      if (lt < k.t) break;
      const p = prog(lt, k.t, k.dur ?? 1.2, k.ease || "inOutCubic");
      const a = cur, b = k.state;
      cur = {
        s: Math.exp(lerp(Math.log(a.s), Math.log(b.s), p)),   // zoom in log space: steady perceived speed
        cx: lerp(a.cx, b.cx, p), cy: lerp(a.cy, b.cy, p), rx: lerp(a.rx, b.rx, p), ry: lerp(a.ry, b.ry, p), fy: lerp(a.fy, b.fy, p),
      };
    }
    return cur;
  }

  async update(t) {
    const lt = t - this.sc.start;
    const { ct, speed } = this.map.at(lt - (this.sc.delay || 0));
    if (ct < this.lastCt) { this.term.reset(); this.ptr = 0; }
    let chunk = "";
    while (this.ptr < this.events.length && this.events[this.ptr][0] <= ct) chunk += this.events[this.ptr++][1];
    this.lastCt = ct;
    const wrote = chunk ? new Promise((r) => this.term.write(chunk, r)) : null;

    const c = this.camAt(lt);
    const tx = W / 2 - c.s * c.cx, ty = H * c.fy - c.s * c.cy;
    this.cam.style.transform = `translate(${tx.toFixed(2)}px, ${ty.toFixed(2)}px) scale(${c.s.toFixed(5)})`;
    this.tilt.style.transform = c.rx || c.ry ? `rotateX(${c.rx.toFixed(3)}deg) rotateY(${c.ry.toFixed(3)}deg)` : "none";

    for (const d of this.highlights) {
      const h = d._h;
      const on = prog(lt, h.start, 0.35, "outBack"), off = 1 - prog(lt, h.end, 0.3, "inCubic");
      const v = lt < h.start ? 0 : Math.min(on, off);
      const pulse = 0.5 + 0.5 * Math.sin((lt - h.start) * 3.2);
      d.style.opacity = clamp(v).toFixed(3);
      d.style.transform = `scale(${lerp(1.06, 1, clamp(on)).toFixed(4)})`;
      // border, glow and label stay the same size on screen however far the camera zooms
      const k = 1 / c.s;
      d.style.borderWidth = (2.5 * k).toFixed(3) + "px";
      d.style.borderRadius = (10 * k).toFixed(3) + "px";
      d.style.boxShadow = `0 0 ${((18 + 16 * pulse) * k).toFixed(2)}px ${d._c}`;
      if (d._chip) {
        // scale(k) last, so the offsets below are in screen pixels
        const off = { above: "translate(0, -10px)", below: "translate(0, 10px)", right: "translate(14px, -50%)", left: "translate(-14px, -50%)" }[side(h)];
        d._chip.style.transform = `scale(${k.toFixed(5)}) ${off}`;
      }
      d.style.background = `color-mix(in srgb, ${d._c} ${(6 + 4 * pulse).toFixed(1)}%, transparent)`;
    }
    const fast = speed > 1.01;
    this.speedChip.innerHTML = fast ? `▶▶ ${Math.round(speed * 10) / 10}× &nbsp;<span style="color:var(--muted);font-family:var(--sans);font-weight:500">sped up</span>` : this.speedChip.innerHTML;
    this.speedChip.style.opacity = fast ? 1 : 0;
    return wrote;
  }
}

// --- title / text card ---------------------------------------------------------------------------------------

class CardScene {
  constructor(sc, root) { this.sc = sc; this.root = root; }
  async init() {
    const sc = this.sc;
    const card = el("div", `card ${sc.align || "center"} ${sc.size || "lg"}`, this.root);
    this.parts = [];
    if (sc.lockup === "logos") {
      // The official marks, unmodified (see brand/SOURCE.md). Decode before the first frame so none is caught half-drawn.
      const l = el("div", "lockup logos", card, `<img class="mark oc" src="brand/1claw-horizontal-on-dark.svg" alt="1Claw">` +
        `<span class="x">×</span><img class="mark e2b" src="brand/e2b-logotype-white.svg" alt="E2B">`);
      await Promise.all([...l.querySelectorAll("img")].map((img) => img.decode()));
      this.parts.push({ node: l, at: 0, kind: "block" });
    } else if (sc.lockup) {
      const l = el("div", "lockup", card, `<span class="acc">1Claw</span><span class="x">×</span><span class="e2b">E2B</span>`);
      this.parts.push({ node: l, at: 0, kind: "block" });
    }
    if (sc.kicker) this.parts.push({ node: el("div", "kicker", card, markup(sc.kicker)), at: 0.05, kind: "block" });
    const lines = el("div", "lines", card);
    let i = 0;
    for (const [li, line] of (sc.lines || []).entries()) {
      const ln = el("div", "line", lines);
      for (const w of words(line, ln)) this.parts.push({ node: w, at: 0.15 + li * 0.14 + (i++) * 0.045, kind: "word" });
    }
    if (sc.sub) this.parts.push({ node: el("div", "sub", card, markup(sc.sub)), at: 0.45 + (sc.lines || []).length * 0.14, kind: "block" });
  }
  update(t) {
    const lt = t - this.sc.start;
    for (const p of this.parts) {
      const q = prog(lt, p.at + (this.sc.delay || 0), p.kind === "word" ? 0.9 : 0.8, "outExpo");
      p.node.style.opacity = q.toFixed(3);
      if (p.kind === "word") {
        p.node.style.transform = `translateY(${((1 - q) * 0.45).toFixed(3)}em)`;
        p.node.style.filter = q < 0.99 ? `blur(${((1 - q) * 10).toFixed(2)}px)` : "none";
      } else {
        p.node.style.transform = `translateY(${((1 - q) * 18).toFixed(2)}px)`;
        p.node.style.letterSpacing = "";
      }
    }
    // a slow push-in over the whole card: life without movement for its own sake
    this.root.firstChild.style.transform = `scale(${(1 + 0.012 * clamp(lt / Math.max(1, this.sc.end - this.sc.start))).toFixed(5)})`;
  }
}

// --- diagram: nodes and arrows that draw themselves ----------------------------------------------------------

class DiagramScene {
  constructor(sc, root) { this.sc = sc; this.root = root; }
  async init() {
    const sc = this.sc;
    const wrap = el("div", "diagram", this.root);
    if (sc.title) {
      const tc = el("div", "card center sm", wrap);
      tc.style.justifyContent = "flex-start"; tc.style.paddingTop = "90px";
      this.title = el("div", "line", tc, markup(sc.title));
    }
    const svgNS = "http://www.w3.org/2000/svg";
    this.svg = document.createElementNS(svgNS, "svg");
    this.svg.setAttribute("width", W); this.svg.setAttribute("height", H);
    wrap.appendChild(this.svg);
    this.nodes = {};
    for (const n of sc.nodes || []) {
      const d = el("div", "node", wrap);
      const color = n.color ? `var(--${n.color}, ${n.color})` : "var(--line-2)";
      Object.assign(d.style, { left: n.x + "px", top: n.y + "px", width: n.w + "px", minHeight: (n.h || 0) + "px", borderColor: color });
      const tag = n.tag ? `<span class="tag" style="background:color-mix(in srgb, ${color} 18%, transparent);color:${color}">${esc(n.tag)}</span>` : "";
      el("div", "nt", d, markup(n.label) + tag);
      if (n.lines) el("div", "ns", d, n.lines.map((l) => `<div>${markup(l)}</div>`).join(""));
      if (n.glow) d.style.boxShadow = `0 0 60px -10px ${color}, 0 30px 80px -30px rgba(0,0,0,0.8)`;
      this.nodes[n.id] = { n, d };
    }
    await new Promise((r) => requestAnimationFrame(r));
    for (const k in this.nodes) { const o = this.nodes[k]; o.h = o.d.offsetHeight; }
    this.edges = (sc.edges || []).map((e) => this.makeEdge(e, svgNS, wrap));
  }

  anchor(id, side) {
    const { n, h } = this.nodes[id];
    const cx = n.x + n.w / 2, cy = n.y + h / 2;
    return { r: [n.x + n.w, cy], l: [n.x, cy], t: [cx, n.y], b: [cx, n.y + h], c: [cx, cy] }[side];
  }

  makeEdge(e, svgNS, wrap) {
    const A = this.nodes[e.from], B = this.nodes[e.to];
    const ac = [A.n.x + A.n.w / 2, A.n.y + A.h / 2], bc = [B.n.x + B.n.w / 2, B.n.y + B.h / 2];
    const horiz = Math.abs(bc[0] - ac[0]) > Math.abs(bc[1] - ac[1]);
    const fs = e.fromSide || (horiz ? (bc[0] > ac[0] ? "r" : "l") : (bc[1] > ac[1] ? "b" : "t"));
    const ts = e.toSide || (horiz ? (bc[0] > ac[0] ? "l" : "r") : (bc[1] > ac[1] ? "t" : "b"));
    const p0 = this.anchor(e.from, fs), p1 = this.anchor(e.to, ts);
    const gap = 10;
    const off = { r: [gap, 0], l: [-gap, 0], t: [0, -gap], b: [0, gap] };
    const s = [p0[0] + off[fs][0], p0[1] + off[fs][1]], f = [p1[0] + off[ts][0], p1[1] + off[ts][1]];
    let d;
    if (e.curve) {
      const k = e.curve;
      const c1 = fs === "r" || fs === "l" ? [s[0] + (fs === "r" ? k : -k), s[1]] : [s[0], s[1] + (fs === "b" ? k : -k)];
      const c2 = ts === "r" || ts === "l" ? [f[0] + (ts === "r" ? k : -k), f[1]] : [f[0], f[1] + (ts === "b" ? k : -k)];
      d = `M${s} C${c1} ${c2} ${f}`;
    } else d = `M${s} L${f}`;
    const color = e.color ? `var(--${e.color}, ${e.color})` : "var(--muted)";
    const path = document.createElementNS(svgNS, "path");
    path.setAttribute("d", d); path.setAttribute("fill", "none"); path.setAttribute("stroke-width", e.width || 2.5);
    path.setAttribute("stroke-linecap", "round");
    path.style.stroke = color;
    if (e.dashed) path.setAttribute("data-dashed", "1");
    this.svg.appendChild(path);
    const len = path.getTotalLength();
    const head = document.createElementNS(svgNS, "path");
    head.setAttribute("d", "M-12,-7 L0,0 L-12,7"); head.setAttribute("fill", "none"); head.setAttribute("stroke-width", e.width || 2.5);
    head.setAttribute("stroke-linecap", "round"); head.setAttribute("stroke-linejoin", "round"); head.style.stroke = color;
    this.svg.appendChild(head);
    const dot = document.createElementNS(svgNS, "circle");
    dot.setAttribute("r", 6); dot.style.fill = color; dot.style.filter = `drop-shadow(0 0 8px ${color})`;
    this.svg.appendChild(dot);
    const stopAt = e.blockedAt ?? 1;
    const mid = path.getPointAtLength(len * (e.blockedAt ?? 0.5));
    const chip = e.label ? el("div", "edge-chip", wrap, markup(e.label)) : null;
    if (chip) { Object.assign(chip.style, { left: mid.x + (e.labelDx || 0) + "px", top: mid.y + (e.labelDy ?? -30) + "px" }); if (e.labelColor) chip.style.borderColor = `var(--${e.labelColor})`; }
    const block = e.blockedAt !== undefined ? el("div", "edge-chip", wrap, markup(e.blockedLabel || "blocked")) : null;
    if (block) Object.assign(block.style, { left: mid.x + (e.blockDx ?? 0) + "px", top: mid.y + (e.blockDy ?? 40) + "px", borderColor: "var(--red)", color: "var(--red)" });
    const x = e.blockedAt !== undefined ? el("div", "blockx", wrap, "✕") : null;
    if (x) Object.assign(x.style, { left: mid.x + "px", top: mid.y + "px" });
    return { e, path, head, dot, len, chip, block, x, stopAt };
  }

  update(t) {
    const lt = t - this.sc.start;
    if (this.title) { const q = prog(lt, 0, 0.9, "outExpo"); this.title.style.opacity = q; this.title.style.transform = `translateY(${(1 - q) * 20}px)`; }
    for (const k in this.nodes) {
      const { n, d } = this.nodes[k];
      const q = prog(lt, n.t || 0, 0.8, "outExpo");
      d.style.opacity = q.toFixed(3);
      d.style.transform = `translateY(${((1 - q) * 16).toFixed(2)}px) scale(${lerp(0.97, 1, q).toFixed(4)})`;
      if (n.pulse) {
        const on = lt >= n.pulse;
        const ps = on ? 0.5 + 0.5 * Math.sin((lt - n.pulse) * 4) : 0;
        d.style.boxShadow = on ? `0 0 ${30 + 30 * ps}px -6px var(--${n.color || "accent"}), 0 30px 80px -30px rgba(0,0,0,0.8)` : "";
      }
    }
    for (const g of this.edges) {
      const e = g.e;
      const draw = prog(lt, e.t || 0, e.dur || 0.9, "inOutCubic") * g.stopAt;
      const shown = draw * g.len;
      const dash = g.path.hasAttribute("data-dashed") ? "8 10" : null;
      if (dash) {
        g.path.style.strokeDasharray = dash;
        g.path.style.clipPath = "none";
        g.path.style.opacity = draw > 0 ? 1 : 0;
        g.path.style.strokeDashoffset = (-lt * 30).toFixed(1);
        // reveal a dashed line by masking it with its own length
        g.path.setAttribute("pathLength", g.len);
        g.path.style.strokeDasharray = `${shown} ${g.len}`;
      } else {
        g.path.style.strokeDasharray = `${g.len} ${g.len}`;
        g.path.style.strokeDashoffset = (g.len - shown).toFixed(2);
      }
      const done = draw >= g.stopAt - 1e-4 && lt >= (e.t || 0);
      const tip = g.path.getPointAtLength(Math.max(0.01, shown));
      const pre = g.path.getPointAtLength(Math.max(0, shown - 2));
      const ang = (Math.atan2(tip.y - pre.y, tip.x - pre.x) * 180) / Math.PI;
      g.head.setAttribute("transform", `translate(${tip.x},${tip.y}) rotate(${ang})`);
      g.head.style.opacity = e.blockedAt !== undefined ? 0 : draw > 0.02 ? 1 : 0;
      if (g.chip) { const q = prog(lt, (e.t || 0) + (e.dur || 0.9) * 0.6, 0.5, "outBack"); g.chip.style.opacity = clamp(q); g.chip.style.transform = `translate(-50%,-50%) scale(${lerp(0.8, 1, clamp(q))})`; }
      if (g.block) { const q = prog(lt, (e.t || 0) + (e.dur || 0.9), 0.4, "outBack"); g.block.style.opacity = clamp(q); g.block.style.transform = `translate(-50%,-50%) scale(${lerp(0.7, 1, clamp(q))})`; }
      if (g.x) { const q = prog(lt, (e.t || 0) + (e.dur || 0.9) - 0.05, 0.45, "outBack"); g.x.style.opacity = clamp(q * 3); g.x.style.transform = `scale(${lerp(0.3, 1, q).toFixed(3)})`; }
      if (e.flow && done) {
        const per = e.flowPeriod || 1.6;
        const ph = (((lt - (e.t || 0) - (e.dur || 0.9)) % per) + per) % per / per;
        const p = g.path.getPointAtLength(ph * g.len * g.stopAt);
        g.dot.setAttribute("cx", p.x); g.dot.setAttribute("cy", p.y);
        g.dot.style.opacity = Math.sin(ph * Math.PI).toFixed(3);
      } else g.dot.style.opacity = 0;
    }
  }
}

// --- stats that count up --------------------------------------------------------------------------------------

class StatsScene {
  constructor(sc, root) { this.sc = sc; this.root = root; }
  async init() {
    const box = el("div", "stats", this.root);
    if (this.sc.title) this.title = el("div", "st-title", box, markup(this.sc.title));
    const row = el("div", "row", box);
    this.items = (this.sc.items || []).map((it, i) => {
      const s = el("div", "stat", row);
      const v = el("div", "v", s);
      if (it.color) v.style.color = `var(--${it.color}, ${it.color})`;
      el("div", "l", s, markup(it.label || ""));
      return { it, s, v, at: 0.25 + i * 0.16 };
    });
  }
  update(t) {
    const lt = t - this.sc.start;
    if (this.title) { const q = prog(lt, 0, 0.9, "outExpo"); this.title.style.opacity = q; this.title.style.transform = `translateY(${(1 - q) * 20}px)`; }
    for (const { it, s, v, at } of this.items) {
      const q = prog(lt, at, 0.7, "outExpo");
      s.style.opacity = q; s.style.transform = `translateY(${(1 - q) * 24}px)`;
      const c = prog(lt, at, it.dur || 1.5, "outCubic");
      const val = typeof it.value === "number" ? (it.value * c).toFixed(it.decimals || 0) : it.value;
      v.textContent = (it.prefix || "") + (typeof it.value === "number" ? Number(val).toLocaleString("en-US", { minimumFractionDigits: it.decimals || 0, maximumFractionDigits: it.decimals || 0 }) : val) + (it.suffix || "");
    }
  }
}

// --- checklist: attacks and what stopped them -----------------------------------------------------------------

class ChecklistScene {
  constructor(sc, root) { this.sc = sc; this.root = root; }
  async init() {
    const box = el("div", "checklist", this.root);
    if (this.sc.title) this.title = el("div", "cl-title", box, markup(this.sc.title));
    this.items = (this.sc.items || []).map((it, i) => {
      const r = el("div", "ci", box);
      const ic = el("div", "ic", r, "·");
      const txt = el("div", "ct", r, markup(it.text) + (it.detail ? `<div class="cd">${markup(it.detail)}</div>` : ""));
      const by = it.by ? el("div", "by", r, esc(it.by)) : null;
      if (by) { const c = it.by.toLowerCase().includes("e2b") ? "var(--e2b)" : "var(--accent)"; by.style.color = c; by.style.background = `color-mix(in srgb, ${c} 14%, transparent)`; }
      return { it, r, ic, by, at: it.t ?? 0.3 + i * 0.5 };
    });
  }
  update(t) {
    const lt = t - this.sc.start;
    if (this.title) { const q = prog(lt, 0, 0.9, "outExpo"); this.title.style.opacity = q; this.title.style.transform = `translateY(${(1 - q) * 20}px)`; }
    for (const { it, r, ic, by, at } of this.items) {
      const q = prog(lt, at, 0.7, "outExpo");
      r.style.opacity = q; r.style.transform = `translateX(${(1 - q) * -30}px)`;
      const mark = prog(lt, at + (it.markDelay ?? 0.45), 0.4, "outBack");
      const ok = (it.state || "ok") === "ok";
      if (lt >= at + (it.markDelay ?? 0.45)) {
        ic.textContent = ok ? "✓" : "✕";
        ic.style.background = ok ? "color-mix(in srgb, var(--green) 20%, transparent)" : "color-mix(in srgb, var(--red) 20%, transparent)";
        ic.style.color = ok ? "var(--green)" : "var(--red)";
        ic.style.transform = `scale(${lerp(0.6, 1, clamp(mark))})`;
        r.style.borderColor = ok ? "color-mix(in srgb, var(--green) 30%, transparent)" : "color-mix(in srgb, var(--red) 30%, transparent)";
      }
      if (by) by.style.opacity = clamp(mark);
    }
  }
}

// --- code card: the starter repo, typed in ---------------------------------------------------------------------

const PY_KW = new Set("from import as def return with if else elif for in while class try except finally raise async await lambda not and or is None True False pass yield".split(" "));

function highlightPy(src) {
  const re = /(#[^\n]*)|("""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|f?"[^"\n]*"?|f?'[^'\n]*'?)|(@\w+(?:\.\w+)*)|\b(\d+(?:\.\d+)?)\b|\b([A-Za-z_]\w*)\b(?=\s*\()|\b([A-Za-z_]\w*)\b/g;
  let out = "", last = 0, m;
  while ((m = re.exec(src))) {
    out += esc(src.slice(last, m.index));
    const [tok] = m;
    if (m[1]) out += `<span class="tok-c">${esc(tok)}</span>`;
    else if (m[2]) out += `<span class="tok-s">${esc(tok)}</span>`;
    else if (m[3]) out += `<span class="tok-d">${esc(tok)}</span>`;
    else if (m[4]) out += `<span class="tok-n">${esc(tok)}</span>`;
    else if (m[5]) out += PY_KW.has(tok) ? `<span class="tok-k">${tok}</span>` : `<span class="tok-f">${tok}</span>`;
    else out += PY_KW.has(tok) ? `<span class="tok-k">${tok}</span>` : esc(tok);
    last = re.lastIndex;
  }
  return out + esc(src.slice(last));
}

const highlightSh = (src) => esc(src).replace(/^(\$ )/gm, '<span class="tok-c">$1</span>').replace(/(#[^\n]*)/g, '<span class="tok-c">$1</span>');

class CodeScene {
  constructor(sc, root) { this.sc = sc; this.root = root; }
  async init() {
    const sc = this.sc;
    this.wrap = el("div", "", this.root);
    Object.assign(this.wrap.style, { position: "absolute", inset: 0, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: "40px" });
    if (sc.title) this.title = el("div", "card center sm", this.wrap, `<div class="line">${markup(sc.title)}</div>`), Object.assign(this.title.style, { position: "static", padding: 0 });
    this.win = el("div", "win codewin", this.wrap);
    Object.assign(this.win.style, { position: "relative", minWidth: (sc.width || 1180) + "px" });
    const bar = el("div", "bar", this.win);
    for (const c of ["r", "y", "g"]) el("span", "dot " + c, bar);
    el("div", "title", bar, esc(sc.file || ""));
    const body = el("div", "body", this.win);
    this.code = el("div", "code", body);
    if (sc.fontSize) this.code.style.fontSize = sc.fontSize + "px";
    this.src = sc.code || "";
    this.hl = (sc.lang || "python") === "python" ? highlightPy : highlightSh;
  }
  update(t) {
    const sc = this.sc, lt = t - sc.start;
    const q = prog(lt, 0, 0.9, "outExpo");
    this.win.style.opacity = q; this.win.style.transform = `translateY(${(1 - q) * 30}px)`;
    if (this.title) { this.title.style.opacity = prog(lt, 0, 0.8, "outExpo"); }
    const cps = sc.typeSpeed || 0;
    const n = cps ? Math.floor(clamp((lt - (sc.typeDelay ?? 0.5)) * cps, 0, this.src.length)) : this.src.length;
    const shown = this.src.slice(0, n);
    const typing = cps && n < this.src.length;
    const cursor = typing || Math.floor(lt * 1.8) % 2 === 0 ? '<span class="cursor"></span>' : "";
    let html = this.hl(shown);
    if (sc.highlightLines && !typing) {
      const hlp = prog(lt, (sc.typeDelay ?? 0.5) + (cps ? this.src.length / cps : 0) + 0.3, 0.5);
      html = html.split("\n").map((l, i) => (sc.highlightLines.includes(i + 1) && hlp > 0 ? `<span class="ln-hl" style="opacity:1">${l || " "}</span>` : l)).join("\n");
    }
    this.code.innerHTML = html + (sc.cursor === false ? "" : cursor);
  }
}

// --- captions ---------------------------------------------------------------------------------------------------

class Captions {
  constructor(list) {
    this.list = (list || []).map((c) => ({ ...c }));
    this.bottom = el("div", "captions", stage);
    this.top = el("div", "captions top", stage);
    for (const c of this.list) {
      c.node = el("div", "caption", c.pos === "top" ? this.top : this.bottom);
      c.words = c.mode === "line" ? null : words(c.text, c.node);
      if (c.mode === "line") c.node.innerHTML = markup(c.text);
      c.node.style.display = "none";
    }
  }
  update(t) {
    for (const c of this.list) {
      if (t < c.start - 0.01 || t > c.end) { c.node.style.display = "none"; continue; }
      c.node.style.display = "";
      const pin = prog(t, c.start, 0.35, "outCubic"), pout = 1 - prog(t, c.end - 0.3, 0.3, "inCubic");
      const v = Math.min(pin, pout);
      c.node.style.opacity = v.toFixed(3);
      c.node.style.transform = `translateY(${((1 - pin) * 14).toFixed(2)}px)`;
      if (c.words) {
        const span = Math.min((c.end - c.start) * 0.55, c.words.length / (c.wps || 7));
        c.words.forEach((w, i) => {
          const q = prog(t, c.start + (i / Math.max(1, c.words.length)) * span, 0.28, "outCubic");
          w.style.opacity = q.toFixed(3);
          w.style.transform = `translateY(${((1 - q) * 8).toFixed(2)}px)`;
          w.style.filter = q < 0.98 ? `blur(${((1 - q) * 4).toFixed(2)}px)` : "none";
        });
      }
    }
  }
}

// --- stage chips: chapter labels and the like --------------------------------------------------------------------

class Chips {
  constructor(list) {
    this.list = (list || []).map((c) => {
      const n = el("div", "stage-chip", stage, (c.led ? `<span class="led" style="background:var(--${c.led});box-shadow:0 0 12px var(--${c.led})"></span>` : "") + markup(c.text));
      const pos = { tl: { left: "56px", top: "44px" }, tr: { right: "56px", top: "44px" }, bl: { left: "56px", bottom: "48px" }, br: { right: "56px", bottom: "48px" } }[c.pos || "tl"];
      Object.assign(n.style, pos);
      return { ...c, n };
    });
  }
  update(t) {
    for (const c of this.list) {
      const v = t < c.start || t > c.end ? 0 : Math.min(prog(t, c.start, 0.4), 1 - prog(t, c.end - 0.35, 0.35));
      c.n.style.opacity = v.toFixed(3);
      c.n.style.transform = `translateY(${((1 - prog(t, c.start, 0.5, "outExpo")) * -10).toFixed(2)}px)`;
    }
  }
}

// --- the timeline -------------------------------------------------------------------------------------------------

const KINDS = { terminal: TerminalScene, title: CardScene, text: CardScene, diagram: DiagramScene, stats: StatsScene, checklist: ChecklistScene, code: CodeScene };
let scenes = [], captions, chips, backdrop, timeline;

async function loadTimeline(tl) {
  timeline = typeof tl === "string" ? await (await fetch(tl)).json() : tl;
  stage.innerHTML = "";
  backdrop = makeBackdrop(timeline.backdrop || {});
  await document.fonts.load('400 15px "JBM"'); await document.fonts.load('700 15px "JBM"');
  await document.fonts.load('italic 400 15px "JBM"'); await document.fonts.load('600 40px "InterV"');
  await document.fonts.ready;
  scenes = [];
  for (const sc of timeline.scenes) {
    const Kind = KINDS[sc.type];
    if (!Kind) throw new Error(`unknown scene type ${sc.type}`);
    const root = el("div", "scene", stage);
    root.style.visibility = "hidden";
    const s = new Kind(sc, root);
    await s.init();
    scenes.push({ sc, root, s });
  }
  chips = new Chips(timeline.chips);
  captions = new Captions(timeline.captions);
  window.timelineDuration = timeline.duration || Math.max(...timeline.scenes.map((s) => s.end));
  window.ready = true;
  return window.timelineDuration;
}

async function renderFrame(t) {
  backdrop(t);
  const waits = [];
  for (const { sc, root, s } of scenes) {
    const tr = transition(t, sc);
    applyTransition(root, tr);
    if (tr) { const w = s.update(t); if (w) waits.push(w); }
  }
  chips.update(t);
  captions.update(t);
  await Promise.all(waits);
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
}

window.loadTimeline = loadTimeline;
window.renderFrame = renderFrame;

const q = new URLSearchParams(location.search).get("timeline");
if (q) loadTimeline(q).catch((e) => { window.loadError = String(e && e.stack || e); console.error(e); });
