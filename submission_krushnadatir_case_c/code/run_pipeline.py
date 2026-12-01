"""
run_pipeline.py - one command, end to end:

    python code/run_pipeline.py [--input PATH_TO_input_data]

raw CSVs -> etl.py (clean + DQ log + target model) -> kpis.py -> report.py (Case_C_Results.xlsx)
Outputs: output/*.csv, output/gl_warehouse.sqlite, Case_C_Results.xlsx (in the submission folder).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import etl      # noqa: E402
import kpis     # noqa: E402
import report   # noqa: E402

SUBMISSION = HERE.parent


def find_input(arg: str | None) -> Path:
    candidates = [Path(arg)] if arg else [SUBMISSION / "input_data", SUBMISSION.parent / "input_data"]
    for c in candidates:
        if (c / "gl_journal_lines.csv").exists():
            return c.resolve()
    sys.exit(f"input_data not found; tried {[str(c) for c in candidates]} - pass --input")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", help="folder containing the 5 source CSVs")
    args = ap.parse_args()
    input_dir = find_input(args.input)
    out_dir = SUBMISSION / "output"
    print(f"[1/3] ETL  : reading {input_dir}")
    tables, raw = etl.run(input_dir, out_dir)

    print("\nRow counts (source -> loaded / rejected)")
    for r in tables["etl_row_counts"].itertuples():
        rej = "n/a" if r.rejected != r.rejected else int(r.rejected)
        print(f"  {r.table:<16} {r.source_rows:>6} -> {r.loaded:>6} / {rej}")

    fact = tables["fact_gl_line"]
    rc = tables["etl_row_counts"].iloc[0]
    assert rc.loaded + rc.rejected == rc.source_rows, "fact rows do not reconcile to source"
    assert not fact.duplicated(["journal_id", "line_no"]).any(), "duplicate journal line key"
    assert fact.avg_rate.notna().all(), "line without FX rate"
    assert (fact.debit_amount >= 0).all() and (fact.credit_amount >= 0).all(), "negative amount survived"
    print("  reconciliation checks: PASS")

    print("[2/3] KPIs")
    k = kpis.build(tables, raw)
    print("\nGross margin % (USD, ex-intercompany)\n", k["gm_pivot"].round(1).to_string())
    print("\nClose quality\n", k["cq_period"][["fiscal_period", "total_journals", "manual_journals", "manual_pct",
                                              "late_journals", "late_pct_of_manual"]].round(1).to_string(index=False))
    print("\nJournal balance status:", k["journals"].status.value_counts().to_dict())
    h = report.headline(tables, k)
    print(f"\nClaim 1  EG April revenue: dashboard ${h['eg_apr_raw']:,.0f}  vs validated ${h['eg_apr']:,.0f} "
          f"({h['eg_apr_vs_q1']:+.1f}% vs Jan-Mar avg)")
    print("Claim 2  eMobility GM% (validated):", {m: round(v, 1) for m, v in h["em"].items()})

    print("[3/3] Report")
    xlsx = SUBMISSION / "Case_C_Results.xlsx"
    report.run(xlsx, xlsx, tables, k)
    print(f"  written {xlsx}\n  outputs  {out_dir}")


if __name__ == "__main__":
    main()
