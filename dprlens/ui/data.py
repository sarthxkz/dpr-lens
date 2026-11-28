"""Cached data access for the app."""
import os
import sqlite3
import pandas as pd
import streamlit as st
from .. import db
from ..doctypes import guess_doc_type
from ..load import load
from ..rules import irc, run_all
from . import evidence as ev

TABLES = list(db.TABLES.values())
BASE_GROUPS = [("chainage", "Chainage continuity"), ("boq", "BOQ checks"), ("consistency", "Schedule consistency")]


@st.cache_data(show_spinner=False)
def cached_load(path, mtime):
    """The DB as rule-ready objects. `mtime` is only part of the cache key: a changed DB reloads."""
    return load(path)


def load_data(path):
    return cached_load(path, os.path.getmtime(path))


def status(path):
    """{'tables': {name: rows}, 'docs': {doc: rows}} for the sidebar."""
    con = sqlite3.connect(path)
    try:
        tables = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES
                  if con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone()}
        docs = {}
        for t in tables:
            for d, n in con.execute(f"SELECT doc, count(*) FROM {t} GROUP BY doc"):
                docs[d] = docs.get(d, 0) + n
        return {"tables": tables, "docs": docs}
    finally:
        con.close()


def rule_groups():
    """[(toggle id, label)] for the sidebar: the code rules plus every irc_rules.yaml rule."""
    return BASE_GROUPS + [(rid, f"{rid}" + ("" if ok else " (no limit set)") + ("" if ver else " (unverified)"))
                   for rid, ok, ver in irc.rule_status()]


def run_checks(data, disabled):
    return run_all(data, disabled=set(disabled))


@st.cache_data(show_spinner=False)
def pdf_path(doc):
    p = ev.find_pdf(doc)
    return str(p) if p else None


@st.cache_data(show_spinner="Rendering page...", max_entries=64)
def page_png(path, page, snippet):
    """(PNG bytes, highlighted?) for a source page; raises IndexError if the page doesn't exist."""
    return ev.render_highlighted(path, page, snippet)


def ingest_table(path):
    """One row per document: type guess and rows extracted per table kind."""
    con = sqlite3.connect(path)
    try:
        counts = {}
        for kind, t in db.TABLES.items():
            if con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone():
                for doc, n in con.execute(f"SELECT doc, count(*) FROM {t} GROUP BY doc"):
                    counts.setdefault(doc, {})[kind] = n
    finally:
        con.close()
    return pd.DataFrame([{"Document": d, "Type": guess_doc_type(d), **{k: c.get(k, 0) for k in db.TABLES}} for d, c in sorted(counts.items())])
