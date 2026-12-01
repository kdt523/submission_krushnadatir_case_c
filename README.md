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
