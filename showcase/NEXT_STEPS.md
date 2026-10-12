# Next steps for the launch video and starter repo

## Video (feedback on the 12 Oct 2026 cut) — done 12 Oct 2026, see `recordings/launch.mp4`

All five points below are in the current cut. Logos are the official SVGs from each brand page (`video/composition/brand/SOURCE.md`); sounds are synthesised in `video/sounds.py`.

1. **Headline.** Change the title to "*Secure* sandbox agents hold *no keys*" (or close to it), in
   `video/timelines/launch.py`, on both the opening title and the end card.
2. **Start on the 1Claw × E2B title.** Drop the cold open ("Your agent runs in a sandbox. / So do its keys.") so
   the video opens straight on the title slide.
3. **Real logos.** Replace the text "1Claw × E2B" lockup with the official 1Claw and E2B logos (SVG). Get them from
   each company's brand or press kit, or from Kevin, with permission to use them in the video. Add an `img`
   option to the engine's `lockup` (`video/composition/engine.js`) and keep the files under `video/composition/brand/`.
4. **Every action clearly visible.** Go through each beat at phone size:
   - zoom further in on each attack row as it lands, instead of holding the whole table;
   - hold longer on the moments that matter: keys stolen, README withheld, verdicts, each `403`, the `401`;
   - fewer and gentler speed-ups around those moments;
   - bigger type in the full-window shots: record at about 120 columns, or rely on zooms.
5. **Sound.** Add a soft music bed plus sound effects on the moments we highlight:
   - a hit when the keys are stolen;
   - a "blocked" tick for each attack row and for the withheld README;
   - a low thud for the revoke.
   Use royalty-free or self-made sounds, and keep a list of their licences. The engine renders silent frames, so
   add an audio track built from the same timeline events (for example `video/timelines/sounds.py` writing an
   ffmpeg filter graph that places each effect at its event time), then mux it into the MP4.

## Before anything goes public

- Send 1Claw the private report (ops@1claw.co). Cover:
  - the read-permission limit;
  - the Execution Intents echo;
  - `pii_policy: redact` not redacting;
  - vault-secret redaction leaking about 1 call in 10;
  - child-agent Shroud settings breaking model access.
- Then decide the repo URL (it goes in the end card), the copyright holder in `LICENSE`, and whether
  `video/casts/*.cast` stays in git (14 MB).
- Optional: run `e2b-oneclaw-setup` once with your real provider key. It was tested live with a placeholder key
  (everything but the model call), and the model path is tested with the existing parent.
