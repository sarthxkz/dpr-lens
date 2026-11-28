from pydantic import BaseModel
from typing import Optional, Literal

Severity = Literal["Critical", "Major", "Minor", "Advisory"]


class Source(BaseModel):
    doc: str
    page: int
    ref: str = ""  # table / drawing / chapter reference
    raw: str = ""  # source row text, shown to the officer as evidence


class Structure(BaseModel):
    kind: str                      # bridge, culvert, ROB, underpass...
    chainage_km: float
    span_m: Optional[float] = None
    width_m: Optional[float] = None
    count: Optional[int] = None
    height_m: Optional[float] = None
    skew_deg: Optional[float] = None
    name: str = ""                 # structure id/name when the document gives one
    kind_raw: str = ""             # kind exactly as extracted; `kind` is the canonical form
    flags: list[str] = []          # normalisation warnings, e.g. suspect units
    source: Source


class BoqItem(BaseModel):
    code: str
    description: str
    unit: str = ""
    qty: float
    rate: float
    amount: float
    is_total: bool = False         # a Total / Sub-total line, not an item
    source: Source


class Param(BaseModel):
    name: str                      # e.g. design_speed_kmph, min_curve_radius_m
    value: float
    unit: str = ""
    source: Source


class Segment(BaseModel):
    start_km: float
    end_km: float
    label: str = ""
    source: Source


class Finding(BaseModel):
    rule: str
    severity: Severity
    message: str
    evidence: list[Source]
    extracted: str                 # the value(s) found in the DPR
    requirement: str = ""          # clause / expectation relied on
    action: str = ""               # suggested compliance action
    status: str = "Machine-generated, pending officer review"
    id: str = ""                   # stable hash, set by observations.finalize
    chainage_km: Optional[float] = None  # for sorting only
    items: list[str] = []          # members of a grouped finding, each with its evidence location
