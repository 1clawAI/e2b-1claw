"""Report relative links in Markdown files that point at files that do not exist."""
import re
import sys
from pathlib import Path

LINK = re.compile(r"\[[^\]]*\]\(([^)#\s]+)")


def main(folder):
    missing = 0
    for md in sorted(Path(folder).rglob("*.md")):
        for target in LINK.findall(md.read_text()):
            if "://" in target or target.startswith("mailto:"):
                continue
            if not (md.parent / target).exists():
                print(f"{md}: broken link -> {target}")
                missing += 1
    sys.exit(1 if missing else 0)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
