"""
kpis.py - STEP 2 of the pipeline: calculate the numbers from the clean journal-line table.

Sign rule: signed amount = debit - credit.
  Revenue is a credit, so Revenue       = - signed amount
  Cost of Sales is a debit, so CoS      = + signed amount
  Gross margin %                        = (Revenue - CoS) / Revenue x 100
"""
import pandas as pd

from etl import ROUNDING_TOLERANCE


# ---------------------------------------------------------------- 1. are the books balanced?
def journal_check(fact):
    # One row per journal: total debits vs total credits
    j = fact.groupby("journal_id").agg(
        company_code=("company_code", "first"),
        fiscal_period=("fiscal_period", "first"),
        debit=("debit_amount", "sum"),
        credit=("credit_amount", "sum"),
        avg_rate=("avg_rate", "first"),
    ).reset_index()
    j["diff_local"] = (j["debit"] - j["credit"]).round(2)
    j["diff_usd"] = (j["diff_local"] * j["avg_rate"]).round(2)

    j["status"] = "BALANCED"
    j.loc[j["diff_local"].abs() > 0, "status"] = "ROUNDING"
    j.loc[j["diff_local"].abs() > ROUNDING_TOLERANCE, "status"] = "OUT_OF_BALANCE"
    return j


def trial_balance(fact, journals):
    # One row per company and month: total debits vs total credits
    tb = fact.groupby(["company_code", "fiscal_period"]).agg(
        total_debit_usd=("debit_usd", "sum"),
        total_credit_usd=("credit_usd", "sum"),
    ).reset_index()
    tb["diff_usd"] = (tb["total_debit_usd"] - tb["total_credit_usd"]).round(2)

    bad = journals[journals["status"] == "OUT_OF_BALANCE"]
    bad_count = bad.groupby(["company_code", "fiscal_period"]).size().rename("out_of_balance_journals")
    tb = tb.merge(bad_count.reset_index(), on=["company_code", "fiscal_period"], how="left")
    tb["out_of_balance_journals"] = tb["out_of_balance_journals"].fillna(0).astype(int)
    return tb


# ---------------------------------------------------------------- 2. gross margin %
def margin(fact, group_by):
    # Keep only Revenue and Cost of Sales lines, and leave out intercompany
    lines = fact[(fact["is_intercompany"] == False) & fact["fs_line"].isin(["Revenue", "Cost of Sales"])]

    revenue = -lines[lines["fs_line"] == "Revenue"].groupby(group_by)["signed_usd"].sum()
    cost = lines[lines["fs_line"] == "Cost of Sales"].groupby(group_by)["signed_usd"].sum()

    result = pd.DataFrame({"revenue_usd": revenue, "cost_of_sales_usd": cost})
    result["gross_margin_pct"] = (result["revenue_usd"] - result["cost_of_sales_usd"]) / result["revenue_usd"] * 100
    return result


def gross_margin_table(fact):
    # Rows = segment, columns = month, values = GM %
    by_segment = margin(fact, ["segment", "fiscal_period"])["gross_margin_pct"].unstack()
    by_segment["H1 2026"] = margin(fact, "segment")["gross_margin_pct"]

    group = margin(fact, "fiscal_period")["gross_margin_pct"]
    group["H1 2026"] = margin(fact.assign(all="all"), "all")["gross_margin_pct"].iloc[0]
    by_segment.loc["Total group"] = group
    return by_segment


# ---------------------------------------------------------------- 3. close quality
def close_quality(fact):
    # One row per journal: is it manual? was any line entered late?
    j = fact.groupby("journal_id").agg(
        fiscal_period=("fiscal_period", "first"),
        is_manual=("is_manual", "first"),
        is_late=("is_late", "max"),
    )
    by_month = j.groupby("fiscal_period").agg(
        total_journals=("is_manual", "size"),
        manual_journals=("is_manual", "sum"),
        late_journals=("is_late", "sum"),
    )
    by_month.loc["H1 2026"] = by_month.sum()
    by_month["manual_pct"] = by_month["manual_journals"] / by_month["total_journals"] * 100
    by_month["late_pct_of_manual"] = by_month["late_journals"] / by_month["manual_journals"] * 100
    return by_month.reset_index()


# ---------------------------------------------------------------- 4. test the two dashboard claims
def claim_electrical_global(fact, raw_fx):
    # What the dashboard showed: the RAW fx table (INR April inverted, EUR March twice)
    raw_rates = raw_fx.rename(columns={"from_currency": "currency", "rate_month": "fiscal_period"})
    raw_rates["avg_rate"] = raw_rates["avg_rate"].astype(float)

    revenue = fact[(fact["segment"] == "Electrical Global") & (fact["fs_line"] == "Revenue")
                   & (fact["is_intercompany"] == False)]
    dashboard = revenue.drop(columns="avg_rate").merge(raw_rates, on=["currency", "fiscal_period"])
    dashboard["revenue_usd"] = -dashboard["signed_local"] * dashboard["avg_rate"]

    result = pd.DataFrame({
        "dashboard_usd": dashboard.groupby("fiscal_period")["revenue_usd"].sum(),
        "validated_usd": -revenue.groupby("fiscal_period")["signed_usd"].sum(),
    })
    jan_to_mar_average = result["validated_usd"].iloc[:3].mean()
    result["validated_vs_Jan_Mar_avg_pct"] = (result["validated_usd"] / jan_to_mar_average - 1) * 100
    return result.reset_index()


def claim_emobility(fact):
    em = fact[fact["segment"] == "eMobility"]
    result = pd.DataFrame({
        "gm_pct_by_fiscal_period": margin(em, "fiscal_period")["gross_margin_pct"],      # correct
        "gm_pct_by_posting_date": margin(em, "posting_month")["gross_margin_pct"],       # what the dashboard did
    })
    result = result.loc["2026-01":"2026-06"]       # keep the six reporting months only
    return result.rename_axis("month").reset_index()


def build(fact, raw_fx):
    journals = journal_check(fact)
    return {
        "journals": journals,
        "trial_balance": trial_balance(fact, journals),
        "gross_margin": gross_margin_table(fact),
        "close_quality": close_quality(fact),
        "claim1": claim_electrical_global(fact, raw_fx),
        "claim2": claim_emobility(fact),
    }
