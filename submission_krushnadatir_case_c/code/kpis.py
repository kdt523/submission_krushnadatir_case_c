"""
kpis.py - KPI layer built only from the clean target model (fact_gl_line + dims).

Sign convention: signed amount = debit - credit (local currency) x avg_rate (USD).
  Revenue (credit-normal)        = -sum(signed_usd) for fs_line = 'Revenue'
  Cost of Sales (debit-normal)   = +sum(signed_usd) for fs_line = 'Cost of Sales'
  Gross margin %                 = (Revenue - Cost of Sales) / Revenue x 100
Intercompany accounts (is_intercompany = Y: 420000, 540000) and unmapped accounts are excluded.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from etl import ROUNDING_TOLERANCE, REPORT_PERIODS


def journal_check(fact: pd.DataFrame) -> pd.DataFrame:
    j = fact.groupby("journal_id").agg(
        company_code=("company_code", "first"), fiscal_period=("fiscal_period", "first"),
        source=("source", "first"), line_text=("line_text", "first"), lines=("line_no", "size"),
        debit_local=("debit_amount", "sum"), credit_local=("credit_amount", "sum"),
        currency=("currency", "first"), avg_rate=("avg_rate", "first"))
    j["diff_local"] = (j["debit_local"] - j["credit_local"]).round(2)
    j["diff_usd"] = (j["diff_local"] * j["avg_rate"]).round(2)
    j["status"] = np.where(j["diff_local"] == 0, "BALANCED",
                           np.where(j["diff_local"].abs() <= ROUNDING_TOLERANCE, "ROUNDING", "OUT_OF_BALANCE"))
    return j.reset_index()


def monthly_trial_balance(fact: pd.DataFrame, journals: pd.DataFrame) -> pd.DataFrame:
    tb = fact.groupby(["company_code", "fiscal_period"]).agg(
        segment=("segment", "first"), currency=("currency", "first"),
        total_debit_local=("debit_amount", "sum"), total_credit_local=("credit_amount", "sum"),
        total_debit_usd=("debit_usd", "sum"), total_credit_usd=("credit_usd", "sum"),
        suspense_599999_usd=("signed_usd", lambda s: s[fact.loc[s.index, "fs_line"].str.startswith("Unmapped")].sum()))
    tb["diff_local"] = (tb["total_debit_local"] - tb["total_credit_local"]).round(2)
    tb["diff_usd"] = (tb["total_debit_usd"] - tb["total_credit_usd"]).round(2)
    jc = journals.groupby(["company_code", "fiscal_period"]).agg(
        journals=("journal_id", "size"),
        rounding_journals=("status", lambda s: (s == "ROUNDING").sum()),
        out_of_balance_journals=("status", lambda s: (s == "OUT_OF_BALANCE").sum()))
    tb = tb.join(jc)
    tb["tb_status"] = np.where(tb["diff_local"] == 0, "BALANCED",
                               np.where(tb["out_of_balance_journals"] > 0, "OUT_OF_BALANCE",
                                        "ROUNDING ONLY"))
    return tb.reset_index()


def _gm(df: pd.DataFrame, keys) -> pd.DataFrame:
    base = df[(~df["is_intercompany"]) & df["fs_line"].isin(["Revenue", "Cost of Sales"])]
    rev = -base[base.fs_line == "Revenue"].groupby(keys)["signed_usd"].sum()
    cos = base[base.fs_line == "Cost of Sales"].groupby(keys)["signed_usd"].sum()
    out = pd.DataFrame({"revenue_usd": rev, "cost_of_sales_usd": cos}).fillna(0)
    out["gross_profit_usd"] = out["revenue_usd"] - out["cost_of_sales_usd"]
    out["gross_margin_pct"] = out["gross_profit_usd"] / out["revenue_usd"] * 100
    return out.reset_index()


def gross_margin(fact: pd.DataFrame):
    seg = _gm(fact, ["segment", "fiscal_period"])
    total = _gm(fact.assign(segment="Total group"), ["segment", "fiscal_period"])
    seg_all = pd.concat([seg, total], ignore_index=True)
    pivot = seg_all.pivot(index="segment", columns="fiscal_period", values="gross_margin_pct")
    h1 = _gm(pd.concat([fact, fact.assign(segment="Total group")]), ["segment"]).set_index("segment")
    pivot["H1 2026"] = h1["gross_margin_pct"]
    order = ["Electrical Americas", "Electrical Global", "Aerospace", "Vehicle", "eMobility", "Total group"]
    pivot = pivot.reindex(order)
    by_company = _gm(fact, ["segment", "company_code", "fiscal_period"])
    return seg_all, pivot, by_company


def close_quality(journals_fact: pd.DataFrame):
    j = journals_fact.groupby("journal_id").agg(
        fiscal_period=("fiscal_period", "first"), company_code=("company_code", "first"),
        is_manual=("is_manual", "first"), is_late=("is_late", "max"),
        entry_timestamp=("entry_timestamp", "max"), close_deadline=("close_deadline", "first"),
        line_text=("line_text", "first"), usd=("debit_usd", "sum"))
    by_p = j.groupby("fiscal_period").agg(
        total_journals=("is_manual", "size"), manual_journals=("is_manual", "sum"),
        late_journals=("is_late", "sum"),
        late_manual_journals=("is_late", lambda s: (s & j.loc[s.index, "is_manual"]).sum()),
        late_value_usd=("usd", lambda s: s[j.loc[s.index, "is_late"]].sum()))
    by_p["manual_pct"] = by_p["manual_journals"] / by_p["total_journals"] * 100
    by_p["late_pct"] = by_p["late_journals"] / by_p["total_journals"] * 100
    by_p["late_pct_of_manual"] = by_p["late_manual_journals"] / by_p["manual_journals"] * 100
    tot = by_p.sum(numeric_only=True)
    tot["manual_pct"] = tot.manual_journals / tot.total_journals * 100
    tot["late_pct"] = tot.late_journals / tot.total_journals * 100
    tot["late_pct_of_manual"] = tot.late_manual_journals / tot.manual_journals * 100
    by_p.loc["H1 2026"] = tot
    by_c = j.groupby("company_code").agg(total_journals=("is_manual", "size"), manual_journals=("is_manual", "sum"),
                                         late_journals=("is_late", "sum"))
    by_c["manual_pct"] = by_c.manual_journals / by_c.total_journals * 100
    by_c["late_pct"] = by_c.late_journals / by_c.total_journals * 100
    late_list = j[j.is_late].sort_values("entry_timestamp").reset_index()
    late_list["days_after_deadline"] = (late_list.entry_timestamp - late_list.close_deadline).dt.total_seconds() / 86400
    return by_p.reset_index(), by_c.reset_index(), late_list


def claim_checks(fact: pd.DataFrame, raw_fx: pd.DataFrame, raw_gl: pd.DataFrame):
    """Rebuild what a naive dashboard would show next to the validated figures."""
    # Claim 1 - Electrical Global revenue (external, USD): raw FX table (inner join, INR April inverted,
    # EUR March duplicated -> double-count) vs cleaned model.
    rfx = raw_fx.assign(avg_rate=raw_fx.avg_rate.astype(float)).rename(
        columns={"rate_month": "fiscal_period", "from_currency": "currency"})
    rev = fact[(fact.fs_line == "Revenue") & (~fact.is_intercompany)]
    naive = rev.drop(columns=["avg_rate"]).merge(rfx[["fiscal_period", "currency", "avg_rate"]],
                                                 on=["fiscal_period", "currency"], how="inner")
    naive["rev_usd"] = -(naive.debit_amount - naive.credit_amount) * naive.avg_rate
    eg_naive = naive[naive.segment == "Electrical Global"].groupby("fiscal_period")["rev_usd"].sum()
    eg_clean = -rev[rev.segment == "Electrical Global"].groupby("fiscal_period")["signed_usd"].sum()
    eg_co = (-rev[rev.segment == "Electrical Global"].pivot_table(index="fiscal_period", columns="company_code",
                                                                  values="signed_usd", aggfunc="sum"))
    eg_local = (-rev[rev.segment == "Electrical Global"].pivot_table(index="fiscal_period", columns="company_code",
                                                                     values="signed_local", aggfunc="sum"))
    eg = pd.DataFrame({"dashboard_raw_fx_usd": eg_naive, "validated_usd": eg_clean})
    eg = eg.join(eg_co.add_prefix("validated_usd_")).join(eg_local.add_prefix("local_"))
    eg["validated_vs_Jan_Mar_avg_pct"] = (eg.validated_usd / eg.validated_usd.loc[REPORT_PERIODS[:3]].mean() - 1) * 100
    eg["inflation_factor"] = eg.dashboard_raw_fx_usd / eg.validated_usd

    # Claim 2 - eMobility GM: validated (fiscal_period) vs posting_date month (what a dashboard keyed on
    # posting_date shows) vs prefix-based logic that treats suspense 599999 as cost of sales.
    em = fact[fact.segment == "eMobility"]
    valid = _gm(em, ["fiscal_period"]).set_index("fiscal_period")["gross_margin_pct"]
    by_post = _gm(em, ["posting_month"]).set_index("posting_month")["gross_margin_pct"]
    pref = em.assign(fs_line=np.where(em.gl_account.str[0] == "5", "Cost of Sales",
                                      np.where(em.gl_account.str[0] == "4", "Revenue", em.fs_line)),
                     is_intercompany=em.gl_account.isin(["420000", "540000"]))
    prefix = _gm(pref, ["fiscal_period"]).set_index("fiscal_period")["gross_margin_pct"]
    emob = pd.DataFrame({"validated_gm_pct_fiscal_period": valid,
                         "gm_pct_if_grouped_by_posting_date": by_post.reindex(REPORT_PERIODS),
                         "gm_pct_if_599999_suspense_counted_as_cos": prefix})
    shifted = em[(em.posting_month != em.fiscal_period) & em.fs_line.isin(["Revenue", "Cost of Sales"])][
        ["journal_id", "line_no", "fiscal_period", "posting_date", "entry_timestamp", "gl_account", "account_name",
         "debit_amount", "credit_amount", "signed_usd"]]
    return eg.reset_index(), emob.reset_index(), shifted


def build(tables, raw):
    fact = tables["fact_gl_line"]
    journals = journal_check(fact)
    tb = monthly_trial_balance(fact, journals)
    gm_long, gm_pivot, gm_company = gross_margin(fact)
    cq_period, cq_company, late_list = close_quality(fact)
    eg, emob, emob_shift = claim_checks(fact, raw["fx_rates"], raw["gl_journal_lines"])
    return dict(journals=journals, tb=tb, gm_long=gm_long, gm_pivot=gm_pivot, gm_company=gm_company,
                cq_period=cq_period, cq_company=cq_company, late_list=late_list,
                eg=eg, emob=emob, emob_shift=emob_shift)
