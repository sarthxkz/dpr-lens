"""Error injection for the recall measurement.

Copies the DB to eval/eval.db (the original is never touched), adds synthetic 'Eval mirror' documents where
the real DB has nothing to compare against (a second structure list, segments, params, BOQ totals), then
mutates rows and records ground truth. Deterministic for a given seed:  python -m eval.inject --seed 42
"""
import argparse, json, math, random, shutil, sqlite3
from pathlib import Path
from rapidfuzz import fuzz
from dprlens import db
from dprlens.load import load
from dprlens.rules import irc, run_all

EVAL_DIR = Path(__file__).parent
M_STRUCT, M_SEG, M_BOQ = "Eval mirror - Design Report.pdf", "Eval mirror - Alignment.pdf", "Eval mirror - BOQ.xlsx"
M_PARAMS = ["Eval mirror - Params A.pdf", "Eval mirror - Params B.pdf", "Eval mirror - Params C.pdf"]
PLAN = {"missing": 3, "span3": 2, "span25": 2, "shift20": 2, "shift500": 2, "gap": 2, "overlap": 2,
        "amount": 3, "total": 2, "dup": 2, "neg": 2, "irc": 2}
N_SEGMENTS, MIN_GAP_KM = 10, 0.099


def _exp(rule, band, doc, page, chainage=None, ref=None):
    return {"rule": rule, "band": band, "doc": doc, "page": page, "chainage": chainage, "ref": ref}


class Injector:
    def __init__(self, path, seed, plan):
        self.con, self.rng, self.plan = sqlite3.connect(path), random.Random(seed), dict(plan)
        self.con.row_factory = sqlite3.Row
        self.gt, self.used, self.notes = [], set(), []
        self.base_doc, self.mirror_of, self.real_rows, self.pool_left = None, {}, [], []

    # ---- helpers
    def q(self, sql, *a):
        return self.con.execute(sql, a).fetchall()

    def rows(self, table, where="1", *args):
        return [dict(r, _t=table) for r in self.q(f"SELECT rowid, * FROM {table} WHERE {where} ORDER BY rowid", *args)]

    def add_gt(self, kind, table, doc, page, ref, key, orig, new, expected, decoy=False):
        self.gt.append({"id": f"{'D' if decoy else 'M'}{len(self.gt) + 1:02d}", "mutation": kind, "decoy": decoy, "table": table,
                        "doc": doc, "page": page, "ref": ref, "key": key, "original": orig, "new": new, "expected": expected})

    def take(self, pool, n, what):
        """n distinct, never-before-mutated rows from pool (random order); notes a shortfall instead of failing."""
        pool = [r for r in pool if (r["_t"], r["rowid"]) not in self.used]
        self.rng.shuffle(pool)
        got = pool[:n]
        self.used.update((r["_t"], r["rowid"]) for r in got)
        if len(got) < n:
            self.notes.append(f"{what}: wanted {n}, only {len(got)} eligible rows")
        return got

    # ---- seeding: mirror documents (synthetic; labelled as such in the results)
    def seed(self, baseline_refs):
        base = self.q("SELECT doc FROM structures GROUP BY doc ORDER BY (lower(doc) LIKE '%schedule%') DESC, doc LIMIT 1")
        self.base_doc = base[0][0] if base else None
        if self.base_doc:
            src = self.rows("structures", "doc=?", self.base_doc)
            p0 = min(r["page"] for r in src)
            for r in src:
                cur = self.con.execute("INSERT INTO structures(kind,chainage_km,span_m,width_m,count,doc,page,ref) VALUES(?,?,?,?,?,?,?,?)",
                                       (r["kind"], r["chainage_km"], r["span_m"], r["width_m"], r["count"], M_STRUCT, r["page"] - p0 + 8, r["ref"]))
                self.mirror_of[cur.lastrowid] = r
            lo = math.floor(min(r["chainage_km"] for r in src)) - 1.0
            hi = math.ceil(max(r["chainage_km"] for r in src)) + 1.0
            edges = [round(lo + (hi - lo) * i / N_SEGMENTS, 3) for i in range(N_SEGMENTS + 1)]
            for i in range(N_SEGMENTS):
                self.con.execute("INSERT INTO segments VALUES(?,?,?,?,?,?)", (edges[i], edges[i + 1], f"segment {i + 1}", M_SEG, 3 + i, "table 1"))
        for doc in M_PARAMS:
            for name, v, u in (("Number of lanes", 2, ""), ("Lane Width", 3.5, "m"), ("Carriageway width", 7.0, "m")):
                self.con.execute("INSERT INTO params VALUES(?,?,?,?,?,?)", (name, v, u, doc, 8, "table 1"))
        self.seed_boq(baseline_refs)

    def seed_boq(self, baseline_refs):
        real = self.rows("boq_items", "doc != ?", M_BOQ)
        bad_codes = {r["code"] for r in real if (r["doc"], r["ref"]) in baseline_refs}
        pool = [r for r in real if r["qty"] > 0 and r["rate"] > 0 and r["amount"] > 0 and r["code"] not in bad_codes
                and abs(r["qty"] * r["rate"] - r["amount"]) <= max(1, 0.001 * r["qty"] * r["rate"])]
        self.rng.shuffle(pool)
        chosen = []  # distinct codes and clearly different wording: mirror sheets then start with zero findings
        for r in pool:
            if len(chosen) == 14:  # 6 items with totals + 8 without; the rest stay available for in-place mutations
                break
            if all(r["code"] != c["code"] and fuzz.ratio(r["description"].lower(), c["description"].lower()) < 80 for c in chosen):
                chosen.append(r)
        self.pool_left = [r for r in pool if r not in chosen]
        if len(chosen) < 14:
            self.notes.append(f"BOQ mirror: wanted 14 distinct items, only {len(chosen)}")
        a, b = chosen[:6], chosen[6:14]

        def put(sheet, n, r, desc=None, code=None, qty=None, rate=None, amount=None, unit=None):
            self.con.execute("INSERT INTO boq_items VALUES(?,?,?,?,?,?,?,?,?)", (
                code or r["code"], desc or r["description"], r["unit"] if unit is None else unit,
                r["qty"] if qty is None else qty, r["rate"] if rate is None else rate, r["amount"] if amount is None else amount,
                M_BOQ, 0, f"{sheet}!R{n}"))

        n = 6
        for i, r in enumerate(a):
            put("Abs-EvalA", n, r)
            n += 1
            if i in (2, 5):
                put("Abs-EvalA", n, r, desc="Sub total", code="Sub total", qty=0, rate=0, amount=sum(x["amount"] for x in a[i - 2:i + 1]), unit="")
                n += 1
        if a:
            put("Abs-EvalA", n, a[0], desc="Grand total", code="Grand total", qty=0, rate=0, amount=sum(x["amount"] for x in a), unit="")
        for i, r in enumerate(b):
            put("Abs-EvalB", 6 + i, r)

    # ---- mutations
    def _struct_pool(self):
        rows = self.rows("structures", "doc=?", M_STRUCT)
        chs = sorted(r["chainage_km"] for r in rows)
        far = lambda c: all(abs(c - x) >= MIN_GAP_KM for x in chs if x != c)   # clear of neighbours, so matching stays unambiguous
        return [r for r in rows if far(r["chainage_km"])], chs

    def m_missing(self):
        pool, _ = self._struct_pool()
        for r in self.take(pool, self.plan["missing"], "missing structure"):
            b = self.mirror_of[r["rowid"]]
            self.con.execute("DELETE FROM structures WHERE rowid=?", (r["rowid"],))
            self.add_gt("missing_structure", "structures", M_STRUCT, r["page"], r["ref"], r["chainage_km"],
                        f"km {r['chainage_km']} span {r['span_m']}", "(row deleted)",
                        [_exp("schedule_consistency", ["Major"], b["doc"], b["page"], b["chainage_km"])])

    def m_span(self, key, pct, band):
        pool, _ = self._struct_pool()
        for r in self.take([x for x in pool if x["span_m"]], self.plan[key], f"span +{pct:.0%}"):
            new = round(r["span_m"] * (1 + pct), 3)
            self.con.execute("UPDATE structures SET span_m=? WHERE rowid=?", (new, r["rowid"]))
            self.add_gt(f"span_{int(pct * 100)}pct", "structures", M_STRUCT, r["page"], r["ref"], r["chainage_km"], r["span_m"], new,
                        [_exp("schedule_consistency", [band], M_STRUCT, r["page"], r["chainage_km"])])

    def m_shift20(self):
        pool, _ = self._struct_pool()
        for r in self.take(pool, self.plan["shift20"], "shift 20 m"):
            new = round(r["chainage_km"] + 0.020, 3)
            self.con.execute("UPDATE structures SET chainage_km=? WHERE rowid=?", (new, r["rowid"]))
            self.add_gt("chainage_shift_20m", "structures", M_STRUCT, r["page"], r["ref"], r["chainage_km"], r["chainage_km"], new,
                        [_exp("schedule_consistency", ["Minor"], M_STRUCT, r["page"], r["chainage_km"])])

    def m_shift500(self):
        pool, chs = self._struct_pool()
        if not chs:
            return
        lo, hi = chs[0], chs[-1]
        cands = [dict(r, _s=s) for r in pool for s in (0.5, -0.5)
                 if lo <= r["chainage_km"] + s <= hi and all(abs(r["chainage_km"] + s - x) >= 0.1 for x in chs)]
        for r in self.take(cands, self.plan["shift500"], "shift 500 m"):
            new, b = round(r["chainage_km"] + r["_s"], 3), self.mirror_of[r["rowid"]]
            self.con.execute("UPDATE structures SET chainage_km=? WHERE rowid=?", (new, r["rowid"]))
            self.add_gt("chainage_shift_500m", "structures", M_STRUCT, r["page"], r["ref"], r["chainage_km"], r["chainage_km"], new,
                        [_exp("schedule_consistency", ["Major"], b["doc"], b["page"], b["chainage_km"]),     # missing in the mirror
                         _exp("schedule_consistency", ["Major"], M_STRUCT, r["page"], new)])                 # extra in the mirror

    def m_segments(self):
        segs = self.rows("segments", "doc=?", M_SEG)
        todo = [("gap", 0.3, "Critical")] * self.plan["gap"] + [("overlap", -0.2, "Major")] * self.plan["overlap"]
        starts = segs[1:]
        self.rng.shuffle(starts)
        picked = []
        for s in starts:  # non-adjacent boundaries: each carries exactly one mutation
            if len(picked) < len(todo) and all(abs(s["rowid"] - p["rowid"]) > 1 for p in picked):
                picked.append(s)
        if len(picked) < len(todo):
            self.notes.append(f"segments: wanted {len(todo)}, only {len(picked)} boundaries")
        for s, (kind, delta, sev) in zip(picked, todo):
            prev = next(x for x in segs if x["rowid"] == s["rowid"] - 1)
            new = round(s["start_km"] + delta, 3)
            self.con.execute("UPDATE segments SET start_km=? WHERE rowid=?", (new, s["rowid"]))
            self.used.add(("segments", s["rowid"]))
            self.add_gt(f"chainage_{kind}", "segments", M_SEG, s["page"], s["ref"], prev["end_km"], s["start_km"], new,
                        [_exp("chainage_continuity", [sev], M_SEG, s["page"], prev["end_km"])])

    def m_boq(self):
        self.real_rows = list(self.pool_left)
        amounts = [(1.5, "Critical"), (1.5, "Critical"), (1.005, "Major")]
        for r, (mult, band) in zip(self.take(self.real_rows, self.plan["amount"], "BOQ wrong amount"), amounts * 3):
            new = round(r["amount"] * mult, 2)
            self.con.execute("UPDATE boq_items SET amount=? WHERE rowid=?", (new, r["rowid"]))
            self.add_gt("boq_wrong_amount", "boq_items", r["doc"], 0, r["ref"], r["code"], r["amount"], new,
                        [_exp("boq_arithmetic", [band], r["doc"], 0, ref=r["ref"])])
        totals = self.rows("boq_items", "doc=? AND ref LIKE 'Abs-EvalA!%' AND code LIKE '%total'", M_BOQ)
        for r, which in zip([totals[0], totals[-1]][: self.plan["total"]] if totals else [], ("sub", "grand")):
            new = round(r["amount"] * 1.1, 2)
            self.con.execute("UPDATE boq_items SET amount=? WHERE rowid=?", (new, r["rowid"]))
            self.used.add(("boq_items", r["rowid"]))
            self.add_gt(f"boq_wrong_{which}total", "boq_items", M_BOQ, 0, r["ref"], r["code"], r["amount"], new,
                        [_exp("boq_total", ["Critical"], M_BOQ, 0, ref=r["ref"])])
        items = self.rows("boq_items", "doc=? AND ref LIKE 'Abs-EvalB!%'", M_BOQ)
        self.rng.shuffle(items)
        nxt = 6 + len(items)
        for r in self.take(items, self.plan["dup"], "BOQ duplicate"):
            ref = f"Abs-EvalB!R{nxt}"
            nxt += 1
            self.con.execute("INSERT INTO boq_items VALUES(?,?,?,?,?,?,?,?,?)",
                             (r["code"], r["description"], r["unit"], r["qty"], r["rate"], r["amount"], M_BOQ, 0, ref))
            self.add_gt("boq_duplicate_item", "boq_items", M_BOQ, 0, ref, r["code"], "(one row)", "(row copied)",
                        [_exp("boq_duplicate", ["Major"], M_BOQ, 0, ref=ref)])
        for r in self.take([x for x in items if x["qty"] > 0], self.plan["neg"], "BOQ negative qty"):
            self.con.execute("UPDATE boq_items SET qty=? WHERE rowid=?", (-r["qty"], r["rowid"]))   # amount untouched: arithmetic breaks too
            self.add_gt("boq_negative_qty", "boq_items", M_BOQ, 0, r["ref"], r["code"], r["qty"], -r["qty"],
                        [_exp("boq_zero_negative", ["Major"], M_BOQ, 0, ref=r["ref"]), _exp("boq_arithmetic", ["Critical"], M_BOQ, 0, ref=r["ref"])])

    def m_irc(self):
        status = irc.rule_status()
        eligible = {rid for rid, configured, verified in status if configured and verified}
        self.notes.append(f"IRC injection skipped (rule unverified or limit blank): {[rid for rid, _, _ in status if rid not in eligible]}")
        if "carriageway_vs_lanes" not in eligible:
            return
        rows = self.rows("params", "name='Carriageway width' AND doc IN (?,?)", *M_PARAMS[:2])
        for r in rows[: self.plan["irc"]]:
            self.con.execute("UPDATE params SET value=? WHERE rowid=?", (7.6, r["rowid"]))
            self.used.add(("params", r["rowid"]))
            self.add_gt("irc_carriageway_vs_lanes", "params", r["doc"], r["page"], r["ref"], r["name"], r["value"], 7.6,
                        [_exp("irc_carriageway_vs_lanes", ["Major"], r["doc"], r["page"])])

    # ---- decoys: must trigger nothing
    def decoys(self):
        pool, _ = self._struct_pool()
        for r in self.take([x for x in pool if x["span_m"]], 2, "decoy span rounding"):
            new = round(r["span_m"] + 0.005, 3)
            self.con.execute("UPDATE structures SET span_m=? WHERE rowid=?", (new, r["rowid"]))
            self.add_gt("decoy_span_rounding", "structures", M_STRUCT, r["page"], r["ref"], r["chainage_km"], r["span_m"], new, [], decoy=True)
        for r, d in zip(self.take(pool, 2, "decoy chainage jitter"), (0.003, 0.004)):   # a 5 m shift IS reported by design, so decoys stay below it
            new = round(r["chainage_km"] + d, 3)
            self.con.execute("UPDATE structures SET chainage_km=? WHERE rowid=?", (new, r["rowid"]))
            self.add_gt("decoy_chainage_jitter", "structures", M_STRUCT, r["page"], r["ref"], r["chainage_km"], r["chainage_km"], new, [], decoy=True)
        rounders = [("decoy_boq_rupee_rounding", lambda x: round(x["amount"] + 0.4, 2)), ("decoy_boq_0.05pct", lambda x: round(x["amount"] * 1.0005, 2))]
        for r, (kind, fn) in zip(self.take(self.real_rows, 2, "decoy BOQ rounding"), rounders):
            self.con.execute("UPDATE boq_items SET amount=? WHERE rowid=?", (fn(r), r["rowid"]))
            self.add_gt(kind, "boq_items", r["doc"], 0, r["ref"], r["code"], r["amount"], fn(r), [], decoy=True)
        totals = self.rows("boq_items", "doc=? AND code='Sub total'", M_BOQ)
        if totals:
            r = totals[-1]
            self.con.execute("UPDATE boq_items SET amount=? WHERE rowid=?", (round(r["amount"] + 0.5, 2), r["rowid"]))
            self.add_gt("decoy_total_rounding", "boq_items", M_BOQ, 0, r["ref"], r["code"], r["amount"], round(r["amount"] + 0.5, 2), [], decoy=True)
        c = self.rows("params", "doc=? AND name='Carriageway width'", M_PARAMS[2])
        if c:
            self.con.execute("UPDATE params SET value=7.03 WHERE rowid=?", (c[0]["rowid"],))
            self.add_gt("decoy_carriageway_rounding", "params", c[0]["doc"], c[0]["page"], c[0]["ref"], c[0]["name"], c[0]["value"], 7.03, [], decoy=True)
        for table, doc, kind in (("structures", M_STRUCT, "decoy_rows_reordered"), ("segments", M_SEG, "decoy_segments_reordered")):
            rows = [tuple(r)[1:] for r in self.q(f"SELECT rowid, * FROM {table} WHERE doc=? ORDER BY rowid", doc)]
            if rows:
                self.con.execute(f"DELETE FROM {table} WHERE doc=?", (doc,))
                self.con.executemany(f"INSERT INTO {table} VALUES({','.join('?' * len(rows[0]))})", rows[::-1])
                self.add_gt(kind, table, doc, None, None, None, "original order", "reversed", [], decoy=True)


def run_pipeline(path):
    return run_all(load(str(path)), group=False)  # score individual findings, not grouped ones


def build(src="dprlens.db", seed=42, plan=PLAN, out_dir=EVAL_DIR):
    """Make eval.db + ground_truth.json from `src` (never modified). Returns the ground-truth dict."""
    out_dir = Path(out_dir)
    dst = out_dir / "eval.db"
    shutil.copyfile(src, dst)
    original = run_pipeline(dst)                          # the unmodified real data
    inj = Injector(dst, seed, plan)
    inj.seed({(e.doc, e.ref) for f in original for e in f.evidence})
    inj.con.commit()
    seed_ids = {f.id for f in run_pipeline(dst)}
    for step in (inj.m_missing, lambda: inj.m_span("span3", 0.03, "Major"), lambda: inj.m_span("span25", 0.25, "Critical"),
                 inj.m_shift20, inj.m_shift500, inj.m_segments, inj.m_boq, inj.m_irc, inj.decoys):
        step()
    inj.con.commit()
    inj.con.close()
    gt = {"meta": {"seed": seed, "source_db": str(src), "plan": plan, "notes": inj.notes,
                   "seeded_documents": [M_STRUCT, M_SEG, M_BOQ, *M_PARAMS],
                   "seed_noise": sorted(seed_ids - {f.id for f in original}),   # findings caused by seeding itself: should be empty
                   "seed_finding_ids": sorted(seed_ids), "aggregate_docs": [inj.base_doc, M_STRUCT]},
          "mutations": inj.gt}
    (out_dir / "ground_truth.json").write_text(json.dumps(gt, indent=1, default=str), encoding="utf-8")
    return gt


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--db", default="dprlens.db")
    a = ap.parse_args()
    g = build(a.db, a.seed)
    print(f"{sum(not m['decoy'] for m in g['mutations'])} injections + {sum(m['decoy'] for m in g['mutations'])} decoys -> eval/ground_truth.json")
    print("seed noise (should be empty):", g["meta"]["seed_noise"])
    for n in g["meta"]["notes"]:
        print("note:", n)
