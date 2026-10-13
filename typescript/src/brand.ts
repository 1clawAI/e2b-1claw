/**
 * The 1Claw banner for the command-line tools: the official mark (https://1claw.co/brand-kit) in Unicode quadrant
 * blocks, in its own red and white, beside a block wordmark. The same art as the Python package.
 *
 * Colour is plain ANSI truecolor, and is left out when output is not a terminal or NO_COLOR is set.
 */

const RED: [number, number, number] = [223, 23, 26];
const WHITE: [number, number, number] = [255, 255, 255];
const DIM: [number, number, number] = [110, 118, 129];
const E2B: [number, number, number] = [255, 136, 0];

// r = red claw, w = white claw, . = empty. 40 x 20 pixels -> 20 columns x 10 rows.
const MARK = [
  "...........r................w...........",
  "........rrr..................www........",
  "......rrr......................www......",
  "....rrrr........................wwww....",
  "...rrrrr........................wwwww...",
  "..rrrrr..........................wwwww..",
  ".rrrrrr..........................wwwwww.",
  "rrrrrrr..........................wwwwwww",
  "rrrrrrrr........................wwwwwwww",
  "rrrrrrrrr......................wwwwwwwww",
  "rrrrrrrrr......................wwwwwwwww",
  "rrrrrrrrrrrrr..............wwwwwwwwwwwww",
  ".rrrrrrrrrrrrrr..........wwwwwwwwwwwwww.",
  ".rrrrrrrrrrrrrrr........wwwwwwwwwwwwwww.",
  "..rrrrrrr.rrrrrrr......wwwwwww.wwwwwww..",
  "...rrrrrr....rrrr......wwww....wwwwww...",
  "....rrrrrr.....rr......ww.....wwwwww....",
  "......rrrrrr...rr......ww...wwwwww......",
  "........rrrrr..............wwwww........",
  "............rr...........www............",
];

const WORDMARK = [
  " ██╗ ██████╗██╗      █████╗ ██╗    ██╗",
  "███║██╔════╝██║     ██╔══██╗██║    ██║",
  "╚██║██║     ██║     ███████║██║ █╗ ██║",
  " ██║██║     ██║     ██╔══██║██║███╗██║",
  " ██║╚██████╗███████╗██║  ██║╚███╔███╔╝",
  " ╚═╝ ╚═════╝╚══════╝╚═╝  ╚═╝ ╚══╝╚══╝ ",
];

// Bits are top-left, top-right, bottom-left, bottom-right.
const QUADRANT: Record<number, string> = {
  0b0000: " ", 0b1000: "▘", 0b0100: "▝", 0b0010: "▖", 0b0001: "▗", 0b1100: "▀", 0b0011: "▄", 0b1010: "▌",
  0b0101: "▐", 0b1001: "▚", 0b0110: "▞", 0b1110: "▛", 0b1101: "▜", 0b1011: "▙", 0b0111: "▟", 0b1111: "█",
};

export const colour = (enabled = Boolean(process.stdout.isTTY) && !process.env.NO_COLOR) => {
  const paint = (rgb: [number, number, number], bold = false) => (s: string) =>
    enabled ? `\x1b[${bold ? "1;" : ""}38;2;${rgb.join(";")}m${s}\x1b[0m` : s;
  return {
    red: paint(RED), white: paint(WHITE), whiteBold: paint(WHITE, true), dim: paint(DIM), e2b: paint(E2B, true),
    green: paint([63, 185, 80], true), redBold: paint([248, 81, 73], true), bold: (s: string) => (enabled ? `\x1b[1m${s}\x1b[0m` : s),
  };
};

/** The mark as 10 lines of 20 characters. */
export function markLines(c = colour()): string[] {
  const paint: Record<string, (s: string) => string> = { r: c.red, w: c.white };
  const lines: string[] = [];
  for (let y = 0; y < MARK.length; y += 2) {
    let line = "";
    for (let x = 0; x < MARK[0].length; x += 2) {
      const px = [MARK[y][x], MARK[y][x + 1], MARK[y + 1][x], MARK[y + 1][x + 1]];
      const inked = px.filter((ch) => ch !== ".");
      if (!inked.length) {
        line += " ";
        continue;
      }
      // A cell never mixes the two claws in practice; take the majority colour.
      const col = inked.filter((ch) => ch === "r").length >= inked.length / 2 ? "r" : "w";
      const bits = px.reduce((b, ch, i) => (ch === col ? b | (1 << (3 - i)) : b), 0);
      line += paint[col](QUADRANT[bits]);
    }
    lines.push(line);
  }
  return lines;
}

/** The full lockup when there is room (about 62 columns), a single line otherwise. */
export function banner(subtitle?: string, columns = process.stdout.columns ?? 80, c = colour()): string {
  const tagline = `${c.dim("for ")}${c.e2b("E2B")}${c.dim("  ·  ")}${c.white("sandboxed agents that hold no keys")}`;
  if (columns < 62) {
    return `\n${c.red("▐")}${c.white("▌")}  ${c.whiteBold("1Claw")}  ${c.dim("for ")}${c.e2b("E2B")}${subtitle ? `\n${c.dim(subtitle)}` : ""}\n`;
  }
  const word = WORDMARK.map((l) => [...l].map((ch) => (ch === "█" ? c.whiteBold(ch) : c.dim(ch))).join(""));
  // Wordmark and tagline sit beside the mark, vertically centred on it.
  const right = ["", "", ...word, tagline, subtitle ? c.dim(subtitle) : ""];
  const mark = markLines(c);
  const pad = " ".repeat(20);
  const lines = right.map((r, i) => `${mark[i] ?? pad}   ${r}`.trimEnd());
  return `\n${lines.join("\n")}\n`;
}
