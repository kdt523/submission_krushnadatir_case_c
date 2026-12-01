# Case C pipeline

Run from the submission folder (one command):

    pip install -r code/requirements.txt
    python code/run_pipeline.py                 # finds ../input_data or ./input_data
    python code/run_pipeline.py --input <dir>   # or point at the raw CSV folder

| File | Layer | What it does |
|---|---|---|
| `etl.py` | raw -> clean -> target | Reads the CSVs as text, applies every cleaning rule, writes the DQ log, rejects exact duplicates only, and loads `fact_gl_line` + `dim_*` to `output/` (CSV + `gl_warehouse.sqlite`) |
| `kpis.py` | KPI | Journal balance check, monthly trial balance, gross margin % by segment/month (USD), close quality, claim checks |
| `report.py` | presentation | Writes every number into `Case_C_Results.xlsx`; KPI tabs are rebuilt on each run |
| `run_pipeline.py` | orchestration | Runs all three, prints row counts in/out, asserts reconciliations |

Key rules (constants at the top of `etl.py`):
- Report on `fiscal_period`; USD = local x `avg_rate` of that period.
- Signed amount = debit - credit. Revenue = -signed, Cost of Sales = +signed; intercompany (420000/540000) and unmapped (599999) are excluded from GM.
- Journal imbalances of 0.01 or less = rounding; anything larger = OUT_OF_BALANCE.
- Late = `entry_timestamp` >= 5th calendar day 00:00 of the month after `fiscal_period`. Unit = journal.
- FX: duplicate key -> keep the rate closest to the neighbouring months; rate >10x off the median and fixable by 1/x -> invert; missing month -> mean of neighbours (flagged).
