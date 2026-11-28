"""Extract one kind of data from one file into dprlens.db. Defaults to a small page range (cheap test run).

  python scripts/run_extract.py --file "Schedule B" --kind structures --pages 36-37
  python scripts/run_extract.py --file "Cost Estimate" --kind boq          (xlsx: read directly, no LLM)
  add --dry-run to parse and chunk only: no API call, shows what would be sent.
"""
import argparse, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import anthropic
from dprlens import db, extract, ingest
from dprlens.boq_xlsx import boq_rows


def find(name):
    if Path(name).exists():
        return Path(name)
    hits = [p for p in Path("data/samples").rglob("*") if name.lower() in p.name.lower() and p.suffix.lower() in (".pdf", ".xlsx")]
    if len(hits) != 1:
        sys.exit(f"--file {name!r} matched {len(hits)} files: {[h.name for h in hits]}")
    return hits[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--kind", required=True, choices=list(extract.MODELS))
    ap.add_argument("--pages", default="1-5", help='e.g. "36-37" or "12" (default 1-5)')
    ap.add_argument("--limit", type=int, help="max LLM calls (chunks) to process")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    path = find(a.file)
    first, _, last = a.pages.partition("-")
    pages = range(int(first), int(last or first) + 1)

    if path.suffix.lower() == ".xlsx":
        if a.kind != "boq":
            sys.exit("xlsx files are only supported for --kind boq")
        raw = boq_rows(path)[: a.limit]
        good, bad = extract.validate("boq", path.name, raw, [(0, r["ref"]) for r in raw])
        span = None
    else:
        parsed = ingest.parse_pdf(path, pages)
        none = ingest.scanned_pages(parsed)
        if none:
            print(f"WARNING: {len(none)} page(s) have no extractable text (scanned?) and are skipped: {none}. OCR is not built.")
        chunks = ingest.chunk_tables(parsed)[: a.limit]
        tables = sum(len(p["tables"]) for p in parsed["pages"].values())
        print(f"{path.name}: pages {pages.start}-{pages.stop - 1}, {tables} tables -> {len(chunks)} chunk(s), "
              f"{sum(len(c['text']) for c in chunks)} chars (~{sum(len(c['text']) for c in chunks) // 4} tokens)")
        if a.dry_run:
            for c in chunks:
                print(f"\n--- chunk pages {c['pages']}, labels {c['labels']}\n{c['text'][:1500]}")
            return
        good, bad = [], 0
        try:
            for c in chunks:
                g, b = extract.validate(a.kind, path.name, extract.extract(a.kind, c), c["labels"])
                good += g
                bad += b
        except (anthropic.AuthenticationError, PermissionError, TypeError) as e:
            sys.exit(f"API auth problem: {e}\nCopy .env.example to .env and set the key for your DPR_MODEL (ANTHROPIC_API_KEY or GEMINI_API_KEY).")
        span = (pages.start, pages.stop - 1)

    db.save(db.connect(), a.kind, path.name, good, span)
    print(f"\n{len(good)} valid rows saved to dprlens.db, {bad} rejected (see {extract.REJECTS})")
    for r in good[:3]:
        print("  ", r.model_dump())
    print(extract.cost_report())


if __name__ == "__main__":
    main()
