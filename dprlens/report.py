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
    df = to_dataframe(findings)
    df.insert(0, "Id", [f.id for f in findings])
    df["Evidence text"] = ["; ".join(s.raw for s in f.evidence if s.raw) for f in findings]
    df.to_excel(path, index=False)
