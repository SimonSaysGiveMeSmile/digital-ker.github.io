#!/usr/bin/env python3
"""Spot-check parsed entries against an independent extraction of the PDF.

For N random entries (fixed seed) we re-extract the entry's pages with
`pdftotext` in *raw* (non-layout) mode -- a different text path from the
parser's `-layout` mode -- and compare field by field:

  * page:      the "Item Number: <printed>" line occurs on pdf_page_start
  * header:    Shelfmark / Date / Medieval provenance / Title values, read
               with a simple independent regex over the raw page text
               (value = text after the label up to the next known label)
  Whitespace is ignored by default (raw and layout modes space superscripts
  differently, e.g. "3r -13r" vs "3r-13r"); pass --strict to compare with
  single spaces instead.
  * desc:      first and last 60 characters of Ker's Description occur in the
               raw text of the entry's page range (whitespace-normalised)
  * links:     every URL the parser recorded occurs in the raw page text

An entry is "exactly right" only if every check passes.
Usage: python3 scripts/spot_check.py PDF data/ker.json [N] [SEED]
"""
import json
import random
import re
import subprocess
import sys

LABELS = ["Item Number", "Shelfmark", "Date", "Medieval provenance", "Provenance", "Title", "Dimensions",
          "Ker’s Description", "Ker's Description", "Ker’s description"]


def raw_pages(pdf, a, b):
    out = subprocess.run(["pdftotext", "-raw", "-enc", "UTF-8", "-f", str(a), "-l", str(b), pdf, "-"],
                         capture_output=True).stdout.decode("utf-8")
    return out


BIDI = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
STRICT = False  # set by --strict: compare with single spaces; default ignores whitespace entirely


def ws(s):
    s = BIDI.sub("", s or "")
    return re.sub(r"\s+", " ", s).strip() if STRICT else re.sub(r"\s+", "", s)


def label_value(text, label):
    lab = "|".join(re.escape(l) for l in LABELS)
    m = re.search(rf"(?m)^\s*{re.escape(label)}\s*:\s*(.*?)(?=^\s*(?:{lab})\b|\Z)", text, re.S)
    return ws(m.group(1)) if m else None


def main():
    global STRICT
    if "--strict" in sys.argv:
        STRICT = True
        sys.argv.remove("--strict")
    pdf, js = sys.argv[1], sys.argv[2]
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 15
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 1957
    entries = json.load(open(js, encoding="utf-8"))["entries"]
    sample = random.Random(seed).sample(entries, n)
    results = []
    for e in sorted(sample, key=lambda x: x["seq"]):
        first = raw_pages(pdf, e["pdf_page_start"], e["pdf_page_start"])
        alltxt = BIDI.sub("", raw_pages(pdf, e["pdf_page_start"], e["pdf_page_end"]))
        wall = ws(alltxt)
        checks = {}
        checks["page"] = bool(re.search(r"Item Number:\s*" + re.escape(e["item_number_printed"][:12]), first))
        # Only compare the first entry block on the start page.
        block = first.split("Item Number:")[1] if "Item Number:" in first else first
        block = "Item Number:" + block
        sm = label_value(block, "Shelfmark") or ""
        sm = re.sub(r"^\d+\*?\.\s*", "", sm)
        # The parser keeps shelfmark notes (e.g. former shelfmark) separately.
        expected_sm = ws(e["shelfmark"] + (" " + e["shelfmark_notes"] if e["shelfmark_notes"] else ""))
        sm = re.sub(r"^\d+\*?\.", "", ws(sm)) if not STRICT else sm
        checks["shelfmark"] = ws(sm) == expected_sm
        for lab, key in [("Date", "date"), ("Title", "title")]:
            v = label_value(block, lab)
            checks[key] = (v or "") == ws(e[key])
        v = label_value(block, "Medieval provenance")
        if v is None:
            v = label_value(block, "Provenance")
        checks["medieval_provenance"] = (v or "") == ws(e["medieval_provenance"])
        d = ws(e["ker_description"])
        checks["desc"] = bool(d) and d[:60] in wall and d[-60:] in wall
        # Ker's place-heading cross references are moved out of the description by the parser
        checks["desc"] = checks["desc"] or (bool(e.get("index_crossrefs")) and d[:60] in wall)
        checks["links"] = all(u in alltxt.replace("\n", "") for u in e["urls"])
        ok = all(checks.values())
        results.append({"seq": e["seq"], "item": e["item_number_printed"], "page": e["pdf_page_start"],
                        "ok": ok, "failed": [k for k, v in checks.items() if not v],
                        "debug": {"pdf_shelfmark": ws(sm), "parsed_shelfmark": expected_sm} if not checks["shelfmark"] else {}})
    good = sum(r["ok"] for r in results)
    print(json.dumps({"n": n, "seed": seed, "exactly_right": good, "results": results}, ensure_ascii=False,
                     indent=1))


if __name__ == "__main__":
    main()
