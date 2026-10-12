# Video engine

Makes the launch video from a **real terminal recording**. The recording is an asciicast. It plays back through
xterm.js inside an HTML composition, with camera moves, captions and diagrams around it. Headless Chromium draws
each frame and ffmpeg encodes them. Every moving value is a function of time, so a render always gives the same
video.

Needs Node 20+, ffmpeg, and Chromium at `/usr/bin/chromium` (or set `CHROMIUM=`). Nothing is downloaded.

```bash
cd video && npm install                       # @xterm/xterm, puppeteer-core, fonts (pinned)
```

## 1. Record

```bash
python video/record.py --cols 170 --rows 46 --out video/casts/run.cast -- .venv/bin/python showcase.py
```

- **What it records:** the command runs in a pseudo-terminal of that size (`TERM=xterm-256color`,
  `COLORTERM=truecolor`) and you see its output as it runs.
- **What it writes:** the cast header carries `start_epoch`, and the exit code is the last line (`[t, "x", "0"]`).
- **Events for timing:** the command gets `SHOWCASE_EVENTS=<path>`. Each JSON line it appends with an absolute
  `"at"` (epoch seconds) is saved, sorted, to `run.events.jsonl` with `"t"` = seconds into the recording. Use these
  to place camera moves and captions on what really happened.
- **Size:** 170 columns is a lot for 1080p, so full-window shots are small and the zooms make them readable.
  Fewer columns (e.g. 140) give a larger full shot.

## 2. Write a timeline (`timelines/*.json`)

```json
{ "duration": 120, "scenes": [ ... ], "captions": [ ... ], "chips": [ ... ] }
```

All times are seconds of video. Scenes are layered in array order, and overlapping two scenes cross-fades them.

**Every scene:** `type`, `start`, `end`, `in` / `out` = `{"type": "fade|blur|rise|zoom|cut", "dur": 0.6}`.

**Markup in any text:** `*accent*` is 1Claw red, `~E2B~` is orange, `` `code` `` is monospace, and
`[[green:text]]` colours text (also `red`, `yellow`, `blue`, `muted`).

| type | fields |
|---|---|
| `terminal` | `cast` (path under video/, e.g. `/casts/run.cast`), `clip` `[a, b]` (cast seconds), `delay` (hold the first frame), `speeds` `[{from, to, speed}]` (cast-seconds ranges; a "▶▶ 3× sped up" chip shows while one plays), `title`, `badge` (top-left chip, e.g. "Real run · recorded 12 Oct 2026"), `fontSize` (15), `lineHeight` (1.12), `stripAltScreenExit` (true: keep the last screen instead of the shell it returns to), `camera`, `highlights` |
| camera key | `t` (scene seconds), `rect` = `"full"` or `[col, row, w, h]` in cells, `dur` (1.2), `ease` (`inOutCubic`, `outCubic`, `outExpo`, `inOutQuint`, `linear`), `fill` (share of the frame the rect fills, 0.8 / 0.9 full), `tilt` `[x°, y°]`, `focusY` (0.45: where the rect centre sits vertically), `captionRoom` (px kept free at the bottom), `maxScale` (3.2). Zoom is interpolated in log space. |
| highlight | `rect` `[col, row, w, h]`, `start`, `end` (scene seconds), `label`, `color` (`accent`, `red`, `green`, `yellow`, `blue`, `e2b` or a CSS colour), `side` (`above`, `below`, `right`, `left`). The border and label stay the same size on screen at any zoom. |
| `title` / `text` | `lines` (array, animated word by word), `kicker`, `sub`, `lockup` (true: a text "1Claw × E2B" mark; `"logos"`: the official logos from `composition/brand/`, see `SOURCE.md` for their usage rules), `size` (`xl`, `lg`, `md`, `sm`), `align` (`center`, `left`), `delay` |
| `diagram` | `title`; `nodes` `[{id, x, y, w, h?, label, tag?, lines?, color?, glow?, pulse? (seconds), t (appear time)}]` in 1920×1080 px; `edges` `[{from, to, fromSide?, toSide? (r, l, t, b), curve? (px), t, dur, color?, label?, labelDy?, flow? (a dot travels along), dashed?, blockedAt? (0–1: the line stops there with a ✕), blockedLabel?, blockDx?, blockDy?}]` |
| `stats` | `title`, `items` `[{value (number or text), decimals?, prefix?, suffix?, label, color?, dur?}]`. Numbers count up. |
| `checklist` | `title`, `items` `[{text, detail?, by? ("1Claw", "E2B": a coloured tag), state ("ok" or "blocked"), t?, markDelay?}]` |
| `code` | `title`, `file`, `code`, `lang` (`python` or `sh`), `typeSpeed` (chars/s; 0 shows it all), `typeDelay`, `highlightLines` `[n]`, `width`, `fontSize`, `cursor` |

- **`captions`:** `[{start, end, text, mode: "words" | "line", pos: "bottom" | "top", wps}]`. The `words` mode
  reveals the caption word by word, at `wps` words per second (7 by default, finishing within the first 55%).
- **`chips`:** small labels on the stage, `[{start, end, text, pos: "tl" | "tr" | "bl" | "br", led?: "red"}]`.

`timelines/sample.json` uses every primitive. `samples/sample_live.py` and `casts/sample.cast` are its stand-in
recording.

## 3. Preview and render

```bash
cd video
node render.mjs --timeline timelines/sample.json --still 17 --out out/still.png        # one frame
node render.mjs --timeline timelines/sample.json --from 10 --to 20 --out out/part.mp4  # a range
node render.mjs --timeline timelines/sample.json --out out/sample.mp4                  # everything, 30 fps
```

- **Options:** `--fps 60`, `--crf 18`, `--preset slow`, and `--profile` (time per frame).
- **Speed:** on this machine a render runs at about 11 frames a second, so a 2-minute video takes about 5½ minutes.
- **GPU:** Chromium rasterises on the GPU through Vulkan. Set `CHROME_FLAGS=""` to force software rendering,
  which is about 3× slower.
- **Output:** H.264, yuv420p, `+faststart`.

## 4. Sound

```bash
python3 audio/fetch.py                     # once: the Mixkit music and effects listed in audio/assets.json
python3 sounds.py --timeline timelines/launch.json --video out/launch.mp4 --music deep-urban --out out/launch-sound.mp4
```

The timeline's `sounds` list (`[{t, kind, gain}]`, written by `timelines/launch.py` on the run's logged events)
places the effects; `sounds.py` maps each kind to a file and starts it early by its `sync` time, so the loudest
moment lands on the event. The music ducks a little under the effects. Music and effects are Mixkit assets under
Mixkit's free licences (`audio/assets.json`); they are downloaded, not committed. `--music none`,
`--music-level` and `--sfx-level` adjust the mix.

## The launch video, end to end

```bash
python video/record.py --cols 140 --rows 40 --out video/casts/run.cast -- .venv/bin/python showcase/showcase.py
python video/timelines/launch.py            # captions, camera and sound cues from the run's events
cd video && node render.mjs --timeline timelines/launch.json --out out/launch.mp4
python3 audio/fetch.py && python3 sounds.py --timeline timelines/launch.json --video out/launch.mp4 --music deep-urban --out out/launch-sound.mp4
```

Highlight boxes are placed by terminal row; after re-recording, check them with `--still`. If Chromium's GPU path
crashes mid-render ("Target closed"), render with `CHROME_FLAGS=""` (software, about 3× slower).

## Licences

The 1Claw and E2B logos in `composition/brand/` are the companies' trademarks, used unmodified under the
rules on their brand pages (see `composition/brand/SOURCE.md`). The JetBrains Mono files in `composition/fonts/` are subsets of JetBrains Mono Nerd Font (SIL OFL 1.1, see
`OFL.txt`). Inter comes from `@fontsource-variable/inter` (OFL).
