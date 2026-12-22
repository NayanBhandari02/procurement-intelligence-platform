# Procurement intelligence platform

An end-to-end procurement analytics project on real purchasing data: 10,324 shipment lines worth $1.63 billion, bought for USAID health programs between 2006 and 2015. It loads and tests the data, measures suppliers, finds price gaps, predicts late deliveries, and answers common questions with a rule-based assistant. A language model can be added, but has not been tested with a live one.

![Dashboard overview](docs/images/overview.png)

## What the data shows

- **Distribution centers are the delivery problem.** 17.2% of lines shipped from regional distribution centers arrived late, against 5.3% shipped directly by suppliers. In 2014 the gap was 35% to 2%.
- **Two suppliers account for most direct delays.** Orgenics and Aurobindo made 192 of the 259 late direct deliveries.
- **Prices ran $16.0M above benchmark**, on $1.53 billion of spend that could be compared. $9.1M of that is a price the country always pays, so it needs a contract negotiation. $3.4M is above what the country usually pays, so it is worth checking order by order. The other $3.6M has too little country history to say. These are upper bounds, not confirmed savings.

## Stack

| Layer | Tools |
|---|---|
| Ingestion | Python, checksums and row counts checked against a manifest |
| Warehouse | DuckDB, dbt (star schema, 32 data tests) |
| Orchestration | Airflow |
| Machine learning | scikit-learn, XGBoost, statsmodels, MLflow |
| Assistant | LangGraph and SQLGlot with fixed rules. LangChain connects an optional language model |
| Serving | FastAPI, Streamlit, Plotly, Power BI export |
| Delivery | Docker, GitHub Actions, pytest, Ruff, Azure Container Apps templates, Streamlit hosting |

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

## Run it

You need Python 3.12 or 3.13. The data is included.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pip install --no-deps -e .
python -m procure.pipeline       # about a minute
streamlit run dashboard/app.py
```

Other commands:

```bash
pytest                              # tests, after the pipeline has run
python -m procure.replay            # proves incremental loading matches a full rebuild
uvicorn procure.api:app --reload    # API, with docs at http://localhost:8000/docs
docker compose up --build           # API on port 8000, dashboard on port 8501
```

The assistant follows fixed rules for a set of common questions, so it needs no API key. To let it answer other questions with Claude, which is optional and not yet tested live, copy `.env.example` to `.env`, add your key, then:

```bash
set -a; source .env; set +a      # load the settings into this terminal
python -m procure.agent.check    # about ten questions with known answers, costs a little
streamlit run dashboard/app.py
```

It stops after 100 questions a day unless you change `AGENT_DAILY_LIMIT`. Other providers need their LangChain package installed.

## Pipeline steps

Each step has its own file and its own command, `python -m procure.pipeline <step>`. When a step fails, the log names the step and the file. A model step refuses to run on out-of-date input and says which step to run first.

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

`src/procure/ml/predict.py` scores a new order entered in the dashboard's Delivery risk tab, with the main reasons. It is not a pipeline step. A test checks that entering a past shipment gives its published score. The form is a demonstration: it only accepts dates from the last period the model was trained for, in 2015.

`src/procure/pipeline.py` only runs the steps in order. `test_pipeline.py` checks that Airflow and GitHub Actions run the same ones.

## New data

Put a CSV in `data/incoming` and run the pipeline again. [The naming rules are here](data/incoming/README.md).

- **Loading** adds new rows, replaces changed ones and skips the rest. Each file loads once, and a bad file changes nothing.
- **Preprocessing** rewrites only the shipment lines affected. That includes neighbors: a corrected freight total changes every line in its shipment, and a corrected price changes later benchmarks. Summary tables are small and rebuilt each time.
- **Training** runs only when the data or the model code changed.
- A change to the SQL triggers a full rebuild automatically. `--full-refresh` forces one.

`python -m procure.replay` loads the real history as of the end of 2014, then each quarter of 2015 as a separate file, and checks that the result equals a full rebuild. The tests do the same with corrected rows.

## Testing and deployment

Every pull request and every push to `main` runs the linter, then each pipeline step separately, the tests and the incremental check on Python 3.12 and 3.13. The EDA report, model results and logs are kept for 14 days. If all of that passes, it builds the Docker image and checks that the API and dashboard respond. Package versions are pinned. Run `make ci` for the same checks on your own machine, apart from the Docker image.

- [Host the dashboard on Streamlit](docs/hosting.md)
- [Deploy to Azure](infra/README.md), which stays off until you turn it on

## Design decisions

**Freight is shared across a shipment.** On 2,445 lines the freight cell only says "See ASN-93 (ID#:1281)", pointing at another line that holds the total. Treating those as zero would misstate cost per line. The pipeline follows each reference and splits the total by line value. A test confirms that no money is created or lost.

**Price benchmarks only look back.** Each price is compared with the median for the same item, brand and channel over the previous 365 days, with at least five purchases. A second benchmark for the same country separates standing price tiers from unusual purchases.

**Supplier names are grouped by hand.** The source spells some companies several ways. `supplier_parent_map.csv` links 20 names to 8 parent companies, and a test checks that every name in the map exists. Someone with supplier knowledge should confirm these groupings.

**The assistant cannot act alone.** Its SQL is parsed and limited to approved tables, the connection is read-only, and file access is off. Any supplier action pauses until a person approves it. Every tool call is logged.

## Model results

Both models were designed on data up to 2013 and tested on January 2014 to September 2015.

**Late deliveries.** Of the 10% of lines the model ranks riskiest each quarter, 32% arrived late. Ranking by the supplier's past late rate gives 24%, and the overall rate is 14%. The 95% range for the gain over the simple ranking is -5 to +20 points, so the improvement is promising but not proven. An earlier version, trained once and never updated, did worse than the simple ranking on the same test period. That is why the model now retrains every quarter, and it also means the test period was not completely untouched.

![Scoring a new order](docs/images/delivery_risk.png)

**Spend forecast.** Nothing tested beat "same month last year", so that is what gets published. It misses quarterly spend by 29% on average. Large, irregular orders drive the total, and an order pipeline would help more than a better algorithm.

## Limits

- This is health commodity purchasing, not airline purchasing. The methods carry over; the findings do not.
- The data ends in 2015 and tails off after September.
- Distribution center lines do not name the original supplier, so two thirds of spend is missing from the supplier scorecard.
- The scheduled date may have been revised before delivery. If so, true late rates are higher.
- DuckDB suits this size of data and one writer at a time. A team deployment would move to a shared warehouse such as Snowflake or Azure, with changes to the date parsing and other DuckDB-specific SQL.

## Data sources

- [Supply Chain Shipment Pricing Data](https://data.usaid.gov/d/a3rc-nmf6), USAID. The official site could not be reached, so the file came from a public copy on GitHub.
- [Europe Brent spot price](https://www.eia.gov/dnav/pet/hist/RBRTEd.htm), U.S. Energy Information Administration.

`data/source/MANIFEST.yml` records where each file came from and its checksum.

## Layout

```
data/source/      published files and manifest
data/incoming/    new data files
src/procure/      ingestion, pipeline, models, agent, API
warehouse/        dbt project
dashboard/        Streamlit app
orchestration/    Airflow schedule
powerbi/          setup guide, measures, theme
infra/            Azure templates
docs/             hosting guide, screenshots
tests/            tests
```
