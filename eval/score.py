"""Scoring: (A) recall on injected errors, decoy false positives, severity and evidence checks;
(B) precision on the real findings you label by hand in eval/baseline_findings.csv.

  python -m eval.score              score eval/eval.db against eval/ground_truth.json -> results.json / results.md
  python -m eval.score --baseline   also compute precision once baseline_findings.csv is labelled (TP / FP / unclear)
Matching uses rule + evidence document + row (BOQ cell ref or chainage), never the message text.
"""
import argparse, csv, json, shutil, time
from collections import Counter, defaultdict
from pathlib import Path
from dprlens import config
from . import extraction_eval, inject

EVAL_DIR = Path(__file__).parent
CH_TOL = 0.06          # km: a finding's chainage counts as "at" a mutated row within this distance
SEV_ORDER = {"Critical": 0, "Major": 1, "Minor": 2, "Advisory": 3}


# ---- matching
def matches(f, e):
    """Does finding `f` correspond to expected finding `e` (rule + document + row)?"""
    if f.rule != e["rule"] or not any(s.doc == e["doc"] for s in f.evidence):
        return False
    if e["ref"]:
        return any(s.doc == e["doc"] and s.ref == e["ref"] for s in f.evidence)
    if e["chainage"] is not None:
        return f.chainage_km is not None and abs(f.chainage_km - e["chainage"]) <= CH_TOL
    return True


def evidence_correct(f, e):
    """The finding cites the expected page (and, for spreadsheet rows, the expected cell)."""
    return any(s.doc == e["doc"] and s.page == e["page"] and (not e["ref"] or s.ref == e["ref"]) for s in f.evidence)


def at_decoy(f, d):
    """Does an unexpected finding sit at a decoy's location?"""
    if not any(s.doc == d["doc"] for s in f.evidence):
        return False
    if d["table"] == "boq_items":
        return any(s.ref == d["ref"] for s in f.evidence)
    if d["table"] in ("structures", "segments") and isinstance(d["key"], (int, float)):
        return f.chainage_km is not None and abs(f.chainage_km - d["key"]) <= CH_TOL
    return True   # params decoys and reordered-rows decoys: anywhere in that document


def _is_aggregate(f, meta, has_missing):
    """The per-kind 'count differs' finding that deleting a structure legitimately causes (no row-level location)."""
    return (has_missing and f.rule == "schedule_consistency" and f.chainage_km is None
            and {s.doc for s in f.evidence} <= set(meta["aggregate_docs"]))


# ---- injected-error scoring
def score_injection(eval_db=EVAL_DIR / "eval.db", gt_path=EVAL_DIR / "ground_truth.json"):
    gt = json.loads(Path(gt_path).read_text(encoding="utf-8"))
    meta, muts = gt["meta"], gt["mutations"]
    seed_ids = set(meta["seed_finding_ids"])
    t = time.perf_counter()
    findings = inject.run_pipeline(eval_db)
    rules_s = round(time.perf_counter() - t, 2)
    new = [f for f in findings if f.id not in seed_ids]
    claimed, results = set(), []
    for m in (x for x in muts if not x["decoy"]):
        hits = []
        for e in m["expected"]:
            f = next((f for f in new if f.id not in claimed and matches(f, e)), None)
            if f:
                claimed.add(f.id)
            hits.append({"expected": e, "finding": f})
        got = [h for h in hits if h["finding"]]
        results.append({"mutation": m, "detected": bool(got), "all_expected_found": len(got) == len(hits),
                        "severity_ok": [h["finding"].severity in h["expected"]["band"] for h in got],
                        "evidence_ok": [evidence_correct(h["finding"], h["expected"]) for h in got],
                        "miss_reason": None if got else _why_missed(m, new)})
    has_missing = any(m["mutation"] == "missing_structure" for m in muts)
    decoys = [m for m in muts if m["decoy"]]
    aggregates, decoy_hits, spurious = [], [], []
    for f in new:
        if f.id in claimed:
            continue
        d = next((d for d in decoys if at_decoy(f, d)), None)
        if _is_aggregate(f, meta, has_missing):
            aggregates.append(f)
        elif d:
            decoy_hits.append((f, d))
        else:
            spurious.append(f)
    return {"meta": meta, "results": results, "decoys": decoys, "aggregates": aggregates,
            "decoy_hits": decoy_hits, "spurious": spurious, "new_findings": len(new), "rules_s": rules_s, "findings_total": len(findings)}


def _why_missed(m, new):
    e = m["expected"][0]
    same_rule = [f for f in new if f.rule == e["rule"] and any(s.doc == e["doc"] for s in f.evidence)]
    if same_rule:
        return f"{e['rule']} fired {len(same_rule)}x in {e['doc']} but not at the mutated row"
    return f"no new {e['rule']} finding in {e['doc']}"


def summarize(sc):
    """Plain dict of the numbers (JSON-ready)."""
    R = sc["results"]
    by_type, by_rule = defaultdict(list), defaultdict(list)
    for r in R:
        by_type[r["mutation"]["mutation"]].append(r)
        by_rule[r["mutation"]["expected"][0]["rule"]].append(r)
    row = lambda rs: {"n": len(rs), "detected": sum(r["detected"] for r in rs), "recall": round(sum(r["detected"] for r in rs) / len(rs), 3),
                      "severity_ok": f"{sum(sum(r['severity_ok']) for r in rs)}/{sum(len(r['severity_ok']) for r in rs)}",
                      "evidence_ok": f"{sum(sum(r['evidence_ok']) for r in rs)}/{sum(len(r['evidence_ok']) for r in rs)}"}
    sev = [x for r in R for x in r["severity_ok"]]
    ev = [x for r in R for x in r["evidence_ok"]]
    return {"seed": sc["meta"]["seed"], "injections": len(R), "detected": sum(r["detected"] for r in R),
            "recall": round(sum(r["detected"] for r in R) / len(R), 3) if R else None,
            "severity_agreement": round(sum(sev) / len(sev), 3) if sev else None,
            "evidence_correct": round(sum(ev) / len(ev), 3) if ev else None,
            "decoys": len(sc["decoys"]), "decoy_false_positives": len(sc["decoy_hits"]),
            "spurious_new_findings": len(sc["spurious"]), "aggregate_side_effect_findings": len(sc["aggregates"]),
            "by_type": {k: row(v) for k, v in sorted(by_type.items())}, "by_rule": {k: row(v) for k, v in sorted(by_rule.items())},
            "missed": [{"id": r["mutation"]["id"], "type": r["mutation"]["mutation"], "reason": r["miss_reason"]} for r in R if not r["detected"]],
            "false_positives": [{"id": f.id, "rule": f.rule, "severity": f.severity, "message": f.message, "reason": f"at decoy {d['id']} ({d['mutation']})"}
                                for f, d in sc["decoy_hits"]] +
                               [{"id": f.id, "rule": f.rule, "severity": f.severity, "message": f.message, "reason": "unexpected: no injection or decoy here"}
                                for f in sc["spurious"]],
            "rules_s": sc["rules_s"], "findings_total": sc["findings_total"], "notes": sc["meta"]["notes"], "seed_noise": sc["meta"]["seed_noise"], "seeded_documents": sc["meta"]["seeded_documents"]}


# ---- baseline (real findings you label by hand)
BASE_COLS = ["id", "severity", "rule", "message", "extracted", "evidence", "label", "notes"]


def export_baseline(src="dprlens.db", path=EVAL_DIR / "baseline_findings.csv"):
    """Run the pipeline on a copy of the ORIGINAL db and write the findings with blank label/notes. Labels you
    already filled in are kept (matched by finding id), so re-running never loses your work."""
    tmp = EVAL_DIR / "_orig_copy.db"
    shutil.copyfile(src, tmp)
    try:
        findings = inject.run_pipeline(tmp)
    finally:
        tmp.unlink(missing_ok=True)
    old = {r["id"]: r for r in csv.DictReader(open(path, encoding="utf-8-sig"))} if Path(path).exists() else {}
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(BASE_COLS)
        for f in findings:
            ev = "; ".join(f"{s.doc} " + (s.ref if s.page == 0 else f"p.{s.page} {s.ref}") for s in f.evidence)
            w.writerow([f.id, f.severity, f.rule, f.message, f.extracted, ev, old.get(f.id, {}).get("label", ""), old.get(f.id, {}).get("notes", "")])
    return len(findings)


def baseline_precision(path=EVAL_DIR / "baseline_findings.csv"):
    """Precision per rule and overall from the hand labels; 'unclear' and blank rows are excluded (and counted)."""
    if not Path(path).exists():
        return None
    per, excluded = defaultdict(Counter), Counter()
    for r in csv.DictReader(open(path, encoding="utf-8-sig")):
        label = (r["label"] or "").strip().upper()
        if label in ("TP", "FP"):
            per[r["rule"]][label] += 1
        else:
            excluded["unclear" if label == "UNCLEAR" else "unlabelled"] += 1
    if not per:
        return {"labelled": 0, "excluded": dict(excluded)}
    prec = lambda c: round(c["TP"] / (c["TP"] + c["FP"]), 3)
    total = sum(per.values(), Counter())
    return {"labelled": sum(total.values()), "overall": prec(total), "excluded": dict(excluded),
            "by_rule": {k: {"TP": v["TP"], "FP": v["FP"], "precision": prec(v)} for k, v in sorted(per.items())}}


# ---- runtime / cost (from logs/runs.jsonl written by scripts/run_extract.py)
def runtime_summary(path="logs/runs.jsonl"):
    if not Path(path).exists():
        return None
    runs = [json.loads(line) for line in open(path, encoding="utf-8")]
    keys = ("pages", "chunks", "parse_s", "extract_s", "db_s", "api_calls", "cached_calls", "input_tokens", "output_tokens", "est_cost_usd")
    return {"runs": runs, "total": {k: round(sum(r.get(k) or 0 for r in runs), 3) for k in keys}}


# ---- report
def _table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def write_results(s, base=None, extr=None, runtime=None, out_dir=EVAL_DIR):
    (out_dir / "results.json").write_text(json.dumps({"injection": s, "baseline_precision": base, "extraction": extr, "runtime": runtime}, indent=1, default=str), encoding="utf-8")
    pct = lambda x: "n/a" if x is None else f"{x:.0%}"
    md = ["# DPR-Lens evaluation results", "",
          f"Seed {s['seed']}. Reproduce with `python -m eval.run_all`. Numbers below are what the code measured; nothing is rounded up.", "",
          "## How to read these numbers", "",
          "- **Recall** is measured on *injected* errors. The real extracted data had only one structure list, no segments, no parameters and no BOQ total rows, "
          "so `eval/eval.db` = the real data **plus synthetic mirror documents** (" + ", ".join(f"`{d}`" for d in s["seeded_documents"]) + "). "
          "Mirror rows are copies of real rows, so the rules see realistic values, but the mirror documents are not real DPR documents.",
          f"- {s['injections']} injections and {s['decoys']} decoys. Decoys are changes that must **not** trigger a finding (rounding, jitter below 5 m, reordered rows).",
          "- Recall says nothing about *extraction* errors (section C) or about how many real findings are right (section B).",
          *[f"- Note: {n}" for n in s["notes"]], ""]
    if s["seed_noise"]:
        md += [f"- **Warning:** seeding itself created {len(s['seed_noise'])} findings; they are excluded from scoring.", ""]
    md += ["## A. Rule recall on injected errors", "",
           f"**Overall: {s['detected']}/{s['injections']} detected (recall {pct(s['recall'])}).** Severity inside the expected band for matched findings: "
           f"{pct(s['severity_agreement'])}. Evidence cites the mutated row's page/cell: {pct(s['evidence_correct'])}.", "",
           "By rule:", "", _table(["Rule", "Injections", "Detected", "Recall", "Severity ok", "Evidence ok"],
                                  [[k, v["n"], v["detected"], pct(v["recall"]), v["severity_ok"], v["evidence_ok"]] for k, v in s["by_rule"].items()]), "",
           "By mutation type:", "", _table(["Mutation", "Injections", "Detected", "Recall", "Severity ok", "Evidence ok"],
                                           [[k, v["n"], v["detected"], pct(v["recall"]), v["severity_ok"], v["evidence_ok"]] for k, v in s["by_type"].items()]), "",
           "## Decoys and false positives", "",
           f"- Decoy false positives: **{s['decoy_false_positives']} of {s['decoys']}** decoys triggered a finding.",
           f"- Other unexpected new findings: **{s['spurious_new_findings']}**.",
           f"- Expected side-effect findings (count-per-kind mismatch after deleting a structure): {s['aggregate_side_effect_findings']}.", "",
           "### Misses", ""]
    md += [f"- `{m['id']}` {m['type']}: {m['reason']}" for m in s["missed"]] or ["None."]
    md += ["", "### False positives", ""]
    md += [f"- `{f['rule']}` [{f['severity']}] {f['message']} ({f['reason']})" for f in s["false_positives"]] or ["None."]
    md += ["", "## B. Precision on real findings (hand-labelled)", ""]
    if base and base.get("labelled"):
        md += [f"**Overall precision {pct(base['overall'])}** over {base['labelled']} labelled findings (excluded: {base['excluded']}).", "",
               _table(["Rule", "TP", "FP", "Precision"], [[k, v["TP"], v["FP"], pct(v["precision"])] for k, v in base["by_rule"].items()])]
    else:
        md += ["Not measured yet. Fill the `label` column of `eval/baseline_findings.csv` (TP / FP / unclear), then run `python -m eval.score --baseline`."]
    md += ["", "## C. Extraction accuracy (hand-labelled)", ""]
    if extr and extr.get("rows"):
        md += [f"Row-level accuracy **{pct(extr['row_accuracy'])}** over {extr['rows']} labelled rows.", "",
               _table(["Table", "Rows", "Row accuracy", "Field accuracy", "Wrong fields"],
                      [[t, v["rows"], pct(v["row_accuracy"]), pct(v["field_accuracy"]), v["wrong_fields"]] for t, v in extr["by_table"].items()]), "",
               "Common error patterns:", ""] + [f"- {p}" for p in extr["patterns"]]
    else:
        md += ["Not measured yet. Fill `correct` (Y/N), `wrong_field` and `notes` in `eval/extraction_labels.csv`, then run `python -m eval.extraction_eval --score`."]
    md += ["", "## D. Runtime and cost", ""]
    if runtime and runtime["runs"]:
        t = runtime["total"]
        unpriced = sorted({r["model"] for r in runtime["runs"] if r.get("est_cost_usd") is None})
        cost = f"${t['est_cost_usd']:.4f}" + (f" for priced models; n/a for {', '.join(unpriced)} (no price listed in extract.PRICES)" if unpriced else "")
        md += [f"{len(runtime['runs'])} logged extraction run(s): {t['pages']:.0f} pages, {t['chunks']:.0f} chunks, {t['api_calls']:.0f} API calls "
               f"({t['cached_calls']:.0f} cached), {t['input_tokens']:.0f} input / {t['output_tokens']:.0f} output tokens, estimated cost {cost}. Time: parse {t['parse_s']:.1f}s, extract {t['extract_s']:.1f}s, save {t['db_s']:.1f}s.", "",
               _table(["File", "Kind", "Pages", "Chunks", "Parse s", "Extract s", "API calls", "Cached", "In tok", "Out tok", "Est $"],
                      [[r["file"][:40], r["kind"], r["pages"], r["chunks"], r["parse_s"], r["extract_s"], r["api_calls"], r["cached_calls"],
                        r["input_tokens"], r["output_tokens"], r["est_cost_usd"]] for r in runtime["runs"]]),
               "", f"Load + all rules on eval.db ({s['findings_total']} findings): {s['rules_s']} s, measured in this run. "
               "Parse time is 0 when pages come from the parse cache."]
    else:
        md += ["No extraction runs logged yet. `scripts/run_extract.py` now appends each run to `logs/runs.jsonl`; run a full extraction once and rerun this report."]
    (out_dir / "results.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", action="store_true", help="print precision from the labelled baseline_findings.csv")
    a = ap.parse_args()
    s = summarize(score_injection())
    base, extr = baseline_precision(), extraction_eval.compute()
    write_results(s, base, extr, runtime_summary())   # precision and extraction accuracy are included whenever the labels exist
    if a.baseline:
        print("baseline precision:", json.dumps(base, indent=1))
    return s


if __name__ == "__main__":
    s = main()
    print(f"recall {s['detected']}/{s['injections']}, decoy FPs {s['decoy_false_positives']}/{s['decoys']}, spurious {s['spurious_new_findings']} -> eval/results.md")
