"""Rule 2: schedule consistency. The technical schedule's structures must agree with every other
document that lists structures. One structure -> one finding listing all its differences."""
from collections import defaultdict
from rapidfuzz import fuzz
from .. import config
from ..models import Finding
from ..normalize import kind_family

RULE = "schedule_consistency"
SUBTYPES = {"box culvert", "pipe culvert", "slab culvert", "major bridge", "minor bridge"}
SEV = {"Critical": 0, "Major": 1, "Minor": 2, "Advisory": 3}


def _label(s):
    return f"{s.kind_raw or s.kind} at km {s.chainage_km:.3f}"


def _match(a_list, b_list):
    """One-to-one match by chainage within tolerance; closest first, name similarity breaks ties.
    -> (pairs, unmatched a, unmatched b)"""
    cands = sorted(((round(abs(a.chainage_km - b.chainage_km), 3), -fuzz.ratio(a.name, b.name), i, j)
                    for i, a in enumerate(a_list) for j, b in enumerate(b_list)
                    if abs(a.chainage_km - b.chainage_km) <= config.CH_TOL_KM))
    used_a, used_b, pairs = set(), set(), []
    for _, _, i, j in cands:
        if i not in used_a and j not in used_b:
            used_a.add(i), used_b.add(j)
            pairs.append((a_list[i], b_list[j]))
    return (pairs, [a for i, a in enumerate(a_list) if i not in used_a],
            [b for j, b in enumerate(b_list) if j not in used_b])


def _diffs(a, b):
    """[(severity, text)] for every way the matched pair differs."""
    out = []
    shift = abs(a.chainage_km - b.chainage_km)
    if shift >= config.CH_SHIFT_MIN_KM:
        out.append(("Minor", f"chainage shifted {shift * 1000:.0f} m ({a.chainage_km:.3f} vs {b.chainage_km:.3f} km)"))
    if a.kind != b.kind and {a.kind, b.kind} <= SUBTYPES:  # generic "culvert" vs "box culvert" is not a conflict
        out.append(("Minor", f"type differs ({a.kind} vs {b.kind})"))
    for f, tol in config.DIM_TOL.items():
        x, y = getattr(a, f), getattr(b, f)
        name = f.rsplit("_", 1)[0]
        if x is None and y is None:
            continue
        if x is None or y is None:
            out.append(("Advisory", f"{name} given in only one document ({x if x is not None else y})"))
        elif abs(x - y) > tol:
            critical = f == "span_m" and abs(x - y) > config.SPAN_CRITICAL_PCT * abs(x or y)
            out.append(("Critical" if critical else "Major", f"{name} differs ({x:g} vs {y:g})"))
    return out


def _pair_finding(a, b, diffs):
    sev = min((s for s, _ in diffs), key=SEV.get)
    return Finding(rule=RULE, severity=sev, chainage_km=a.chainage_km,
                   message=f"{_label(a)}: {'; '.join(t for _, t in diffs)}.",
                   evidence=[a.source, b.source],
                   extracted=f"{a.source.doc}: {_label(a)} | {b.source.doc}: {_label(b)}",
                   requirement="Dimensions and chainages must agree across the schedule, report and drawings.",
                   action="Reconcile with the design drawings and correct the incorrect document.")


def _unmatched(s, other_doc, missing):
    where = f"not found in {other_doc}" if missing else f"is listed in {s.source.doc} but not in the technical schedule"
    return Finding(rule=RULE, severity="Major", chainage_km=s.chainage_km, message=f"{_label(s)} {where}.",
                   evidence=[s.source], extracted=f"{_label(s)} span {s.span_m}",
                   requirement="Every structure must appear consistently in the schedule and the report/drawings.",
                   action="Confirm the structure exists and add it to, or remove it from, the document concerned.")


def _count_findings(a_all, b_all, a_doc, b_doc):
    out = []
    for fam in sorted({kind_family(s.kind) for s in a_all} & {kind_family(s.kind) for s in b_all}):
        a = [s for s in a_all if kind_family(s.kind) == fam]
        b = [s for s in b_all if kind_family(s.kind) == fam]
        if len(a) != len(b):
            ev = {(s.source.doc, s.source.page, s.source.ref): s.source for s in a + b}  # one entry per page/table
            out.append(Finding(rule=RULE, severity="Major", message=f"Number of {fam} structures differs: {len(a)} in {a_doc} vs {len(b)} in {b_doc}.",
                               evidence=list(ev.values()), extracted=f"{len(a)} vs {len(b)}",
                               requirement="The count of each structure type must agree across documents.",
                               action="Reconcile the structure lists."))
    return out


def _compare(a_doc, b_doc, structs):
    a_all = [s for s in structs if s.source.doc == a_doc]
    b_all = [s for s in structs if s.source.doc == b_doc]
    out = _count_findings(a_all, b_all, a_doc, b_doc)
    fams = defaultdict(lambda: ([], []))
    for s in a_all:
        fams[kind_family(s.kind)][0].append(s)
    for s in b_all:
        fams[kind_family(s.kind)][1].append(s)
    for a_list, b_list in fams.values():
        pairs, miss_a, extra_b = _match(a_list, b_list)
        out += [_pair_finding(a, b, d) for a, b in pairs if (d := _diffs(a, b))]
        out += [_unmatched(a, b_doc, True) for a in miss_a] + [_unmatched(b, b_doc, False) for b in extra_b]
    return out


def _pairs(docs):
    """Technical schedules against every other doc with structures; two schedules are compared once."""
    base = [d for d in docs if any(h in d.lower() for h in config.SCHEDULE_DOC_HINTS)] or docs[:1]
    return [(a, b) for a in base for b in docs if b != a and not (b in base and b < a)]


def _unit_flags(structs):
    return [Finding(rule=RULE, severity="Advisory", chainage_km=s.chainage_km,
                    message=f"{_label(s)}: unit looks wrong for {', '.join(s.flags)} (value over {config.SPAN_MAX_PLAUSIBLE_M} m).",
                    evidence=[s.source], extracted=f"{s.span_m} / {s.width_m}",
                    requirement="Dimensions must be stated in a clear unit.", action="Check the unit in the source document.")
            for s in structs if s.flags]


def run(data):
    structs = data.get("structures", [])
    docs = sorted({s.source.doc for s in structs})
    out = _unit_flags(structs)
    for a, b in _pairs(docs):
        out += _compare(a, b, structs)
    return out
