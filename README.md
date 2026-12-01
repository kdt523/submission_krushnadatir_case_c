# Case C – Record April for Electrical Global, pricing review for eMobility?

**Candidate:** Krushna Datir  ·  Finance Data Engineering case study (GL data, Jan–Jun 2026)

The full case brief is in [`CASE_BRIEF.md`](CASE_BRIEF.md).

## Recommendation (summary)

**Modified plan: no-go on both claims as stated.**

1. **No "record April" for Electrical Global.** The spike comes from an FX data error. The INR April rate was loaded the wrong way round (73.828 instead of 0.013545), so India's revenue was inflated about 5,500x and the dashboard showed **$23.3bn**. Validated April revenue is **$27.0M**, which is **3.8% below** the Jan–Mar average.
2. **No eMobility pricing review based on a "sliding margin".** On `fiscal_period` the gross margin dipped to **21.4% in March** and then rose for three months to **26.7% in June**, the H1 high. The apparent slide appears only when the data is grouped by `posting_date`: a EUR 665k April invoice was keyed with a May date.
3. **Instead:** fix the FX table and lock the dashboard to `fiscal_period`. If eMobility profitability is the concern, run a structural cost/mix review (24.0% H1 vs 35.1% for the group).

The books mostly balance. **4 journals** are genuinely out of balance (about $30k). The other 519 differences are 0.01 rounding. Close quality: 10.2% of journals are manual, and all 56 late journals are manual.

The full results, charts and data-quality log are in
[`submission_krushnadatir_case_c/Case_C_Results.xlsx`](submission_krushnadatir_case_c/Case_C_Results.xlsx).

## How to run (one command)

Requires Python 3.10+.

```bash
pip install -r submission_krushnadatir_case_c/code/requirements.txt
python submission_krushnadatir_case_c/code/run_pipeline.py
```

The run reads the raw CSVs in `input_data/` and prints row counts in and out plus the reconciliation checks. It writes the clean target model to `submission_krushnadatir_case_c/output/` (CSV + SQLite) and rebuilds `Case_C_Results.xlsx`. It is re-runnable and produces identical output on every run; this was tested on pandas 2.2 and 3.1.

## Repository layout

```
input_data/                      raw source CSVs (unchanged, as provided)
Data_Dictionary_Case_C.xlsx      column definitions (as provided)
CASE_BRIEF.md                    the case brief
submission_krushnadatir_case_c/
├── Case_C_Results.xlsx          deliverable: recommendation, KPI tabs, DQ log, AI declaration
├── code/
│   ├── run_pipeline.py          entry point: ETL -> KPIs -> workbook, with row-count assertions
│   ├── etl.py                   cleaning rules, data-quality log, target model
│   ├── kpis.py                  journal check, trial balance, gross margin %, close quality, claim checks
│   ├── report.py                writes every number into the workbook (nothing typed by hand)
│   ├── requirements.txt
│   └── README.md                rule definitions
└── output/                      generated clean tables, DQ log, rejected rows, run log
```

## Pipeline architecture

```mermaid
flowchart LR
    subgraph RAW["1 · Raw layer"]
        A1[gl_journal_lines.csv]
        A2[chart_of_accounts.csv]
        A3[cost_centers.csv]
        A4[company_codes.csv]
        A5[fx_rates.csv]
    end

    subgraph ETL["2 · Clean layer (etl.py)"]
        B1[Read all columns as text]
        B2[Fix / flag / reject rules]
        B3[DQ log + rejected rows]
    end

    subgraph MODEL["3 · Target model (star schema)"]
        C1[(fact_gl_line)]
        C2[(dim_account)]
        C3[(dim_fx_rate)]
        C4[(dim_cost_center)]
        C5[(dim_company)]
    end

    subgraph KPI["4 · KPI layer (kpis.py)"]
        D1[Journal & monthly trial balance]
        D2[Gross margin % by segment, USD]
        D3[Close quality: manual % & late]
        D4[Claim checks: EG April, eMobility]
    end

    subgraph OUT["5 · Presentation (report.py)"]
        E1[Case_C_Results.xlsx]
    end

    RAW --> B1 --> B2 --> B3
    B2 --> MODEL
    MODEL --> KPI --> OUT
    B3 --> OUT
```

`run_pipeline.py` runs the five layers in order with one command.

| Layer | What happens | Why |
|---|---|---|
| **1. Raw** | The five source CSVs are read exactly as extracted. Every column is read as text so that values like `' 400000'` or `'131000.0'` aren't silently changed. | Keeps the source untouched, so every fix is visible in code. |
| **2. Clean** (`etl.py`) | Each rule fixes, flags or rejects data and writes a row to `dq_log`. Fixes: trimming account codes, filling blank currency, moving negative debits to the credit side, correcting FX rates. Flags: wrong posting dates, unmapped account 599999, closed cost centers, unbalanced journals. Rejects: exact duplicates only, saved to `rejected_gl_lines`. | No row is dropped silently, and every decision is traceable. |
| **3. Target model** | A star schema: one fact table at journal-line grain, joined to accounts, FX rates, cost centers and companies. Each line carries USD amounts (`local × avg_rate` of the `fiscal_period`), a signed amount (`debit − credit`), and `is_manual`, `is_late`, `balance_status` and `dq_flags` columns. Saved as CSV and SQLite. | One clean, reusable table that every KPI reads from. |
| **4. KPIs** (`kpis.py`) | Journal and company-month balance checks (±0.01 rounding tolerance), gross margin % by segment and month (intercompany excluded), manual and late journal rates, and side-by-side "dashboard vs validated" checks for both claims. | Business logic is kept separate from cleaning, so a rule can be changed in one place. |
| **5. Presentation** (`report.py`) | Writes every number, table and chart into the workbook. KPI tabs are rebuilt on each run. | Nothing is typed by hand, so the workbook always matches the code. |

**Controls built in:** the run stops if loaded + rejected rows don't equal source rows, if the `journal_id + line_no` key isn't unique, if any line has no FX rate, or if a negative amount survives cleaning. The run is re-runnable: the same input always gives identical output. Rule settings (rounding tolerance, FX outlier factor) are constants at the top of `etl.py`.

## Pipeline at a glance

| Table | Grain | Rows in → loaded / rejected |
|---|---|---|
| fact_gl_line | journal line | 11,239 → 11,229 / 10 (exact duplicates, kept in `rejected_gl_lines.csv`) |
| dim_account | GL account | 31 → 30 / 1 (duplicate 410000) |
| dim_fx_rate | currency × month | 72 → 72 (1 duplicate removed, 1 inverted rate fixed, 1 missing month estimated) |
| dim_cost_center | cost center | 60 → 60 |
| dim_company | company | 10 → 10 |

No row is dropped silently. Every problem is fixed, flagged or rejected, and the reason is recorded in `output/dq_log.csv`.

## AI use

AI tool usage is disclosed in the **AI Declaration** tab of the workbook, as required by the case.
