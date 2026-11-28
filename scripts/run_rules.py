"""Run all checks on dprlens.db -> summary, findings.json, findings.xlsx (both gitignored: they hold sample data).

  python scripts/run_rules.py [--db dprlens.db]
"""
import argparse, json, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dprlens import report
from dprlens.load import load
from dprlens.observations import SEV_ORDER
from dprlens.rules import run_all

ap = argparse.ArgumentParser()
ap.add_argument("--db", default="dprlens.db")
data = load(ap.parse_args().db)
print("loaded:", {k: len(v) for k, v in data.items()})
findings = run_all(data)

counts = Counter((f.rule, f.severity) for f in findings)
sevs = sorted(SEV_ORDER, key=SEV_ORDER.get)
print(f"\n{'rule':28}" + "".join(f"{s:>10}" for s in sevs) + f"{'total':>8}")
for rule in sorted({f.rule for f in findings}):
    row = [counts[(rule, s)] for s in sevs]
    print(f"{rule:28}" + "".join(f"{n:>10}" for n in row) + f"{sum(row):>8}")
print(f"{'ALL':28}" + "".join(f"{sum(counts[(r, s)] for r in {f.rule for f in findings}):>10}" for s in sevs) + f"{len(findings):>8}")

Path("findings.json").write_text(json.dumps([f.model_dump() for f in findings], indent=1), encoding="utf-8")
report.to_excel(findings, "findings.xlsx")
print(f"\n{len(findings)} findings -> findings.json, findings.xlsx   (dropped findings: logs/dropped_findings.jsonl)")
print("\nTop 10:")
for f in findings[:10]:
    e = f.evidence[0]
    print(f"[{f.severity}] {f.message}\n    {f.extracted}\n    evidence: {e.doc} p.{e.page} {e.ref}  [id {f.id}]")
