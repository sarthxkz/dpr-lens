from pydantic import BaseModel
from typing import Optional, Literal

Severity = Literal["Critical", "Major", "Minor", "Advisory"]


class Source(BaseModel):
    doc: str
    page: int
    ref: str = ""  # table / drawing / chapter reference


class Structure(BaseModel):
    kind: str                      # bridge, culvert, ROB, underpass...
    chainage_km: float
    span_m: Optional[float] = None
    width_m: Optional[float] = None
    count: Optional[int] = None
    source: Source


class BoqItem(BaseModel):
    code: str
    description: str
    unit: str = ""
    qty: float
    rate: float
    amount: float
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
    status: str = "Pending officer review"  # all findings are machine-generated
