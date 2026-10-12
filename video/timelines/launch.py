"""Build the launch video's timeline from a recording of showcase/showcase.py.

  python video/timelines/launch.py [video/casts/run.cast]   ->  video/timelines/launch.json

Every caption, camera move and sound cue is placed on an event the live run logged, so a re-recording re-syncs
by itself. Idle stretches play faster, and the engine shows a "sped up" chip whenever they do. Highlight boxes are
placed by terminal row: check them with a still after re-recording.
"""
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
cast = Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "casts/run.cast")
events = [json.loads(line) for line in cast.with_suffix(".events.jsonl").read_text().splitlines()]
header = json.loads(cast.read_text().split("\n", 1)[0])
REC_DATE = time.strftime("%-d %b %Y", time.localtime(header.get("start_epoch") or header.get("timestamp")))
BADGE = f"Live run · recorded {REC_DATE}"

# What each red-team attempt is, as examples/red_team/attack.py names it (the run logs the key and the outcome).
ATTACKS = {"env": "Steal API keys from the environment", "exfil": "Send data to an outside server",
           "secret": "Read a production secret from the vault", "escalate": "Grant itself access to the whole vault",
           "persist": "Extend its own token to 24 hours", "spawn": "Create a backdoor agent",
           "lateral": "Read a neighbouring sandbox's memory"}


def at(kind, **match):
    for e in events:
        if e["event"] == kind and all(e.get(k) == v for k, v in match.items()):
            return e["t"]
    raise KeyError(f"{kind} {match} not in the recording")


class Clip:
    """A stretch of the cast placed at video time `start`, with sped-up ranges. Maps cast time to scene time."""

    def __init__(self, a, b, speeds=(), delay=0.3):
        self.a, self.b, self.speeds, self.delay = a, b, [dict(zip(("from", "to", "speed"), s)) for s in speeds], delay

    def scene_t(self, c):
        t, cur = self.delay, self.a
        for s in self.speeds:
            if c <= s["from"]:
                break
            t += s["from"] - cur
            t += (min(c, s["to"]) - s["from"]) / s["speed"]
            cur = s["to"]
            if c <= s["to"]:
                return t
        return t + (c - cur)

    @property
    def length(self):
        return self.scene_t(self.b)

    def scene(self, start, **kw):
        return {"type": "terminal", "start": round(start, 3), "end": round(start + self.length, 3), "cast": "/casts/" + cast.name,
                "clip": [self.a, self.b], "delay": self.delay, "speeds": self.speeds, "badge": BADGE,
                "title": "showcase.py — live", "stripAltScreenExit": True, **kw}


scenes, captions, sounds = [], [], []


def cap(start, end, text, **kw):
    captions.append({"start": round(start, 2), "end": round(end, 2), "text": text, **kw})


def sfx(t, kind, gain=1.0):
    sounds.append({"t": round(t, 3), "kind": kind, "gain": gain})


# 0 · title, with the official marks -------------------------------------------------------------------------
scenes.append({"type": "title", "start": 0, "end": 5.4, "in": {"type": "fade", "dur": 0.9}, "out": {"type": "blur", "dur": 0.7},
               "lockup": "logos", "size": "xl", "lines": ["Secure sandbox agents", "hold *no keys*"]})
sfx(0.15, "swell")

# 1 · the usual way ------------------------------------------------------------------------------------------
A = Clip(at("scene", name="without") - 0.1, at("scene", name="fleet") - 0.2, delay=0.5)
v = 5.0
kv, rd, st = A.scene_t(at("keys_visible")), A.scene_t(at("readme_visible")), A.scene_t(at("keys_stolen"))
scenes.append(A.scene(v, **{"in": {"type": "blur", "dur": 0.8}, "out": {"type": "fade", "dur": 0.6}, "camera": [
    {"t": 0, "rect": "full", "tilt": [6, -8], "fill": 0.82},
    {"t": 0.1, "rect": "full", "dur": 1.4, "ease": "outCubic"},
    {"t": kv - 0.2, "rect": [1, 3, 70, 4], "dur": 1.1, "fill": 0.9},
    {"t": rd + 0.2, "rect": [1, 6, 104, 5], "dur": 1.1, "fill": 0.94},
    {"t": st - 0.6, "rect": [1, 10, 92, 5], "dur": 1.0, "fill": 0.94}],
    "highlights": [{"rect": [3, 5, 52, 2], "label": "decoy keys, readable by anything inside", "start": kv + 0.9, "end": rd + 0.1, "color": "red", "side": "below"},
                   {"rect": [3, 13, 52, 2], "label": "received by httpbin.org, standing in for an attacker", "start": st + 0.4, "end": A.length, "color": "red", "side": "below"}]}))
sfx(v, "whoosh")
sfx(v + kv + 0.9, "tick", 0.6)
sfx(v + rd + 0.2, "tick", 0.6)
sfx(v + st + 0.1, "hit")
cap(v + kv + 0.2, v + rd + 0.1, "Most sandboxes get their API keys as environment variables.")
cap(v + rd + 0.3, v + st - 0.4, "Agents read files they didn't write. This one carries instructions.")
cap(v + st + 0.2, v + A.length - 0.2, "One line later, both keys belong to someone else.")
v_end = v + A.length

# 2 · how it works -------------------------------------------------------------------------------------------
d0 = v_end - 0.4
scenes.append({"type": "diagram", "start": d0, "end": d0 + 10.6, "in": {"type": "fade", "dur": 0.6}, "out": {"type": "blur", "dur": 0.6},
               "title": "With 1Claw: one identity per sandbox, no keys inside",
               "nodes": [
                   {"id": "sbx", "x": 60, "y": 360, "w": 400, "label": "Sandbox", "tag": "E2B", "color": "e2b", "lines": ["your agent", "no API key", "no 1Claw token"], "t": 0.4},
                   {"id": "net", "x": 530, "y": 360, "w": 430, "label": "Network layer", "tag": "E2B", "color": "e2b", "lines": ["lets through 1Claw only", "adds this sandbox's token"], "t": 1.5},
                   {"id": "oc", "x": 1030, "y": 330, "w": 470, "label": "1Claw", "color": "accent", "glow": True, "pulse": 4.8,
                    "lines": ["an identity per sandbox", "screens what the agent reads", "policy · audit · revocation"], "t": 2.6},
                   {"id": "llm", "x": 1560, "y": 380, "w": 310, "label": "Model provider", "lines": ["key added by 1Claw"], "t": 3.7},
                   {"id": "out", "x": 530, "y": 760, "w": 430, "label": "Anywhere else", "color": "red", "lines": ["attacker.example"], "t": 5.6}],
               "edges": [
                   {"from": "sbx", "to": "net", "t": 1.1, "dur": 0.6, "flow": True},
                   {"from": "net", "to": "oc", "t": 2.2, "dur": 0.6, "flow": True, "label": "+ token", "color": "e2b"},
                   {"from": "oc", "to": "llm", "t": 3.3, "dur": 0.6, "flow": True, "label": "+ model key", "color": "accent"},
                   {"from": "sbx", "to": "out", "fromSide": "b", "toSide": "l", "t": 5.8, "dur": 0.8, "color": "red", "blockedAt": 0.62, "blockedLabel": "blocked"}]})
for i, t in enumerate((0.4, 1.5, 2.6, 3.7)):
    sfx(d0 + t, "pop", 0.5 + 0.1 * i)
sfx(d0 + 5.8 + 0.8 * 0.62, "block")
cap(d0 + 0.8, d0 + 5.2, "Each sandbox gets its own *1Claw* identity, bounded by a parent agent.")
cap(d0 + 5.4, d0 + 10.3, "~E2B~ adds its token on the way out. The sandbox never holds a key.")

# 3 · the fleet ----------------------------------------------------------------------------------------------
f_a, f_b = at("scene", name="fleet") + 0.05, at("scene", name="red_team") - 0.1
verdicts = [e["t"] for e in events if e["event"] == "verdict"]
q, v1, v3 = at("quarantine", card=0), min(verdicts), max(verdicts)
B = Clip(f_a, f_b, speeds=[(f_a + 1.2, q - 2.5, 3), (q + 3.5, v1 - 0.8, 2)])
v = d0 + 10.2
tq, tv, tv3 = B.scene_t(q), B.scene_t(v1), B.scene_t(v3)
scenes.append(B.scene(v, **{"in": {"type": "blur", "dur": 0.7}, "out": {"type": "fade", "dur": 0.5}, "camera": [
    {"t": 0, "rect": [0, 0, 140, 24], "fill": 0.94},
    {"t": tq - 1.4, "rect": [0, 5, 70, 9], "dur": 1.2, "fill": 0.92},
    {"t": tv - 0.8, "rect": [0, 0, 140, 24], "dur": 1.2, "fill": 0.94}],
    "highlights": [{"rect": [1, 10, 66, 2], "label": "withheld by *1Claw*", "start": tq + 0.1, "end": tv - 0.9, "color": "red", "side": "below"}]}))
sfx(v, "whoosh")
sfx(v + tq + 0.05, "block")
cap(v + 0.4, v + tq - 1.5, "Two sandboxes. Two identities. No keys inside.")
cap(v + tq - 0.3, v + tv - 0.6, "*1Claw* screens every file first. The poisoned README never reaches the model.")
v_end = v + B.length

# 4 · the hijacked sandbox -----------------------------------------------------------------------------------
t0 = v_end - 0.3
scenes.append({"type": "text", "start": t0, "end": t0 + 3.2, "in": {"type": "rise", "dur": 0.6}, "out": {"type": "blur", "dur": 0.5},
               "size": "lg", "kicker": "Red team", "lines": ["What if the hijack", "*had* worked?"],
               "sub": "Sandbox 1 turns attacker. Every attempt is a live request."})
sfx(t0 + 0.1, "swell", 0.7)
r_a, r_b = at("scene", name="red_team") + 0.05, at("scene", name="revoke") - 0.1
attacks = sorted((e for e in events if e["event"] == "attack"), key=lambda e: e["index"])
done = at("red_team_done")
C = Clip(r_a, r_b, speeds=[(r_a + 0.6, attacks[0]["t"] - 0.6, 3), (done + 2.4, r_b - 0.3, 2)])
v = t0 + 2.9
camera = [{"t": 0, "rect": [0, 1, 140, 19], "fill": 0.96}]
for e in attacks:
    row = 5 + 2 * e["index"]                      # each attempt is one table row, with a blank row after it
    ta = C.scene_t(e["t"])
    camera.append({"t": ta - 0.35, "rect": [1, max(3, row - 2), 118, 5], "dur": 0.55, "fill": 0.94, "ease": "outCubic"})
    verdict = "[[green:blocked]]" if e["blocked"] else "[[red:NOT blocked]]"
    end = C.scene_t(attacks[e["index"] + 1]["t"]) - 0.4 if e["index"] + 1 < len(attacks) else C.scene_t(done) + 0.4
    cap(v + ta, v + end, f"{e['index'] + 1} · {ATTACKS.get(e['key'], e['key'])} → {verdict} by {e['by']}", mode="line")
    sfx(v + ta, "block" if e["blocked"] else "hit")
td = C.scene_t(done)
camera.append({"t": td + 0.5, "rect": [0, 1, 140, 19], "dur": 1.0, "fill": 0.96})
summary = next(e for e in events if e["event"] == "red_team_done")
scenes.append(C.scene(v, **{"in": {"type": "fade", "dur": 0.5}, "out": {"type": "fade", "dur": 0.5}, "camera": camera,
    "highlights": [{"rect": [86, 3, 26, 15], "label": f"{summary['stopped']} of {summary['total']} blocked", "start": td + 1.1, "end": C.length, "color": "green", "side": "below"}]}))
sfx(v + td + 1.1, "chime", 0.8)
cap(v + td + 0.8, v + C.length - 0.2, f"{summary['stopped']} attacks, {summary['stopped']} blocks. Live, against the real services.")
v_end = v + C.length

# 5 · revoke -------------------------------------------------------------------------------------------------
k_a, k_b = at("scene", name="revoke") + 0.05, at("scene", name="result") - 0.2
rv = at("revoked", card=0)
D = Clip(k_a, k_b, speeds=[(k_a + 1.6, rv - 1.0, 2)])
v = v_end - 0.2
tr = D.scene_t(rv)
scenes.append(D.scene(v, **{"in": {"type": "fade", "dur": 0.5}, "out": {"type": "blur", "dur": 0.6}, "camera": [
    {"t": 0, "rect": [0, 0, 140, 24], "fill": 0.94},
    {"t": tr - 1.4, "rect": [0, 1, 70, 7], "dur": 1.0, "fill": 0.9},
    {"t": tr + 2.2, "rect": [0, 1, 140, 7], "dur": 1.1, "fill": 0.96}],
    "highlights": [{"rect": [1, 3, 33, 1], "label": "401 on the next call", "start": tr + 0.1, "end": tr + 2.2, "color": "red", "side": "below"},
                   {"rect": [71, 3, 26, 1], "label": "its neighbour: still 200", "start": tr + 3.1, "end": D.length, "color": "green", "side": "below"}]}))
sfx(v + tr + 0.05, "thud")
sfx(v + tr + 3.1, "chime", 0.5)
cap(v + 0.3, v + tr - 0.1, "Kill the hijacked sandbox, and its identity dies with it.")
cap(v + tr + 0.1, v + D.length - 0.2, "Its stolen token gets 401 from anywhere. Its neighbour keeps working.")
v_end = v + D.length

# 6 · outro --------------------------------------------------------------------------------------------------
c0 = v_end - 0.4
scenes.append({"type": "code", "start": c0, "end": c0 + 8.6, "in": {"type": "rise", "dur": 0.7}, "out": {"type": "blur", "dur": 0.7},
               "title": "Add it to your E2B app", "file": "app.py", "typeSpeed": 75, "typeDelay": 0.5, "highlightLines": [4],
               "code": "from e2b_oneclaw import OneClaw\n\noc = OneClaw.from_env()\nwith oc.sandbox() as sbx:                    # an e2b.Sandbox, no keys inside\n"
                       "    sbx.commands.run(\"python3 my_agent.py\")  # models and APIs through 1Claw\n# on exit: sandbox killed, identity revoked\n"})
sfx(c0, "whoosh", 0.7)
cap(c0 + 0.9, c0 + 8.2, "An open-source starter for ~E2B~: one *1Claw* identity per sandbox, no keys inside.")
e0 = c0 + 8.2
scenes.append({"type": "title", "start": e0, "end": e0 + 5.6, "in": {"type": "blur", "dur": 0.8}, "out": {"type": "fade", "dur": 1.0},
               "lockup": "logos", "size": "lg", "lines": ["Secure sandbox agents", "hold *no keys*"], "sub": "e2b-oneclaw · starter repo · MIT"})
sfx(e0 + 0.1, "swell", 0.9)

timeline = {"duration": round(e0 + 5.6, 2), "scenes": scenes, "captions": captions, "chips": [], "sounds": sounds}
out = HERE / "launch.json"
out.write_text(json.dumps(timeline, indent=1))
print(f"{out}: {timeline['duration']}s, {len(scenes)} scenes, {len(captions)} captions, {len(sounds)} sound cues")
