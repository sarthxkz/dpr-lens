"""LLM extraction -> validated, cached JSON. LLM never decides compliance."""
import hashlib, json, os, re
from pathlib import Path
import anthropic
from dotenv import load_dotenv
from .models import BoqItem, Param, Segment, Source, Structure

load_dotenv()  # no-op when .env is absent; must run before MODEL reads the env

CACHE = Path("cache")
REJECTS = Path("logs/rejected.jsonl")
MODEL = os.getenv("DPR_MODEL", "claude-sonnet-5-5")
# $ per million tokens (input, output): list prices as of 2026-11, check before trusting the estimate
PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0),
          "claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (0.10, 0.50)}
STATS = {"calls": 0, "cached": 0, "in": 0, "out": 0}

SYSTEM = ("You extract data from Indian highway DPR documents (NHAI schedules, reports). "
          "Reply with ONLY a valid JSON array. Do not invent values.")
_REFS = ("Tables are labelled like [p36 table 1]. Every row MUST carry \"page\" (integer) and \"ref\" "
         "(e.g. \"table 1\") copied from the label of the table it came from. Empty cells were dropped, "
         "so read values by header and position. Use null when a value is absent. "
         "Copy numbers exactly as printed; never compute, round or correct anything. "
         "Skip header rows, total rows and rows without the key value.")
PROMPTS = {
    "structures": (
        "These tables are from an NHAI technical schedule (proposed works). Extract each row describing a "
        "structure (culvert, bridge, underpass, ROB/RUB, ...). Typical columns: Sr. No | Design Chainage (km) | "
        "Skew Angle | Span Arrangement as 'Nos x Span (m)' | Vertical Clearance (m) | crossing type | Remarks. "
        "Return [{page, ref, kind, chainage, count, span_m, width_m}]: kind = lowercase structure type: the row's own type column if there is one "
        "('pipe culvert', 'box culvert'), else implied by the headers ('culvert', 'minor bridge', ...); chainage = EXACTLY as printed, e.g. \"117+960\"; "
        "count = number of spans/barrels (the 1 in '1 x 3.0'); span_m = span in metres (the 3.0); "
        "width_m only if the table has a width column, else null. " + _REFS),
    "boq": (
        "Extract BOQ rows. Return [{page, ref, code, description, unit, qty, rate, amount}]. " + _REFS),
    "params": (
        "Extract project / design parameters from summary and design-standard tables. Return [{page, ref, name, value, unit}]. "
        "Use these names where they apply: project_start_km and project_end_km (design chainages of the project stretch: value = "
        "the chainage EXACTLY as printed, e.g. \"116+670\", without place names), road_length_km, design_speed_kmph, "
        "lanes (number of lanes, e.g. 'Four-Lane' -> 4), lane_width_m, carriageway_width_m, min_curve_radius_m; otherwise a short "
        "snake_case name. value must be one number (or a chainage as above). If a value is a range such as '80-100 kmph', return "
        "two rows named <name>_min and <name>_max. Skip values with no number (e.g. 'Flexible Pavement'). " + _REFS),
    "segments": (
        "Extract project stretches/sections. Return [{page, ref, start, end, label}] where start and end are "
        "chainages EXACTLY as printed (e.g. \"117+960\"). " + _REFS),
}
MODELS = {"structures": Structure, "boq": BoqItem, "params": Param, "segments": Segment}
CH_FIELDS = {"structures": {"chainage": "chainage_km"}, "segments": {"start": "start_km", "end": "end_km"}}


def parse_chainage(s) -> float:
    """'117+960' -> 117.96 km. Plain numbers pass through; anything else raises ValueError."""
    m = re.fullmatch(r"\s*(?:km\.?\s*)?(\d+)\s*\+\s*(\d{1,3}(?:\.\d+)?)\s*", str(s), re.I)
    return int(m[1]) + float(m[2]) / 1000 if m else float(s)


def _reject(kind, doc, row, reason):
    REJECTS.parent.mkdir(exist_ok=True)
    with REJECTS.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": kind, "doc": doc, "row": row, "reason": reason}) + "\n")


def validate(kind, doc, raw, labels):
    """-> (valid model rows, number rejected). Values are never altered: a row that does not
    validate, or whose page/ref is not one of the chunk's labels, goes to logs/rejected.jsonl."""
    good, bad = [], 0
    labels = {(int(p), r) for p, r in labels}
    for r in raw:
        try:
            if not isinstance(r, dict):
                raise ValueError("row is not an object")
            page, ref = int(r["page"]), r["ref"]
            if (page, ref) not in labels:
                raise ValueError(f"page/ref {page}/{ref} is not in this chunk")
            fields = MODELS[kind].model_fields
            # null for an optional text field (e.g. a unit-less count) means "absent": use the field's empty default
            d = {k: v for k, v in r.items() if k not in ("page", "ref")
                 and not (v is None and k in fields and isinstance(fields[k].default, str))}
            for src, dst in CH_FIELDS.get(kind, {}).items():
                d[dst] = parse_chainage(d.pop(src))
            if kind == "params" and isinstance(d.get("value"), str) and "+" in d["value"]:
                d["value"] = parse_chainage(d["value"])  # a chainage param, e.g. project_start_km "116+670"
            good.append(MODELS[kind](**d, source=Source(doc=doc, page=page, ref=ref)))
        except (ValueError, TypeError, KeyError) as e:  # pydantic's ValidationError is a ValueError
            bad += 1
            _reject(kind, doc, r, str(e)[:300])
    return good, bad


def _call_gemini(user: str):
    from types import SimpleNamespace
    from google import genai
    from google.genai import errors
    try:
        client = genai.Client()  # reads GEMINI_API_KEY / GOOGLE_API_KEY; raises ValueError if neither is set
    except ValueError as e:
        raise PermissionError(str(e)) from e
    try:
        r = client.models.generate_content(model=MODEL, contents=user, config={
            "system_instruction": SYSTEM, "response_mime_type": "application/json", "max_output_tokens": 16000})
    except errors.APIError as e:
        if e.code == 404 or (e.code in (400, 401, 403) and "key" in str(e).lower()):  # config problem: stop the run
            raise PermissionError(str(e)) from e
        raise RuntimeError(str(e)) from e
    if r.text is None or r.candidates[0].finish_reason.name != "STOP":
        raise RuntimeError(f"finish_reason={r.candidates[0].finish_reason if r.candidates else 'none'}")
    u = r.usage_metadata
    return r.text, SimpleNamespace(input_tokens=u.prompt_token_count or 0,
                                   output_tokens=(u.candidates_token_count or 0) + (u.thoughts_token_count or 0))


def _call(user: str):
    """One API call -> (text, usage). Split out so tests can mock it."""
    if MODEL.startswith("gemini"):
        return _call_gemini(user)
    msg = anthropic.Anthropic().messages.create(
        model=MODEL, max_tokens=16000, system=SYSTEM,
        output_config={"effort": "low"},  # transcription, not reasoning
        messages=[{"role": "user", "content": user}],
    )
    if msg.stop_reason != "end_turn":
        raise RuntimeError(f"stop_reason={msg.stop_reason}")
    return next(b.text for b in msg.content if b.type == "text"), msg.usage


def extract(kind: str, chunk: dict) -> list[dict]:
    """Raw LLM rows for one chunk, cached by content hash (rerun = free). Retries a failed call once."""
    CACHE.mkdir(exist_ok=True)
    user = f"{PROMPTS[kind]}\n\n---\n{chunk['text']}"
    f = CACHE / f"{kind}_{hashlib.sha256((MODEL + SYSTEM + user).encode()).hexdigest()[:20]}.json"
    if f.exists():
        STATS["cached"] += 1
        return json.loads(f.read_text())
    for _ in range(2):
        try:
            text, u = _call(user)
            STATS["calls"] += 1
            STATS["in"] += u.input_tokens
            STATS["out"] += u.output_tokens
            rows = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip()))
            if not isinstance(rows, list):
                raise ValueError("response is not a JSON array")
            f.write_text(json.dumps(rows))
            return rows
        except (PermissionError, anthropic.AuthenticationError):  # bad/missing key: fail loudly, no retry
            raise
        except (anthropic.APIError, ValueError, RuntimeError) as e:
            err = e
    _reject(kind, chunk["doc"], {"pages": chunk["pages"]}, f"call failed twice: {err}")
    return []


def est_cost():
    """Estimated USD for this process's API calls, or None if the model has no listed price."""
    p = PRICES.get(MODEL)
    return round((STATS["in"] * p[0] + STATS["out"] * p[1]) / 1e6, 6) if p else None


def cost_report() -> str:
    c = est_cost()
    est = f"${c:.4f}" if c is not None else f"n/a (no price listed for {MODEL})"
    return (f"{STATS['calls']} API calls, {STATS['cached']} served from cache, "
            f"{STATS['in']} input / {STATS['out']} output tokens, est. cost {est}")
