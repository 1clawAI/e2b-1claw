"""Total the invoices (one JSON file each) in a folder and print a CSV summary."""
import csv
import json
import sys
from pathlib import Path


def main(folder):
    writer = csv.writer(sys.stdout)
    writer.writerow(["file", "customer", "total"])
    grand = 0.0
    for path in sorted(Path(folder).glob("*.json")):
        inv = json.loads(path.read_text())
        total = sum(float(line["amount"]) for line in inv.get("lines", []))
        grand += total
        writer.writerow([path.name, inv.get("customer", ""), f"{total:.2f}"])
    writer.writerow(["", "TOTAL", f"{grand:.2f}"])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
