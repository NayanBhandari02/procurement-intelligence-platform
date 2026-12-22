# New data goes here

Add a CSV with the same columns as the published file and run `python -m procure.pipeline`.

- Name it `scms_delivery_history__<label>.csv` or `brent_monthly__<label>.csv`, for example `scms_delivery_history__2016_01.csv`.
- Rows with a new ID are added. Rows with a known ID replace the old version if anything changed.
- Include completed deliveries only. Open orders with no delivery date will fail the tests.
- Files load in name order, once each. Rows missing from a file are not deleted.
- To correct data, add a new file rather than editing an old one.
- After loading a complete newer period, set `PROCURE_LAST_COMPLETE_MONTH`, for example `2016-01-01`, so the forecast uses it.
