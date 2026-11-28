import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS structures(kind, chainage_km, span_m, width_m, count, doc, page, ref);
CREATE TABLE IF NOT EXISTS boq_items(code, description, unit, qty, rate, amount, doc, page, ref);
CREATE TABLE IF NOT EXISTS params(name, value, unit, doc, page, ref);
CREATE TABLE IF NOT EXISTS segments(start_km, end_km, label, doc, page, ref);
"""


TABLES = {"structures": "structures", "boq": "boq_items", "params": "params", "segments": "segments"}


def connect(path="dprlens.db"):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def save(con, kind, doc, rows, pages=None):
    """Replace this doc+kind's rows (only those inside `pages`=(first, last) if given, so a partial
    rerun doesn't wipe other pages). Idempotent: the same rerun gives the same rows."""
    t = TABLES[kind]
    q, args = f"DELETE FROM {t} WHERE doc=?", [doc]
    if pages:
        q += " AND page BETWEEN ? AND ?"
        args += list(pages)
    con.execute(q, args)
    for r in rows:
        d = r.model_dump()
        s = d.pop("source")
        d.update(doc=s["doc"], page=s["page"], ref=s["ref"])
        con.execute(f"INSERT INTO {t}({', '.join(d)}) VALUES({', '.join('?' * len(d))})", list(d.values()))
    con.commit()
