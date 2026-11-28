"""Rule 3: BOQ checks. Arithmetic, totals, duplicates, zero/negative values, unit consistency.
Items are only compared within one 'scope' (document + spreadsheet sheet): the same MoRTH item recurring
across different sub-estimates is normal, not a duplicate."""
from collections import defaultdict
from rapidfuzz import fuzz
from .. import config
from ..models import Finding
from ..normalize import normalize_unit


def _scope(it):
    return it.source.doc, it.source.ref.split("!")[0] if "!" in it.source.ref else ""


def _f(rule, severity, message, items, extracted, requirement, action):
    return Finding(rule=rule, severity=severity, message=message, evidence=[i.source for i in items],
                   extracted=extracted, requirement=requirement, action=action)


def _tol(x):
    return max(config.BOQ_ABS_TOL, config.BOQ_REL_TOL * abs(x))


def _arithmetic(items):
    out = []
    for it in items:
        calc = round(it.qty * it.rate, 2)
        diff = abs(calc - it.amount)
        if diff > _tol(calc):
            sev = "Critical" if diff > config.BOQ_CRITICAL_PCT * abs(it.amount) else "Major"
            out.append(_f("boq_arithmetic", sev, f"Item {it.code}: quantity x rate does not equal the amount.", [it],
                          f"{it.qty:g} x {it.rate:g} = {calc:,.2f}, stated {it.amount:,.2f}",
                          "Amount must equal quantity x rate.", "Correct the amount or the underlying quantity/rate."))
    return out


def _totals(items, all_rows):
    """A 'Sub total' sums the items since the previous sub total; a 'Total'/'Grand total' sums every item above it."""
    out, since, grand = [], 0.0, 0.0
    for it in all_rows:
        if not it.is_total:
            since += it.amount
            grand += it.amount
            continue
        sub = "sub" in it.description.lower() or "sub" in it.code.lower()
        expected = since if sub else grand
        if abs(expected - it.amount) > _tol(expected):
            out.append(_f("boq_total", "Critical", f"{it.description.strip() or it.code}: stated total does not match the sum of the items.", [it],
                          f"items sum to {expected:,.2f}, stated {it.amount:,.2f}",
                          "A total must equal the sum of its items.", "Correct the total or the item amounts."))
        if sub:
            since = 0.0
    return out


def _dup_codes(items):
    groups = defaultdict(list)
    for it in items:
        groups[_scope(it) + (it.code.strip().lower(),)].append(it)
    return [_f("boq_duplicate", "Major", f"BOQ item {g[0].code} appears {len(g)} times.", g,
               ", ".join(f"{i.qty:g} {i.unit}" for i in g), "Each BOQ item should appear once.",
               "Merge or justify the duplicate entries.") for g in groups.values() if len(g) > 1]


def _dup_descriptions(items):
    """Same wording under different codes (rapidfuzz ratio >= config.BOQ_FUZZY)."""
    out, by_scope = [], defaultdict(list)
    for it in items:
        by_scope[_scope(it)].append(it)
    for group in by_scope.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a.code.strip().lower() != b.code.strip().lower() and \
                        fuzz.ratio(a.description.lower(), b.description.lower()) >= config.BOQ_FUZZY:
                    if abs(a.rate - b.rate) > config.BOQ_REL_TOL * max(abs(a.rate), abs(b.rate)):
                        continue  # different rates: MoRTH variants (e.g. soil vs rock excavation), not a duplicate
                    out.append(_f("boq_description_duplicate", "Major",
                                  f"Items {a.code} and {b.code} have the same description and rate under different codes.",
                                  [a, b], f"{a.description[:70]} | rate {a.rate:g}",
                                  "One work item should carry one code.", "Check whether this is a duplicate entry."))
    return out


def _zero_negative(items):
    """Negative quantity or rate: Major. Zero is not an error by itself (provisional / nil / optional items):
    a zero quantity or rate is only an Advisory when the line still carries an amount; zero with zero amount is skipped."""
    out = []
    for it in items:
        neg = [n for n, v in (("quantity", it.qty), ("rate", it.rate)) if v < 0]
        zero = [n for n, v in (("quantity", it.qty), ("rate", it.rate)) if v == 0]
        if neg:
            out.append(_f("boq_zero_negative", "Major", f"Item {it.code}: {' and '.join(neg)} is negative.", [it],
                          f"qty {it.qty:g}, rate {it.rate:g}", "Quantities and rates must not be negative.",
                          "Correct the quantity/rate."))
        elif zero and it.amount != 0:
            out.append(_f("boq_zero_negative", "Advisory", f"Item {it.code}: {' and '.join(zero)} is zero but the amount is {it.amount:,.2f}.",
                          [it], f"qty {it.qty:g}, rate {it.rate:g}, amount {it.amount:,.2f}",
                          "A line with zero quantity or rate should carry no amount.", "Check the quantity, rate and amount."))
    return out


def _unit_consistency(items):
    groups = defaultdict(list)
    for it in items:
        groups[(it.code.strip().lower(), it.description.strip().lower()[:40])].append(it)
    out = []
    for g in groups.values():
        units = {normalize_unit(i.unit) for i in g if i.unit}
        if len(units) > 1:
            first = {}
            for i in g:
                first.setdefault(normalize_unit(i.unit), i)
            out.append(_f("boq_unit_inconsistency", "Minor", f"Item {g[0].code} is measured in different units: {', '.join(sorted(units))}.",
                          list(first.values()), " vs ".join(sorted(units)), "The same item must use one unit.",
                          "Confirm the correct unit and make the entries consistent."))
    return out


def run(data):
    rows = data.get("boq", [])
    items = [i for i in rows if not i.is_total]
    by_scope = defaultdict(list)
    for r in rows:
        by_scope[_scope(r)].append(r)
    totals = [f for scope_rows in by_scope.values() for f in _totals(items, scope_rows)]
    return (_arithmetic(items) + totals + _dup_codes(items) + _dup_descriptions(items)
            + _zero_negative(items) + _unit_consistency(items))
