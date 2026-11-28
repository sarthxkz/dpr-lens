"""Ingest -> extract -> store, on a tiny synthetic PDF. The API call is mocked: no network."""
import json
import openpyxl, pymupdf, pytest
from types import SimpleNamespace
from dprlens import db, extract, ingest
from dprlens.boq_xlsx import boq_rows

HEADER = ["Sr. No", "Chainage", "Nos", "Span (m)"]
USAGE = SimpleNamespace(input_tokens=100, output_tokens=20)


def _draw_table(page, rows):
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            rect = pymupdf.Rect(50 + c * 90, 100 + r * 22, 140 + c * 90, 122 + r * 22)
            page.draw_rect(rect)
            page.insert_text((rect.x0 + 4, rect.y1 - 6), text, fontsize=9)


@pytest.fixture(autouse=True)  # no test may touch the real cache/ or logs/
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(extract, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(extract, "REJECTS", tmp_path / "logs" / "rejected.jsonl")


@pytest.fixture
def pdf(tmp_path):
    doc = pymupdf.open()
    for rows in ([HEADER, ["1", "117+960", "1", "3.0"], ["2", "121+950", "2", "2.0"]],  # table continues
                 [HEADER, ["3", "124+540", "1", "3.0"]]):                                 # on page 2, header repeated
        page = doc.new_page()
        page.insert_text((50, 60), "Schedule B proposed culverts " * 3)
        _draw_table(page, rows)
    doc.new_page()  # page 3: blank, i.e. no extractable text
    path = tmp_path / "sched.pdf"
    doc.save(path)
    return path


def test_table_parse_page_refs_and_continuation(pdf):
    parsed = ingest.parse_pdf(pdf, range(1, 4))
    assert parsed["pages"][1]["tables"][0][1] == ["1", "117+960", "1", "3.0"]
    assert parsed["pages"][2]["tables"][0][1][0] == "3"
    chunks = ingest.chunk_tables(parsed, max_chars=10)  # tiny budget: only the shared header keeps them together
    assert len(chunks) == 1 and chunks[0]["pages"] == [1, 2]
    assert chunks[0]["labels"] == [(1, "table 1"), (2, "table 1")]
    assert "[p2 table 1]" in chunks[0]["text"]
    assert ingest.scanned_pages(parsed) == [3]  # reported, not OCR'd


def test_invalid_llm_output_rejected_and_logged(pdf, monkeypatch):
    chunk = ingest.chunk_tables(ingest.parse_pdf(pdf, range(1, 3)))[0]
    reply = [
        {"page": 1, "ref": "table 1", "kind": "culvert", "chainage": "117+960", "count": 1, "span_m": 3.0},
        {"page": 2, "ref": "table 1", "kind": "culvert", "chainage": "124+540", "count": 1, "span_m": 3.0},
        {"page": 1, "ref": "table 1", "kind": "culvert", "chainage": "abc", "span_m": 3.0},         # bad chainage
        {"page": 1, "ref": "table 1", "kind": "culvert", "chainage": "1+000", "span_m": "3.0 m"},  # not a number
        {"page": 9, "ref": "table 1", "kind": "culvert", "chainage": "1+000"},                      # label not in chunk
    ]
    monkeypatch.setattr(extract, "_call", lambda user: (json.dumps(reply), USAGE))
    good, bad = extract.validate("structures", "sched.pdf", extract.extract("structures", chunk), chunk["labels"])
    assert [(g.chainage_km, g.source.page, g.source.ref) for g in good] == [(117.96, 1, "table 1"), (124.54, 2, "table 1")]
    assert bad == 3
    logged = [json.loads(line) for line in extract.REJECTS.read_text().splitlines()]
    assert len(logged) == 3 and all("reason" in x for x in logged)


def test_retry_once_then_cache(pdf, monkeypatch):
    chunk = ingest.chunk_tables(ingest.parse_pdf(pdf, range(1, 2)))[0]
    replies = iter(["not json", '[{"page": 1, "ref": "table 1"}]'])
    calls = []
    monkeypatch.setattr(extract, "_call", lambda user: (calls.append(1), (next(replies), USAGE))[1])
    assert extract.extract("structures", chunk) == [{"page": 1, "ref": "table 1"}]
    assert len(calls) == 2           # first reply was garbage: retried once
    extract.extract("structures", chunk)
    assert len(calls) == 2           # rerun is served from the cache


def test_db_save_is_idempotent(pdf):
    row = extract.validate("structures", "sched.pdf", [
        {"page": 1, "ref": "table 1", "kind": "culvert", "chainage": "117+960", "count": 1, "span_m": 3.0}], [(1, "table 1")])[0]
    con = db.connect(":memory:")
    for _ in range(2):
        db.save(con, "structures", "sched.pdf", row, pages=(1, 2))
    assert con.execute("SELECT kind, chainage_km, page, ref FROM structures").fetchall() == [("culvert", 117.96, 1, "table 1")]


def test_xlsx_boq_rows_keep_cell_ref(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Abs-Test"
    ws.append(["Sr. No.", "Quantity", "Unit.", "Reference", "Description of Items", "Rate", "Unit.", "Amount"])
    ws.append([1, 10, "Cum", "3.6", "Excavation", 5, "Cum", 50])
    ws.append([2, None, "Cum", None, "No quantity", 5, "Cum", 0])
    ws.append([None, None, None, None, "Item No. 3.3"])
    wb.save(tmp_path / "est.xlsx")
    raw = boq_rows(tmp_path / "est.xlsx")
    assert [r["ref"] for r in raw] == ["Abs-Test!R2", "Abs-Test!R3"]
    assert [r["code"] for r in raw] == ["3.6", "3.3"]  # reference column, else the 'Item No.' line below the item
    good, bad = extract.validate("boq", "est.xlsx", raw, [(0, r["ref"]) for r in raw])
    assert len(good) == 1 and bad == 1  # the row with no quantity is rejected, not patched
