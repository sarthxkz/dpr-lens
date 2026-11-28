"""Sample findings (spread across rules and severities) into verification.xlsx for hand-checking.
Mark each: True positive / False positive / Extraction error. Gitignored: it holds sample data.

  python scripts/verify_sheet.py [--n 20] [--seed 1]      (reads findings.json from scripts/run_rules.py)
"""
import argparse, json, random
from collections import defaultdict
from itertools import zip_longest
import openpyxl
from openpyxl.styles import Alignment, Font
from openpyxl.worksheet.datavalidation import DataValidation

ap = argparse.ArgumentParser()
ap.add_argument("--n", type=int, default=20)
ap.add_argument("--seed", type=int, default=1)
a = ap.parse_args()
findings = json.load(open("findings.json", encoding="utf-8"))
rng = random.Random(a.seed)

groups = defaultdict(list)  # one group per (rule, severity); take one from each in turn until n are picked
for f in findings:
    groups[(f["rule"], f["severity"])].append(f)
for g in groups.values():
    rng.shuffle(g)
order = sorted(groups.values(), key=lambda g: (g[0]["severity"] != "Critical", g[0]["severity"] != "Major", g[0]["rule"]))
picked = [f for row in zip_longest(*order) for f in row if f][: a.n]

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "verify"
head = ["#", "Id", "Severity", "Rule", "Observation", "Extracted value", "Where to look", "Evidence text", "Verdict", "Notes"]
ws.append(head)
for i, f in enumerate(picked, 1):
    where = "\n".join(f"{e['doc']}  ->  " + (f"sheet/cell {e['ref']}" if e["page"] == 0 else f"page {e['page']} {e['ref']}") for e in f["evidence"])
    ws.append([i, f["id"], f["severity"], f["rule"], f["message"], f["extracted"], where,
               "\n".join(e["raw"] for e in f["evidence"] if e["raw"]), None, None])
for c in ws[1]:
    c.font = Font(bold=True)
for col, w in zip("ABCDEFGHIJ", (4, 12, 10, 24, 50, 40, 55, 55, 20, 40)):
    ws.column_dimensions[col].width = w
for row in ws.iter_rows(min_row=2):
    for c in row:
        c.alignment = Alignment(wrap_text=True, vertical="top")
dv = DataValidation(type="list", formula1='"True positive,False positive,Extraction error"', allow_blank=True)
ws.add_data_validation(dv)
dv.add(f"I2:I{len(picked) + 1}")
ws.freeze_panes = "A2"
wb.save("verification.xlsx")
print(f"{len(picked)} of {len(findings)} findings -> verification.xlsx")
for (rule, sev), g in sorted(groups.items()):
    print(f"  {rule:28}{sev:10} in sheet: {sum(f in picked for f in g)} / {len(g)}")
