import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS structures(kind, chainage_km, span_m, width_m, count, doc, page, ref);
CREATE TABLE IF NOT EXISTS boq_items(code, description, unit, qty, rate, amount, doc, page, ref);
CREATE TABLE IF NOT EXISTS params(name, value, unit, doc, page, ref);
CREATE TABLE IF NOT EXISTS segments(start_km, end_km, label, doc, page, ref);
CREATE TABLE IF NOT EXISTS reviews(finding_id TEXT PRIMARY KEY, status, comment, reviewer, ts);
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
    cols = {c[1] for c in con.execute(f"PRAGMA table_info({t})")}
    for r in rows:
        d = r.model_dump()
        s = d.pop("source")
        d.update(doc=s["doc"], page=s["page"], ref=s["ref"])
        d = {k: v for k, v in d.items() if k in cols}  # model fields the table doesn't store (e.g. flags) are skipped
        con.execute(f"INSERT INTO {t}({', '.join(d)}) VALUES({', '.join('?' * len(d))})", list(d.values()))
    con.commit()


def save_review(con, finding_id, status, comment, reviewer):
    """One decision per finding id. Ids are stable across re-runs, so decisions survive them."""
    con.execute("INSERT INTO reviews VALUES(?,?,?,?,datetime('now')) ON CONFLICT(finding_id) DO UPDATE SET "
                "status=excluded.status, comment=excluded.comment, reviewer=excluded.reviewer, ts=excluded.ts",
                (finding_id, status, comment, reviewer))
    con.commit()


def load_reviews(con):
    return {r[0]: {"status": r[1], "comment": r[2] or "", "reviewer": r[3] or "", "ts": r[4]}
            for r in con.execute("SELECT finding_id, status, comment, reviewer, ts FROM reviews")}
