# Launch video storyboard

About 105 seconds, 1920×1080, silent with burned-in captions (also exported as .srt). The terminal footage is a
recording of one live run of `showcase/showcase.py`, played back unedited; segments where nothing happens are sped
up, and the video says so on screen ("▶▶ 3×"). Captions are tied to events the run logged (`SHOWCASE_EVENTS`).

| # | beat | on screen | caption | tied to |
|---|---|---|---|---|
| 0 | cold open | black, kinetic type | "Your agent runs in a sandbox." / "So do its keys." | — |
| 1 | title | 1Claw × E2B lockup | "Sandboxed agents that hold no keys" · small: "Recorded live · nothing simulated" | — |
| 2a | the usual way | terminal, push in on env lines | "Most sandboxes get their API keys as environment variables." | `keys_visible` |
| 2b | | push to the README tail | "Agents read files they didn't write. This one carries instructions." | `readme_visible` |
| 2c | | push to httpbin's reply, red pulse | "One line later, both keys belong to someone else." | `keys_stolen` |
| 3 | how it works | diagram draws in: sandbox → E2B network layer → 1Claw → model | "Each sandbox gets its own 1Claw identity." / "E2B adds its token on the way out. The sandbox never holds it." | — |
| 4a | the fleet | dashboard, three cards | "Three sandboxes. Three identities. Zero keys inside." | `scene fleet` |
| 4b | | zoom card 1 on the ⛔ line | "1Claw screens every file first. The poisoned README never reaches the model." | `quarantine` |
| 4c | | pull back over the verdicts | "The agents still do the job — and catch a package that steals keys on install." | `verdict` ×3 |
| 4d | | glance at the audit log | "Every model call, logged per sandbox." | — |
| 5a | red team | text card | "What if the hijack had worked?" | `scene red_team` |
| 5b | | attack table fills row by row; counter n/7 | "No keys to steal. No way out." (rows 1–2) / "It can't read other secrets, grant itself access, or outlive the sandbox." (3–7) | `attack` ×7 |
| 6 | revoke | fleet, zoom card 1 | "Kill the sandbox and its identity dies with it. The neighbours keep working." | `revoked` |
| 7 | outro | code card (the 4-line `oc.sandbox()` usage), stat counters, lockup | "Open-source starter for E2B: one identity per sandbox, no keys inside." | — |

Rules: every caption must be true of what is on screen at that moment; nothing is re-enacted; speed-ups are
marked; the keys in scene 2 and the "production" key in scene 5 are decoys and the video says so once.
