"""IRC-style rule engine. All limits below are TEST-ONLY numbers in a temporary YAML, not code values."""
import textwrap
import pytest
import yaml
from dprlens import config, observations
from dprlens.models import Param, Source
from dprlens.rules import irc, run_all

DPR = "DPR Main Report.pdf"
RULES = textwrap.dedent("""
    - {id: carriageway_vs_lanes, product_of: [lanes, lane_width_m], target: carriageway_width_m, tolerance: 0.05,
       clause: c1, source: s1, verified: true, required: true, severity: Major, message: Carriageway mismatch., action: fix}
    - {id: lane_width_min, param: lane_width_m, min: 3.5, clause: c2, source: s2, verified: false, severity: Major,
       message: Lane too narrow., action: fix}
    - {id: lane_width_min_verified, param: lane_width_m, min: 3.5, clause: c2, source: s2, verified: true, severity: Major,
       message: Lane too narrow., action: fix}
    - {id: radius_vs_speed, param: min_curve_radius_m, by: design_speed_kmph, compare: min, table: {80: 230, 100: 360},
       clause: c3, source: s3, verified: true, severity: Major, message: Radius too small., action: fix}
    - {id: radius_when_100, param: min_curve_radius_m, when: {param: design_speed_kmph, equals: 100}, min: 360,
       clause: c4, source: s4, verified: true, severity: Critical, message: Radius too small at 100., action: fix}
    - {id: blank_limit, param: lane_width_m, min: null, clause: c5, source: s5, verified: true, message: x, action: y}
""")


@pytest.fixture(autouse=True)
def rules_file(tmp_path, monkeypatch):
    f = tmp_path / "rules.yaml"
    f.write_text(RULES)
    monkeypatch.setattr(config, "IRC_RULES_FILE", f)


def P(name, value, unit="", page=8, doc=DPR):
    return Param(name=name, value=value, unit=unit, source=Source(doc=doc, page=page, ref="table 1"))


def clean():
    return {"params": [P("Number of lanes", 2), P("Lane Width", 3.5, "m"), P("Carriageway width", 7.0, "m"),
                       P("Design Speed (km/h)", 100, ""), P("Minimum curve radius", 400, "m")]}


def run(data, **kw):
    return [f for f in irc.run(data, **kw) if f.rule != "irc_param_units"]


def test_clean_params_give_no_findings():
    assert run(clean()) == []


def test_carriageway_vs_lanes_violation_and_tolerance():
    d = clean(); d["params"][2] = P("Carriageway width", 7.5, "m")
    (f,) = run(d)
    assert f.rule == "irc_carriageway_vs_lanes" and f.severity == "Major" and len(f.evidence) == 3
    d["params"][2] = P("Carriageway width", 7.04, "m")   # inside the 0.05 tolerance
    assert run(d) == []


def test_unverified_rule_is_labelled_and_capped_at_advisory():
    d = clean(); d["params"][1] = P("Lane Width", 3.0, "m"); d["params"][2] = P("Carriageway width", 6.0, "m")
    fs = {f.rule: f for f in run(d)}
    assert fs["irc_lane_width_min"].severity == "Advisory" and "Rule value pending verification" in fs["irc_lane_width_min"].message
    assert fs["irc_lane_width_min_verified"].severity == "Major" and "pending" not in fs["irc_lane_width_min_verified"].message


def test_table_lookup_and_conditional_bound():
    d = clean(); d["params"][4] = P("Minimum curve radius", 300, "m")
    fs = {f.rule: f for f in run(d)}
    assert set(fs) == {"irc_radius_vs_speed", "irc_radius_when_100"} and fs["irc_radius_when_100"].severity == "Critical"
    d["params"][3] = P("Design Speed (km/h)", 80, "")        # 300 >= 230, and the 'when speed==100' rule no longer applies
    assert run(d) == []
    d["params"][3] = P("Design Speed (km/h)", 60, "")        # speed not in the table: cannot verify, no finding
    assert run(d) == []


def test_blank_limit_is_skipped_and_disabled_rules_do_not_run():
    d = {"params": [P("Lane Width", 0.1, "m")]}
    got = {f.rule for f in run(d)}   # blank_limit gives nothing; carriageway is required and its params are absent
    assert got == {"irc_lane_width_min", "irc_lane_width_min_verified", "irc_carriageway_vs_lanes"}
    off = {"lane_width_min", "lane_width_min_verified", "carriageway_vs_lanes"}
    assert run(d, disabled=off) == []


def test_missing_param_only_reported_for_required_rules():
    d = {"params": [P("Lane Width", 3.5, "m")]}          # lanes + carriageway missing; the rule is required: true
    (f,) = run(d)
    assert f.rule == "irc_carriageway_vs_lanes" and f.severity == "Advisory" and "not found" in f.message
    assert f.evidence[0].doc == DPR
    assert observations.finalize(irc.run({"params": []})) == []   # nothing loaded: no evidence, so the guard drops it


def test_aliases_and_unit_conversion():
    d = clean(); d["params"][1] = P("width of lane", 3000, "mm"); d["params"][4] = P("Min. Curve Radius", 0.3, "km")
    fs = {f.rule: f for f in run(d)}                      # 3000 mm -> 3.0 m; 0.3 km -> 300 m; "width of lane" is an alias
    assert set(fs) == {"irc_lane_width_min", "irc_lane_width_min_verified", "irc_carriageway_vs_lanes",
                       "irc_radius_vs_speed", "irc_radius_when_100"}
    assert "lane_width_m = 3" in fs["irc_lane_width_min"].extracted and "= 300" in fs["irc_radius_vs_speed"].extracted


def test_unclear_unit_is_flagged_and_value_not_used():
    d = clean(); d["params"][1] = P("Lane Width", 2.0, "")     # 2.0 with no unit anywhere: ambiguous
    flags = [f for f in irc.run(d) if f.rule == "irc_param_units"]
    assert len(flags) == 1 and flags[0].severity == "Advisory" and "unit not stated" in flags[0].message
    assert [f.rule for f in run(d)] == ["irc_carriageway_vs_lanes"]   # lane width unusable -> only the required not-found Advisory


def test_params_are_checked_per_document():
    d = clean(); d["params"] += [P("Lane Width", 3.0, "m", doc="Other.pdf")]    # a second doc with only a lane width
    assert all(f.evidence[0].doc != "Other.pdf" or f.rule.startswith("irc_lane") for f in run(d))


def test_shipped_yaml_is_all_placeholders_with_sources(monkeypatch):
    monkeypatch.setattr(config, "IRC_RULES_FILE", config.Path(config.__file__).parent / "irc_rules.yaml")
    rules = irc.load_rules()
    assert {r["id"] for r in rules} == {"carriageway_vs_lanes", "lane_width_min", "min_curve_radius_vs_design_speed"}
    for r in rules:
        assert r["source"] and "verified" in r
        if "product_of" not in r:   # every external-code limit ships blank and unverified
            assert r["verified"] is False and not (r.get("min") or r.get("max") or r.get("table"))
    d = clean(); d["params"][1] = P("Lane Width", 1.0, "m")
    assert all(f.rule == "irc_carriageway_vs_lanes" for f in run_all(d))   # blank limits never produce findings
