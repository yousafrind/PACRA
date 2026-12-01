"""LangGraph flow: extract -> analyse -> retrieve -> draft -> [analyst review] -> finalize.
Analyst corrections loop back to analyse; nothing loops without a human."""
import datetime as dt
import json
import sys
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

import llm
from core import (FIELDS, YearFinancials, allowed_numbers, apply_notches, load_config, merge_years, ratios,
                  retrieve, scorecard, unsupported_numbers, validate)

LABELS = {"ebitda": "EBITDA", "ebitda_margin": "EBITDA margin", "debt_to_ebitda": "Debt / EBITDA", "dscr": "DSCR",
          "cfo_to_debt": "CFO / debt", "fcf": "Free cash flow (after dividends)", "total_debt": "Total debt"}
PCT = ("margin", "growth", "gearing", "utilization", "to_debt")


def fmt(k, v):
    if v is None:
        return "–"
    if k.endswith(PCT):
        return f"{v * 100:.1f}%"
    if k.endswith("_tons"):
        return f"{v / 1e6:.1f}mn t"
    if k in ("debt_to_ebitda", "interest_coverage", "dscr", "current_ratio", "capacity_mtpa"):
        return f"{v:.2f}"
    return f"{v:,.0f}"


class S(TypedDict, total=False):
    company: str
    sector: str
    pdf_paths: list[str]
    methodology_path: str | None
    consolidated: bool
    financials: dict          # year -> YearFinancials as dict
    extraction_flags: list
    flags: list
    ratios: dict
    score: dict
    excerpts: list
    narrative: str
    number_flags: list
    rerun: bool
    final_rating: str
    audit: list
    memo: str


def _fin(s):
    return {int(y): YearFinancials(**d) for y, d in s["financials"].items()}


def extract(s: S):
    if s.get("financials"):
        return {}
    reports, flags = [], []
    for p in s["pdf_paths"]:          # pass oldest report first
        years, f = llm.extract(p, s.get("consolidated", False))
        reports.append(years)
        flags += f
    fin = merge_years(reports)
    return {"financials": {y: v.model_dump() for y, v in fin.items()}, "extraction_flags": flags}


def analyse(s: S):
    fin = _fin(s)
    rat = ratios(fin)
    return {"flags": s.get("extraction_flags", []) + validate(fin), "ratios": rat,
            "score": scorecard(rat, load_config(s.get("sector", "cement"))), "rerun": False}


def retrieve_node(s: S):
    if not s.get("methodology_path"):
        return {"excerpts": []}
    cfg = load_config(s.get("sector", "cement"))
    weak = [f["name"].split(" (")[0] for f in s["score"]["factors"] if (f["score"] or 5) <= 2]
    return {"excerpts": retrieve(llm.pdf_pages(s["methodology_path"]), cfg["methodology_terms"] + weak)}


def tables(s: S) -> dict:
    return {
        "financials_pkr_mn": {y: {k: fmt(k, v) for k, v in d["values"].items()} for y, d in s["financials"].items()},
        "ratios": {y: {k: fmt(k, v) for k, v in r.items()} for y, r in s["ratios"].items()},
        "scorecard": [{"factor": f["name"], "basis": f["basis"], "value": fmt(f["metric"], f["value"]),
                       "score_1_to_5": f["score"], "weight": f["weight"]} for f in s["score"]["factors"]],
        "indicative": {"score_0_100": f"{s['score']['score']:.1f}", "rating": s["score"]["rating"]},
        "validation_flags": s["flags"],
    }


def draft(s: S):
    text = llm.narrative(s["company"], tables(s), s["excerpts"])
    fin = _fin(s)
    return {"narrative": text, "number_flags": unsupported_numbers(text, allowed_numbers(fin, s["ratios"], s["score"]))}


def review(s: S):
    d = interrupt({"rating": s["score"]["rating"], "flags": s["flags"], "number_flags": s["number_flags"]})
    # d = {"analyst": str, "corrections": {year: {field: value}}, "notches": int, "reason": str}
    now = dt.datetime.now().isoformat(timespec="seconds")
    audit = list(s.get("audit", []))
    if d.get("corrections"):
        fin = s["financials"]
        for y, fields in d["corrections"].items():
            y = int(y)
            for k, v in fields.items():
                audit.append({"time": now, "analyst": d["analyst"], "action": "correction",
                              "detail": f"{y} {k}: {fmt(k, fin[y]['values'].get(k))} -> {fmt(k, v)}"})
                fin[y]["values"][k] = v
                fin[y]["pages"][k] = None   # analyst-entered, no PDF page
        return {"financials": fin, "audit": audit, "rerun": True}
    n = int(d.get("notches", 0))
    final = apply_notches(s["score"]["rating"], n)
    audit.append({"time": now, "analyst": d["analyst"], "action": "qualitative notching",
                  "detail": f"{s['score']['rating']} {n:+d} -> {final}. Reason: {d.get('reason') or '(none given)'}"})
    return {"audit": audit, "final_rating": final, "rerun": False}


def finalize(s: S):
    return {"memo": render_memo(s)}


def render_memo(s: S) -> str:
    years = sorted(s["ratios"])
    t = tables(s)
    L = [f"# Rating Committee Memo (DRAFT) — {s['company']}",
         f"_Sector: {s.get('sector', 'cement').title()} · Generated {dt.date.today()} · Figures in PKR mn_",
         "",
         f"**Indicative quantitative band:** {s['score']['rating']} (score {s['score']['score']:.1f}/100, "
         f"data coverage {s['score']['coverage']:.0%})  ",
         f"**Analyst-adjusted indicative rating:** {s.get('final_rating', '—')}",
         "",
         "> Model-assisted draft for analyst review. Not a rating opinion; the rating is assigned by the Rating Committee.",
         "", "## Key financials", "", "| | " + " | ".join(f"FY{y}" for y in years) + " |", "|---" * (len(years) + 1) + "|"]
    for k in ["revenue", "ebitda", "ebitda_margin", "net_margin", "total_debt", "debt_to_ebitda", "gearing",
              "interest_coverage", "dscr", "current_ratio", "cfo_to_debt", "fcf", "capacity_utilization"]:
        L.append(f"| {LABELS.get(k, k.replace('_', ' ').capitalize())} | " + " | ".join(t["ratios"][y][k] for y in years) + " |")
    L += ["", "## Scorecard", "", "| Factor | Basis | Value | Score (1–5) | Weight |", "|---|---|---|---|---|"]
    L += [f"| {f['factor']} | {f['basis']} | {f['value']} | {f['score_1_to_5'] or 'n/a'} | {f['weight']} |" for f in t["scorecard"]]
    L += ["", s.get("narrative", "")]
    if s.get("excerpts"):
        L += ["", "## Methodology references", ""] + [f"- p. {e['page']}" for e in s["excerpts"]]
    L += ["", "## Data flags", ""] + ([f"- {f['year']} · {f['check']}: {f['detail']}" for f in s["flags"]] or ["- None"])
    if s.get("number_flags"):
        L += [f"- Narrative contains figures not found in computed tables: {', '.join(s['number_flags'])} — verify before use"]
    L += ["", "## Audit trail", ""] + ([f"- {a['time']} · {a['analyst']} · {a['action']}: {a['detail']}" for a in s.get("audit", [])] or ["- None"])
    src = {d["source"] for d in s["financials"].values()}
    L += ["", f"_Sources: {', '.join(sorted(src))}. Page citations per figure are in the app's data view._"]
    return "\n".join(L)


def build():
    g = StateGraph(S)
    for name, fn in [("extract", extract), ("analyse", analyse), ("retrieve", retrieve_node),
                     ("draft", draft), ("review", review), ("finalize", finalize)]:
        g.add_node(name, fn)
    g.add_edge(START, "extract")
    g.add_edge("extract", "analyse")
    g.add_edge("analyse", "retrieve")
    g.add_edge("retrieve", "draft")
    g.add_edge("draft", "review")
    g.add_conditional_edges("review", lambda s: "analyse" if s.get("rerun") else "finalize", ["analyse", "finalize"])
    g.add_edge("finalize", END)
    # ponytail: in-memory checkpoints; use SqliteSaver/PostgresSaver when reviews must survive restarts
    return g.compile(checkpointer=InMemorySaver())


if __name__ == "__main__":
    # CLI: python graph.py sample/fictional_cement.json   (sample mode, no extraction)
    #      python graph.py "Company Name" old_report.pdf new_report.pdf [--methodology m.pdf]
    args = sys.argv[1:]
    meth = args[args.index("--methodology") + 1] if "--methodology" in args else None
    args = [a for a in args if a not in ("--methodology", meth)]
    if args[0].endswith(".json"):
        d = json.load(open(args[0]))
        inp = {"company": d["company"], "financials": {y["year"]: YearFinancials(**y).model_dump() for y in d["years"]}}
    else:
        inp = {"company": args[0], "pdf_paths": args[1:]}
    inp["methodology_path"] = meth
    app, cfg = build(), {"configurable": {"thread_id": "cli"}}
    out = app.invoke(inp, cfg)
    print("Indicative:", out["__interrupt__"][0].value["rating"], "| flags:", len(out["__interrupt__"][0].value["flags"]))
    out = app.invoke(Command(resume={"analyst": "cli", "notches": 0, "reason": "CLI run, no adjustment"}), cfg)
    print(out["memo"])
