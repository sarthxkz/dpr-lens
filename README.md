# DPR-Lens
Evidence-linked review of highway DPRs: an LLM extracts tables, deterministic rules check them, an officer decides.
Every finding cites the document, page and table row (or spreadsheet cell) it came from, and is marked
"Machine-generated, pending officer review".

## Setup
1. `python -m venv .venv`, then `.venv\Scripts\python -m pip install -r requirements.txt`.
2. `copy .env.example .env` and set **one** API key plus the model (`.env` is gitignored, never commit it):
   - Gemini: `GEMINI_API_KEY=...` and `DPR_MODEL=<a Gemini model id, e.g. gemini-3.8-flash>`
   - Anthropic: `ANTHROPIC_API_KEY=...` and `DPR_MODEL=claude-sonnet-5-5`
3. Put the downloaded sample files in `data/samples/`. Google Drive downloads arrive as .zip files: extract them
   inside `data/samples/`. That folder is gitignored: **never commit or share the sample data.**
4. Check everything works: `.venv\Scripts\python -m pytest -q`.

Use `.venv\Scripts\python ...` for every command below (the plain `streamlit` launcher may be blocked on Windows).

## Workflow
| Step | Command | Notes |
|---|---|---|
| 1. Inventory the samples | `python scripts/inventory.py` | pages, text vs scanned, tables, doc-type guess -> `inventory.csv` |
| 2. Extract (PDF, uses the API) | `python scripts/run_extract.py --file "Schedule B" --kind structures --pages 36-37` | kinds: `structures`, `segments`, `params`, `boq`. Add `--dry-run` to see what would be sent, at no cost |
| 2. Extract (BOQ spreadsheet, no API) | `python scripts/run_extract.py --file "Cost Estimate" --kind boq` | reads the `Abs-*` abstract sheets directly |
| 3. Spot-check extraction | `python scripts/spotcheck.py` | `spotcheck.html`: random rows beside their source page |
| 4. Run the checks | `python scripts/run_rules.py` | summary table, `findings.json`, `findings.xlsx` |
| 5. Review in the browser | `python -m streamlit run app.py` | then open http://localhost:8501 |
| 6. Evaluate | `python -m eval.run_all` | see Evaluation below |

What was extracted for NH-753B (pages chosen after searching the samples):
structures from Schedule B pp. 36-37 (culverts), segments from the TCS Schedule pp. 1-5 (126 stretches,
116+670 to 172+900), params from the Draft DPR p. 26 (project stretch, road length, design speed range, structure counts),
BOQ from the cost-estimate workbook. Lane width, carriageway width and curve radius are not in any table in these samples.

Extraction details: tables are parsed with pdfplumber (PyMuPDF `find_tables` as fallback) and cached in `cache/`;
chunks keep `[pN table M]` labels so every row keeps its page and table; LLM output is validated with Pydantic and
never "fixed" (invalid rows go to `logs/rejected.jsonl`); results are cached by content hash, so re-runs are free;
each run is logged to `logs/runs.jsonl` (pages, time per stage, API calls, tokens, estimated cost).
Scanned pages are reported, not OCR'd.

## Checks (deterministic Python, no LLM)
- **Chainage continuity:** gaps (Critical), overlaps (Major), malformed or repeated segments (Minor), stretch start/end
  vs the project stretch in params, structures outside the stretch (Major).
- **Schedule consistency:** structures in the technical schedule vs every other document listing structures,
  matched one-to-one by kind and chainage; missing/extra (Major), dimension differences (Major; span > 10 % Critical),
  chainage shifts of 5 m up to the tolerance (Minor), a value given in only one document (Advisory).
- **BOQ:** qty x rate vs amount, sub-totals and totals, duplicate codes, same description and rate under different codes,
  negative quantity/rate (Major), zero quantity/rate that still carries an amount (Advisory), inconsistent units.
- **IRC-style rules** from `dprlens/irc_rules.yaml`. **No code limits are filled in.** Each rule has a `source` and
  `verified` flag; a blank limit is skipped, and unverified rules are labelled "Rule value pending verification" and
  capped at Advisory. Fill limits from the IRC code or the DPR's design-standards chapter yourself.

Every finding goes through `observations.py`: findings without a page/cell are dropped and logged
(`logs/dropped_findings.jsonl`), duplicates are removed, more than 3 findings of one rule in one document are grouped
into one "N items with ..." finding (all evidence kept), and the list is sorted by severity then document/chainage.
All thresholds live in `dprlens/config.py`.

## Review UI
Sidebar: project name, database, officer name, chainage tolerance, rule toggles, **Run checks**.
Main view: documents table, severity cards, filters and search, findings table (F-001, F-002, ... by severity).
Click a row for the full observation, the evidence page with the row highlighted, and **Accept / Reject / Comment**.
Reviews are saved in the `reviews` table of the DB, keyed by a stable finding hash, so they survive re-runs.
Export Excel or CSV (optionally reviewed only). Light and dark themes: top-right menu > Settings > Theme.

## Evaluation
`python -m eval.run_all` (seed 42, reproducible, no API calls):
- **A. Recall** on errors injected into `eval/eval.db` (a copy; the real DB is never touched), plus decoys that must
  not trigger anything. The real data lacks some tables, so synthetic "Eval mirror" documents are added and labelled as such.
- **B. Precision:** label `eval/baseline_findings.csv` (TP / FP / unclear), then `python -m eval.score --baseline`.
- **C. Extraction accuracy:** label `eval/extraction_labels.csv` (correct Y/N, wrong_field, notes), then `python -m eval.score`.
- **D. Runtime and cost** from `logs/runs.jsonl`.

Results: `eval/results.md` (tables ready to paste) and `eval/results.json`.

## Layout
`dprlens/`: `ingest.py` (PDF -> cached tables -> chunks) · `extract.py` (LLM -> validated rows) · `boq_xlsx.py` ·
`db.py` (SQLite, reviews) · `normalize.py` (chainages, numbers, kinds, units) · `load.py` (DB -> rule objects) ·
`params.py` (param aliases/units) · `rules/` · `irc_rules.yaml` · `observations.py` (guard, ids, grouping) ·
`config.py` (thresholds) · `report.py` · `ui/` (app helpers).
`scripts/`: inventory, run_extract, run_rules, spotcheck, verify_sheet. `eval/`: inject, score, extraction_eval, run_all.

## Never commit
`data/samples/`, `.env`, `*.db`, `cache/`, `logs/`, `inventory.csv`, `findings.*`, `spotcheck*`, `verification.xlsx`,
and the generated files in `eval/` are all gitignored because they contain sample data or keys.
