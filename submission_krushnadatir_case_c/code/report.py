"""
report.py - STEP 3 of the pipeline: write the results into Case_C_Results.xlsx.

Every KPI tab is deleted and rebuilt on each run, so the workbook always matches the code.
The Submission, Recommendation and AI Declaration tabs are written text and are left as they are.
"""
from openpyxl import load_workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Font


def new_sheet(wb, name):
    # Delete the old tab (if any) and create an empty one in the same place
    position = wb.sheetnames.index(name) if name in wb.sheetnames else len(wb.sheetnames)
    if name in wb.sheetnames:
        del wb[name]
    return wb.create_sheet(name, position)


def write_table(ws, df, start_row, purpose):
    # B2 = one-line purpose of the tab (required by the template), table starts below it
    ws["B2"] = purpose
    ws["B2"].font = Font(bold=True, size=13)
    for col, name in enumerate(df.columns, start=2):
        ws.cell(start_row, col, str(name)).font = Font(bold=True)
        ws.column_dimensions[ws.cell(start_row, col).column_letter].width = max(14, len(str(name)) + 2)
    for row, values in enumerate(df.itertuples(index=False), start=start_row + 1):
        for col, value in enumerate(values, start=2):
            if isinstance(value, float):
                value = round(value, 2)
            ws.cell(row, col, value)
    return start_row + len(df)          # last row of the table


def add_chart(ws, chart, title, data_cols, first_row, last_row, place_at):
    # data_cols = the column numbers to plot; column B (2) holds the labels (months)
    chart.title = title
    for col in data_cols:
        chart.add_data(Reference(ws, min_col=col, min_row=first_row, max_row=last_row), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=2, min_row=first_row + 1, max_row=last_row))
    chart.x_axis.delete = False          # newer Excel hides axes unless this is set
    chart.y_axis.delete = False
    chart.width, chart.height = 22, 9
    ws.add_chart(chart, place_at)


def run(xlsx_path, tables, k):
    wb = load_workbook(xlsx_path)

    # Monthly trial balance
    ws = new_sheet(wb, "Monthly Trial Balance")
    last = write_table(ws, k["trial_balance"], 4, "Do debits equal credits for every company and month? (USD)")
    problems = k["journals"][k["journals"]["status"] != "BALANCED"]
    ws.cell(last + 2, 2, "Journals that do not balance (ROUNDING = off by 0.01 only)").font = Font(bold=True)
    write_table(ws, problems.sort_values("status", ascending=False), last + 3,
                "Do debits equal credits for every company and month? (USD)")

    # Gross margin %
    ws = new_sheet(wb, "Gross Margin %")
    months = k["gross_margin"].T.reset_index().rename(columns={"index": "month"})   # months as rows for the chart
    last = write_table(ws, months, 4, "Gross margin % by segment and month in USD, intercompany excluded")
    add_chart(ws, LineChart(), "Gross margin % by segment", range(3, 3 + 6), 4, last - 1, f"B{last + 3}")

    # Close quality
    ws = new_sheet(wb, "Close Quality")
    cq = k["close_quality"]
    last = write_table(ws, cq, 4, "Manual journal % and late journals (entered on/after the 5th of next month)")
    add_chart(ws, BarChart(), "Late journals per month", [5], 4, last - 1, f"B{last + 3}")

    # Claim 1 - Electrical Global April
    ws = new_sheet(wb, "Claim1 EG April")
    last = write_table(ws, k["claim1"], 4, "Was April a record for Electrical Global? Dashboard (raw FX) vs validated revenue")
    add_chart(ws, BarChart(), "Validated Electrical Global revenue (USD)", [4], 4, last, f"B{last + 3}")

    # Claim 2 - eMobility margin
    ws = new_sheet(wb, "Claim2 eMobility GM")
    last = write_table(ws, k["claim2"], 4, "Is eMobility margin sliding? Correct (fiscal_period) vs dashboard (posting_date)")
    add_chart(ws, LineChart(), "eMobility gross margin %", [3, 4], 4, last, f"B{last + 3}")

    # Data quality log and row counts
    ws = new_sheet(wb, "Data Quality")
    write_table(ws, tables["dq_log"], 4, "Every data-quality issue found, how many rows, and what was done")
    ws = new_sheet(wb, "ETL Row Counts")
    write_table(ws, tables["etl_row_counts"], 4, "Rows in vs rows out for every table: loaded + rejected = source")

    wb.save(xlsx_path)
