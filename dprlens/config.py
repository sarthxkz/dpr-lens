"""All rule thresholds in one place."""
from pathlib import Path

# chainage / structure matching
CH_TOL_KM = 0.05            # structures within 50 m count as the same location
CH_SHIFT_MIN_KM = 0.005     # a shift below 5 m is not reported
CONTIGUITY_TOL_KM = 0.001   # segment gap/overlap tolerance (1 m)
STRETCH_START_PARAMS = ("project_start_km", "start_chainage_km", "project_start_chainage_km")
STRETCH_END_PARAMS = ("project_end_km", "end_chainage_km", "project_end_chainage_km")
SCHEDULE_DOC_HINTS = ("schedule",)   # a doc whose name contains one of these is a technical schedule

# structure dimensions
DIM_TOL = {"span_m": 0.01, "width_m": 0.01, "height_m": 0.01, "skew_deg": 0.5}
SPAN_CRITICAL_PCT = 0.10    # span differing by more than this is Critical
SPAN_MAX_PLAUSIBLE_M = 500  # a larger "metre" value is probably mm: flagged, never converted

# BOQ
BOQ_ABS_TOL = 1.0           # rupees
BOQ_REL_TOL = 0.001         # 0.1 %
BOQ_CRITICAL_PCT = 0.01     # arithmetic error above 1 % of the item amount is Critical
BOQ_FUZZY = 92              # rapidfuzz ratio for "same description, different code"

DROPPED_LOG = Path("logs/dropped_findings.jsonl")

# IRC-style checks
IRC_RULES_FILE = Path(__file__).parent / "irc_rules.yaml"
# canonical param -> unit the rules work in ("" = a plain count)
PARAM_UNITS = {"design_speed_kmph": "kmph", "lane_width_m": "m", "carriageway_width_m": "m",
               "min_curve_radius_m": "m", "lanes": ""}
# canonical param -> names it appears under in DPRs (lower-case; punctuation is ignored when matching)
PARAM_ALIASES = {
    "design_speed_kmph": ["design speed", "design speed km/h", "design speed (kmph)", "design speed kph", "speed design"],
    "lane_width_m": ["lane width", "width of lane", "lane width (m)", "width of each lane"],
    "carriageway_width_m": ["carriageway width", "width of carriageway", "carriageway width (m)", "carriageway"],
    "lanes": ["number of lanes", "no. of lanes", "lanes", "lane count", "no of lanes"],
    "min_curve_radius_m": ["minimum curve radius", "min curve radius", "minimum radius of curve", "min radius"],
}
SPEED_UNITS = {"kmph": 1.0, "km/h": 1.0, "kph": 1.0, "km/hr": 1.0, "kmh": 1.0, "mph": 1.609344, "m/s": 3.6}

# findings: more than this many from one rule in one document are collapsed into one grouped finding
GROUP_OVER = 3
