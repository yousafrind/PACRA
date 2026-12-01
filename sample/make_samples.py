"""Generates the default demo documents from fictional_cement.json:
two fictional annual reports (with comparatives) and an illustrative methodology note,
and writes the page citations back into the JSON.  Run: python sample/make_samples.py"""
import json
from pathlib import Path

import pymupdf
import yaml

HERE = Path(__file__).parent
data = json.loads((HERE / "fictional_cement.json").read_text())
years = {y["year"]: y for y in data["years"]}
CO = data["company"]

# page -> (title, [(label, field)])
PAGES = {
    2: ("DIRECTORS' REPORT - OPERATING PERFORMANCE", [("Installed capacity (tonnes)", "installed_capacity_tons"),
                                                    ("Cement dispatches (tonnes)", "dispatches_tons")]),
    3: ("STATEMENT OF FINANCIAL POSITION", [("Cash and bank balances", "cash"), ("Stock-in-trade, stores and spares", "inventory"),
        ("Trade debts", "trade_receivables"), ("Total current assets", "current_assets"), ("TOTAL ASSETS", "total_assets"),
        ("Short term borrowings", "short_term_borrowings"), ("Current portion of long term financing", "current_portion_ltd"),
        ("Lease liabilities", "lease_liabilities"), ("Total current liabilities", "current_liabilities"),
        ("TOTAL LIABILITIES", "total_liabilities"), ("TOTAL EQUITY", "total_equity")]),
    4: ("STATEMENT OF PROFIT OR LOSS", [("Net sales", "revenue"), ("Gross profit", "gross_profit"),
        ("Operating profit", "operating_profit"), ("Finance cost", "finance_cost"),
        ("Profit before taxation", "profit_before_tax"), ("Profit after taxation", "net_profit")]),
    5: ("STATEMENT OF CASH FLOWS", [("Depreciation and amortisation", "depreciation_amortization"),
        ("Net cash generated from operating activities", "cfo"), ("Capital expenditure", "capex"),
        ("Dividends paid", "dividends_paid")]),
    6: ("NOTE 18 - LONG TERM FINANCING", [("Long term financing (incl. current portion)", "long_term_debt")]),
}
NEG = {"capex", "dividends_paid"}


def num(field, v):
    if field.endswith("_tons"):
        return f"{v:,.0f}"
    s = f"{v * 1000:,.0f}"  # PKR mn -> Rupees in thousand
    return f"({s})" if field in NEG else s


def report(fy):
    cur, prev = years[fy], years[fy - 1]
    name = f"IndusRidge_AR{fy}.pdf"
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((60, 300), CO, fontsize=20)
    p.insert_text((60, 330), f"Annual Report {fy}  -  FICTIONAL DOCUMENT FOR DEMONSTRATION", fontsize=12)
    for pg, (title, rows) in PAGES.items():
        p = doc.new_page()
        p.insert_text((60, 50), f"{CO}  |  Annual Report {fy}  |  page {pg}", fontsize=8, color=(.4, .4, .4))
        p.insert_text((60, 90), f"{title}  (unconsolidated)", fontsize=13)
        p.insert_text((60, 110), "Tonnes" if pg == 2 else "Rupees in thousand", fontsize=9)
        p.insert_text((360, 110), f"FY{fy}", fontsize=10)
        p.insert_text((470, 110), f"FY{fy - 1}", fontsize=10)
        for i, (label, f) in enumerate(rows):
            y = 140 + 22 * i
            p.insert_text((60, y), label, fontsize=10)
            p.insert_text((360, y), num(f, cur["values"][f]), fontsize=10)
            p.insert_text((470, y), num(f, prev["values"][f]), fontsize=10)
            for yr in (fy, fy - 1):
                years[yr].setdefault("pages", {})[f] = pg
                years[yr]["source"] = name
    doc.save(HERE / name)


def methodology():
    cfg = yaml.safe_load((HERE.parent / "config/cement.yaml").read_text())
    sections = [
        ("Illustrative Cement Sector Scorecard - Prototype Regime",
         "This note documents the rating regime used by the prototype. It is NOT PACRA's methodology. "
         "Factors, weights and thresholds are placeholders to be replaced with PACRA's published cement / corporate methodology."),
        ("1. Business risk",
         "Cement is a cyclical sector. Business risk is assessed through scale (installed capacity) and capacity utilization, "
         "which reflect market position and regional demand. Utilization and margin are averaged over three years to smooth the cycle. "
         "Sponsor support, governance and energy (coal) cost exposure are assessed qualitatively by the analyst through notching."),
        ("2. Financial risk",
         "Financial risk covers profitability (EBITDA margin), leverage (debt / EBITDA, gearing), coverage (interest coverage, DSCR) "
         "and liquidity (current ratio). Leverage, coverage and liquidity use the latest year. Cash flow adequacy is reported "
         "(CFO / debt, free cash flow) but not scored in this prototype."),
        ("3. Scorecard", "\n".join(
            f"- {f['name']}: weight {f['weight']}%, {'latest year' if f['basis'] == 'latest' else '3-year average'}, "
            f"{'higher' if f['higher_is_better'] else 'lower'} is better; bands {f['bands']}" for f in cfg["factors"])),
        ("4. Score to indicative band",
         "Weighted score = sum(weight x factor score) / sum(weights), rescaled from 1-5 to 0-100. Missing factors are excluded "
         "and reduce data coverage. Mapping: " + ", ".join(f"{r} >= {t}" for t, r in cfg["rating_map"]) + ". "
         "The analyst may notch the indicative band by up to three notches for qualitative factors, with a logged reason."),
    ]
    doc = pymupdf.open()
    for title, body in sections:
        p = doc.new_page()
        p.insert_text((60, 70), title, fontsize=14)
        p.insert_textbox(pymupdf.Rect(60, 90, 540, 780), body, fontsize=10.5)
    doc.save(HERE / "Illustrative_Cement_Methodology.pdf")


report(2023)
report(2024)   # later report written last -> its comparatives (FY2023) win, as merge_years does
methodology()
(HERE / "fictional_cement.json").write_text(json.dumps(data, indent=1))
print("written:", sorted(p.name for p in HERE.glob("*.pdf")))
