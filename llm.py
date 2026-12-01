"""LLM layer: reads PDFs, writes prose. Never computes or invents numbers."""
import json
import os

import anthropic
import pymupdf
from dotenv import load_dotenv

from core import FIELDS, YearFinancials

load_dotenv()  # picks up .env in the working directory
MODEL = os.getenv("PACRA_MODEL", "claude-sonnet-5-5")
UNIT = {"rupees": 1e-6, "thousand": 1e-3, "million": 1.0}  # -> PKR mn
NOT_SCALED = {"installed_capacity_tons", "dispatches_tons"}
STATEMENT_HINTS = ["statement of financial position", "balance sheet", "statement of profit or loss",
                   "profit and loss account", "statement of cash flows", "cash flow statement",
                   "installed capacity", "dispatches", "long term financing", "short term borrowings",
                   "depreciation"]


def pdf_pages(path) -> list[str]:
    with pymupdf.open(path) as doc:
        return [p.get_text() for p in doc]


def printed_forms(v: float) -> list[str]:
    """How a PKR-mn figure may be printed in the report (Rupees / '000 / mn), incl. brackets for negatives."""
    out = []
    for m in (1e-6, 1e-3, 1.0):
        s = f"{abs(v) / m:,.0f}"
        out += [f"({s})", s] if v < 0 else [s]
    return out


def page_png(path, page_no: int, needles: list[str] = (), zoom: float = 1.6) -> tuple[bytes, int]:
    """Render a 1-based page to PNG, highlighting every occurrence of the needles. Returns (png, hits)."""
    with pymupdf.open(path) as doc:
        page = doc[page_no - 1]
        hits = 0
        for n in needles:
            for r in page.search_for(n):
                page.add_highlight_annot(r)
                hits += 1
        return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), annots=True).tobytes("png"), hits


def page_count(path) -> int:
    with pymupdf.open(path) as doc:
        return len(doc)


def _client():
    return anthropic.Anthropic()  # reads ANTHROPIC_API_KEY


def _candidate_pages(pages: list[str], limit: int = 30) -> list[int]:
    # ponytail: keyword page picking; scanned PDFs have no text layer -> OCR them first (e.g. ocrmypdf)
    scored = sorted(((sum(p.lower().count(h) for h in STATEMENT_HINTS), i) for i, p in enumerate(pages)), reverse=True)
    return sorted(i for s, i in scored[:limit] if s)


_cell = {"type": "object", "properties": {"value": {"type": ["number", "null"]}, "page": {"type": ["integer", "null"]}},
         "required": ["value", "page"]}
EXTRACT_TOOL = {
    "name": "record_financials",
    "description": "Record standardised figures for every fiscal year shown in the statements.",
    "input_schema": {"type": "object", "required": ["years"], "properties": {"years": {"type": "array", "items": {
        "type": "object", "required": ["year", "unit", "values"],
        "properties": {
            "year": {"type": "integer", "description": "Fiscal year END year, e.g. FY ending 30 June 2024 -> 2024"},
            "unit": {"type": "string", "enum": list(UNIT), "description": "Unit the statements state (Rupees / Rupees in thousand / Rupees in million)"},
            "values": {"type": "object", "properties": {k: {**_cell, "description": d} for k, d in FIELDS.items()}},
        }}}}},
}


def extract(path, consolidated: bool = False) -> tuple[list[YearFinancials], list[dict]]:
    pages = pdf_pages(path)
    idx = _candidate_pages(pages)
    if not idx:
        return [], [{"year": None, "check": "extraction", "detail": f"{os.path.basename(path)}: no text layer or statements found — scanned PDF? OCR it first."}]
    body = "\n\n".join(f"=== PAGE {i + 1} ===\n{pages[i]}" for i in idx)
    basis = "CONSOLIDATED" if consolidated else "UNCONSOLIDATED (standalone)"
    msg = _client().messages.create(
        model=MODEL, max_tokens=8000, tool_choice={"type": "tool", "name": "record_financials"}, tools=[EXTRACT_TOOL],
        messages=[{"role": "user", "content":
            f"Pages from a Pakistani cement company's annual report follow. Use only the {basis} financial statements "
            "and the directors' report/notes for capacity and dispatches. Copy figures exactly as printed in the stated unit; "
            "do not convert or compute anything. Brackets mean negative. Record the PAGE number each figure came from. "
            "If a figure is not shown, use null — never estimate. Include both the current and comparative year.\n\n" + body}])
    raw = next(b.input for b in msg.content if b.type == "tool_use")
    out = []
    for y in raw["years"]:
        mult = UNIT[y["unit"]]
        vals, pg = {}, {}
        for k in FIELDS:
            c = y["values"].get(k) or {}
            v = c.get("value")
            vals[k] = None if v is None else (v if k in NOT_SCALED else v * mult)
            pg[k] = c.get("page")
        for k in ("capex", "dividends_paid"):  # statements print these in brackets
            if vals[k] is not None:
                vals[k] = abs(vals[k])
        out.append(YearFinancials(year=y["year"], values=vals, pages=pg, source=os.path.basename(path)))
    return out, []


NARRATIVE_SYSTEM = """You draft sections of an internal credit rating committee memo for a Pakistani rating analyst.
Hard rules:
- Use ONLY numbers that appear in the JSON you are given, written the same way (PKR mn, percentages to 1 decimal, ratios to 2 decimals). Never compute new figures, never forecast numbers.
- When citing the methodology, refer to it as "the methodology (p. N)" using the page numbers given.
- The indicative rating is a model output for analyst review, not a rating opinion. Do not recommend a final rating.
- Follow PACRA's Corporate Rating Methodology structure: Profile, Ownership, Governance, Management, Business Risk, Financial Risk. Use PACRA's metric names (FCFO, FCFO / Debt Servicing, Debt Payback, Leveraging, Net Cash Cycle). Cash-flow coverage matters more than book ratios.
- Name what the analyst must assess for Profile, Ownership, Governance and Management (sponsor support, board oversight, key-person risk), and sector factors (coal/energy cost exposure, regional demand, export dependence), without assigning a view unless the data supports it.
Output markdown with exactly these sections: ### Business profile, ### Financial risk profile, ### Key rating drivers, ### Risks and open questions."""


def narrative(company: str, tables: dict, excerpts: list[dict]) -> str:
    if not os.getenv("ANTHROPIC_API_KEY"):
        return "_Narrative not generated: set ANTHROPIC_API_KEY._"
    msg = _client().messages.create(
        model=MODEL, max_tokens=3000, system=NARRATIVE_SYSTEM,
        messages=[{"role": "user", "content": f"Company: {company}\n\nDATA:\n{json.dumps(tables, indent=1, default=str)}\n\n"
                   "METHODOLOGY EXCERPTS:\n" + "\n\n".join(f"[p. {e['page']}]\n{e['text']}" for e in excerpts)}])
    return "".join(b.text for b in msg.content if b.type == "text")  # skip thinking blocks
