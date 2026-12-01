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
    assert r["ebitda"] == 13800 and r["total_debt"] == 28600
    assert r["debt_to_ebitda"] == pytest.approx(2.0725, abs=1e-4)
    assert r["gearing"] == pytest.approx(28600 / 79600)
    assert r["interest_coverage"] == pytest.approx(13800 / 2900)
    assert r["dscr"] == pytest.approx(13800 / 6400)
    assert r["capacity_utilization"] == pytest.approx(0.72)


def test_scorecard_hand_calculated():
    s = scorecard(ratios(fin()), load_config())
    assert [f["score"] for f in s["factors"]] == [4, 3, 3, 3, 4, 3, 4, 4]
    assert s["score"] == pytest.approx(61.25) and s["rating"] == "A" and s["coverage"] == 1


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
    assert s["coverage"] == 0.9


def test_notches():
    assert apply_notches("A", 1) == "A+" and apply_notches("A", -2) == "BBB+" and apply_notches("AAA", 3) == "AAA"


def test_number_guard():
    f = fin(); r = ratios(f); s = scorecard(r, load_config())
    ok = allowed_numbers(f, r, s)
    text = "Revenue grew to PKR 62,000mn in 2024; EBITDA margin 22.3%, debt/EBITDA 2.07x, utilisation 72%. Capacity 7.5mn tonnes."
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
