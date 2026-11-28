"""Extraction accuracy from hand labels.

  python -m eval.extraction_eval --make    write eval/extraction_labels.csv (~60 random REAL extracted rows; never overwrites your labels)
  python -m eval.extraction_eval --score   compute row-level and field-level accuracy from the filled-in file
Fill `correct` (Y/N) for each row; for N, list the wrong field name(s) in `wrong_field` (comma separated) and say what is wrong in `notes`.
"""
import argparse, csv, json, random, sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from dprlens import db

EVAL_DIR = Path(__file__).parent
LABELS = EVAL_DIR / "extraction_labels.csv"
COLS = ["row_id", "table", "doc", "page", "ref", "extracted", "correct", "wrong_field", "notes"]
FIELDS = {"structures": ["kind", "chainage_km", "span_m", "width_m", "count"],
          "boq_items": ["code", "description", "unit", "qty", "rate", "amount"], "params": ["name", "value", "unit"]}


def make(src="dprlens.db", n=60, seed=42, path=LABELS):
    """Sample about n rows spread evenly over the non-empty tables (structures, BOQ, params)."""
    if Path(path).exists():
        return f"{path} already exists: kept (delete it to resample)"
    con = sqlite3.connect(src)
    con.row_factory = sqlite3.Row
    rng = random.Random(seed)
    pools = {t: con.execute(f"SELECT rowid, * FROM {t} ORDER BY rowid").fetchall() for t in FIELDS}
    pools = {t: r for t, r in pools.items() if r}
    out = []
    for i, (t, rows) in enumerate(sorted(pools.items())):
        share = n // len(pools) + (1 if i < n % len(pools) else 0)
        for r in rng.sample(rows, min(share, len(rows))):
            vals = {k: r[k] for k in FIELDS[t]}
            out.append([f"{t}:{r['rowid']}", t, r["doc"], r["page"], r["ref"], json.dumps(vals, ensure_ascii=False), "", "", ""])
    rng.shuffle(out)
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(COLS)
        w.writerows(out)
    return f"{len(out)} rows -> {path}"


def compute(path=LABELS):
    """Accuracy per table type from the filled-in labels; None-like {'rows': 0} until some rows are labelled."""
    if not Path(path).exists():
        return {"rows": 0}
    per = defaultdict(lambda: {"rows": 0, "ok": 0, "wrong": Counter()})
    notes = Counter()
    for r in csv.DictReader(open(path, encoding="utf-8-sig")):
        c = (r["correct"] or "").strip().upper()
        if c not in ("Y", "N"):
            continue
        p = per[r["table"]]
        p["rows"] += 1
        p["ok"] += c == "Y"
        if c == "N":
            fields = [f.strip() for f in (r["wrong_field"] or "").replace(";", ",").split(",") if f.strip()] or ["(unspecified)"]
            p["wrong"].update(fields)
            if r["notes"].strip():
                notes[r["notes"].strip().lower()] += 1
    rows = sum(p["rows"] for p in per.values())
    if not rows:
        return {"rows": 0}
    by_table = {}
    for t, p in sorted(per.items()):
        n_fields = p["rows"] * len(FIELDS[t])
        by_table[t] = {"rows": p["rows"], "row_accuracy": round(p["ok"] / p["rows"], 3),
                       "field_accuracy": round(1 - sum(p["wrong"].values()) / n_fields, 3), "wrong_fields": dict(p["wrong"])}
    wrong = sum((p["wrong"] for p in per.values()), Counter())
    patterns = [f"field `{f}` wrong in {n} row(s)" for f, n in wrong.most_common(5)] + [f"\"{t}\" ({n}x)" for t, n in notes.most_common(5)]
    return {"rows": rows, "row_accuracy": round(sum(p["ok"] for p in per.values()) / rows, 3), "by_table": by_table, "patterns": patterns or ["no errors recorded"]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--make", action="store_true")
    g.add_argument("--score", action="store_true")
    a = ap.parse_args()
    print(make() if a.make else json.dumps(compute(), indent=1))
