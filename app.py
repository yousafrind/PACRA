"""Streamlit UI: streamlit run app.py"""
import json
import tempfile
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st
from langgraph.types import Command

import llm
from core import DEFINITIONS, FIELDS, PCT_KEYS, YearFinancials, apply_notches, load_config
from graph import LABELS, build, fmt, render_memo, tables

st.set_page_config(page_title="Credit Rating Analyst Assistant", layout="wide")

SAMPLE = Path(__file__).parent / "sample"
SAMPLE_REPORTS = [SAMPLE / "IndusRidge_AR2023.pdf", SAMPLE / "IndusRidge_AR2024.pdf"]  # oldest first
SAMPLE_METH = SAMPLE / "Prototype_Cement_Scorecard.pdf"
NAVY = "#011753"
st.markdown(f"""<style>
html, body, [class*="css"] {{ font-family: Arial, Helvetica, sans-serif; }}
.block-container {{ padding-top: 1.2rem; }}
.topbar {{ background:{NAVY}; color:#fff; padding:18px 26px; border-radius:2px; margin-bottom:18px; }}
.topbar h1 {{ color:#fff !important; font-size:1.45rem; font-weight:600; margin:0; letter-spacing:.3px; }}
.topbar p {{ color:rgba(255,255,255,.7); margin:4px 0 0; font-size:.85rem; }}
h2, h3 {{ color:{NAVY} !important; font-weight:600 !important; }}
.tiles {{ display:flex; gap:14px; margin:4px 0 18px; flex-wrap:wrap; }}
.tile {{ background:#F5F5F5; border:1px solid #EEE; padding:14px 18px; min-width:170px; }}
.tile .lbl {{ color:#666; font-size:.72rem; text-transform:uppercase; letter-spacing:1px; }}
.tile .val {{ color:{NAVY}; font-size:2rem; font-weight:700; line-height:1.2; }}
.tile .sub {{ color:#555; font-size:.8rem; }}
.chips {{ display:flex; flex-wrap:wrap; gap:6px; }}
.chip {{ background:#EEE; color:{NAVY}; padding:6px 10px; font-weight:700; font-size:.85rem; text-align:center; }}
.chip span {{ display:block; color:#666; font-weight:400; font-size:.7rem; }}
[data-testid="stMarkdownContainer"] h1 {{ font-size:1.55rem; color:{NAVY}; font-weight:700; }}
[data-testid="stMarkdownContainer"] h2 {{ font-size:1.2rem; border-bottom:1px solid #EEE; padding-bottom:4px; }}
[data-testid="stMarkdownContainer"] h3 {{ font-size:1.02rem; }}
.stButton button, .stDownloadButton button {{ border-radius:2px; text-transform:uppercase; letter-spacing:.8px; font-size:.78rem; font-weight:600; }}
.stButton button[kind="primary"] {{ background:{NAVY}; border-color:{NAVY}; }}
[data-testid="stSidebar"] {{ background:#F5F5F5; border-right:1px solid #EEE; }}
.cite {{ border-left:3px solid {NAVY}; background:#F5F5F5; padding:8px 12px; margin:6px 0 10px; color:#333; font-size:.9rem; }}
</style>""", unsafe_allow_html=True)

st.markdown('<div class="topbar"><h1>Credit Rating Analyst Assistant</h1>'
            '<p>Cement sector · Prototype · Model-assisted draft for analyst review, not a rating opinion</p></div>',
            unsafe_allow_html=True)


@st.cache_resource
def app():
    return build()


def cfg():
    return {"configurable": {"thread_id": st.session_state["thread"]}}


def show_page(path, page, needles=()):
    png, hits = llm.page_png(path, page, list(needles))
    st.image(png, width="stretch")
    return hits


with st.sidebar:
    st.markdown("### New analysis")
    mode = st.radio("Input", ["Fictional sample company", "Upload annual reports"])
    company = st.text_input("Company", "Indus Ridge Cement Ltd (fictional)" if mode.startswith("Fictional") else "")
    reports, consolidated = None, False
    if mode.startswith("Upload"):
        reports = st.file_uploader("Annual reports (PDF) — oldest first", type="pdf", accept_multiple_files=True)
        consolidated = st.checkbox("Use consolidated statements", False)
    meth = st.file_uploader("Rating methodology (PDF, optional)", type="pdf")
    tmp = Path(st.session_state.setdefault("tmp", tempfile.mkdtemp()))

    def save(f):
        p = tmp / f.name
        p.write_bytes(f.getvalue())
        return str(p)
    sample = mode.startswith("Fictional")
    report_paths = [str(p) for p in SAMPLE_REPORTS] if sample else [save(f) for f in reports or []]
    meth_path = save(meth) if meth else (str(SAMPLE_METH) if sample else None)
    if sample:
        st.caption("Default documents loaded. Open the **Documents** tab to read them.")
    if st.button("Run analysis", type="primary", width="stretch", disabled=not company or not report_paths):
        inp = {"company": company, "methodology_path": meth_path, "pdf_paths": report_paths}
        if sample:
            d = json.loads((SAMPLE / "fictional_cement.json").read_text())
            inp["financials"] = {y["year"]: YearFinancials(**y).model_dump() for y in d["years"]}
        else:
            inp["consolidated"] = consolidated
        st.session_state["thread"] = str(uuid.uuid4())
        with st.spinner("Extracting, validating, scoring, drafting…"):
            app().invoke(inp, cfg())

def doc_viewer(docs: dict, key: str):
    if not docs:
        st.info("No documents yet. Upload annual reports or a methodology in the sidebar.")
        return
    c1, c2 = st.columns([3, 1])
    name = c1.selectbox("Document", list(docs), key=f"{key}-doc")
    path = docs[name]
    pg = c2.number_input(f"Page (of {llm.page_count(path)})", 1, llm.page_count(path), 1, key=f"{key}-pg-{name}")
    show_page(path, pg)
    st.download_button(f"Download {Path(path).name}", Path(path).read_bytes(), file_name=Path(path).name, key=f"{key}-dl")


def doc_list(reports, methodology):
    d = {f"Annual report · {Path(p).name}": p for p in reports}
    if methodology:
        d[f"Rating methodology · {Path(methodology).name}"] = methodology
    return d


if "thread" not in st.session_state:
    (t_docs,) = st.tabs(["Documents"])
    with t_docs:
        st.caption("Documents that will be used when you press **Run analysis**.")
        doc_viewer(doc_list(report_paths, meth_path), "pre")
    st.stop()

snap = app().get_state(cfg())
s = snap.values
awaiting = "review" in snap.next
years = sorted(int(y) for y in s["financials"])
sector_cfg = load_config(s.get("sector", "cement"))
paths = {Path(p).name: p for p in s.get("pdf_paths") or []}

st.markdown(f"""<div class="tiles">
<div class="tile"><div class="lbl">Company</div><div class="sub" style="font-size:1rem;color:{NAVY};font-weight:600;margin-top:8px">{s['company']}</div><div class="sub">FY{years[0]}–FY{years[-1]}</div></div>
<div class="tile"><div class="lbl">Indicative band</div><div class="val">{s['score']['rating']}</div><div class="sub">score {s['score']['score']:.1f} / 100</div></div>
<div class="tile"><div class="lbl">Analyst-adjusted</div><div class="val">{s.get('final_rating', '—')}</div><div class="sub">{'approved' if s.get('final_rating') else 'pending review'}</div></div>
<div class="tile"><div class="lbl">Data flags</div><div class="val">{len(s['flags'])}</div><div class="sub">data coverage {s['score']['coverage']:.0%}</div></div>
</div>""", unsafe_allow_html=True)

t_docs, t_memo, t_fin, t_score, t_src, t_reg, t_flags = st.tabs(
    ["Documents", "Memo", "Financials", "Ratios & scorecard", "Source reports", "Rating regime", f"Flags ({len(s['flags'])})"])

with t_docs:
    st.caption("Documents used in this analysis.")
    doc_viewer(doc_list(s.get("pdf_paths") or [], s.get("methodology_path")), "post")

with t_memo:
    memo = s.get("memo") or render_memo(s)
    st.markdown(memo)
    st.download_button("Download memo (.md)", memo, file_name=f"{s['company']}_memo.md")

with t_fin:
    orig = pd.DataFrame({f"FY{y}": s["financials"][y]["values"] for y in years}).reindex(list(FIELDS))
    st.caption("PKR mn (volumes in tonnes). Edit a cell to correct an extraction error; corrections are logged. "
               "Use **Source reports** to see where each figure came from.")
    edited = st.data_editor(orig, disabled=not awaiting, width="stretch", height=880)

with t_score:
    t = tables(s)
    st.markdown("### Ratios")
    st.dataframe(pd.DataFrame(t["ratios"]).rename(index=lambda k: LABELS.get(k, k.replace("_", " ").capitalize()))
                 .rename(columns=lambda y: f"FY{y}"), width="stretch")
    st.markdown("### Scorecard result")
    st.dataframe(pd.DataFrame(t["scorecard"]), width="stretch", hide_index=True)

with t_src:
    if not paths:
        st.info("No source PDFs for this analysis.")
    else:
        how = st.radio("View", ["Trace a figure", "Browse a report"], horizontal=True)
        if how == "Trace a figure":
            c1, c2 = st.columns(2)
            y = c1.selectbox("Year", years[::-1], format_func=lambda y: f"FY{y}")
            k = c2.selectbox("Line item", list(FIELDS), format_func=lambda k: FIELDS[k])
            rec = s["financials"][y]
            v, pg, src = rec["values"].get(k), rec.get("pages", {}).get(k), rec["source"]
            if v is None or pg is None or src not in paths:
                st.warning(f"FY{y} · {FIELDS[k]}: " + ("not extracted." if v is None else
                           "no page citation (entered by the analyst or not cited by extraction)."))
            else:
                st.markdown(f'<div class="cite"><b>FY{y} · {FIELDS[k]}</b> = {fmt(k, v)} '
                            f'{"" if k.endswith("_tons") else "PKR mn"} — <b>{src}</b>, page {pg}</div>',
                            unsafe_allow_html=True)
                needles = [f"{v:,.0f}"] if k.endswith("_tons") else llm.printed_forms(v)
                if not show_page(paths[src], pg, needles):
                    st.caption("Exact figure not found in the page text (rounding or layout) — check the page visually.")
        else:
            c1, c2 = st.columns([3, 1])
            name = c1.selectbox("Report", list(paths))
            pg = c2.number_input("Page", 1, llm.page_count(paths[name]), 1)
            show_page(paths[name], pg)
        for name, p in paths.items():
            st.download_button(f"Download {name}", Path(p).read_bytes(), file_name=name, key=f"dl-{name}")

with t_reg:
    st.markdown(f"### Scorecard regime — {sector_cfg['sector']}")
    st.markdown(f'<div class="cite">Structure and metric names: <b>{sector_cfg["methodology"]}</b>. '
                "PACRA publishes no weights or thresholds, so these are the prototype's own, calibrated to PACRA's "
                f"sector study. Sector ceiling: <b>{sector_cfg['ceiling']}</b> (cyclical sector). "
                "Source file: config/cement.yaml.</div>", unsafe_allow_html=True)

    def bands(f):
        op = "≥" if f["higher_is_better"] else "≤"
        pct = f["metric"].endswith(PCT_KEYS)
        return " · ".join(f"{op}{t * 100:.0f}% → {sc}" if pct else f"{op}{t:g} → {sc}" for t, sc in f["bands"]) + " · else → 1"
    st.dataframe(pd.DataFrame([{"Area": f["area"], "Factor": f["name"], "Weight %": f["weight"],
                                "Basis": "Latest year" if f["basis"] == "latest" else "3-year average",
                                "Better when": "Higher" if f["higher_is_better"] else "Lower",
                                "Score bands (1–5)": bands(f)} for f in sector_cfg["factors"]]),
                 width="stretch", hide_index=True)
    st.markdown("### Score → indicative band")
    st.markdown('<div class="chips">' + "".join(f'<div class="chip">{r}<span>≥ {t}</span></div>'
                for t, r in sector_cfg["rating_map"]) + "</div>", unsafe_allow_html=True)
    st.caption("Weighted score = Σ(weight × factor score) / Σ weights, rescaled 1–5 → 0–100. "
               "Factors with missing data are excluded and reduce coverage.")
    st.markdown("### Qualitative areas (analyst)")
    st.caption(f"{', '.join(sector_cfg['qualitative'])}: each −1 / 0 / +1 notch with a reason; "
               f"net capped at ±3 notches and at the {sector_cfg['ceiling']} ceiling.")
    st.markdown("### Metric definitions")
    st.dataframe(pd.DataFrame([{"PACRA metric": n, "Prototype formula": fx, "Status": st_}
                               for n, fx, st_ in DEFINITIONS.values()]), width="stretch", hide_index=True)
    st.caption("confirmed = formula stated in PACRA rating reports · proxy = PACRA names the metric without a "
               "published formula; confirm with PACRA.")
    st.markdown("### Methodology document")
    mp = s.get("methodology_path")
    if not mp:
        st.info("No methodology PDF uploaded. Add one in the sidebar to see the passages used in the memo.")
    else:
        used = [e["page"] for e in s.get("excerpts", [])]
        c1, c2 = st.columns([3, 1])
        pick = c1.radio("Pages used in the memo", used or ["—"], horizontal=True, format_func=lambda p: f"p. {p}")
        other = c2.number_input("Or any page", 0, llm.page_count(mp), 0, help="0 = use the selection on the left")
        page = other or (pick if used else 1)
        st.caption(f"{Path(mp).name} · page {page} · retrieval terms highlighted")
        show_page(mp, page, sector_cfg["methodology_terms"])
        st.download_button(f"Download {Path(mp).name}", Path(mp).read_bytes(), file_name=Path(mp).name)

with t_flags:
    for f in s["flags"]:
        st.warning(f"**{f['year']} · {f['check']}** — {f['detail']}")
    if s.get("number_flags"):
        st.error("Narrative cites figures not in the computed tables: " + ", ".join(s["number_flags"]))
    if not s["flags"] and not s.get("number_flags"):
        st.success("No validation flags.")

if awaiting:
    st.divider()
    st.markdown("### Analyst review")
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
        st.caption("Qualitative assessment (PACRA areas): −1 / 0 / +1 notch each, reason required for any notch.")
        q = {}
        for area in sector_cfg["qualitative"]:
            c1, c2 = st.columns([1, 4])
            n = c1.selectbox(area, [0, 1, -1], format_func=lambda x: f"{x:+d}" if x else "0", key=f"q-{area}")
            r = c2.text_input(f"{area} — reason", key=f"r-{area}", placeholder="e.g. strong sponsor support, board independence…")
            q[area] = {"notch": n, "reason": r}
        net = max(-3, min(3, sum(a["notch"] for a in q.values())))
        missing = [a for a, v in q.items() if v["notch"] and not v["reason"].strip()]
        st.markdown(f'<div class="cite">Net qualitative adjustment <b>{net:+d}</b> → indicative '
                    f'<b>{apply_notches(s["score"]["rating"], net, sector_cfg["ceiling"])}</b> '
                    f'(ceiling {sector_cfg["ceiling"]})</div>', unsafe_allow_html=True)
        if missing:
            st.caption("Reason needed for: " + ", ".join(missing))
        if st.button("Approve draft", type="primary", disabled=not analyst or bool(missing)):
            app().invoke(Command(resume={"analyst": analyst, "qualitative": q}), cfg())
            st.rerun()
