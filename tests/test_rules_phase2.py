"""Rules on synthetic data with planted errors: each is found exactly once; the clean set gives nothing."""
import json
import pytest
from dprlens import config, db, observations
from dprlens.load import load
from dprlens.models import BoqItem, Finding, Param, Segment, Source, Structure
from dprlens.normalize import normalize_kind
from dprlens.rules import run_all

W = ["kerb", "excavation", "embankment", "bitumen", "concrete", "drainage", "signage", "lighting", "fencing", "turfing",
     "geogrid", "parapet", "railing", "gabion"]
SCHED, DESIGN, EST = "Schedule B.pdf", "Design Report.pdf", "estimate.xlsx"


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DROPPED_LOG", tmp_path / "dropped.jsonl")


def seg(doc, a, b, page=3):
    return Segment(start_km=a, end_km=b, source=Source(doc=doc, page=page, ref="table 1"))


def struct(doc, kind, km, span=None, width=None, page=5):
    k, raw = normalize_kind(kind)
    return Structure(kind=k, kind_raw=raw, chainage_km=km, span_m=span, width_m=width, count=1,
                     source=Source(doc=doc, page=page, ref="table 2", raw=f"{raw} {km}"))


def item(code, qty, rate, amount, desc=None, unit="Cum", total=False, row=1):
    return BoqItem(code=code, description=desc or f"Work item number {code} description", unit=unit, qty=qty, rate=rate,
                   amount=amount, is_total=total, source=Source(doc=EST, page=0, ref=f"Abs-A!R{row}"))


def clean():
    return {
        "segments": [seg(SCHED, 0, 10), seg(SCHED, 10, 20), seg(DESIGN, 0, 10), seg(DESIGN, 10, 20)],
        "params": [Param(name="project_start_km", value=0, source=Source(doc=DESIGN, page=1, ref="t")),
                   Param(name="project_end_km", value=20, source=Source(doc=DESIGN, page=1, ref="t"))],
        "structures": [struct(SCHED, "Box Culvert", 5.0, 3.0, 7.5), struct(SCHED, "Minor Bridge", 12.34, 30.0, 12.0),
                       struct(DESIGN, "culvert", 5.002, 3.0, 7.5, page=9), struct(DESIGN, "Bridge", 12.34, 30.0, 12.0, page=9)],
        "boq": [item("1.1", 10, 5, 50, row=1), item("1.2", 4, 25, 100, "Wholly different text about pipes", "Sqm", row=2),
                item("Sub total", 0, 0, 150, "Sub total", total=True, row=3), item("Grand total", 0, 0, 150, "Grand total", total=True, row=4)],
    }


def found(data, rule, contains=""):
    return [f for f in run_all(data) if f.rule == rule and contains in f.message]


def test_clean_dataset_has_zero_findings():
    assert run_all(clean()) == []


def test_gap_is_critical_once():
    d = clean(); d["segments"][1] = seg(SCHED, 10.5, 20)
    (f,) = found(d, "chainage_continuity", "gap")
    assert f.severity == "Critical" and len(run_all(d)) == 1


def test_overlap_is_major_once():
    d = clean(); d["segments"][1] = seg(SCHED, 9.5, 20)
    (f,) = found(d, "chainage_continuity", "overlap")
    assert f.severity == "Major" and len(run_all(d)) == 1


def test_malformed_and_duplicate_segments_are_minor():
    d = clean(); d["segments"] += [seg(SCHED, 15, 12), seg(DESIGN, 0, 10)]
    assert sorted(f.severity for f in run_all(d)) == ["Minor", "Minor"]


def test_structure_outside_stretch_is_major():
    d = clean(); d["structures"].append(struct(SCHED, "Box Culvert", 25.0, 3.0))
    (f,) = found(d, "chainage_continuity", "outside the project stretch")
    assert f.severity == "Major"


def test_missing_structure_found_once():
    d = clean(); del d["structures"][3]   # design report lacks the bridge
    (f,) = run_all(d)
    assert f.rule == "schedule_consistency" and f.severity == "Major" and "not found in" in f.message


def test_extra_structure_in_other_doc():
    d = clean(); d["structures"].append(struct(DESIGN, "Box Culvert", 9.0, 3.0, 7.5))
    msgs = [f.message for f in run_all(d)]
    assert any("not in the technical schedule" in m for m in msgs) and any("culvert structures differs" in m for m in msgs)


def test_span_mismatch_is_one_finding_with_all_fields():
    d = clean(); d["structures"][3] = struct(DESIGN, "Bridge", 12.34, 25.0, 11.0, page=9)  # span -17 %, width differs
    (f,) = run_all(d)
    assert f.severity == "Critical" and "span differs" in f.message and "width differs" in f.message
    assert {s.doc for s in f.evidence} == {SCHED, DESIGN} and f.evidence[1].raw


def test_small_span_difference_is_major_and_chainage_shift_minor():
    d = clean(); d["structures"][3] = struct(DESIGN, "Bridge", 12.34, 31.0, 12.0, page=9)  # 3 %
    assert [f.severity for f in run_all(d)] == ["Major"]
    d = clean(); d["structures"][3] = struct(DESIGN, "Bridge", 12.38, 30.0, 12.0, page=9)  # 40 m shift
    (f,) = run_all(d)
    assert f.severity == "Minor" and "chainage shifted 40 m" in f.message


def test_missing_field_is_advisory():
    d = clean(); d["structures"][3] = struct(DESIGN, "Bridge", 12.34, 30.0, None, page=9)
    (f,) = run_all(d)
    assert f.severity == "Advisory" and "width given in only one document" in f.message


def test_matching_is_one_to_one():
    d = clean()
    d["structures"] = [struct(SCHED, "Box Culvert", 5.00, 3.0), struct(SCHED, "Box Culvert", 5.03, 3.0),
                       struct(DESIGN, "Box Culvert", 5.01, 3.0, page=9)]   # one design record, two schedule records
    msgs = [f.message for f in run_all(d)]
    assert sum("not found in" in m for m in msgs) == 1


def test_wrong_boq_amount_is_critical_once():
    d = clean()
    d["boq"] = [item("1.1", 10, 5, 80, row=1), item("1.2", 4, 25, 100, "Wholly different text about pipes", "Sqm", row=2),
                item("Sub total", 0, 0, 180, "Sub total", total=True, row=3), item("Grand total", 0, 0, 180, "Grand total", total=True, row=4)]
    (f,) = run_all(d)
    assert f.rule == "boq_arithmetic" and f.severity == "Critical"


def test_small_arithmetic_error_is_major():
    d = {"boq": [item("1.1", 1000, 5, 5030)]}   # 0.6 % off
    (f,) = run_all(d)
    assert f.rule == "boq_arithmetic" and f.severity == "Major"


def test_duplicate_item_code_found_once():
    d = {"boq": [item("1.1", 10, 5, 50, row=1), item("1.1", 10, 5, 50, row=2)]}
    (f,) = run_all(d)
    assert f.rule == "boq_duplicate" and f.severity == "Major" and len(f.evidence) == 2


def test_same_code_in_different_sheets_is_not_a_duplicate():
    other = item("1.1", 10, 5, 50, row=1).model_copy(update={"source": Source(doc=EST, page=0, ref="Abs-B!R1")})
    assert run_all({"boq": [item("1.1", 10, 5, 50, row=1), other]}) == []


def test_wrong_total_is_critical_once():
    d = clean(); d["boq"][3] = item("Grand total", 0, 0, 999, "Grand total", total=True, row=4)
    (f,) = run_all(d)
    assert f.rule == "boq_total" and f.severity == "Critical"


def test_description_duplicate_unit_inconsistency_and_zero():
    same = "Providing and applying tack coat with bitumen emulsion on the prepared surface"
    d = {"boq": [item("5.2.i", 10, 5, 50, same, row=1), item("5.2.ii", 10, 5, 50, same + ".", row=2),
                 item("9.1", 0, 5, 5, "Zero quantity thing", row=3)]}
    assert sorted(f.rule for f in run_all(d)) == ["boq_arithmetic", "boq_description_duplicate", "boq_zero_negative"]
    d["boq"][1] = item("5.2.ii", 10, 9, 90, same + ".", row=2)   # different rate: a variant, not reported
    assert sorted(f.rule for f in run_all(d)) == ["boq_arithmetic", "boq_zero_negative"]
    d["boq"] = [item("9.1", 0, 5, 0, "Unused template line", row=3)]   # qty 0 and amount 0: unused, not reported
    assert run_all(d) == []
    d["boq"] = [item("7.1", 1, 2, 2, "Unit item", "Cum", row=1), item("7.1", 1, 2, 2, "Unit item", "Sqm", row=2)]
    assert sorted(f.rule for f in run_all(d)) == ["boq_duplicate", "boq_unit_inconsistency"]


def test_evidence_guard_drops_and_logs():
    ok = Finding(rule="r", severity="Major", message="ok", extracted="x", evidence=[Source(doc="d.pdf", page=2, ref="t")])
    cell = Finding(rule="r", severity="Minor", message="xlsx cell", extracted="x", evidence=[Source(doc="e.xlsx", page=0, ref="Abs!R3")])
    none = Finding(rule="r", severity="Major", message="no evidence", extracted="x", evidence=[])
    nopage = Finding(rule="r", severity="Major", message="no page", extracted="x", evidence=[Source(doc="d.pdf", page=0)])
    out = observations.finalize([ok, cell, none, nopage, ok])   # `ok` twice: deduplicated
    assert [f.message for f in out] == ["ok", "xlsx cell"] and all(f.id for f in out)
    dropped = [json.loads(line) for line in config.DROPPED_LOG.read_text().splitlines()]
    assert [x["reason"] for x in dropped] == ["no evidence", "evidence without a page"]


def test_ids_are_stable_and_output_sorted():
    d = clean(); d["segments"][1] = seg(SCHED, 10.5, 20); d["boq"][0] = item("1.1", 10, 5, 80, row=1)
    a, b = run_all(d), run_all(d)
    assert [f.id for f in a] == [f.id for f in b]
    assert [f.severity for f in a] == sorted((f.severity for f in a), key=observations.SEV_ORDER.get)
    assert all(f.status == "Machine-generated, pending officer review" for f in a)


def test_loader_normalises_and_keeps_evidence(tmp_path):
    con = db.connect(str(tmp_path / "t.db"))
    s = Structure(kind="Box Culvert", chainage_km=117.96, span_m=3.0, count=1, source=Source(doc="Sched.pdf", page=36, ref="table 1"))
    db.save(con, "structures", "Sched.pdf", [s])
    b = BoqItem(code="2.1", description="Sub Total", unit="Cum", qty=0, rate=0, amount=5, source=Source(doc="e.xlsx", page=0, ref="Abs!R2"))
    db.save(con, "boq", "e.xlsx", [b])
    con.close()
    data = load(str(tmp_path / "t.db"))
    (st,) = data["structures"]
    assert (st.kind, st.kind_raw, st.source.page) == ("box culvert", "Box Culvert", 36) and "117.960" in st.source.raw
    assert data["boq"][0].is_total


def test_zero_quantity_is_advisory_only_when_it_carries_an_amount():
    rows = [item("1", 0, 5, 0, "Provisional item", row=1),        # zero qty, zero amount: nil/optional line, skipped
            item("2", 0, 0, 0, "Nil item", row=2),                # all zero: skipped
            item("3", 0, 5, 40, "Zero qty but priced", row=3),    # inconsistent: Advisory (+ arithmetic, since 0 x 5 != 40)
            item("4", -2, 5, -10, "Negative qty", row=4),         # Major
            item("5", 2, -5, -10, "Negative rate", row=5)]        # Major
    zn = sorted((f.message.split(":")[0], f.severity) for f in run_all({"boq": rows}) if f.rule == "boq_zero_negative")
    assert zn == [("Item 3", "Advisory"), ("Item 4", "Major"), ("Item 5", "Major")]


def test_more_than_three_findings_of_one_rule_in_one_doc_are_grouped():
    neg = [item(f"{i}", -1, 5, -5, (W[i] + " ") * 3, row=i) for i in range(1, 6)]
    (g,) = run_all({"boq": neg})
    assert g.rule == "boq_zero_negative" and g.severity == "Major" and g.message.startswith("5 items with")
    assert len(g.items) == 5 and len(g.evidence) == 5 and {s.ref for s in g.evidence} == {f"Abs-A!R{i}" for i in range(1, 6)}
    assert all("Abs-A!R" in x for x in g.items) and g.id
    assert len(run_all({"boq": neg}, group=False)) == 5                 # ungrouped view still available (used by the evaluation)
    assert len(run_all({"boq": neg[:3]})) == 3                          # three or fewer stay separate
    other = [i.model_copy(update={"source": Source(doc="other.xlsx", page=0, ref=i.source.ref)}) for i in neg[:2]]
    assert len(run_all({"boq": neg[:3] + other})) == 5                  # grouping is per document


def test_group_keeps_the_most_severe_member():
    neg = [item(f"{i}", -1, 5, -5, (W[i] + " ") * 3, row=i) for i in range(1, 5)]
    zero = [item(f"z{i}", 0, 5, 9, (W[10 + i] + " ") * 3, row=10 + i) for i in range(1, 3)]
    (g,) = [f for f in run_all({"boq": neg + zero}) if f.rule == "boq_zero_negative"]
    assert g.severity == "Major" and len(g.items) == 6
