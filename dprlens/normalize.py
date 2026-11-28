"""Parse and normalise messy DPR strings. Pure functions: input that can't be read returns None
(or a flag), never a guess."""
import re

_NUM_RANGE = re.compile(r"^\D*\d[\d,]*(?:\.\d+)?\s*(?:-|–|to)\s*\d", re.I)
_NUM = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?|[-+]?\.\d+")
_PREFIX = r"(?:(?:km|ch|chainage)\.?\s*)*"
_PLUS = re.compile(rf"^\s*{_PREFIX}(\d+)\s*\+\s*(\d{{1,3}}(?:\.\d+)?)\s*m?\s*$", re.I)
_PLAIN = re.compile(rf"^\s*{_PREFIX}(\d+(?:\.\d+)?)\s*(km|m)?\s*$", re.I)
_RANGE = re.compile(r"\s+to\s+|\s*[–—~]\s*|\s+-\s+|(?<=\d)-(?=\d|\s*km)", re.I)


def parse_number(x):
    """'1,23,456.50' -> 123456.5, 'Rs. 1,234/-' -> 1234.0, '3.0 m' -> 3.0, '(1,234)' -> -1234.0, '-' -> None."""
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip()
    if _NUM_RANGE.match(s):  # '80-100 kmph' is a range: no single number, and taking 80 would be a guess
        return None
    m = _NUM.search(s)
    if not m:
        return None
    v = float(m.group().replace(",", ""))
    return -abs(v) if s.startswith("(") and ")" in s else v


def parse_chainage(x):
    """'12+340', 'Km 12+340', '12.340', '12340 m' -> 12.34 (km). None if it isn't one clear chainage.
    A bare number of 1000 or more with no unit is None: it could be metres or km, and we don't guess."""
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return float(x)
    s = str(x).replace(",", "")
    if m := _PLUS.match(s):
        return int(m[1]) + float(m[2]) / 1000
    if m := _PLAIN.match(s):
        v, unit = float(m[1]), (m[2] or "").lower()
        if unit == "m":
            return v / 1000
        return v if unit == "km" or v < 1000 else None
    return None


def parse_chainage_range(x):
    """'12+340 to 13+500' -> (12.34, 13.5); a single chainage -> (km, None); unreadable -> None."""
    parts = [p for p in _RANGE.split(str(x).strip()) if p.strip()]
    vals = [parse_chainage(p) for p in parts]
    if len(vals) == 1 and vals[0] is not None:
        return vals[0], None
    if len(vals) == 2 and None not in vals:
        return vals[0], vals[1]
    return None


# first match wins, so specific names come before generic ones
_KINDS = [
    ("ROB", r"\brob\b|road over ?bridge|rail(?:way)? over ?bridge"),
    ("RUB", r"\brub\b|road under ?bridge|rail(?:way)? under ?bridge"),
    ("VUP", r"\bvup\b|vehicular underpass|vehicle underpass"),
    ("PUP", r"\bpup\b|pedestrian underpass"),
    ("CUP", r"\bcup\b|cattle underpass"),
    ("underpass", r"underpass"),
    ("flyover", r"fly ?over"),
    ("major bridge", r"major\s+bridge"),
    ("minor bridge", r"minor\s+bridge"),
    ("bridge", r"\bbridge\b"),
    ("box culvert", r"box\s*culvert|\bbox\b"),
    ("pipe culvert", r"pipe|hume"),
    ("slab culvert", r"slab"),
    ("culvert", r"culvert|\bcd\b"),
]
FAMILY = {"major bridge": "bridge", "minor bridge": "bridge", "box culvert": "culvert",
          "pipe culvert": "culvert", "slab culvert": "culvert"}


def normalize_kind(text):
    """-> (canonical kind, original text). Unknown names stay as their lowercase text."""
    t = str(text or "").strip()
    for kind, pat in _KINDS:
        if re.search(pat, t, re.I):
            return kind, t
    return (t.lower() or "unknown"), t


def kind_family(kind):
    """Kinds that may legitimately be called different things in different documents match as one family."""
    return FAMILY.get(kind, kind)


_TO_M = {"m": 1, "mt": 1, "mtr": 1, "metre": 1, "meter": 1, "mm": 0.001, "cm": 0.01, "km": 1000}


def to_metres(value, unit):
    """-> (metres, flag). A blank or unknown unit gives (None, flag): ambiguous, so not converted."""
    u = str(unit or "").strip().lower().rstrip(".")
    if value is None:
        return None, None
    if not u:
        return None, "ambiguous_unit"
    if u not in _TO_M:
        return None, f"unknown_unit:{u}"
    return value * _TO_M[u], None


def parse_dimension(text, default_unit=None):
    """'3.0 m' -> (3.0, None); '3000 mm' -> (3.0, None); '3.0' with no default unit -> (None, 'ambiguous_unit')."""
    v = parse_number(text)
    if v is None:
        return None, None
    m = re.search(r"\d\s*(mm|cm|km|m)\b", str(text), re.I)
    return to_metres(v, m[1] if m else default_unit)


_UNIT_ALIASES = {"cum": "cum", "m3": "cum", "sqm": "sqm", "sqmt": "sqm", "m2": "sqm",
                 "rmt": "rm", "rm": "rm", "mtr": "rm", "no": "nos", "nos": "nos", "number": "nos",
                 "mt": "tonne", "tonne": "tonne", "kg": "kg", "km": "km", "hectare": "ha", "ha": "ha"}


def normalize_unit(u):
    """BOQ unit spellings -> one form ('Sqmt', 'sq.m', 'm2' -> 'sqm'). Unknown units are lower-cased as-is."""
    s = re.sub(r"[\s.]", "", str(u or "").lower())
    return _UNIT_ALIASES.get(s, s)
