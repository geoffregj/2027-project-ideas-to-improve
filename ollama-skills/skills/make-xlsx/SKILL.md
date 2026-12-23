---
name: make-xlsx
description: Create or read spreadsheets (.xlsx, CSV). Use for tables, budgets, trackers, lists or converting spreadsheet data.
---
# Spreadsheets

Make one
1. Write a CSV file: first row = column names. Put quotes around text that has commas.
2. Convert: `python3 ~/ollama-tools/lo_convert.py ~/Documents/data.csv xlsx`

Read one
1. `python3 ~/ollama-tools/lo_convert.py FILE.xlsx csv /tmp/sheet`
2. `python3 ~/ollama-tools/peek.py /tmp/sheet/FILE.csv`

Rules
- Work out totals with the calculator skill, then write the numbers in the CSV.
- Do not overwrite the user's file. Use a new name.
- Only the first sheet is read.
