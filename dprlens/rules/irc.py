"""Rule-table driven checks (see irc_rules.yaml for the format). Never invents a limit: a rule whose limit
is blank is skipped, and an unverified rule's findings are labelled and capped at Advisory."""
import yaml
from .. import config, params
from ..models import Finding, Source

PENDING = "Rule value pending verification"
REQUIRED_KEYS = ("id", "clause", "source", "verified", "message", "action")


def load_rules():
    rules = yaml.safe_load(config.IRC_RULES_FILE.read_text(encoding="utf-8")) or []
    for r in rules:
        missing = [k for k in REQUIRED_KEYS if k not in r]
        if missing:
            raise ValueError(f"irc_rules.yaml: rule {r.get('id', '?')} lacks {missing}")
    return rules


def _needed(r):
    if "product_of" in r:
        return [*r["product_of"], r["target"]]
    return [r["param"], *([r["by"]] if "by" in r else []), *([r["when"]["param"]] if "when" in r else [])]


def _limit(r, p):
    """The numeric limit that applies, or None if the rule is not configured / not applicable."""
    if "table" in r:
        table = {float(k): v for k, v in (r["table"] or {}).items()}
        return table.get(float(p[r["by"]].value))
    return r.get("min") if "min" in r else r.get("max")


def _violation(r, p):
    """-> (what was found, what was required) if violated, else None."""
    tol = r.get("tolerance") or 0
    if "product_of" in r:
        a, b = (p[n].value for n in r["product_of"])
        t = p[r["target"]].value
        if abs(t - a * b) > tol:
            return f"{r['target']} = {t:g} m, but {r['product_of'][0]} x {r['product_of'][1]} = {a:g} x {b:g} = {a * b:g}", f"within {tol:g} of {a * b:g}"
        return None
    if "when" in r and p[r["when"]["param"]].value != r["when"]["equals"]:
        return None
    limit = _limit(r, p)
    if limit is None:
        return None
    v = p[r["param"]].value
    is_min = r.get("compare", "min" if "min" in r else "max") == "min"
    if (v < limit - tol) if is_min else (v > limit + tol):
        return f"{r['param']} = {v:g}", f"{'at least' if is_min else 'at most'} {limit:g}"
    return None


def _finding(r, p, found, required):
    verified = bool(r["verified"])
    note = "" if verified else f"[{PENDING}] "
    return Finding(rule="irc_" + r["id"], severity=r.get("severity", "Major") if verified else "Advisory",
                   message=f"{note}{r['message']}", extracted=found,
                   evidence=[p[n].source for n in _needed(r) if n in p],
                   requirement=f"{note}{r['clause']}: {required}. Source: {r['source']}", action=r["action"])


def _not_found(r, per_doc, data):
    """Advisory for a required rule whose params are missing. Evidence = where we looked (a cell/page-0 'not found' marker)."""
    have = {n for p in per_doc.values() for n in p}
    missing = [n for n in _needed(r) if n not in have]
    docs = sorted({x.source.doc for k in ("params", "structures", "boq", "segments") for x in data.get(k, [])})
    return Finding(rule="irc_" + r["id"], severity="Advisory",
                   message=f"{', '.join(missing) or 'Needed parameters'} not found in the DPR (same document), cannot verify rule '{r['id']}'.",
                   extracted="not found", requirement=f"{r['clause']}. Source: {r['source']}",
                   action="Locate the parameter in the DPR and add it, or confirm it is not stated.",
                   evidence=[Source(doc=d, page=0, ref="parameter not found") for d in docs])


def rule_status():
    """[(id, configured, verified)] for the UI: configured = a limit has actually been filled in."""
    return [(r["id"], "product_of" in r or bool(r.get("table")) or r.get("min") is not None or r.get("max") is not None,
             bool(r["verified"])) for r in load_rules()]


def run(data, disabled=()):
    per_doc, out = params.resolve(data.get("params", []))
    for r in load_rules():
        if r["id"] in disabled:
            continue
        hits = [p for p in per_doc.values() if all(n in p for n in _needed(r))]
        if not hits and r.get("required"):
            out.append(_not_found(r, per_doc, data))
        for p in hits:
            if v := _violation(r, p):
                out.append(_finding(r, p, *v))
    return out
