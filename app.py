import streamlit as st
from dprlens.rules import run_all
from dprlens.report import to_dataframe
from tests.fixtures import demo_data

st.set_page_config(page_title="DPR-Lens", layout="wide")
st.title("DPR-Lens: evidence-linked DPR review")
st.caption("All findings are machine-generated and pending officer review.")

# TODO: replace demo_data() with ingest -> extract -> DB once sample files are in.
findings = run_all(demo_data())
df = to_dataframe(findings)

sev = st.multiselect("Severity", ["Critical", "Major", "Minor", "Advisory"],
                     default=["Critical", "Major", "Minor", "Advisory"])
st.dataframe(df[df["Severity"].isin(sev)], use_container_width=True)
st.download_button("Export CSV", df.to_csv(index=False), "observations.csv")
