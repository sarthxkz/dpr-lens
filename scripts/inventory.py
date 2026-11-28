"""Inventory sample DPR files: size, pages, text vs scanned, tables, doc-type guess.

Usage (from project root): python scripts/inventory.py [folder]   -> prints + writes inventory.csv
"""
import argparse, csv, logging
from pathlib import Path
import pdfplumber
import pymupdf

logging.getLogger("pdfminer").setLevel(logging.ERROR)  # silences per-page 'CropBox missing' noise

SAMPLE = 20  # shortcut: text/tables from first 20 pages only, read all pages if counts matter
OTHER_EXTS = {".xlsx", ".csv", ".docx"}
COLS = ["file", "ext", "size_kb", "pages", "text_fraction", "kind", "tables_sampled", "doc_type"]
DOC_TYPES = [  # first match wins
    ("drawings/GAD", ["gad", "general arrangement", "drawing", "plan & profile", "cross section"]),
    ("BOQ", ["boq", "bill of quantit"]),
    ("cost estimate", ["estimate", "abstract of cost", "rate analysis"]),
    ("technical schedule", ["schedule"]),
    ("design report", ["design report", "dpr", "feasibility", "report"]),
]


def guess_doc_type(name: str, text: str = "") -> str:
    hay = f"{name} {text}".lower()
    return next((t for t, kws in DOC_TYPES if any(k in hay for k in kws)), "other")


def inspect_pdf(path: Path) -> dict:
    try:
        with pdfplumber.open(path) as pdf:
            sample = pdf.pages[:SAMPLE]
            texts = [p.extract_text() or "" for p in sample]
            frac = sum(len("".join(t.split())) > 50 for t in texts) / max(len(sample), 1)
            return {
                "pages": len(pdf.pages),
                "text_fraction": round(frac, 2),
                "kind": "text" if frac >= 0.8 else "scanned" if frac <= 0.2 else "mixed",
                "tables_sampled": sum(len(p.find_tables()) for p in sample),
                "doc_type": guess_doc_type(path.name, texts[0] if texts else ""),
            }
    except Exception as e:  # pdfminer can't parse some PDFs: fall back to pymupdf for pages/text
        try:
            with pymupdf.open(path) as doc:
                texts = [doc[i].get_text() for i in range(min(SAMPLE, doc.page_count))]
                frac = sum(len("".join(t.split())) > 50 for t in texts) / max(len(texts), 1)
                return {"pages": doc.page_count, "text_fraction": round(frac, 2),
                        "kind": f"pdfplumber-failed:{type(e).__name__}",  # no table count without pdfplumber
                        "doc_type": guess_doc_type(path.name, texts[0] if texts else "")}
        except Exception:  # unreadable by both: record it and keep going
            return {"kind": f"error:{type(e).__name__}", "doc_type": guess_doc_type(path.name)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", default="data/samples")
    folder = Path(ap.parse_args().folder)
    files = sorted(p for p in folder.rglob("*") if p.suffix.lower() in OTHER_EXTS | {".pdf"})
    if not files:
        print(f"No PDF/xlsx/csv/docx files found in {folder}")
        if any(folder.rglob("*.zip")):
            print("Found .zip files: extract them inside data/samples/ first.")
        return
    rows = []
    for p in files:
        row = {"file": str(p.relative_to(folder)), "ext": p.suffix.lower(),
               "size_kb": round(p.stat().st_size / 1024, 1)}
        row |= inspect_pdf(p) if row["ext"] == ".pdf" else {"doc_type": guess_doc_type(p.name)}
        rows.append(row)
        print(" | ".join(str(row.get(c, "")) for c in COLS))
    with open("inventory.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    print(f"\n{len(rows)} files -> inventory.csv")


if __name__ == "__main__":
    main()
