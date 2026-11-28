"""Review UI: export, persisted reviews, evidence highlighting, and the app itself (Streamlit AppTest, headless)."""
import pymupdf, pytest
from streamlit.testing.v1 import AppTest
from dprlens import config, db
from dprlens.models import BoqItem, Segment, Source
from dprlens.rules import run_all
from dprlens.ui import evidence, export


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DROPPED_LOG", tmp_path / "dropped.jsonl")


def make_db(path):
    con = db.connect(str(path))
    src = lambda p, r: Source(doc="Schedule B.pdf", page=p, ref=r)
    db.save(con, "segments", "Schedule B.pdf", [Segment(start_km=0, end_km=10, source=src(3, "table 1")),
                                                Segment(start_km=10.5, end_km=20, source=src(3, "table 1"))])   # a gap
    db.save(con, "boq", "e.xlsx", [BoqItem(code="1", description="Item", unit="Cum", qty=10, rate=5, amount=80,
                                           source=Source(doc="e.xlsx", page=0, ref="Abs!R2"))])               # wrong amount
    con.close()


def test_review_survives_a_rerun_and_exports(tmp_path):
    make_db(tmp_path / "t.db")
    from dprlens.load import load
    first = run_all(load(str(tmp_path / "t.db")))
    con = db.connect(str(tmp_path / "t.db"))
    db.save_review(con, first[0].id, "Accepted", "checked on site", "A. Officer")
    db.save_review(con, first[0].id, "Rejected", "changed my mind", "A. Officer")   # upsert: one row per finding
    second = run_all(load(str(tmp_path / "t.db")))                                  # re-run: same ids
    reviews = db.load_reviews(con)
    assert [f.id for f in first] == [f.id for f in second] and len(reviews) == 1
    assert reviews[second[0].id]["status"] == "Rejected" and reviews[second[0].id]["reviewer"] == "A. Officer"

    df = export.to_df(second, reviews, serial=export.serials(second))
    assert list(df.columns) == ["ID", "Severity", "Rule", "Observation", "Extracted value", "Requirement/clause",
                                "Evidence (doc/page/ref)", "Suggested action", "Review status", "Comment", "Key"]
    assert list(df["ID"]) == ["F-001", "F-002"] and list(df["Key"]) == [f.id for f in second]   # serial shown, hash kept
    assert len(df) == 2 and df.iloc[0]["Review status"] == "Rejected" and df.iloc[1]["Review status"] == "Pending"
    assert len(export.to_df(second, reviews, reviewed_only=True)) == 1
    assert "Schedule B.pdf p.3 table 1" in df.iloc[0]["Evidence (doc/page/ref)"] or "e.xlsx Abs!R2" in df.iloc[0]["Evidence (doc/page/ref)"]
    assert export.to_excel_bytes(df)[:2] == b"PK" and export.to_csv_bytes(df).startswith(b"\xef\xbb\xbf")


@pytest.fixture
def pdf(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 100), "1   117+960   3.0   Balancing")
    doc.save(tmp_path / "s.pdf")
    return tmp_path / "s.pdf"


def test_evidence_highlight_found_not_found_and_bad_page(pdf):
    png, hit = evidence.render_highlighted(pdf, 1, "1 | 117+960 | - | 1 | x | 3.0 | Balancing")
    assert hit and png[:4] == b"\x89PNG"
    plain, hit = evidence.render_highlighted(pdf, 1, "9 | 999+999 | nothing like this")
    assert not hit and plain[:4] == b"\x89PNG" and plain != png
    with pytest.raises(IndexError):
        evidence.render_highlighted(pdf, 5, "117+960")
    assert evidence.find_pdf("s.pdf", root=str(pdf.parent)) == pdf and evidence.find_pdf("missing.pdf", root=str(pdf.parent)) is None


def test_app_without_database_shows_message_not_crash(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    at = AppTest.from_file(str(config.Path(__file__).parent.parent / "app.py"), default_timeout=60).run()
    at.text_input(key="db_path").set_value("nope.db").run()
    assert not at.exception and any("No database" in i.value for i in at.info)


def test_app_with_findings_renders_summary_and_filters(tmp_path):
    make_db(tmp_path / "t.db")
    at = AppTest.from_file(str(config.Path(__file__).parent.parent / "app.py"), default_timeout=60).run()
    at.text_input(key="db_path").set_value(str(tmp_path / "t.db")).run()
    assert not at.exception, at.exception
    cards = " ".join(m.value for m in at.markdown)
    assert "Total</div><div style=\"font-size:1.8rem;font-weight:700\">2<" in cards and "Critical</div><div style=\"font-size:1.8rem;font-weight:700\">2<" in cards
    assert any("2 documents analysed" in c.value for c in at.caption)
    at.multiselect[0].set_value(["Minor"]).run()      # severity filter that matches nothing
    assert not at.exception


def test_style_colours_every_severity_and_status():
    from dprlens.ui import style
    assert set(style.SEVERITY) == {"Critical", "Major", "Minor", "Advisory"} and set(style.STATUS) == {"Pending", "Accepted", "Rejected"}
    assert len({c for c, _ in style.SEVERITY.values()}) == 4                       # one distinct colour per severity
    assert "#8B0000" in style.cell(style.SEVERITY)("Critical") and style.cell(style.SEVERITY)("nope") == ""


def test_dark_mode_keeps_neutral_colours_visible():
    from dprlens.ui import style
    assert style.status_colours(True)["Pending"] != style.STATUS["Pending"]          # grey chip re-tuned for dark backgrounds
    assert style.status_colours(True)["Accepted"] == style.STATUS["Accepted"]        # coloured states unchanged
    assert style.NEUTRAL[True][0] in style.card("Total", 5, dark=True) and style.NEUTRAL[False][0] in style.card("Total", 5)
