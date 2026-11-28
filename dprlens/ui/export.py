"""Observation export: Excel and CSV with review status and comments."""
import io
import pandas as pd

COLUMNS = ["ID", "Severity", "Rule", "Observation", "Extracted value", "Requirement/clause",
           "Evidence (doc/page/ref)", "Suggested action", "Review status", "Comment", "Key"]


def _evidence(f):
    return "; ".join(f"{s.doc} {s.ref}".strip() if s.page == 0 else f"{s.doc} p.{s.page} {s.ref}".strip() for s in f.evidence)


def serials(findings):
    """Short display ids F-001, F-002... in the given order (severity, then document). Reviews stay keyed by the hash."""
    return {f.id: f"F-{i:03d}" for i, f in enumerate(findings, 1)}


def to_df(findings, reviews, reviewed_only=False, serial=None):
    rows = []
    for f in findings:
        r = reviews.get(f.id, {})
        status = r.get("status", "Pending")
        if reviewed_only and status == "Pending" and not r.get("comment"):
            continue
        obs = f.message + ("\n" + "\n".join(f.items) if f.items else "")  # exports list every grouped item
        rows.append([(serial or {}).get(f.id, f.id), f.severity, f.rule, obs, f.extracted, f.requirement, _evidence(f), f.action,
                     status, r.get("comment", ""), f.id])
    return pd.DataFrame(rows, columns=COLUMNS)


def to_excel_bytes(df):
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    return buf.getvalue()


def to_csv_bytes(df):
    return df.to_csv(index=False).encode("utf-8-sig")  # BOM so Excel opens non-ASCII text correctly
