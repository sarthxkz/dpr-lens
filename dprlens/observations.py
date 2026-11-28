"""Findings pipeline: evidence guard -> stable ids -> dedupe -> sort. Messages are templates, never LLM text."""
import hashlib, json
from collections import defaultdict
from . import config
from .models import Finding

RULE_LABELS = {
    "boq_zero_negative": "zero or negative quantity/rate", "boq_arithmetic": "quantity x rate not equal to amount",
    "boq_duplicate": "duplicated item codes", "boq_description_duplicate": "the same description under different codes",
    "boq_unit_inconsistency": "inconsistent units", "boq_total": "totals not matching their items",
    "chainage_continuity": "chainage continuity issues", "schedule_consistency": "schedule mismatches",
}

SEV_ORDER = {"Critical": 0, "Major": 1, "Minor": 2, "Advisory": 3}


def _evidence_problem(f):
    """Why this finding can't be shown to an officer, or None. A spreadsheet cell (page 0) is valid if it has a ref."""
    if not f.evidence:
        return "no evidence"
    for s in f.evidence:
        if not s.doc:
            return "evidence without a document"
        if s.page < 0 or (s.page == 0 and not s.ref):
            return "evidence without a page"
    return None


def _id(f):
    key = "|".join([f.rule, f.message] + [f"{s.doc}:{s.page}:{s.ref}" for s in f.evidence])
    return hashlib.sha1(key.encode()).hexdigest()[:10]


def _log_dropped(f, reason):
    config.DROPPED_LOG.parent.mkdir(exist_ok=True)
    with config.DROPPED_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"reason": reason, "finding": f.model_dump()}) + "\n")


def _where(s):
    return f"{s.doc} {s.ref}" if s.page == 0 else f"{s.doc} p.{s.page} {s.ref}".strip()


def _group(findings):
    """More than config.GROUP_OVER findings of one rule in one document -> one 'N items with ...' finding.
    Every member is listed in `items`, and all their evidence is kept, so each item still links to its page."""
    by = defaultdict(list)
    for f in findings:
        by[(f.rule, f.evidence[0].doc)].append(f)
    out = []
    for (rule, doc), fs in by.items():
        if len(fs) <= config.GROUP_OVER:
            out += fs
            continue
        evidence = list({(s.doc, s.page, s.ref): s for f in fs for s in f.evidence}.values())
        chs = [f.chainage_km for f in fs if f.chainage_km is not None]
        g = Finding(rule=rule, severity=min((f.severity for f in fs), key=SEV_ORDER.get),
                    message=f"{len(fs)} items with {RULE_LABELS.get(rule, rule.replace('_', ' '))} in {doc}.",
                    extracted="; ".join(f.extracted for f in fs), requirement=fs[0].requirement, action=fs[0].action,
                    evidence=evidence, chainage_km=min(chs) if chs else None,
                    items=[f"[{f.severity}] {f.message} ({'; '.join(_where(s) for s in f.evidence)})" for f in fs])
        out.append(g.model_copy(update={"id": _id(g)}))
    return out


def finalize(findings, group=True):
    """Drop (and log) findings without usable evidence, assign stable ids, remove duplicates,
    group large same-rule batches (unless group=False), sort by severity then document/chainage."""
    seen, out = set(), []
    for f in findings:
        if reason := _evidence_problem(f):
            _log_dropped(f, reason)
            continue
        f = f.model_copy(update={"id": _id(f)})
        if f.id not in seen:
            seen.add(f.id)
            out.append(f)
    if group:
        out = _group(out)
    return sorted(out, key=lambda f: (SEV_ORDER[f.severity], f.evidence[0].doc,
                                      f.chainage_km if f.chainage_km is not None else 1e9, f.message))
