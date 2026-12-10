#!/usr/bin/env python3
"""Write the compact JSON the web page loads (public/data/ker-catalogue.json).

Usage: python3 scripts/export_web.py data/ker.json REPO/public/data/ker-catalogue.json
"""
import json
import sys

KEEP = ["seq", "item_number_printed", "ker_number", "ker_suffix", "shelfmark", "shelfmark_notes", "city",
        "repository", "date", "centuries", "medieval_provenance", "title", "dimensions", "ker_description",
        "description_note", "date_parts", "index_crossrefs", "corrigenda", "links", "post_medieval_provenance", "gl_bibliography",
        "parker_bibliography", "other_text", "pdf_page_start", "pdf_page_end"]

src, dst = sys.argv[1], sys.argv[2]
doc = json.load(open(src, encoding="utf-8"))
out = []
for e in doc["entries"]:
    r = {k: e[k] for k in KEEP if e.get(k) not in (None, "", [], {})}
    r["seq"] = e["seq"]
    out.append(r)
meta = {k: doc["meta"][k] for k in ("source", "pdf_pages", "extraction", "derived_fields")}
with open(dst, "w", encoding="utf-8") as fh:
    json.dump({"meta": meta, "entries": out}, fh, ensure_ascii=False, separators=(",", ":"))
print(f"wrote {len(out)} entries to {dst}")
