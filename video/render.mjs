#!/usr/bin/env node
// Render a timeline to MP4, one frame at a time: headless Chromium draws frame t, we screenshot it, ffmpeg encodes.
//
//   node render.mjs --timeline timelines/sample.json --out out/sample.mp4          # whole video, 30 fps
//   node render.mjs --timeline timelines/sample.json --out out/part.mp4 --from 8 --to 14
//   node render.mjs --timeline timelines/sample.json --still 12.5 --out out/frame.png
//
// Needs Chromium (CHROMIUM=/path, default /usr/bin/chromium) and ffmpeg on PATH. Nothing is downloaded.
import { spawn } from "node:child_process";
import { createReadStream, existsSync, mkdirSync, statSync, writeFileSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const args = Object.fromEntries(
  process.argv.slice(2).reduce((acc, a, i, all) => (a.startsWith("--") ? [...acc, [a.slice(2), all[i + 1] && !all[i + 1].startsWith("--") ? all[i + 1] : true]] : acc), []),
);
if (!args.timeline) {
  console.error("usage: node render.mjs --timeline timelines/x.json --out out.mp4 [--fps 30] [--from s] [--to s] [--still s] [--crf 18]");
  process.exit(2);
}
const fps = Number(args.fps || 30);
const out = path.resolve(args.out || (args.still !== undefined ? "frame.png" : "out.mp4"));
mkdirSync(path.dirname(out), { recursive: true });
const tlAbs = path.resolve(args.timeline);
const tlRel = path.relative(ROOT, tlAbs).split(path.sep).join("/");
if (tlRel.startsWith("..")) { console.error("the timeline (and the casts it uses) must live under video/"); process.exit(2); }

// A tiny static server for video/, so fetch() works and nothing is loaded from the network.
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".json": "application/json",
  ".cast": "text/plain", ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".png": "image/png", ".svg": "image/svg+xml", ".jsonl": "text/plain" };
const server = http.createServer((req, res) => {
  const p = path.join(ROOT, decodeURIComponent(new URL(req.url, "http://x").pathname));
  if (!p.startsWith(ROOT) || !existsSync(p) || !statSync(p).isFile()) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { "Content-Type": TYPES[path.extname(p)] || "application/octet-stream" });
  createReadStream(p).pipe(res);
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}`;

const browser = await puppeteer.launch({
  executablePath: process.env.CHROMIUM || "/usr/bin/chromium",
  headless: true,
  args: ["--force-device-scale-factor=1", "--hide-scrollbars", "--font-render-hinting=none", "--disable-lcd-text",
    "--allow-file-access-from-files", "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
    // GPU raster through Vulkan is ~3x faster to capture than software raster; Chromium falls back on its own
    // when there is no GPU. CHROME_FLAGS replaces these (CHROME_FLAGS="" for plain software rendering).
    ...(process.env.CHROME_FLAGS ?? "--enable-gpu --use-angle=vulkan --enable-features=Vulkan").split(" ").filter(Boolean)],
  defaultViewport: { width: 1920, height: 1080, deviceScaleFactor: 1 },
});
let ffmpeg;
try {
  const page = await browser.newPage();
  page.on("console", (m) => { if (m.type() === "error" || m.type() === "warn") console.error("[page]", m.text()); });
  page.on("pageerror", (e) => console.error("[page error]", e.message));
  await page.goto(`${base}/composition/index.html?timeline=/${tlRel}`, { waitUntil: "load" });
  await page.waitForFunction("window.ready || window.loadError", { timeout: 60000 });
  const err = await page.evaluate("window.loadError");
  if (err) throw new Error(err);
  const duration = await page.evaluate("window.timelineDuration");
  const cdp = await page.createCDPSession();

  if (args.still !== undefined) {
    const t = Number(args.still);
    // play up to t at a coarse step so terminal output and camera state build up the way they would in the video
    for (let s = 0; s < t; s += 0.5) await page.evaluate((x) => window.renderFrame(x), s);
    await page.evaluate((x) => window.renderFrame(x), t);
    writeFileSync(out, await page.screenshot({ type: "png" }));
    console.log(`still at ${t}s -> ${out}`);
  } else {
    const from = Number(args.from || 0), to = Math.min(Number(args.to || duration), duration);
    const frames = Math.round((to - from) * fps);
    ffmpeg = spawn("ffmpeg", ["-v", "error", "-y", "-f", "image2pipe", "-framerate", String(fps), "-c:v", "mjpeg", "-i", "-",
      "-vf", "scale=in_range=full:out_range=tv,format=yuv420p", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-color_range", "tv", "-crf", String(args.crf || 18), "-preset", args.preset || "medium",
      "-movflags", "+faststart", "-r", String(fps), out], { stdio: ["pipe", "inherit", "inherit"] });
    const done = new Promise((r, j) => ffmpeg.on("close", (c) => (c === 0 ? r() : j(new Error("ffmpeg exited " + c)))));
    // warm up: if starting mid-way, let terminals and cameras catch up first
    for (let s = 0; s < from; s += 0.5) await page.evaluate((x) => window.renderFrame(x), s);
    const t0 = Date.now();
    const spent = { draw: 0, shot: 0, encode: 0 };
    for (let i = 0; i < frames; i++) {
      const t = from + i / fps;
      let m = Date.now();
      await page.evaluate((x) => window.renderFrame(x), t);
      spent.draw += Date.now() - m; m = Date.now();
      const { data } = await cdp.send("Page.captureScreenshot", { format: "jpeg", quality: 95, optimizeForSpeed: true, fromSurface: true, captureBeyondViewport: false });
      const buf = Buffer.from(data, "base64");
      spent.shot += Date.now() - m; m = Date.now();
      if (!ffmpeg.stdin.write(buf)) await new Promise((r) => ffmpeg.stdin.once("drain", r));
      spent.encode += Date.now() - m;
      if (i % fps === 0 || i === frames - 1) {
        const el = (Date.now() - t0) / 1000, rate = (i + 1) / el;
        process.stdout.write(`\r  frame ${i + 1}/${frames}  t=${t.toFixed(1)}s  ${rate.toFixed(1)} fps  eta ${((frames - i - 1) / rate).toFixed(0)}s   `);
      }
    }
    ffmpeg.stdin.end();
    await done;
    if (args.profile) console.log(`\nper frame: draw ${(spent.draw / frames).toFixed(0)} ms, screenshot ${(spent.shot / frames).toFixed(0)} ms, encoder wait ${(spent.encode / frames).toFixed(0)} ms`);
    console.log(`\n${out}: ${frames} frames, ${((to - from)).toFixed(1)}s of video in ${((Date.now() - t0) / 1000).toFixed(0)}s`);
  }
} finally {
  await browser.close();
  server.close();
}
