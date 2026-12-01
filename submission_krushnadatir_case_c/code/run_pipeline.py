"""
run_pipeline.py - runs the whole pipeline with one command:

    python code/run_pipeline.py

    STEP 1  etl.py     read raw CSVs -> clean -> save clean tables (output/)
    CHECKS             stop if any row went missing or a rule broke
    STEP 2  kpis.py    trial balance, gross margin %, close quality, claim checks
    STEP 3  report.py  write everything into Case_C_Results.xlsx
"""
from pathlib import Path

import etl
import kpis
import report

SUBMISSION = Path(__file__).resolve().parent.parent      # the submission folder
INPUT = SUBMISSION.parent / "input_data"                  # the raw CSVs
OUTPUT = SUBMISSION / "output"

# STEP 1 - clean the data
print("STEP 1: cleaning", INPUT)
tables, raw_fx = etl.run(INPUT, OUTPUT)
print(tables["etl_row_counts"].to_string(index=False))

# CHECKS - if any of these is not true, the run stops with an error
fact = tables["fact_gl_line"]
counts = tables["etl_row_counts"].iloc[0]
assert counts["loaded"] + counts["rejected"] == counts["source_rows"], "rows went missing"
assert not fact.duplicated(["journal_id", "line_no"]).any(), "duplicate journal line"
assert fact["avg_rate"].notna().all(), "a line has no FX rate"
assert (fact["debit_amount"] >= 0).all(), "a negative debit is still there"
print("Checks: PASS")

# STEP 2 - calculate the KPIs
print("\nSTEP 2: KPIs")
k = kpis.build(fact, raw_fx)
print("\nGross margin %\n", k["gross_margin"].round(1).to_string())
print("\nClose quality\n", k["close_quality"].round(1).to_string(index=False))
print("\nJournal status:", k["journals"]["status"].value_counts().to_dict())
print("\nClaim 1 - Electrical Global revenue\n", k["claim1"].round(1).to_string(index=False))
print("\nClaim 2 - eMobility gross margin %\n", k["claim2"].round(1).to_string(index=False))

# STEP 3 - write the Excel report
report.run(SUBMISSION / "Case_C_Results.xlsx", tables, k)
print("\nSTEP 3: written Case_C_Results.xlsx")
