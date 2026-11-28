"""Extract one kind of data from one file into dprlens.db. Defaults to a small page range (cheap test run).

  python scripts/run_extract.py --file "Schedule B" --kind structures --pages 36-37
  python scripts/run_extract.py --file "Cost Estimate" --kind boq          (xlsx: read directly, no LLM)
  add --dry-run to parse and chunk only: no API call, shows what would be sent.
"""
import argparse, json, sys, time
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
    sys.stdout.reconfigure(errors="replace")  # labels may hold characters the Windows console cannot print
    path = find(a.file)
    first, _, last = a.pages.partition("-")
    pages = range(int(first), int(last or first) + 1)
    t0 = time.perf_counter()
    n_pages = n_chunks = 0

    if path.suffix.lower() == ".xlsx":
        if a.kind != "boq":
            sys.exit("xlsx files are only supported for --kind boq")
        raw = boq_rows(path)[: a.limit]
        good, bad = extract.validate("boq", path.name, raw, [(0, r["ref"]) for r in raw])
        span = None
        t1 = t2 = time.perf_counter()
    else:
        parsed = ingest.parse_pdf(path, pages)
        none = ingest.scanned_pages(parsed)
        if none:
            print(f"WARNING: {len(none)} page(s) have no extractable text (scanned?) and are skipped: {none}. OCR is not built.")
        chunks = ingest.chunk_tables(parsed)[: a.limit]
        n_pages, n_chunks, t1 = len(parsed["pages"]), len(chunks), time.perf_counter()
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
        t2 = time.perf_counter()

    db.save(db.connect(), a.kind, path.name, good, span)
    t3 = time.perf_counter()
    _log_run(path.name, a.kind, a.pages, n_pages, n_chunks, t0, t1, t2, t3, len(good), bad)
    print(f"\n{len(good)} valid rows saved to dprlens.db, {bad} rejected (see {extract.REJECTS})")
    for r in good[:3]:
        print("  ", r.model_dump())
    print(extract.cost_report())



def _log_run(file, kind, pages, n_pages, n_chunks, t0, t1, t2, t3, good, bad):
    """One JSON line per run in logs/runs.jsonl: the runtime/cost section of eval/results.md reads it."""
    s = extract.STATS
    rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "file": file, "kind": kind, "page_range": pages, "pages": n_pages,
           "chunks": n_chunks, "parse_s": round(t1 - t0, 2), "extract_s": round(t2 - t1, 2), "db_s": round(t3 - t2, 2),
           "api_calls": s["calls"], "cached_calls": s["cached"], "input_tokens": s["in"], "output_tokens": s["out"],
           "model": extract.MODEL, "est_cost_usd": extract.est_cost(), "rows_saved": good, "rows_rejected": bad}
    Path("logs").mkdir(exist_ok=True)
    with open("logs/runs.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


if __name__ == "__main__":
    main()
