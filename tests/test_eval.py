"""Evaluation harness: mutator and matcher, on a small synthetic DB (no real data, no LLM)."""
import hashlib, json
import pytest
from dprlens import config, db
from dprlens.models import BoqItem, Finding, Source, Structure
from eval import inject, score

SMALL = {"missing": 1, "span3": 1, "span25": 1, "shift20": 1, "shift500": 1, "gap": 1, "overlap": 1,
         "amount": 2, "total": 2, "dup": 1, "neg": 1, "irc": 2}
WORDS = ["excavation", "embankment", "bitumen", "concrete", "drainage", "kerb", "signage", "lighting", "fencing", "turfing",
         "geogrid", "culvert", "parapet", "railing", "marking", "plantation", "retaining", "toewall", "breastwall", "gabion",
         "paving", "shoulder", "median", "busbay", "toll", "utility", "survey", "testing", "demolition", "scarifying"]


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DROPPED_LOG", tmp_path / "dropped.jsonl")


@pytest.fixture
def src_db(tmp_path):
    path = tmp_path / "src.db"
    con = db.connect(str(path))
    db.save(con, "structures", "Sched.pdf", [Structure(kind="culvert", chainage_km=round(100 + 0.37 * i, 3), span_m=3.0, count=1,
                                                       source=Source(doc="Sched.pdf", page=36 + i // 6, ref="table 1")) for i in range(14)])
    db.save(con, "boq", "est.xlsx", [BoqItem(code=f"{i}.1", description=(w + " ") * 3, unit="Cum",
                                             qty=10 + i, rate=100 + 7 * i, amount=(10 + i) * (100 + 7 * i),
                                             source=Source(doc="est.xlsx", page=0, ref=f"Abs-X!R{6 + i}")) for i, w in enumerate(WORDS)])
    con.close()
    return path


def _digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_mutator_is_seeded_and_leaves_the_original_alone(src_db, tmp_path):
    before = _digest(src_db)
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir(), (tmp_path / "c").mkdir()
    g1 = inject.build(src_db, 42, SMALL, tmp_path / "a")
    g2 = inject.build(src_db, 42, SMALL, tmp_path / "b")
    g3 = inject.build(src_db, 7, SMALL, tmp_path / "c")
    assert _digest(src_db) == before                                   # original never modified
    assert g1["mutations"] == g2["mutations"] and g1["mutations"] != g3["mutations"]
    assert g1["meta"]["seed_noise"] == [] and not [n for n in g1["meta"]["notes"] if "wanted" in n]
    muts = [m for m in g1["mutations"] if not m["decoy"]]
    assert len(muts) == sum(SMALL.values()) and sum(m["decoy"] for m in g1["mutations"]) == 10
    rows = [(m["table"], m["doc"], m["ref"], m["key"]) for m in g1["mutations"] if m["page"] is not None]
    assert len(rows) == len(set(rows))                                 # no row mutated twice
    assert all(m["expected"] and m["original"] != m["new"] for m in muts)


def test_injected_errors_are_all_found_and_decoys_stay_quiet(src_db, tmp_path):
    inject.build(src_db, 42, SMALL, tmp_path)
    s = score.summarize(score.score_injection(tmp_path / "eval.db", tmp_path / "ground_truth.json"))
    assert s["recall"] == 1.0 and s["decoy_false_positives"] == 0 and s["spurious_new_findings"] == 0
    assert s["severity_agreement"] == 1.0 and s["evidence_correct"] == 1.0


def test_no_credit_without_the_mutation(src_db, tmp_path):
    """Null check: the same ground truth scored against an un-mutated eval DB must detect nothing."""
    (tmp_path / "real").mkdir(), (tmp_path / "null").mkdir()
    inject.build(src_db, 42, SMALL, tmp_path / "real")
    inject.build(src_db, 42, {k: 0 for k in SMALL}, tmp_path / "null")
    s = score.summarize(score.score_injection(tmp_path / "null" / "eval.db", tmp_path / "real" / "ground_truth.json"))
    assert s["detected"] == 0 and len(s["missed"]) == sum(SMALL.values())


def F(rule, doc, page, ref="table 1", ch=None, sev="Major"):
    return Finding(rule=rule, severity=sev, message="m", extracted="x", chainage_km=ch, evidence=[Source(doc=doc, page=page, ref=ref)])


def test_matcher_uses_rule_document_and_row_not_text():
    e = inject._exp("schedule_consistency", ["Major"], "B.pdf", 9, chainage=117.96)
    assert score.matches(F("schedule_consistency", "B.pdf", 9, ch=117.96), e)
    assert score.matches(F("schedule_consistency", "B.pdf", 4, ch=117.99), e)          # row matches; page is judged separately
    assert not score.evidence_correct(F("schedule_consistency", "B.pdf", 4, ch=117.99), e)
    assert not score.matches(F("chainage_continuity", "B.pdf", 9, ch=117.96), e)       # wrong rule
    assert not score.matches(F("schedule_consistency", "A.pdf", 9, ch=117.96), e)      # wrong document
    assert not score.matches(F("schedule_consistency", "B.pdf", 9, ch=118.10), e)      # a different row
    cell = inject._exp("boq_arithmetic", ["Critical"], "e.xlsx", 0, ref="Abs!R7")
    assert score.matches(F("boq_arithmetic", "e.xlsx", 0, ref="Abs!R7"), cell)
    assert not score.matches(F("boq_arithmetic", "e.xlsx", 0, ref="Abs!R8"), cell)


def test_decoy_location():
    d = {"doc": "e.xlsx", "table": "boq_items", "ref": "Abs!R7", "key": "1.1"}
    assert score.at_decoy(F("boq_arithmetic", "e.xlsx", 0, ref="Abs!R7"), d)
    assert not score.at_decoy(F("boq_arithmetic", "e.xlsx", 0, ref="Abs!R9"), d)
    s = {"doc": "M.pdf", "table": "structures", "ref": "table 1", "key": 120.5}
    assert score.at_decoy(F("schedule_consistency", "M.pdf", 8, ch=120.503), s)
    assert not score.at_decoy(F("schedule_consistency", "M.pdf", 8, ch=121.5), s)


def test_baseline_precision_excludes_unclear(tmp_path):
    p = tmp_path / "b.csv"
    p.write_text("id,severity,rule,message,extracted,evidence,label,notes\n"
                 "1,Major,r1,m,x,e,TP,\n2,Major,r1,m,x,e,FP,\n3,Minor,r2,m,x,e,tp,\n4,Minor,r2,m,x,e,unclear,\n5,Minor,r2,m,x,e,,\n", encoding="utf-8-sig")
    b = score.baseline_precision(p)
    assert b["overall"] == pytest.approx(2 / 3, abs=1e-3) and b["by_rule"]["r1"]["precision"] == 0.5 and b["by_rule"]["r2"]["precision"] == 1.0
    assert b["excluded"] == {"unclear": 1, "unlabelled": 1}
