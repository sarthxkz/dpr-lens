"""Rule 1: chainage continuity. Segments per document must tile the stretch with no gaps or overlaps."""
from collections import defaultdict
from .. import config
from ..models import Finding

RULE = "chainage_continuity"


def _f(severity, message, evidence, extracted, action, km=None):
    return Finding(rule=RULE, severity=severity, message=message, evidence=evidence, extracted=extracted,
                   requirement="Project stretch must be fully covered by contiguous segments, without overlap.",
                   action=action, chainage_km=km)


def _clean(segs):
    """-> (usable segments, findings for malformed and duplicated ones)"""
    out, good, seen = [], [], defaultdict(list)
    for s in segs:
        if s.end_km < s.start_km:
            out.append(_f("Minor", f"Malformed segment: end km {s.end_km:.3f} is before start km {s.start_km:.3f}.",
                          [s.source], f"{s.start_km:.3f} -> {s.end_km:.3f} km", "Correct the segment chainages.", s.start_km))
        else:
            seen[(s.source.doc, round(s.start_km, 3), round(s.end_km, 3))].append(s)
    for (doc, a, b), group in seen.items():
        good.append(group[0])
        if len(group) > 1:
            out.append(_f("Minor", f"Segment km {a:.3f} to {b:.3f} appears {len(group)} times in {doc}.",
                          [g.source for g in group], f"{len(group)} identical entries", "Remove the repeated entry.", a))
    return good, out


def _contiguity(segs):
    by_doc = defaultdict(list)
    for s in segs:
        by_doc[s.source.doc].append(s)
    out = []
    for segs in by_doc.values():
        segs.sort(key=lambda s: s.start_km)
        for a, b in zip(segs, segs[1:]):
            gap = b.start_km - a.end_km
            if abs(gap) <= config.CONTIGUITY_TOL_KM:
                continue
            kind = "gap" if gap > 0 else "overlap"
            out.append(_f("Critical" if gap > 0 else "Major", f"Chainage {kind} of {abs(gap):.3f} km between segments.",
                          [a.source, b.source], f"{a.end_km:.3f} -> {b.start_km:.3f} km",
                          "Verify the segment limits and correct the chainages.", a.end_km))
    return out


def _stretch(data):
    """(start, end, evidence sources): from params if both are given, else the extent of all segments."""
    p = {x.name.lower(): x for x in data.get("params", [])}
    s = next((p[n] for n in config.STRETCH_START_PARAMS if n in p), None)
    e = next((p[n] for n in config.STRETCH_END_PARAMS if n in p), None)
    if s and e:
        return s.value, e.value, [s.source, e.source], True
    segs = data.get("segments", [])
    if not segs:
        return None
    return min(x.start_km for x in segs), max(x.end_km for x in segs), [], False


def _coverage(segs, stretch):
    """Each document's first/last segment must reach the project stretch given in params."""
    start, end, ev, explicit = stretch
    if not explicit:
        return []
    out = []
    for doc in sorted({s.source.doc for s in segs}):
        mine = sorted((s for s in segs if s.source.doc == doc), key=lambda s: s.start_km)
        first, last = mine[0], mine[-1]
        for label, seg, have, want, short in (("start", first, first.start_km, start, first.start_km - start),
                                              ("end", last, last.end_km, end, end - last.end_km)):
            if abs(short) > config.CONTIGUITY_TOL_KM:  # short > 0: segments don't reach the project limit
                out.append(_f("Critical" if short > 0 else "Major",
                              f"Stretch {label} in {doc} is km {have:.3f}, project stretch {label} is km {want:.3f}.",
                              [seg.source] + ev, f"{have:.3f} vs {want:.3f} km",
                              "Confirm the stretch limits against the project definition.", want))
    return out


def _structures_outside(data, stretch):
    start, end, ev, _ = stretch
    return [_f("Major", f"{s.kind_raw or s.kind} at km {s.chainage_km:.3f} lies outside the project stretch km {start:.3f}-{end:.3f}.",
               [s.source] + ev, f"km {s.chainage_km:.3f}", "Check the structure chainage or the stretch limits.", s.chainage_km)
            for s in data.get("structures", [])
            if s.chainage_km < start - config.CH_TOL_KM or s.chainage_km > end + config.CH_TOL_KM]


def run(data):
    segs, out = _clean(data.get("segments", []))
    out += _contiguity(segs)
    if stretch := _stretch({**data, "segments": segs}):
        out += _coverage(segs, stretch) + _structures_outside(data, stretch)
    return out
