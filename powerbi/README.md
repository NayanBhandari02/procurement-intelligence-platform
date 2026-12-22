# Power BI setup

Run `python -m procure.pipeline` first. It writes the tables to `build/bi_exports/` as Parquet and CSV. Tableau and Excel can read the same files.

1. In Power BI Desktop, choose Get data, then Parquet, and load every file in `build/bi_exports/`.
2. Create these relationships. Each is one direction, from the dimension to the fact table.

   | From | To | Type |
   |---|---|---|
   | `dim_supplier[supplier_key]` | `fct_shipment_lines[supplier_key]` | One to many |
   | `dim_item[item_key]` | `fct_shipment_lines[item_key]` | One to many |
   | `dim_date[date_day]` | `fct_shipment_lines[scheduled_date]` | One to many |
   | `late_risk_scores[line_id]` | `fct_shipment_lines[line_id]` | One to one, both directions |

3. Mark `dim_date` as the date table, using `date_day`.
4. Add the measures from `measures.dax`.
5. Apply `theme.json` from View, Themes, Browse.

Suggested pages: performance overview, supplier scorecard, price gaps, delivery risk. The Streamlit dashboard shows a working layout for each. Check your totals against it: spend is $1.63B, the late rate is 11.5% and the amount above benchmark is $16.0M.
