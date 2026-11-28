import os
from datetime import datetime
import streamlit as st
from dprlens import config, db
from dprlens.ui import data as ud, export as ex, style

st.set_page_config(page_title="DPR-Lens", layout="wide")
SEVERITIES = ["Critical", "Major", "Minor", "Advisory"]
DARK = getattr(getattr(st.context, "theme", None), "type", None) == "dark"  # follows Settings > Theme; unknown -> light
STATUSES = ["Pending", "Accepted", "Rejected"]

# ---- sidebar: project, database, rules, settings
with st.sidebar:
    project = st.text_input("Project", "NH-753B Sagbara-Netrang", key="project")
    db_path = st.text_input("Database", "dprlens.db", key="db_path")
    reviewer = st.text_input("Officer name (needed to save a review)")
    tol = st.number_input("Chainage match tolerance (km)", 0.001, 1.0, config.CH_TOL_KM, 0.005, format="%.3f")
    st.subheader("Rules")
    try:
        groups = ud.rule_groups()
    except ValueError as e:  # malformed irc_rules.yaml
        st.error(str(e))
        groups = ud.BASE_GROUPS
    enabled = {rid: st.checkbox(label, True, key=f"rule_{rid}") for rid, label in groups}
    run = st.button("Run checks", type="primary")
    st.caption("Rule toggles and tolerance apply when you press Run checks.")
    st.caption("Dark mode: top-right menu (⋮) > Settings > Theme.")

st.title(f"DPR-Lens: {project}")
if not os.path.exists(db_path):
    st.info(f"No database at '{db_path}'. Extract some documents first (scripts/run_extract.py), or fix the path in the sidebar.")
    st.stop()

# ---- run checks (automatically on first load, then on the button)
config.CH_TOL_KM = tol
if run or st.session_state.get("db") != db_path:
    try:
        st.session_state.findings = ud.run_checks(ud.load_data(db_path), [r for r, on in enabled.items() if not on])
        st.session_state.db, st.session_state.run_at = db_path, datetime.now().strftime("%d %b %Y, %H:%M")
        st.session_state.rules_run = [label for rid, label in groups if enabled.get(rid)]
    except Exception as e:
        st.error(f"Could not run the checks: {e}")
        st.stop()
findings = st.session_state.findings
serial = ex.serials(findings)
con = db.connect(db_path)
reviews = db.load_reviews(con)
con.close()
docs_table = ud.ingest_table(db_path)

# ---- header block
st.caption(f"Checks run {st.session_state.run_at}  ·  {len(docs_table)} documents analysed  ·  "
           f"rules: {', '.join(st.session_state.rules_run) or 'none'}  ·  all findings are machine-generated and pending officer review")
with st.expander("Documents and extracted rows", expanded=False):
    if docs_table.empty:
        st.write("No documents extracted yet.")
    else:
        st.dataframe(docs_table, hide_index=True, width="stretch")

if not findings:
    st.info("No findings. Either the data is clean, or nothing relevant is extracted yet (see Documents and extracted rows).")
    st.stop()

# ---- summary cards
cols = st.columns(len(SEVERITIES) + 1)
for c, sev in zip(cols, SEVERITIES):
    c.markdown(style.card(sev, sum(f.severity == sev for f in findings), style.SEVERITY), unsafe_allow_html=True)
cols[-1].markdown(style.card("Total", len(findings), dark=DARK), unsafe_allow_html=True)
st.write("")

# ---- filters
c1, c2, c3, c4 = st.columns(4)
sev = c1.multiselect("Severity", SEVERITIES, SEVERITIES)
rules = c2.multiselect("Rule", sorted({f.rule for f in findings}))
docs = c3.multiselect("Document", sorted({e.doc for f in findings for e in f.evidence}))
stat = c4.multiselect("Review status", STATUSES, STATUSES)
q = st.text_input("Search").lower()


def visible(f):
    text = f"{f.message} {f.extracted} {f.rule} {serial[f.id]} " + " ".join(f.items) + " ".join(e.doc for e in f.evidence)
    return (f.severity in sev and (not rules or f.rule in rules) and (not docs or any(e.doc in docs for e in f.evidence))
            and reviews.get(f.id, {}).get("status", "Pending") in stat and q in text.lower())


shown = [f for f in findings if visible(f)]   # already sorted: severity, then document/chainage (= serial order)
table = ex.to_df(shown, reviews, serial=serial)[["ID", "Severity", "Rule", "Observation", "Review status", "Comment"]]
table["Observation"] = [f.message for f in shown]   # one line per row; grouped items are listed in the detail panel
table.insert(3, "Document", [f.evidence[0].doc for f in shown])
st.caption(f"{len(shown)} of {len(findings)} findings. Click a row to see the full observation, evidence pages and review actions.")
ROW_H = 40
sel = st.dataframe(style.style_table(table, DARK), on_select="rerun", selection_mode="single-row", hide_index=True, width="stretch",
                   row_height=ROW_H, height=min(ROW_H * (len(table) + 1) + 4, 640), key="table",
                   column_config={"ID": st.column_config.TextColumn(width="small"), "Severity": st.column_config.TextColumn(width="small"),
                                  "Rule": st.column_config.TextColumn(width="medium"), "Document": st.column_config.TextColumn(width="medium"),
                                  "Observation": st.column_config.TextColumn(width="large"),
                                  "Review status": st.column_config.TextColumn(width="small")}).selection.rows

# ---- detail panel
if sel and sel[0] < len(shown):
    f = shown[sel[0]]
    rv = reviews.get(f.id, {})
    st.divider()
    st.markdown(f"### {serial[f.id]}  " + style.badge(f.severity, style.SEVERITY) + "  " + style.badge(rv.get("status", "Pending"), style.status_colours(DARK)),
                unsafe_allow_html=True)
    st.markdown(f"**{f.message}**")
    st.caption(f.status + (f"  ·  reviewed by {rv['reviewer']} ({rv['ts']} UTC)" if rv else ""))
    if f.items:
        st.markdown("**Items in this group:**\n" + "\n".join(f"- {x}" for x in f.items))
    st.markdown(f"**Extracted value:** {f.extracted}")
    st.markdown(f"**Requirement / clause:** {f.requirement or '-'}")
    st.markdown(f"**Suggested action:** {f.action or '-'}")
    for e in f.evidence:
        st.markdown(f"**Evidence:** {e.doc}, " + (f"{e.ref}" if e.page == 0 else f"page {e.page}, {e.ref}"))
        if e.raw:
            st.code(e.raw, language=None)
        if e.page == 0:
            continue  # spreadsheet cell or 'not found' marker: no page to show
        path = ud.pdf_path(e.doc)
        if not path:
            st.warning(f"Source file '{e.doc}' not found under data/samples/.")
            continue
        try:
            png, hit = ud.page_png(path, e.page, e.raw)
            st.image(png, caption=f"{e.doc} p.{e.page}" + ("" if hit else " (row not located on the page; showing the plain page)"))
        except Exception as err:
            st.warning(f"Could not show page {e.page}: {err}")
    with st.form(f"review_{f.id}"):
        comment = st.text_area("Comment", rv.get("comment", ""))
        a, r, s = st.columns(3)
        accept, reject, save = a.form_submit_button("Accept"), r.form_submit_button("Reject"), s.form_submit_button("Save comment")
    if accept or reject or save:
        if not reviewer.strip():
            st.error("Enter the officer name in the sidebar first.")
        else:
            con = db.connect(db_path)
            db.save_review(con, f.id, "Accepted" if accept else "Rejected" if reject else rv.get("status", "Pending"), comment, reviewer.strip())
            con.close()
            st.rerun()

# ---- export
st.divider()
only = st.checkbox("Reviewed only (accepted, rejected or commented)")
df = ex.to_df(findings, reviews, only, serial=serial)
c1, c2 = st.columns(2)
c1.download_button(f"Export Excel ({len(df)} rows)", ex.to_excel_bytes(df), "observations.xlsx",
                   "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", disabled=df.empty)
c2.download_button("Export CSV", ex.to_csv_bytes(df), "observations.csv", "text/csv", disabled=df.empty)
