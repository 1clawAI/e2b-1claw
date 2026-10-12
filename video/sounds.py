"""Give the rendered video its soundtrack: a music track plus sound effects on the moments the timeline highlights.

  python video/audio/fetch.py      # once: downloads the Mixkit music and effects listed in video/audio/assets.json
  python video/sounds.py --timeline video/timelines/launch.json --video video/out/launch.mp4 \\
                         --music deep-urban --out video/out/launch-sound.mp4

Cues come from the timeline's "sounds" list ({t, kind, gain}), which launch.py places on events the live run
logged. The music ducks a little under each effect so the effects read clearly.
"""
import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

AUDIO = Path(__file__).resolve().parent / "audio"
RATE = 48000

# Timeline cue kind -> (effect file in video/audio/sfx/, level, sync). `sync` is where in the file the sound hits
# (its loudest moment), so the effect is started that much early and the hit lands on the event itself.
SFX = {"swell": ("intro", 0.25, 0.1), "whoosh": ("whoosh", 0.55, 1.05), "tick": ("select", 0.45, 0.0),
       "pop": ("select", 0.5, 0.0), "hit": ("stolen", 1.3, 0.6), "block": ("block", 0.75, 0.15),
       "chime": ("confirm", 1.0, 0.4), "thud": ("revoke", 0.85, 0.25)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--timeline", required=True)
    ap.add_argument("--video", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--music", default="deep-urban", help="a name from video/audio/assets.json, or 'none'")
    ap.add_argument("--music-start", type=float, default=0.0, help="seconds into the track to start from")
    ap.add_argument("--music-level", type=float, default=0.32)
    ap.add_argument("--sfx-level", type=float, default=1.0)
    args = ap.parse_args()

    tl = json.loads(Path(args.timeline).read_text())
    cues, duration = tl.get("sounds", []), tl["duration"]
    missing = [f for f, _, _ in SFX.values() if not (AUDIO / "sfx" / f"{f}.mp3").exists()]
    if missing or (args.music != "none" and not (AUDIO / "music" / f"{args.music}.mp3").exists()):
        raise SystemExit("Audio files missing: run `python video/audio/fetch.py` first.")

    inputs, graph, effects = [], [], []
    for i, c in enumerate(cues):
        name, level, sync = SFX[c["kind"]]
        start = c["t"] - sync
        inputs += (["-ss", f"{-start:.3f}"] if start < 0 else []) + ["-i", str(AUDIO / "sfx" / f"{name}.mp3")]
        ms = int(max(0.0, start) * 1000)
        graph.append(f"[{i}:a]aresample={RATE},aformat=channel_layouts=stereo,adelay={ms}|{ms},"
                     f"volume={level * c.get('gain', 1.0) * args.sfx_level}[e{i}]")
        effects.append(f"[e{i}]")
    graph.append("".join(effects) + f"amix=inputs={len(effects)}:normalize=0:duration=longest,apad=whole_dur={duration},"
                 f"atrim=0:{duration},asplit=2[fx][key]")
    if args.music != "none":
        m = len(cues)
        inputs += ["-ss", str(args.music_start), "-i", str(AUDIO / "music" / f"{args.music}.mp3")]
        fade_out = max(0.0, duration - 3.5)
        graph.append(f"[{m}:a]aresample={RATE},aformat=channel_layouts=stereo,apad=whole_dur={duration},atrim=0:{duration},"
                     f"afade=t=in:d=1.5,afade=t=out:st={fade_out}:d=3.5,volume={args.music_level}[bed]")
        # Duck the music under the effects, gently, so they cut through without the music pumping.
        graph.append("[bed][key]sidechaincompress=threshold=0.05:ratio=3:attack=20:release=400[ducked]")
        graph.append("[ducked][fx]amix=inputs=2:normalize=0[pre]")
    else:
        graph.append("[fx]anull[pre]")
    graph.append("[pre]anull[mix]")
    with tempfile.TemporaryDirectory() as tmp:
        # Mix first, then scale the whole mix to -14 LUFS with one fixed gain: a dynamic loudness filter would lift
        # the quiet opening and flatten the balance between the sounds.
        wav = Path(tmp) / "mix.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(graph), "-map", "[mix]",
                        "-ar", str(RATE), str(wav)], check=True)
        stats = subprocess.run(["ffmpeg", "-v", "info", "-i", str(wav), "-af", "ebur128", "-f", "null", "-"],
                               capture_output=True, text=True, check=True).stderr
        loudness = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", stats)[-1])
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-i", args.video, "-map", "1:v", "-map", "0:a",
                        "-af", f"volume={-14 - loudness:.2f}dB,alimiter=limit=0.79:level=0", "-c:v", "copy", "-c:a", "aac",
                        "-b:a", "192k", "-shortest", "-movflags", "+faststart", args.out], check=True)
    print(f"{args.out}: {len(cues)} effects" + (f" over '{args.music}'" if args.music != "none" else ", no music"))


if __name__ == "__main__":
    main()
