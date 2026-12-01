"""Deterministic layer: schema, merge, validation, ratios, scorecard, retrieval.
No LLM in here — every number in the memo comes from these functions."""
import re
from pathlib import Path

import yaml
from pydantic import BaseModel

# Figures are stored in PKR millions. Volumes in tonnes.
FIELDS = {
    "revenue": "Net sales / revenue",
    "gross_profit": "Gross profit",
    "operating_profit": "Operating profit (EBIT, before finance cost)",
    "depreciation_amortization": "Depreciation and amortisation (from cash flow / notes)",
    "finance_cost": "Finance cost",
    "profit_before_tax": "Profit before tax",
    "net_profit": "Profit after tax",
    "total_assets": "Total assets",
    "current_assets": "Total current assets",
    "cash": "Cash and bank balances",
    "inventory": "Stock-in-trade + stores and spares",
    "trade_receivables": "Trade debts",
    "total_liabilities": "Total liabilities (non-current + current)",
    "current_liabilities": "Total current liabilities",
    "short_term_borrowings": "Short-term borrowings / running finance",
    "long_term_debt": "Long-term financing INCLUDING current portion",
    "current_portion_ltd": "Current portion of long-term financing",
    "lease_liabilities": "Lease liabilities (total)",
    "total_equity": "Total equity",
    "cfo": "Net cash from operating activities",
    "capex": "Capital expenditure (positive number)",
    "dividends_paid": "Dividends paid (positive number)",
    "installed_capacity_tons": "Installed clinker/cement capacity, tonnes per year",
    "dispatches_tons": "Total cement dispatches/sales volume, tonnes",
}
REQUIRED = ["revenue", "operating_profit", "depreciation_amortization", "finance_cost", "net_profit",
            "total_assets", "current_assets", "total_liabilities", "current_liabilities", "total_equity",
            "long_term_debt", "short_term_borrowings", "cfo"]


class YearFinancials(BaseModel):
    year: int
    values: dict[str, float | None]
    pages: dict[str, int | None] = {}      # field -> PDF page the figure came from
    source: str = ""                        # file name


def merge_years(reports: list[list[YearFinancials]]) -> dict[int, YearFinancials]:
    """Combine several annual reports. Pass reports oldest-first: a later report's
    comparative figures win, since they reflect any restatement."""
    out = {}
    for report in reports:
        for y in report:
            out[y.year] = y
    return dict(sorted(out.items()))


def validate(fin: dict[int, YearFinancials]) -> list[dict]:
    flags = []
    years = sorted(fin)
    for yr in years:
        v = fin[yr].values
        g = lambda k: v.get(k)
        for k in REQUIRED:
            if g(k) is None:
                flags.append({"year": yr, "check": "missing", "detail": f"{FIELDS[k]} not extracted"})
        ta, tl, te = g("total_assets"), g("total_liabilities"), g("total_equity")
        if None not in (ta, tl, te) and ta and abs(ta - tl - te) / ta > 0.005:
            flags.append({"year": yr, "check": "balance",
                          "detail": f"Assets {ta:,.0f} ≠ liabilities {tl:,.0f} + equity {te:,.0f} "
                                    f"(diff {ta - tl - te:,.0f}). Check units, restatement or a missed line."})
        if None not in (g("current_assets"), ta) and g("current_assets") > ta:
            flags.append({"year": yr, "check": "logic", "detail": "Current assets exceed total assets"})
        if None not in (g("gross_profit"), g("revenue")) and g("gross_profit") > g("revenue"):
            flags.append({"year": yr, "check": "logic", "detail": "Gross profit exceeds revenue"})
        if None not in (g("current_portion_ltd"), g("long_term_debt")) and g("current_portion_ltd") > g("long_term_debt"):
            flags.append({"year": yr, "check": "logic", "detail": "Current portion exceeds total long-term debt — was LTD extracted excluding current portion?"})
    for a, b in zip(years, years[1:]):
        ra, rb = fin[a].values.get("revenue"), fin[b].values.get("revenue")
        if ra and rb and (rb / ra > 3 or rb / ra < 1 / 3):
            flags.append({"year": b, "check": "units", "detail": f"Revenue moved {rb / ra:.1f}x vs {a} — possible unit mismatch (Rs vs Rs '000 vs Rs mn)"})
    return flags


def _div(a, b):
    return None if a is None or not b else a / b


def ratios(fin: dict[int, YearFinancials]) -> dict[int, dict[str, float | None]]:
    out, prev = {}, None
    for yr in sorted(fin):
        v = fin[yr].values
        g = lambda k: v.get(k) or 0.0
        ebitda = None if v.get("operating_profit") is None else g("operating_profit") + g("depreciation_amortization")
        debt = g("short_term_borrowings") + g("long_term_debt") + g("lease_liabilities")
        out[yr] = {
            "revenue": v.get("revenue"),
            "ebitda": ebitda,
            "total_debt": debt,
            "revenue_growth": _div(None if prev is None or v.get("revenue") is None else v["revenue"] - prev, prev),
            "gross_margin": _div(v.get("gross_profit"), v.get("revenue")),
            "ebitda_margin": _div(ebitda, v.get("revenue")),
            "net_margin": _div(v.get("net_profit"), v.get("revenue")),
            "debt_to_ebitda": _div(debt, ebitda),
            "gearing": _div(debt, debt + g("total_equity")),
            "interest_coverage": _div(ebitda, v.get("finance_cost")),
            # ponytail: simple DSCR = EBITDA / (finance cost + current maturities); swap for PACRA's definition
            "dscr": _div(ebitda, g("finance_cost") + g("current_portion_ltd")),
            "current_ratio": _div(v.get("current_assets"), v.get("current_liabilities")),
            "cfo_to_debt": _div(v.get("cfo"), debt),
            "fcf": None if v.get("cfo") is None else g("cfo") - g("capex") - g("dividends_paid"),
            "capacity_mtpa": _div(v.get("installed_capacity_tons"), 1e6),
            "capacity_utilization": _div(v.get("dispatches_tons"), v.get("installed_capacity_tons")),
        }
        prev = v.get("revenue")
    return out


def load_config(sector: str = "cement") -> dict:
    return yaml.safe_load((Path(__file__).parent / "config" / f"{sector}.yaml").read_text())


def _band(x, bands, higher):
    for threshold, score in bands:
        if (x >= threshold) if higher else (x <= threshold):
            return score
    return 1


def scorecard(rat: dict[int, dict], cfg: dict) -> dict:
    years = sorted(rat)
    rows, total_w, total = [], 0, 0.0
    for f in cfg["factors"]:
        pool = years[-1:] if f["basis"] == "latest" else years[-3:]
        vals = [rat[y][f["metric"]] for y in pool if rat[y].get(f["metric"]) is not None]
        if not vals:   # missing data: excluded and flagged, not silently scored
            rows.append({**f, "value": None, "score": None})
            continue
        val = sum(vals) / len(vals)
        s = _band(val, f["bands"], f["higher_is_better"])
        rows.append({**f, "value": val, "score": s})
        total_w += f["weight"]
        total += f["weight"] * s
    score100 = ((total / total_w) - 1) / 4 * 100 if total_w else 0.0
    rating = next(r for t, r in cfg["rating_map"] if score100 >= t)
    return {"factors": rows, "score": score100, "rating": rating,
            "coverage": total_w / sum(f["weight"] for f in cfg["factors"])}


SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-",
         "B+", "B", "B-", "CCC", "CC", "C"]


def apply_notches(rating: str, notches: int) -> str:
    """+1 notch = one step up the scale."""
    i = min(max(SCALE.index(rating) - notches, 0), len(SCALE) - 1)
    return SCALE[i]


def retrieve(pages: list[str], terms: list[str], k: int = 4) -> list[dict]:
    """Keyword-overlap retrieval over methodology pages.
    ponytail: term counting is fine for one ~20-page methodology; move to embeddings when
    the corpus becomes all PACRA methodologies + sector studies."""
    scored = []
    for i, text in enumerate(pages):
        low = text.lower()
        hits = sum(low.count(t.lower()) for t in terms)
        if hits:
            scored.append((hits, i))
    return [{"page": i + 1, "text": pages[i][:2500]} for _, i in sorted(scored, reverse=True)[:k]]


_NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def unsupported_numbers(text: str, allowed: set[str]) -> list[str]:
    """Numbers in LLM narrative that don't appear in the computed tables."""
    bad = []
    for m in _NUM.findall(text):
        n = m.replace(",", "")
        if n not in allowed and n.rstrip("0").rstrip(".") not in allowed:
            bad.append(m)
    return sorted(set(bad))


def allowed_numbers(fin: dict, rat: dict, score: dict) -> set[str]:
    vals = []
    for y, yf in fin.items():
        vals += [y] + [x for x in yf.values.values() if x is not None]
    for r in rat.values():
        for k, x in r.items():
            if x is None:
                continue
            vals.append(x)
            if k.endswith(("margin", "growth", "gearing", "utilization", "to_debt")):
                vals.append(x * 100)
    for f in score["factors"]:
        if f["value"] is not None:
            vals += [f["value"], f["value"] * 100, f["score"], f["weight"]]
    vals += [score["score"], 1, 2, 3, 4, 5]
    out = set()
    for x in map(abs, vals):  # regex drops the minus sign
        for d in (0, 1, 2):
            s = f"{x:.{d}f}"
            out |= {s, s.rstrip("0").rstrip(".") if "." in s else s}
        out.add(f"{x / 1e6:.1f}")  # tonnes -> mn tonnes
    return out
