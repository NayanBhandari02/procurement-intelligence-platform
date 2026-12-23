# Procurement intelligence platform

I used ten years of USAID health shipments (10,324 lines worth $1.63 billion, 2006 to 2015) to see where deliveries run late, where prices are high, and whether a late delivery can be predicted a month ahead. The repo has the data pipeline, a dbt warehouse, a late-delivery model, a spend forecast, an API and a dashboard.

The dashboard is live on [Streamlit](https://nayanbhandari02-procurement-intelligence-pl-dashboardapp-lvxa12.streamlit.app/) and on [Azure](https://procurement-dashboard.gentlemeadow-f1afb6ff.southcentralus.azurecontainerapps.io). Both run the same code and go to sleep when nobody is using them, so the first load can take a minute.

![Dashboard overview](docs/images/overview.png)

## Findings

Most of the late deliveries come from the regional distribution centers. 17.2% of the lines they shipped were late, compared with 5.3% of lines shipped straight from suppliers. In 2014 the gap was 35% to 2%.

Among the direct shipments, two suppliers stand out. Orgenics and Aurobindo were behind 192 of the 259 late deliveries.

On price, $1.53 billion of spend had enough history to compare, and it came in $16.0M above benchmark. About $9.1M of that is countries paying their usual price, which only a new contract would change. Another $3.4M is above what the country normally pays and is worth checking order by order. The remaining $3.6M doesn't have enough country history to tell. These are upper limits. Not every dollar above benchmark could have been saved.

## How it works

Source files are checked against a manifest and loaded into DuckDB as text. dbt cleans them and builds a star schema, and the models, dashboard, API and Power BI export all read from that.

```mermaid
flowchart LR
  A[Shipment and oil price files] --> B[raw<br>text as published]
  B --> C[staging<br>types and names]
  C --> D[intermediate<br>freight sharing, benchmarks]
  D --> E[marts<br>star schema]
  E --> F[Models]
  F --> G[ml<br>scores and forecast]
  E --> H[Assistant, API, dashboard, Power BI]
  G --> H
```

The models use scikit-learn, XGBoost and statsmodels, with runs logged in MLflow. The API is FastAPI. There is an Airflow DAG for scheduling, and GitHub Actions runs the checks.

## Running it

You need Python 3.12 or 3.13. The data is in the repo.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pip install --no-deps -e .
python -m procure.pipeline       # about a minute
streamlit run dashboard/app.py
```

Some other useful commands:

```bash
pytest                              # run the pipeline first
python -m procure.replay            # compares incremental loading with a full rebuild
uvicorn procure.api:app --reload    # API docs at http://localhost:8000/docs
docker compose up --build           # API on port 8000, dashboard on port 8501
```

The dashboard has an Ask tab that answers a set of common questions using fixed rules. It can be connected to a language model through the settings in `.env.example`, though that hasn't been tried with a live model yet.

## Pipeline steps

You can run any step on its own with `python -m procure.pipeline <step>`. If one fails, the log says which step it was and which file to look in.

| Step | What it does | Code | Tests |
|---|---|---|---|
| `ingest` | Checks and loads source files | `src/procure/ingest.py` | `test_ingest.py`, `test_incremental.py` |
| `preprocess` | Cleans, joins and tests the data with dbt | `src/procure/preprocess.py`, `warehouse/` | `test_warehouse.py`, `test_incremental.py` |
| `catalog` | Checks that every column is described | `src/procure/catalog_check.py` | `test_warehouse.py` |
| `eda` | Writes a data report to `build/eda/report.html` | `src/procure/eda.py` | `test_eda.py` |
| `features` | Builds model inputs | `src/procure/ml/features.py` | `test_features.py` |
| `train` | Chooses, trains and applies the late-delivery model | `src/procure/ml/train.py`, `models.py` | `test_train.py` |
| `evaluate` | Measures the model on the test period | `src/procure/ml/evaluate.py` | `test_evaluate.py` |
| `forecast` | Forecasts spend | `src/procure/ml/forecast.py` | `test_forecast.py` |
| `export` | Writes files for Power BI | `src/procure/export.py` | `test_export.py` |

The Delivery risk tab also has a form for scoring a new order, which uses `src/procure/ml/predict.py`. It's there as a demo and only takes dates from the second half of 2015, the last period the model was trained for.

![Scoring a new order](docs/images/delivery_risk.png)

## Adding data

Drop a CSV into `data/incoming` and run the pipeline again. The file naming rules are in [data/incoming/README.md](data/incoming/README.md).

Only new and changed rows get loaded. The transform step then updates the shipment lines affected by them, which can be more than the rows you added: correcting a freight total changes every line in that shipment, and correcting a price changes the benchmarks that come after it. The models retrain if the data or their code has changed. Editing the SQL causes a full rebuild, and you can force one with `--full-refresh`.

To check that this works, `python -m procure.replay` loads the history up to the end of 2014, adds 2015 one quarter at a time, and compares the result with a full rebuild.

## Tests and deployment

GitHub Actions runs the linter, every pipeline step, the tests and the replay check on Python 3.12 and 3.13, then builds the Docker image and makes sure the API and dashboard start. `make ci` runs the same checks locally, except for Docker.

The dashboard can be hosted in two places, and you can use either one or both. Each updates after a push to `main`.

- Azure Container Apps runs the Docker image, so it hosts the API as well, which can only be reached from inside Azure. It only updates if the checks pass, and costs a few dollars a month. See [infra/README.md](infra/README.md).
- Streamlit Community Cloud is free and quicker to set up, but only hosts the dashboard. It doesn't wait for the checks. See [docs/hosting.md](docs/hosting.md).

## Notes on the approach

Freight was the messiest part of the data. On 2,445 lines the freight cell only says something like "See ASN-93 (ID#:1281)", meaning the cost is recorded on another line. Counting those as zero would make some lines look far cheaper than they were, so the pipeline follows the reference and splits the total across the shipment by line value.

Each price is compared with the median for the same item, brand and channel over the previous year, as long as there were at least five purchases. A second benchmark within the same country helps separate a country's usual price from a one-off.

Some companies appear under several names. `supplier_parent_map.csv` groups 20 names under 8 parent companies. This was done by hand, and someone who knows the suppliers should check it.

The Ask tab can only read approved tables. It can suggest a follow-up with a supplier, such as a performance meeting, but nothing is recorded until someone approves it.

## Model results

Both models were designed using data up to 2013 and tested on January 2014 to September 2015.

For late deliveries, the model ranks each quarter's lines by risk. 32% of its top 10% turned out to be late. Ranking by the supplier's past late rate gets 24%, and the average across all lines is 14%. The sample is small enough that the difference could be chance: the 95% range runs from 5 points worse to 20 points better.

The first version was trained once and did worse than the supplier ranking on the test period, so the model now retrains every quarter. That change was made after seeing test results, which means the test isn't completely clean.

For spend, none of the methods tried did better than repeating the same month from the year before, so the forecast does that. It's off by 29% per quarter on average, mostly because a few large orders make up so much of the total. Knowing which orders are in the pipeline would probably help more than a different model.

## Limitations

The data covers health commodities, so the findings won't carry over to other kinds of purchasing. It stops in 2015 and thins out after September of that year.

Lines from distribution centers don't name the original supplier. That leaves about two thirds of spend out of the supplier scorecard.

If scheduled dates were changed before delivery, the real late rates are higher than the ones shown here.

DuckDB allows one writer at a time, which is fine at this size. A team would need a shared warehouse, and some of the SQL, mainly the date parsing, would have to change.

## Data sources

- [Supply Chain Shipment Pricing Data](https://data.usaid.gov/d/a3rc-nmf6) from USAID. The official site was unavailable, so the file came from a public copy on GitHub.
- [Europe Brent spot price](https://www.eia.gov/dnav/pet/hist/RBRTEd.htm) from the U.S. Energy Information Administration.

Where each file came from is recorded in `data/source/MANIFEST.yml`, along with its checksum.

## Folders

```
data/source/      published files and manifest
data/incoming/    new data files
src/procure/      ingestion, pipeline, models, Ask tab, API
warehouse/        dbt project
dashboard/        Streamlit app
orchestration/    Airflow schedule
powerbi/          setup guide, measures, theme
infra/            Azure templates
docs/             hosting guide, screenshots
tests/            tests
```
