"""
etl.py - STEP 1 of the pipeline: read the raw CSVs, clean them, save clean tables.

Three kinds of decisions, every one written to the data-quality (DQ) log:
  FIX    - the value is clearly wrong and the right value is known (e.g. ' 400000' -> '400000')
  FLAG   - the value looks wrong but we can't know the right value, so we keep it and mark it
  REJECT - only exact duplicate rows; they are saved to rejected_gl_lines.csv, never just deleted
"""
import sqlite3

import pandas as pd

ROUNDING_TOLERANCE = 0.01   # a journal that is off by 1 cent or less is just rounding
FX_OUTLIER_FACTOR = 10      # a rate more than 10x the currency's normal rate is suspicious

dq_log = []                 # one row per data-quality finding


def log(table, issue, rows, action):
    dq_log.append({"table": table, "issue": issue, "rows_affected": int(rows), "action": action})


def read_csv(folder, name):
    # Read every column as text, so nothing is changed silently (e.g. ' 400000' stays as it is).
    # utf-8-sig removes the invisible BOM character at the start of the files.
    return pd.read_csv(folder / f"{name}.csv", dtype=str, keep_default_na=False, encoding="utf-8-sig")


# ---------------------------------------------------------------- 1. chart of accounts
def clean_accounts(coa):
    coa["gl_account"] = coa["gl_account"].str.strip()

    # Same category written in different cases ('revenue', 'Revenue') -> one standard spelling
    names = {"balance sheet": "Balance Sheet", "revenue": "Revenue", "cost of sales": "Cost of Sales",
             "sg&a": "SG&A", "r&d": "R&D", "other": "Other"}
    new_fs_line = coa["fs_line"].str.strip().str.lower().map(names)
    log("chart_of_accounts", "fs_line spelt in different cases", (new_fs_line != coa["fs_line"]).sum(), "FIX: standard spelling")
    coa["fs_line"] = new_fs_line

    # Account 410000 is listed twice -> keep the first one
    duplicates = coa.duplicated("gl_account")
    log("chart_of_accounts", "Account listed twice (410000)", duplicates.sum(), "FIX: keep first")
    coa = coa[~duplicates].copy()

    coa["is_intercompany"] = coa["is_intercompany"].str.upper() == "Y"
    return coa


# ---------------------------------------------------------------- 2. FX rates
def clean_fx(fx):
    fx["avg_rate"] = fx["avg_rate"].astype(float)

    # "Normal" rate for each currency = the median (middle value) of all its months
    fx["normal_rate"] = fx.groupby("from_currency")["avg_rate"].transform("median")

    # a) Duplicate (EUR March has two rates) -> keep the one closest to the normal rate
    fx["distance"] = (fx["avg_rate"] - fx["normal_rate"]).abs()
    fx = fx.sort_values("distance")                                   # closest rate comes first
    duplicates = fx.duplicated(["from_currency", "rate_month"])       # the second copy = True
    fx = fx[~duplicates]
    log("fx_rates", "Two rates for the same currency and month (EUR 2026-03)", duplicates.sum(),
        "FIX: keep the rate closest to normal")

    # b) Upside-down rate (INR April = 73.8 instead of 0.0135) -> use 1 / rate
    upside_down = fx["avg_rate"] > fx["normal_rate"] * FX_OUTLIER_FACTOR
    fx.loc[upside_down, "avg_rate"] = 1 / fx.loc[upside_down, "avg_rate"]
    log("fx_rates", "Rate entered upside down (INR 2026-04)", upside_down.sum(), "FIX: replace with 1 / rate")

    # c) Missing month (BRL May). Make an Excel-style grid: months down, currencies across.
    #    The missing rate is an empty cell; interpolate() fills it with the average of the cells above and below.
    grid = fx.pivot(index="rate_month", columns="from_currency", values="avg_rate")
    log("fx_rates", "Month missing (BRL 2026-05)", grid.isna().sum().sum(), "FIX: average of previous and next month")
    grid = grid.interpolate()

    # Turn the grid back into a normal list: one row per month and currency
    fx = grid.stack().reset_index(name="avg_rate")
    fx["to_currency"] = "USD"
    return fx[["rate_month", "from_currency", "to_currency", "avg_rate"]]


# ---------------------------------------------------------------- 3. journal lines (the main table)
def clean_gl(gl, coa, fx, companies, cost_centers):
    # a) Exact duplicate rows -> reject (keep the first copy, save the repeat to a file)
    duplicates = gl.duplicated()
    rejected = gl[duplicates]
    gl = gl[~duplicates].copy()
    log("gl_journal_lines", "Exact duplicate row", len(rejected), "REJECT: saved to rejected_gl_lines.csv")

    # b) Text -> numbers and dates
    gl["line_no"] = gl["line_no"].astype(int)
    gl["debit_amount"] = gl["debit_amount"].astype(float)
    gl["credit_amount"] = gl["credit_amount"].astype(float)
    gl["posting_date"] = pd.to_datetime(gl["posting_date"])
    gl["entry_timestamp"] = pd.to_datetime(gl["entry_timestamp"])

    # c) Account codes with spaces or '.0' at the end (' 400000', '131000.0')
    clean_account = gl["gl_account"].str.strip().str.replace(".0", "", regex=False)
    log("gl_journal_lines", "Account code with spaces or '.0'", (clean_account != gl["gl_account"]).sum(), "FIX: trim")
    gl["gl_account"] = clean_account

    # d) Blank currency -> the company's own currency
    gl = gl.merge(companies[["company_code", "local_currency", "segment"]], on="company_code", how="left")
    blank = gl["currency"] == ""
    gl.loc[blank, "currency"] = gl.loc[blank, "local_currency"]
    log("gl_journal_lines", "Currency blank", blank.sum(), "FIX: use company's local currency")

    # e) Negative debit = a credit typed as a minus debit -> move it to the credit side
    negative = gl["debit_amount"] < 0
    gl.loc[negative, "credit_amount"] = -gl.loc[negative, "debit_amount"]
    gl.loc[negative, "debit_amount"] = 0.0
    log("gl_journal_lines", "Negative debit amount", negative.sum(), "FIX: move to credit side")

    # f) Signed amount: debit is +, credit is -
    gl["signed_local"] = gl["debit_amount"] - gl["credit_amount"]

    # g) Convert to USD with the rate of the fiscal_period (like a VLOOKUP on currency + month)
    rates = fx.rename(columns={"from_currency": "currency", "rate_month": "fiscal_period"})
    gl = gl.merge(rates[["currency", "fiscal_period", "avg_rate"]], on=["currency", "fiscal_period"], how="left")
    gl["debit_usd"] = gl["debit_amount"] * gl["avg_rate"]
    gl["credit_usd"] = gl["credit_amount"] * gl["avg_rate"]
    gl["signed_usd"] = gl["signed_local"] * gl["avg_rate"]

    # h) Add account details. Account 599999 is not in the chart of accounts -> flag it
    gl = gl.merge(coa[["gl_account", "account_name", "fs_line", "is_intercompany"]], on="gl_account", how="left")
    unmapped = gl["fs_line"].isna()
    gl.loc[unmapped, "fs_line"] = "Unmapped (suspense)"
    gl["is_intercompany"] = gl["is_intercompany"].fillna(False).astype(bool)
    log("gl_journal_lines", "Account 599999 not in chart of accounts", unmapped.sum(), "FLAG: kept, left out of margin")

    # i) posting_date in a different month from fiscal_period -> flag (we report on fiscal_period)
    gl["posting_month"] = gl["posting_date"].dt.strftime("%Y-%m")
    wrong_month = gl["posting_month"] != gl["fiscal_period"]
    log("gl_journal_lines", "posting_date outside fiscal_period", wrong_month.sum(), "FLAG: report on fiscal_period")

    # j) Posting to a cost center that was already closed -> flag
    cc = cost_centers[["cost_center", "valid_to"]].drop_duplicates("cost_center")
    gl = gl.merge(cc, on="cost_center", how="left")
    closed_cc = gl["posting_date"].dt.strftime("%Y-%m-%d") > gl["valid_to"].fillna("9999-12-31")
    log("gl_journal_lines", "Posting to a closed cost center", closed_cc.sum(), "FLAG")

    # P&L accounts start with 4-8; they should always have a cost center -> flag if blank
    no_cc = gl["gl_account"].str[0].isin(["4", "5", "6", "7", "8"]) & (gl["cost_center"] == "")
    log("gl_journal_lines", "Revenue/expense line without cost center", no_cc.sum(), "FLAG")

    # k) Manual and late. Deadline = 5th of the next month at 00:00
    gl["is_manual"] = gl["source"] == "MANUAL"
    period_start = pd.to_datetime(gl["fiscal_period"] + "-01")
    gl["close_deadline"] = period_start + pd.DateOffset(months=1, days=4)
    gl["is_late"] = gl["entry_timestamp"] >= gl["close_deadline"]

    # Short text flags on every line, so anyone can filter the problem rows
    gl["dq_flags"] = ""
    gl.loc[unmapped, "dq_flags"] += "UNMAPPED_ACCOUNT "
    gl.loc[wrong_month, "dq_flags"] += "POSTING_DATE_OUTSIDE_PERIOD "
    gl.loc[closed_cc, "dq_flags"] += "CLOSED_COST_CENTER "
    gl = gl.drop(columns=["valid_to", "local_currency"])

    return gl.sort_values(["journal_id", "line_no"]), rejected


# ---------------------------------------------------------------- run all steps and save
def run(input_dir, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    dq_log.clear()

    raw_gl = read_csv(input_dir, "gl_journal_lines")
    raw_fx = read_csv(input_dir, "fx_rates")
    companies = read_csv(input_dir, "company_codes")
    cost_centers = read_csv(input_dir, "cost_centers")
    raw_coa = read_csv(input_dir, "chart_of_accounts")

    coa = clean_accounts(raw_coa.copy())
    fx = clean_fx(raw_fx.copy())
    fact, rejected = clean_gl(raw_gl.copy(), coa, fx, companies, cost_centers)

    row_counts = pd.DataFrame([
        {"table": "fact_gl_line", "source_rows": len(raw_gl), "loaded": len(fact), "rejected": len(rejected)},
        {"table": "dim_account", "source_rows": len(raw_coa), "loaded": len(coa), "rejected": len(raw_coa) - len(coa)},
        {"table": "dim_fx_rate", "source_rows": len(raw_fx), "loaded": len(fx), "rejected": 0},
        {"table": "dim_cost_center", "source_rows": len(cost_centers), "loaded": len(cost_centers), "rejected": 0},
        {"table": "dim_company", "source_rows": len(companies), "loaded": len(companies), "rejected": 0},
    ])

    tables = {
        "fact_gl_line": fact,
        "dim_account": coa,
        "dim_fx_rate": fx,
        "dim_cost_center": cost_centers,
        "dim_company": companies,
        "dq_log": pd.DataFrame(dq_log),
        "rejected_gl_lines": rejected,
        "etl_row_counts": row_counts,
    }

    # Save every table twice: as CSV files and as one SQLite database
    with sqlite3.connect(out_dir / "gl_warehouse.sqlite") as db:
        for name, df in tables.items():
            df.to_sql(name, db, if_exists="replace", index=False)
            df.to_csv(out_dir / f"{name}.csv", index=False)

    return tables, raw_fx
