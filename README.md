# Credit Rating Analyst Assistant: Cement (prototype)

This is an AI-assisted workflow for a PACRA rating analyst. You upload a cement company's audited annual reports. The tool then:

1. extracts standardised financials, with the source page for every figure
2. validates them
3. computes ratios
4. scores them against a sector scorecard
5. pulls the relevant parts of the methodology
6. drafts a Rating Committee memo

The analyst corrects any figures, sets the qualitative notching, and approves the draft. Everything the analyst does is logged.

**The output is an indicative band for analyst review, not a rating.**

## Alignment with PACRA's methodology

The scorecard follows the structure and metric names of PACRA's [Corporate Rating Methodology (Jul-2026)](https://pacra.com/view/storage/app/storage/methodologies/07-29-2026-03-19-57pm_doc_file.pdf), calibrated to the [Cement Sector Study (Apr-2026)](https://pacra.com/view/storage/app/PACRA%20Research%20-%20Cement%20-%20Apr%2726_1777463050.pdf). The methodology library is on PACRA's [regulatory disclosures page](https://pacra.com/regulatory_affairs).

- **Assessment areas:** the analyst scores Profile, Ownership, Governance and Management (−1, 0 or +1 notch each, with a reason). The app scores Business Risk and Financial Risk from the financial statements.
- **Metrics:** the scorecard uses PACRA's metrics (operating and EBITDA margin, ROCE, FCFO / finance cost, FCFO / debt servicing, debt payback, leveraging, net cash cycle, current ratio), with the emphasis on cash flow over book ratios, as the methodology states.
- **Sector ceiling:** cement is capped at **AA** because the methodology says cyclical sectors are unlikely to reach AAA. PACRA-rated cement companies range from A- to AA-.
- **Weights and thresholds are the prototype's own.** PACRA publishes none, so the values in `config/cement.yaml` are calibrated to the sector study's FY25 medians.
- **Metric definitions:** the Rating regime tab marks each formula as **confirmed** (stated in PACRA rating reports, e.g. leveraging, FCFO / (finance cost + CMLTB + excess STB)) or **proxy** (PACRA names the metric but publishes no formula, e.g. FCFO ≈ EBITDA − tax paid, debt payback). Confirm the proxies with PACRA.
- **Calibration check:** `test_calibration_bestway_fy25_within_one_notch` scores Bestway Cement from the ratios in PACRA's Sep-25 report. It comes out A+ against PACRA's AA-, one notch below before any qualitative notching. This is one data point, not a backtest.

The PACRA PDFs aren't stored in this repo. Download them from the links above and upload them in the sidebar to view and search them in the app.

## Run it

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env        # then put your ANTHROPIC_API_KEY in .env (needed for PDF extraction and the memo narrative)
streamlit run app.py
```

- **No API key:** choose *Fictional sample company* in the sidebar. The whole flow works except the narrative. Sample mode loads default documents from `sample/`: two fictional annual reports (`IndusRidge_AR2023.pdf`, `IndusRidge_AR2024.pdf`) and `Prototype_Cement_Scorecard.pdf`, which documents the scorecard and metric definitions. All three can be viewed in the app. Regenerate them with `python sample/make_samples.py` after editing the sample JSON or `config/cement.yaml`.
- **Real data:** choose *Upload annual reports* and add two or three years of reports, **oldest first**. Each report also contains the prior year's comparatives, so two reports give you three to four years. Optionally add the cement or corporate methodology PDF from pacra.com.
- **Command line:** `python graph.py sample/fictional_cement.json` or `python graph.py "Lucky Cement" ar2023.pdf ar2024.pdf --methodology meth.pdf`
- **Tests:** `pytest -q` (14 tests: ratios and scorecard hand-checked, validation flags, unit normalisation, number guard, figure tracing, Bestway calibration check)
- **Model:** set `PACRA_MODEL` in `.env` to change it (default `claude-sonnet-5-5`). `.env` is git-ignored, so never commit your key.

## Transparency views

- **Source reports:** pick a year and a line item to open the exact page of the uploaded annual report it came from, with the figure highlighted. You can also browse any report page by page and download the original PDFs.
- **Rating regime:** shows the scorecard actually used (factors, weights, basis, score bands, and the score-to-band map) and the uploaded methodology PDF. It opens on the pages that were used in the memo, with the retrieval terms highlighted.

The styling (`.streamlit/config.toml` and the CSS in `app.py`) uses PACRA's site palette: navy `#011753`, greys, and light panels.

## How it works

```
PDFs ─► extract (LLM, structured output + page refs) ─► analyse (validate · ratios · scorecard, pure Python)
     ─► retrieve (methodology pages) ─► draft (LLM narrative + number guard) ─► ANALYST REVIEW ─► memo
                                                         ▲                          │
                                                         └── corrections recompute ─┘
```

| File | Role |
|---|---|
| `core.py` | Deterministic layer: schema, merge across reports, validation, ratios, scorecard, notching, retrieval, number guard |
| `llm.py` | Claude calls: extraction (copies figures exactly as printed; the code converts the units) and narrative |
| `graph.py` | LangGraph flow with a human-in-the-loop interrupt, plus the memo template |
| `app.py` | Streamlit UI |
| `config/cement.yaml` | Scorecard factors, weights, thresholds and score-to-rating map |

### Design choices worth pointing out in the meeting

- **The LLM never produces a number.** Every figure in the memo comes from Python. Any number in the narrative that doesn't appear in the computed tables gets flagged.
- **Validation failures go to a human.** When the balance sheet doesn't tie, the tool doesn't silently re-extract. It flags the issue with a hint (units, restatement or a missed line). The only loop is: the analyst corrects a figure, then the tool recomputes.
- **The scorecard is transparent.** Each factor has its own band and weight, and missing data is excluded and shown as reduced coverage rather than guessed. This is easier to explain than a black-box score.
- **There is an audit trail.** Every correction and every notch is logged with the analyst's name and a reason.
- **Restated figures win.** When two reports cover the same year, the later report's comparative figures replace the earlier ones, so restatements are picked up.

## Known limits (deliberate for the prototype)

- Scanned PDFs need OCR first (for example `ocrmypdf`).
- Retrieval is keyword-based over one methodology PDF. Switch to embeddings when the corpus grows.
- Checkpoints are held in memory, so a review is lost if the app restarts. Use SqliteSaver or PostgresSaver to keep them.
- FCFO, debt payback, excess STB, short-term trade leveraging and the cash cycles are proxies, and the cash cycles use year-end rather than average balances. Confirm these with PACRA.
- Market share (a PACRA business-risk metric) isn't scored yet because it needs sector dispatch totals.
- Only one sector is covered so far. Adding a sector means adding a YAML file and checking the extraction fields.

## Phase 2 (after PACRA engagement)

1. **Backtest:** run the tool on the listed cement companies PACRA rates, compare the indicative band with the published rating, and report the share that falls within ±1 notch.
2. **Calibrate:** fit the scorecard weights to PACRA's actual ratings, or add a monotonic GBM or ordinal model *only if* the labelled history supports it.
3. **Extend coverage:** add more sectors (textiles, IPPs), persistent storage, user roles, and on-prem hosting with open-weights models if confidential data is involved.
