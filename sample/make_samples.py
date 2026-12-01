"""Generates the default demo documents from fictional_cement.json:
two fictional annual reports (with comparatives) and a note documenting the prototype scorecard,
and writes the page citations back into the JSON.  Run: python sample/make_samples.py"""
import json
import sys
from pathlib import Path

import pymupdf
import yaml

sys.path.insert(0, str(Path(__file__).parent.parent))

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
        ("Trade and other payables", "trade_payables"), ("Lease liabilities", "lease_liabilities"), ("Total current liabilities", "current_liabilities"),
        ("TOTAL LIABILITIES", "total_liabilities"), ("TOTAL EQUITY", "total_equity")]),
    4: ("STATEMENT OF PROFIT OR LOSS", [("Net sales", "revenue"), ("Gross profit", "gross_profit"),
        ("Operating profit", "operating_profit"), ("Finance cost", "finance_cost"),
        ("Profit before taxation", "profit_before_tax"), ("Profit after taxation", "net_profit")]),
    5: ("STATEMENT OF CASH FLOWS", [("Depreciation and amortisation", "depreciation_amortization"),
        ("Income tax paid", "taxes_paid"), ("Net cash generated from operating activities", "cfo"), ("Capital expenditure", "capex"),
        ("Dividends paid", "dividends_paid")]),
    6: ("NOTE 18 - LONG TERM FINANCING", [("Long term financing (incl. current portion)", "long_term_debt")]),
}
NEG = {"capex", "dividends_paid", "taxes_paid"}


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
    from core import DEFINITIONS
    sections = [
        ("Prototype Cement Scorecard - aligned to PACRA's Corporate Rating Methodology",
         f"Applicable criteria: {cfg['methodology']}. This note documents how the prototype maps PACRA's published "
         "structure to a scorecard. PACRA publishes the assessment areas and metric names but no weights, thresholds or "
         "scores; those below are the prototype's own, calibrated to PACRA's Cement Sector Study (Apr-2026). "
         "This is NOT PACRA's scorecard. Read the original PACRA documents in the app (upload them) or on pacra.com."),
        ("1. Assessment areas",
         "Following PACRA: Profile, Ownership, Governance and Management are qualitative and assessed by the analyst "
         "(each -1/0/+1 notch with a reason, net capped at +/-3). Business Risk and Financial Risk are scored from the "
         "financial statements. Cash flow measures (FCFO based) are emphasised over book ratios. "
         f"Cement is a cyclical sector: ratings are capped at a sector ceiling of {cfg['ceiling']}."),
        ("2. Business risk and financial risk scorecard", "\n".join(
            f"- [{f['area']}] {f['name']}: weight {f['weight']}%, {'latest year' if f['basis'] == 'latest' else '3-year average'}, "
            f"{'higher' if f['higher_is_better'] else 'lower'} is better; bands {f['bands']}" for f in cfg["factors"])),
        ("3. Metric definitions", "\n".join(f"- {n}: {fx} [{st}]" for n, fx, st in DEFINITIONS.values()) +
         "\n[confirmed] = formula stated in PACRA rating reports; [proxy] = PACRA names the metric without a published formula."),
        ("4. Score to indicative band",
         "Weighted score = sum(weight x factor score) / sum(weights), rescaled from 1-5 to 0-100. Missing factors are excluded "
         "and reduce data coverage. Mapping: " + ", ".join(f"{r} >= {t}" for t, r in cfg["rating_map"]) +
         ". PACRA-rated cement companies span A- to AA- (Sector Study, Apr-2026)."),
    ]
    doc = pymupdf.open()
    for title, body in sections:
        p = doc.new_page()
        p.insert_text((60, 70), title, fontsize=13)
        assert p.insert_textbox(pymupdf.Rect(60, 90, 540, 800), body, fontsize=9.5) >= 0, f"text overflow: {title}"
    doc.save(HERE / "Prototype_Cement_Scorecard.pdf")


report(2023)
report(2024)   # later report written last -> its comparatives (FY2023) win, as merge_years does
methodology()
(HERE / "fictional_cement.json").write_text(json.dumps(data, indent=1))
print("written:", sorted(p.name for p in HERE.glob("*.pdf")))
