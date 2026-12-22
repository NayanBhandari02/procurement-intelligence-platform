"""Airflow schedule for the pipeline. Each task calls the same command a developer runs by hand."""

import os
from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

# The project lives in its own environment, so its packages never clash with Airflow's.
PYTHON = os.getenv("PROCURE_PYTHON", "python")
STEPS = ["ingest", "preprocess", "catalog", "eda", "features", "train", "evaluate", "forecast", "export"]

with DAG(
    dag_id="procurement_pipeline",
    description="Load, transform, test, score and export procurement data",
    schedule="0 6 * * 1",
    start_date=datetime(2026, 1, 5),
    catchup=False,
    max_active_runs=1,  # DuckDB allows one writer at a time
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5), "execution_timeout": timedelta(minutes=30)},
    tags=["procurement"],
) as dag:
    tasks = [BashOperator(task_id=step, bash_command=f"{PYTHON} -m procure.pipeline {step}") for step in STEPS]
    for upstream, downstream in zip(tasks, tasks[1:], strict=False):
        upstream >> downstream
