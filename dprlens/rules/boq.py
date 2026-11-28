from collections import defaultdict
from ..models import Finding


def run(data):
    out = []
    seen = defaultdict(list)
    for it in data.get("boq", []):
        calc = round(it.qty * it.rate, 2)
        if abs(calc - it.amount) > max(1.0, 0.001 * abs(calc)):
            out.append(Finding(
                rule="boq_arithmetic", severity="Major",
                message=f"Item {it.code}: qty x rate != amount.",
                evidence=[it.source],
                extracted=f"{it.qty} x {it.rate} = {calc}, stated {it.amount}",
                requirement="Amount must equal quantity x rate.",
                action="Correct the amount or the underlying qty/rate.",
            ))
        seen[(it.code, it.description.strip().lower())].append(it)
    for (code, _), items in seen.items():
        if len(items) > 1:
            out.append(Finding(
                rule="boq_duplicate", severity="Minor",
                message=f"BOQ item {code} appears {len(items)} times.",
                evidence=[i.source for i in items],
                extracted=", ".join(f"{i.qty} {i.unit}" for i in items),
                requirement="Each BOQ item should appear once.",
                action="Merge or justify the duplicate entries.",
            ))
    return out
