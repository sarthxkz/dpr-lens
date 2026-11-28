"""Cross-document check: same structure must agree across schedule/report/drawing."""
from rapidfuzz import fuzz
from ..models import Finding

CH_TOL = 0.05  # km, chainages within 50 m treated as the same location


def run(data):
    out = []
    structs = data.get("structures", [])
    docs = sorted({s.source.doc for s in structs})
    if len(docs) < 2:
        return out
    base = [s for s in structs if s.source.doc == docs[0]]
    for a in base:
        for d in docs[1:]:
            others = [s for s in structs if s.source.doc == d and s.kind.lower() == a.kind.lower()]
            near = [o for o in others if abs(o.chainage_km - a.chainage_km) <= CH_TOL]
            if not near:
                out.append(Finding(
                    rule="schedule_consistency", severity="Major",
                    message=f"{a.kind} at km {a.chainage_km:.3f} not found in {d}.",
                    evidence=[a.source],
                    extracted=f"km {a.chainage_km:.3f}, span {a.span_m}",
                    requirement="Technical schedule must match report/drawings.",
                    action=f"Confirm the structure and update {d} or the schedule.",
                ))
                continue
            o = near[0]
            for field in ("span_m", "width_m"):
                x, y = getattr(a, field), getattr(o, field)
                if x is not None and y is not None and abs(x - y) > 0.01:
                    out.append(Finding(
                        rule="schedule_consistency", severity="Major",
                        message=f"{a.kind} km {a.chainage_km:.3f}: {field} differs.",
                        evidence=[a.source, o.source],
                        extracted=f"{a.source.doc}: {x} vs {o.source.doc}: {y}",
                        requirement="Dimensions must agree across documents.",
                        action="Reconcile the dimension with the design drawing.",
                    ))
    return out
