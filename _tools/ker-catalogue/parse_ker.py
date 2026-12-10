#!/usr/bin/env python3
"""Parse the Digital Ker "Digitized Ker Catalogue" PDF into structured records.

The PDF (_pdfs/Digitized-Ker-Catalogue.pdf in digital-ker/digital-ker.github.io)
is born-digital text (embedded Times fonts), so no OCR is needed. We extract it
page-by-page with poppler's `pdftotext -layout` and split it into entries on the
"Item Number:" heading that begins every record.

Only fields that are actually printed in the PDF are emitted. Two facet helpers
(`city`, `repository`) and `centuries` are *derived* from the printed Shelfmark
and Date text by simple, documented string rules; they are marked as derived in
the output metadata and never replace the printed text.

Usage:
    python3 scripts/parse_ker.py PATH/TO/Digitized-Ker-Catalogue.pdf OUT_DIR

Writes OUT_DIR/ker.json, OUT_DIR/ker.csv and OUT_DIR/parse-issues.json.
Requires: poppler-utils (pdftotext) on PATH. Python standard library only.
"""
from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

# --------------------------------------------------------------------------
# Label vocabulary (taken from a frequency survey of the PDF's own labels)
# --------------------------------------------------------------------------
HEADER_FIELDS = {
    "Date": "date",
    "Medieval provenance": "medieval_provenance",
    "Title": "title",
    "Dimensions": "dimensions",
    "Provenance": "medieval_provenance",  # used by the revised entry for a second "140"
}
# Section headings: everything until the next heading belongs to the section.
SECTIONS = [
    (re.compile(r"^Ker[’']s [Dd]escription(?:\s*\([^)]*\))?:?\s*(.*)$"), "ker_description"),
    (re.compile(r"^Corrigenda:?\s*(.*)$"), "corrigenda"),
    (re.compile(r"^Catalogues and (?:Links|URLs):?\s*(.*)$"), "catalogues_and_links"),
    (re.compile(r"^Post-medieval Provenance:\s*(.*)$", re.I), "post_medieval_provenance"),
    (re.compile(r"^Gneuss and Lapidge Bibliography:?\s*(.*)$"), "gl_bibliography"),
    (re.compile(r"^Parker on the Web Bibliography:?\s*(.*)$"), "parker_bibliography"),
]
# "Label: value" lines inside "Catalogues and Links" that we lift into a dict.
LINK_LABEL = re.compile(
    r"^(Digital Rep(?:ository|ositories|\.)? URL|Digital rep\. URL|DigiPal|Gneuss and Lapidge|Scragg|ASMFF|CLA|"
    r"URL BL|Digital Bodleian URL|Parker on the Web URL|Manuscript link|Digital bibliography link|"
    r"LP link|URL|BnF URL|Digivatlib digital surrogate|Digivatlib bibliography link|Medieval Bodleian URL|"
    r"EM1060-1220)\s*:\s*(.*)$"
)
ITEM_RE = re.compile(r"^Item Number:\s*(.*)$")
NUM_RE = re.compile(r"^(\d+)\s*(\*?)")
SHELF_RE = re.compile(r"^Shelfmark:\s*(.*)$")
HEADER_RE = re.compile(r"^(Date|Medieval provenance|Provenance|Title|Dimensions)\s*:\s*(.*)$"
                       r"|^(Medieval provenance)\s+(\S.*)$")
# Ker's own place-heading cross references that survive inside some entries,
# e.g. "KØBENHAVN. See COPENHAGEN." / "KASSEL, LANDESBIBLIOTHEK, ANHANG 19. See no. 195."
INDEX_XREF = re.compile(r"^(?P<head>[^a-z]{3,}?)\.\s+See\s+(?P<target>.+?)\.?\s*$")
# Gneuss-Lapidge index cross-reference lines that sit between records,
# e.g. "Oxford, Bodleian Library, Hatton 48 (S.C. 4118), fol. 77: see no. 653"
XREF_RE = re.compile(r"^[A-Z][^:]{8,}:\s*see no\.?\s*\d+\*?(?:\.\s*\d+)?\s*$")
URL_RE = re.compile(r"https?://[^\s<>\]\)\"']+")


def extract_pages(pdf: Path) -> list[str]:
    out = subprocess.run(
        ["pdftotext", "-layout", "-enc", "UTF-8", str(pdf), "-"],
        check=True, capture_output=True,
    ).stdout.decode("utf-8")
    pages = out.split("\f")
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    return pages


BIDI = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def norm_ws(s: str) -> str:
    return re.sub(r"[ \t\xa0]+", " ", BIDI.sub("", s)).strip()


def join_lines(lines: list[str]) -> str:
    """Join wrapped lines into paragraphs; blank lines separate paragraphs."""
    paras, cur = [], []
    for ln in lines:
        if ln.strip():
            cur.append(norm_ws(ln))
        elif cur:
            paras.append(" ".join(cur))
            cur = []
    if cur:
        paras.append(" ".join(cur))
    # Re-join words hyphenated across a line break only when clearly a split word
    # (we leave hyphens alone: Ker uses many genuine hyphens, e.g. "Latin-OE").
    return "\n\n".join(paras)


LINE_FIELDS = ("catalogues_and_links", "gl_bibliography", "parker_bibliography")


def keep_lines(lines: list[str]) -> str:
    """For list-like sections: keep one printed line per line, single blank between groups."""
    out: list[str] = []
    for ln in lines:
        t = norm_ws(ln)
        if t or (out and out[-1]):
            out.append(t)
    return "\n".join(out).strip()


ROMAN = {"vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10, "xi": 11, "xii": 12, "xiii": 13,
         "xiv": 14, "xv": 15, "xvi": 16, "xvii": 17}
# A Roman century token: not glued to other letters; may be followed by a
# flattened superscript (xi1, xi2, XI3/4), punctuation, space or end.
ROMAN_TOKEN = re.compile(r"(?<![A-Za-z])(xvii|xvi|xv|xiv|xiii|xii|xi|x|ix|viii|vii|vi)(?![A-Za-z])", re.I)


def centuries(date: str) -> list[int]:
    """Centuries named in the printed Date field ('s. xi2' -> 11, 's. x/xi' -> 10, 11).

    Only Roman century tokens are read (Ker's 's. xi' notation, also used by
    G&L / EM1060 in this PDF); a four-digit year such as 1099 is mapped to its
    century. Text inside 'from https://...' citations is ignored.
    """
    if not date:
        return []
    text = re.sub(r"https?://\S+", " ", date)
    found = set()
    for m in ROMAN_TOKEN.finditer(text):
        found.add(ROMAN[m.group(1).lower()])
    for m in re.finditer(r"(?<!\d)(\d{3,4})(?!\d)", text):
        y = int(m.group(1))
        if 600 <= y <= 1700:
            found.add(y // 100 + 1)
    return sorted(found)


# City is the first comma-separated segment of the printed shelfmark when that
# segment is a place name. A few shelfmarks omit or embed the city; these
# explicit rules are the *only* normalisation applied.
CITY_ALIASES = {
    "London British Library": "London",
    "British Museum": "London",
    "Bodleian": "Oxford",
    "Beinecke Rare Book and Manuscript Library": "New Haven",
    "Boulogne-sur-Mer Bibliothèque Municipale": "Boulogne-sur-Mer",
    "University of Glasgow": "Glasgow",
    "Hague": "The Hague",
}
NON_PLACE_HINTS = ("transcribed", "formerly", "collection", "fragment", "glosses", "homil",
                   "stonyhurst", "sigmaringen", "schøyen", "oettingen", "writ of")


def derive_city_repo(shelfmark: str) -> tuple[str, str]:
    s = re.sub(r"^\d+\*?\.\s*", "", shelfmark).strip().lstrip("[").strip()
    parts = [p.strip() for p in s.split(",")]
    first = parts[0] if parts else ""
    repo = parts[1].strip() if len(parts) > 1 else ""
    if first in CITY_ALIASES:
        city = CITY_ALIASES[first]
        if first in ("London British Library", "British Museum", "Bodleian", "University of Glasgow",
                     "Beinecke Rare Book and Manuscript Library", "Boulogne-sur-Mer Bibliothèque Municipale"):
            repo = first.replace("London ", "") if first != "Boulogne-sur-Mer Bibliothèque Municipale" else "Bibliothèque Municipale"
        return city, normalise_repo(repo)
    if repo in ("DC", "D.C.") and len(parts) > 2:  # "Washington, DC, <library>"
        repo = parts[2]
    if first == "Blickling Hall":
        repo = "Blickling Hall"
    if not first or any(h in first.lower() for h in NON_PLACE_HINTS) or len(first.split()) > 4:
        return "Other / see shelfmark", ""
    return first, normalise_repo(repo)


# Facet-only spelling merges (printed shelfmark text is never altered).
REPO_FIXES = {
    "Bodleian": "Bodleian Library",
    "British library": "British Library",
    "British Musem": "British Museum",
    "Unıversity Library": "University Library",
    "Plantain-Moretus Museum": "Plantin-Moretus Museum",
    "Queen’s College": "Queens’ College",
    "Bibiothèque Nationale": "Bibliothèque Nationale",
    "Bibliotheque Nationale": "Bibliothèque Nationale",
    "Bibliothèque nationale de France": "Bibliothèque Nationale",
    "Cathedral Library": "Salisbury Cathedral Library",  # only occurs under Salisbury
}


def normalise_repo(repo: str) -> str:
    repo = re.sub(r"\s+(MS|MSS)\.?(\s.*)?$", "", repo).strip()
    repo = re.sub(r"\s*\(.*$", "", repo).strip()
    # Trailing shelfmark fragments that slipped into the segment:
    # "Pembroke College 82", "Trinity College R. 7. 28", "British Library Cotton".
    repo = re.sub(r"\s+(?:\d.*|[A-Z]\.\s*\d.*)$", "", repo).strip()
    repo = re.sub(r"^(British Library)\s+(Cotton|Royal|Harley|Harleian|Additional|Stowe|Egerton|Arundel|Sloane)\b.*$",
                  r"\1", repo)
    repo = unicodedata.normalize("NFC", repo)
    fixes = {unicodedata.normalize("NFC", k).casefold(): v for k, v in REPO_FIXES.items()}
    return fixes.get(repo.casefold(), repo)


def date_superscripts(pdf: Path) -> dict[int, list[list[list]]] | None:
    """Optional (needs PyMuPDF): per page, the 'Date:' lines as [text, is_superscript] spans.

    pdftotext flattens superscripts, so Ker's 's. xi¹' -- which this PDF sometimes
    sets as a superscript *letter* i -- comes out as 's. xii'. With PyMuPDF we can
    see the superscript flag and keep it apart. Returns None if PyMuPDF is missing.
    """
    try:
        import pymupdf  # type: ignore
    except ImportError:
        try:
            import fitz as pymupdf  # type: ignore
        except ImportError:
            return None
    pymupdf.TOOLS.mupdf_display_errors(False)
    doc = pymupdf.open(str(pdf))
    out: dict[int, list[list[list]]] = {}
    for pno in range(len(doc)):
        try:
            d = doc[pno].get_text("dict")
        except Exception:
            continue
        for b in d["blocks"]:
            for ln in b.get("lines", []):
                spans = [[sp["text"].replace("\xa0", " "), bool(sp["flags"] & 1)] for sp in ln["spans"]]
                if "".join(t for t, _ in spans).strip().startswith("Date"):
                    out.setdefault(pno + 1, []).append(spans)
    return out


def apply_date_superscripts(rec: dict, sup_pages: dict) -> None:
    """Attach date_parts ([[text, is_sup], ...]) when the PyMuPDF line matches the parsed date."""
    target = rec["date"].replace(" ", "")
    for spans in sup_pages.get(rec["pdf_page_start"], []):
        if not any(sup for _, sup in spans):
            continue
        joined = "".join(t for t, _ in spans)
        m = re.match(r"^\s*Date\s*:\s*", joined)
        if not m:
            continue
        # slice the spans at the end of the "Date:" label
        cut, pos, parts = m.end(), 0, []
        for t, sup in spans:
            a, b = pos, pos + len(t)
            pos = b
            if b <= cut:
                continue
            piece = t[max(0, cut - a):]
            if piece:
                parts.append([piece, sup])
        body = "".join(t for t, _ in parts).replace(" ", "")
        if not body or not target.startswith(body):
            continue
        # Continuation lines of a wrapped date carry no superscript info: append as plain text.
        need, i = len(body), 0
        while need and i < len(rec["date"]):
            if rec["date"][i] != " ":
                need -= 1
            i += 1
        rest = rec["date"][i:].strip()
        if rest:
            parts.append([" " + rest, False])
        rec["date_parts"] = parts
        rec["superscripts_in_date"] = [t.strip() for t, sup in parts if sup and t.strip()]
        # centuries from the non-superscript text only
        rec["centuries"] = centuries(" ".join(t if not sup else " " for t, sup in parts))
        return


class _HeaderMatch:
    """Adapter so the colon-less header alternative looks like the main match."""

    def __init__(self, label: str, value: str):
        self._g = (None, label, value)

    def group(self, i: int):
        return self._g[i]


def parse(pages: list[str]) -> tuple[list[dict], dict]:
    # Flatten into (page_no, line) keeping blank lines as paragraph markers.
    lines: list[tuple[int, str]] = []
    for pno, text in enumerate(pages, start=1):
        for ln in text.splitlines():
            lines.append((pno, ln.rstrip()))
        lines.append((pno, ""))

    starts = [i for i, (_, ln) in enumerate(lines) if ITEM_RE.match(ln.strip())]
    preamble = [ln for _, ln in lines[: starts[0]] if ln.strip()] if starts else []
    entries, issues = [], {"preamble_lines": len(preamble), "entries": []}

    for idx, s in enumerate(starts):
        e_end = starts[idx + 1] if idx + 1 < len(starts) else len(lines)
        block = lines[s:e_end]
        # Drop trailing blank lines and pull out trailing G&L cross-reference lines.
        trailing_xrefs = []
        body = list(block)
        while body and not body[-1][1].strip():
            body.pop()
        while body and XREF_RE.match(body[-1][1].strip()):
            trailing_xrefs.insert(0, norm_ws(body.pop()[1]))
            while body and not body[-1][1].strip():
                body.pop()
        page_start = block[0][0]
        page_end = body[-1][0] if body else page_start

        rec: dict = {
            "seq": idx + 1,
            "item_number_printed": "",
            "ker_number": None,
            "ker_suffix": "",
            "shelfmark": "",
            "shelfmark_notes": "",
            "date": "",
            "medieval_provenance": "",
            "title": "",
            "dimensions": "",
            "ker_description": "",
            "corrigenda": "",
            "catalogues_and_links": "",
            "links": {},
            "post_medieval_provenance": "",
            "gl_bibliography": "",
            "parker_bibliography": "",
            "other_text": "",
            "trailing_crossrefs": trailing_xrefs,
            "index_crossrefs": [],
            "pdf_page_start": page_start,
            "pdf_page_end": page_end,
        }
        problems = []

        first = body[0][1].strip()
        printed = ITEM_RE.match(first).group(1).strip()
        rec["item_number_printed"] = printed
        m = NUM_RE.match(printed)
        if m:
            rec["ker_number"] = int(m.group(1))
            rec["ker_suffix"] = m.group(2)
        else:
            problems.append("item number not numeric")

        # Walk the remaining lines with a small state machine.
        labels_seen: set[str] = set()
        state = "pre"  # pre -> shelf -> shelfnotes -> header field -> sections
        buf: dict[str, list[str]] = {k: [] for k in
                                     ["shelfmark", "shelfmark_notes", "date", "medieval_provenance",
                                      "title", "dimensions", "ker_description", "corrigenda",
                                      "catalogues_and_links", "post_medieval_provenance",
                                      "gl_bibliography", "parker_bibliography", "other_text"]}
        for _, raw in body[1:]:
            ln = raw.strip()
            sm = SHELF_RE.match(ln)
            if sm and state in ("pre",):
                state = "shelfmark"
                buf["shelfmark"].append(re.sub(r"^\d+\*?\.\s*", "", sm.group(1)))
                continue
            hm = HEADER_RE.match(ln)
            if hm and hm.group(1) is None:
                hm = _HeaderMatch(hm.group(3), hm.group(4))
            if hm and state in ("pre", "shelfmark", "shelfmark_notes", "date", "medieval_provenance",
                                "title", "dimensions", "header_gap", "ker_description"):
                key = HEADER_FIELDS[hm.group(1)]
                labels_seen.add(key)
                # Dimensions sometimes appears after the description starts; allow it then too
                if state == "ker_description" and key != "dimensions":
                    buf[state].append(ln)
                    continue
                state = key
                if buf[key]:
                    buf[key].append("")
                buf[key].append(hm.group(2))
                continue
            matched = False
            for rx, key in SECTIONS:
                mm = rx.match(ln)
                if mm:
                    state = key
                    if buf[key]:
                        buf[key].append("")
                    if mm.group(1):
                        buf[key].append(mm.group(1))
                    matched = True
                    break
            if matched:
                continue
            if state == "shelfmark":
                if not ln:
                    state = "shelfmark_notes"
                    continue
                buf["shelfmark"].append(ln)
            elif state == "shelfmark_notes":
                buf["shelfmark_notes"].append(ln)
            elif state in ("date", "medieval_provenance", "title", "dimensions"):
                if not ln:
                    # header values end at a blank line; stray text goes to other_text
                    state = "header_gap"
                    continue
                buf[state].append(ln)
            elif state in ("pre", "header_gap"):
                if ln:
                    buf["other_text"].append(ln)
            else:
                xm = INDEX_XREF.match(ln)
                if xm and re.match(r"[A-ZÆØ][^a-z\s]*[A-ZÆØ]", xm.group("head")):
                    rec["index_crossrefs"].append(norm_ws(ln))
                    continue
                buf[state].append(raw)

        for k, v in buf.items():
            if k in LINE_FIELDS:
                rec[k] = keep_lines(v)
                continue
            rec[k] = join_lines(v) if k not in ("shelfmark", "date", "medieval_provenance", "title",
                                               "dimensions") else norm_ws(" ".join(x for x in v if x))
        rec["shelfmark"] = rec["shelfmark"].replace(" (old shelfmark", " (old shelfmark")

        # Lift labelled links out of "Catalogues and Links".
        links: dict[str, list[str]] = {}
        cur = None
        for ln in buf["catalogues_and_links"]:
            t = ln.strip()
            if not t:
                cur = None
                continue
            lm = LINK_LABEL.match(t)
            if lm:
                cur = lm.group(1)
                links.setdefault(cur, [])
                if lm.group(2).strip():
                    links[cur].append(lm.group(2).strip())
            elif (cur and links.get(cur) and re.search(r"https?://\S+$", links[cur][-1])
                  and not links[cur][-1].endswith("/") and re.match(r"^[\w\-./#?=&%~]+(\s|$)", t)
                  and not re.match(r"^([A-Z][a-z]|[A-Z]\.)", t)):  # a capitalised word starts new text
                links[cur][-1] += t  # URL wrapped onto the next line (rest of the line kept)
            elif cur:
                links[cur].append(t)
        rec["links"] = {k: " ".join(v) for k, v in links.items() if v}
        # (a wrapped URL whose first part ends in "/" is left as two tokens: we cannot tell it
        # apart from a URL followed by a new word, so the PDF page link remains the fallback)
        rec["urls"] = sorted(set(u.rstrip(".,;") for u in URL_RE.findall(
            "\n".join([rec["catalogues_and_links"], rec["corrigenda"], rec["other_text"]]))))

        # Derived facets (clearly marked).
        rec["city"], rec["repository"] = derive_city_repo(rec["shelfmark"])
        rec["centuries"] = centuries(rec["date"])

        # The revised second "140" records its reviser in the description heading.
        for _, raw in body[1:]:
            rm = re.match(r"^Ker[’']s [Dd]escription\s*\(([^)]*)\)", raw.strip())
            if rm:
                rec["description_note"] = rm.group(1)
        empty_in_pdf = []
        for fld in ("shelfmark", "date", "title", "ker_description"):
            if not rec[fld]:
                if fld in ("date", "title") and fld in labels_seen:
                    empty_in_pdf.append(fld)
                else:
                    problems.append(f"missing {fld}")
        if empty_in_pdf:
            rec["empty_in_pdf"] = empty_in_pdf
        if rec["other_text"]:
            problems.append("unassigned text before sections (kept in other_text)")
        if problems or empty_in_pdf:
            issues["entries"].append({"seq": rec["seq"], "item": printed, "page": page_start,
                                      "problems": problems, "label_present_but_empty_in_pdf": empty_in_pdf})
        entries.append(rec)
    return entries, issues


def sequence_report(entries: list[dict]) -> dict:
    nums = [e["ker_number"] for e in entries if e["ker_number"] is not None]
    seen, dups = set(), []
    for e in entries:
        key = (e["ker_number"], e["ker_suffix"])
        if key in seen:
            dups.append(e["item_number_printed"])
        seen.add(key)
    out_of_order = []
    prev = None
    for e in entries:
        n = e["ker_number"]
        if n is None:
            continue
        if prev is not None and n < prev:
            out_of_order.append({"seq": e["seq"], "printed": e["item_number_printed"], "after": prev,
                                 "page": e["pdf_page_start"]})
        prev = n if prev is None or n > prev else prev
    lo, hi = min(nums), max(nums)
    present = set(nums)
    missing = [n for n in range(lo, min(hi, 428) + 1) if n not in present]
    return {"count": len(entries), "min": lo, "max": hi, "starred": [e["item_number_printed"]
            for e in entries if e["ker_suffix"]], "duplicates": dups, "out_of_order": out_of_order,
            "missing_in_1_to_428": missing}


CSV_FIELDS = ["seq", "item_number_printed", "ker_number", "ker_suffix", "shelfmark", "shelfmark_notes",
              "city", "repository", "date", "date_superscripts_marked", "centuries", "medieval_provenance", "title", "dimensions",
              "pdf_page_start", "pdf_page_end", "links", "urls", "ker_description", "corrigenda",
              "post_medieval_provenance", "gl_bibliography", "parker_bibliography", "other_text",
              "index_crossrefs", "trailing_crossrefs"]


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    pdf, out = Path(argv[1]), Path(argv[2])
    out.mkdir(parents=True, exist_ok=True)
    pages = extract_pages(pdf)
    entries, issues = parse(pages)
    sup = date_superscripts(pdf)
    if sup is not None:
        for e in entries:
            apply_date_superscripts(e, sup)
    seq = sequence_report(entries)
    meta = {
        "source": "Digitized Ker Catalogue (digital-ker.github.io, _pdfs/Digitized-Ker-Catalogue.pdf)",
        "pdf_pages": len(pages),
        "extraction": "pdftotext -layout (born-digital text; no OCR)"
                      + ("; Date superscripts from PyMuPDF" if sup is not None else "; PyMuPDF not available, "
                         "Date superscripts flattened"),
        "derived_fields": {
            "city": "first comma-separated segment of the printed Shelfmark, with a small alias table "
                    "(e.g. 'Bodleian' -> Oxford); 'Other / see shelfmark' when not a place",
            "repository": "second comma-separated segment of the printed Shelfmark, trimmed",
            "centuries": "centuries named in the printed Date field ('s. xi' -> 11)",
        },
        "sequence": seq,
    }
    (out / "ker.json").write_text(json.dumps({"meta": meta, "entries": entries}, ensure_ascii=False,
                                             indent=1), encoding="utf-8")
    with (out / "ker.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for e in entries:
            row = dict(e)
            row["links"] = json.dumps(e["links"], ensure_ascii=False)
            row["urls"] = " ".join(e["urls"])
            row["centuries"] = ";".join(map(str, e["centuries"]))
            row["trailing_crossrefs"] = " | ".join(e["trailing_crossrefs"])
            row["index_crossrefs"] = " | ".join(e["index_crossrefs"])
            # superscripts written as ^{...}, e.g. "s. xi^{1}"; empty when PyMuPDF found none
            row["date_superscripts_marked"] = "".join(
                ("^{" + t.strip() + "}" if sup and t.strip() else t) for t, sup in e.get("date_parts", []))
            w.writerow(row)
    (out / "parse-issues.json").write_text(json.dumps({"sequence": seq, **issues}, ensure_ascii=False,
                                                      indent=1), encoding="utf-8")
    print(f"pages={len(pages)} entries={len(entries)} issues={len(issues['entries'])}")
    print(json.dumps(seq, indent=1)[:2000])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
