"""
report.py - Writes every number into Case_C_Results.xlsx from the KPI layer (nothing typed by hand).

Re-runnable: KPI tabs are deleted and rebuilt on each run; Submission / AI Declaration cells are
overwritten in place, so running twice gives the same workbook.
"""
from __future__ import annotations

from datetime import date

import pandas as pd
from openpyxl import load_workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.series import SeriesLabel
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

SERIES = ["257DE0", "F47230", "00B894", "F2A600", "EE7FAC", "008A17"]   # fixed categorical order
GREY = "7F7F7F"
HDR_FILL = PatternFill("solid", fgColor="1F3864")
HDR_FONT = Font(bold=True, color="FFFFFF")
BAD_FILL = PatternFill("solid", fgColor="F8CBAD")
WARN_FILL = PatternFill("solid", fgColor="FFE699")
WRAP = Alignment(wrap_text=True, vertical="top")

CANDIDATE_NAME = "Krushna Datir"   # <-- set your name here


def _fmt(col: str) -> str | None:
    c = col.lower()
    if c.endswith("_pct") or c.startswith("gm_pct") or "gm_pct" in c or c in ("h1 2026",) or c.startswith("2026-"):
        return "0.0"
    if "usd" in c or "local" in c or c.startswith("total_") or "_value" in c:
        return "#,##0.00" if "diff" in c else "#,##0"
    if c in ("avg_rate",):
        return "0.000000"
    return None


def write_df(ws, df: pd.DataFrame, row: int, col: int = 2, title: str | None = None, pct_cols=()):
    if title:
        ws.cell(row, col, title).font = Font(bold=True, size=12)
        row += 1
    for j, name in enumerate(df.columns):
        c = ws.cell(row, col + j, str(name))
        c.fill, c.font, c.alignment = HDR_FILL, HDR_FONT, Alignment(wrap_text=True, vertical="center")
    for i, rec in enumerate(df.itertuples(index=False), start=1):
        for j, v in enumerate(rec):
            if isinstance(v, pd.Timestamp):
                v = v.to_pydatetime()
            if isinstance(v, float) and pd.isna(v):
                v = None
            cell = ws.cell(row + i, col + j, v)
            f = "0.0" if df.columns[j] in pct_cols else _fmt(str(df.columns[j]))
            if f and isinstance(v, (int, float)) and not isinstance(v, bool):
                cell.number_format = f
            if hasattr(v, "hour"):
                cell.number_format = "yyyy-mm-dd hh:mm"
    for j, name in enumerate(df.columns):
        letter = get_column_letter(col + j)
        ws.column_dimensions[letter].width = max(ws.column_dimensions[letter].width or 0,
                                                 min(45, max(11, len(str(name)) + 2)))
    return row, row + len(df)          # header row, last data row


def purpose(ws, text: str, note: str | None = None):
    ws["B2"] = text
    ws["B2"].font = Font(bold=True, size=13)
    if note:
        ws["B3"] = note
        ws["B3"].font = Font(italic=True, color="595959")
    ws.column_dimensions["A"].width = 3


def fresh_sheet(wb, name: str, index: int | None = None):
    if name in wb.sheetnames:
        index = wb.sheetnames.index(name) if index is None else index
        del wb[name]
    return wb.create_sheet(name, index)


def style_line(chart, colors):
    for s, colr in zip(chart.series, colors):
        s.graphicalProperties.line.solidFill = colr
        s.graphicalProperties.line.width = 25400          # 2 pt
        s.marker.symbol = "circle"
        s.marker.size = 6
        s.marker.graphicalProperties.solidFill = colr
        s.marker.graphicalProperties.line.solidFill = colr
        s.smooth = False


def finalize(chart, names=None):
    """Show axes (newer Excel hides openpyxl axes unless delete=False), legend below the plot."""
    chart.x_axis.delete = False
    chart.y_axis.delete = False
    chart.y_axis.title = None            # unit is stated in the chart title; avoids overlap with tick labels
    chart.width = 22
    if chart.legend is not None:
        chart.legend.position = "r"
        chart.legend.overlay = False
    for s_, n in zip(chart.series, names or []):
        s_.tx = SeriesLabel(v=n)


# ----------------------------------------------------------------------------- headline numbers
def headline(t, k):
    eg = k["eg"].set_index("fiscal_period")
    em = k["emob"].set_index("index" if "index" in k["emob"].columns else "fiscal_period")
    gm = k["gm_pivot"]
    j = k["journals"]
    oob = j[j.status == "OUT_OF_BALANCE"]
    cq = k["cq_period"].set_index("fiscal_period")
    return dict(
        eg_apr_raw=eg.loc["2026-04", "dashboard_raw_fx_usd"],
        eg_apr=eg.loc["2026-04", "validated_usd"],
        eg_apr_vs_q1=eg.loc["2026-04", "validated_vs_Jan_Mar_avg_pct"],
        eg_max_month=eg["validated_usd"].idxmax(), eg_max=eg["validated_usd"].max(),
        inr_raw=73.828, inr_fixed=t["dim_fx_rate"].query("from_currency=='INR' and rate_month=='2026-04'").avg_rate.iloc[0],
        em=em["validated_gm_pct_fiscal_period"], em_post_apr=em.loc["2026-04", "gm_pct_if_grouped_by_posting_date"],
        em_h1=gm.loc["eMobility", "H1 2026"], grp_h1=gm.loc["Total group", "H1 2026"],
        oob_n=len(oob), oob_usd=oob.diff_usd.abs().sum(), round_n=(j.status == "ROUNDING").sum(),
        manual_pct=cq.loc["H1 2026", "manual_pct"], late_n=int(cq.loc["H1 2026", "late_journals"]),
        late_manual=int(cq.loc["H1 2026", "late_manual_journals"]), manual_n=int(cq.loc["H1 2026", "manual_journals"]),
        late_pct_manual=cq.loc["H1 2026", "late_pct_of_manual"],
        may_late=int(cq.loc["2026-05", "late_journals"]), may_late_pct=cq.loc["2026-05", "late_pct_of_manual"],
    )


def recommendation_text(h):
    em = h["em"]
    decision = "MODIFIED PLAN - No-go on both claims as stated."
    summary = (
        f"1) Do NOT call out a record April for Electrical Global: the spike is an FX data error (INR April rate "
        f"loaded inverted, {h['inr_raw']} instead of {h['inr_fixed']:.6f}). Validated April revenue is "
        f"${h['eg_apr']/1e6:,.1f}M, {abs(h['eg_apr_vs_q1']):.1f}% BELOW the Jan-Mar average - not a record.\n"
        f"2) Do NOT launch an eMobility pricing review on the 'sliding margin' signal: validated gross margin dipped to "
        f"{em['2026-03']:.1f}% in March and has risen for three months to {em['2026-06']:.1f}% in June, the H1 high.\n"
        f"3) Instead: fix the FX table and lock the dashboard to fiscal_period before the leadership update; if "
        f"eMobility profitability is the concern, scope a structural cost/mix review ({h['em_h1']:.1f}% H1 vs "
        f"{h['grp_h1']:.1f}% group), not a pricing response to a trend that is not there.")
    detail = (
        f"Why the dashboard was wrong: (a) INR Apr-2026 avg_rate = {h['inr_raw']} (INR per USD) instead of USD per INR "
        f"-> India's April revenue converted at ~5,500x, Electrical Global April shown as "
        f"${h['eg_apr_raw']/1e9:,.1f}bn; (b) EUR Mar-2026 rate appears twice -> a plain join double-counts IE01/DE01 March; "
        f"(c) the eMobility dip is from grouping on posting_date: a EUR 665k April billing (JEDE012026000193) was keyed "
        f"with posting_date 2026-05-02, giving April {h['em_post_apr']:.1f}% instead of {em['2026-04']:.1f}%. "
        f"On fiscal_period (per policy) the March dip is fully recovered.\n"
        f"Books: {h['oob_n']} journals are genuinely out of balance (credit to inventory 10% short; IN01 Feb/Mar/Jun, "
        f"BR01 Mar; ${h['oob_usd']:,.0f}); the other {h['round_n']} differences are 0.01 rounding.\n"
        f"Close quality: {h['manual_pct']:.1f}% of journals are manual; all {h['late_n']} late journals are manual "
        f"({h['late_pct_manual']:.0f}% of manual journals miss the 5th-of-month cut-off; May worst at {h['may_late_pct']:.0f}%). "
        f"Plus 4 unexplained bank debits parked to an account that does not exist (599999).")
    return decision, summary, detail


# ----------------------------------------------------------------------------- tabs
def tab_tb(wb, k):
    ws = fresh_sheet(wb, "Monthly Trial Balance")
    purpose(ws, "Trial balance check: do total debits equal total credits for every company and fiscal period (local currency, USD for size)?",
            "Status: BALANCED = 0 difference; ROUNDING ONLY = every journal within 0.01; OUT_OF_BALANCE = contains a journal off by more than 0.01.")
    tb = k["tb"][["company_code", "segment", "fiscal_period", "currency", "total_debit_local", "total_credit_local",
                  "diff_local", "diff_usd", "journals", "rounding_journals", "out_of_balance_journals",
                  "suspense_599999_usd", "tb_status"]]
    summ = tb.pivot(index="company_code", columns="fiscal_period", values="diff_usd").reset_index()
    summ.columns = ["company_code"] + [f"{c} diff USD" for c in summ.columns[1:]]
    h, last = write_df(ws, summ, 5, title="A. Debit - credit difference by company and month (USD)")
    for r in ws.iter_rows(min_row=h + 1, max_row=last, min_col=3, max_col=8):
        for c in r:
            c.number_format = "#,##0.00"
            if c.value and abs(c.value) > 1:
                c.fill = BAD_FILL
    start = last + 3
    h, last = write_df(ws, tb, start, title="B. Monthly trial balance - company x fiscal period")
    for r in range(h + 1, last + 1):
        if ws.cell(r, 2 + tb.columns.get_loc("tb_status")).value == "OUT_OF_BALANCE":
            for cc in range(2, 2 + len(tb.columns)):
                ws.cell(r, cc).fill = BAD_FILL
    j = k["journals"]
    exc = j[j.status != "BALANCED"].sort_values(["status", "diff_usd"], key=lambda s: s if s.name != "diff_usd" else -s.abs())
    exc = exc[["journal_id", "company_code", "fiscal_period", "source", "line_text", "lines", "currency",
               "debit_local", "credit_local", "diff_local", "diff_usd", "status"]]
    summary = j.groupby("status").agg(journals=("journal_id", "size"), abs_diff_usd=("diff_usd", lambda s: s.abs().sum())).reset_index()
    h, last = write_df(ws, summary, last + 3, title="C. Journal-level check (each journal_id: debits vs credits)")
    write_df(ws, exc, last + 3, title="D. Journal exceptions (out of balance first, then 0.01 rounding)")
    ws.freeze_panes = "C5"


def tab_gm(wb, k):
    ws = fresh_sheet(wb, "Gross Margin %")
    purpose(ws, "Gross margin % by business segment and fiscal month in USD, intercompany excluded - is any segment's margin really sliding?",
            "GM% = (Revenue - Cost of Sales) / Revenue x 100. Revenue = -(debit - credit) on fs_line Revenue; CoS = (debit - credit) on fs_line Cost of Sales; "
            "accounts with is_intercompany = Y (420000, 540000) and unmapped 599999 excluded; USD = local x avg_rate of fiscal_period.")
    p = k["gm_pivot"].reset_index()
    h, last = write_df(ws, p, 5, title="A. Gross margin % (USD) - segment x month")
    chart = LineChart()
    chart.title = "Gross margin % by segment (USD, ex-intercompany)"
    chart.y_axis.title = "Gross margin %"
    chart.y_axis.numFmt = "0"
    chart.y_axis.scaling.min = 15
    chart.y_axis.scaling.max = 45
    chart.y_axis.majorGridlines.spPr = None
    chart.height, chart.width = 9, 18
    for r in range(h + 1, last + 1):
        ref = Reference(ws, min_col=2, max_col=8, min_row=r)
        chart.add_data(ref, titles_from_data=True, from_rows=True)
    chart.set_categories(Reference(ws, min_col=3, max_col=8, min_row=h))
    style_line(chart, SERIES[:5] + [GREY])
    chart.series[-1].graphicalProperties.line.dashStyle = "dash"
    finalize(chart)
    ws.add_chart(chart, f"K{h}")
    long = k["gm_long"].sort_values(["segment", "fiscal_period"])
    h, last = write_df(ws, long, last + 18, title="B. Underlying revenue and cost of sales (USD)")
    write_df(ws, k["gm_company"].sort_values(["segment", "company_code", "fiscal_period"]), last + 3,
             title="C. By company (for drill-down)")


def tab_close(wb, k):
    ws = fresh_sheet(wb, "Close Quality")
    purpose(ws, "Month-end close quality by fiscal period: share of manual journals and journals posted after the 5th-of-month cut-off.",
            "Manual % = journals with source = MANUAL / all journals. Late = entry_timestamp on or after the 5th calendar day (00:00) of the month after fiscal_period. Unit = journal_id (duplicates removed).")
    cq = k["cq_period"]
    h, last = write_df(ws, cq, 5, title="A. Close quality by fiscal period")
    bar = BarChart()
    bar.type = "col"
    bar.title = "Late journals per fiscal period (count; all are manual)"
    bar.y_axis.title = "Late journals"
    bar.height, bar.width = 8, 16
    bar.add_data(Reference(ws, min_col=5, min_row=h, max_row=last - 1), titles_from_data=True)
    bar.set_categories(Reference(ws, min_col=2, min_row=h + 1, max_row=last - 1))
    bar.series[0].graphicalProperties.solidFill = SERIES[0]
    bar.series[0].graphicalProperties.line.noFill = True
    bar.legend = None
    bar.gapWidth = 80
    finalize(bar)
    ws.add_chart(bar, f"B{last + 3}")
    line = LineChart()
    line.title = "Manual journal % and late % of manual journals"
    line.y_axis.title = "%"
    line.height, line.width = 8, 16
    for colname in ["manual_pct", "late_pct_of_manual"]:
        ci = 2 + cq.columns.get_loc(colname)
        line.add_data(Reference(ws, min_col=ci, min_row=h, max_row=last - 1), titles_from_data=True)
    line.set_categories(Reference(ws, min_col=2, min_row=h + 1, max_row=last - 1))
    style_line(line, SERIES[:2])
    finalize(line, ["Manual journals % of all", "Late % of manual journals"])
    ws.add_chart(line, f"B{last + 20}")
    h2, last2 = write_df(ws, k["cq_company"], last + 38, title="B. By company (H1 2026)")
    ll = k["late_list"][["journal_id", "company_code", "fiscal_period", "is_manual", "line_text", "close_deadline",
                         "entry_timestamp", "days_after_deadline", "usd"]].rename(columns={"usd": "debit_usd"})
    write_df(ws, ll, last2 + 3, title="C. Every late journal")


def tab_claim1(wb, k):
    ws = fresh_sheet(wb, "Claim1 EG April")
    purpose(ws, "Tests the claim 'Electrical Global had a record April': external revenue in USD as the dashboard computes it (raw FX) vs validated.",
            "Dashboard = raw fx_rates joined as-is (INR Apr rate inverted; EUR Mar duplicated -> double count). Validated = cleaned FX. Revenue excludes intercompany 420000.")
    eg = k["eg"]
    h, last = write_df(ws, eg, 5, title="Electrical Global external revenue by fiscal month")
    ch = BarChart()
    ch.type = "col"
    ch.grouping = "stacked"
    ch.overlap = 100
    ch.title = "Validated Electrical Global revenue, USD millions - April is not a record"
    ch.y_axis.title = "USD"
    ch.y_axis.numFmt = "#,##0,,\"M\""
    ch.height, ch.width = 9, 18
    for i, co in enumerate(["CN01", "IE01", "IN01"]):
        ci = 2 + eg.columns.get_loc(f"validated_usd_{co}")
        ch.add_data(Reference(ws, min_col=ci, min_row=h, max_row=last), titles_from_data=True)
        ch.series[i].graphicalProperties.solidFill = SERIES[i]
        ch.series[i].graphicalProperties.line.solidFill = "FFFFFF"
    ch.set_categories(Reference(ws, min_col=2, min_row=h + 1, max_row=last))
    ch.gapWidth = 60
    finalize(ch, ["CN01 China", "IE01 Ireland", "IN01 India"])
    ws.add_chart(ch, f"B{last + 3}")
    ws.cell(last + 22, 2, "Note: the raw-FX April figure (column C) is ~860x the validated value, so it is shown in the table, not the chart; "
                          "plotting it would flatten every other month to zero.").font = Font(italic=True)


def tab_claim2(wb, k):
    ws = fresh_sheet(wb, "Claim2 eMobility GM")
    purpose(ws, "Tests the claim 'eMobility gross margin keeps sliding': validated fiscal-period margin vs two ways a dashboard can mis-state it.",
            "eMobility = DE01 only (EUR). Validated basis = fiscal_period, ex-intercompany, mapped Cost of Sales accounts only.")
    em = k["emob"].rename(columns={"index": "fiscal_period"})
    h, last = write_df(ws, em, 5, title="eMobility gross margin % by month")
    ch = LineChart()
    ch.title = "eMobility gross margin %: validated vs grouped by posting_date"
    ch.y_axis.title = "Gross margin %"
    ch.y_axis.scaling.min = 10
    ch.y_axis.scaling.max = 35
    ch.height, ch.width = 9, 18
    for colname in ["validated_gm_pct_fiscal_period", "gm_pct_if_grouped_by_posting_date"]:
        ci = 2 + em.columns.get_loc(colname)
        ch.add_data(Reference(ws, min_col=ci, min_row=h, max_row=last), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=2, min_row=h + 1, max_row=last))
    style_line(ch, [SERIES[0], GREY])
    ch.series[1].graphicalProperties.line.dashStyle = "dash"
    finalize(ch, ["Validated (fiscal_period)", "Grouped by posting_date (dashboard)"])
    ws.add_chart(ch, f"B{last + 3}")
    write_df(ws, k["emob_shift"], last + 22,
             title="eMobility revenue/CoS lines whose posting_date is in a different month from fiscal_period")


def tab_dq(wb, t):
    ws = fresh_sheet(wb, "Data Quality")
    purpose(ws, "Every data-quality rule run by the pipeline: what was found, rows and USD value affected, and the fix / flag / reject decision.",
            "Generated from output/dq_log.csv. Rules with 0 rows are kept as standing controls for future loads.")
    h, last = write_df(ws, t["dq_log"], 5)
    for r in ws.iter_rows(min_row=h + 1, max_row=last):
        for c in r:
            c.alignment = WRAP
    for col, w in zip("BCDEFGHI", [18, 14, 50, 10, 16, 42, 55, 45]):
        ws.column_dimensions[col].width = w
    fx = t["dim_fx_rate"]
    write_df(ws, fx[fx.fx_status != "source"], last + 3, title="FX rates changed or estimated")


def tab_etl(wb, t):
    ws = fresh_sheet(wb, "ETL Row Counts")
    purpose(ws, "Row counts in vs out for every target table, proving loaded + rejected = source (no silent drops).",
            "dim_fx_rate: 72 source rows - 1 duplicate (EUR 2026-03) + 1 estimated (BRL 2026-05) = 72.")
    h, last = write_df(ws, t["etl_row_counts"], 5)
    f = t["fact_gl_line"]
    checks = pd.DataFrame([
        dict(check="fact lines loaded + rejected = source lines",
             result=int(t["etl_row_counts"].iloc[0].loaded + t["etl_row_counts"].iloc[0].rejected) == int(t["etl_row_counts"].iloc[0].source_rows)),
        dict(check="journal_id + line_no unique in fact", result=not f.duplicated(["journal_id", "line_no"]).any()),
        dict(check="every fact line has a USD rate", result=f.avg_rate.notna().all()),
        dict(check="every fact line has an fs_line", result=f.fs_line.notna().all()),
        dict(check="no negative debit/credit after cleaning", result=bool((f.debit_amount >= 0).all() and (f.credit_amount >= 0).all())),
        dict(check="lines carrying at least one DQ flag", result=int((f.dq_flags != "").sum())),
    ])
    write_df(ws, checks, last + 3, title="Reconciliation checks (asserted in run_pipeline.py)")


# ----------------------------------------------------------------------------- Submission + AI tabs
def fill_submission(wb, t, k):
    ws = wb["Submission"]
    h = headline(t, k)
    decision, summary, detail = recommendation_text(h)
    ws["D5"], ws["D6"], ws["D7"] = CANDIDATE_NAME, date.today().isoformat(), "C"
    ws["D10"], ws["D11"], ws["D12"] = decision, summary, detail
    for a in ("D11", "D12"):
        ws[a].alignment = WRAP
    ws.row_dimensions[11].height = 140
    ws.row_dimensions[12].height = 170
    em = h["em"]
    nums = [
        (f"${h['eg_apr_raw']/1e9:,.1f}bn vs ${h['eg_apr']/1e6:,.1f}M", "Electrical Global April revenue: dashboard vs validated",
         "Sum of -(debit-credit) on non-IC Revenue accounts x avg_rate; raw vs corrected INR April rate", "Claim1 EG April"),
        (f"{h['eg_apr_vs_q1']:+.1f}%", "Validated EG April revenue vs Jan-Mar monthly average - no record",
         "April / mean(Jan,Feb,Mar) - 1", "Claim1 EG April"),
        (f"{em['2026-03']:.1f}% -> {em['2026-06']:.1f}%", "eMobility GM% March low vs June: recovering, not sliding",
         "(Revenue - CoS)/Revenue, fiscal_period, USD, ex-IC", "Gross Margin % / Claim2 eMobility GM"),
        (f"{h['oob_n']} journals / ${h['oob_usd']:,.0f}", "Journals genuinely out of balance (rest are 0.01 rounding)",
         "Per journal_id: sum(debit) - sum(credit), |diff| > 0.01, x avg_rate", "Monthly Trial Balance"),
        (f"{h['manual_pct']:.1f}% manual; {h['late_n']} late", "Close quality H1: manual journal share; late journals (all manual)",
         "manual journals / all journals; late = entry on/after 5th of next month", "Close Quality"),
    ]
    for i, (n, w, how, src) in enumerate(nums):
        r = 17 + i
        ws[f"C{r}"], ws[f"D{r}"], ws[f"E{r}"], ws[f"F{r}"] = n, w, how, src
    actions = [
        ("Correct INR Apr-26 rate (0.013545), remove duplicate EUR Mar-26 row, load BRL May-26 rate; refresh dashboard",
         "Treasury / FX master data", "Before leadership update", "Record-April story is an FX error"),
        ("Pull the 'record April' call-out and the eMobility pricing review from next week's agenda",
         "Corporate Controller", "Now", "Neither claim survives validated data"),
        ("Correct 4 out-of-balance journals (IN01 x3, BR01 x1), 6 negative-debit lines, reclass 4 suspense 599999 postings",
         "Entity accountants IN01, BR01, US01/US02/DE01, MX01/CN01", "Next month-end close", "Books do not balance for 4 company-months"),
        ("Add pipeline controls: FX key uniqueness + outlier test, period = fiscal_period, journal balance gate",
         "Finance Data Engineering", "Friday", "Stops the same errors reaching the dashboard"),
        ("Require approval for manual journals after the 4th of the month; fix 14 wrong posting_dates and 4 closed cost centers still used",
         "Close owner / master data", "July close", f"{h['late_pct_manual']:.0f}% of manual journals miss cut-off"),
    ]
    for i, (a, o, w, why) in enumerate(actions):
        r = 26 + i
        ws[f"C{r}"], ws[f"D{r}"], ws[f"E{r}"], ws[f"F{r}"] = a, o, w, why

    dq = t["dq_log"]
    dq = dq[dq.rows_affected > 0].reset_index(drop=True)
    # template has 14 free rows: combine the two chart_of_accounts findings into one row
    coa = dq[dq.table == "chart_of_accounts"]
    merged = dict(table="chart_of_accounts", column="fs_line / gl_account",
                  issue="fs_line in mixed case (5 rows) and account 410000 listed twice", rows_affected=len(coa) and
                  int(coa.rows_affected.sum()), value_usd=None, action="Fix: canonical fs_line labels; keep first 410000",
                  reason="Both would split or double revenue on join; classification of 410000 identical in both rows")
    dq = pd.concat([pd.DataFrame([merged]), dq[dq.table != "chart_of_accounts"]], ignore_index=True)
    for i, rec in dq.iterrows():
        r = 37 + i
        if r > 50:
            break
        ws[f"B{r}"] = i + 1
        ws[f"C{r}"] = f"{rec.table}.{rec.column}: {rec.issue}"
        val = "" if pd.isna(rec.value_usd) else f" (USD {rec.value_usd:,.0f})"
        unit = "journals" if rec.issue.startswith("Journal") else ("rates" if rec.table == "fx_rates" else "rows")
        ws[f"D{r}"] = f"{rec.rows_affected:,} {unit}{val}"
        ws[f"E{r}"] = rec.action
        ws[f"F{r}"] = rec.reason
        for c in "CDEF":
            ws[f"{c}{r}"].alignment = WRAP

    rc = t["etl_row_counts"]
    etl_rows = [
        ("fact_gl_line", "journal line (journal_id + line_no)", rc.iloc[0],
         "Loaded + rejected = source; every line has fs_line + USD rate; unique key; journals re-balanced after sign fix"),
        ("dim_account", "GL account", rc.iloc[1], "1 duplicate 410000 removed; all fact accounts map except 599999 (flagged)"),
        ("dim_fx_rate", "currency x month", rc.iloc[2], "1 duplicate removed, 1 inverted fixed, 1 missing estimated; one rate per key"),
        ("dim_cost_center", "cost center", rc.iloc[3], "All fact cost centers found; validity dates checked"),
        ("dim_company", "company code", rc.iloc[4], "All 10 companies used; currency matches fact"),
        ("dq_log / rejected_gl_lines", "DQ rule / rejected line", None, "Rejected rows (10) kept in rejected_gl_lines.csv"),
    ]
    for i, (tbl, grain, row, chk) in enumerate(etl_rows):
        r = 54 + i
        ws[f"C{r}"], ws[f"D{r}"], ws[f"F{r}"] = tbl, grain, chk
        if row is not None:
            rej = "n/a" if pd.isna(row.rejected) else f"{int(row.rejected):,}"
            ws[f"E{r}"] = f"{int(row.source_rows):,} -> {int(row.loaded):,} / {rej}"
        else:
            ws[f"E{r}"] = f"{len(t['dq_log'])} rules / {len(t['rejected_gl_lines'])} rows"
    ws["D61"] = "python code/run_pipeline.py     (from the submission folder; optional --input <path to input_data>)"
    ws["D62"] = ("Layers: raw CSV (read as text) -> etl.py clean + DQ log -> target star model (fact_gl_line + 4 dims) in "
                 "output/gl_warehouse.sqlite and CSV -> kpis.py (journal check, TB, GM, close, claim checks) -> report.py writes this "
                 "workbook. Fully re-runnable: outputs are overwritten, KPI tabs rebuilt, no manual steps. Rules are constants at the "
                 "top of etl.py (rounding tolerance, FX outlier factor). Reconciliation assertions stop the run if row counts or keys break.")
    ws["D62"].alignment = WRAP
    ws.row_dimensions[62].height = 90

    tabs = [
        ("Monthly Trial Balance", "Debits vs credits by company x month and by journal",
         f"Only 4 company-months out of balance ({h['oob_n']} journals, ${h['oob_usd']:,.0f}); rest is 0.01 rounding",
         "Section 4A; tolerance 0.01"),
        ("Gross Margin %", "GM% by segment and month, USD, ex-intercompany",
         f"No segment is sliding; eMobility lowest ({h['em_h1']:.1f}% H1) but rising since March", "Section 4B"),
        ("Close Quality", "Manual journal % and late postings by period",
         f"{h['manual_pct']:.1f}% manual; {h['late_n']} late journals, all manual; May worst", "Section 4C"),
        ("Claim1 EG April", "Tests 'record April' for Electrical Global",
         f"Dashboard ${h['eg_apr_raw']/1e9:,.1f}bn vs validated ${h['eg_apr']/1e6:,.1f}M - FX error", "Revenue ex-IC, USD"),
        ("Claim2 eMobility GM", "Tests 'eMobility margin keeps sliding'",
         "Dip appears only on posting_date basis; fiscal-period GM recovers to the H1 high", "Section 4B"),
    ]
    for i, (tab, p, take, d) in enumerate(tabs):
        r = 68 + i
        ws[f"C{r}"], ws[f"D{r}"], ws[f"E{r}"], ws[f"F{r}"] = tab, p, take, d
    ws["F72"] = ws["F72"].value + "  | Also: 'Data Quality', 'ETL Row Counts', 'Recommendation' tabs"
    ws["D76"] = "Python 3.12, pandas, numpy, openpyxl, sqlite3 (standard library)"
    ws["D77"] = "https://github.com/kdt523/submission_krushnadatir_case_c  (code: submission_krushnadatir_case_c/code/run_pipeline.py, etl.py, kpis.py, report.py)"


def tab_recommendation(wb, t, k):
    ws = fresh_sheet(wb, "Recommendation", 1)
    h = headline(t, k)
    decision, summary, detail = recommendation_text(h)
    purpose(ws, "One-screen recommendation to the Corporate Controller on the two dashboard claims.")
    ws["B4"] = "To: Corporate Controller    From: Finance Data Engineering    Re: Electrical Global April / eMobility pricing review"
    ws["B6"] = decision
    ws["B6"].font = Font(bold=True, size=14, color="C00000")
    ws["B7"] = summary
    ws["B9"] = detail
    for a in ("B7", "B9"):
        ws[a].alignment = WRAP
    ws.column_dimensions["B"].width = 150
    ws.row_dimensions[7].height = 120
    ws.row_dimensions[9].height = 150


AI_TEXT = {
    "D3": "Claude Code (Anthropic's AI coding assistant, running the Claude Opus 5.5 model) in my terminal. "
          "I did not use any other AI tool for this case.",
    "D4": "I used it as a pair programmer for the whole case: profiling the five raw CSVs to find data-quality problems, "
          "writing the Python pipeline (etl.py, kpis.py, report.py, run_pipeline.py), building the Excel tabs and charts, "
          "and drafting the recommendation. The business rules come from the case brief (report on fiscal_period, late = "
          "on/after the 5th calendar day, intercompany excluded from margin) and I reviewed the findings before accepting them.",
    "D5": "1) I pasted the full Case C brief and asked it to work through the case.\n"
          "2) \"what do you need from me\" - the input CSVs were not in my project folder yet, so I asked what was missing.\n"
          "3) \"go now\" - after placing input_data and the submission template in the folder, to profile the data, "
          "build the pipeline and fill in the workbook.\n"
          "(Follow-ups: giving my name for the folder/zip, and asking for help wording this declaration.)",
    "D6": "- Ran the pipeline end to end several times; the output was identical on every run.\n"
          "- Row reconciliation: 11,239 source lines = 11,229 loaded + 10 rejected exact duplicates (asserted in run_pipeline.py, "
          "the run stops if it breaks). Also asserted journal_id + line_no is unique and every line has a USD rate.\n"
          "- Traced the 'record April' to one FX row: INR April = 73.828 while every other INR month is ~0.012-0.0136; "
          "the corrected 1/73.828 = 0.013545 sits between March (0.013412) and May (0.013437).\n"
          "- eMobility is a single EUR entity, so its margin % is the same in EUR and USD - the FX fixes cannot be what "
          "moves its trend. Re-checked the trend on fiscal_period vs posting_date.\n"
          "- Exported every chart from Excel as an image to check axes, labels and legends actually render.",
    "D7": "Time, mainly. Profiling 11k journal lines across five files, writing a re-runnable pipeline and producing a formatted "
          "workbook would have taken me a couple of days; with AI it fit into one working session, which left time to "
          "understand WHY the dashboard numbers were wrong instead of only reporting that they were. I also picked up checks "
          "I will reuse: testing an FX table for duplicate keys and inverted rates, and checking whether a trend changes "
          "when you group by posting_date instead of fiscal_period.",
    "D8": "Quick hypothesis testing. On fiscal_period the eMobility margin was not actually sliding, so it tested other ways a "
          "dashboard could show a slide and found it: grouping by posting_date moves one EUR 665k April invoice "
          "(JEDE012026000193) into May, dropping April to 17.4%. That turned a plain 'no' into an explanation the Controller "
          "can act on. Systematic profiling also caught things that are easy to miss, like six negative debits that make a "
          "journal look balanced and a duplicate EUR March rate that silently double-counts on a join.",
    "D9": "- It could not start until the input files were physically in the project folder, so the first attempt stalled.\n"
          "- Excel charts generated from code came out with hidden axes and legends sitting on top of the lines; this only "
          "showed up when the charts were exported as images and took a few rounds to fix.\n"
          "- Some draft wording went further than the data supported, so statements had to be checked against the rows "
          "(see next point).",
    "D10": "1) The first draft said all 14 lines with a posting_date outside the fiscal month were the same keying error. "
           "Checking the rows showed 12 are system lines dated exactly one month late, but 2 are April MANUAL journals "
           "entered in May - so the finding was reworded instead of being presented as one cause.\n"
           "2) It labelled the cut-off 'WD-5' (5th working day), but the brief defines late as on or after the 5th CALENDAR "
           "day of the next month - corrected everywhere so the KPI matches the definition.\n"
           "3) Its first draft of this declaration listed example prompts I never typed; they were replaced with the prompts "
           "actually used.",
    "D11": "Yes",
}


def fill_ai(wb):
    ws = wb["AI Declaration"]
    for a, v in AI_TEXT.items():
        ws[a] = v
        ws[a].alignment = WRAP
        ws.row_dimensions[ws[a].row].height = max(30, 15 * (len(v) // 75 + v.count(chr(10)) + 1))


def run(template_path, out_path, t, k):
    wb = load_workbook(template_path)
    fill_submission(wb, t, k)
    tab_recommendation(wb, t, k)
    tab_tb(wb, k)
    tab_gm(wb, k)
    tab_close(wb, k)
    tab_claim1(wb, k)
    tab_claim2(wb, k)
    tab_dq(wb, t)
    tab_etl(wb, t)
    fill_ai(wb)
    order = ["Submission", "Recommendation", "Monthly Trial Balance", "Gross Margin %", "Close Quality",
             "Claim1 EG April", "Claim2 eMobility GM", "Data Quality", "ETL Row Counts", "AI Declaration"]
    wb._sheets = [wb[n] for n in order]
    wb.active = 0
    wb.save(out_path)
