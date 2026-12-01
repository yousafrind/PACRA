# Credit Rating Analyst Assistant: Cement (prototype)

This is an AI-assisted workflow for a PACRA rating analyst. You upload a cement company's audited annual reports. The tool then:

1. extracts standardised financials, with the source page for every figure
2. validates them
3. computes ratios
4. scores them against a sector scorecard
5. pulls the relevant parts of the methodology
6. drafts a Rating Committee memo

The analyst corrects any figures, sets the qualitative notching, and approves the draft. Everything the analyst does is logged.

**The output is an indicative band for analyst review, not a rating.** The scorecard weights in `config/cement.yaml` are illustrative placeholders. Replace them with PACRA's methodology factors.

## Run it

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env        # then put your ANTHROPIC_API_KEY in .env (needed for PDF extraction and the memo narrative)
streamlit run app.py
```

- **No API key:** choose *Fictional sample company* in the sidebar. The whole flow works except the narrative. Sample mode loads default documents from `sample/`: two fictional annual reports (`IndusRidge_AR2023.pdf`, `IndusRidge_AR2024.pdf`) and `Illustrative_Cement_Methodology.pdf`, which documents the scorecard regime. All three can be viewed in the app. Regenerate them with `python sample/make_samples.py` after editing the sample JSON or `config/cement.yaml`.
- **Real data:** choose *Upload annual reports* and add two or three years of reports, **oldest first**. Each report also contains the prior year's comparatives, so two reports give you three to four years. Optionally add the cement or corporate methodology PDF from pacra.com.
- **Command line:** `python graph.py sample/fictional_cement.json` or `python graph.py "Lucky Cement" ar2023.pdf ar2024.pdf --methodology meth.pdf`
- **Tests:** `pytest -q` (10 tests: ratios and scorecard hand-checked, validation flags, unit normalisation, number guard)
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
- DSCR uses a simple proxy: EBITDA ÷ (finance cost + current maturities). Align it with PACRA's definition.
- Only one sector is covered so far. Adding a sector means adding a YAML file and checking the extraction fields.

## Phase 2 (after PACRA engagement)

1. **Backtest:** run the tool on the listed cement companies PACRA rates, compare the indicative band with the published rating, and report the share that falls within ±1 notch.
2. **Calibrate:** fit the scorecard weights to PACRA's actual ratings, or add a monotonic GBM or ordinal model *only if* the labelled history supports it.
3. **Extend coverage:** add more sectors (textiles, IPPs), persistent storage, user roles, and on-prem hosting with open-weights models if confidential data is involved.
