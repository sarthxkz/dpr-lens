"""One command for the whole evaluation:  python -m eval.run_all [--seed 42]
Builds eval.db with injected errors, scores them, exports the files you label by hand, writes results.md."""
import argparse
from . import extraction_eval, inject, score


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--db", default="dprlens.db")
    a = ap.parse_args()
    g = inject.build(a.db, a.seed)
    print(f"A. injected {sum(not m['decoy'] for m in g['mutations'])} errors + {sum(m['decoy'] for m in g['mutations'])} decoys (seed {a.seed})")
    s = score.summarize(score.score_injection())
    score.write_results(s, score.baseline_precision(), extraction_eval.compute(), score.runtime_summary())
    print(f"   recall {s['detected']}/{s['injections']} ({s['recall']:.0%}), decoy false positives {s['decoy_false_positives']}/{s['decoys']}, "
          f"other unexpected findings {s['spurious_new_findings']}")
    print(f"B. baseline findings to label: {score.export_baseline(a.db)} rows")
    print("C. extraction labels:", extraction_eval.make(a.db))
    print("\nManual steps:")
    print("  1. Label eval/baseline_findings.csv  (label = TP / FP / unclear)         then: python -m eval.score --baseline")
    print("  2. Label eval/extraction_labels.csv  (correct = Y/N, wrong_field, notes)  then: python -m eval.score")
    print("Results: eval/results.md, eval/results.json, eval/ground_truth.json")


if __name__ == "__main__":
    main()
