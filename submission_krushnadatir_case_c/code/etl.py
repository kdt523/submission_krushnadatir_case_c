"""
etl.py - Extract raw GL CSVs, clean them with documented rules, load a clean target model.

Layers
  raw      : CSVs read as text exactly as extracted (no type coercion on read)
  clean    : typed, standardised, every fix/flag recorded in a data-quality (DQ) log
  target   : dim_company, dim_account, dim_cost_center, dim_fx_rate, fact_gl_line
             written to output/*.csv and output/gl_warehouse.sqlite

No row is dropped silently: exact duplicate rows are the only rejection and they go to
output/rejected_gl_lines.csv with a reason. Everything else is kept and flagged.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

REPORT_PERIODS = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]
ROUNDING_TOLERANCE = 0.01        # journal/TB differences <= 1 cent are treated as rounding
FX_OUTLIER_FACTOR = 10           # rate > 10x or < 1/10x of currency median = outlier
UNMAPPED_FS_LINE = "Unmapped (suspense)"


class DQLog:
    """Collects one row per data-quality rule: what was found, how much, what we did."""

    def __init__(self):
        self.rows = []

    def add(self, table, column, issue, rows, value_usd, action, reason, examples=""):
        self.rows.append(dict(table=table, column=column, issue=issue, rows_affected=int(rows),
                              value_usd=None if value_usd is None else round(float(value_usd), 2),
                              action=action, reason=reason, examples=examples))

    def frame(self):
        return pd.DataFrame(self.rows)


def _read(path: Path) -> pd.DataFrame:
    # utf-8-sig strips the BOM present in every source file; keep_default_na=False keeps blanks as ''
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def _examples(s: pd.Series, n=3) -> str:
    return ", ".join(map(str, pd.Series(s).drop_duplicates().head(n)))


# ----------------------------------------------------------------------------- dimensions
def clean_accounts(raw: pd.DataFrame, dq: DQLog) -> pd.DataFrame:
    coa = raw.copy()
    coa["gl_account"] = coa["gl_account"].str.strip()
    # fs_line comes in mixed case ('balance sheet', 'sg&a', 'r&d', 'revenue') -> canonical labels
    canon = {"balance sheet": "Balance Sheet", "revenue": "Revenue", "cost of sales": "Cost of Sales",
             "sg&a": "SG&A", "r&d": "R&D", "other": "Other"}
    lower = coa["fs_line"].str.strip().str.lower()
    changed = coa["fs_line"] != lower.map(canon)
    coa["fs_line"] = lower.map(canon)
    dq.add("chart_of_accounts", "fs_line", "Inconsistent capitalisation of fs_line",
           changed.sum(), None, "Fix: map to canonical label",
           "Same category spelt differently would split Revenue/CoS totals",
           _examples(raw.loc[changed, "fs_line"]))
    dup = coa.duplicated("gl_account", keep="first")
    dq.add("chart_of_accounts", "gl_account", "Duplicate account key (410000 listed twice: "
           "'Service Revenue' and 'Services Revenue (old)')", dup.sum(), None,
           "Fix: keep first record", "Both rows are Revenue / not intercompany, so classification "
           "is unaffected; a duplicate key would double revenue lines on join",
           _examples(coa.loc[dup, "account_name"]))
    coa = coa[~dup].copy()
    coa["is_intercompany"] = coa["is_intercompany"].str.strip().str.upper().eq("Y")
    return coa.reset_index(drop=True)


def clean_fx(raw: pd.DataFrame, dq: DQLog) -> pd.DataFrame:
    fx = raw.copy()
    fx["avg_rate"] = fx["avg_rate"].astype(float)
    fx["fx_status"] = "source"
    fx = fx.sort_values(["from_currency", "rate_month"]).reset_index(drop=True)

    # 1) duplicate (currency, month): keep the rate closest to the average of neighbouring months
    keep_idx, dup_notes = [], []
    for (cur, month), grp in fx.groupby(["from_currency", "rate_month"]):
        if len(grp) == 1:
            keep_idx.append(grp.index[0])
            continue
        others = fx[(fx.from_currency == cur) & (fx.rate_month != month)].set_index("rate_month")["avg_rate"]
        prev_m = (pd.Period(month) - 1).strftime("%Y-%m")
        next_m = (pd.Period(month) + 1).strftime("%Y-%m")
        ref = others.reindex([prev_m, next_m]).mean()
        best = (grp["avg_rate"] - ref).abs().idxmin()
        keep_idx.append(best)
        fx.loc[best, "fx_status"] = "duplicate resolved"
        dup_notes.append(f"{cur} {month}: {list(grp.avg_rate)} -> kept {fx.loc[best, 'avg_rate']}")
    n_dup = len(fx) - len(keep_idx)
    fx = fx.loc[sorted(keep_idx)].reset_index(drop=True)
    dq.add("fx_rates", "rate_month", "Two different rates for the same currency and month",
           n_dup, None, "Fix: keep rate closest to adjacent-month average; other row excluded from lookup",
           "A duplicate key would double every line of that currency/month on join", "; ".join(dup_notes))

    # 2) inverted / outlier rates (e.g. INR April quoted as INR per USD instead of USD per INR)
    inv_notes = []
    for cur, grp in fx.groupby("from_currency"):
        med = grp["avg_rate"].median()
        for i, r in grp.iterrows():
            ratio = r.avg_rate / med
            if ratio > FX_OUTLIER_FACTOR or ratio < 1 / FX_OUTLIER_FACTOR:
                inverted = 1 / r.avg_rate
                if abs(inverted / med - 1) < 0.2:
                    fx.loc[i, "avg_rate"] = inverted
                    fx.loc[i, "fx_status"] = "inverted rate corrected"
                    inv_notes.append(f"{cur} {r.rate_month}: {r.avg_rate} -> {inverted:.6f}")
                else:
                    fx.loc[i, "fx_status"] = "outlier - not corrected"
    dq.add("fx_rates", "avg_rate", "Rate quoted the wrong way round (local per USD instead of USD per local)",
           len(inv_notes), None, "Fix: replace with 1/rate (within 20% of the currency's median afterwards)",
           "INR 73.828 would turn INR 1 into USD 73.8 - inflates India/Electrical Global USD ~5,500x",
           "; ".join(inv_notes))

    # 3) missing month for a currency in the reporting window -> average of neighbouring months
    miss_notes = []
    add_rows = []
    for cur, grp in fx.groupby("from_currency"):
        have = grp.set_index("rate_month")["avg_rate"]
        for m in REPORT_PERIODS:
            if m in have.index:
                continue
            prev_m = (pd.Period(m) - 1).strftime("%Y-%m")
            next_m = (pd.Period(m) + 1).strftime("%Y-%m")
            neighbours = have.reindex([prev_m, next_m]).dropna()
            rate = neighbours.mean()
            add_rows.append(dict(rate_month=m, from_currency=cur, to_currency="USD", avg_rate=rate,
                                 fx_status="missing - estimated from adjacent months"))
            miss_notes.append(f"{cur} {m}: estimated {rate:.6f} from {list(neighbours.index)}")
    if add_rows:
        fx = pd.concat([fx, pd.DataFrame(add_rows)], ignore_index=True)
    dq.add("fx_rates", "rate_month", "Missing rate for a currency/month in Jan-Jun 2026",
           len(miss_notes), None, "Fix (estimate): mean of previous and next month, flagged fx_status",
           "Without it every BR01 May line drops out of USD totals (inner join) or converts to null",
           "; ".join(miss_notes))
    return fx.sort_values(["from_currency", "rate_month"]).reset_index(drop=True)


def clean_cost_centers(raw: pd.DataFrame) -> pd.DataFrame:
    cc = raw.copy()
    cc["valid_from"] = pd.to_datetime(cc["valid_from"])
    # 9999-12-31 = open-ended; it is outside pandas' datetime range so map it to Timestamp.max
    cc["valid_to"] = pd.to_datetime(cc["valid_to"].replace("9999-12-31", "2262-04-11"))
    cc["is_active"] = cc["active_flag"].str.upper().eq("Y")
    return cc


# ----------------------------------------------------------------------------- fact
def clean_gl(raw: pd.DataFrame, coa, cc, companies, fx, dq: DQLog):
    gl = raw.copy()
    gl.insert(0, "source_row", np.arange(2, len(gl) + 2))   # row number in the CSV (header = row 1)
    n_in = len(gl)

    # --- duplicates: identical in every source column -> reject the repeat (keep first)
    src_cols = [c for c in raw.columns]
    dup = gl.duplicated(src_cols, keep="first")
    rejected = gl[dup].copy()
    rejected["reject_reason"] = "Exact duplicate of an earlier row (same journal_id, line_no and all values)"
    gl = gl[~dup].copy()

    # --- types
    gl["line_no"] = gl["line_no"].astype(int)
    gl["debit_amount"] = gl["debit_amount"].astype(float)
    gl["credit_amount"] = gl["credit_amount"].astype(float)
    gl["posting_date"] = pd.to_datetime(gl["posting_date"], format="%Y-%m-%d")
    gl["entry_timestamp"] = pd.to_datetime(gl["entry_timestamp"], format="%Y-%m-%d %H:%M:%S")

    # --- gl_account stored as text with stray spaces / '.0' (Excel round trip)
    raw_acct = gl["gl_account"]
    gl["gl_account"] = raw_acct.str.strip().str.replace(r"\.0+$", "", regex=True)
    fixed = raw_acct != gl["gl_account"]

    # --- currency blank -> company's local currency
    gl = gl.merge(companies[["company_code", "local_currency", "segment", "region", "entity_name"]],
                  on="company_code", how="left", validate="many_to_one")
    blank_cur = gl["currency"].str.strip() == ""
    gl.loc[blank_cur, "currency"] = gl.loc[blank_cur, "local_currency"]
    cur_mismatch = gl["currency"] != gl["local_currency"]

    # --- negative debit/credit: a credit keyed as a negative debit (or vice versa) -> swap side
    neg_d = gl["debit_amount"] < 0
    neg_c = gl["credit_amount"] < 0
    gl["raw_debit_amount"] = gl["debit_amount"]
    gl["raw_credit_amount"] = gl["credit_amount"]
    gl.loc[neg_d, "credit_amount"] = gl.loc[neg_d, "credit_amount"] - gl.loc[neg_d, "debit_amount"]
    gl.loc[neg_d, "debit_amount"] = 0.0
    gl.loc[neg_c, "debit_amount"] = gl.loc[neg_c, "debit_amount"] - gl.loc[neg_c, "credit_amount"]
    gl.loc[neg_c, "credit_amount"] = 0.0

    # --- signed amount and USD conversion at fiscal_period average rate
    gl["signed_local"] = gl["debit_amount"] - gl["credit_amount"]       # +debit / -credit
    rates = fx.rename(columns={"rate_month": "fiscal_period", "from_currency": "currency"})
    gl = gl.merge(rates[["fiscal_period", "currency", "avg_rate", "fx_status"]],
                  on=["fiscal_period", "currency"], how="left", validate="many_to_one")
    gl["debit_usd"] = gl["debit_amount"] * gl["avg_rate"]
    gl["credit_usd"] = gl["credit_amount"] * gl["avg_rate"]
    gl["signed_usd"] = gl["signed_local"] * gl["avg_rate"]
    usd_abs = gl["debit_usd"] + gl["credit_usd"]   # line value in USD, used to size DQ issues

    # --- account attributes
    gl = gl.merge(coa[["gl_account", "account_name", "account_type", "fs_line", "is_intercompany"]],
                  on="gl_account", how="left", validate="many_to_one")
    unmapped = gl["account_name"].isna()
    gl.loc[unmapped, "fs_line"] = UNMAPPED_FS_LINE
    gl.loc[unmapped, "account_name"] = "UNMAPPED - not in chart_of_accounts"
    gl.loc[unmapped, "is_intercompany"] = False
    gl["is_intercompany"] = gl["is_intercompany"].astype(bool)

    # --- period / date checks
    gl["posting_month"] = gl["posting_date"].dt.strftime("%Y-%m")
    period_mismatch = gl["posting_month"] != gl["fiscal_period"]
    out_of_scope = ~gl["fiscal_period"].isin(REPORT_PERIODS)

    # --- cost-center checks
    is_pl = gl["gl_account"].str[0].isin(list("45678"))
    cc_m = gl[["cost_center", "company_code", "posting_date"]].merge(
        cc[["cost_center", "company_code", "valid_from", "valid_to", "is_active"]].rename(
            columns={"company_code": "cc_company"}), on="cost_center", how="left")
    has_cc = gl["cost_center"].str.strip() != ""
    cc_missing_pl = is_pl & ~has_cc
    cc_unknown = has_cc & cc_m["cc_company"].isna().values
    cc_wrong_co = has_cc & ~cc_unknown & (cc_m["cc_company"].values != gl["company_code"].values)
    cc_expired = has_cc & ~cc_unknown & ((gl["posting_date"].values > cc_m["valid_to"].values) |
                                         (gl["posting_date"].values < cc_m["valid_from"].values))
    cc_on_bs = ~is_pl & has_cc

    # --- line flags (pipe-separated so one line can carry several)
    flags = {
        "ACCOUNT_FORMAT_FIXED": fixed, "CURRENCY_FILLED": blank_cur, "CURRENCY_MISMATCH": cur_mismatch,
        "NEGATIVE_AMOUNT_SWAPPED": neg_d | neg_c, "UNMAPPED_ACCOUNT": unmapped,
        "POSTING_DATE_OUTSIDE_PERIOD": period_mismatch, "PERIOD_OUT_OF_SCOPE": out_of_scope,
        "PL_LINE_NO_COST_CENTER": cc_missing_pl, "COST_CENTER_UNKNOWN": cc_unknown,
        "COST_CENTER_OTHER_COMPANY": cc_wrong_co, "COST_CENTER_EXPIRED": cc_expired,
        "COST_CENTER_ON_BALANCE_SHEET": cc_on_bs, "FX_ESTIMATED_OR_CORRECTED": gl["fx_status"].ne("source"),
        "FX_MISSING": gl["avg_rate"].isna(),
    }
    flag_df = pd.DataFrame({k: np.asarray(v, dtype=bool) for k, v in flags.items()}, index=gl.index)
    gl["dq_flags"] = flag_df.apply(lambda r: "|".join(r.index[r.values]), axis=1)

    # --- journal-level balance check (after the sign fix)
    j = gl.groupby("journal_id").agg(debit=("debit_amount", "sum"), credit=("credit_amount", "sum"))
    j["diff"] = (j["debit"] - j["credit"]).round(2)
    j["balance_status"] = np.where(j["diff"] == 0, "BALANCED",
                                   np.where(j["diff"].abs() <= ROUNDING_TOLERANCE, "ROUNDING", "OUT_OF_BALANCE"))
    gl = gl.merge(j[["balance_status"]], left_on="journal_id", right_index=True, how="left")

    # --- journal-level close attributes
    gl["is_manual"] = gl["source"].eq("MANUAL")
    period_start = pd.to_datetime(gl["fiscal_period"] + "-01")
    gl["close_deadline"] = period_start + pd.offsets.MonthBegin(1) + pd.Timedelta(days=4)   # 5th of next month 00:00
    gl["is_late"] = gl["entry_timestamp"] >= gl["close_deadline"]

    # ------------------------------------------------------------------ DQ log for the fact table
    def usd(mask):
        return usd_abs[np.asarray(mask, dtype=bool)].sum()

    dup_val = (rejected["debit_amount"].astype(float).abs() + rejected["credit_amount"].astype(float)).values
    dup_rates = rejected.merge(rates[["fiscal_period", "currency", "avg_rate"]], how="left",
                               on=["fiscal_period", "currency"])["avg_rate"].fillna(0).values
    dq.add("gl_journal_lines", "all columns", "Exact duplicate rows (same journal_id + line_no, identical values)",
           len(rejected), (dup_val * dup_rates).sum(), "Reject: keep first occurrence, repeat written to rejected_gl_lines.csv",
           "journal_id + line_no must be unique; repeats double-count revenue/cost (e.g. MX01 & US01 billing runs)",
           _examples(rejected["journal_id"], 5))
    dq.add("gl_journal_lines", "gl_account", "Account stored with leading/trailing spaces or '.0' suffix",
           fixed.sum(), usd(fixed), "Fix: trim and strip '.0'", "Otherwise the line fails the join to chart_of_accounts",
           _examples(raw_acct[fixed].map(repr)))
    dq.add("gl_journal_lines", "currency", "Currency blank", blank_cur.sum(), usd(blank_cur),
           "Fix: fill with company local currency", "Data dictionary: currency = company's local currency",
           _examples(gl.loc[blank_cur, "journal_id"]))
    dq.add("gl_journal_lines", "currency", "Currency differs from company local currency", cur_mismatch.sum(),
           usd(cur_mismatch), "Flag", "None found after fill - check retained for future loads")
    dq.add("gl_journal_lines", "debit_amount", "Negative debit amount (credit keyed as negative debit)",
           (neg_d | neg_c).sum(), usd(neg_d | neg_c), "Fix: move absolute value to the credit side",
           "Each line should carry one positive side; raw journal 'balances' only because both totals are wrong",
           _examples(gl.loc[neg_d | neg_c, "journal_id"]))
    dq.add("gl_journal_lines", "gl_account", "Account 599999 not in chart_of_accounts "
           "(manual 'Unidentified bank debit - park')", unmapped.sum(), usd(unmapped),
           "Flag: keep in trial balance as 'Unmapped (suspense)'; excluded from gross margin",
           "Unknown fs_line - cannot be classed as Cost of Sales; needs investigation and reclass by Finance",
           _examples(gl.loc[unmapped, "journal_id"], 4))
    dq.add("gl_journal_lines", "posting_date", "posting_date outside the fiscal_period month",
           period_mismatch.sum(), usd(period_mismatch),
           "Flag: report on fiscal_period (per brief); posting_date not used",
           "12 of 14 are AUTO lines whose posting_date is exactly one month after entry_timestamp (which is in the "
           "fiscal_period) -> posting_date wrong; 2 are April MANUAL journals keyed in May with May dates. "
           "A dashboard grouped by posting_date shifts these amounts (incl. EUR 665k DE01 April billing)",
           _examples(gl.loc[period_mismatch, "journal_id"], 4))
    dq.add("gl_journal_lines", "cost_center", "Revenue/expense line (4xxxxx-8xxxxx) without cost center",
           cc_missing_pl.sum(), usd(cc_missing_pl), "Flag", "Data dictionary expects a cost center on P&L lines",
           _examples(gl.loc[cc_missing_pl, "journal_id"]))
    dq.add("gl_journal_lines", "cost_center", "Posting to a closed cost center (posting_date after valid_to 2026-03-31)",
           cc_expired.sum(), usd(cc_expired), "Flag", "US01SLS02, CN01ITS05, MX01MFG01, BR01HRS06 closed 31-Mar "
           "but still receive postings in Apr-Jun - master data not maintained or wrong CC used",
           _examples(gl.loc[cc_expired, "cost_center"], 4))
    dq.add("gl_journal_lines", "cost_center", "Cost center unknown / belongs to another company / on balance-sheet line",
           (cc_unknown | cc_wrong_co | cc_on_bs).sum(), usd(cc_unknown | cc_wrong_co | cc_on_bs), "Flag",
           "None found - check retained")
    n_round = (j["balance_status"] == "ROUNDING").sum()
    n_oob = (j["balance_status"] == "OUT_OF_BALANCE").sum()
    jr = j.join(gl.groupby("journal_id")["avg_rate"].first())
    dq.add("gl_journal_lines", "debit/credit", "Journal debits != credits by 0.01 (rounding)", n_round,
           (jr.loc[jr.balance_status == "ROUNDING", "diff"].abs() * jr["avg_rate"]).sum(),
           "Flag (tolerated)", f"Differences <= {ROUNDING_TOLERANCE} treated as rounding in line splits")
    dq.add("gl_journal_lines", "debit/credit", "Journal out of balance (credit to inventory 10% short of debits)",
           n_oob, (jr.loc[jr.balance_status == "OUT_OF_BALANCE", "diff"].abs() * jr["avg_rate"]).sum(),
           "Flag: kept as recorded, reported in trial balance", "Cannot know the correct amount; must be corrected "
           "in source by the entity accountant", _examples(j.index[j.balance_status == "OUT_OF_BALANCE"], 4))
    dq.add("gl_journal_lines", "fiscal_period", "fiscal_period outside Jan-Jun 2026", out_of_scope.sum(),
           usd(out_of_scope), "Flag", "None found - check retained")

    counts = dict(gl_lines_in=n_in, gl_lines_rejected=len(rejected), gl_lines_loaded=len(gl))
    assert counts["gl_lines_loaded"] + counts["gl_lines_rejected"] == n_in, "row reconciliation failed"
    return gl, rejected, j, counts


# ----------------------------------------------------------------------------- orchestration
def run(input_dir: Path, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    dq = DQLog()
    raw = {name: _read(input_dir / f"{name}.csv") for name in
           ["gl_journal_lines", "chart_of_accounts", "cost_centers", "company_codes", "fx_rates"]}

    companies = raw["company_codes"].copy()
    coa = clean_accounts(raw["chart_of_accounts"], dq)
    fx = clean_fx(raw["fx_rates"], dq)
    cc = clean_cost_centers(raw["cost_centers"])
    gl, rejected, journals, counts = clean_gl(raw["gl_journal_lines"], coa, cc, companies, fx, dq)

    fact_cols = ["source_row", "journal_id", "line_no", "company_code", "entity_name", "segment", "region",
                 "fiscal_period", "posting_date", "posting_month", "entry_timestamp", "close_deadline",
                 "gl_account", "account_name", "account_type", "fs_line", "is_intercompany", "cost_center",
                 "raw_debit_amount", "raw_credit_amount", "debit_amount", "credit_amount", "signed_local",
                 "currency", "avg_rate", "fx_status", "debit_usd", "credit_usd", "signed_usd",
                 "source", "created_by", "line_text", "is_manual", "is_late", "balance_status", "dq_flags"]
    fact = gl[fact_cols].sort_values(["journal_id", "line_no"]).reset_index(drop=True)

    tables = {
        "fact_gl_line": fact,
        "dim_company": companies,
        "dim_account": coa,
        "dim_cost_center": cc,
        "dim_fx_rate": fx,
        "dq_log": dq.frame(),
        "rejected_gl_lines": rejected,
    }
    row_counts = [
        dict(table="fact_gl_line", grain="journal line (journal_id + line_no)", source_rows=counts["gl_lines_in"],
             loaded=counts["gl_lines_loaded"], rejected=counts["gl_lines_rejected"]),
        dict(table="dim_account", grain="GL account", source_rows=len(raw["chart_of_accounts"]),
             loaded=len(coa), rejected=len(raw["chart_of_accounts"]) - len(coa)),
        dict(table="dim_fx_rate", grain="currency x month", source_rows=len(raw["fx_rates"]),
             loaded=len(fx), rejected=None),
        dict(table="dim_cost_center", grain="cost center", source_rows=len(raw["cost_centers"]),
             loaded=len(cc), rejected=0),
        dict(table="dim_company", grain="company code", source_rows=len(raw["company_codes"]),
             loaded=len(companies), rejected=0),
    ]
    tables["etl_row_counts"] = pd.DataFrame(row_counts)

    with sqlite3.connect(out_dir / "gl_warehouse.sqlite") as con:
        for name, df in tables.items():
            df.to_sql(name, con, if_exists="replace", index=False)
    for name, df in tables.items():
        df.to_csv(out_dir / f"{name}.csv", index=False)
    return tables, raw
