"""DB rows -> the dict of Pydantic objects the rules expect, with normalisation applied.
Evidence text: the original table row from ingest's parse cache when found, else the stored values."""
import json, re, sqlite3
from functools import lru_cache
from pathlib import Path
from . import config, db, ingest
from .models import BoqItem, Param, Segment, Source, Structure
from .normalize import normalize_kind, parse_chainage, parse_number

TOTAL = re.compile(r"^\s*(sub[\s-]*total|grand\s+total|total)\b", re.I)


@lru_cache(maxsize=None)
def _cached_pages(doc):
    f = ingest.CACHE / f"chunks_{re.sub(r'\W+', '_', Path(doc).stem)}.json"
    return json.loads(f.read_text())["pages"] if f.exists() else {}


def _row_text(doc, page, token):
    """The source table row on that page containing `token`, as ' | '-joined cells."""
    for table in _cached_pages(doc).get(str(page), {}).get("tables", []):
        for row in table:
            text = " | ".join(c for c in row if c)
            if token in text:
                return text
    return ""


def _ch_token(km):
    """117.96 -> '117+960', the way chainages are printed."""
    return f"{int(km)}+{round((km - int(km)) * 1000):03d}"


def _param_raw(r):
    """Source row for a param: found by its chainage form (e.g. '172+898') or a specific number ('56.228');
    short numbers like '4' would match the wrong row, so those fall back to the stored values."""
    v, tokens = parse_number(r["value"]), []
    if v is not None and r["name"].endswith("_km") and v != int(v):
        tokens.append(_ch_token(v))
    if v is not None and len(f"{v:g}") >= 4:
        tokens.append(f"{v:g}")
    found = next((t for t in (_row_text(r["doc"], r["page"], tok) for tok in tokens) if t), "")
    return found or f"{r['name']} = {r['value']} {r['unit'] or ''}".strip() + " (stored values)"


def _src(r, raw):
    return Source(doc=r["doc"], page=r["page"], ref=r["ref"] or "", raw=raw)


def _km(v):
    return v if isinstance(v, (int, float)) else parse_chainage(v)


def _structure(r):
    kind, kind_raw = normalize_kind(r["kind"])
    km = _km(r["chainage_km"])
    dims = {f: parse_number(r[f]) for f in ("span_m", "width_m")}  # DB columns are metres by definition
    flags = [f"{f}_unit_suspect" for f, v in dims.items() if v is not None and v > config.SPAN_MAX_PLAUSIBLE_M]
    raw = _row_text(r["doc"], r["page"], _ch_token(km)) or f"{kind_raw} | km {km:.3f} | span {dims['span_m']} | width {dims['width_m']} (stored values)"
    n = parse_number(r["count"])
    return Structure(kind=kind, kind_raw=kind_raw, chainage_km=km, count=None if n is None else int(n),
                     flags=flags, source=_src(r, raw), **dims)


def _boq(r):
    raw = f"{r['code']} | {(r['description'] or '')[:80]} | {r['unit']} | qty {r['qty']} | rate {r['rate']} | amount {r['amount']} (stored values)"
    return BoqItem(code=str(r["code"]), description=r["description"] or "", unit=r["unit"] or "",
                   qty=parse_number(r["qty"]), rate=parse_number(r["rate"]), amount=parse_number(r["amount"]),
                   is_total=bool(TOTAL.match(r["description"] or "") or TOTAL.match(str(r["code"]))), source=_src(r, raw))


def load(path="dprlens.db"):
    con = db.connect(path)
    con.row_factory = sqlite3.Row
    try:
        rows = lambda t: con.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall()
        return {
            "structures": [_structure(r) for r in rows("structures")],
            "boq": [_boq(r) for r in rows("boq_items")],
            "params": [Param(name=r["name"], value=parse_number(r["value"]), unit=r["unit"] or "",
                             source=_src(r, _param_raw(r))) for r in rows("params")],
            "segments": [Segment(start_km=_km(r["start_km"]), end_km=_km(r["end_km"]), label=r["label"] or "",
                                 source=_src(r, _row_text(r["doc"], r["page"], f"{_ch_token(_km(r['start_km']))} | {_ch_token(_km(r['end_km']))}")
                                             or f"{r['label'] or ''} km {r['start_km']} to {r['end_km']} (stored values)".strip()))
                         for r in rows("segments")],
        }
    finally:
        con.close()
