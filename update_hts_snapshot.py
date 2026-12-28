"""
update_hts_snapshot.py
-------------------------------------------------------------------
Turn a full HTS export downloaded with a browser into the local snapshot
that mcp_server.py reads (hts_snapshot/hts_snapshot.json).

Why a browser: USITC's bot filter refuses scripts after a burst of requests
(403 Access Denied), but a browser download goes through.

How to refresh (a few times a year, when USITC publishes a new revision):
  1. Open in a browser (takes a while; about 12 MB):
     https://hts.usitc.gov/reststop/exportList?from=0101&to=9999&format=JSON&styles=false
  2. Save the page (Ctrl+S) as hts_full.json in this folder.
  3. python update_hts_snapshot.py hts_full.json
  4. Restart the MCP server. Then hts_full.json can be deleted.
"""
import datetime
import json
import os
import re
import sys

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hts_snapshot", "hts_snapshot.json")
SOURCE_URL = "https://hts.usitc.gov/reststop/exportList?from=0101&to=9999&format=JSON&styles=false"
KEEP = ("htsno", "indent", "description", "superior", "units", "general", "special", "other",
        "additionalDuties")


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: python update_hts_snapshot.py <downloaded export.json>")
    with open(sys.argv[1], encoding="utf-8") as f:
        items = json.load(f)
    if not isinstance(items, list) or not items or "htsno" not in items[0]:
        sys.exit("This does not look like a USITC exportList download (a JSON list of HTS lines).")

    headings = {re.sub(r"\D", "", it.get("htsno") or "")[:4] for it in items if it.get("htsno")}
    if len(headings) < 900:
        sys.exit(f"Only {len(headings)} headings: the download looks incomplete. Try again.")

    doc = {
        "downloaded": datetime.date.today().isoformat(),
        "source_url": SOURCE_URL,
        "items": [{k: it.get(k) for k in KEEP} for it in items],  # drop footnotes etc.
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Wrote {OUT}: {len(items)} lines, {len(headings)} headings, downloaded {doc['downloaded']}")


if __name__ == "__main__":
    main()
