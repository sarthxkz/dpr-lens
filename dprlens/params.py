"""Param resolution: DB param names/units -> canonical names in canonical units, grouped by document.
Aliases and units live in config. An unclear unit is flagged and the value is NOT used."""
import re
from collections import defaultdict
from . import config
from .models import Finding, Param
from .normalize import to_metres


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def _canonical(name):
    n = _norm(name)
    return next((c for c, aliases in config.PARAM_ALIASES.items() if n == _norm(c) or n in map(_norm, aliases)), None)


def _unit_hint(name):
    """A unit written into the parameter name, e.g. 'Design Speed (km/h)' or 'Lane Width (m)'."""
    n = _norm(name)
    if "km h" in n or n.endswith(("kmph", "kph")):
        return "km/h"
    return "mm" if n.endswith(" mm") else "m" if n.endswith(" m") else ""


def _convert(canon, value, unit, name):
    """-> (value in the canonical unit, flag). No usable unit for a unit-bearing param -> (None, flag)."""
    want = config.PARAM_UNITS[canon]
    if not want:
        return value, None
    u = (unit or "").strip().lower() or _unit_hint(name)
    if not u:
        return None, "unit not stated"
    if want == "kmph":
        f = config.SPEED_UNITS.get(u)
        return (value * f, None) if f else (None, f"unit '{u}' not recognised")
    m, flag = to_metres(value, u)
    return (m, None) if flag is None else (None, f"unit '{u}' not recognised")


def resolve(params):
    """-> ({doc: {canonical name: Param in canonical unit}}, [Advisory findings for unclear units])."""
    per_doc, flags = defaultdict(dict), []
    for p in params:
        canon = _canonical(p.name)
        if canon is None:
            continue
        value, flag = _convert(canon, p.value, p.unit, p.name)
        if flag:
            flags.append(Finding(rule="irc_param_units", severity="Advisory", evidence=[p.source],
                                 message=f"Unit of '{p.name}' is unclear ({flag}); value not used in checks.",
                                 extracted=f"{p.name} = {p.value:g} {p.unit}".strip(),
                                 requirement="Parameters must state a clear unit.", action="Check the unit in the source document."))
        else:
            per_doc[p.source.doc].setdefault(canon, Param(name=canon, value=value, unit=config.PARAM_UNITS[canon] or p.unit, source=p.source))
    return per_doc, flags
