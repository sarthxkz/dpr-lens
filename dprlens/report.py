import pandas as pd


def to_dataframe(findings):
    rows = []
    for f in findings:
        rows.append({
            "Severity": f.severity, "Rule": f.rule, "Observation": f.message,
            "Extracted value": f.extracted, "Requirement": f.requirement,
            "Evidence": "; ".join(f"{s.doc} p.{s.page} {s.ref}".strip() for s in f.evidence),
            "Suggested action": f.action, "Status": f.status,
        })
    return pd.DataFrame(rows)


def to_excel(findings, path):
    to_dataframe(findings).to_excel(path, index=False)
