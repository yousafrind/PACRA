"""Streamlit UI: streamlit run app.py"""
import json
import tempfile
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st
from langgraph.types import Command

from core import FIELDS, YearFinancials
from graph import LABELS, build, fmt, render_memo, tables

st.set_page_config(page_title="Credit Rating Analyst Assistant", layout="wide")


@st.cache_resource
def app():
    return build()


def cfg():
    return {"configurable": {"thread_id": st.session_state["thread"]}}


with st.sidebar:
    st.header("New analysis")
    mode = st.radio("Input", ["Fictional sample company", "Upload annual reports"])
    company = st.text_input("Company", "Indus Ridge Cement Ltd (fictional)" if mode.startswith("Fictional") else "")
    reports = meth = None
    if mode.startswith("Upload"):
        reports = st.file_uploader("Annual report PDFs — oldest first", type="pdf", accept_multiple_files=True)
        consolidated = st.checkbox("Use consolidated statements", False)
    meth = st.file_uploader("Sector methodology PDF (optional)", type="pdf")
    if st.button("Run", type="primary", disabled=not company or (mode.startswith("Upload") and not reports)):
        tmp = Path(tempfile.mkdtemp())
        def save(f):
            p = tmp / f.name
            p.write_bytes(f.getvalue())
            return str(p)
        inp = {"company": company, "methodology_path": save(meth) if meth else None}
        if mode.startswith("Fictional"):
            d = json.loads((Path(__file__).parent / "sample/fictional_cement.json").read_text())
            inp["financials"] = {y["year"]: YearFinancials(**y).model_dump() for y in d["years"]}
        else:
            inp |= {"pdf_paths": [save(f) for f in reports], "consolidated": consolidated}
        st.session_state["thread"] = str(uuid.uuid4())
        with st.spinner("Extracting, validating, scoring, drafting…"):
            app().invoke(inp, cfg())

st.title("Credit Rating Analyst Assistant — Cement (prototype)")
st.caption("Model-assisted draft for analyst review. Scorecard weights are illustrative, not PACRA's.")

if "thread" not in st.session_state:
    st.info("Pick an input in the sidebar and press Run.")
    st.stop()

snap = app().get_state(cfg())
s = snap.values
awaiting = "review" in snap.next
years = sorted(int(y) for y in s["financials"])

c1, c2, c3 = st.columns(3)
c1.metric("Indicative quantitative band", s["score"]["rating"], f"score {s['score']['score']:.1f}/100", delta_color="off")
c2.metric("Data flags", len(s["flags"]))
c3.metric("Analyst-adjusted", s.get("final_rating", "pending review"))

t_fin, t_score, t_flags, t_memo = st.tabs(["Financials (editable)", "Ratios & scorecard", "Flags", "Memo"])

with t_fin:
    orig = pd.DataFrame({f"FY{y}": s["financials"][y]["values"] for y in years}).reindex(list(FIELDS))
    st.caption("PKR mn (volumes in tonnes). Edit a cell to correct an extraction error; corrections are logged.")
    edited = st.data_editor(orig, disabled=not awaiting, width="stretch", height=880)
    with st.expander("Source page for each figure"):
        st.dataframe(pd.DataFrame({f"FY{y}": s["financials"][y].get("pages", {}) for y in years}).reindex(list(FIELDS)),
                     width="stretch")
        st.caption("Sources: " + ", ".join(sorted({s["financials"][y]["source"] for y in years})))

with t_score:
    t = tables(s)
    st.subheader("Ratios")
    st.dataframe(pd.DataFrame(t["ratios"]).rename(index=lambda k: LABELS.get(k, k.replace("_", " ").capitalize()))
                 .rename(columns=lambda y: f"FY{y}"), width="stretch")
    st.subheader("Scorecard")
    st.dataframe(pd.DataFrame(t["scorecard"]), width="stretch", hide_index=True)
    if s.get("excerpts"):
        st.subheader("Methodology passages retrieved")
        for e in s["excerpts"]:
            with st.expander(f"Page {e['page']}"):
                st.text(e["text"])

with t_flags:
    for f in s["flags"]:
        st.warning(f"**{f['year']} · {f['check']}** — {f['detail']}")
    if s.get("number_flags"):
        st.error("Narrative cites figures not in the computed tables: " + ", ".join(s["number_flags"]))
    if not s["flags"] and not s.get("number_flags"):
        st.success("No validation flags.")

with t_memo:
    memo = s.get("memo") or render_memo(s)
    st.markdown(memo)
    st.download_button("Download memo (.md)", memo, file_name=f"{s['company']}_memo.md")

if awaiting:
    st.divider()
    st.subheader("Analyst review")
    analyst = st.text_input("Analyst name")
    corrections = {}
    for col in edited.columns:
        for k in edited.index:
            a, b = orig.at[k, col], edited.at[k, col]
            if not (pd.isna(a) and pd.isna(b)) and a != b:
                corrections.setdefault(col[2:], {})[k] = None if pd.isna(b) else float(b)
    if corrections:
        st.write("Pending corrections:", {y: {k: fmt(k, v) for k, v in c.items()} for y, c in corrections.items()})
        if st.button("Apply corrections & recompute", disabled=not analyst):
            with st.spinner("Recomputing…"):
                app().invoke(Command(resume={"analyst": analyst, "corrections": corrections}), cfg())
            st.rerun()
    else:
        notches = st.slider("Qualitative notching (sponsor, governance, market position…)", -3, 3, 0)
        reason = st.text_area("Reason (required if notching)")
        if st.button("Approve draft", type="primary", disabled=not analyst or (notches != 0 and not reason)):
            app().invoke(Command(resume={"analyst": analyst, "notches": notches, "reason": reason}), cfg())
            st.rerun()
