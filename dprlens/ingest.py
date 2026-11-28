"""PDF -> chunks that always keep doc/page refs (evidence trail)."""
import json, logging, re
from pathlib import Path
import pdfplumber
import pymupdf

logging.getLogger("pdfminer").setLevel(logging.ERROR)
CACHE = Path("cache")
MIN_TEXT = 50  # non-space chars; fewer than this and the page counts as having no extractable text


def _clean(tbl):
    rows = [[" ".join((c or "").split()) for c in r] for r in tbl if r]
    return [r for r in rows if any(r)]


def parse_pdf(pdf_path, pages):
    """{'doc', 'pages': {n: {has_text, via, tables}}} for the given page numbers.
    pdfplumber first; a page with text but no tables falls back to PyMuPDF find_tables().
    Cached as cache/chunks_<pdf>.json, filled in lazily page by page."""
    p = Path(pdf_path)
    st = p.stat()
    f = CACHE / f"chunks_{re.sub(r'\W+', '_', p.stem)}.json"
    data = json.loads(f.read_text()) if f.exists() else {}
    if data.get("fp") != [st.st_size, st.st_mtime_ns]:
        data = {"doc": p.name, "fp": [st.st_size, st.st_mtime_ns], "pages": {}}
    todo = [n for n in pages if str(n) not in data["pages"]]
    if todo:
        try:
            pl = pdfplumber.open(p)
        except Exception:  # pdfminer can't read some PDFs: use PyMuPDF for everything
            pl = None
        with pymupdf.open(p) as mu:
            for n in todo:
                if n > mu.page_count:
                    continue
                pg = pl.pages[n - 1] if pl else None
                text = (pg.extract_text() or "") if pg else mu[n - 1].get_text()
                tables = [t for t in map(_clean, pg.extract_tables()) if t] if pg else []
                via = "pdfplumber" if tables else None
                has_text = len("".join(text.split())) > MIN_TEXT
                if has_text and not tables:
                    tables = [t for t in map(_clean, (x.extract() for x in mu[n - 1].find_tables().tables)) if t]
                    via = "pymupdf" if tables else None
                data["pages"][str(n)] = {"has_text": has_text, "via": via, "tables": tables}
        if pl:
            pl.close()
        CACHE.mkdir(exist_ok=True)
        f.write_text(json.dumps(data))
    return {"doc": data["doc"], "pages": {n: data["pages"][str(n)] for n in pages if str(n) in data["pages"]}}


def scanned_pages(parsed):
    """Pages with no extractable text. OCR is not built: the caller must report these, not guess."""
    return [n for n, pg in parsed["pages"].items() if not pg["has_text"]]


def chunk_tables(parsed, max_chars=12000):
    """Group tables into LLM-sized chunks. A table continued on the next page (same header row)
    is never split from its first page. Every table keeps a '[pN table M]' label in the text."""
    runs = []  # consecutive tables sharing a header row
    for n, pg in sorted(parsed["pages"].items()):
        for t, rows in enumerate(pg["tables"], 1):
            item = {"page": n, "ref": f"table {t}", "rows": rows}
            if runs and runs[-1][0] == rows[0]:
                runs[-1][1].append(item)
            else:
                runs.append((rows[0], [item]))
    groups, cur, size = [], [], 0
    for _, items in runs:
        s = sum(len(c) for it in items for r in it["rows"] for c in r)
        if cur and size + s > max_chars:
            groups.append(cur)
            cur, size = [], 0
        cur += items
        size += s
    if cur:
        groups.append(cur)
    return [{
        "doc": parsed["doc"],
        "pages": [min(i["page"] for i in g), max(i["page"] for i in g)],
        "labels": [(i["page"], i["ref"]) for i in g],
        # empty cells (merged-cell padding) are dropped: values are read by header and position
        "text": "\n\n".join(f"[p{i['page']} {i['ref']}]\n" + "\n".join(" | ".join(c for c in r if c) for r in i["rows"]) for i in g),
    } for g in groups]


def render_page(pdf_path: str, page: int, zoom: float = 1.5) -> bytes:
    """PNG bytes of a page, for the evidence viewer in the UI."""
    with pymupdf.open(pdf_path) as doc:
        return doc[page - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")
