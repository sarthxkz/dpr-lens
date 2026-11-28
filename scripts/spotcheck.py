"""Sample random extracted rows -> spotcheck.html, each beside the rendered source page, to check by eye.

  python scripts/spotcheck.py [--n 30]      (contains sample data: spotcheck.html + spotcheck_files/ are gitignored)
"""
import argparse, html, random, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dprlens import db, ingest

ap = argparse.ArgumentParser()
ap.add_argument("--n", type=int, default=30)
n = ap.parse_args().n
con = db.connect()
rows = [(kind, dict(zip([c[0] for c in cur.description], r)))
        for kind, t in db.TABLES.items()
        for cur in [con.execute(f"SELECT * FROM {t}")] for r in cur]
rows = sorted(random.sample(rows, min(n, len(rows))), key=lambda x: (x[1]["doc"], x[1]["page"]))
pdfs = {p.name: p for p in Path("data/samples").rglob("*.pdf")}
img_dir = Path("spotcheck_files")
img_dir.mkdir(exist_ok=True)

out = []
for kind, r in rows:
    img = "<i>no page image (spreadsheet cell: see ref)</i>"
    if r["doc"] in pdfs and r["page"]:
        f = img_dir / f"{re.sub(r'\W+', '_', r['doc'])}_p{r['page']}.png"
        if not f.exists():
            f.write_bytes(ingest.render_page(str(pdfs[r["doc"]]), r["page"]))
        img = f'<img src="{f.as_posix()}" style="max-width:100%">'
    vals = "".join(f"<tr><td>{k}</td><td><b>{html.escape(str(v))}</b></td></tr>" for k, v in r.items())
    out.append(f'<div style="display:flex;gap:16px;border-bottom:2px solid #888;padding:12px">'
               f'<div style="min-width:280px"><h3>{kind}</h3><table>{vals}</table></div><div>{img}</div></div>')
Path("spotcheck.html").write_text("<meta charset=utf-8><title>DPR-Lens spot check</title>" + "".join(out), encoding="utf-8")
print(f"{len(rows)} rows -> spotcheck.html")
