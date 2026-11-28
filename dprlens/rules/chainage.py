from ..models import Finding

TOL = 0.001  # km


def run(data):
    """Segments (per document) must be contiguous: no gaps, no overlaps."""
    out = []
    by_doc = {}
    for s in data.get("segments", []):
        by_doc.setdefault(s.source.doc, []).append(s)
    for doc, segs in by_doc.items():
        segs.sort(key=lambda s: s.start_km)
        for a, b in zip(segs, segs[1:]):
            gap = b.start_km - a.end_km
            if abs(gap) <= TOL:
                continue
            kind = "gap" if gap > 0 else "overlap"
            out.append(Finding(
                rule="chainage_continuity",
                severity="Critical" if kind == "gap" else "Major",
                message=f"Chainage {kind} of {abs(gap):.3f} km between segments.",
                evidence=[a.source, b.source],
                extracted=f"{a.end_km:.3f} -> {b.start_km:.3f} km",
                requirement="Project stretch must be fully covered without overlap.",
                action="Verify segment limits and correct the chainages.",
            ))
    return out
