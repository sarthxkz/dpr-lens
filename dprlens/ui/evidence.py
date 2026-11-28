"""Evidence page images: the source PDF page, with the matching row highlighted when it can be found."""
import re
from pathlib import Path
import pymupdf
from .. import ingest


def find_pdf(doc, root="data/samples"):
    """Path of the PDF called `doc` under `root`, or None."""
    return next((p for p in Path(root).rglob("*") if p.name == doc), None)


def _anchor(snippet):
    """The most specific token of a row snippet: chainages ('117+960') first, else the longest token with a digit."""
    if m := re.search(r"\d{1,3}\+\d{3}", str(snippet)):   # a chainage is the most reliable thing to find on the page
        return m.group()
    tokens = [t.strip() for t in str(snippet).split("|") if t.strip()]
    return next((t for t in tokens if "+" in t and any(c.isdigit() for c in t)),
                max((t for t in tokens if any(c.isdigit() for c in t)), key=len, default=""))


def render_highlighted(pdf_path, page, snippet, zoom=1.5):
    """-> (PNG bytes, highlighted?). Highlights the table row containing the snippet's anchor token;
    if it isn't found on the page the plain page is returned (ingest.render_page)."""
    anchor = _anchor(snippet)
    with pymupdf.open(pdf_path) as doc:
        if not 1 <= page <= doc.page_count:
            raise IndexError(f"page {page} not in this document ({doc.page_count} pages)")
        pg = doc[page - 1]
        hits = pg.search_for(anchor) if anchor else []
        chs = re.findall(r"\d{1,3}\+\d{3}", str(snippet))
        if len(chs) >= 2:  # keep only lines where the row's second chainage sits too (172+800 can be one row's end, the next row's start)
            other = pg.search_for(chs[1])
            hits = [h for h in hits if any(abs(h.y0 - o.y0) < 3 for o in other)] or hits
        if not hits:
            return ingest.render_page(str(pdf_path), page, zoom), False
        for r in hits:  # a full-width band across the row
            pg.draw_rect(pymupdf.Rect(pg.rect.x0 + 8, r.y0 - 1.5, pg.rect.x1 - 8, r.y1 + 1.5), color=None, fill=(1, 0.9, 0), fill_opacity=0.35)
        return pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png"), True
