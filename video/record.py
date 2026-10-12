#!/usr/bin/env python3
"""Record a command's terminal output as an asciicast v2 file, at a fixed window size. Standard library only.

  python video/record.py --cols 170 --rows 46 --out video/casts/run.cast -- .venv/bin/python showcase.py

The command runs in a pseudo-terminal (TERM=xterm-256color, COLORTERM=truecolor) and its output is also shown
in your terminal as it happens. The cast header carries `start_epoch`, the wall-clock second the recording
started, so other timestamps can be lined up with it.

Events: the command gets SHOWCASE_EVENTS=<path> and may append JSON lines with an absolute "at" (epoch seconds)
and anything else, e.g. {"at": 1791800000.12, "kind": "quarantined", "box": 1}. When the run ends they are
rewritten sorted, each with "t" = seconds since the recording started, so a timeline can place camera moves and
captions on what really happened. The exit code is the last cast line, as an "x" event ([t, "x", "0"]).
"""
import argparse
import codecs
import fcntl
import json
import os
import pty
import select
import struct
import sys
import termios
import time


def set_size(fd, cols, rows):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cols", type=int, default=170)
    ap.add_argument("--rows", type=int, default=46)
    ap.add_argument("--out", required=True, help="the .cast file to write")
    ap.add_argument("--events-out", help="where the command's events go (default: <out>.events.jsonl)")
    ap.add_argument("--title", default="")
    ap.add_argument("cmd", nargs=argparse.REMAINDER, help="-- the command to record")
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("give the command to record after --")
    events_path = os.path.abspath(a.events_out or a.out.removesuffix(".cast") + ".events.jsonl")
    open(events_path, "w").close()

    env = dict(os.environ, TERM="xterm-256color", COLORTERM="truecolor", SHOWCASE_EVENTS=events_path,
               COLUMNS=str(a.cols), LINES=str(a.rows))
    start = time.time()
    pid, fd = pty.fork()
    if pid == 0:  # the child: size its terminal before anything can ask for it
        set_size(sys.stdin.fileno(), a.cols, a.rows)
        try:
            os.execvpe(cmd[0], cmd, env)
        except OSError as e:
            sys.stderr.write(f"record.py: cannot run {cmd[0]}: {e}\n")
            os._exit(127)
    set_size(fd, a.cols, a.rows)

    decode = codecs.getincrementaldecoder("utf-8")("replace")
    out = sys.stdout.buffer
    with open(a.out, "w") as cast:
        cast.write(json.dumps({"version": 2, "width": a.cols, "height": a.rows, "timestamp": int(start),
                               "start_epoch": start, "title": a.title or " ".join(cmd),
                               "env": {"TERM": env["TERM"], "SHELL": os.environ.get("SHELL", "")}}) + "\n")
        while True:
            try:
                ready, _, _ = select.select([fd], [], [], 0.5)
            except InterruptedError:
                continue
            if not ready:
                if os.waitpid(pid, os.WNOHANG)[0]:
                    break
                continue
            try:
                data = os.read(fd, 65536)
            except OSError:  # EIO: the child closed its terminal
                break
            if not data:
                break
            out.write(data)
            out.flush()
            text = decode.decode(data)
            if text:
                cast.write(json.dumps([round(time.time() - start, 6), "o", text]) + "\n")
        tail = decode.decode(b"", final=True)
        if tail:
            cast.write(json.dumps([round(time.time() - start, 6), "o", tail]) + "\n")
        _, status = os.waitpid(pid, 0)
        code = os.waitstatus_to_exitcode(status)
        cast.write(json.dumps([round(time.time() - start, 6), "x", str(code)]) + "\n")

    events = []
    with open(events_path) as fh:
        lines = fh.readlines()
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and isinstance(e.get("at"), (int, float)):
            e["t"] = round(e["at"] - start, 3)
            events.append(e)
    with open(events_path, "w") as f:
        for e in sorted(events, key=lambda e: e["at"]):
            f.write(json.dumps(e) + "\n")
    sys.stderr.write(f"\nrecord.py: {a.out} ({time.time() - start:.1f}s, exit {code}), {len(events)} events -> {events_path}\n")
    sys.exit(code)


if __name__ == "__main__":
    main()
