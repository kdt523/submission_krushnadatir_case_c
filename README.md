## How to run (one command)

Requires Python 3.10+.

```bash
pip install -r submission_krushnadatir_case_c/code/requirements.txt
python submission_krushnadatir_case_c/code/run_pipeline.py
```

The run reads the raw CSVs in `input_data/` and prints row counts in and out plus the reconciliation checks. It writes the clean target model to `submission_krushnadatir_case_c/output/` (CSV + SQLite) and rebuilds `Case_C_Results.xlsx`. It is re-runnable and produces identical output on every run; this was tested on pandas 2.2 and 3.1.

