"""The 1Claw banner for the command-line tools: the mark in half-block characters, beside a block wordmark.

The mark is the official 1Claw mark (https://1claw.co/brand-kit), rasterised to 40 x 20 pixels and kept in its own two
colours; each character cell shows 2 x 2 of them as a Unicode quadrant character, which keeps the claws' curves. Colours degrade gracefully: rich falls back to 256 or
16 colours, and prints plain text when output is not a terminal or NO_COLOR is set.
"""
from __future__ import annotations

from rich.console import Console, Group
from rich.table import Table
from rich.text import Text

RED, WHITE, DIM, E2B = "#df171a", "#ffffff", "#6e7681", "#ff8800"

# r = red claw, w = white claw, . = empty. 40 x 20 pixels -> 20 columns x 10 rows (2 x 2 pixels per cell).
MARK = """\
...........r................w...........
........rrr..................www........
......rrr......................www......
....rrrr........................wwww....
...rrrrr........................wwwww...
..rrrrr..........................wwwww..
.rrrrrr..........................wwwwww.
rrrrrrr..........................wwwwwww
rrrrrrrr........................wwwwwwww
rrrrrrrrr......................wwwwwwwww
rrrrrrrrr......................wwwwwwwww
rrrrrrrrrrrrr..............wwwwwwwwwwwww
.rrrrrrrrrrrrrr..........wwwwwwwwwwwwww.
.rrrrrrrrrrrrrrr........wwwwwwwwwwwwwww.
..rrrrrrr.rrrrrrr......wwwwwww.wwwwwww..
...rrrrrr....rrrr......wwww....wwwwww...
....rrrrrr.....rr......ww.....wwwwww....
......rrrrrr...rr......ww...wwwwww......
........rrrrr..............wwwww........
............rr...........www............""".splitlines()

# "1CLAW" in a block face: the █ strokes are drawn bright, the box-drawing shadow dim.
WORDMARK = """\
 ██╗ ██████╗██╗      █████╗ ██╗    ██╗
███║██╔════╝██║     ██╔══██╗██║    ██║
╚██║██║     ██║     ███████║██║ █╗ ██║
 ██║██║     ██║     ██╔══██║██║███╗██║
 ██║╚██████╗███████╗██║  ██║╚███╔███╔╝
 ╚═╝ ╚═════╝╚══════╝╚═╝  ╚═╝ ╚══╝╚══╝ """.splitlines()

COLOUR = {"r": RED, "w": WHITE}


# Each character cell shows a 2x2 block of pixels, as one of the Unicode quadrant characters.
QUADRANT = {0b0000: " ", 0b1000: "▘", 0b0100: "▝", 0b0010: "▖", 0b0001: "▗", 0b1100: "▀", 0b0011: "▄", 0b1010: "▌",
            0b0101: "▐", 0b1001: "▚", 0b0110: "▞", 0b1110: "▛", 0b1101: "▜", 0b1011: "▙", 0b0111: "▟", 0b1111: "█"}


def mark() -> Text:
    out = Text()
    for y in range(0, len(MARK), 2):
        for x in range(0, len(MARK[0]), 2):
            px = (MARK[y][x], MARK[y][x + 1], MARK[y + 1][x], MARK[y + 1][x + 1])
            inked = [c for c in px if c != "."]
            if not inked:
                out.append(" ")
                continue
            colour = max(set(inked), key=inked.count)  # a cell never mixes the two claws in practice
            bits = sum(1 << (3 - i) for i, c in enumerate(px) if c == colour)
            out.append(QUADRANT[bits], style=COLOUR[colour])
        out.append("\n")
    out.rstrip()
    return out


def wordmark() -> Text:
    out = Text()
    for line in WORDMARK:
        for ch in line:
            out.append(ch, style=f"bold {WHITE}" if ch == "█" else DIM)
        out.append("\n")
    out.rstrip()
    return out


def tagline(subtitle: str | None = None) -> Text:
    t = Text.assemble(("for ", DIM), ("E2B", f"bold {E2B}"), ("  ·  ", DIM), ("sandboxed agents that hold no keys", WHITE))
    if subtitle:
        t.append(f"\n{subtitle}", style=DIM)
    return t


def banner(subtitle: str | None = None, width: int | None = None):
    """The full lockup when there is room (about 60 columns), a one-line version otherwise."""
    if (width or 80) < 60:
        line = Text.assemble(("▐", RED), ("▌", WHITE), ("  1Claw", f"bold {WHITE}"), ("  for ", DIM), ("E2B", f"bold {E2B}"))
        return Group(line, Text(subtitle, style=DIM)) if subtitle else line
    right = Group(Text(""), Text(""), wordmark(), tagline(subtitle))  # centred against the 10-row mark
    grid = Table.grid(padding=(0, 3))
    grid.add_column(vertical="top")
    grid.add_column(vertical="top")
    grid.add_row(mark(), right)
    return grid


def print_banner(console: Console | None = None, subtitle: str | None = None) -> None:
    console = console or Console()
    console.print()
    console.print(banner(subtitle, console.width), soft_wrap=False)
    console.print()
