# DPR-Lens
Evidence-linked DPR review: LLM extracts, rules validate, officer decides.

    pip install -r requirements.txt
    pytest
    streamlit run app.py

Layout: `ingest.py` (PDF->chunks) · `extract.py` (LLM->JSON, cached) · `db.py` (SQLite) ·
`rules/` (checks) · `irc_rules.yaml` (clause table) · `report.py` (export) · `app.py` (UI).

## Phase 0 checklist
1. `python -m venv .venv`, activate it (`.venv\Scripts\activate` on Windows), then `pip install -r requirements.txt`.
2. `copy .env.example .env` and set `ANTHROPIC_API_KEY` (`.env` is gitignored).
3. Put the downloaded sample DPR files (PDF, xlsx, csv, docx) in `data/samples/`.
   Google Drive downloads arrive as .zip files: extract them inside `data/samples/` (the script skips zips).
   That folder is gitignored: **never commit or share the sample data.**
4. From the project root, run `python scripts/inventory.py` (or `python scripts/inventory.py <folder>`).
   It prints one row per file and writes `inventory.csv` (also gitignored) with page count, size,
   text-vs-scanned, tables found in the first 20 pages, and a doc-type guess.
