import json
from pathlib import Path

import pytest

from core import (YearFinancials, allowed_numbers, apply_notches, load_config, merge_years, ratios,
                  scorecard, unsupported_numbers, validate)

SAMPLE = json.loads((Path(__file__).parent / "sample/fictional_cement.json").read_text())


def fin():
    return merge_years([[YearFinancials(**y) for y in SAMPLE["years"]]])


def test_sample_is_clean():
    assert validate(fin()) == []


def test_balance_and_unit_flags():
    f = fin()
    f[2024].values["total_assets"] = 99000           # breaks A = L + E
    f[2023].values["revenue"] = 55500 * 1000          # Rs '000 read as Rs mn
    checks = {x["check"] for x in validate(f)}
    assert {"balance", "units"} <= checks


def test_ratios_hand_calculated():
    r = ratios(fin())[2024]
    assert r["ebitda"] == 13800 and r["total_debt"] == 28600 and r["fcfo"] == 13800 - 2500
    assert r["fcfo_to_finance_cost"] == pytest.approx(11300 / 2900)
    assert r["excess_stb"] == 0                                    # STB 7,200 < inventory + debtors 12,200
    assert r["fcfo_to_debt_service"] == pytest.approx(11300 / (2900 + 3500))
    assert r["debt_payback"] == pytest.approx(28600 / 11300)
    assert r["leveraging"] == pytest.approx(28600 / 79600)
    assert r["roce"] == pytest.approx((8300 + 2900) / 79600)
    assert r["net_cash_cycle"] == pytest.approx((9800 * 365 - 5200 * 365) / 47100 + 2400 * 365 / 62000)
    assert r["capacity_utilization"] == pytest.approx(0.72)


def test_excess_stb_and_negative_fcfo():
    f = fin()
    f[2024].values["short_term_borrowings"] = 15200                # 3,000 above trade assets
    f[2024].values["taxes_paid"] = 20000                           # FCFO negative
    r = ratios(f)[2024]
    assert r["excess_stb"] == 3000 and r["debt_payback"] == 99.0


def test_scorecard_hand_calculated():
    s = scorecard(ratios(fin()), load_config())
    assert [f["score"] for f in s["factors"]] == [4, 4, 2, 3, 3, 3, 5, 4, 3, 2, 4]
    assert s["score"] == pytest.approx(61.25) and s["rating"] == "A+" and s["coverage"] == 1


def test_calibration_bestway_fy25_within_one_notch():
    """Sanity check against one real data point: Bestway Cement, PACRA AA- (Sep-25 rating report, FY25 figures).
    Ratios as published by PACRA; scale assumed top band (largest producer); utilisation & EBITDA margin not published."""
    from core import SCALE
    published = {"capacity_mtpa": 15, "operating_margin": None, "roce": 44076 / (128234 + 58066),
                 "fcfo_to_finance_cost": 27519 / 7625, "fcfo_to_debt_service": 0.8, "debt_payback": 2.8,
                 "leveraging": 0.312, "net_cash_cycle": 16, "current_ratio": 1.1}
    om = {2023: 25332 / 87742, 2024: 29372 / 103922, 2025: 33603 / 107759}
    rat = {y: dict(published, operating_margin=om[y]) for y in om}
    got = scorecard(rat, load_config())["rating"]
    assert abs(SCALE.index(got) - SCALE.index("AA-")) <= 1, got


def test_scorecard_more_debt_never_scores_higher():
    f = fin()
    base = scorecard(ratios(f), load_config())["score"]
    f[2024].values["long_term_debt"] *= 3
    assert scorecard(ratios(f), load_config())["score"] < base


def test_missing_metric_excluded_not_scored():
    f = fin()
    for y in f.values():
        y.values["dispatches_tons"] = None
    s = scorecard(ratios(f), load_config())
    assert s["coverage"] == 0.95


def test_notches():
    assert apply_notches("A", 1) == "A+" and apply_notches("A", -2) == "BBB+" and apply_notches("AAA", 3) == "AAA"
    assert apply_notches("AA-", 3, ceiling="AA") == "AA"


def test_number_guard():
    f = fin(); r = ratios(f); s = scorecard(r, load_config())
    ok = allowed_numbers(f, r, s)
    text = "Revenue grew to PKR 62,000mn in 2024; FCFO 11,300, FCFO / Debt Servicing 1.77x, payback 2.53 years, leveraging 35.9%, utilisation 72%. Capacity 7.5mn tonnes."
    assert unsupported_numbers(text, ok) == []
    assert unsupported_numbers("Margins should reach 31.4% by 2026.", ok) == ["2026", "31.4"]


def test_later_report_wins_on_merge():
    old = [YearFinancials(year=2023, values={"revenue": 1.0}, source="old")]
    new = [YearFinancials(year=2023, values={"revenue": 2.0}, source="new")]
    assert merge_years([old, new])[2023].source == "new"


def test_extract_normalises_units(monkeypatch, tmp_path):
    """LLM returns figures as printed (Rs '000); code converts to PKR mn and keeps page refs."""
    import types, pymupdf, llm
    pdf = tmp_path / "ar.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "Chairman's review")
    doc.new_page().insert_text((50, 50), "Statement of Financial Position  Rupees in thousand")
    doc.save(pdf)
    fake = {"years": [{"year": 2024, "unit": "thousand", "values": {
        "revenue": {"value": 62_000_000, "page": 2}, "capex": {"value": -6_800_000, "page": 2},
        "dispatches_tons": {"value": 5_400_000, "page": 2}}}]}
    block = types.SimpleNamespace(type="tool_use", input=fake)
    client = types.SimpleNamespace(messages=types.SimpleNamespace(create=lambda **k: types.SimpleNamespace(content=[block])))
    monkeypatch.setattr(llm, "_client", lambda: client)
    assert llm._candidate_pages(llm.pdf_pages(pdf)) == [1]
    (y,), flags = llm.extract(pdf)
    assert y.values["revenue"] == 62_000 and y.values["capex"] == 6_800 and y.values["dispatches_tons"] == 5_400_000
    assert y.pages["revenue"] == 2 and y.values["cash"] is None and flags == []


def test_narrative_skips_thinking_blocks(monkeypatch):
    import types, llm
    blocks = [types.SimpleNamespace(type="thinking", thinking="..."), types.SimpleNamespace(type="text", text="### Business profile")]
    client = types.SimpleNamespace(messages=types.SimpleNamespace(create=lambda **k: types.SimpleNamespace(content=blocks)))
    monkeypatch.setattr(llm, "_client", lambda: client)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert llm.narrative("Co", {}, []) == "### Business profile"


def test_trace_figure_highlights_printed_value(tmp_path):
    """A PKR-mn figure is found on the page whether the report prints Rupees, '000 or mn."""
    import pymupdf, llm
    pdf = tmp_path / "ar.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 80), "Net sales   62,000,000   (6,800,000)")
    doc.save(pdf)
    assert llm.page_png(pdf, 1, llm.printed_forms(62_000))[1] >= 1
    assert llm.page_png(pdf, 1, llm.printed_forms(-6_800))[1] >= 1
    assert llm.page_png(pdf, 1, llm.printed_forms(12_345))[1] == 0
