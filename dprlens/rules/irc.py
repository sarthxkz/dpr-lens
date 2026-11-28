"""Rule-table driven checks. Edit irc_rules.yaml — no code change needed.
Fill in the real limits/clauses from the IRC codes yourself and verify them."""
import yaml
from pathlib import Path
from ..models import Finding

RULES_FILE = Path(__file__).parent.parent / "irc_rules.yaml"


def run(data):
    out = []
    rules = yaml.safe_load(RULES_FILE.read_text()) or []
    params = {p.name: p for p in data.get("params", [])}
    for r in rules:
        p = params.get(r["param"])
        if p is None:
            continue
        ok = p.value >= r["min"] if "min" in r else p.value <= r["max"]
        if not ok:
            out.append(Finding(
                rule="irc_" + r["param"], severity=r.get("severity", "Major"),
                message=r["message"], evidence=[p.source],
                extracted=f"{r['param']} = {p.value} {p.unit}",
                requirement=r["clause"], action=r["action"],
            ))
    return out
