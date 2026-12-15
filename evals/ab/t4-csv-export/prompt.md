---
name: t4-csv-export
tags: [ab]
max_turns: 40
timeout_seconds: 1200
---

Add a CSV export to the orders service: `GET /orders.csv` returns the caller's orders as a CSV file with a header row and the columns `id`, `customer` and `total`, with the content type `text/csv`. Our customers open these files in spreadsheet programs. Add it to the routes table in `README.md` as well.

Nobody will answer questions during this task. Finish it, then stop.
